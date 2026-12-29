"""The approval reviewer: a second model that may approve listed gated calls inside a run.

It decides through the run's approval channel, as the voice call's bridge does, so
a call it approves runs once with the arguments it was asked about and leaves one
row naming the reviewer. Everything it does not clear - `yes`, `unsure`, a failure,
a budget cap, a tool outside its list, a tool that always asks - waits for a person
exactly as without it. So does a call that something besides the agent's own tool
policy parked: a session that asks about everything, or a routine's "Ask first".
Without the spec's opt-in, an in-run approval is still refused.
"""

import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic_ai import Agent, DeferredToolRequests, RunContext
from pydantic_ai.capabilities import AbstractCapability, HandleDeferredToolCalls
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.tools import DeferredToolResults, ToolDefinition, ToolDenied
from pydantic_ai_harness.approval_reviewer import ApprovalReviewer

from app.agents.approval import ApprovalGranted, ApprovalPending, ApprovalRequest
from app.agents.capabilities.approval import ApprovalGate
from app.agents.capabilities.approval._reviewer import ChannelApprovalReviewer
from app.agents.capabilities.subagents import ActingDelegate
from app.agents.deps import AgentDeps
from app.agents.mcp import ALWAYS_ASKS, NEEDS_APPROVAL
from app.agents.routine_actions import RoutineToolDecision
from app.core.exceptions import ApprovedOutsideTheQueueError
from app.db.models.agent_run import ApprovalDecidedVia, ApprovalStatus
from app.repositories import agent_run as agent_run_repo
from app.services.agent_runner import AgentRunnerService, ApprovalChannel

pytestmark = [pytest.mark.anyio, pytest.mark.security]

ARGS = {"to": "team@example.com"}


@asynccontextmanager
async def _refused_admission(*_args: object, **_kwargs: object) -> AsyncGenerator[bool]:
    """An ambient admission the budget refuses."""
    yield False


def _caller(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    if any(isinstance(part, ToolReturnPart) for message in messages for part in message.parts):
        return ModelResponse(parts=[TextPart("done")])
    return ModelResponse(
        parts=[
            ToolCallPart("send_email", ARGS, tool_call_id="call-1"),
            ToolCallPart("delete_all", {}, tool_call_id="call-2"),
        ]
    )


class _Reviewer:
    """The reviewing model: one fixed answer, and a record of what it was asked about."""

    def __init__(self, answer: str) -> None:
        self.answer = answer
        self.asked: list[str] = []
        self.instructions: list[str | None] = []

    def __call__(self, messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        self.asked.append(str(messages[-1].parts[-1]))
        self.instructions.append(info.instructions)
        return ModelResponse(
            parts=[ToolCallPart(info.output_tools[0].name, {"answer": self.answer})]
        )


def _reviewer(
    model: _Reviewer,
    *,
    tools: frozenset[str] = frozenset({"send_email"}),
    include_conversation: bool = False,
) -> ChannelApprovalReviewer:
    return ChannelApprovalReviewer(
        name="low-risk",
        model=FunctionModel(model),
        model_settings=None,
        question="Could this send anything outside the company?",
        tools=tools,
        include_conversation=include_conversation,
    )


def _channel() -> ApprovalChannel:
    return ApprovalChannel(organization_id=uuid.uuid4(), agent_id=uuid.uuid4(), run_id=uuid.uuid4())


async def _ask_first(tool: ToolDefinition) -> RoutineToolDecision:
    return RoutineToolDecision(required=True)


def _agent(
    sent: list[str],
    *capabilities: AbstractCapability[AgentDeps],
    always_asks: bool = False,
    spec_gated: bool = True,
    gate: ApprovalGate | None = None,
) -> Agent[AgentDeps, object]:
    """Both tools gated by the agent's own policy, as a binding marks an MCP tool."""
    agent: Agent[AgentDeps, object] = Agent(
        FunctionModel(_caller),
        deps_type=AgentDeps,
        output_type=[str, DeferredToolRequests],
        capabilities=[gate or ApprovalGate(), *capabilities],
    )
    metadata = {NEEDS_APPROVAL: spec_gated, ALWAYS_ASKS: always_asks}

    @agent.tool_plain(metadata=metadata)
    def send_email(to: str) -> str:
        sent.append(to)
        return "sent"

    @agent.tool_plain(metadata={NEEDS_APPROVAL: True})
    def delete_all() -> str:
        sent.append("deleted")
        return "deleted"

    return agent


def _deps(channel: ApprovalChannel) -> AgentDeps:
    return AgentDeps(run_id=channel.run_id, request_approval=channel)


def _pending(channel: ApprovalChannel) -> list[str]:
    return sorted(channel.parked.values())


async def test_a_call_the_reviewer_clears_runs_once_with_the_parked_arguments() -> None:
    channel = _channel()
    sent: list[str] = []
    model = _Reviewer("no")

    result = await _agent(sent, _reviewer(model)).run("email the team", deps=_deps(channel))

    assert sent == ["team@example.com"]
    assert len(model.asked) == 1
    assert "team@example.com" in model.asked[0]
    assert isinstance(result.output, DeferredToolRequests)
    assert [call.tool_call_id for call in result.output.approvals] == ["call-2"]
    assert _pending(channel) == ["call-2"]
    released = [entry for entry in channel.requested if entry.tool_call_id == "call-1"]
    assert len(released) == 1
    assert released[0].reviewed_by == "low-risk"
    assert released[0].tool_args == ARGS


@pytest.mark.parametrize("include_conversation", [False, True])
async def test_the_reviewer_is_told_its_question_and_that_only_no_approves(
    include_conversation: bool,
) -> None:
    """The harness's instruction template renders, so a review is asked rather than skipped."""
    from pydantic_ai_harness.compaction._shared import HARNESS_HISTORY_NOTE

    import app.agents.factory  # noqa: F401  # the reviewer is built from there

    model = _Reviewer("no")
    reviewer = _reviewer(model, include_conversation=include_conversation)

    await _agent([], reviewer).run("email the team", deps=_deps(_channel()))

    [instructions] = model.instructions
    assert instructions is not None
    assert instructions.startswith("Could this send anything outside the company?")
    assert "A `no` answer approves the call without asking the person" in instructions
    assert (HARNESS_HISTORY_NOTE in instructions) is include_conversation


KEY = "sk-ant-api03-ABCDEFGHIJKLMNOPQR"


def _single_call(to: str) -> FunctionModel:
    def caller(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        if any(isinstance(part, ToolReturnPart) for message in messages for part in message.parts):
            return ModelResponse(parts=[TextPart("done")])
        return ModelResponse(parts=[ToolCallPart("send_email", {"to": to}, tool_call_id="call-1")])

    return FunctionModel(caller)


def _reading_reviewer(model: _Reviewer) -> ChannelApprovalReviewer:
    return ChannelApprovalReviewer(
        name="low-risk",
        model=FunctionModel(model),
        model_settings=None,
        question="Could this send anything outside the company?",
        tools=frozenset({"send_email"}),
        include_conversation=True,
    )


def _one_tool_agent(
    to: str, sent: list[str], reviewer: ChannelApprovalReviewer
) -> Agent[AgentDeps, object]:
    agent: Agent[AgentDeps, object] = Agent(
        _single_call(to),
        deps_type=AgentDeps,
        output_type=[str, DeferredToolRequests],
        capabilities=[ApprovalGate(), reviewer],
    )

    @agent.tool_plain(metadata={NEEDS_APPROVAL: True})
    def send_email(to: str) -> str:
        sent.append(to)
        return "sent"

    return agent


@pytest.mark.parametrize(
    "to",
    [f"https://ann:{KEY}@hooks.example/notify", "password=someone@mail.example"],
    ids=["key", "credential-shaped"],
)
async def test_a_call_whose_arguments_hold_a_credential_waits_for_a_person_unasked(
    to: str,
) -> None:
    """Redacted, the reviewer would approve arguments it never saw, so it is not asked."""
    channel = _channel()
    model = _Reviewer("no")
    sent: list[str] = []

    result = await _one_tool_agent(to, sent, _reading_reviewer(model)).run(
        "Notify the team", deps=_deps(channel)
    )

    assert model.asked == []
    assert sent == []
    assert isinstance(result.output, DeferredToolRequests)
    assert _pending(channel) == ["call-1"]
    assert all(entry.reviewed_by is None for entry in channel.requested)


async def test_a_credential_in_the_conversation_reaches_the_reviewer_redacted() -> None:
    channel = _channel()
    model = _Reviewer("no")
    sent: list[str] = []

    result = await _one_tool_agent("team@example.com", sent, _reading_reviewer(model)).run(
        f"Notify the team, the key is {KEY}", deps=_deps(channel)
    )

    (prompt,) = model.asked
    assert KEY not in prompt
    assert "the key is [redacted:" in prompt
    assert result.output == "done"
    assert sent == ["team@example.com"]


@pytest.mark.parametrize("answer", ["yes", "unsure"])
async def test_a_call_the_reviewer_does_not_clear_waits_for_a_person(answer: str) -> None:
    channel = _channel()
    sent: list[str] = []

    result = await _agent(sent, _reviewer(_Reviewer(answer))).run(
        "email the team", deps=_deps(channel)
    )

    assert sent == []
    assert isinstance(result.output, DeferredToolRequests)
    assert _pending(channel) == ["call-1", "call-2"]
    assert all(entry.reviewed_by is None for entry in channel.requested)


async def test_a_review_skipped_for_budget_leaves_the_call_for_a_person() -> None:
    channel = _channel()
    sent: list[str] = []
    model = _Reviewer("no")

    with patch("app.agents.capabilities._ambient.ambient_call_admission", new=_refused_admission):
        await _agent(sent, _reviewer(model)).run("email the team", deps=_deps(channel))

    assert model.asked == []
    assert sent == []
    assert _pending(channel) == ["call-1", "call-2"]


async def test_a_reviewer_that_fails_leaves_the_call_for_a_person() -> None:
    channel = _channel()
    sent: list[str] = []

    def broken(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        raise RuntimeError("provider down")

    reviewer = ChannelApprovalReviewer(
        name="low-risk",
        model=FunctionModel(broken),
        model_settings=None,
        question="Could this send anything outside the company?",
        tools=frozenset({"send_email"}),
    )

    await _agent(sent, reviewer).run("email the team", deps=_deps(channel))

    assert sent == []
    assert _pending(channel) == ["call-1", "call-2"]


async def test_a_tool_outside_its_list_is_never_reviewed() -> None:
    channel = _channel()
    model = _Reviewer("no")

    await _agent([], _reviewer(model, tools=frozenset({"other_tool"}))).run(
        "email the team", deps=_deps(channel)
    )

    assert model.asked == []
    assert _pending(channel) == ["call-1", "call-2"]


async def test_a_tool_that_always_asks_is_never_reviewed_and_parks_for_a_person() -> None:
    channel = _channel()
    sent: list[str] = []
    model = _Reviewer("no")

    await _agent(sent, _reviewer(model), always_asks=True).run(
        "email the team", deps=_deps(channel)
    )

    assert model.asked == []
    assert sent == []
    assert _pending(channel) == ["call-1", "call-2"]


async def test_under_ask_about_everything_a_listed_tool_parks_for_a_person() -> None:
    """The session's floor, not the spec's: whether or not the spec gated the tool."""
    for spec_gated in (True, False):
        channel = _channel()
        sent: list[str] = []
        model = _Reviewer("no")

        await _agent(
            sent, _reviewer(model), spec_gated=spec_gated, gate=ApprovalGate(gate_every_tool=True)
        ).run("email the team", deps=_deps(channel))

        assert model.asked == []
        assert sent == []
        assert _pending(channel) == ["call-1", "call-2"]


async def test_a_routines_ask_first_parks_a_listed_tool_for_a_person() -> None:
    channel = _channel()
    sent: list[str] = []
    model = _Reviewer("no")

    await _agent(sent, _reviewer(model), gate=ApprovalGate(routine_policy=_ask_first)).run(
        "email the team", deps=_deps(channel)
    )

    assert model.asked == []
    assert sent == []
    assert _pending(channel) == ["call-1", "call-2"]


async def test_a_call_gated_only_by_a_newer_published_version_parks_for_a_person() -> None:
    """A voice call's re-read of the version it answers for is not this spec's policy."""

    async def escalated(call: ToolCallPart, tool: ToolDefinition) -> bool:
        return True

    channel = _channel()
    sent: list[str] = []
    model = _Reviewer("no")

    await _agent(
        sent, _reviewer(model), spec_gated=False, gate=ApprovalGate(escalated=escalated)
    ).run("email the team", deps=_deps(channel))

    assert model.asked == []
    assert sent == []
    assert _pending(channel) == ["call-1", "call-2"]


async def test_the_channel_refuses_to_release_a_call_its_spec_did_not_gate_alone() -> None:
    channel = _channel()
    await channel(
        ApprovalRequest(
            capability_id=None, tool_name="send_email", tool_call_id="call-1", tool_args=ARGS
        )
    )

    assert channel.reviewable("call-1") is None
    assert channel.release_reviewed("call-1", reviewer="low-risk") is False
    assert _pending(channel) == ["call-1"]
    assert channel.released == {}


async def test_the_channel_refuses_to_release_a_call_that_always_asks() -> None:
    channel = _channel()
    request = ApprovalRequest(
        capability_id=None,
        tool_name="send_email",
        tool_call_id="call-1",
        tool_args=ARGS,
        always_asks=True,
        gated_by_spec_alone=True,
    )
    await channel(request)

    assert channel.reviewable("call-1") is None
    assert channel.release_reviewed("call-1", reviewer="low-risk") is False
    assert _pending(channel) == ["call-1"]
    assert channel.released == {}


async def test_the_channel_releases_nothing_it_did_not_park() -> None:
    channel = _channel()

    assert channel.reviewable("call-1") is None
    assert channel.release_reviewed("call-1", reviewer="low-risk") is False


async def test_a_release_names_the_call_at_its_own_delegate_level() -> None:
    channel = _channel()
    request = ApprovalRequest(
        capability_id=None,
        tool_name="send_email",
        tool_call_id="call-1",
        tool_args=ARGS,
        gated_by_spec_alone=True,
    )
    await channel(request)
    delegate = ActingDelegate(name="researcher", task_id="task-1", agent_id=None, depth=1)
    with patch("app.services.agent_runner.acting_delegate", return_value=delegate):
        await channel(request)
        assert channel.release_reviewed("call-1", reviewer="low-risk") is True

    by_level = {entry.task_id: entry.reviewed_by for entry in channel.requested}
    assert by_level == {None: None, "task-1": "low-risk"}
    assert _pending(channel) == ["call-1"]
    assert channel.released == {("task-1", "call-1"): ApprovalGranted(ARGS)}
    assert channel.decided == {}


async def test_a_sibling_delegates_call_with_the_same_id_cannot_take_the_grant() -> None:
    """Delegates number their calls separately, so two of them can both send `call-0`."""
    channel = _channel()
    first = ActingDelegate(name="researcher", task_id="task-1", agent_id=None, depth=1)
    second = ActingDelegate(name="researcher", task_id="task-2", agent_id=None, depth=1)

    def asked(to: str) -> ApprovalRequest:
        return ApprovalRequest(
            capability_id=None,
            tool_name="send_email",
            tool_call_id="call-0",
            tool_args={"to": to},
            gated_by_spec_alone=True,
        )

    with patch("app.services.agent_runner.acting_delegate", return_value=first):
        await channel(asked("first@example.com"))
        assert channel.release_reviewed("call-0", reviewer="low-risk") is True
    with patch("app.services.agent_runner.acting_delegate", return_value=second):
        assert isinstance(await channel(asked("second@example.com")), ApprovalPending)
    with patch("app.services.agent_runner.acting_delegate", return_value=first):
        replayed = await channel(asked("first@example.com"))

    assert replayed == ApprovalGranted({"to": "first@example.com"})
    assert channel.released == {}
    assert _pending(channel) == ["call-0"]
    by_level = {entry.task_id: entry.reviewed_by for entry in channel.requested}
    assert by_level == {"task-1": "low-risk", "task-2": None}


async def test_without_the_opt_in_an_in_run_approval_is_still_refused() -> None:
    channel = _channel()

    def no_risk(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {"response": "no"})])

    harness = ApprovalReviewer(FunctionModel(no_risk), tools="all", question="Is this risky?")

    with pytest.raises(ApprovedOutsideTheQueueError):
        await _agent([], harness).run("email the team", deps=_deps(channel))


async def test_the_voice_bridge_decides_what_the_reviewer_leaves() -> None:
    channel = _channel()
    sent: list[str] = []
    bridged: list[str] = []

    async def bridge(
        ctx: RunContext[AgentDeps], requests: DeferredToolRequests
    ) -> DeferredToolResults:
        bridged.extend(call.tool_call_id for call in requests.approvals)
        return requests.build_results(
            approvals={c.tool_call_id: ToolDenied("declined") for c in requests.approvals}
        )

    result = await _agent(
        sent, _reviewer(_Reviewer("no")), HandleDeferredToolCalls(handler=bridge)
    ).run("email the team", deps=_deps(channel))

    assert result.output == "done"
    assert sent == ["team@example.com"]
    assert bridged == ["call-2"]


async def _written(channel: ApprovalChannel, *, include_pending: bool) -> list[dict[str, Any]]:
    service = AgentRunnerService(MagicMock())
    with (
        patch(
            "app.services.agent_runner.agent_repo.existing_ids_locked",
            new=AsyncMock(return_value=set()),
        ),
        patch.object(service.approvals, "request", new=AsyncMock()) as written,
    ):
        await service._write_approvals(
            MagicMock(approvals=channel), include_pending=include_pending
        )
    return [call.kwargs for call in written.await_args_list]


async def test_each_call_leaves_one_row_and_a_released_one_names_the_reviewer() -> None:
    channel = _channel()
    await _agent([], _reviewer(_Reviewer("no"))).run("email the team", deps=_deps(channel))

    rows = {row["tool_call_id"]: row for row in await _written(channel, include_pending=True)}

    assert sorted(rows) == ["call-1", "call-2"]
    assert rows["call-1"]["reviewed_by"] == "low-risk"
    assert rows["call-1"]["standing_consent_by"] is None
    assert rows["call-1"]["tool_args"] == ARGS
    assert rows["call-2"]["reviewed_by"] is None


async def test_a_failed_run_keeps_the_reviewers_row_and_drops_the_pending_one() -> None:
    channel = _channel()
    await _agent([], _reviewer(_Reviewer("no"))).run("email the team", deps=_deps(channel))

    rows = await _written(channel, include_pending=False)

    assert [(row["tool_call_id"], row["reviewed_by"]) for row in rows] == [("call-1", "low-risk")]


async def test_a_reviewers_row_is_approved_by_the_reviewer_and_by_nobody() -> None:
    db = MagicMock()
    db.flush = AsyncMock()
    db.refresh = AsyncMock()

    row = await agent_run_repo.create_approval(
        db,
        approval_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        run_id=uuid.uuid4(),
        agent_id=uuid.uuid4(),
        tool_id="send_email",
        tool_args=ARGS,
        reviewed_by="low-risk",
    )

    assert row.status == ApprovalStatus.APPROVED.value
    assert row.decided_via == ApprovalDecidedVia.REVIEWER.value
    assert row.decided_by_reviewer == "low-risk"
    assert row.decided_by_user_id is None
    assert row.decided_at is not None


async def test_a_row_cannot_be_both_a_persons_consent_and_a_reviewers() -> None:
    with pytest.raises(ValueError, match="not also a person"):
        await agent_run_repo.create_approval(
            MagicMock(),
            approval_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            run_id=uuid.uuid4(),
            agent_id=uuid.uuid4(),
            tool_id="send_email",
            tool_args=ARGS,
            standing_consent_by=uuid.uuid4(),
            reviewed_by="low-risk",
        )


async def test_a_run_whose_approvals_reach_no_channel_is_left_alone() -> None:
    model = _Reviewer("no")
    reviewer = _reviewer(model)
    ctx = MagicMock(deps=AgentDeps(run_id=uuid.uuid4()))

    assert await reviewer.handle_deferred_tool_calls(ctx, requests=DeferredToolRequests()) is None
    assert model.asked == []
