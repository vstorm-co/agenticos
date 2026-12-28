"""What did not go right in a document that still indexed, and where it is kept.

A picture the model could not describe is not a failed document, so the count
rides the result to the tracking row, which the console reads. Only counts are
stored: the row is read by everyone who can see the knowledge base.
"""

import inspect
import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import NoReturn
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic_ai.exceptions import ModelServerError
from pydantic_ai.models.function import FunctionModel

from app.db.vector_tables import VectorScope
from app.repositories import rag_document_repo
from app.services.rag.config import RAGSettings
from app.services.rag.documents import DocumentProcessor
from app.services.rag.filters import Source
from app.services.rag.image_describer import (
    ImageModelUnusable,
    PydanticAIImageDescriber,
)
from app.services.rag.ingestion import IngestionService, PictureRetry
from app.services.rag.models import (
    Document,
    DocumentImage,
    DocumentMetadata,
    DocumentPage,
    DocumentPageChunk,
    IngestionResult,
    IngestionStatus,
    IngestionWarnings,
    PictureFailures,
    PictureOutcome,
)
from app.services.rag.sources.base import BaseDocumentSource, SourceFile
from app.services.rag_document import RAGDocumentService, _tracked_item
from app.worker.tasks import rag_tasks
from tests.rag_processing import process

pytestmark = pytest.mark.anyio

SECRET = "sk-secret-provider-text"
STORED = {"image_description": {"failed": 2, "total": 5}}
WARNED = IngestionWarnings(image_description=PictureFailures(failed=2, total=5))


def _document(outcome: PictureOutcome | None) -> Document:
    document = Document(
        pages=[DocumentPage(page_num=1, content="body")],
        metadata=DocumentMetadata(filename="a.pdf", filesize=1, filetype="pdf"),
        picture_outcome=outcome,
    )
    document.chunked_pages = [
        DocumentPageChunk(chunk_content="c", chunk_num=0, page_num=1, content="c")
    ]
    return document


def _ingester(processor: MagicMock) -> IngestionService:
    store = MagicMock(insert_document=AsyncMock(), delete_document=AsyncMock())
    return IngestionService(processor=processor, vector_store=store)


class TestTheResultCarriesTheWarning:
    @pytest.mark.parametrize(
        ("outcome", "expected"),
        [
            (PictureOutcome(failed=2, total=5), WARNED),
            (PictureOutcome(failed=0, total=5), None),
            (None, None),
        ],
        ids=["some-failed", "none-failed", "none-attempted"],
    )
    async def test_it_counts_the_pictures_that_failed(
        self, outcome: PictureOutcome | None, expected: IngestionWarnings | None
    ) -> None:
        processor = MagicMock(process_file=AsyncMock(return_value=_document(outcome)))
        store = MagicMock(insert_document=AsyncMock(), delete_document=AsyncMock())
        store.find_existing_document = AsyncMock(return_value=None)
        service = IngestionService(processor=processor, vector_store=store)

        result = await service.ingest_file(
            filepath=Path("a.pdf"), collection_name="docs", replace=False
        )

        assert result.status is IngestionStatus.DONE
        assert result.warnings == expected

    async def test_a_model_that_cannot_be_used_is_named_as_the_cause(self) -> None:
        unusable = ImageModelUnusable(message="The image description model cannot be used (X)")
        processor = MagicMock(process_file=AsyncMock(side_effect=unusable))

        result = await _ingester(processor).ingest_file(
            filepath=Path("a.pdf"), collection_name="docs"
        )

        assert result.refused
        assert result.model_unusable

    async def test_any_other_failure_is_not(self) -> None:
        processor = MagicMock(process_file=AsyncMock(side_effect=ValueError("unreadable")))

        result = await _ingester(processor).ingest_file(
            filepath=Path("a.pdf"), collection_name="docs"
        )

        assert not result.model_unusable

    @pytest.mark.security
    async def test_provider_text_reaches_neither_the_warning_nor_the_log(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A real pass: the model fails with provider text in its error, and the
        counts are all that is left of it."""

        def refuse(*_args: object) -> NoReturn:
            raise ModelServerError("m", SECRET)

        describer = PydanticAIImageDescriber(model=FunctionModel(refuse))
        document = Document(
            pages=[
                DocumentPage(
                    page_num=1,
                    content="Text.\n\n<!-- agenticos:picture 00000000-0000-0000-0000-000000000000 -->",
                    images=[
                        DocumentImage(
                            image_id="00000000-0000-0000-0000-000000000000",
                            page_num=1,
                            image_bytes=b"a",
                        )
                    ],
                )
            ],
            metadata=DocumentMetadata(filename="a.pdf", filesize=1, filetype="pdf"),
        )
        processor = DocumentProcessor(RAGSettings(), describer)

        async def process_file(_path: Path) -> Document:
            processed = await process(processor, document)
            processed.chunked_pages = []
            return processed

        service = _ingester(MagicMock(process_file=process_file))
        service.store.find_existing_document = AsyncMock(return_value=None)
        with caplog.at_level(logging.DEBUG):
            result = await service.ingest_file(
                filepath=Path("a.pdf"), collection_name="docs", replace=False
            )

        assert result.warnings == IngestionWarnings(
            image_description=PictureFailures(failed=1, total=1)
        )
        assert SECRET not in result.model_dump_json()
        assert SECRET not in caplog.text


class TestCompletionAlwaysWritesTheColumn:
    @staticmethod
    def _current() -> MagicMock:
        return MagicMock(
            id=uuid.uuid4(),
            collection_name="docs",
            knowledge_base_id=None,
            organization_id=None,
            ingestion_attempt=1,
        )

    async def _complete(self, monkeypatch, warnings: IngestionWarnings | None) -> AsyncMock:
        update = AsyncMock()
        monkeypatch.setattr(rag_document_repo, "update_status", update)
        monkeypatch.setattr(rag_document_repo, "get_by_id", AsyncMock(return_value=self._current()))
        await RAGDocumentService(MagicMock()).complete_ingestion(
            str(uuid.uuid4()),
            vector_document_id="vec",
            chunk_count=1,
            replaced_document_id=None,
            warnings=warnings,
            attempt=1,
        )
        return update

    async def test_the_counts_are_written(self, monkeypatch) -> None:
        update = await self._complete(monkeypatch, WARNED)

        assert update.await_args.kwargs["ingestion_warnings"] == STORED
        assert not update.await_args.kwargs.get("clear_ingestion_warnings")

    @pytest.mark.parametrize("warnings", [None, IngestionWarnings()], ids=["none", "empty"])
    async def test_nothing_to_report_clears_the_column(
        self, monkeypatch, warnings: IngestionWarnings | None
    ) -> None:
        update = await self._complete(monkeypatch, warnings)

        assert update.await_args.kwargs["ingestion_warnings"] is None
        assert update.await_args.kwargs["clear_ingestion_warnings"] is True

    def test_a_caller_cannot_leave_it_out(self) -> None:
        parameter = inspect.signature(RAGDocumentService.complete_ingestion).parameters["warnings"]

        assert parameter.kind is inspect.Parameter.KEYWORD_ONLY
        assert parameter.default is inspect.Parameter.empty

    async def test_a_retry_clears_what_the_last_attempt_found(self, monkeypatch, tmp_path) -> None:
        document = SimpleNamespace(
            id=uuid.uuid4(),
            status="error",
            storage_path="rag/docs/a.pdf",
            collection_name="docs",
            filename="a.pdf",
            ingestion_attempt=1,
            parse_state=None,
            organization_id=uuid.uuid4(),
            knowledge_base_id=uuid.uuid4(),
            filetype="pdf",
            ingestion_config={},
            ingestion_override=None,
            image_description_model=None,
        )
        update = AsyncMock(
            return_value=SimpleNamespace(**{**vars(document), "ingestion_attempt": 2})
        )
        monkeypatch.setattr(rag_document_repo, "get_by_id", AsyncMock(return_value=document))
        monkeypatch.setattr(rag_document_repo, "update_status", update)
        monkeypatch.setattr(
            "app.services.rag_document.knowledge_base_repo.get_by_id",
            AsyncMock(return_value=SimpleNamespace(scope="org", ingestion_config={})),
        )
        monkeypatch.setattr(
            "app.services.rag_document.get_file_storage",
            lambda: SimpleNamespace(load=AsyncMock(return_value=b"x")),
        )
        service = RAGDocumentService(MagicMock())
        monkeypatch.setattr(service, "_take_current_settings", AsyncMock())
        monkeypatch.setattr(service, "_queue_parse", AsyncMock())

        await service.retry_ingestion(str(document.id))

        assert update.await_args.kwargs["clear_ingestion_warnings"] is True


class TestTheListingShowsIt:
    @staticmethod
    def _row(warnings: dict[str, object] | None) -> MagicMock:
        return MagicMock(
            id=uuid.uuid4(),
            collection_name="docs",
            filename="a.pdf",
            filesize=1,
            filetype="pdf",
            status="done",
            error_message=None,
            vector_document_id="vec",
            chunk_count=1,
            storage_path="p",
            parsed_content_path=None,
            created_at=datetime.now(UTC),
            completed_at=None,
            ingestion_config={"pdf_parser": "pymupdf"},
            image_description_model=None,
            embedding_model=None,
            ingestion_override=None,
            organizational_unit=None,
            ingestion_warnings=warnings,
            parse_state=None,
        )

    def test_a_warning_reaches_the_item(self) -> None:
        item = _tracked_item(self._row(STORED))

        assert item.ingestion_warnings == WARNED
        assert item.model_dump()["ingestion_warnings"] == {
            "image_description": {"failed": 2, "total": 5}
        }

    def test_a_document_without_one_has_none(self) -> None:
        assert _tracked_item(self._row(None)).ingestion_warnings is None

    @pytest.mark.parametrize(("minutes_ago", "stalled"), [(1, False), (6, True)])
    def test_a_processing_document_shows_its_latest_milestone(
        self, minutes_ago: int, stalled: bool
    ) -> None:
        row = self._row(None)
        row.status = "processing"
        row.ingestion_attempt = 2
        milestone = datetime.now(UTC) - timedelta(minutes=minutes_ago)
        row.ingestion_progress = {
            "stage": "reading_pages",
            "completed": 3,
            "total": 10,
            "milestone_at": milestone.isoformat(),
            "dispatch_attempt": 2,
            "queue_attempt": 1,
        }

        progress = _tracked_item(row).ingestion_progress

        assert progress is not None
        assert (progress.stage, progress.completed, progress.total) == ("reading_pages", 3, 10)
        assert progress.milestone_at == milestone
        assert progress.may_be_stuck is stalled
        row.ingestion_attempt += 1
        row.updated_at = datetime.now(UTC)
        assert _tracked_item(row).ingestion_progress is None

    @pytest.mark.parametrize("previous_snapshot", [False, True])
    def test_a_processing_document_can_stall_before_its_first_milestone(
        self, previous_snapshot: bool
    ) -> None:
        row = self._row(None)
        row.status = "processing"
        row.ingestion_attempt = 2
        row.updated_at = datetime.now(UTC) - timedelta(minutes=6)
        if previous_snapshot:
            row.ingestion_progress = {
                "stage": "indexing",
                "completed": None,
                "total": None,
                "milestone_at": datetime.now(UTC).isoformat(),
                "dispatch_attempt": 1,
                "queue_attempt": 1,
            }

        progress = _tracked_item(row).ingestion_progress

        assert progress is not None
        assert progress.may_be_stuck
        assert progress.milestone_at == row.updated_at

    def test_a_document_still_queued_is_waiting_not_stuck(self) -> None:
        row = self._row(None)
        row.status = "processing"
        row.ingestion_attempt = 2
        row.updated_at = datetime.now(UTC) - timedelta(minutes=6)
        row.ingestion_progress = None

        progress = _tracked_item(row, [("queued", None)]).ingestion_progress

        assert progress is not None
        assert progress.stage == "waiting"
        assert progress.may_be_stuck is False

        started = _tracked_item(row, [("queued", None), ("running", None)]).ingestion_progress
        assert started is not None
        assert started.stage == "parsing"
        assert started.may_be_stuck is True

    @pytest.mark.parametrize(("started_minutes_ago", "stalled"), [(1, False), (6, True)])
    def test_a_started_document_counts_from_when_its_worker_took_it(
        self, started_minutes_ago: int, stalled: bool
    ) -> None:
        row = self._row(None)
        row.status = "processing"
        row.ingestion_attempt = 2
        # Uploaded 20 minutes ago, but a worker only just picked it up.
        row.updated_at = datetime.now(UTC) - timedelta(minutes=20)
        row.ingestion_progress = None
        started_at = datetime.now(UTC) - timedelta(minutes=started_minutes_ago)

        progress = _tracked_item(row, [("running", started_at)]).ingestion_progress

        if not stalled:
            assert progress is None
        else:
            assert progress is not None
            assert progress.stage == "parsing"
            assert progress.may_be_stuck is True
            assert progress.milestone_at == started_at


def _done(warnings: IngestionWarnings | None = WARNED) -> IngestionResult:
    return IngestionResult(
        status=IngestionStatus.DONE, document_id="vec", chunk_count=1, warnings=warnings
    )


@asynccontextmanager
async def _session() -> AsyncIterator[MagicMock]:
    yield MagicMock()


class TestEveryPathThatCompletesAnIngestPassesTheWarning:
    async def test_an_upload(self) -> None:
        record = MagicMock(
            organization_id=uuid.uuid4(), ingestion_config={}, knowledge_base_id=None
        )
        documents = MagicMock(
            get_document=AsyncMock(return_value=record),
            complete_ingestion=AsyncMock(return_value=True),
        )

        @asynccontextmanager
        async def pipeline(**_kwargs: object) -> AsyncIterator[MagicMock]:
            yield MagicMock(ingest_file=AsyncMock(return_value=_done()))

        with (
            patch.object(rag_tasks, "get_worker_db_context", _session),
            patch("app.services.rag_document.RAGDocumentService", return_value=documents),
            patch.object(rag_tasks, "assert_organization_within_budget", new=AsyncMock()),
            patch.object(rag_tasks, "_ingestion_service", new=pipeline),
            patch.object(rag_tasks, "_record_embedding_spend", new=AsyncMock()),
        ):
            await rag_tasks._run_ingestion(str(uuid.uuid4()), "docs", "q/a.pdf", "a.pdf", False, 1)

        assert documents.complete_ingestion.await_args.kwargs["warnings"] == WARNED

    @pytest.mark.parametrize("warnings", [WARNED, None])
    async def test_a_sync(self, warnings: IngestionWarnings | None) -> None:
        documents = MagicMock(
            complete_ingestion=AsyncMock(return_value=True), discard_untracked=AsyncMock()
        )

        with (
            patch.object(rag_tasks, "get_worker_db_context", new=_session),
            patch("app.services.rag_document.RAGDocumentService", return_value=documents),
        ):
            await rag_tasks._settle_document_row(
                str(uuid.uuid4()),
                _done(warnings),
                ingester=MagicMock(scope=VectorScope(tenant=None)),
                collection_name="docs",
            )

        assert documents.complete_ingestion.await_args.kwargs["warnings"] == warnings

    async def test_a_cli_source(self, monkeypatch, tmp_path: Path) -> None:
        class _Source(BaseDocumentSource):
            SOURCE = Source.LOCAL

            async def list_files(self, path: str = "", extensions=None) -> list[SourceFile]:
                return []

            async def download_file(self, file_id: str, dest_dir: Path) -> Path:
                return dest_dir

        documents = MagicMock(
            hold_ingestion_name=AsyncMock(),
            create_document=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            complete_ingestion=AsyncMock(return_value=True),
        )
        monkeypatch.setattr("app.services.rag.sources.base.get_db_context", _session)
        monkeypatch.setattr(
            "app.services.rag.sources.base.RAGDocumentService", lambda _db: documents
        )
        local = tmp_path / "a.md"
        local.write_text("x")
        ingestion = MagicMock(
            ingest_file=AsyncMock(return_value=_done()),
            existing_document=AsyncMock(return_value=MagicMock(document_id=None)),
        )

        await _Source()._ingest_tracked(ingestion, local, "docs", "a.md")

        assert documents.complete_ingestion.await_args.kwargs["warnings"] == WARNED

    async def test_the_ingest_command(self, monkeypatch, tmp_path: Path) -> None:
        from app.commands import rag as rag_command

        (tmp_path / "a.md").write_text("x")
        documents = MagicMock(
            hold_ingestion_name=AsyncMock(),
            create_document=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            complete_ingestion=AsyncMock(return_value=True),
            discard_untracked=AsyncMock(),
        )
        ingestion = MagicMock(
            scope=VectorScope(tenant=None),
            existing_document=AsyncMock(
                return_value=MagicMock(document_id=None, content_hash=None)
            ),
            ingest_file=AsyncMock(return_value=_done()),
        )
        monkeypatch.setattr(rag_command, "get_db_context", _session)
        monkeypatch.setattr(rag_command, "RAGDocumentService", lambda _db: documents)
        monkeypatch.setattr(
            rag_command,
            "RAGSyncService",
            lambda _db: MagicMock(
                create_sync_log=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
                complete_sync=AsyncMock(),
            ),
        )

        await rag_command.ingest_path_async(
            path=str(tmp_path),
            collection="docs",
            recursive=True,
            vector_store=MagicMock(create_collection=AsyncMock()),
            processor=MagicMock(),
            ingestion=ingestion,
        )

        assert documents.complete_ingestion.await_args.kwargs["warnings"] == WARNED


@pytest.mark.parametrize("failed", [0, 1, 2])
async def test_retry_only_replaces_an_improved_index_under_its_own_id(failed: int) -> None:
    document = _document(PictureOutcome(failed=failed, total=5))
    processor = MagicMock(process_file=AsyncMock(return_value=document))
    store = MagicMock(insert_document=AsyncMock(), delete_document=AsyncMock())
    service = IngestionService(processor=processor, vector_store=store)
    result = await service.ingest_file(
        filepath=Path("a.pdf"),
        collection_name="docs",
        rag_document_id=uuid.uuid4(),
        picture_retry=PictureRetry("published", 2, PictureFailures(failed=2, total=5)),
    )
    store.delete_document.assert_not_awaited()
    if failed == 2:
        assert result.refused
        store.insert_document.assert_not_awaited()
    else:
        assert result.document_id == "published"
        assert document.chunked_pages and document.chunked_pages[0].parent_doc_id == "published"
        assert store.insert_document.await_args.kwargs["refresh_attempt"] == 2
        expected = IngestionWarnings(image_description=PictureFailures(failed=1, total=5))
        assert result.warnings == (expected if failed else None)


async def test_terminal_picture_retry_failure_keeps_the_index_and_warning(monkeypatch) -> None:
    doc = MagicMock(
        id=uuid.uuid4(),
        status="processing",
        vector_document_id="published",
        ingestion_warnings=STORED,
    )
    monkeypatch.setattr(rag_document_repo, "get_by_id", AsyncMock(return_value=doc))
    update = AsyncMock()
    monkeypatch.setattr(rag_document_repo, "update_status", update)
    await RAGDocumentService(MagicMock()).fail_ingestion(str(doc.id), "Not available", attempt=2)
    assert update.await_args is not None
    assert update.await_args.kwargs == {
        "status": "done",
        "error_message": "Not available",
        "expected_attempt": 2,
        "only_processing": True,
    }
