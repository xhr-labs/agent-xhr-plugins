"""The signed-in employee's own record, for `mine=true` employee lookups."""
from __future__ import annotations

from typing import Any

# Fields a self lookup returns, matching an employee search result. The
# detail endpoint also carries bank, passport and tax data the question never
# needs.
_SEARCH_RESULT_FIELDS = (
    "id", "business_id", "full_name", "email", "group", "state", "position", "job_title",
    "departments", "teams", "work_location", "employee_status", "employee_type", "line_manager",
)


async def fetch_employee_detail(client, api_base_url: str, headers: Any, employee_id: str) -> tuple[int, Any]:
    """(status, detail payload) of one employee, including `line_manager`."""
    response = await client.get(
        f"{api_base_url}/v1/bff/employees/{employee_id}",
        params={"includeCustomField": "true"},
        headers=headers,
    )
    try:
        payload = response.json()
    except Exception:
        payload = {}
    finally:
        await response.aclose()
    return response.status_code, payload


def as_search_result(detail: dict[str, Any]) -> dict[str, Any]:
    return {key: detail[key] for key in _SEARCH_RESULT_FIELDS if key in detail}
