---
name: support-ticket-submit-support-ticket
description: Submit a support ticket or feature request after collecting required details and explicit confirmation. Use when the user asks to submit a support ticket, report a problem, request a new feature, or send feedback for them.
side_effect: write
---

# Submit support ticket

Use this executable leaf when the user asks to submit a support ticket or feature request.

# Intent Map

## Intent: submit-support-ticket
### User request patterns
- Submit a support ticket for me
- I want to request a new feature
- Send new feature request for me
- Report this bug to xHR support
- Send feedback to the xHR team

### Retrieval tags
- support-ticket
- support
- feature-request
- submit
- confirmation-required

### Answer objective
Handle support-ticket and feature-request submission requests by collecting the required details first, then submitting only after explicit user confirmation.

### Instructions
- This workflow applies only when the user requests to submit a support ticket or feature request.
- You must first ask for the required details: `subject` and `description`.
- If the user already provided one of those fields, only ask for the missing one.
- Derive `topic` from intent; do not ask the user to pick one:
  - `REPORT_A_PROBLEM` when the user reports an issue or asks for help with one.
  - `SUGGEST_A_FEATURE` when the user requests a new feature.
  - `SHARE_YOUR_FEEDBACK` for general feedback.
- Optional attachments: `--file` takes the local path of a file the user gave in this conversation, exactly as given; repeat it per file. Never invent a path, and show the user file names, not local paths. Supported: images (JPG, PNG, GIF, WEBP), PDF, Word, text and HTML, up to 10 MB each.
- Before submitting, show the topic in plain words (Problem report, Feature request, Feedback), the subject, the description and any attachment names.
- You must confirm with the user before submission.
- You must not run the submit command without explicit user confirmation.
- Never submit the ticket automatically.
- Do not invent subject lines, issue descriptions, or success states.
- Do not mention internal tool names in the user-facing reply.

### Required arguments
- `topic` - `REPORT_A_PROBLEM`, `SUGGEST_A_FEATURE` or `SHARE_YOUR_FEEDBACK`.
- `subject` - confirmed subject.
- `description` - confirmed description.

### Optional arguments
- `file` - local path of a file the user gave; repeatable.

### Execution
- After collecting `subject` and `description` and receiving explicit confirmation, run:
  - `python skills/support_ticket/submit_support_ticket/scripts/submit_support_ticket.py --topic <REPORT_A_PROBLEM|SUGGEST_A_FEATURE|SHARE_YOUR_FEEDBACK> --subject "<confirmed subject>" --description "<confirmed description>" [--file "<path>"]`
- Report success only when the result has `submitted: true`.
