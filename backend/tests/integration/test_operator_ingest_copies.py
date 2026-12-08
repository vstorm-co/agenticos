"""The operator ingest paths, with two files of the same bytes in one collection.

`rag-ingest` (`ingest_path_async`) and the `rag-sync-*` sources (`BaseDocumentSource`)
ingest with replace on. The ingest's lookup falls back to a content-hash match when
nothing is stored at a file's own path, so a file with the same bytes as another took
that file's document for its own earlier copy and deleted its vectors and row. Real
Postgres and pgvector, the real parser for Markdown, the website test's embedder.
"""

import contextlib
import shutil
import uuid
from collections.abc import AsyncGenerator, AsyncIterator
from pathlib import Path
from typing import ClassVar
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import settings
from app.db.models.rag_document import RAGDocument
from app.services.rag.documents import DocumentProcessor
from app.services.rag.filters import RetrievalQuery, Source, UnscopedScope
from app.services.rag.ingestion import IngestionService
from app.services.rag.sources import base as source_base
from app.services.rag.sources.base import BaseDocumentSource, SourceFile
from app.services.rag.vectorstore import VectorScope
from tests.integration.test_web_source_sync import _store

pytestmark = pytest.mark.anyio

WELCOME = b"Welcome to the company handbook."


@pytest.fixture
async def collection(engine: AsyncEngine) -> AsyncGenerator[str]:
    name = f"copies{uuid.uuid4().hex[:12]}"
    yield name
    async with engine.begin() as conn:
        await conn.execute(text(f"DROP TABLE IF EXISTS rag_{name}"))


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    root = tmp_path / "docs"
    (root / "a").mkdir(parents=True)
    (root / "b").mkdir()
    (root / "a" / "welcome.md").write_bytes(WELCOME)
    (root / "b" / "notes.md").write_bytes(b"Laptops are replaced every three years.")
    return root


@pytest.fixture
def sessions(engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch) -> None:
    """The operator paths open their own sessions; here they open the test database's."""
    factory = async_sessionmaker(engine, expire_on_commit=False)

    @contextlib.asynccontextmanager
    async def session() -> AsyncIterator[AsyncSession]:
        async with factory() as db:
            yield db
            await db.commit()

    from app.commands import rag as rag_command

    monkeypatch.setattr(rag_command, "get_db_context", session)
    monkeypatch.setattr(source_base, "get_db_context", session)
    logs = MagicMock(
        create_sync_log=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
        complete_sync=AsyncMock(),
    )
    monkeypatch.setattr(rag_command, "RAGSyncService", lambda _db: logs)


def _ingester(engine: AsyncEngine) -> IngestionService:
    return IngestionService(
        DocumentProcessor(settings.rag), _store(engine), scope=VectorScope(tenant=None)
    )


async def _held(engine: AsyncEngine, collection: str) -> tuple[set[str], set[str]]:
    """The names whose rows are done, and the names whose chunks a search finds."""
    async with async_sessionmaker(engine)() as db:
        rows = await db.execute(
            select(RAGDocument.source_path).where(
                RAGDocument.collection_name == collection, RAGDocument.status == "done"
            )
        )
        tracked = {Path(path).name for (path,) in rows.all() if path}
    results = await _store(engine).search(
        collection, "welcome company handbook", RetrievalQuery(scope=UnscopedScope()), limit=10
    )
    return tracked, {Path(r.metadata.get("source_path", "")).name for r in results}


@pytest.mark.security
@pytest.mark.parametrize("mode", ["full", "new_only"])
async def test_rag_ingest_keeps_both_copies(
    engine: AsyncEngine, folder: Path, collection: str, sessions: None, mode: str
) -> None:
    from app.commands import rag as rag_command

    ingestion = _ingester(engine)
    await rag_command.ingest_path_async(
        str(folder), collection, True, ingestion.store, MagicMock(), ingestion
    )
    (folder / "b" / "copy.md").write_bytes(WELCOME)

    await rag_command.ingest_path_async(
        str(folder), collection, True, ingestion.store, MagicMock(), ingestion, sync_mode=mode
    )

    tracked, searchable = await _held(engine, collection)
    assert tracked == {"welcome.md", "notes.md", "copy.md"}
    assert {"welcome.md", "copy.md"} <= searchable


class _Folder(BaseDocumentSource):
    """A source over a local folder, listing each file by its path."""

    SOURCE: ClassVar[Source] = Source.S3

    def __init__(self, root: Path) -> None:
        self.root = root

    async def list_files(
        self, path: str = "", extensions: list[str] | None = None
    ) -> list[SourceFile]:
        return [
            SourceFile(id=str(f), name=f.name, path=f"s3://bucket/{f.relative_to(self.root)}")
            for f in sorted(self.root.rglob("*.md"))
        ]

    async def download_file(self, file_id: str, dest_dir: Path) -> Path:
        target = dest_dir / uuid.uuid4().hex / Path(file_id).name
        target.parent.mkdir()
        shutil.copyfile(file_id, target)
        return target


@pytest.mark.security
async def test_a_source_sync_keeps_both_copies(
    engine: AsyncEngine, folder: Path, collection: str, sessions: None
) -> None:
    (folder / "b" / "copy.md").write_bytes(WELCOME)
    ingestion = _ingester(engine)

    first = await _Folder(folder).sync(collection, ingestion)
    second = await _Folder(folder).sync(collection, ingestion)

    assert (first.ingested, first.failed, second.ingested, second.failed) == (3, 0, 3, 0)
    tracked, searchable = await _held(engine, collection)
    assert tracked == {"welcome.md", "notes.md", "copy.md"}
    assert {"welcome.md", "copy.md"} <= searchable
