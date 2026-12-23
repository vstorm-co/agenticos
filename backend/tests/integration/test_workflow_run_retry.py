"""Retrying a run from where it stopped, and filtering a run history."""

import uuid
from collections import Counter
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.core.exceptions import AuthorizationError
from app.core.permissions import Perm
from app.db.models.artifact import Artifact
from app.db.models.organization import OrganizationMember
from app.db.models.resource_grant import Visibility
from app.db.models.user import User
from app.db.models.workflow import Workflow, WorkflowStatus
from app.db.models.workflow_run import (
    WorkflowRun,
    WorkflowRunMode,
    WorkflowRunStatus,
    WorkflowRunTrigger,
)
from app.repositories import workflow_run as workflow_run_repo
from app.repositories.workflow_run import TaskWorkReader
from app.schemas.workflow_run import WorkflowRunFilters
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.workflow_execution import WorkflowExecutionService
from app.services.workflow_execution.exceptions import (
    WorkflowArchivedError,
    WorkflowGraphUnresolvableError,
    WorkflowNotRunnableError,
    WorkflowRunNotRetryableError,
)
from app.workflows._registry import REGISTRY, register
from app.workflows.contracts.definition import NodeDefinition, Port
from app.workflows.contracts.io import Binding, LiteralValue
from app.workflows.contracts.results import Completed, Failed, NodeResult, WorkflowError
from app.workflows.graph.model import Edge, NodeInstance, NodePosition, WorkflowGraph
from tests.integration.workflow_run_support import (
    SeededRun,
    begin,
    drive,
    node_statuses,
    run_people,
    seed_agent,
    seed_member,
    seed_run,
    settle,
    tick,
)

pytestmark = pytest.mark.anyio


class _Out(BaseModel):
    step: str


calls: Counter[str] = Counter()


@pytest.fixture
def kinds() -> Iterator[tuple[str, str]]:
    """A step that always succeeds, and one that fails the first time it runs."""
    calls.clear()

    async def steady(config: object, node_input: object) -> NodeResult:
        calls["steady"] += 1
        return Completed[_Out](output=_Out(step=f"steady-{calls['steady']}"))

    async def flaky(config: object, node_input: object) -> NodeResult:
        calls["flaky"] += 1
        if calls["flaky"] == 1:
            return Failed(error=WorkflowError(code="FLAKY", message="Not this time"))
        return Completed[_Out](output=_Out(step="flaky"))

    ids = []
    for name, handler in (("steady", steady), ("flaky", flaky)):
        node_id = f"test.retry-{name}-{uuid.uuid4().hex[:6]}"
        register(
            NodeDefinition(
                id=node_id,
                version=1,
                name=name,
                category="test",
                description="Registered only for retry tests.",
                kind="action",
                config_schema=None,
                input_schema=None,
                output_schema=_Out,
                ports=(
                    Port(id="in", label="In", kind="input", schema=None),
                    Port(id="out", label="Out", kind="output", schema=_Out),
                ),
                effect_kind="write",
                retry_guarantee="none",
                handler=handler,
            )
        )
        ids.append(node_id)
    yield ids[0], ids[1]
    for node_id in ids:
        REGISTRY.pop(node_id, None)


def _line(
    steady: str, flaky: str, *, agent: dict[str, str] | None = None
) -> tuple[WorkflowGraph, list[NodeInstance]]:
    """`steady`, `flaky`, then `steady` again - or, given `agent`, a step asking it."""
    nodes = [
        NodeInstance(
            id=uuid.uuid4(),
            definition_id=definition_id,
            definition_version=1,
            layout=NodePosition(x=0, y=0),
        )
        for definition_id in (steady, flaky, steady)
    ]
    bindings: tuple[Binding, ...] = ()
    if agent is not None:
        nodes[2] = NodeInstance(
            id=uuid.uuid4(),
            definition_id="agent.run",
            definition_version=1,
            config={"agent": agent},
            layout=NodePosition(x=0, y=0),
        )
        bindings = (
            Binding(
                target_node_id=nodes[2].id, target_field="prompt", source=LiteralValue(value="Hi")
            ),
        )
    edges = tuple(
        Edge(
            id=uuid.uuid4(),
            source_node_id=source.id,
            source_port="out",
            target_node_id=target.id,
            target_port="in",
        )
        for source, target in pairwise(nodes)
    )
    graph = WorkflowGraph(
        entry_node_id=nodes[0].id, nodes=tuple(nodes), edges=edges, bindings=bindings
    )
    return graph, nodes


async def _failed_run(
    engine: AsyncEngine, kinds: tuple[str, str], *, triggered_by: str = "api"
) -> tuple[SeededRun, list]:
    graph, nodes = _line(*kinds)
    seeded = await seed_run(engine, graph, triggered_by=triggered_by)
    run = await drive(seeded)
    assert run.status == WorkflowRunStatus.FAILED.value
    return seeded, nodes


class TestRetryingARun:
    async def test_it_runs_the_failed_step_and_what_it_missed_and_nothing_that_succeeded(
        self, engine: AsyncEngine, kinds
    ):
        seeded, nodes = await _failed_run(engine, kinds)
        assert calls == {"steady": 1, "flaky": 1}

        async with seeded.factory() as db:
            retried = await WorkflowExecutionService(db).retry(seeded.ctx, seeded.run.id)
            await db.commit()
            run = await workflow_run_repo.get_run(db, retried.id, organization_id=seeded.org.id)
        assert retried.retry_of_run_id == seeded.run.id
        again = SeededRun(
            run=run,
            graph=seeded.graph,
            principal=seeded.principal,
            org=seeded.org,
            factory=seeded.factory,
        )
        finished = await drive(again)

        assert finished.status == WorkflowRunStatus.SUCCEEDED.value
        # The first step's write is not made again; the failed step and the one
        # after it run.
        assert calls == {"steady": 2, "flaky": 2}
        statuses = await node_statuses(again)
        assert set(statuses.values()) == {"succeeded"}
        assert set(statuses) == {node.id for node in nodes}

    async def test_a_run_that_succeeded_is_not_retried(self, engine: AsyncEngine, kinds):
        steady, _flaky = kinds
        graph, _nodes = _line(steady, steady)
        seeded = await seed_run(engine, graph)
        await drive(seeded)

        async with seeded.factory() as db:
            with pytest.raises(WorkflowRunNotRetryableError):
                await WorkflowExecutionService(db).retry(seeded.ctx, seeded.run.id)

    @pytest.mark.security
    @pytest.mark.parametrize("denied", [Perm.WORKFLOWS_RUN, Perm.WORKFLOWS_EDIT])
    async def test_retrying_a_test_run_requires_run_and_edit_permissions(
        self, engine: AsyncEngine, kinds, denied: Perm
    ):
        seeded, _nodes = await _failed_run(engine, kinds)
        from app.services.access import WORKFLOW
        from app.services.authz import action_for

        denied_action = action_for(WORKFLOW.key, denied)

        async def _authorize(_self, _principal, action, _target):
            return SimpleNamespace(allowed=action is not denied_action)

        access = AsyncMock(side_effect=_authorize)

        async with seeded.factory() as db:
            with (
                patch(
                    "app.services.workflow_execution.facade.AuthorizationService.authorize",
                    new=access,
                ),
                pytest.raises(AuthorizationError, match="You may not retry this run"),
            ):
                await WorkflowExecutionService(db).retry(seeded.ctx, seeded.run.id)

    @staticmethod
    async def _cancelled_real_run(engine: AsyncEngine, kinds) -> tuple[SeededRun, Principal]:
        """A colleague's cancelled real run on an organization-visible workflow, and a
        member who may run that workflow but did not start the run."""
        seeded, _nodes = await _failed_run(engine, kinds)
        async with seeded.factory() as db:
            run = await db.get(WorkflowRun, seeded.run.id)
            workflow = await db.get(Workflow, seeded.run.workflow_id)
            assert run is not None and workflow is not None
            run.status = WorkflowRunStatus.CANCELLED.value
            run.mode = WorkflowRunMode.REAL.value
            workflow.visibility = Visibility.ORG.value
            member = User(
                id=uuid.uuid4(),
                email=f"{uuid.uuid4().hex}@x.com",
                hashed_password="x",
                is_active=True,
            )
            db.add(member)
            await db.flush()
            db.add(
                OrganizationMember(
                    id=uuid.uuid4(), organization_id=seeded.org.id, user_id=member.id, role="member"
                )
            )
            await db.commit()
        return seeded, Principal(
            active_member_role="member",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.NONE
            if Execution.REQUEST
            in (Execution.JOB, Execution.TRIGGER_FIRE, Execution.WORKFLOW_DISPATCH)
            else Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            user_id=member.id,
            organization_id=seeded.org.id,
        )

    @pytest.mark.security
    async def test_a_member_who_could_not_cancel_it_cannot_retry_a_cancelled_run(
        self, engine: AsyncEngine, kinds
    ):
        seeded, member = await self._cancelled_real_run(engine, kinds)

        async with seeded.factory() as db:
            with pytest.raises(AuthorizationError) as refused:
                await WorkflowExecutionService(db).retry(member, seeded.run.id)
            assert "cancelled" in refused.value.message
            runs, _total = await workflow_run_repo.list_runs(
                db,
                organization_id=seeded.org.id,
                workflow_id=seeded.run.workflow_id,
                task_reader=TaskWorkReader(every=True),
            )
        assert [run.id for run in runs] == [seeded.run.id]

    async def test_its_starter_and_an_editor_retry_a_cancelled_run(
        self, engine: AsyncEngine, kinds
    ):
        seeded, member = await self._cancelled_real_run(engine, kinds)

        async with seeded.factory() as db:
            by_editor = await WorkflowExecutionService(db).retry(seeded.ctx, seeded.run.id)
            run = await db.get(WorkflowRun, seeded.run.id)
            assert run is not None
            run.execution_principal_user_id = member.user_id
            await db.flush()
            by_starter = await WorkflowExecutionService(db).retry(member, seeded.run.id)

        assert by_editor.retry_of_run_id == by_starter.retry_of_run_id == seeded.run.id

    async def test_an_archived_workflow_is_not_retried(self, engine: AsyncEngine, kinds):
        seeded, _nodes = await _failed_run(engine, kinds)
        async with seeded.factory() as db:
            workflow = await db.get(Workflow, seeded.run.workflow_id)
            assert workflow is not None
            workflow.status = WorkflowStatus.ARCHIVED.value
            await db.flush()

            with pytest.raises(WorkflowArchivedError):
                await WorkflowExecutionService(db).retry(seeded.ctx, seeded.run.id)

    async def test_a_run_whose_graph_no_longer_resolves_is_not_retried(
        self, engine: AsyncEngine, kinds
    ):
        seeded, _nodes = await _failed_run(engine, kinds)
        async with seeded.factory() as db:
            with (
                patch(
                    "app.services.workflow_execution.facade.dispatcher.resolve_graph",
                    new=AsyncMock(side_effect=WorkflowGraphUnresolvableError(run_id=seeded.run.id)),
                ),
                pytest.raises(WorkflowNotRunnableError),
            ):
                await WorkflowExecutionService(db).retry(seeded.ctx, seeded.run.id)


class TestRetryingAPublicRun:
    """A retry keeps its run's public origin: retried by a member from the
    console, a run in a chain an outsider started still has no person
    (D18a(5), owner decision 4). The retrier's role decides only whether they
    may retry it."""

    @pytest.mark.security
    async def test_a_retry_of_a_public_child_stays_public(self, engine: AsyncEngine, kinds):
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as db:
            member = await seed_member(db)
            await db.commit()
        steady, flaky = kinds
        graph, _nodes = _line(steady, flaky, agent=await seed_agent(factory, *member))
        root = await seed_run(
            engine, _line(steady, steady)[0], triggered_by="webhook", member=member
        )
        child = await seed_run(engine, graph, triggered_by="workflow_call", member=member)
        async with factory() as db:
            # Where a `workflow.run` step under the webhook run leaves its call.
            await workflow_run_repo.update_run(
                db,
                run=child.run,
                update_data={
                    "root_run_id": root.run.id,
                    "causation_run_id": root.run.id,
                    "depth": 1,
                    "public_origin": True,
                },
            )
            await db.commit()
        assert (await drive(child)).status == WorkflowRunStatus.FAILED.value

        async with factory() as db:
            retried = await WorkflowExecutionService(db).retry(child.ctx, child.run.id)
            await db.commit()
            run = await workflow_run_repo.get_run(db, retried.id, organization_id=child.org.id)
        assert run is not None
        assert (run.triggered_by, run.public_origin) == ("workflow_call", True)
        with run_people() as people:
            finished = await drive(
                SeededRun(
                    run=run, graph=graph, principal=child.principal, org=child.org, factory=factory
                )
            )
        assert finished.status == WorkflowRunStatus.SUCCEEDED.value, finished.error
        assert people == [None]

    @pytest.mark.security
    async def test_a_retry_of_a_public_root_stays_public(self, engine: AsyncEngine, kinds):
        seeded, _nodes = await _failed_run(engine, kinds, triggered_by="webhook")

        async with seeded.factory() as db:
            retried = await WorkflowExecutionService(db).retry(seeded.ctx, seeded.run.id)
            await db.commit()
            run = await workflow_run_repo.get_run(db, retried.id, organization_id=seeded.org.id)

        assert run is not None
        assert run.public_origin is True

    @pytest.mark.security
    async def test_a_retry_of_an_impersonated_run_stays_impersonated(
        self, engine: AsyncEngine, kinds
    ):
        seeded, _nodes = await _failed_run(engine, kinds)
        async with seeded.factory() as db:
            await workflow_run_repo.update_run(
                db, run=seeded.run, update_data={"impersonated": True}
            )
            await db.commit()

        async with seeded.factory() as db:
            retried = await WorkflowExecutionService(db).retry(seeded.ctx, seeded.run.id)
            await db.commit()
            run = await workflow_run_repo.get_run(db, retried.id, organization_id=seeded.org.id)

        assert run is not None
        assert run.impersonated is True

    async def test_a_retry_of_a_member_run_is_not_public(self, engine: AsyncEngine, kinds):
        seeded, _nodes = await _failed_run(engine, kinds)

        async with seeded.factory() as db:
            retried = await WorkflowExecutionService(db).retry(seeded.ctx, seeded.run.id)
            await db.commit()
            run = await workflow_run_repo.get_run(db, retried.id, organization_id=seeded.org.id)

        assert run is not None
        assert run.public_origin is False

    async def test_a_retry_of_an_app_run_names_the_same_page_and_version(
        self, engine: AsyncEngine, kinds
    ):
        seeded, _nodes = await _failed_run(engine, kinds, triggered_by="app")
        async with seeded.factory() as db:
            page = Artifact(
                organization_id=seeded.org.id,
                owner_user_id=seeded.principal.id,
                name="tool",
                title="Tool",
                visibility="private",
            )
            db.add(page)
            await db.flush()
            await workflow_run_repo.update_run(
                db,
                run=await workflow_run_repo.get_run(
                    db, seeded.run.id, organization_id=seeded.org.id
                ),
                update_data={"source_artifact_id": page.id, "source_version_number": 4},
            )
            await db.commit()
            page_id = page.id

        async with seeded.factory() as db:
            retried = await WorkflowExecutionService(db).retry(seeded.ctx, seeded.run.id)
            await db.commit()
            run = await workflow_run_repo.get_run(db, retried.id, organization_id=seeded.org.id)

        assert run is not None
        assert (run.triggered_by, run.source_artifact_id, run.source_version_number) == (
            "app",
            page_id,
            4,
        )


class TestFilteringRuns:
    async def test_runs_are_narrowed_by_state_mode_trigger_and_time(
        self, engine: AsyncEngine, kinds
    ):
        seeded, _nodes = await _failed_run(engine, kinds)
        service_filters = {
            "failed": WorkflowRunFilters(statuses=(WorkflowRunStatus.FAILED,)),
            "succeeded": WorkflowRunFilters(statuses=(WorkflowRunStatus.SUCCEEDED,)),
            "test": WorkflowRunFilters(mode=WorkflowRunMode.TEST),
            "real": WorkflowRunFilters(mode=WorkflowRunMode.REAL),
            "api": WorkflowRunFilters(triggered_by=WorkflowRunTrigger.API),
            "chat": WorkflowRunFilters(triggered_by=WorkflowRunTrigger.CHAT),
            "recent": WorkflowRunFilters(created_after=datetime.now(UTC) - timedelta(hours=1)),
            "future": WorkflowRunFilters(created_after=datetime.now(UTC) + timedelta(hours=1)),
            "before": WorkflowRunFilters(created_before=datetime.now(UTC) - timedelta(hours=1)),
        }
        async with seeded.factory() as db:
            service = WorkflowExecutionService(db)
            found = {
                name: (
                    await service.list(
                        seeded.ctx, workflow_id=seeded.run.workflow_id, filters=filters
                    )
                ).total
                for name, filters in service_filters.items()
            }

        assert found == {
            "failed": 1,
            "succeeded": 0,
            "test": 1,
            "real": 0,
            "api": 1,
            "chat": 0,
            "recent": 1,
            "future": 0,
            "before": 0,
        }


async def test_a_retry_imports_nested_file_outputs_without_granting_unrelated_files(
    engine: AsyncEngine, kinds: tuple[str, str]
) -> None:
    from sqlalchemy import select

    from app.db.models.workflow_file import WorkflowFile
    from app.db.models.workflow_run import NodeRun
    from app.repositories import workflow_file as file_repo
    from app.services.workflow_execution import dispatcher
    from app.services.workflow_execution.exceptions import InvalidBindingError
    from app.workflows.contracts.io import FileRef

    graph, _ = _line(*kinds)
    source = await seed_run(engine, graph)
    retry = await seed_run(engine, graph, member=(source.principal, source.org))
    async with source.factory() as db:
        original = (
            await db.scalars(select(NodeRun).where(NodeRun.workflow_run_id == source.run.id))
        ).one()
        step = (
            await db.scalars(select(NodeRun).where(NodeRun.workflow_run_id == retry.run.id))
        ).one()
        original.status = "succeeded"
        file = WorkflowFile(
            id=uuid.uuid4(),
            organization_id=source.org.id,
            workflow_run_id=source.run.id,
            producing_node_run_id=original.id,
            storage_path="retry/file",
            content_type="text/plain",
            byte_size=5,
            filename="answer.txt",
        )
        db.add(file)
        ref = FileRef(file_id=file.id, content_type="text/plain", byte_size=5)
        output = {
            "files": [{"nested": ref.model_dump(mode="json")}],
            "data": {"kind": "file", "label": "business data"},
        }
        attempt = await workflow_run_repo.create_attempt(
            db,
            organization_id=source.org.id,
            node_run_id=original.id,
            attempt_no=1,
            idempotency_key="source-file",
            retry_guarantee="idempotent",
            started_at=datetime.now(UTC),
        )
        attempt.status = "completed"
        attempt.result = {"kind": "completed", "output": output}
        retry.run.retry_of_run_id = source.run.id
        await db.flush()
        assert (
            await file_repo.get_for_run(
                db, file.id, organization_id=source.org.id, workflow_run_id=retry.run.id
            )
            is None
        )
        assert (
            await dispatcher._reused_output(
                db, run=retry.run, original_run_id=source.run.id, node_run=step
            )
            == output
        )
        assert (
            await file_repo.get_for_run(
                db, file.id, organization_id=source.org.id, workflow_run_id=retry.run.id
            )
            is not None
        )
        # Re-resolving the same step does not add another reference.
        assert (
            await dispatcher._reused_output(
                db, run=retry.run, original_run_id=source.run.id, node_run=step
            )
            == output
        )
        await db.delete(file)
        await db.flush()
        with pytest.raises(InvalidBindingError):
            await dispatcher._reused_output(
                db, run=retry.run, original_run_id=source.run.id, node_run=step
            )


# A run that failed on one leg while its sibling was still executing


def _node(definition_id: str, config: dict | None = None) -> NodeInstance:
    return NodeInstance(
        id=uuid.uuid4(),
        definition_id=definition_id,
        definition_version=1,
        config=config or {},
        layout=NodePosition(x=0, y=0),
    )


async def _failed_beside_a_finishing_leg(
    engine: AsyncEngine, flaky: str, late: NodeInstance, *, bindings: tuple[Binding, ...] = ()
) -> SeededRun:
    """entry -> flaky, late. `flaky` fails the run, then `late` finishes after it ended."""
    entry, failing = _node("core.input"), _node(flaky)
    graph = WorkflowGraph(
        entry_node_id=entry.id,
        nodes=(entry, failing, late),
        edges=tuple(
            Edge(
                id=uuid.uuid4(),
                source_node_id=entry.id,
                source_port="out",
                target_node_id=target.id,
                target_port="in",
            )
            for target in (failing, late)
        ),
        bindings=bindings,
    )
    seeded = await seed_run(engine, graph)
    async with seeded.factory() as db:
        rows = {
            node.id: row
            for node in graph.nodes
            if (
                row := await workflow_run_repo.get_node_run_by_identity(
                    db, workflow_run_id=seeded.run.id, node_instance_id=node.id, scope_path=[]
                )
            )
        }
    await tick(seeded, rows[entry.id].id)
    async with seeded.factory() as db:
        legs = {
            node.id: (
                await workflow_run_repo.get_node_run_by_identity(
                    db, workflow_run_id=seeded.run.id, node_instance_id=node.id, scope_path=[]
                )
            ).id
            for node in (failing, late)
        }
    in_flight = {node_id: await begin(seeded, row_id) for node_id, row_id in legs.items()}
    await settle(seeded, *in_flight[failing.id])
    await settle(seeded, *in_flight[late.id])
    return seeded


async def _retried(seeded: SeededRun) -> SeededRun:
    async with seeded.factory() as db:
        retried = await WorkflowExecutionService(db).retry(seeded.ctx, seeded.run.id)
        await db.commit()
        run = await workflow_run_repo.get_run(db, retried.id, organization_id=seeded.org.id)
    return SeededRun(
        run=run,
        graph=seeded.graph,
        principal=seeded.principal,
        org=seeded.org,
        factory=seeded.factory,
    )


async def test_a_retry_reuses_a_leg_that_finished_after_the_run_failed(engine: AsyncEngine, kinds):
    steady, flaky = kinds
    seeded = await _failed_beside_a_finishing_leg(engine, flaky, _node(steady))
    assert (await drive(seeded)).status == WorkflowRunStatus.FAILED.value
    assert calls == {"flaky": 1, "steady": 1}

    finished = await drive(await _retried(seeded))

    assert finished.status == WorkflowRunStatus.SUCCEEDED.value
    # The leg's write really happened the first time; it is not made again.
    assert calls == {"flaky": 2, "steady": 1}


async def test_a_retry_that_reuses_an_output_step_keeps_the_runs_answer(engine: AsyncEngine, kinds):
    _steady, flaky = kinds
    out = _node("core.output")
    seeded = await _failed_beside_a_finishing_leg(
        engine,
        flaky,
        out,
        bindings=(
            Binding(target_node_id=out.id, target_field="text", source=LiteralValue(value="Done")),
        ),
    )
    failed = await drive(seeded)
    assert failed.status == WorkflowRunStatus.FAILED.value
    assert failed.output is None

    finished = await drive(await _retried(seeded))

    assert finished.status == WorkflowRunStatus.SUCCEEDED.value
    assert finished.output is not None and finished.output["text"] == "Done"


async def test_a_retry_that_reuses_a_respond_step_keeps_the_webhook_answer(
    engine: AsyncEngine, kinds
):
    _steady, flaky = kinds
    respond = _node("webhook.respond", {"status_code": 202})
    seeded = await _failed_beside_a_finishing_leg(
        engine,
        flaky,
        respond,
        bindings=(
            Binding(
                target_node_id=respond.id, target_field="body", source=LiteralValue(value="ok")
            ),
        ),
    )
    failed = await drive(seeded)
    assert failed.status == WorkflowRunStatus.FAILED.value
    assert failed.webhook_response is None

    finished = await drive(await _retried(seeded))

    assert finished.webhook_response is not None
    assert finished.webhook_response["status_code"] == 202
    assert finished.webhook_response["body"] == "ok"
