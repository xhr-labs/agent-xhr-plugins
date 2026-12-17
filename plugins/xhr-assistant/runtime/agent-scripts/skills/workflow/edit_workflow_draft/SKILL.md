---
name: workflow-edit-workflow-draft
description: Open, duplicate, or prepare changes to a saved Workflow in the platform editor.
frontend_autofill: true
frontend_autofill_tool_name: exec
frontend_autofill_payload_mode: exec_path_args
frontend_autofill_execution_policy: immediate_if_ready
side_effect: read
read_actions: inspect, propose, open, duplicate
---

# Edit Workflow Draft

## Intent: edit-workflow-draft

### User request patterns
- change an existing workflow and let me review it
- update my saved approval workflow
- add a condition or approval level to this workflow
- change the timing or message of a saved reminder workflow
- open this existing workflow in the editor
- clone or duplicate this saved or default workflow for me

### Retrieval tags
- workflow
- edit
- update
- saved-workflow

### Answer objective
Open any saved Workflow in the editor, duplicate one on an explicit request, or propose changes for review.

### Instructions
- For "open", "show in editor", or "view the flow", call `open` with the exact workflow ID from the prior detail result or a unique exact workflow name. This returns a `workflow_setup` action containing the saved ID; the frontend fetches the current workflow and opens its existing editor. System defaults open read-only. Do not say they cannot be opened.
- For "clone", "copy", or "duplicate", call `duplicate` with the exact saved ID or unique exact name. The frontend verifies the source, invokes the existing WES Duplicate action once, and opens the new inactive copy. This operation persists an inactive copy. The script itself makes no write, and its success only means the handoff was prepared; do not claim the copy was created until the editor visibly opens it. Never use `propose` for a system default, and never silently duplicate a workflow when the user only asked to view it.
- `open` and `duplicate` work for any saved workflow returned by the authenticated WES detail API. They do not require its graph to pass the transient draft generator's validation because the existing editor loads the saved graph directly. Resolve ambiguous names before the handoff; do not guess a workflow ID.
- For a proposed edit, resolve the exact saved workflow by ID or exact name and call `inspect` first. If the name is missing or ambiguous, ask for the ID; never guess a matching row. If its graph is unsupported for a proposed edit, explain that the user can view it in the editor or duplicate it for manual editing.
- Use the returned complete configuration as the base. Preserve `workflowId`, `baseUpdatedAt`, `appId`, `eventKey`, status, and every untouched step/task ID and field. Change only the parts the user asked to change. Do not create a new workflow or silently change activation status or trigger. A user requesting a different event or trigger should use the editor manually.
- For a saved date-based reminder, preserve the returned `trigger` exactly. Keep a valid `triggerTiming` on every notification STEP, including unchanged steps. Modify only the requested timing, channel, recipient, or message. Do not turn a saved reminder into an event or scheduled workflow.
- Build the entire resulting `steps` array, not a partial patch. Use the same STEP/GATEWAY shape as `generate_workflow_draft`, including linked targets and unique IDs for new nodes. For named Time Off types, inspect the live event options and use the exact option ID; never invent a UUID. If an option is unavailable, ask for clarification.
- Compare the proposed graph with the inspected graph and explain every changed condition, branch, task, approver, and name. If the saved workflow is active, tell the user that Save updates the active workflow for new executions. Open the editor only when the proposal matches the request. The user can adjust it, Save, or Cancel.
- Call `propose` with the exact `baseUpdatedAt` from `inspect`, the complete revised steps JSON, desired name, and description. A stale version, unsupported graph, or changed workflow must be inspected again; never retry with an invented timestamp.
- Never call a Workflow write API. The script only reads the tenant-scoped saved workflow and returns a `workflow_setup` editor handoff.

### Execution
Open: `exec {"path":"skills/workflow/edit_workflow_draft/scripts/edit_workflow_draft.py","args":{"action":"open","workflow_id":"<exact UUID>"}}` (or use a unique exact `workflow_name`).

Duplicate: `exec {"path":"skills/workflow/edit_workflow_draft/scripts/edit_workflow_draft.py","args":{"action":"duplicate","workflow_id":"<exact UUID>"}}`.

Inspect: `exec {"path":"skills/workflow/edit_workflow_draft/scripts/edit_workflow_draft.py","args":{"action":"inspect","workflow_id":"<exact UUID>"}}` (or use `workflow_name` for an exact name).

Propose: `exec {"path":"skills/workflow/edit_workflow_draft/scripts/edit_workflow_draft.py","args":{"action":"propose","workflow_id":"<inspected UUID>","base_updated_at":"<inspected baseUpdatedAt>","name":"<revised name>","description":"<revised description>","steps_json":"<complete revised JSON array>"}}`.
