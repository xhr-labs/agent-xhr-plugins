"""The signed-in employee's identity, as the gateway set it from the access token.

`mine=true` flags resolve the current user here. A question about the
current user must never search by a name the model guessed: names repeat,
and the runtime may only hold a placeholder such as "Anonymous" (dev
2026-10-25, "who is my manager" searched that name and asked the user who
they were).
"""
from __future__ import annotations

from src.core.models.request_context import RequestContext
from src.core.models.types import Header

_NIL_UUID = "00000000-0000-0000-0000-000000000000"

CURRENT_EMPLOYEE_UNAVAILABLE = (
    "current_employee_unavailable: the signed-in employee could not be identified. "
    "Do not search by a guessed name; tell the user their employee record could not be resolved."
)


def authenticated_employee_id(context: RequestContext) -> str | None:
    value = str((context.request_headers or {}).get(Header.X_EMPLOYEE_ID) or "").strip()
    return value if value and value != _NIL_UUID else None
