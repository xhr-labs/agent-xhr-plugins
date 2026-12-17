from src.core.interfaces.http_client import HttpClient
from src.core.models.request_context import RequestContext
from src.shared.identity import CURRENT_EMPLOYEE_UNAVAILABLE, authenticated_employee_id
from src.shared.normalize import to_bool
from src.shared.result import error_result, ok_result


async def run(task_args, context: RequestContext, http_client: HttpClient):
    api_base_url = context.api_base_url
    headers = context.headers
    task_args = task_args if isinstance(task_args, dict) else {}
    mine = to_bool(task_args.get("mine"))
    self_id = authenticated_employee_id(context) if mine else None
    if mine and not self_id:
        return error_result(CURRENT_EMPLOYEE_UNAVAILABLE)

    query_params = {
        "depth": 5,
        "includeDeactivated": "false",
        "maxNodes": 1000,
    }
    org_chart_url = f"{api_base_url}/v1/em/employees/org-chart"

    async with http_client.session() as client:
        response = await client.get(org_chart_url, params=query_params, headers=headers)
        try:
            payload = response.json()
        except Exception:
            payload = {}
        finally:
            await response.aclose()

    if isinstance(payload, dict):
        data = payload.get("data")
    else:
        data = None

    if response.status_code < 200 or response.status_code >= 300:
        return error_result(
            f"Org chart request failed: {response.status_code} {str(payload)}",
        )

    if self_id:
        return ok_result({**_self_view(data, self_id), "query": {"endpoint": org_chart_url, **query_params, "mine": True}})

    return ok_result(
        {
            "data": data,
            "query": {
                "endpoint": org_chart_url,
                **query_params,
            },
        }
    )


def _self_view(data, employee_id: str) -> dict:
    """The signed-in employee's place in the org chart: their node, their
    manager and their direct reports, computed from `reporting_to`."""
    nodes = [node for node in (data or {}).get("nodes") or [] if isinstance(node, dict)]
    by_id = {node.get("employee_id"): node for node in nodes}
    me = by_id.get(employee_id)
    reports = [node for node in nodes if node.get("reporting_to") == employee_id]
    meta = (data or {}).get("meta") or {}
    return {
        "employee": me,
        "manager": by_id.get(me.get("reporting_to")) if me else None,
        "direct_reports": reports,
        "direct_report_count": len(reports),
        "employee_in_chart": me is not None,
        "truncated": bool(meta.get("truncated")),
    }
