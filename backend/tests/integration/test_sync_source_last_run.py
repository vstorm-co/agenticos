"""A base's source list carries each source's newest run, read for the whole list at once.

`last_sync_status` is written when a run ends, so a row showing it said "Done"
through the whole of the next run. `last_run_status` is the newest run's status
in the history the source's own log listing shows.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import event

from app.core.permissions import OrgRoleName
from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.db.models.organization import Organization
from app.db.models.sync_log import SyncLog
from app.db.models.sync_source import SyncSource
from app.db.models.user import User
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.collection_access import CollectionAccessService
from app.services.rag_sync import SYNC_RUN_CEILING
from app.services.sync_source import SyncSourceService

pytestmark = pytest.mark.anyio

NOW = datetime.now(UTC)


async def _org(db, name: str) -> tuple[Organization, Principal, KnowledgeBase]:
    owner = User(
        id=uuid.uuid4(),
        email=f"{uuid.uuid4().hex}@example.com",
        hashed_password="x",
        is_active=True,
    )
    db.add(owner)
    await db.flush()
    org = Organization(
        id=uuid.uuid4(),
        name=name,
        slug=f"{name}-{uuid.uuid4().hex[:8]}",
        created_by_user_id=owner.id,
    )
    db.add(org)
    await db.flush()
    kb = KnowledgeBase(
        id=uuid.uuid4(),
        name="docs",
        scope=KBScope.ORG.value,
        collection_name="docs",
        embedding_model="text-embedding-3-small",
        embedding_dim=1536,
        embedding_provider="openrouter",
        organization_id=org.id,
        visibility="org",
    )
    db.add(kb)
    await db.flush()
    ctx = Principal(
        active_member_role=OrgRoleName.OWNER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.NONE
        if Execution.REQUEST in (Execution.JOB, Execution.TRIGGER_FIRE, Execution.WORKFLOW_DISPATCH)
        else Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        user_id=owner.id,
        organization_id=org.id,
    )
    return org, ctx, kb


async def _source(
    db, org: Organization, kb: KnowledgeBase, name: str, last: str | None
) -> SyncSource:
    source = SyncSource(
        organization_id=org.id,
        name=name,
        connector_type="gdrive",
        collection_name="docs",
        knowledge_base_id=kb.id,
        config={},
        last_sync_status=last,
    )
    db.add(source)
    await db.flush()
    return source


def _run(
    source: SyncSource, kb: KnowledgeBase, status: str, *, ago: timedelta, error: str | None = None
) -> SyncLog:
    return SyncLog(
        source="gdrive",
        collection_name="docs",
        mode="full",
        status=status,
        sync_source_id=source.id,
        organization_id=source.organization_id,
        knowledge_base_id=kb.id,
        started_at=NOW - ago,
        error_message=error,
    )


async def _listing(
    db, ctx: Principal, kb: KnowledgeBase
) -> dict[str, tuple[str | None, str | None, str | None]]:
    access = CollectionAccessService(db)
    listing = await SyncSourceService(db).as_kb_list(
        await access.kb_sync_sources(ctx, kb), scope=await access.kb_sync_log_scope(ctx, kb)
    )
    return {
        item.name: (item.last_run_status, item.last_run_error, item.last_sync_status)
        for item in listing.items
    }


@pytest.mark.security
async def test_each_source_carries_its_own_newest_run(db) -> None:
    org, ctx, kb = await _org(db, "alpha")
    other_org, other_ctx, other_kb = await _org(db, "beta")
    running = await _source(db, org, kb, "running", "done")
    failed = await _source(db, org, kb, "failed", "done")
    await _source(db, org, kb, "never", None)
    dead = await _source(db, org, kb, "dead", "done")
    foreign = await _source(db, other_org, other_kb, "foreign", "done")
    db.add_all(
        [
            _run(running, kb, "done", ago=timedelta(hours=1)),
            _run(running, kb, "running", ago=timedelta(minutes=1)),
            _run(failed, kb, "error", ago=timedelta(minutes=5), error="Not started"),
            _run(failed, kb, "done", ago=timedelta(hours=2)),
            # The backstop: a log left running that nothing settled.
            _run(dead, kb, "running", ago=SYNC_RUN_CEILING + timedelta(hours=1)),
            _run(foreign, other_kb, "cancelled", ago=timedelta(minutes=1)),
        ]
    )
    await db.flush()

    assert await _listing(db, ctx, kb) == {
        "running": ("running", None, "done"),
        "failed": ("error", "Not started", "done"),
        "never": (None, None, None),
        "dead": (None, None, "done"),
    }
    assert await _listing(db, other_ctx, other_kb) == {"foreign": ("cancelled", None, "done")}


@pytest.mark.security
async def test_another_organizations_runs_are_not_read_for_a_source_id(db) -> None:
    """Handed a foreign source's id, the scope still keeps its runs out."""
    org, ctx, kb = await _org(db, "alpha")
    other_org, _, other_kb = await _org(db, "beta")
    foreign = await _source(db, other_org, other_kb, "foreign", "done")
    db.add(_run(foreign, other_kb, "running", ago=timedelta(minutes=1)))
    await db.flush()

    scope = await CollectionAccessService(db).kb_sync_log_scope(ctx, kb)
    listing = await SyncSourceService(db).as_kb_list([foreign], scope=scope)

    assert listing.items[0].last_run_status is None


async def test_the_whole_list_is_read_in_one_query(db) -> None:
    org, ctx, kb = await _org(db, "alpha")
    sources = [await _source(db, org, kb, f"s{i}", None) for i in range(5)]
    db.add_all([_run(s, kb, "done", ago=timedelta(minutes=1)) for s in sources])
    await db.flush()
    scope = await CollectionAccessService(db).kb_sync_log_scope(ctx, kb)
    statements: list[str] = []

    def count(_conn, _cursor, statement, *_args) -> None:
        statements.append(statement)

    engine = db.bind.sync_engine
    event.listen(engine, "before_cursor_execute", count)
    try:
        listing = await SyncSourceService(db).as_kb_list(sources, scope=scope)
    finally:
        event.remove(engine, "before_cursor_execute", count)

    assert [item.last_run_status for item in listing.items] == ["done"] * 5
    assert len(statements) == 1
