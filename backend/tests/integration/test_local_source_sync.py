"""A local directory synced into a real collection, with two files of the same bytes.

The local sync ingests with replace on, and the ingest's lookup falls back to a
content-hash match when nothing is stored at a file's own path. A new file with the
same bytes as another therefore took that file's document for its earlier copy and
deleted its vectors and row. This runs the real `_run_sync` against Postgres and
pgvector, with the bag-of-words embedder from the website test.
"""

import uuid
from collections.abc import AsyncGenerator, Iterator
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.db.models.organization import Organization
from app.db.models.rag_document import RAGDocument
from app.db.models.sync_log import SyncLog
from app.db.models.user import User
from app.repositories import sync_log as sync_log_repo
from app.services.rag.filters import RetrievalQuery, UnscopedScope
from app.services.rag.vectorstore import PgVectorStore
from app.worker.tasks import rag_tasks
from tests.integration.test_web_source_sync import _store

pytestmark = pytest.mark.anyio

COLLECTION = "localsync"
WELCOME = b"Welcome to the company handbook."


@pytest.fixture(autouse=True)
async def _clean_runtime_table(engine: AsyncEngine) -> AsyncGenerator[None]:
    """The runtime table is not a model, so the suite's reset does not reach it."""
    async with engine.begin() as conn:
        await conn.execute(text(f"DROP TABLE IF EXISTS rag_{COLLECTION}"))
    yield
    async with engine.begin() as conn:
        await conn.execute(text(f"DROP TABLE IF EXISTS rag_{COLLECTION}"))


@pytest.fixture
def _vectors() -> Iterator[None]:
    def store_on(**kwargs: Any) -> PgVectorStore:
        return _store(kwargs["engine"])

    with patch.object(rag_tasks, "VectorStore", side_effect=store_on):
        yield


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    (tmp_path / "a" / "welcome.md").write_bytes(WELCOME)
    (tmp_path / "b" / "notes.md").write_bytes(b"Laptops are replaced every three years.")
    return tmp_path


async def _base(engine: AsyncEngine) -> str:
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        user = User(email=f"{uuid.uuid4()}@example.com", hashed_password="x", full_name="Ada")
        db.add(user)
        await db.flush()
        organization = Organization(
            name="Contoso", slug=f"contoso-{uuid.uuid4().hex[:8]}", created_by_user_id=user.id
        )
        db.add(organization)
        await db.flush()
        base = KnowledgeBase(
            id=uuid.uuid4(),
            name=COLLECTION,
            scope=KBScope.ORG.value,
            collection_name=COLLECTION,
            embedding_model="text-embedding-3-small",
            embedding_dim=1536,
            organization_id=organization.id,
            visibility="org",
        )
        db.add(base)
        await db.commit()
        return str(base.id)


async def _sync(engine: AsyncEngine, folder: Path, base_id: str, mode: str) -> SyncLog:
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        log = await sync_log_repo.create(
            db,
            source="local",
            collection_name=COLLECTION,
            mode=mode,
            knowledge_base_id=uuid.UUID(base_id),
        )
        await db.commit()
        log_id = log.id
    await rag_tasks._run_sync(str(log_id), "local", COLLECTION, mode, str(folder), base_id)
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        finished = await db.get(SyncLog, log_id)
        assert finished is not None
        return finished


async def _tracked(db: AsyncSession) -> set[str]:
    rows = await db.execute(
        select(RAGDocument.source_path).where(
            RAGDocument.collection_name == COLLECTION, RAGDocument.status == "done"
        )
    )
    return {Path(path).name for (path,) in rows.all() if path}


async def _searchable(engine: AsyncEngine) -> set[str]:
    results = await _store(engine).search(
        COLLECTION, "welcome company handbook", RetrievalQuery(scope=UnscopedScope()), limit=10
    )
    return {Path(r.metadata.get("source_path", "")).name for r in results}


@pytest.mark.security
@pytest.mark.parametrize(
    ("mode", "counts", "kept"),
    [
        # A new file is ingested beside the one it copies.
        ("new_only", ("done", 1, 0, 2), {"welcome.md", "notes.md", "copy.md"}),
        # Both earlier files replace only their own documents; the copy is its own.
        ("full", ("done", 1, 2, 0), {"welcome.md", "notes.md", "copy.md"}),
        # A file with no document is not this mode's to add, and nothing is touched.
        ("update_only", ("done", 0, 0, 3), {"welcome.md", "notes.md"}),
    ],
)
async def test_a_new_copy_of_a_synced_file_never_replaces_it(
    engine: AsyncEngine,
    db: AsyncSession,
    folder: Path,
    _vectors: None,
    mode: str,
    counts: tuple[str, int, int, int],
    kept: set[str],
) -> None:
    base_id = await _base(engine)
    await _sync(engine, folder, base_id, "new_only")
    (folder / "b" / "copy.md").write_bytes(WELCOME)

    second = await _sync(engine, folder, base_id, mode)

    assert (second.status, second.ingested, second.updated, second.skipped) == counts
    await db.rollback()
    assert await _tracked(db) == kept
    assert {"welcome.md"} | (kept & {"copy.md"}) <= await _searchable(engine)
