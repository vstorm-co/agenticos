"""A source's own revision of a file lets a sync skip the download, on real Postgres.

A connector that can say whether a file changed without sending it sets
`RemoteFile.revision`. The worker stores it on the document's chunks and, on the
next run, skips a file whose revision is the stored one before any transfer. This
drives the real `_run_source_sync` and the real vector store, with a connector
whose downloads are counted, so what is asserted is what reached the source.
"""

import uuid
from collections.abc import AsyncGenerator, Iterator
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.secret_kinds import StorableSecret
from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.db.models.organization import Organization
from app.db.models.rag_document import RAGDocument
from app.db.models.sync_log import SyncLog
from app.db.models.sync_source import SyncSource
from app.db.models.user import User
from app.repositories import knowledge_base_repo
from app.repositories import sync_log as sync_log_repo
from app.repositories import sync_source as sync_source_repo
from app.repositories.rag_document import CollectionScope
from app.services.rag.connectors import (
    BaseSyncConnector,
    ConnectorConfig,
    RemoteFile,
    RemoteListing,
)
from app.services.rag_document import RAGDocumentService
from app.worker.tasks import rag_tasks
from tests.integration.test_rag_vector_scope_per_base import _ingest, _kb
from tests.integration.test_rag_vector_scope_per_base import _store as _scoped_store
from tests.integration.test_sync_source_removal import _org, _row
from tests.integration.test_sync_source_removal import _source as _removal_source
from tests.integration.test_web_source_sync import _store

pytestmark = pytest.mark.anyio

COLLECTION = "revisionsync"
ROOT = "fake://account/"


class _Revisioned(BaseSyncConnector):
    """A source with a revision per file, counting what it was asked to send."""

    CONNECTOR_TYPE = "fake"

    def __init__(self) -> None:
        self.files: dict[str, tuple[str | None, bytes]] = {}
        self.downloads: list[str] = []
        # A file's address is its id, as a source's is, so a rename changes only this.
        self.names: dict[str, str] = {}

    def put(self, name: str, revision: str | None, content: str) -> None:
        self.files[name] = (revision, content.encode())

    async def list_files(
        self, config: ConnectorConfig, credential: StorableSecret | None
    ) -> RemoteListing:
        return RemoteListing(
            files=[
                RemoteFile(
                    id=name,
                    name=self.names.get(name, name),
                    source_path=f"{ROOT}{name}",
                    revision=revision,
                )
                for name, (revision, _) in self.files.items()
            ]
        )

    async def _fetch(
        self,
        file: RemoteFile,
        dest_path: Path,
        config: ConnectorConfig,
        credential: StorableSecret | None,
    ) -> None:
        self.downloads.append(file.id)
        dest_path.write_bytes(self.files[file.id][1])


@pytest.fixture(autouse=True)
async def _clean_runtime_table(engine: AsyncEngine) -> AsyncGenerator[None]:
    async with engine.begin() as conn:
        await conn.execute(text(f"DROP TABLE IF EXISTS rag_{COLLECTION}"))
    yield
    async with engine.begin() as conn:
        await conn.execute(text(f"DROP TABLE IF EXISTS rag_{COLLECTION}"))


@pytest.fixture
def connector() -> Iterator[_Revisioned]:
    fake = _Revisioned()

    def store_on(**kwargs: Any) -> Any:
        return _store(kwargs["engine"])

    with (
        patch.object(rag_tasks, "VectorStore", side_effect=store_on),
        patch.dict(rag_tasks.CONNECTOR_REGISTRY, {"fake": lambda: fake}),
        patch.object(rag_tasks, "_connector_credential", new=AsyncMock(return_value=(None, None))),
    ):
        yield fake


async def _source(engine: AsyncEngine) -> str:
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
        await db.flush()
        source = await sync_source_repo.create(
            db,
            name="Account",
            connector_type="fake",
            config={},
            organization_id=organization.id,
            collection_name=COLLECTION,
            knowledge_base_id=base.id,
        )
        await db.commit()
        return str(source.id)


async def _sync(engine: AsyncEngine, source_id: str, *, mode: str = "new_only") -> SyncLog:
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        source = await db.get(SyncSource, uuid.UUID(source_id))
        assert source is not None
        source.sync_mode = mode
        log = await sync_log_repo.create(
            db,
            source="fake",
            collection_name=COLLECTION,
            mode=mode,
            sync_source_id=uuid.UUID(source_id),
            knowledge_base_id=source.knowledge_base_id,
            organization_id=source.organization_id,
        )
        await db.commit()
        log_id = log.id
    await rag_tasks._run_source_sync(source_id, sync_log_id=str(log_id))
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        finished = await db.get(SyncLog, log_id)
        assert finished is not None
        return finished


async def _stored_revisions(engine: AsyncEngine) -> dict[str, str | None]:
    async with engine.begin() as conn:
        rows = await conn.execute(
            text(
                "SELECT DISTINCT metadata->>'filename', metadata->>'source_revision' "
                "FROM rag_revisionsync"
            )
        )
        return dict(rows.all())


async def test_a_second_run_with_equal_revisions_downloads_nothing(
    engine: AsyncEngine, connector: _Revisioned
) -> None:
    connector.put("a.md", "r1", "Annual leave is twenty days.")
    connector.put("b.md", "r1", "Laptops are replaced every three years.")
    source_id = await _source(engine)

    first = await _sync(engine, source_id)
    assert (first.ingested, first.skipped) == (2, 0)
    assert sorted(connector.downloads) == ["a.md", "b.md"]
    assert await _stored_revisions(engine) == {"a.md": "r1", "b.md": "r1"}
    connector.downloads.clear()

    second = await _sync(engine, source_id)

    assert (second.ingested, second.updated, second.skipped, second.failed) == (0, 0, 2, 0)
    assert connector.downloads == []


async def test_an_edited_file_is_downloaded_and_the_others_are_not(
    engine: AsyncEngine, connector: _Revisioned
) -> None:
    connector.put("a.md", "r1", "Annual leave is twenty days.")
    connector.put("b.md", "r1", "Laptops are replaced every three years.")
    source_id = await _source(engine)
    await _sync(engine, source_id)
    connector.downloads.clear()

    connector.put("a.md", "r2", "Annual leave is now thirty days.")
    second = await _sync(engine, source_id)

    assert (second.updated, second.skipped) == (1, 1)
    assert connector.downloads == ["a.md"]
    assert await _stored_revisions(engine) == {"a.md": "r2", "b.md": "r1"}


async def test_a_full_run_downloads_every_file_whatever_the_revisions(
    engine: AsyncEngine, connector: _Revisioned
) -> None:
    connector.put("a.md", "r1", "Annual leave is twenty days.")
    source_id = await _source(engine)
    await _sync(engine, source_id)
    connector.downloads.clear()

    await _sync(engine, source_id, mode="full")

    assert connector.downloads == ["a.md"]


async def test_an_equal_revision_with_no_stored_document_is_downloaded(
    engine: AsyncEngine, connector: _Revisioned
) -> None:
    source_id = await _source(engine)
    connector.put("a.md", "r1", "Annual leave is twenty days.")
    await _sync(engine, source_id)
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM rag_revisionsync"))
        await conn.execute(text("DELETE FROM rag_documents"))
    connector.downloads.clear()

    again = await _sync(engine, source_id)

    assert again.ingested == 1
    assert connector.downloads == ["a.md"]


async def test_a_hash_skip_writes_the_revision_back_and_the_next_run_skips_the_download(
    engine: AsyncEngine, connector: _Revisioned
) -> None:
    # Ingested with no revision, as every document was before revisions existed.
    connector.put("a.md", None, "Annual leave is twenty days.")
    source_id = await _source(engine)
    await _sync(engine, source_id)
    connector.downloads.clear()

    connector.put("a.md", "r1", "Annual leave is twenty days.")
    second = await _sync(engine, source_id)

    assert (second.skipped, second.updated) == (1, 0)
    assert connector.downloads == ["a.md"], "no stored revision: behaves as before"
    assert await _stored_revisions(engine) == {"a.md": "r1"}
    connector.downloads.clear()

    third = await _sync(engine, source_id)

    assert third.skipped == 1
    assert connector.downloads == []


async def test_a_file_without_a_revision_is_downloaded_and_hashed_every_run(
    engine: AsyncEngine, connector: _Revisioned
) -> None:
    connector.put("a.md", None, "Annual leave is twenty days.")
    source_id = await _source(engine)
    await _sync(engine, source_id)
    connector.downloads.clear()

    second = await _sync(engine, source_id)

    assert second.skipped == 1
    assert connector.downloads == ["a.md"]


@pytest.mark.security
async def test_a_revision_is_written_to_the_documents_own_base_only(engine: AsyncEngine) -> None:
    store = _scoped_store(engine)
    mine = _kb(KBScope.ORG, uuid.uuid4())
    theirs = _kb(KBScope.ORG, uuid.uuid4())
    with patch.object(knowledge_base_repo, "hold_key_share", AsyncMock(return_value=True)):
        document_id = await _ingest(store, mine, "Annual leave is twenty days.")
    try:
        await store.set_source_revision(
            "handbook", document_id=document_id, revision="stolen", scope=theirs.vector_scope
        )
        assert await _revision_of(document_id, engine) == ""

        await store.set_source_revision(
            "handbook", document_id=document_id, revision="r1", scope=mine.vector_scope
        )
        assert await _revision_of(document_id, engine) == "r1"
    finally:
        async with engine.begin() as conn:
            await conn.execute(text("DROP TABLE IF EXISTS rag_handbook"))


async def _revision_of(document_id: str, engine: AsyncEngine) -> str | None:
    async with engine.begin() as conn:
        row = await conn.execute(
            text(
                "SELECT DISTINCT metadata->>'source_revision' FROM rag_handbook "
                "WHERE parent_doc_id = :doc"
            ),
            {"doc": document_id},
        )
        return row.scalar_one()


async def _filenames(db: AsyncSession) -> set[str]:
    rows = await db.execute(
        select(RAGDocument.filename).where(RAGDocument.collection_name == COLLECTION)
    )
    return set(rows.scalars().all())


async def test_a_renamed_file_shows_its_new_name_without_being_downloaded(
    engine: AsyncEngine, db: AsyncSession, connector: _Revisioned
) -> None:
    connector.put("a.md", "r1", "Annual leave is twenty days.")
    source_id = await _source(engine)
    await _sync(engine, source_id)
    assert await _filenames(db) == {"a.md"}
    connector.downloads.clear()

    # The file keeps its address and its revision, as a source's must on a rename.
    connector.names["a.md"] = "leave.md"
    renamed = await _sync(engine, source_id)

    assert connector.downloads == []
    assert (renamed.skipped, renamed.updated, renamed.removed) == (1, 0, 0)
    assert await _filenames(db) == {"leave.md"}


async def _chunk_names(db: AsyncSession) -> set[str]:
    # The table name is this module's own constant.
    query = f"SELECT DISTINCT metadata->>'filename' FROM rag_{COLLECTION}"  # noqa: S608
    rows = await db.execute(text(query))
    return set(rows.scalars().all())


async def test_the_chunks_carry_the_sources_name_and_follow_a_rename(
    engine: AsyncEngine, db: AsyncSession, connector: _Revisioned
) -> None:
    """The address is what a source's file is called by here, like Dropbox's id; the name
    the source reports is what search shows, and it moves when the file is renamed."""
    connector.put("id-1", "r1", "Annual leave is twenty days.")
    connector.names["id-1"] = "leave.md"
    source_id = await _source(engine)
    await _sync(engine, source_id)
    assert await _chunk_names(db) == {"leave.md"}

    connector.names["id-1"] = "holidays.md"
    renamed = await _sync(engine, source_id)

    assert (renamed.skipped, renamed.updated) == (1, 0)
    assert await _chunk_names(db) == {"holidays.md"}
    assert await _filenames(db) == {"holidays.md"}


async def test_every_renamed_file_follows_in_the_one_batched_update(
    engine: AsyncEngine, db: AsyncSession, connector: _Revisioned
) -> None:
    for n in range(3):
        connector.put(f"id-{n}", "r1", f"Policy number {n}.")
        connector.names[f"id-{n}"] = f"old-{n}.md"
    source_id = await _source(engine)
    await _sync(engine, source_id)

    for n in range(3):
        connector.names[f"id-{n}"] = f"new-{n}.md"
    connector.names["id-2"] = "o'brien.md"
    renamed = await _sync(engine, source_id)

    assert (renamed.skipped, renamed.failed) == (3, 0)
    assert await _chunk_names(db) == {"new-0.md", "new-1.md", "o'brien.md"}


@pytest.mark.security
async def test_chunks_are_renamed_in_the_documents_own_base_only(engine: AsyncEngine) -> None:
    store = _scoped_store(engine)
    mine = _kb(KBScope.ORG, uuid.uuid4())
    theirs = _kb(KBScope.ORG, uuid.uuid4())
    with patch.object(knowledge_base_repo, "hold_key_share", AsyncMock(return_value=True)):
        document_id = await _ingest(store, mine, "Annual leave is twenty days.")
    try:
        await store.set_filenames(
            "handbook", names={document_id: "stolen.md"}, scope=theirs.vector_scope
        )
        assert await _name_of(document_id, engine) != "stolen.md"

        await store.set_filenames(
            "handbook", names={document_id: "leave.md"}, scope=mine.vector_scope
        )
        assert await _name_of(document_id, engine) == "leave.md"
    finally:
        async with engine.begin() as conn:
            await conn.execute(text("DROP TABLE IF EXISTS rag_handbook"))


async def _name_of(document_id: str, engine: AsyncEngine) -> str | None:
    async with engine.begin() as conn:
        row = await conn.execute(
            text(
                "SELECT DISTINCT metadata->>'filename' FROM rag_handbook WHERE parent_doc_id = :doc"
            ),
            {"doc": document_id},
        )
        return row.scalar_one()


class TestRefreshingNames:
    async def test_a_claimed_row_takes_the_name_and_nothing_else_does(
        self, db: AsyncSession
    ) -> None:
        mine_org, other_org = await _org(db), await _org(db)
        mine = await _removal_source(db, mine_org)
        other_base = await _removal_source(db, other_org)
        claimed = await _row(
            db,
            organization_id=mine_org.id,
            source_path="fake://a.md",
            sync_source_id=mine.id,
            vector_document_id="vec-a",
        )
        unclaimed = await _row(
            db,
            organization_id=mine_org.id,
            source_path="fake://b.md",
            sync_source_id=None,
            vector_document_id="vec-b",
        )
        elsewhere = await _row(
            db,
            organization_id=other_org.id,
            source_path="fake://a.md",
            sync_source_id=other_base.id,
            vector_document_id="vec-a",
        )
        for row, source in ((claimed, mine), (unclaimed, mine), (elsewhere, other_base)):
            row.knowledge_base_id = source.knowledge_base_id
        await db.flush()
        scope = CollectionScope(
            knowledge_base_id=mine.knowledge_base_id,
            collection_name=claimed.collection_name,
            tenant=mine_org.id,
            takes_unfiled=False,
        )

        await RAGDocumentService(db).refresh_names(
            sync_source_id=mine.id,
            scope=scope,
            names={"vec-a": "renamed.md", "vec-b": "also-renamed.md"},
        )
        await db.refresh(claimed)
        await db.refresh(unclaimed)
        await db.refresh(elsewhere)

        assert claimed.filename == "renamed.md"
        assert unclaimed.filename == "b.md", "a row this source does not claim keeps its name"
        assert elsewhere.filename == "a.md", "another base's row with the same id is not renamed"

    async def test_a_name_longer_than_the_column_is_left_out_not_fatal(
        self, db: AsyncSession
    ) -> None:
        org = await _org(db)
        mine = await _removal_source(db, org)
        row = await _row(
            db,
            organization_id=org.id,
            source_path="fake://a.md",
            sync_source_id=mine.id,
            vector_document_id="vec-a",
        )
        row.knowledge_base_id = mine.knowledge_base_id
        await db.flush()
        scope = CollectionScope(
            knowledge_base_id=mine.knowledge_base_id,
            collection_name=row.collection_name,
            tenant=org.id,
            takes_unfiled=False,
        )

        await RAGDocumentService(db).refresh_names(
            sync_source_id=mine.id, scope=scope, names={"vec-a": "x" * 256}
        )
        await RAGDocumentService(db).refresh_names(sync_source_id=mine.id, scope=scope, names={})
        await db.refresh(row)

        assert row.filename == "a.md"
