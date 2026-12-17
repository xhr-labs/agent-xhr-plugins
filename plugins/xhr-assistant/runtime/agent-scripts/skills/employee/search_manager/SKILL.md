---
name: employee-search-manager
description: Find an employee's manager by using existing employee lookup flows and reading the returned line_manager field. Use when the user asks who manages someone or asks who their own manager is.
---

# Search manager

Use this executable/orchestration leaf when the user asks who someone's manager is.

# Intent Map

## Intent: search-manager
### User request patterns
- who is the manager of John?
- who is my manager?
- who is my line manager?
- who do I report to?
- who is my direct manager?

### Retrieval tags
- employee
- manager
- line-manager
- reporting-line
- lookup

### Answer objective
Resolve the target employee and return the manager information from the available profile data, using the `line_manager` field as the source of truth.

### Instructions
- This is an orchestration leaf over the employee search; the `line_manager` field of the resolved employee is the source of truth.
- For the current user ("my manager", "who do I report to"), run `python skills/employee/search_employees/scripts/search_employees.py --mine true`. It resolves the signed-in employee from the request identity: never search by a guessed name and never ask the user who they are.
- For another person, run `python skills/employee/search_employees/scripts/search_employees.py --name "<employee name or keyword>"`.
- Do not use `get_my_profile` for manager lookup.
- If multiple employees match a name, ask the user to confirm the intended employee before answering.
- If the resolved employee has no `line_manager`, say that no line manager is recorded.
- Do not invent manager names, IDs, or reporting relationships.
- Do not mention internal tool names in the user-facing reply.

### Execution
- Current user: `python skills/employee/search_employees/scripts/search_employees.py --mine true`
- Another employee: `python skills/employee/search_employees/scripts/search_employees.py --name "<employee name or keyword>"`
