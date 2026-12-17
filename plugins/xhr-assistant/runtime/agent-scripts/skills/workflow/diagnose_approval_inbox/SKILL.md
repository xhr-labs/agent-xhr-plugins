---
name: workflow-diagnose-approval-inbox
description: Check why an approved request still appears pending or why the Inbox badge still shows a count.
side_effect: read
---

# Diagnose Approval Inbox

## Intent: diagnose-approval-inbox

### User request patterns
- check why my approved request still appears pending
- debug why my approval flow is stuck after I approved
- find why the Inbox still shows one request after approval
- check whether my approval task completed or another level is waiting

### Retrieval tags
- workflow
- approval
- pending
- stuck
- inbox
- badge

### Answer objective
Compare the current user's live WES approval count, pending tasks, retained approval history, Task Hub count, and unread-update count. Distinguish a still-pending task, a later or parallel approval, and a badge from another Inbox category. Never complete or retry an approval.

### Instructions
- Run the read-only script with an optional originating request `business_key` and/or exact `task_id`. Without either, describe the current user's pending approvals and ask for the specific request or task to trace.
- The sidebar Inbox badge is the sum of pending approvals, Task Hub items, and unread updates. This script reads all three live counts, but lists only the current user's WES approval tasks. If a component count is unavailable, do not infer the full badge source. A server-side sum that differs from the visible badge can be stale client state; do not call it proven without a reload.
- Match task IDs and business keys. An approval in history plus another pending task for the same business key may be a valid later or parallel level. Do not call the flow stuck solely from a visible pending count.
- If a bounded scan reports more pages, absence from its returned tasks is inconclusive. History confirms the task is no longer pending, but its status may reflect a process-level decision variable. Do not infer that approver's exact decision or the originating app's final request state from it alone.
- For the process state and dead-letter jobs, use `skills/workflow/troubleshoot_workflow/SKILL.md` when the exact workflow name or ID and business key are available. If WES completed but Time Off still shows pending, check Time Off's authoritative request state and webhook/outbox delivery through its authorized tools; do not replay approval or mutate status as a diagnostic step.
- Never expose raw response variables, tokens, or error payloads. Never call approval write APIs.

### Execution
Use `exec` with `path: "skills/workflow/diagnose_approval_inbox/scripts/diagnose_approval_inbox.py"` and `args` containing optional `business_key` and/or `task_id`.
