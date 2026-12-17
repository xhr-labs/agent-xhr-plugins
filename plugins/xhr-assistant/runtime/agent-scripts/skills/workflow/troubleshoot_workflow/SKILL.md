---
name: workflow-troubleshoot-workflow
description: Check a saved workflow's trigger, deployment, and specific execution; explain why it may not be working.
side_effect: read
---

# Troubleshoot Workflow

## Intent: troubleshoot-workflow

### User request patterns
- check why my workflow is not working
- debug this workflow and its approval tasks
- find why a time off request did not start the workflow
- check whether a workflow is active or waiting for an approver

### Retrieval tags
- workflow
- troubleshoot
- debug
- trigger
- execution
- approval

### Answer objective
Give an evidence-based diagnosis of a saved workflow and, when supplied, one business-key execution. Distinguish configuration problems from an unknown trigger outcome. Never modify the workflow or execution.

### Instructions
- Ask for a workflow ID or exact workflow name if neither is available. A business key (such as the originating request ID) is needed to inspect a particular run.
- Run the read-only script with an exact workflow ID when available. For a name, the script resolves only one exact match; ask the user to choose an ID if results are ambiguous.
- Explain the findings and the evidence behind each. The sanitized graph summary is explicitly current configuration; it may differ from the version used by a past execution. Use it to explain current conditions, branches, and task order, but never assert which branch a past run took from this graph or its current task alone. If the run is absent, do not claim the event was never sent or that the workflow failed; WES has no matching retained execution for this workflow and business key.
- A running execution with active tasks is waiting on those tasks. A dead-letter job is evidence of a failed asynchronous job, but this endpoint does not expose the exception or prove its root cause.
- A workflow returned by WES is saved. An inactive workflow with no active version must never be described as an unsuccessful save. Treat event registration, graph availability, and deployment as separate checks: an unavailable graph does not make a reported active event unknown. State the exact status evidence before explaining likely impact.
- If no issue is visible, state the limits of the snapshot and ask for a specific business key, time, and expected result. Never claim end-to-end success from configuration health alone.
- Do not expose raw error payloads, credentials, or private task data outside the authorized conversation. Do not call workflow write APIs while troubleshooting.

### Execution
Use `exec` with `path: "skills/workflow/troubleshoot_workflow/scripts/troubleshoot_workflow.py"` and `args` containing `workflow_id` or `workflow_name`, plus optional `business_key`.
