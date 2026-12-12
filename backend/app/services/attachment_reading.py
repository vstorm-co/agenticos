"""Who reads the text out of a document attached to a chat, and when (#3986).

A PDF, an office document, a spreadsheet or an email has text only once something
reads it, and what reads it decides what the model sees. The built-in reader
(PyMuPDF and the format readers in `file_upload`) trusts a PDF's text layer, so a
scan, a two-column paper or a PDF with a broken `ToUnicode` map comes out garbled.
So an organization chooses its reader, and an agent may choose another in its spec:

- `builtin`: the built-in readers, at upload, as it always was.
- `connection`: a `document_parser` service connection - a Docling Serve, a vision
  model or a Markdown server - read in the background (`READ_CHAT_FILE`), because a
  vision model may take minutes over fifty pages and an upload must not wait for it.
  A format the connection does not take (an `.msg`, a spreadsheet for a vision model)
  is read by the built-in reader: routing by format, as a collection does with `.txt`.
- `none`: nothing reads it. The file is the file, for an agent with a workspace to
  read with its own tools.

A file records which reader its text is about (`read_by`), so a file sent to an agent
that reads differently is read again for that agent rather than shown the other
reader's text. Plain text, pictures and archives read the same whichever reader is
chosen, so their `read_by` stays null.

An agent that reads originals itself - a workspace whose runtime carries `lit`, or
one whose spec says so - gets the file and its path, and nothing is read again for
it by the built-in reader: a file left unread stays unread, and the agent opens it
with its own tools. A connection reader's text is still worth having there, as a
file beside the original, so the turn waits for it.
"""

import logging
import mimetypes
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Literal
from uuid import UUID, uuid4

import anyio
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.spec import AgentSpec
from app.core.config import settings
from app.core.exceptions import AppException, BadRequestError
from app.core.permissions import AuthContext
from app.db.models.chat_file import ChatFile
from app.db.models.organization import Organization
from app.db.models.service_connection import ServiceConnectionKind
from app.repositories import (
    chat_file_repo,
    conversation_repo,
    organization_repo,
    service_connection_repo,
)
from app.services import rate_limit
from app.services.background_jobs import enqueue
from app.services.file_storage import get_file_storage
from app.services.rag.config import PARSER_FORMATS
from app.worker.jobs import READ_CHAT_FILE, ReadChatFile

logger = logging.getLogger(__name__)

ReaderKind = Literal["builtin", "connection", "none"]
ReadStatus = Literal["ready", "pending", "failed", "unread"]

READER_DEPENDENT = frozenset({"pdf", "docx", "spreadsheet", "document", "presentation", "email"})
"""File types whose text depends on what reads them. Everything else - plain text,
pictures, archives - reads the same whichever reader is chosen."""

BUILTIN = "builtin"
NONE = "none"
_CONNECTION_PREFIX = "connection:"

WAIT_POLL_SECONDS = 1.5
"""How often a turn waiting on a background read looks again."""

MAX_ERROR_CHARS = 500


_KINDS: dict[str, ReaderKind] = {"builtin": "builtin", "connection": "connection", "none": "none"}


def reader_kind(value: str) -> ReaderKind:
    """A stored reader kind as its type: the column is CHECK-constrained to these three."""
    return _KINDS[value]


@dataclass(frozen=True)
class AttachmentReader:
    """What reads a chat attachment's text: the built-in reader, a connection, or nothing."""

    kind: ReaderKind
    connection_id: UUID | None = None

    @property
    def key(self) -> str:
        """What `chat_files.read_by` records for this reader."""
        if self.kind == "connection":
            return f"{_CONNECTION_PREFIX}{self.connection_id}"
        return self.kind

    @classmethod
    def builtin(cls) -> AttachmentReader:
        return cls(kind="builtin")


def organization_reader(org: Organization | None) -> AttachmentReader:
    """The reader an organization chose, the built-in one where there is no organization."""
    if org is None or org.attachment_reader == BUILTIN:
        return AttachmentReader.builtin()
    if org.attachment_reader == NONE:
        return AttachmentReader(kind="none")
    return AttachmentReader(kind="connection", connection_id=org.attachment_reader_connection_id)


def chosen_reader(
    organization: AttachmentReader, kind: ReaderKind | None, connection_id: UUID | None
) -> AttachmentReader:
    """The agent's own choice where it made one (`kind` set), the organization's otherwise."""
    if kind is None:
        return organization
    return AttachmentReader(
        kind=kind, connection_id=connection_id if kind == "connection" else None
    )


def spec_reader(organization: AttachmentReader, spec: AgentSpec) -> AttachmentReader:
    """The reader an agent's spec chose, the organization's where it chose none."""
    override = spec.attachment_reader
    if override is None:
        return organization
    return chosen_reader(organization, override.kind, override.connection_id)


@dataclass(frozen=True)
class ReadView:
    """What a turn knows of one file's text once its reader has been asked."""

    parsed_content: str | None
    status: ReadStatus
    error: str | None
    read_by: str | None


_STATUSES: dict[str, ReadStatus] = {
    "ready": "ready",
    "pending": "pending",
    "failed": "failed",
    "unread": "unread",
}


def view_of(chat_file: ChatFile) -> ReadView:
    return ReadView(
        parsed_content=chat_file.parsed_content,
        status=_STATUSES[chat_file.read_status],
        error=chat_file.read_error,
        read_by=chat_file.read_by,
    )


def _suffix(filename: str, mime_type: str) -> str:
    """The file's format as an extension: its name's, else its stored MIME type's.

    The upload resolved and checked the MIME type, so a PDF named `scan` is a PDF;
    routing by the name alone sends it past the connection (Codex on #3991).
    """
    return PurePosixPath(filename.lower()).suffix or (
        mimetypes.guess_extension(mime_type, strict=False) or ""
    )


def _safe_error(exc: BaseException) -> str:
    """Our own refusal whole; anything else by what kind of thing failed, never its text."""
    if isinstance(exc, AppException):
        return exc.message[:MAX_ERROR_CHARS]
    return "The document parser could not read this file."


class AttachmentReadingService:
    """Sets a chat file's reader, reads it where that is quick, and waits where it is not."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def organization_reader(self, organization_id: UUID | None) -> AttachmentReader:
        if organization_id is None:
            return AttachmentReader.builtin()
        return organization_reader(await organization_repo.get_by_id(self.db, organization_id))

    async def reader_for(
        self, ctx: AuthContext, agent_id: UUID | None, *, draft: bool = False
    ) -> AttachmentReader:
        """The reader for a file attached in `ctx`'s organization, to `agent_id` if named.

        An agent the caller may not run is refused as the run would refuse it, so an
        upload cannot be used to learn another agent's configuration. With `draft`,
        the file is for the Builder's test panel, which runs the draft: it is read the
        way the draft reads, by somebody who may edit it, published or not.
        """
        organization = await self.organization_reader(ctx.organization_id)
        if agent_id is None:
            return organization
        from app.services.agent_registry import AgentRegistryService

        registry = AgentRegistryService(self.db)
        if not draft:
            _, spec, _ = await registry.get_runnable_spec(ctx, agent_id)
            return spec_reader(organization, spec)
        # A draft is not checked as it is saved, so a connection it newly names is
        # checked here, as publishing it would be (Codex on #3991).
        _, spec = await registry.get_draft_spec(ctx, agent_id)
        reader = spec_reader(organization, spec)
        named = spec.attachment_reader
        if named is not None and named.connection_id is not None:
            connection = await service_connection_repo.get_visible(
                self.db, named.connection_id, organization_id=ctx.organization_id
            )
            refusal = (
                None
                if connection is None
                else await registry.keyed_reader_refusal(ctx, agent_id, connection)
            )
            if refusal is not None:
                raise BadRequestError(
                    message=refusal, details={"connection_id": str(named.connection_id)}
                )
        return reader

    async def for_file(
        self, chat_file: ChatFile, reader: AttachmentReader, organization_id: UUID | None
    ) -> AttachmentReader:
        """The reader that actually reads this file: a connection only for the formats it takes.

        A format the connection's provider does not read goes to the built-in reader,
        as a collection routes a `.txt` past its parser. A connection that is gone or
        not a document parser is kept, so the read fails by name rather than quietly
        becoming PyMuPDF's.
        """
        if reader.kind != "connection" or reader.connection_id is None:
            return reader
        row = await service_connection_repo.get_visible(
            self.db, reader.connection_id, organization_id=organization_id
        )
        if row is None or row.kind != ServiceConnectionKind.DOCUMENT_PARSER.value:
            return reader
        formats = PARSER_FORMATS.get(row.provider, set())
        suffix = _suffix(chat_file.filename, chat_file.mime_type)
        return reader if suffix in formats else AttachmentReader.builtin()

    async def begin(
        self,
        chat_file: ChatFile,
        reader: AttachmentReader,
        *,
        organization_id: UUID | None,
        data: bytes | None = None,
    ) -> ChatFile:
        """Set `chat_file` to be read by `reader`, reading it now where that is quick.

        The built-in reader reads it here; `none` leaves it unread; a connection is
        queued in this transaction, so the job commits with the row it reads.
        """
        if chat_file.file_type not in READER_DEPENDENT:
            return chat_file
        actual = await self.for_file(chat_file, reader, organization_id)
        if actual.kind == "none":
            return await chat_file_repo.start_reading(
                self.db, db_file=chat_file, read_by=NONE, read_status="unread", parsed_content=None
            )
        if actual.kind == "builtin":
            text = await self._read_builtin(chat_file, data)
            return await chat_file_repo.start_reading(
                self.db,
                db_file=chat_file,
                read_by=BUILTIN,
                read_status="ready",
                parsed_content=text,
            )
        if actual.connection_id is None or organization_id is None:
            return await chat_file_repo.start_reading(
                self.db,
                db_file=chat_file,
                read_by=actual.key,
                read_status="failed",
                parsed_content=None,
                read_error=(
                    "Attachments here are read by a document parser connection that has been "
                    "deleted. Choose another under the organization's or the agent's settings."
                ),
            )
        refusal = await _read_refusal(organization_id, chat_file.user_id)
        if refusal is not None:
            return await chat_file_repo.start_reading(
                self.db,
                db_file=chat_file,
                read_by=actual.key,
                read_status="failed",
                parsed_content=None,
                read_error=refusal,
            )
        read_id = uuid4()
        row = await chat_file_repo.start_reading(
            self.db,
            db_file=chat_file,
            read_by=actual.key,
            read_status="pending",
            parsed_content=None,
            read_id=read_id,
        )
        # Not deduplicated: an earlier read of the file is fenced off by `read_id`, and
        # one dropped here in its favour would leave the row waiting on nothing.
        await enqueue(
            self.db,
            READ_CHAT_FILE,
            ReadChatFile(
                file_id=row.id,
                organization_id=organization_id,
                read_by=actual.key,
                read_id=read_id,
            ),
            organization_id=organization_id,
        )
        return row

    async def _read_builtin(self, chat_file: ChatFile, data: bytes | None) -> str | None:
        from app.services.file_upload import DocumentText

        if data is None:
            data = await get_file_storage().load(chat_file.storage_path)
        return await DocumentText().parse_content(
            data, chat_file.file_type, chat_file.mime_type, chat_file.filename
        )


def needs_reading(view: ReadView, chat_file: ChatFile, actual: AttachmentReader) -> bool:
    """Whether a turn must (re)start this file's read.

    It must when the text is about another reader, and when this reader failed: a
    parser that was down may be up, and the person sending another message about the
    file is the retry. A row from before readers were recorded (`read_by` null) was
    read by the built-in reader, so it is current for that one.
    """
    if chat_file.file_type not in READER_DEPENDENT:
        return False
    current = view.read_by or BUILTIN
    return current != actual.key or view.status == "failed"


async def read_for_turn(
    files: Sequence[ChatFile],
    *,
    organization_id: UUID | None,
    reader: AttachmentReader,
    reads_originals: bool,
) -> dict[UUID, ReadView]:
    """Each file's text as this turn's agent reads it, waiting for a background read.

    A file already read by this agent's reader is taken as it is, without a query.
    One that is not is read again - in sessions of their own, which commit, because
    a read queued here must be visible to the worker while the turn waits and the
    turn's own transaction commits only when it ends.

    An agent that reads originals itself has nothing read again for it by the
    built-in reader: it keeps whatever text the file has - the short preview its
    spec promises - and opens the original for the rest. Only a connection, a
    reader somebody chose over the agent's own, is still waited for.
    """
    from app.db.session import get_db_context

    views: dict[UUID, ReadView] = {}
    waiting: dict[UUID, str] = {}
    for chat_file in files:
        view = view_of(chat_file)
        if chat_file.file_type not in READER_DEPENDENT:
            views[chat_file.id] = view
            continue
        async with get_db_context() as db:
            service = AttachmentReadingService(db)
            actual = await service.for_file(chat_file, reader, organization_id)
            if reads_originals and actual.kind != "connection":
                views[chat_file.id] = _as_original(view)
                continue
            if view.status != "pending" and not needs_reading(view, chat_file, actual):
                views[chat_file.id] = view
                continue
            row = await chat_file_repo.get_by_id(db, chat_file.id)
            if row is None:
                continue
            if needs_reading(view_of(row), row, actual):
                row = await service.begin(row, actual, organization_id=organization_id)
            view = view_of(row)
        views[chat_file.id] = view
        if view.status == "pending":
            waiting[chat_file.id] = actual.key
    if waiting:
        views.update(await _wait(waiting))
    return views


def _as_original(view: ReadView) -> ReadView:
    """A file for an agent that opens originals: its text if it has some, no read state.

    A read another reader still has pending, or one that failed, is nothing to tell
    an agent that does not need it.
    """
    if view.status in ("pending", "failed"):
        return replace(view, status="unread", error=None)
    return view


def turn_copy(chat_file: ChatFile, view: ReadView) -> ChatFile:
    """`chat_file` as this turn reads it: a copy never added to a session.

    A copy, because the row in the caller's session must keep what the database
    holds: writing the turn's view onto it would flush on commit. The row itself
    where the turn reads it as it is.
    """
    if view == view_of(chat_file):
        return chat_file
    columns = {attr.key: getattr(chat_file, attr.key) for attr in sa_inspect(ChatFile).column_attrs}
    columns.update(
        parsed_content=view.parsed_content,
        read_status=view.status,
        read_error=view.error,
        read_by=view.read_by,
    )
    return ChatFile(**columns)


async def turn_files(
    files: Sequence[ChatFile],
    *,
    organization_id: UUID | None,
    spec: AgentSpec,
    reads_originals: bool,
) -> list[ChatFile]:
    """This turn's attachments, each read the way this agent reads them.

    Files whose text does not depend on the reader are passed through as they are.
    """
    from app.db.session import get_db_context

    if not any(chat_file.file_type in READER_DEPENDENT for chat_file in files):
        return list(files)
    async with get_db_context() as db:
        organization = await AttachmentReadingService(db).organization_reader(organization_id)
    views = await read_for_turn(
        [chat_file for chat_file in files if chat_file.file_type in READER_DEPENDENT],
        organization_id=organization_id,
        reader=spec_reader(organization, spec),
        reads_originals=reads_originals,
    )
    return [
        turn_copy(chat_file, views[chat_file.id]) if chat_file.id in views else chat_file
        for chat_file in files
    ]


async def _wait(readers: dict[UUID, str]) -> dict[UUID, ReadView]:
    """Wait for each file's read by the reader named for it to settle, for as long as
    a turn may wait on them.

    A read still pending at the deadline is reported as pending: the turn goes on,
    and the model is told the file is still being read. So is a file another turn has
    meanwhile given to a different reader - the same upload attached to two agents
    that read differently: its text would be that reader's, not this agent's.
    """
    from app.db.session import get_db_context

    deadline = datetime.now(UTC) + timedelta(seconds=settings.CHAT_ATTACHMENT_READ_WAIT_SECONDS)
    settled: dict[UUID, ReadView] = {}
    pending = set(readers)
    while pending:
        async with get_db_context() as db:
            for file_id in list(pending):
                row = await chat_file_repo.get_by_id(db, file_id)
                if row is None:
                    pending.discard(file_id)
                    continue
                view = view_of(row)
                if (view.read_by or BUILTIN) != readers[file_id]:
                    settled[file_id] = replace(
                        view, status="pending", parsed_content=None, error=None
                    )
                    pending.discard(file_id)
                elif view.status != "pending" or datetime.now(UTC) >= deadline:
                    settled[file_id] = view
                    pending.discard(file_id)
        if pending:
            await anyio.sleep(WAIT_POLL_SECONDS)
    return settled


async def read_chat_file(job: ReadChatFile, *, final: bool) -> str:
    """The worker's half: read one file with its connection and settle the row.

    A refusal - the parser's own, or ours about the connection - settles the row as
    failed at once: another attempt would hear the same. An outage is raised for the
    queue to retry, and settled as failed only on the last attempt.
    """
    from app.db.session import get_worker_db_context
    from app.services.ingestion_config import IngestionConfigService
    from app.services.rag.config import PdfParser, RAGSettings
    from app.services.rag.documents import PdfParserFactory
    from app.services.rag.parser_errors import ParserRefused

    async with get_worker_db_context() as db:
        row = await chat_file_repo.get_by_id(db, job.file_id)
        if row is None or row.read_id != job.read_id or row.read_status != "pending":
            return "superseded"
        connection_id = UUID(job.read_by.removeprefix(_CONNECTION_PREFIX))
        suffix, storage_path = _suffix(row.filename, row.mime_type), row.storage_path
        ingestion = IngestionConfigService(db)
        try:
            service = await ingestion.document_parser_service(
                job.organization_id, connection_id, name_field=False
            )
            endpoint = await ingestion.resolve_parser_endpoint(
                job.organization_id, connection_id, provider=service.provider
            )
        except AppException as exc:
            await _settle(job, status="failed", text=None, error=_safe_error(exc))
            return "refused"
        provider = service.provider

    rag = RAGSettings(
        enable_ocr=True,
        pdf_parser=PdfParser(
            method=provider,
            parser_connection_id=endpoint.connection_id,
            parser_base_url=endpoint.base_url,
            parser_api_key=endpoint.api_key or "",
            parser_model=endpoint.model,
            liteparse_max_pages=settings.CHAT_ATTACHMENT_READ_MAX_PAGES,
            liteparse_timeout_seconds=float(settings.CHAT_ATTACHMENT_READ_TIMEOUT_SECONDS),
        ),
    )
    parser = PdfParserFactory.create(provider, settings=rag)
    data = await get_file_storage().load(storage_path)
    try:
        with tempfile.TemporaryDirectory(prefix="chat-read-") as tmp:
            path = Path(tmp) / f"attachment{suffix}"
            path.write_bytes(data)
            document = await parser.parse(path)
    except ParserRefused as exc:
        await _settle(job, status="failed", text=None, error=_safe_error(exc))
        return "refused"
    except Exception as exc:
        logger.warning("chat_file_read_failed", extra={"file_id": str(job.file_id)}, exc_info=True)
        if final:
            await _settle(job, status="failed", text=None, error=_safe_error(exc))
        raise
    # PostgreSQL's text columns refuse a NUL, and a parser's answer may carry one.
    text = "\n\n".join(
        page.content.replace("\x00", "") for page in document.pages if page.content.strip()
    )
    await _settle(job, status="ready", text=_capped(text), error=None)
    return "read"


async def _read_refusal(organization_id: UUID, user_id: UUID) -> str | None:
    """Why this read is not queued now, if it is not: one person's reads, then the
    whole organization's (Codex on #3991), each bounded per minute."""
    person = await rate_limit.consume_floored(
        surface="attachment_read",
        caller=f"{organization_id}:{user_id}",
        limit=rate_limit.attachment_read_limit(),
    )
    if not person.allowed:
        return (
            "Too many documents were sent for reading in the last minute. Send a message "
            "about this file in a minute and it is read then."
        )
    organization = await rate_limit.consume_floored(
        surface="attachment_read_org",
        caller=str(organization_id),
        limit=rate_limit.organization_attachment_read_limit(),
    )
    if not organization.allowed:
        return (
            "This organization sent too many documents for reading in the last minute. "
            "Send a message about this file in a minute and it is read then."
        )
    return None


def _capped(text: str) -> str | None:
    from app.services.file_upload import PARSE_CUT_MARKER

    limit = settings.CHAT_PARSED_TEXT_MAX_CHARS
    if not text:
        return None
    if len(text) <= limit:
        return text
    return text[:limit] + PARSE_CUT_MARKER.format(max_chars=limit)


async def _settle(
    job: ReadChatFile, *, status: ReadStatus, text: str | None, error: str | None
) -> None:
    from app.db.session import get_worker_db_context

    async with get_worker_db_context() as db:
        if await chat_file_repo.settle_reading(
            db,
            job.file_id,
            read_id=job.read_id,
            read_status=status,
            parsed_content=text,
            read_error=error,
        ):
            await conversation_repo.forget_history_from_file(db, job.file_id)


async def settle_lost_read(payload: ReadChatFile, _reason: str) -> None:
    """A read whose process died on its last attempt: the file is not left pending forever.

    The queue's own reason stays in its record; the person is told ours.
    """
    await _settle(
        payload,
        status="failed",
        text=None,
        error=(
            "The document parser did not finish reading this file. It is tried again with "
            "your next message about it."
        ),
    )
