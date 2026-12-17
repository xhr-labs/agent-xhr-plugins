---
name: update-task
description: Update an existing Workbench task's title, description, status, priority, assignee, reporter, dates, sprint, or story points, or attach files to its description.
side_effect: write
read_only_scripts: check_attachments.py
---

# Update Task

## Intent: update-task
### User request patterns
- update task
- change task status to In Progress / Done
- reassign task to an employee
- change task priority or due date
- update task description or story points
- attach a file to an existing task

### Retrieval tags
- workbench
- update-task
- task-status
- assignee
- priority
- due-date
- edit-task
- attachment

### Instructions
- **Input Verification Rule**:
  - `task_id` is required and must be a valid UUID. If only task number/name is known, run `python skills/workbench/get_tasks/scripts/get_tasks.py --name "<task title or keyword>" --page-number 0` to resolve `task_id`.
  - If the user did not specify which task to update, run `python skills/workbench/get_tasks/scripts/get_tasks.py --page-number 0` and ask the user to clarify.
  - At least one field to update must be provided.
- **Mandatory User Confirmation & Turn Boundary**:
  - Before executing `update_task.py`, **ALWAYS** present a clear preview of the planned changes:
    - **Task**: `<task number & task name>`
    - **Proposed Changes**: `<list of updated fields and their new values>`
  - Ask the user: *"Do you confirm updating task '[Task Name]' with these changes?"*.
  - **STOP and wait for explicit user confirmation** (e.g. "yes", "confirm", "đồng ý") in a subsequent turn before executing. **DO NOT execute the script in the same turn as presenting the preview.**
- `priority` must be one of `Low`, `Medium`, `High`, `Urgent`.
- **Status changes**: prefer `--status-name "<name>"` (for example `--status-name "In Progress"`); the script resolves the correct task-status UUID itself. When passing `--status-id`, use only ids whose `status_key` starts with `status.task.` (from `get_tasks.available_statuses` or `get_task_status_meta.task_statuses`) — the workspace also has PROJECT statuses that reuse the same display names (two different "In Progress" ids can exist) and the task API rejects them with "Status change is not allowed by the task workflow".
- `assignee_id` / `reporter_id` must be valid employee UUIDs (or aliases `--assignee` / `--reporter`).
- **Attachments**: `--file` takes the local path of a file the user gave in this conversation (a path they typed or dropped in, or an attachment listed in the conversation context), exactly as given; repeat it for several files. Never invent, guess or reuse a path from another conversation, and show the user file names, not local paths (a path may appear only in the preview's `Reference:` line). Without such a path, ask the user for the file path. `--document-id` takes the id of a document that is already uploaded. Supported files: images (JPG, PNG, GIF, WEBP, up to 5 MB), PDF, Word, text, Markdown, HTML, Excel and CSV (up to 10 MB). Before the preview, always run `python skills/workbench/update_task/scripts/check_attachments.py --file "<path>"` (one `--file` per attachment); when `all_accepted` is false, tell the user which file cannot be attached and why, and do not offer to write with it.
- Attaching keeps the task's current attachments and adds the new files at the end of the description; list the file names in the preview.

### Required arguments
- `task_id`: UUID of the task to update.

### Optional arguments
- `task_name`: New task title/name.
- `description`: New task description text.
- `status_id`: UUID of the target task status (must be a `status.task.*` status).
- `status_name`: Display name of the target task status (e.g. `In Progress`); the script resolves the UUID and fails clearly when the name is unknown or ambiguous.
- `priority`: Priority level (`Low`, `Medium`, `High`, `Urgent`).
- `assignee_id`: UUID of the assigned employee (or empty string to unassign).
- `reporter_id`: UUID of the reporter employee.
- `start_date`: Start date (`YYYY-MM-DD`).
- `due_date`: Due date (`YYYY-MM-DD`).
- `project_id`: UUID of project (if moving project).
- `sprint_id`: UUID of sprint (or empty string to move to backlog).
- `story_point`: Story points integer.
- `file`: Local path of a file the user gave in this conversation to add to the task (can be repeated).
- `document_id`: UUID of an already uploaded document to add to the task (can be repeated).

### Execution
```text
python skills/workbench/update_task/scripts/update_task.py --task-id <UUID> [--task-name "<name>"] [--status-name "<task status name>"] [--status-id <UUID>] [--priority <Low|Medium|High|Urgent>] [--assignee-id <UUID>] [--due-date <YYYY-MM-DD>] [--file "<attached file path>"] [--document-id <UUID>]
```
