"""Transient skill status frames for the agent-service exec bridge.

Progress is opt-in so an older bridge can still treat stderr as an error channel.
The final skill result must remain a single JSON object on stdout.
"""

from __future__ import annotations

import json
import os
import sys
from typing import Any


_PREFIX = "XH_AGENT_PROGRESS:"


def emit_progress(*, key: str | None = None, text: str | None = None, args: dict[str, Any] | None = None) -> None:
    """Show a short, temporary status in Lumi while this script is running.

    Prefer an ``agent.processing.*`` translation key for localized UI text.
    Plain text is available for other trusted scripts that cannot use a key.
    Never include secrets, personal data or raw tool output in a status.
    """
    if os.environ.get("AGENT_SKILL_PROGRESS") != "1":
        return
    if (key is None) == (text is None):
        raise ValueError("Provide exactly one of key or text")
    frame: dict[str, Any] = {"type": "translation_key", "key": key, "args": args or {}} if key else {"type": "text", "text": text}
    sys.stderr.write(_PREFIX + json.dumps(frame, ensure_ascii=False, separators=(",", ":")) + "\n")
    sys.stderr.flush()
