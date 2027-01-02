"""`agent.run`'s handler around a stubbed runner: parking, resuming, and every ending.
The real runner, model and database are `tests/integration/test_workflow_agent_node.py`'s;
what these pin is what the handler makes of each way an agent run can end, which a
real model would need an approval-gated tool or a spent budget to reach.
"""

import dataclasses
import uuid
from contextlib import asynccontextmanager
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError
from pydantic_ai.exceptions import UnexpectedModelBehavior

from app.agents.failures import OUTPUT_RETRIES
from app.core.exceptions import AuthorizationError, BadRequestError, NotFoundError
from app.db.models.agent_run import RunStatus
from app.repositories import conversation as conversation_repo
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.workflow_execution import context
from app.workflows.contracts.results import Completed, Failed, Waiting
from app.workflows.nodes.agent_run import AgentRunConfig, AgentRunInput
from app.workflows.nodes.agent_run import _handler as agent_node

pytestmark = pytest.mark.anyio
_AGENT = {"agent_id": str(uuid.uuid4()), "version_id": str(uuid.uuid4())}


def _run(status: RunStatus, *, cost: str = "0", error: str | None = None, partial: bool = False):
    return SimpleNamespace(
        id=uuid.uuid4(),
        status=status.value,
        cost_usd=Decimal(cost),
        cost_is_partial=partial,
        error=error,
    )


def _dispatch(resumed: uuid.UUID | None = None) -> context.DispatchContext:
    org = uuid.uuid4()
    return context.DispatchContext(
        organization_id=org,
        workflow_run_id=uuid.uuid4(),
        node_run_id=uuid.uuid4(),
        node_instance_id=uuid.uuid4(),
        attempt_no=1,
        auth=Principal(
            user_id=uuid.uuid4(),
            organization_id=org,
            active_member_role="owner",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            custom_role_id=None,
            role_perms=None,
        ),
        resumed_agent_run_id=resumed,
    )


@pytest.fixture
def runner(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    monkeypatch.setattr(conversation_repo, "message_refusal", AsyncMock(return_value=False))
    stub = MagicMock()
    stub.execute = AsyncMock()
    stub.resume = AsyncMock()

    @asynccontextmanager
    async def session():
        yield MagicMock()

    monkeypatch.setattr(agent_node, "get_worker_db_context", session)
    monkeypatch.setattr(agent_node, "AgentRunnerService", lambda _db: stub)
    stub.notify_question = AsyncMock()
    monkeypatch.setattr(agent_node, "notify_question", stub.notify_question)
    monkeypatch.setattr(
        agent_node,
        "for_agent_step",
        AsyncMock(return_value=SimpleNamespace(id=uuid.uuid4(), history=[])),
    )
    return stub


async def _call(config: dict[str, Any] | None = None, *, resumed: uuid.UUID | None = None):
    with context.dispatching_as(_dispatch(resumed)) as scope:
        result = await agent_node.handle(
            AgentRunConfig.model_validate({"agent": _AGENT, **(config or {})}),
            AgentRunInput(prompt="Score this lead"),
        )
    return (result, scope)


@pytest.mark.security
async def test_an_approval_parks_the_node_on_the_agent_run(runner):
    parked = _run(RunStatus.AWAITING_APPROVAL, cost="0.01")
    runner.execute.return_value = ("", parked)
    result, scope = await _call()
    assert isinstance(result, Waiting) and result.reason == "approval"
    assert scope.waiting_agent_run_id == parked.id
    assert scope.cost == Decimal("0.01")


async def test_a_question_parks_the_node_and_enables_the_existing_question_tool(runner):
    parked = _run(RunStatus.AWAITING_ANSWER, cost="0.01")
    runner.execute.return_value = ("", parked)
    result, scope = await _call()
    assert isinstance(result, Waiting) and result.reason == "question"
    assert scope.waiting_agent_run_id == parked.id
    assert runner.execute.await_args.kwargs["parks_questions"] is True
    assert runner.notify_question.await_args.args[1] is parked


async def test_an_approval_or_an_answer_tells_nobody_about_a_question(runner):
    runner.execute.return_value = ("", _run(RunStatus.AWAITING_APPROVAL))
    await _call()
    runner.execute.return_value = ("Hot lead", _run(RunStatus.COMPLETED))
    await _call()
    runner.notify_question.assert_not_awaited()


async def test_a_resumed_run_that_asks_again_tells_again(runner, monkeypatch):
    monkeypatch.setattr(agent_node, "_cost_so_far", AsyncMock(return_value=Decimal(0)))
    parked = _run(RunStatus.AWAITING_ANSWER)
    runner.resume.return_value = SimpleNamespace(output="", run=parked, structured=None)
    result, _scope = await _call(resumed=uuid.uuid4())
    assert isinstance(result, Waiting) and result.reason == "question"
    assert runner.notify_question.await_args.args[1] is parked


@pytest.mark.parametrize(
    "status",
    [None, RunStatus.AWAITING_ANSWER, RunStatus.RUNNING, RunStatus.CANCELLED, RunStatus.COMPLETED],
)
async def test_a_wake_collects_a_terminal_child_without_replaying_it(runner, monkeypatch, status):
    from app.core.exceptions import BadRequestError
    from app.workflows.contracts.results import Uncertain

    runner.resume.side_effect = BadRequestError(message="This run is not parked", details={})
    child = (
        None
        if status is None
        else _run(status, error="No answer within 24h - the question expired")
    )
    monkeypatch.setattr(agent_node, "_cost_so_far", AsyncMock(return_value=Decimal("0.01")))
    monkeypatch.setattr(agent_node.agent_run_repo, "get_run", AsyncMock(return_value=child))
    result, _ = await _call(resumed=uuid.uuid4())
    runner.execute.assert_not_awaited()
    if status is RunStatus.COMPLETED:
        assert isinstance(result, Uncertain)
    elif status is RunStatus.CANCELLED:
        assert isinstance(result, Failed) and "question expired" in result.error.message
    else:
        assert isinstance(result, Failed) and result.error.message == "This run is not parked"


async def test_a_wake_continues_the_same_run_and_books_only_what_it_added(runner, monkeypatch):
    parked_id = uuid.uuid4()
    finished = _run(RunStatus.COMPLETED, cost="0.05")
    runner.resume.return_value = SimpleNamespace(
        output="Approved and sent.", run=finished, structured=None
    )
    monkeypatch.setattr(agent_node, "_cost_so_far", AsyncMock(return_value=Decimal("0.01")))
    result, scope = await _call(resumed=parked_id)
    runner.execute.assert_not_awaited()
    assert runner.resume.await_args.args[1] == parked_id
    assert isinstance(result, Completed) and result.output.text == "Approved and sent."
    assert scope.cost == Decimal("0.04")


@pytest.mark.security
@pytest.mark.parametrize("public_origin", [True, False])
async def test_the_agent_step_passes_the_public_origin_on(runner, public_origin):
    """The step runs as the workflow's principal either way, so only the
    dispatch knows whether an outsider supplied the input."""
    runner.execute.return_value = ("ok", _run(RunStatus.COMPLETED))
    with context.dispatching_as(dataclasses.replace(_dispatch(), public_origin=public_origin)):
        await agent_node.handle(
            AgentRunConfig.model_validate({"agent": _AGENT}), AgentRunInput(prompt="Score it")
        )
    assert runner.execute.await_args.kwargs["public_origin"] is public_origin


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (RunStatus.BUDGET_EXCEEDED, "AGENT_BUDGET_EXCEEDED"),
        (RunStatus.GUARDRAIL_BLOCKED, "AGENT_GUARDRAIL_BLOCKED"),
        (RunStatus.CANCELLED, "AGENT_RUN_FAILED"),
    ],
)
async def test_an_agent_run_that_did_not_finish_fails_the_node(runner, status, code):
    runner.execute.return_value = ("", _run(status, error="stopped"))
    result, _scope = await _call()
    assert isinstance(result, Failed) and result.error.code == code


async def test_a_partial_price_is_reported_as_a_floor(runner):
    runner.execute.return_value = ("ok", _run(RunStatus.COMPLETED, partial=True))
    _result, scope = await _call()
    assert scope.cost_is_partial is True


async def test_a_refusal_the_runner_explains_is_passed_through(runner):
    runner.execute.side_effect = NotFoundError(message="Agent not found", details={"agent_id": "x"})
    result, _scope = await _call()
    assert isinstance(result, Failed)
    assert (result.error.code, result.error.message) == ("NOT_FOUND", "Agent not found")


async def test_an_unexpected_error_says_nothing_of_the_provider(runner):
    runner.execute.side_effect = RuntimeError("POST https://api.example/v1?key=sk-live")
    result, _scope = await _call()
    assert isinstance(result, Failed) and result.error.code == "AGENT_RUN_FAILED"
    assert "sk-live" not in result.error.model_dump_json()
    assert "(RuntimeError)" in result.error.message


async def test_an_answer_that_never_took_its_shape_says_so(runner):
    """`AGENT_RUN_FAILED: The agent run stopped with an error` said nothing a person could act on."""
    runner.execute.side_effect = UnexpectedModelBehavior(
        f"Exceeded maximum output retries ({OUTPUT_RETRIES})"
    )
    result, _scope = await _call()
    assert isinstance(result, Failed) and result.error.code == "AGENT_RUN_FAILED"
    assert (
        result.error.message
        == f"The model did not give its answer in the form asked for after {OUTPUT_RETRIES} retries. The run stopped without an answer."
    )


async def test_without_an_agent_or_a_prompt_the_node_fails():
    with context.dispatching_as(_dispatch()):
        result = await agent_node.handle(None, None)
    assert isinstance(result, Failed) and result.error.code == "AGENT_NOT_CONFIGURED"


def test_a_schema_that_is_not_a_json_schema_is_refused_with_the_config():
    with pytest.raises(ValidationError, match="not a valid JSON Schema"):
        AgentRunConfig.model_validate({"agent": _AGENT, "structured_output_schema": {"type": 5}})


def test_an_agent_that_answered_in_text_has_no_object_to_hand_on():
    result = agent_node._structured(None, {"type": "object"})
    assert isinstance(result, Failed) and result.error.code == "STRUCTURED_OUTPUT_MISMATCH"
    assert result.error.message == "The agent answered in text, not with an object"


async def test_the_step_asks_for_its_schema_and_hands_on_the_agents_object(runner):
    schema = {"type": "object", "properties": {"score": {"type": "integer"}}}

    async def execute(*_args, structured, **kwargs):
        assert kwargs["output_schema"] == schema
        structured.append({"score": 87})
        return ('```json\n{"score": 87}\n```', _run(RunStatus.COMPLETED))

    runner.execute.side_effect = execute
    result, _scope = await _call(config={"structured_output_schema": schema})
    assert isinstance(result, Completed) and result.output.structured == {"score": 87}


async def test_an_agent_with_its_own_answer_format_hands_its_object_on(runner):
    async def execute(*_args, structured, **kwargs):
        assert kwargs["output_schema"] is None
        structured.append({"tier": "warm"})
        return ("", _run(RunStatus.COMPLETED))

    runner.execute.side_effect = execute
    result, _scope = await _call()
    assert isinstance(result, Completed) and result.output.structured == {"tier": "warm"}


async def test_an_unreachable_agent_is_a_problem_on_its_field(monkeypatch):
    registry = MagicMock()
    registry.get_pinned_spec = AsyncMock(
        side_effect=NotFoundError(message="Agent version not found")
    )
    monkeypatch.setattr(agent_node, "AgentRegistryService", lambda _db: registry)
    problems = await agent_node.check_resources(
        MagicMock(),
        Principal(
            user_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            active_member_role="owner",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            custom_role_id=None,
            role_perms=None,
        ),
        AgentRunConfig.model_validate({"agent": _AGENT}),
    )
    assert problems == [("agent", "Agent version not found")]


async def test_an_object_that_breaks_the_steps_schema_fails_before_the_next_step(runner):
    """The runner asks for the shape and the model is sent back to fix it, but the
    step checks once more: nothing downstream reads an answer of the wrong shape."""
    schema = {"type": "object", "properties": {"score": {"type": "integer"}}}

    async def execute(*_args, structured, **_kwargs):
        structured.append({"score": "high"})
        return ("", _run(RunStatus.COMPLETED))

    runner.execute.side_effect = execute
    result, _scope = await _call(config={"structured_output_schema": schema})
    assert isinstance(result, Failed) and result.error.code == "STRUCTURED_OUTPUT_MISMATCH"
    # Never the value: the value is the agent's answer.
    assert result.error.message == "The answer does not match the schema"
    assert "high" not in str(result.error.details)


def test_a_step_published_with_a_lookahead_pattern_still_checks_the_rest():
    """A stored step's schema the validator cannot take runs with that pattern relaxed."""
    schema = {
        "type": "object",
        "properties": {"code": {"type": "string", "pattern": "^(?=A)[A-Z]+$"}},
        "required": ["code"],
    }

    assert agent_node._structured({"code": "lowercase"}, schema) == {"code": "lowercase"}
    missing = agent_node._structured({}, schema)
    assert isinstance(missing, Failed) and missing.error.code == "STRUCTURED_OUTPUT_MISMATCH"


_LOOKAHEAD_OVERRIDE = {
    "type": "object",
    "properties": {"code": {"type": "string", "pattern": "(a)\\1"}},
}


def test_publishing_refuses_a_step_schema_the_validator_cannot_take():
    config = AgentRunConfig.model_validate(
        {"agent": _AGENT, "structured_output_schema": _LOOKAHEAD_OVERRIDE}
    )

    problems = agent_node.check_config(config)

    assert [field for field, _ in problems] == ["structured_output_schema"]
    assert "/properties/code" in problems[0][1]


def test_publishing_refuses_an_inline_agents_answer_format_on_the_inline_field():
    config = AgentRunConfig.model_validate(
        {
            "inline": {**_SPEC, "output_schema": _LOOKAHEAD_OVERRIDE},
            "structured_output_schema": {
                "type": "object",
                "properties": {"x": {"$schema": "http://json-schema.org/draft-07/schema#"}},
            },
        }
    )

    problems = agent_node.check_config(config)

    assert [field for field, _ in problems] == ["structured_output_schema", "inline"]


def test_a_step_with_a_schema_the_validator_takes_has_no_config_problems():
    assert agent_node.check_config(AgentRunConfig.model_validate({"agent": _AGENT})) == []
    assert agent_node.check_config(MagicMock()) == []


async def test_a_stored_override_the_validator_cannot_take_still_passes_the_run_time_check(
    monkeypatch,
):
    """The dispatcher re-runs `check_resources` for a script call; the schema is not its subject."""
    registry = _registry(
        monkeypatch, get_pinned_spec=AsyncMock(return_value=(MagicMock(), MagicMock()))
    )
    ctx = Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
    )
    config = AgentRunConfig.model_validate(
        {"agent": _AGENT, "structured_output_schema": _LOOKAHEAD_OVERRIDE}
    )

    assert await agent_node.check_resources(MagicMock(), ctx, config) == []
    registry.get_pinned_spec.assert_awaited_once()


_SPEC = {"name": "Lead scorer", "instructions": "Score the lead from 0 to 10."}


def test_a_step_names_one_agent_never_none_or_both():
    with pytest.raises(ValidationError, match="configure one in this step"):
        AgentRunConfig.model_validate({})
    with pytest.raises(ValidationError, match="configure one in this step"):
        AgentRunConfig.model_validate({"agent": _AGENT, "inline": _SPEC})
    assert AgentRunConfig.model_validate({"inline": _SPEC}).inline is not None


async def test_an_agent_configured_here_runs_the_version_of_its_spec(runner, monkeypatch):
    """The step's own agent: its spec is published (or reused) by the service, and
    the run is the runner's like any other, with the step's ceiling on it."""
    agent_id, version_id = (uuid.uuid4(), uuid.uuid4())
    service = MagicMock(version_for=AsyncMock(return_value=(agent_id, version_id)))
    monkeypatch.setattr(agent_node, "WorkflowAgentService", lambda _db: service)
    runner.execute.return_value = ("8", _run(RunStatus.COMPLETED))
    dispatch = dataclasses.replace(_dispatch(), workflow_id=uuid.uuid4())
    with context.dispatching_as(dispatch):
        result = await agent_node.handle(
            AgentRunConfig.model_validate({"inline": _SPEC, "max_cost_usd": 0.25}),
            AgentRunInput(prompt="Score this lead"),
        )
    assert isinstance(result, Completed)
    kwargs = service.version_for.await_args.kwargs
    assert (kwargs["workflow_id"], kwargs["node_id"]) == (
        dispatch.workflow_id,
        dispatch.node_instance_id,
    )
    assert kwargs["spec"].name == "Lead scorer"
    assert runner.execute.await_args.args[1] == agent_id
    assert runner.execute.await_args.kwargs["version_id"] == version_id
    assert runner.execute.await_args.kwargs["run_limit_usd"] == Decimal("0.25")


async def test_a_catalog_agent_carries_no_ceiling_unless_the_step_sets_one(runner):
    runner.execute.return_value = ("ok", _run(RunStatus.COMPLETED))
    await _call()
    assert runner.execute.await_args.kwargs["run_limit_usd"] is None


async def test_an_agent_configured_here_runs_only_inside_its_workflow(runner):
    with context.dispatching_as(_dispatch()):
        result = await agent_node.handle(
            AgentRunConfig.model_validate({"inline": _SPEC}), AgentRunInput(prompt="x")
        )
    assert isinstance(result, Failed)
    assert result.error.code == "AGENT_NOT_CONFIGURED"
    runner.execute.assert_not_awaited()


async def test_a_spec_the_principal_cannot_publish_fails_the_step(runner, monkeypatch):
    from app.core.exceptions import BadRequestError

    refusal = BadRequestError(message="This agent cannot be published yet", details={})
    service = MagicMock(version_for=AsyncMock(side_effect=refusal))
    monkeypatch.setattr(agent_node, "WorkflowAgentService", lambda _db: service)
    dispatch = dataclasses.replace(_dispatch(), workflow_id=uuid.uuid4())
    with context.dispatching_as(dispatch):
        result = await agent_node.handle(
            AgentRunConfig.model_validate({"inline": _SPEC}), AgentRunInput(prompt="x")
        )
    assert isinstance(result, Failed)
    runner.execute.assert_not_awaited()


async def test_publishing_checks_a_spec_configured_here_as_an_agent_publish_would(monkeypatch):
    service = MagicMock(problems=AsyncMock(return_value=["No model selected"]))
    monkeypatch.setattr(agent_node, "WorkflowAgentService", lambda _db: service)
    config = AgentRunConfig.model_validate({"inline": _SPEC})
    problems = await agent_node.check_resources(MagicMock(), _dispatch().auth, config)
    assert problems == [("inline", "No model selected")]


async def test_a_catalog_agent_is_bounded_by_the_workflows_remaining_funds(runner):
    runner.execute.return_value = ("ok", _run(RunStatus.COMPLETED))
    with context.dispatching_as(
        dataclasses.replace(_dispatch(), budget_remaining=Decimal("0.125"))
    ):
        result = await agent_node.handle(
            AgentRunConfig.model_validate({"agent": _AGENT}), AgentRunInput(prompt="Go")
        )
    assert isinstance(result, Completed)
    assert runner.execute.await_args.kwargs["run_limit_usd"] == Decimal("0.125")


@pytest.mark.security
async def test_attachment_list_has_one_byte_budget_even_for_repeated_refs(monkeypatch):
    from app.workflows import files
    from app.workflows.contracts.io import FileRef

    monkeypatch.setattr(agent_node, "MAX_ATTACHMENT_BYTES", 6)
    reads: list[int] = []

    async def load(_ref: FileRef, *, max_bytes: int):
        if max_bytes < 4:
            return files.failed("FILE_TOO_LARGE", "Past the remaining attachment budget")
        reads.append(max_bytes)
        return files.StoredFile(data=b"1234", content_type="image/png", filename=None)

    loader = AsyncMock(side_effect=load)
    monkeypatch.setattr(files, "load", loader)
    ref = FileRef(file_id=uuid.uuid4(), content_type="image/png", byte_size=1)
    result = await agent_node._images((ref, ref))
    assert isinstance(result, Failed) and result.error.code == "FILE_TOO_LARGE"
    assert reads == [6]
    assert [call.kwargs["max_bytes"] for call in loader.call_args_list] == [6, 2]


@pytest.mark.security
async def test_a_resumed_agent_uses_only_the_current_workflow_headroom(runner, monkeypatch):
    prior = Decimal("2")
    runner.resume.return_value = SimpleNamespace(
        output="done", run=_run(RunStatus.COMPLETED, cost="2.25"), structured=None
    )
    monkeypatch.setattr(agent_node, "_cost_so_far", AsyncMock(return_value=prior))
    current = dataclasses.replace(_dispatch(uuid.uuid4()), budget_remaining=Decimal("1"))
    with context.dispatching_as(current):
        result = await agent_node.handle(
            AgentRunConfig.model_validate({"agent": _AGENT}), AgentRunInput(prompt="go")
        )
    assert isinstance(result, Completed)
    assert runner.resume.await_args.kwargs["run_limit_usd"] == Decimal("3")


@pytest.mark.security
@pytest.mark.parametrize("status", [RunStatus.GUARDRAIL_BLOCKED, RunStatus.COMPLETED])
@pytest.mark.parametrize("source", ["chat", "api", "legacy"])
async def test_a_refused_chat_step_marks_only_its_admitted_source_turn(
    runner, monkeypatch, status, source
):
    mark = AsyncMock()
    monkeypatch.setattr(conversation_repo, "mark_message_refused", mark)
    finished = _run(status)

    async def execute(*args, **kwargs):
        await kwargs["on_segment"](SimpleNamespace(run=finished))
        return ("", finished)

    runner.execute.side_effect = execute
    conversation_id, message_id = (uuid.uuid4(), uuid.uuid4())
    current = dataclasses.replace(
        _dispatch(),
        source_conversation_id=None if source == "api" else conversation_id,
        chat_source=context.ChatSource(conversation_id, message_id) if source == "chat" else None,
    )
    with context.dispatching_as(current):
        await agent_node.handle(
            AgentRunConfig.model_validate({"agent": _AGENT}), AgentRunInput(prompt="secret")
        )
    if status is RunStatus.GUARDRAIL_BLOCKED and source == "chat":
        assert mark.await_args.kwargs == {
            "message_id": message_id,
            "conversation_id": conversation_id,
        }
    else:
        mark.assert_not_awaited()


@pytest.mark.security
@pytest.mark.parametrize("identity", ["complete", "no-message", "no-conversation", "payload-only"])
def test_a_retry_source_comes_only_from_the_admitted_provenance(identity):
    from app.db.models.workflow_run import WorkflowRun
    from app.services.workflow_execution.dispatcher import _chat_source

    conversation_id, message_id = (uuid.uuid4(), uuid.uuid4())
    run = WorkflowRun(
        input={"conversation_id": str(conversation_id), "source_message_id": str(message_id)},
        reply_conversation_id=None,
        source_conversation_id=conversation_id
        if identity not in {"no-conversation", "payload-only"}
        else None,
        source_message_id=message_id if identity not in {"no-message", "payload-only"} else None,
    )
    assert _chat_source(run) == (
        context.ChatSource(conversation_id, message_id) if identity == "complete" else None
    )
    run.has_chat_source = True
    run.source_conversation_id = run.source_message_id = None
    assert _chat_source(run) == context.ChatSource(None, None)


@pytest.mark.security
@pytest.mark.parametrize("resumed", [False, True])
@pytest.mark.parametrize("late", [False, True])
@pytest.mark.parametrize("verdict", [True, None])
async def test_a_sibling_cannot_start_or_resume_after_the_shared_source_is_refused(
    runner, monkeypatch, resumed, late, verdict
):
    read = AsyncMock(side_effect=[False, verdict] if late and (not resumed) else [verdict])
    monkeypatch.setattr(conversation_repo, "message_refusal", read)
    monkeypatch.setattr(agent_node, "_cost_so_far", AsyncMock(return_value=Decimal(0)))
    attempted = runner.resume if resumed else runner.execute

    async def opening(*args, **kwargs):
        await kwargs["on_run_open"](_run(RunStatus.RUNNING))
        raise AssertionError("a refused source reached the agent")

    attempted.side_effect = opening
    current = dataclasses.replace(
        _dispatch(uuid.uuid4() if resumed else None),
        chat_source=context.ChatSource(uuid.uuid4(), uuid.uuid4()),
    )
    with context.dispatching_as(current):
        result = await agent_node.handle(
            AgentRunConfig.model_validate({"agent": _AGENT}), AgentRunInput(prompt="shared")
        )
    assert isinstance(result, Failed)
    assert result.error.code == "AGENT_GUARDRAIL_BLOCKED"
    assert attempted.await_count == (1 if late or resumed else 0)


@pytest.mark.security
@pytest.mark.parametrize("missing", ["message", "conversation", "both"])
async def test_a_deleted_source_stays_closed_without_a_message_to_mark(monkeypatch, missing):
    from app.agents.capabilities.guardrails import GuardrailBlocked
    from app.services.workflow_execution.agent_conversations import ChatSourceGuard

    mark = AsyncMock()
    monkeypatch.setattr(conversation_repo, "mark_message_refused", mark)
    guard = ChatSourceGuard(
        MagicMock(),
        context.ChatSource(
            None if missing in {"conversation", "both"} else uuid.uuid4(),
            None if missing in {"message", "both"} else uuid.uuid4(),
        ),
    )
    with pytest.raises(GuardrailBlocked):
        await guard.check()
    await guard.keep_refusal(SimpleNamespace(run=_run(RunStatus.GUARDRAIL_BLOCKED)))
    mark.assert_not_awaited()


_LIVE = {"agent_id": _AGENT["agent_id"], "follow_live": True}


def test_a_pin_names_a_version_or_follows_the_live_one_never_both_or_neither():
    for pin in (
        {"agent_id": _AGENT["agent_id"]},
        {"agent_id": _AGENT["agent_id"], "follow_live": False},
        {**_AGENT, "follow_live": True},
    ):
        with pytest.raises(ValidationError, match="version or follow the live one"):
            AgentRunConfig.model_validate({"agent": pin})
    live = AgentRunConfig.model_validate({"agent": _LIVE}).agent
    assert live is not None and live.follow_live and live.version_id is None
    legacy = AgentRunConfig.model_validate({"agent": _AGENT}).agent
    assert legacy is not None and not legacy.follow_live and legacy.version_id is not None


def _registry(monkeypatch: pytest.MonkeyPatch, **methods: AsyncMock) -> MagicMock:
    registry = MagicMock(**methods)
    monkeypatch.setattr(agent_node, "AgentRegistryService", lambda _db: registry)
    return registry


async def test_a_live_pin_runs_the_version_published_when_the_step_runs(runner, monkeypatch):
    """Resolved per run: a publish between two runs is the second run's version."""
    runner.execute.return_value = ("ok", _run(RunStatus.COMPLETED))
    first, second = uuid.uuid4(), uuid.uuid4()
    registry = _registry(
        monkeypatch,
        get_runnable_spec=AsyncMock(
            side_effect=[(MagicMock(), MagicMock(), first), (MagicMock(), MagicMock(), second)]
        ),
        get_pinned_spec=AsyncMock(),
    )

    for expected in (first, second):
        result, _ = await _call({"agent": _LIVE})
        assert isinstance(result, Completed)
        assert runner.execute.await_args.kwargs["version_id"] == expected
        assert agent_node.for_agent_step.await_args.kwargs["version_id"] == expected

    registry.get_pinned_spec.assert_not_awaited()
    assert registry.get_runnable_spec.await_args.args[1] == uuid.UUID(_AGENT["agent_id"])


@pytest.mark.security
@pytest.mark.parametrize(
    "refusal",
    [
        BadRequestError(message="Agent 'Scorer' is archived"),
        BadRequestError(message="Agent 'Scorer' has not been published yet"),
        NotFoundError(message="Agent not found"),
        AuthorizationError(message="Missing permission: agents:run"),
    ],
)
async def test_a_live_pin_the_agent_cannot_run_fails_the_step_and_never_falls_back(
    runner, monkeypatch, refusal
):
    registry = _registry(
        monkeypatch, get_runnable_spec=AsyncMock(side_effect=refusal), get_pinned_spec=AsyncMock()
    )

    result, _ = await _call({"agent": _LIVE})

    assert isinstance(result, Failed)
    assert result.error.message == refusal.message
    runner.execute.assert_not_awaited()
    registry.get_pinned_spec.assert_not_awaited()


async def test_publishing_refuses_a_live_pin_the_author_cannot_run(monkeypatch):
    registry = _registry(
        monkeypatch,
        get_runnable_spec=AsyncMock(
            side_effect=BadRequestError(message="Agent 'Scorer' has not been published yet")
        ),
        get_pinned_spec=AsyncMock(),
    )
    ctx = Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
    )

    problems = await agent_node.check_resources(
        MagicMock(), ctx, AgentRunConfig.model_validate({"agent": _LIVE})
    )

    assert problems == [("agent", "Agent 'Scorer' has not been published yet")]
    registry.get_pinned_spec.assert_not_awaited()


async def test_publishing_accepts_a_live_pin_the_author_can_run(monkeypatch):
    registry = _registry(
        monkeypatch,
        get_runnable_spec=AsyncMock(return_value=(MagicMock(), MagicMock(), uuid.uuid4())),
    )
    ctx = Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
    )

    assert (
        await agent_node.check_resources(
            MagicMock(), ctx, AgentRunConfig.model_validate({"agent": _LIVE})
        )
        == []
    )
    assert registry.get_runnable_spec.await_args.args[1:] == (uuid.UUID(_AGENT["agent_id"]),)


@pytest.mark.security
async def test_a_live_pin_on_a_switched_off_assistant_fails_through_the_real_registry(
    runner, monkeypatch
):
    """`get_runnable_spec` is the only gate live resolution has, so its own refusals count."""
    from app.services import agent_registry

    agent = SimpleNamespace(id=uuid.uuid4(), name="Architect", status="active")
    monkeypatch.setattr(
        agent_registry.AgentRegistryService, "get", AsyncMock(return_value=agent), raising=True
    )
    monkeypatch.setattr(
        agent_registry.organization_assistant_repo,
        "for_agent",
        AsyncMock(return_value=SimpleNamespace(enabled=False)),
    )
    pinned = AsyncMock()
    monkeypatch.setattr(agent_registry.AgentRegistryService, "get_pinned_spec", pinned)

    result, _ = await _call({"agent": _LIVE})

    assert isinstance(result, Failed)
    assert result.error.message == "The assistant is switched off in this organization"
    runner.execute.assert_not_awaited()
    pinned.assert_not_awaited()
