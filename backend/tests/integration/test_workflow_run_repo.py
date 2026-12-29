"""The workflow-run repository against a real Postgres.

Only a real database enforces the `CHECK`s (the graph-source XOR), the
partial unique indexes (`uq_dispatch_outbox_live_node_run`,
`ix_dispatch_outbox_pending_claim`) and the plain unique constraints
(`uq_node_run_identity`, `uq_node_attempt_number`, `uq_workflow_event_seq`)
this schema is supposed to guarantee - a mock would let a second live outbox
row through silently, which is exactly the bug the index exists to make
structurally impossible.
"""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.db.models.agent import Agent, AgentVersion
from app.db.models.agent_run import AgentRun, ApprovalStatus, RunStatus, ToolApproval
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.resource_grant import GrantLevel, ResourceGrant, Visibility
from app.db.models.user import User
from app.db.models.workflow import Workflow, WorkflowStatus
from app.db.models.workflow_run import (
    DispatchOutbox,
    DispatchOutboxStatus,
    NodeAttemptStatus,
    NodeRunStatus,
    ResourceRef,
    RetryGuarantee,
    WaitingReason,
    WorkflowRunMode,
    WorkflowRunStatus,
)
from app.repositories import agent_run as agent_run_repo
from app.repositories import background_task_kind as kind_repo
from app.repositories import workflow_run as workflow_run_repo
from app.repositories.workflow_run import TaskWorkReader
from app.services.authz import Action, AuthorizationService, Principal
from app.services.authz.types import Credential, Execution
from app.services.workflow_execution import dispatcher
from app.services.workflow_execution.reconciler import WorkflowReconcilerService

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


async def _org(db: AsyncSession) -> Organization:
    user = await _user(db)
    org = Organization(
        id=uuid.uuid4(),
        name="Acme",
        slug=f"acme-{uuid.uuid4().hex[:8]}",
        created_by_user_id=user.id,
    )
    db.add(org)
    await db.flush()
    return org


async def _workflow(
    db: AsyncSession,
    org: Organization,
    *,
    owner_user_id: uuid.UUID | None = None,
    visibility: Visibility = Visibility.PRIVATE,
) -> Workflow:
    workflow = Workflow(
        id=uuid.uuid4(),
        organization_id=org.id,
        owner_user_id=owner_user_id,
        slug=f"wf-{uuid.uuid4().hex[:8]}",
        name="Import orders",
        status=WorkflowStatus.PUBLISHED.value,
        visibility=visibility.value,
        draft_graph={},
    )
    db.add(workflow)
    await db.flush()
    return workflow


async def _run(db: AsyncSession, org: Organization, workflow: Workflow, **overrides: object):
    # `status` is not a `create_run` field - a run is born `queued` and moved
    # with `update_run` - so apply it after creation the way production does.
    status = overrides.pop("status", None)
    defaults: dict[str, object] = {
        "organization_id": org.id,
        "workflow_id": workflow.id,
        "workflow_version_id": None,
        "draft_graph_snapshot": {"entry_node_id": str(uuid.uuid4()), "nodes": []},
        "mode": WorkflowRunMode.TEST.value,
        "triggered_by": "api",
        "execution_principal_user_id": None,
        "budget_limit": None,
        "node_count": 1,
        "deadline_at": None,
        "root_run_id": None,
        "causation_run_id": None,
        "visited_trigger_ids": [],
        "depth": 0,
        "started_at": datetime.now(UTC),
    }
    defaults.update(overrides)
    run = await workflow_run_repo.create_run(db, **defaults)
    if status is not None:
        run = await workflow_run_repo.update_run(db, run=run, update_data={"status": status})
    return run


async def _node_run(db: AsyncSession, run, **overrides: object):
    """`create_node_run` only takes identity fields - anything else
    (`status`, `waiting_reason`, `waiting_agent_run_id`, ...) is applied with
    a follow-up `update_node_run`, the same two-step shape the dispatcher
    itself uses."""
    create_fields = {"organization_id", "workflow_run_id", "node_instance_id", "scope_path"}
    defaults: dict[str, object] = {
        "organization_id": run.organization_id,
        "workflow_run_id": run.id,
        "node_instance_id": uuid.uuid4(),
        "scope_path": [],
    }
    defaults.update({key: value for key, value in overrides.items() if key in create_fields})
    node_run = await workflow_run_repo.create_node_run(db, **defaults)
    extra = {key: value for key, value in overrides.items() if key not in create_fields}
    if extra:
        node_run = await workflow_run_repo.update_node_run(db, node_run=node_run, update_data=extra)
    return node_run


class TestCreateRun:
    async def test_a_root_run_points_at_its_own_id(self, db: AsyncSession):
        org = await _org(db)
        workflow = await _workflow(db, org)
        run = await _run(db, org, workflow)
        assert run.root_run_id == run.id
        assert run.causation_run_id is None

    async def test_a_caused_run_points_at_the_originating_root(self, db: AsyncSession):
        org = await _org(db)
        workflow = await _workflow(db, org)
        root = await _run(db, org, workflow)
        child = await _run(
            db, org, workflow, root_run_id=root.id, causation_run_id=root.id, depth=1
        )
        assert child.root_run_id == root.id
        assert child.causation_run_id == root.id
        assert child.depth == 1

    async def test_both_graph_sources_set_is_refused(self, db: AsyncSession):
        org = await _org(db)
        workflow = await _workflow(db, org)
        with pytest.raises(IntegrityError):
            await _run(
                db,
                org,
                workflow,
                workflow_version_id=uuid.uuid4(),
                draft_graph_snapshot={"entry_node_id": str(uuid.uuid4()), "nodes": []},
            )

    async def test_neither_graph_source_set_is_refused(self, db: AsyncSession):
        org = await _org(db)
        workflow = await _workflow(db, org)
        with pytest.raises(IntegrityError):
            await _run(db, org, workflow, workflow_version_id=None, draft_graph_snapshot=None)


class TestNotifyPrincipalWhenDone:
    """#3959 review: a run an agent stopped waiting on tells its person when it ends."""

    async def test_a_live_run_of_the_caller_is_marked_and_no_other(self, db: AsyncSession):
        org = await _org(db)
        workflow = await _workflow(db, org)
        person, stranger = await _user(db), await _user(db)
        run = await _run(db, org, workflow, execution_principal_user_id=person.id)
        other_org = await _org(db)

        assert not await workflow_run_repo.notify_principal_when_done(
            db, run_id=run.id, organization_id=org.id, user_id=stranger.id
        )
        assert not await workflow_run_repo.notify_principal_when_done(
            db, run_id=run.id, organization_id=other_org.id, user_id=person.id
        )
        assert await workflow_run_repo.notify_principal_when_done(
            db, run_id=run.id, organization_id=org.id, user_id=person.id
        )
        await db.refresh(run)
        assert run.notify_when_done is True

    @pytest.mark.parametrize(
        "status", [status for status in WorkflowRunStatus if status.is_terminal]
    )
    async def test_an_ended_run_is_left_as_it_ended(
        self, db: AsyncSession, status: WorkflowRunStatus
    ):
        org = await _org(db)
        workflow = await _workflow(db, org)
        person = await _user(db)
        run = await _run(
            db, org, workflow, execution_principal_user_id=person.id, status=status.value
        )

        assert not await workflow_run_repo.notify_principal_when_done(
            db, run_id=run.id, organization_id=org.id, user_id=person.id
        )
        await db.refresh(run)
        assert run.notify_when_done is False


class TestGetRunIsScoped:
    async def test_get_run_is_scoped_to_the_organization(self, db: AsyncSession):
        org_a = await _org(db)
        org_b = await _org(db)
        workflow = await _workflow(db, org_a)
        run = await _run(db, org_a, workflow)
        assert await workflow_run_repo.get_run(db, run.id, organization_id=org_a.id) is not None
        assert await workflow_run_repo.get_run(db, run.id, organization_id=org_b.id) is None

    async def test_get_run_by_id_for_update_is_unscoped(self, db: AsyncSession):
        org = await _org(db)
        workflow = await _workflow(db, org)
        run = await _run(db, org, workflow)
        found = await workflow_run_repo.get_run_by_id_for_update(db, run.id)
        assert found is not None
        assert found.id == run.id


class TestNodeRunIdentity:
    async def test_the_same_identity_twice_is_refused(self, db: AsyncSession):
        org = await _org(db)
        workflow = await _workflow(db, org)
        run = await _run(db, org, workflow)
        node_instance_id = uuid.uuid4()
        await _node_run(db, run, node_instance_id=node_instance_id, scope_path=[])
        with pytest.raises(IntegrityError):
            await _node_run(db, run, node_instance_id=node_instance_id, scope_path=[])

    async def test_a_different_scope_path_is_a_different_identity(self, db: AsyncSession):
        org = await _org(db)
        workflow = await _workflow(db, org)
        run = await _run(db, org, workflow)
        node_instance_id = uuid.uuid4()
        first = await _node_run(
            db,
            run,
            node_instance_id=node_instance_id,
            scope_path=[{"loop_node_id": "x", "index": 0}],
        )
        second = await _node_run(
            db,
            run,
            node_instance_id=node_instance_id,
            scope_path=[{"loop_node_id": "x", "index": 1}],
        )
        assert first.id != second.id

    async def test_get_by_identity_finds_the_row(self, db: AsyncSession):
        org = await _org(db)
        workflow = await _workflow(db, org)
        run = await _run(db, org, workflow)
        node_instance_id = uuid.uuid4()
        created = await _node_run(db, run, node_instance_id=node_instance_id)
        found = await workflow_run_repo.get_node_run_by_identity(
            db, workflow_run_id=run.id, node_instance_id=node_instance_id, scope_path=[]
        )
        assert found is not None
        assert found.id == created.id


class TestNodeAttemptOrdering:
    async def test_the_same_attempt_number_twice_is_refused(self, db: AsyncSession):
        org = await _org(db)
        workflow = await _workflow(db, org)
        run = await _run(db, org, workflow)
        node_run = await _node_run(db, run)
        await workflow_run_repo.create_attempt(
            db,
            organization_id=org.id,
            node_run_id=node_run.id,
            attempt_no=1,
            idempotency_key="k1",
            retry_guarantee=RetryGuarantee.IDEMPOTENT.value,
            started_at=datetime.now(UTC),
        )
        with pytest.raises(IntegrityError):
            await workflow_run_repo.create_attempt(
                db,
                organization_id=org.id,
                node_run_id=node_run.id,
                attempt_no=1,
                idempotency_key="k2",
                retry_guarantee=RetryGuarantee.IDEMPOTENT.value,
                started_at=datetime.now(UTC),
            )

    async def test_get_latest_attempt_finds_the_highest_number(self, db: AsyncSession):
        org = await _org(db)
        workflow = await _workflow(db, org)
        run = await _run(db, org, workflow)
        node_run = await _node_run(db, run)
        for n in (1, 2, 3):
            await workflow_run_repo.create_attempt(
                db,
                organization_id=org.id,
                node_run_id=node_run.id,
                attempt_no=n,
                idempotency_key=f"k{n}",
                retry_guarantee=RetryGuarantee.IDEMPOTENT.value,
                started_at=datetime.now(UTC),
            )
        latest = await workflow_run_repo.get_latest_attempt(db, node_run_id=node_run.id)
        assert latest is not None
        assert latest.attempt_no == 3


class TestDispatchOutboxClaim:
    async def test_claiming_a_pending_row_succeeds(self, db: AsyncSession):
        org = await _org(db)
        workflow = await _workflow(db, org)
        run = await _run(db, org, workflow)
        node_run = await _node_run(db, run)
        await workflow_run_repo.create_outbox(
            db,
            organization_id=org.id,
            workflow_run_id=run.id,
            node_run_id=node_run.id,
        )
        # `func.now()` in `claim_outbox`'s own predicate is the *transaction's*
        # start time in Postgres, not wall-clock at statement time - frozen
        # before `available_at` above was even computed. A commit here starts
        # a fresh transaction, matching how `claim` always runs in its own
        # transaction in production (never the one that created the row).
        await db.commit()
        token = uuid.uuid4()
        claimed = await workflow_run_repo.claim_outbox(
            db,
            node_run_id=node_run.id,
            token=token,
            lease_seconds=60,
        )
        assert claimed is not None
        assert claimed.claimed_by == token
        assert claimed.status == DispatchOutboxStatus.CLAIMED.value

    async def test_claiming_an_already_claimed_row_with_a_live_lease_fails(self, db: AsyncSession):
        org = await _org(db)
        workflow = await _workflow(db, org)
        run = await _run(db, org, workflow)
        node_run = await _node_run(db, run)
        await workflow_run_repo.create_outbox(
            db,
            organization_id=org.id,
            workflow_run_id=run.id,
            node_run_id=node_run.id,
        )
        await db.commit()
        await workflow_run_repo.claim_outbox(
            db,
            node_run_id=node_run.id,
            token=uuid.uuid4(),
            lease_seconds=300,
        )
        await db.commit()
        second = await workflow_run_repo.claim_outbox(
            db,
            node_run_id=node_run.id,
            token=uuid.uuid4(),
            lease_seconds=300,
        )
        assert second is None

    async def test_a_lease_expired_claim_is_reclaimable(self, db: AsyncSession):
        org = await _org(db)
        workflow = await _workflow(db, org)
        run = await _run(db, org, workflow)
        node_run = await _node_run(db, run)
        await workflow_run_repo.create_outbox(
            db,
            organization_id=org.id,
            workflow_run_id=run.id,
            node_run_id=node_run.id,
        )
        await db.commit()
        # A lease that already expired, exactly the shape a dead worker leaves.
        await workflow_run_repo.claim_outbox(
            db,
            node_run_id=node_run.id,
            token=uuid.uuid4(),
            lease_seconds=-1,
        )
        await db.commit()
        new_token = uuid.uuid4()
        reclaimed = await workflow_run_repo.claim_outbox(
            db,
            node_run_id=node_run.id,
            token=new_token,
            lease_seconds=300,
        )
        assert reclaimed is not None
        assert reclaimed.claimed_by == new_token

    async def test_a_row_not_yet_available_cannot_be_claimed(self, db: AsyncSession):
        org = await _org(db)
        workflow = await _workflow(db, org)
        run = await _run(db, org, workflow)
        node_run = await _node_run(db, run)
        await workflow_run_repo.create_outbox(
            db,
            organization_id=org.id,
            workflow_run_id=run.id,
            node_run_id=node_run.id,
            available_at=datetime.now(UTC) + timedelta(minutes=5),
        )
        await db.commit()
        claimed = await workflow_run_repo.claim_outbox(
            db,
            node_run_id=node_run.id,
            token=uuid.uuid4(),
            lease_seconds=60,
        )
        assert claimed is None

    async def test_a_second_live_outbox_row_for_the_same_node_run_is_refused(
        self, db: AsyncSession
    ):
        org = await _org(db)
        workflow = await _workflow(db, org)
        run = await _run(db, org, workflow)
        node_run = await _node_run(db, run)
        await workflow_run_repo.create_outbox(
            db,
            organization_id=org.id,
            workflow_run_id=run.id,
            node_run_id=node_run.id,
        )
        with pytest.raises(IntegrityError):
            await workflow_run_repo.create_outbox(
                db,
                organization_id=org.id,
                workflow_run_id=run.id,
                node_run_id=node_run.id,
            )

    async def test_a_new_outbox_row_is_allowed_once_the_old_one_is_done(self, db: AsyncSession):
        org = await _org(db)
        workflow = await _workflow(db, org)
        run = await _run(db, org, workflow)
        node_run = await _node_run(db, run)
        first = await workflow_run_repo.create_outbox(
            db,
            organization_id=org.id,
            workflow_run_id=run.id,
            node_run_id=node_run.id,
        )
        await workflow_run_repo.mark_outbox_done(db, outbox=first)
        second = await workflow_run_repo.create_outbox(
            db,
            organization_id=org.id,
            workflow_run_id=run.id,
            node_run_id=node_run.id,
        )
        assert second.id != first.id

    async def test_only_due_pending_rows_are_taken_and_stamped_submitted(self, db: AsyncSession):
        org = await _org(db)
        workflow = await _workflow(db, org)
        run = await _run(db, org, workflow)
        due_node_run = await _node_run(db, run)
        future_node_run = await _node_run(db, run)
        due = await workflow_run_repo.create_outbox(
            db,
            organization_id=org.id,
            workflow_run_id=run.id,
            node_run_id=due_node_run.id,
            available_at=datetime.now(UTC) - timedelta(seconds=1),
        )
        await workflow_run_repo.create_outbox(
            db,
            organization_id=org.id,
            workflow_run_id=run.id,
            node_run_id=future_node_run.id,
            available_at=datetime.now(UTC) + timedelta(hours=1),
        )
        await db.commit()  # fresh `func.now()` for the scan below
        # A lease on: the due row's job came due then and the row is still pending.
        rows = await workflow_run_repo.take_due_for_submission(
            db, resubmit_before=datetime.now(UTC) + timedelta(seconds=1)
        )
        ids = {row.id for row in rows}
        assert due.id in ids
        assert all(row.node_run_id != future_node_run.id for row in rows)
        assert all(row.submitted_at is not None for row in rows)

    async def test_a_row_is_taken_once_per_interval_after_its_job_was_due(self, db: AsyncSession):
        """One job per row per interval: a backed-up worker pool must not get a
        fresh job for the same row on every poll tick."""
        org = await _org(db)
        workflow = await _workflow(db, org)
        run = await _run(db, org, workflow)
        node_run = await _node_run(db, run)
        row = await workflow_run_repo.create_outbox(
            db, organization_id=org.id, workflow_run_id=run.id, node_run_id=node_run.id
        )
        await db.commit()
        within_lease = datetime.now(UTC) - timedelta(minutes=2)

        # Its own job came due just now and is still inside its lease.
        first = await workflow_run_repo.take_due_for_submission(db, resubmit_before=within_lease)
        await db.commit()
        # A lease later with the row still pending, the backstop takes it ...
        second = await workflow_run_repo.take_due_for_submission(
            db, resubmit_before=datetime.now(UTC) + timedelta(seconds=1)
        )
        await db.commit()
        # ... and stamps it, so the next tick leaves it alone.
        third = await workflow_run_repo.take_due_for_submission(db, resubmit_before=within_lease)

        assert first == []
        assert [taken.id for taken in second] == [row.id]
        assert third == []

    async def test_a_row_whose_job_came_due_within_the_lease_is_left_to_that_job(
        self, db: AsyncSession
    ):
        org = await _org(db)
        workflow = await _workflow(db, org)
        run = await _run(db, org, workflow)
        node_run = await _node_run(db, run)
        await workflow_run_repo.create_outbox(
            db,
            organization_id=org.id,
            workflow_run_id=run.id,
            node_run_id=node_run.id,
        )
        await db.commit()

        taken = await workflow_run_repo.take_due_for_submission(
            db, resubmit_before=datetime.now(UTC) - timedelta(minutes=2)
        )

        assert taken == []

    async def test_a_paused_organizations_rows_do_not_take_the_batch_from_the_others(
        self, db: AsyncSession
    ):
        """Nothing claims a paused kind's jobs, so its overdue rows would be taken, and
        taken again, while another organization's lost dispatch never got a turn."""
        rows: dict[str, uuid.UUID] = {}
        orgs = {"paused": await _org(db), "other": await _org(db)}
        for name, org in orgs.items():
            workflow = await _workflow(db, org)
            run = await _run(db, org, workflow)
            node_run = await _node_run(db, run)
            await workflow_run_repo.create_outbox(
                db, organization_id=org.id, workflow_run_id=run.id, node_run_id=node_run.id
            )
            rows[name] = node_run.id
        await kind_repo.pause(db, "workflow-dispatch-node", orgs["paused"].id, reason="test")
        await db.commit()

        taken = await workflow_run_repo.take_due_for_submission(
            db, resubmit_before=datetime.now(UTC) + timedelta(seconds=1)
        )

        assert {row.node_run_id for row in taken} == {rows["other"]}

        await kind_repo.pause(db, "workflow-dispatch-node", None, reason="test")
        await db.commit()
        assert (
            await workflow_run_repo.take_due_for_submission(
                db, resubmit_before=datetime.now(UTC) + timedelta(seconds=1)
            )
            == []
        )


class TestEvents:
    async def test_seq_increments_per_run_and_the_run_row_tracks_it(self, db: AsyncSession):
        org = await _org(db)
        workflow = await _workflow(db, org)
        run = await _run(db, org, workflow)
        first = await workflow_run_repo.append_event(
            db, run=run, kind="run_started", node_run_id=None, payload={}
        )
        second = await workflow_run_repo.append_event(
            db, run=run, kind="run_succeeded", node_run_id=None, payload={}
        )
        assert first.seq == 0
        assert second.seq == 1
        assert run.next_event_seq == 2

    async def test_list_events_since_excludes_everything_up_to_the_cursor(self, db: AsyncSession):
        org = await _org(db)
        workflow = await _workflow(db, org)
        run = await _run(db, org, workflow)
        for kind in ("a", "b", "c"):
            await workflow_run_repo.append_event(
                db, run=run, kind=kind, node_run_id=None, payload={}
            )
        rows = await workflow_run_repo.list_events_since(
            db, workflow_run_id=run.id, organization_id=org.id, after_seq=0
        )
        assert [row.kind for row in rows] == ["b", "c"]

    async def test_events_are_scoped_to_the_organization(self, db: AsyncSession):
        org_a = await _org(db)
        org_b = await _org(db)
        workflow = await _workflow(db, org_a)
        run = await _run(db, org_a, workflow)
        await workflow_run_repo.append_event(
            db, run=run, kind="run_started", node_run_id=None, payload={}
        )
        rows = await workflow_run_repo.list_events_since(
            db, workflow_run_id=run.id, organization_id=org_b.id, after_seq=None
        )
        assert rows == []


async def _parked_agent_run(
    db: AsyncSession,
    org: Organization,
    *,
    slug: str,
    status: str = RunStatus.AWAITING_APPROVAL.value,
) -> tuple[Agent, AgentRun]:
    agent = Agent(id=uuid.uuid4(), organization_id=org.id, slug=slug, name="Clerk", draft_spec={})
    db.add(agent)
    await db.flush()
    agent_run = AgentRun(
        id=uuid.uuid4(),
        organization_id=org.id,
        agent_id=agent.id,
        surface="api",
        status=status,
        started_at=datetime.now(UTC),
    )
    db.add(agent_run)
    await db.flush()
    return agent, agent_run


class TestStaleApprovalWaits:
    """`ApprovalService.decide` only ever writes `ToolApproval` - never

    `agent_runs.status`, which stays `awaiting_approval` until something
    actually calls `AgentRunnerService.resume` - so "the decision already
    landed" has to be read off `tool_approvals.status`, not off the agent
    run. See the comment on `list_stale_approval_waits` itself.
    """

    async def test_finds_a_node_run_whose_blocking_approval_was_decided(self, db: AsyncSession):
        org = await _org(db)
        workflow = await _workflow(db, org)
        run = await _run(db, org, workflow)
        agent, agent_run = await _parked_agent_run(db, org, slug="clerk")
        db.add(
            ToolApproval(
                id=uuid.uuid4(),
                organization_id=org.id,
                run_id=agent_run.id,
                agent_id=agent.id,
                tool_id="send_email",
                status=ApprovalStatus.APPROVED.value,
            )
        )
        await db.flush()
        node_run = await _node_run(
            db,
            run,
            status=NodeRunStatus.WAITING.value,
            waiting_reason="approval",
            waiting_agent_run_id=agent_run.id,
        )
        found = await workflow_run_repo.list_stale_approval_waits(db)
        assert node_run.id in {row.id for row in found}

    async def test_a_node_run_whose_owning_workflow_run_is_terminal_is_not_found(
        self, db: AsyncSession
    ):
        """`cancel()` leaves a waiting `NodeRun` and its linked `agent_runs`

        row exactly as they were (a documented gap -
        `WorkflowExecutionService.cancel`), so the two other guards stay
        true forever once the approval is decided. Without excluding a
        terminal owning run here, `wake_stale_approval_decisions` would
        re-insert an outbox row on every sweep for `begin_attempt` to
        immediately close again as soon as it saw the cancelled run -
        forever, not once.
        """
        org = await _org(db)
        workflow = await _workflow(db, org)
        run = await _run(db, org, workflow)
        run = await workflow_run_repo.update_run(
            db, run=run, update_data={"status": WorkflowRunStatus.CANCELLED.value}
        )
        agent, agent_run = await _parked_agent_run(db, org, slug="clerk-cancelled-run")
        db.add(
            ToolApproval(
                id=uuid.uuid4(),
                organization_id=org.id,
                run_id=agent_run.id,
                agent_id=agent.id,
                tool_id="send_email",
                status=ApprovalStatus.APPROVED.value,
            )
        )
        await db.flush()
        node_run = await _node_run(
            db,
            run,
            status=NodeRunStatus.WAITING.value,
            waiting_reason="approval",
            waiting_agent_run_id=agent_run.id,
        )
        found = await workflow_run_repo.list_stale_approval_waits(db)
        assert node_run.id not in {row.id for row in found}

    @pytest.mark.security
    async def test_a_node_run_whose_approval_is_still_pending_is_not_found(self, db: AsyncSession):
        """The reconciler backstop must not race ahead of the human: a

        `NodeRun` parked on a call nobody has decided yet is not "the wake
        was lost", it is "there is nothing to wake yet."
        """
        org = await _org(db)
        workflow = await _workflow(db, org)
        run = await _run(db, org, workflow)
        agent, agent_run = await _parked_agent_run(db, org, slug="clerk-pending")
        db.add(
            ToolApproval(
                id=uuid.uuid4(),
                organization_id=org.id,
                run_id=agent_run.id,
                agent_id=agent.id,
                tool_id="send_email",
                status=ApprovalStatus.PENDING.value,
            )
        )
        await db.flush()
        node_run = await _node_run(
            db,
            run,
            status=NodeRunStatus.WAITING.value,
            waiting_reason="approval",
            waiting_agent_run_id=agent_run.id,
        )
        found = await workflow_run_repo.list_stale_approval_waits(db)
        assert node_run.id not in {row.id for row in found}

    @pytest.mark.parametrize(
        "agent_status,woken",
        [
            # Ended without ever being resumed - an expired approval cancels it.
            (RunStatus.CANCELLED.value, True),
            (RunStatus.FAILED.value, True),
            # Somebody is resuming it right now; the node is found once it ends.
            (RunStatus.RUNNING.value, False),
        ],
    )
    async def test_an_agent_run_that_moved_on_wakes_its_node_once_it_is_not_running(
        self, db: AsyncSession, agent_status: str, woken: bool
    ):
        """A node parked on an agent run that ended unresumed must wake, so its
        handler sees that outcome and fails the node - left alone it would wait
        for ever on a run nothing will resume."""
        org = await _org(db)
        workflow = await _workflow(db, org)
        run = await _run(db, org, workflow)
        agent, agent_run = await _parked_agent_run(
            db, org, slug=f"clerk-{agent_status}", status=agent_status
        )
        db.add(
            ToolApproval(
                id=uuid.uuid4(),
                organization_id=org.id,
                run_id=agent_run.id,
                agent_id=agent.id,
                tool_id="send_email",
                status=ApprovalStatus.EXPIRED.value,
            )
        )
        await db.flush()
        node_run = await _node_run(
            db,
            run,
            status=NodeRunStatus.WAITING.value,
            waiting_reason="approval",
            waiting_agent_run_id=agent_run.id,
        )
        found = await workflow_run_repo.list_stale_approval_waits(db)
        assert (node_run.id in {row.id for row in found}) is woken

    async def test_a_node_run_already_covered_by_a_live_outbox_row_is_excluded(
        self, db: AsyncSession
    ):
        org = await _org(db)
        workflow = await _workflow(db, org)
        run = await _run(db, org, workflow)
        agent, agent_run = await _parked_agent_run(db, org, slug="clerk2")
        db.add(
            ToolApproval(
                id=uuid.uuid4(),
                organization_id=org.id,
                run_id=agent_run.id,
                agent_id=agent.id,
                tool_id="send_email",
                status=ApprovalStatus.APPROVED.value,
            )
        )
        await db.flush()
        node_run = await _node_run(
            db,
            run,
            status=NodeRunStatus.WAITING.value,
            waiting_reason="approval",
            waiting_agent_run_id=agent_run.id,
        )
        await workflow_run_repo.create_outbox(
            db,
            organization_id=org.id,
            workflow_run_id=run.id,
            node_run_id=node_run.id,
        )
        found = await workflow_run_repo.list_stale_approval_waits(db)
        assert node_run.id not in {row.id for row in found}


class TestOrphanedInFlightAttempts:
    async def test_finds_an_in_flight_attempt_whose_claimed_lease_expired(self, db: AsyncSession):
        org = await _org(db)
        workflow = await _workflow(db, org)
        run = await _run(db, org, workflow)
        node_run = await _node_run(db, run)
        await workflow_run_repo.create_outbox(
            db,
            organization_id=org.id,
            workflow_run_id=run.id,
            node_run_id=node_run.id,
        )
        await db.commit()
        await workflow_run_repo.claim_outbox(
            db,
            node_run_id=node_run.id,
            token=uuid.uuid4(),
            lease_seconds=-1,
        )
        await db.commit()
        attempt = await workflow_run_repo.create_attempt(
            db,
            organization_id=org.id,
            node_run_id=node_run.id,
            attempt_no=1,
            idempotency_key="k",
            retry_guarantee=RetryGuarantee.IDEMPOTENT.value,
            started_at=datetime.now(UTC),
        )
        found = await workflow_run_repo.list_orphaned_in_flight(
            db, before=datetime.now(UTC), closed_before=datetime.now(UTC) - timedelta(minutes=2)
        )
        assert attempt.id in {row.id for row in found}

    async def test_orphans_come_back_in_the_order_their_runs_are_locked(self, db: AsyncSession):
        """The sweep locks each orphan's run in scan order and holds every lock
        to its commit; two sweeps agree on the order only if the scan does."""
        org = await _org(db)
        workflow = await _workflow(db, org)
        node_runs = []
        for _ in range(3):
            run = await _run(db, org, workflow)
            node_run = await _node_run(db, run)
            await workflow_run_repo.create_outbox(
                db,
                organization_id=org.id,
                workflow_run_id=run.id,
                node_run_id=node_run.id,
            )
            node_runs.append(node_run)
        await db.commit()
        for node_run in node_runs:
            await workflow_run_repo.claim_outbox(
                db,
                node_run_id=node_run.id,
                token=uuid.uuid4(),
                lease_seconds=-1,
            )
            await workflow_run_repo.create_attempt(
                db,
                organization_id=org.id,
                node_run_id=node_run.id,
                attempt_no=1,
                idempotency_key="k",
                retry_guarantee=RetryGuarantee.IDEMPOTENT.value,
                started_at=datetime.now(UTC),
            )

        found = await workflow_run_repo.list_orphaned_in_flight(
            db, before=datetime.now(UTC), closed_before=datetime.now(UTC) - timedelta(minutes=2)
        )

        run_of = {node_run.id: node_run.workflow_run_id for node_run in node_runs}
        order = [run_of[attempt.node_run_id] for attempt in found]
        assert order == sorted(run_of.values())

    async def test_a_completed_attempt_is_never_orphaned(self, db: AsyncSession):
        org = await _org(db)
        workflow = await _workflow(db, org)
        run = await _run(db, org, workflow)
        node_run = await _node_run(db, run)
        await workflow_run_repo.create_outbox(
            db,
            organization_id=org.id,
            workflow_run_id=run.id,
            node_run_id=node_run.id,
        )
        await db.commit()
        await workflow_run_repo.claim_outbox(
            db,
            node_run_id=node_run.id,
            token=uuid.uuid4(),
            lease_seconds=-1,
        )
        await db.commit()
        attempt = await workflow_run_repo.create_attempt(
            db,
            organization_id=org.id,
            node_run_id=node_run.id,
            attempt_no=1,
            idempotency_key="k",
            retry_guarantee=RetryGuarantee.IDEMPOTENT.value,
            started_at=datetime.now(UTC),
        )
        await workflow_run_repo.settle_attempt(
            db,
            attempt=attempt,
            status=NodeAttemptStatus.COMPLETED.value,
            result={"status": "completed"},
            cost=Decimal("0"),
            cost_is_partial=False,
            ended_at=datetime.now(UTC),
        )
        found = await workflow_run_repo.list_orphaned_in_flight(
            db, before=datetime.now(UTC), closed_before=datetime.now(UTC) - timedelta(minutes=2)
        )
        assert attempt.id not in {row.id for row in found}


class TestStaleClaims:
    async def test_a_claim_stranded_before_any_attempt_is_found(self, db: AsyncSession):
        org = await _org(db)
        workflow = await _workflow(db, org)
        run = await _run(db, org, workflow)
        node_run = await _node_run(db, run)
        outbox = await workflow_run_repo.create_outbox(
            db,
            organization_id=org.id,
            workflow_run_id=run.id,
            node_run_id=node_run.id,
        )
        await db.commit()
        await workflow_run_repo.claim_outbox(
            db,
            node_run_id=node_run.id,
            token=uuid.uuid4(),
            lease_seconds=-1,
        )
        await db.commit()
        found = await workflow_run_repo.take_stale_claims_for_resubmission(
            db, before=datetime.now(UTC), resubmit_before=datetime.now(UTC) + timedelta(seconds=1)
        )
        assert outbox.id in {row.id for row in found}
        await db.commit()
        again = await workflow_run_repo.take_stale_claims_for_resubmission(
            db, before=datetime.now(UTC), resubmit_before=datetime.now(UTC) - timedelta(minutes=2)
        )
        # Stamped when it was taken, so the next sweep leaves it to that submission.
        assert again == []

    async def test_a_claim_with_an_in_flight_attempt_is_not_a_stale_claim(self, db: AsyncSession):
        # It is an orphaned *attempt* instead - `list_orphaned_in_flight`'s job.
        org = await _org(db)
        workflow = await _workflow(db, org)
        run = await _run(db, org, workflow)
        node_run = await _node_run(db, run)
        outbox = await workflow_run_repo.create_outbox(
            db,
            organization_id=org.id,
            workflow_run_id=run.id,
            node_run_id=node_run.id,
        )
        await db.commit()
        await workflow_run_repo.claim_outbox(
            db,
            node_run_id=node_run.id,
            token=uuid.uuid4(),
            lease_seconds=-1,
        )
        await db.commit()
        await workflow_run_repo.create_attempt(
            db,
            organization_id=org.id,
            node_run_id=node_run.id,
            attempt_no=1,
            idempotency_key="k",
            retry_guarantee=RetryGuarantee.IDEMPOTENT.value,
            started_at=datetime.now(UTC),
        )
        found = await workflow_run_repo.take_stale_claims_for_resubmission(
            db, before=datetime.now(UTC), resubmit_before=datetime.now(UTC)
        )
        assert outbox.id not in {row.id for row in found}


class TestExpiredKeysBehindRuns:
    @pytest.mark.security
    async def test_a_lapsed_run_credential_is_kept_while_a_run_acts_with_it(self, db: AsyncSession):
        from app.db.models.api_key import ApiKey
        from app.repositories import api_key as api_key_repo

        org = await _org(db)
        workflow = await _workflow(db, org)
        key = ApiKey(
            organization_id=org.id,
            user_id=org.created_by_user_id,
            name="Run credential",
            prefix=f"aos_{uuid.uuid4().hex[:8]}",
            key_hash=uuid.uuid4().hex,
            scopes=[],
            internal=True,
            expires_at=datetime.now(UTC) - timedelta(hours=1),
        )
        db.add(key)
        await db.flush()
        run = await _run(db, org, workflow, status=WorkflowRunStatus.RUNNING.value)
        await workflow_run_repo.update_run(
            db, run=run, update_data={"execution_api_key_id": key.id}
        )

        await api_key_repo.delete_expired_internal(
            db, user_id=org.created_by_user_id, before=datetime.now(UTC)
        )
        assert await db.get(ApiKey, key.id, populate_existing=True) is not None

        await workflow_run_repo.update_run(
            db, run=run, update_data={"status": WorkflowRunStatus.SUCCEEDED.value}
        )
        await api_key_repo.delete_expired_internal(
            db, user_id=org.created_by_user_id, before=datetime.now(UTC)
        )
        db.expunge(key)
        assert await db.get(ApiKey, key.id) is None


class _Skewed:
    """Stands in for a module's `datetime` on an application host whose clock is `offset` off."""

    def __init__(self, offset: timedelta) -> None:
        self.offset = offset

    def now(self, tz: object = None) -> datetime:
        return datetime.now(UTC) + self.offset


class TestLeasesRunOnTheDatabaseClock:
    @pytest.mark.parametrize("skew", [timedelta(hours=1), timedelta(hours=-1)])
    async def test_a_claim_is_leased_from_the_databases_time(
        self, db: AsyncSession, skew: timedelta
    ):
        org = await _org(db)
        workflow = await _workflow(db, org)
        run = await _run(db, org, workflow)
        node_run = await _node_run(db, run)
        await workflow_run_repo.create_outbox(
            db, organization_id=org.id, workflow_run_id=run.id, node_run_id=node_run.id
        )
        await db.commit()
        with patch("app.services.workflow_execution.dispatcher.datetime", _Skewed(skew)):
            claimed = await dispatcher.claim(db, node_run_id=node_run.id, lease_seconds=60)

        assert claimed is not None and claimed.lease_expires_at is not None
        left = claimed.lease_expires_at - await workflow_run_repo.database_time(db)
        assert timedelta(seconds=50) < left <= timedelta(seconds=60)

    async def test_a_sweep_whose_clock_runs_ahead_leaves_a_live_claim_alone(self, db: AsyncSession):
        org = await _org(db)
        workflow = await _workflow(db, org)
        run = await _run(db, org, workflow)
        node_run = await _node_run(db, run)
        outbox = await workflow_run_repo.create_outbox(
            db, organization_id=org.id, workflow_run_id=run.id, node_run_id=node_run.id
        )
        await db.commit()
        await workflow_run_repo.claim_outbox(
            db, node_run_id=node_run.id, token=uuid.uuid4(), lease_seconds=60
        )
        await db.commit()
        claimed = await db.get(DispatchOutbox, outbox.id, populate_existing=True)
        assert claimed is not None
        submitted = claimed.submitted_at

        with patch(
            "app.services.workflow_execution.reconciler.datetime",
            _Skewed(timedelta(hours=1)),
        ):
            await WorkflowReconcilerService(db).stale_claims()
        await db.commit()

        row = await db.get(DispatchOutbox, outbox.id, populate_existing=True)
        assert row is not None
        assert row.status == DispatchOutboxStatus.CLAIMED.value
        assert row.submitted_at == submitted


class TestReprs:
    async def test_every_model_repr_names_its_identity(self, db: AsyncSession):
        org = await _org(db)
        workflow = await _workflow(db, org)
        run = await _run(db, org, workflow)
        node_run = await _node_run(db, run)
        attempt = await workflow_run_repo.create_attempt(
            db,
            organization_id=org.id,
            node_run_id=node_run.id,
            attempt_no=1,
            idempotency_key="k",
            retry_guarantee=RetryGuarantee.IDEMPOTENT.value,
            started_at=datetime.now(UTC),
        )
        outbox = await workflow_run_repo.create_outbox(
            db,
            organization_id=org.id,
            workflow_run_id=run.id,
            node_run_id=node_run.id,
        )
        event = await workflow_run_repo.append_event(
            db, run=run, kind="run_started", node_run_id=None, payload={}
        )
        resource_ref = await workflow_run_repo.create_resource_ref(
            db, organization_id=org.id, workflow_run_id=run.id, kind="file", ref={"kind": "file"}
        )
        assert str(run.id) in repr(run)
        assert str(node_run.id) in repr(node_run)
        assert str(attempt.id) in repr(attempt)
        assert str(outbox.id) in repr(outbox)
        # `WorkflowEvent.__repr__` names the run and `seq`, not its own id -
        # `seq` is the meaningful identity for an append-only event stream.
        assert str(event.seq) in repr(event)
        assert str(resource_ref.id) in repr(resource_ref)
        from app.db.models.workflow_run import WorkflowRetainedSpend

        retained = WorkflowRetainedSpend(
            run_id=run.id,
            organization_id=run.organization_id,
            workflow_id=run.workflow_id,
            admitted_at=run.created_at,
            cost_usd=Decimal("0.25"),
        )
        assert str(run.id) in repr(retained)


class TestGetRunForUpdate:
    async def test_locks_and_returns_the_row(self, db: AsyncSession):
        org = await _org(db)
        workflow = await _workflow(db, org)
        run = await _run(db, org, workflow)
        found = await workflow_run_repo.get_run_for_update(db, run.id, organization_id=org.id)
        assert found is not None
        assert found.id == run.id

    async def test_is_scoped_to_the_organization(self, db: AsyncSession):
        org_a = await _org(db)
        org_b = await _org(db)
        workflow = await _workflow(db, org_a)
        run = await _run(db, org_a, workflow)
        assert (
            await workflow_run_repo.get_run_for_update(db, run.id, organization_id=org_b.id) is None
        )


class TestListRuns:
    async def test_narrowed_to_one_workflow(self, db: AsyncSession):
        org = await _org(db)
        workflow_a = await _workflow(db, org)
        workflow_b = await _workflow(db, org)
        run_a = await _run(db, org, workflow_a)
        await _run(db, org, workflow_b)
        items, total = await workflow_run_repo.list_runs(
            db,
            organization_id=org.id,
            workflow_id=workflow_a.id,
            task_reader=TaskWorkReader(every=True),
        )
        assert total == 1
        assert [item.id for item in items] == [run_a.id]

    async def test_a_user_sees_runs_of_their_own_org_visible_and_shared_workflows(
        self, db: AsyncSession
    ):
        """The same three ways in as the workflow listing - owned, visible to
        the organization, shared - and another member's private workflow is
        not one of them."""
        org = await _org(db)
        me, colleague = uuid.uuid4(), uuid.uuid4()
        for user_id in (me, colleague):
            db.add(User(id=user_id, email=f"{user_id.hex}@example.com", hashed_password="x"))
        await db.flush()
        db.add(OrganizationMember(organization_id=org.id, user_id=me, role="member"))
        await db.flush()
        mine = await _workflow(db, org, owner_user_id=me)
        org_wide = await _workflow(db, org, owner_user_id=colleague, visibility=Visibility.ORG)
        shared = await _workflow(db, org, owner_user_id=colleague)
        private = await _workflow(db, org, owner_user_id=colleague)
        db.add(
            ResourceGrant(
                organization_id=org.id,
                resource_type="workflow",
                resource_id=shared.id,
                subject_user_id=me,
                level=GrantLevel.READ,
            )
        )
        await db.flush()
        runs = {wf.id: await _run(db, org, wf) for wf in (mine, org_wide, shared, private)}
        reader = Principal(
            user_id=me,
            organization_id=org.id,
            active_member_role="member",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        query = workflow_run_repo.list_runs_select(
            organization_id=org.id,
            task_reader=TaskWorkReader(every=True),
        )
        query = await AuthorizationService(db).filter_query(
            reader, Action.WORKFLOWS_VIEW, query
        )
        items, total = await workflow_run_repo.page_runs(db, query)

        assert total == 3
        assert {item.id for item in items} == {
            runs[mine.id].id,
            runs[org_wide.id].id,
            runs[shared.id].id,
        }

    async def test_no_user_to_narrow_by_sees_everything(self, db: AsyncSession):
        org = await _org(db)
        workflow = await _workflow(db, org)
        await _run(db, org, workflow)
        await _run(db, org, workflow)
        _items, total = await workflow_run_repo.list_runs(
            db, organization_id=org.id, task_reader=TaskWorkReader(every=True)
        )
        assert total == 2


class TestStandInAttempt:
    async def test_an_attempt_keeps_the_stand_in_it_was_created_with(self, db: AsyncSession):
        org = await _org(db)
        node_run = await _node_run(db, await _run(db, org, await _workflow(db, org)))
        kinds = []
        for number, stand_in in enumerate(("reused", "pinned", None), start=1):
            attempt = await workflow_run_repo.create_attempt(
                db,
                organization_id=org.id,
                node_run_id=node_run.id,
                attempt_no=number,
                idempotency_key=f"k{number}",
                retry_guarantee=RetryGuarantee.IDEMPOTENT.value,
                started_at=datetime.now(UTC),
                stand_in=stand_in,
            )
            kinds.append(attempt.stand_in)
        assert kinds == ["reused", "pinned", None]


class TestAgentVersionNumbers:
    async def _run_of(
        self, db: AsyncSession, org: Organization, agent: Agent, number: int | None
    ) -> AgentRun:
        version_id = None
        if number is not None:
            version = AgentVersion(
                id=uuid.uuid4(), organization_id=org.id, agent_id=agent.id, version=number, spec={}
            )
            db.add(version)
            await db.flush()
            version_id = version.id
        agent_run = AgentRun(
            id=uuid.uuid4(),
            organization_id=org.id,
            agent_id=agent.id,
            agent_version_id=version_id,
            surface="workflow",
            status=RunStatus.COMPLETED.value,
            started_at=datetime.now(UTC),
        )
        db.add(agent_run)
        await db.flush()
        return agent_run

    async def test_names_each_runs_version_in_one_query_and_skips_runs_without_one(
        self, db: AsyncSession
    ):
        org = await _org(db)
        agent = Agent(id=uuid.uuid4(), organization_id=org.id, slug="vn", name="A", draft_spec={})
        db.add(agent)
        await db.flush()
        three = await self._run_of(db, org, agent, 3)
        seven = await self._run_of(db, org, agent, 7)
        unversioned = await self._run_of(db, org, agent, None)

        found = await agent_run_repo.version_numbers_of(
            db,
            organization_id=org.id,
            run_ids=[three.id, seven.id, unversioned.id, uuid.uuid4()],
        )

        assert found == {three.id: 3, seven.id: 7}
        assert await agent_run_repo.version_numbers_of(db, organization_id=org.id, run_ids=[]) == {}

    async def test_never_names_a_run_of_another_organization(self, db: AsyncSession):
        org, other = await _org(db), await _org(db)
        agent = Agent(
            id=uuid.uuid4(), organization_id=other.id, slug="vn-x", name="A", draft_spec={}
        )
        db.add(agent)
        await db.flush()
        foreign = await self._run_of(db, other, agent, 2)

        assert (
            await agent_run_repo.version_numbers_of(
                db, organization_id=org.id, run_ids=[foreign.id]
            )
            == {}
        )


class TestFindNodeRunWaitingOnAgentRun:
    async def test_finds_the_node_run_parked_on_this_agent_run(self, db: AsyncSession):
        org = await _org(db)
        workflow = await _workflow(db, org)
        run = await _run(db, org, workflow)
        agent = Agent(
            id=uuid.uuid4(), organization_id=org.id, slug="find-clerk", name="Clerk", draft_spec={}
        )
        db.add(agent)
        await db.flush()
        agent_run = AgentRun(
            id=uuid.uuid4(),
            organization_id=org.id,
            agent_id=agent.id,
            surface="api",
            status=RunStatus.AWAITING_APPROVAL.value,
            started_at=datetime.now(UTC),
        )
        db.add(agent_run)
        await db.flush()
        node_run = await _node_run(
            db, run, status=NodeRunStatus.WAITING.value, waiting_agent_run_id=agent_run.id
        )
        found = await workflow_run_repo.find_node_run_waiting_on_agent_run(
            db, agent_run.id, organization_id=org.id
        )
        assert found is not None
        assert found.id == node_run.id

    async def test_is_scoped_to_the_organization(self, db: AsyncSession):
        org_a = await _org(db)
        org_b = await _org(db)
        workflow = await _workflow(db, org_a)
        run = await _run(db, org_a, workflow)
        agent = Agent(
            id=uuid.uuid4(),
            organization_id=org_a.id,
            slug="find-clerk-2",
            name="Clerk",
            draft_spec={},
        )
        db.add(agent)
        await db.flush()
        agent_run = AgentRun(
            id=uuid.uuid4(),
            organization_id=org_a.id,
            agent_id=agent.id,
            surface="api",
            status=RunStatus.AWAITING_APPROVAL.value,
            started_at=datetime.now(UTC),
        )
        db.add(agent_run)
        await db.flush()
        await _node_run(
            db, run, status=NodeRunStatus.WAITING.value, waiting_agent_run_id=agent_run.id
        )
        found = await workflow_run_repo.find_node_run_waiting_on_agent_run(
            db, agent_run.id, organization_id=org_b.id
        )
        assert found is None


class TestCancelLiveOutboxForRun:
    async def test_cancels_pending_and_claimed_rows_but_leaves_done_ones(self, db: AsyncSession):
        org = await _org(db)
        workflow = await _workflow(db, org)
        run = await _run(db, org, workflow)
        pending_node_run = await _node_run(db, run)
        done_node_run = await _node_run(db, run)
        pending = await workflow_run_repo.create_outbox(
            db,
            organization_id=org.id,
            workflow_run_id=run.id,
            node_run_id=pending_node_run.id,
        )
        done = await workflow_run_repo.create_outbox(
            db,
            organization_id=org.id,
            workflow_run_id=run.id,
            node_run_id=done_node_run.id,
        )
        await workflow_run_repo.mark_outbox_done(db, outbox=done)

        cancelled_ids = await workflow_run_repo.cancel_live_outbox_for_run(
            db, workflow_run_id=run.id
        )

        assert pending.id in cancelled_ids
        assert done.id not in cancelled_ids
        statuses = dict(
            (
                await db.execute(
                    select(DispatchOutbox.id, DispatchOutbox.status).where(
                        DispatchOutbox.workflow_run_id == run.id
                    )
                )
            ).all()
        )
        assert statuses == {
            pending.id: DispatchOutboxStatus.CANCELLED.value,
            done.id: DispatchOutboxStatus.DONE.value,
        }


class TestResourceRefs:
    async def test_each_resolved_reference_is_recorded_against_its_run(self, db: AsyncSession):
        org = await _org(db)
        workflow = await _workflow(db, org)
        run = await _run(db, org, workflow)
        first = await workflow_run_repo.create_resource_ref(
            db, organization_id=org.id, workflow_run_id=run.id, kind="file", ref={"kind": "file"}
        )
        second = await workflow_run_repo.create_resource_ref(
            db, organization_id=org.id, workflow_run_id=run.id, kind="table", ref={"kind": "table"}
        )
        rows = (
            (await db.execute(select(ResourceRef).where(ResourceRef.workflow_run_id == run.id)))
            .scalars()
            .all()
        )
        assert {(row.id, row.kind) for row in rows} == {(first.id, "file"), (second.id, "table")}


class TestRenewLease:
    @pytest.mark.parametrize("changed", ["unchanged", "reclaimed", "closed"])
    async def test_a_blocked_renewal_uses_the_current_claim_and_post_lock_time(
        self, db: AsyncSession, engine: AsyncEngine, changed: str
    ) -> None:
        org = await _org(db)
        workflow = await _workflow(db, org)
        run = await _run(db, org, workflow)
        node_run = await _node_run(db, run)
        await workflow_run_repo.create_outbox(
            db, organization_id=org.id, workflow_run_id=run.id, node_run_id=node_run.id
        )
        token = uuid.uuid4()
        claimed = await workflow_run_repo.claim_outbox(
            db, node_run_id=node_run.id, token=token, lease_seconds=120
        )
        assert claimed is not None and claimed.lease_expires_at is not None
        original_expiry = claimed.lease_expires_at
        await db.commit()

        await workflow_run_repo.get_outbox_for_node_run_for_update(db, node_run_id=node_run.id)
        holder_pid = await db.scalar(select(func.pg_backend_pid()))
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as renewing:
            renewing_pid = await renewing.scalar(select(func.pg_backend_pid()))

            async def renew() -> bool:
                held = await workflow_run_repo.renew_lease(
                    renewing, node_run_id=node_run.id, token=token, lease_seconds=120
                )
                await renewing.commit()
                return held

            async with asyncio.timeout(15), asyncio.TaskGroup() as tasks:
                renewal = tasks.create_task(renew())
                try:
                    # Observe the actual lock wait, not a delay that assumes the
                    # renewal has reached Postgres on a loaded CI runner.
                    while True:
                        if await db.scalar(
                            text("SELECT :holder = ANY(pg_blocking_pids(:renewer))"),
                            {"holder": holder_pid, "renewer": renewing_pid},
                        ):
                            break
                        await asyncio.sleep(0.01)
                    if changed == "reclaimed":
                        claimed.claimed_by = uuid.uuid4()
                        await db.flush()
                    elif changed == "closed":
                        await workflow_run_repo.mark_outbox_done(db, outbox=claimed)
                    release_barrier = await workflow_run_repo.database_time(db)
                finally:
                    await db.commit()

        assert renewal.result() is (changed == "unchanged")
        expiry = await db.scalar(
            select(DispatchOutbox.lease_expires_at).where(DispatchOutbox.id == claimed.id)
        )
        assert expiry is not None
        if changed == "unchanged":
            # A single UPDATE projects clock_timestamp() before waiting for the
            # lock, so its expiry precedes this barrier even with a long lease.
            assert expiry >= release_barrier + timedelta(seconds=120)
        else:
            assert expiry == original_expiry

    async def test_only_the_open_claim_made_with_the_token_is_extended(self, db: AsyncSession):
        org = await _org(db)
        workflow = await _workflow(db, org)
        run = await _run(db, org, workflow)
        node_run = await _node_run(db, run)
        await workflow_run_repo.create_outbox(
            db, organization_id=org.id, workflow_run_id=run.id, node_run_id=node_run.id
        )
        await db.commit()
        token = uuid.uuid4()
        claimed = await workflow_run_repo.claim_outbox(
            db,
            node_run_id=node_run.id,
            token=token,
            lease_seconds=1,
        )
        assert claimed is not None and claimed.lease_expires_at is not None
        first_expiry = claimed.lease_expires_at
        await db.commit()

        assert not await workflow_run_repo.renew_lease(
            db, node_run_id=node_run.id, token=uuid.uuid4(), lease_seconds=60
        )
        assert await workflow_run_repo.renew_lease(
            db, node_run_id=node_run.id, token=token, lease_seconds=60
        )
        await db.commit()
        renewed = await workflow_run_repo.get_outbox_for_node_run_for_update(
            db, node_run_id=node_run.id
        )
        assert renewed is not None and renewed.lease_expires_at is not None
        assert renewed.lease_expires_at > first_expiry + timedelta(seconds=30)

        await workflow_run_repo.mark_outbox_done(db, outbox=renewed)
        await db.commit()
        assert not await workflow_run_repo.renew_lease(
            db, node_run_id=node_run.id, token=token, lease_seconds=60
        )


class TestSumReservedNodeWork:
    """The reservation the admission quota reads: the sum of `node_count` over an
    organization's non-terminal runs, whole from the instant a run is admitted
    and released the instant it ends - not the count of materialized node rows,
    which lag a wide graph's fan-out."""

    async def test_lock_admission_holds_and_still_reads_the_reservation(self, db: AsyncSession):
        org = await _org(db)
        user = await _user(db)
        # Transaction-scoped advisory locks (org, then principal): taking them
        # (even twice - they are re-entrant within one session) does not block the
        # same transaction from going on to read its reservation.
        await workflow_run_repo.lock_admission(
            db, organization_id=org.id, principal_user_id=user.id
        )
        await workflow_run_repo.lock_admission(
            db, organization_id=org.id, principal_user_id=user.id
        )
        # A start with no interactive caller takes only the organization lock.
        await workflow_run_repo.lock_admission(db, organization_id=org.id, principal_user_id=None)
        assert await workflow_run_repo.sum_reserved_node_work(db, organization_id=org.id) == 0

    async def test_sums_node_count_over_live_runs_only(self, db: AsyncSession):
        org = await _org(db)
        workflow = await _workflow(db, org)
        # A just-admitted run holds its whole node_count with a single entry node.
        await _run(db, org, workflow, node_count=500, status=WorkflowRunStatus.RUNNING.value)
        await _run(db, org, workflow, node_count=30, status=WorkflowRunStatus.QUEUED.value)
        await _run(db, org, workflow, node_count=7, status=WorkflowRunStatus.WAITING_APPROVAL.value)
        # Terminal runs release their reservation.
        await _run(db, org, workflow, node_count=999, status=WorkflowRunStatus.SUCCEEDED.value)
        await _run(db, org, workflow, node_count=999, status=WorkflowRunStatus.CANCELLED.value)
        # `needs_attention` is a dead end a person resolves by cancelling, so it
        # releases its reservation too rather than pinning the quota forever.
        await _run(
            db, org, workflow, node_count=999, status=WorkflowRunStatus.NEEDS_ATTENTION.value
        )
        assert await workflow_run_repo.sum_reserved_node_work(db, organization_id=org.id) == 537

    async def test_another_organizations_reservation_is_not_counted(self, db: AsyncSession):
        org = await _org(db)
        other = await _org(db)
        await _run(db, org, await _workflow(db, org), node_count=10)
        await _run(db, other, await _workflow(db, other), node_count=40)
        assert await workflow_run_repo.sum_reserved_node_work(db, organization_id=org.id) == 10
        assert await workflow_run_repo.sum_reserved_node_work(db, organization_id=other.id) == 40

    async def test_an_organization_with_no_live_runs_reserves_zero(self, db: AsyncSession):
        org = await _org(db)
        await _run(
            db, org, await _workflow(db, org), node_count=5, status=WorkflowRunStatus.FAILED.value
        )
        assert await workflow_run_repo.sum_reserved_node_work(db, organization_id=org.id) == 0

    async def test_a_principals_reservation_is_summed_across_every_organization(
        self, db: AsyncSession
    ):
        # The principal ceiling is global: a caller who spreads runs across
        # organizations they own must not get a fresh allowance in each.
        org_a = await _org(db)
        org_b = await _org(db)
        user = await _user(db)
        other = await _user(db)
        await _run(
            db,
            org_a,
            await _workflow(db, org_a),
            node_count=100,
            execution_principal_user_id=user.id,
        )
        await _run(
            db,
            org_b,
            await _workflow(db, org_b),
            node_count=25,
            execution_principal_user_id=user.id,
        )
        await _run(
            db,
            org_a,
            await _workflow(db, org_a),
            node_count=8,
            execution_principal_user_id=other.id,
        )
        # Across all organizations, this principal holds 100 + 25.
        assert await workflow_run_repo.sum_reserved_node_work(db, principal_user_id=user.id) == 125
        assert await workflow_run_repo.sum_reserved_node_work(db, principal_user_id=other.id) == 8
        # The organization ceiling still reads one organization only.
        assert await workflow_run_repo.sum_reserved_node_work(db, organization_id=org_a.id) == 108


class TestWaitingOnPeople:
    async def test_a_run_waiting_for_approval_beside_a_running_branch_is_counted_once(
        self, db: AsyncSession
    ):
        user = await _user(db)
        org = await _org(db)
        workflow = await _workflow(db, org, owner_user_id=user.id)
        run = await _run(
            db,
            org,
            workflow,
            mode=WorkflowRunMode.REAL.value,
            status=WorkflowRunStatus.WAITING_APPROVAL.value,
        )
        await _node_run(db, run, status=NodeRunStatus.RUNNING.value)
        await _node_run(
            db,
            run,
            status=NodeRunStatus.WAITING.value,
            waiting_reason=WaitingReason.APPROVAL.value,
        )

        principal = Principal(
            user_id=user.id,
            organization_id=org.id,
            active_member_role="owner",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        q = workflow_run_repo.count_waiting_on_people_select(organization_id=org.id)
        q = await AuthorizationService(db).filter_query(principal, Action.WORKFLOWS_VIEW, q)
        assert await workflow_run_repo.fetch_count(db, q) == 1
        assert sorted(
            await workflow_run_repo.list_live_node_states(db, workflow_run_id=run.id), key=str
        ) == sorted(
            [(NodeRunStatus.RUNNING, None), (NodeRunStatus.WAITING, WaitingReason.APPROVAL)],
            key=str,
        )


class TestLoopScopes:
    """The reads a `control.foreach` is decided by (#1790)."""

    async def test_iterations_are_read_by_scope_and_the_top_level_alone_decides_the_run(
        self, db: AsyncSession
    ):
        org = await _org(db)
        run = await _run(db, org, await _workflow(db, org))
        loop, body = uuid.uuid4(), uuid.uuid4()
        first = [{"loop_node_id": str(loop), "index": 0}]
        second = [{"loop_node_id": str(loop), "index": 1}]
        await _node_run(db, run, node_instance_id=loop, status=NodeRunStatus.RUNNING.value)
        in_first = await _node_run(db, run, node_instance_id=body, scope_path=first)
        await _node_run(
            db,
            run,
            node_instance_id=body,
            scope_path=second,
            status=NodeRunStatus.SUCCEEDED.value,
        )

        at_first = await workflow_run_repo.list_node_runs_at(
            db, workflow_run_id=run.id, scope_path=first
        )
        of_body = await workflow_run_repo.list_node_runs_of(
            db, workflow_run_id=run.id, node_instance_ids=[body]
        )
        live = await workflow_run_repo.list_live_node_runs(db, workflow_run_id=run.id)

        assert [row.id for row in at_first] == [in_first.id]
        assert len(of_body) == 2
        assert {row.node_instance_id for row in live} == {loop, body}
        assert await workflow_run_repo.count_node_runs(db, workflow_run_id=run.id) == 3
        assert await workflow_run_repo.list_node_run_statuses(db, workflow_run_id=run.id) == [
            NodeRunStatus.RUNNING.value
        ]

    async def test_the_latest_attempt_of_each_node_run_is_read_in_one_query(self, db: AsyncSession):
        org = await _org(db)
        run = await _run(db, org, await _workflow(db, org))
        node_run = await _node_run(db, run)
        for attempt_no in (1, 2):
            attempt = await workflow_run_repo.create_attempt(
                db,
                organization_id=org.id,
                node_run_id=node_run.id,
                attempt_no=attempt_no,
                idempotency_key="k",
                retry_guarantee=RetryGuarantee.IDEMPOTENT.value,
                started_at=datetime.now(UTC),
            )

            attempt.result = {"value": "x" * 3000 if attempt_no == 1 else "small"}
        await db.flush()
        size = await workflow_run_repo.latest_attempt_result_bytes(db, node_run_ids=[node_run.id])
        assert 0 < size < 100
        assert await workflow_run_repo.latest_attempt_result_bytes(db, node_run_ids=[]) == 0

        latest = await workflow_run_repo.get_latest_attempts(db, node_run_ids=[node_run.id])

        assert latest[node_run.id].attempt_no == 2
        assert await workflow_run_repo.get_latest_attempts(db, node_run_ids=[]) == {}

    async def test_a_runs_steps_are_paged_with_their_attempts(self, db: AsyncSession):
        org = await _org(db)
        run = await _run(db, org, await _workflow(db, org, owner_user_id=org.created_by_user_id))
        first = await _node_run(db, run)
        await _node_run(db, run)
        await workflow_run_repo.create_attempt(
            db,
            organization_id=org.id,
            node_run_id=first.id,
            attempt_no=1,
            idempotency_key="k",
            retry_guarantee=RetryGuarantee.IDEMPOTENT.value,
            started_at=datetime.now(UTC),
        )

        page, total = await workflow_run_repo.list_node_runs_page(
            db, workflow_run_id=run.id, organization_id=org.id, skip=0, limit=1
        )
        attempts = await workflow_run_repo.list_attempts_of(db, node_run_ids=[first.id])

        selected, selected_total = await workflow_run_repo.list_node_runs_page(
            db,
            workflow_run_id=run.id,
            organization_id=org.id,
            skip=0,
            limit=1,
            node_run_id=first.id,
        )
        assert selected_total == 1 and [row.id for row in selected] == [first.id]
        from app.api.routes.v1.workflow_runs import list_workflow_run_nodes
        from app.services.workflow_execution.facade import WorkflowExecutionService

        ctx = Principal(
            active_member_role="owner",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.NONE
            if Execution.REQUEST
            in (Execution.JOB, Execution.TRIGGER_FIRE, Execution.WORKFLOW_DISPATCH)
            else Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            user_id=org.created_by_user_id,
            organization_id=org.id,
        )
        details = await list_workflow_run_nodes(
            run.id, WorkflowExecutionService(db), ctx, node_run_id=first.id, skip=0, limit=1
        )
        assert details.total == 1 and details.items[0].id == first.id
        wrong_run = await _run(db, org, await _workflow(db, org))
        hidden, hidden_total = await workflow_run_repo.list_node_runs_page(
            db,
            workflow_run_id=wrong_run.id,
            organization_id=org.id,
            skip=0,
            limit=1,
            node_run_id=first.id,
        )
        assert hidden == [] and hidden_total == 0
        assert total == 2 and len(page) == 1
        assert [attempt.attempt_no for attempt in attempts] == [1]
        assert await workflow_run_repo.list_attempts_of(db, node_run_ids=[]) == []
