"""`app.services.workflow_execution.facade.WorkflowExecutionService`.
The repository and `AuthorizationService.authorize` are mocked at the
database edge, matching `test_workflow_registry_service.py`'s bargain for the
sibling service. `dispatch_queue.queue_dispatch` (the entry node's outbox row
and job) is patched to a no-op: its own mechanics belong to
`test_workflow_dispatch_queue.py` and the integration suite.
"""

import uuid
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.audit import set_impersonator
from app.core.config import settings
from app.core.exceptions import AuthorizationError, NotFoundError
from app.core.permissions import OrgRoleName, Perm
from app.db.models.resource_grant import Visibility
from app.db.models.workflow import WorkflowStatus
from app.db.models.workflow_file import WorkflowFile
from app.db.models.workflow_run import (
    NodeAttempt,
    NodeRun,
    WorkflowRunMode,
    WorkflowRunStatus,
    WorkflowRunTrigger,
)
from app.repositories.workflow_run import TaskWorkReader
from app.schemas.workflow_run import WorkflowStepResolve, WorkflowStepTest
from app.services.authz import Action, Principal
from app.services.authz.types import Credential, Execution
from app.services.workflow_execution.exceptions import (
    WorkflowAdmissionQuotaError,
    WorkflowArchivedError,
    WorkflowBudgetHeldError,
    WorkflowNotRunnableError,
    WorkflowRunAlreadyTerminalError,
    WorkflowRunInputInvalidError,
    WorkflowRunInputTooLargeError,
    WorkflowRunNotFoundError,
    WorkflowStepNotFoundError,
    WorkflowStepNotResolvableError,
    WorkflowStepNotStoppableError,
    WorkflowTriggerMismatchError,
)
from app.services.workflow_execution.facade import (
    Causation,
    WorkflowExecutionService,
    node_run_read,
)
from app.workflows.contracts.io import Binding, FileRef, LiteralValue, TableIORef
from app.workflows.graph.errors import GraphValidationError
from app.workflows.graph.model import Edge, NodeInstance, NodePosition, WorkflowGraph

pytestmark = pytest.mark.anyio
FACADE_PATH = "app.services.workflow_execution.facade"
_ORGANIZATION_ID = uuid.uuid4()


@pytest.fixture(autouse=True)
def _storage_lock_at_database_edge() -> Iterator[None]:
    with (
        patch(f"{FACADE_PATH}.hold_subject", new=AsyncMock()),
        patch(f"{FACADE_PATH}.admission.inline_storage_scope", new=AsyncMock(return_value=None)),
    ):
        yield


def _ctx(role: str = OrgRoleName.OWNER.value) -> Principal:
    return Principal(
        user_id=uuid.uuid4(),
        organization_id=_ORGANIZATION_ID,
        active_member_role=role,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
    )


def _graph() -> WorkflowGraph:
    entry = NodeInstance(
        id=uuid.uuid4(),
        definition_id="debug.echo",
        definition_version=1,
        config={},
        layout=NodePosition(x=0, y=0),
    )
    return WorkflowGraph(entry_node_id=entry.id, nodes=(entry,))


def _workflow(**overrides: object) -> MagicMock:
    workflow = MagicMock()
    workflow.id = uuid.uuid4()
    workflow.organization_id = _ORGANIZATION_ID
    workflow.owner_user_id = uuid.uuid4()
    workflow.visibility = Visibility.PRIVATE.value
    workflow.status = WorkflowStatus.PUBLISHED.value
    workflow.current_version_id = uuid.uuid4()
    workflow.live_trigger = "core.input"
    workflow.settings = {}
    workflow.draft_graph = _graph().model_dump(mode="json")
    for field, value in overrides.items():
        setattr(workflow, field, value)
    return workflow


def _version(**overrides: object) -> MagicMock:
    version = MagicMock()
    version.id = uuid.uuid4()
    version.graph = _graph().model_dump(mode="json")
    version.budget_limit = None
    for field, value in overrides.items():
        setattr(version, field, value)
    return version


def _run_row(**overrides: object) -> MagicMock:
    run = MagicMock()
    run.id = uuid.uuid4()
    run.workflow_id = uuid.uuid4()
    run.workflow_version_id = uuid.uuid4()
    run.mode = WorkflowRunMode.REAL.value
    run.status = WorkflowRunStatus.RUNNING.value
    run.triggered_by = "api"
    run.budget_limit = None
    run.spent_cost = Decimal("0")
    run.cost_is_partial = False
    run.deadline_at = None
    run.paused_reason = None
    run.error = None
    run.output = None
    run.root_run_id = run.id
    run.causation_run_id = None
    run.retry_of_run_id = None
    run.tested_step_node_id = None
    run.depth = 0
    run.started_at = datetime.now(UTC)
    run.ended_at = None
    run.created_at = datetime.now(UTC)
    run.updated_at = None
    run.organization_id = _ORGANIZATION_ID
    run.for_app_task = False
    for field, value in overrides.items():
        setattr(run, field, value)
    return run


@pytest.fixture
def _no_dispatch_trigger():
    with patch(f"{FACADE_PATH}.dispatch_queue.queue_dispatch", new=AsyncMock()):
        yield


@pytest.mark.usefixtures("_no_dispatch_trigger")
class TestStart:
    @pytest.mark.security
    async def test_an_input_over_the_limit_is_refused_before_anything_is_read(self, monkeypatch):
        monkeypatch.setattr(settings, "WORKFLOW_RUN_MAX_INPUT_BYTES", 10)
        service = WorkflowExecutionService(MagicMock())
        get = AsyncMock()
        with (
            patch(f"{FACADE_PATH}.workflow_repo.get", new=get),
            pytest.raises(WorkflowRunInputTooLargeError) as refused,
        ):
            await service.start(_ctx(), uuid.uuid4(), run_input={"text": "eleven bytes"})
        assert refused.value.details == {"limit_bytes": 10, "size_bytes": 23}
        get.assert_not_awaited()

    @pytest.mark.security
    async def test_starting_an_unreachable_workflow_is_not_found(self):
        service = WorkflowExecutionService(MagicMock())
        with (
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=None)),
            pytest.raises(NotFoundError),
        ):
            await service.start(_ctx(), uuid.uuid4())

    @pytest.mark.security
    async def test_a_workflow_this_caller_cannot_reach_is_not_found(self):
        workflow = _workflow()
        service = WorkflowExecutionService(MagicMock())
        with (
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=False)),
            ),
            pytest.raises(NotFoundError),
        ):
            await service.start(_ctx(), workflow.id)

    async def test_a_real_run_of_an_archived_workflow_is_refused(self):
        """`ARCHIVED` keeps a workflow's history and its past runs but
        refuses new ones - an archived workflow retains its
        `current_version_id`, so without this check a real run of that
        version would still be admitted, defeating archiving as a stop
        switch.
        """
        workflow = _workflow(status=WorkflowStatus.ARCHIVED.value)
        service = WorkflowExecutionService(MagicMock())
        with (
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            pytest.raises(WorkflowArchivedError),
        ):
            await service.start(_ctx(), workflow.id)

    async def test_a_test_run_of_an_archived_workflow_is_refused(self):
        """The archived check applies before the `test`-mode draft-graph
        branch too - an archived workflow's draft can still parse and
        validate, so without this check a test run of it would still be
        admitted.
        """
        workflow = _workflow(status=WorkflowStatus.ARCHIVED.value)
        service = WorkflowExecutionService(MagicMock())
        with (
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            pytest.raises(WorkflowArchivedError),
        ):
            await service.start(_ctx(), workflow.id, mode=WorkflowRunMode.TEST)

    async def test_a_real_run_with_no_published_version_is_refused(self):
        workflow = _workflow(current_version_id=None, status=WorkflowStatus.DRAFT.value)
        service = WorkflowExecutionService(MagicMock())
        with (
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            pytest.raises(WorkflowNotRunnableError),
        ):
            await service.start(_ctx(), workflow.id)

    async def test_a_real_run_whose_published_version_no_longer_resolves_is_refused(self):
        workflow = _workflow()
        service = WorkflowExecutionService(MagicMock())
        with (
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            patch(f"{FACADE_PATH}.workflow_repo.get_version", new=AsyncMock(return_value=None)),
            pytest.raises(WorkflowNotRunnableError),
        ):
            await service.start(_ctx(), workflow.id)

    async def test_a_test_run_with_no_valid_draft_graph_is_refused(self):
        workflow = _workflow(draft_graph={})
        service = WorkflowExecutionService(MagicMock())
        with (
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            pytest.raises(WorkflowNotRunnableError),
        ):
            await service.start(_ctx(), workflow.id, mode=WorkflowRunMode.TEST)

    async def test_a_real_run_reads_the_published_versions_graph_and_budget(self):
        workflow = _workflow()
        version = _version(budget_limit=Decimal("5.00"))
        created = _run_row(workflow_id=workflow.id, budget_limit=version.budget_limit)
        entry_node_run = MagicMock(id=uuid.uuid4())
        db = MagicMock()
        service = WorkflowExecutionService(db)
        with (
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            patch(f"{FACADE_PATH}.workflow_repo.get_version", new=AsyncMock(return_value=version)),
            patch(f"{FACADE_PATH}.workflow_run_repo.lock_admission", new=AsyncMock()),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.sum_reserved_node_work",
                new=AsyncMock(return_value=0),
            ),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.create_run", new=AsyncMock(return_value=created)
            ) as create_run,
            patch(
                f"{FACADE_PATH}.workflow_run_repo.create_node_run",
                new=AsyncMock(return_value=entry_node_run),
            ),
            patch(f"{FACADE_PATH}.dispatch_queue.queue_dispatch", new=AsyncMock()) as queued,
            patch(
                f"{FACADE_PATH}.workflow_run_repo.update_run", new=AsyncMock(return_value=created)
            ),
            patch(f"{FACADE_PATH}.events.append", new=AsyncMock()),
        ):
            result = await service.start(_ctx(), workflow.id)
        assert result.id == created.id
        queued.assert_awaited_once_with(db, run=created, node_run_id=entry_node_run.id)
        assert create_run.await_args.kwargs["workflow_version_id"] == version.id
        assert create_run.await_args.kwargs["budget_limit"] == version.budget_limit

    @pytest.mark.parametrize("one_step", [False, True])
    async def test_a_test_run_snapshots_only_the_part_that_can_run(self, one_step: bool):
        entry, old = _graph().nodes[0], _graph().nodes[0]
        draft = WorkflowGraph(
            entry_node_id=entry.id,
            nodes=(entry, old),
            edges=(
                Edge(
                    id=uuid.uuid4(),
                    source_node_id=entry.id,
                    source_port="out",
                    target_node_id=old.id,
                    target_port="in",
                ),
            )
            if one_step
            else (),
            bindings=(
                Binding(
                    target_node_id=old.id,
                    target_field="no_such_field",
                    source=LiteralValue(value="x"),
                ),
            ),
        )
        workflow = _workflow(draft_graph=draft.model_dump(mode="json"))
        created = _run_row(
            workflow_id=workflow.id, mode=WorkflowRunMode.TEST.value, workflow_version_id=None
        )
        entry_node_run = MagicMock(id=uuid.uuid4())
        db = MagicMock()
        service = WorkflowExecutionService(db)
        with (
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            patch(f"{FACADE_PATH}.workflow_run_repo.lock_admission", new=AsyncMock()),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.sum_reserved_node_work",
                new=AsyncMock(return_value=0),
            ),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.create_run", new=AsyncMock(return_value=created)
            ) as create_run,
            patch(
                f"{FACADE_PATH}.workflow_run_repo.create_node_run",
                new=AsyncMock(return_value=entry_node_run),
            ),
            patch(f"{FACADE_PATH}.dispatch_queue.queue_dispatch", new=AsyncMock()),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.update_run", new=AsyncMock(return_value=created)
            ),
            patch(f"{FACADE_PATH}.events.append", new=AsyncMock()),
        ):
            result = await service.start(
                _ctx(),
                workflow.id,
                mode=WorkflowRunMode.TEST,
                step=WorkflowStepTest(node_id=entry.id) if one_step else None,
            )

        assert create_run.await_args is not None
        snapshot = WorkflowGraph.model_validate(
            create_run.await_args.kwargs["draft_graph_snapshot"]
        )
        assert snapshot.nodes == (entry,)
        assert snapshot.bindings == ()
        assert result.mode == WorkflowRunMode.TEST.value
        assert create_run.await_args.kwargs["workflow_version_id"] is None

    async def test_a_test_run_from_a_second_trigger_snapshots_only_that_branch(self):
        def _step(definition_id: str) -> NodeInstance:
            return NodeInstance(
                id=uuid.uuid4(),
                definition_id=definition_id,
                definition_version=1,
                config={},
                layout=NodePosition(x=0, y=0),
            )

        manual, webhook, after_manual, after_webhook = (
            _step("trigger.manual"),
            _step("trigger.webhook"),
            _step("core.output"),
            _step("core.output"),
        )
        draft = WorkflowGraph(
            entry_node_id=manual.id,
            nodes=(manual, webhook, after_manual, after_webhook),
            edges=(
                Edge(
                    id=uuid.uuid4(),
                    source_node_id=manual.id,
                    source_port="out",
                    target_node_id=after_manual.id,
                    target_port="in",
                ),
                Edge(
                    id=uuid.uuid4(),
                    source_node_id=webhook.id,
                    source_port="out",
                    target_node_id=after_webhook.id,
                    target_port="in",
                ),
            ),
        )
        workflow = _workflow(draft_graph=draft.model_dump(mode="json"))
        created = _run_row(
            workflow_id=workflow.id, mode=WorkflowRunMode.TEST.value, workflow_version_id=None
        )
        db = MagicMock()
        service = WorkflowExecutionService(db)
        with (
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            patch(f"{FACADE_PATH}.workflow_run_repo.lock_admission", new=AsyncMock()),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.sum_reserved_node_work",
                new=AsyncMock(return_value=0),
            ),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.create_run", new=AsyncMock(return_value=created)
            ) as create_run,
            patch(
                f"{FACADE_PATH}.workflow_run_repo.create_node_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ),
            patch(f"{FACADE_PATH}.dispatch_queue.queue_dispatch", new=AsyncMock()),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.update_run", new=AsyncMock(return_value=created)
            ),
            patch(f"{FACADE_PATH}.events.append", new=AsyncMock()),
        ):
            await service.start(
                _ctx(), workflow.id, mode=WorkflowRunMode.TEST, entry_node_id=webhook.id
            )
        snapshot = WorkflowGraph.model_validate(
            create_run.await_args.kwargs["draft_graph_snapshot"]
        )
        assert snapshot.entry_node_id == webhook.id
        assert {node.id for node in snapshot.nodes} == {webhook.id, after_webhook.id}

    async def test_a_start_over_the_admission_quota_writes_nothing(self):
        workflow = _workflow()
        version = _version()
        db = MagicMock()
        service = WorkflowExecutionService(db)
        with (
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            patch(f"{FACADE_PATH}.workflow_repo.get_version", new=AsyncMock(return_value=version)),
            patch(f"{FACADE_PATH}.workflow_run_repo.lock_admission", new=AsyncMock()),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.sum_reserved_node_work",
                new=AsyncMock(return_value=settings.WORKFLOW_MAX_ACTIVE_NODE_RUNS_PER_ORG),
            ),
            patch(f"{FACADE_PATH}.workflow_run_repo.create_run", new=AsyncMock()) as create_run,
            pytest.raises(WorkflowAdmissionQuotaError) as refused,
        ):
            await service.start(_ctx(), workflow.id)
        assert refused.value.status_code == 429
        assert refused.value.details["scope"] == "organization"
        create_run.assert_not_awaited()

    @pytest.mark.security
    @pytest.mark.parametrize("trigger_id", ["core.input", "trigger.manual"], ids=["api", "manual"])
    @pytest.mark.parametrize("schema_contract", [False, True], ids=["fields", "schema"])
    @pytest.mark.parametrize(
        ("field_type", "value", "problem_path"),
        [
            ("integer", "three", "seats"),
            ("string_list", "three", "seats"),
            ("string_list", ["front", 3], "seats.1"),
        ],
    )
    async def test_an_input_that_does_not_fit_the_declared_fields_is_refused_unwritten(
        self,
        trigger_id: str,
        field_type: str,
        value: object,
        problem_path: str,
        schema_contract: bool,
    ) -> None:
        contract = {"fields": [{"name": "seats", "type": field_type}]}
        if schema_contract:
            contract = {
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "seats": {"type": "integer"}
                        if field_type == "integer"
                        else {"type": "array", "items": {"type": "string"}}
                    },
                    "required": ["seats"],
                }
            }
        entry = NodeInstance(
            id=uuid.uuid4(),
            definition_id=trigger_id,
            definition_version=1,
            config=contract,
            layout=NodePosition(x=0, y=0),
        )
        graph = WorkflowGraph(entry_node_id=entry.id, nodes=(entry,))
        workflow = _workflow(live_trigger=trigger_id)
        version = _version(graph=graph.model_dump(mode="json"))
        service = WorkflowExecutionService(MagicMock())
        with (
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            patch(f"{FACADE_PATH}.workflow_repo.get_version", new=AsyncMock(return_value=version)),
            patch(f"{FACADE_PATH}.workflow_run_repo.create_run", new=AsyncMock()) as create_run,
            pytest.raises(WorkflowRunInputInvalidError) as refused,
        ):
            await service.start(_ctx(), workflow.id, run_input={"seats": value})
        assert refused.value.status_code == 422
        assert [problem["field"] for problem in refused.value.details["problems"]] == [problem_path]
        create_run.assert_not_awaited()

    @pytest.mark.parametrize(
        "make_source,expected_kind",
        [
            (lambda: FileRef(file_id=uuid.uuid4(), content_type="text/plain", byte_size=1), "file"),
            (lambda: TableIORef(table_id=uuid.uuid4(), schema_version=1), "table"),
        ],
    )
    async def test_a_fileref_or_tableref_binding_is_recorded_as_a_resource_ref(
        self, make_source, expected_kind
    ):
        node = NodeInstance(
            id=uuid.uuid4(),
            definition_id="debug.echo",
            definition_version=1,
            config={},
            layout=NodePosition(x=0, y=0),
        )
        binding = Binding(target_node_id=node.id, target_field="message", source=make_source())
        literal_binding = Binding(
            target_node_id=node.id, target_field="other", source=LiteralValue(value="x")
        )
        graph = WorkflowGraph(
            entry_node_id=node.id, nodes=(node,), bindings=(literal_binding, binding)
        )
        workflow = _workflow(draft_graph=graph.model_dump(mode="json"))
        created = _run_row(
            workflow_id=workflow.id, mode=WorkflowRunMode.TEST.value, workflow_version_id=None
        )
        entry_node_run = MagicMock(id=uuid.uuid4())
        db = MagicMock()
        service = WorkflowExecutionService(db)
        with (
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            patch(f"{FACADE_PATH}.workflow_run_repo.lock_admission", new=AsyncMock()),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.sum_reserved_node_work",
                new=AsyncMock(return_value=0),
            ),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.create_run", new=AsyncMock(return_value=created)
            ),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.create_node_run",
                new=AsyncMock(return_value=entry_node_run),
            ),
            patch(f"{FACADE_PATH}.dispatch_queue.queue_dispatch", new=AsyncMock()),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.update_run", new=AsyncMock(return_value=created)
            ),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.create_resource_ref", new=AsyncMock()
            ) as create_ref,
            patch(f"{FACADE_PATH}.events.append", new=AsyncMock()),
            patch(f"{FACADE_PATH}.validate_graph", new=AsyncMock(return_value=graph)),
            patch(f"{FACADE_PATH}.file_binding_problems", new=AsyncMock(return_value=[])),
        ):
            await service.start(_ctx(), workflow.id, mode=WorkflowRunMode.TEST)
        create_ref.assert_awaited_once()
        assert create_ref.await_args.kwargs["kind"] == expected_kind

    @pytest.mark.security
    async def test_a_test_run_by_a_caller_without_edit_access_is_refused(self):
        """`workflows:run` (even as widened by a mere `USE` grant) is not
        enough to trigger unreviewed, unpublished draft side effects - a
        test run is held to the same `workflows:edit` bar as `publish`.
        """
        workflow = _workflow()
        service = WorkflowExecutionService(MagicMock())

        async def _authorize(principal: object, action: object, target: object) -> SimpleNamespace:
            from app.services.authz import Action

            return SimpleNamespace(allowed=action is not Action.WORKFLOWS_EDIT)

        with (
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(side_effect=_authorize),
            ),
            pytest.raises(NotFoundError),
        ):
            await service.start(_ctx(), workflow.id, mode=WorkflowRunMode.TEST)

    async def test_global_size_limits_apply_before_the_test_graph_is_narrowed(self):
        workflow = _workflow()
        service = WorkflowExecutionService(MagicMock())
        with (
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            patch(f"{FACADE_PATH}.graph_size_problems", return_value=[("nodes", "Too many")]),
            patch(f"{FACADE_PATH}.entry_graph") as traverse,
            pytest.raises(GraphValidationError),
        ):
            await service.start(_ctx(), workflow.id, mode=WorkflowRunMode.TEST)
        traverse.assert_not_called()

    async def test_a_structurally_invalid_draft_is_refused_with_the_publish_time_error(self):
        """A draft that parses as a `WorkflowGraph` but fails a publish-time
        rule (here, a binding to a field the target node does not have) is
        refused with the same `GraphValidationError` `publish` itself
        raises - not collapsed into the vaguer `WorkflowNotRunnableError` -
        so nothing dispatches a graph `begin_attempt` cannot run.
        """
        node = NodeInstance(
            id=uuid.uuid4(),
            definition_id="debug.echo",
            definition_version=1,
            config={},
            layout=NodePosition(x=0, y=0),
        )
        bad_binding = Binding(
            target_node_id=node.id, target_field="no_such_field", source=LiteralValue(value="x")
        )
        graph = WorkflowGraph(entry_node_id=node.id, nodes=(node,), bindings=(bad_binding,))
        workflow = _workflow(draft_graph=graph.model_dump(mode="json"))
        service = WorkflowExecutionService(MagicMock())
        with (
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            pytest.raises(GraphValidationError),
        ):
            await service.start(_ctx(), workflow.id, mode=WorkflowRunMode.TEST)


class TestCancel:
    async def test_cancelling_a_run_that_does_not_exist_is_not_found(self):
        service = WorkflowExecutionService(MagicMock())
        with (
            patch(
                f"{FACADE_PATH}.workflow_run_repo.get_run", new=AsyncMock(return_value=None)
            ) as get_run,
            patch(f"{FACADE_PATH}.workflow_run_repo.get_run_for_update", new=AsyncMock()) as lock,
            pytest.raises(WorkflowRunNotFoundError),
        ):
            await service.cancel(_ctx(), uuid.uuid4())
        assert get_run.await_args.kwargs["organization_id"] == _ORGANIZATION_ID
        lock.assert_not_called()

    @pytest.mark.security
    async def test_cancelling_a_run_the_caller_cannot_reach_is_not_found(self):
        run = _run_row()
        service = WorkflowExecutionService(MagicMock())
        with (
            patch(f"{FACADE_PATH}.workflow_run_repo.get_run", new=AsyncMock(return_value=run)),
            patch(f"{FACADE_PATH}.workflow_run_repo.get_run_for_update", new=AsyncMock()) as lock,
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=None)),
            pytest.raises(WorkflowRunNotFoundError),
        ):
            await service.cancel(_ctx(), run.id)
        lock.assert_not_called()

    @pytest.mark.security
    async def test_cancelling_another_organizations_run_id_is_not_found_and_locks_nothing(self):
        """A caller-controlled run id naming another tenant's row must come
        back indistinguishable from a nonexistent one, before any foreign
        row is locked or inspected - the scoped lookup itself is what
        refuses it, not a permission check that runs after the row (and its
        real `workflow_id`) has already been read into this transaction.
        """
        service = WorkflowExecutionService(MagicMock())
        with (
            patch(
                f"{FACADE_PATH}.workflow_run_repo.get_run", new=AsyncMock(return_value=None)
            ) as get_run,
            patch(f"{FACADE_PATH}.workflow_run_repo.get_run_for_update", new=AsyncMock()) as lock,
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock()) as workflow_get,
            pytest.raises(WorkflowRunNotFoundError),
        ):
            await service.cancel(_ctx(), uuid.uuid4())
        get_run.assert_awaited_once()
        assert get_run.await_args.kwargs["organization_id"] == _ORGANIZATION_ID
        lock.assert_not_called()
        workflow_get.assert_not_called()

    async def test_cancelling_an_already_terminal_run_is_refused(self):
        run = _run_row(status=WorkflowRunStatus.SUCCEEDED.value)
        workflow = _workflow(id=run.workflow_id)
        service = WorkflowExecutionService(MagicMock())
        with (
            patch(f"{FACADE_PATH}.workflow_run_repo.get_run", new=AsyncMock(return_value=run)),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.get_run_for_update",
                new=AsyncMock(return_value=run),
            ),
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            pytest.raises(WorkflowRunAlreadyTerminalError),
        ):
            await service.cancel(_ctx(), run.id)

    async def test_cancelling_a_live_run_closes_its_work_and_marks_it_cancelled(self):
        run = _run_row(status=WorkflowRunStatus.RUNNING.value)
        workflow = _workflow(id=run.workflow_id)
        cancelled = _run_row(id=run.id, status=WorkflowRunStatus.CANCELLED.value)
        service = WorkflowExecutionService(MagicMock())
        with (
            patch(f"{FACADE_PATH}.workflow_run_repo.get_run", new=AsyncMock(return_value=run)),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.get_run_for_update",
                new=AsyncMock(return_value=run),
            ),
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            patch(f"{FACADE_PATH}.cleanup.stop_run_work", new=AsyncMock()) as stopped,
            patch(
                f"{FACADE_PATH}.workflow_run_repo.update_run", new=AsyncMock(return_value=cancelled)
            ) as update_run,
            patch(f"{FACADE_PATH}.events.append", new=AsyncMock()),
            patch(f"{FACADE_PATH}.delivery.deliver_result", new=AsyncMock()) as delivered,
            patch(f"{FACADE_PATH}.cleanup.stop_called_runs", new=AsyncMock()) as called_stopped,
        ):
            result = await service.cancel(_ctx(), run.id)
        assert result.status == WorkflowRunStatus.CANCELLED.value
        assert called_stopped.await_args.kwargs["run"] is cancelled
        stopped.assert_awaited_once()
        assert stopped.await_args.kwargs["run"] is run
        assert (
            update_run.await_args.kwargs["update_data"]["ended_at"]
            == stopped.await_args.kwargs["now"]
        )
        delivered.assert_awaited_once_with(service.db, run=cancelled)

    async def test_a_run_gone_between_the_read_and_the_lock_is_not_found(self):
        run = _run_row()
        workflow = _workflow(id=run.workflow_id)
        service = WorkflowExecutionService(MagicMock())
        with (
            patch(f"{FACADE_PATH}.workflow_run_repo.get_run", new=AsyncMock(return_value=run)),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.get_run_for_update",
                new=AsyncMock(return_value=None),
            ),
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            pytest.raises(WorkflowRunNotFoundError),
        ):
            await service.cancel(_ctx(), run.id)


class TestResolveStep:
    def _step(self, run, **overrides):
        step = MagicMock(
            id=uuid.uuid4(),
            workflow_run_id=run.id,
            organization_id=_ORGANIZATION_ID,
            node_instance_id=uuid.uuid4(),
            status="needs_attention",
        )
        for field, value in overrides.items():
            setattr(step, field, value)
        return step

    def _patched(self, run, step, *, locked_step="same", dispatched=None):
        workflow = _workflow(id=run.workflow_id)
        locked = step if locked_step == "same" else locked_step
        return [
            patch(f"{FACADE_PATH}.workflow_run_repo.get_run", new=AsyncMock(return_value=run)),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.get_run_for_update",
                new=AsyncMock(return_value=run),
            ),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.get_node_run_by_id",
                new=AsyncMock(return_value=step),
            ),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.get_node_run_by_id_for_update",
                new=AsyncMock(return_value=locked),
            ),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.get_latest_attempt",
                new=AsyncMock(return_value=MagicMock(attempt_no=3)),
            ),
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            patch(
                f"{FACADE_PATH}.dispatcher.resolve_needs_attention",
                new=dispatched if dispatched is not None else AsyncMock(return_value=[]),
            ),
            patch(f"{FACADE_PATH}.refresh_run_status", new=AsyncMock(return_value=run)),
        ]

    async def _call(self, run, step, patches, *, ctx=None, choice="run_again"):
        from contextlib import ExitStack

        service = WorkflowExecutionService(MagicMock())
        with ExitStack() as stack:
            for item in patches:
                stack.enter_context(item)
            return await service.resolve_step(
                ctx or _ctx(), run.id, step.id, WorkflowStepResolve(choice=choice)
            )

    async def test_a_step_that_vanished_between_the_read_and_the_lock_is_not_resolvable(self):
        run = _run_row()
        step = self._step(run)
        with pytest.raises(WorkflowStepNotResolvableError) as refused:
            await self._call(run, step, self._patched(run, step, locked_step=None))
        assert refused.value.details["reason"] == "not_needing_attention"

    async def test_a_run_gone_between_the_read_and_the_lock_is_not_found(self):
        run = _run_row()
        step = self._step(run)
        patches = self._patched(run, step)
        patches[1] = patch(
            f"{FACADE_PATH}.workflow_run_repo.get_run_for_update", new=AsyncMock(return_value=None)
        )
        with pytest.raises(WorkflowRunNotFoundError):
            await self._call(run, step, patches)

    @pytest.mark.security
    async def test_an_unknown_step_locks_nothing(self):
        run = _run_row()
        patches = self._patched(run, None)
        from contextlib import ExitStack

        with ExitStack() as stack:
            for item in patches:
                stack.enter_context(item)
            lock = stack.enter_context(
                patch(f"{FACADE_PATH}.workflow_run_repo.get_run_for_update", new=AsyncMock())
            )
            with pytest.raises(WorkflowStepNotFoundError):
                await WorkflowExecutionService(MagicMock()).resolve_step(
                    _ctx(), run.id, uuid.uuid4(), WorkflowStepResolve(choice="fail_run")
                )
        lock.assert_not_called()

    async def test_resolving_a_step_resolves_it_re_reads_the_status_and_audits_it(self):
        run = _run_row(status=WorkflowRunStatus.NEEDS_ATTENTION.value)
        step = self._step(run)
        dispatched = AsyncMock(return_value=[])
        ctx = _ctx()
        with patch(f"{FACADE_PATH}.record_audit", new=AsyncMock()) as audited:
            result = await self._call(
                run,
                step,
                self._patched(run, step, dispatched=dispatched),
                ctx=ctx,
                choice="fail_run",
            )
        assert result.id == run.id
        assert dispatched.await_args.kwargs["choice"] == "fail_run"
        assert dispatched.await_args.kwargs["node_run"] is step
        audited.assert_awaited_once()
        kwargs = audited.await_args.kwargs
        assert kwargs["action"] == "workflow_run.step_resolved"
        assert kwargs["target_type"] == "workflow_run"
        assert kwargs["target_id"] == str(run.id)
        assert kwargs["actor_user_id"] == ctx.subject_id
        assert kwargs["details"] == {
            "node_run_id": str(step.id),
            "node_instance_id": str(step.node_instance_id),
            "attempt_no": 3,
            "choice": "fail_run",
        }

    async def test_a_step_with_no_recorded_try_is_audited_as_attempt_zero(self):
        run = _run_row()
        step = self._step(run)
        patches = self._patched(run, step)
        patches[4] = patch(
            f"{FACADE_PATH}.workflow_run_repo.get_latest_attempt", new=AsyncMock(return_value=None)
        )
        with patch(f"{FACADE_PATH}.record_audit", new=AsyncMock()) as audited:
            await self._call(run, step, patches)
        assert audited.await_args.kwargs["details"]["attempt_no"] == 0


class TestGet:
    @pytest.mark.security
    async def test_a_run_in_another_organizations_workflow_is_not_found(self):
        service = WorkflowExecutionService(MagicMock())
        with (
            patch(f"{FACADE_PATH}.workflow_run_repo.get_run", new=AsyncMock(return_value=None)),
            pytest.raises(WorkflowRunNotFoundError),
        ):
            await service.get(_ctx(), uuid.uuid4())

    async def test_returns_the_run_when_reachable(self):
        run = _run_row()
        workflow = _workflow(id=run.workflow_id)
        service = WorkflowExecutionService(MagicMock())
        with (
            patch(f"{FACADE_PATH}.workflow_run_repo.get_run", new=AsyncMock(return_value=run)),
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
        ):
            result = await service.get(_ctx(), run.id)
        assert result.id == run.id

    @pytest.mark.security
    @pytest.mark.parametrize(
        ("role", "in_project", "own", "project_found", "may_view", "readable"),
        [
            (OrgRoleName.MEMBER, False, True, False, False, True),
            (OrgRoleName.MEMBER, False, False, False, False, False),
            (OrgRoleName.MEMBER, True, False, True, True, True),
            (OrgRoleName.MEMBER, True, True, True, False, False),
            (OrgRoleName.MEMBER, True, True, False, False, False),
            (OrgRoleName.BUILDER, False, False, False, False, True),
            (OrgRoleName.OPERATOR, True, False, True, False, True),
        ],
    )
    async def test_a_tasks_run_is_read_as_its_task_is(
        self,
        role: OrgRoleName,
        in_project: bool,
        own: bool,
        project_found: bool,
        may_view: bool,
        readable: bool,
    ) -> None:
        ctx = _ctx(role.value)
        run = _run_row(
            for_app_task=True,
            project_id=uuid.uuid4() if in_project else None,
            execution_principal_user_id=ctx.user_id if own else uuid.uuid4(),
        )
        workflow = _workflow(id=run.workflow_id)
        service = WorkflowExecutionService(MagicMock())
        with (
            patch(f"{FACADE_PATH}.workflow_run_repo.get_run", new=AsyncMock(return_value=run)),
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                "app.services.access.project_repo.get",
                new=AsyncMock(return_value=MagicMock() if project_found else None),
            ),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(
                    side_effect=lambda *args: SimpleNamespace(
                        allowed=may_view if type(args[-1]).__name__ == "ProjectTarget" else True
                    )
                ),
            ),
        ):
            if readable:
                assert (await service.get(ctx, run.id)).id == run.id
            else:
                with pytest.raises(WorkflowRunNotFoundError):
                    await service.get(ctx, run.id)

    @pytest.mark.security
    @pytest.mark.parametrize(
        ("principal_reads", "producer_exists", "api_key"),
        [(True, True, False), (False, True, False), (True, False, False), (True, True, True)],
    )
    async def test_imported_raw_files_keep_their_source_tasks_access(
        self, principal_reads: bool, producer_exists: bool, api_key: bool
    ) -> None:
        ctx = _ctx(OrgRoleName.MEMBER.value)
        if api_key:
            ctx = replace(ctx, api_key_id=uuid.uuid4())
        importer = _run_row(public_origin=True)
        producer = _run_row(
            for_app_task=True,
            public_origin=False,
            project_id=None,
            execution_principal_user_id=ctx.user_id if principal_reads else uuid.uuid4(),
        )
        file = WorkflowFile(id=uuid.uuid4(), workflow_run_id=producer.id)
        service = WorkflowExecutionService(MagicMock())
        with (
            patch(
                f"{FACADE_PATH}.workflow_run_repo.get_run",
                new=AsyncMock(side_effect=[importer, producer if producer_exists else None]),
            ),
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=_workflow())),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            patch(
                f"{FACADE_PATH}.workflow_file_repo.get_for_run", new=AsyncMock(return_value=file)
            ),
        ):
            if principal_reads and producer_exists and (not api_key):
                assert await service.run_file(ctx, importer.id, file.id) is file
            else:
                with pytest.raises(NotFoundError, match="File not found"):
                    await service.run_file(ctx, importer.id, file.id)

    @pytest.mark.security
    @pytest.mark.parametrize(
        ("mode", "may_edit", "may_run", "starter", "expected"),
        [
            (WorkflowRunMode.REAL, False, True, True, True),
            (WorkflowRunMode.REAL, True, False, False, True),
            (WorkflowRunMode.REAL, False, True, False, False),
            (WorkflowRunMode.REAL, False, False, True, False),
            (WorkflowRunMode.TEST, False, True, True, False),
            (WorkflowRunMode.TEST, True, False, False, True),
        ],
    )
    async def test_it_says_whether_this_caller_may_cancel_and_resolve(
        self, mode, may_edit, may_run, starter, expected
    ):
        ctx = _ctx()
        run = _run_row(
            mode=mode.value, execution_principal_user_id=ctx.user_id if starter else uuid.uuid4()
        )
        workflow = _workflow(id=run.workflow_id)
        service = WorkflowExecutionService(MagicMock())

        async def _authorize(principal: object, action: object, target: object) -> SimpleNamespace:
            from app.services.authz import Action

            allowed = {Action.WORKFLOWS_EDIT: may_edit, Action.WORKFLOWS_RUN: may_run}.get(
                action, True
            )
            return SimpleNamespace(allowed=allowed)

        with (
            patch(f"{FACADE_PATH}.workflow_run_repo.get_run", new=AsyncMock(return_value=run)),
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(side_effect=_authorize),
            ),
        ):
            result = await service.get(ctx, run.id)
        assert result.can_cancel is expected


def _project_ids(ids: list | None = None) -> AsyncMock:
    result = MagicMock()
    result.scalars.return_value.all.return_value = ids or []
    return AsyncMock(return_value=result)


class TestList:
    @pytest.mark.parametrize("scoped", [False, True])
    @pytest.mark.parametrize(
        ("role", "expected"),
        [
            (OrgRoleName.OWNER, [True, True, False]),
            (OrgRoleName.MEMBER, [True, False, False]),
            (OrgRoleName.VIEWER, [False, False, False]),
        ],
    )
    async def test_live_rows_report_who_may_cancel(
        self, scoped: bool, role: OrgRoleName, expected: list[bool]
    ):
        ctx = _ctx(role.value)
        workflow = _workflow(visibility=Visibility.ORG.value)
        rows = [
            _run_row(workflow_id=workflow.id, execution_principal_user_id=ctx.user_id),
            _run_row(workflow_id=workflow.id, execution_principal_user_id=uuid.uuid4()),
            _run_row(
                workflow_id=workflow.id,
                execution_principal_user_id=ctx.user_id,
                status=WorkflowRunStatus.CANCELLED.value,
            ),
        ]

        db = MagicMock()
        db.execute = _project_ids()

        async def _accessible(principal, action, resources):
            from app.services.access import _scope_allows
            from app.services.authz.policies import current_scope

            perm = {
                Action.WORKFLOWS_VIEW: Perm.WORKFLOWS_VIEW,
                Action.WORKFLOWS_EDIT: Perm.WORKFLOWS_EDIT,
                Action.WORKFLOWS_RUN: Perm.WORKFLOWS_RUN,
            }[action]
            scope = current_scope(principal, perm)
            return {
                resource.id
                for resource in resources
                if resource.organization_id == principal.organization_id
                and _scope_allows(scope, resource, principal.subject_id)
            }

        with (
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.workflow_repo.get_by_ids", new=AsyncMock(return_value=[workflow])
            ) as workflows,
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            patch(
                f"{FACADE_PATH}.AuthorizationService.filter_query",
                new=AsyncMock(side_effect=lambda _p, _a, q: q),
            ),
            patch(
                f"{FACADE_PATH}.AuthorizationService.accessible_ids",
                new=AsyncMock(side_effect=_accessible),
            ),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.list_runs_select",
                return_value=object(),
            ),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.page_runs",
                new=AsyncMock(return_value=(rows, 3)),
            ),
        ):
            result = await WorkflowExecutionService(db).list(
                ctx, workflow_id=workflow.id if scoped else None
            )

        assert [row.can_cancel for row in result.items] == expected
        if scoped:
            workflows.assert_not_awaited()
        elif any(expected):
            workflows.assert_awaited_once_with(db, [workflow.id], organization_id=_ORGANIZATION_ID)

    @pytest.mark.security
    async def test_listing_narrowed_to_an_unreachable_workflow_is_not_found(self):
        service = WorkflowExecutionService(MagicMock())
        with (
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=None)),
            pytest.raises(NotFoundError),
        ):
            await service.list(_ctx(), workflow_id=uuid.uuid4())

    async def test_an_unfiltered_list_is_narrowed_to_visible_workflows(self):
        service = WorkflowExecutionService(MagicMock())
        service.db.execute = _project_ids()
        ctx = _ctx(OrgRoleName.MEMBER.value)
        listing = object()
        filtered = object()
        with (
            patch(
                f"{FACADE_PATH}.workflow_run_repo.list_runs_select",
                return_value=listing,
            ) as list_runs_select,
            patch(
                f"{FACADE_PATH}.AuthorizationService.filter_query",
                new=AsyncMock(return_value=filtered),
            ) as filter_query,
            patch(
                f"{FACADE_PATH}.workflow_run_repo.page_runs", new=AsyncMock(return_value=([], 0))
            ) as page_runs,
        ):
            result = await service.list(ctx)
        assert filter_query.await_count == 2
        assert filter_query.await_args_list[0].args[1] is Action.PROJECTS_VIEW
        assert filter_query.await_args_list[1].args[1] is Action.WORKFLOWS_VIEW
        assert list_runs_select.call_args.kwargs["task_reader"] == TaskWorkReader(
            user_id=ctx.user_id, project_ids=[]
        )
        assert page_runs.await_args.args[1] is filtered
        assert result.total == 0

    @pytest.mark.security
    async def test_a_caller_that_is_no_person_reads_no_tasks_runs(self):
        service = WorkflowExecutionService(MagicMock())
        ctx = Principal(
            user_id=None,
            organization_id=_ORGANIZATION_ID,
            active_member_role="member",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            custom_role_id=None,
            role_perms=None,
        )
        listing = object()
        with (
            patch(
                f"{FACADE_PATH}.workflow_run_repo.list_runs_select",
                return_value=listing,
            ) as list_runs_select,
            patch(
                f"{FACADE_PATH}.AuthorizationService.filter_query",
                new=AsyncMock(),
            ) as filter_query,
            patch(
                f"{FACADE_PATH}.workflow_run_repo.page_runs", new=AsyncMock(return_value=([], 0))
            ) as page_runs,
        ):
            await service.list(ctx)
        filter_query.assert_not_awaited()
        assert list_runs_select.call_args.kwargs["task_reader"] == TaskWorkReader()
        assert page_runs.await_args.args[1] is listing

    @pytest.mark.security
    async def test_a_role_reading_every_run_lists_every_tasks_run(self):
        service = WorkflowExecutionService(MagicMock())
        listing = object()
        with (
            patch(
                f"{FACADE_PATH}.workflow_run_repo.list_runs_select",
                return_value=listing,
            ) as list_runs_select,
            patch(
                f"{FACADE_PATH}.AuthorizationService.filter_query",
                new=AsyncMock(side_effect=lambda _p, _a, q: q),
            ) as filter_query,
            patch(
                f"{FACADE_PATH}.workflow_run_repo.page_runs", new=AsyncMock(return_value=([], 0))
            ),
        ):
            await service.list(_ctx(OrgRoleName.BUILDER.value))
        assert all(
            call.args[1] is not Action.PROJECTS_VIEW for call in filter_query.await_args_list
        )
        assert list_runs_select.call_args.kwargs["task_reader"] == TaskWorkReader(every=True)

    async def test_a_role_that_reaches_every_workflow_lists_unfiltered(self):
        service = WorkflowExecutionService(MagicMock())
        listing = object()
        with (
            patch(
                f"{FACADE_PATH}.workflow_run_repo.list_runs_select",
                return_value=listing,
            ),
            patch(
                f"{FACADE_PATH}.AuthorizationService.filter_query",
                new=AsyncMock(side_effect=lambda _p, _a, q: q),
            ) as filter_query,
            patch(
                f"{FACADE_PATH}.workflow_run_repo.page_runs", new=AsyncMock(return_value=([], 0))
            ) as page_runs,
        ):
            await service.list(_ctx())
        assert filter_query.await_args.args[1] is Action.WORKFLOWS_VIEW
        assert page_runs.await_args.args[1] is listing

    async def test_a_workflow_scoped_list_is_authorized_against_that_workflow(self):
        workflow = _workflow()
        service = WorkflowExecutionService(MagicMock())
        listing = object()
        with (
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.list_runs_select",
                return_value=listing,
            ) as list_runs_select,
            patch(
                f"{FACADE_PATH}.AuthorizationService.filter_query",
                new=AsyncMock(),
            ) as filter_query,
            patch(
                f"{FACADE_PATH}.workflow_run_repo.page_runs", new=AsyncMock(return_value=([], 0))
            ) as page_runs,
        ):
            await service.list(_ctx(), workflow_id=workflow.id)
        filter_query.assert_not_awaited()
        assert list_runs_select.call_args.kwargs["workflow_id"] == workflow.id
        assert page_runs.await_args.args[1] is listing


class TestEventsSince:
    async def test_reads_events_after_the_given_cursor(self):
        run = _run_row()
        workflow = _workflow(id=run.workflow_id)
        event_row = MagicMock(
            id=uuid.uuid4(),
            seq=5,
            kind="node_completed",
            node_run_id=None,
            payload={},
            created_at=datetime.now(UTC),
        )
        service = WorkflowExecutionService(MagicMock())
        with (
            patch(f"{FACADE_PATH}.workflow_run_repo.get_run", new=AsyncMock(return_value=run)),
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.list_events_since",
                new=AsyncMock(return_value=[event_row]),
            ),
        ):
            result = await service.events_since(_ctx(), run.id, after="3")
        assert result.items[0].seq == 5
        assert result.next_cursor == "5"

    async def test_no_new_events_carries_the_same_cursor_forward(self):
        run = _run_row()
        workflow = _workflow(id=run.workflow_id)
        service = WorkflowExecutionService(MagicMock())
        with (
            patch(f"{FACADE_PATH}.workflow_run_repo.get_run", new=AsyncMock(return_value=run)),
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.list_events_since", new=AsyncMock(return_value=[])
            ),
        ):
            result = await service.events_since(_ctx(), run.id, after="7")
        assert result.items == []
        assert result.next_cursor == "7"


@pytest.mark.usefixtures("_no_dispatch_trigger")
class TestThePublicOrigin:
    """Whether an outsider is behind a run's chain, stored on its row (D18a(5)).
    Every surface ends in `_admit`, so the flag stored there is the one a run's
    dispatch, its retries and the runs it causes all read.
    """

    @classmethod
    async def _stored(cls, start) -> bool:
        return (await cls._stored_row(start))["public_origin"]

    @staticmethod
    async def _stored_row(start) -> dict[str, object]:
        created = _run_row()
        with (
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=_workflow())),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            patch(
                f"{FACADE_PATH}.workflow_repo.get_version", new=AsyncMock(return_value=_version())
            ),
            patch(f"{FACADE_PATH}.workflow_run_repo.lock_admission", new=AsyncMock()),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.sum_reserved_node_work",
                new=AsyncMock(return_value=0),
            ),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.create_run", new=AsyncMock(return_value=created)
            ) as create_run,
            patch(
                f"{FACADE_PATH}.workflow_run_repo.create_node_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ),
            patch(f"{FACADE_PATH}.dispatch_queue.queue_dispatch", new=AsyncMock()),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.update_run", new=AsyncMock(return_value=created)
            ),
            patch(f"{FACADE_PATH}.events.append", new=AsyncMock()),
        ):
            await start(WorkflowExecutionService(MagicMock()))
        # The row itself too, for what `start` sets on it after it is created.
        return {**create_run.await_args.kwargs, "row": created}

    @pytest.mark.security
    async def test_a_door_run_is_stored_public(self):
        stored = await self._stored(
            lambda service: service.admit_pinned(
                _ctx(),
                _workflow(),
                _version(),
                triggered_by=WorkflowRunTrigger.WEBHOOK,
                run_input={},
            )
        )
        assert stored is True

    @pytest.mark.security
    async def test_a_run_caused_by_a_public_run_is_stored_public(self):
        root = uuid.uuid4()
        stored = await self._stored(
            lambda service: service.admit_pinned(
                _ctx(),
                _workflow(),
                _version(),
                triggered_by=WorkflowRunTrigger.TABLE_CREATED,
                run_input={},
                causation=Causation(
                    root_run_id=root,
                    causation_run_id=root,
                    visited_trigger_ids=[],
                    depth=1,
                    public_origin=True,
                ),
            )
        )
        assert stored is True

    async def test_an_api_run_is_stored_not_public(self):
        stored = await self._stored(lambda service: service.start(_ctx(), uuid.uuid4()))
        assert stored is False

    @pytest.mark.security
    async def test_a_run_started_while_impersonating_is_stored_so(self):
        """A worker runs its nodes long after the request is gone: the row says it."""
        set_impersonator(uuid.uuid4())
        try:
            stored = await self._stored_row(lambda service: service.start(_ctx(), uuid.uuid4()))
        finally:
            set_impersonator(None)
        assert stored["impersonated"] is True

    @pytest.mark.parametrize("asked", [True, False])
    async def test_a_start_says_whether_its_person_is_told_when_it_ends(self, asked: bool):
        stored = await self._stored_row(
            lambda service: service.start(_ctx(), uuid.uuid4(), notify_when_done=asked)
        )

        assert stored["row"].notify_when_done is asked

    async def test_an_ordinary_run_is_stored_not_impersonated(self):
        stored = await self._stored_row(lambda service: service.start(_ctx(), uuid.uuid4()))
        assert stored["impersonated"] is False

    @pytest.mark.security
    async def test_a_run_caused_by_an_impersonated_run_is_stored_impersonated(self):
        root = uuid.uuid4()
        stored = await self._stored_row(
            lambda service: service.admit_pinned(
                _ctx(),
                _workflow(),
                _version(),
                triggered_by=WorkflowRunTrigger.WORKFLOW_CALL,
                run_input={},
                causation=Causation(
                    root_run_id=root,
                    causation_run_id=root,
                    visited_trigger_ids=[],
                    depth=1,
                    impersonated=True,
                ),
            )
        )
        assert stored["impersonated"] is True


class TestTheAppDoor:
    """A page's declared action starts a run through the `app` door (#1976)."""

    @staticmethod
    async def _start(live_trigger: str | None, **kwargs: object):
        workflow = _workflow(live_trigger=live_trigger)
        created = _run_row(workflow_id=workflow.id)
        with (
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            patch(
                f"{FACADE_PATH}.workflow_repo.get_version", new=AsyncMock(return_value=_version())
            ),
            patch(f"{FACADE_PATH}.workflow_run_repo.lock_admission", new=AsyncMock()),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.sum_reserved_node_work",
                new=AsyncMock(return_value=0),
            ),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.create_run", new=AsyncMock(return_value=created)
            ) as create_run,
            patch(
                f"{FACADE_PATH}.workflow_run_repo.create_node_run",
                new=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            ),
            patch(f"{FACADE_PATH}.dispatch_queue.queue_dispatch", new=AsyncMock()),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.update_run", new=AsyncMock(return_value=created)
            ),
            patch(f"{FACADE_PATH}.events.append", new=AsyncMock()),
        ):
            await WorkflowExecutionService(MagicMock()).start(
                _ctx(), workflow.id, triggered_by=WorkflowRunTrigger.APP, **kwargs
            )
        return create_run.await_args.kwargs

    @pytest.mark.parametrize("trigger", ["core.input", "trigger.manual"])
    async def test_it_admits_only_what_a_person_starts_by_hand(self, trigger):
        stored = await self._start(trigger)
        assert stored["triggered_by"] == "app"

    @pytest.mark.security
    @pytest.mark.parametrize(
        "trigger",
        [
            None,
            "trigger.webhook",
            "trigger.schedule",
            "trigger.chat",
            "trigger.form",
            "trigger.workflow_call",
        ],
    )
    async def test_it_refuses_every_other_trigger_and_an_entry_that_is_none(self, trigger):
        with pytest.raises(WorkflowTriggerMismatchError) as refused:
            await self._start(trigger)
        assert refused.value.details["door"] == "app"

    async def test_it_records_the_page_and_version_the_run_came_from(self):
        page = uuid.uuid4()
        stored = await self._start(
            "trigger.manual", source_artifact_id=page, source_version_number=4
        )
        assert (stored["source_artifact_id"], stored["source_version_number"]) == (page, 4)

    async def test_a_start_from_anywhere_else_records_no_page(self):
        stored = await self._start("trigger.manual")
        assert (stored["source_artifact_id"], stored["source_version_number"]) == (None, None)

    @pytest.mark.security
    async def test_an_app_run_is_not_stored_public(self):
        stored = await self._start("trigger.manual")
        assert stored["public_origin"] is False


class TestStopStepAgent:
    def _attempt(self, **overrides):
        values = {
            "attempt_no": 2,
            "status": "in_flight",
            "agent_run_id": uuid.uuid4(),
            "stop_requested_at": None,
        }
        return MagicMock(**(values | overrides))

    async def _call(self, run, *, latest, step="own", locked="same", ctx=None, may_cancel=True):
        """The answer, and what was written: the stop, its event, its audit entry."""
        from contextlib import ExitStack

        found = {
            "own": MagicMock(id=uuid.uuid4(), workflow_run_id=run.id),
            "other": MagicMock(id=uuid.uuid4(), workflow_run_id=uuid.uuid4()),
            None: None,
        }[step]
        self.written = AsyncMock()
        self.event = AsyncMock()
        self.audit = AsyncMock()
        self.lock = AsyncMock(return_value=run if locked == "same" else locked)
        repo = f"{FACADE_PATH}.workflow_run_repo"
        with ExitStack() as stack:
            for item in (
                patch(f"{repo}.get_run", new=AsyncMock(return_value=run)),
                patch(f"{repo}.get_run_for_update", new=self.lock),
                patch(f"{repo}.get_node_run_by_id_for_update", new=AsyncMock(return_value=found)),
                patch(f"{repo}.get_latest_attempt", new=AsyncMock(return_value=latest)),
                patch(f"{repo}.request_attempt_stop", new=self.written),
                patch(f"{FACADE_PATH}.events.append", new=self.event),
                patch(f"{FACADE_PATH}.record_audit", new=self.audit),
                patch(
                    f"{FACADE_PATH}.workflow_repo.get",
                    new=AsyncMock(return_value=_workflow(id=run.workflow_id)),
                ),
                patch(
                    f"{FACADE_PATH}.AuthorizationService.authorize",
                    new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
                ),
                patch(f"{FACADE_PATH}.can_read_workflow_task", new=AsyncMock(return_value=True)),
                patch.object(
                    WorkflowExecutionService, "_may_cancel", AsyncMock(return_value=may_cancel)
                ),
            ):
                stack.enter_context(item)
            return await WorkflowExecutionService(MagicMock()).stop_step_agent(
                ctx or _ctx(), run.id, found.id if found else uuid.uuid4()
            )

    @pytest.mark.parametrize("status", ["running", "failed"])
    async def test_a_stop_is_recorded_once_with_its_event_and_audit_entry(self, status):
        """On a run that ended too: a failed run's other branch may still be running."""
        run = _run_row(status=status)
        latest = self._attempt()
        result = await self._call(run, latest=latest)
        assert result.id == run.id
        assert self.written.await_args.kwargs["attempt"] is latest
        assert self.event.await_args.kwargs["kind"] == "node_stop_requested"
        assert self.audit.await_args.kwargs["action"] == "workflow_run.agent_stop_requested"
        assert self.audit.await_args.kwargs["details"]["agent_run_id"] == str(latest.agent_run_id)

    async def test_asking_again_changes_nothing(self):
        run = _run_row()
        await self._call(run, latest=self._attempt(stop_requested_at=datetime.now(UTC)))
        for write in (self.written, self.event, self.audit):
            write.assert_not_awaited()

    @pytest.mark.parametrize(
        "latest", [None, {"status": "completed"}, {"status": "uncertain"}, {"agent_run_id": None}]
    )
    async def test_a_step_running_no_agent_has_nothing_to_stop(self, latest):
        with pytest.raises(WorkflowStepNotStoppableError):
            await self._call(_run_row(), latest=None if latest is None else self._attempt(**latest))
        self.written.assert_not_awaited()

    @pytest.mark.security
    @pytest.mark.parametrize("step", ["other", None])
    async def test_a_step_of_another_run_is_not_found(self, step):
        with pytest.raises(WorkflowStepNotFoundError):
            await self._call(_run_row(), latest=self._attempt(), step=step)
        self.written.assert_not_awaited()

    @pytest.mark.security
    async def test_who_may_not_cancel_the_run_may_not_stop_its_agent_or_wait_on_its_lock(self):
        with pytest.raises(AuthorizationError):
            await self._call(_run_row(), latest=self._attempt(), may_cancel=False)
        self.lock.assert_not_awaited()

    @pytest.mark.security
    async def test_a_key_does_not_learn_of_a_run_it_cannot_read(self):
        ctx = Principal(
            user_id=uuid.uuid4(),
            organization_id=_ORGANIZATION_ID,
            active_member_role=OrgRoleName.OWNER,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.API_KEY,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            api_key_id=uuid.uuid4(),
        )
        with pytest.raises(WorkflowRunNotFoundError):
            await self._call(_run_row(public_origin=False), latest=self._attempt(), ctx=ctx)
        self.lock.assert_not_awaited()

    async def test_a_run_gone_before_its_lock_is_not_found(self):
        with pytest.raises(WorkflowRunNotFoundError):
            await self._call(_run_row(), latest=self._attempt(), locked=None)


class TestNodeRunRead:
    @pytest.mark.parametrize(
        ("status", "asked", "expected"),
        [("in_flight", True, True), ("in_flight", False, False), ("failed", True, False)],
    )
    def test_a_stop_reads_as_requested_only_until_the_step_settles(self, status, asked, expected):
        row = NodeRun(
            id=uuid.uuid4(),
            node_instance_id=uuid.uuid4(),
            scope_path=[],
            status="running",
            waiting_reason=None,
        )
        attempt = NodeAttempt(
            node_run_id=row.id,
            attempt_no=1,
            status=status,
            retry_guarantee="none",
            cost=Decimal(0),
            stop_requested_at=datetime.now(UTC) if asked else None,
        )
        assert node_run_read(row, [attempt]).stop_requested is expected

    def test_a_step_reports_its_tries_its_spend_and_the_error_it_last_failed_with(self):
        row = NodeRun(
            id=uuid.uuid4(),
            node_instance_id=uuid.uuid4(),
            scope_path=[{"loop_node_id": "l", "index": 2}],
            status="failed",
            waiting_reason=None,
        )

        def attempt(
            no: int, status: str, code: str | None, cost: str, guarantee: str | None = "idempotent"
        ) -> NodeAttempt:
            return NodeAttempt(
                node_run_id=row.id,
                attempt_no=no,
                status=status,
                retry_guarantee=guarantee,
                result={"status": status, "error": {"code": code, "message": "m"}}
                if code
                else None,
                cost=Decimal(cost),
            )

        read = node_run_read(
            row,
            [
                attempt(1, "failed", "FIRST", "0.10"),
                attempt(2, "failed", "LAST", "0.05"),
                attempt(3, "completed", None, "0", guarantee=None),
            ],
        )
        assert read.attempts == 2 and read.cost == pytest.approx(0.15)
        assert read.error == {"code": "LAST", "message": "m"}
        assert node_run_read(row, []).error is None
        parked = NodeAttempt(
            node_run_id=row.id,
            attempt_no=1,
            status="completed",
            retry_guarantee="idempotent",
            result={"status": "waiting", "reason": "external_event", "resume_token": "t"},
            cost=Decimal(0),
        )
        woken = NodeAttempt(
            node_run_id=row.id,
            attempt_no=2,
            status="completed",
            retry_guarantee="idempotent",
            result={"status": "completed", "output": {"run_id": "r"}},
            cost=Decimal(0),
        )
        assert node_run_read(row, [parked, woken]).attempts == 1

    @pytest.mark.parametrize(("status", "shown"), [("waiting", True), ("succeeded", False)])
    def test_a_parked_agent_step_names_the_run_it_waits_on_while_it_waits(self, status, shown):
        """The run view lists that run's pending calls beside the step (#3938)."""
        agent_run_id = uuid.uuid4()
        row = NodeRun(
            id=uuid.uuid4(),
            node_instance_id=uuid.uuid4(),
            scope_path=[],
            status=status,
            waiting_reason="approval" if status == "waiting" else None,
            waiting_agent_run_id=agent_run_id,
        )
        assert node_run_read(row, []).waiting_agent_run_id == (agent_run_id if shown else None)

    def test_a_step_a_stored_output_stood_in_for_says_so_from_its_first_poll(self):
        row = NodeRun(
            id=uuid.uuid4(),
            node_instance_id=uuid.uuid4(),
            scope_path=[],
            status="running",
            waiting_reason=None,
        )

        def attempt(no: int, stand_in: str | None) -> NodeAttempt:
            return NodeAttempt(
                node_run_id=row.id,
                attempt_no=no,
                status="in_flight",
                retry_guarantee="idempotent",
                stand_in=stand_in,
                cost=Decimal(0),
            )

        assert node_run_read(row, [attempt(1, "reused")]).stand_in == "reused"
        assert node_run_read(row, [attempt(1, "pinned")]).stand_in == "pinned"
        assert node_run_read(row, [attempt(1, None)]).stand_in is None
        assert node_run_read(row, []).stand_in is None
        # A try that really ran after a stand-in is the step's latest word.
        assert node_run_read(row, [attempt(1, "reused"), attempt(2, None)]).stand_in is None

    def test_the_agent_run_of_a_step_is_the_latest_one_any_try_linked(self):
        """Parked tries are not tries, but their agent run is the step's still."""
        row = NodeRun(
            id=uuid.uuid4(),
            node_instance_id=uuid.uuid4(),
            scope_path=[],
            status="succeeded",
            waiting_reason=None,
        )
        first, second = uuid.uuid4(), uuid.uuid4()

        def attempt(no: int, agent_run_id: uuid.UUID | None, parked: bool = False) -> NodeAttempt:
            return NodeAttempt(
                node_run_id=row.id,
                attempt_no=no,
                status="completed",
                retry_guarantee="idempotent",
                result={"status": "waiting"} if parked else {"status": "completed"},
                agent_run_id=agent_run_id,
                cost=Decimal(0),
            )

        assert node_run_read(row, []).agent_run_id is None
        assert node_run_read(row, [attempt(1, None)]).agent_run_id is None
        assert node_run_read(row, [attempt(1, first, parked=True)]).agent_run_id == first
        assert (
            node_run_read(
                row, [attempt(1, first), attempt(2, second), attempt(3, None)]
            ).agent_run_id
            == second
        )

    def test_a_step_needing_attention_shows_its_last_tries_status_and_a_late_output(self):
        row = NodeRun(
            id=uuid.uuid4(),
            node_instance_id=uuid.uuid4(),
            scope_path=[],
            status="needs_attention",
            waiting_reason=None,
        )
        uncertain = NodeAttempt(
            node_run_id=row.id,
            attempt_no=1,
            status="uncertain",
            retry_guarantee="none",
            result={"status": "uncertain", "detail": "unsure"},
            late_result={"status": "completed", "output": {"sent": True}},
            cost=Decimal(0),
        )
        read = node_run_read(row, [uncertain])
        assert read.last_attempt_status == "uncertain"
        assert read.late_output == {"sent": True}
        assert node_run_read(row, []).last_attempt_status is None
        assert node_run_read(row, []).late_output is None
        uncertain.late_result = None
        assert node_run_read(row, [uncertain]).late_output is None


@pytest.mark.security
@pytest.mark.parametrize("parent_state", ["missing", "step_missing", "foreign", "cancelled"])
async def test_call_admission_refuses_a_parent_that_disappeared_or_stopped(parent_state):
    service = WorkflowExecutionService(MagicMock())
    parent = _run_row(status="cancelled" if parent_state == "cancelled" else "running")
    if parent_state == "foreign":
        parent.organization_id = uuid.uuid4()
    error = (
        WorkflowRunAlreadyTerminalError if parent_state == "cancelled" else WorkflowNotRunnableError
    )
    with (
        patch(
            f"{FACADE_PATH}.workflow_run_repo.get_node_run_by_id",
            new=AsyncMock(
                return_value=None
                if parent_state == "step_missing"
                else MagicMock(workflow_run_id=parent.id)
            ),
        ),
        patch(
            f"{FACADE_PATH}.workflow_run_repo.get_run_by_id_for_update",
            new=AsyncMock(return_value=None if parent_state == "missing" else parent),
        ),
        patch.object(service, "_admit", new=AsyncMock()) as admit,
        pytest.raises(error),
    ):
        await service.admit_call(
            _ctx(),
            _workflow(),
            _version(),
            run_input={},
            parent_node_run_id=uuid.uuid4(),
            causation=Causation(
                root_run_id=uuid.uuid4(),
                causation_run_id=parent.id,
                visited_trigger_ids=[],
                depth=1,
            ),
        )
    admit.assert_not_awaited()


@pytest.mark.parametrize("hold", [None, Decimal("0")])
@pytest.mark.security
async def test_call_admission_with_nothing_free_waits_instead_of_admitting_without_budget(hold):
    """No try of the calling step to move a hold from (or one holding nothing): refused."""
    service = WorkflowExecutionService(MagicMock())
    parent = _run_row(budget_limit=Decimal("1"))
    attempt = None if hold is None else MagicMock(status="in_flight", reserved_usd=hold)
    with (
        patch(
            f"{FACADE_PATH}.workflow_run_repo.get_node_run_by_id",
            new=AsyncMock(return_value=MagicMock(workflow_run_id=parent.id)),
        ),
        patch(
            f"{FACADE_PATH}.workflow_run_repo.get_run_by_id_for_update",
            new=AsyncMock(return_value=parent),
        ),
        patch(f"{FACADE_PATH}.budget.unreserved", new=AsyncMock(return_value=Decimal("0"))),
        patch(
            f"{FACADE_PATH}.workflow_run_repo.get_latest_attempt",
            new=AsyncMock(return_value=attempt),
        ),
        patch.object(service, "_admit", new=AsyncMock()) as admit,
        pytest.raises(WorkflowBudgetHeldError),
    ):
        await service.admit_call(
            _ctx(),
            _workflow(),
            _version(),
            run_input={},
            parent_node_run_id=uuid.uuid4(),
            causation=Causation(
                root_run_id=uuid.uuid4(),
                causation_run_id=parent.id,
                visited_trigger_ids=[],
                depth=1,
            ),
        )
    admit.assert_not_awaited()


@pytest.mark.security
@pytest.mark.parametrize(
    "payload",
    [
        {"value": "\x00"},
        {"nested": [{"\x00key": "value"}]},
        {"value": "\ud800"},
        {"value": float("nan")},
        {"value": float("inf")},
        {"value": object()},
    ],
)
def test_input_rejects_values_postgres_jsonb_cannot_store(payload):
    from app.services.workflow_execution.facade import _checked_input

    with pytest.raises(WorkflowRunInputInvalidError) as refused:
        _checked_input(payload)
    assert refused.value.status_code == 422
    assert [(p["field"], p["type"]) for p in refused.value.details["problems"]] == [
        ("input", "json_invalid")
    ]


def test_input_accepts_literal_escape_text_and_multilingual_strings():
    from app.services.workflow_execution.facade import _checked_input

    payload = {"value": "literal \\u0000 and 日本語", "tuple": (True, 42)}
    assert _checked_input(payload) == payload


@pytest.mark.parametrize(
    ("path", "kind", "expected"),
    [
        ("items.0.name", "minLength", "items.0.name"),
        ("", "type", ""),
        ("input", "required", "input"),
        ("$", "type", "$"),
        ("input", "json_invalid", ""),
    ],
)
@pytest.mark.parametrize("root", ["input", "values"])
def test_input_errors_expose_shared_field_paths_and_preserve_legacy_problems(
    path: str, kind: str, expected: str, root: str
) -> None:
    problems = [{"field": path, "message": "Use the declared type", "type": kind}]
    refusal = WorkflowRunInputInvalidError(problems=problems, root=root)
    assert refusal.details == {
        "fields": [
            {"field": ".".join(filter(None, (root, expected))), "message": "Use the declared type"}
        ],
        "problems": problems,
    }


async def test_a_child_workflow_rejects_nested_input_before_admitting_a_run() -> None:
    entry = NodeInstance(
        id=uuid.uuid4(),
        definition_id="trigger.workflow_call",
        definition_version=1,
        config={
            "input_schema": {
                "properties": {
                    "items": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {"name": {"type": "string", "minLength": 2}},
                            "required": ["name"],
                        },
                    }
                },
                "required": ["items"],
            }
        },
        layout=NodePosition(x=0, y=0),
    )
    graph = WorkflowGraph(entry_node_id=entry.id, nodes=(entry,))
    workflow = _workflow(live_trigger="trigger.workflow_call")
    version = _version(graph=graph.model_dump(mode="json"))
    causation = Causation(
        root_run_id=uuid.uuid4(), causation_run_id=uuid.uuid4(), visited_trigger_ids=[], depth=1
    )
    with (
        patch(f"{FACADE_PATH}.workflow_run_repo.create_run", new=AsyncMock()) as create_run,
        pytest.raises(WorkflowRunInputInvalidError) as refused,
    ):
        await WorkflowExecutionService(MagicMock()).admit_call(
            _ctx(),
            workflow,
            version,
            run_input={"items": [{"name": "X"}]},
            causation=causation,
            parent_node_run_id=uuid.uuid4(),
        )
    assert refused.value.details["problems"] == [
        {
            "field": "items.0.name",
            "message": "Must contain at least 2 characters",
            "type": "minLength",
        }
    ]
    create_run.assert_not_awaited()


@pytest.mark.parametrize("disabled", [False, True])
async def test_resource_records_exclude_switched_off_binding_targets(disabled: bool) -> None:
    from app.db.models.workflow_run import WorkflowRun

    entry = NodeInstance(
        id=uuid.uuid4(),
        definition_id="core.input",
        definition_version=1,
        layout=NodePosition(x=0, y=0),
    )
    target = entry.model_copy(
        update={"id": uuid.uuid4(), "definition_id": "debug.echo", "disabled": disabled}
    )
    file_ref = FileRef(file_id=uuid.uuid4(), content_type="text/plain", byte_size=1)
    table_ref = TableIORef(table_id=uuid.uuid4(), schema_version=1)
    graph = WorkflowGraph(
        entry_node_id=entry.id,
        nodes=(entry, target),
        bindings=(
            Binding(target_node_id=target.id, target_field="file", source=file_ref),
            Binding(target_node_id=target.id, target_field="table", source=table_ref),
        ),
    )
    run = WorkflowRun(id=uuid.uuid4(), organization_id=uuid.uuid4())
    service = WorkflowExecutionService(AsyncMock())
    with patch(f"{FACADE_PATH}.workflow_run_repo.create_resource_ref", new=AsyncMock()) as record:
        await service._record_resource_refs(run, graph)
    assert record.await_count == (0 if disabled else 2)
    if not disabled:
        assert {call.kwargs["kind"] for call in record.await_args_list} == {"file", "table"}


class TestNotifyWhenDone:
    """#3959 review: an agent that stops waiting on its run leaves its person told."""

    async def test_only_a_person_has_a_run_to_be_told_about(self):
        ctx = Principal(
            user_id=None,
            organization_id=_ORGANIZATION_ID,
            active_member_role="member",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            custom_role_id=None,
            role_perms=None,
        )
        with patch(
            f"{FACADE_PATH}.workflow_run_repo.notify_principal_when_done", new=AsyncMock()
        ) as mark:
            told = await WorkflowExecutionService(MagicMock()).notify_when_done(ctx, uuid.uuid4())
        assert told is False
        mark.assert_not_awaited()

    async def test_the_run_is_marked_for_the_caller_in_their_organization(self):
        ctx, run_id = _ctx(), uuid.uuid4()
        service = WorkflowExecutionService(MagicMock())
        with patch(
            f"{FACADE_PATH}.workflow_run_repo.notify_principal_when_done",
            new=AsyncMock(return_value=True),
        ) as mark:
            assert await service.notify_when_done(ctx, run_id) is True
        mark.assert_awaited_once_with(
            service.db, run_id=run_id, organization_id=ctx.organization_id, user_id=ctx.user_id
        )


class TestTellingThePersonWhenARunEnds:
    """The ending path hears the mark: the person is told once the run is over."""

    @staticmethod
    def _ended(*, notify: bool) -> MagicMock:
        run = _run_row(status=WorkflowRunStatus.SUCCEEDED.value)
        run.notify_when_done = notify
        run.parent_node_run_id = None
        run.app_task_id = None
        run.reply_conversation_id = None
        return run

    @pytest.mark.parametrize("notify", [True, False])
    async def test_a_marked_run_tells_its_person_with_the_workflows_name(self, notify: bool):
        from app.services.workflow_execution import delivery

        run = self._ended(notify=notify)
        told = AsyncMock()
        with (
            patch.object(
                delivery.workflow_repo, "get", new=AsyncMock(return_value=MagicMock(name="w"))
            ) as get,
            patch("app.services.notifications.NotificationService.workflow_finished", new=told),
        ):
            get.return_value.name = "Invoices"
            await delivery.deliver_result(MagicMock(), run=run)

        if notify:
            told.assert_awaited_once_with(run, workflow_name="Invoices")
        else:
            told.assert_not_awaited()

    async def test_a_workflow_gone_since_is_still_told_by_kind(self):
        from app.services.workflow_execution import delivery

        run = self._ended(notify=True)
        told = AsyncMock()
        with (
            patch.object(delivery.workflow_repo, "get", new=AsyncMock(return_value=None)),
            patch("app.services.notifications.NotificationService.workflow_finished", new=told),
        ):
            await delivery.deliver_result(MagicMock(), run=run)

        told.assert_awaited_once_with(run, workflow_name="A workflow")
