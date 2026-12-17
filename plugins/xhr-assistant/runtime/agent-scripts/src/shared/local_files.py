"""Validate local files a user attaches (plugin runtime: skills run on the user's machine).

Each product decides which types it accepts and how large a file may be; this
module only resolves paths, content types and sizes, and reports every invalid
file at once so the user can fix them in one go.
"""

from __future__ import annotations

import mimetypes
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Collection

# mimetypes misses or varies on these across platforms.
_EXTENSION_TYPES = {
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".csv": "text/csv",
    ".webp": "image/webp",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


class AttachmentError(Exception):
    """A file that cannot be attached, with a message for the user."""


@dataclass(frozen=True)
class LocalFile:
    path: Path
    name: str
    content_type: str
    size: int


def as_list(value: Any) -> list[str]:
    """Repeated CLI flags arrive as a list, a single one as a scalar."""
    if value is None or value == "":
        return []
    values = value if isinstance(value, (list, tuple)) else [value]
    return [str(item).strip() for item in values if str(item).strip()]


def content_type(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in _EXTENSION_TYPES:
        return _EXTENSION_TYPES[suffix]
    guessed, _ = mimetypes.guess_type(path.name)
    return guessed or "application/octet-stream"


def _check_file(raw: str, allowed_types: Collection[str], limit_for: Callable[[str], int], supported: str) -> LocalFile:
    path = Path(raw).expanduser()
    if not path.is_file():
        raise AttachmentError(f"Attachment not found: {raw}")
    kind = content_type(path)
    if kind not in allowed_types:
        raise AttachmentError(f"{path.name}: file type {kind} is not supported. {supported}")
    size = path.stat().st_size
    if size <= 0:
        raise AttachmentError(f"{path.name} is empty")
    limit = limit_for(kind)
    if size > limit:
        raise AttachmentError(f"{path.name} is {size / 1048576:.1f} MB; the limit is {limit // 1048576} MB")
    return LocalFile(path=path, name=path.name, content_type=kind, size=size)


def resolve_local_files(
    raw_paths: Any,
    *,
    allowed_types: Collection[str],
    limit_for: Callable[[str], int],
    supported: str,
) -> list[LocalFile]:
    """Validate every path before anything is uploaded or written.

    `limit_for(content_type)` gives the byte limit; `supported` names the
    accepted files for the error message.
    """
    files: list[LocalFile] = []
    errors: list[str] = []
    for raw in as_list(raw_paths):
        try:
            files.append(_check_file(raw, allowed_types, limit_for, supported))
        except AttachmentError as exc:
            errors.append(str(exc))
    if errors:
        raise AttachmentError("; ".join(errors))
    return files
