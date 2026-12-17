"""Submit an xHR support ticket the way the app's Contact Support dialog does.

`POST /v1/cm/customer-support/tickets` as multipart: a `ticket` part holding
JSON `{topic, subject, description}` and one `files` part per attachment
(platform-frontend-app `useCreateTicket`). The hosted agent sends the same
request through its internal `sendSupportTicket` tool; the plugin runtime has
only `exec`, so the leaf needs this script.
"""

from __future__ import annotations

import json
from typing import Any

from src.core.interfaces.http_client import HttpClient
from src.core.models.request_context import RequestContext
from src.shared.local_files import AttachmentError, as_list, resolve_local_files
from src.shared.normalize import clean_text
from src.shared.result import error_result, ok_result

TOPICS = ("REPORT_A_PROBLEM", "SUGGEST_A_FEATURE", "SHARE_YOUR_FEEDBACK")
# Same prefix the hosted agent puts on tickets it files.
SUBJECT_PREFIX = "[Support Request] "
# Contact Support dialog: documents and images, 10 MB each.
ALLOWED_TYPES = frozenset({
    "text/plain",
    "application/pdf",
    "application/msword",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "text/html",
    "image/jpeg",
    "image/jpg",
    "image/png",
    "image/gif",
    "image/webp",
})
MAX_FILE_BYTES = 10 * 1024 * 1024
SUPPORTED = "Support tickets accept images (JPG, PNG, GIF, WEBP), PDF, Word, text and HTML files up to 10 MB."


def _normalize_args(task_args: Any) -> dict[str, Any]:
    task_args = task_args if isinstance(task_args, dict) else {}
    topic = clean_text(task_args.get("topic"))
    return {
        "topic": topic.upper().replace("-", "_").replace(" ", "_") if topic else None,
        "subject": clean_text(task_args.get("subject")),
        "description": clean_text(task_args.get("description")),
        "files": as_list(task_args.get("files") or task_args.get("file")),
    }


async def run(task_args: Any, context: RequestContext, http_client: HttpClient) -> dict[str, Any]:
    args = _normalize_args(task_args)
    missing = [name for name in ("topic", "subject", "description") if not args[name]]
    if missing:
        return error_result(f"missing_required_fields: {', '.join(missing)}")
    if args["topic"] not in TOPICS:
        return error_result(f"topic must be one of: {', '.join(TOPICS)}")
    try:
        files = resolve_local_files(
            args["files"], allowed_types=ALLOWED_TYPES, limit_for=lambda _kind: MAX_FILE_BYTES, supported=SUPPORTED
        )
    except AttachmentError as exc:
        return error_result(f"Ticket not submitted: {exc}")

    subject = args["subject"]
    if not subject.startswith(SUBJECT_PREFIX):
        subject = SUBJECT_PREFIX + subject
    ticket = {"topic": args["topic"], "subject": subject, "description": args["description"]}
    parts: list[tuple[str, tuple[str, bytes, str]]] = [
        ("ticket", ("blob", json.dumps(ticket, ensure_ascii=False).encode("utf-8"), "application/json")),
    ]
    parts.extend(("files", (file.name, file.path.read_bytes(), file.content_type)) for file in files)
    # httpx sets the multipart boundary; the JSON content type of the shared headers must not be sent.
    headers = {key: value for key, value in context.headers.items() if key.lower() != "content-type"}

    url = f"{context.api_base_url}/v1/cm/customer-support/tickets"
    async with http_client.session() as client:
        response = await client.post(url, files=parts, headers=headers)
    try:
        body = response.json()
    except Exception:
        body = {}
    if response.status_code < 200 or response.status_code >= 300:
        message = body.get("message") if isinstance(body, dict) else None
        return error_result(f"Ticket not submitted: HTTP {response.status_code} {message or ''}".strip())

    data = body.get("data") if isinstance(body, dict) and isinstance(body.get("data"), dict) else body
    return ok_result({
        "submitted": True,
        "ticket": data,
        "topic": ticket["topic"],
        "subject": ticket["subject"],
        "attachments": [file.name for file in files],
    })
