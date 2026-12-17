"""Timing of one skill execution, reported to the agent runtime next to the result.

A skill runs as one short-lived process per tool call, so module-level state
holds exactly one execution. The runtime sets SKILL_EXEC_SPAWNED_AT_NS just
before it spawns the process; the gap to `run_skill_entry` is interpreter
startup plus the wrapper's imports.
"""

from __future__ import annotations

import os
import time
from typing import Any

SPAWNED_AT_ENV = "SKILL_EXEC_SPAWNED_AT_NS"
RESULT_KEY = "_exec_timing"

_http_ns = 0
_http_calls = 0


def _ms(ns: int) -> int:
    return round(ns / 1_000_000)


async def on_request(request: Any) -> None:
    request.extensions["exec_timing_started_ns"] = time.perf_counter_ns()


async def on_response(response: Any) -> None:
    """Count time to response headers for every HTTP call the skill makes."""
    global _http_ns, _http_calls
    started = response.request.extensions.get("exec_timing_started_ns")
    if started is not None:
        _http_ns += time.perf_counter_ns() - started
        _http_calls += 1


def startup_ms(entry_wall_ns: int) -> int | None:
    raw = os.environ.get(SPAWNED_AT_ENV, "").strip()
    if not raw.isdigit():
        return None
    return max(0, _ms(entry_wall_ns - int(raw)))


def report(*, entry_wall_ns: int, import_ns: int, run_ns: int) -> dict[str, Any]:
    return {
        "startup_ms": startup_ms(entry_wall_ns),
        "import_ms": _ms(import_ns),
        "run_ms": _ms(run_ns),
        "http_ms": _ms(_http_ns),
        "http_calls": _http_calls,
    }
