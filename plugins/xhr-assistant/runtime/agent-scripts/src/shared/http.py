from __future__ import annotations

from typing import Any


def _is_empty(payload: Any) -> bool:
    # A non-JSON body (a gateway's 503 page) is parsed as {}: there is no
    # backend message, and str({}) reached the model as the error "{}".
    return payload in (None, "") or payload == {}


def _failure_message(status_code: int | None) -> str:
    return f"Request failed with HTTP {status_code}" if status_code else "Request failed"


class FetchJsonError(Exception):
    def __init__(self, status_code: int | None, payload: Any):
        self.status_code = status_code
        self.payload = payload
        super().__init__(self._build_message())

    def _build_message(self) -> str:
        if isinstance(self.payload, dict):
            message = self.payload.get("message")
            if message:
                return str(message)
        if _is_empty(self.payload):
            return _failure_message(self.status_code)
        return str(self.payload)

    def as_error(self):
        if _is_empty(self.payload):
            return {"message": _failure_message(self.status_code), "status_code": self.status_code}
        if isinstance(self.payload, dict):
            return self.payload
        return {"message": str(self.payload)}


async def fetch_json(client, url: str, method: str = "GET", **kwargs: Any):
    """
    Safe async httpx helper:
    - fully closes response
    - avoids anyio AsyncExitStack warnings
    - raises FetchJsonError on backend failure with payload passthrough
    """
    if "json_data" in kwargs:
        kwargs["json"] = kwargs.pop("json_data")
    request_method = (method or "GET").upper()
    response = await client.request(request_method, url, **kwargs)
    try:
        try:
            payload = response.json()
        except Exception:
            payload = {}
        if response.status_code >= 400:
            raise FetchJsonError(response.status_code, payload)
        return payload
    finally:
        await response.aclose()


async def request_json(client, method: str, url: str, **kwargs: Any) -> tuple[int, Any]:
    """
    Safe async HTTP request returning (status_code, payload) tuple without raising exception on 4xx/5xx.
    Useful when status code multi-status / status inspection is required.
    """
    if "json_data" in kwargs:
        kwargs["json"] = kwargs.pop("json_data")
    request_method = (method or "GET").upper()
    response = await client.request(request_method, url, **kwargs)
    try:
        try:
            payload = response.json()
        except Exception:
            payload = {}
        return response.status_code, payload
    finally:
        await response.aclose()


def format_error(payload: Any = None, exc: Exception | None = None) -> dict[str, Any]:
    """Format error payload or exception into standard error dict."""
    if exc is not None:
        return {"message": str(exc)}
    if _is_empty(payload):
        return {"message": _failure_message(None)}
    if isinstance(payload, dict):
        return payload
    return {"message": str(payload)}
