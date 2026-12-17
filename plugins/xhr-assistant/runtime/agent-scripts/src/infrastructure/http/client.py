from contextlib import asynccontextmanager

import httpx

from src.shared import exec_timing


class AsyncHttpClient:
    def __init__(self, timeout: float = 30.0) -> None:
        self._timeout = timeout

    @asynccontextmanager
    async def session(self) -> httpx.AsyncClient:
        hooks = {"request": [exec_timing.on_request], "response": [exec_timing.on_response]}
        async with httpx.AsyncClient(timeout=self._timeout, event_hooks=hooks) as client:
            yield client
