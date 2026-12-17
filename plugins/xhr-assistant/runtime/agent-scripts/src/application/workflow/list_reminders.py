from __future__ import annotations

from typing import Any
from uuid import UUID

from src.core.interfaces.http_client import HttpClient
from src.core.models.request_context import RequestContext
from src.shared.http import request_json
from src.shared.result import error_result, ok_result


def _field(item: dict, camel: str, snake: str):
    return item.get(camel, item.get(snake))


def _uuid(value: Any) -> str | None:
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError):
        return None


async def _list_saved(context: RequestContext, client, search: str | None):
    rows = []
    for page in range(20):
        params = {"size": 100, "page": page}
        if search:
            params["searchTerm.contains"] = search
        status, payload = await request_json(
            client, "GET", f"{context.api_base_url}/v1/wes/workflows",
            params=params, headers=context.headers,
        )
        if status in (401, 403):
            return None, "workflow_reminders_not_authorized"
        if status != 200 or not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
            return None, "workflow_reminders_lookup_failed"
        rows.extend(payload["data"])
        meta = payload.get("meta")
        if not isinstance(meta, dict):
            return None, "workflow_reminders_pagination_unknown"
        if not _field(meta, "hasNext", "has_next"):
            return rows, None
    return None, "workflow_reminders_result_limit"


async def run(task_args: dict[str, Any], context: RequestContext, http_client: HttpClient):
    args = task_args if isinstance(task_args, dict) else {}
    action = args.get("action", "list")
    if action not in {"list", "detail"}:
        return error_result("workflow_reminders_action_invalid")
    if http_client is None:
        return error_result("workflow_service_unavailable")
    workflow_id = _uuid(args.get("workflow_id")) if args.get("workflow_id") else None
    name = str(args.get("workflow_name") or "").strip()
    if action == "detail" and not workflow_id and not name:
        return error_result("workflow_reminder_id_or_name_required")
    if args.get("workflow_id") and not workflow_id:
        return error_result("workflow_reminder_id_invalid")
    try:
        async with http_client.session() as client:
            if action == "list" or not workflow_id:
                rows, failure = await _list_saved(context, client, name if action == "detail" else None)
                if failure:
                    return error_result(failure)
                reminders = [row for row in rows if isinstance(row, dict)
                             and _field(row, "triggerType", "trigger_type") == "DATE_BASED"]
                if action == "list":
                    return ok_result({"reminders": [{
                        "id": row.get("id"),
                        "name": _field(row, "workflowName", "workflow_name"),
                        "status": row.get("status"),
                        "eventKey": _field(row, "eventKey", "event_key"),
                        "description": row.get("description"),
                    } for row in reminders], "complete": True})
                exact = [row for row in reminders
                         if str(_field(row, "workflowName", "workflow_name") or "").casefold() == name.casefold()]
                if len(exact) != 1:
                    return error_result("workflow_reminder_name_ambiguous_or_missing")
                workflow_id = _uuid(exact[0].get("id"))
                if not workflow_id:
                    return error_result("workflow_reminder_id_invalid")

            status, payload = await request_json(
                client, "GET", f"{context.api_base_url}/v1/wes/workflows/{workflow_id}",
                headers=context.headers,
            )
    except Exception:
        return error_result("workflow_service_unavailable")
    if status in (401, 403):
        return error_result("workflow_reminders_not_authorized")
    if status == 404:
        return error_result("workflow_reminder_not_found")
    saved = payload.get("data", payload) if isinstance(payload, dict) else payload
    if status != 200 or not isinstance(saved, dict) or _uuid(saved.get("id")) != workflow_id:
        return error_result("workflow_reminder_detail_failed")
    if _field(saved, "triggerType", "trigger_type") != "DATE_BASED":
        return error_result("workflow_is_not_a_date_based_reminder")
    steps = saved.get("steps")
    if not isinstance(steps, list):
        return error_result("workflow_reminder_detail_incomplete")
    return ok_result({"reminder": {
        "id": workflow_id,
        "name": _field(saved, "workflowName", "workflow_name"),
        "description": saved.get("description"),
        "status": saved.get("status"),
        "eventKey": _field(saved, "eventKey", "event_key"),
        "triggerConfig": _field(saved, "triggerConfig", "trigger_config"),
        "steps": steps,
    }})
