from src.core.models.request_context import RequestContext
from src.core.interfaces.http_client import HttpClient
from src.shared.normalize import clean_text
from src.shared.result import ok_result, error_result
from src.shared.http import format_error, request_json


async def run(task_args, context: RequestContext, http_client: HttpClient):
    api_base_url = context.api_base_url
    headers = context.headers

    task_args = task_args if isinstance(task_args, dict) else {}
    time_off_type_id = clean_text(task_args.get("time_off_type_id") or task_args.get("timeOffTypeId"))

    endpoint = f"{api_base_url}/v1/to/time-off-policies"
    query_params = {}
    if time_off_type_id:
        query_params["timeOffTypeId.equals"] = time_off_type_id

    async with http_client.session() as client:
        try:
            status_code, payload = await request_json(client, "GET", endpoint, params=query_params, headers=headers)
        except Exception as exc:
            return error_result(str(format_error(exc=exc)))

    if status_code >= 400:
        return error_result(str(format_error(payload)))

    policies = payload.get("data") if isinstance(payload, dict) else payload
    if not isinstance(policies, list):
        policies = []

    formatted = []
    for p in policies:
        if not isinstance(p, dict):
            continue
        ttype = p.get("time_off_type") if isinstance(p.get("time_off_type"), dict) else {}
        formatted.append({
            "policy_id": p.get("id"),
            "name": p.get("name"),
            "time_off_type_id": ttype.get("id") or p.get("time_off_type_id"),
            "time_off_type_name": ttype.get("name") or p.get("time_off_type_name"),
            "required_exhausted_time_off_type_id": p.get("required_exhausted_time_off_type_id", p.get("requiredExhaustedTimeOffTypeId")),
            "entitlement_mode": p.get("entitlement_mode") or p.get("entitlementMode") or "LIMITED",
            "allowance": p.get("annual_allowance", p.get("annualAllowance", p.get("allowance"))),
            "accrual_period": p.get("accrual_period") or p.get("accrualPeriod") or p.get("accrual_frequency"),
            "accrual_frequency": p.get("accrual_frequency") or p.get("accrualFrequency") or p.get("accrual_period") or p.get("accrualPeriod"),
            "status": p.get("status"),
            "is_active": p.get("is_active", p.get("status") == "ACTIVE" if p.get("status") else True),
            "effective_from": p.get("effective_from") or p.get("effectiveFrom") or p.get("effective_date"),
            "effective_to": p.get("effective_to") or p.get("effectiveTo"),
            "effective_date": p.get("effective_date") or p.get("effective_from") or p.get("effectiveFrom"),
            "applied_location": p.get("applied_location") or p.get("appliedLocation"),
            "employment_type_id": p.get("employment_type_id") or p.get("employmentTypeId"),
            "eligibility_rule": p.get("eligibility_rule") or p.get("eligibilityRule"),
            "block_probation_requests": p.get("block_probation_requests", p.get("blockProbationRequests")),
        })

    return ok_result({
        "policies_count": len(formatted),
        "policies": formatted,
        "query": query_params,
    })
