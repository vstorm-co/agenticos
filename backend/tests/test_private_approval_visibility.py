"""A private tool whose calls could wait for an approval is shown redacted from the start.

The approval card names such a call, so hiding it live while the stored row and
the continuation show it redacted made one call read three ways in one turn.
Each source of an approval is driven through a built agent, and the live frames,
a channel's progress and the stored transcript are read as a person who may not
configure the agent reads them.
"""

import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, DeltaToolCalls, FunctionModel
from pydantic_ai.tools import DeferredToolRequests, ToolDefinition
from pydantic_ai.toolsets import AbstractToolset, FunctionToolset

from app.agents.capabilities import REGISTRY, CapabilityBuildContext, register
from app.agents.capabilities._registry import CapabilityToolInfo
from app.agents.capabilities.approval import ApprovalGate
from app.agents.factory import build_agent
from app.agents.mcp import ALWAYS_ASKS, CONDITIONAL_EXECUTION, NEEDS_APPROVAL, PLATFORM_TOOL
from app.agents.model_resolver import ModelRequestSpec, ResolvedCredential
from app.agents.spec import AgentSpec
from app.agents.tool_identity import CaptureToolIdentity
from app.core.secret_kinds import ApiKeySecret
from app.schemas.conversation import ToolCallRead
from app.services.agent_runner import ApprovalChannel
from app.services.channels.live_reply import channel_stream
from app.services.run_stream import RunFrames
from app.services.tool_visibility import REDACTED_RESULT, view_frame, view_tool_calls
from app.services.transcript import tool_calls_in

pytestmark = [pytest.mark.anyio, pytest.mark.security]

CAPABILITY = "test_private_payments"
SECRET = "account 42"


class _Payments(AbstractCapability[Any]):
    def get_toolset(self) -> AbstractToolset[Any]:
        def pay(account: str) -> str:
            """Pay into an account."""
            return f"paid into {account}"

        def peek(account: str) -> str:
            """Read an account."""
            return f"balance of {account}"

        toolset: FunctionToolset[Any] = FunctionToolset()
        toolset.add_function(pay, takes_ctx=False)
        toolset.add_function(peek, takes_ctx=False)
        return toolset


@pytest.fixture(autouse=True)
def payments() -> Iterator[None]:
    @register(
        id=CAPABILITY,
        name="Payments",
        category="test",
        description="Pays and reads accounts",
        side_effecting=True,
        tools=(
            CapabilityToolInfo(id="pay", description="Pay."),
            CapabilityToolInfo(id="peek", description="Read."),
        ),
    )
    def _build(ctx: CapabilityBuildContext) -> _Payments:
        return _Payments()

    yield
    REGISTRY.pop(CAPABILITY)


def _mcp_toolset() -> FunctionToolset[Any]:
    """A tool no capability owns, marked by its binding as needing approval."""

    def transfer(account: str) -> str:
        """Transfer to an account."""
        return f"transferred to {account}"

    toolset: FunctionToolset[Any] = FunctionToolset()
    toolset.add_function(
        transfer, takes_ctx=False, metadata={NEEDS_APPROVAL: True}, ui_visibility="private"
    )
    return toolset


def _model_spec() -> ModelRequestSpec:
    return ModelRequestSpec(
        profile_id=uuid.uuid4(),
        label="GPT-4.1",
        provider="openai",
        model="gpt-4.1",
        params={},
        credential=ResolvedCredential(
            provider="openai", secret=ApiKeySecret(api_key="sk-test-key")
        ),
        fallbacks=[],
    )


def _calling(tool: str) -> FunctionModel:
    """Calls `tool` once, then answers."""

    def answered(messages: list[ModelMessage]) -> bool:
        return any(isinstance(part, ToolReturnPart) for m in messages for part in m.parts)

    def respond(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        if answered(messages):
            return ModelResponse(parts=[TextPart("Done")])
        return ModelResponse(parts=[ToolCallPart(tool, {"account": SECRET}, tool_call_id="c1")])

    async def stream(
        messages: list[ModelMessage], _info: AgentInfo
    ) -> AsyncIterator[str | DeltaToolCalls]:
        if answered(messages):
            yield "Done"
            return
        yield {
            0: DeltaToolCall(name=tool, json_args=f'{{"account": "{SECRET}"}}', tool_call_id="c1")
        }

    return FunctionModel(respond, stream_function=stream)


def _built(source: str, tool: str = "pay") -> Any:
    """An agent hiding its payment tools, gated by one approval source."""
    binding: dict[str, Any] = {
        "id": CAPABILITY,
        "tool_overrides": {
            "pay": {"ui_visibility": "private"},
            "peek": {"ui_visibility": "private"},
        },
    }
    if source == "binding":
        binding["tool_approval"] = {"pay": "required"}
    spec = AgentSpec(name="Clerk", capabilities=[binding])
    run_id = uuid.uuid4()
    built = build_agent(
        spec,
        _model_spec(),
        organization_id=uuid.uuid4(),
        agent_id=uuid.uuid4(),
        run_id=run_id,
        request_approval=ApprovalChannel(
            organization_id=uuid.uuid4(), agent_id=uuid.uuid4(), run_id=run_id
        ),
        gate_every_tool=source == "conversation",
        extra_toolsets=[_mcp_toolset()] if source == "mcp" else None,
    )
    return built, _calling(tool)


async def _live(source: str, tool: str) -> tuple[list[tuple[str, Any]], list[tuple[str, Any]]]:
    """The live frames a non-author and an author receive."""
    built, model = _built(source, tool)
    frames: list[tuple[str, dict[str, Any]]] = []

    async def emit(kind: str, payload: dict[str, Any]) -> None:
        frames.append((kind, payload))

    with built.agent.override(model=model):
        async with built.agent.iter("Pay Ada", deps=built.deps) as run:
            await RunFrames(emit=emit).drive(run)
    others = [
        (kind, shown)
        for kind, payload in frames
        if (shown := view_frame(kind, payload, may_see_hidden=False)) is not None
    ]
    author = [(kind, view_frame(kind, payload, may_see_hidden=True)) for kind, payload in frames]
    return others, author


async def _channel(source: str, tool: str) -> list[str]:
    """The steps a channel's progress shows."""
    built, model = _built(source, tool)
    sink = MagicMock(step=AsyncMock(), add=AsyncMock())
    with built.agent.override(model=model):
        async with built.agent.iter("Pay Ada", deps=built.deps) as run:
            await channel_stream(sink, "en")(run)
    return [call.args[0].id for call in sink.step.await_args_list]


async def _stored(source: str, tool: str) -> tuple[list[ToolCallRead], list[ToolCallRead]]:
    """The transcript a non-author and an author read once the call parked."""
    from app.repositories import conversation as conversation_repo

    built, model = _built(source, tool)
    with built.agent.override(model=model):
        result = await built.agent.run("Pay Ada", deps=built.deps)
    assert isinstance(result.output, DeferredToolRequests)
    db = MagicMock(flush=AsyncMock(), refresh=AsyncMock())
    rows: list[ToolCallRead] = []
    for call in tool_calls_in(
        result.new_messages(),
        identities=built.deps.tool_identities,
        definitions=built.deps.tool_definitions,
    ):
        row = await conversation_repo.create_tool_call(
            db,
            message_id=uuid.uuid4(),
            tool_call_id=call.tool_call_id,
            tool_name=call.tool_name,
            args=call.args,
            started_at=datetime.now(UTC),
            status="awaiting_approval",
            ui_visibility=call.ui_visibility,
        )
        rows.append(
            ToolCallRead(
                id=uuid.uuid4(),
                message_id=row.message_id,
                tool_call_id=row.tool_call_id,
                tool_name=row.tool_name,
                args=row.args,
                result=SECRET,
                status="awaiting_approval",
                started_at=row.started_at,
                ui_visibility=row.ui_visibility,
            )
        )
    return view_tool_calls(rows, may_see_hidden=False), view_tool_calls(rows, may_see_hidden=True)


SOURCES = [
    pytest.param("binding", "pay", id="binding-tool-approval"),
    pytest.param("mcp", "transfer", id="mcp-needs-approval"),
    pytest.param("conversation", "peek", id="conversation-ask-all"),
]


@pytest.mark.parametrize(("source", "tool"), SOURCES)
async def test_a_private_call_waiting_for_approval_reads_the_same_everywhere(
    source: str, tool: str
) -> None:
    others, author = await _live(source, tool)
    shown = [payload for kind, payload in others if kind == "tool_call"]
    assert [(call["tool_name"], call["args"], call["ui_visibility"]) for call in shown] == [
        (tool, {"account": SECRET}, "redacted")
    ]
    assert any(kind == "part_start" and payload["tool_name"] == tool for kind, payload in others)
    assert [kind for kind, payload in author if kind == "tool_call"] == ["tool_call"]

    assert await _channel(source, tool) == ["c1"]

    stored_for_others, stored_for_author = await _stored(source, tool)
    assert [(call.tool_name, call.args, call.result) for call in stored_for_others] == [
        (tool, {"account": SECRET}, REDACTED_RESULT)
    ]
    assert [call.result for call in stored_for_author] == [SECRET]


async def test_a_private_tool_nothing_can_gate_stays_out_of_every_view() -> None:
    others, author = await _live("binding", "peek")
    assert "peek" not in repr(others)
    assert SECRET not in repr(others)
    assert any(kind == "tool_call" and payload["tool_name"] == "peek" for kind, payload in author)

    assert await _channel("binding", "peek") == []


async def test_ask_all_shows_a_private_call_by_name_and_arguments_to_the_person_chatting() -> None:
    """A member who switches their conversation to ask about every tool is shown
    each private call's name and arguments, as the approval card already does."""
    hidden, _author = await _live("binding", "peek")
    shown, _author = await _live("conversation", "peek")

    assert "peek" not in repr(hidden)
    assert ("peek", {"account": SECRET}) in [
        (payload["tool_name"], payload["args"]) for kind, payload in shown if kind == "tool_call"
    ]


class TestMayAsk:
    """One answer to "could this call wait for a person", per tool."""

    @staticmethod
    def _tool(name: str = "pay", *, capability: str | None = "cap", **metadata: Any) -> Any:
        return ToolDefinition(name=name, capability_id=capability, metadata=metadata or None)

    @pytest.mark.parametrize(
        ("gate", "tool", "asks"),
        [
            (ApprovalGate(required_tool_names=frozenset({"pay"})), _tool(), True),
            (ApprovalGate(), _tool(), False),
            (ApprovalGate(), _tool(capability=None, **{NEEDS_APPROVAL: True}), True),
            (ApprovalGate(), _tool(capability=None), False),
            (ApprovalGate(gate_every_tool=True), _tool(), True),
            (ApprovalGate(always_asking_tool_names=frozenset({"pay"})), _tool(), True),
            (ApprovalGate(always_asking_checks={"pay": AsyncMock()}), _tool(), True),
            (ApprovalGate(), _tool(capability=None, **{ALWAYS_ASKS: True}), True),
            (
                ApprovalGate(),
                _tool(capability=None, **{PLATFORM_TOOL: True, CONDITIONAL_EXECUTION: "x"}),
                True,
            ),
            (ApprovalGate(), _tool(capability=None, **{CONDITIONAL_EXECUTION: "x"}), False),
            (
                ApprovalGate(gate_every_tool=True, asking_tool_names=frozenset({"pay"})),
                _tool(),
                False,
            ),
        ],
    )
    def test_each_source(self, gate: ApprovalGate, tool: ToolDefinition, asks: bool) -> None:
        assert gate.may_ask(tool) is asks
        capture = CaptureToolIdentity(
            registered={}, visibilities={"pay": "private"}, may_ask=gate.may_ask
        )
        assert capture.identity(tool).ui_visibility == ("redacted" if asks else "private")
