"""Approvals given inside a run, by something other than the approval queue.

A capability that answers `handle_deferred_tool_calls` - Harness `ApprovalReviewer`
is one - can approve a call the gate parked, and pydantic-ai then runs it again as
approved. The gate releases a gated call only on a decision recorded through the
run's approval channel, so such an approval stops the run naming the capability,
instead of parking the same call a second time and writing two rows for it.

`ctx.tool_call_approved` is no authority of its own: a resume replays every parked
call as approved, the rejected ones too, and only the channel knows which was which.
The voice bridge is the in-run approver that decides through the channel, and it
keeps working.
"""

import uuid
from collections.abc import Sequence
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic_ai import Agent, DeferredToolRequests, RunContext
from pydantic_ai.capabilities import AbstractCapability, HandleDeferredToolCalls
from pydantic_ai.messages import (
    ModelMessage,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.tools import DeferredToolResults, ToolApproved, ToolDenied
from pydantic_ai_harness.approval_reviewer import ApprovalReviewer

from app.agents.approval import ApprovalGranted, ApprovalPending, ApprovalRejected, ApprovalRequest
from app.agents.capabilities.approval import ApprovalGate
from app.agents.capabilities.subagents import ActingDelegate
from app.agents.deps import AgentDeps
from app.core.exceptions import ApprovedOutsideTheQueueError
from app.services.agent_runner import AgentRunnerService, ApprovalChannel

pytestmark = [pytest.mark.anyio, pytest.mark.security]

ARGS = {"to": "team@example.com"}


def _caller(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    if any(isinstance(part, ToolReturnPart) for message in messages for part in message.parts):
        return ModelResponse(parts=[TextPart("done")])
    return ModelResponse(parts=[ToolCallPart("send_email", ARGS, tool_call_id="call-1")])


def _no_risk(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {"response": "no"})])


def _channel() -> ApprovalChannel:
    return ApprovalChannel(organization_id=uuid.uuid4(), agent_id=uuid.uuid4(), run_id=uuid.uuid4())


def _agent(
    sent: list[str], *capabilities: AbstractCapability[AgentDeps]
) -> Agent[AgentDeps, object]:
    agent: Agent[AgentDeps, object] = Agent(
        FunctionModel(_caller),
        deps_type=AgentDeps,
        output_type=[str, DeferredToolRequests],
        capabilities=[ApprovalGate(gate_every_tool=True), *capabilities],
    )

    @agent.tool_plain
    def send_email(to: str) -> str:
        sent.append(to)
        return "sent"

    return agent


def _deps(channel: ApprovalChannel) -> AgentDeps:
    return AgentDeps(run_id=channel.run_id, request_approval=channel)


async def test_an_approval_from_an_in_run_reviewer_stops_the_run_naming_it() -> None:
    channel = _channel()
    sent: list[str] = []
    reviewer = ApprovalReviewer(FunctionModel(_no_risk), tools="all", question="Is this risky?")

    with pytest.raises(ApprovedOutsideTheQueueError) as raised:
        await _agent(sent, reviewer).run("email the team", deps=_deps(channel))

    assert sent == []
    assert "one of: ApprovalReviewer" in raised.value.message
    assert raised.value.details == {
        "tool": "send_email",
        "tool_call_id": "call-1",
        "approvers": ["ApprovalReviewer"],
    }
    assert "team@example.com" not in raised.value.message
    assert list(channel.parked.values()) == ["call-1"]
    assert [entry.tool_call_id for entry in channel.requested] == ["call-1"]


async def test_the_one_call_writes_one_row() -> None:
    channel = _channel()
    reviewer = ApprovalReviewer(FunctionModel(_no_risk), tools="all", question="Is this risky?")
    with pytest.raises(ApprovedOutsideTheQueueError):
        await _agent([], reviewer).run("email the team", deps=_deps(channel))
    service = AgentRunnerService(MagicMock())

    with (
        patch(
            "app.services.agent_runner.agent_repo.existing_ids_locked",
            new=AsyncMock(return_value=set()),
        ),
        patch.object(service.approvals, "request", new=AsyncMock()) as written,
    ):
        await service._write_approvals(MagicMock(approvals=channel), include_pending=True)

    assert [call.kwargs["tool_call_id"] for call in written.await_args_list] == ["call-1"]


async def test_a_gated_call_with_no_in_run_approver_still_parks_once() -> None:
    channel = _channel()
    sent: list[str] = []

    result = await _agent(sent).run("email the team", deps=_deps(channel))

    assert isinstance(result.output, DeferredToolRequests)
    assert [call.tool_call_id for call in result.output.approvals] == ["call-1"]
    assert list(channel.parked.values()) == ["call-1"]
    assert sent == []


async def test_an_in_run_approver_that_decides_through_the_channel_runs_the_call_once() -> None:
    """The voice bridge's contract: take the parked entry, record the grant, then approve."""
    channel = _channel()
    sent: list[str] = []

    async def bridge(
        ctx: RunContext[AgentDeps], requests: DeferredToolRequests
    ) -> DeferredToolResults:
        for call in requests.approvals:
            parked = next(p for p in channel.requested if p.tool_call_id == call.tool_call_id)
            channel.requested.remove(parked)
            channel.parked.pop(str(parked.approval_id))
            channel.decided[call.tool_call_id] = ApprovalGranted(parked.tool_args)
        return requests.build_results(
            approvals={call.tool_call_id: ToolApproved() for call in requests.approvals}
        )

    result = await _agent(sent, HandleDeferredToolCalls(handler=bridge)).run(
        "email the team", deps=_deps(channel)
    )

    assert result.output == "done"
    assert sent == ["team@example.com"]
    assert channel.parked == {}
    assert channel.requested == []


async def test_an_in_run_denial_runs_nothing_and_parks_nothing_twice() -> None:
    channel = _channel()
    sent: list[str] = []

    async def deny(
        ctx: RunContext[AgentDeps], requests: DeferredToolRequests
    ) -> DeferredToolResults:
        return requests.build_results(
            approvals={c.tool_call_id: ToolDenied("no") for c in requests.approvals}
        )

    result = await _agent(sent, HandleDeferredToolCalls(handler=deny)).run(
        "email the team", deps=_deps(channel)
    )

    assert result.output == "done"
    assert sent == []
    assert list(channel.parked.values()) == ["call-1"]


async def _resume(channel: ApprovalChannel, sent: list[str]) -> object:
    agent = _agent(sent)
    parked = await agent.run("email the team", deps=_deps(_channel()))
    assert isinstance(parked.output, DeferredToolRequests)
    result = await agent.run(
        message_history=parked.all_messages(),
        deferred_tool_results=DeferredToolResults(approvals={"call-1": ToolApproved()}),
        deps=_deps(channel),
    )
    return result.output


async def test_a_resume_with_a_persons_grant_runs_the_call_once() -> None:
    channel = _channel()
    channel.decided["call-1"] = ApprovalGranted(ARGS)
    sent: list[str] = []

    assert await _resume(channel, sent) == "done"

    assert sent == ["team@example.com"]
    assert channel.parked == {}


async def test_a_resume_with_a_persons_rejection_runs_nothing_though_replayed_as_approved() -> None:
    channel = _channel()
    channel.decided["call-1"] = ApprovalRejected("not today")
    sent: list[str] = []

    assert await _resume(channel, sent) == "done"

    assert sent == []
    assert channel.parked == {}


def _request(*, approved_in_run: Sequence[str] | None = None) -> ApprovalRequest:
    return ApprovalRequest(
        capability_id=None,
        tool_name="send_email",
        tool_call_id="call-1",
        tool_args=ARGS,
        approved_in_run=None if approved_in_run is None else tuple(approved_in_run),
    )


async def test_asking_again_about_a_recorded_call_records_nothing_new() -> None:
    channel = _channel()
    assert isinstance(await channel(_request()), ApprovalPending)

    assert isinstance(await channel(_request()), ApprovalPending)

    assert len(channel.parked) == 1
    assert len(channel.requested) == 1


async def test_a_call_that_ran_under_standing_consent_is_recorded_again_when_asked_again() -> None:
    """Nothing waits on a consented call, so asking again is a second execution with its own row."""
    channel = _channel()
    channel.standing_consent_by = uuid.uuid4()
    assert isinstance(await channel(_request()), ApprovalGranted)

    assert isinstance(
        await channel(_request(approved_in_run=("ApprovalReviewer",))), ApprovalGranted
    )

    assert channel.parked == {}
    assert len(channel.requested) == 2


async def test_an_approval_outside_the_queue_with_no_named_approver_still_stops() -> None:
    channel = _channel()
    await channel(_request())

    with pytest.raises(ApprovedOutsideTheQueueError) as raised:
        await channel(_request(approved_in_run=()))

    assert raised.value.details["approvers"] == []
    assert len(channel.requested) == 1


async def test_the_same_call_id_at_two_delegate_levels_parks_once_at_each() -> None:
    channel = _channel()
    delegate = ActingDelegate(name="researcher", task_id="task-1", agent_id=None, depth=1)
    await channel(_request())

    with patch("app.services.agent_runner.acting_delegate", return_value=delegate):
        assert isinstance(await channel(_request()), ApprovalPending)
        with pytest.raises(ApprovedOutsideTheQueueError):
            await channel(_request(approved_in_run=("ApprovalReviewer",)))

    assert sorted(entry.task_id or "" for entry in channel.requested) == ["", "task-1"]


def test_a_run_without_a_capability_tree_names_no_approver() -> None:
    from types import SimpleNamespace
    from typing import cast

    from app.agents.capabilities.approval._capability import _deferred_call_approvers

    ctx = cast(RunContext[AgentDeps], SimpleNamespace(root_capability=None))
    assert _deferred_call_approvers(ctx) == ()
