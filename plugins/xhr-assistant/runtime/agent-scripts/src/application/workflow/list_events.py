from src.core.models.request_context import RequestContext
from src.core.interfaces.http_client import HttpClient
from src.shared.result import ok_result, error_result
from src.shared.http import request_json


async def run(task_args, context: RequestContext, http_client: HttpClient):
    api_base_url = context.api_base_url
    headers = context.headers

    apps_url = f"{api_base_url}/v1/as/apps/installed/menu"
    events_url = f"{api_base_url}/v1/wes/workflow-events"

    try:
        async with http_client.session() as client:
            apps_status, apps_payload = await request_json(client, "GET", apps_url, headers=headers)
            if apps_status in (401, 403):
                return error_result("You are not authorized to list installed apps.")
            if apps_status >= 400:
                return error_result("Installed-app lookup failed.")

            if isinstance(apps_payload, dict):
                apps_data = apps_payload.get("data") or []
            else:
                apps_data = []

            app_ids = []
            for item in apps_data:
                if isinstance(item, dict):
                    app_id = item.get("id")
                    if app_id:
                        app_ids.append(app_id)

            request_body = {
                "app_ids": ["00000000-0000-0000-0000-000000000000"] + app_ids
            }

            events_status, events_payload = await request_json(
                client, "POST", events_url, json_data=request_body, headers=headers,
            )
    except Exception:
        return error_result("Workflow event service is unavailable.")

    if isinstance(events_payload, list):
        events_data = events_payload
        meta = None
    elif isinstance(events_payload, dict):
        events_data = events_payload.get("data") or []
        meta = events_payload.get("meta")
    else:
        events_data = []
        meta = None

    output_events = []
    for item in events_data:
        if not isinstance(item, dict):
            continue
        output_events.append({
            "event_id": item.get("id"),
            "app_id": item.get("app_id", item.get("appId")),
            "event_key": item.get("event_key", item.get("eventKey")),
            "event_name": item.get("event_name", item.get("eventName")),
            "status": item.get("status"),
            "trigger_type": item.get("trigger_type", item.get("triggerType")),
            "allowed_task_groups": item.get("allowed_task_groups", item.get("allowedTaskGroups")) or [],
            "condition_fields": item.get("condition_fields", item.get("conditionFields")) or [],
        })

    if events_status in (401, 403):
        return error_result("You are not authorized to list workflow events.")
    if events_status < 200 or events_status >= 300:
        return error_result("Workflow events request failed.")

    return ok_result({
        "data": output_events,
        "meta": meta,
        "query": {
            "apps_endpoint": apps_url,
            "events_endpoint": events_url,
            "app_ids": request_body["app_ids"],
        },
    })
