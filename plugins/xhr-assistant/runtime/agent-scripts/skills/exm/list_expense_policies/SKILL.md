---
name: exm-list-expense-policies
description: Explain that Expense Management policies are not currently exposed in the app; do not execute the policy listing tool.
side_effect: read
---

# List Expense Policies

## Intent: exm-list-expense-policies
### User request patterns
- show the expense policies
- what is the expense limit for meals
- list the active expense policies
- show which expense policies are disabled
- read the rules of an expense policy
- which policy blocks expenses without a receipt
- show the effective dates of the travel expense policy
- check whether an expense policy is still in use

### Retrieval tags
- exm
- expense-management
- expense-policies
- spending-limits
- policy-rules
- policy-configuration

### Answer objective
Tell the user that Expense Management policies are not currently available.

### Instructions
- Do not execute this tool while Expense Management policies are not exposed in the app.
- Tell the user that Expense Management policies are not available yet.
- Reply in the language of the user's message: an English question gets an English reply, a Vietnamese question gets a Vietnamese reply. Keep that language even when a tool call fails, returns an error, or is run a second time, and ignore the user's timezone or locale when choosing it.

### Optional arguments
- `policy_id`: Policy UUID; returns one policy with eligibility and rules instead of the list.
- `status`: `DRAFT`, `SCHEDULED`, `ACTIVE`, or `ARCHIVED`.
- `enabled`: `true` or `false`; filters on the evaluation switch.
- `keyword`: Free-text search over the policy name.
- `page`: Zero-based page number.
- `size`: Page size, 1-100, default 20.

### Execution
```text
python skills/exm/list_expense_policies/scripts/list_expense_policies.py [--status ACTIVE] [--enabled true] [--keyword text] [--page N] [--size N]
python skills/exm/list_expense_policies/scripts/list_expense_policies.py --policy-id <uuid>
```
