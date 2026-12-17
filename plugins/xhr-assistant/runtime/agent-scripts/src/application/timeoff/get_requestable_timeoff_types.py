from datetime import date

from src.core.interfaces.http_client import HttpClient
from src.core.models.request_context import RequestContext
from src.shared.http import format_error, request_json
from src.shared.normalize import clean_text
from src.shared.result import error_result, ok_result


async def run(task_args, context: RequestContext, http_client: HttpClient):
    task_args = task_args if isinstance(task_args, dict) else {}
    start_date = clean_text(task_args.get("start_date") or task_args.get("startDate"))
    end_date = clean_text(task_args.get("end_date") or task_args.get("endDate"))
    if not start_date or not end_date:
        return error_result("start_date_and_end_date_required")
    try:
        if date.fromisoformat(end_date) < date.fromisoformat(start_date):
            return error_result("invalid_date_range")
    except ValueError:
        return error_result("invalid_date_format: expected YYYY-MM-DD")

    url = f"{context.api_base_url}/v1/to/time-off-types/requestable"
    async with http_client.session() as client:
        try:
            status_code, payload = await request_json(
                client, "GET", url,
                params={"startDate": start_date, "endDate": end_date},
                headers=context.headers,
            )
        except Exception as exc:
            return error_result(str(format_error(exc=exc)))

    if status_code >= 400:
        return error_result(str(format_error(payload)))
    types = payload.get("data") if isinstance(payload, dict) else payload
    if not isinstance(types, list):
        return error_result("requestable_types_response_invalid")
    return ok_result({
        "data": [
            {"time_off_type_id": item.get("id"), "time_off_type_name": item.get("name")}
            for item in types if isinstance(item, dict)
        ],
        "query": {"start_date": start_date, "end_date": end_date},
    })
