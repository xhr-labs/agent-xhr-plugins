---
name: timeoff-get-requestable-timeoff-types
description: List leave types the current employee can request for selected dates, including exhausted-balance policy gates.
side_effect: read
---

# Get Requestable Time Off Types

## Intent: get-requestable-timeoff-types
### User request patterns
- show leave types I can request for these dates
- check whether I can request unpaid leave next week
- find leave types available after my paid balance runs out

### Retrieval tags
- timeoff
- requestable-types
- unpaid-leave
- exhausted-balance

### Answer objective
Show the current employee's date-scoped requestable leave types without treating the configured type catalog as an eligibility list.

### Instructions
- Require a start and end date in `YYYY-MM-DD` format.
- Use the returned types for the current employee and requested range. An omitted type is not requestable for that range; do not infer the reason from this list alone.
- A dependent type becomes requestable only after the selected finite paid type's requestable balance is exhausted. Pending requests can reserve that balance. A source with unlimited entitlement is not exhausted.
- The backend rechecks eligibility on submission and approval, so this list is guidance at the time of lookup, not a reservation or guarantee.
- Do not use this caller-only lookup for another employee.

### Required arguments
- `start_date` — start date in `YYYY-MM-DD`.
- `end_date` — end date in `YYYY-MM-DD`.

### Execution
- Script entrypoint: `skills/timeoff/get_requestable_timeoff_types/scripts/get_requestable_timeoff_types.py`
- Use `python skills/timeoff/get_requestable_timeoff_types/scripts/get_requestable_timeoff_types.py --start-date YYYY-MM-DD --end-date YYYY-MM-DD`.
