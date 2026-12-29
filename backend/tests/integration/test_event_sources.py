"""Durable source admission and tenant ownership against PostgreSQL."""

import asyncio
import hmac
from base64 import b64encode
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID

import anyio
import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.api import deps
from app.clients.redis import RedisClient
from app.core.background import drain
from app.core.config import settings
from app.core.exceptions import AuthorizationError, BadRequestError, NotFoundError
from app.core.permissions import AuthContext, Scope
from app.db import session
from app.db.locks import LockScope, hold_subject
from app.db.models.background_job import BackgroundJob
from app.db.models.event_source import (
    EventDelivery,
    EventDispatch,
    EventSource,
    EventSourceCredential,
    EventSubscription,
)
from app.db.models.organization import Organization
from app.db.models.resource_grant import ResourceGrant
from app.db.models.user import User
from app.db.models.workflow_run import WorkflowRun
from app.main import app
from app.schemas.agent_trigger import TriggerCreate
from app.schemas.event_source import (
    EventSourceCreate,
    EventSourceCreated,
    EventSourceUpdate,
    SourceAuth,
    SourceCredentials,
    SourceDeliveryRead,
)
from app.schemas.workflow import WorkflowPublish, WorkflowSettings
from app.services import event_sources as module
from app.services import rate_limit
from app.services.agent_trigger import AgentTriggerService
from app.services.event_source_samples import EventSourceSampleService
from app.services.event_sources import EventSourceService
from app.services.workflow_registry import WorkflowRegistryService
from app.worker.executors import Succeeded, run_handler
from app.worker.jobs import DISPATCH_SOURCE_EVENT, DispatchSourceEvent
from app.worker.registry import Handler, by_kind
from app.worker.tasks import event_source_tasks
from app.workflows.graph.model import WorkflowGraph
from tests.integration.test_routine_sources import world
from tests.integration.test_workflow_exposures import (
    _ctx,
    _graph,
    _member,
    _org,
    _publish,
    _user,
    _workflow,
)

pytestmark = pytest.mark.anyio


@pytest.fixture
async def source_world(db, monkeypatch):
    user = await _user(db)
    org = await _org(db, owner=user)
    ctx = _ctx(user, org)
    source = await EventSourceService(db).create(
        ctx,
        EventSourceCreate(
            name="Events",
            auth=SourceAuth(method="api_key", header_name="x-api-key", signature_prefix=""),
            credentials=SourceCredentials(secret=SecretStr("source-test-key")),
        ),
    )
    monkeypatch.setattr(
        rate_limit,
        "workflow_webhook_allowed",
        AsyncMock(return_value=rate_limit.Decision(allowed=True, retry_after_seconds=0)),
    )
    return ctx, org, user, source


async def _subscribed(db, world):
    ctx, org, user, source = world
    workflow = await _workflow(db, org=org, owner=user)
    published = await _publish(
        db, ctx, workflow, _graph("trigger.webhook", {"source_id": str(source.id)})
    )
    return workflow, published


async def _receive(db, source_id, event_id="event-1"):
    headers = {"x-api-key": "source-test-key"}
    if event_id is not None:
        headers["x-delivery-id"] = event_id
    return await EventSourceService(db).receive(
        source_id, body=b'{"issue":{"title":"Help"},"values":[false,0,null]}', headers=headers
    )


async def _count(db, model):
    return await db.scalar(select(func.count()).select_from(model))


@pytest.mark.security
@pytest.mark.parametrize("change", ["credential", "header"])
async def test_changed_auth_cannot_admit_a_previously_verified_delivery(
    db: AsyncSession, engine: AsyncEngine, source_world, monkeypatch, change: str
) -> None:
    ctx, _, _, source = source_world
    await db.commit()
    get_source = module.repo.get

    async def rotate_before_lock(session, source_id, **kwargs):
        if session is db and kwargs.get("lock"):
            async with async_sessionmaker(engine).begin() as editor:
                await editor.execute(text("SET LOCAL lock_timeout = '2s'"))
                sources = EventSourceService(editor)
                if change == "credential":
                    await sources.replace_credentials(
                        ctx, source_id, SourceCredentials(secret=SecretStr("replacement-key"))
                    )
                else:
                    await sources.update(
                        ctx,
                        source_id,
                        EventSourceUpdate(
                            auth=SourceAuth(
                                method="api_key", header_name="x-new-key", signature_prefix=""
                            )
                        ),
                    )
        return await get_source(session, source_id, **kwargs)

    monkeypatch.setattr(module.repo, "get", rotate_before_lock)
    with pytest.raises(AuthorizationError, match="authentication changed"):
        await _receive(db, source.id)
    assert await _count(db, EventDelivery) == 0


@pytest.mark.security
async def test_capture_is_granted_by_source_use_and_not_target_edit(
    db: AsyncSession, source_world
) -> None:
    _, org, _, source = source_world
    workflow, _ = await _subscribed(db, source_world)
    user = await _user(db)
    await _member(db, org=org, user=user, role="viewer")
    viewer = _ctx(user, org, role="viewer")

    cache = AsyncMock(spec=RedisClient)
    samples = EventSourceSampleService(db, cache)
    source_use = ResourceGrant(
        organization_id=org.id,
        resource_type="event_source",
        resource_id=source.id,
        subject_user_id=user.id,
        level="use",
    )
    db.add(source_use)
    await db.flush()
    listener = await samples.listen(viewer, source.id)
    stored = {call.args[0]: call.args[1] for call in cache.set.await_args_list}
    cache.get.side_effect = stored.get
    assert (await samples.caught(viewer, source.id, listener.listener_id)).state == "listening"

    await db.delete(source_use)
    db.add(
        ResourceGrant(
            organization_id=org.id,
            resource_type="workflow",
            resource_id=workflow.id,
            subject_user_id=user.id,
            level="edit",
        )
    )
    await db.flush()
    assert (await WorkflowRegistryService(db).get(viewer, workflow.id)).can_edit
    with pytest.raises(NotFoundError, match="Event source not found"):
        await samples.listen(viewer, source.id)
    with pytest.raises(NotFoundError, match="Event source not found"):
        await samples.caught(viewer, source.id, listener.listener_id)


@pytest.mark.security
async def test_source_list_pages_only_visible_sources_and_reports_granted_permissions(
    db: AsyncSession, source_world
) -> None:
    ctx, org, owner, hidden = source_world
    viewer = await _user(db)
    await _member(db, org=org, user=viewer, role="viewer")
    service = EventSourceService(db)
    shared = await service.create(ctx, EventSourceCreate(name="A grant"))
    published = await service.create(
        ctx, EventSourceCreate(name="B organization", visibility="org")
    )
    foreign = await _org(db, owner=owner)
    await service.create(
        _ctx(owner, foreign), EventSourceCreate(name="C foreign", visibility="org")
    )
    db.add(
        ResourceGrant(
            organization_id=org.id,
            resource_type="event_source",
            resource_id=shared.id,
            subject_user_id=viewer.id,
            level="use",
        )
    )
    await db.flush()

    reader = _ctx(viewer, org, role="viewer")
    first = await service.list(reader, limit=1)
    second = await service.list(reader, skip=1, limit=1)
    assert first.total == second.total == 2
    assert [item.id for item in first.items + second.items] == [shared.id, published.id]
    assert first.items[0].can_use and not first.items[0].can_edit
    assert all(item.id != hidden.id for item in first.items + second.items)
    assert (await service.list(ctx)).total == 3
    owned, total = await module.repo.list_sources(
        db,
        organization_id=org.id,
        user_id=viewer.id,
        scope=Scope.OWN,
        shared_ids=[shared.id],
        skip=0,
        limit=50,
    )
    assert total == 1 and [item.id for item in owned] == [shared.id]
    granted, total = await module.repo.list_sources(
        db,
        organization_id=org.id,
        user_id=owner.id,
        scope=Scope.NONE,
        shared_ids=[shared.id],
        skip=0,
        limit=50,
    )
    assert total == 1 and [item.id for item in granted] == [shared.id]


async def test_signed_delivery_to_one_source_url_dispatches_to_each_workflow_once(
    db: AsyncSession,
    engine: AsyncEngine,
    mock_redis: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = await _user(db)
    org = await _org(db, owner=user)
    ctx = _ctx(user, org)
    secret = "hubspot-test-key"
    monkeypatch.setattr(settings, "PUBLIC_BASE_URL", "https://example.test/")
    source = await EventSourceService(db).create(
        ctx,
        EventSourceCreate(
            name="HubSpot events",
            provider="hubspot",
            auth=SourceAuth(method="provider"),
            delivery_id_header="x-delivery-id",
            credentials=SourceCredentials(secret=SecretStr(secret)),
        ),
    )
    world = ctx, org, user, source
    first_workflow, first = await _subscribed(db, world)
    second_workflow, second = await _subscribed(db, world)
    assert first.exposure is not None and second.exposure is not None
    path = f"{settings.API_V1_STR}/webhooks/{source.id}"
    url = f"https://example.test{path}"
    assert source.webhook_url == first.exposure.webhook_url == second.exposure.webhook_url == url
    await db.commit()
    factory = async_sessionmaker(engine, expire_on_commit=False)

    monkeypatch.setattr(session, "async_session_maker", factory)
    monkeypatch.setitem(app.dependency_overrides, deps.get_redis, lambda: mock_redis)
    body = b'{ "issue": { "title": "Help" }, "values": [false, 0, null] }'
    timestamp = str(int(datetime.now(UTC).timestamp() * 1000))
    signature = hmac.digest(
        secret.encode(), f"POST{url}".encode() + body + timestamp.encode(), "sha256"
    )
    headers = {
        "x-hubspot-request-timestamp": timestamp,
        "x-hubspot-signature-v3": b64encode(signature).decode(),
        "x-delivery-id": "event-1",
    }
    async with AsyncClient(transport=ASGITransport(app=app)) as client:
        for _ in range(2):
            response = await client.post(url, content=body, headers=headers)
            assert response.status_code == 202
            assert not response.content
    await drain()

    assert await _count(db, EventDelivery) == 1
    assert await _count(db, EventDispatch) == 2
    assert (
        await db.scalar(
            select(func.count())
            .select_from(BackgroundJob)
            .where(BackgroundJob.kind == "dispatch-source-event")
        )
        == 2
    )
    dispatches = list(await db.scalars(select(EventDispatch)))
    await db.commit()

    @asynccontextmanager
    async def restarted_context():
        async with factory() as restarted, restarted.begin():
            yield restarted

    monkeypatch.setattr(event_source_tasks, "get_worker_db_context", restarted_context)
    for dispatch in dispatches:
        for _attempt in range(2):
            await event_source_tasks.dispatch_source_event(
                DispatchSourceEvent(
                    organization_id=ctx.organization_id,
                    dispatch_id=dispatch.id,
                )
            )
        await db.refresh(dispatch)
    runs = list(await db.scalars(select(WorkflowRun)))
    assert len(runs) == 2
    assert {run.workflow_id for run in runs} == {first_workflow.id, second_workflow.id}
    assert {run.workflow_version_id for run in runs} == {
        first.exposure.workflow_version_id,
        second.exposure.workflow_version_id,
    }
    assert all(
        run.input
        == {
            "body": {"issue": {"title": "Help"}, "values": [False, 0, None]},
            "delivery_id": "event-1",
        }
        for run in runs
    )
    assert all(row.status == "admitted" for row in dispatches)


async def test_delivery_history_is_bounded_and_counts_dispatches_without_payloads(
    db: AsyncSession, source_world
) -> None:
    ctx, _, _, source = source_world
    service = EventSourceService(db)
    assert not (await service.recent_deliveries(ctx, source.id)).items

    _, receipt, accepted = await _receive(db, source.id)
    _, _, duplicate = await _receive(db, source.id)
    assert accepted and not duplicate
    newest_at = await db.scalar(
        select(EventDelivery.created_at).where(EventDelivery.id == receipt.id)
    )
    assert newest_at is not None
    older = [
        EventDelivery(
            organization_id=ctx.organization_id,
            source_id=source.id,
            created_at=newest_at - timedelta(minutes=minute),
        )
        for minute in range(1, 22)
    ]
    other = await service.create(ctx, EventSourceCreate(name="Other source"))
    db.add_all(
        [
            *older,
            EventDelivery(
                organization_id=ctx.organization_id, source_id=other.id, created_at=newest_at
            ),
            *[
                EventDispatch(
                    organization_id=ctx.organization_id,
                    delivery_id=receipt.id,
                    status=dispatch_status,
                )
                for dispatch_status in ("pending", "admitted", "admitted", "skipped", "failed")
            ],
        ]
    )
    await db.flush()

    history = await service.recent_deliveries(ctx, source.id)
    assert [entry.id for entry in history.items] == [receipt.id, *(row.id for row in older[:19])]
    assert history.items[0].model_dump() == {
        "id": receipt.id,
        "received_at": newest_at,
        "pending": 1,
        "admitted": 2,
        "skipped": 1,
        "failed": 1,
    }
    assert history.items[1] == SourceDeliveryRead(
        id=older[0].id, received_at=older[0].created_at, pending=0, admitted=0, skipped=0, failed=0
    )


@pytest.mark.security
async def test_delivery_history_honors_source_view_grants_and_tenant_boundaries(
    db: AsyncSession, source_world
) -> None:
    _, org, owner, source = source_world
    _, receipt, _ = await _receive(db, source.id)
    viewer = await _user(db)
    await _member(db, org=org, user=viewer, role="viewer")
    ctx = _ctx(viewer, org, role="viewer")
    service = EventSourceService(db)
    with pytest.raises(NotFoundError):
        await service.recent_deliveries(ctx, source.id)

    db.add(
        ResourceGrant(
            organization_id=org.id,
            resource_type="event_source",
            resource_id=source.id,
            subject_user_id=viewer.id,
            level="read",
        )
    )
    await db.flush()
    with pytest.raises(NotFoundError):
        await service.require_use(ctx, source.id)
    assert [row.id for row in (await service.recent_deliveries(ctx, source.id)).items] == [
        receipt.id
    ]

    foreign_org = await _org(db, owner=owner)
    with pytest.raises(NotFoundError):
        await service.recent_deliveries(_ctx(owner, foreign_org), source.id)


@pytest.mark.security
async def test_delivery_detail_shows_retained_request_acknowledgement_and_dispatch_only(
    db: AsyncSession, source_world
) -> None:
    ctx, _, _, _ = source_world
    service = EventSourceService(db)
    source = await service.create(
        ctx,
        EventSourceCreate(
            name="Engineering",
            provider="github",
            auth=SourceAuth(method="provider"),
            credentials=SourceCredentials(secret=SecretStr("source-test-key")),
        ),
    )
    body = b'{"action":"opened"}'
    signature = hmac.digest(b"source-test-key", body, "sha256").hex()
    _, receipt, _ = await service.receive(
        source.id,
        body=body,
        headers={
            "x-github-delivery": "one",
            "x-github-event": "issues",
            "x-hub-signature-256": f"sha256={signature}",
            "authorization": "do-not-record",
        },
    )
    assert receipt.external_id == "one"
    # Configuration can change after admission, so the current source settings
    # cannot establish where an old receipt's dedupe key came from.
    stored = await module.repo.delivery(db, receipt.id, organization_id=ctx.organization_id)
    assert stored is not None
    stored.external_id = "sha1=historic-signature"
    stored.headers = {
        **stored.headers,
        "authorization": "legacy-private-key",
        "x-hub-signature": "sha1=legacy-private-signature",
    }
    await db.flush()
    completed = datetime.now(UTC)
    dispatch = await module.repo.save(
        db,
        EventDispatch(
            organization_id=ctx.organization_id,
            delivery_id=receipt.id,
            status="failed",
            error_code="FORBIDDEN",
            completed_at=completed,
        ),
    )
    detail = await service.delivery_detail(ctx, source.id, receipt.id)
    assert "external_id" not in detail.model_dump()
    assert "sha1=historic-signature" not in detail.model_dump_json()
    assert "legacy-private" not in detail.model_dump_json()
    assert detail.request.model_dump() == {
        "method": "POST",
        "headers": {"x-github-event": "issues"},
        "body": {"action": "opened"},
    }
    assert detail.response.model_dump() == {
        "status_code": 202,
        "headers": {"content-length": "0"},
        "body": None,
    }
    assert [row.model_dump() for row in detail.dispatches] == [
        {
            "id": dispatch.id,
            "status": "failed",
            "error_code": "FORBIDDEN",
            "completed_at": completed,
        }
    ]

    await module.repo.clear_terminal_payloads(db, before=completed + timedelta(minutes=1))
    expired = await service.delivery_detail(ctx, source.id, receipt.id)
    assert "sha1=historic-signature" not in expired.model_dump_json()
    assert expired.request.body is None and expired.request.headers == {}
    assert expired.response == detail.response
    assert expired.dispatches == detail.dispatches


@pytest.mark.security
async def test_delivery_detail_requires_use_and_the_exact_source_in_the_same_tenant(
    db: AsyncSession, source_world
) -> None:
    owner_ctx, org, owner, source = source_world
    _, receipt, _ = await _receive(db, source.id)
    viewer = await _user(db)
    await _member(db, org=org, user=viewer, role="viewer")
    viewer_ctx = _ctx(viewer, org, role="viewer")
    service = EventSourceService(db)
    grant = ResourceGrant(
        organization_id=org.id,
        resource_type="event_source",
        resource_id=source.id,
        subject_user_id=viewer.id,
        level="read",
    )
    db.add(grant)
    await db.flush()
    with pytest.raises(NotFoundError, match="Event source not found"):
        await service.delivery_detail(viewer_ctx, source.id, receipt.id)
    grant.level = "use"
    await db.flush()
    assert (await service.delivery_detail(viewer_ctx, source.id, receipt.id)).id == receipt.id
    unrelated = await service.create(owner_ctx, EventSourceCreate(name="Unrelated source"))
    with pytest.raises(NotFoundError, match="Delivery not found"):
        await service.delivery_detail(owner_ctx, unrelated.id, receipt.id)
    foreign = await _org(db, owner=owner)
    with pytest.raises(NotFoundError, match="Event source not found"):
        await service.delivery_detail(_ctx(owner, foreign), source.id, receipt.id)


async def test_concurrent_duplicate_admission_persists_one_receipt_and_dispatch(
    db, engine, source_world
):
    _, _, _, source = source_world
    await _subscribed(db, source_world)
    source_id = source.id
    await db.commit()
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def deliver():
        async with factory() as session, session.begin():
            _, _, accepted = await _receive(session, source_id)
            return accepted

    admitted = await asyncio.gather(deliver(), deliver())
    assert sorted(admitted) == [False, True]
    assert await _count(db, EventDelivery) == 1
    assert await _count(db, EventDispatch) == 1


async def test_detaching_one_workflow_during_receipt_keeps_the_other_dispatch(
    db: AsyncSession, engine: AsyncEngine, source_world, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx, _, _, source = source_world
    _, removed = await _subscribed(db, source_world)
    _, kept = await _subscribed(db, source_world)
    await db.commit()
    factory = async_sessionmaker(engine, expire_on_commit=False)
    reading_targets = anyio.Event()
    removing = anyio.Event()
    detached = anyio.Event()
    get_exposure = module.exposure_repo.get_by_id

    async def read_target(session: AsyncSession, exposure_id: UUID):
        reading_targets.set()
        await removing.wait()
        with anyio.move_on_after(0.2):
            await detached.wait()
        return await get_exposure(session, exposure_id)

    monkeypatch.setattr(module.exposure_repo, "get_by_id", read_target)

    async def receive() -> None:
        async with factory.begin() as session:
            assert (await _receive(session, source.id))[2]

    async def detach() -> None:
        await reading_targets.wait()
        async with factory.begin() as session:
            removing.set()
            await EventSourceService(session).unbind_workflow(removed.exposure.id)
        detached.set()

    with anyio.fail_after(8):
        async with anyio.create_task_group() as group:
            group.start_soon(receive)
            group.start_soon(detach)

    rows = (await db.scalars(select(EventDispatch))).all()
    assert len(rows) == 2
    assert sum(row.subscription_id is None for row in rows) == 1
    for row in rows:
        await EventSourceService(db).dispatch(ctx.organization_id, row.id)
    assert [run.workflow_version_id for run in await db.scalars(select(WorkflowRun))] == [
        kept.exposure.workflow_version_id
    ]


@pytest.mark.parametrize("detach_first", [True, False])
async def test_waiting_workflow_dispatch_reads_state_after_the_workflow_lock(
    db: AsyncSession,
    engine: AsyncEngine,
    source_world,
    monkeypatch: pytest.MonkeyPatch,
    detach_first: bool,
) -> None:
    ctx, _, _, source = source_world
    _, published = await _subscribed(db, source_world)
    await _receive(db, source.id)
    dispatch_id = await db.scalar(select(EventDispatch.id))
    assert dispatch_id is not None
    await db.commit()
    factory = async_sessionmaker(engine, expire_on_commit=False)
    entering_workflow_lock = anyio.Event()

    async def track_lock(session: AsyncSession, scope: LockScope, subject_id: UUID) -> None:
        entering_workflow_lock.set()
        await hold_subject(session, scope, subject_id)

    monkeypatch.setattr(module, "hold_subject", track_lock)
    # The actual admission lock is the first attempt on the old, deadlocking path.
    monkeypatch.setattr("app.services.workflow_execution.facade.hold_subject", track_lock)

    async def dispatch() -> None:
        async with factory.begin() as session:
            await EventSourceService(session).dispatch(ctx.organization_id, dispatch_id)

    with anyio.fail_after(8):
        async with anyio.create_task_group() as group, factory.begin() as publishing:
            await hold_subject(publishing, LockScope.WORKFLOW_FILE_BYTES, ctx.organization_id)
            group.start_soon(dispatch)
            await entering_workflow_lock.wait()
            service = EventSourceService(publishing)
            if detach_first:
                await service.unbind_workflow(published.exposure.id)
            else:
                await service.dispatch(ctx.organization_id, dispatch_id)

    row = await db.get(EventDispatch, dispatch_id, populate_existing=True)
    assert row is not None
    assert row.status == ("skipped" if detach_first else "admitted")
    assert (row.subscription_id is None) == detach_first
    assert await _count(db, WorkflowRun) == (0 if detach_first else 1)


@pytest.mark.parametrize("fits_after_cleanup", [True, False])
async def test_workflow_dispatch_only_retries_storage_refusals_that_can_clear(
    db: AsyncSession, source_world, monkeypatch: pytest.MonkeyPatch, fits_after_cleanup: bool
) -> None:
    ctx, _, _, source = source_world
    await _subscribed(db, source_world)
    _, first, _ = await _receive(db, source.id, "first")
    _, second, _ = await _receive(db, source.id, "later")
    first_dispatch = await db.scalar(
        select(EventDispatch).where(EventDispatch.delivery_id == first.id)
    )
    second_dispatch = await db.scalar(
        select(EventDispatch).where(EventDispatch.delivery_id == second.id)
    )
    assert first_dispatch is not None and second_dispatch is not None
    service = EventSourceService(db)
    await service.dispatch(ctx.organization_id, first_dispatch.id)
    running = await db.scalar(select(WorkflowRun))
    assert running is not None and running.inline_result_bytes > 1
    ceiling = running.inline_result_bytes - (0 if fits_after_cleanup else 1)
    monkeypatch.setattr(settings, "WORKFLOW_ORG_MAX_INLINE_RESULT_BYTES", ceiling)
    await service.dispatch(ctx.organization_id, second_dispatch.id)
    assert await _count(db, WorkflowRun) == 1
    if fits_after_cleanup:
        assert second_dispatch.status == "pending"
        running.inline_result_bytes = 0
        await db.flush()
        await service.dispatch(ctx.organization_id, second_dispatch.id)
        assert second_dispatch.status == "admitted"
        assert await _count(db, WorkflowRun) == 2
    else:
        assert second_dispatch.status == "failed"
        assert second_dispatch.error_code == "WORKFLOW_INLINE_STORAGE_LIMIT"


@pytest.mark.parametrize(
    "age,delay", [(timedelta(), timedelta(minutes=1)), (timedelta(days=1), timedelta(minutes=15))]
)
async def test_subscriber_at_capacity_retries_and_admits_the_waiting_delivery_once(
    db, source_world, age, delay
):
    ctx, _, _, source = source_world
    workflow, _ = await _subscribed(db, source_world)
    await WorkflowRegistryService(db).update_settings(
        ctx, workflow.id, WorkflowSettings(max_concurrent_runs=1)
    )
    _, first, _ = await _receive(db, source.id, "first")
    _, waiting, _ = await _receive(db, source.id, "waiting")
    active = await db.scalar(select(EventDispatch).where(EventDispatch.delivery_id == first.id))
    pending = await db.scalar(select(EventDispatch).where(EventDispatch.delivery_id == waiting.id))
    pending.created_at -= age
    await EventSourceService(db).dispatch(ctx.organization_id, active.id)
    running = await db.scalar(select(WorkflowRun))
    await db.commit()

    handlers = by_kind([Handler(DISPATCH_SOURCE_EVENT, event_source_tasks.dispatch_source_event)])
    payload = DispatchSourceEvent(organization_id=ctx.organization_id, dispatch_id=pending.id)
    raw = DISPATCH_SOURCE_EVENT.dump(payload)
    for _replay in range(2):
        assert isinstance(await run_handler(handlers, DISPATCH_SOURCE_EVENT.kind, raw), Succeeded)
    await db.refresh(pending)
    assert pending.status == "pending" and pending.completed_at is None
    assert await _count(db, WorkflowRun) == 1
    retries = list(
        await db.scalars(
            select(BackgroundJob).where(BackgroundJob.dedupe_key == f"event-dispatch:{pending.id}")
        )
    )
    assert len(retries) == 1
    retry = retries[0]
    assert retry.status == "queued"
    # `created_at` is when the transaction began, so a slow runner widens the gap.
    assert abs(retry.run_after - retry.created_at - delay) < timedelta(seconds=30)
    running.status = "succeeded"
    await db.commit()

    for _attempt in range(2):
        assert isinstance(await run_handler(handlers, retry.kind, retry.payload), Succeeded)
    await db.refresh(pending)
    assert pending.status == "admitted"
    runs = list(await db.scalars(select(WorkflowRun).where(WorkflowRun.id != running.id)))
    assert [run.input for run in runs] == [{"body": waiting.body, "delivery_id": "waiting"}]


@pytest.mark.parametrize("second_target", ["routine", "workflow"])
async def test_concurrent_attachments_to_one_source_both_commit(
    db: AsyncSession, engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch, second_target: str
) -> None:
    """A second attachment must wait before acquiring a conflicting foreign-key or audit lock."""
    ctx, existing, _, _ = await world(db)
    source = await EventSourceService(db).create(ctx, EventSourceCreate(name="Shared events"))
    owner = await db.get(User, ctx.subject_id)
    org = await db.get(Organization, ctx.organization_id)
    assert owner is not None and org is not None
    workflow = await _workflow(db, org=org, owner=owner)
    workflow.draft_graph = _graph("trigger.webhook", {"source_id": str(source.id)}).model_dump(
        mode="json"
    )
    workflow_id, revision = workflow.id, workflow.draft_revision
    source_id, agent_id = source.id, existing.agent_id
    await db.commit()
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    entered_binder = anyio.Event()
    release_binder = anyio.Event()
    original_bind = EventSourceService.bind_routine

    async with sessions() as first, sessions() as second:
        second_pid = await second.scalar(text("SELECT pg_backend_pid()"))

        async def pause_first_binder(
            service: EventSourceService, actor: AuthContext, selected: UUID, trigger_id: UUID
        ) -> None:
            if service.db is first:
                entered_binder.set()
                await release_binder.wait()
            await original_bind(service, actor, selected, trigger_id)

        monkeypatch.setattr(EventSourceService, "bind_routine", pause_first_binder)

        async def create_routine(session: AsyncSession) -> None:
            await AgentTriggerService(session).create(
                ctx,
                agent_id,
                TriggerCreate(trigger_type="event", source_id=source_id, prompt="Process event"),
            )
            await session.commit()

        async def attach_second() -> None:
            if second_target == "routine":
                await create_routine(second)
            else:
                await WorkflowRegistryService(second).publish(
                    ctx, workflow_id, WorkflowPublish(expected_revision=revision)
                )
                await second.commit()

        with anyio.fail_after(10):
            async with anyio.create_task_group() as group:
                group.start_soon(create_routine, first)
                await entered_binder.wait()
                group.start_soon(attach_second)
                for _ in range(500):
                    if await db.scalar(
                        text("SELECT cardinality(pg_blocking_pids(:pid))"), {"pid": second_pid}
                    ):
                        break
                    await anyio.sleep(0.01)
                else:
                    pytest.fail("The second attachment did not wait on PostgreSQL")
                release_binder.set()

    subscriptions = list(
        await db.scalars(select(EventSubscription).where(EventSubscription.source_id == source_id))
    )
    assert len(subscriptions) == 2
    assert sum(sub.trigger_id is not None for sub in subscriptions) == (
        2 if second_target == "routine" else 1
    )


async def test_queue_failure_rolls_back_receipt_and_partial_dispatch(db, source_world, monkeypatch):
    _, _, _, source = source_world
    await _subscribed(db, source_world)
    monkeypatch.setattr(module, "enqueue", AsyncMock(side_effect=RuntimeError("Queue unavailable")))
    with pytest.raises(RuntimeError, match="Queue unavailable"):
        async with db.begin_nested():
            await _receive(db, source.id)
    assert await _count(db, EventDelivery) == 0
    assert await _count(db, EventDispatch) == 0


@pytest.mark.security
async def test_one_subscriber_losing_authority_does_not_block_another(db, source_world):
    ctx, _, _, source = source_world
    denied, _ = await _subscribed(db, source_world)
    allowed, _ = await _subscribed(db, source_world)
    await _receive(db, source.id)
    denied.status = "archived"
    await db.flush()
    dispatches = list(await db.scalars(select(EventDispatch)))
    for row in dispatches:
        await EventSourceService(db).dispatch(ctx.organization_id, row.id)
    runs = list(await db.scalars(select(WorkflowRun)))
    assert [run.workflow_id for run in runs] == [allowed.id]
    assert sorted(row.status for row in dispatches) == ["admitted", "failed"]


async def test_republish_preserves_queued_subscription_version_and_principal(db, source_world):
    ctx, org, _, source = source_world
    workflow, published = await _subscribed(db, source_world)
    await _receive(db, source.id)
    dispatch = await db.scalar(select(EventDispatch))
    snapshot = dispatch.workflow_version_id
    new_publisher = await _user(db)
    await _member(db, org=org, user=new_publisher, role="owner")
    graph = WorkflowGraph.model_validate(workflow.draft_graph)
    second = await _publish(db, _ctx(new_publisher, org), workflow, graph)
    assert second.exposure.id == published.exposure.id
    assert second.exposure.workflow_version_id != snapshot
    await EventSourceService(db).dispatch(ctx.organization_id, dispatch.id)
    assert dispatch.status == "admitted"
    run = await db.scalar(select(WorkflowRun))
    assert run.workflow_version_id == snapshot
    assert run.execution_principal_user_id == ctx.user_id
    assert snapshot == published.exposure.workflow_version_id


@pytest.mark.security
async def test_source_visibility_and_tenant_are_independent_from_target_access(db, source_world):
    ctx, _, user, source = source_world
    other_org = await _org(db, owner=user)
    other = _ctx(user, other_org)
    with pytest.raises(NotFoundError):
        await EventSourceService(db).require_use(other, source.id)
    assert (await EventSourceService(db).require_use(ctx, source.id)).id == source.id


@pytest.mark.security
async def test_database_refuses_cross_tenant_source_credentials_deliveries_and_targets(
    db, source_world
):
    ctx, _, user, source = source_world
    _, published = await _subscribed(db, source_world)
    other_org = await _org(db, owner=user)
    other_source = await EventSourceService(db).create(
        _ctx(user, other_org), EventSourceCreate(name="Other source")
    )
    await EventSourceService(db).unbind_workflow(published.exposure.id)
    unused_credential = EventSourceCredential(
        organization_id=ctx.organization_id,
        sealed_secret="opaque",
        secret_key_version=1,
    )
    db.add(unused_credential)
    await db.flush()
    wrong_rows = [
        (
            EventSource(
                organization_id=other_org.id,
                owner_user_id=user.id,
                name="Wrong",
                provider="webhook",
                auth={},
                visibility="private",
                is_active=True,
                secret_id=unused_credential.id,
            ),
            "fk_event_source_credential_tenant",
        ),
        (
            EventDelivery(organization_id=other_org.id, source_id=source.id, body={}),
            "fk_event_delivery_source_tenant",
        ),
        (
            EventSubscription(
                organization_id=other_org.id,
                source_id=other_source.id,
                exposure_id=published.exposure.id,
            ),
            "fk_event_subscription_exposure_tenant",
        ),
        (
            EventSubscription(
                organization_id=ctx.organization_id,
                source_id=other_source.id,
                exposure_id=published.exposure.id,
            ),
            "fk_event_subscription_source_tenant",
        ),
    ]
    for row, constraint in wrong_rows:
        with pytest.raises(IntegrityError, match=constraint):
            async with db.begin_nested():
                db.add(row)
                await db.flush()
    assert await _count(db, EventSource) == 2
    assert await _count(db, EventDelivery) == 0
    assert await _count(db, EventSubscription) == 0


@pytest.mark.security
async def test_private_source_grants_allow_use_without_promoting_source_edit(db, source_world):
    ctx, org, owner, source = source_world
    viewer = await _user(db)
    await _member(db, org=org, user=viewer, role="viewer")
    viewer_ctx = _ctx(viewer, org, "viewer")
    service = EventSourceService(db)
    assert (await service.list(viewer_ctx)).items == []
    with pytest.raises(NotFoundError):
        await service.require_use(viewer_ctx, source.id)
    db.add(
        ResourceGrant(
            organization_id=ctx.organization_id,
            subject_user_id=viewer.id,
            resource_type="event_source",
            resource_id=source.id,
            level="use",
            created_by_user_id=owner.id,
        )
    )
    await db.flush()
    assert (await service.require_use(viewer_ctx, source.id)).id == source.id
    read = (await service.list(viewer_ctx)).items[0]
    assert read.can_use and not read.can_edit
    with pytest.raises(NotFoundError):
        await service.delete(viewer_ctx, source.id)
    assert (await service.list(ctx)).total == 1


async def test_deleting_an_unused_source_also_removes_its_credential(db, source_world):
    ctx, _, _, source = source_world
    await _receive(db, source.id)
    await EventSourceService(db).delete(ctx, source.id)
    assert await _count(db, EventSource) == 0
    assert await _count(db, EventSourceCredential) == 0
    assert await _count(db, EventDelivery) == 0


async def test_subscription_deletion_preserves_dispatch_history_and_source_deletion_is_blocked(
    db, source_world
):
    ctx, _, _, source = source_world
    _, published = await _subscribed(db, source_world)
    await _receive(db, source.id)
    with pytest.raises(BadRequestError, match="Detach"):
        await EventSourceService(db).delete(ctx, source.id)
    dispatch = await db.scalar(select(EventDispatch))
    await EventSourceService(db).unbind_workflow(published.exposure.id)
    await db.refresh(dispatch)
    await db.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
    assert dispatch.subscription_id is None
    assert dispatch.organization_id == ctx.organization_id


async def test_static_credentials_without_delivery_id_do_not_deduplicate_distinct_requests(
    db, source_world
):
    _, _, _, source = source_world
    assert (await _receive(db, source.id, None))[2]
    assert (await _receive(db, source.id, None))[2]
    assert await _count(db, EventDelivery) == 2


async def test_cleanup_keeps_pending_payloads_and_clears_terminal_payloads_only(db, source_world):
    ctx, _, _, source = source_world
    await _subscribed(db, source_world)
    await _receive(db, source.id)
    receipt = await db.scalar(select(EventDelivery))
    receipt.created_at = datetime.now(UTC) - timedelta(days=400)
    await db.flush()
    await EventSourceService(db).cleanup()
    await db.refresh(receipt)
    assert receipt.body is not None
    dispatch = await db.scalar(select(EventDispatch))
    await EventSourceService(db).dispatch(ctx.organization_id, dispatch.id)
    await EventSourceService(db).cleanup()
    await db.refresh(receipt)
    assert receipt.body is None and receipt.headers == {}


async def test_organization_deletion_removes_its_sources_and_accepted_work(db, source_world):
    _, org, _, source = source_world
    await _subscribed(db, source_world)
    await _receive(db, source.id)
    await db.delete(org)
    await db.flush()
    await db.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
    assert await _count(db, EventSource) == 0
    assert await _count(db, EventDelivery) == 0
    assert await _count(db, EventDispatch) == 0


@pytest.mark.parametrize(
    "job_state", ["queued", "running", "dead", "cancelled", "succeeded", "missing"]
)
async def test_retention_keeps_live_work_and_releases_only_abandoned_pending_payloads(
    db, source_world, job_state, monkeypatch
):
    _, _, _, source = source_world
    await _subscribed(db, source_world)
    await _receive(db, source.id)
    receipt = await db.scalar(select(EventDelivery))
    dispatch = await db.scalar(select(EventDispatch))
    job = await db.scalar(
        select(BackgroundJob).where(BackgroundJob.kind == "dispatch-source-event")
    )
    old = datetime.now(UTC) - timedelta(days=400)
    receipt.created_at = old
    dispatch.created_at = old
    if job_state == "missing":
        await db.delete(job)
    else:
        job.status = job_state
    await db.flush()

    @asynccontextmanager
    async def cleanup_context():
        yield db

    monkeypatch.setattr(event_source_tasks, "get_worker_db_context", cleanup_context)
    await event_source_tasks.cleanup_source_deliveries()
    await db.refresh(receipt)
    await db.refresh(dispatch)
    if job_state in {"queued", "running"}:
        assert receipt.body is not None
        assert dispatch.status == "pending"
        assert dispatch.completed_at is None
    else:
        assert receipt.body is None
        assert dispatch.status == "failed"
        assert dispatch.error_code == "DISPATCH_JOB_TERMINAL"
        assert dispatch.completed_at is not None


@pytest.mark.security
async def test_a_retry_keeps_a_legacy_github_receipt_after_reserved_header_rules_change(
    db: AsyncSession,
    engine: AsyncEngine,
    source_world: tuple[AuthContext, Organization, User, EventSourceCreated],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx, org, owner, _ = source_world
    service = EventSourceService(db)
    source = await service.create(
        ctx,
        EventSourceCreate(
            name="Legacy GitHub",
            provider="github",
            auth=SourceAuth(method="provider"),
            credentials=SourceCredentials(secret=SecretStr("source-test-key")),
        ),
    )
    stored = await module.repo.get(db, source.id, organization_id=ctx.organization_id)
    assert stored is not None
    stored.delivery_id_header = "x-hub-signature"
    await db.flush()
    await _subscribed(db, (ctx, org, owner, source))
    body = b'{"action":"opened"}'
    legacy_id = "sha1=" + hmac.digest(b"source-test-key", body, "sha1").hex()
    headers = {
        "x-github-event": "issues",
        "x-github-delivery": "provider-delivery-one",
        "x-hub-signature": legacy_id,
        "x-hub-signature-256": "sha256=" + hmac.digest(b"source-test-key", body, "sha256").hex(),
    }
    current_reserves = SourceAuth.reserves_header

    def before_upgrade(auth: SourceAuth, provider: str, header: str) -> bool:
        if provider == "github" and header.lower() == "x-hub-signature":
            return False
        return current_reserves(auth, provider, header)

    # The released writer accepted the SHA1 header as a configured event ID.
    with monkeypatch.context() as old:
        old.setattr(SourceAuth, "reserves_header", before_upgrade)
        _, first, admitted = await service.receive(source.id, body=body, headers=headers)
    assert admitted and first.external_id == legacy_id
    await db.commit()
    factory = async_sessionmaker(engine, expire_on_commit=False)

    @asynccontextmanager
    async def worker_session() -> AsyncGenerator[AsyncSession]:
        async with factory() as worker, worker.begin():
            yield worker

    monkeypatch.setattr(event_source_tasks, "get_worker_db_context", worker_session)
    first_dispatch = await db.scalar(select(EventDispatch))
    assert first_dispatch is not None
    await event_source_tasks.dispatch_source_event(
        DispatchSourceEvent(organization_id=ctx.organization_id, dispatch_id=first_dispatch.id)
    )
    await service.receive(source.id, body=body, headers=headers)
    await db.commit()
    for dispatch in await db.scalars(select(EventDispatch)):
        await event_source_tasks.dispatch_source_event(
            DispatchSourceEvent(organization_id=ctx.organization_id, dispatch_id=dispatch.id)
        )
    assert (await _count(db, EventDelivery), await _count(db, WorkflowRun)) == (1, 1)
