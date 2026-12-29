"""The workflows capability: what it builds from a binding, what it refuses, and what its
tools answer while a run is still going - under the real loop guard too (#3726)."""

import contextlib
import json
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic import ValidationError
from pydantic_ai import Agent, RunContext
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.models.test import TestModel
from pydantic_ai.usage import RunUsage
from pydantic_ai_harness.detect_loops import LoopNudgePart

from app.agents.capabilities._registry import CapabilityBinding, CapabilityBuildContext, get
from app.agents.capabilities.workflows import Workflows, WorkflowsConfig, _toolset
from app.agents.capabilities.workflows._toolset import (
    MAX_DISCOVERY_BYTES,
    _inputs,
    build_workflows_toolset,
)
from app.agents.deps import AgentDeps
from app.agents.loop_guard import LoopGuard
from app.agents.spec import LoopGuardSpec
from app.db.models.workflow import Workflow, WorkflowStatus
from app.db.models.workflow_run import WorkflowRunStatus
from app.schemas.workflow_run import WorkflowRunRead
from app.services.authz import PrincipalService


def _built(config: WorkflowsConfig | None):
    return get("workflows").builder(
        CapabilityBuildContext(binding=CapabilityBinding(capability_id="workflows"), config=config)
    )


def test_a_binding_naming_no_workflow_builds_nothing():
    assert _built(None) is None
    assert _built(WorkflowsConfig()) is None


def test_a_binding_builds_the_workflows_it_names_and_how_long_it_waits():
    named = uuid.uuid4()
    built = _built(WorkflowsConfig(workflow_ids=[named], wait_seconds=30))
    assert isinstance(built, Workflows)
    assert (built.workflow_ids, built.wait_seconds) == ((named,), 30)
    assert built.get_toolset() is built.get_toolset()
    assert set(built.get_toolset().tools) == {"list_workflows", "run_workflow", "get_workflow_run"}


@pytest.mark.parametrize(
    "config",
    [
        {"workflow_ids": [str(uuid.UUID(int=1))] * 2},
        {"wait_seconds": 1},
        {"wait_seconds": 301},
    ],
)
def test_a_config_outside_the_limits_is_refused(config):
    with pytest.raises(ValidationError):
        WorkflowsConfig.model_validate(config)


@pytest.mark.anyio
async def test_the_acting_member_is_nobody_for_a_run_without_a_member_id():
    assert await PrincipalService(MagicMock()).for_agent_tool(None, "x") is None
    assert await PrincipalService(MagicMock()).for_agent_tool(uuid.uuid4(), None) is None
    assert await PrincipalService(MagicMock()).for_agent_tool(uuid.uuid4(), "not-a-uuid") is None


@pytest.mark.anyio
async def test_workflow_tool_discovery_preserves_schema_references_and_legacy_fields() -> None:
    workflow = MagicMock(organization_id=uuid.uuid4())
    entry = str(uuid.uuid4())
    schema = {
        "$defs": {"text": {"type": "string", "minLength": 2}},
        "properties": {"name": {"$ref": "#/$defs/text"}},
    }
    graph = {
        "entry_node_id": entry,
        "nodes": [
            {"id": entry, "definition_id": "trigger.manual", "config": {"input_schema": schema}}
        ],
    }
    version = MagicMock(graph=graph)
    with patch(
        "app.agents.capabilities.workflows._toolset.workflow_repo.get_version",
        new=AsyncMock(return_value=version),
    ):
        fields, contract = await _inputs(MagicMock(), workflow, uuid.uuid4())
        assert fields == [] and contract == schema
        graph["nodes"][0]["config"] = {
            "fields": [{"name": "name", "type": "text", "required": True}]
        }
        fields, contract = await _inputs(MagicMock(), workflow, uuid.uuid4())
        assert fields == [{"name": "name", "type": "text", "required": True}]
        assert contract["required"] == ["name"] and contract["additionalProperties"] is False


@pytest.mark.anyio
@pytest.mark.parametrize("missing", [False, True])
async def test_workflow_tool_discovery_keeps_untyped_workflows_open(missing: bool) -> None:
    workflow = MagicMock(organization_id=uuid.uuid4())
    version = None if missing else MagicMock(graph={"nodes": []})
    with patch(
        "app.agents.capabilities.workflows._toolset.workflow_repo.get_version",
        new=AsyncMock(return_value=version),
    ):
        assert await _inputs(MagicMock(), workflow, uuid.uuid4()) == ([], {"type": "object"})


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("count", "character", "length"),
    [
        (1, "x", MAX_DISCOVERY_BYTES),
        (1, "界", MAX_DISCOVERY_BYTES // 2),
        (2, "x", MAX_DISCOVERY_BYTES // 2),
    ],
)
async def test_tool_discovery_refuses_oversized_contracts_without_partial_output(
    count: int, character: str, length: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    organization_id = uuid.uuid4()
    workflows = [
        Workflow(
            id=uuid.uuid4(),
            organization_id=organization_id,
            name="Published workflow",
            status=WorkflowStatus.PUBLISHED.value,
            current_version_id=uuid.uuid4(),
            live_trigger="core.input",
            live_triggers=["core.input"],
        )
        for _ in range(count)
    ]
    by_id = {workflow.id: workflow for workflow in workflows}

    async def get_workflow(
        db: object, workflow_id: uuid.UUID, *, organization_id: uuid.UUID
    ) -> Workflow | None:
        return by_id.get(workflow_id)

    entry_id = str(uuid.uuid4())
    config = {"input_schema": {"description": character * length}}
    version = MagicMock(
        graph={
            "entry_node_id": entry_id,
            "nodes": [{"id": entry_id, "definition_id": "core.input", "config": config}],
        }
    )
    context = MagicMock()
    context.__aenter__ = AsyncMock(return_value=MagicMock())
    actor = MagicMock(organization_id=organization_id)
    ctx = RunContext(
        deps=AgentDeps(organization_id=organization_id, user_id=str(uuid.uuid4())),
        model=TestModel(),
        usage=RunUsage(),
    )
    toolset = build_workflows_toolset(workflow_ids=tuple(by_id), wait_seconds=0)
    discover = toolset.tools["list_workflows"].function
    with (
        patch.object(_toolset, "get_db_context", return_value=context),
        patch.object(PrincipalService, "for_agent_tool", new=AsyncMock(return_value=actor)),
        patch.object(_toolset.workflow_repo, "get", new=get_workflow),
        patch.object(_toolset.workflow_repo, "get_version", new=AsyncMock(return_value=version)),
        patch.object(
            _toolset.AuthorizationService,
            "authorize",
            new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
        ),
    ):
        refused = await discover(ctx)
        assert "32 KiB allowance" in refused
        assert len(refused.encode()) < MAX_DISCOVERY_BYTES
        assert character * length not in refused
        config["input_schema"] = {"type": "object"}
        accepted = await discover(ctx)
        assert len(json.loads(accepted)) == count
        monkeypatch.setattr(_toolset, "MAX_DISCOVERY_BYTES", len(accepted.encode()))
        assert await discover(ctx) == accepted
        monkeypatch.setattr(_toolset, "MAX_DISCOVERY_BYTES", len(accepted.encode()) - 1)
        assert "32 KiB allowance" in await discover(ctx)


_START = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)


class _SlowRun:
    """A run the worker finishes after `done_at` reads; each read is a minute later."""

    def __init__(self, *, done_at: int, status: WorkflowRunStatus = WorkflowRunStatus.RUNNING):
        self.workflow_id = uuid.uuid4()
        self.id = uuid.uuid4()
        self.done_at = done_at
        self.status = status
        self.reads = 0

    async def get(self, auth: object, run_id: uuid.UUID) -> WorkflowRunRead:
        self.reads += 1
        done = self.reads >= self.done_at
        return WorkflowRunRead.model_construct(
            id=run_id,
            workflow_id=self.workflow_id,
            status=WorkflowRunStatus.SUCCEEDED if done else self.status,
            output={"rows": 18234} if done else None,
            error=None,
            started_at=_START,
            created_at=_START,
        )

    def now(self) -> datetime:
        return _START + timedelta(minutes=self.reads)


@contextlib.contextmanager
def _worker(run: _SlowRun, *, marked: bool = True):
    context = MagicMock()
    context.__aenter__ = AsyncMock(return_value=MagicMock())
    run.marked = AsyncMock(return_value=marked)
    with (
        patch.object(_toolset, "get_db_context", return_value=context),
        patch.object(
            _toolset.PrincipalService, "for_agent_tool", new=AsyncMock(return_value=MagicMock())
        ),
        patch.object(
            _toolset,
            "WorkflowExecutionService",
            return_value=MagicMock(get=run.get, notify_when_done=run.marked),
        ),
        patch.object(_toolset.workflow_repo, "get", new=AsyncMock(return_value=MagicMock())),
        patch.object(
            _toolset.AuthorizationService,
            "authorize",
            new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
        ),
        patch.object(_toolset, "POLL_SECONDS", 0),
        patch.object(_toolset, "_now", new=run.now),
    ):
        yield


def _ctx() -> RunContext[AgentDeps]:
    return RunContext(
        deps=AgentDeps(organization_id=uuid.uuid4(), user_id=str(uuid.uuid4())),
        model=TestModel(),
        usage=RunUsage(),
    )


def _get(run: _SlowRun, *, wait_seconds: int):
    tools = build_workflows_toolset(workflow_ids=(run.workflow_id,), wait_seconds=wait_seconds)
    return tools.tools["get_workflow_run"].function


@pytest.mark.anyio
async def test_reading_a_run_waits_until_it_ends():
    run = _SlowRun(done_at=3)
    with _worker(run):
        answer = json.loads(await _get(run, wait_seconds=60)(_ctx(), run.id))

    assert answer == {"run_id": str(run.id), "status": "succeeded", "output": {"rows": 18234}}
    assert run.reads == 3


@pytest.mark.anyio
async def test_a_run_still_working_when_the_wait_ends_says_how_long_it_has_run():
    run = _SlowRun(done_at=99, status=WorkflowRunStatus.WAITING_RETRY)
    with _worker(run):
        answer = json.loads(await _get(run, wait_seconds=0)(_ctx(), run.id))

    assert run.reads == 1
    assert answer["running_for_seconds"] == 60
    assert "Still running after 60 seconds" in answer["note"]
    assert "each call waits up to 0 seconds" in answer["note"]
    # #3959 review: the wait ends, the watch does not - its person hears of the end.
    run.marked.assert_awaited_once()
    assert answer["note"].endswith(_toolset._TOLD)


@pytest.mark.anyio
async def test_a_run_that_ends_as_the_wait_does_is_read_again_and_not_handed_over():
    run = _SlowRun(done_at=2)
    with _worker(run, marked=False):
        answer = json.loads(await _get(run, wait_seconds=0)(_ctx(), run.id))

    assert run.reads == 2
    assert answer == {"run_id": str(run.id), "status": "succeeded", "output": {"rows": 18234}}


@pytest.mark.anyio
async def test_a_finished_run_is_never_marked():
    run = _SlowRun(done_at=1)
    with _worker(run):
        await _get(run, wait_seconds=60)(_ctx(), run.id)

    run.marked.assert_not_awaited()


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("status", "says"),
    [
        (WorkflowRunStatus.WAITING_APPROVAL, "approve a step"),
        (WorkflowRunStatus.WAITING_FOR_USER, "someone's answer"),
        (WorkflowRunStatus.NEEDS_ATTENTION, "someone's attention"),
    ],
)
async def test_a_run_held_for_a_person_is_not_waited_on(status: WorkflowRunStatus, says: str):
    run = _SlowRun(done_at=99, status=status)
    with _worker(run):
        first = await _get(run, wait_seconds=60)(_ctx(), run.id)
        second = await _get(run, wait_seconds=60)(_ctx(), run.id)

    assert run.reads == 2
    answer = json.loads(first)
    assert says in answer["note"] and "tell the person" in answer["note"]
    assert answer["note"].endswith(_toolset._TOLD)
    assert "running_for_seconds" not in answer
    assert first == second


def _read(status: WorkflowRunStatus, **times: datetime | None) -> WorkflowRunRead:
    return WorkflowRunRead.model_construct(
        id=uuid.uuid4(),
        status=status,
        output=None,
        error=None,
        **{"started_at": _START, "created_at": _START, **times},
    )


@pytest.mark.parametrize(
    ("times", "now", "seconds"),
    [
        ({"started_at": None, "created_at": _START}, _START + timedelta(seconds=7), 7),
        ({"started_at": _START + timedelta(seconds=5)}, _START, 0),
    ],
)
def test_the_time_running_counts_from_creation_and_never_goes_below_zero(
    times: dict[str, datetime | None], now: datetime, seconds: int
):
    with patch.object(_toolset, "_now", return_value=now):
        shown = json.loads(_toolset._run(_read(WorkflowRunStatus.QUEUED, **times), wait_seconds=5))

    assert shown["running_for_seconds"] == seconds


@pytest.mark.parametrize("status", list(WorkflowRunStatus))
def test_every_run_status_is_waited_on_held_for_a_person_or_over(status: WorkflowRunStatus):
    kinds = [status in _toolset._WORKING, status in _toolset._HELD, status.is_terminal]

    assert kinds.count(True) == 1


@pytest.mark.parametrize(("elapsed", "hands_back"), [(599, False), (600, True)])
def test_after_about_ten_waits_the_agent_may_hand_back(elapsed: int, hands_back: bool):
    with patch.object(_toolset, "_now", return_value=_START + timedelta(seconds=elapsed)):
        note = json.loads(_toolset._run(_read(WorkflowRunStatus.RUNNING), wait_seconds=60))["note"]

    assert ("tell them it is still running" in note) is hands_back


class TestTheLoopGuardOnAWaitingAgent:
    """The real tool under the real guard, with a model that polls until it has an answer."""

    @staticmethod
    def _polls(run: _SlowRun):
        def respond(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
            for part in getattr(messages[-1], "parts", []):
                if isinstance(part, ToolReturnPart) and "18234" in str(part.content):
                    return ModelResponse(parts=[TextPart("18234 rows.")])
            return ModelResponse(parts=[ToolCallPart("get_workflow_run", {"run_id": str(run.id)})])

        return respond

    @staticmethod
    async def _run(run: _SlowRun) -> list[ModelMessage]:
        tools = build_workflows_toolset(workflow_ids=(run.workflow_id,), wait_seconds=0)
        agent = Agent[AgentDeps, str](
            FunctionModel(TestTheLoopGuardOnAWaitingAgent._polls(run)),
            toolsets=[tools],
            capabilities=[LoopGuard.for_spec(LoopGuardSpec())],
        )
        with _worker(run):
            result = await agent.run(
                "Wait for the export.", deps=AgentDeps(organization_id=uuid.uuid4())
            )
        return result.all_messages()

    @staticmethod
    def _warned_at(messages: list[ModelMessage]) -> int | None:
        calls = 0
        for message in messages:
            if isinstance(message, ModelResponse):
                calls += len(message.tool_calls)
            if isinstance(message, ModelRequest) and any(
                isinstance(part, LoopNudgePart) for part in message.parts
            ):
                return calls
        return None

    @pytest.mark.anyio
    async def test_waiting_on_a_slow_run_is_not_read_as_a_loop(self):
        run = _SlowRun(done_at=6)

        messages = await self._run(run)

        assert run.reads == 6
        assert self._warned_at(messages) is None

    @pytest.mark.anyio
    async def test_polling_a_run_held_for_a_person_is_still_a_loop(self):
        run = _SlowRun(done_at=6, status=WorkflowRunStatus.WAITING_APPROVAL)

        assert self._warned_at(await self._run(run)) == 4
