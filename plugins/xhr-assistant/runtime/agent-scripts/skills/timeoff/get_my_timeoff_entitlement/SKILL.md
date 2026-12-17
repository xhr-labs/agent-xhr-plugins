---
name: get-my-timeoff-entitlement
description: Check the caller's current entitlement mode and usage for one Time Off type.
side_effect: read
---

# Get My Time Off Entitlement

## Intent: get-my-timeoff-entitlement
### User request patterns
- check whether my leave type is unlimited
- show my unlimited leave usage
- show my remaining days for this leave type
- check which paid leave must be exhausted before I can request this type

### Retrieval tags
- timeoff
- entitlement
- unlimited-leave
- leave-usage

### Answer objective
Explain the caller's current policy entitlement for a selected leave type.

### Instructions
- Resolve the leave type first if only its name is known, then run this read-only tool with its ID.
- This summary is for the caller's current policy. For a future request, inspect effective-dated policies and let the submission API validate the requested range.
- For `UNLIMITED`, report used and pending days as usage, and describe remaining days as unlimited. A null `remaining_days` is expected, not a missing entitlement. Usage is scoped to the effective policy, not a calendar-year balance.
- An unlimited target policy may still depend on a different paid source type. If `required_exhausted_time_off_type_id` is present, resolve its name and use the date-scoped requestable-type lookup before saying the target can be requested.
- For `LIMITED`, report `remaining_days` for `balance_year`. The summary does not supply limited used or pending days; use the balance tool for that detail.
- If the request is rejected or no policy applies, do not infer eligibility from a type existing alone. Check the policy and request rules.

### Required arguments
- `time_off_type_id`: UUID of the leave type.

### Execution
```text
python skills/timeoff/get_my_timeoff_entitlement/scripts/get_my_timeoff_entitlement.py --time-off-type-id <UUID>
```
