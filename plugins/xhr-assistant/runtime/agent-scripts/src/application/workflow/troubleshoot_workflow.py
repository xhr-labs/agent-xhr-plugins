from __future__ import annotations

from uuid import UUID

from src.core.interfaces.http_client import HttpClient
from src.core.models.request_context import RequestContext
from src.shared.http import request_json
from src.shared.result import error_result, ok_result


def _field(item: dict, camel: str, snake: str):
    return item.get(camel, item.get(snake))


def _findings(snapshot: dict, business_key: str | None) -> list[str]:
    findings = []
    status = snapshot.get("status")
    if status == "INACTIVE":
        findings.append("This saved workflow is inactive. New events will not start it until it is activated.")
    elif status != "ACTIVE":
        findings.append("Workflow is not active; new events will not start it.")
    if snapshot.get("trigger_type") == "EVENT":
        if snapshot.get("event_status") is None:
            findings.append("The registered trigger event was not found. Check its app and event key.")
        elif snapshot["event_status"] != "ACTIVE":
            findings.append("The registered trigger event is not active.")
        else:
            findings.append("The registered trigger event is active.")
    if not snapshot.get("has_active_version"):
        if status == "INACTIVE":
            findings.append("No active version is selected while this workflow is inactive. That does not mean saving failed.")
        else:
            findings.append("No active version is selected; this workflow cannot run until one is deployed.")
    elif not snapshot.get("has_process_definition"):
        findings.append("The active version has no deployed process definition.")

    run = snapshot.get("run")
    if business_key and run is None:
        findings.append("No retained execution matched this workflow and business key. The trigger outcome is unknown from this evidence.")
    elif run:
        status = run.get("status")
        if status == "FAILED_JOB":
            findings.append("This execution has a dead-letter job and needs operational investigation.")
        elif status == "RUNNING":
            names = run.get("active_task_names") or []
            findings.append("Execution is waiting at: " + ", ".join(names) if names else "Execution is running with no active user task in this snapshot.")
        elif status == "COMPLETED":
            findings.append("Workflow execution completed. Check the downstream app if the expected outcome is missing.")
        elif status == "CANCELED":
            findings.append("Workflow execution was canceled.")
    return findings or ["No configuration or execution problem is visible in this snapshot."]


def _configuration(payload: dict) -> dict:
    steps = payload.get("steps")
    if not isinstance(steps, list):
        return {"steps": [], "available": False, "scope": "current"}
    summaries = []
    for step in steps[:40]:
        if not isinstance(step, dict):
            continue
        tasks = step.get("tasks")
        transitions = step.get("transitions")
        summaries.append({
            "id": step.get("id"),
            "type": step.get("type"),
            "label": step.get("label"),
            "target_step_id": _field(step, "targetStepId", "target_step_id"),
            "tasks": [{"type": task.get("type"), "label": task.get("label")}
                      for task in tasks if isinstance(task, dict)] if isinstance(tasks, list) else [],
            "transitions": [{"label": transition.get("label"),
                             "condition": transition.get("condition"),
                             "target_step_id": _field(transition, "targetStepId", "target_step_id")}
                            for transition in transitions if isinstance(transition, dict)]
                           if isinstance(transitions, list) else [],
        })
    return {"steps": summaries, "available": True, "scope": "current"}


async def run(task_args, context: RequestContext, http_client: HttpClient):
    args = task_args if isinstance(task_args, dict) else {}
    workflow_id = str(args.get("workflow_id") or "").strip()
    workflow_name = str(args.get("workflow_name") or "").strip()
    business_key = str(args.get("business_key") or "").strip() or None
    if not workflow_id and not workflow_name:
        return error_result("Provide workflow_id or workflow_name.")
    if business_key and len(business_key) > 200:
        return error_result("Business key is too long.")
    if workflow_id:
        try:
            workflow_id = str(UUID(workflow_id))
        except ValueError:
            return error_result("workflow_id must be a UUID.")

    base = f"{context.api_base_url}/v1/wes/workflows"
    try:
        async with http_client.session() as client:
            if not workflow_id:
                rows = []
                has_next = True
                for page in range(20):
                    status, payload = await request_json(
                        client, "GET", base,
                        params={"searchTerm.contains": workflow_name, "size": 100, "page": page},
                        headers=context.headers,
                    )
                    if status in (401, 403):
                        return error_result("You are not authorized to list workflows.")
                    if status >= 400 or not isinstance(payload, dict):
                        return error_result("Workflow lookup failed.")
                    page_rows = payload.get("data")
                    if not isinstance(page_rows, list):
                        return error_result("Workflow lookup returned an unexpected response.")
                    rows.extend(page_rows)
                    meta = payload.get("meta")
                    has_next = bool(_field(meta, "hasNext", "has_next")) if isinstance(meta, dict) else False
                    if not has_next:
                        break
                exact = [row for row in rows if isinstance(row, dict)
                         and str(_field(row, "workflowName", "workflow_name") or "").casefold() == workflow_name.casefold()]
                if len(exact) != 1 or has_next:
                    candidates = [{"workflow_id": row.get("id"), "workflow_name": _field(row, "workflowName", "workflow_name")}
                                  for row in rows if isinstance(row, dict)][:20]
                    return ok_result({"resolution": "ambiguous" if exact or candidates else "not_found",
                                      "candidates": candidates,
                                      "next_action": "Choose an exact workflow ID." if candidates else "Check the workflow name."})
                workflow_id = str(exact[0].get("id"))
                try:
                    workflow_id = str(UUID(workflow_id))
                except ValueError:
                    return error_result("Workflow lookup returned an invalid ID.")

            params = {"businessKey": business_key} if business_key else None
            status, payload = await request_json(
                client, "GET", f"{base}/{workflow_id}/diagnostics",
                params=params, headers=context.headers,
            )
            detail_status, detail_payload = None, None
            if status == 200:
                try:
                    detail_status, detail_payload = await request_json(
                        client, "GET", f"{base}/{workflow_id}", headers=context.headers,
                    )
                except Exception:
                    pass
    except Exception:
        return error_result("Workflow service is unavailable; diagnosis could not be completed.")
    if status in (401, 403):
        return error_result("You are not authorized to diagnose this workflow.")
    if status == 404:
        return error_result("Workflow was not found in your company.")
    if status >= 400 or not isinstance(payload, dict):
        return error_result("Workflow diagnosis failed.")
    if isinstance(payload.get("data"), dict):
        payload = payload["data"]
    if isinstance(detail_payload, dict) and isinstance(detail_payload.get("data"), dict):
        detail_payload = detail_payload["data"]
    resolved_id = _field(payload, "workflowId", "workflow_id")
    if str(resolved_id).lower() != workflow_id or not isinstance(payload.get("status"), str):
        return error_result("Workflow diagnosis returned an unexpected response.")

    run_payload = _field(payload, "run", "run")
    run = None
    if isinstance(run_payload, dict):
        run = {
            "process_instance_id": _field(run_payload, "processInstanceId", "process_instance_id"),
            "status": run_payload.get("status"),
            "active_task_names": _field(run_payload, "activeTaskNames", "active_task_names") or [],
            "dead_letter_job_count": _field(run_payload, "deadLetterJobCount", "dead_letter_job_count"),
        }
    snapshot = {
        "workflow_id": resolved_id,
        "workflow_name": _field(payload, "workflowName", "workflow_name"),
        "status": payload.get("status"),
        "trigger_type": _field(payload, "triggerType", "trigger_type"),
        "event_key": _field(payload, "eventKey", "event_key"),
        "event_status": _field(payload, "eventStatus", "event_status"),
        "has_active_version": _field(payload, "hasActiveVersion", "has_active_version"),
        "has_process_definition": _field(payload, "hasProcessDefinition", "has_process_definition"),
        "run": run,
    }
    configuration = _configuration(detail_payload) if detail_status == 200 and isinstance(detail_payload, dict) else {"steps": [], "available": False, "scope": "current"}
    findings = _findings(snapshot, business_key)
    if not configuration["available"]:
        findings.append("Workflow graph could not be inspected from this response.")
    elif run is not None:
        findings.append("This graph is current configuration; the matched execution may have used an earlier version.")
    return ok_result({"snapshot": snapshot, "configuration": configuration, "findings": findings})
