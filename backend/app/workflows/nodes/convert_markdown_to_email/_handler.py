"""`convert.markdown_to_email`: Markdown - a rich text cell, an agent's answer - as an email body.

A mail client cannot read an image at a console address: a table image needs the
reader's session, and a document picture (`picture:<id>`) is no address at all.
Each such image is read as the run's principal - under the table's grants or the
knowledge base's, as the console would - and travels inside the message as an
inline attachment its HTML names by `cid:`. Any other image address is left as
it is written.

The output is in the shape Microsoft Graph takes a message in, so `body` and
`attachments` bind straight into an Outlook send or draft.
"""

import base64
import re
from typing import Annotated
from uuid import UUID

from markdown_it import MarkdownIt
from markdown_it.token import Token
from pydantic import BaseModel, ConfigDict, Field, JsonValue

from app.core.exceptions import NotFoundError
from app.core.permissions import AuthContext
from app.db.session import get_worker_db_context
from app.services.rag_document import RAGDocumentService
from app.services.virtual_tables.facade import VirtualTableService
from app.services.workflow_execution import context
from app.workflows.contracts.results import Completed, Failed, NodeResult, WorkflowError

MAX_MARKDOWN_CHARS = 200_000
# Graph refuses a request over 4 MB; base64 makes the bytes a third larger.
MAX_INLINE_BYTES = 3 * 1024 * 1024

_UUID = r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}"
_TABLE_IMAGE = re.compile(rf"^/api/tables/(?P<table>{_UUID})/media/(?P<media>{_UUID})(?:\?.*)?$")
_PICTURE = re.compile(rf"^picture:(?P<id>{_UUID})$")
_EXTENSIONS = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/webp": "webp"}
_MARKDOWN = MarkdownIt("commonmark", {"html": False, "linkify": False}).enable("table")


class ConvertMarkdownToEmailInput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    markdown: Annotated[str, Field(max_length=MAX_MARKDOWN_CHARS)]


class ConvertMarkdownToEmailOutput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    html: str = Field(description="The body as HTML, its images named by `cid:`")
    body: dict[str, JsonValue] = Field(description="The body as Microsoft Graph takes it")
    attachments: list[dict[str, JsonValue]] = Field(
        description="Each image as a Microsoft Graph inline file attachment"
    )


class _ImageNotFound(Exception):
    def __init__(self, address: str) -> None:
        super().__init__(address)
        self.address = address


async def _read(
    tables: VirtualTableService,
    documents: RAGDocumentService,
    auth: AuthContext,
    address: str,
) -> tuple[bytes, str] | None:
    """The image an address names and its media type, `None` for an address left as it is."""
    try:
        if found := _TABLE_IMAGE.match(address):
            media = await tables.read_image(auth, UUID(found["table"]), UUID(found["media"]))
            return media.data, media.mime_type
        if found := _PICTURE.match(address):
            return await documents.readable_picture(auth, UUID(found["id"]))
    except NotFoundError:
        raise _ImageNotFound(address) from None
    return None


def _images(tokens: list[Token]) -> list[Token]:
    return [
        child
        for token in tokens
        if token.type == "inline"
        for child in token.children or ()
        if child.type == "image"
    ]


async def handle(config: BaseModel | None, node_input: BaseModel | None) -> NodeResult:
    if not isinstance(node_input, ConvertMarkdownToEmailInput):
        return Failed(
            error=WorkflowError(code="EMAIL_NOT_CONFIGURED", message="This step has no text")
        )
    tokens = _MARKDOWN.parse(node_input.markdown)
    attachments: list[dict[str, JsonValue]] = []
    named: dict[str, str] = {}
    total = 0
    auth = context.current().auth
    try:
        async with get_worker_db_context() as db:
            tables, documents = VirtualTableService(db), RAGDocumentService(db)
            for image in _images(tokens):
                address = str(image.attrGet("src") or "")
                if address in named:
                    image.attrSet("src", f"cid:{named[address]}")
                    continue
                read = await _read(tables, documents, auth, address)
                if read is None:
                    continue
                data, mime = read
                total += len(data)
                if total > MAX_INLINE_BYTES:
                    return Failed(
                        error=WorkflowError(
                            code="EMAIL_IMAGES_TOO_LARGE",
                            message="The images add up to more than 3 MiB, more than one "
                            "message carries",
                            details={"max_bytes": MAX_INLINE_BYTES},
                        )
                    )
                content_id = f"image{len(attachments) + 1}"
                named[address] = content_id
                image.attrSet("src", f"cid:{content_id}")
                attachments.append(
                    {
                        "@odata.type": "#microsoft.graph.fileAttachment",
                        "name": f"{content_id}.{_EXTENSIONS.get(mime, 'img')}",
                        "contentType": mime,
                        "contentBytes": base64.b64encode(data).decode("ascii"),
                        "contentId": content_id,
                        "isInline": True,
                    }
                )
    except _ImageNotFound as missing:
        return Failed(
            error=WorkflowError(
                code="EMAIL_IMAGE_NOT_FOUND",
                message="An image in the text is not one this workflow can read",
                details={"address": missing.address},
            )
        )
    html = _MARKDOWN.renderer.render(tokens, _MARKDOWN.options, {})
    return Completed[ConvertMarkdownToEmailOutput](
        output=ConvertMarkdownToEmailOutput(
            html=html,
            body={"contentType": "HTML", "content": html},
            attachments=attachments,
        )
    )
