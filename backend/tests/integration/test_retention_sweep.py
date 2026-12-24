"""The sweep against a real database: what leaves, and what survives it (#1420).

A unit test can assert that a delete was called. It cannot assert that a
conversation's messages went with it, that a run's manifest did, or - the one
that matters most - that the month's bill did not. Every one of those is a
cascade or a sum the ORM performs, which is exactly what a mocked session is
happy to pretend it did.
"""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.agents.capabilities.media import prefix_for
from app.core.audit import record_audit
from app.core.permissions import OrgRoleName
from app.db.models.agent import Agent
from app.db.models.agent_run import AgentRun, RunStatus, RunSurface
from app.db.models.agent_workspace import AgentWorkspace
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.background_job import BackgroundJob
from app.db.models.chat_file import ChatFile
from app.db.models.conversation import Conversation, Message
from app.db.models.deployment_settings import DeploymentSettings
from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.db.models.memory import AgentMemoryFile
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.rag_document import DocumentStatus, RAGDocument
from app.db.models.room_activity import RoomScheduledPost
from app.db.models.run_manifest import RunManifest
from app.db.models.user import User
from app.db.vector_tables import VectorScope
from app.repositories import (
    conversation_member_repo,
    project_repo,
    retention_repo,
    room_repo,
    room_schedule_repo,
)
from app.schemas.retention import RetentionUpdate
from app.services.file_storage import LocalFileStorage
from app.services.retention import RetentionService
from app.services.room import RoomService
from app.services.spend import organization_spend_since
from app.worker.tasks.teardown_tasks import cleanup_external_state

pytestmark = pytest.mark.anyio

NOW = datetime(2026, 9, 15, 12, 0, tzinfo=UTC)


async def _tenant(db: AsyncSession) -> tuple[Organization, User]:
    user = User(email=f"{uuid.uuid4()}@example.com", hashed_password="x", full_name="Ada")
    db.add(user)
    await db.flush()
    organization = Organization(
        name="Acme", slug=f"acme-{uuid.uuid4().hex[:8]}", created_by_user_id=user.id
    )
    db.add(organization)
    await db.flush()
    return organization, user


async def _conversation(
    db: AsyncSession, organization: Organization, user: User, *, age_days: int
) -> Conversation:
    conversation = Conversation(organization_id=organization.id, user_id=user.id, title="A thread")
    db.add(conversation)
    await db.flush()
    db.add(Message(conversation_id=conversation.id, ordinal=1, role="user", content="hello"))
    await db.flush()
    # Written after the insert, because `updated_at` is maintained on write.
    conversation.updated_at = NOW - timedelta(days=age_days)
    await db.flush()
    return conversation


async def _run(
    db: AsyncSession, organization: Organization, user: User, *, age_days: int, cost: str
) -> AgentRun:
    agent = Agent(
        organization_id=organization.id,
        name="Support",
        created_by_user_id=user.id,
        slug=f"a-{uuid.uuid4().hex[:8]}",
    )
    db.add(agent)
    await db.flush()
    run = AgentRun(
        organization_id=organization.id,
        agent_id=agent.id,
        user_id=user.id,
        surface=RunSurface.API.value,
        status=RunStatus.COMPLETED,
        started_at=NOW - timedelta(days=age_days),
        cost_usd=Decimal(cost),
    )
    db.add(run)
    await db.flush()
    db.add(RunManifest(run_id=run.id, organization_id=organization.id, payload={"steps": []}))
    await db.flush()
    return run


async def _count(db: AsyncSession, model: type) -> int:
    return await db.scalar(select(func.count()).select_from(model)) or 0


class TestWhatLeaves:
    async def test_an_expired_conversation_takes_its_messages_with_it(self, db: AsyncSession):
        organization, user = await _tenant(db)
        old = await _conversation(db, organization, user, age_days=120)
        recent = await _conversation(db, organization, user, age_days=3)
        organization.retention_days = {"conversations": 30}
        await db.flush()

        await RetentionService(db).sweep(now=NOW)

        remaining = (await db.execute(select(Conversation.id))).scalars().all()
        assert list(remaining) == [recent.id]
        assert await _count(db, Message) == 1
        assert old.id not in remaining

    async def test_an_expired_run_takes_its_manifest_with_it(self, db: AsyncSession):
        organization, user = await _tenant(db)
        await _run(db, organization, user, age_days=120, cost="2.50")
        organization.retention_days = {"runs": 30}
        await db.flush()

        await RetentionService(db).sweep(now=NOW)

        assert await _count(db, AgentRun) == 0
        assert await _count(db, RunManifest) == 0

    async def test_a_thread_still_being_used_is_not_old(self, db: AsyncSession):
        """`updated_at`, not `created_at`: a conversation somebody is returning
        to is not old however long ago it started."""
        organization, user = await _tenant(db)
        conversation = await _conversation(db, organization, user, age_days=400)
        conversation.updated_at = NOW - timedelta(days=1)
        organization.retention_days = {"conversations": 30}
        await db.flush()

        await RetentionService(db).sweep(now=NOW)

        assert await _count(db, Conversation) == 1


class TestWhatSurvives:
    async def test_the_month_still_bills_for_a_purged_run(self, db: AsyncSession):
        """The whole reason `purged_run_spend` exists. An organization on a
        thirty-day run retention would otherwise watch its month-to-date fall to
        zero as the window passed, and a cap metered on that figure would stop
        enforcing for the rest of the month."""
        organization, user = await _tenant(db)
        month_start = NOW.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        await _run(db, organization, user, age_days=11, cost="4.25")
        await _run(db, organization, user, age_days=1, cost="1.00")
        organization.retention_days = {"runs": 7}
        await db.flush()
        before = await organization_spend_since(db, organization.id, month_start)

        await RetentionService(db).sweep(now=NOW)

        assert await _count(db, AgentRun) == 1
        assert await organization_spend_since(db, organization.id, month_start) == before
        assert before == Decimal("5.25")

    async def test_a_reports_window_end_bounds_the_purged_spend_too(self, db: AsyncSession):
        """A scheduled report passes a fixed `until` so a delayed run computes
        the figure its dedup key was keyed on. Live runs and ingestion honoured
        it; purged spend did not, so a report delayed into a later month
        reported spend from months its own breakdown never described. Bounded
        at the same month grain the lower bound already uses."""
        organization, user = await _tenant(db)
        last_month_end = NOW.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        previous_month_start = (last_month_end - timedelta(days=1)).replace(day=1)
        await _run(db, organization, user, age_days=11, cost="4.25")
        organization.retention_days = {"runs": 7}
        await db.flush()

        await RetentionService(db).sweep(now=NOW)

        # A report for the month before this one: the purged run is this
        # month's, and must not land in it.
        assert await organization_spend_since(
            db, organization.id, previous_month_start, until=last_month_end
        ) == Decimal("0")
        # The same run, asked for without an end bound, is still counted.
        assert await organization_spend_since(db, organization.id, previous_month_start) == Decimal(
            "4.25"
        )

    @pytest.mark.security
    async def test_a_delegates_cost_is_not_billed_a_second_time(self, db: AsyncSession):
        """A parent's `cost_usd` already contains what its delegates spent, and
        the live billing query filters the children out for exactly that reason.
        Retaining both would double-charge the work the moment retention removed
        it - and could trip a monthly cap on money nobody spent twice."""
        organization, user = await _tenant(db)
        month_start = NOW.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        parent = await _run(db, organization, user, age_days=11, cost="4.00")
        child = await _run(db, organization, user, age_days=11, cost="1.50")
        child.parent_run_id = parent.id
        organization.retention_days = {"runs": 7}
        await db.flush()
        before = await organization_spend_since(db, organization.id, month_start)

        await RetentionService(db).sweep(now=NOW)

        assert await _count(db, AgentRun) == 0
        # The parent's four dollars, once - not five and a half.
        assert await organization_spend_since(db, organization.id, month_start) == before
        assert before == Decimal("4.00")

    @pytest.mark.security
    async def test_a_running_run_is_not_retired_under_it(self, db: AsyncSession):
        """`running` is a row a live process still means to finalize and
        `awaiting_approval` is somebody's pending decision; a short window reaches
        both first, and deleting either loses work rather than retiring it."""
        organization, user = await _tenant(db)
        live = await _run(db, organization, user, age_days=120, cost="0")
        live.status = RunStatus.RUNNING
        parked = await _run(db, organization, user, age_days=120, cost="0")
        parked.status = RunStatus.AWAITING_APPROVAL
        done = await _run(db, organization, user, age_days=120, cost="0")
        organization.retention_days = {"runs": 30}
        await db.flush()

        await RetentionService(db).sweep(now=NOW)

        remaining = set((await db.execute(select(AgentRun.id))).scalars().all())
        assert remaining == {live.id, parked.id}
        assert done.id not in remaining

    async def test_a_second_sweep_adds_to_the_month_rather_than_replacing_it(
        self, db: AsyncSession
    ):
        """A month is reached by several batches and several sweeps; a replace
        would leave it holding whatever the last one happened to contain."""
        organization, user = await _tenant(db)
        month_start = NOW.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        await _run(db, organization, user, age_days=11, cost="4.25")
        organization.retention_days = {"runs": 7}
        await db.flush()
        await RetentionService(db).sweep(now=NOW)

        await _run(db, organization, user, age_days=12, cost="0.75")
        await db.flush()
        await RetentionService(db).sweep(now=NOW)

        assert await organization_spend_since(db, organization.id, month_start) == Decimal("5.00")

    @pytest.mark.security
    async def test_another_tenants_rows_are_not_swept_by_this_policy(self, db: AsyncSession):
        """Retention is per organization, and a query that spanned tenants would
        be one mistake away from purging under the wrong policy."""
        mine, me = await _tenant(db)
        theirs, them = await _tenant(db)
        await _conversation(db, mine, me, age_days=120)
        await _conversation(db, theirs, them, age_days=120)
        mine.retention_days = {"conversations": 30}
        theirs.retention_days = {"conversations": None}
        await db.flush()

        await RetentionService(db).sweep(now=NOW)

        rows = (await db.execute(select(Conversation.organization_id))).scalars().all()
        assert list(rows) == [theirs.id]


class TestTheOtherClasses:
    async def test_a_workspace_unused_past_its_window_goes(self, db: AsyncSession):
        organization, user = await _tenant(db)
        agent = Agent(
            organization_id=organization.id,
            name="Support",
            created_by_user_id=user.id,
            slug=f"a-{uuid.uuid4().hex[:8]}",
        )
        db.add(agent)
        await db.flush()
        for age in (120, 2):
            db.add(
                AgentWorkspace(
                    organization_id=organization.id,
                    agent_id=agent.id,
                    scope="agent",
                    scope_key=f"k-{uuid.uuid4().hex[:8]}",
                    backend="state",
                    files={},
                    last_used_at=NOW - timedelta(days=age),
                )
            )
        organization.retention_days = {"workspaces": 30}
        await db.flush()

        await RetentionService(db).sweep(now=NOW)

        assert await _count(db, AgentWorkspace) == 1

    async def test_a_projects_files_outlive_the_workspace_window(self, db: AsyncSession):
        """A project's files are the project's, kept as long as it is however long
        nobody ran an agent in them."""
        organization, user = await _tenant(db)
        project = await project_repo.create(
            db,
            organization_id=organization.id,
            owner_user_id=user.id,
            name="Launch",
            description="",
            instructions="",
            default_agent_id=None,
            backend="state",
            visibility="private",
        )
        db.add(
            AgentWorkspace(
                organization_id=organization.id,
                project_id=project.id,
                scope="project",
                scope_key=f"k-{uuid.uuid4().hex[:8]}",
                backend="state",
                files={},
                last_used_at=NOW - timedelta(days=120),
            )
        )
        organization.retention_days = {"workspaces": 30}
        await db.flush()

        await RetentionService(db).sweep(now=NOW)

        assert await _count(db, AgentWorkspace) == 1

    async def test_a_memory_file_untouched_past_its_window_goes(self, db: AsyncSession):
        """`updated_at` matters most here: a note is written once and read for
        months, so an age measured from creation would delete precisely what an
        agent relies on most."""
        organization, user = await _tenant(db)
        agent = Agent(
            organization_id=organization.id,
            name="Support",
            created_by_user_id=user.id,
            slug=f"a-{uuid.uuid4().hex[:8]}",
        )
        db.add(agent)
        await db.flush()
        stale = AgentMemoryFile(
            organization_id=organization.id, agent_id=agent.id, owner_key="user:1", name="old"
        )
        fresh = AgentMemoryFile(
            organization_id=organization.id, agent_id=agent.id, owner_key="user:1", name="new"
        )
        db.add_all([stale, fresh])
        await db.flush()
        stale.updated_at = NOW - timedelta(days=200)
        fresh.updated_at = NOW - timedelta(days=2)
        organization.retention_days = {"memory": 30}
        await db.flush()

        await RetentionService(db).sweep(now=NOW)

        names = (await db.execute(select(AgentMemoryFile.name))).scalars().all()
        assert list(names) == ["new"]

    async def test_an_uploaded_document_goes_and_a_synced_one_does_not(self, db: AsyncSession):
        """A document a connector put there is that source's to remove: purging
        it here deletes a row the next `new_only` sync recreates from the same
        unchanged file, burning embedding spend to no effect."""
        organization, _ = await _tenant(db)
        uploaded = RAGDocument(
            organization_id=organization.id,
            collection_name="kb_main",
            filename="report.pdf",
            filetype="pdf",
            status=DocumentStatus.DONE,
            vector_document_id="vec-1",
            storage_path="uploads/report.pdf",
        )
        synced = RAGDocument(
            organization_id=organization.id,
            collection_name="kb_main",
            filename="synced.pdf",
            filetype="pdf",
            status=DocumentStatus.DONE,
            source_path="/drive/synced.pdf",
        )
        db.add_all([uploaded, synced])
        await db.flush()
        for row in (uploaded, synced):
            row.created_at = NOW - timedelta(days=200)
        organization.retention_days = {"knowledge_documents": 30}
        await db.flush()
        removed_vectors: list[tuple[str, str, VectorScope]] = []

        async def remove(collection: str, document_id: str, scope: VectorScope) -> bool:
            removed_vectors.append((collection, document_id, scope))
            return True

        storage = MagicMock()
        storage.delete = AsyncMock()
        with patch("app.services.file_storage.get_file_storage", lambda: storage):
            await RetentionService(db, remove_vectors=remove).sweep(now=NOW)

        remaining = (await db.execute(select(RAGDocument.filename))).scalars().all()
        assert list(remaining) == ["synced.pdf"]
        # No knowledge base behind these rows, so no tag to scope by: the chunks
        # of a document tracked under none were never stamped with one (#1684).
        assert removed_vectors == [("kb_main", "vec-1", VectorScope(tenant=None))]
        storage.delete.assert_not_awaited()
        job = (await db.scalars(select(BackgroundJob))).one()
        assert job.payload["required_paths"] == ["uploads/report.pdf"]

    @pytest.mark.security
    async def test_an_expired_documents_vectors_go_under_its_own_base(self, db: AsyncSession):
        """The scope comes off the base the row is filed under - its tenant and
        the base itself - so the sweep removes exactly that base's chunks and
        none of a same-named base of the same organization (#2537)."""
        organization, _ = await _tenant(db)
        kb = KnowledgeBase(
            id=uuid.uuid4(),
            name="kb_main",
            scope=KBScope.ORG.value,
            collection_name="kb_main",
            embedding_model="text-embedding-3-small",
            embedding_dim=1536,
            organization_id=organization.id,
        )
        db.add(kb)
        await db.flush()
        uploaded = RAGDocument(
            organization_id=organization.id,
            knowledge_base_id=kb.id,
            collection_name="kb_main",
            filename="report.pdf",
            filetype="pdf",
            status=DocumentStatus.DONE,
            vector_document_id="vec-1",
        )
        db.add(uploaded)
        await db.flush()
        uploaded.created_at = NOW - timedelta(days=200)
        organization.retention_days = {"knowledge_documents": 30}
        await db.flush()
        removed_vectors: list[tuple[str, str, VectorScope]] = []

        async def remove(collection: str, document_id: str, scope: VectorScope) -> bool:
            removed_vectors.append((collection, document_id, scope))
            return True

        await RetentionService(db, remove_vectors=remove).sweep(now=NOW)

        assert removed_vectors == [
            ("kb_main", "vec-1", VectorScope(tenant=organization.id, knowledge_base_id=kb.id))
        ]

    @pytest.mark.security
    async def test_a_document_still_being_ingested_is_left_alone(self, db: AsyncSession):
        """A worker is holding it. Taking its row and its stored original out from
        under an ingestion that then writes vectors leaves searchable content no
        later sweep can even name - and the minimum period is a day, which a
        delayed ingestion can outlast (#1420 review)."""
        organization, _ = await _tenant(db)
        for status in (DocumentStatus.PROCESSING, DocumentStatus.DONE):
            db.add(
                RAGDocument(
                    organization_id=organization.id,
                    collection_name="kb_main",
                    filename=f"{status}.pdf",
                    filetype="pdf",
                    status=status,
                )
            )
        await db.flush()
        for row in (await db.execute(select(RAGDocument))).scalars().all():
            row.created_at = NOW - timedelta(days=200)
        organization.retention_days = {"knowledge_documents": 30}
        await db.flush()

        async def remove(collection: str, document_id: str) -> bool:
            return True

        storage = MagicMock()
        storage.delete = AsyncMock()
        with patch("app.services.file_storage.get_file_storage", lambda: storage):
            await RetentionService(db, remove_vectors=remove).sweep(now=NOW)

        remaining = (await db.execute(select(RAGDocument.filename))).scalars().all()
        assert list(remaining) == [
            "DocumentStatus.PROCESSING.pdf".replace("DocumentStatus.", "").replace(".pdf", "")
            + ".pdf"
        ] or list(remaining) == [f"{DocumentStatus.PROCESSING}.pdf"]

    async def test_an_audit_entry_is_left_alone_however_short_the_period(self, db: AsyncSession):
        """The period resolves and is reported; nothing deletes an audit entry.
        The hash chain and its append-only checkpoint are built on entries not
        going anywhere, so a bare delete makes `audit-verify` report the
        retirement as tampering - #1622's to solve."""
        organization, user = await _tenant(db)
        db.add(DeploymentSettings(singleton=True, signup_mode="open", audit_retention_floor_days=1))
        await record_audit(
            db,
            actor_user_id=user.id,
            organization_id=organization.id,
            action="agent.published",
        )
        await db.flush()
        entry = (await db.execute(select(AppAdminAuditLog))).scalars().one()
        entry.created_at = NOW - timedelta(days=400)
        organization.retention_days = {"audit": 1}
        await db.flush()

        await RetentionService(db).sweep(now=NOW)

        assert await _count(db, AppAdminAuditLog) == 1

    async def test_setting_a_period_is_stored_on_the_organization(self, db: AsyncSession):
        organization, user = await _tenant(db)
        db.add(
            OrganizationMember(
                organization_id=organization.id, user_id=user.id, role=OrgRoleName.OWNER
            )
        )
        await db.flush()

        read = await RetentionService(db).update(
            organization.id,
            RetentionUpdate(retention_days={"conversations": 45}),
            actor_user_id=user.id,
        )

        await db.refresh(organization)
        assert organization.retention_days == {"conversations": 45}
        assert read.effective["conversations"] == 45


async def _attach(db: AsyncSession, conversation: Conversation) -> str:
    message = (
        await db.scalars(select(Message).where(Message.conversation_id == conversation.id))
    ).one()
    path = f"chat/{conversation.id}/upload.pdf"
    db.add(
        ChatFile(
            user_id=conversation.user_id,
            message_id=message.id,
            filename="upload.pdf",
            mime_type="application/pdf",
            size=1,
            storage_path=path,
            file_type="document",
        )
    )
    await db.flush()
    return path


async def test_retention_skips_a_conversation_being_appended_to(
    db: AsyncSession, engine: AsyncEngine
) -> None:
    organization, user = await _tenant(db)
    busy = await _conversation(db, organization, user, age_days=120)
    idle = await _conversation(db, organization, user, age_days=120)
    busy_path, idle_path = await _attach(db, busy), await _attach(db, idle)
    organization.retention_days = {"conversations": 30}
    await db.commit()
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as appending:
        await appending.execute(
            update(Conversation).where(Conversation.id == busy.id).values(updated_at=NOW)
        )
        results = await RetentionService(db).sweep(now=NOW)
        await db.commit()
        assert results[0].removed == {"conversations": 1}
        assert list(await db.scalars(select(Conversation.id))) == [busy.id]
        job = (await db.scalars(select(BackgroundJob))).one()
        assert job.payload["required_paths"] == [idle_path]
        assert busy_path not in job.payload["required_paths"]
        await appending.commit()


async def test_locked_retention_batch_blocks_an_append_until_rollback(
    db: AsyncSession, engine: AsyncEngine
) -> None:
    organization, user = await _tenant(db)
    conversation = await _conversation(db, organization, user, age_days=120)
    path = await _attach(db, conversation)
    await db.commit()
    selected = await retention_repo.lock_expiring_conversations(
        db, organization_id=organization.id, cutoff=NOW - timedelta(days=30), limit=1
    )
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as appending:
        started = asyncio.Event()

        async def append() -> None:
            started.set()
            await appending.execute(
                update(Conversation)
                .where(Conversation.id == conversation.id)
                .values(updated_at=NOW)
            )

        task = asyncio.create_task(append())
        try:
            await started.wait()
            done, _ = await asyncio.wait({task}, timeout=0.05)
            assert not done
            paths = await retention_repo.stored_paths_for_expiring_conversations(
                db, organization_id=organization.id, conversation_ids=list(selected)
            )
            assert selected == {conversation.id: "chat"} and paths == [path]
            await db.rollback()
            await asyncio.wait_for(task, timeout=5)
            await appending.commit()
        finally:
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)


@pytest.mark.parametrize(
    "status", [RunStatus.RUNNING, RunStatus.AWAITING_APPROVAL, RunStatus.AWAITING_ANSWER]
)
async def test_retention_keeps_a_conversation_with_an_unfinished_run(
    db: AsyncSession, status: RunStatus
) -> None:
    organization, user = await _tenant(db)
    conversation = await _conversation(db, organization, user, age_days=120)
    run = await _run(db, organization, user, age_days=120, cost="0")
    run.conversation_id, run.status = conversation.id, status
    await db.flush()
    selected = await retention_repo.lock_expiring_conversations(
        db, organization_id=organization.id, cutoff=NOW - timedelta(days=30), limit=10
    )
    assert selected == {}


@pytest.mark.parametrize("fail_conversations", [False, True])
async def test_sql_failure_rolls_back_only_the_failed_class_and_its_cleanup_intent(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch, fail_conversations: bool
) -> None:
    organization, user = await _tenant(db)
    conversation = await _conversation(db, organization, user, age_days=120)
    path = await _attach(db, conversation)
    conversation_id = conversation.id
    organization.retention_days = {"conversations": 30, "workspaces": 30}
    await db.flush()

    async def sql_error(*args: object, **kwargs: object) -> int:
        await db.execute(text("SELECT 1 / 0"))
        return 0

    name = "delete_conversations" if fail_conversations else "delete_workspaces"
    monkeypatch.setattr(retention_repo, name, sql_error)
    results = await RetentionService(db).sweep(now=NOW)
    await db.commit()
    assert results[0].failed == ["conversations" if fail_conversations else "workspaces"]
    remaining = list(await db.scalars(select(Conversation.id)))
    jobs = list(await db.scalars(select(BackgroundJob)))
    if fail_conversations:
        assert remaining == [conversation_id] and jobs == []
    else:
        assert remaining == []
        assert len(jobs) == 1 and jobs[0].payload["required_paths"] == [path]


async def test_every_swept_conversations_media_prefix_goes_however_the_cleanup_is_split(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The paths are chunked across jobs and the prefixes ride only the first, so a
    batch of several threads with several files each must still lose every prefix -
    and only the expired threads of the organization that swept."""
    organization, user = await _tenant(db)
    expired = [await _conversation(db, organization, user, age_days=120) for _ in range(3)]
    fresh = await _conversation(db, organization, user, age_days=1)
    other, other_user = await _tenant(db)
    elsewhere = await _conversation(db, other, other_user, age_days=120)
    paths = [await _attach(db, conversation) for conversation in expired]
    organization.retention_days = {"conversations": 30}
    await db.commit()

    storage = LocalFileStorage(tmp_path)
    for path in paths:
        await storage.save_at(path, b"upload")

    def offloaded(conversation: Conversation) -> str:
        return f"{prefix_for(conversation.organization_id, conversation.id)}/sha256-ab.png"

    for conversation in [*expired, fresh, elsewhere]:
        await storage.save_at(offloaded(conversation), b"png")
    monkeypatch.setattr("app.worker.tasks.teardown_tasks._MAX_PATHS_PER_JOB", 1)

    results = await RetentionService(db).sweep(now=NOW)
    await db.commit()

    assert [result.organization_id for result in results] == [organization.id]
    jobs = list(await db.scalars(select(BackgroundJob)))
    assert len(jobs) == len(paths)
    queued = [prefix for job in jobs for prefix in job.payload.get("prefixes", [])]
    assert sorted(queued) == sorted(prefix_for(organization.id, c.id) for c in expired)

    with patch("app.services.file_storage.get_file_storage", lambda: storage):
        for job in jobs:
            await cleanup_external_state(
                job.payload["storage_paths"],
                job.payload["collections"],
                prefixes=job.payload.get("prefixes", []),
                required_paths=job.payload.get("required_paths", []),
            )

    for conversation in expired:
        assert not await storage.exists(offloaded(conversation))
    for path in paths:
        assert not await storage.exists(path)
    assert await storage.exists(offloaded(fresh))
    assert await storage.exists(offloaded(elsewhere))


async def test_the_room_everybody_is_in_expires_empty_not_missing(db: AsyncSession) -> None:
    organization, user = await _tenant(db)
    db.add(OrganizationMember(organization_id=organization.id, user_id=user.id, role="owner"))
    organization.retention_days = {"conversations": 30}
    await db.flush()
    await RoomService(db).join_global(organization.id)
    before = await room_repo.global_room(db, organization.id)
    assert before is not None
    db.add(Message(conversation_id=before.id, ordinal=1, role="user", content="old news"))
    member = await conversation_member_repo.get(db, conversation_id=before.id, user_id=user.id)
    assert member is not None
    await conversation_member_repo.set_muted(db, member, muted=False)
    before.title = "Town square"
    before.updated_at = NOW - timedelta(days=120)
    await db.commit()
    kept = before.id

    await RetentionService(db).sweep(now=NOW)
    await db.commit()

    jobs = await db.scalars(select(BackgroundJob).order_by(BackgroundJob.id))
    # Only what it held by then: what is written there next is kept under the same prefix.
    [emptied] = [job.payload for job in jobs if job.payload.get("prefixes")]
    assert emptied["prefixes"] == [prefix_for(organization.id, kept)]
    assert emptied["prefixes_before"] is not None
    after = await room_repo.global_room(db, organization.id)
    assert after is not None and (after.id, after.title) == (kept, "Town square")
    assert await _count(db, Message) == 0
    member = await conversation_member_repo.get(db, conversation_id=after.id, user_id=user.id)
    assert member is not None and not member.muted


async def test_a_room_with_a_message_still_to_be_sent_waits_for_it(db: AsyncSession) -> None:
    organization, user = await _tenant(db)
    organization.retention_days = {"conversations": 30}
    room = Conversation(
        organization_id=organization.id, kind="room", title="Launch", visibility="private"
    )
    db.add(room)
    await db.flush()
    post = RoomScheduledPost(
        organization_id=organization.id,
        conversation_id=room.id,
        author_id=user.id,
        content="Happy new year",
        send_at=NOW + timedelta(days=3),
    )
    db.add(post)
    await db.flush()
    room.updated_at = NOW - timedelta(days=120)
    await db.commit()

    await RetentionService(db).sweep(now=NOW)
    assert await _count(db, RoomScheduledPost) == 1

    await room_schedule_repo.refuse(db, post, "This room is archived")
    await db.commit()
    await RetentionService(db).sweep(now=NOW)
    assert await _count(db, RoomScheduledPost) == 0
