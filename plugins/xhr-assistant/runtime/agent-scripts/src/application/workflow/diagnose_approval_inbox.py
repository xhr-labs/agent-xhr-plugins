from __future__ import annotations

from src.core.interfaces.http_client import HttpClient
from src.core.models.request_context import RequestContext
from src.shared.http import request_json
from src.shared.result import error_result, ok_result


def _unwrap(payload):
    return payload.get("data") if isinstance(payload, dict) else None


def _task(row: dict) -> dict:
    return {
        "task_id": row.get("id"),
        "business_key": row.get("businessKey", row.get("business_key")),
        "name": row.get("name"),
        "status": row.get("status"),
        "process_instance_id": row.get("processInstanceId", row.get("process_instance_id")),
    }


async def _badge_count(client, url: str, headers: dict, camel: str, snake: str):
    try:
        status, payload = await request_json(client, "GET", url, headers=headers)
    except Exception:
        return None
    data = _unwrap(payload)
    if status != 200 or not isinstance(data, dict):
        return None
    count = data.get(camel, data.get(snake))
    return count if isinstance(count, int) and not isinstance(count, bool) and count >= 0 else None


async def _list_tasks(client, base: str, headers: dict, kind: str, *, limit_pages: int):
    tasks = []
    for page in range(limit_pages):
        status, payload = await request_json(
            client, "GET", f"{base}/{kind}",
            params={"page": page, "size": 100, "sort": "submittedOn,desc"},
            headers=headers,
        )
        if status in (401, 403):
            return "denied", [], False
        rows = _unwrap(payload)
        if status != 200 or not isinstance(rows, list):
            return "unavailable", [], False
        tasks.extend(_task(row) for row in rows if isinstance(row, dict))
        meta = payload.get("meta")
        has_next = meta.get("hasNext", meta.get("has_next")) if isinstance(meta, dict) else None
        if has_next is False:
            return "ok", tasks, True
        if has_next is None:
            return "unavailable", [], False
    return "ok", tasks, False


def _findings(pending_count: int, pending: list[dict], history: list[dict],
              complete_pending: bool, complete_history: bool,
              business_key: str | None, task_id: str | None,
              task_hub_count: int | None, unread_count: int | None) -> list[str]:
    findings = [f"WES reports {pending_count} pending approval task(s) for the current user."]
    if task_hub_count is not None and unread_count is not None:
        findings.append(f"Other live Inbox components: {task_hub_count} pending Task Hub item(s) and {unread_count} unread update(s). The current server-side sum is {pending_count + task_hub_count + unread_count}.")
    else:
        findings.append("Task Hub or unread-update counts could not be verified, so the full Inbox badge source remains unknown.")
    if not business_key and not task_id:
        if pending_count == 0 and task_hub_count is not None and unread_count is not None:
            findings.append("No pending WES approval contributes to the current Inbox badge. Compare the live Task Hub and unread-update counts above with the displayed badge; a mismatch may be stale client state.")
        else:
            findings.append("The Inbox badge combines approvals, Task Hub items, and unread updates; it does not identify a particular approval by itself.")
        if pending_count > 0:
            findings.append("Choose the specific request or task ID to trace whether the reported approval is still pending.")
        return findings

    def matches_pending(row):
        if business_key:
            return row["business_key"] == business_key
        return not task_id or row["task_id"] == task_id

    def matches_history(row):
        return (not business_key or row["business_key"] == business_key) and (not task_id or row["task_id"] == task_id)

    pending_matches = [row for row in pending if matches_pending(row)]
    history_matches = [row for row in history if matches_history(row)]
    if pending_matches:
        if task_id and business_key and all(row["task_id"] != task_id for row in pending_matches):
            if complete_pending:
                findings.append("The specified task is no longer pending, but another task for the same request is pending for the current user. It may be a later or parallel approval level; compare the workflow run before calling it stuck.")
            else:
                findings.append("Another task for the same request is pending in the scanned pages. More pages exist, so whether the specified task is also pending is unconfirmed.")
        else:
            findings.append("A matching approval task is still pending for the current user. It may be another approval level or a separate parallel task; compare task IDs and the workflow run before calling it stuck.")
    elif complete_pending:
        findings.append("No matching pending approval task exists for the current user in WES's complete pending list.")
    else:
        findings.append("The bounded pending-task scan did not find a match; more pages exist, so the result is inconclusive.")
    if history_matches:
        findings.append("A matching task appears in the current user's approval history. Its status may reflect a process-level decision variable, so confirm the exact approval decision from the originating record before attributing it to this task.")
    elif complete_history:
        findings.append("No matching task appears in the current user's retained approval history.")
    else:
        findings.append("The bounded history scan did not find a match; more pages exist, so completion is unconfirmed.")
    if pending_count == 0:
        findings.append("If the Inbox still shows 1, check its Task Hub and unread-update counts or refresh after the approval-count query updates. This WES response does not prove which badge source is responsible.")
    return findings


async def run(task_args, context: RequestContext, http_client: HttpClient):
    args = task_args if isinstance(task_args, dict) else {}
    business_key = str(args.get("business_key") or "").strip() or None
    task_id = str(args.get("task_id") or "").strip() or None
    if any(len(value) > 200 for value in (business_key, task_id) if value):
        return error_result("Business key or task ID is too long.")

    base = f"{context.api_base_url}/v1/wes/workflow-tasks"
    try:
        async with http_client.session() as client:
            status, count_payload = await request_json(
                client, "GET", f"{base}/runtime/count", headers=context.headers,
            )
            if status in (401, 403):
                return error_result("You are not authorized to inspect your approval inbox.")
            count = _unwrap(count_payload)
            if status != 200 or not isinstance(count, dict):
                return error_result("Approval count is unavailable.")
            pending_count = count.get("pendingCount", count.get("pending_count"))
            if isinstance(pending_count, bool) or not isinstance(pending_count, int) or pending_count < 0:
                return error_result("Approval count returned an unexpected response.")

            pending_state, pending, complete_pending = await _list_tasks(
                client, base, context.headers, "runtime", limit_pages=5,
            )
            if pending_state == "denied":
                return error_result("You are not authorized to inspect your approval inbox.")
            if pending_state != "ok":
                return error_result("Pending approval list is unavailable.")

            history, complete_history = [], False
            if business_key or task_id:
                history_state, history, complete_history = await _list_tasks(
                    client, base, context.headers, "history", limit_pages=5,
                )
                if history_state == "denied":
                    return error_result("You are not authorized to inspect your approval history.")
                if history_state != "ok":
                    return error_result("Approval history is unavailable.")
            task_hub_count = await _badge_count(
                client, f"{context.api_base_url}/v1/wes/task-lists/runtime/count",
                context.headers, "pendingCount", "pending_count",
            )
            unread_count = await _badge_count(
                client, f"{context.api_base_url}/v1/notifications/statistics",
                context.headers, "unread", "unread",
            )
    except Exception:
        return error_result("Workflow service is unavailable; approval diagnosis could not be completed.")

    def matches_pending(row):
        if business_key:
            return row["business_key"] == business_key
        return not task_id or row["task_id"] == task_id

    def matches_history(row):
        return (not business_key or row["business_key"] == business_key) and (not task_id or row["task_id"] == task_id)

    return ok_result({
        "current_user_pending_approval_count": pending_count,
        "current_user_pending_task_hub_count": task_hub_count,
        "current_user_unread_update_count": unread_count,
        "server_side_inbox_total": pending_count + task_hub_count + unread_count
            if task_hub_count is not None and unread_count is not None else None,
        "pending_tasks": [row for row in pending if matches_pending(row)][:20],
        "history_tasks": [row for row in history if matches_history(row)][:20],
        "pending_scan_complete": complete_pending,
        "history_scan_complete": complete_history if business_key or task_id else None,
        "findings": _findings(pending_count, pending, history, complete_pending,
                              complete_history, business_key, task_id, task_hub_count, unread_count),
        "scope": "current user's approval, Task Hub, and unread-update counts; only WES approval tasks are listed",
    })
