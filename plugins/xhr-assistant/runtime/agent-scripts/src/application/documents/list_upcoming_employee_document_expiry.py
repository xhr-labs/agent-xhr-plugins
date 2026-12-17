"""Read upcoming employee document expiry from Document Service."""

from datetime import date
from uuid import UUID

from src.core.interfaces.http_client import HttpClient
from src.core.models.request_context import RequestContext
from src.core.models.types import Header
from src.shared.normalize import clean_text
from src.shared.result import error_result, ok_result


def _request_header(request_headers, name):
    if not isinstance(request_headers, dict):
        return None
    normalized_headers = {
        str(key).lower(): value for key, value in request_headers.items() if key is not None
    }
    return clean_text(normalized_headers.get(name.value))


def _arguments(task_args):
    args = task_args if isinstance(task_args, dict) else {}
    try:
        days = int(args["days"]) if "days" in args else 30
    except (TypeError, ValueError):
        raise ValueError("days must be an integer from 1 to 365")
    if days < 1 or days > 365:
        raise ValueError("days must be an integer from 1 to 365")
    as_of = clean_text(args.get("as_of"))
    if as_of:
        try:
            as_of = date.fromisoformat(as_of).isoformat()
        except ValueError:
            raise ValueError("as_of must be an ISO date")
    employee_id = None
    if "employee_id" in args:
        employee_id = clean_text(args["employee_id"])
        if not employee_id:
            raise ValueError("employee_id must be a UUID resolved from employee search")
        try:
            employee_id = str(UUID(employee_id))
        except ValueError:
            raise ValueError("employee_id must be a UUID resolved from employee search")
    return days, as_of, employee_id


async def run(task_args, context: RequestContext, http_client: HttpClient):
    try:
        days, as_of, target_employee_id = _arguments(task_args)
    except ValueError as exception:
        return error_result(str(exception))

    company_id = _request_header(context.request_headers, Header.X_COMPANY_ID)
    employee_id = _request_header(context.request_headers, Header.X_EMPLOYEE_ID)
    if not company_id or not employee_id:
        return error_result("Missing company or employee authentication context")

    headers = dict(context.headers)
    headers["Xhr-Company-Id"] = company_id
    headers["Xhr-Employee-Id"] = employee_id
    params = {"days": days, "page": 0, "size": 100}
    if as_of:
        params["asOf"] = as_of
    if target_employee_id:
        params["employeeId"] = target_employee_id

    endpoint = f"{context.api_base_url}/v1/dm/documents/employee/upcoming-expiry"
    documents = []
    window = None
    complete = False
    async with http_client.session() as client:
        for page in range(10):
            params["page"] = page
            response = await client.get(endpoint, params=params, headers=headers)
            if response.status_code < 200 or response.status_code >= 300:
                return error_result(f"Document expiry lookup failed: HTTP {response.status_code}")
            try:
                body = response.json()
            except Exception:
                return error_result("Invalid document expiry response")
            payload = body.get("data", body) if isinstance(body, dict) else None
            if (
                not isinstance(payload, dict)
                or not isinstance(payload.get("documents"), list)
                or not isinstance(payload.get("hasNext"), bool)
                or not isinstance(payload.get("asOf"), str)
                or not isinstance(payload.get("through"), str)
            ):
                return error_result("Invalid document expiry response")
            if window is None:
                window = {"asOf": payload.get("asOf"), "through": payload.get("through")}
            documents.extend(payload["documents"])
            if not payload.get("hasNext"):
                complete = True
                break

    return ok_result({
        "documents": documents,
        "documentsCount": len(documents),
        "window": window,
        "complete": complete,
        "employeeId": target_employee_id,
    })
