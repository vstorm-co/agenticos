"""One workflow running another as a step: the call, the wait, the answer, the limits."""

import uuid
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.db.models.resource_grant import Visibility
from app.db.models.workflow import Workflow, WorkflowStatus, WorkflowVersion
from app.db.models.workflow_approval import WorkflowApproval
from app.db.models.workflow_run import DispatchOutbox, NodeRunStatus, WorkflowRun
from app.repositories import workflow_run as workflow_run_repo
from app.schemas.workflow import WorkflowPublish
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.workflow_execution import delivery
from app.services.workflow_execution.exceptions import WorkflowAdmissionQuotaError
from app.services.workflow_registry import WorkflowRegistryService
from app.workflows.contracts.io import Binding, LiteralValue, NodeOutputRef
from app.workflows.graph.errors import GraphValidationError
from app.workflows.graph.model import Edge, NodeInstance, NodePosition, WorkflowGraph
from app.workflows.graph.validate import validate_graph
from tests.integration.workflow_run_support import (
    SeededRun,
    drive,
    node_statuses,
    queued_dispatches,
    run_row,
    seed_member,
    seed_run,
)

pytestmark = pytest.mark.anyio

FIELDS = {"fields": [{"name": "name", "type": "text", "required": True}]}


def _node(definition_id: str, config: dict[str, Any] | None = None) -> NodeInstance:
    return NodeInstance(
        id=uuid.uuid4(),
        definition_id=definition_id,
        definition_version=1,
        config=config or {},
        layout=NodePosition(x=0, y=0),
    )


def _edge(source: NodeInstance, target: NodeInstance) -> Edge:
    return Edge(
        id=uuid.uuid4(),
        source_node_id=source.id,
        source_port="out",
        target_node_id=target.id,
        target_port="in",
    )


def _read(target: NodeInstance, field: str, source: NodeInstance, *path: str) -> Binding:
    return Binding(
        target_node_id=target.id,
        target_field=field,
        source=NodeOutputRef(node_id=source.id, port="out", field_path=path),
    )


def _callee(fail: bool = False) -> WorkflowGraph:
    """Called by a workflow, declaring `name` -> an answer naming it, or a refusal."""
    entry = _node("trigger.workflow_call", FIELDS)
    if fail:
        refuse = _node("error.raise", {"code": "NO_LEAD", "message": "No such lead"})
        return WorkflowGraph(
            entry_node_id=entry.id, nodes=(entry, refuse), edges=(_edge(entry, refuse),)
        )
    out = _node("core.output")
    return WorkflowGraph(
        entry_node_id=entry.id,
        nodes=(entry, out),
        edges=(_edge(entry, out),),
        bindings=(_read(out, "text", entry, "payload", "name"),),
    )


def _caller(
    callee_id: uuid.UUID, *, wait: bool = True, name: object = "Ada"
) -> tuple[WorkflowGraph, NodeInstance]:
    entry, call, out = (
        _node("core.input"),
        _node("workflow.run", {"workflow_id": str(callee_id), "wait": wait}),
        _node("core.output"),
    )
    graph = WorkflowGraph(
        entry_node_id=entry.id,
        nodes=(entry, call, out),
        edges=(_edge(entry, call), _edge(call, out)),
        bindings=(
            Binding(
                target_node_id=call.id,
                target_field="input",
                source=LiteralValue(value={"name": name}),
            ),
            _read(out, "structured", call, "output"),
        ),
    )
    return graph, call


async def _published_callee(
    engine: AsyncEngine, graph: WorkflowGraph
) -> tuple[Principal, Workflow, tuple]:
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as db:
        member = await seed_member(db)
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
            user_id=member[0].id,
            organization_id=member[1].id,
        )
        workflow = Workflow(
            id=uuid.uuid4(),
            organization_id=ctx.organization_id,
            owner_user_id=ctx.subject_id,
            slug=f"wf-{uuid.uuid4().hex[:8]}",
            name="Enrich a lead",
            status=WorkflowStatus.DRAFT.value,
            visibility=Visibility.ORG.value,
            draft_graph=graph.model_dump(mode="json"),
        )
        db.add(workflow)
        await db.flush()
        await WorkflowRegistryService(db).publish(
            ctx, workflow.id, WorkflowPublish(expected_revision=workflow.draft_revision)
        )
        await db.commit()
    return ctx, workflow, member


async def _called_run(seeded: SeededRun, step: NodeInstance) -> SeededRun:
    async with seeded.factory() as db:
        step_run = await workflow_run_repo.get_node_run_by_identity(
            db, workflow_run_id=seeded.run.id, node_instance_id=step.id, scope_path=[]
        )
        assert step_run is not None
        called = await workflow_run_repo.get_run_called_by(db, node_run_id=step_run.id)
        assert called is not None
        version = await db.get(WorkflowVersion, called.workflow_version_id)
        assert version is not None
    return SeededRun(
        run=called,
        graph=WorkflowGraph.model_validate(version.graph),
        principal=seeded.principal,
        org=seeded.org,
        factory=seeded.factory,
    )


class TestCallingAWorkflow:
    async def test_the_step_waits_for_the_called_run_and_hands_on_its_answer(
        self, engine: AsyncEngine
    ):
        _ctx, callee, member = await _published_callee(engine, _callee())
        graph, step = _caller(callee.id)
        seeded = await seed_run(engine, graph, member=member)

        parked = await drive(seeded)
        assert parked.status == "running"
        assert (await node_statuses(seeded))[step.id] == NodeRunStatus.WAITING.value

        called = await _called_run(seeded, step)
        assert called.run.triggered_by == "workflow_call"
        assert called.run.causation_run_id == seeded.run.id
        assert f"workflow:{callee.id}" in called.run.visited_trigger_ids
        assert (await drive(called)).status == "succeeded"

        finished = await drive(seeded)
        assert finished.status == "succeeded"
        assert finished.output["structured"] == {
            "text": "Ada",
            "sources": [],
            "artifacts": [],
            "structured": None,
        }

    @pytest.mark.security
    async def test_a_called_child_of_a_webhook_run_is_public(self, engine: AsyncEngine):
        """An outsider started the caller, so the run it calls has no person
        either, though `workflow_call` is no door of its own (D18a(5))."""
        _ctx, callee, member = await _published_callee(engine, _callee())
        graph, step = _caller(callee.id)
        seeded = await seed_run(engine, graph, member=member, triggered_by="webhook")

        await drive(seeded)

        called = await _called_run(seeded, step)
        assert (called.run.triggered_by, called.run.root_run_id) == (
            "workflow_call",
            seeded.run.id,
        )
        assert called.run.public_origin is True

    @pytest.mark.security
    async def test_a_called_child_of_a_webhook_run_stored_before_the_flag_is_public(
        self, engine: AsyncEngine
    ):
        """A webhook run admitted by code older than the column reads false, and
        the run it calls still fails closed on its trigger."""
        _ctx, callee, member = await _published_callee(engine, _callee())
        graph, step = _caller(callee.id)
        seeded = await seed_run(engine, graph, member=member, triggered_by="webhook")
        async with seeded.factory() as db:
            await workflow_run_repo.update_run(
                db, run=seeded.run, update_data={"public_origin": False}
            )
            await db.commit()

        await drive(seeded)

        assert (await _called_run(seeded, step)).run.public_origin is True

    @pytest.mark.security
    async def test_a_called_child_of_an_impersonated_run_is_impersonated_too(
        self, engine: AsyncEngine
    ):
        """The chain a run starts keeps what the request that started it knew."""
        _ctx, callee, member = await _published_callee(engine, _callee())
        graph, step = _caller(callee.id)
        seeded = await seed_run(engine, graph, member=member)
        async with seeded.factory() as db:
            await workflow_run_repo.update_run(
                db, run=seeded.run, update_data={"impersonated": True}
            )
            await db.commit()

        await drive(seeded)

        assert (await _called_run(seeded, step)).run.impersonated is True

    @pytest.mark.security
    async def test_a_called_child_of_an_app_tasks_run_is_read_as_the_task(
        self, engine: AsyncEngine
    ):
        """The run it calls is handed the task's input files, so it is no more the
        called workflow's audience's to read than the task's own run (#3712)."""
        _ctx, callee, member = await _published_callee(engine, _callee())
        graph, step = _caller(callee.id)
        seeded = await seed_run(engine, graph, member=member)
        async with seeded.factory() as db:
            await workflow_run_repo.update_run(
                db, run=seeded.run, update_data={"for_app_task": True}
            )
            await db.commit()

        await drive(seeded)

        called = (await _called_run(seeded, step)).run
        assert called.for_app_task is True and called.app_task_id is None

    async def test_a_called_child_of_a_member_run_is_not_public(self, engine: AsyncEngine):
        _ctx, callee, member = await _published_callee(engine, _callee())
        graph, step = _caller(callee.id)
        seeded = await seed_run(engine, graph, member=member)

        await drive(seeded)

        assert (await _called_run(seeded, step)).run.public_origin is False
        assert (await _called_run(seeded, step)).run.impersonated is False
        assert (await _called_run(seeded, step)).run.for_app_task is False

    async def test_a_call_that_does_not_wait_goes_on_at_once(self, engine: AsyncEngine):
        _ctx, callee, member = await _published_callee(engine, _callee())
        graph, _step = _caller(callee.id, wait=False)
        seeded = await seed_run(engine, graph, member=member)

        finished = await drive(seeded)

        assert finished.status == "succeeded"

    async def test_a_called_run_that_fails_fails_the_step_with_its_error(self, engine: AsyncEngine):
        _ctx, callee, member = await _published_callee(engine, _callee(fail=True))
        graph, step = _caller(callee.id)
        seeded = await seed_run(engine, graph, member=member)
        await drive(seeded)
        await drive(await _called_run(seeded, step))

        finished = await drive(seeded)

        assert finished.status == "failed"
        assert finished.error["code"] == "CALLED_WORKFLOW_FAILED"
        assert "No such lead" in finished.error["message"]

    async def test_an_input_the_called_workflow_refuses_fails_the_step_before_it_runs(
        self, engine: AsyncEngine
    ):
        _ctx, callee, member = await _published_callee(engine, _callee())
        graph, _step = _caller(callee.id, name=7)
        seeded = await seed_run(engine, graph, member=member)

        finished = await drive(seeded)

        assert finished.error["code"] == "WORKFLOW_RUN_INPUT_INVALID"

    async def test_a_called_run_that_ended_before_the_step_parked_still_wakes_it(
        self, engine: AsyncEngine
    ):
        from app.workflows.contracts.results import Waiting
        from app.workflows.nodes.workflow_run import _handler

        _ctx, callee, member = await _published_callee(engine, _callee())
        graph, step = _caller(callee.id)
        seeded = await seed_run(engine, graph, member=member)
        await drive(seeded)
        called = await _called_run(seeded, step)
        async with seeded.factory() as db:
            # The called run ends with no wake reaching the step, and the step is
            # dispatched once more, still reading the run as it stood before.
            await workflow_run_repo.update_run(
                db,
                run=called.run,
                update_data={"status": "succeeded", "output": {"text": "early"}},
            )
            step_run = await workflow_run_repo.get_node_run_by_identity(
                db, workflow_run_id=seeded.run.id, node_instance_id=step.id, scope_path=[]
            )
            assert step_run is not None
            await workflow_run_repo.create_outbox(
                db,
                organization_id=seeded.org.id,
                workflow_run_id=seeded.run.id,
                node_run_id=step_run.id,
            )
            await db.commit()
        answer = _handler._answer
        stale = {"once": True}

        def still_running(run: WorkflowRun, *, wait: bool):
            if stale.pop("once", False):
                return Waiting(reason="external_event", resume_token="x")
            return answer(run, wait=wait)

        with patch.object(_handler, "_answer", new=still_running):
            finished = await drive(seeded)

        assert finished.status == "succeeded"
        assert finished.output["structured"]["text"] == "early"


class TestTheLimits:
    async def _refusal(self, engine: AsyncEngine, **run_fields: Any) -> dict[str, Any]:
        _ctx, callee, member = await _published_callee(engine, _callee())
        graph, _step = _caller(callee.id)
        seeded = await seed_run(engine, graph, member=member)
        async with seeded.factory() as db:
            visited = run_fields.pop("visited", None)
            if visited is not None:
                run_fields["visited_trigger_ids"] = [f"workflow:{callee.id}"]
            await workflow_run_repo.update_run(db, run=seeded.run, update_data=run_fields)
            await db.commit()
        return (await drive(seeded)).error

    async def test_a_call_back_into_the_chain_is_refused(self, engine: AsyncEngine):
        assert (await self._refusal(engine, visited=True))["code"] == "WORKFLOW_CALL_LOOP"

    async def test_a_chain_too_deep_is_refused(self, engine: AsyncEngine):
        assert (await self._refusal(engine, depth=5))["code"] == "WORKFLOW_CALL_TOO_DEEP"

    async def test_a_workflow_calling_itself_is_refused(self, engine: AsyncEngine):
        _ctx, callee, member = await _published_callee(engine, _callee())
        graph, _step = _caller(callee.id)
        seeded = await seed_run(engine, graph, member=member)
        async with seeded.factory() as db:
            run = await db.get(WorkflowRun, seeded.run.id)
            assert run is not None
            run.workflow_id = callee.id
            await db.commit()

        assert (await drive(seeded)).error["code"] == "WORKFLOW_CALL_LOOP"

    async def test_a_workflow_no_longer_callable_or_out_of_reach_is_refused(
        self, engine: AsyncEngine
    ):
        _ctx, callee, member = await _published_callee(engine, _callee())
        for how in ("archived", "no_version", "no_access"):
            graph, _step = _caller(callee.id)
            seeded = await seed_run(engine, graph, member=member)
            patches = {
                "no_version": patch(
                    "app.workflows.nodes.workflow_run._handler.workflow_repo.get_version",
                    new=AsyncMock(return_value=None),
                ),
                "no_access": patch(
                    "app.workflows.nodes.workflow_run._handler.AuthorizationService.authorize",
                    new=AsyncMock(
                        side_effect=lambda principal, action, target: SimpleNamespace(
                            allowed=getattr(target, "workflow_id", None) != callee.id
                        )
                    ),
                ),
            }
            if how == "archived":
                async with seeded.factory() as db:
                    row = await db.get(Workflow, callee.id)
                    assert row is not None
                    row.status = WorkflowStatus.ARCHIVED.value
                    await db.commit()
                error = (await drive(seeded)).error
                async with seeded.factory() as db:
                    row = await db.get(Workflow, callee.id)
                    assert row is not None
                    row.status = WorkflowStatus.PUBLISHED.value
                    await db.commit()
            else:
                with patches[how]:
                    error = (await drive(seeded)).error
            assert error["code"] == "CALLED_WORKFLOW_UNAVAILABLE", how

    async def test_too_much_work_in_flight_is_retried_rather_than_failed(self, engine: AsyncEngine):
        _ctx, callee, member = await _published_callee(engine, _callee())
        graph, step = _caller(callee.id)
        seeded = await seed_run(engine, graph, member=member)
        with patch(
            "app.services.workflow_execution.facade.admission.enforce_admission_quota",
            new=AsyncMock(
                side_effect=WorkflowAdmissionQuotaError(
                    scope="organization", limit=1, outstanding=1, requested=1
                )
            ),
        ):
            run = await drive(seeded)

        assert run.status == "waiting_retry"


class TestPublishing:
    async def test_the_step_names_a_workflow_published_to_be_called_that_the_author_can_run(
        self, engine: AsyncEngine
    ):
        ctx, callee, member = await _published_callee(engine, _graph_manual())
        graph, _step = _caller(callee.id)
        async with async_sessionmaker(engine)() as db:
            with pytest.raises(GraphValidationError) as refused:
                await validate_graph(db, ctx, graph)
            messages = [problem["message"] for problem in refused.value.details["fields"]]
            assert "Publish that workflow starting from Called by a workflow first" in messages

            missing, _call = _caller(uuid.uuid4())
            with pytest.raises(GraphValidationError) as unknown:
                await validate_graph(db, ctx, missing)
            assert "No workflow you can run has that id" in str(unknown.value.details)

        _ctx2, good, _member = await _published_callee(engine, _callee())
        ok, _step2 = _caller(good.id)
        other = Principal(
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
            user_id=_ctx2.subject_id,
            organization_id=_ctx2.organization_id,
        )
        async with async_sessionmaker(engine)() as db:
            await validate_graph(db, other, ok)


def _graph_manual() -> WorkflowGraph:
    entry = _node("trigger.manual")
    return WorkflowGraph(entry_node_id=entry.id, nodes=(entry,))


class TestWakingTheCaller:
    async def test_a_caller_that_ended_or_moved_on_is_left_alone(self, engine: AsyncEngine):
        _ctx, callee, member = await _published_callee(engine, _callee())
        graph, step = _caller(callee.id)
        seeded = await seed_run(engine, graph, member=member)
        await drive(seeded)
        called = await _called_run(seeded, step)

        async with seeded.factory() as db:
            run = await db.get(WorkflowRun, called.run.id)
            assert run is not None
            # Woken once; a second wake finds the row already live.
            await delivery.wake_caller(db, run=run)
            await delivery.wake_caller(db, run=run)
            rows = await db.execute(
                select(DispatchOutbox).where(DispatchOutbox.workflow_run_id == seeded.run.id)
            )
            assert len([row for row in rows.scalars() if row.status == "pending"]) == 1
            caller = await db.get(WorkflowRun, seeded.run.id)
            assert caller is not None
            caller.status = "cancelled"
            await db.flush()
            await delivery.wake_caller(db, run=run)
            # A run whose caller is gone, and one nothing called, wake nothing.
            db.expunge(run)
            run.parent_node_run_id = uuid.uuid4()
            await delivery.wake_caller(db, run=run)
            run.parent_node_run_id = None
            await delivery.wake_caller(db, run=run)


class TestAdmittingACall:
    """`admit_call` called directly: the step's own call reaches it past an await the
    coverage tracer loses."""

    async def test_the_called_run_is_linked_to_the_step_and_its_dispatch_queued(
        self, engine: AsyncEngine
    ):
        from app.services.workflow_execution import WorkflowExecutionService
        from app.services.workflow_execution.facade import Causation

        ctx, callee, member = await _published_callee(engine, _callee())
        graph, step = _caller(callee.id)
        seeded = await seed_run(engine, graph, member=member)
        async with seeded.factory() as db:
            workflow = await db.get(Workflow, callee.id)
            assert workflow is not None
            version = await db.get(WorkflowVersion, workflow.current_version_id)
            assert version is not None
            entry = await workflow_run_repo.get_node_run_by_identity(
                db,
                workflow_run_id=seeded.run.id,
                node_instance_id=graph.entry_node_id,
                scope_path=[],
            )
            assert entry is not None
            called = await WorkflowExecutionService(db).admit_call(
                ctx,
                workflow,
                version,
                run_input={"name": "Ada"},
                causation=Causation(
                    root_run_id=seeded.run.id,
                    causation_run_id=seeded.run.id,
                    visited_trigger_ids=[],
                    depth=1,
                ),
                parent_node_run_id=entry.id,
            )
            await db.commit()

        assert called.parent_node_run_id == entry.id
        assert called.triggered_by == "workflow_call"
        queued = await queued_dispatches(seeded.factory, workflow_run_id=called.id)
        assert len(queued) == 1
        assert queued[0].organization_id == called.organization_id


class TestOneCallPerStep:
    @pytest.mark.security
    async def test_a_step_that_loses_the_race_to_admit_its_call_adopts_the_winners(
        self, engine: AsyncEngine
    ):
        from app.services.workflow_execution import WorkflowExecutionService
        from app.services.workflow_execution.facade import Causation
        from app.workflows.nodes.workflow_run import _handler

        ctx, callee, member = await _published_callee(engine, _callee())
        graph, step = _caller(callee.id)
        seeded = await seed_run(engine, graph, member=member)
        real = _handler.workflow_run_repo.get_run_called_by
        calls: list[uuid.UUID] = []

        async def rival_first(db, *, node_run_id):
            """The first look finds no child; a rival attempt then admits one."""
            calls.append(node_run_id)
            if len(calls) > 1:
                return await real(db, node_run_id=node_run_id)
            async with seeded.factory() as other:
                workflow = await other.get(Workflow, callee.id)
                assert workflow is not None
                version = await other.get(WorkflowVersion, workflow.current_version_id)
                assert version is not None
                await WorkflowExecutionService(other).admit_call(
                    ctx,
                    workflow,
                    version,
                    run_input={"name": "Ada"},
                    causation=Causation(
                        root_run_id=seeded.run.id,
                        causation_run_id=seeded.run.id,
                        visited_trigger_ids=[],
                        depth=1,
                    ),
                    parent_node_run_id=node_run_id,
                )
                await other.commit()
            return None

        with patch.object(_handler.workflow_run_repo, "get_run_called_by", rival_first):
            parked = await drive(seeded)

        assert parked.status == "running"
        async with seeded.factory() as db:
            children = (
                (await db.execute(select(WorkflowRun).where(WorkflowRun.depth == 1)))
                .scalars()
                .all()
            )
        assert len(children) == 1

    async def test_an_integrity_error_that_is_not_the_link_is_not_swallowed(
        self, engine: AsyncEngine
    ):
        from sqlalchemy.exc import IntegrityError

        _ctx, callee, member = await _published_callee(engine, _callee())
        graph, _step = _caller(callee.id)
        seeded = await seed_run(engine, graph, member=member)
        broken = IntegrityError("insert", {}, Exception("boom"))
        with patch(
            "app.services.workflow_execution.facade.WorkflowExecutionService.admit_call",
            new=AsyncMock(side_effect=broken),
        ):
            run = await drive(seeded)

        assert run.status == "waiting_retry"


@pytest.mark.security
async def test_a_called_workflow_inherits_remaining_budget_and_deadline_and_rolls_up_spend(
    engine: AsyncEngine,
) -> None:
    from datetime import UTC, datetime, timedelta
    from decimal import Decimal

    from pydantic import BaseModel

    from app.services.workflow_execution import WorkflowExecutionService, context
    from app.workflows._registry import REGISTRY, register
    from app.workflows.contracts.definition import NodeDefinition, Port
    from app.workflows.contracts.results import Completed, NodeResult

    class PaidOutput(BaseModel):
        value: str

    seen: list[Decimal | None] = []

    async def paid(config: BaseModel | None, node_input: BaseModel | None) -> NodeResult:
        seen.append(context.current().budget_remaining)
        context.report_cost(Decimal("0.3"))
        return Completed[PaidOutput](output=PaidOutput(value="paid"))

    kind = f"test.paid-{uuid.uuid4().hex[:8]}"
    register(
        NodeDefinition(
            id=kind,
            version=1,
            name="Paid",
            category="test",
            description="A deterministic metered step.",
            kind="action",
            config_schema=None,
            input_schema=None,
            output_schema=PaidOutput,
            ports=(
                Port(id="in", label="In", kind="input", schema=None),
                Port(id="out", label="Out", kind="output", schema=PaidOutput),
            ),
            effect_kind="pure",
            retry_guarantee="idempotent",
            handler=paid,
        )
    )
    try:
        base = _callee()
        entry, out = base.nodes
        billed = _node(kind)
        child_graph = base.model_copy(
            update={
                "nodes": (entry, billed, out),
                "edges": (_edge(entry, billed), _edge(billed, out)),
            }
        )
        _ctx, callee, member = await _published_callee(engine, child_graph)
        graph, step = _caller(callee.id)
        caller = await seed_run(engine, graph, member=member)
        deadline = datetime.now(UTC) + timedelta(hours=1)
        async with caller.factory() as db:
            from app.repositories import workflow as workflow_repo

            version = await workflow_repo.create_version(
                db,
                workflow_id=caller.run.workflow_id,
                organization_id=caller.org.id,
                version=1,
                graph=graph.model_dump(mode="json"),
                note=None,
                published_by_user_id=caller.principal.id,
                budget_limit=None,
            )
            await workflow_run_repo.update_run(
                db,
                run=caller.run,
                update_data={
                    "mode": "real",
                    "workflow_version_id": version.id,
                    "draft_graph_snapshot": None,
                    "budget_limit": Decimal("1"),
                    "spent_cost": Decimal("0.2"),
                    "deadline_at": deadline,
                },
            )
            await db.commit()
        await drive(caller)
        child = await _called_run(caller, step)
        assert child.run.budget_limit == Decimal("0.8")
        assert child.run.deadline_at == deadline
        assert (await drive(child)).status == "succeeded"
        finished = await drive(caller)
        assert finished.status == "succeeded"
        assert seen == [Decimal("0.8")]
        assert finished.spent_cost == Decimal("0.2")
        assert finished.child_cost == Decimal("0.3")
        async with caller.factory() as db:
            read = await WorkflowExecutionService(db).get(caller.ctx, caller.run.id)
            assert read.spent_cost == 0.5 and read.own_cost == 0.2
            since = deadline - timedelta(days=1)
            figures = await workflow_run_repo.run_figures(
                db, organization_id=caller.org.id, workflow_id=caller.run.workflow_id, since=since
            )
            assert figures["counts"]["succeeded"][1] == Decimal("0.5")
            days = await workflow_run_repo.runs_by_day(
                db, organization_id=caller.org.id, workflow_id=caller.run.workflow_id, since=since
            )
            assert sum(day.cost for day in days) == Decimal("0.5")
            steps = await workflow_run_repo.step_figures(
                db, organization_id=caller.org.id, workflow_id=caller.run.workflow_id, since=since
            )
            assert next(row.cost for row in steps if row.node_instance_id == step.id) == Decimal(
                "0.3"
            )
            assert await workflow_run_repo.spent_since(
                db,
                organization_id=caller.org.id,
                workflow_id=caller.run.workflow_id,
                since=deadline - timedelta(days=1),
            ) == Decimal("0.5")
    finally:
        REGISTRY.pop(kind, None)


@pytest.mark.security
async def test_a_detached_call_cannot_escape_a_finite_caller_budget(engine: AsyncEngine) -> None:
    from decimal import Decimal

    _ctx, callee, member = await _published_callee(engine, _callee())
    graph, _step = _caller(callee.id, wait=False)
    caller = await seed_run(engine, graph, member=member)
    async with caller.factory() as db:
        await workflow_run_repo.update_run(
            db, run=caller.run, update_data={"budget_limit": Decimal("1")}
        )
        await db.commit()
    ended = await drive(caller)
    assert ended.status == "failed"
    assert ended.error is not None and ended.error["code"] == "DETACHED_CALL_WITH_BUDGET"


def _callee_asking() -> WorkflowGraph:
    """Called by a workflow, it waits for a person's approval with no time limit."""
    entry = _node("trigger.workflow_call", FIELDS)
    ask = _node("human.approval", {"title": "Enrich this lead?"})
    out = _node("core.output")
    return WorkflowGraph(
        entry_node_id=entry.id,
        nodes=(entry, ask, out),
        edges=(
            _edge(entry, ask),
            Edge(
                id=uuid.uuid4(),
                source_node_id=ask.id,
                source_port="approved",
                target_node_id=out.id,
                target_port="in",
            ),
        ),
    )


async def _approvals(seeded: SeededRun) -> list[str]:
    async with seeded.factory() as db:
        return list(
            await db.scalars(
                select(WorkflowApproval.status).where(
                    WorkflowApproval.workflow_run_id == seeded.run.id
                )
            )
        )


def _relay(callee_id: uuid.UUID) -> WorkflowGraph:
    """Called by a workflow, it calls `callee_id` with what it was given and waits."""
    entry = _node("trigger.workflow_call", FIELDS)
    call = _node("workflow.run", {"workflow_id": str(callee_id), "wait": True})
    out = _node("core.output")
    return WorkflowGraph(
        entry_node_id=entry.id,
        nodes=(entry, call, out),
        edges=(_edge(entry, call), _edge(call, out)),
        bindings=(
            _read(call, "input", entry, "payload"),
            _read(out, "structured", call, "output"),
        ),
    )


async def _publish_beside(engine: AsyncEngine, ctx: Principal, graph: WorkflowGraph) -> Workflow:
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as db:
        workflow = Workflow(
            id=uuid.uuid4(),
            organization_id=ctx.organization_id,
            owner_user_id=ctx.subject_id,
            slug=f"wf-{uuid.uuid4().hex[:8]}",
            name="Enrich and file a lead",
            status=WorkflowStatus.DRAFT.value,
            visibility=Visibility.ORG.value,
            draft_graph=graph.model_dump(mode="json"),
        )
        db.add(workflow)
        await db.flush()
        await WorkflowRegistryService(db).publish(
            ctx, workflow.id, WorkflowPublish(expected_revision=workflow.draft_revision)
        )
        await db.commit()
    return workflow


@pytest.mark.parametrize("depth", [1, 2])
@pytest.mark.security
async def test_cancelling_a_caller_cancels_what_it_called_and_withdraws_their_approvals(
    engine: AsyncEngine, depth: int
) -> None:
    from app.services.workflow_execution import WorkflowExecutionService

    ctx, callee, member = await _published_callee(engine, _callee_asking())
    if depth == 2:
        callee = await _publish_beside(engine, ctx, _relay(callee.id))
    graph, step = _caller(callee.id)
    caller = await seed_run(engine, graph, member=member)
    await drive(caller)
    chain = [await _called_run(caller, step)]
    await drive(chain[-1])
    if depth == 2:
        relay = next(node for node in chain[-1].graph.nodes if node.definition_id == "workflow.run")
        chain.append(await _called_run(chain[-1], relay))
        await drive(chain[-1])
    asking = chain[-1]
    assert (await run_row(asking)).status == "waiting_approval"
    assert await _approvals(asking) == ["pending"]

    async with caller.factory() as db:
        await WorkflowExecutionService(db).cancel(caller.ctx, caller.run.id)
        await db.commit()

    assert [(await run_row(called)).status for called in chain] == ["cancelled"] * depth
    assert await _approvals(asking) == ["cancelled"]


async def test_a_called_run_busy_when_its_caller_is_cancelled_stops_before_its_next_step(
    engine: AsyncEngine,
) -> None:
    from app.services.workflow_execution import WorkflowExecutionService

    _ctx, callee, member = await _published_callee(engine, _callee())
    graph, step = _caller(callee.id)
    caller = await seed_run(engine, graph, member=member)
    await drive(caller)
    child = await _called_run(caller, step)
    # The child's own dispatch holds its row: the cancel does not wait for it.
    async with child.factory() as busy:
        await busy.execute(
            select(WorkflowRun).where(WorkflowRun.id == child.run.id).with_for_update()
        )
        async with caller.factory() as db:
            await WorkflowExecutionService(db).cancel(caller.ctx, caller.run.id)
            await db.commit()
        await busy.rollback()
    stopped = await drive(child)
    assert stopped.status == "failed"
    assert stopped.error is not None and stopped.error["code"] == "PARENT_RUN_STOPPED"


async def test_retrying_a_call_preserves_successful_child_effects_and_imports_its_files(
    engine: AsyncEngine, tmp_path: Path
) -> None:
    from pydantic import BaseModel
    from sqlalchemy import func

    from app.db.models.workflow_file import WorkflowFile
    from app.services.file_storage import LocalFileStorage
    from app.services.workflow_execution import WorkflowExecutionService
    from app.workflows._registry import REGISTRY, register
    from app.workflows.contracts.definition import NodeDefinition, Port
    from app.workflows.contracts.results import Completed, Failed, NodeResult, WorkflowError

    class Answer(BaseModel):
        ready: bool = True

    calls = 0

    async def flaky(config: BaseModel | None, node_input: BaseModel | None) -> NodeResult:
        nonlocal calls
        calls += 1
        if calls == 1:
            return Failed(error=WorkflowError(code="ONCE", message="Try again"))
        return Completed[Answer](output=Answer())

    kind = f"test.once-{uuid.uuid4().hex[:8]}"
    register(
        NodeDefinition(
            id=kind,
            version=1,
            name="Once",
            category="test",
            description="Fail once.",
            kind="action",
            config_schema=None,
            input_schema=None,
            output_schema=Answer,
            ports=(
                Port(id="in", label="In", kind="input"),
                Port(id="out", label="Out", kind="output", schema=Answer),
            ),
            effect_kind="pure",
            retry_guarantee="idempotent",
            handler=flaky,
        )
    )
    try:
        entry, write, fail, out = (
            _node("trigger.workflow_call", FIELDS),
            _node("file.write"),
            _node(kind),
            _node("core.output"),
        )
        child_graph = WorkflowGraph(
            entry_node_id=entry.id,
            nodes=(entry, write, fail, out),
            edges=(_edge(entry, write), _edge(write, fail), _edge(fail, out)),
            bindings=(
                Binding(
                    target_node_id=write.id,
                    target_field="text",
                    source=LiteralValue(value="one file"),
                ),
                _read(out, "structured", write),
            ),
        )
        _ctx, callee, member = await _published_callee(engine, child_graph)
        graph, step = _caller(callee.id)
        read, result = _node("file.read"), _node("core.output")
        graph = graph.model_copy(
            update={
                "nodes": (*graph.nodes[:-1], read, result),
                "edges": (graph.edges[0], _edge(step, read), _edge(read, result)),
                "bindings": (
                    graph.bindings[0],
                    _read(read, "file", step, "output", "structured", "file"),
                    _read(result, "text", read, "text"),
                ),
            }
        )
        caller = await seed_run(engine, graph, member=member)
        local = LocalFileStorage(tmp_path)
        with patch("app.workflows.files.get_file_storage", return_value=local):
            await drive(caller)
            child = await _called_run(caller, step)
            assert (await drive(child)).status == "failed"
            assert (await drive(caller)).status == "failed"
            async with caller.factory() as db:
                retried = await WorkflowExecutionService(db).retry(caller.ctx, caller.run.id)
                await db.commit()
                retried_row = await db.get(WorkflowRun, retried.id)
                assert retried_row is not None
            retry = SeededRun(
                run=retried_row,
                graph=graph,
                principal=caller.principal,
                org=caller.org,
                factory=caller.factory,
            )
            await drive(retry)
            retried_child = await _called_run(retry, step)
            assert retried_child.run.retry_of_run_id == child.run.id
            assert (await drive(retried_child)).status == "succeeded"
            finished = await drive(retry)
            assert finished.status == "succeeded", finished.error
            assert finished.output["text"] == "one file"
            assert calls == 2
            async with caller.factory() as db:
                assert await db.scalar(select(func.count()).select_from(WorkflowFile)) == 1
    finally:
        REGISTRY.pop(kind, None)


async def test_retry_refuses_to_repeat_a_still_running_child(engine: AsyncEngine) -> None:
    from app.services.workflow_execution import WorkflowExecutionService

    _ctx, callee, member = await _published_callee(engine, _callee())
    graph, step = _caller(callee.id)
    caller = await seed_run(engine, graph, member=member)
    await drive(caller)
    child = await _called_run(caller, step)
    # Busy with its own step while the caller is cancelled, the child outlives it.
    async with child.factory() as busy:
        await busy.execute(
            select(WorkflowRun).where(WorkflowRun.id == child.run.id).with_for_update()
        )
        async with caller.factory() as db:
            service = WorkflowExecutionService(db)
            await service.cancel(caller.ctx, caller.run.id)
            retry = await service.retry(caller.ctx, caller.run.id)
            await db.commit()
            row = await db.get(WorkflowRun, retry.id)
            assert row is not None
        await busy.rollback()
    retried = SeededRun(
        run=row, graph=graph, principal=caller.principal, org=caller.org, factory=caller.factory
    )
    ended = await drive(retried)
    assert ended.status == "failed"
    assert ended.error is not None and ended.error["code"] == "CALLED_WORKFLOW_STILL_RUNNING"
    async with caller.factory() as db:
        children = list(
            (
                await db.scalars(select(WorkflowRun).where(WorkflowRun.workflow_id == callee.id))
            ).all()
        )
        assert [run.id for run in children] == [child.run.id]


@pytest.mark.security
async def test_a_waiting_call_rechecks_access_before_returning_the_child_answer(
    engine: AsyncEngine,
) -> None:
    _ctx, callee, member = await _published_callee(engine, _callee())
    graph, step = _caller(callee.id)
    caller = await seed_run(engine, graph, member=member)
    await drive(caller)
    child = await _called_run(caller, step)
    assert (await drive(child)).status == "succeeded"
    with patch(
        "app.workflows.nodes.workflow_run._handler.AuthorizationService.authorize",
        new=AsyncMock(
            side_effect=lambda principal, action, target: SimpleNamespace(
                allowed=getattr(target, "workflow_id", None) != callee.id
            )
        ),
    ):
        ended = await drive(caller)
    assert ended.status == "failed"
    assert ended.error is not None and ended.error["code"] == "CALLED_WORKFLOW_UNAVAILABLE"
    assert ended.output is None


@pytest.mark.security
async def test_a_deleted_childs_wait_history_cannot_be_lost_by_retrying_the_caller(
    engine: AsyncEngine,
) -> None:
    from sqlalchemy import delete

    from app.services.workflow_execution import WorkflowExecutionService

    _ctx, callee, member = await _published_callee(engine, _callee())
    graph, step = _caller(callee.id)
    caller = await seed_run(engine, graph, member=member)
    await drive(caller)
    child = await _called_run(caller, step)
    assert (await drive(child)).status == "succeeded"
    async with caller.factory() as db:
        service = WorkflowExecutionService(db)
        await service.cancel(caller.ctx, caller.run.id)
        await db.execute(delete(WorkflowRun).where(WorkflowRun.id == child.run.id))
        retried = await service.retry(caller.ctx, caller.run.id)
        await db.commit()
        row = await db.get(WorkflowRun, retried.id)
        assert row is not None
        assert not await workflow_run_repo.call_history_requires_child(
            db, organization_id=caller.org.id, node_run_id=uuid.uuid4()
        )
    retry = SeededRun(
        run=row, graph=graph, principal=caller.principal, org=caller.org, factory=caller.factory
    )
    ended = await drive(retry)
    assert ended.status == "failed"
    assert ended.error is not None and ended.error["code"] == "CALLED_WORKFLOW_HISTORY_UNAVAILABLE"
    async with caller.factory() as db:
        assert not list(
            (
                await db.scalars(select(WorkflowRun).where(WorkflowRun.workflow_id == callee.id))
            ).all()
        )


async def _two_parallel_calls(
    engine: AsyncEngine, *, callee_cap: str | None
) -> tuple[SeededRun, NodeInstance, NodeInstance, NodeInstance]:
    from decimal import Decimal

    from sqlalchemy import update

    from app.repositories import workflow as workflow_repo

    _ctx, callee, member = await _published_callee(engine, _callee())
    if callee_cap is not None:
        async with async_sessionmaker(engine)() as db:
            await db.execute(
                update(WorkflowVersion)
                .where(WorkflowVersion.workflow_id == callee.id)
                .values(budget_limit=Decimal(callee_cap))
            )
            await db.commit()
    entry = _node("core.input")
    first = _node("workflow.run", {"workflow_id": str(callee.id), "wait": True})
    second = _node("workflow.run", {"workflow_id": str(callee.id), "wait": True})
    graph = WorkflowGraph(
        entry_node_id=entry.id,
        nodes=(entry, first, second),
        edges=(_edge(entry, first), _edge(entry, second)),
        bindings=tuple(
            Binding(
                target_node_id=step.id,
                target_field="input",
                source=LiteralValue(value={"name": "Ada"}),
            )
            for step in (first, second)
        ),
    )
    caller = await seed_run(engine, graph, member=member)
    async with caller.factory() as db:
        version = await workflow_repo.create_version(
            db,
            workflow_id=caller.run.workflow_id,
            organization_id=caller.org.id,
            version=1,
            graph=graph.model_dump(mode="json"),
            note=None,
            published_by_user_id=caller.principal.id,
            budget_limit=None,
        )
        await workflow_run_repo.update_run(
            db,
            run=caller.run,
            update_data={
                "mode": "real",
                "workflow_version_id": version.id,
                "draft_graph_snapshot": None,
                "budget_limit": Decimal("1"),
            },
        )
        await db.commit()
    return caller, entry, first, second


async def _row_id(seeded: SeededRun, step: NodeInstance) -> uuid.UUID:
    async with seeded.factory() as db:
        found = await workflow_run_repo.get_node_run_by_identity(
            db, workflow_run_id=seeded.run.id, node_instance_id=step.id, scope_path=[]
        )
        assert found is not None
        return found.id


async def _due_now(seeded: SeededRun, step: NodeInstance) -> None:
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import update

    row = await _row_id(seeded, step)
    async with seeded.factory() as db:
        await db.execute(
            update(DispatchOutbox)
            .where(DispatchOutbox.node_run_id == row, DispatchOutbox.status == "pending")
            .values(available_at=datetime.now(UTC) - timedelta(seconds=1))
        )
        await db.commit()


async def _attempts_of(seeded: SeededRun, step: NodeInstance) -> int:
    from sqlalchemy import func

    from app.db.models.workflow_run import NodeAttempt

    row = await _row_id(seeded, step)
    async with seeded.factory() as db:
        return int(
            await db.scalar(
                select(func.count()).select_from(NodeAttempt).where(NodeAttempt.node_run_id == row)
            )
            or 0
        )


@pytest.mark.security
async def test_two_parallel_calls_split_the_callers_budget_instead_of_each_taking_it_all(
    engine: AsyncEngine,
) -> None:
    from decimal import Decimal

    from app.services.workflow_execution import dispatcher
    from tests.integration.workflow_run_support import settle, start_attempt, tick

    caller, entry, first, second = await _two_parallel_calls(engine, callee_cap="0.6")
    await tick(caller, await _row_id(caller, entry))

    # Both legs are ready; the first begins and reserves, so the second cannot also begin
    # on the same funds - it waits.
    begun = await start_attempt(caller, await _row_id(caller, first))
    await tick(caller, await _row_id(caller, second))
    assert await _attempts_of(caller, second) == 0

    await settle(caller, begun, await dispatcher.call_handler(begun))
    await _due_now(caller, second)
    await tick(caller, await _row_id(caller, second))

    budgets = [(await _called_run(caller, step)).run.budget_limit for step in (first, second)]
    assert budgets == [Decimal("0.6"), Decimal("0.4")]


async def test_two_uncapped_calls_run_one_after_the_other_and_the_second_does_not_fail(
    engine: AsyncEngine,
) -> None:
    from decimal import Decimal

    from app.services.workflow_execution import dispatcher
    from tests.integration.workflow_run_support import settle, start_attempt, tick

    caller, entry, first, second = await _two_parallel_calls(engine, callee_cap=None)
    await tick(caller, await _row_id(caller, entry))
    begun = await start_attempt(caller, await _row_id(caller, first))
    await tick(caller, await _row_id(caller, second))
    await settle(caller, begun, await dispatcher.call_handler(begun))
    first_child = await _called_run(caller, first)
    assert first_child.run.budget_limit == Decimal("1")

    # The first child holds the whole budget until it ends: the second still waits.
    await _due_now(caller, second)
    await tick(caller, await _row_id(caller, second))
    assert await _attempts_of(caller, second) == 0

    assert (await drive(first_child)).status == "succeeded"
    await _due_now(caller, second)
    await drive(caller)
    second_child = await _called_run(caller, second)
    assert second_child.run.budget_limit == Decimal("1")
    assert (await drive(second_child)).status == "succeeded"
    # The first call collects its answer though the second child now holds the budget.
    assert (await drive(caller)).status == "succeeded"


@pytest.mark.security
async def test_a_call_with_nothing_free_waits_instead_of_admitting_a_run_with_no_budget(
    engine: AsyncEngine,
) -> None:
    from decimal import Decimal

    from tests.integration.workflow_run_support import tick

    caller, entry, first, _second = await _two_parallel_calls(engine, callee_cap=None)
    await tick(caller, await _row_id(caller, entry))

    from app.services.workflow_execution import budget

    real = budget.unreserved
    asked: list[int] = []

    async def held_once_admitted(db, run):
        # The begin check sees the funds; by the time the call is admitted a sibling holds them (the step's own hold of 1 is added back).
        asked.append(1)
        return await real(db, run) if len(asked) == 1 else Decimal(-1)

    with patch.object(budget, "unreserved", new=held_once_admitted):
        await tick(caller, await _row_id(caller, first))

    assert (await node_statuses(caller))[first.id] == NodeRunStatus.WAITING.value
    async with caller.factory() as db:
        row = await workflow_run_repo.get_node_run_by_id(db, await _row_id(caller, first))
        assert row is not None and row.waiting_reason == "retry_backoff"
        assert await workflow_run_repo.get_run_called_by(db, node_run_id=row.id) is None


@pytest.mark.security
async def test_a_called_workflow_keeps_refusal_provenance_without_chat_delivery(
    engine: AsyncEngine,
):
    from app.repositories import conversation as conversations
    from app.services.workflow_execution.dispatcher import _chat_source

    _ctx, callee, member = await _published_callee(engine, _callee())
    graph, step = _caller(callee.id)
    seeded = await seed_run(engine, graph, member=member)
    async with seeded.factory() as db:
        chat = await conversations.create_conversation(
            db, organization_id=seeded.org.id, user_id=seeded.principal.id
        )
        message = await conversations.create_message(
            db, conversation_id=chat.id, role="user", content="source prompt"
        )
        await workflow_run_repo.update_run(
            db,
            run=seeded.run,
            update_data={
                "source_conversation_id": chat.id,
                "source_message_id": message.id,
                "has_chat_source": True,
            },
        )
        await db.commit()
        conversation_id, message_id = chat.id, message.id
    await drive(seeded)
    child = await _called_run(seeded, step)
    assert child.run.reply_conversation_id is None
    assert child.run.has_chat_source is True
    source = _chat_source(child.run)
    assert source is not None and (source.conversation_id, source.message_id) == (
        conversation_id,
        message_id,
    )
    assert "source_message_id" not in child.run.input


async def test_cancelling_a_caller_reaches_live_descendants_of_a_failed_intermediate_run(
    engine: AsyncEngine,
) -> None:
    from app.services.workflow_execution import WorkflowExecutionService

    ctx, leaf, member = await _published_callee(engine, _callee_asking())
    relay = await _publish_beside(engine, ctx, _relay(leaf.id))
    graph, step = _caller(relay.id)
    caller = await seed_run(engine, graph, member=member)
    await drive(caller)
    middle = await _called_run(caller, step)
    await drive(middle)
    relay_call = next(node for node in middle.graph.nodes if node.definition_id == "workflow.run")
    child = await _called_run(middle, relay_call)
    await drive(child)
    assert (await run_row(child)).status == "waiting_approval"
    assert await _approvals(child) == ["pending"]
    # A failed caller leaves its children alive; a later ancestor cancellation
    # must still reach them through that terminal intermediate row.
    async with middle.factory() as db:
        row = await db.get(WorkflowRun, middle.run.id)
        assert row is not None
        row.status = "failed"
        row.ended_at = datetime.now(UTC)
        await db.commit()
    async with caller.factory() as db:
        await WorkflowExecutionService(db).cancel(caller.ctx, caller.run.id)
        await db.commit()
    assert (await run_row(middle)).status == "failed"
    assert (await run_row(child)).status == "cancelled"
    assert await _approvals(child) == ["cancelled"]
