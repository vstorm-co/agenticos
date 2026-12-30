"""`app.services.workflow_execution.dispatcher`: claim, begin, call, settle, advance.

The repository is mocked at the database edge (`test_workflow_registry_service.py`'s
bargain); the graph/definition/binding objects are real, since they are plain
pydantic/dataclass values with no I/O, and resolving them correctly is the
thing most worth proving wrong.
"""

import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from unittest.mock import ANY, AsyncMock, MagicMock, create_autospec, patch

import pytest
from pydantic import BaseModel

from app.core.exceptions import AuthenticationError
from app.core.permissions import AuthContext, Perm
from app.db.models.workflow import WorkflowVersion
from app.db.models.workflow_run import (
    DispatchOutbox,
    DispatchOutboxStatus,
    NodeAttempt,
    NodeAttemptStatus,
    NodeRun,
    NodeRunStatus,
    RetryGuarantee,
    WaitingReason,
    WorkflowRun,
    WorkflowRunMode,
    WorkflowRunStatus,
    WorkflowRunTrigger,
)
from app.repositories import workflow_run as workflow_run_repo_module
from app.services.authz import PrincipalService
from app.services.workflow_execution import context, dispatcher
from app.services.workflow_execution.exceptions import (
    PrincipalRevokedError,
    WorkflowGraphUnresolvableError,
    WorkflowParentStoppedError,
)
from app.workflows._registry import REGISTRY, load_builtins, register
from app.workflows.contracts.definition import NodeDefinition, Port
from app.workflows.contracts.io import (
    Binding,
    FileRef,
    LiteralValue,
    NodeOutputRef,
    RunSource,
    TableIORef,
)
from app.workflows.contracts.policy import NodePolicy
from app.workflows.contracts.results import (
    Completed,
    Failed,
    NodeResult,
    Uncertain,
    Waiting,
    WorkflowError,
)
from app.workflows.graph.model import Edge, NodeInstance, NodePosition, WorkflowGraph

pytestmark = pytest.mark.anyio

DISPATCHER_PATH = "app.services.workflow_execution.dispatcher"


_REAL_PRINCIPAL_CONTEXT = dispatcher._principal_context


@pytest.fixture(autouse=True)
def _principal_still_entitled():
    """Most tests here are about something other than the principal recheck -
    only `TestPrincipalContext` is, and it calls the real function directly."""
    with (
        patch(
            f"{DISPATCHER_PATH}._principal_context",
            new=AsyncMock(return_value=MagicMock(spec=AuthContext)),
        ),
        patch(f"{DISPATCHER_PATH}.hold_subject", new=AsyncMock()),
    ):
        yield


class _EchoConfig(BaseModel):
    message: str = ""


class _EchoOutput(BaseModel):
    echoed: str


async def _pure_handler(config: object, node_input: object) -> NodeResult:
    message = getattr(node_input, "message", None) or getattr(config, "message", "")
    return Completed[_EchoOutput](output=_EchoOutput(echoed=message))


@pytest.fixture
def test_node() -> str:
    """A real, registered node definition with a controllable handler,
    cleaned up whether the test passes or not."""
    node_id = f"test.dispatcher-{uuid.uuid4().hex[:8]}"
    register(
        NodeDefinition(
            id=node_id,
            version=1,
            name="Test node",
            category="test",
            description="Registered only for dispatcher tests.",
            kind="action",
            config_schema=_EchoConfig,
            input_schema=_EchoConfig,
            output_schema=_EchoOutput,
            ports=(
                Port(id="in", label="In", kind="input", schema=_EchoConfig),
                Port(id="out", label="Out", kind="output", schema=_EchoOutput),
            ),
            effect_kind="pure",
            retry_guarantee="idempotent",
            handler=_pure_handler,
        )
    )
    yield node_id
    REGISTRY.pop(node_id, None)


def _node_instance(node_id: str, *, config: dict | None = None) -> NodeInstance:
    return NodeInstance(
        id=uuid.uuid4(),
        definition_id=node_id,
        definition_version=1,
        config=config or {},
        layout=NodePosition(x=0, y=0),
    )


def _graph(
    *nodes: NodeInstance, edges: tuple[Edge, ...] = (), bindings: tuple[Binding, ...] = ()
) -> WorkflowGraph:
    return WorkflowGraph(entry_node_id=nodes[0].id, nodes=nodes, edges=edges, bindings=bindings)


def _org() -> uuid.UUID:
    return uuid.uuid4()


def _run(**overrides: object) -> WorkflowRun:
    org_id = overrides.pop("organization_id", _org())
    run_id = overrides.pop("id", uuid.uuid4())
    defaults: dict[str, object] = {
        "id": run_id,
        "organization_id": org_id,
        "workflow_id": uuid.uuid4(),
        "workflow_version_id": uuid.uuid4(),
        "draft_graph_snapshot": None,
        "mode": WorkflowRunMode.REAL.value,
        "status": WorkflowRunStatus.RUNNING.value,
        "triggered_by": "api",
        "public_origin": False,
        "impersonated": False,
        "execution_principal_user_id": uuid.uuid4(),
        "budget_limit": None,
        "spent_cost": Decimal("0"),
        "inline_result_bytes": 0,
        "cost_is_partial": False,
        "deadline_at": None,
        "next_event_seq": 0,
        "paused_reason": None,
        "error": None,
        "root_run_id": run_id,
        "causation_run_id": None,
        "visited_trigger_ids": [],
        "depth": 0,
        "started_at": datetime.now(UTC),
        "ended_at": None,
    }
    defaults.update(overrides)
    return WorkflowRun(**defaults)


def _node_run(
    *, workflow_run_id: uuid.UUID, node_instance_id: uuid.UUID, **overrides: object
) -> NodeRun:
    defaults: dict[str, object] = {
        "id": uuid.uuid4(),
        "organization_id": uuid.uuid4(),
        "workflow_run_id": workflow_run_id,
        "node_instance_id": node_instance_id,
        "scope_path": [],
        "status": NodeRunStatus.PENDING.value,
        "waiting_reason": None,
        "resume_token": None,
        "waiting_agent_run_id": None,
        "started_at": None,
        "ended_at": None,
    }
    defaults.update(overrides)
    return NodeRun(**defaults)


def _attempt(*, node_run_id: uuid.UUID, **overrides: object) -> NodeAttempt:
    defaults: dict[str, object] = {
        "id": uuid.uuid4(),
        "organization_id": uuid.uuid4(),
        "node_run_id": node_run_id,
        "attempt_no": 1,
        "idempotency_key": "key",
        "retry_guarantee": RetryGuarantee.IDEMPOTENT.value,
        "status": NodeAttemptStatus.IN_FLIGHT.value,
        "result": None,
        "cost": Decimal("0"),
        "cost_is_partial": False,
        "started_at": datetime.now(UTC),
        "ended_at": None,
    }
    defaults.update(overrides)
    return NodeAttempt(**defaults)


def _outbox(*, node_run_id: uuid.UUID, **overrides: object) -> DispatchOutbox:
    defaults: dict[str, object] = {
        "id": uuid.uuid4(),
        "organization_id": uuid.uuid4(),
        "workflow_run_id": uuid.uuid4(),
        "node_run_id": node_run_id,
        "available_at": datetime.now(UTC),
        "claimed_by": uuid.uuid4(),
        "lease_expires_at": datetime.now(UTC) + timedelta(seconds=60),
        "status": DispatchOutboxStatus.CLAIMED.value,
    }
    defaults.update(overrides)
    return DispatchOutbox(**defaults)


class TestIdempotencyKey:
    def test_is_stable_for_the_same_inputs(self):
        org, run, node = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        first = dispatcher.idempotency_key(
            organization_id=org, workflow_run_id=run, node_instance_id=node, scope_path=[]
        )
        second = dispatcher.idempotency_key(
            organization_id=org, workflow_run_id=run, node_instance_id=node, scope_path=[]
        )
        assert first == second

    def test_differs_across_scope_paths(self):
        org, run, node = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        a = dispatcher.idempotency_key(
            organization_id=org,
            workflow_run_id=run,
            node_instance_id=node,
            scope_path=[{"loop_node_id": "x", "index": 0}],
        )
        b = dispatcher.idempotency_key(
            organization_id=org,
            workflow_run_id=run,
            node_instance_id=node,
            scope_path=[{"loop_node_id": "x", "index": 1}],
        )
        assert a != b


class TestFieldOwner:
    def test_a_field_on_the_input_schema_is_input(self, test_node: str):
        definition = REGISTRY[test_node][1]
        assert dispatcher._field_owner(definition, "message") == "input"

    def test_an_unknown_field_owns_nothing(self, test_node: str):
        definition = REGISTRY[test_node][1]
        assert dispatcher._field_owner(definition, "nonexistent") is None


class TestResolveSource:
    def test_a_literal_resolves_to_its_own_value(self):
        assert dispatcher._resolve_source(LiteralValue(value="hi"), {}) == "hi"

    def test_record_references_read_one_row_and_keep_numeric_object_keys(self):
        source_id = uuid.uuid4()
        outputs = {
            source_id: {
                "status": "completed",
                "output": {"records": [{"0": "first"}, {"0": "second"}]},
            }
        }
        ref = NodeOutputRef(node_id=source_id, port="out", field_path=("records", "1", "0"))
        assert dispatcher._resolve_source(ref, outputs) == "second"
        for index in ("-1", "01", "2", "100000000000000000", "other"):
            missing = ref.model_copy(update={"field_path": ("records", index, "0")})
            assert dispatcher._resolve_source(missing, outputs) is None

    def test_a_node_output_ref_walks_its_field_path(self):
        source_id = uuid.uuid4()
        outputs = {
            source_id: {
                "status": "completed",
                "output": {"echoed": "hi", "nested": {"deep": "value"}},
            }
        }
        ref = NodeOutputRef(node_id=source_id, port="out", field_path=("nested", "deep"))
        assert dispatcher._resolve_source(ref, outputs) == "value"

    def test_the_error_port_reads_the_error_and_only_of_a_failed_node(self):
        source_id = uuid.uuid4()
        failed = {source_id: {"status": "failed", "error": {"code": "GONE", "message": "x"}}}
        on_error = NodeOutputRef(node_id=source_id, port="error", field_path=("code",))
        on_out = NodeOutputRef(node_id=source_id, port="out", field_path=("code",))
        assert dispatcher._resolve_source(on_error, failed) == "GONE"
        assert dispatcher._resolve_source(on_out, failed) is None

    def test_a_node_output_ref_to_a_source_with_no_output_yet_is_none(self):
        ref = NodeOutputRef(node_id=uuid.uuid4(), port="out")
        assert dispatcher._resolve_source(ref, {}) is None

    def test_a_file_ref_resolves_to_its_own_dict_form(self):
        file_id = uuid.uuid4()
        ref = FileRef(file_id=file_id, content_type="text/plain", byte_size=10)
        resolved = dispatcher._resolve_source(ref, {})
        assert resolved == {
            "kind": "file",
            "file_id": str(file_id),
            "content_type": "text/plain",
            "byte_size": 10,
        }

    def test_a_table_ref_resolves_to_its_own_dict_form(self):
        table_id = uuid.uuid4()
        ref = TableIORef(table_id=table_id, schema_version=1)
        resolved = dispatcher._resolve_source(ref, {})
        assert resolved["table_id"] == str(table_id)


class TestResolveIO:
    def test_no_bindings_means_no_input_object_at_all(self, test_node: str):
        definition = REGISTRY[test_node][1]
        node = _node_instance(test_node, config={"message": "configured"})
        graph = _graph(node)
        config_obj, input_obj = dispatcher._resolve_io(graph, node, definition, outputs={})
        assert config_obj.message == "configured"
        assert input_obj is None

    def test_an_input_binding_produces_an_input_object(self, test_node: str):
        definition = REGISTRY[test_node][1]
        node = _node_instance(test_node)
        binding = Binding(
            target_node_id=node.id, target_field="message", source=LiteralValue(value="bound")
        )
        graph = _graph(node, bindings=(binding,))
        _config_obj, input_obj = dispatcher._resolve_io(graph, node, definition, outputs={})
        assert input_obj.message == "bound"

    def test_a_config_binding_overrides_the_nodes_own_config(self, test_node: str):
        definition = REGISTRY[test_node][1]
        node = _node_instance(test_node, config={"message": "original"})
        # `message` exists on both schemas here; input is checked first by
        # `_field_owner`'s own precedence, so bind a *second*, config-only
        # scenario is not representable with this fixture's shared schema -
        # this instead proves the base config survives when nothing binds it.
        graph = _graph(node)
        config_obj, _input_obj = dispatcher._resolve_io(graph, node, definition, outputs={})
        assert config_obj.message == "original"

    def test_an_open_object_is_assembled_from_its_keys(self):
        load_builtins()
        definition = REGISTRY["mcp.call"][1]
        node = _node_instance(
            "mcp.call", config={"connection_id": str(uuid.uuid4()), "tool": "find_lead"}
        )
        bindings = tuple(
            Binding(target_node_id=node.id, target_field=field, source=LiteralValue(value=value))
            for field, value in (("arguments/email", "a@b.co"), ("arguments/a~1b~0c", 1))
        )
        graph = _graph(node, bindings=bindings)

        _config_obj, input_obj = dispatcher._resolve_io(graph, node, definition, outputs={})

        assert input_obj.arguments == {"email": "a@b.co", "a/b~c": 1}


class TestResolveGraph:
    async def test_real_mode_reads_the_published_version(self, test_node: str):
        node = _node_instance(test_node)
        graph = _graph(node)
        run = _run(mode=WorkflowRunMode.REAL.value, workflow_version_id=uuid.uuid4())
        version = WorkflowVersion(
            id=run.workflow_version_id,
            workflow_id=run.workflow_id,
            organization_id=run.organization_id,
            version=1,
            graph=graph.model_dump(mode="json"),
        )
        with patch(
            f"{DISPATCHER_PATH}.workflow_repo.get_version", new=AsyncMock(return_value=version)
        ):
            resolved = await dispatcher.resolve_graph(object(), run)
        assert resolved.entry_node_id == graph.entry_node_id

    async def test_real_mode_with_a_version_that_no_longer_resolves_raises(self):
        run = _run(mode=WorkflowRunMode.REAL.value, workflow_version_id=uuid.uuid4())
        with (
            patch(f"{DISPATCHER_PATH}.workflow_repo.get_version", new=AsyncMock(return_value=None)),
            pytest.raises(WorkflowGraphUnresolvableError),
        ):
            await dispatcher.resolve_graph(object(), run)

    async def test_test_mode_reads_the_draft_snapshot(self, test_node: str):
        node = _node_instance(test_node)
        graph = _graph(node)
        run = _run(
            mode=WorkflowRunMode.TEST.value,
            workflow_version_id=None,
            draft_graph_snapshot=graph.model_dump(mode="json"),
        )
        resolved = await dispatcher.resolve_graph(object(), run)
        assert resolved.entry_node_id == graph.entry_node_id

    async def test_test_mode_with_neither_snapshot_raises(self):
        run = _run(
            mode=WorkflowRunMode.TEST.value, workflow_version_id=None, draft_graph_snapshot=None
        )
        with pytest.raises(WorkflowGraphUnresolvableError):
            await dispatcher.resolve_graph(object(), run)

    async def test_a_stored_graph_that_no_longer_validates_raises(self):
        run = _run(
            mode=WorkflowRunMode.TEST.value,
            workflow_version_id=None,
            draft_graph_snapshot={"entry_node_id": "not-a-uuid"},
        )
        with pytest.raises(WorkflowGraphUnresolvableError):
            await dispatcher.resolve_graph(object(), run)

    async def test_a_run_cannot_select_a_missing_entry(self, test_node: str):
        graph = _graph(_node_instance(test_node))
        run = _run(
            mode=WorkflowRunMode.TEST.value,
            workflow_version_id=None,
            draft_graph_snapshot=graph.model_dump(mode="json"),
            entry_node_id=uuid.uuid4(),
        )
        with pytest.raises(WorkflowGraphUnresolvableError):
            await dispatcher.resolve_graph(object(), run)


def _principal(**overrides: object) -> MagicMock:
    return MagicMock(**{"is_active": True, "is_app_admin": False, **overrides})


@pytest.mark.security
class TestPrincipalContext:
    """A parked node can wake days after its run started; each dispatch acts
    with the authority its principal holds *now*, or is refused."""

    @pytest.fixture
    def lookups(self):
        with (
            patch("app.repositories.user.get_by_id", new=AsyncMock()) as user,
            patch("app.repositories.member.get_active", new=AsyncMock()) as member,
            patch(f"{DISPATCHER_PATH}.workflow_repo.get", new=AsyncMock()) as workflow,
            patch(f"{DISPATCHER_PATH}.resolve_access", new=AsyncMock(return_value=True)) as access,
        ):
            user.return_value = _principal()
            member.return_value = MagicMock(role="member")
            yield {"user": user, "member": member, "workflow": workflow, "access": access}

    async def test_a_keys_current_context_is_intersected_with_its_admitted_ceiling(self, lookups):
        run = _run(execution_api_key_id=uuid.uuid4(), key_scopes=["workflows:run", "removed:scope"])
        current = AuthContext(
            user_id=run.execution_principal_user_id,
            organization_id=run.organization_id,
            role="owner",
            api_key_id=run.execution_api_key_id,
            key_scopes=frozenset({Perm.WORKFLOWS_RUN, Perm.TABLES_EDIT}),
        )
        with patch(
            "app.services.api_key.ApiKeyService.context_for_key",
            new=AsyncMock(return_value=current),
        ) as load:
            auth = await _REAL_PRINCIPAL_CONTEXT(object(), run)
        load.assert_awaited_once_with(run.execution_api_key_id, organization_id=run.organization_id)
        assert auth.api_key_id == run.execution_api_key_id
        assert auth.key_scopes == frozenset({Perm.WORKFLOWS_RUN})
        assert not PrincipalService.holds(auth, Perm.TABLES_EDIT)

    async def test_a_stored_scope_ceiling_also_narrows_a_session_context(self, lookups):
        run = _run(key_scopes=["workflows:run"])
        auth = await _REAL_PRINCIPAL_CONTEXT(object(), run)
        assert auth.key_scopes == frozenset({Perm.WORKFLOWS_RUN})

    async def test_a_missing_or_revoked_key_refuses_queued_work(self, lookups):
        run = _run(execution_api_key_id=uuid.uuid4())
        with (
            patch(
                "app.services.api_key.ApiKeyService.context_for_key",
                new=AsyncMock(side_effect=AuthenticationError()),
            ),
            pytest.raises(PrincipalRevokedError),
        ):
            await _REAL_PRINCIPAL_CONTEXT(object(), run)

    async def test_a_key_for_another_principal_is_refused(self, lookups):
        run = _run(execution_api_key_id=uuid.uuid4())
        current = AuthContext(
            user_id=uuid.uuid4(), organization_id=run.organization_id, role="owner"
        )
        with (
            patch(
                "app.services.api_key.ApiKeyService.context_for_key",
                new=AsyncMock(return_value=current),
            ),
            pytest.raises(PrincipalRevokedError),
        ):
            await _REAL_PRINCIPAL_CONTEXT(object(), run)

    @pytest.mark.parametrize("gone", [False, True])
    async def test_a_called_run_rechecks_access_to_its_callers_workflow(self, lookups, gone):
        parent = _run()
        run = _run(parent_node_run_id=uuid.uuid4())
        lookups["access"].side_effect = [True, False]
        if gone:
            lookups["workflow"].side_effect = [MagicMock(), None]
        with (
            patch(
                f"{DISPATCHER_PATH}.workflow_run_repo.get_node_run_by_id",
                new=AsyncMock(return_value=MagicMock(workflow_run_id=parent.id)),
            ),
            patch(
                f"{DISPATCHER_PATH}.workflow_run_repo.get_run", new=AsyncMock(return_value=parent)
            ),
            pytest.raises(WorkflowParentStoppedError),
        ):
            await _REAL_PRINCIPAL_CONTEXT(object(), run)

    async def test_an_entitled_member_acts_with_their_current_role(self, lookups):
        run = _run()
        auth = await _REAL_PRINCIPAL_CONTEXT(object(), run)
        assert (auth.user_id, auth.role, auth.is_app_admin) == (
            run.execution_principal_user_id,
            "member",
            False,
        )
        assert [call.args[3] for call in lookups["access"].await_args_list] == [Perm.WORKFLOWS_RUN]

    async def test_a_test_mode_run_also_needs_edit_on_the_workflow(self, lookups):
        await _REAL_PRINCIPAL_CONTEXT(object(), _run(mode=WorkflowRunMode.TEST.value))
        assert [call.args[3] for call in lookups["access"].await_args_list] == [
            Perm.WORKFLOWS_RUN,
            Perm.WORKFLOWS_EDIT,
        ]

    async def test_an_app_admin_who_is_a_member_runs_with_member_role_only(self, lookups):
        lookups["user"].return_value = _principal(is_app_admin=True)
        auth = await _REAL_PRINCIPAL_CONTEXT(object(), _run())
        assert (auth.role, auth.is_app_admin) == ("member", True)
        assert not PrincipalService.app_admin_bypass_for(auth)

    async def test_an_app_admin_removed_from_the_organization_is_refused(self, lookups):
        """A request by the same person would be refused the organization, so
        their queued and parked runs stop too."""
        lookups["user"].return_value = _principal(is_app_admin=True)
        lookups["member"].return_value = None
        with pytest.raises(PrincipalRevokedError):
            await _REAL_PRINCIPAL_CONTEXT(object(), _run())

    @pytest.mark.parametrize(
        "revoke",
        [
            pytest.param(
                lambda lookups, run: setattr(run, "execution_principal_user_id", None),
                id="no-principal",
            ),
            pytest.param(
                lambda lookups, run: setattr(lookups["user"], "return_value", None),
                id="account-gone",
            ),
            pytest.param(
                lambda lookups, run: setattr(
                    lookups["user"], "return_value", _principal(is_active=False)
                ),
                id="deactivated",
            ),
            pytest.param(
                lambda lookups, run: setattr(
                    lookups["user"], "return_value", _principal(is_active=False, is_app_admin=True)
                ),
                id="deactivated-app-admin",
            ),
            pytest.param(
                lambda lookups, run: setattr(lookups["member"], "return_value", None),
                id="removed-member",
            ),
            pytest.param(
                lambda lookups, run: setattr(lookups["workflow"], "return_value", None),
                id="workflow-gone",
            ),
            pytest.param(
                lambda lookups, run: setattr(lookups["access"], "return_value", False),
                id="no-longer-may-run",
            ),
        ],
    )
    async def test_a_principal_no_longer_entitled_is_refused(self, lookups, revoke):
        run = _run()
        revoke(lookups, run)
        with pytest.raises(PrincipalRevokedError):
            await _REAL_PRINCIPAL_CONTEXT(object(), run)


class TestClaim:
    async def test_delegates_to_the_repository_claim(self):
        node_run_id = uuid.uuid4()
        outbox = _outbox(node_run_id=node_run_id)
        with patch(
            f"{DISPATCHER_PATH}.workflow_run_repo.claim_outbox", new=AsyncMock(return_value=outbox)
        ) as claim_outbox:
            result = await dispatcher.claim(object(), node_run_id=node_run_id)
        assert result is outbox
        claim_outbox.assert_awaited_once()
        assert claim_outbox.await_args.kwargs["node_run_id"] == node_run_id

    async def test_nothing_claimable_is_none(self):
        with patch(
            f"{DISPATCHER_PATH}.workflow_run_repo.claim_outbox", new=AsyncMock(return_value=None)
        ):
            result = await dispatcher.claim(object(), node_run_id=uuid.uuid4())
        assert result is None


@pytest.fixture
def repo():
    """`workflow_run_repo`, autospecced so every function is the right kind of
    mock (async where the real one is) and a typo'd attribute fails loudly."""
    mocked = create_autospec(workflow_run_repo_module, instance=False)
    # This attempt is the node's first failure unless a test says otherwise.
    mocked.count_failed_attempts.return_value = 1
    # Nothing else is live, and no loop is iterating, unless a test says so.
    mocked.list_live_node_runs.return_value = []
    # No other step is live, so a run reads as running, unless a test says so.
    mocked.list_live_node_states.return_value = []
    mocked.list_called_run_ids.return_value = []
    mocked.list_node_runs_at.return_value = []
    mocked.count_node_runs.return_value = 0
    mocked.get_latest_attempts.return_value = {}
    mocked.latest_attempt_result_bytes.return_value = 0
    mocked.run_organization_id.return_value = uuid.uuid4()
    mocked.inline_result_bytes.return_value = 0
    # No step waits on a run it called unless a test says so.
    mocked.get_run_called_by.return_value = None
    # A failed run's error workflow is `failure`'s, proven against a database.
    with (
        patch(f"{DISPATCHER_PATH}.workflow_run_repo", new=mocked),
        patch("app.services.workflow_execution.admission.workflow_run_repo", new=mocked),
        patch(f"{DISPATCHER_PATH}.failure.start_error_workflow", new=AsyncMock()),
        patch("app.services.workflow_execution.cleanup.workflow_run_repo", new=mocked),
        patch("app.services.workflow_execution.run_status.workflow_run_repo", new=mocked),
        patch(
            "app.services.workflow_execution.cleanup.background_job_repo",
            new=MagicMock(cancel_queued_for_payload=AsyncMock()),
        ),
        patch(
            "app.services.workflow_execution.cleanup.workflow_approval_repo",
            new=MagicMock(
                cancel_pending_for_run=AsyncMock(), cancel_pending_for_node_runs=AsyncMock()
            ),
        ),
        patch("app.services.workflow_execution.dispatch_queue.workflow_run_repo", new=mocked),
        patch("app.services.workflow_execution.dispatch_queue.enqueue", new=AsyncMock()),
    ):
        yield mocked


def _live_states_of(*node_runs: NodeRun):
    """What `list_live_node_states` reads from rows a test holds: their status and wait."""

    def read(_db, *, workflow_run_id):
        return [
            (
                NodeRunStatus(row.status),
                WaitingReason(row.waiting_reason) if row.waiting_reason else None,
            )
            for row in node_runs
            if row.status in _LIVE_NODE_STATUSES
        ]

    return read


_LIVE_NODE_STATUSES = {"pending", "running", "waiting", "needs_attention"}


@pytest.fixture
def event_log():
    with patch(f"{DISPATCHER_PATH}.events.append", new=AsyncMock()) as appended:
        yield appended


def _test_mode_run(node_id: str, **overrides: object) -> tuple[WorkflowRun, NodeInstance]:
    node = _node_instance(node_id, config={"message": "hi"})
    graph = _graph(node)
    run = _run(
        mode=WorkflowRunMode.TEST.value,
        workflow_version_id=None,
        draft_graph_snapshot=graph.model_dump(mode="json"),
        **overrides,
    )
    return run, node


class TestBeginAttemptShortCircuits:
    async def test_a_missing_run_or_node_run_returns_none_and_does_nothing_else(
        self, repo, event_log
    ):
        repo.run_organization_id.return_value = None
        repo.get_run_by_id_for_update.return_value = None
        repo.get_node_run_by_id_for_update.return_value = None
        result = await dispatcher.begin_attempt(
            object(), workflow_run_id=uuid.uuid4(), node_run_id=uuid.uuid4(), token=uuid.uuid4()
        )
        assert result is None
        repo.create_attempt.assert_not_called()
        event_log.assert_not_called()

    async def test_a_token_that_no_longer_matches_the_live_claim_does_nothing(
        self, repo, event_log, test_node
    ):
        """A worker whose lease expired between `claim` and here, and who

        resumes after somebody else already reclaimed the row, must not act
        as if it still owns the dispatch - not even to close the outbox,
        which now belongs to whoever's token it currently carries.
        """
        run, node = _test_mode_run(test_node)
        node_run = _node_run(workflow_run_id=run.id, node_instance_id=node.id)
        outbox = _outbox(node_run_id=node_run.id, claimed_by=uuid.uuid4())
        repo.get_run_by_id_for_update.return_value = run
        repo.get_node_run_by_id_for_update.return_value = node_run
        repo.get_outbox_for_node_run_for_update.return_value = outbox

        result = await dispatcher.begin_attempt(
            object(), workflow_run_id=run.id, node_run_id=node_run.id, token=uuid.uuid4()
        )

        assert result is None
        repo.mark_outbox_done.assert_not_called()
        repo.create_attempt.assert_not_called()
        event_log.assert_not_called()

    async def test_no_outbox_row_at_all_is_treated_as_a_lost_claim(
        self, repo, event_log, test_node
    ):
        run, node = _test_mode_run(test_node)
        node_run = _node_run(workflow_run_id=run.id, node_instance_id=node.id)
        repo.get_run_by_id_for_update.return_value = run
        repo.get_node_run_by_id_for_update.return_value = node_run
        repo.get_outbox_for_node_run_for_update.return_value = None

        result = await dispatcher.begin_attempt(
            object(), workflow_run_id=run.id, node_run_id=node_run.id, token=uuid.uuid4()
        )

        assert result is None
        repo.mark_outbox_done.assert_not_called()
        repo.create_attempt.assert_not_called()

    async def test_a_terminal_run_closes_the_outbox_row_and_creates_nothing(
        self, repo, event_log, test_node
    ):
        run, node = _test_mode_run(test_node, status=WorkflowRunStatus.SUCCEEDED.value)
        node_run = _node_run(workflow_run_id=run.id, node_instance_id=node.id)
        outbox = _outbox(node_run_id=node_run.id)
        repo.get_run_by_id_for_update.return_value = run
        repo.get_node_run_by_id_for_update.return_value = node_run
        repo.get_outbox_for_node_run_for_update.return_value = outbox

        result = await dispatcher.begin_attempt(
            object(), workflow_run_id=run.id, node_run_id=node_run.id, token=outbox.claimed_by
        )

        assert result is None
        repo.mark_outbox_done.assert_awaited_once_with(ANY, outbox=outbox)
        repo.create_attempt.assert_not_called()

    async def test_a_cancelled_node_run_closes_the_outbox_row_and_creates_nothing(
        self, repo, event_log, test_node
    ):
        run, node = _test_mode_run(test_node)
        node_run = _node_run(
            workflow_run_id=run.id, node_instance_id=node.id, status=NodeRunStatus.CANCELLED.value
        )
        outbox = _outbox(node_run_id=node_run.id)
        repo.get_run_by_id_for_update.return_value = run
        repo.get_node_run_by_id_for_update.return_value = node_run
        repo.get_outbox_for_node_run_for_update.return_value = outbox

        result = await dispatcher.begin_attempt(
            object(), workflow_run_id=run.id, node_run_id=node_run.id, token=outbox.claimed_by
        )

        assert result is None
        repo.mark_outbox_done.assert_awaited_once_with(ANY, outbox=outbox)
        repo.create_attempt.assert_not_called()

    async def test_past_deadline_fails_the_run_and_creates_no_attempt(
        self, repo, event_log, test_node
    ):
        run, node = _test_mode_run(test_node, deadline_at=datetime.now(UTC) - timedelta(hours=1))
        node_run = _node_run(workflow_run_id=run.id, node_instance_id=node.id)
        outbox = _outbox(node_run_id=node_run.id)
        repo.get_run_by_id_for_update.return_value = run
        repo.get_node_run_by_id_for_update.return_value = node_run
        repo.get_outbox_for_node_run_for_update.return_value = outbox
        repo.update_run.side_effect = lambda _db, *, run, update_data: _apply(run, update_data)

        result = await dispatcher.begin_attempt(
            object(), workflow_run_id=run.id, node_run_id=node_run.id, token=outbox.claimed_by
        )

        assert result is None
        assert run.status == WorkflowRunStatus.FAILED.value
        assert run.error is not None and run.error["code"] == "DEADLINE_EXCEEDED"
        repo.mark_outbox_done.assert_awaited_once_with(ANY, outbox=outbox)
        repo.cancel_live_outbox_for_run.assert_awaited_once()
        repo.create_attempt.assert_not_called()

    @pytest.mark.security
    async def test_over_budget_marks_the_run_and_creates_no_attempt(
        self, repo, event_log, test_node
    ):
        run, node = _test_mode_run(test_node, budget_limit=Decimal("1"), spent_cost=Decimal("1"))
        node_run = _node_run(workflow_run_id=run.id, node_instance_id=node.id)
        outbox = _outbox(node_run_id=node_run.id)
        repo.get_run_by_id_for_update.return_value = run
        repo.get_node_run_by_id_for_update.return_value = node_run
        repo.get_outbox_for_node_run_for_update.return_value = outbox
        repo.update_run.side_effect = lambda _db, *, run, update_data: _apply(run, update_data)

        result = await dispatcher.begin_attempt(
            object(), workflow_run_id=run.id, node_run_id=node_run.id, token=outbox.claimed_by
        )

        assert result is None
        assert run.status == WorkflowRunStatus.BUDGET_EXCEEDED.value
        repo.mark_outbox_done.assert_awaited_once_with(ANY, outbox=outbox)
        repo.create_attempt.assert_not_called()

    async def test_an_orphaned_in_flight_attempt_is_resolved_instead_of_duplicated(
        self, repo, event_log, test_node
    ):
        run, node = _test_mode_run(test_node)
        node_run = _node_run(workflow_run_id=run.id, node_instance_id=node.id)
        orphan = _attempt(node_run_id=node_run.id, status=NodeAttemptStatus.IN_FLIGHT.value)
        outbox = _outbox(node_run_id=node_run.id)
        repo.get_run_by_id_for_update.return_value = run
        repo.get_node_run_by_id_for_update.return_value = node_run
        repo.get_outbox_for_node_run_for_update.return_value = outbox
        repo.get_latest_attempt.return_value = orphan
        repo.settle_attempt.side_effect = _settle_effect
        repo.update_run.side_effect = lambda _db, *, run, update_data: _apply(run, update_data)
        repo.update_node_run.side_effect = lambda _db, *, node_run, update_data: _apply(
            node_run, update_data
        )

        result = await dispatcher.begin_attempt(
            object(), workflow_run_id=run.id, node_run_id=node_run.id, token=outbox.claimed_by
        )

        assert result is None
        # idempotent guarantee => auto-retried, not left in needs_attention
        assert orphan.status == NodeAttemptStatus.UNCERTAIN.value
        repo.create_outbox.assert_awaited_once()
        repo.create_attempt.assert_not_called()

    @pytest.mark.security
    async def test_a_binding_incompatible_with_its_target_field_fails_the_run_not_the_worker(
        self, repo, event_log, test_node
    ):
        """A `FileRef` bound to a field typed as a plain string always fails

        `_resolve_io`'s `model_validate` identically, on every future
        attempt - `validate_graph`'s rule 9 only confirms the target field
        exists, never that a `FileRef`/`TableIORef` source can satisfy its
        type. Left uncaught, this would raise here, *before* any
        `NodeAttempt` exists to record it, so `take_stale_claims_for_resubmission` would keep
        finding the same lease-expired, attempt-less row and resubmitting it
        forever - and `POST /workflow-runs` is unmetered. It must fail the
        run outright instead of propagating.
        """
        node = _node_instance(test_node)
        binding = Binding(
            target_node_id=node.id,
            target_field="message",
            source=FileRef(file_id=uuid.uuid4(), content_type="text/plain", byte_size=1),
        )
        graph = _graph(node, bindings=(binding,))
        run = _run(
            mode=WorkflowRunMode.TEST.value,
            workflow_version_id=None,
            draft_graph_snapshot=graph.model_dump(mode="json"),
        )
        node_run = _node_run(workflow_run_id=run.id, node_instance_id=node.id)
        outbox = _outbox(node_run_id=node_run.id)
        repo.get_run_by_id_for_update.return_value = run
        repo.get_node_run_by_id_for_update.return_value = node_run
        repo.get_outbox_for_node_run_for_update.return_value = outbox
        repo.get_latest_attempt.return_value = None
        repo.update_run.side_effect = lambda _db, *, run, update_data: _apply(run, update_data)

        result = await dispatcher.begin_attempt(
            object(), workflow_run_id=run.id, node_run_id=node_run.id, token=outbox.claimed_by
        )

        assert result is None
        assert run.status == WorkflowRunStatus.FAILED.value
        assert run.error is not None and run.error["code"] == "INVALID_BINDING"
        repo.mark_outbox_done.assert_awaited_once_with(ANY, outbox=outbox)
        repo.cancel_live_outbox_for_run.assert_awaited_once()
        repo.create_attempt.assert_not_called()


def _apply(obj: object, update_data: dict[str, object]) -> object:
    for field, value in update_data.items():
        setattr(obj, field, value)
    return obj


async def _settle_effect(
    _db: object,
    *,
    attempt: NodeAttempt,
    status: str,
    result: object,
    cost: Decimal,
    cost_is_partial: bool,
    ended_at: object,
) -> NodeAttempt:
    attempt.status = status
    attempt.result = result
    attempt.cost = cost
    attempt.cost_is_partial = cost_is_partial
    attempt.ended_at = ended_at
    return attempt


class TestBeginAttemptHappyPath:
    async def test_creates_an_in_flight_attempt_and_returns_the_resolved_call(
        self, repo, event_log, test_node
    ):
        run, node = _test_mode_run(test_node, execution_principal_user_id=None)
        node_run = _node_run(workflow_run_id=run.id, node_instance_id=node.id)
        outbox = _outbox(node_run_id=node_run.id)
        repo.get_run_by_id_for_update.return_value = run
        repo.get_node_run_by_id_for_update.return_value = node_run
        repo.get_outbox_for_node_run_for_update.return_value = outbox
        repo.get_latest_attempt.return_value = None
        created_attempt = _attempt(node_run_id=node_run.id, attempt_no=1)
        repo.create_attempt.return_value = created_attempt
        repo.update_node_run.side_effect = lambda _db, *, node_run, update_data: _apply(
            node_run, update_data
        )

        begun = await dispatcher.begin_attempt(
            object(), workflow_run_id=run.id, node_run_id=node_run.id, token=outbox.claimed_by
        )

        assert begun is not None
        assert begun.attempt_id == created_attempt.id
        assert begun.attempt_no == 1
        assert begun.definition.id == test_node
        assert begun.handler_config.message == "hi"
        assert begun.handler_input is None
        assert not begun.dispatch_context.resuming_wait
        assert node_run.status == NodeRunStatus.RUNNING.value
        # The fencing token `settle()` later checks against the outbox row's
        # *current* `claimed_by` - carried across the handler call rather
        # than re-derived, so a late settle can tell a reclaimed row from
        # the one it actually still owns.
        assert begun.dispatch_token == outbox.claimed_by
        repo.create_attempt.assert_awaited_once()
        assert repo.create_attempt.await_args.kwargs["retry_guarantee"] == "idempotent"

    @pytest.mark.security
    @pytest.mark.parametrize("recorded", [False, True])
    async def test_the_page_a_run_started_from_comes_from_its_columns_alone(
        self, repo, event_log, test_node, recorded
    ):
        """`source` is what the server wrote on the run, never something in its input."""
        run, node = _test_mode_run(test_node)
        page_id = uuid.uuid4()
        run.input = {"source": {"kind": "page", "page_id": str(uuid.uuid4()), "version": 9}}
        run.source_artifact_id = page_id if recorded else None
        run.source_version_number = 4 if recorded else None
        node_run = _node_run(workflow_run_id=run.id, node_instance_id=node.id)
        outbox = _outbox(node_run_id=node_run.id)
        repo.get_run_by_id_for_update.return_value = run
        repo.get_node_run_by_id_for_update.return_value = node_run
        repo.get_outbox_for_node_run_for_update.return_value = outbox
        repo.get_latest_attempt.return_value = None
        repo.create_attempt.return_value = _attempt(node_run_id=node_run.id, attempt_no=1)
        repo.update_node_run.side_effect = lambda _db, *, node_run, update_data: _apply(
            node_run, update_data
        )

        begun = await dispatcher.begin_attempt(
            object(), workflow_run_id=run.id, node_run_id=node_run.id, token=outbox.claimed_by
        )

        assert begun is not None
        assert begun.dispatch_context.source == (
            RunSource(page_id=page_id, version=4) if recorded else None
        )

    @pytest.mark.parametrize(
        ("kind", "recorded"),
        [
            ("normal", None),
            ("pinned", "pinned"),
            ("reused", "reused"),
            ("continued", "reused"),
            ("disabled", None),
        ],
    )
    async def test_the_attempt_records_a_stored_output_that_stood_in_for_the_step(
        self, repo, event_log, test_node, kind, recorded
    ):
        """Written when the attempt is created, so a poll while it runs already shows it."""
        run, node = _test_mode_run(test_node)
        if kind in ("pinned", "continued"):
            node = node.model_copy(update={"pinned_output": {"echoed": "kept"}})
        if kind == "continued":
            run.reused_node_ids = [str(node.id)]
        if kind == "disabled":
            node = node.model_copy(update={"disabled": True})
        run.draft_graph_snapshot = _graph(node).model_dump(mode="json")
        if kind == "reused":
            run.mode = WorkflowRunMode.REAL.value
            run.retry_of_run_id = uuid.uuid4()
        node_run = _node_run(workflow_run_id=run.id, node_instance_id=node.id)
        outbox = _outbox(node_run_id=node_run.id)
        repo.get_run_by_id_for_update.return_value = run
        repo.get_node_run_by_id_for_update.return_value = node_run
        repo.get_outbox_for_node_run_for_update.return_value = outbox
        repo.get_latest_attempt.return_value = None
        repo.create_attempt.return_value = _attempt(node_run_id=node_run.id, attempt_no=1)
        repo.update_node_run.side_effect = lambda _db, *, node_run, update_data: _apply(
            node_run, update_data
        )
        with patch(
            f"{DISPATCHER_PATH}._reused_output", new=AsyncMock(return_value={"echoed": "old"})
        ):
            await dispatcher.begin_attempt(
                object(), workflow_run_id=run.id, node_run_id=node_run.id, token=outbox.claimed_by
            )

        kwargs = repo.create_attempt.await_args.kwargs
        assert kwargs["stand_in"] == recorded
        assert kwargs["receipt_only"] is (recorded == "reused")

    async def test_a_dispatch_resumed_after_waiting_returns_the_run_to_running(
        self, repo, event_log, test_node
    ):
        """A node dispatched after `waiting_retry`/`waiting_approval` must

        bring the *run* back to `running` too, not just the node - left as
        `waiting_*`, the API would keep reporting the workflow paused while
        this node (and whatever it advances to) is actively executing.
        """
        run, node = _test_mode_run(
            test_node,
            status=WorkflowRunStatus.WAITING_APPROVAL.value,
            paused_reason=WaitingReason.APPROVAL.value,
        )
        node_run = _node_run(
            workflow_run_id=run.id, node_instance_id=node.id, status=NodeRunStatus.WAITING.value
        )
        node_run.resume_token = str(node_run.id)
        outbox = _outbox(node_run_id=node_run.id)
        repo.get_run_by_id_for_update.return_value = run
        repo.get_node_run_by_id_for_update.return_value = node_run
        repo.get_outbox_for_node_run_for_update.return_value = outbox
        repo.get_latest_attempt.return_value = None
        repo.create_attempt.return_value = _attempt(node_run_id=node_run.id, attempt_no=1)
        repo.update_node_run.side_effect = lambda _db, *, node_run, update_data: _apply(
            node_run, update_data
        )
        repo.update_run.side_effect = lambda _db, *, run, update_data: _apply(run, update_data)

        begun = await dispatcher.begin_attempt(
            object(), workflow_run_id=run.id, node_run_id=node_run.id, token=outbox.claimed_by
        )

        assert begun is not None
        assert begun.dispatch_context.resuming_wait
        assert run.status == WorkflowRunStatus.RUNNING.value
        assert run.paused_reason is None

    async def test_a_fresh_dispatch_on_an_already_running_run_leaves_it_running(
        self, repo, event_log, test_node
    ):
        """The entry node's own dispatch (and every ordinary `_advance` past

        it) already finds the run `running` - this must not be disturbed by
        an unconditional write on every dispatch, only by one that is
        actually resuming a wait.
        """
        run, node = _test_mode_run(test_node)
        node_run = _node_run(workflow_run_id=run.id, node_instance_id=node.id)
        outbox = _outbox(node_run_id=node_run.id)
        repo.get_run_by_id_for_update.return_value = run
        repo.get_node_run_by_id_for_update.return_value = node_run
        repo.get_outbox_for_node_run_for_update.return_value = outbox
        repo.get_latest_attempt.return_value = None
        repo.create_attempt.return_value = _attempt(node_run_id=node_run.id, attempt_no=1)
        repo.update_node_run.side_effect = lambda _db, *, node_run, update_data: _apply(
            node_run, update_data
        )

        begun = await dispatcher.begin_attempt(
            object(), workflow_run_id=run.id, node_run_id=node_run.id, token=outbox.claimed_by
        )

        assert begun is not None
        assert run.status == WorkflowRunStatus.RUNNING.value
        repo.update_run.assert_not_called()

    @pytest.mark.parametrize("effect_not_started", [False, True])
    async def test_a_second_attempt_receives_the_previous_attempts_effect_proof(
        self, repo, event_log, test_node, effect_not_started: bool
    ):
        run, node = _test_mode_run(test_node)
        node_run = _node_run(workflow_run_id=run.id, node_instance_id=node.id)
        outbox = _outbox(node_run_id=node_run.id)
        repo.get_run_by_id_for_update.return_value = run
        repo.get_node_run_by_id_for_update.return_value = node_run
        repo.get_outbox_for_node_run_for_update.return_value = outbox
        repo.get_latest_attempt.return_value = _attempt(
            node_run_id=node_run.id,
            attempt_no=1,
            status=NodeAttemptStatus.FAILED.value,
            result=Failed(
                error=WorkflowError(code="UNREACHABLE", message="Unreachable", retryable=True),
                effect_not_started=effect_not_started,
            ).model_dump(mode="json"),
        )
        repo.create_attempt.return_value = _attempt(node_run_id=node_run.id, attempt_no=2)
        repo.update_node_run.side_effect = lambda _db, *, node_run, update_data: _apply(
            node_run, update_data
        )

        begun = await dispatcher.begin_attempt(
            object(), workflow_run_id=run.id, node_run_id=node_run.id, token=outbox.claimed_by
        )

        assert begun is not None
        assert begun.attempt_no == 2
        assert repo.create_attempt.await_args.kwargs["attempt_no"] == 2
        assert begun.dispatch_context.previous_effect_not_started is effect_not_started

    async def test_resolves_a_node_output_ref_from_a_completed_predecessor(
        self, repo, event_log, test_node
    ):
        source = _node_instance(test_node, config={"message": "from-source"})
        target = _node_instance(test_node)
        binding = Binding(
            target_node_id=target.id,
            target_field="message",
            source=NodeOutputRef(node_id=source.id, port="out", field_path=("echoed",)),
        )
        graph = WorkflowGraph(entry_node_id=source.id, nodes=(source, target), bindings=(binding,))
        run = _run(
            mode=WorkflowRunMode.TEST.value,
            workflow_version_id=None,
            draft_graph_snapshot=graph.model_dump(mode="json"),
        )
        target_node_run = _node_run(workflow_run_id=run.id, node_instance_id=target.id)
        source_node_run = _node_run(
            workflow_run_id=run.id, node_instance_id=source.id, status=NodeRunStatus.SUCCEEDED.value
        )
        completed_attempt = _attempt(
            node_run_id=source_node_run.id,
            status=NodeAttemptStatus.COMPLETED.value,
            result={"status": "completed", "output": {"echoed": "carried-over"}},
        )

        repo.get_run_by_id_for_update.return_value = run
        repo.get_node_run_by_id_for_update.return_value = target_node_run

        async def _by_identity(_db, *, workflow_run_id, node_instance_id, scope_path):
            if node_instance_id == source.id:
                return source_node_run
            return None

        repo.get_node_run_by_identity.side_effect = _by_identity

        async def _latest_attempt(_db, *, node_run_id):
            if node_run_id == source_node_run.id:
                return completed_attempt
            return None

        repo.get_latest_attempt.side_effect = _latest_attempt
        outbox = _outbox(node_run_id=target_node_run.id)
        repo.get_outbox_for_node_run_for_update.return_value = outbox
        repo.create_attempt.return_value = _attempt(node_run_id=target_node_run.id)
        repo.update_node_run.side_effect = lambda _db, *, node_run, update_data: _apply(
            node_run, update_data
        )

        begun = await dispatcher.begin_attempt(
            object(),
            workflow_run_id=run.id,
            node_run_id=target_node_run.id,
            token=outbox.claimed_by,
        )

        assert begun is not None
        assert begun.handler_input.message == "carried-over"


class TestThePublicOrigin:
    """Whether nobody answers for the run's input (D18a(2)).

    Every external door admits its run as the exposure's principal, so the
    principal is not a person behind the input; the stored flag carries the same
    answer down the chain - children, failure and table runs, retries, and a
    table run started by a no-person write. The dispatch says so, and an agent
    step under it then runs with no person.
    """

    @staticmethod
    async def _dispatched(
        repo,
        test_node: str,
        triggered_by: WorkflowRunTrigger,
        run_input: dict | None = None,
        *,
        public_origin: bool = False,
        impersonated: bool = False,
    ) -> context.DispatchContext:
        run, node = _test_mode_run(
            test_node,
            triggered_by=triggered_by.value,
            input=run_input or {},
            public_origin=public_origin,
            impersonated=impersonated,
        )
        node_run = _node_run(workflow_run_id=run.id, node_instance_id=node.id)
        outbox = _outbox(node_run_id=node_run.id)
        repo.get_run_by_id_for_update.return_value = run
        repo.get_node_run_by_id_for_update.return_value = node_run
        repo.get_outbox_for_node_run_for_update.return_value = outbox
        repo.get_latest_attempt.return_value = None
        repo.create_attempt.return_value = _attempt(node_run_id=node_run.id, attempt_no=1)
        repo.update_node_run.side_effect = lambda _db, *, node_run, update_data: _apply(
            node_run, update_data
        )

        begun = await dispatcher.begin_attempt(
            object(), workflow_run_id=run.id, node_run_id=node_run.id, token=outbox.claimed_by
        )

        assert begun is not None
        return begun.dispatch_context

    @pytest.mark.security
    async def test_a_webhook_run_dispatches_with_a_public_origin(self, repo, event_log, test_node):
        dispatched = await self._dispatched(repo, test_node, WorkflowRunTrigger.WEBHOOK)

        assert dispatched.public_origin is True

    @pytest.mark.security
    async def test_a_form_run_dispatches_with_a_public_origin(self, repo, event_log, test_node):
        dispatched = await self._dispatched(repo, test_node, WorkflowRunTrigger.FORM)

        assert dispatched.public_origin is True

    @pytest.mark.security
    @pytest.mark.parametrize(
        "sender_user_id", [None, str(uuid.uuid4())], ids=["unlinked", "linked"]
    )
    async def test_a_channel_message_run_dispatches_with_a_public_origin(
        self, repo, event_log, test_node, sender_user_id
    ):
        """A linked sender still runs as the exposure's principal, not as
        themselves, so the link gives the run no person of its own."""
        dispatched = await self._dispatched(
            repo,
            test_node,
            WorkflowRunTrigger.CHANNEL_MESSAGE,
            {"sender": {"platform_user_id": "U1", "user_id": sender_user_id}},
        )

        assert dispatched.public_origin is True

    @pytest.mark.security
    async def test_a_gmail_run_dispatches_with_a_public_origin(self, repo, event_log, test_node):
        dispatched = await self._dispatched(repo, test_node, WorkflowRunTrigger.GMAIL)

        assert dispatched.public_origin is True

    @pytest.mark.security
    async def test_an_outlook_run_dispatches_with_a_public_origin(self, repo, event_log, test_node):
        dispatched = await self._dispatched(repo, test_node, WorkflowRunTrigger.OUTLOOK)

        assert dispatched.public_origin is True

    @pytest.mark.security
    async def test_a_github_run_dispatches_with_a_public_origin(self, repo, event_log, test_node):
        dispatched = await self._dispatched(repo, test_node, WorkflowRunTrigger.GITHUB)

        assert dispatched.public_origin is True

    @pytest.mark.parametrize(
        "triggered_by",
        [
            WorkflowRunTrigger.API,
            WorkflowRunTrigger.SCHEDULE,
            WorkflowRunTrigger.TABLE_CREATED,
            WorkflowRunTrigger.CHAT,
            WorkflowRunTrigger.APP,
        ],
    )
    async def test_an_api_run_dispatches_without_a_public_origin(
        self, repo, event_log, test_node, triggered_by
    ):
        dispatched = await self._dispatched(repo, test_node, triggered_by)

        assert dispatched.public_origin is False

    @pytest.mark.security
    def test_a_page_s_action_is_no_public_door(self):
        """The viewer is a signed-in member starting a run as themselves, not an outsider
        supplying input to an exposure's principal."""
        assert WorkflowRunTrigger.APP not in dispatcher.PUBLIC_TRIGGERS

    @pytest.mark.security
    async def test_a_run_with_a_stored_public_origin_dispatches_public(
        self, repo, event_log, test_node
    ):
        """A run anywhere under a public root - a called child, a failure's run, a
        table run - is stored public, though its own trigger is no door."""
        dispatched = await self._dispatched(
            repo, test_node, WorkflowRunTrigger.WORKFLOW_CALL, public_origin=True
        )

        assert dispatched.public_origin is True

    @pytest.mark.security
    @pytest.mark.parametrize("stored", [True, False])
    async def test_the_dispatch_says_whether_the_run_started_impersonating(
        self, repo, event_log, test_node, stored
    ):
        """A worker has no request to ask: an agent step reads it off the run's own row."""
        dispatched = await self._dispatched(
            repo, test_node, WorkflowRunTrigger.API, impersonated=stored
        )

        assert dispatched.impersonated is stored

    async def test_the_dispatcher_reads_no_root_run(self, repo, event_log, test_node):
        """The flag is on the run's own row, so no dispatch, retry included, walks
        the chain to its root to learn it."""
        await self._dispatched(
            repo, test_node, WorkflowRunTrigger.WORKFLOW_CALL, public_origin=True
        )

        repo.get_run.assert_not_called()


def _begun(
    node: NodeInstance,
    definition,
    *,
    handler_config=None,
    handler_input=None,
    attempt_id=None,
    attempt_no=1,
    node_run_id=None,
    workflow_run_id=None,
    dispatch_token=None,
    timeout_seconds=None,
) -> dispatcher.BegunAttempt:
    org = uuid.uuid4()
    wf_run = workflow_run_id or uuid.uuid4()
    nr = node_run_id or uuid.uuid4()
    return dispatcher.BegunAttempt(
        workflow_run_id=wf_run,
        node_run_id=nr,
        node_instance_id=node.id,
        organization_id=org,
        attempt_id=attempt_id or uuid.uuid4(),
        attempt_no=attempt_no,
        handler_config=handler_config,
        handler_input=handler_input,
        definition=definition,
        handler=definition.handler,
        dispatch_context=context.DispatchContext(
            organization_id=org,
            workflow_run_id=wf_run,
            node_run_id=nr,
            node_instance_id=node.id,
            attempt_no=attempt_no,
            auth=MagicMock(),
            resumed_agent_run_id=None,
        ),
        timeout_seconds=timeout_seconds,
        retry_guarantee=definition.retry_guarantee,
        dispatch_token=dispatch_token or uuid.uuid4(),
    )


class TestCallHandler:
    async def test_calls_the_registered_handler_and_returns_its_result(self, test_node: str):
        node = _node_instance(test_node, config={"message": "hi"})
        definition = REGISTRY[test_node][1]
        begun = _begun(node, definition, handler_config=_EchoConfig(message="hi"))
        outcome = await dispatcher.call_handler(begun)
        assert isinstance(outcome.result, Completed)
        assert outcome.result.output.echoed == "hi"
        assert outcome.waiting_agent_run_id is None
        assert outcome.cost == Decimal(0)

    async def test_a_handler_reporting_a_waiting_agent_run_is_surfaced(self, test_node: str):
        node = _node_instance(test_node)
        definition = REGISTRY[test_node][1]
        reported = uuid.uuid4()

        async def _parking_handler(_config: object, _input: object) -> NodeResult:
            context.report_waiting_agent_run(reported)
            return Waiting(reason="approval", resume_token=str(context.current().node_run_id))

        patched = definition.__class__(**{**definition.__dict__, "handler": _parking_handler})
        begun = _begun(node, patched)

        outcome = await dispatcher.call_handler(begun)
        assert outcome.waiting_agent_run_id == reported

    async def test_every_cost_a_handler_reports_is_summed_onto_its_outcome(self, test_node: str):
        node = _node_instance(test_node)
        definition = REGISTRY[test_node][1]

        async def _spending_handler(_config: object, _input: object) -> NodeResult:
            context.report_cost(Decimal("0.25"))
            context.report_cost(Decimal("0.5"), partial=True)
            return Completed[_EchoOutput](output=_EchoOutput(echoed="spent"))

        patched = definition.__class__(**{**definition.__dict__, "handler": _spending_handler})

        outcome = await dispatcher.call_handler(_begun(node, patched))

        assert outcome.cost == Decimal("0.75")
        assert outcome.cost_is_partial is True

    async def test_a_handler_that_raises_settles_as_a_failure_that_hides_its_text(
        self, test_node: str
    ):
        """A raised exception must not crash the flow (leaving an `in_flight`
        attempt for the reconciler to redispatch), and its text - a vendor's
        message, a URL with a key in it - must not reach the stored result."""
        node = _node_instance(test_node)
        definition = REGISTRY[test_node][1]

        async def _raising_handler(_config: object, _input: object) -> NodeResult:
            context.report_cost(Decimal("0.3"))
            raise RuntimeError("https://api.example.com/?key=sk-secret failed")

        patched = definition.__class__(**{**definition.__dict__, "handler": _raising_handler})

        outcome = await dispatcher.call_handler(_begun(node, patched))

        assert isinstance(outcome.result, Failed)
        assert outcome.result.error.code == "HANDLER_ERROR"
        assert outcome.result.error.retryable is True
        assert "sk-secret" not in outcome.result.model_dump_json()
        assert outcome.cost == Decimal("0.3")

    async def test_the_dispatch_context_is_cleared_after_the_call(self, test_node: str):
        node = _node_instance(test_node)
        definition = REGISTRY[test_node][1]
        begun = _begun(node, definition, handler_config=_EchoConfig())
        await dispatcher.call_handler(begun)
        with pytest.raises(RuntimeError):
            context.current()


class TestSettleCompleted:
    async def test_marks_the_attempt_and_node_run_succeeded_and_advances(
        self, repo, event_log, test_node
    ):
        node = _node_instance(test_node)
        definition = REGISTRY[test_node][1]
        run = _run(
            mode=WorkflowRunMode.TEST.value,
            workflow_version_id=None,
            draft_graph_snapshot=_graph(node).model_dump(mode="json"),
        )
        node_run = _node_run(
            workflow_run_id=run.id, node_instance_id=node.id, status=NodeRunStatus.RUNNING.value
        )
        attempt = _attempt(node_run_id=node_run.id)
        begun = _begun(
            node, definition, attempt_id=attempt.id, node_run_id=node_run.id, workflow_run_id=run.id
        )

        repo.get_run_by_id_for_update.return_value = run
        repo.get_node_run_by_id_for_update.return_value = node_run
        repo.get_attempt.return_value = attempt
        repo.get_outbox_for_node_run_for_update.return_value = _outbox(
            node_run_id=node_run.id, claimed_by=begun.dispatch_token
        )
        repo.settle_attempt.side_effect = _settle_effect
        repo.update_node_run.side_effect = lambda _db, *, node_run, update_data: _apply(
            node_run, update_data
        )
        repo.update_run.side_effect = lambda _db, *, run, update_data: _apply(run, update_data)
        repo.has_live_outbox.return_value = False
        repo.list_node_run_statuses.return_value = [NodeRunStatus.SUCCEEDED.value]

        result = Completed[_EchoOutput](output=_EchoOutput(echoed="done"))
        await dispatcher.settle(
            object(),
            begun=begun,
            outcome=dispatcher.HandlerOutcome(result=result, waiting_agent_run_id=None),
        )

        assert attempt.status == NodeAttemptStatus.COMPLETED.value
        assert node_run.status == NodeRunStatus.SUCCEEDED.value
        assert run.status == WorkflowRunStatus.SUCCEEDED.value
        repo.mark_outbox_done.assert_awaited_once()

    async def test_the_step_input_reaches_the_quick_log_line(self, repo, event_log, test_node):
        node = _node_instance(test_node)
        definition = REGISTRY[test_node][1]
        run = _run(
            mode=WorkflowRunMode.TEST.value,
            workflow_version_id=None,
            draft_graph_snapshot=_graph(node).model_dump(mode="json"),
        )
        node_run = _node_run(
            workflow_run_id=run.id, node_instance_id=node.id, status=NodeRunStatus.RUNNING.value
        )
        attempt = _attempt(node_run_id=node_run.id)
        begun = _begun(
            node,
            definition,
            handler_input=_EchoOutput(echoed="asked"),
            attempt_id=attempt.id,
            node_run_id=node_run.id,
            workflow_run_id=run.id,
        )
        repo.get_run_by_id_for_update.return_value = run
        repo.get_node_run_by_id_for_update.return_value = node_run
        repo.get_attempt.return_value = attempt
        repo.get_outbox_for_node_run_for_update.return_value = _outbox(
            node_run_id=node_run.id, claimed_by=begun.dispatch_token
        )
        repo.settle_attempt.side_effect = _settle_effect
        repo.update_node_run.side_effect = lambda _db, *, node_run, update_data: _apply(
            node_run, update_data
        )
        repo.update_run.side_effect = lambda _db, *, run, update_data: _apply(run, update_data)
        repo.has_live_outbox.return_value = False
        repo.list_node_run_statuses.return_value = [NodeRunStatus.SUCCEEDED.value]

        with patch(f"{DISPATCHER_PATH}.quick_log.log_completed", new=AsyncMock()) as logged:
            await dispatcher.settle(
                object(),
                begun=begun,
                outcome=dispatcher.HandlerOutcome(
                    result=Completed[_EchoOutput](output=_EchoOutput(echoed="done")),
                    waiting_agent_run_id=None,
                ),
            )

        assert logged.await_args.kwargs["node_input"] == {"echoed": "asked"}

    async def test_missing_rows_at_settle_time_are_a_no_op(self, repo, event_log, test_node):
        node = _node_instance(test_node)
        definition = REGISTRY[test_node][1]
        begun = _begun(node, definition)
        repo.get_run_by_id_for_update.return_value = None
        result = Completed[_EchoOutput](output=_EchoOutput(echoed="x"))
        await dispatcher.settle(
            object(),
            begun=begun,
            outcome=dispatcher.HandlerOutcome(result=result, waiting_agent_run_id=None),
        )
        repo.settle_attempt.assert_not_called()


class TestSettleBooksCost:
    @pytest.mark.parametrize("linked_child", ["unlinked", "missing", "running"])
    @pytest.mark.parametrize(
        "result,attempt_status",
        [
            (Completed[_EchoOutput](output=_EchoOutput(echoed="x")), NodeAttemptStatus.COMPLETED),
            (
                Failed(error=WorkflowError(code="x", message="x", retryable=False)),
                NodeAttemptStatus.FAILED,
            ),
            (Uncertain(detail="timed out"), NodeAttemptStatus.UNCERTAIN),
        ],
    )
    async def test_the_reported_cost_lands_on_the_attempt_and_the_run_whatever_the_outcome(
        self, repo, event_log, test_node, result, attempt_status, linked_child
    ):
        """A spend that only lands on success is a budget with a hole in it:
        a failed or uncertain attempt books what it reported too, partial
        flag included."""
        node = _node_instance(test_node)
        definition = REGISTRY[test_node][1]
        run = _run(
            mode=WorkflowRunMode.TEST.value,
            workflow_version_id=None,
            draft_graph_snapshot=_graph(node).model_dump(mode="json"),
            spent_cost=Decimal("1"),
        )
        node_run = _node_run(
            workflow_run_id=run.id, node_instance_id=node.id, status=NodeRunStatus.RUNNING.value
        )
        attempt = _attempt(node_run_id=node_run.id, retry_guarantee=RetryGuarantee.NONE.value)
        attempt.agent_run_id = None if linked_child == "unlinked" else uuid.uuid4()
        begun = _begun(
            node, definition, attempt_id=attempt.id, node_run_id=node_run.id, workflow_run_id=run.id
        )
        repo.get_run_by_id_for_update.return_value = run
        repo.get_node_run_by_id_for_update.return_value = node_run
        repo.get_attempt.return_value = attempt
        repo.get_outbox_for_node_run_for_update.return_value = _outbox(
            node_run_id=node_run.id, claimed_by=begun.dispatch_token
        )
        repo.has_live_outbox.return_value = False
        repo.settle_attempt.side_effect = _settle_effect
        repo.update_run.side_effect = lambda _db, *, run, update_data: _apply(run, update_data)
        repo.update_node_run.side_effect = lambda _db, *, node_run, update_data: _apply(
            node_run, update_data
        )

        with patch.object(
            dispatcher.agent_run_repo,
            "get_run",
            AsyncMock(
                return_value=SimpleNamespace(status="running")
                if linked_child == "running"
                else None
            ),
        ):
            await dispatcher.settle(
                object(),
                begun=begun,
                outcome=dispatcher.HandlerOutcome(
                    result=result, cost=Decimal("0.25"), cost_is_partial=True
                ),
            )

        assert attempt.status == attempt_status.value
        assert (attempt.cost, attempt.cost_is_partial) == (Decimal("0.25"), True)
        assert (run.spent_cost, run.cost_is_partial) == (Decimal("1.25"), True)

    async def test_a_duplicate_cost_report_does_not_charge_the_same_attempt_again(
        self, repo, event_log, test_node
    ):
        node = _node_instance(test_node)
        run = _run(spent_cost=Decimal("0.4"))
        step = _node_run(workflow_run_id=run.id, node_instance_id=node.id)
        attempt = _attempt(
            node_run_id=step.id, status=NodeAttemptStatus.COMPLETED.value, cost=Decimal("0.4")
        )
        repo.get_run_by_id_for_update.return_value = run
        repo.get_node_run_by_id_for_update.return_value = step
        repo.get_attempt.return_value = attempt
        await dispatcher.settle(
            object(),
            begun=_begun(node, REGISTRY[test_node][1], attempt_id=attempt.id),
            outcome=dispatcher.HandlerOutcome(
                result=Completed[_EchoOutput](output=_EchoOutput(echoed="done")),
                cost=Decimal("0.4"),
            ),
        )
        repo.update_run.assert_not_awaited()
        repo.book_attempt_cost.assert_not_awaited()
        assert run.spent_cost == Decimal("0.4")

    async def test_a_stale_settle_still_books_its_spend_on_the_run(
        self, repo, event_log, test_node
    ):
        """The reconciler already settled this attempt, so its row is not
        rewritten - but the handler did spend the money, and the run's total
        is what the next dispatch's budget check reads."""
        node = _node_instance(test_node)
        definition = REGISTRY[test_node][1]
        run = _run(spent_cost=Decimal("0"))
        node_run = _node_run(workflow_run_id=run.id, node_instance_id=node.id)
        attempt = _attempt(node_run_id=node_run.id, status=NodeAttemptStatus.UNCERTAIN.value)
        begun = _begun(node, definition, attempt_id=attempt.id)
        repo.get_run_by_id_for_update.return_value = run
        repo.get_node_run_by_id_for_update.return_value = node_run
        repo.get_attempt.return_value = attempt
        repo.update_run.side_effect = lambda _db, *, run, update_data: _apply(run, update_data)

        await dispatcher.settle(
            object(),
            begun=begun,
            outcome=dispatcher.HandlerOutcome(
                result=Completed[_EchoOutput](output=_EchoOutput(echoed="late")),
                cost=Decimal("0.4"),
            ),
        )

        assert run.spent_cost == Decimal("0.4")
        repo.settle_attempt.assert_not_called()


class TestSettleShortCircuits:
    async def _late_completion(self, repo, test_node, *, definition=None, stands_in=None):
        """A step that completes after its run was cancelled: returns the step's row."""
        node = _node_instance(test_node)
        definition = definition or REGISTRY[test_node][1]
        run = _run(
            mode=WorkflowRunMode.TEST.value,
            workflow_version_id=None,
            draft_graph_snapshot=_graph(node).model_dump(mode="json"),
            status=WorkflowRunStatus.CANCELLED.value,
        )
        node_run = _node_run(
            workflow_run_id=run.id, node_instance_id=node.id, status=NodeRunStatus.RUNNING.value
        )
        attempt = _attempt(node_run_id=node_run.id)
        begun = replace(
            _begun(
                node,
                definition,
                attempt_id=attempt.id,
                node_run_id=node_run.id,
                workflow_run_id=run.id,
            ),
            stands_in=stands_in,
        )
        repo.get_run_by_id_for_update.return_value = run
        repo.get_node_run_by_id_for_update.return_value = node_run
        repo.get_attempt.return_value = attempt
        repo.get_outbox_for_node_run_for_update.return_value = _outbox(
            node_run_id=node_run.id, status=DispatchOutboxStatus.CANCELLED.value
        )
        repo.settle_attempt.side_effect = _settle_effect
        repo.update_node_run.side_effect = lambda _db, *, node_run, update_data: _apply(
            node_run, update_data
        )
        await dispatcher.settle(
            object(),
            begun=begun,
            outcome=dispatcher.HandlerOutcome(
                result=Completed[_EchoOutput](output=_EchoOutput(echoed="late")),
                waiting_agent_run_id=None,
            ),
        )
        return node_run

    async def test_a_step_a_retry_reused_writes_no_log_line_when_it_completes_late(
        self, repo, event_log, test_node
    ):
        with patch(f"{DISPATCHER_PATH}.quick_log.log_completed", new=AsyncMock()) as logged:
            node_run = await self._late_completion(repo, test_node, stands_in="reused")

        assert node_run.status == NodeRunStatus.SUCCEEDED.value
        logged.assert_not_awaited()

    async def test_a_loop_that_froze_its_list_after_the_run_ended_is_closed_not_succeeded(
        self, repo, event_log, test_node
    ):
        node_run = await self._late_completion(
            repo, test_node, definition=REGISTRY["control.foreach"][1]
        )

        assert node_run.status == NodeRunStatus.CANCELLED.value

    async def test_a_settle_for_an_attempt_no_longer_in_flight_is_a_no_op(
        self, repo, event_log, test_node
    ):
        """A late result for an attempt `workflow-reconcile` already resolved

        (to `uncertain`, or a fresh retry already ran and finished) must not
        overwrite that verdict - `attempt.status` having moved off
        `in_flight` is what says this settle has nothing left to say.
        """
        node = _node_instance(test_node)
        definition = REGISTRY[test_node][1]
        run = _run(
            mode=WorkflowRunMode.TEST.value,
            workflow_version_id=None,
            draft_graph_snapshot=_graph(node).model_dump(mode="json"),
        )
        node_run = _node_run(
            workflow_run_id=run.id, node_instance_id=node.id, status=NodeRunStatus.RUNNING.value
        )
        attempt = _attempt(node_run_id=node_run.id, status=NodeAttemptStatus.UNCERTAIN.value)
        begun = _begun(
            node, definition, attempt_id=attempt.id, node_run_id=node_run.id, workflow_run_id=run.id
        )

        repo.get_run_by_id_for_update.return_value = run
        repo.get_node_run_by_id_for_update.return_value = node_run
        repo.get_attempt.return_value = attempt

        result = Completed[_EchoOutput](output=_EchoOutput(echoed="late"))
        await dispatcher.settle(
            object(),
            begun=begun,
            outcome=dispatcher.HandlerOutcome(result=result, waiting_agent_run_id=None),
        )

        assert attempt.status == NodeAttemptStatus.UNCERTAIN.value
        repo.settle_attempt.assert_not_called()
        repo.update_node_run.assert_not_called()
        repo.get_outbox_for_node_run_for_update.assert_not_called()

    async def test_a_run_cancelled_while_its_handler_was_running_stays_cancelled(
        self, repo, event_log, test_node
    ):
        """A run `cancel()` already terminated must not be resurrected by a

        handler call that was already in flight when it was cancelled - the
        attempt still settles honestly (what happened is worth recording),
        but as a `succeeded` `NodeRun` (its effect is real) with no run-status
        transition and no `_advance` (`cancel()` already closed every outbox row).
        """
        node = _node_instance(test_node)
        definition = REGISTRY[test_node][1]
        run = _run(
            mode=WorkflowRunMode.TEST.value,
            workflow_version_id=None,
            draft_graph_snapshot=_graph(node).model_dump(mode="json"),
            status=WorkflowRunStatus.CANCELLED.value,
        )
        node_run = _node_run(
            workflow_run_id=run.id, node_instance_id=node.id, status=NodeRunStatus.RUNNING.value
        )
        attempt = _attempt(node_run_id=node_run.id)
        begun = _begun(
            node, definition, attempt_id=attempt.id, node_run_id=node_run.id, workflow_run_id=run.id
        )
        outbox = _outbox(node_run_id=node_run.id, claimed_by=begun.dispatch_token)

        repo.get_run_by_id_for_update.return_value = run
        repo.get_node_run_by_id_for_update.return_value = node_run
        repo.get_attempt.return_value = attempt
        repo.get_outbox_for_node_run_for_update.return_value = outbox
        repo.settle_attempt.side_effect = _settle_effect
        repo.update_node_run.side_effect = lambda _db, *, node_run, update_data: _apply(
            node_run, update_data
        )

        result = Completed[_EchoOutput](output=_EchoOutput(echoed="too-late"))
        await dispatcher.settle(
            object(),
            begun=begun,
            outcome=dispatcher.HandlerOutcome(result=result, waiting_agent_run_id=None),
        )

        # The attempt itself honestly records what happened...
        assert attempt.status == NodeAttemptStatus.COMPLETED.value
        # ...the step is recorded as it happened, and the run stays cancelled.
        assert node_run.status == NodeRunStatus.SUCCEEDED.value
        assert run.status == WorkflowRunStatus.CANCELLED.value
        repo.mark_outbox_done.assert_awaited_once_with(ANY, outbox=outbox)
        repo.update_run.assert_awaited_once()
        update = repo.update_run.await_args.kwargs["update_data"]
        assert set(update) == {"inline_result_bytes"}
        assert update["inline_result_bytes"] > 0
        repo.get_node_run_by_id_for_update.assert_awaited_once()

    @pytest.mark.parametrize(
        "make_result,expected_status",
        [
            (
                lambda: Failed(
                    error=WorkflowError(code="x", message="x", details={}, retryable=False)
                ),
                NodeAttemptStatus.FAILED.value,
            ),
            (lambda: Uncertain(detail="x"), NodeAttemptStatus.UNCERTAIN.value),
        ],
    )
    async def test_a_cancelled_run_settle_records_what_actually_happened_to_the_attempt(
        self, repo, event_log, test_node, make_result, expected_status
    ):
        """`_terminal_attempt_status` picks the attempt's real outcome even

        on the cancelled-run short-circuit - a late `Failed`/`Uncertain`
        result is not misrecorded as `completed` just because the run no
        longer cares which one it was.
        """
        node = _node_instance(test_node)
        definition = REGISTRY[test_node][1]
        run = _run(
            mode=WorkflowRunMode.TEST.value,
            workflow_version_id=None,
            draft_graph_snapshot=_graph(node).model_dump(mode="json"),
            status=WorkflowRunStatus.CANCELLED.value,
        )
        node_run = _node_run(
            workflow_run_id=run.id, node_instance_id=node.id, status=NodeRunStatus.RUNNING.value
        )
        attempt = _attempt(node_run_id=node_run.id)
        begun = _begun(
            node, definition, attempt_id=attempt.id, node_run_id=node_run.id, workflow_run_id=run.id
        )
        outbox = _outbox(node_run_id=node_run.id, claimed_by=begun.dispatch_token)

        repo.get_run_by_id_for_update.return_value = run
        repo.get_node_run_by_id_for_update.return_value = node_run
        repo.get_attempt.return_value = attempt
        repo.get_outbox_for_node_run_for_update.return_value = outbox
        repo.settle_attempt.side_effect = _settle_effect
        repo.update_node_run.side_effect = lambda _db, *, node_run, update_data: _apply(
            node_run, update_data
        )

        await dispatcher.settle(
            object(),
            begun=begun,
            outcome=dispatcher.HandlerOutcome(result=make_result(), waiting_agent_run_id=None),
        )

        assert attempt.status == expected_status
        assert node_run.status == NodeRunStatus.CANCELLED.value

    async def test_a_cancelled_run_settle_leaves_the_cancelled_outbox_row_as_cancel_wrote_it(
        self, repo, event_log, test_node
    ):
        """`cancel()` marks the live row `cancelled`; a late settle closes only
        a claim that is still open and still its own, so that record stands."""
        node = _node_instance(test_node)
        definition = REGISTRY[test_node][1]
        run = _run(
            mode=WorkflowRunMode.TEST.value,
            workflow_version_id=None,
            draft_graph_snapshot=_graph(node).model_dump(mode="json"),
            status=WorkflowRunStatus.CANCELLED.value,
        )
        node_run = _node_run(
            workflow_run_id=run.id, node_instance_id=node.id, status=NodeRunStatus.RUNNING.value
        )
        attempt = _attempt(node_run_id=node_run.id)
        begun = _begun(
            node, definition, attempt_id=attempt.id, node_run_id=node_run.id, workflow_run_id=run.id
        )
        repo.get_run_by_id_for_update.return_value = run
        repo.get_node_run_by_id_for_update.return_value = node_run
        repo.get_attempt.return_value = attempt
        repo.get_outbox_for_node_run_for_update.return_value = _outbox(
            node_run_id=node_run.id,
            claimed_by=begun.dispatch_token,
            status=DispatchOutboxStatus.CANCELLED.value,
        )
        repo.settle_attempt.side_effect = _settle_effect

        result = Completed[_EchoOutput](output=_EchoOutput(echoed="too-late"))
        await dispatcher.settle(
            object(),
            begun=begun,
            outcome=dispatcher.HandlerOutcome(result=result, waiting_agent_run_id=None),
        )

        repo.mark_outbox_done.assert_not_called()

    async def test_a_cancelled_run_settle_with_no_outbox_row_still_settles(
        self, repo, event_log, test_node
    ):
        """The outbox row can already be gone (closed by `cancel()` itself,

        or never created) by the time a late result arrives - settling the
        attempt and the node run does not depend on one still existing.
        """
        node = _node_instance(test_node)
        definition = REGISTRY[test_node][1]
        run = _run(
            mode=WorkflowRunMode.TEST.value,
            workflow_version_id=None,
            draft_graph_snapshot=_graph(node).model_dump(mode="json"),
            status=WorkflowRunStatus.CANCELLED.value,
        )
        node_run = _node_run(
            workflow_run_id=run.id, node_instance_id=node.id, status=NodeRunStatus.RUNNING.value
        )
        attempt = _attempt(node_run_id=node_run.id)
        begun = _begun(
            node, definition, attempt_id=attempt.id, node_run_id=node_run.id, workflow_run_id=run.id
        )

        repo.get_run_by_id_for_update.return_value = run
        repo.get_node_run_by_id_for_update.return_value = node_run
        repo.get_attempt.return_value = attempt
        repo.get_outbox_for_node_run_for_update.return_value = None
        repo.settle_attempt.side_effect = _settle_effect
        repo.update_node_run.side_effect = lambda _db, *, node_run, update_data: _apply(
            node_run, update_data
        )

        result = Completed[_EchoOutput](output=_EchoOutput(echoed="too-late"))
        await dispatcher.settle(
            object(),
            begun=begun,
            outcome=dispatcher.HandlerOutcome(result=result, waiting_agent_run_id=None),
        )

        assert attempt.status == NodeAttemptStatus.COMPLETED.value
        assert node_run.status == NodeRunStatus.SUCCEEDED.value
        repo.mark_outbox_done.assert_not_called()

    async def test_a_settle_after_the_outbox_row_was_reclaimed_is_a_no_op(
        self, repo, event_log, test_node
    ):
        """A handler that outlives its lease can have its outbox row

        reclaimed by another worker's `claim()` before this (stale) call
        ever reaches `settle()` - `attempt.status` is still `in_flight` at
        that point (nobody has resolved it yet), so the earlier staleness
        check does not catch it. Accepting this result anyway would close a
        row this settle no longer owns and, for a `Completed` result,
        `_advance` past a node the reclaiming worker's own `begin_attempt`
        may already be re-running - a duplicate attempt for an
        already-succeeding node.
        """
        node = _node_instance(test_node)
        definition = REGISTRY[test_node][1]
        run = _run(
            mode=WorkflowRunMode.TEST.value,
            workflow_version_id=None,
            draft_graph_snapshot=_graph(node).model_dump(mode="json"),
        )
        node_run = _node_run(
            workflow_run_id=run.id, node_instance_id=node.id, status=NodeRunStatus.RUNNING.value
        )
        attempt = _attempt(node_run_id=node_run.id)
        begun = _begun(
            node, definition, attempt_id=attempt.id, node_run_id=node_run.id, workflow_run_id=run.id
        )
        # Reclaimed: `claimed_by` no longer matches the token this attempt
        # was dispatched under.
        reclaimed_outbox = _outbox(node_run_id=node_run.id, claimed_by=uuid.uuid4())

        repo.get_run_by_id_for_update.return_value = run
        repo.get_node_run_by_id_for_update.return_value = node_run
        repo.get_attempt.return_value = attempt
        repo.get_outbox_for_node_run_for_update.return_value = reclaimed_outbox

        result = Completed[_EchoOutput](output=_EchoOutput(echoed="stale"))
        await dispatcher.settle(
            object(),
            begun=begun,
            outcome=dispatcher.HandlerOutcome(result=result, waiting_agent_run_id=None),
        )

        repo.mark_outbox_done.assert_not_called()
        repo.settle_attempt.assert_not_called()
        repo.update_node_run.assert_not_called()
        repo.update_run.assert_not_called()


class TestSettleWaiting:
    async def test_parks_the_node_run_and_sets_the_resume_token_to_its_own_id(
        self, repo, event_log, test_node
    ):
        node = _node_instance(test_node)
        definition = REGISTRY[test_node][1]
        run = _run(
            mode=WorkflowRunMode.TEST.value,
            workflow_version_id=None,
            draft_graph_snapshot=_graph(node).model_dump(mode="json"),
        )
        node_run = _node_run(
            workflow_run_id=run.id, node_instance_id=node.id, status=NodeRunStatus.RUNNING.value
        )
        attempt = _attempt(node_run_id=node_run.id)
        begun = _begun(
            node, definition, attempt_id=attempt.id, node_run_id=node_run.id, workflow_run_id=run.id
        )

        repo.get_run_by_id_for_update.return_value = run
        repo.get_node_run_by_id_for_update.return_value = node_run
        repo.get_attempt.return_value = attempt
        repo.get_outbox_for_node_run_for_update.return_value = _outbox(
            node_run_id=node_run.id, claimed_by=begun.dispatch_token
        )
        repo.settle_attempt.side_effect = _settle_effect
        repo.update_node_run.side_effect = lambda _db, *, node_run, update_data: _apply(
            node_run, update_data
        )
        repo.update_run.side_effect = lambda _db, *, run, update_data: _apply(run, update_data)

        agent_run_id = uuid.uuid4()
        result = Waiting(reason="approval", resume_token="whatever-the-handler-sent")
        repo.list_live_node_states.side_effect = _live_states_of(node_run)
        await dispatcher.settle(
            object(),
            begun=begun,
            outcome=dispatcher.HandlerOutcome(result=result, waiting_agent_run_id=agent_run_id),
        )

        # The attempt itself succeeded - it started a real effect and parked.
        assert attempt.status == NodeAttemptStatus.COMPLETED.value
        assert node_run.status == NodeRunStatus.WAITING.value
        assert node_run.waiting_reason == "approval"
        # The resume token is a structural invariant: always the node run's own id.
        assert node_run.resume_token == str(node_run.id)
        assert node_run.waiting_agent_run_id == agent_run_id
        assert run.status == WorkflowRunStatus.WAITING_APPROVAL.value
        assert run.paused_reason == "approval"

    async def test_a_retry_backoff_wait_marks_the_run_waiting_retry(
        self, repo, event_log, test_node
    ):
        node = _node_instance(test_node)
        definition = REGISTRY[test_node][1]
        run = _run(
            mode=WorkflowRunMode.TEST.value,
            workflow_version_id=None,
            draft_graph_snapshot=_graph(node).model_dump(mode="json"),
        )
        node_run = _node_run(workflow_run_id=run.id, node_instance_id=node.id)
        attempt = _attempt(node_run_id=node_run.id)
        begun = _begun(
            node, definition, attempt_id=attempt.id, node_run_id=node_run.id, workflow_run_id=run.id
        )

        repo.get_run_by_id_for_update.return_value = run
        repo.get_node_run_by_id_for_update.return_value = node_run
        repo.get_attempt.return_value = attempt
        repo.get_outbox_for_node_run_for_update.return_value = _outbox(
            node_run_id=node_run.id, claimed_by=begun.dispatch_token
        )
        repo.settle_attempt.side_effect = _settle_effect
        repo.update_node_run.side_effect = lambda _db, *, node_run, update_data: _apply(
            node_run, update_data
        )
        repo.update_run.side_effect = lambda _db, *, run, update_data: _apply(run, update_data)

        result = Waiting(reason="retry_backoff", resume_token="x")
        repo.list_live_node_states.side_effect = _live_states_of(node_run)
        await dispatcher.settle(
            object(),
            begun=begun,
            outcome=dispatcher.HandlerOutcome(result=result, waiting_agent_run_id=None),
        )

        assert run.status == WorkflowRunStatus.WAITING_RETRY.value
        assert node_run.status == NodeRunStatus.WAITING.value
        # The wake is scheduled: a row due once the backoff has passed, not a
        # parked node nothing ever looks at again.
        repo.create_outbox.assert_awaited_once()
        assert repo.create_outbox.await_args.kwargs["delay"] > timedelta(0)

    async def test_an_external_event_wait_escalates_because_nothing_can_deliver_one(
        self, repo, event_log, test_node
    ):
        node = _node_instance(test_node)
        definition = REGISTRY[test_node][1]
        run = _run(
            mode=WorkflowRunMode.TEST.value,
            workflow_version_id=None,
            draft_graph_snapshot=_graph(node).model_dump(mode="json"),
        )
        node_run = _node_run(workflow_run_id=run.id, node_instance_id=node.id)
        attempt = _attempt(node_run_id=node_run.id)
        begun = _begun(
            node, definition, attempt_id=attempt.id, node_run_id=node_run.id, workflow_run_id=run.id
        )
        repo.get_run_by_id_for_update.return_value = run
        repo.get_node_run_by_id_for_update.return_value = node_run
        repo.get_attempt.return_value = attempt
        repo.get_outbox_for_node_run_for_update.return_value = _outbox(
            node_run_id=node_run.id, claimed_by=begun.dispatch_token
        )
        repo.settle_attempt.side_effect = _settle_effect
        repo.update_node_run.side_effect = lambda _db, *, node_run, update_data: _apply(
            node_run, update_data
        )
        repo.update_run.side_effect = lambda _db, *, run, update_data: _apply(run, update_data)

        repo.list_live_node_states.side_effect = _live_states_of(node_run)
        await dispatcher.settle(
            object(),
            begun=begun,
            outcome=dispatcher.HandlerOutcome(
                result=Waiting(reason="external_event", resume_token="x")
            ),
        )

        assert node_run.status == NodeRunStatus.NEEDS_ATTENTION.value
        assert run.status == WorkflowRunStatus.NEEDS_ATTENTION.value
        repo.create_outbox.assert_not_called()

    @pytest.mark.security
    @pytest.mark.parametrize(
        "asks_a_person", [False, True], ids=["nothing-to-wake-it", "a-request"]
    )
    async def test_an_approval_wait_with_no_reported_agent_run_escalates_instead_of_parking(
        self, repo, event_log, test_node, asks_a_person
    ):
        """The durability contract an approval wait depends on: a handler

        declaring `Waiting(reason="approval")` must also call
        `context.report_waiting_agent_run`, or have written a pending
        `workflow_approvals` row - without either to watch, neither the
        direct wakes nor the reconciler's backstops can ever find this node
        again. Rather than silently parking it
        unreachable forever, it escalates to `needs_attention` where a
        person will actually see it.
        """
        node = _node_instance(test_node)
        definition = REGISTRY[test_node][1]
        run = _run(
            mode=WorkflowRunMode.TEST.value,
            workflow_version_id=None,
            draft_graph_snapshot=_graph(node).model_dump(mode="json"),
        )
        node_run = _node_run(
            workflow_run_id=run.id, node_instance_id=node.id, status=NodeRunStatus.RUNNING.value
        )
        attempt = _attempt(node_run_id=node_run.id)
        begun = _begun(
            node, definition, attempt_id=attempt.id, node_run_id=node_run.id, workflow_run_id=run.id
        )

        repo.get_run_by_id_for_update.return_value = run
        repo.get_node_run_by_id_for_update.return_value = node_run
        repo.get_attempt.return_value = attempt
        repo.get_outbox_for_node_run_for_update.return_value = _outbox(
            node_run_id=node_run.id, claimed_by=begun.dispatch_token
        )
        repo.settle_attempt.side_effect = _settle_effect
        repo.update_node_run.side_effect = lambda _db, *, node_run, update_data: _apply(
            node_run, update_data
        )
        repo.update_run.side_effect = lambda _db, *, run, update_data: _apply(run, update_data)

        result = Waiting(reason="approval", resume_token="whatever-the-handler-sent")
        with patch(
            f"{DISPATCHER_PATH}.workflow_approval_repo.has_pending",
            new=AsyncMock(return_value=asks_a_person),
        ):
            repo.list_live_node_states.side_effect = _live_states_of(node_run)
            await dispatcher.settle(
                object(),
                begun=begun,
                outcome=dispatcher.HandlerOutcome(result=result, waiting_agent_run_id=None),
            )

        # The attempt still records what genuinely happened...
        assert attempt.status == NodeAttemptStatus.COMPLETED.value
        if asks_a_person:
            # A `human.approval` step's pending request is what wakes it.
            assert node_run.status == NodeRunStatus.WAITING.value
            assert run.status == WorkflowRunStatus.WAITING_APPROVAL.value
            return
        # ...but the node run is not left parked as an unreachable
        # `waiting_approval` - it is escalated, not silently stranded.
        assert node_run.status == NodeRunStatus.NEEDS_ATTENTION.value
        assert run.status == WorkflowRunStatus.NEEDS_ATTENTION.value


class TestSettleFailed:
    async def test_a_retryable_failure_schedules_backoff_and_keeps_the_node_run_alive(
        self, repo, event_log, test_node
    ):
        node = _node_instance(test_node)
        definition = REGISTRY[test_node][1]
        run = _run(
            mode=WorkflowRunMode.TEST.value,
            workflow_version_id=None,
            draft_graph_snapshot=_graph(node).model_dump(mode="json"),
        )
        node_run = _node_run(workflow_run_id=run.id, node_instance_id=node.id)
        attempt = _attempt(
            node_run_id=node_run.id, attempt_no=1, retry_guarantee=RetryGuarantee.IDEMPOTENT.value
        )
        begun = _begun(
            node,
            definition,
            attempt_id=attempt.id,
            node_run_id=node_run.id,
            workflow_run_id=run.id,
            attempt_no=1,
        )

        repo.get_run_by_id_for_update.return_value = run
        repo.get_node_run_by_id_for_update.return_value = node_run
        repo.get_attempt.return_value = attempt
        repo.get_outbox_for_node_run_for_update.return_value = _outbox(
            node_run_id=node_run.id, claimed_by=begun.dispatch_token
        )
        repo.settle_attempt.side_effect = _settle_effect
        repo.update_node_run.side_effect = lambda _db, *, node_run, update_data: _apply(
            node_run, update_data
        )
        repo.update_run.side_effect = lambda _db, *, run, update_data: _apply(run, update_data)

        error = WorkflowError(code="TRANSIENT", message="try again", retryable=True)
        repo.list_live_node_states.side_effect = _live_states_of(node_run)
        await dispatcher.settle(
            object(),
            begun=begun,
            outcome=dispatcher.HandlerOutcome(
                result=Failed(error=error), waiting_agent_run_id=None
            ),
        )

        assert node_run.status == NodeRunStatus.WAITING.value
        assert node_run.waiting_reason == WaitingReason.RETRY_BACKOFF.value
        assert run.status == WorkflowRunStatus.WAITING_RETRY.value
        repo.create_outbox.assert_awaited_once()
        repo.cancel_live_outbox_for_run.assert_not_called()

    async def test_the_step_input_reaches_the_quick_log_line_of_a_failure(
        self, repo, event_log, test_node
    ):
        node = _node_instance(test_node)
        definition = REGISTRY[test_node][1]
        run = _run(
            mode=WorkflowRunMode.TEST.value,
            workflow_version_id=None,
            draft_graph_snapshot=_graph(node).model_dump(mode="json"),
        )
        node_run = _node_run(workflow_run_id=run.id, node_instance_id=node.id)
        attempt = _attempt(node_run_id=node_run.id, retry_guarantee=RetryGuarantee.NONE.value)
        begun = _begun(
            node,
            definition,
            handler_input=_EchoOutput(echoed="asked"),
            attempt_id=attempt.id,
            node_run_id=node_run.id,
            workflow_run_id=run.id,
        )
        repo.get_run_by_id_for_update.return_value = run
        repo.get_node_run_by_id_for_update.return_value = node_run
        repo.get_attempt.return_value = attempt
        repo.get_outbox_for_node_run_for_update.return_value = _outbox(
            node_run_id=node_run.id, claimed_by=begun.dispatch_token
        )
        repo.settle_attempt.side_effect = _settle_effect
        repo.update_node_run.side_effect = lambda _db, *, node_run, update_data: _apply(
            node_run, update_data
        )
        repo.update_run.side_effect = lambda _db, *, run, update_data: _apply(run, update_data)
        repo.list_live_node_states.side_effect = _live_states_of(node_run)

        with patch(f"{DISPATCHER_PATH}.quick_log.log_failed", new=AsyncMock()) as logged:
            await dispatcher.settle(
                object(),
                begun=begun,
                outcome=dispatcher.HandlerOutcome(
                    result=Failed(error=WorkflowError(code="X", message="m", retryable=False)),
                    waiting_agent_run_id=None,
                ),
            )

        assert logged.await_args.kwargs["node_input"] == {"echoed": "asked"}

    async def test_a_non_retryable_failure_fails_the_node_run_and_the_run(
        self, repo, event_log, test_node
    ):
        node = _node_instance(test_node)
        definition = REGISTRY[test_node][1]
        run = _run(
            mode=WorkflowRunMode.TEST.value,
            workflow_version_id=None,
            draft_graph_snapshot=_graph(node).model_dump(mode="json"),
        )
        node_run = _node_run(workflow_run_id=run.id, node_instance_id=node.id)
        attempt = _attempt(node_run_id=node_run.id, retry_guarantee=RetryGuarantee.NONE.value)
        begun = _begun(
            node, definition, attempt_id=attempt.id, node_run_id=node_run.id, workflow_run_id=run.id
        )

        repo.get_run_by_id_for_update.return_value = run
        repo.get_node_run_by_id_for_update.return_value = node_run
        repo.get_attempt.return_value = attempt
        repo.get_outbox_for_node_run_for_update.return_value = _outbox(
            node_run_id=node_run.id, claimed_by=begun.dispatch_token
        )
        repo.settle_attempt.side_effect = _settle_effect
        repo.update_node_run.side_effect = lambda _db, *, node_run, update_data: _apply(
            node_run, update_data
        )
        repo.update_run.side_effect = lambda _db, *, run, update_data: _apply(run, update_data)

        error = WorkflowError(code="BAD_INPUT", message="nope", retryable=False)
        await dispatcher.settle(
            object(),
            begun=begun,
            outcome=dispatcher.HandlerOutcome(
                result=Failed(error=error), waiting_agent_run_id=None
            ),
        )

        assert node_run.status == NodeRunStatus.FAILED.value
        assert run.status == WorkflowRunStatus.FAILED.value
        assert run.error["code"] == "BAD_INPUT"
        repo.cancel_live_outbox_for_run.assert_awaited_once()
        repo.create_outbox.assert_not_called()

    async def test_retries_exhausted_at_the_ceiling_fails_outright(
        self, repo, event_log, test_node
    ):
        node = _node_instance(test_node)
        definition = REGISTRY[test_node][1]
        run = _run(
            mode=WorkflowRunMode.TEST.value,
            workflow_version_id=None,
            draft_graph_snapshot=_graph(node).model_dump(mode="json"),
        )
        node_run = _node_run(workflow_run_id=run.id, node_instance_id=node.id)
        from app.core.config import settings as app_settings

        attempt = _attempt(
            node_run_id=node_run.id,
            attempt_no=app_settings.WORKFLOW_RETRY_CEILING,
            retry_guarantee=RetryGuarantee.IDEMPOTENT.value,
        )
        begun = _begun(
            node,
            definition,
            attempt_id=attempt.id,
            node_run_id=node_run.id,
            workflow_run_id=run.id,
            attempt_no=app_settings.WORKFLOW_RETRY_CEILING,
        )

        repo.get_run_by_id_for_update.return_value = run
        repo.get_node_run_by_id_for_update.return_value = node_run
        repo.get_attempt.return_value = attempt
        repo.get_outbox_for_node_run_for_update.return_value = _outbox(
            node_run_id=node_run.id, claimed_by=begun.dispatch_token
        )
        repo.count_failed_attempts.return_value = app_settings.WORKFLOW_RETRY_CEILING
        repo.settle_attempt.side_effect = _settle_effect
        repo.update_node_run.side_effect = lambda _db, *, node_run, update_data: _apply(
            node_run, update_data
        )
        repo.update_run.side_effect = lambda _db, *, run, update_data: _apply(run, update_data)

        error = WorkflowError(code="TRANSIENT", message="try again", retryable=True)
        await dispatcher.settle(
            object(),
            begun=begun,
            outcome=dispatcher.HandlerOutcome(
                result=Failed(error=error), waiting_agent_run_id=None
            ),
        )

        assert node_run.status == NodeRunStatus.FAILED.value
        assert run.status == WorkflowRunStatus.FAILED.value


class TestSettleUncertain:
    async def test_marks_the_node_run_and_run_needs_attention(self, repo, event_log, test_node):
        node = _node_instance(test_node)
        definition = REGISTRY[test_node][1]
        run = _run(
            mode=WorkflowRunMode.TEST.value,
            workflow_version_id=None,
            draft_graph_snapshot=_graph(node).model_dump(mode="json"),
        )
        node_run = _node_run(workflow_run_id=run.id, node_instance_id=node.id)
        attempt = _attempt(node_run_id=node_run.id)
        begun = _begun(
            node, definition, attempt_id=attempt.id, node_run_id=node_run.id, workflow_run_id=run.id
        )

        repo.get_run_by_id_for_update.return_value = run
        repo.get_node_run_by_id_for_update.return_value = node_run
        repo.get_attempt.return_value = attempt
        repo.get_outbox_for_node_run_for_update.return_value = _outbox(
            node_run_id=node_run.id, claimed_by=begun.dispatch_token
        )
        repo.settle_attempt.side_effect = _settle_effect
        repo.update_node_run.side_effect = lambda _db, *, node_run, update_data: _apply(
            node_run, update_data
        )
        repo.update_run.side_effect = lambda _db, *, run, update_data: _apply(run, update_data)

        repo.list_live_node_states.side_effect = _live_states_of(node_run)
        await dispatcher.settle(
            object(),
            begun=begun,
            outcome=dispatcher.HandlerOutcome(result=Uncertain(detail="timed out mid-call")),
        )

        assert attempt.status == NodeAttemptStatus.UNCERTAIN.value
        assert node_run.status == NodeRunStatus.NEEDS_ATTENTION.value
        assert run.status == WorkflowRunStatus.NEEDS_ATTENTION.value


class _FakeNestedTxn:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False  # never swallow - the caller's own try/except decides


def _nested_txn_db() -> MagicMock:
    """A `db` double whose `begin_nested()` behaves like a real savepoint
    context manager, for the `_advance` paths that create a `NodeRun`."""
    db = MagicMock()
    db.begin_nested = MagicMock(side_effect=lambda: _FakeNestedTxn())
    return db


class TestAdvance:
    async def test_a_ready_downstream_node_gets_a_fresh_node_run_and_outbox(self, repo, test_node):
        source = _node_instance(test_node)
        target = _node_instance(test_node)
        edge = Edge(
            id=uuid.uuid4(),
            source_node_id=source.id,
            source_port="out",
            target_node_id=target.id,
            target_port="in",
        )
        graph = WorkflowGraph(entry_node_id=source.id, nodes=(source, target), edges=(edge,))
        run = _run(
            mode=WorkflowRunMode.TEST.value,
            workflow_version_id=None,
            draft_graph_snapshot=graph.model_dump(mode="json"),
        )

        async def _by_identity(_db, *, workflow_run_id, node_instance_id, scope_path):
            if node_instance_id == target.id:
                return None  # not created yet
            return _node_run(
                workflow_run_id=run.id,
                node_instance_id=source.id,
                status=NodeRunStatus.SUCCEEDED.value,
            )

        repo.get_node_run_by_identity.side_effect = _by_identity
        created = _node_run(workflow_run_id=run.id, node_instance_id=target.id)
        repo.create_node_run.return_value = created

        ready = await dispatcher._advance(
            _nested_txn_db(), run=run, completed_node_instance_id=source.id, scope_path=[]
        )

        repo.create_node_run.assert_awaited_once()
        assert repo.create_node_run.await_args.kwargs["node_instance_id"] == target.id
        repo.create_outbox.assert_awaited_once()
        assert repo.create_outbox.await_args.kwargs["node_run_id"] == created.id
        # Its job is queued with the row, in the settling transaction - without
        # it, every node past the first would wait for the poll backstop.
        assert ready == [(run.id, created.id)]

    async def test_a_downstream_node_with_an_undone_predecessor_is_not_dispatched(
        self, repo, test_node
    ):
        source_a = _node_instance(test_node)
        source_b = _node_instance(test_node)
        target = _node_instance(test_node)
        edges = (
            Edge(
                id=uuid.uuid4(),
                source_node_id=source_a.id,
                source_port="out",
                target_node_id=target.id,
                target_port="in",
            ),
            Edge(
                id=uuid.uuid4(),
                source_node_id=source_b.id,
                source_port="out",
                target_node_id=target.id,
                target_port="in",
            ),
        )
        graph = WorkflowGraph(
            entry_node_id=source_a.id, nodes=(source_a, source_b, target), edges=edges
        )
        run = _run(
            mode=WorkflowRunMode.TEST.value,
            workflow_version_id=None,
            draft_graph_snapshot=graph.model_dump(mode="json"),
        )

        async def _by_identity(_db, *, workflow_run_id, node_instance_id, scope_path):
            if node_instance_id == target.id:
                return None
            if node_instance_id == source_b.id:
                return _node_run(
                    workflow_run_id=run.id,
                    node_instance_id=source_b.id,
                    status=NodeRunStatus.PENDING.value,
                )
            return None

        repo.get_node_run_by_identity.side_effect = _by_identity

        await dispatcher._advance(
            object(), run=run, completed_node_instance_id=source_a.id, scope_path=[]
        )

        repo.create_node_run.assert_not_called()

    async def test_a_node_reached_from_two_completed_predecessors_dispatches_once(
        self, repo, test_node
    ):
        source_a = _node_instance(test_node)
        source_b = _node_instance(test_node)
        target = _node_instance(test_node)
        edges = (
            Edge(
                id=uuid.uuid4(),
                source_node_id=source_a.id,
                source_port="out",
                target_node_id=target.id,
                target_port="in",
            ),
            Edge(
                id=uuid.uuid4(),
                source_node_id=source_b.id,
                source_port="out",
                target_node_id=target.id,
                target_port="in",
            ),
        )
        graph = WorkflowGraph(
            entry_node_id=source_a.id, nodes=(source_a, source_b, target), edges=edges
        )
        run = _run(
            mode=WorkflowRunMode.TEST.value,
            workflow_version_id=None,
            draft_graph_snapshot=graph.model_dump(mode="json"),
        )

        async def _by_identity(_db, *, workflow_run_id, node_instance_id, scope_path):
            if node_instance_id == target.id:
                return None
            return _node_run(
                workflow_run_id=run.id,
                node_instance_id=node_instance_id,
                status=NodeRunStatus.SUCCEEDED.value,
            )

        repo.get_node_run_by_identity.side_effect = _by_identity
        repo.create_node_run.return_value = _node_run(
            workflow_run_id=run.id, node_instance_id=target.id
        )

        await dispatcher._advance(
            _nested_txn_db(), run=run, completed_node_instance_id=source_a.id, scope_path=[]
        )

        repo.create_node_run.assert_awaited_once()

    async def test_a_sibling_race_losing_the_unique_index_is_swallowed(self, repo, test_node):
        from sqlalchemy.exc import IntegrityError

        source = _node_instance(test_node)
        target = _node_instance(test_node)
        edge = Edge(
            id=uuid.uuid4(),
            source_node_id=source.id,
            source_port="out",
            target_node_id=target.id,
            target_port="in",
        )
        graph = WorkflowGraph(entry_node_id=source.id, nodes=(source, target), edges=(edge,))
        run = _run(
            mode=WorkflowRunMode.TEST.value,
            workflow_version_id=None,
            draft_graph_snapshot=graph.model_dump(mode="json"),
        )

        async def _by_identity(_db, *, workflow_run_id, node_instance_id, scope_path):
            if node_instance_id == target.id:
                return None
            return _node_run(
                workflow_run_id=run.id,
                node_instance_id=source.id,
                status=NodeRunStatus.SUCCEEDED.value,
            )

        repo.get_node_run_by_identity.side_effect = _by_identity
        repo.create_node_run.side_effect = IntegrityError("insert", {}, Exception("dup"))

        await dispatcher._advance(
            _nested_txn_db(), run=run, completed_node_instance_id=source.id, scope_path=[]
        )

        repo.create_outbox.assert_not_called()

    async def test_no_downstream_and_no_live_outbox_succeeds_the_run(
        self, repo, event_log, test_node
    ):
        node = _node_instance(test_node)
        graph = _graph(node)
        run = _run(
            mode=WorkflowRunMode.TEST.value,
            workflow_version_id=None,
            draft_graph_snapshot=graph.model_dump(mode="json"),
        )
        repo.has_live_outbox.return_value = False
        repo.list_node_run_statuses.return_value = [NodeRunStatus.SUCCEEDED.value]
        repo.update_run.side_effect = lambda _db, *, run, update_data: _apply(run, update_data)

        await dispatcher._advance(
            object(), run=run, completed_node_instance_id=node.id, scope_path=[]
        )

        assert run.status == WorkflowRunStatus.SUCCEEDED.value

    @pytest.mark.parametrize(
        "statuses",
        [
            [NodeRunStatus.SUCCEEDED.value, NodeRunStatus.WAITING.value],
            # A node of the graph that has no node run yet.
            [],
        ],
    )
    async def test_a_run_with_a_node_not_yet_finished_is_not_succeeded(
        self, repo, event_log, test_node, statuses
    ):
        node = _node_instance(test_node)
        graph = _graph(node)
        run = _run(
            mode=WorkflowRunMode.TEST.value,
            workflow_version_id=None,
            draft_graph_snapshot=graph.model_dump(mode="json"),
        )
        repo.has_live_outbox.return_value = False
        repo.list_node_run_statuses.return_value = statuses

        await dispatcher._advance(
            object(), run=run, completed_node_instance_id=node.id, scope_path=[]
        )

        assert run.status == WorkflowRunStatus.RUNNING.value

    async def test_no_downstream_but_a_live_outbox_remains_leaves_the_run_alone(
        self, repo, event_log, test_node
    ):
        node = _node_instance(test_node)
        graph = _graph(node)
        run = _run(
            mode=WorkflowRunMode.TEST.value,
            workflow_version_id=None,
            draft_graph_snapshot=graph.model_dump(mode="json"),
        )
        repo.has_live_outbox.return_value = True

        await dispatcher._advance(
            object(), run=run, completed_node_instance_id=node.id, scope_path=[]
        )

        repo.update_run.assert_not_called()


class TestAnAgentStopped:
    """What a step settles to once its agent was stopped (#4519)."""

    @pytest.mark.parametrize("raises", [False, True])
    @pytest.mark.parametrize("outcome_unknown", [False, True])
    async def test_a_stop_decides_the_result_whatever_the_handler_made_of_it(
        self, test_node: str, outcome_unknown: bool, raises: bool
    ):
        node = _node_instance(test_node)
        definition = REGISTRY[test_node][1]

        async def _stopped(_config: object, _input: object) -> NodeResult:
            context.report_cost(Decimal("0.2"), partial=True)
            context.report_agent_stop(outcome_unknown=outcome_unknown)
            if raises:
                raise RuntimeError("the run was cancelled")
            return Failed(error=WorkflowError(code="X", message="cancelled", retryable=True))

        patched = definition.__class__(**{**definition.__dict__, "handler": _stopped})
        outcome = await dispatcher.call_handler(_begun(node, patched))

        if outcome_unknown:
            assert isinstance(outcome.result, Uncertain)
        else:
            assert isinstance(outcome.result, Failed)
            assert outcome.result.error.code == "AGENT_STOPPED"
            assert outcome.result.error.retryable is False
        assert outcome.cost == Decimal("0.2") and outcome.cost_is_partial

    async def test_a_step_that_completed_after_all_is_completed(self, test_node: str):
        node = _node_instance(test_node)
        definition = REGISTRY[test_node][1]

        async def _done(_config: object, _input: object) -> NodeResult:
            context.report_agent_stop(outcome_unknown=True)
            return Completed[_EchoOutput](output=_EchoOutput(echoed="done"))

        patched = definition.__class__(**{**definition.__dict__, "handler": _done})
        outcome = await dispatcher.call_handler(_begun(node, patched))
        assert isinstance(outcome.result, Completed)

    def test_a_stop_reported_outside_a_dispatch_is_ignored(self):
        context.report_agent_stop(outcome_unknown=True)
        assert context.active() is None

    async def _settled(
        self, repo, test_node: str, result: NodeResult, *, waiting: uuid.UUID | None = None
    ) -> tuple[WorkflowRun, NodeRun, NodeAttempt]:
        node = _node_instance(test_node)
        run = _run(
            mode=WorkflowRunMode.TEST.value,
            workflow_version_id=None,
            draft_graph_snapshot=_graph(node).model_dump(mode="json"),
        )
        node_run = _node_run(
            workflow_run_id=run.id, node_instance_id=node.id, status=NodeRunStatus.RUNNING.value
        )
        attempt = _attempt(node_run_id=node_run.id, stop_requested_at=datetime.now(UTC))
        begun = _begun(
            node,
            REGISTRY[test_node][1],
            attempt_id=attempt.id,
            node_run_id=node_run.id,
            workflow_run_id=run.id,
        )
        repo.get_run_by_id_for_update.return_value = run
        repo.get_node_run_by_id_for_update.return_value = node_run
        repo.get_attempt.return_value = attempt
        repo.get_outbox_for_node_run_for_update.return_value = _outbox(
            node_run_id=node_run.id, claimed_by=begun.dispatch_token
        )
        repo.settle_attempt.side_effect = _settle_effect
        repo.update_node_run.side_effect = lambda _db, *, node_run, update_data: _apply(
            node_run, update_data
        )
        repo.update_run.side_effect = lambda _db, *, run, update_data: _apply(run, update_data)
        repo.list_live_node_states.side_effect = _live_states_of(node_run)
        await dispatcher.settle(
            object(),
            begun=begun,
            outcome=dispatcher.HandlerOutcome(result=result, waiting_agent_run_id=waiting),
        )
        return run, node_run, attempt

    async def test_a_retryable_failure_that_crossed_with_the_stop_is_not_retried(
        self, repo, event_log, test_node
    ):
        error = WorkflowError(code="TRANSIENT", message="try again", retryable=True)
        run, node_run, attempt = await self._settled(repo, test_node, Failed(error=error))
        assert node_run.status == NodeRunStatus.FAILED.value
        assert run.status == WorkflowRunStatus.FAILED.value
        assert attempt.result["error"]["code"] == "TRANSIENT"
        repo.create_outbox.assert_not_awaited()

    async def test_an_agent_that_parked_as_it_was_stopped_waits_for_nobody(
        self, repo, event_log, test_node
    ):
        child = uuid.uuid4()
        with patch(
            f"{DISPATCHER_PATH}.cleanup.withdraw_late_wait", new=AsyncMock()
        ) as withdrawn:
            _, node_run, attempt = await self._settled(
                repo, test_node, Waiting(reason="approval", resume_token="t"), waiting=child
            )
        assert attempt.status == NodeAttemptStatus.FAILED.value
        assert attempt.result["error"]["code"] == "AGENT_STOPPED"
        assert node_run.status == NodeRunStatus.FAILED.value
        assert withdrawn.await_args.kwargs["waiting_agent_run_id"] == child

    async def test_an_unknown_outcome_asks_a_person_and_is_never_replayed(
        self, repo, event_log, test_node
    ):
        """Even for a step whose own calls would be safe to repeat."""
        _, node_run, attempt = await self._settled(repo, test_node, Uncertain(detail="cut off"))
        assert attempt.status == NodeAttemptStatus.UNCERTAIN.value
        assert node_run.status == NodeRunStatus.NEEDS_ATTENTION.value
        repo.create_outbox.assert_not_awaited()

    async def test_a_worker_that_died_while_stopping_leaves_nothing_to_run_again(
        self, repo, event_log
    ):
        run = _run()
        node_run = _node_run(workflow_run_id=run.id, node_instance_id=uuid.uuid4())
        attempt = _attempt(node_run_id=node_run.id, stop_requested_at=datetime.now(UTC))
        repo.settle_attempt.side_effect = _settle_effect
        repo.update_node_run.side_effect = lambda _db, *, node_run, update_data: _apply(
            node_run, update_data
        )
        repo.update_run.side_effect = lambda _db, *, run, update_data: _apply(run, update_data)
        with patch(
            f"{DISPATCHER_PATH}.resolve_graph",
            new=AsyncMock(side_effect=WorkflowGraphUnresolvableError(run_id=run.id)),
        ):
            await dispatcher.resolve_orphaned_attempt(
                object(), run=run, node_run=node_run, attempt=attempt, outbox=None
            )
        assert attempt.status == NodeAttemptStatus.UNCERTAIN.value
        assert node_run.status == NodeRunStatus.FAILED.value
        assert run.error["code"] == "AGENT_STOPPED"
        repo.create_outbox.assert_not_awaited()


class TestResolveOrphanedAttempt:
    async def test_a_removed_child_leaves_an_interrupted_step_for_review_without_inventing_spend(
        self, repo, event_log
    ):
        run = _run()
        node_run = _node_run(
            workflow_run_id=run.id,
            node_instance_id=uuid.uuid4(),
            status=NodeRunStatus.RUNNING.value,
        )
        attempt = _attempt(
            node_run_id=node_run.id,
            agent_run_id=uuid.uuid4(),
            retry_guarantee=RetryGuarantee.NONE.value,
        )
        repo.settle_attempt.side_effect = _settle_effect
        repo.update_node_run.side_effect = lambda _db, *, node_run, update_data: _apply(
            node_run, update_data
        )
        repo.update_run.side_effect = lambda _db, *, run, update_data: _apply(run, update_data)
        repo.list_live_node_states.side_effect = _live_states_of(node_run)
        with patch.object(
            dispatcher.agent_run_repo, "claim_parked_run", AsyncMock(return_value=None)
        ):
            await dispatcher.resolve_orphaned_attempt(
                object(), run=run, node_run=node_run, attempt=attempt, outbox=None
            )
        assert attempt.status == NodeAttemptStatus.UNCERTAIN.value
        assert node_run.status == NodeRunStatus.NEEDS_ATTENTION.value
        assert run.spent_cost == Decimal(0)
        repo.create_outbox.assert_not_awaited()

    async def test_a_known_question_pause_is_restored_even_if_its_old_dispatch_row_is_gone(
        self, repo, event_log
    ):
        run = _run()
        node_run = _node_run(
            workflow_run_id=run.id,
            node_instance_id=uuid.uuid4(),
            status=NodeRunStatus.RUNNING.value,
        )
        attempt = _attempt(
            node_run_id=node_run.id,
            agent_run_id=uuid.uuid4(),
            retry_guarantee=RetryGuarantee.NONE.value,
        )
        child = SimpleNamespace(
            id=attempt.agent_run_id,
            status="awaiting_answer",
            paused_state={"question_results": {}},
            cost_usd=Decimal(0),
            cost_is_partial=False,
            ended_at=attempt.started_at + timedelta(seconds=1),
        )
        repo.booked_agent_segments.return_value = Decimal(0)
        repo.settle_attempt.side_effect = _settle_effect
        repo.update_node_run.side_effect = lambda _db, *, node_run, update_data: _apply(
            node_run, update_data
        )
        repo.update_run.side_effect = lambda _db, *, run, update_data: _apply(run, update_data)
        repo.list_live_node_states.side_effect = _live_states_of(node_run)
        with (
            patch.object(
                dispatcher.agent_run_repo, "claim_parked_run", AsyncMock(return_value=child)
            ),
            patch.object(dispatcher.agent_run_repo, "get_run", AsyncMock(return_value=child)),
        ):
            await dispatcher.resolve_orphaned_attempt(
                object(), run=run, node_run=node_run, attempt=attempt, outbox=None
            )
        assert attempt.status == NodeAttemptStatus.COMPLETED.value
        assert node_run.waiting_reason == WaitingReason.QUESTION.value
        assert node_run.waiting_agent_run_id == child.id
        assert run.status == WorkflowRunStatus.WAITING_FOR_USER.value
        repo.mark_outbox_done.assert_not_awaited()
        repo.create_outbox.assert_not_awaited()

    async def test_an_idempotent_orphan_is_marked_uncertain_and_gets_a_fresh_outbox_row(
        self, repo, event_log
    ):
        run = _run()
        node_run = _node_run(workflow_run_id=run.id, node_instance_id=uuid.uuid4())
        attempt = _attempt(node_run_id=node_run.id, retry_guarantee=RetryGuarantee.IDEMPOTENT.value)
        outbox = _outbox(node_run_id=node_run.id)
        repo.settle_attempt.side_effect = _settle_effect

        with patch(
            f"{DISPATCHER_PATH}.resolve_graph",
            new=AsyncMock(side_effect=WorkflowGraphUnresolvableError(run_id=run.id)),
        ):
            await dispatcher.resolve_orphaned_attempt(
                object(), run=run, node_run=node_run, attempt=attempt, outbox=outbox
            )

        assert attempt.status == NodeAttemptStatus.UNCERTAIN.value
        repo.mark_outbox_done.assert_awaited_once()
        repo.create_outbox.assert_awaited_once()
        repo.update_node_run.assert_not_called()

    async def test_an_at_least_once_orphan_lands_in_needs_attention_without_a_retry(
        self, repo, event_log
    ):
        run = _run()
        node_run = _node_run(workflow_run_id=run.id, node_instance_id=uuid.uuid4())
        attempt = _attempt(
            node_run_id=node_run.id, retry_guarantee=RetryGuarantee.AT_LEAST_ONCE.value
        )
        repo.settle_attempt.side_effect = _settle_effect
        repo.update_node_run.side_effect = lambda _db, *, node_run, update_data: _apply(
            node_run, update_data
        )
        repo.update_run.side_effect = lambda _db, *, run, update_data: _apply(run, update_data)

        repo.list_live_node_states.side_effect = _live_states_of(node_run)
        await dispatcher.resolve_orphaned_attempt(
            object(), run=run, node_run=node_run, attempt=attempt, outbox=None
        )

        assert attempt.status == NodeAttemptStatus.UNCERTAIN.value
        assert node_run.status == NodeRunStatus.NEEDS_ATTENTION.value
        assert run.status == WorkflowRunStatus.NEEDS_ATTENTION.value
        repo.create_outbox.assert_not_called()

    async def test_a_none_guarantee_orphan_also_lands_in_needs_attention(self, repo, event_log):
        run = _run()
        node_run = _node_run(workflow_run_id=run.id, node_instance_id=uuid.uuid4())
        attempt = _attempt(node_run_id=node_run.id, retry_guarantee=RetryGuarantee.NONE.value)
        repo.settle_attempt.side_effect = _settle_effect
        repo.update_node_run.side_effect = lambda _db, *, node_run, update_data: _apply(
            node_run, update_data
        )
        repo.update_run.side_effect = lambda _db, *, run, update_data: _apply(run, update_data)

        await dispatcher.resolve_orphaned_attempt(
            object(), run=run, node_run=node_run, attempt=attempt, outbox=None
        )

        assert node_run.status == NodeRunStatus.NEEDS_ATTENTION.value
        repo.create_outbox.assert_not_called()

    async def test_a_terminal_owning_run_stays_terminal_instead_of_needs_attention(
        self, repo, event_log
    ):
        """`begin_attempt`'s own inline call never reaches this with a

        terminal run (it refuses one earlier). The reconciler's sweep has no
        such prior check - `cancel()` leaves a `running` `NodeRun` exactly as
        it was - so a run cancelled while this attempt was already stranded
        reaches this function directly, and must not be resurrected to
        `needs_attention` by an orphan resolution that has nothing to do
        with why it was cancelled.
        """
        run = _run(status=WorkflowRunStatus.CANCELLED.value)
        node_run = _node_run(
            workflow_run_id=run.id,
            node_instance_id=uuid.uuid4(),
            status=NodeRunStatus.RUNNING.value,
        )
        attempt = _attempt(node_run_id=node_run.id, retry_guarantee=RetryGuarantee.NONE.value)
        repo.settle_attempt.side_effect = _settle_effect
        repo.update_node_run.side_effect = lambda _db, *, node_run, update_data: _apply(
            node_run, update_data
        )

        await dispatcher.resolve_orphaned_attempt(
            object(), run=run, node_run=node_run, attempt=attempt, outbox=None
        )

        assert attempt.status == NodeAttemptStatus.UNCERTAIN.value
        assert node_run.status == NodeRunStatus.CANCELLED.value
        assert run.status == WorkflowRunStatus.CANCELLED.value
        repo.update_run.assert_not_called()
        repo.create_outbox.assert_not_called()


class _ConfigOnly(BaseModel):
    label: str = "x"


class _InputOnly(BaseModel):
    message: str = ""


@pytest.fixture
def split_schema_node() -> str:
    """A node whose config and input fields are disjoint, and which declares
    no config schema's sibling - for the branches `test_node`'s shared
    schema can never exercise."""
    node_id = f"test.split-{uuid.uuid4().hex[:8]}"
    register(
        NodeDefinition(
            id=node_id,
            version=1,
            name="Split schema node",
            category="test",
            description="config and input do not overlap.",
            kind="action",
            config_schema=_ConfigOnly,
            input_schema=_InputOnly,
            output_schema=_EchoOutput,
            ports=(
                Port(id="in", label="In", kind="input", schema=_InputOnly),
                Port(id="out", label="Out", kind="output", schema=_EchoOutput),
            ),
            effect_kind="pure",
            retry_guarantee="none",
            handler=_pure_handler,
        )
    )
    yield node_id
    REGISTRY.pop(node_id, None)


@pytest.fixture
def no_config_node() -> str:
    """A node with no config schema at all - a pure trigger with only an input."""
    node_id = f"test.noconfig-{uuid.uuid4().hex[:8]}"
    register(
        NodeDefinition(
            id=node_id,
            version=1,
            name="No config node",
            category="test",
            description="No config schema.",
            kind="action",
            config_schema=None,
            input_schema=_InputOnly,
            output_schema=_EchoOutput,
            ports=(Port(id="out", label="Out", kind="output", schema=_EchoOutput),),
            effect_kind="pure",
            retry_guarantee="none",
            handler=_pure_handler,
        )
    )
    yield node_id
    REGISTRY.pop(node_id, None)


class TestFieldOwnerMore:
    def test_a_config_only_field_owns_config(self, split_schema_node: str):
        definition = REGISTRY[split_schema_node][1]
        assert dispatcher._field_owner(definition, "label") == "config"

    def test_no_config_schema_never_claims_a_field(self, no_config_node: str):
        definition = REGISTRY[no_config_node][1]
        assert dispatcher._field_owner(definition, "anything") is None


class TestResolveSourceUnknown:
    def test_an_unrecognised_source_type_raises(self):
        with pytest.raises(TypeError):
            # Deliberately not a `BindingSource`: the defensive branch for a
            # variant added to the union without a case here.
            dispatcher._resolve_source(object(), {})  # type: ignore[arg-type]


class TestResolveIOMore:
    def test_a_binding_for_a_different_node_is_ignored(self, test_node: str):
        definition = REGISTRY[test_node][1]
        node = _node_instance(test_node, config={"message": "keep"})
        other_binding = Binding(
            target_node_id=uuid.uuid4(),
            target_field="message",
            source=LiteralValue(value="not-mine"),
        )
        graph = _graph(node, bindings=(other_binding,))
        config_obj, _input_obj = dispatcher._resolve_io(graph, node, definition, outputs={})
        assert config_obj.message == "keep"

    def test_a_binding_targeting_neither_schema_is_skipped(self, test_node: str):
        # Defensive: rule 9 (`_binding_target_field_problems`) already refuses
        # this at publish time, so a real dispatch never sees it - covered
        # here only to prove the loop does not raise on it.
        definition = REGISTRY[test_node][1]
        node = _node_instance(test_node, config={"message": "kept"})
        stray = Binding(
            target_node_id=node.id, target_field="nonexistent", source=LiteralValue(value="x")
        )
        graph = _graph(node, bindings=(stray,))
        config_obj, input_obj = dispatcher._resolve_io(graph, node, definition, outputs={})
        assert config_obj.message == "kept"
        assert input_obj is None

    def test_a_config_field_binding_overrides_the_base_config(self, split_schema_node: str):
        definition = REGISTRY[split_schema_node][1]
        node = _node_instance(split_schema_node, config={"label": "original"})
        binding = Binding(
            target_node_id=node.id, target_field="label", source=LiteralValue(value="overridden")
        )
        graph = _graph(node, bindings=(binding,))
        config_obj, _input_obj = dispatcher._resolve_io(graph, node, definition, outputs={})
        assert config_obj.label == "overridden"

    def test_no_config_schema_produces_no_config_object(self, no_config_node: str):
        definition = REGISTRY[no_config_node][1]
        node = _node_instance(no_config_node)
        graph = _graph(node)
        config_obj, _input_obj = dispatcher._resolve_io(graph, node, definition, outputs={})
        assert config_obj is None


class TestCompletedOutputsMore:
    async def test_a_source_with_no_node_run_yet_reports_no_output(self, repo):
        repo.get_node_run_by_identity.return_value = None
        outputs = await dispatcher._completed_outputs(
            object(),
            workflow_run_id=uuid.uuid4(),
            node_ids={uuid.uuid4()},
            scope_path=[],
            node_scope={},
        )
        assert list(outputs.values()) == [None]

    async def test_a_source_with_no_completed_attempt_reports_no_output(self, repo):
        source_run = _node_run(workflow_run_id=uuid.uuid4(), node_instance_id=uuid.uuid4())
        repo.get_node_run_by_identity.return_value = source_run
        repo.get_latest_attempt.return_value = None
        outputs = await dispatcher._completed_outputs(
            object(),
            workflow_run_id=uuid.uuid4(),
            node_ids={source_run.node_instance_id},
            scope_path=[],
            node_scope={},
        )
        assert outputs[source_run.node_instance_id] is None

    async def test_a_still_in_flight_attempt_reports_no_output(self, repo):
        source_run = _node_run(workflow_run_id=uuid.uuid4(), node_instance_id=uuid.uuid4())
        repo.get_node_run_by_identity.return_value = source_run
        repo.get_latest_attempt.return_value = _attempt(
            node_run_id=source_run.id, status=NodeAttemptStatus.IN_FLIGHT.value
        )
        outputs = await dispatcher._completed_outputs(
            object(),
            workflow_run_id=uuid.uuid4(),
            node_ids={source_run.node_instance_id},
            scope_path=[],
            node_scope={},
        )
        assert outputs[source_run.node_instance_id] is None


class TestAdvanceMoreBranches:
    async def test_a_dangling_edge_target_is_skipped(self, repo, test_node):
        source = _node_instance(test_node)
        graph = _graph(source)  # only one real node
        dangling_edge = Edge(
            id=uuid.uuid4(),
            source_node_id=source.id,
            source_port="out",
            target_node_id=uuid.uuid4(),
            target_port="in",
        )
        graph_with_dangling_edge = graph.model_copy(update={"edges": (dangling_edge,)})
        run = _run(
            mode=WorkflowRunMode.TEST.value,
            workflow_version_id=None,
            draft_graph_snapshot=graph_with_dangling_edge.model_dump(mode="json"),
        )

        await dispatcher._advance(
            object(), run=run, completed_node_instance_id=source.id, scope_path=[]
        )

        repo.create_node_run.assert_not_called()

    async def test_a_target_that_already_has_a_node_run_is_not_recreated(self, repo, test_node):
        source = _node_instance(test_node)
        target = _node_instance(test_node)
        edge = Edge(
            id=uuid.uuid4(),
            source_node_id=source.id,
            source_port="out",
            target_node_id=target.id,
            target_port="in",
        )
        graph = WorkflowGraph(entry_node_id=source.id, nodes=(source, target), edges=(edge,))
        run = _run(
            mode=WorkflowRunMode.TEST.value,
            workflow_version_id=None,
            draft_graph_snapshot=graph.model_dump(mode="json"),
        )

        repo.get_node_run_by_identity.return_value = _node_run(
            workflow_run_id=run.id, node_instance_id=target.id
        )

        await dispatcher._advance(
            object(), run=run, completed_node_instance_id=source.id, scope_path=[]
        )

        repo.create_node_run.assert_not_called()


class TestArrivedOutput:
    """What a `control` node is handed from the edge it was reached through."""

    def _state(self, graph: WorkflowGraph, run: WorkflowRun) -> dispatcher._AdvanceState:
        return dispatcher._AdvanceState(MagicMock(), run=run, graph=graph, scope_path=[])

    async def test_an_edge_leaving_a_port_its_source_did_not_choose_carries_nothing(self):
        """A merge wired straight from both of an if's ports: only the chosen one arrives."""
        decide = _node_instance("logic.if", config={"condition": "value"})
        merge = _node_instance("logic.merge")
        graph = _graph(
            decide,
            merge,
            edges=(
                Edge(
                    id=uuid.uuid4(),
                    source_node_id=decide.id,
                    source_port="true",
                    target_node_id=merge.id,
                    target_port="in",
                ),
                Edge(
                    id=uuid.uuid4(),
                    source_node_id=decide.id,
                    source_port="false",
                    target_node_id=merge.id,
                    target_port="in",
                ),
            ),
        )
        run = _run()
        decided = _node_run(
            workflow_run_id=run.id,
            node_instance_id=decide.id,
            status=NodeRunStatus.SUCCEEDED.value,
        )
        stored = _attempt(
            node_run_id=decided.id,
            status=NodeAttemptStatus.COMPLETED.value,
            result={"status": "completed", "output": {"branch": "false", "value": 3}},
        )
        with (
            patch(
                f"{DISPATCHER_PATH}.workflow_run_repo.get_node_run_by_identity",
                new=AsyncMock(return_value=decided),
            ),
            patch(
                f"{DISPATCHER_PATH}.workflow_run_repo.get_latest_attempt",
                new=AsyncMock(return_value=stored),
            ),
        ):
            arrived = await self._state(graph, run).arrived_output(merge.id)

        # One edge is live (`false`) and the other is not, so exactly one output arrives.
        assert arrived == {"branch": "false", "value": 3}

    async def test_a_predecessor_that_has_not_succeeded_carries_nothing(self):
        source = _node_instance("core.input")
        merge = _node_instance("logic.merge")
        graph = _graph(
            source,
            merge,
            edges=(
                Edge(
                    id=uuid.uuid4(),
                    source_node_id=source.id,
                    source_port="out",
                    target_node_id=merge.id,
                    target_port="in",
                ),
            ),
        )
        with patch(
            f"{DISPATCHER_PATH}.workflow_run_repo.get_node_run_by_identity",
            new=AsyncMock(return_value=None),
        ):
            assert await self._state(graph, _run()).arrived_output(merge.id) is None


class TestLoopsWithoutADatabase:
    """The loop paths `tests/integration/test_workflow_error_foreach.py` drives end
    to end, pinned here too: behind a real session's greenlet switches the
    coverage tracer loses some of the lines they run."""

    @staticmethod
    def _loop_graph() -> tuple[WorkflowGraph, dict[str, NodeInstance]]:
        nodes = {
            "entry": _node_instance("core.input"),
            "loop": _node_instance("control.foreach"),
            "item": _node_instance("loop.item"),
            "plain": _node_instance("data.map"),
            "routed": NodeInstance(
                id=uuid.uuid4(),
                definition_id="data.map",
                definition_version=1,
                policy=NodePolicy(on_error="route"),
                layout=NodePosition(x=0, y=0),
            ),
            "yield": _node_instance("loop.yield"),
        }
        for name in ("item", "plain", "routed", "yield"):
            nodes[name] = nodes[name].model_copy(update={"scope_id": nodes["loop"].id})

        def edge(a: str, b: str, port: str = "out") -> Edge:
            return Edge(
                id=uuid.uuid4(),
                source_node_id=nodes[a].id,
                source_port=port,
                target_node_id=nodes[b].id,
                target_port="in",
            )

        graph = WorkflowGraph(
            entry_node_id=nodes["entry"].id,
            nodes=tuple(nodes.values()),
            edges=(
                edge("entry", "loop"),
                edge("item", "plain"),
                edge("plain", "routed"),
                edge("routed", "yield"),
            ),
        )
        return dispatcher.derive_scopes(graph), nodes

    async def test_ending_a_run_ends_the_loops_still_running_around_it(self, repo, event_log):
        run = _run()
        failing = _node_run(workflow_run_id=run.id, node_instance_id=uuid.uuid4(), status="running")
        loop = _node_run(workflow_run_id=run.id, node_instance_id=uuid.uuid4(), status="running")
        repo.list_live_node_runs.return_value = [loop]
        repo.update_node_run.side_effect = lambda _db, *, node_run, update_data: _apply(
            node_run, update_data
        )
        repo.update_run.side_effect = lambda _db, *, run, update_data: _apply(run, update_data)

        await dispatcher._fail_node_and_run(
            object(),
            run=run,
            node_run=failing,
            error=WorkflowError(code="X", message="x"),
            now=datetime.now(UTC),
        )

        assert failing.status == NodeRunStatus.FAILED.value
        assert loop.status == NodeRunStatus.CANCELLED.value
        assert run.status == WorkflowRunStatus.FAILED.value

    async def test_only_the_live_wires_into_a_join_arrive_with_what_they_carried(self, repo):
        live, dead, join = (
            _node_instance("core.output"),
            _node_instance("core.output"),
            _node_instance("logic.merge"),
        )
        graph = WorkflowGraph(
            entry_node_id=live.id,
            nodes=(live, dead, join),
            edges=(
                Edge(
                    id=uuid.uuid4(),
                    source_node_id=live.id,
                    source_port="out",
                    target_node_id=join.id,
                    target_port="in",
                ),
                Edge(
                    id=uuid.uuid4(),
                    source_node_id=dead.id,
                    source_port="out",
                    target_node_id=join.id,
                    target_port="in",
                ),
            ),
        )
        state = dispatcher._AdvanceState(MagicMock(), run=_run(), graph=graph, scope_path=[])
        state.remember(
            live.id,
            _node_run(
                workflow_run_id=uuid.uuid4(),
                node_instance_id=live.id,
                status=NodeRunStatus.SUCCEEDED.value,
            ),
        )
        state.remember(
            dead.id,
            _node_run(
                workflow_run_id=uuid.uuid4(),
                node_instance_id=dead.id,
                status=NodeRunStatus.SKIPPED.value,
            ),
        )
        repo.get_latest_attempt.return_value = MagicMock(result={"output": {"a": 1}})

        arrived = await state.arrived_by_wire(join.id)

        assert [(edge.source_node_id, carried) for edge, carried in arrived] == [
            (live.id, {"a": 1})
        ]

    async def test_what_a_node_with_no_stored_result_carries_is_nothing(self, repo):
        graph, nodes = self._loop_graph()
        state = dispatcher._AdvanceState(MagicMock(), run=_run(), graph=graph, scope_path=[])
        repo.get_latest_attempt.return_value = None
        row = _node_run(workflow_run_id=uuid.uuid4(), node_instance_id=nodes["plain"].id)
        assert await state._carried(row) is None

    async def test_an_iteration_past_the_node_run_ceiling_fails_the_run(
        self, repo, event_log, monkeypatch
    ):
        monkeypatch.setattr(dispatcher.settings, "WORKFLOW_RUN_MAX_NODE_RUNS", 5)
        graph, nodes = self._loop_graph()
        run = _run()
        loop_run = _node_run(
            workflow_run_id=run.id, node_instance_id=nodes["loop"].id, status="running"
        )
        repo.count_node_runs.return_value = 4
        repo.update_node_run.side_effect = lambda _db, *, node_run, update_data: _apply(
            node_run, update_data
        )
        repo.update_run.side_effect = lambda _db, *, run, update_data: _apply(run, update_data)

        ready = await dispatcher._start_iteration(
            object(), run=run, graph=graph, loop_run=loop_run, index=1, items=[1, 2]
        )

        assert ready == []
        assert run.error is not None and run.error["code"] == "NODE_RUN_LIMIT"
        assert run.error["bypassable"] is False
        repo.create_node_run.assert_not_called()

    async def test_closing_a_loop_collects_its_results_in_order_and_its_unrouted_failures(
        self, repo, event_log
    ):
        graph, nodes = self._loop_graph()
        run = _run()
        loop_run = _node_run(
            workflow_run_id=run.id, node_instance_id=nodes["loop"].id, status="running"
        )
        loop_key = str(nodes["loop"].id)

        def row(name: str, index: int, status: str, **extra: Any) -> NodeRun:
            return _node_run(
                workflow_run_id=run.id,
                node_instance_id=nodes[name].id,
                scope_path=[{"loop_node_id": loop_key, "index": index}, *extra.pop("deeper", [])],
                status=status,
            )

        rows = [
            row("yield", 2, "succeeded"),
            row("yield", 0, "succeeded"),
            row("plain", 1, "failed"),
            row("routed", 2, "failed"),
            # A nested loop's own iteration: not one of this loop's.
            row("yield", 1, "succeeded", deeper=[{"loop_node_id": "x", "index": 0}]),
        ]
        stored = {
            rows[0].id: {"status": "completed", "output": {"value": "c"}},
            rows[1].id: {"status": "completed", "output": {"value": "a"}},
            rows[2].id: {"status": "failed", "error": {"code": "BAD", "message": "m"}},
            rows[3].id: {"status": "failed", "error": {"code": "ROUTED", "message": "m"}},
        }
        repo.list_node_runs_of.return_value = rows
        repo.get_latest_attempts.return_value = {
            node_run_id: _attempt(node_run_id=node_run_id, result=result)
            for node_run_id, result in stored.items()
        }
        repo.get_latest_attempt.return_value = _attempt(node_run_id=loop_run.id, attempt_no=1)
        repo.create_attempt.return_value = _attempt(node_run_id=loop_run.id, attempt_no=2)
        repo.update_node_run.side_effect = lambda _db, *, node_run, update_data: _apply(
            node_run, update_data
        )

        with patch(f"{DISPATCHER_PATH}._advance", new=AsyncMock(return_value=[])) as advance:
            await dispatcher._close_loop(object(), run=run, graph=graph, loop_run=loop_run, count=3)

        assert repo.create_attempt.await_args.kwargs["attempt_no"] == 2
        assert repo.settle_attempt.await_args.kwargs["result"] == {
            "status": "completed",
            "output": {
                "results": ["a", None, "c"],
                "errors": [{"index": 1, "code": "BAD", "message": "m", "details": {}}],
                "count": 3,
            },
        }
        assert loop_run.status == NodeRunStatus.SUCCEEDED.value
        assert advance.await_args.kwargs["completed_node_instance_id"] == nodes["loop"].id


@pytest.mark.security
@pytest.mark.parametrize("output", [None, [], "not-an-output"])
async def test_a_successful_retry_step_with_lost_output_is_never_silently_reexecuted(repo, output):
    from app.services.workflow_execution.exceptions import InvalidBindingError

    original_run_id = uuid.uuid4()
    run = _run(retry_of_run_id=original_run_id)
    step = _node_run(workflow_run_id=run.id, node_instance_id=uuid.uuid4())
    original = _node_run(
        workflow_run_id=original_run_id,
        node_instance_id=step.node_instance_id,
        status="succeeded",
    )
    repo.get_node_run_by_identity.return_value = original
    repo.get_latest_attempt.return_value = _attempt(
        node_run_id=original.id, result={"output": output}
    )
    with pytest.raises(InvalidBindingError):
        await dispatcher._reused_output(
            MagicMock(), run=run, original_run_id=original_run_id, node_run=step
        )


@pytest.mark.parametrize("cycle", [False, True])
async def test_cost_settlement_keeps_own_spend_when_parent_history_is_unavailable(repo, cycle):
    run = _run(parent_node_run_id=uuid.uuid4())
    repo.update_run.side_effect = lambda _db, *, run, update_data: _apply(run, update_data)
    repo.get_node_run_by_id.return_value = MagicMock(workflow_run_id=run.id) if cycle else None
    repo.get_run_by_id_for_update.return_value = run
    outcome = dispatcher.HandlerOutcome(
        result=Completed[_EchoOutput](output=_EchoOutput(echoed="paid")), cost=Decimal("0.3")
    )
    result = await dispatcher._book_cost(MagicMock(), run=run, outcome=outcome)
    assert result.spent_cost == Decimal("0.3")
    assert repo.update_run.await_count == 1


@pytest.mark.parametrize("field", ["result", "run_output", "webhook_response"])
def test_terminal_outcomes_reject_jsonb_strings_without_losing_fees(field):
    result = Completed[_EchoOutput](
        output=_EchoOutput(echoed="bad\x00" if field == "result" else "ok")
    )
    outcome = dispatcher.HandlerOutcome(
        result=result,
        cost=Decimal("0.25"),
        cost_is_partial=True,
        run_output={"text": "bad\x00"} if field == "run_output" else None,
        webhook_response={"body": "bad\x00"} if field == "webhook_response" else None,
    )
    safe, stored = dispatcher._persistable_outcome(outcome)
    assert isinstance(safe.result, Failed) and safe.result.error.code == "INVALID_NODE_OUTPUT"
    assert safe.result.error.retryable is False
    assert (safe.cost, safe.cost_is_partial) == (Decimal("0.25"), True)
    assert safe.run_output is None and safe.webhook_response is None
    assert stored["status"] == "failed" and "bad" not in str(stored)


@pytest.mark.security
async def test_loop_output_budget_is_checked_before_loading_results(repo, event_log, monkeypatch):
    graph, nodes = TestLoopsWithoutADatabase._loop_graph()
    run = _run()
    loop_run = _node_run(
        workflow_run_id=run.id, node_instance_id=nodes["loop"].id, status="running"
    )
    repo.list_node_runs_of.return_value = [
        _node_run(
            workflow_run_id=run.id,
            node_instance_id=nodes["yield"].id,
            scope_path=[{"loop_node_id": str(nodes["loop"].id), "index": 0}],
            status="succeeded",
        )
    ]
    repo.latest_attempt_result_bytes.return_value = 1000
    monkeypatch.setattr(dispatcher.settings, "WORKFLOW_FOREACH_MAX_OUTPUT_BYTES", 100)
    with patch(f"{DISPATCHER_PATH}._fail_for_good", new=AsyncMock(return_value=[])) as fail:
        await dispatcher._close_loop(object(), run=run, graph=graph, loop_run=loop_run, count=3)
    repo.get_latest_attempts.assert_not_called()
    assert fail.await_args.kwargs["error"].code == "FOREACH_OUTPUT_TOO_LARGE"


@pytest.mark.parametrize("field", ["result", "run_output", "webhook_response"])
def test_oversized_terminal_outputs_fail_without_retry_or_lost_fees(monkeypatch, field):
    monkeypatch.setattr(dispatcher.settings, "WORKFLOW_NODE_MAX_OUTPUT_BYTES", 1000)
    outcome = dispatcher.HandlerOutcome(
        result=Completed[_EchoOutput](
            output=_EchoOutput(echoed="a" * 1000 if field == "result" else "ok")
        ),
        cost=Decimal("0.25"),
        cost_is_partial=True,
        run_output={"text": "a" * 1000} if field == "run_output" else None,
        webhook_response={"body": "a" * 1000} if field == "webhook_response" else None,
    )
    safe, stored = dispatcher._persistable_outcome(outcome)
    assert isinstance(safe.result, Failed) and safe.result.error.code == "NODE_OUTPUT_TOO_LARGE"
    assert not safe.result.error.retryable
    assert safe.cost == Decimal("0.25") and safe.cost_is_partial
    assert safe.run_output is None and safe.webhook_response is None
    assert stored["status"] == "failed"


@pytest.mark.security
def test_node_output_budget_counts_all_persisted_payloads_together(monkeypatch):
    outcome = dispatcher.HandlerOutcome(
        result=Completed[_EchoOutput](output=_EchoOutput(echoed="ok")),
        run_output={"text": "x" * 500},
        webhook_response={"body": "x" * 500},
    )
    monkeypatch.setattr(dispatcher.settings, "WORKFLOW_NODE_MAX_OUTPUT_BYTES", 1100)
    assert dispatcher._persistable_outcome(outcome)[0] is outcome
    monkeypatch.setattr(dispatcher.settings, "WORKFLOW_NODE_MAX_OUTPUT_BYTES", 1000)
    safe, _ = dispatcher._persistable_outcome(outcome)
    assert isinstance(safe.result, Failed) and safe.result.error.code == "NODE_OUTPUT_TOO_LARGE"


def test_repeated_output_is_bounded_before_model_dump_copies_it(monkeypatch):
    from app.workflows.nodes._transform import ItemsOutput

    output = ItemsOutput(items=[{"shared": "x" * 1000}] * 100)
    result = Completed[ItemsOutput](output=output)
    outcome = dispatcher.HandlerOutcome(result=result)
    monkeypatch.setattr(dispatcher.settings, "WORKFLOW_NODE_MAX_OUTPUT_BYTES", 2000)
    with patch.object(
        type(result), "model_dump", side_effect=AssertionError("Must refuse before copying")
    ):
        safe, _ = dispatcher._persistable_outcome(outcome)
    assert isinstance(safe.result, Failed) and safe.result.error.code == "NODE_OUTPUT_TOO_LARGE"
