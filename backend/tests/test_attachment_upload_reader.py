"""An upload is read by the reader its organization or agent chose (#3986), and the
formats a chat takes now include code, logs and what the operator lists."""

import uuid
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pymupdf
import pytest

from app.core.config import settings
from app.services import file_upload as upload_module
from app.services.attachment_reading import AttachmentReader, AttachmentReadingService
from app.services.authz.types import Credential, Execution, Principal
from app.services.file_storage import (
    BINARY_FILE_TYPE,
    canonical_mime,
    classify_file,
    extra_upload_extensions,
    is_accepted_extension,
)
from app.services.file_upload import FileUploadService

pytestmark = pytest.mark.anyio

ORG = uuid.uuid4()


def _pdf() -> bytes:
    with pymupdf.open() as doc:
        doc.new_page().insert_text((40, 60), "Quarterly report")
        return doc.tobytes()


@pytest.fixture
def stored(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    storage = MagicMock(save=AsyncMock(return_value="u/1/file"))
    monkeypatch.setattr(upload_module, "get_file_storage", lambda: storage)
    created = AsyncMock(side_effect=lambda db, **row: SimpleNamespace(id=uuid.uuid4(), **row))
    monkeypatch.setattr(upload_module.chat_file_repo, "create", created)
    return created


class TestADocumentIsReadByTheChosenReader:
    async def test_a_document_is_handed_to_the_reader_unread(
        self, stored: AsyncMock, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        begin = AsyncMock(side_effect=lambda row, reader, **kwargs: row)
        monkeypatch.setattr(AttachmentReadingService, "begin", begin)
        reader = AttachmentReader(kind="none")

        row = await FileUploadService(db=None).upload(
            user_id="u",
            file_data=_pdf(),
            filename="report.pdf",
            content_type="application/pdf",
            organization_id=ORG,
            reader=reader,
        )

        assert stored.await_args.kwargs["parsed_content"] is None
        assert stored.await_args.kwargs["organization_id"] == ORG
        assert begin.await_args.args == (row, reader)
        assert begin.await_args.kwargs["organization_id"] == ORG
        assert begin.await_args.kwargs["data"].startswith(b"%PDF")

    async def test_without_a_reader_the_organizations_is_used(
        self, stored: AsyncMock, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        begin = AsyncMock(side_effect=lambda row, reader, **kwargs: row)
        monkeypatch.setattr(AttachmentReadingService, "begin", begin)
        chosen = AsyncMock(return_value=AttachmentReader(kind="none"))
        monkeypatch.setattr(AttachmentReadingService, "organization_reader", chosen)

        await FileUploadService(db=None).upload(
            user_id="u",
            file_data=_pdf(),
            filename="report.pdf",
            content_type="application/pdf",
            organization_id=ORG,
        )

        chosen.assert_awaited_once_with(ORG)
        assert begin.await_args.args[1] == AttachmentReader(kind="none")

    async def test_plain_text_is_read_at_once_whatever_the_reader(
        self, stored: AsyncMock, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        begin = AsyncMock()
        monkeypatch.setattr(AttachmentReadingService, "begin", begin)

        row = await FileUploadService(db=None).upload(
            user_id="u",
            file_data=b"ERROR at boot\nretrying",
            filename="server.log",
            content_type="application/octet-stream",
            organization_id=ORG,
            reader=AttachmentReader(kind="none"),
        )

        assert row.file_type == "text"
        assert row.parsed_content == "ERROR at boot\nretrying"
        begin.assert_not_awaited()

    async def test_an_upload_for_an_agent_reads_the_way_that_agent_does(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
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
        reader = AttachmentReader(kind="none")
        monkeypatch.setattr(AttachmentReadingService, "reader_for", AsyncMock(return_value=reader))
        upload = AsyncMock(return_value="row")
        monkeypatch.setattr(FileUploadService, "upload", upload)

        result = await FileUploadService(db=None).upload_for(
            ctx,
            user_id=ctx.user_id,
            file_data=b"%PDF",
            filename="report.pdf",
            content_type="application/pdf",
            agent_id=agent_id,
        )

        assert result == "row"
        assert upload.await_args.kwargs["organization_id"] == ORG
        assert upload.await_args.kwargs["reader"] == reader
        AttachmentReadingService.reader_for.assert_awaited_once_with(ctx, agent_id, draft=False)


class TestTheFormatsAChatTakes:
    @pytest.mark.parametrize("name", ["boot.log", "events.jsonl", "main.cpp", "lib.rs", "a.go"])
    def test_code_and_logs_are_text(self, name: str) -> None:
        assert is_accepted_extension(name)
        assert classify_file(canonical_mime("application/octet-stream", name), name) == "text"

    def test_an_unknown_extension_is_still_refused(self) -> None:
        assert not is_accepted_extension("model.safetensors")

    def test_the_operator_can_accept_files_nothing_reads(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(settings, "CHAT_EXTRA_UPLOAD_EXTENSIONS", " .Parquet, bin,,pdf ")

        assert extra_upload_extensions() == frozenset({"parquet", "bin"})
        assert is_accepted_extension("rows.parquet")
        mime = canonical_mime(None, "rows.parquet")
        assert mime == "application/octet-stream"
        assert classify_file(mime, "rows.parquet") == BINARY_FILE_TYPE
        # A built-in format keeps its reader even when listed.
        assert classify_file("application/pdf", "report.pdf") == "pdf"

    async def test_a_listed_binary_is_stored_without_text(
        self, stored: AsyncMock, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(settings, "CHAT_EXTRA_UPLOAD_EXTENSIONS", "bin")
        begin = AsyncMock()
        monkeypatch.setattr(AttachmentReadingService, "begin", begin)

        row: Any = await FileUploadService(db=None).upload(
            user_id="u",
            file_data=b"\x00\x01\x02firmware",
            filename="firmware.bin",
            content_type="application/octet-stream",
        )

        assert row.file_type == BINARY_FILE_TYPE
        assert row.parsed_content is None
        begin.assert_not_awaited()


class TestWhoReadsAFileBack:
    @pytest.mark.security
    async def test_a_key_finds_only_files_of_its_own_organization(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Its issuer may open the file elsewhere; the key may not (Codex on #3991)."""
        owner = uuid.uuid4()
        chat_file = SimpleNamespace(id=uuid.uuid4(), user_id=owner, organization_id=ORG)
        monkeypatch.setattr(
            upload_module.chat_file_repo, "get_by_id", AsyncMock(return_value=chat_file)
        )
        service = FileUploadService(MagicMock())

        assert await service.get_readable_file(chat_file.id, user_id=owner) is chat_file
        assert (
            await service.get_readable_file(chat_file.id, user_id=owner, key_organization_id=ORG)
            is chat_file
        )
        with pytest.raises(upload_module.NotFoundError):
            await service.get_readable_file(
                chat_file.id, user_id=owner, key_organization_id=uuid.uuid4()
            )
