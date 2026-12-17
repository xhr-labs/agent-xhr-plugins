---
name: get-timeoff-ledger-entries
description: Inspect finite balance ledger history and unlimited leave approval or reversal events for an employee.
side_effect: read
---

# Get Time-Off Ledger Entries

## Intent: get-timeoff-ledger-entries
### User request patterns
- show leave balance history for employee
- view time off balance logs
- why was leave balance deducted?
- inspect accrual transactions
- show unlimited leave usage history

### Retrieval tags
- timeoff
- ledger-entries
- balance-history
- accrual-logs
- balance-audit
- unlimited-usage

### Answer objective
Explain an employee's balance activity or unlimited leave usage without treating unlimited days as a finite balance.

### Instructions
- `employee_id` is required (resolve via employee search if only name is known).
- Run `get_timeoff_ledger_entries.py` to inspect balance transaction logs.
- Supply `time_off_type_id` to include unlimited usage events. Without a type ID, this tool returns only finite ledger entries.
- In `unlimited_usage_events`, `APPROVED` adds used days and `REVERSED` undoes them. Show both events in the activity history; do not interpret either as a balance credit or a remaining balance.
- If `unlimited_usage_error` is present, the finite ledger remains valid but unlimited usage history is unavailable. State that limitation; do not claim there were no unlimited events.

### Required arguments
- `employee_id`: UUID of the employee.

### Optional arguments
- `time_off_type_id`: Filter by specific leave type UUID.

### Execution
```text
python skills/timeoff/get_timeoff_ledger_entries/scripts/get_timeoff_ledger_entries.py --employee-id <UUID> [--time-off-type-id <UUID>]
```
