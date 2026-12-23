"""`WorkflowExecutionService` against a real Postgres, and its routes over HTTP.

The facade unit tests mock the repository and the route tests mock the
service, so neither can see what the database does to a row between two
statements - and a start that answered 500 on every call shipped past both.
Everything here runs on a real session: the facade directly, and the routes
through the app with the real service behind them and a session that commits
the way `DBSession` does.
"""

import json
import uuid
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy import update as sql_update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.api import deps
from app.core.config import settings
from app.core.exceptions import AuthorizationError, NotFoundError
from app.db.models.artifact import Artifact
from app.db.models.background_job import BackgroundJob
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.resource_grant import ResourceGrant, Visibility
from app.db.models.user import User
from app.db.models.workflow import Workflow, WorkflowStatus, WorkflowVersion
from app.db.models.workflow_run import (
    DispatchOutbox,
    DispatchOutboxStatus,
    NodeRun,
    WorkflowRun,
    WorkflowRunMode,
    WorkflowRunStatus,
    WorkflowRunTrigger,
)
from app.main import app
from app.repositories import workflow_run as workflow_run_repo
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.background_jobs import enqueue
from app.services.workflow_execution import WorkflowExecutionService, dispatcher
from app.worker.jobs import WORKFLOW_DISPATCH_NODE, DispatchWorkflowNode
from app.workflows.graph.model import NodeInstance, NodePosition, WorkflowGraph

pytestmark = pytest.mark.anyio


async def _user(db: AsyncSession) -> User:
    user = User(
        id=uuid.uuid4(),
        email=f"{uuid.uuid4().hex}@example.com",
        hashed_password="x",
        is_active=True,
    )
    db.add(user)
    await db.flush()
    return user


async def _org(db: AsyncSession, *, owner: User) -> Organization:
    org = Organization(
        id=uuid.uuid4(),
        name="Acme",
        slug=f"acme-{uuid.uuid4().hex[:8]}",
        created_by_user_id=owner.id,
    )
    db.add(org)
    await db.flush()
    await _member(db, org=org, user=owner, role="owner")
    return org


async def _member(db: AsyncSession, *, org: Organization, user: User, role: str) -> None:
    db.add(OrganizationMember(id=uuid.uuid4(), organization_id=org.id, user_id=user.id, role=role))
    await db.flush()


def _ctx(user: User, org: Organization, role: str = "owner") -> Principal:
    return Principal(
        active_member_role=role,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.NONE
        if Execution.REQUEST in (Execution.JOB, Execution.TRIGGER_FIRE, Execution.WORKFLOW_DISPATCH)
        else Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        user_id=user.id,
        organization_id=org.id,
    )


def _echo_graph() -> WorkflowGraph:
    entry = NodeInstance(
        id=uuid.uuid4(),
        definition_id="debug.echo",
        definition_version=1,
        config={"message": "hi"},
        layout=NodePosition(x=0, y=0),
    )
    return WorkflowGraph(entry_node_id=entry.id, nodes=(entry,))


async def _workflow(
    db: AsyncSession,
    *,
    org: Organization,
    owner: User,
    visibility: Visibility = Visibility.PRIVATE,
    published: bool = True,
) -> Workflow:
    graph = _echo_graph().model_dump(mode="json")
    workflow = Workflow(
        id=uuid.uuid4(),
        organization_id=org.id,
        owner_user_id=owner.id,
        slug=f"wf-{uuid.uuid4().hex[:8]}",
        name="Echo once",
        status=WorkflowStatus.PUBLISHED.value,
        visibility=visibility.value,
        draft_graph=graph,
    )
    db.add(workflow)
    await db.flush()
    if published:
        version = WorkflowVersion(
            id=uuid.uuid4(),
            workflow_id=workflow.id,
            organization_id=org.id,
            version=1,
            graph=graph,
        )
        db.add(version)
        await db.flush()
        workflow.current_version_id = version.id
        await db.flush()
    return workflow


class TestStartAndCancelOnARealSession:
    async def test_starting_a_run_answers_with_the_run_it_admitted(self, db: AsyncSession):
        """`_read` reads `updated_at` after the start's last event was
        appended - on a real session that attribute is expired by the flush,
        and reading it without a refresh raised `MissingGreenlet`."""
        owner = await _user(db)
        org = await _org(db, owner=owner)
        workflow = await _workflow(db, org=org, owner=owner)

        started = await WorkflowExecutionService(db).start(_ctx(owner, org), workflow.id)

        assert started.status == WorkflowRunStatus.RUNNING.value
        assert started.workflow_id == workflow.id
        assert started.updated_at is not None

    async def test_a_test_mode_start_answers_with_the_run_it_admitted(self, db: AsyncSession):
        owner = await _user(db)
        org = await _org(db, owner=owner)
        workflow = await _workflow(db, org=org, owner=owner, published=False)

        started = await WorkflowExecutionService(db).start(
            _ctx(owner, org), workflow.id, mode=WorkflowRunMode.TEST
        )

        assert started.mode == WorkflowRunMode.TEST.value
        assert started.workflow_version_id is None

    async def test_an_app_start_stores_the_page_and_version_and_keeps_them_when_the_page_goes(
        self, db: AsyncSession
    ):
        owner = await _user(db)
        org = await _org(db, owner=owner)
        workflow = await _workflow(db, org=org, owner=owner)
        workflow.live_trigger = "trigger.manual"
        page = Artifact(
            id=uuid.uuid4(), organization_id=org.id, name="tool", title="Tool", visibility="private"
        )
        db.add(page)
        await db.flush()

        started = await WorkflowExecutionService(db).start(
            _ctx(owner, org),
            workflow.id,
            triggered_by=WorkflowRunTrigger.APP,
            source_artifact_id=page.id,
            source_version_number=2,
        )

        run = await db.get(WorkflowRun, started.id)
        assert run is not None
        assert (run.triggered_by, run.source_artifact_id, run.source_version_number) == (
            "app",
            page.id,
            2,
        )
        await db.delete(page)
        await db.flush()
        await db.refresh(run)
        assert (run.source_artifact_id, run.source_version_number) == (None, 2)

    async def test_cancelling_a_run_answers_cancelled_and_closes_its_outbox(self, db: AsyncSession):
        owner = await _user(db)
        org = await _org(db, owner=owner)
        workflow = await _workflow(db, org=org, owner=owner)
        service = WorkflowExecutionService(db)
        started = await service.start(_ctx(owner, org), workflow.id)

        cancelled = await service.cancel(_ctx(owner, org), started.id)

        assert cancelled.status == WorkflowRunStatus.CANCELLED.value
        assert cancelled.ended_at is not None
        rows = (
            (
                await db.execute(
                    select(DispatchOutbox).where(DispatchOutbox.workflow_run_id == started.id)
                )
            )
            .scalars()
            .all()
        )
        assert [row.status for row in rows] == [DispatchOutboxStatus.CANCELLED.value]


@pytest.mark.security
async def test_a_context_with_no_subject_cannot_start_a_run(db: AsyncSession):
    """A run acts as the person who started it at every dispatch, so there
    must be one: a subject-less context (an embed, a key with no user) is
    refused at admission - even holding a role that could run it - and no
    run row is written."""
    owner = await _user(db)
    org = await _org(db, owner=owner)
    workflow = await _workflow(db, org=org, owner=owner, visibility=Visibility.ORG)
    nobody = Principal(
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.NONE
        if Execution.REQUEST in (Execution.JOB, Execution.TRIGGER_FIRE, Execution.WORKFLOW_DISPATCH)
        else Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        user_id=None,
        organization_id=org.id,
    )

    with pytest.raises(NotFoundError):
        await WorkflowExecutionService(db).start(nobody, workflow.id)

    assert (await db.execute(select(WorkflowRun))).scalars().all() == []


@pytest.fixture
async def http(engine: AsyncEngine, mock_redis: MagicMock):
    """The app with the real service behind it and a session that commits, as
    `DBSession` does. Yields the client, a one-item list holding whose context
    the next request uses, the org's owner and org, and a session factory for
    reading back what was committed."""
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as setup:
        owner = await _user(setup)
        org = await _org(setup, owner=owner)
        await setup.commit()
    caller: list[Principal] = [_ctx(owner, org)]

    async def session() -> AsyncGenerator[AsyncSession]:
        async with factory() as opened:
            try:
                yield opened
                await opened.commit()
            except BaseException:
                await opened.rollback()
                raise

    app.dependency_overrides[deps.get_db_session] = session
    app.dependency_overrides[deps.get_auth_context] = lambda: caller[0]
    app.dependency_overrides[deps.get_redis] = lambda: mock_redis

    @asynccontextmanager
    async def open_client() -> AsyncIterator[AsyncClient]:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client

    async with open_client() as client:
        yield client, caller, owner, org, factory
    app.dependency_overrides.clear()


def _url(suffix: str = "") -> str:
    return f"{settings.API_V1_STR}/workflow-runs{suffix}"


class TestRoutesWithTheRealService:
    async def test_start_then_cancel_over_http_commits_both(self, http):
        client, _caller, owner, org, factory = http
        async with factory() as setup:
            workflow = await _workflow(setup, org=org, owner=owner)
            await setup.commit()

        started = await client.post(_url(), json={"workflow_id": str(workflow.id)})
        assert started.status_code == 201, started.text
        run_id = started.json()["id"]

        cancelled = await client.post(_url(f"/{run_id}/cancel"))
        assert cancelled.status_code == 200, cancelled.text
        assert cancelled.json()["status"] == WorkflowRunStatus.CANCELLED.value

        async with factory() as reader:
            run = (
                await reader.execute(select(WorkflowRun).where(WorkflowRun.id == uuid.UUID(run_id)))
            ).scalar_one()
        assert run.status == WorkflowRunStatus.CANCELLED.value


async def _run_on(
    db: AsyncSession,
    workflow: Workflow,
    *,
    started_by: User,
    caused_by: WorkflowRun | None = None,
    public_origin: bool = False,
) -> WorkflowRun:
    """A run of `workflow`, written directly: these tests are about who may
    see or stop it, not about how it was admitted."""
    run = await workflow_run_repo.create_run(
        db,
        organization_id=workflow.organization_id,
        workflow_id=workflow.id,
        workflow_version_id=None,
        draft_graph_snapshot=workflow.draft_graph,
        mode=WorkflowRunMode.TEST.value,
        triggered_by="api" if caused_by is None else "workflow_call",
        execution_principal_user_id=started_by.id,
        budget_limit=None,
        node_count=1,
        deadline_at=None,
        root_run_id=caused_by.root_run_id if caused_by is not None else None,
        causation_run_id=caused_by.id if caused_by is not None else None,
        visited_trigger_ids=[],
        depth=caused_by.depth + 1 if caused_by is not None else 0,
        started_at=datetime.now(UTC),
        public_origin=public_origin,
    )
    return await workflow_run_repo.update_run(
        db, run=run, update_data={"status": WorkflowRunStatus.RUNNING.value}
    )


@pytest.mark.security
class TestWhoSeesAndStopsARun:
    @pytest.mark.parametrize("role", ["member", "viewer"])
    async def test_the_unfiltered_list_shows_owned_and_org_visible_runs_and_no_private_ones(
        self, db: AsyncSession, role: str
    ):
        """Scoped roles used to get an empty list without a filter: the grant
        lookup alone was taken for everything visible. A colleague's private
        workflow must still stay out."""
        owner = await _user(db)
        org = await _org(db, owner=owner)
        me = await _user(db)
        await _member(db, org=org, user=me, role=role)
        mine = await _workflow(db, org=org, owner=me)
        org_wide = await _workflow(db, org=org, owner=owner, visibility=Visibility.ORG)
        private = await _workflow(db, org=org, owner=owner)
        runs = {wf.id: await _run_on(db, wf, started_by=owner) for wf in (mine, org_wide, private)}

        listed = await WorkflowExecutionService(db).list(_ctx(me, org, role))

        assert listed.total == 2
        assert {item.id for item in listed.items} == {runs[mine.id].id, runs[org_wide.id].id}

    async def test_a_source_run_reference_requires_access_to_its_own_workflow(
        self, db: AsyncSession
    ):
        owner = await _user(db)
        org = await _org(db, owner=owner)
        viewer = await _user(db)
        await _member(db, org=org, user=viewer, role="viewer")
        source_workflow = await _workflow(db, org=org, owner=owner)
        child_workflow = await _workflow(db, org=org, owner=owner, visibility=Visibility.ORG)
        source = await _run_on(db, source_workflow, started_by=owner)
        child = await _run_on(db, child_workflow, started_by=owner, caused_by=source)
        db.expunge(source_workflow)
        ctx = _ctx(viewer, org, "viewer")
        service = WorkflowExecutionService(db)

        listed = await service.list(ctx, workflow_id=child_workflow.id)
        detail = await service.get(ctx, child.id)
        assert listed.items[0].causing_run is detail.causing_run is None
        assert listed.items[0].causation_run_id == detail.causation_run_id == source.id

        db.add(
            ResourceGrant(
                organization_id=org.id,
                subject_user_id=viewer.id,
                resource_type="workflow",
                resource_id=source_workflow.id,
                level="read",
            )
        )
        await db.flush()

        listed = await service.list(ctx, workflow_id=child_workflow.id)
        detail = await service.get(ctx, child.id)
        reference = detail.causing_run
        assert reference is not None
        assert reference.model_dump() == {
            "run_id": source.id,
            "workflow_id": source_workflow.id,
            "workflow_name": source_workflow.name,
        }
        assert listed.items[0].causing_run == reference
        cancelled = await service.cancel(_ctx(owner, org), child.id)
        assert cancelled.causing_run == reference

    @pytest.mark.parametrize("source_is_public", [True, False])
    async def test_an_api_key_only_gets_a_reference_to_a_public_origin_run(
        self, db: AsyncSession, source_is_public: bool
    ):
        owner = await _user(db)
        org = await _org(db, owner=owner)
        source_workflow = await _workflow(db, org=org, owner=owner)
        child_workflow = await _workflow(db, org=org, owner=owner)
        source = await _run_on(
            db, source_workflow, started_by=owner, public_origin=source_is_public
        )
        child = await _run_on(
            db, child_workflow, started_by=owner, caused_by=source, public_origin=True
        )
        ctx = Principal(
            active_member_role="owner",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.API_KEY,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            user_id=owner.id,
            organization_id=org.id,
            api_key_id=uuid.uuid4(),
        )
        service = WorkflowExecutionService(db)

        listed = await service.list(ctx, workflow_id=child_workflow.id)
        detail = await service.get(ctx, child.id)

        assert (detail.causing_run is not None) == source_is_public
        assert listed.items[0].causing_run == detail.causing_run

    async def test_a_source_reference_cannot_cross_organizations(self, db: AsyncSession):
        owner = await _user(db)
        org = await _org(db, owner=owner)
        other_org = await _org(db, owner=owner)
        source_workflow = await _workflow(db, org=other_org, owner=owner)
        child_workflow = await _workflow(db, org=org, owner=owner)
        source = await _run_on(db, source_workflow, started_by=owner)
        child = await _run_on(db, child_workflow, started_by=owner, caused_by=source)
        ctx = _ctx(owner, org)
        service = WorkflowExecutionService(db)

        listed = await service.list(ctx)
        detail = await service.get(ctx, child.id)

        assert listed.items[0].causing_run is detail.causing_run is None

    async def test_a_member_cannot_cancel_a_colleagues_run_they_can_see(self, db: AsyncSession):
        owner = await _user(db)
        org = await _org(db, owner=owner)
        member = await _user(db)
        await _member(db, org=org, user=member, role="member")
        workflow = await _workflow(db, org=org, owner=owner, visibility=Visibility.ORG)
        theirs = await _run_on(db, workflow, started_by=owner)

        with pytest.raises(AuthorizationError):
            await WorkflowExecutionService(db).cancel(_ctx(member, org, "member"), theirs.id)

    async def test_the_initiator_and_an_editor_may_cancel(self, db: AsyncSession):
        owner = await _user(db)
        org = await _org(db, owner=owner)
        member = await _user(db)
        await _member(db, org=org, user=member, role="member")
        workflow = await _workflow(db, org=org, owner=owner, visibility=Visibility.ORG)
        own_run = await _run_on(db, workflow, started_by=member)
        colleagues_run = await _run_on(db, workflow, started_by=member)
        service = WorkflowExecutionService(db)

        by_initiator = await service.cancel(_ctx(member, org, "member"), own_run.id)
        by_editor = await service.cancel(_ctx(owner, org), colleagues_run.id)

        assert by_initiator.status == by_editor.status == WorkflowRunStatus.CANCELLED.value


class TestCancellingWithdrawsTheTimers:
    async def test_a_cancelled_runs_queued_dispatch_jobs_are_withdrawn_and_no_others(
        self, db: AsyncSession
    ):
        owner = await _user(db)
        org = await _org(db, owner=owner)
        workflow = await _workflow(db, org=org, owner=owner)
        cancelled = await _run_on(db, workflow, started_by=owner)
        kept = await _run_on(db, workflow, started_by=owner)
        later = datetime.now(UTC) + timedelta(minutes=5)
        # Another organization's job naming the same run id is not this run's to withdraw.
        elsewhere = await _org(db, owner=owner)
        await enqueue(
            db,
            WORKFLOW_DISPATCH_NODE,
            DispatchWorkflowNode(workflow_run_id=cancelled.id, node_run_id=uuid.uuid4()),
            organization_id=elsewhere.id,
            run_after=later,
        )
        for run in (cancelled, cancelled, kept):
            await enqueue(
                db,
                WORKFLOW_DISPATCH_NODE,
                DispatchWorkflowNode(workflow_run_id=run.id, node_run_id=uuid.uuid4()),
                organization_id=org.id,
                run_after=later,
            )

        await WorkflowExecutionService(db).cancel(_ctx(owner, org), cancelled.id)

        jobs = (
            (await db.execute(select(BackgroundJob).where(BackgroundJob.organization_id == org.id)))
            .scalars()
            .all()
        )
        foreign = (
            await db.execute(
                select(BackgroundJob.status).where(BackgroundJob.organization_id == elsewhere.id)
            )
        ).scalar_one()
        assert foreign == "queued"
        by_run = {
            run_id: sorted(job.status for job in jobs if job.payload["workflow_run_id"] == run_id)
            for run_id in (str(cancelled.id), str(kept.id))
        }
        assert by_run == {str(cancelled.id): ["cancelled", "cancelled"], str(kept.id): ["queued"]}
        assert all(job.settled_at is not None for job in jobs if job.status == "cancelled")


class TestDeadline:
    async def test_a_run_started_with_a_deadline_fails_a_node_dispatched_after_it(
        self, db: AsyncSession, engine: AsyncEngine
    ):
        owner = await _user(db)
        org = await _org(db, owner=owner)
        workflow = await _workflow(db, org=org, owner=owner)
        started = await WorkflowExecutionService(db).start(
            _ctx(owner, org), workflow.id, deadline_seconds=60
        )
        assert started.deadline_at is not None
        assert 55 <= (started.deadline_at - started.started_at).total_seconds() <= 60
        await db.execute(
            sql_update(WorkflowRun)
            .where(WorkflowRun.id == started.id)
            .values(deadline_at=datetime.now(UTC) - timedelta(seconds=1))
        )
        await db.commit()

        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as claim_db:
            entry = (
                await claim_db.execute(select(NodeRun).where(NodeRun.workflow_run_id == started.id))
            ).scalar_one()
            claim = await dispatcher.claim(claim_db, node_run_id=entry.id)
            await claim_db.commit()
        assert claim is not None and claim.claimed_by is not None
        async with factory() as begin_db:
            begun = await dispatcher.begin_attempt(
                begin_db, workflow_run_id=started.id, node_run_id=entry.id, token=claim.claimed_by
            )
            await begin_db.commit()

        assert begun is None
        async with factory() as reader:
            run = (
                await reader.execute(select(WorkflowRun).where(WorkflowRun.id == started.id))
            ).scalar_one()
        assert run.status == WorkflowRunStatus.FAILED.value
        assert run.error is not None and run.error["code"] == "DEADLINE_EXCEEDED"


class TestTheWireWithTheRealService:
    @pytest.mark.security
    async def test_a_refused_run_and_a_missing_run_answer_identically(self, http):
        """Different answers confirmed that a run id exists, and named the
        private workflow behind it."""
        client, caller, owner, org, factory = http
        async with factory() as setup:
            workflow = await _workflow(setup, org=org, owner=owner)
            hidden = await _run_on(setup, workflow, started_by=owner)
            outsider = await _user(setup)
            await _member(setup, org=org, user=outsider, role="member")
            await setup.commit()
        caller[0] = _ctx(outsider, org, "member")
        missing = uuid.uuid4()

        for suffix in ("", "/events"):
            refused = await client.get(_url(f"/{hidden.id}{suffix}"))
            absent = await client.get(_url(f"/{missing}{suffix}"))
            assert refused.status_code == absent.status_code == 404
            assert refused.json() == _swap(absent.json(), missing, hidden.id)
            assert str(workflow.id) not in refused.text
        refused = await client.post(_url(f"/{hidden.id}/cancel"))
        absent = await client.post(_url(f"/{missing}/cancel"))
        assert refused.status_code == absent.status_code == 404
        assert refused.json() == _swap(absent.json(), missing, hidden.id)

    @pytest.mark.parametrize("cursor", ["99999999999999999999", "-5"])
    async def test_a_cursor_outside_the_sequence_range_is_a_400(self, http, cursor: str):
        client, _caller, owner, org, factory = http
        async with factory() as setup:
            workflow = await _workflow(setup, org=org, owner=owner)
            run = await _run_on(setup, workflow, started_by=owner)
            await setup.commit()

        response = await client.get(_url(f"/{run.id}/events"), params={"after": cursor})

        assert response.status_code == 400

    async def test_a_deadline_past_the_ceiling_is_refused(self, http):
        client, _caller, owner, org, factory = http
        async with factory() as setup:
            workflow = await _workflow(setup, org=org, owner=owner)
            await setup.commit()

        response = await client.post(
            _url(), json={"workflow_id": str(workflow.id), "deadline_seconds": 10**9}
        )

        assert response.status_code == 422


def _swap(body: dict, old: uuid.UUID, new: uuid.UUID) -> dict:
    """`body` with every mention of `old` replaced by `new`."""
    return json.loads(json.dumps(body).replace(str(old), str(new)))
