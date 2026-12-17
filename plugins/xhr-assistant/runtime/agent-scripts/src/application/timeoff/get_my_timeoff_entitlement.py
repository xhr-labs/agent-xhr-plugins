from src.core.interfaces.http_client import HttpClient
from src.core.models.request_context import RequestContext
from src.shared.http import format_error, request_json
from src.shared.normalize import clean_text
from src.shared.result import error_result, ok_result


async def run(task_args, context: RequestContext, http_client: HttpClient):
    task_args = task_args if isinstance(task_args, dict) else {}
    type_id = clean_text(task_args.get("time_off_type_id") or task_args.get("timeOffTypeId"))
    if not type_id:
        return error_result("time_off_type_id_required")

    endpoint = f"{context.api_base_url}/v1/to/time-off-entitlements/me/{type_id}"
    async with http_client.session() as client:
        try:
            status_code, payload = await request_json(client, "GET", endpoint, headers=context.headers)
        except Exception as exc:
            return error_result(str(format_error(exc=exc)))
    if status_code >= 400:
        return error_result(str(format_error(payload)))
    data = payload.get("data") if isinstance(payload, dict) and "data" in payload else payload
    if not isinstance(data, dict):
        return error_result("invalid_entitlement_response")
    return ok_result({
        "time_off_type_id": data.get("time_off_type_id", data.get("timeOffTypeId")),
        "policy_id": data.get("policy_id", data.get("policyId")),
        "required_exhausted_time_off_type_id": data.get("required_exhausted_time_off_type_id", data.get("requiredExhaustedTimeOffTypeId")),
        "entitlement_mode": data.get("entitlement_mode", data.get("entitlementMode")),
        "used_days": data.get("used_days", data.get("usedDays")),
        "pending_days": data.get("pending_days", data.get("pendingDays")),
        "remaining_days": data.get("remaining_days", data.get("remainingDays")),
        "balance_year": data.get("balance_year", data.get("balanceYear")),
    })
