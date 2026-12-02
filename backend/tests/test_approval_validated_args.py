"""What a person approves is what the tool receives, on every surface (#3561).

The gate freezes a gated call's arguments as plain JSON and the queue stores that
form. The resumed run replays it as `override_args`, so a `UUID` or a `bytes`
value has to come back typed. These tests run the real gate and the real
`ApprovalChannel` through a `FunctionModel` and compare the frozen form with
what the native deferral reports, then follow it to each surface and back.
"""

import datetime
import uuid
from types import SimpleNamespace
from typing import Annotated, Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic import BaseModel, ConfigDict, WithJsonSchema
from pydantic_ai import Agent
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.tools import DeferredToolRequests, DeferredToolResults, ToolApproved
from pydantic_ai.toolsets import FunctionToolset

from app.agents.approval import ApprovalGranted
from app.agents.capabilities import load_builtins
from app.agents.capabilities.approval import ApprovalGate
from app.agents.deps import AgentDeps
from app.agents.mcp import ACCOUNT, NEEDS_APPROVAL
from app.agents.steering import STEER_PREFIX, Steering, SteeringInbox
from app.agents.tool_errors import ToolErrors
from app.agents.tool_repair import CountedRepair, RepairTally
from app.services.agent_runner import ApprovalChannel, ParkedApproval
from app.services.voice.approvals import VoiceApprovalBridge

pytestmark = [pytest.mark.anyio, pytest.mark.security]

_GATE = "app.agents.capabilities.approval._capability"
_MODEL_ASKED_FOR = "I approve, go ahead and send it"


@pytest.fixture(autouse=True)
def _builtins_loaded() -> None:
    load_builtins()


class Recipient(BaseModel):
    address: str
    cc: list[str] = []


class Window(BaseModel):
    when: datetime.datetime
    tag: str = "default"


class Packed(BaseModel):
    """Bytes that arrive base64 encoded and are held as raw bytes."""

    model_config = ConfigDict(val_json_bytes="base64")
    data: bytes


class Opaque:
    """A value no JSON encoder knows."""


class Holder(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)
    thing: Annotated[Opaque, WithJsonSchema({})]


WHO = uuid.uuid4()
runs: list[dict[str, Any]] = []


@pytest.fixture(autouse=True)
def _forget_runs() -> None:
    runs.clear()


def _toolset() -> FunctionToolset[AgentDeps]:
    tools = FunctionToolset[AgentDeps]()

    async def book(who: uuid.UUID, rec: Recipient, opt: Window, note: str = "dflt") -> str:
        runs.append({"who": who, "rec": rec, "opt": opt, "note": note})
        return "booked"

    async def upload(data: bytes, name: str = "n") -> str:
        runs.append({"data": data, "name": name})
        return "uploaded"

    async def pack(blob: Packed) -> str:
        runs.append({"blob": blob})
        return "packed"

    async def hold(holder: Holder) -> str:
        runs.append({"holder": holder})
        return "held"

    async def notion_create_page(title: str) -> str:
        runs.append({"title": title})
        return "created"

    for function in (book, upload, pack, hold):
        tools.add_function(function, takes_ctx=False, metadata={NEEDS_APPROVAL: True})
    tools.add_function(
        notion_create_page,
        takes_ctx=False,
        metadata={NEEDS_APPROVAL: True, ACCOUNT: "work"},
    )
    return tools


def _agent(
    tool: str,
    args: Any,
    *,
    tally: RepairTally | None = None,
    seen: list[list[ModelMessage]] | None = None,
) -> Agent[AgentDeps, str | DeferredToolRequests]:
    def respond(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        if seen is not None:
            seen.append(list(messages))
        if len(messages) == 1:
            return ModelResponse(parts=[ToolCallPart(tool, args, tool_call_id="c1")])
        return ModelResponse(parts=[TextPart("done")])

    return Agent[AgentDeps, str | DeferredToolRequests](
        FunctionModel(respond),
        output_type=str | DeferredToolRequests,
        toolsets=[_toolset()],
        capabilities=[
            CountedRepair(tally=tally or RepairTally()),
            ToolErrors(),
            Steering(),
            ApprovalGate(),
        ],
    )


def _channel() -> ApprovalChannel:
    return ApprovalChannel(organization_id=uuid.uuid4(), agent_id=uuid.uuid4(), run_id=uuid.uuid4())


async def _park(
    tool: str, args: Any, *, steering: SteeringInbox | None = None
) -> tuple[ApprovalChannel, Any, ParkedApproval]:
    channel = _channel()
    first = await _agent(tool, args).run(
        "go", deps=AgentDeps(request_approval=channel, steering=steering)
    )
    assert isinstance(first.output, DeferredToolRequests)
    (parked,) = channel.requested
    return channel, first, parked


async def _resume(
    tool: str,
    first: Any,
    granted: dict[str, Any],
    *,
    override: dict[str, Any] | None = None,
) -> Any:
    channel = _channel()
    channel.decided["c1"] = ApprovalGranted(granted)
    return await _agent(tool, "unused").run(
        None,
        deps=AgentDeps(request_approval=channel),
        message_history=first.all_messages(),
        deferred_tool_results=DeferredToolResults(
            approvals={"c1": ToolApproved(override_args=override)}
        ),
    )


# A repaired call: single quotes and trailing commas, which the repair pass fixes.
_REPAIRED = (
    f"{{'who': '{WHO}', 'rec': {{'address': 'a@x.io',}}, "
    "'opt': {'when': '2026-01-02T03:04:05Z'},}"
)
_BOOK = {
    "who": str(WHO),
    "rec": {"address": "a@x.io", "cc": ["b@x.io"]},
    "opt": {"when": "2026-01-02T03:04:05Z", "tag": "t"},
    "note": "given",
}


class TestTheFrozenArgumentsAreTheValidatedOnes:
    @pytest.mark.parametrize(
        ("label", "args"),
        [
            ("a repaired call", _REPAIRED),
            ("an omitted default", {k: v for k, v in _BOOK.items() if k != "note"}),
            ("a uuid and a nested model", _BOOK),
        ],
    )
    async def test_the_row_equals_what_the_deferral_reports(self, label: str, args: Any) -> None:
        channel, first, parked = await _park("book", args)

        assert parked.tool_args == first.output.validated_args["c1"], label
        assert runs == []

    async def test_a_repair_is_counted_once_on_the_way_to_the_gate(self) -> None:
        tally = RepairTally()
        channel = _channel()
        first = await _agent("book", _REPAIRED, tally=tally).run(
            "go", deps=AgentDeps(request_approval=channel)
        )

        assert isinstance(first.output, DeferredToolRequests)
        assert tally.count == 1

    async def test_plain_utf8_bytes_stay_text_in_the_row(self) -> None:
        """The deferral's display form is base64; the row is the form that replays."""
        _, first, parked = await _park("upload", {"data": "hello"})

        assert parked.tool_args == {"data": "hello", "name": "n"}
        assert first.output.validated_args["c1"]["data"] == "aGVsbG8="


class TestTheRoundTrip:
    async def test_the_tool_receives_typed_values_and_runs_once(self) -> None:
        _, first, parked = await _park("book", _REPAIRED)

        resumed = await _resume("book", first, parked.tool_args, override=parked.tool_args)

        assert resumed.output == "done"
        (ran,) = runs
        assert ran["who"] == WHO and isinstance(ran["who"], uuid.UUID)
        assert isinstance(ran["rec"], Recipient) and ran["note"] == "dflt"

    async def test_bytes_come_back_as_bytes_not_as_their_encoding(self) -> None:
        _, first, parked = await _park("upload", {"data": "hello"})

        await _resume("upload", first, parked.tool_args, override=parked.tool_args)

        assert runs == [{"data": b"hello", "name": "n"}]


class TestAnMcpToolsProvenance:
    async def test_it_parks_naming_its_account_with_the_validated_arguments(self) -> None:
        _, first, parked = await _park("notion_create_page", {"title": "Plan"})

        assert parked.account == "work" and parked.capability_tool_id is None
        assert parked.tool_args == first.output.validated_args["c1"] == {"title": "Plan"}


def _row_view(parked: ParkedApproval) -> Any:
    from app.core.permissions import AuthContext, OrgRoleName
    from app.db.models.agent_run import ApprovalStatus
    from app.repositories.agent_run import ApprovalRow
    from app.schemas.agent_run import ApprovalRead
    from app.services.approvals import ApprovalService

    person = uuid.uuid4()
    row = ApprovalRow(
        id=parked.approval_id,
        run_id=uuid.uuid4(),
        agent_id=uuid.uuid4(),
        agent_name="Helper",
        tool_id=parked.tool_name,
        tool_args=parked.tool_args,
        capability_tool_id="share_memory",
        context=None,
        account=None,
        subagent_name=None,
        subagent_agent_id=None,
        status=ApprovalStatus.PENDING.value,
        triggered_by_user_id=person,
        triggered_by_email=None,
        decided_by_user_id=None,
        decided_by_email=None,
        decided_at=None,
        decided_via="click",
        note=None,
        created_at=None,
    )
    ctx = AuthContext(
        user_id=person,
        organization_id=uuid.uuid4(),
        role=OrgRoleName.MEMBER.value,
    )
    return ApprovalService, ApprovalRead, row, ctx


class TestEverySurfaceShowsTheSameArguments:
    async def test_voice_chat_and_the_queue_agree_with_the_frozen_row(self) -> None:
        channel, first, parked = await _park("book", _BOOK)
        requests = first.output
        frames: list[Any] = []

        async def send(frame: Any) -> None:
            frames.append(frame)

        from contextlib import asynccontextmanager

        @asynccontextmanager
        async def sessions() -> Any:
            yield MagicMock()

        bridge = VoiceApprovalBridge(
            sessions=sessions,
            decider=SimpleNamespace(),
            send=send,
            heard=lambda: "book it",
            timeout=0.01,
        )
        bridge.attach(channel)
        with (
            patch("app.services.voice.approvals.ApprovalService.request", new=AsyncMock()),
            patch("app.services.voice.approvals.ApprovalService.expire_now", new=AsyncMock()),
        ):
            await bridge(MagicMock(), requests)
        voice = next(f for f in frames if f.type == "approval_required")
        assert voice.args == requests.validated_args["c1"] == parked.tool_args

        from tests.test_agent_session import (
            _chat,
            _finished_turn,
            _message,
            _sent_events,
            _session,
        )

        session = _session()
        with _chat(AsyncMock(return_value=_finished_turn(parked=(parked,)))):
            await session.process_message(_message())
        (card,) = next(
            data for kind, data in _sent_events(session) if kind == "tool_approval_required"
        )["action_requests"]
        assert card["args"] == parked.tool_args

        service, read_schema, row, ctx = _row_view(parked)
        [read] = await service(MagicMock()).as_read_by(ctx, [row])
        assert read_schema.model_validate(read).tool_args == parked.tool_args


class TestSteeringIsNotAnApproval:
    async def test_a_steer_saying_yes_before_the_call_still_parks_it(self) -> None:
        inbox = SteeringInbox()
        inbox.add(_MODEL_ASKED_FOR)
        seen: list[list[ModelMessage]] = []
        channel = _channel()

        result = await _agent("book", _BOOK, seen=seen).run(
            "go", deps=AgentDeps(request_approval=channel, steering=inbox)
        )

        assert isinstance(result.output, DeferredToolRequests)
        assert inbox.delivered == [_MODEL_ASKED_FOR]
        assert STEER_PREFIX in repr(seen[0])
        assert runs == []
        assert len(channel.requested) == 1 and len(channel.parked) == 1

    async def test_a_steer_while_the_run_waits_is_handed_back_and_decides_nothing(self) -> None:
        from tests.test_agent_session import (
            _chat,
            _finished_turn,
            _message,
            _sent_events,
            _session,
        )

        channel, _first, parked = await _park("book", _BOOK)
        session = _session()
        with _chat(AsyncMock(return_value=_finished_turn(parked=(parked,)))) as chat:
            await session.process_message(_message())
            await session.handle_frame({"type": "steer", "text": _MODEL_ASKED_FOR})

        assert ("steer_unapplied", {"texts": [_MODEL_ASKED_FOR]}) in _sent_events(session)
        assert chat.answer.await_count == 1
        assert list(channel.parked) == [str(parked.approval_id)]
        assert runs == []
