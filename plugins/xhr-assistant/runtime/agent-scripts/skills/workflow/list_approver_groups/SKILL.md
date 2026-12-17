---
name: workflow-list-approver-groups
description: List current company groups that can approve Workflow tasks without exposing employee records.
side_effect: read
---

# List Workflow Approver Groups

## Intent: list-approver-groups

### User request patterns
- show groups available as workflow approvers
- find the group for an approval step
- assign my approval steps to company groups
- send a workflow reminder to a company group

### Retrieval tags
- workflow
- approval
- approver
- company groups

### Answer objective
Return exact current WES actor keys and display names for the authenticated company. This tool does not list people or change a workflow.

### Instructions
- Call this read-only tool before assigning a named group to an approval or notification task in a proposed Workflow draft.
- Interpret the user's words in their language and select only a uniquely matching catalog entry. Use its exact `actor_key` in the approval task's `actors` array. If several entries could match, ask which group they mean. Do not infer a group key from a translated title.
- `Direct Line Manager` is request-relative. Use `direct_line_manager_actor_key` only when the user means the requester or subject employee's direct manager; it is not a company group.
- The draft script checks the selected key against a fresh WES catalog before opening the editor. Group membership is resolved later at workflow execution time, so the user still reviews the approval steps before Save.

### Execution
Use `exec` with `path: "skills/workflow/list_approver_groups/scripts/list_approver_groups.py"` and empty `args`.
