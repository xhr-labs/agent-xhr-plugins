---
name: add-task-comment
description: Post a new comment or update message on a Workbench task, optionally attaching files the user attached in chat or already uploaded documents.
side_effect: write
read_only_scripts: check_attachments.py
---

# Add Task Comment

## Intent: add-task-comment
### User request patterns
- add comment to task
- comment on task
- post update on this workbench task
- attach a file to a task comment
- send this screenshot as a comment on the task

### Retrieval tags
- workbench
- task-comment
- comment
- add-comment
- discussion
- attachment

### Instructions
- **Input Verification Rule**:
  - `task_id` is required and must be a valid UUID. If only task name/keyword is provided, run `python skills/workbench/get_tasks/scripts/get_tasks.py --name "<task title or keyword>" --page-number 0` to resolve `task_id`.
  - If task is unspecified, run `python skills/workbench/get_tasks/scripts/get_tasks.py --page-number 0` and ask user to specify the task.
  - `content` (comment text), `file` or `document_id` must be provided.
- **Attachments**: `--file` takes the local path of a file the user gave in this conversation (a path they typed or dropped in, or an attachment listed in the conversation context), exactly as given; repeat it for several files. Never invent, guess or reuse a path from another conversation, and show the user file names, not local paths (a path may appear only in the preview's `Reference:` line). Without such a path, ask the user for the file path. `--document-id` takes the id of a document that is already uploaded. Supported files: images (JPG, PNG, GIF, WEBP, up to 5 MB), PDF, Word, text, Markdown, HTML, Excel and CSV (up to 5 MB). Before the preview, always run `python skills/workbench/add_task_comment/scripts/check_attachments.py --file "<path>" --target comment` (one `--file` per attachment); when `all_accepted` is false, tell the user which file cannot be attached and why, and do not offer to write with it.
- **Mandatory User Confirmation & Turn Boundary**:
  - Before executing `add_task_comment.py`, **ALWAYS** present a preview:
    - **Task**: `<task number & task name>`
    - **Comment Content**: `"<comment text>"`
    - **Attachments**: `<file names>` (when any)
  - Ask the user: *"Do you confirm posting this comment on task '[Task Name]'?"*.
  - **STOP and wait for explicit user confirmation** (e.g. "yes", "confirm", "đồng ý") in a subsequent turn before executing. **DO NOT execute the script in the same turn as presenting the preview.**

### Required arguments
- `task_id`: UUID of the task to comment on.

### Optional arguments
- `content`: Text content of the comment.
- `file`: Local path of a file the user gave in this conversation (can be repeated).
- `document_id`: UUID of an already uploaded document (can be repeated).

### Execution
```text
python skills/workbench/add_task_comment/scripts/add_task_comment.py --task-id <UUID> --content "<comment text>" [--file "<attached file path>"] [--document-id <UUID>]
```
