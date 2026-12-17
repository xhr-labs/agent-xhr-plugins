from __future__ import annotations

import re

from src.core.interfaces.http_client import HttpClient
from src.core.models.request_context import RequestContext
from src.shared.http import request_json
from src.shared.progress import emit_progress
from src.shared.result import error_result, ok_result


async def run(task_args: dict, context: RequestContext, http_client: HttpClient):
    if http_client is None:
        return error_result("workflow_approver_groups_unavailable")
    emit_progress(key="agent.processing.checking_approver_groups")
    try:
        async with http_client.session() as client:
            status, payload = await request_json(
                client, "GET", f"{context.api_base_url}/v1/wes/actors",
                headers=context.headers,
            )
    except Exception:
        return error_result("workflow_approver_groups_unavailable")
    if status in (401, 403):
        return error_result("workflow_approver_groups_forbidden")
    data = payload.get("data", payload) if isinstance(payload, dict) else None
    roles = data.get("roles") if isinstance(data, dict) else None
    if status != 200 or not isinstance(roles, list):
        return error_result("workflow_approver_groups_unavailable")
    groups = [
        {"name": role["name"], "actor_key": role["key"]}
        for role in roles if isinstance(role, dict)
        and isinstance(role.get("name"), str) and role["name"].strip()
        and isinstance(role.get("key"), str)
        and re.fullmatch(r"ROLE\([A-Z][A-Z0-9_]*\)", role["key"])
    ]
    return ok_result({
        "groups": groups,
        "direct_line_manager_actor_key": "ROLE(DIRECT_LINE_MANAGER)",
    })
