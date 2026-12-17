"""Per-machine storage for the xHR token.

macOS and Linux keep the token in the OS keyring (Keychain, Secret Service).

Windows does not: Credential Manager caps an entry at 2,560 bytes and stores
text as UTF-16, so a token JSON longer than ~1,280 characters fails with
``(1783, 'CredWrite', 'The stub received bad data')``. xHR JWTs grow with the
user's claims and regularly cross that line. On Windows the token is written
to a per-user file encrypted with DPAPI instead -- the same approach MSAL and
VS Code use. DPAPI is the protection Credential Manager itself relies on, so
the token stays bound to the Windows user account; only the size cap goes.
Tokens an older plugin saved in Credential Manager are moved to the file on
first read.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol

import keyring
from keyring.errors import KeyringError, PasswordDeleteError


SERVICE_NAME = "xhr-assistant"


class CredentialStoreError(RuntimeError):
    pass


@dataclass(frozen=True)
class TokenSet:
    access_token: str
    refresh_token: str | None = None
    expires_at: float | None = None
    token_type: str = "Bearer"
    scopes: list[str] | None = None

    def is_expired(self, skew_seconds: int = 60) -> bool:
        if self.expires_at is None:
            return False
        return datetime.now(timezone.utc).timestamp() + skew_seconds >= self.expires_at


class SecretBackend(Protocol):
    """Stores one opaque secret string per account."""

    def read(self, account: str) -> str | None: ...

    def write(self, account: str, secret: str) -> None: ...

    def remove(self, account: str) -> None: ...


class CredentialStore:
    def __init__(self, backend: SecretBackend | None = None) -> None:
        self.backend = backend or default_backend()

    def load(self, account: str) -> TokenSet | None:
        raw = self.backend.read(account)
        if not raw:
            return None
        try:
            payload = json.loads(raw)
            return TokenSet(
                access_token=str(payload["access_token"]),
                refresh_token=_optional_text(payload.get("refresh_token")),
                expires_at=float(payload["expires_at"]) if payload.get("expires_at") else None,
                token_type=str(payload.get("token_type") or "Bearer"),
                scopes=[str(value) for value in payload.get("scopes") or []],
            )
        except (ValueError, KeyError, TypeError, AttributeError):
            # An unreadable entry is treated as signed out; the next sign-in
            # overwrites it.
            return None

    def save(self, account: str, token: TokenSet) -> None:
        self.backend.write(account, json.dumps(asdict(token)))

    def delete(self, account: str) -> None:
        self.backend.remove(account)


def default_backend() -> SecretBackend:
    if sys.platform == "win32":
        return WindowsBackend()
    return KeyringBackend()


class KeyringBackend:
    """OS keyring entry under ``SERVICE_NAME``; used on macOS and Linux."""

    def read(self, account: str) -> str | None:
        try:
            return keyring.get_password(SERVICE_NAME, account)
        except KeyringError as exc:
            raise CredentialStoreError(f"Unable to read the OS credential store: {exc}") from exc

    def write(self, account: str, secret: str) -> None:
        try:
            keyring.set_password(SERVICE_NAME, account, secret)
        except KeyringError as exc:
            raise CredentialStoreError(f"Unable to write the OS credential store: {exc}") from exc

    def remove(self, account: str) -> None:
        try:
            keyring.delete_password(SERVICE_NAME, account)
        except PasswordDeleteError:
            return
        except KeyringError as exc:
            raise CredentialStoreError(f"Unable to update the OS credential store: {exc}") from exc


_FILE_MAGIC = b"XHRT1\n"
_DPAPI_ENTROPY = b"xhr-assistant/token/v1"


class DpapiFileBackend:
    """One DPAPI-encrypted file per account, readable only by this Windows user."""

    def __init__(self, directory: Path | None = None) -> None:
        override = os.getenv("XHR_ASSISTANT_CREDENTIALS_DIR", "").strip()
        self.directory = directory or (Path(override) if override else _default_credentials_dir())

    def path_for(self, account: str) -> Path:
        # Hash the account so any identifier (email, UUID) is a safe file name.
        digest = hashlib.sha256(account.encode("utf-8")).hexdigest()[:32]
        return self.directory / f"{digest}.bin"

    def read(self, account: str) -> str | None:
        path = self.path_for(account)
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise CredentialStoreError(f"Unable to read the xHR credential file: {exc}") from exc
        if not data.startswith(_FILE_MAGIC):
            return None
        try:
            return _dpapi_unprotect(data[len(_FILE_MAGIC):]).decode("utf-8")
        except (OSError, UnicodeDecodeError):
            # Corrupt, or encrypted for another Windows user: sign in again.
            return None

    def write(self, account: str, secret: str) -> None:
        try:
            blob = _FILE_MAGIC + _dpapi_protect(secret.encode("utf-8"))
        except OSError as exc:
            raise CredentialStoreError(f"Unable to encrypt the xHR token: {exc}") from exc
        path = self.path_for(account)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            # Write a sibling temp file and swap it in, so a crash never
            # leaves a half-written token behind.
            fd, tmp_name = tempfile.mkstemp(prefix=".tmp-", dir=path.parent)
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(blob)
                os.replace(tmp_name, path)
            except BaseException:
                Path(tmp_name).unlink(missing_ok=True)
                raise
        except OSError as exc:
            raise CredentialStoreError(f"Unable to write the xHR credential file: {exc}") from exc

    def remove(self, account: str) -> None:
        try:
            self.path_for(account).unlink(missing_ok=True)
        except OSError as exc:
            raise CredentialStoreError(f"Unable to remove the xHR credential file: {exc}") from exc


class WindowsBackend:
    """DPAPI file store that adopts tokens older plugins left in Credential Manager."""

    def __init__(
        self,
        files: SecretBackend | None = None,
        legacy: SecretBackend | None = None,
    ) -> None:
        self.files = files or DpapiFileBackend()
        self.legacy = legacy or KeyringBackend()

    def read(self, account: str) -> str | None:
        secret = self.files.read(account)
        if secret is not None:
            return secret
        try:
            secret = self.legacy.read(account)
        except Exception:
            # Credential Manager surfaces raw pywin32 errors that are not
            # KeyringError; the legacy entry is optional, so any failure here
            # just means "nothing to migrate".
            return None
        if secret is None:
            return None
        self.files.write(account, secret)
        self._forget_legacy(account)
        return secret

    def write(self, account: str, secret: str) -> None:
        self.files.write(account, secret)
        self._forget_legacy(account)

    def remove(self, account: str) -> None:
        self.files.remove(account)
        self._forget_legacy(account)

    def _forget_legacy(self, account: str) -> None:
        try:
            self.legacy.remove(account)
        except Exception:
            # A stale legacy entry is harmless: the file always wins.
            pass


def _default_credentials_dir() -> Path:
    try:
        from platformdirs import user_data_path
    except ImportError:
        base = os.getenv("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "xHR" / "xhr-assistant" / "credentials"
    return user_data_path("xhr-assistant", "xHR", roaming=False) / "credentials"


# --- DPAPI (Windows only) -------------------------------------------------

_CRYPTPROTECT_UI_FORBIDDEN = 0x01


def _dpapi_protect(data: bytes) -> bytes:
    return _dpapi_call("CryptProtectData", data)


def _dpapi_unprotect(data: bytes) -> bytes:
    return _dpapi_call("CryptUnprotectData", data)


def _dpapi_call(name: str, data: bytes) -> bytes:
    if sys.platform != "win32":
        raise OSError("DPAPI is only available on Windows")
    import ctypes
    from ctypes import wintypes

    class DataBlob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    def blob_of(raw: bytes) -> tuple[DataBlob, ctypes.Array]:
        buffer = ctypes.create_string_buffer(raw, len(raw))
        return DataBlob(len(raw), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), buffer

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    function = getattr(crypt32, name)
    function.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    data_in, _keep_in = blob_of(data)
    entropy, _keep_entropy = blob_of(_DPAPI_ENTROPY)
    data_out = DataBlob()
    if name == "CryptProtectData":
        ok = function(
            ctypes.byref(data_in), "xhr-assistant", ctypes.byref(entropy),
            None, None, _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(data_out),
        )
    else:
        ok = function(
            ctypes.byref(data_in), None, ctypes.byref(entropy),
            None, None, _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(data_out),
        )
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(data_out.pbData, data_out.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(data_out.pbData, ctypes.c_void_p))


def _optional_text(value: object) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None
