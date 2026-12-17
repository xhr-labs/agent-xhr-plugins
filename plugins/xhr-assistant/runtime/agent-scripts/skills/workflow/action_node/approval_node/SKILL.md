---
name: workflow-action-approval-node
description: Leaf guide for building an approval STEP node with an APPROVAL_TASK.
---

# Approval Node Template

Build a `STEP` node containing one `APPROVAL_TASK`.

## Required STEP fields
- `id`: `node_step_<6 lowercase hex chars>`
- `type`: `STEP`
- `label`: string
- `stepExecutionMode`: `SERIAL`
- `tasks`: one `APPROVAL_TASK`
- `targetStepId`: next node id or `end`

## APPROVAL_TASK fields
- `id`: `<step_id>_action_<uuid_with_underscores>`
- `type`: `APPROVAL_TASK`
- `actors`: requested approvers only
- `executionMode`: `PARALLEL` or `SERIAL` when approvers are set
- `completionMode`: `ANY` or `ALL` when approvers are set

## Helper dependencies
- Actors are concrete employee IDs. A role name such as `MANAGER` is not an actor ID in the editor payload.
- If the user provides an approver name, resolve that employee id with the employee search skill.

## Decision mapping
- All approvers must approve -> `PARALLEL` + `ALL`
- Any approver can decide -> `PARALLEL` + `ANY`
- One after another -> `SERIAL` + `ALL`
