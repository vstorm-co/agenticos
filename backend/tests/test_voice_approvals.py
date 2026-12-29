"""Approvals in a call: decided by the person on it, through the socket (#54)."""

import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from pydantic_ai.messages import ToolCallPart
from pydantic_ai.tools import DeferredToolRequests, ToolApproved, ToolDenied

from app.agents.approval import ApprovalGranted, ApprovalPending, ApprovalRequest
from app.agents.capabilities.subagents import ActingDelegate
from app.services.agent_runner import ApprovalChannel
from app.services.voice.approvals import VoiceApprovalBridge

# The module name is in `test_security_marker.py`'s net, and every test here is
# about who may decide what a call runs: the whole module is a security index.
pytestmark = [pytest.mark.anyio, pytest.mark.security]
_MODULE = "app.services.voice.approvals"


@asynccontextmanager
async def _sessions():
    yield MagicMock()


def _channel() -> ApprovalChannel:
    return ApprovalChannel(organization_id=uuid4(), agent_id=uuid4(), run_id=uuid4())


async def _park(
    channel: ApprovalChannel, tool_call_id: str, args: dict, *, always_asks: bool = False
) -> None:
    decision = await channel(
        ApprovalRequest(
            capability_id="email",
            tool_name="send_invoice",
            tool_call_id=tool_call_id,
            tool_args=args,
            always_asks=always_asks,
        )
    )
    assert isinstance(decision, ApprovalPending)


def _requests(tool_call_id: str, args: dict) -> DeferredToolRequests:
    return DeferredToolRequests(
        approvals=[ToolCallPart(tool_name="send_invoice", args=args, tool_call_id=tool_call_id)]
    )


def _bridge(channel, *, decider=SimpleNamespace(), timeout=5.0):
    frames: list[tuple[str, dict]] = []

    async def send(frame):
        # As the wire carries it: the kind, then only the fields the frame was built with.
        frames.append(
            (frame.type, frame.model_dump(mode="json", exclude_unset=True, exclude={"type"}))
        )

    bridge = VoiceApprovalBridge(
        sessions=_sessions,
        decider=decider,
        send=send,
        heard=lambda: "send an invoice for 120 euros to Ahmad",
        timeout=timeout,
    )
    bridge.attach(channel)
    return bridge, frames


@pytest.fixture(autouse=True)
def _rows():
    with (
        patch(f"{_MODULE}.ApprovalService.request", new=AsyncMock()) as requested,
        patch(f"{_MODULE}.ApprovalService.decide", new=AsyncMock()) as decided,
        patch(f"{_MODULE}.ApprovalService.expire_now", new=AsyncMock()) as expired,
    ):
        yield SimpleNamespace(requested=requested, decided=decided, expired=expired)


def _at(task_id: str | None):
    """Run as the delegate `task_id`, or as the run's own agent for `None`."""
    delegate = (
        None
        if task_id is None
        else ActingDelegate(name="researcher", task_id=task_id, agent_id=None, depth=1)
    )
    return patch("app.services.agent_runner.acting_delegate", return_value=delegate)


async def _replay(channel: ApprovalChannel, task_id: str | None, args: dict):
    with _at(task_id):
        return await channel(
            ApprovalRequest(
                capability_id="email",
                tool_name="send_invoice",
                tool_call_id="call-0",
                tool_args=args,
            )
        )


async def _approve_at(channel: ApprovalChannel, task_id: str | None, args: dict) -> dict:
    """The caller approves the call `task_id` asks about; returns what they were shown."""
    bridge, frames = _bridge(channel)
    with _at(task_id):
        handler = asyncio.create_task(bridge(MagicMock(), _requests("call-0", args)))
        await asyncio.sleep(0)
        shown = frames[0][1]
        assert await bridge.decide(shown["id"], approve=True)
        results = await handler
    assert isinstance(results.approvals["call-0"], ToolApproved)
    return shown


async def test_an_approval_grants_exactly_the_shown_arguments_once():
    channel = _channel()
    args = {"customer": "Ahmad", "amount_eur": 120}
    await _park(channel, "call_1", args)
    bridge, frames = _bridge(channel)

    handler = asyncio.create_task(bridge(MagicMock(), _requests("call_1", args)))
    await asyncio.sleep(0)
    shown = frames[0][1]
    assert frames[0][0] == "approval_required"
    assert shown["args"] == args and shown["tool"] == "send_invoice"
    assert shown["said"] == "send an invoice for 120 euros to Ahmad"

    assert await bridge.decide(shown["id"], approve=True)
    results = await handler

    assert isinstance(results.approvals["call_1"], ToolApproved)
    granted = await channel(
        ApprovalRequest(
            capability_id="email", tool_name="send_invoice", tool_call_id="call_1", tool_args=args
        )
    )
    assert granted == ApprovalGranted(args, by_person=True)
    again = await channel(
        ApprovalRequest(
            capability_id="email", tool_name="send_invoice", tool_call_id="call_2", tool_args=args
        )
    )
    assert isinstance(again, ApprovalPending)


async def test_the_parked_call_is_written_by_the_bridge_not_again_by_finish():
    channel = _channel()
    await _park(channel, "call_1", {"a": 1})
    bridge, frames = _bridge(channel)
    handler = asyncio.create_task(bridge(MagicMock(), _requests("call_1", {"a": 1})))
    await asyncio.sleep(0)
    await bridge.decide(frames[0][1]["id"], approve=False)
    results = await handler

    assert isinstance(results.approvals["call_1"], ToolDenied)
    assert channel.requested == [] and channel.parked == {}


async def test_no_decision_in_time_is_expired_with_nobody_named(_rows):
    channel = _channel()
    await _park(channel, "call_1", {"a": 1})
    bridge, frames = _bridge(channel, timeout=0.01)

    results = await bridge(MagicMock(), _requests("call_1", {"a": 1}))

    assert isinstance(results.approvals["call_1"], ToolDenied)
    _rows.expired.assert_awaited_once()
    assert frames[-1] == ("approval_settled", {"id": frames[0][1]["id"], "outcome": "expired"})


async def test_a_caller_who_cannot_approve_is_told_at_once_and_the_tool_is_denied(_rows):
    channel = _channel()
    await _park(channel, "call_1", {"a": 1})
    bridge, frames = _bridge(channel, decider=None)

    results = await bridge(MagicMock(), _requests("call_1", {"a": 1}))

    assert isinstance(results.approvals["call_1"], ToolDenied)
    assert "text chat" in results.approvals["call_1"].message
    assert frames == [("approval_unavailable", {"tool": "send_invoice", "args": {"a": 1}})]
    _rows.expired.assert_awaited_once()


async def test_a_call_that_always_asks_is_left_to_text_even_for_a_caller_who_may_decide(_rows):
    """A voice card shows the arguments, not the fact the call would share, so it is no
    place to approve one."""
    channel = _channel()
    await _park(channel, "call_1", {"claim_id": "c-1"}, always_asks=True)
    bridge, frames = _bridge(channel)

    results = await bridge(MagicMock(), _requests("call_1", {"claim_id": "c-1"}))

    assert isinstance(results.approvals["call_1"], ToolDenied)
    assert "text chat" in results.approvals["call_1"].message
    assert frames == [
        ("approval_unavailable", {"tool": "send_invoice", "args": {"claim_id": "c-1"}})
    ]
    assert "in text" in _rows.expired.await_args.kwargs["note"]
    _rows.decided.assert_not_awaited()


async def test_a_call_the_organization_asks_about_can_be_answered_aloud(_rows):
    channel = _channel()
    ask = ApprovalRequest(
        capability_id="email",
        tool_name="send_invoice",
        tool_call_id="call_1",
        tool_args={"to": "Ahmad"},
        required_by_org=True,
    )
    assert isinstance(await channel(ask), ApprovalPending)
    bridge, frames = _bridge(channel)
    handler = asyncio.create_task(bridge(MagicMock(), _requests("call_1", {"to": "Ahmad"})))
    await asyncio.sleep(0)

    assert await bridge.decide(frames[0][1]["id"], approve=True)
    await handler

    assert _rows.requested.await_args.kwargs["required_by_org"] is True
    assert isinstance(await channel(ask), ApprovalGranted)


async def test_a_decision_for_an_approval_this_call_is_not_waiting_on_is_ignored(_rows):
    bridge, _ = _bridge(_channel())
    assert await bridge.decide(str(uuid4()), approve=True) is False
    _rows.decided.assert_not_awaited()


async def test_hanging_up_while_waiting_expires_the_approval(_rows):
    channel = _channel()
    await _park(channel, "call_1", {"a": 1})
    bridge, _ = _bridge(channel)
    handler = asyncio.create_task(bridge(MagicMock(), _requests("call_1", {"a": 1})))
    await asyncio.sleep(0)

    handler.cancel()
    with pytest.raises(asyncio.CancelledError):
        await handler
    _rows.expired.assert_awaited_once()


async def test_a_bridge_that_was_never_attached_runs_nothing():
    frames: list[tuple[str, dict]] = []

    async def send(frame):
        # As the wire carries it: the kind, then only the fields the frame was built with.
        frames.append(
            (frame.type, frame.model_dump(mode="json", exclude_unset=True, exclude={"type"}))
        )

    bridge = VoiceApprovalBridge(
        sessions=_sessions, decider=SimpleNamespace(), send=send, heard=lambda: None
    )

    results = await bridge(MagicMock(), _requests("call_1", {"a": 1}))

    assert isinstance(results.approvals["call_1"], ToolDenied)
    assert frames == []


async def test_a_call_the_gate_never_parked_runs_nothing(_rows):
    bridge, frames = _bridge(_channel())

    results = await bridge(MagicMock(), _requests("call_unknown", {"a": 1}))

    assert isinstance(results.approvals["call_unknown"], ToolDenied)
    assert frames == []
    _rows.expired.assert_not_awaited()


async def test_a_decision_written_while_the_minute_runs_out_wins_once(_rows):
    """Exactly one outcome: the row says approved, so the tool runs."""

    async def slow_write(*args, **kwargs):
        await asyncio.sleep(0.2)

    _rows.decided.side_effect = slow_write
    channel = _channel()
    await _park(channel, "call_1", {"a": 1})
    bridge, frames = _bridge(channel, timeout=0.05)
    handler = asyncio.create_task(bridge(MagicMock(), _requests("call_1", {"a": 1})))
    await asyncio.sleep(0)

    decision = asyncio.create_task(bridge.decide(frames[0][1]["id"], approve=True))
    results = await handler

    assert await decision is True
    assert isinstance(results.approvals["call_1"], ToolApproved)
    _rows.expired.assert_not_awaited()
    assert frames[-1][1]["outcome"] == "approved"


async def test_a_decision_after_the_minute_ran_out_is_not_taken(_rows):
    channel = _channel()
    await _park(channel, "call_1", {"a": 1})
    bridge, frames = _bridge(channel, timeout=0.01)
    handler = asyncio.create_task(bridge(MagicMock(), _requests("call_1", {"a": 1})))
    await asyncio.sleep(0)
    approval_id = frames[0][1]["id"]

    results = await handler

    assert await bridge.decide(approval_id, approve=True) is False
    assert isinstance(results.approvals["call_1"], ToolDenied)
    _rows.decided.assert_not_awaited()
    _rows.expired.assert_awaited_once()


async def test_a_decision_the_row_refused_does_not_run_the_tool(_rows):
    from app.core.exceptions import BadRequestError

    _rows.decided.side_effect = BadRequestError(message="This request was already expired")
    channel = _channel()
    await _park(channel, "call_1", {"a": 1})
    bridge, frames = _bridge(channel)
    handler = asyncio.create_task(bridge(MagicMock(), _requests("call_1", {"a": 1})))
    await asyncio.sleep(0)

    with pytest.raises(BadRequestError):
        await bridge.decide(frames[0][1]["id"], approve=True)
    results = await handler

    assert isinstance(results.approvals["call_1"], ToolDenied)
    _rows.expired.assert_awaited_once()


async def test_a_caller_who_lost_the_permission_mid_call_cannot_decide(_rows):
    channel = _channel()
    await _park(channel, "call_1", {"a": 1})
    bridge, frames = _bridge(channel, timeout=0.05)
    handler = asyncio.create_task(bridge(MagicMock(), _requests("call_1", {"a": 1})))
    await asyncio.sleep(0)

    bridge.refresh_decider(None)

    assert await bridge.decide(frames[0][1]["id"], approve=True) is False
    assert isinstance((await handler).approvals["call_1"], ToolDenied)
    _rows.decided.assert_not_awaited()


async def test_hanging_up_while_a_decision_is_being_written_leaves_it_to_the_decision(_rows):
    async def slow_write(*args, **kwargs):
        await asyncio.sleep(0.05)

    _rows.decided.side_effect = slow_write
    channel = _channel()
    await _park(channel, "call_1", {"a": 1})
    bridge, frames = _bridge(channel)
    handler = asyncio.create_task(bridge(MagicMock(), _requests("call_1", {"a": 1})))
    await asyncio.sleep(0)
    decision = asyncio.create_task(bridge.decide(frames[0][1]["id"], approve=False))
    await asyncio.sleep(0)

    handler.cancel()
    with pytest.raises(asyncio.CancelledError):
        await handler
    assert await decision is True
    _rows.decided.assert_awaited_once()


async def test_a_second_decision_on_one_this_call_is_deciding_is_taken_as_said_not_expired(_rows):
    """A double click, or approve then deny: the first decision wins, and nothing calls it expired."""

    async def slow_write(*args, **kwargs):
        await asyncio.sleep(0.05)

    _rows.decided.side_effect = slow_write
    channel = _channel()
    await _park(channel, "call_1", {"a": 1})
    bridge, frames = _bridge(channel)
    handler = asyncio.create_task(bridge(MagicMock(), _requests("call_1", {"a": 1})))
    await asyncio.sleep(0)
    approval_id = frames[0][1]["id"]

    first = asyncio.create_task(bridge.decide(approval_id, approve=True))
    await asyncio.sleep(0)
    again = await bridge.decide(approval_id, approve=False)
    results = await handler

    assert again is True and await first is True
    assert isinstance(results.approvals["call_1"], ToolApproved)
    _rows.decided.assert_awaited_once()
    settled = [payload["outcome"] for kind, payload in frames if kind == "approval_settled"]
    assert settled == ["approved"]


async def test_a_sibling_delegates_call_with_the_same_id_is_neither_asked_about_nor_granted(_rows):
    """Delegates number their calls separately, so two of them can both send `call-0`."""
    channel = _channel()
    first, second = {"customer": "Ahmad"}, {"customer": "Beatriz"}
    with _at("task-1"):
        await _park(channel, "call-0", first)
    with _at("task-2"):
        await _park(channel, "call-0", second)

    shown = await _approve_at(channel, "task-2", second)

    assert shown["args"] == second
    _rows.requested.assert_awaited_once()
    assert _rows.requested.await_args.kwargs["tool_args"] == second
    assert isinstance(await _replay(channel, "task-1", first), ApprovalPending)
    assert await _replay(channel, "task-2", second) == ApprovalGranted(second, by_person=True)
    assert [(entry.task_id, entry.tool_args) for entry in channel.requested] == [("task-1", first)]
    assert channel.decided == {} and channel.released == {}


@pytest.mark.parametrize(("approved", "other"), [(None, "task-1"), ("task-1", None)])
async def test_a_grant_stays_with_its_level_between_the_agent_and_a_delegate(
    _rows, approved, other
):
    """The run's own agent and a delegate can both send `call-0`: neither takes the other's."""
    channel = _channel()
    mine, theirs = {"customer": "Ahmad"}, {"customer": "Beatriz"}
    with _at(other):
        await _park(channel, "call-0", theirs)
    with _at(approved):
        await _park(channel, "call-0", mine)

    shown = await _approve_at(channel, approved, mine)

    assert shown["args"] == mine
    assert isinstance(await _replay(channel, other, theirs), ApprovalPending)
    assert await _replay(channel, approved, mine) == ApprovalGranted(mine, by_person=True)
    assert [(entry.task_id, entry.tool_args) for entry in channel.requested] == [(other, theirs)]
