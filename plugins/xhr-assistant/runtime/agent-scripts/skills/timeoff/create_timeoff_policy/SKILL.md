---
name: create-timeoff-policy
description: Create a basic finite or unlimited Time Off policy for a leave type, location, and effective date. Use manual setup for advanced unlimited eligibility rules.
side_effect: write
---

# Create Time-Off Policy

## Intent: create-timeoff-policy
### User request patterns
- create leave policy
- set up time off policy
- add 14 days annual leave policy
- create a monthly leave accrual policy
- create an unlimited leave policy
- create unpaid leave after annual leave balance runs out

### Retrieval tags
- timeoff
- create-policy
- policy-setup
- allowance-config
- unlimited-leave
- exhausted-balance

### Answer objective
Create a basic finite or unlimited policy with explicit location and start date. Route advanced finite rules to the full setup flow and advanced unlimited rules to manual Time Off policy setup.

### Instructions
- **Input Verification Rule**:
  - `name` is required.
  - `time_off_type_id` is required (resolve via `get_timeoff_types` if unknown).
  - `entitlement_mode`: `LIMITED` (default) or `UNLIMITED`. This is a policy setting, not a leave-type setting.
  - For `LIMITED`, `allowance` is annual days; multiply a stated monthly amount by 12. `accrual_period` is `MONTHLY` or `YEARLY`.
  - For `UNLIMITED`, do not supply allowance, accrual, carry-over, advance leave, or seniority settings. Approval is still required and usage is still recorded.
  - An optional `required_exhausted_time_off_type_id` gates requests until that different, paid source type's finite requestable balance is exhausted. Resolve and preview the source type; never use the target type as its own prerequisite. The backend validates the source and request eligibility.
  - Unlimited leave has no fixed days or monthly accrual period. If the user asks for both, explain the conflict and confirm which entitlement model they mean before creating.
  - If unlimited leave needs employment-type, eligibility, or other advanced filters, guide the user through the Time Off Policies setup page. Do not call `generate_timeoff_policy.py`, which currently supports finite policies only.
  - Resolve the work location and leave type before creating the policy with the read-only helper `skills/timeoff/generate_timeoff_policy/scripts/get_timeoff_policy_options.py`. Use only an `id` from its `locations`; never pass a company or employee id, and never invent another location script. If more than one active location exists, ask which one applies; do not silently choose one.
  - If `create_timeoff_policy.py` returns `applied_location_not_found` or `applied_location_id_required` with `data.locations`, nothing was created: pick the user's location from that list, or ask when it is not listed.
  - `effective_from` must be explicit. If the user did not provide a date, ask whether the policy should start today or on another date.
- **Mandatory User Confirmation & Turn Boundary**:
  - Before executing `create_timeoff_policy.py`, **ALWAYS** present a preview:
    - **Policy Name**: `<name>`
    - **Leave Type**: `<time_off_type_id>`
    - **Entitlement**: `<LIMITED or UNLIMITED>`
    - **Annual Allowance and Accrual**: `<allowance and period, or not applicable>`
    - **Location and Start Date**: `<location and YYYY-MM-DD>`
    - **Required paid balance to exhaust**: `<source leave type or none>`
  - Ask the user: *"Do you confirm creating this time-off policy?"*.
  - **STOP and wait for explicit user confirmation** in a subsequent turn before executing. **DO NOT execute the script in the same turn as presenting the preview.**

### Required arguments
- `name`: Policy name.
- `time_off_type_id`: UUID of the leave type.
- `applied_location_id`: Work location for the policy.
- `effective_from`: Policy start date in `YYYY-MM-DD`.

### Optional arguments
- `allowance`: Annual allowance days (e.g. `14.0`).
- `accrual_period`: `MONTHLY` or `YEARLY` (default `MONTHLY`).
- `entitlement_mode`: `LIMITED` or `UNLIMITED` (default `LIMITED`).
- `description`: Optional policy description.
- `required_exhausted_time_off_type_id`: Optional paid source leave type ID.

### Execution
```text
python skills/timeoff/create_timeoff_policy/scripts/create_timeoff_policy.py --name "<name>" --time-off-type-id <UUID> --applied-location-id <UUID> --effective-from <YYYY-MM-DD> [--entitlement-mode LIMITED|UNLIMITED] [--required-exhausted-time-off-type-id <UUID>] [--allowance 14.0] [--accrual-period MONTHLY]
```
