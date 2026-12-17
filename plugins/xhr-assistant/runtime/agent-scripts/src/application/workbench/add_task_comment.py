from __future__ import annotations

from typing import Any

from src.core.interfaces.http_client import HttpClient
from src.core.models.request_context import RequestContext
from src.shared.normalize import clean_text, is_uuid
from src.shared.result import error_result, ok_result
from src.shared.workbench import documents as wb_documents


def _normalize_args(task_args: dict[str, Any]) -> dict[str, Any]:
    task_args = task_args if isinstance(task_args, dict) else {}
    return {
        "task_id": clean_text(task_args.get("task_id") or task_args.get("taskId")),
        "content": clean_text(task_args.get("content") or task_args.get("comment") or task_args.get("message")),
        "document_ids": wb_documents.as_list(
            task_args.get("document_ids") or task_args.get("documentIds") or task_args.get("document_id")
        ),
        "files": wb_documents.as_list(task_args.get("files") or task_args.get("file")),
    }


async def run(task_args: Any, context: RequestContext, http_client: HttpClient) -> dict[str, Any]:
    api_base_url = context.api_base_url
    headers = context.headers

    args = _normalize_args(task_args)
    task_id = args["task_id"]
    content = args["content"]
    document_ids = args["document_ids"]

    if not task_id:
        return error_result("task_id is required")
    if not is_uuid(task_id):
        return error_result("task_id must be a valid UUID")
    if not content and not document_ids and not args["files"]:
        return error_result("content, file or document_id must be provided to create a comment")
    invalid_document_ids = [value for value in document_ids if not is_uuid(value)]
    if invalid_document_ids:
        return error_result("document_id must be a UUID: " + ", ".join(invalid_document_ids))
    try:
        # The comment box caps every attachment at the image limit.
        local_files = wb_documents.resolve_local_files(args["files"], max_bytes=wb_documents.MAX_IMAGE_BYTES)
    except wb_documents.AttachmentError as exc:
        return error_result(str(exc))

    url = f"{api_base_url}/v1/pm/task-comments"

    async with http_client.session() as client:
        # Files are uploaded before the comment exists, so a failed upload posts nothing.
        try:
            uploaded = await wb_documents.upload_files(client, api_base_url, headers, local_files)
        except wb_documents.AttachmentError as exc:
            return error_result(f"Comment not posted: {exc}")
        document_ids = document_ids + [document.document_id for document in uploaded]
        payload = {
            "taskId": task_id,
            "task_id": task_id,
            "content": content or "",
            "documentIds": document_ids,
            "document_ids": document_ids,
        }
        response = await client.post(url, json=payload, headers=headers)

    try:
        body = response.json()
    except Exception:
        body = {"message": response.text}

    if response.status_code >= 300:
        return error_result(f"Failed to add task comment: {response.status_code} {str(body)}")

    return ok_result({
        "task_id": task_id,
        "action": "comment_added",
        "attachments": [document.as_dict() for document in uploaded] + [{"document_id": value} for value in args["document_ids"]],
        "data": body.get("data") if isinstance(body, dict) and "data" in body else body,
    })
