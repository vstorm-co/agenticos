"""What a person approves is what the tool receives, on every surface (#3561).

The gate freezes a gated call's arguments as plain JSON and the queue stores that
form. The resumed run replays it as `override_args`, so a `UUID` or a `bytes`
value has to come back typed. These tests run the real gate and the real
`ApprovalChannel` through a `FunctionModel` and compare the frozen form with
what the native deferral reports, then follow it to each surface and back.
"""

import datetime
import logging
import uuid
from collections.abc import Callable
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Annotated, Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic import BaseModel, ConfigDict, ValidationError, WithJsonSchema
from pydantic_ai import Agent, ModelRetry
from pydantic_ai.exceptions import ToolFailed
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.tool_manager import ToolManager
from pydantic_ai.tools import DeferredToolRequests, DeferredToolResults, ToolApproved
from pydantic_ai.toolsets import FunctionToolset

from app.agents.approval import ApprovalGranted
from app.agents.capabilities import load_builtins
from app.agents.capabilities.approval import ApprovalGate
from app.agents.capabilities.budget import BudgetExceeded, BudgetScope
from app.agents.deps import AgentDeps
from app.agents.durable_code import active_code
from app.agents.mcp import ACCOUNT, NEEDS_APPROVAL
from app.agents.steering import STEER_PREFIX, Steering, SteeringInbox
from app.agents.tool_errors import ToolErrors
from app.agents.tool_repair import CountedRepair, RepairTally
from app.core.permissions import OrgRoleName
from app.db.models.agent_run import ApprovalStatus
from app.repositories.agent_run import ApprovalRow
from app.schemas.agent_run import ApprovalRead
from app.services.agent_runner import ApprovalChannel, ParkedApproval
from app.services.approvals import ApprovalService
from app.services.authz.types import Credential, Execution, Principal
from app.services.voice.approvals import VoiceApprovalBridge
from tests.test_agent_session import _chat, _finished_turn, _message, _sent_events, _session
from tests.test_agent_session import one_agent_per_chat as one_agent_per_chat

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
        notion_create_page, takes_ctx=False, metadata={NEEDS_APPROVAL: True, ACCOUNT: "work"}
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
    return (channel, first, parked)


async def _resume(
    tool: str, first: Any, granted: dict[str, Any], *, override: dict[str, Any] | None = None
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


_REPAIRED = f"{{'who': '{WHO}', 'rec': {{'address': 'a@x.io',}}, 'opt': {{'when': '2026-01-02T03:04:05Z'}},}}"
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
    ctx = Principal(
        user_id=person,
        organization_id=uuid.uuid4(),
        active_member_role=OrgRoleName.MEMBER.value,
        credential=Credential.SESSION,
        execution=Execution.REQUEST,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        account_is_app_admin=False,
    )
    return (ApprovalService, ApprovalRead, row, ctx)


class TestEverySurfaceShowsTheSameArguments:
    async def test_voice_chat_and_the_queue_agree_with_the_frozen_row(self) -> None:
        channel, first, parked = await _park("book", _BOOK)
        requests = first.output
        frames: list[Any] = []

        async def send(frame: Any) -> None:
            frames.append(frame)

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
        session = _session()
        with _chat(AsyncMock(return_value=_finished_turn(parked=(parked,)))):
            await session.process_message(_message())
        (card,) = next(
            (data for kind, data in _sent_events(session) if kind == "tool_approval_required")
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
        _channel, _first, parked = await _park("book", _BOOK)
        session = _session()
        run = AsyncMock(return_value=_finished_turn(parked=(parked,)))
        with _chat(run) as chat:
            await session.process_message(_message())
            await session.handle_frame({"type": "steer", "text": _MODEL_ASKED_FOR})
        assert ("steer_unapplied", {"texts": [_MODEL_ASKED_FOR]}) in _sent_events(session)
        assert run.await_count == 1
        asked = {call[0] for call in chat.runner.method_calls}
        assert asked <= {"refuse_system_agent", "turn_redacts_question_secrets", "run"}
        assert runs == []


def _ctx(decision: Any | None, manager: Any = None) -> MagicMock:
    ctx = MagicMock()
    ctx.deps = AgentDeps(
        run_id=uuid.uuid4(),
        request_approval=None if decision is None else AsyncMock(return_value=decision),
    )
    ctx.tool_manager = manager
    return ctx


def _tool_def() -> Any:
    from pydantic_ai.tools import ToolDefinition

    return ToolDefinition(
        name="send_email",
        parameters_json_schema={"type": "object", "properties": {}},
        capability_id="email",
    )


class _Handler:
    def __init__(self) -> None:
        self.calls: list[Any] = []

    async def __call__(self, args: Any) -> str:
        self.calls.append(args)
        return "sent"


class TestArgumentsThatCannotBeShown:
    async def test_an_unknown_type_is_refused_before_anyone_is_asked(self) -> None:
        handler = _Handler()
        ctx = _ctx(ApprovalGranted({}))
        result = await ApprovalGate(
            required_tool_names=frozenset({"send_email"})
        ).wrap_tool_execute(
            ctx,
            call=ToolCallPart("send_email", {}, tool_call_id="call-1"),
            tool_def=_tool_def(),
            args={"holder": Holder(thing=Opaque())},
            handler=handler,
        )
        assert "cannot be shown to a person for approval" in result
        assert handler.calls == [] and ctx.deps.request_approval.await_count == 0

    async def test_the_call_is_refused_and_the_run_goes_on(self) -> None:
        channel = _channel()
        result = await _agent("pack", {"blob": {"data": "/w=="}}).run(
            "go", deps=AgentDeps(request_approval=channel)
        )
        assert result.output == "done"
        assert runs == [] and channel.requested == [] and (channel.parked == {})
        returned = [
            part.content
            for message in result.all_messages()
            for part in message.parts
            if part.part_kind == "tool-return"
        ]
        assert "cannot be shown to a person for approval" in str(returned)

    async def test_inside_a_code_run_it_raises(self) -> None:
        handler = _Handler()
        ctx = _ctx(ApprovalGranted({}))
        call = ToolCallPart("send_email", {}, tool_call_id="call-1")
        token = active_code.set("call-1")
        try:
            with pytest.raises(RuntimeError, match="cannot be shown to a person"):
                await ApprovalGate(required_tool_names=frozenset({"send_email"})).wrap_tool_execute(
                    ctx, call=call, tool_def=_tool_def(), args={"x": Opaque()}, handler=handler
                )
        finally:
            active_code.reset(token)
        assert handler.calls == [] and ctx.deps.request_approval.await_count == 0

    async def test_the_log_names_the_tool_and_the_error_type_never_the_value(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        handler = _Handler()
        with caplog.at_level(logging.WARNING, logger=_GATE):
            await ApprovalGate(required_tool_names=frozenset({"send_email"})).wrap_tool_execute(
                _ctx(ApprovalGranted({})),
                call=ToolCallPart("send_email", {}, tool_call_id="call-1"),
                tool_def=_tool_def(),
                args={"data": b"SECRETMARKER\xff"},
                handler=handler,
            )
        assert "send_email" in caplog.text and "UnicodeDecodeError" in caplog.text
        assert "SECRETMARKER" not in caplog.text
        assert handler.calls == []


class _Manager:
    """A tool manager whose re-validation does what the test says."""

    def __init__(
        self, *, validated: Any = None, raises: Exception | None = None, deferral: Any = None
    ) -> None:
        self.validated = validated
        self.raises = raises
        self.deferral = deferral
        self.calls: list[Any] = []

    async def validate_tool_call(self, call: ToolCallPart, **kwargs: Any) -> Any:
        self.calls.append((call.args, kwargs))
        if self.raises is not None:
            raise self.raises
        return SimpleNamespace(validated_args=self.validated, deferral=self.deferral)


def _validation_error() -> ValidationError:
    return ValidationError.from_exception_data("t", [])


async def _gate(
    manager: Any, *, granted: dict[str, Any], asked: dict[str, Any], handler: _Handler
) -> Any:
    return await ApprovalGate(required_tool_names=frozenset({"send_email"})).wrap_tool_execute(
        _ctx(ApprovalGranted(granted), manager),
        call=ToolCallPart("send_email", asked, tool_call_id="call-1"),
        tool_def=_tool_def(),
        args=asked,
        handler=handler,
    )


class TestApprovedArgumentsThatDiffer:
    async def test_a_mismatched_uuid_reaches_the_tool_typed(self) -> None:
        _, first, parked = await _park("book", _BOOK)
        other = uuid.uuid4()
        granted = {**parked.tool_args, "who": str(other)}
        resumed = await _resume("book", first, granted)
        assert resumed.output == "done"
        (ran,) = runs
        assert ran["who"] == other and isinstance(ran["who"], uuid.UUID)

    async def test_a_mismatched_nested_model_reaches_the_tool_typed(self) -> None:
        _, first, parked = await _park("book", _BOOK)
        granted = {**parked.tool_args, "rec": {"address": "approved@x.io", "cc": []}}
        await _resume("book", first, granted)
        (ran,) = runs
        assert ran["rec"] == Recipient(address="approved@x.io")

    @pytest.mark.parametrize(
        "manager",
        [
            _Manager(raises=_validation_error()),
            _Manager(raises=ModelRetry("no")),
            _Manager(raises=ToolFailed(MagicMock())),
            _Manager(validated={"to": "x"}, deferral=object()),
            _Manager(validated=None),
            None,
        ],
        ids=["invalid", "retry", "failed", "deferral", "no arguments", "no manager"],
    )
    async def test_anything_but_a_clean_validation_refuses_without_running(
        self, manager: Any
    ) -> None:
        handler = _Handler()
        result = await _gate(manager, granted={"to": "b"}, asked={"to": "a"}, handler=handler)
        assert "the approved arguments are no longer valid" in result
        assert handler.calls == []

    async def test_inside_a_code_run_a_refusal_raises(self) -> None:
        handler = _Handler()
        token = active_code.set("call-1")
        try:
            with pytest.raises(RuntimeError, match="no longer valid"):
                await _gate(
                    _Manager(raises=_validation_error()),
                    granted={"to": "b"},
                    asked={"to": "a"},
                    handler=handler,
                )
        finally:
            active_code.reset(token)
        assert handler.calls == []

    async def test_a_run_stop_during_revalidation_propagates(self) -> None:
        stop = BudgetExceeded(limit_usd=1, spent_usd=2, scope=BudgetScope.RUN)
        handler = _Handler()
        with pytest.raises(BudgetExceeded):
            await _gate(
                _Manager(raises=stop), granted={"to": "b"}, asked={"to": "a"}, handler=handler
            )
        assert handler.calls == []

    async def test_what_runs_is_the_validated_form_and_the_manager_is_asked_properly(self) -> None:
        handler = _Handler()
        manager = _Manager(validated={"to": "typed"})
        result = await _gate(manager, granted={"to": "b"}, asked={"to": "a"}, handler=handler)
        assert result == "sent" and handler.calls == [{"to": "typed"}]
        ((args, kwargs),) = manager.calls
        assert args == {"to": "b"} and kwargs["wrap_validation_errors"] is False

    async def test_equal_arguments_are_not_validated_again(self) -> None:
        handler = _Handler()
        manager = _Manager()
        await _gate(manager, granted={"to": "a"}, asked={"to": "a"}, handler=handler)
        assert manager.calls == [] and handler.calls == [{"to": "a"}]


def test_the_toolmanager_keywords_the_gate_relies_on_exist() -> None:
    import inspect

    parameters = inspect.signature(ToolManager.validate_tool_call).parameters
    assert {"approved", "metadata", "wrap_validation_errors"} <= set(parameters)


_unused: Callable[..., Any] | None = None
