"""Archiving a knowledge base keeps it whole, read-only and skipped until it is restored.

Real Postgres: the listing and due-sync predicates, the audit rows and the
agents binding a base are all queries, and a mocked session would agree with
any of them.
"""

import contextlib
import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.agents.isolation import RunKnowledge
from app.agents.spec import AgentSpec
from app.api.routes.v1 import knowledge_bases as kb_routes
from app.api.routes.v1 import rag as rag_routes
from app.core.exceptions import AuthorizationError, BadRequestError, NotFoundError
from app.core.permissions import AuthContext, OrgRoleName
from app.db.models.agent import Agent, AgentStatus
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.rag_document import DocumentStatus, RAGDocument
from app.db.models.sync_log import SyncLog
from app.db.models.sync_source import SyncSource
from app.db.models.user import User
from app.repositories import sync_source as sync_source_repo
from app.services.agent_runner import AgentRunnerService
from app.services.collection_access import CollectionAccessService
from app.services.knowledge_base import KnowledgeBaseService
from app.services.rag_document import RAGDocumentService
from app.services.sync_source import ARCHIVED_BASE, SyncSourceService
from app.worker.tasks import rag_tasks

pytestmark = pytest.mark.anyio

ARCHIVED = "This knowledge base is archived. Restore it first"


async def _user(db: AsyncSession) -> User:
    user = User(email=f"{uuid.uuid4().hex}@example.com", hashed_password="x", is_active=True)
    db.add(user)
    await db.flush()
    return user


async def _org(db: AsyncSession) -> tuple[Organization, User]:
    owner = await _user(db)
    org = Organization(
        name="Acme", slug=f"acme-{uuid.uuid4().hex[:8]}", created_by_user_id=owner.id
    )
    db.add(org)
    await db.flush()
    db.add(OrganizationMember(organization_id=org.id, user_id=owner.id, role="owner"))
    await db.flush()
    return org, owner


async def _member(db: AsyncSession, org: Organization, role: str) -> User:
    user = await _user(db)
    db.add(OrganizationMember(organization_id=org.id, user_id=user.id, role=role))
    await db.flush()
    return user


def _ctx(org: Organization, user: User, role: OrgRoleName = OrgRoleName.OWNER) -> AuthContext:
    return AuthContext(user_id=user.id, organization_id=org.id, role=role.value)


async def _base(
    db: AsyncSession, org: Organization, owner: User, **fields: object
) -> KnowledgeBase:
    name = f"kb_{uuid.uuid4().hex[:10]}"
    values: dict[str, object] = {
        "name": name,
        "scope": KBScope.ORG.value,
        "collection_name": name,
        "embedding_model": "text-embedding-3-small",
        "embedding_dim": 1536,
        "embedding_provider": "openrouter",
        "organization_id": org.id,
        "owner_user_id": owner.id,
        "visibility": "org",
    }
    values.update(fields)
    kb = KnowledgeBase(**values)
    db.add(kb)
    await db.flush()
    return kb


async def _source(db: AsyncSession, org: Organization, kb: KnowledgeBase) -> SyncSource:
    source = SyncSource(
        organization_id=org.id,
        name="Docs",
        connector_type="web",
        config={},
        collection_name=kb.collection_name,
        knowledge_base_id=kb.id,
        schedule_minutes=60,
        is_active=True,
    )
    db.add(source)
    await db.flush()
    return source


def _spec(*collection_ids: uuid.UUID) -> dict[str, object]:
    return AgentSpec.model_validate(
        {
            "name": "Support",
            "capabilities": [{"id": "knowledge"}],
            "collection_ids": [str(collection_id) for collection_id in collection_ids],
        }
    ).model_dump(mode="json")


async def _agent(
    db: AsyncSession, org: Organization, owner: User, *collection_ids: uuid.UUID, **fields: object
) -> Agent:
    agent = Agent(
        organization_id=org.id,
        name=f"Agent {uuid.uuid4().hex[:6]}",
        slug=f"agent-{uuid.uuid4().hex[:8]}",
        created_by_user_id=owner.id,
        owner_user_id=owner.id,
        draft_spec=_spec(*collection_ids),
        **fields,
    )
    db.add(agent)
    await db.flush()
    return agent


async def _audit(db: AsyncSession, kb: KnowledgeBase) -> list[str]:
    rows = await db.scalars(
        select(AppAdminAuditLog.action)
        .where(AppAdminAuditLog.target_id == str(kb.id))
        .order_by(AppAdminAuditLog.created_at)
    )
    return list(rows)


class TestArchiving:
    async def test_archive_keeps_the_base_and_restore_brings_it_back(self, db: AsyncSession):
        org, owner = await _org(db)
        kb = await _base(db, org, owner)
        service = KnowledgeBaseService(db)

        archived = await service.archive(kb.id, ctx=_ctx(org, owner))
        again = await service.archive(kb.id, ctx=_ctx(org, owner))
        stamped = archived.archived_at

        assert stamped is not None and again.archived_at == stamped
        restored = await service.unarchive(kb.id, ctx=_ctx(org, owner))
        assert restored.archived_at is None
        assert await _audit(db, kb) == ["knowledge_base.archived", "knowledge_base.unarchived"]

    async def test_the_default_base_cannot_be_archived(self, db: AsyncSession):
        org, owner = await _org(db)
        kb = await _base(db, org, owner, is_default=True)

        with pytest.raises(BadRequestError):
            await KnowledgeBaseService(db).archive(kb.id, ctx=_ctx(org, owner))

        await db.refresh(kb)
        assert kb.archived_at is None

    @pytest.mark.security
    async def test_another_organization_gets_not_found(self, db: AsyncSession):
        org, owner = await _org(db)
        other, stranger = await _org(db)
        kb = await _base(db, org, owner)

        with pytest.raises(NotFoundError):
            await KnowledgeBaseService(db).archive(kb.id, ctx=_ctx(other, stranger))
        with pytest.raises(NotFoundError):
            await KnowledgeBaseService(db).archive_impact(kb.id, ctx=_ctx(other, stranger))

    @pytest.mark.security
    async def test_a_reader_without_write_access_cannot_archive(self, db: AsyncSession):
        org, owner = await _org(db)
        viewer = await _member(db, org, "viewer")
        kb = await _base(db, org, owner)

        with pytest.raises(AuthorizationError):
            await KnowledgeBaseService(db).archive(kb.id, ctx=_ctx(org, viewer, OrgRoleName.VIEWER))


class TestTheImpact:
    async def test_names_the_live_agents_the_caller_may_see_and_counts_the_rest(
        self, db: AsyncSession
    ):
        org, owner = await _org(db)
        member = await _member(db, org, "member")
        kb = await _base(db, org, member, visibility="private")
        theirs = await _agent(db, org, member, kb.id)
        await _agent(db, org, owner, kb.id)
        await _agent(db, org, member, kb.id, status=AgentStatus.ARCHIVED.value)
        await _agent(db, org, member)

        impact = await KnowledgeBaseService(db).archive_impact(
            kb.id, ctx=_ctx(org, member, OrgRoleName.MEMBER)
        )

        assert [agent.id for agent in impact.agents] == [theirs.id]
        assert impact.hidden_agents == 1


class TestReadOnlyWhileArchived:
    async def _archived(self, db: AsyncSession):
        org, owner = await _org(db)
        kb = await _base(db, org, owner)
        source = await _source(db, org, kb)
        await KnowledgeBaseService(db).archive(kb.id, ctx=_ctx(org, owner))
        return org, owner, kb, source

    async def test_settings_and_uploads_are_refused(self, db: AsyncSession):
        from app.schemas.knowledge_base import KnowledgeBaseUpdate

        org, owner, kb, _ = await self._archived(db)
        ctx = _ctx(org, owner)

        with pytest.raises(BadRequestError) as renamed:
            await KnowledgeBaseService(db).update(kb.id, KnowledgeBaseUpdate(name="New"), ctx=ctx)
        with pytest.raises(BadRequestError) as uploaded:
            await RAGDocumentService(db).dispatch_upload(
                ctx=ctx,
                collection=kb,
                file_data=b"x",
                filename="a.txt",
                replace=False,
                vector_store=None,
            )

        assert renamed.value.message == uploaded.value.message == ARCHIVED

    @pytest.mark.parametrize("route", ["rag", "kb"])
    async def test_a_manual_sync_is_refused_and_queues_nothing(self, db: AsyncSession, route: str):
        org, owner, kb, source = await self._archived(db)
        ctx = _ctx(org, owner)
        sync_source_svc, access = SyncSourceService(db), CollectionAccessService(db)

        with pytest.raises(BadRequestError) as refused:
            if route == "rag":
                await rag_routes.trigger_sync_source(
                    source_id=str(source.id),
                    sync_source_svc=sync_source_svc,
                    access=access,
                    ctx=ctx,
                )
            else:
                await kb_routes.trigger_kb_sync_source(
                    kb_id=kb.id,
                    source_id=source.id,
                    service=KnowledgeBaseService(db),
                    sync_source_svc=sync_source_svc,
                    access=access,
                    ctx=ctx,
                )

        assert refused.value.message == ARCHIVED
        logs = select(func.count()).select_from(SyncLog).where(SyncLog.sync_source_id == source.id)
        assert await db.scalar(logs) == 0

    async def test_its_documents_are_neither_deleted_nor_reingested(self, db: AsyncSession):
        org, owner, kb, _ = await self._archived(db)
        ctx = _ctx(org, owner)
        doc = RAGDocument(
            id=uuid.uuid4(),
            collection_name=kb.collection_name,
            filename="handbook.pdf",
            filesize=4,
            filetype="pdf",
            storage_path="",
            source_path="/handbook.pdf",
            status=DocumentStatus.DONE,
            chunk_count=0,
            ingestion_config={},
            organization_id=org.id,
            knowledge_base_id=kb.id,
        )
        db.add(doc)
        await db.flush()

        with pytest.raises(BadRequestError) as by_base:
            await kb_routes.delete_kb_document(
                kb_id=kb.id,
                doc_id=doc.id,
                service=KnowledgeBaseService(db),
                rag_doc_service=RAGDocumentService(db),
                ingestion_service=AsyncMock(),
                access=CollectionAccessService(db),
                ctx=ctx,
            )
        with pytest.raises(BadRequestError) as by_id:
            await CollectionAccessService(db).writable_document(ctx, str(doc.id))

        assert by_base.value.message == by_id.value.message == ARCHIVED
        assert await db.get(RAGDocument, doc.id) is not None

    async def test_a_live_base_of_the_same_name_is_written_before_the_archived_one(
        self, db: AsyncSession
    ):
        org, owner, kb, _ = await self._archived(db)
        live = await _base(db, org, owner, name="Live", collection_name=kb.collection_name)
        access = CollectionAccessService(db)

        assert (await access.writable(_ctx(org, owner), kb.collection_name)).id == live.id
        await KnowledgeBaseService(db).delete(live.id, ctx=_ctx(org, owner))
        assert (await access.writable(_ctx(org, owner), kb.collection_name)).id == kb.id

    async def test_deleting_its_source_and_the_base_stays_open(self, db: AsyncSession):
        org, owner, kb, source = await self._archived(db)
        ctx = _ctx(org, owner)

        await SyncSourceService(db).delete_source(str(source.id), ctx=ctx)
        await KnowledgeBaseService(db).delete(kb.id, ctx=ctx)

        assert await db.get(SyncSource, source.id) is None


class TestScheduledSyncs:
    async def test_an_archived_base_is_not_due_until_it_is_restored(self, db: AsyncSession):
        org, owner = await _org(db)
        kb = await _base(db, org, owner)
        source = await _source(db, org, kb)
        service = KnowledgeBaseService(db)

        await service.archive(kb.id, ctx=_ctx(org, owner))
        archived_due = [s.id for s in await sync_source_repo.get_due_for_sync(db)]
        archived_any = await sync_source_repo.any_due_for_sync(db)
        await service.unarchive(kb.id, ctx=_ctx(org, owner))

        assert source.id not in archived_due
        assert source.id in [s.id for s in await sync_source_repo.get_due_for_sync(db)]
        assert archived_any is False
        assert await sync_source_repo.any_due_for_sync(db) is True


async def test_a_sync_queued_before_the_archive_ends_without_syncing(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as db:
        org, owner = await _org(db)
        kb = await _base(db, org, owner)
        source = await _source(db, org, kb)
        log = await SyncSourceService(db).trigger_sync(str(source.id))
        kb.archived_at = datetime.now(UTC)
        await db.commit()
        source_id, log_id = str(source.id), str(log.id)

    @contextlib.asynccontextmanager
    async def worker_db() -> AsyncGenerator[AsyncSession]:
        async with factory() as db:
            yield db
            await db.commit()

    credential = AsyncMock()
    monkeypatch.setattr(rag_tasks, "get_worker_db_context", worker_db)
    monkeypatch.setattr(rag_tasks, "_connector_credential", credential)
    monkeypatch.setattr(rag_tasks.NotificationService, "sync_failed", AsyncMock())

    answer = await rag_tasks._sync_source(source_id, log_id)

    assert answer == {"status": "error", "message": ARCHIVED_BASE}
    credential.assert_not_awaited()
    async with factory() as db:
        finished = await db.get(SyncLog, uuid.UUID(log_id))
        assert finished is not None and finished.status == "error"


class TestListing:
    @pytest.mark.security
    async def test_archived_bases_are_listed_only_when_asked_and_only_in_their_organization(
        self, db: AsyncSession
    ):
        org, owner = await _org(db)
        other, stranger = await _org(db)
        kept = await _base(db, org, owner)
        archived = await _base(db, org, owner)
        theirs = await _base(db, other, stranger)
        service = KnowledgeBaseService(db)
        await service.archive(archived.id, ctx=_ctx(org, owner))
        await service.archive(theirs.id, ctx=_ctx(other, stranger))

        default = await service.list_readable(_ctx(org, owner))
        everything = await service.list_readable(_ctx(org, owner), include_archived=True)

        assert kept.id in {kb.id for kb in default.items}
        assert archived.id not in {kb.id for kb in default.items}
        listed = {kb.id: kb for kb in everything.items}
        assert listed[archived.id].archived_at is not None
        assert theirs.id not in listed


class TestRuns:
    async def test_a_bound_archived_base_is_skipped_and_searched_again_after_restore(
        self, db: AsyncSession
    ):
        org, owner = await _org(db)
        kept = await _base(db, org, owner)
        archived = await _base(db, org, owner)
        spec = AgentSpec.model_validate(_spec(kept.id, archived.id))
        ctx = _ctx(org, owner)
        runner = AgentRunnerService(db)
        service = KnowledgeBaseService(db)

        await service.archive(archived.id, ctx=ctx)
        skipped = await runner._bound_collections(spec, ctx)
        await service.unarchive(archived.id, ctx=ctx)
        searched = await runner._bound_collections(spec, ctx)

        assert skipped["kb_collection_names"] == [kept.collection_name]
        assert searched["kb_collection_names"] == [kept.collection_name, archived.collection_name]

    async def test_a_system_agent_skips_an_archived_base_picked_for_its_run(self, db: AsyncSession):
        org, owner = await _org(db)
        kept = await _base(db, org, owner)
        archived = await _base(db, org, owner, archived_at=datetime.now(UTC))
        spec = AgentSpec.model_validate(_spec())
        ctx = _ctx(org, owner)

        found = await AgentRunnerService(db)._run_collections(
            ctx, spec, RunKnowledge(knowledge_base_ids=(kept.id, archived.id))
        )

        assert found["kb_collection_names"] == [kept.collection_name]


async def test_a_local_sync_queued_before_the_archive_writes_nothing(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    from app.repositories import sync_log as sync_log_repo

    (tmp_path / "handbook.md").write_text("body")
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as db:
        org, owner = await _org(db)
        kb = await _base(db, org, owner, archived_at=datetime.now(UTC))
        log = await sync_log_repo.create(
            db,
            source="local",
            collection_name=kb.collection_name,
            mode="full",
            organization_id=org.id,
            knowledge_base_id=kb.id,
        )
        await db.commit()
        log_id, kb_id, collection = str(log.id), str(kb.id), kb.collection_name

    @contextlib.asynccontextmanager
    async def worker_db() -> AsyncGenerator[AsyncSession]:
        async with factory() as db:
            yield db
            await db.commit()

    monkeypatch.setattr(rag_tasks, "get_worker_db_context", worker_db)

    answer = await rag_tasks._run_sync(
        log_id, "local", collection, "full", str(tmp_path), knowledge_base_id=kb_id
    )

    assert answer == {"status": "error", "message": ARCHIVED_BASE}
    async with factory() as db:
        finished = await db.get(SyncLog, uuid.UUID(log_id))
        assert finished is not None and finished.status == "error"
