"""Read-only check of chat attachments against Workbench upload rules, before a preview.

Uses the same validation the write scripts apply, so a file that passes here is
accepted by create_task / update_task / add_task_comment and one that fails is
reported before the user is asked to confirm.
"""

from __future__ import annotations

from typing import Any

from src.core.interfaces.http_client import HttpClient
from src.core.models.request_context import RequestContext
from src.shared.result import error_result, ok_result
from src.shared.workbench import documents as wb_documents

TARGET_LIMITS = {
    # The comment box caps every attachment at the image limit.
    "comment": wb_documents.MAX_IMAGE_BYTES,
    "task": None,
}


async def run(task_args: Any, context: RequestContext, http_client: HttpClient) -> dict[str, Any]:
    task_args = task_args if isinstance(task_args, dict) else {}
    paths = wb_documents.as_list(task_args.get("files") or task_args.get("file"))
    target = str(task_args.get("target") or "task").strip().lower()
    if target not in TARGET_LIMITS:
        return error_result("target must be task or comment")
    if not paths:
        return error_result("file is required: pass --file once per attached file")

    files = []
    for path in paths:
        try:
            file = wb_documents.resolve_local_files([path], max_bytes=TARGET_LIMITS[target])[0]
            files.append({"name": file.name, "content_type": file.content_type, "size": file.size, "ok": True})
        except wb_documents.AttachmentError as exc:
            files.append({"name": path.replace("\\", "/").rsplit("/", 1)[-1], "ok": False, "error": str(exc)})

    rejected = [file for file in files if not file["ok"]]
    return ok_result({
        "target": target,
        "files": files,
        "all_accepted": not rejected,
        "next_action": (
            "Tell the user which files cannot be attached and why, and ask for a supported file or to continue without it. "
            "Do not include rejected files in the preview or the write command."
            if rejected else "All files can be attached. Include their names in the preview."
        ),
    })
