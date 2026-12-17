from __future__ import annotations

import json
import re
from typing import Any
from uuid import UUID, uuid4

from src.application.workflow.generate_workflow_draft import (
    TASK_GROUPS, _valid_reminder_steps, _valid_reminder_trigger, _valid_steps,
)
from src.core.interfaces.http_client import HttpClient
from src.core.models.request_context import RequestContext
from src.shared.http import request_json
from src.shared.result import error_result, ok_result


def _field(item: dict, camel: str, snake: str):
    return item.get(camel, item.get(snake))


def _valid_id(value: Any) -> str | None:
    try:
        return str(UUID(str(value)))
    except (TypeError, ValueError):
        return None


def _camelize(value: Any) -> Any:
    if isinstance(value, list):
        return [_camelize(item) for item in value]
    if isinstance(value, dict):
        return {
            re.sub(r"_([a-z])", lambda match: match.group(1).upper(), key): _camelize(item)
            for key, item in value.items()
        }
    return value


def _editor_steps(raw_steps: list[dict]) -> list[dict]:
    steps = _camelize(raw_steps)
    for step in steps:
        if step.get("triggerTiming") is None:
            step.pop("triggerTiming", None)
        if step.get("type") == "STEP":
            for task in step.get("tasks", []):
                # WES enriches these at deployment; the editor's task transport does not export them.
                task.pop("inputParameters", None)
                task.pop("producedParameters", None)
                for key in ("label", "config"):
                    if task.get(key) is None:
                        task.pop(key, None)
    return steps


async def _get_saved(args: dict, context: RequestContext, client):
    workflow_id = _valid_id(args.get("workflow_id")) if args.get("workflow_id") else None
    if args.get("workflow_id") and not workflow_id:
        return None, "workflow_id_invalid"
    if not workflow_id:
        name = str(args.get("workflow_name") or "").strip()
        if not name:
            return None, "workflow_id_or_name_required"
        rows = []
        for page in range(20):
            status, payload = await request_json(
                client, "GET", f"{context.api_base_url}/v1/wes/workflows",
                params={"searchTerm.contains": name, "size": 100, "page": page},
                headers=context.headers,
            )
            if status in (401, 403):
                return None, "workflow_edit_not_authorized"
            if status != 200 or not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
                return None, "workflow_lookup_failed"
            rows.extend(payload["data"])
            meta = payload.get("meta")
            has_next = bool(_field(meta, "hasNext", "has_next")) if isinstance(meta, dict) else False
            if not has_next:
                break
        else:
            return None, "workflow_lookup_ambiguous"
        exact = [row for row in rows if isinstance(row, dict)
                 and str(_field(row, "workflowName", "workflow_name") or "").casefold() == name.casefold()]
        if len(exact) != 1:
            return None, "workflow_lookup_ambiguous_or_missing"
        workflow_id = _valid_id(exact[0].get("id"))
        if not workflow_id:
            return None, "workflow_lookup_failed"

    status, payload = await request_json(
        client, "GET", f"{context.api_base_url}/v1/wes/workflows/{workflow_id}",
        headers=context.headers,
    )
    if status in (401, 403):
        return None, "workflow_edit_not_authorized"
    if status == 404:
        return None, "workflow_not_found"
    saved = payload.get("data", payload) if isinstance(payload, dict) else payload
    if status != 200 or not isinstance(saved, dict) or _valid_id(saved.get("id")) != workflow_id:
        return None, "workflow_detail_failed"
    return saved, None


async def _get_event(saved: dict, context: RequestContext, client):
    app_id = _field(saved, "appId", "app_id")
    event_key = _field(saved, "eventKey", "event_key")
    status, payload = await request_json(
        client, "POST", f"{context.api_base_url}/v1/wes/workflow-events",
        json_data={"app_ids": [app_id]}, headers=context.headers,
    )
    events = payload.get("data") if isinstance(payload, dict) else payload
    if status != 200 or not isinstance(events, list):
        return None
    matches = [event for event in events if isinstance(event, dict)
               and _field(event, "appId", "app_id") == app_id
               and _field(event, "eventKey", "event_key") == event_key
               and event.get("status") == "ACTIVE" and _valid_id(event.get("id"))]
    if len(matches) != 1:
        return None
    status, payload = await request_json(
        client, "GET", f"{context.api_base_url}/v1/wes/workflow-events/{matches[0]['id']}",
        headers=context.headers,
    )
    event = payload.get("data", payload) if isinstance(payload, dict) else payload
    if status != 200 or not isinstance(event, dict):
        return None
    if _field(event, "appId", "app_id") != app_id or _field(event, "eventKey", "event_key") != event_key:
        return None
    return event


def _editable(saved: dict) -> bool:
    steps = saved.get("steps")
    return (
        _field(saved, "triggerType", "trigger_type") in (None, "EVENT", "DATE_BASED")
        and isinstance(_field(saved, "updatedAt", "updated_at"), str)
        and isinstance(_field(saved, "workflowName", "workflow_name"), str)
        and isinstance(_field(saved, "appId", "app_id"), str)
        and isinstance(_field(saved, "eventKey", "event_key"), str)
        and saved.get("status") in {"ACTIVE", "INACTIVE"}
        and isinstance(steps, list) and bool(steps) and len(steps) <= 40
        and all(isinstance(step, dict) and step.get("type") in {"STEP", "GATEWAY"}
                for step in steps)
        and all(isinstance(step.get("tasks"), list) and bool(step["tasks"])
                and all(isinstance(task, dict) and task.get("type") in TASK_GROUPS
                        for task in step["tasks"])
                for step in steps if step["type"] == "STEP")
    )


def _valid_leave_type_options(steps: list[dict], fields: list[dict]) -> bool:
    selected = {
        match.group(1) or match.group(2)
        for step in steps if step.get("type") == "GATEWAY"
        for transition in step.get("transitions", []) if isinstance(transition, dict)
        for match in re.finditer(
            r"\bleave_type\s*(?:==|!=)\s*(?:'([^']*)'|\"([^\"]*)\")",
            str(transition.get("condition") or ""),
        )
    }
    if not selected:
        return True
    options = {
        str(option.get("value"))
        for field in fields if isinstance(field, dict) and field.get("key") == "leave_type"
        for option in ((field.get("ui") or {}).get("options") or [])
        if isinstance(option, dict) and option.get("value")
    }
    return bool(options) and selected <= options


async def run(task_args: dict[str, Any], context: RequestContext, http_client: HttpClient):
    args = task_args if isinstance(task_args, dict) else {}
    action = args.get("action")
    if action not in {"inspect", "propose", "open", "duplicate"}:
        return error_result("workflow_edit_action_invalid")
    if http_client is None:
        return error_result("workflow_service_unavailable")
    try:
        async with http_client.session() as client:
            saved, failure = await _get_saved(args, context, client)
            event = (
                await _get_event(saved, context, client)
                if not failure and action in {"inspect", "propose"} and _editable(saved)
                else None
            )
    except Exception:
        return error_result("workflow_service_unavailable")
    if failure:
        return error_result(failure)
    if action in {"open", "duplicate"}:
        workflow_id = _valid_id(saved.get("id"))
        workflow_name = _field(saved, "workflowName", "workflow_name")
        updated_at = _field(saved, "updatedAt", "updated_at")
        if (
            not workflow_id
            or not isinstance(workflow_name, str)
            or not workflow_name.strip()
            or not isinstance(updated_at, str)
            or not updated_at.strip()
        ):
            return error_result("workflow_detail_incomplete")
        return ok_result({"action": "workflow_setup", "content": {
            "version": 1,
            "mode": action,
            "actionId": str(uuid4()),
            "workflowId": workflow_id,
            "workflowName": workflow_name,
            "baseUpdatedAt": updated_at,
        }})
    if not _editable(saved):
        return error_result("workflow_edit_unsupported_configuration")

    workflow_id = _valid_id(saved["id"])
    updated_at = _field(saved, "updatedAt", "updated_at")
    app_id = _field(saved, "appId", "app_id")
    event_key = _field(saved, "eventKey", "event_key")
    if not event:
        return error_result("workflow_event_unavailable")
    allowed = _field(event, "allowedTaskGroups", "allowed_task_groups") or []
    fields = _field(event, "conditionFields", "condition_fields") or []
    steps = _editor_steps(saved["steps"])
    fields = _camelize(fields)
    trigger_type = _field(saved, "triggerType", "trigger_type") or "EVENT"
    trigger = None
    if trigger_type == "DATE_BASED":
        config = _field(saved, "triggerConfig", "trigger_config")
        trigger = {"type": "DATE_BASED", "config": _camelize(config)}
        event = _camelize(event)
        if not _valid_reminder_trigger(trigger, event, event_key) or not _valid_reminder_steps(steps):
            return error_result("workflow_edit_unsupported_configuration")
    elif any(step.get("triggerTiming") is not None for step in steps):
        return error_result("workflow_edit_unsupported_configuration")
    if not _valid_steps(steps, allowed, fields) or not _valid_leave_type_options(steps, fields):
        return error_result("workflow_edit_unsupported_configuration")
    summary = {
        "workflowId": workflow_id,
        "baseUpdatedAt": updated_at,
        "workflowName": _field(saved, "workflowName", "workflow_name"),
        "description": saved.get("description") or "",
        "appId": app_id,
        "eventKey": event_key,
        "status": saved.get("status"),
        "steps": steps,
        **({"trigger": trigger} if trigger else {}),
    }
    if action == "inspect":
        return ok_result({"configuration": summary,
                          "conditionFields": fields,
                          "allowedTaskGroups": allowed})

    if args.get("base_updated_at") != updated_at:
        return error_result("workflow_changed_since_inspection")
    try:
        steps = json.loads(args.get("steps_json") or "")
    except (TypeError, ValueError):
        return error_result("workflow_steps_invalid_json")
    if not _valid_steps(steps, allowed, fields) or not _valid_leave_type_options(steps, fields):
        return error_result("workflow_steps_invalid")
    if trigger_type == "DATE_BASED" and not _valid_reminder_steps(steps):
        return error_result("workflow_reminder_steps_invalid")
    if trigger_type != "DATE_BASED" and any(step.get("triggerTiming") is not None for step in steps):
        return error_result("workflow_step_timing_unsupported")
    name = str(args.get("name") or "").strip()
    if not name:
        return error_result("workflow_name_required")
    description = args.get("description")
    if not isinstance(description, str):
        return error_result("workflow_description_invalid")
    return ok_result({"action": "workflow_setup", "content": {
        "version": 1,
        "workflowId": workflow_id,
        "baseUpdatedAt": updated_at,
        "workflowName": name,
        "description": description,
        "appId": app_id,
        "eventKey": event_key,
        "status": saved["status"],
        "steps": steps,
        **({"trigger": trigger} if trigger else {}),
    }})
