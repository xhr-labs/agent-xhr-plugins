---
name: documents-list-upcoming-employee-document-expiry
description: Find employee documents expiring soon through a permission-checked Document Service API.
side_effect: read
---

# Upcoming employee document expiry

## Intent: list-upcoming-employee-document-expiry

### User request patterns
- show who has employee documents expiring soon
- find employees with documents due to expire in the next 30 days
- check which employee documents expire within a specified number of days
- check whether a named employee has documents expiring soon
- find whether Alex has documents expiring in the next 30 days

### Retrieval tags
- documents
- employee-documents
- expiry
- expiring-soon
- rebac

### Answer objective
Answer who has employee documents expiring in the requested window using live,
permission-checked results. State the exact date range and identify each
employee, document, and expiry date. Never infer results from workflow reminders
or indexed company-document search.

### Instructions
- Execute this leaf for questions such as "Who has documents that are about to expire soon?".
- For a named person such as "Does Alex have documents that are about to expire
  soon?", first run `skills/employee/search_employees/scripts/search_employees.py`
  with `--name "Alex"`. Use `--employee-id` only when that search returns one
  unambiguous employee. If there are multiple matches, ask the user which
  employee they mean. If there are none, ask for an exact name, email, or ID.
  Do not run an unfiltered expiry lookup as a fallback for a named question.
- Default "soon" to the next 30 calendar days. If the user supplies a number
  of days, pass that number. The API accepts 1 through 365 days.
- The script uses the caller's current authentication and employee/company
  context. Document Service checks the employee `documents` ReBAC data block.
  Do not request a company ID from the model. The optional target employee ID
  must come from the resolved employee search, not from a guessed name.
- If no results are returned and `complete` is true, say no accessible employee
  documents expire in the stated range. Do not say that no company documents
  expire, because the user's permissions may cover only part of the company.
- For a named employee with no results, say no accessible documents for that
  employee expire in the range. Do not assert that the employee has none at all.
- If `complete` is false, report that more results exist and do not claim the
  list is exhaustive. If the API or permission check fails, report the failure
  instead of saying there are no expiring documents.
- A missing employee name may be shown by employee ID. Do not invent a name.
- Do not expose document file URLs or contents.

### Supported arguments
- `days`: 1 to 365; defaults to 30.
- `as_of`: optional ISO date for a user-specified reference date. If omitted,
  Document Service uses its current UTC date.
- `employee_id`: optional UUID from an unambiguous employee-search result;
  narrows the API query after the ReBAC check.

### Execution
Run `python skills/documents/list_upcoming_employee_document_expiry/scripts/list_upcoming_employee_document_expiry.py --days 30`.
For a named employee, first resolve the employee with the employee search leaf,
then run the same command with `--employee-id "<resolved UUID>"`.
