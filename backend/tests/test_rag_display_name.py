"""A synced file is indexed under the name its source gives it, not its address's last segment.

`Ingester.ingest_file` stamped `Path(source_path).name` on every chunk. For an
address that ends in a file's id - `dropbox://id:...`, `gdrive://<id>`,
`sharepoint://<drive>/<item>` - that is the id, which is what search then showed.
The caller can now say the display name. What these also pin is what must not move:
which stored document a file is (the address decides, never the name), and the
names every other address already produced.
"""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.db.vector_tables import VectorScope
from app.repositories import rag_document as rag_document_repo
from app.repositories.rag_document import FILENAME_LENGTH, storable_filename
from app.services.rag.ingestion import IngestionService
from app.services.rag.models import (
    Document,
    DocumentInfo,
    DocumentMetadata,
    DocumentPage,
    DocumentPageChunk,
)
from app.services.rag.vectorstore import BaseVectorStore, PgVectorStore
from app.worker.tasks.rag_tasks import _rename_skipped

pytestmark = pytest.mark.anyio

DROPBOX = "dropbox://id:ukSbLCp5gLkAAAAAAAAADQ"


def _document() -> Document:
    document = Document(
        pages=[DocumentPage(page_num=1, content="body")],
        metadata=DocumentMetadata(filename="scratch.txt", filesize=1, filetype="txt"),
    )
    document.chunked_pages = [
        DocumentPageChunk(
            chunk_content="body", chunk_num=0, page_num=1, content="body", parent_doc_id=document.id
        )
    ]
    return document


async def _ingest(source_path: str, **extra: object) -> tuple[Document, MagicMock]:
    store = MagicMock(
        find_existing_document=AsyncMock(return_value=None),
        insert_document=AsyncMock(return_value=("doc-1", 1)),
    )
    ingester = IngestionService(MagicMock(process_file=AsyncMock(return_value=_document())), store)
    await ingester.ingest_file(
        Path("scratch.txt"), "docs", replace=True, source_path=source_path, **extra
    )
    return store.insert_document.await_args.kwargs["document"], store


class TestTheNameOnTheChunks:
    async def test_the_caller_names_the_document(self) -> None:
        document, _ = await _ingest(DROPBOX, display_name="test.txt")

        assert document.metadata.filename == "test.txt"
        assert document.metadata.source_path == DROPBOX

    async def test_without_a_name_the_last_segment_of_the_address_is_used_as_before(self) -> None:
        document, _ = await _ingest(DROPBOX)

        assert document.metadata.filename == "id:ukSbLCp5gLkAAAAAAAAADQ"

    @pytest.mark.parametrize(
        ("address", "name"),
        [
            ("s3://bucket/a/readme.md", "readme.md"),
            ("gs://bucket/dir/notes.txt", "notes.txt"),
            ("git://repo/docs/guide.md", "guide.md"),
            ("report.pdf", "report.pdf"),
        ],
    )
    async def test_other_addresses_keep_the_name_they_always_had(
        self, address: str, name: str
    ) -> None:
        document, _ = await _ingest(address)

        assert document.metadata.filename == name

    async def test_a_name_with_no_address_changes_nothing(self) -> None:
        document, _ = await _ingest("", display_name="ignored.txt")

        assert document.metadata.filename == "scratch.txt"
        assert not document.metadata.source_path

    async def test_the_stored_document_is_still_found_by_the_address_alone(self) -> None:
        _, store = await _ingest(DROPBOX, display_name="test.txt")

        store.find_existing_document.assert_awaited_once()
        assert store.find_existing_document.await_args.kwargs["source_path"] == DROPBOX


def _lookup(docs: list[DocumentInfo], source_path: str) -> object:
    stub = SimpleNamespace(get_documents=AsyncMock(return_value=docs))
    return BaseVectorStore.find_existing_document(
        stub,  # ty: ignore[invalid-argument-type]
        "docs",
        source_path=source_path,
        content_hash="",
        scope=MagicMock(),
    )


def _doc(document_id: str, filename: str, source_path: str) -> DocumentInfo:
    return DocumentInfo(
        document_id=document_id,
        filename=filename,
        additional_info={"source_path": source_path},
    )


class TestWhichDocumentAFileIs:
    async def test_the_address_beats_the_name_for_a_named_synced_file(self) -> None:
        docs = [_doc("synced", "test.txt", DROPBOX), _doc("other", "test.txt", "test.txt")]

        found = await _lookup(docs, DROPBOX)

        assert found is docs[0]

    async def test_an_upload_is_not_matched_to_a_synced_file_that_shares_its_name(self) -> None:
        """The synced document names its own address, so its name is not a way to it."""
        docs = [_doc("synced", "test.txt", DROPBOX)]

        assert await _lookup(docs, "test.txt") is None

    async def test_an_upload_is_still_found_by_its_name(self) -> None:
        docs = [_doc("upload", "test.txt", "test.txt")]

        found = await _lookup(docs, "folder/test.txt")

        assert found is docs[0]


class TestRenamingAStoredDocument:
    async def test_the_ingester_names_the_chunks_within_its_own_scope(self) -> None:
        store = MagicMock(set_filenames=AsyncMock())
        ingester = IngestionService(MagicMock(), store)

        await ingester.record_filenames("docs", {"doc-1": "renamed.txt"})

        kwargs = store.set_filenames.await_args.kwargs
        assert kwargs["names"] == {"doc-1": "renamed.txt"}
        assert kwargs["scope"] is ingester._scope

    async def test_the_store_binds_the_name_and_confines_the_update_to_the_scope(self) -> None:
        statements: list[tuple[str, dict[str, object]]] = []

        class _Session:
            async def __aenter__(self) -> _Session:
                return self

            async def __aexit__(self, *exc: object) -> None:
                return None

            async def execute(self, statement: object, params: dict[str, object]) -> None:
                statements.append((str(statement), params))

            async def commit(self) -> None:
                return None

        store = PgVectorStore.__new__(PgVectorStore)
        store.async_session = lambda: _Session()  # ty: ignore[invalid-assignment]
        store._collection_exists = AsyncMock(return_value=True)  # ty: ignore[invalid-assignment]
        store._table = lambda name: "rag_docs"  # ty: ignore[invalid-assignment]

        scope = VectorScope(tenant=uuid4(), knowledge_base_id=uuid4())
        names = {f"doc-{n}": f"o'brien-{n}.txt" for n in range(50)}
        await store.set_filenames("docs", names=names, scope=scope)

        assert len(statements) == 1
        sql, params = statements[0]
        assert "jsonb_set" in sql and "'{filename}'" in sql
        assert "unnest(CAST(:docs AS text[]), CAST(:names AS text[]))" in sql
        assert "(metadata->>'organization_id') = :org" in sql
        assert "(metadata->>'knowledge_base_id') = :kb" in sql
        assert dict(zip(params["docs"], params["names"], strict=True)) == names
        assert params["org"] == str(scope.tenant)
        assert "o'brien" not in sql

    async def test_a_missing_collection_is_left_alone(self) -> None:
        store = PgVectorStore.__new__(PgVectorStore)
        store._collection_exists = AsyncMock(return_value=False)  # ty: ignore[invalid-assignment]
        store.async_session = MagicMock()  # ty: ignore[invalid-assignment]

        await store.set_filenames("docs", names={"d": "x"}, scope=MagicMock())

        store.async_session.assert_not_called()

    async def test_nothing_to_name_touches_nothing(self) -> None:
        store = PgVectorStore.__new__(PgVectorStore)
        store._collection_exists = AsyncMock(return_value=True)  # ty: ignore[invalid-assignment]
        store.async_session = MagicMock()  # ty: ignore[invalid-assignment]

        await store.set_filenames("docs", names={}, scope=MagicMock())

        store.async_session.assert_not_called()


class TestANameTheDatabaseCannotStoreIsLeftOut:
    def test_a_nul_byte_or_an_overlong_name_is_not_storable(self) -> None:
        assert storable_filename("report.pdf")
        assert not storable_filename("re\x00port.pdf")
        assert not storable_filename("a" * (FILENAME_LENGTH + 1))

    async def test_the_row_rename_skips_a_name_with_a_nul_byte(self) -> None:
        db = MagicMock(execute=AsyncMock(), flush=AsyncMock())

        await rag_document_repo.refresh_names(
            db,
            sync_source_id=uuid4(),
            scope=MagicMock(),
            names={"vector-a": "a\x00b.md"},
        )

        db.execute.assert_not_awaited()

    async def test_the_chunk_rename_skips_it_too(self) -> None:
        ingester = MagicMock(record_filenames=AsyncMock())

        await _rename_skipped(ingester, "docs", {"vector-a": "a\x00b.md", "vector-b": "b.md"})

        ingester.record_filenames.assert_awaited_once_with("docs", {"vector-b": "b.md"})
