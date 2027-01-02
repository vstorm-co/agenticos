"""Who reads a chat attachment's text, and when (#3986).

The organization chooses a reader, an agent may choose another; the built-in one reads
at upload, a connection in the background, and `none` leaves the file to the agent.
Unit tests: the sessions, repositories and queue are replaced, and each test checks
what was written and what the turn is shown.
"""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.agents.spec import AgentSpec, AttachmentReaderSpec
from app.core.config import settings
from app.core.exceptions import BadRequestError
from app.db.models.chat_file import ChatFile
from app.services import attachment_reading as reading
from app.services.attachment_reading import (
    AttachmentReader,
    AttachmentReadingService,
    ReadView,
    chosen_reader,
    needs_reading,
    organization_reader,
    read_chat_file,
    read_for_turn,
    reader_kind,
    settle_lost_read,
    spec_reader,
    turn_copy,
    turn_files,
    view_of,
)
from app.services.authz.types import Credential, Execution, Principal
from app.services.rag.models import Document, DocumentMetadata, DocumentPage
from app.services.rag.parser_errors import ParserEndpoint, ParserRefused, ParserUnavailable
from app.worker.jobs import READ_CHAT_FILE, ReadChatFile

pytestmark = pytest.mark.anyio

ORG = uuid.uuid4()
CONNECTION = uuid.uuid4()
VIA = AttachmentReader(kind="connection", connection_id=CONNECTION)
_REPO = "app.services.attachment_reading.chat_file_repo"


def _file(**overrides: Any) -> ChatFile:
    values: dict[str, Any] = {
        "id": uuid.uuid4(),
        "user_id": uuid.uuid4(),
        "filename": "scan.pdf",
        "mime_type": "application/pdf",
        "size": 2048,
        "storage_path": "u/1/scan.pdf",
        "file_type": "pdf",
        "parsed_content": "built-in text",
        "read_status": "ready",
        "read_by": "builtin",
        "read_error": None,
        **overrides,
    }
    return ChatFile(**values)


def _connection(provider: str = "openai_vision", kind: str = "document_parser") -> MagicMock:
    return MagicMock(kind=kind, provider=provider)


@asynccontextmanager
async def _session() -> AsyncIterator[MagicMock]:
    yield MagicMock(name="session")


@pytest.fixture(autouse=True)
def forgotten(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    """The checkpoint a settled read drops: recorded, not run against a database."""
    forget = AsyncMock()
    monkeypatch.setattr(reading.conversation_repo, "forget_history_from_file", forget)
    return forget


def _sessions():
    return (
        patch("app.db.session.get_db_context", _session),
        patch("app.db.session.get_worker_db_context", _session),
    )


class TestChoosingAReader:
    def test_each_reader_is_recorded_by_its_key(self) -> None:
        assert AttachmentReader.builtin().key == "builtin"
        assert AttachmentReader(kind="none").key == "none"
        assert VIA.key == f"connection:{CONNECTION}"

    def test_a_stored_kind_reads_back_as_its_type(self) -> None:
        assert [reader_kind(kind) for kind in ("builtin", "connection", "none")] == [
            "builtin",
            "connection",
            "none",
        ]

    @pytest.mark.parametrize(
        ("org", "expected"),
        [
            (None, AttachmentReader.builtin()),
            (SimpleNamespace(attachment_reader="builtin"), AttachmentReader.builtin()),
            (SimpleNamespace(attachment_reader="none"), AttachmentReader(kind="none")),
            (
                SimpleNamespace(
                    attachment_reader="connection", attachment_reader_connection_id=CONNECTION
                ),
                VIA,
            ),
        ],
    )
    def test_the_organization_chooses_the_default(self, org: Any, expected: Any) -> None:
        assert organization_reader(org) == expected

    def test_an_agent_overrides_the_organization_only_where_it_chose(self) -> None:
        org = AttachmentReader(kind="none")

        assert chosen_reader(org, None, None) == org
        assert chosen_reader(org, "builtin", CONNECTION) == AttachmentReader.builtin()
        assert chosen_reader(org, "connection", CONNECTION) == VIA
        assert spec_reader(org, AgentSpec(name="Clerk")) == org
        override = AttachmentReaderSpec(kind="connection", connection_id=CONNECTION)
        assert spec_reader(org, AgentSpec(name="Clerk", attachment_reader=override)) == VIA

    def test_the_spec_names_a_connection_exactly_when_it_reads_with_one(self) -> None:
        with pytest.raises(ValueError, match="connection_id"):
            AttachmentReaderSpec(kind="connection")
        with pytest.raises(ValueError, match="connection_id"):
            AttachmentReaderSpec(kind="none", connection_id=CONNECTION)

    async def test_no_organization_reads_with_the_built_in_reader(self) -> None:
        with patch.object(reading.organization_repo, "get_by_id", new=AsyncMock()) as lookup:
            assert await AttachmentReadingService(MagicMock()).organization_reader(None) == (
                AttachmentReader.builtin()
            )
        lookup.assert_not_awaited()

    async def test_an_upload_for_an_agent_reads_the_way_that_agent_does(self) -> None:
        ctx = Principal(
            user_id=uuid.uuid4(),
            organization_id=ORG,
            active_member_role="member",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        agent_id = uuid.uuid4()
        spec = AgentSpec(name="Clerk", attachment_reader=AttachmentReaderSpec(kind="none"))
        org = SimpleNamespace(attachment_reader="builtin")
        runnable = AsyncMock(return_value=(MagicMock(), spec, uuid.uuid4()))
        with (
            patch.object(reading.organization_repo, "get_by_id", new=AsyncMock(return_value=org)),
            patch(
                "app.services.agent_registry.AgentRegistryService.get_runnable_spec",
                new=runnable,
            ),
        ):
            service = AttachmentReadingService(MagicMock())
            assert await service.reader_for(ctx, None) == AttachmentReader.builtin()
            assert await service.reader_for(ctx, agent_id) == AttachmentReader(kind="none")

        assert runnable.await_args.args == (ctx, agent_id)

    async def test_an_upload_to_test_a_draft_reads_the_way_the_draft_does(self) -> None:
        """The Builder's test panel runs the draft, published or not (#2074)."""
        ctx = Principal(
            user_id=uuid.uuid4(),
            organization_id=ORG,
            active_member_role="member",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        agent_id = uuid.uuid4()
        spec = AgentSpec(name="Clerk", attachment_reader=AttachmentReaderSpec(kind="none"))
        org = SimpleNamespace(attachment_reader="builtin")
        drafted = AsyncMock(return_value=(MagicMock(), spec))
        runnable = AsyncMock()
        with (
            patch.object(reading.organization_repo, "get_by_id", new=AsyncMock(return_value=org)),
            patch("app.services.agent_registry.AgentRegistryService.get_draft_spec", new=drafted),
            patch(
                "app.services.agent_registry.AgentRegistryService.get_runnable_spec",
                new=runnable,
            ),
        ):
            reader = await AttachmentReadingService(MagicMock()).reader_for(
                ctx, agent_id, draft=True
            )

        assert reader == AttachmentReader(kind="none")
        assert drafted.await_args.args == (ctx, agent_id)
        runnable.assert_not_awaited()

    async def test_a_draft_newly_naming_a_keyed_parser_is_refused_without_the_right(
        self,
    ) -> None:
        """A draft is not checked as it is saved; testing it must not use a key its
        editor may not name (Codex on #3991)."""
        ctx = Principal(
            user_id=uuid.uuid4(),
            organization_id=ORG,
            active_member_role="member",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        spec = AgentSpec(
            name="Clerk",
            attachment_reader=AttachmentReaderSpec(kind="connection", connection_id=CONNECTION),
        )
        org = SimpleNamespace(attachment_reader="builtin")
        refusal = AsyncMock(return_value="Naming a keyed document parser connection requires x")
        with (
            patch.object(reading.organization_repo, "get_by_id", new=AsyncMock(return_value=org)),
            patch(
                "app.services.agent_registry.AgentRegistryService.get_draft_spec",
                new=AsyncMock(return_value=(MagicMock(), spec)),
            ),
            patch.object(
                reading.service_connection_repo,
                "get_visible",
                new=AsyncMock(side_effect=[None, _connection()]),
            ),
            patch(
                "app.services.agent_registry.AgentRegistryService.keyed_reader_refusal",
                new=refusal,
            ),
        ):
            service = AttachmentReadingService(MagicMock())
            # A connection gone from view is left for the read to fail by name.
            assert (await service.reader_for(ctx, uuid.uuid4(), draft=True)).kind == "connection"
            with pytest.raises(BadRequestError, match="requires x"):
                await service.reader_for(ctx, uuid.uuid4(), draft=True)
        refusal.assert_awaited_once()


class TestWhatReadsAFile:
    async def _for(self, chat_file: ChatFile, reader: AttachmentReader, row: Any) -> Any:
        with patch.object(
            reading.service_connection_repo, "get_visible", new=AsyncMock(return_value=row)
        ):
            return await AttachmentReadingService(MagicMock()).for_file(chat_file, reader, ORG)

    async def test_the_built_in_reader_and_nothing_need_no_lookup(self) -> None:
        for reader in (AttachmentReader.builtin(), AttachmentReader(kind="none")):
            assert await self._for(_file(), reader, None) == reader
        unnamed = AttachmentReader(kind="connection")
        assert await self._for(_file(), unnamed, None) == unnamed

    async def test_a_connection_reads_the_formats_its_provider_takes(self) -> None:
        assert await self._for(_file(), VIA, _connection("openai_vision")) == VIA
        sheet = _file(filename="totals.xlsx", file_type="spreadsheet")
        assert await self._for(sheet, VIA, _connection("openai_vision")) == (
            AttachmentReader.builtin()
        )

    async def test_a_file_named_without_an_extension_is_routed_by_its_type(self) -> None:
        """The upload resolved its MIME type: a PDF named `scan` is a PDF (Codex on #3991)."""
        unnamed = _file(filename="scan")
        assert await self._for(unnamed, VIA, _connection("openai_vision")) == VIA
        unknown = _file(filename="scan", mime_type="application/x-unknown-thing")
        assert await self._for(unknown, VIA, _connection("openai_vision")) == (
            AttachmentReader.builtin()
        )

    async def test_a_connection_gone_or_of_another_kind_is_kept_to_fail_by_name(self) -> None:
        assert await self._for(_file(), VIA, None) == VIA
        assert await self._for(_file(), VIA, _connection(kind="embedding")) == VIA


class TestStartingARead:
    async def _begin(self, chat_file: ChatFile, reader: AttachmentReader, **kwargs: Any) -> Any:
        started = AsyncMock(side_effect=lambda db, *, db_file, **values: values)
        with (
            patch(f"{_REPO}.start_reading", new=started),
            patch.object(
                reading.service_connection_repo,
                "get_visible",
                new=AsyncMock(return_value=_connection()),
            ),
        ):
            return await AttachmentReadingService(MagicMock()).begin(chat_file, reader, **kwargs)

    async def test_a_file_whose_text_no_reader_changes_is_left_alone(self) -> None:
        notes = _file(filename="notes.txt", file_type="text")

        assert await self._begin(notes, VIA, organization_id=ORG) is notes

    async def test_nothing_reads_it_when_the_reader_is_none(self) -> None:
        written = await self._begin(_file(), AttachmentReader(kind="none"), organization_id=ORG)

        assert written == {"read_by": "none", "read_status": "unread", "parsed_content": None}

    async def test_the_built_in_reader_reads_the_bytes_it_was_given(self) -> None:
        parse = AsyncMock(return_value="page text")
        load = AsyncMock()
        with (
            patch("app.services.file_upload.DocumentText.parse_content", new=parse),
            patch.object(reading, "get_file_storage", return_value=SimpleNamespace(load=load)),
        ):
            written = await self._begin(
                _file(), AttachmentReader.builtin(), organization_id=ORG, data=b"%PDF"
            )

        assert written == {
            "read_by": "builtin",
            "read_status": "ready",
            "parsed_content": "page text",
        }
        assert parse.await_args.args == (b"%PDF", "pdf", "application/pdf", "scan.pdf")
        load.assert_not_awaited()

    async def test_without_the_bytes_the_built_in_reader_loads_them(self) -> None:
        load = AsyncMock(return_value=b"%PDF stored")
        with (
            patch(
                "app.services.file_upload.DocumentText.parse_content",
                new=AsyncMock(return_value=None),
            ),
            patch.object(reading, "get_file_storage", return_value=SimpleNamespace(load=load)),
        ):
            await self._begin(_file(), AttachmentReader.builtin(), organization_id=ORG)

        load.assert_awaited_once_with("u/1/scan.pdf")

    @pytest.mark.parametrize(
        ("reader", "organization_id"),
        [(AttachmentReader(kind="connection"), ORG), (VIA, None)],
        ids=["connection-deleted", "no-organization"],
    )
    async def test_a_connection_it_cannot_reach_fails_the_file_by_name(
        self, reader: AttachmentReader, organization_id: Any
    ) -> None:
        with patch.object(reading, "enqueue", new=AsyncMock()) as queued:
            written = await self._begin(_file(), reader, organization_id=organization_id)

        assert written["read_status"] == "failed"
        assert "has been deleted" in written["read_error"]
        queued.assert_not_awaited()

    async def test_a_connection_reads_in_the_background(self) -> None:
        chat_file = _file()
        started = AsyncMock(return_value=chat_file)
        with (
            patch(f"{_REPO}.start_reading", new=started),
            patch.object(
                reading.service_connection_repo,
                "get_visible",
                new=AsyncMock(return_value=_connection()),
            ),
            patch.object(reading, "enqueue", new=AsyncMock()) as queued,
        ):
            await AttachmentReadingService(MagicMock()).begin(chat_file, VIA, organization_id=ORG)

        assert started.await_args.kwargs["read_status"] == "pending"
        assert started.await_args.kwargs["read_by"] == VIA.key
        read_id = started.await_args.kwargs["read_id"]
        task, payload = queued.await_args.args[1:]
        assert task is READ_CHAT_FILE
        assert payload == ReadChatFile(
            file_id=chat_file.id, organization_id=ORG, read_by=VIA.key, read_id=read_id
        )
        # An earlier read is fenced off by its id, never deduplicated against: a copy
        # dropped in its favour would leave the row waiting on nothing (Codex on #3991).
        assert not {"dedupe_key", "dedupe_active"} & set(queued.await_args.kwargs)

    async def test_a_person_past_the_read_limit_is_told_and_nothing_is_queued(self) -> None:
        """Codex on #3991: a read is queued at upload, before a run admits it."""
        chat_file = _file()
        refused = AsyncMock(return_value=reading.rate_limit.Decision(False, 60))
        with (
            patch.object(reading.rate_limit, "consume_floored", new=refused),
            patch.object(reading, "enqueue", new=AsyncMock()) as queued,
        ):
            written = await self._begin(chat_file, VIA, organization_id=ORG)

        assert written["read_status"] == "failed"
        assert written["read_by"] == VIA.key
        assert "Too many documents" in written["read_error"]
        assert refused.await_args.kwargs["caller"] == f"{ORG}:{chat_file.user_id}"
        queued.assert_not_awaited()

    async def test_an_organization_past_its_read_limit_is_told_and_nothing_is_queued(
        self,
    ) -> None:
        """A hosted page's visitors upload as its publisher from many addresses, so one
        person's limit alone does not cap the organization (Codex on #3991)."""
        chat_file = _file()
        decisions = AsyncMock(
            side_effect=[
                reading.rate_limit.Decision(True, 0),
                reading.rate_limit.Decision(False, 60),
            ]
        )
        with (
            patch.object(reading.rate_limit, "consume_floored", new=decisions),
            patch.object(reading, "enqueue", new=AsyncMock()) as queued,
        ):
            written = await self._begin(chat_file, VIA, organization_id=ORG)

        assert written["read_status"] == "failed"
        assert "This organization sent too many documents" in written["read_error"]
        assert decisions.await_args_list[1].kwargs["caller"] == str(ORG)
        queued.assert_not_awaited()


class TestWhetherATurnReadsAgain:
    def test_only_a_document_read_by_another_reader_or_failed_is_read_again(self) -> None:
        builtin = AttachmentReader.builtin()
        old = _file(read_by=None)

        assert not needs_reading(view_of(old), old, builtin)
        assert needs_reading(view_of(old), old, VIA)
        failed = _file(read_status="failed")
        assert needs_reading(view_of(failed), failed, builtin)
        notes = _file(file_type="text", read_by=None)
        assert not needs_reading(view_of(notes), notes, VIA)


class TestATurnsFiles:
    async def _read(self, files: list[ChatFile], reader: AttachmentReader, **kwargs: Any) -> Any:
        get, settle = _sessions()
        with get, settle:
            return await read_for_turn(files, organization_id=ORG, reader=reader, **kwargs)

    async def test_a_file_already_read_by_this_reader_costs_no_query(self) -> None:
        notes = _file(file_type="text", read_by=None)
        pdf = _file()
        with patch(f"{_REPO}.get_by_id", new=AsyncMock()) as lookup:
            views = await self._read(
                [notes, pdf], AttachmentReader.builtin(), reads_originals=False
            )

        assert views[pdf.id] == view_of(pdf)
        assert views[notes.id] == view_of(notes)
        lookup.assert_not_awaited()

    async def test_an_agent_reading_originals_keeps_the_preview_and_never_waits(self) -> None:
        pending = _file(read_status="pending", read_by=VIA.key, parsed_content=None)
        ready = _file()
        with patch(f"{_REPO}.get_by_id", new=AsyncMock()) as lookup:
            views = await self._read(
                [pending, ready], AttachmentReader.builtin(), reads_originals=True
            )

        assert views[pending.id].status == "unread"
        assert views[ready.id] == view_of(ready)
        lookup.assert_not_awaited()

    async def test_a_file_read_by_another_reader_is_read_again_and_awaited(self) -> None:
        stale = _file()
        pending = _file(id=stale.id, read_status="pending", read_by=VIA.key, parsed_content=None)
        done = ReadView(parsed_content="# Contract", status="ready", error=None, read_by=VIA.key)
        with (
            patch(f"{_REPO}.get_by_id", new=AsyncMock(return_value=stale)),
            patch.object(AttachmentReadingService, "for_file", new=AsyncMock(return_value=VIA)),
            patch.object(
                AttachmentReadingService, "begin", new=AsyncMock(return_value=pending)
            ) as begin,
            patch.object(reading, "_wait", new=AsyncMock(return_value={stale.id: done})) as wait,
        ):
            views = await self._read([stale], VIA, reads_originals=True)

        assert views[stale.id] == done
        assert begin.await_args.args[1] == VIA
        wait.assert_awaited_once_with({stale.id: VIA.key})

    async def test_a_file_read_again_at_once_is_not_waited_for(self) -> None:
        unread = _file(read_status="unread", read_by="none", parsed_content=None)
        read = _file(id=unread.id)
        with (
            patch(f"{_REPO}.get_by_id", new=AsyncMock(return_value=unread)),
            patch.object(AttachmentReadingService, "begin", new=AsyncMock(return_value=read)),
            patch.object(reading, "_wait", new=AsyncMock()) as wait,
        ):
            views = await self._read([unread], AttachmentReader.builtin(), reads_originals=False)

        assert views[unread.id].parsed_content == "built-in text"
        wait.assert_not_awaited()

    async def test_a_read_already_running_is_waited_for_not_started_again(self) -> None:
        pending = _file(read_status="pending", read_by=VIA.key, parsed_content=None)
        with (
            patch(f"{_REPO}.get_by_id", new=AsyncMock(return_value=pending)),
            patch.object(AttachmentReadingService, "for_file", new=AsyncMock(return_value=VIA)),
            patch.object(AttachmentReadingService, "begin", new=AsyncMock()) as begin,
            patch.object(reading, "_wait", new=AsyncMock(return_value={})),
        ):
            await self._read([pending], VIA, reads_originals=False)

        begin.assert_not_awaited()

    async def test_a_file_deleted_meanwhile_is_left_out(self) -> None:
        stale = _file()
        with (
            patch(f"{_REPO}.get_by_id", new=AsyncMock(return_value=None)),
            patch.object(AttachmentReadingService, "for_file", new=AsyncMock(return_value=VIA)),
        ):
            assert await self._read([stale], VIA, reads_originals=False) == {}


class TestWaiting:
    async def test_it_polls_until_each_read_settles_or_is_gone(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(reading, "WAIT_POLL_SECONDS", 0)
        first, gone = uuid.uuid4(), uuid.uuid4()
        answers = {
            first: [
                _file(id=first, read_status="pending", parsed_content=None),
                _file(id=first, read_status="ready", parsed_content="done"),
            ],
            gone: [None],
        }
        get = AsyncMock(side_effect=lambda db, file_id: answers[file_id].pop(0))
        with patch("app.db.session.get_db_context", _session), patch(f"{_REPO}.get_by_id", new=get):
            settled = await reading._wait({first: "builtin", gone: "builtin"})

        assert settled == {
            first: ReadView(parsed_content="done", status="ready", error=None, read_by="builtin")
        }

    async def test_at_the_deadline_a_read_still_running_is_reported_pending(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(settings, "CHAT_ATTACHMENT_READ_WAIT_SECONDS", 0)
        running = _file(read_status="pending", parsed_content=None)
        with (
            patch("app.db.session.get_db_context", _session),
            patch(f"{_REPO}.get_by_id", new=AsyncMock(return_value=running)),
        ):
            settled = await reading._wait({running.id: "builtin"})

        assert settled[running.id].status == "pending"

    async def test_a_file_another_turn_gave_to_another_reader_is_not_its_text(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """One upload attached to two agents that read it differently: the second turn's
        reader took the file over, and its text is not this agent's (Codex on #3991)."""
        monkeypatch.setattr(reading, "WAIT_POLL_SECONDS", 0)
        theirs = _file(read_status="ready", read_by="builtin", parsed_content="their text")
        with (
            patch("app.db.session.get_db_context", _session),
            patch(f"{_REPO}.get_by_id", new=AsyncMock(return_value=theirs)),
        ):
            settled = await reading._wait({theirs.id: VIA.key})

        assert settled[theirs.id] == ReadView(
            parsed_content=None, status="pending", error=None, read_by="builtin"
        )

    async def test_a_row_from_before_readers_were_recorded_was_read_built_in(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(reading, "WAIT_POLL_SECONDS", 0)
        old = _file(read_by=None, parsed_content="old text")
        with (
            patch("app.db.session.get_db_context", _session),
            patch(f"{_REPO}.get_by_id", new=AsyncMock(return_value=old)),
        ):
            settled = await reading._wait({old.id: "builtin"})

        assert settled[old.id].parsed_content == "old text"


class TestTheTurnsCopies:
    def test_a_file_read_as_it_is_is_the_row_itself(self) -> None:
        row = _file()

        assert turn_copy(row, view_of(row)) is row

    def test_a_file_read_otherwise_is_a_copy_and_the_row_is_untouched(self) -> None:
        row = _file()
        view = ReadView(parsed_content="# Better", status="ready", error=None, read_by=VIA.key)

        copy = turn_copy(row, view)

        assert copy is not row
        assert (copy.id, copy.filename, copy.parsed_content, copy.read_by) == (
            row.id,
            "scan.pdf",
            "# Better",
            VIA.key,
        )
        assert row.parsed_content == "built-in text"

    async def test_a_turn_without_documents_asks_nothing(self) -> None:
        notes = _file(file_type="text")
        with patch.object(reading, "read_for_turn", new=AsyncMock()) as read:
            assert await turn_files(
                [notes], organization_id=ORG, spec=AgentSpec(name="Clerk"), reads_originals=False
            ) == [notes]
        read.assert_not_awaited()

    async def test_a_turns_documents_are_read_the_agents_way(self) -> None:
        notes, pdf = _file(file_type="text"), _file()
        better = ReadView(parsed_content="# Better", status="ready", error=None, read_by=VIA.key)
        spec = AgentSpec(
            name="Clerk",
            attachment_reader=AttachmentReaderSpec(kind="connection", connection_id=CONNECTION),
        )
        read = AsyncMock(return_value={pdf.id: better})
        with (
            patch("app.db.session.get_db_context", _session),
            patch.object(reading.organization_repo, "get_by_id", new=AsyncMock(return_value=None)),
            patch.object(reading, "read_for_turn", new=read),
        ):
            files = await turn_files(
                [notes, pdf], organization_id=ORG, spec=spec, reads_originals=False
            )

        assert files[0] is notes
        assert files[1].parsed_content == "# Better"
        assert read.await_args.args[0] == [pdf]
        assert read.await_args.kwargs["reader"] == VIA


def _job() -> ReadChatFile:
    return ReadChatFile(
        file_id=uuid.uuid4(), organization_id=ORG, read_by=VIA.key, read_id=uuid.uuid4()
    )


class _Parser:
    def __init__(self, outcome: Document | BaseException) -> None:
        self.outcome = outcome
        self.read: bytes | None = None

    async def parse(self, path: Any) -> Document:
        self.read = path.read_bytes()
        assert path.suffix == ".pdf"
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome


def _document(*texts: str) -> Document:
    meta = DocumentMetadata(filename="scan.pdf", filetype="pdf", filesize=4, content_hash="x")
    return Document(
        pages=[DocumentPage(page_num=n, content=t) for n, t in enumerate(texts, start=1)],
        metadata=meta,
    )


class TestTheBackgroundRead:
    async def _run(
        self,
        job: ReadChatFile,
        row: ChatFile | None,
        parser: _Parser,
        *,
        final: bool = False,
        refuse: BaseException | None = None,
    ) -> tuple[str, AsyncMock, MagicMock]:
        settle = AsyncMock(return_value=True)
        create = MagicMock(return_value=parser)
        service = AsyncMock(side_effect=refuse, return_value=MagicMock(provider="openai_vision"))
        endpoint = ParserEndpoint(
            connection_id=CONNECTION, base_url="http://vlm", api_key="k", model="dots.ocr"
        )
        get, worker = _sessions()
        with (
            get,
            worker,
            patch(f"{_REPO}.get_by_id", new=AsyncMock(return_value=row)),
            patch(f"{_REPO}.settle_reading", new=settle),
            patch(
                "app.services.ingestion_config.IngestionConfigService.document_parser_service",
                new=service,
            ),
            patch(
                "app.services.ingestion_config.IngestionConfigService.resolve_parser_endpoint",
                new=AsyncMock(return_value=endpoint),
            ),
            patch("app.services.rag.documents.PdfParserFactory.create", new=create),
            patch.object(
                reading,
                "get_file_storage",
                return_value=SimpleNamespace(load=AsyncMock(return_value=b"%PDF")),
            ),
        ):
            outcome = await read_chat_file(job, final=final)
        return outcome, settle, create

    def _pending(self, job: ReadChatFile) -> ChatFile:
        return _file(
            id=job.file_id,
            read_status="pending",
            read_by=job.read_by,
            read_id=job.read_id,
            parsed_content=None,
        )

    @pytest.mark.parametrize(
        "row",
        [
            None,
            _file(read_status="pending", read_by="builtin"),
            # The same reader, read again by a later turn: this read is not its.
            _file(read_status="pending", read_by=VIA.key, read_id=uuid.uuid4()),
            _file(read_by=f"connection:{CONNECTION}"),
        ],
        ids=["gone", "another-reader", "another-read", "already-settled"],
    )
    async def test_a_read_some_turn_took_over_settles_nothing(self, row: Any) -> None:
        job = _job()
        outcome, settle, create = await self._run(job, row, _Parser(_document("x")))

        assert outcome == "superseded"
        settle.assert_not_awaited()
        create.assert_not_called()

    async def test_a_file_named_without_an_extension_is_read_as_its_type(self) -> None:
        """The parser picks its path by the temporary file's suffix (Codex on #3991)."""
        job = _job()
        row = self._pending(job)
        row.filename = "scan"
        parser = _Parser(_document("text"))

        outcome, _, _ = await self._run(job, row, parser)

        assert (outcome, parser.read) == ("read", b"%PDF")

    async def test_the_pages_are_read_with_the_connection_and_settled(self) -> None:
        job = _job()
        # A NUL, which PostgreSQL's text column refuses, is dropped (Codex on #3991).
        parser = _Parser(_document("# Page one", "  ", "Page\x00 three"))

        outcome, settle, create = await self._run(job, self._pending(job), parser)

        assert outcome == "read"
        assert parser.read == b"%PDF"
        rag = create.call_args.kwargs["settings"]
        assert create.call_args.args == ("openai_vision",)
        assert (rag.pdf_parser.parser_base_url, rag.pdf_parser.parser_model) == (
            "http://vlm",
            "dots.ocr",
        )
        assert settle.await_args.args[1] == job.file_id
        assert settle.await_args.kwargs == {
            "read_id": job.read_id,
            "read_status": "ready",
            "parsed_content": "# Page one\n\nPage three",
            "read_error": None,
        }

    async def test_a_document_with_no_text_is_read_as_none(self) -> None:
        job = _job()
        _, settle, _ = await self._run(job, self._pending(job), _Parser(_document("   ")))

        assert settle.await_args.kwargs["parsed_content"] is None

    async def test_text_past_the_character_limit_is_cut_and_says_so(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(settings, "CHAT_PARSED_TEXT_MAX_CHARS", 5)
        job = _job()
        _, settle, _ = await self._run(job, self._pending(job), _Parser(_document("abcdefgh")))

        assert settle.await_args.kwargs["parsed_content"].startswith("abcde\n…[cut at 5 chars")

    async def test_a_connection_it_may_not_use_fails_the_file_at_once(self) -> None:
        job = _job()
        refused = BadRequestError(message="'Vision' is turned off. Turn it on under Knowledge.")
        outcome, settle, create = await self._run(
            job, self._pending(job), _Parser(_document("x")), refuse=refused
        )

        assert outcome == "refused"
        assert settle.await_args.kwargs["read_error"] == refused.message
        create.assert_not_called()

    async def test_the_parsers_refusal_fails_the_file_in_its_own_words(self) -> None:
        job = _job()
        parser = _Parser(ParserRefused("The vision model refused page 2 (HTTP 422)."))

        outcome, settle, _ = await self._run(job, self._pending(job), parser)

        assert outcome == "refused"
        assert settle.await_args.kwargs["read_status"] == "failed"
        assert (
            settle.await_args.kwargs["read_error"] == "The vision model refused page 2 (HTTP 422)."
        )

    async def test_an_outage_is_retried_and_settled_only_on_the_last_attempt(self) -> None:
        job = _job()
        busy = ParserUnavailable("The vision model is busy or failing; it will be retried.")
        settled: list[dict[str, Any]] = []

        async def record(db: Any, file_id: Any, **values: Any) -> bool:
            settled.append(values)
            return True

        with pytest.raises(ParserUnavailable):
            await self._run(job, self._pending(job), _Parser(busy))
        with pytest.raises(ParserUnavailable):
            await self._run_recording(job, _Parser(busy), record)

        assert [values["read_error"] for values in settled] == [busy.message]

    @pytest.mark.security
    async def test_a_bug_on_the_last_attempt_is_settled_without_its_text(self) -> None:
        job = _job()
        bug = RuntimeError("Traceback with http://vlm and key k")
        settled: list[dict[str, Any]] = []

        async def record(db: Any, file_id: Any, **values: Any) -> bool:
            settled.append(values)
            return True

        with pytest.raises(RuntimeError):
            await self._run_recording(job, _Parser(bug), record)

        assert settled == [
            {
                "read_id": job.read_id,
                "read_status": "failed",
                "parsed_content": None,
                "read_error": "The document parser could not read this file.",
            }
        ]

    async def _run_recording(self, job: ReadChatFile, parser: _Parser, record: Any) -> None:
        endpoint = ParserEndpoint(connection_id=CONNECTION, base_url="http://vlm", model="m")
        get, worker = _sessions()
        with (
            get,
            worker,
            patch(f"{_REPO}.get_by_id", new=AsyncMock(return_value=self._pending(job))),
            patch(f"{_REPO}.settle_reading", new=record),
            patch(
                "app.services.ingestion_config.IngestionConfigService.document_parser_service",
                new=AsyncMock(return_value=MagicMock(provider="openai_vision")),
            ),
            patch(
                "app.services.ingestion_config.IngestionConfigService.resolve_parser_endpoint",
                new=AsyncMock(return_value=endpoint),
            ),
            patch("app.services.rag.documents.PdfParserFactory.create", return_value=parser),
            patch.object(
                reading,
                "get_file_storage",
                return_value=SimpleNamespace(load=AsyncMock(return_value=b"%PDF")),
            ),
        ):
            await read_chat_file(job, final=True)

    async def test_a_read_the_queue_lost_is_failed_not_left_pending(self) -> None:
        job = _job()
        settle = AsyncMock()
        _, worker = _sessions()
        with worker, patch(f"{_REPO}.settle_reading", new=settle):
            await settle_lost_read(job, "worker died")

        assert settle.await_args.kwargs["read_status"] == "failed"
        assert "next message" in settle.await_args.kwargs["read_error"]
        assert "worker died" not in settle.await_args.kwargs["read_error"]

    async def test_a_settled_read_drops_the_checkpoint_over_its_message(
        self, forgotten: AsyncMock
    ) -> None:
        """A checkpoint saved before it settled says "still being read" for good
        (Codex on #3991); a read fenced off settles nothing and forgets nothing."""
        job = _job()
        _, worker = _sessions()
        with worker, patch(f"{_REPO}.settle_reading", new=AsyncMock(return_value=True)):
            await settle_lost_read(job, "worker died")
        assert forgotten.await_args.args[1] == job.file_id

        forgotten.reset_mock()
        with worker, patch(f"{_REPO}.settle_reading", new=AsyncMock(return_value=False)):
            await settle_lost_read(job, "worker died")
        forgotten.assert_not_awaited()


class TestTheWorkerTask:
    async def test_the_handler_says_whether_this_is_the_last_attempt(self) -> None:
        from app.worker.tasks import chat_file_tasks

        job = _job()
        with (
            patch.object(chat_file_tasks, "is_final_attempt", return_value=True),
            patch.object(
                chat_file_tasks, "read_with_connection", new=AsyncMock(return_value="read")
            ) as read,
            patch.object(chat_file_tasks, "settle_read", new=AsyncMock()) as settle,
        ):
            assert await chat_file_tasks.read_chat_file(job) == "read"
            await chat_file_tasks.settle_lost_read(job, "lost")

        read.assert_awaited_once_with(job, final=True)
        settle.assert_awaited_once_with(job, "lost")
