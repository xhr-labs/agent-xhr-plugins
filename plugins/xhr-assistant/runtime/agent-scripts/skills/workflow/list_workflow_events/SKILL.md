---
name: workflow-list-workflow-events
description: List currently supported workflow triggers and condition fields directly from WES for installed apps.
side_effect: read
---

# List Workflow Events

## Intent: list-workflow-events

### User request patterns
- show workflow triggers supported by my apps
- list events I can use to create a workflow
- check whether time off request created is a supported workflow event
- find condition fields available for a workflow trigger

### Retrieval tags
- workflow
- supported events
- trigger
- condition fields
- WES

### Answer objective
Use WES as the source of truth for currently registered workflow events for installed apps. Show exact app IDs and event keys needed for draft creation, with supported task groups and condition fields.

### Instructions
- Run the read-only script. It first reads installed app IDs, then queries WES workflow events for those apps and the built-in system app.
- Report only events with `status: ACTIVE` as currently usable setup triggers. If an event is inactive, explain that it cannot be used for a new active workflow.
- Use exact `app_id`, `event_key`, `condition_fields`, and `allowed_task_groups` from the response when building a draft. Do not invent event keys, field names, operators, or task types.
- Event registration proves a trigger type is configured in WES; it does not prove that an originating app emitted a particular event.

### Execution
Use `exec` with `path: "skills/workflow/list_workflow_events/scripts/list_workflow_events.py"` and empty `args`.
