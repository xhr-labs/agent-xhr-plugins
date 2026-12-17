---
name: workflow-list-reminders
description: List saved date-based reminder workflows and inspect one reminder's full configuration in WES.
side_effect: read
read_actions: list, detail
---

# List Reminders

## Intent: list-reminders

### User request patterns
- show which reminders are available in my company
- list my configured reminder workflows
- show me the details of that reminder
- check when a saved document expiry reminder runs and who receives it

### Retrieval tags
- workflow
- saved reminders
- date-based
- notification timing
- WES

### Answer objective
Read the company's saved date-based workflows from WES, then explain a selected reminder's status, trigger date and timezone, step timing, notification channels, recipients and messages.

### Instructions
- Run `list` for questions about existing or configured reminders. Include both ACTIVE and INACTIVE workflows, and clearly label their status. An inactive reminder is configured but does not run.
- Run `detail` using the exact ID from the list or a unique exact name. For "that reminder", use the unambiguous reminder identified in the conversation. If there are multiple candidates, ask which one the user means; never guess.
- Read the full returned `steps` in graph order. Explain every notification's timing, channel, recipient, subject and content when present. Do not invent missing values or claim an email/in-app notification was delivered.
- A request for reminder types that can be created, rather than saved reminders, belongs to `list_workflow_events` and its DATE_BASED events.
- The script only calls WES GET endpoints using the current user's headers. It never saves, activates or edits a workflow.
- If lookup fails or pagination is incomplete, report the error rather than claiming a complete list.

### Execution
List: `exec {"path":"skills/workflow/list_reminders/scripts/list_reminders.py","args":{"action":"list"}}`.

Detail: `exec {"path":"skills/workflow/list_reminders/scripts/list_reminders.py","args":{"action":"detail","workflow_id":"<exact UUID>"}}` (or use `workflow_name` for a unique exact name).
