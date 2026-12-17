"""Upload local files as Workbench documents and render them in task descriptions.

Mirrors the Workbench app (appstore-poc project-management `useInitDocumentUpload`):

1. `POST /v1/pm/documents/uploads/init` opens an upload session; the response
   carries the document id and signed chunk URLs.
2. Each chunk is `PUT` to its signed URL (no API credentials, file content type).
3. `POST /v1/pm/documents/uploads/complete` closes the session; the service then
   records a pending document that a task or comment links through `documentIds`.

The task UI lists a task's files from file/image nodes in its description HTML
and sends their ids back on every description save, so a document linked to a
task without a node is invisible and is unlinked by the next description edit.
"""

from __future__ import annotations

import html
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from src.shared.http import FetchJsonError, fetch_json
# AttachmentError and as_list are re-exported for the Workbench use cases.
from src.shared.local_files import AttachmentError, LocalFile, as_list  # noqa: F401
from src.shared.local_files import resolve_local_files as _resolve_local_files

# Upload limits and types of the Workbench app (platform-frontend-app sdk constants).
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_FILE_BYTES = 10 * 1024 * 1024
IMAGE_TYPES = frozenset({"image/jpeg", "image/jpg", "image/png", "image/gif", "image/webp"})
DOCUMENT_TYPES = frozenset({
    "text/plain",
    "application/pdf",
    "application/msword",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "text/html",
    "text/markdown",
    "application/vnd.ms-excel",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "text/csv",
    "application/csv",
    "application/x-csv",
    "text/comma-separated-values",
})
ALLOWED_TYPES = IMAGE_TYPES | DOCUMENT_TYPES
SUPPORTED = "Workbench accepts images (JPG, PNG, GIF, WEBP), PDF, Word, text, Markdown, HTML, Excel and CSV files."


@dataclass(frozen=True)
class WorkbenchDocument:
    document_id: str
    name: str
    content_type: str
    size: int
    signed_url: str | None = None

    @property
    def is_image(self) -> bool:
        return self.content_type in IMAGE_TYPES

    def as_dict(self) -> dict[str, Any]:
        return {
            "document_id": self.document_id,
            "name": self.name,
            "content_type": self.content_type,
            "size": self.size,
        }


def resolve_local_files(raw_paths: Any, *, max_bytes: int | None = None) -> list[LocalFile]:
    """Validate attachment paths against Workbench types and limits.

    `max_bytes` caps every file (comments); otherwise images and other files
    take the app's separate limits.
    """
    def limit_for(kind: str) -> int:
        return max_bytes or (MAX_IMAGE_BYTES if kind in IMAGE_TYPES else MAX_FILE_BYTES)

    return _resolve_local_files(raw_paths, allowed_types=ALLOWED_TYPES, limit_for=limit_for, supported=SUPPORTED)


def _data(payload: Any) -> dict[str, Any]:
    data = payload.get("data") if isinstance(payload, dict) and "data" in payload else payload
    return data if isinstance(data, dict) else {}


def _chunks(session: dict[str, Any], size: int) -> list[tuple[str, int, int]]:
    """(url, start, end) byte ranges of the session's chunks, in chunk order."""
    raw = session.get("chunks") or []
    ordered = sorted(
        (chunk for chunk in raw if isinstance(chunk, dict)),
        key=lambda chunk: int(chunk.get("chunk_number") or chunk.get("chunkNumber") or 0),
    )
    ranges: list[tuple[str, int, int]] = []
    start = 0
    for chunk in ordered:
        url = chunk.get("upload_url") or chunk.get("uploadUrl")
        length = int(chunk.get("chunk_size") or chunk.get("chunkSize") or 0)
        if not url or length <= 0:
            raise AttachmentError("the upload session returned an invalid chunk")
        ranges.append((url, start, min(start + length, size)))
        start += length
    if not ranges or start < size:
        raise AttachmentError("the upload session does not cover the whole file")
    return ranges


async def _upload_one(client, api_base_url: str, headers: dict[str, str], file: LocalFile) -> WorkbenchDocument:
    base = f"{api_base_url}/v1/pm/documents/uploads"
    session = _data(await fetch_json(client, f"{base}/init", method="POST", headers=headers, json={
        "feed_to_ai": False,
        "document": {"name": file.name},
        "file_info": {"file_name": file.name, "content_type": file.content_type, "file_size": file.size},
    }))
    session_id = session.get("id")
    document_id = session.get("document_id") or session.get("documentId")
    if not session_id or not document_id:
        raise AttachmentError("the upload session has no id")

    content = file.path.read_bytes()
    for url, start, end in _chunks(session, len(content)):
        # Signed storage URLs authenticate themselves; API credentials must not be sent there.
        response = await client.put(url, content=content[start:end], headers={"Content-Type": file.content_type})
        try:
            if response.status_code >= 300:
                raise AttachmentError(f"storage rejected a chunk with HTTP {response.status_code}")
        finally:
            await response.aclose()

    completed = _data(await fetch_json(client, f"{base}/complete", method="POST", headers=headers, json={
        "upload_session_id": session_id,
    }))
    return WorkbenchDocument(
        document_id=str(completed.get("document_id") or completed.get("documentId") or document_id),
        name=file.name,
        content_type=file.content_type,
        size=file.size,
        signed_url=completed.get("signed_url") or completed.get("signedUrl") or session.get("signed_url"),
    )


async def upload_files(client, api_base_url: str, headers: dict[str, str], files: list[LocalFile]) -> list[WorkbenchDocument]:
    """Upload every file or raise AttachmentError naming the one that failed."""
    uploaded: list[WorkbenchDocument] = []
    for file in files:
        try:
            uploaded.append(await _upload_one(client, api_base_url, headers, file))
        except FetchJsonError as exc:
            raise AttachmentError(f"Uploading {file.name} failed: {exc}") from exc
        except AttachmentError as exc:
            raise AttachmentError(f"Uploading {file.name} failed: {exc}") from exc
    return uploaded


def document_from_dto(dto: dict[str, Any]) -> WorkbenchDocument | None:
    """A document record (task `documents`, `GET /documents/{id}`) as a WorkbenchDocument."""
    document_id = dto.get("id") or dto.get("document_id")
    if not document_id:
        return None
    name = dto.get("name") or dto.get("file_name") or str(document_id)
    return WorkbenchDocument(
        document_id=str(document_id),
        name=str(name),
        content_type=str(dto.get("content_type") or "application/octet-stream"),
        size=int(dto.get("file_size") or 0),
        signed_url=dto.get("signed_url"),
    )


async def fetch_documents(client, api_base_url: str, headers: dict[str, str], document_ids: list[str]) -> list[WorkbenchDocument]:
    """Already-uploaded documents by id, with the metadata a description node needs."""
    documents: list[WorkbenchDocument] = []
    for document_id in document_ids:
        try:
            payload = await fetch_json(client, f"{api_base_url}/v1/pm/documents/{document_id}", headers=headers)
        except FetchJsonError as exc:
            raise AttachmentError(f"Document {document_id} could not be read: {exc}") from exc
        document = document_from_dto(_data(payload))
        if document is None:
            raise AttachmentError(f"Document {document_id} was not found")
        documents.append(document)
    return documents


async def prepare_documents(
    client,
    api_base_url: str,
    headers: dict[str, str],
    files: list[LocalFile],
    document_ids: list[str],
) -> list[WorkbenchDocument]:
    """Existing documents by id, then uploaded files; raises before any write if one fails."""
    documents = await fetch_documents(client, api_base_url, headers, document_ids)
    return documents + await upload_files(client, api_base_url, headers, files)


def _attr(value: Any) -> str:
    return html.escape(str(value), quote=True)


def attachment_node(document: WorkbenchDocument) -> str:
    """The description node the Workbench editor renders for an uploaded file."""
    common = (
        f'data-id="{_attr(document.document_id)}" data-file-name="{_attr(document.name)}" '
        f'data-content-type="{_attr(document.content_type)}"'
    )
    if document.is_image and document.signed_url:
        return f'<img src="{_attr(document.signed_url)}" alt="{_attr(document.name)}" {common}>'
    return f'<div data-type="file" {common} data-file-size="{document.size}"></div>'


def _as_html(description: str) -> str:
    stripped = description.strip()
    if stripped.startswith("<") and stripped.endswith(">"):
        return stripped
    paragraphs = [part.strip() for part in stripped.split("\n\n") if part.strip()]
    return "".join(
        "<p>" + "<br>".join(html.escape(line) for line in paragraph.splitlines()) + "</p>"
        for paragraph in paragraphs
    )


def description_with_attachments(description: str | None, documents: list[WorkbenchDocument]) -> str | None:
    """Append a node for each document the description does not show yet.

    Plain text becomes paragraphs, since the description is editor HTML.
    """
    if not documents:
        return description
    body = _as_html(description) if description and description.strip() else ""
    missing = [document for document in documents if f'data-id="{_attr(document.document_id)}"' not in body]
    return body + "".join(attachment_node(document) for document in missing)


def merge_documents(*groups: list[WorkbenchDocument]) -> list[WorkbenchDocument]:
    """Documents in order, each id once."""
    seen: set[str] = set()
    merged: list[WorkbenchDocument] = []
    for group in groups:
        for document in group:
            if document.document_id not in seen:
                seen.add(document.document_id)
                merged.append(document)
    return merged


def task_link(api_base_url: str, project_id: Any, task_id: Any) -> str | None:
    """Workbench task URL, as the app's "Copy task link" builds it.

    The app is served from the API host's `app.` sibling (api.x-hr.co ->
    app.x-hr.co); other hosts give no link rather than a guessed one.
    """
    if not project_id or not task_id:
        return None
    parts = urlsplit(api_base_url or "")
    if not parts.hostname or not parts.hostname.startswith("api."):
        return None
    host = "app." + parts.hostname[len("api."):]
    return f"{parts.scheme or 'https'}://{host}/apps/wb/spaces/{project_id}?taskId={task_id}"
