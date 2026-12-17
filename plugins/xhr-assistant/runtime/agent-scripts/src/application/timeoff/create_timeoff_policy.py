from datetime import date, datetime, timezone
from src.core.models.request_context import RequestContext
from src.core.interfaces.http_client import HttpClient
from src.shared.normalize import clean_float, clean_text
from src.shared.result import ok_result, error_result
from src.shared.http import format_error, request_json


async def _active_locations(client, api_base_url: str, headers: dict) -> list[dict] | None:
    """Active work locations as {id, name, country}; None when the lookup fails."""
    try:
        status_code, payload = await request_json(client, "GET", f"{api_base_url}/v1/cm/locations/active", headers=headers)
    except Exception:
        return None
    data = payload.get("data") if isinstance(payload, dict) else None
    if status_code != 200 or not isinstance(data, list):
        return None
    locations = []
    for item in data:
        if not isinstance(item, dict) or not clean_text(item.get("id")):
            continue
        country = item.get("country") if isinstance(item.get("country"), dict) else {}
        locations.append({"id": clean_text(item["id"]), "name": clean_text(item.get("name")),
                          "country": clean_text(country.get("name"))})
    return locations


def _location_choice(error: str, locations: list[dict], hint: str) -> dict:
    # executed:false tells agent-service nothing was written, so a corrected
    # retry is not reported as a mixed write result.
    return {**error_result(error), "data": {
        "executed": False,
        "next_step": "clarify_user" if len(locations) > 1 else "resolve_or_clarify",
        "locations": locations, "hint": hint}}


async def run(task_args, context: RequestContext, http_client: HttpClient):
    api_base_url = context.api_base_url
    headers = context.headers

    task_args = task_args if isinstance(task_args, dict) else {}
    name = clean_text(task_args.get("name") or task_args.get("policy_name"))
    if not name:
        return error_result("policy_name_required")

    time_off_type_id = clean_text(task_args.get("time_off_type_id") or task_args.get("timeOffTypeId"))
    if not time_off_type_id:
        return error_result("time_off_type_id_required")
    required_type_id = clean_text(task_args.get("required_exhausted_time_off_type_id") or task_args.get("requiredExhaustedTimeOffTypeId"))
    if required_type_id == time_off_type_id:
        return error_result("prerequisite_cannot_be_same_type")

    entitlement_mode = clean_text(task_args.get("entitlement_mode") or task_args.get("entitlementMode") or "LIMITED").upper()
    if entitlement_mode not in ("LIMITED", "UNLIMITED"):
        return error_result("invalid_entitlement_mode")
    allowance_input = task_args.get("allowance", task_args.get("annual_allowance", task_args.get("annualAllowance")))
    if entitlement_mode == "UNLIMITED" and allowance_input is not None:
        return error_result("unlimited_policy_cannot_have_allowance")
    if entitlement_mode == "UNLIMITED" and any(task_args.get(key) is not None for key in (
        "accrual_period", "accrualPeriod", "accrual_frequency", "accrualFrequency"
    )):
        return error_result("unlimited_policy_cannot_have_accrual")
    allowance = clean_float(allowance_input) or 12.0
    accrual_period = clean_text(task_args.get("accrual_period") or task_args.get("accrualPeriod") or task_args.get("accrual_frequency") or task_args.get("accrualFrequency")) or "MONTHLY"
    if accrual_period not in ("MONTHLY", "YEARLY"):
        accrual_period = "MONTHLY"

    location_id = clean_text(task_args.get("applied_location_id") or task_args.get("appliedLocationId") or task_args.get("location_id"))
    effective_from = clean_text(task_args.get("effective_from") or task_args.get("effectiveFrom") or task_args.get("effective_date"))
    if not effective_from and entitlement_mode == "UNLIMITED":
        return error_result("effective_from_required")
    if not effective_from:
        effective_from = datetime.now(timezone.utc).date().isoformat()
    try:
        effective_from = date.fromisoformat(effective_from).isoformat()
    except ValueError:
        return error_result("effective_from_must_be_yyyy_mm_dd")

    description = clean_text(task_args.get("description"))

    async with http_client.session() as client:
        if entitlement_mode == "UNLIMITED" and not location_id:
            return error_result("applied_location_id_required")
        # Sandbox 2026-10-24: a company id sent as the location reached the
        # write and failed after the user had confirmed. Check the id against
        # the live locations first; never pick one of several silently.
        locations = await _active_locations(client, api_base_url, headers)
        if locations is not None and location_id and location_id not in {item["id"] for item in locations}:
            return _location_choice("applied_location_not_found", locations, (
                "applied_location_id is not an active work location. Use an id from data.locations "
                "(never a company or employee id). If the user's location is not listed, ask which one applies."))
        if not location_id:
            if locations is not None and len(locations) == 1:
                location_id = locations[0]["id"]
            elif locations:
                return _location_choice("applied_location_id_required", locations,
                                        "Several active work locations exist. Ask the user which one this policy applies to.")
            else:
                return error_result("applied_location_id_required")

        body = {
            "name": name,
            "time_off_type_id": time_off_type_id,
            "entitlement_mode": entitlement_mode,
            "applied_location_id": location_id,
            "block_probation_requests": True,
            "effective_from": effective_from,
            "eligibility_rule": {
                "conditions": [],
                "condition_mode": "ALL"
            }
        }
        if required_type_id:
            body["required_exhausted_time_off_type_id"] = required_type_id
        if entitlement_mode == "LIMITED":
            body.update({
                "annual_allowance": allowance,
                "accrual_period": accrual_period,
                "accrual_year_starts_on": "CALENDAR_YEAR",
                "accrual_timing": "START",
                "proration_strategy": "BY_DAYS",
                "rounding_rule": "NONE",
            })
        if description:
            body["description"] = description

        endpoint = f"{api_base_url}/v1/to/time-off-policies"
        try:
            status_code, payload = await request_json(client, "POST", endpoint, json_data=body, headers=headers)
        except Exception as exc:
            return error_result(str(format_error(exc=exc)))

    if status_code >= 400:
        return error_result(str(format_error(payload)))

    return ok_result({
        "status": "CREATED",
        "policy": payload.get("data") if isinstance(payload, dict) else payload,
    })
