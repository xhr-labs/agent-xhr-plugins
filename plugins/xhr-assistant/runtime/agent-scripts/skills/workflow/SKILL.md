---
name: workflow
description: Workflow domain index for workflow building, date-based automation, Approval Hub, Task Hub, form tasks, document-expiry automation, and workflow FAQ leaves.
---

# Workflow Skill Tree

Use this file to choose the correct workflow skill tree leaf skill.

## Navigation contract
- This file is a parent/index node only.
- Read one of the child `SKILL.md` entrypoints below to continue.
- Do not execute this directory as a script skill.
- For a user prompt that asks to create or draft a workflow for review in the editor, read `skills/workflow/generate_workflow_draft/SKILL.md` directly. Its event and actor lookup, approval, automatic approval, reminder, and exclusive gateway instructions are self-contained. For setup, execute the lookup scripts from that leaf's instructions without reading the separate `list_workflow_events` or `list_approver_groups` guides; those guides are for standalone listing requests. Do not read `generate_steps` or `action_node` for approval, automatic approval, or gateway nodes.
- For a prompt to set up date-based reminders, use `skills/workflow/generate_workflow_draft/SKILL.md`; its reminder trigger and timed notification instructions produce an editor draft.
- A request is a Workflow request only when it asks to create, draft, change, open, list or explain a workflow, approval, reminder or automated notification. A request that belongs to another X-HR domain is not a Workflow request, even when it arrives from the Workflow builder and whatever its form: a how-to question ("how to add new employee"), a data lookup ("how many leave days do I have left?") or an action ("submit a leave request for tomorrow"). Do not read the draft leaf or call any Workflow script for it; handle it in that domain from the root catalog. A Workflow request that names another domain's event or data, such as an approval workflow for time-off requests, remains a Workflow request.
- Start a new natural-language workflow request at the draft leaf even when the event or steps are still missing. That leaf owns clarification and the eventual editor handoff. Use the legacy `create_workflow` submission leaf only when a complete final payload is already prepared and the user explicitly asks to submit it.
- For a prompt asking which saved reminders are available, or for the details of a particular saved reminder, use `skills/workflow/list_reminders/SKILL.md`. For reminder types the user could create, use the workflow event catalog instead.
- A reminder handoff requires a draft-script `exec` call with structured `path` and `args`, exact event identifiers, the whole `request_intent_english`, and preferably a complete `reminder_plan_json`. The draft leaf declares the compact plan and legacy `trigger_json` plus `steps_json` alternatives. Objects and valid serialized JSON are supported; do not mix alternatives. Command strings cannot safely carry conditional expressions. Report success only after `workflow_setup` is returned.
- For a follow-up asking to assign approvers or revise an unsaved workflow already open in the editor, use `skills/workflow/generate_workflow_draft/SKILL.md`. Rebuild a complete replacement draft from the prior request and follow-up only when the full graph is known; a step label is not an approver assignment. Do not route an unsaved draft to the saved-workflow edit skill.
- For a prompt to change a saved workflow, read `skills/workflow/edit_workflow_draft/SKILL.md` directly. Inspect the exact saved workflow before proposing a complete revised graph for editor review.
- For a prompt to open any existing saved workflow, including a default system workflow, or to clone one, read `skills/workflow/edit_workflow_draft/SKILL.md`. The open action uses the existing editor; the clone action uses the platform's existing Duplicate operation and opens the inactive copy.
- For named approval or notification recipient groups in any language, use the live WES actor catalog before generating a draft. The draft leaf gives the exact lookup script call, so a setup request needs no separate group guide read. Interpret the user's words; pass exact actor keys, not translated group names, to every matching task in the draft.
- For a conditional sequence of human approvals with automatic approval on the other branch, use the draft leaf's `approval_plan_json` call. The script constructs graph IDs and links from the condition and ordered live actor keys.
- If a setup detail cannot be resolved uniquely from the request and live catalogs, follow the draft leaf's clarification guidance: ask one focused question in the user's language and offer a copyable prompt with known details preserved. Do not generate a guessed draft.
- For a non-English workflow request, also pass `request_intent_english` to the draft script: a faithful English rendering of every condition, branch, approval level, reminder timing, and channel. Keep exact event and group names. The script validates that intent against the graph; show the interpretation to the user for review.

## Child entrypoints
- `skills/workflow/action_node/SKILL.md`
- `skills/workflow/approval_hub_help/SKILL.md`
- `skills/workflow/create_workflow/SKILL.md` — Submit an already prepared final payload after explicit confirmation; not for describing a new draft.
- `skills/workflow/create_workflow_help/SKILL.md`
- `skills/workflow/date_based_workflow_help/SKILL.md`
- `skills/workflow/diagnose_approval_inbox/SKILL.md`
- `skills/workflow/delete_default_workflow_help/SKILL.md`
- `skills/workflow/document_expiry_workflow_help/SKILL.md`
- `skills/workflow/generate_steps/SKILL.md`
- `skills/workflow/generate_workflow_draft/SKILL.md` — Create a workflow or draft from a description; notify by email or in-app before, on or after a document expiry date; require approval from an approver group; clarify missing event or steps and open an inactive editor draft.
- `skills/workflow/edit_workflow_draft/SKILL.md`
- `skills/workflow/list_workflow_events/SKILL.md`
- `skills/workflow/list_reminders/SKILL.md`
- `skills/workflow/list_approver_groups/SKILL.md`
- `skills/workflow/modify_default_workflow_help/SKILL.md`
- `skills/workflow/task_hub_help/SKILL.md`
- `skills/workflow/trigger_node/SKILL.md`
- `skills/workflow/troubleshoot_workflow/SKILL.md`
- `skills/workflow/what_is_default_workflow_help/SKILL.md`
- `skills/workflow/workflow_form_tasks_help/SKILL.md`
- `skills/workflow/workflow_overview_help/SKILL.md`
- `skills/workflow/workflow_step_timing_help/SKILL.md`
