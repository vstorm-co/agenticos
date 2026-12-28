"""A private call named on an approval card is shown redacted, live as well as stored.

The card names the call to the person asked, so hiding it live while the stored
row and the continuation show it redacted made one call read three ways in one
turn. Only a call a card names is shown: one a remembered approval, an
approve-all conversation, an approved plan or a check that did not ask let
through stays private. Each case is driven through a built agent, and the live
frames, a channel's progress and the stored transcript are read as a person who
may not configure the agent reads them.
"""

import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.exceptions import CallDeferred
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, DeltaToolCalls, FunctionModel
from pydantic_ai.tools import DeferredToolRequests, DeferredToolResults, ToolApproved
from pydantic_ai.toolsets import AbstractToolset, FunctionToolset

from app.agents.approval import ApprovalDecision, ApprovalGranted
from app.agents.capabilities import REGISTRY, CapabilityBuildContext, register
from app.agents.capabilities._registry import CapabilityToolInfo
from app.agents.factory import build_agent
from app.agents.mcp import NEEDS_APPROVAL, PLATFORM_TOOL
from app.agents.model_resolver import ModelRequestSpec, ResolvedCredential
from app.agents.spec import AgentSpec
from app.core.secret_kinds import ApiKeySecret
from app.schemas.conversation import ToolCallRead
from app.services.agent_runner import ApprovalChannel
from app.services.channels.live_reply import channel_stream
from app.services.operator_plan import PlanGrant
from app.services.run_stream import RunFrames
from app.services.tool_visibility import (
    REDACTED_RESULT,
    TOOL_FRAMES,
    view_frame,
    view_tool_calls,
)
from app.services.transcript import tool_calls_in

pytestmark = [pytest.mark.anyio, pytest.mark.security]

CAPABILITY = "test_private_payments"
SECRET = "account 42"
SETTLE_ASKS = {"always": False}
"""What the `settle` tool's own check answers for its next call."""


class _Payments(AbstractCapability[Any]):
    def get_toolset(self) -> AbstractToolset[Any]:
        def pay(account: str) -> str:
            """Pay into an account."""
            return f"paid into {account}"

        def peek(account: str) -> str:
            """Read an account."""
            return f"balance of {account}"

        def wait(account: str) -> str:
            """Wait for an account to be confirmed elsewhere."""
            raise CallDeferred

        def sign(account: str) -> str:
            """Sign for an account."""
            return f"signed for {account}"

        def settle(account: str) -> str:
            """Settle an account."""
            return f"settled {account}"

        toolset: FunctionToolset[Any] = FunctionToolset()
        for tool in (pay, peek, wait, sign, settle):
            toolset.add_function(tool, takes_ctx=False)
        return toolset


async def _settle_asks(_deps: Any, _args: Any) -> bool:
    return SETTLE_ASKS["always"]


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
            CapabilityToolInfo(id="wait", description="Wait."),
            CapabilityToolInfo(id="sign", description="Sign.", always_requires_approval=True),
            CapabilityToolInfo(id="settle", description="Settle."),
        ),
        always_asks_when={"settle": _settle_asks},
    )
    def _build(ctx: CapabilityBuildContext) -> _Payments:
        return _Payments()

    yield
    REGISTRY.pop(CAPABILITY)


def _mcp_toolset() -> FunctionToolset[Any]:
    """Tools no capability owns, marked by their binding as needing approval."""

    def transfer(account: str) -> str:
        """Transfer to an account."""
        return f"transferred to {account}"

    def platform_refund(account: str) -> str:
        """Refund an account through the platform."""
        return f"refunded {account}"

    toolset: FunctionToolset[Any] = FunctionToolset()
    toolset.add_function(
        transfer, takes_ctx=False, metadata={NEEDS_APPROVAL: True}, ui_visibility="private"
    )
    toolset.add_function(
        platform_refund,
        takes_ctx=False,
        metadata={NEEDS_APPROVAL: True, PLATFORM_TOOL: True},
        ui_visibility="private",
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


def _built(
    source: str,
    tool: str = "pay",
    *,
    consent: str | None = None,
    decided: dict[str, ApprovalDecision] | None = None,
) -> Any:
    """An agent hiding its payment tools, gated by one approval source.

    `consent` names what answers a gated call without a card: a remembered
    approval, an approve-all conversation, an approved plan, or a run nobody follows.
    """
    binding: dict[str, Any] = {
        "id": CAPABILITY,
        "tool_overrides": {
            name: {"ui_visibility": "private"} for name in ("pay", "peek", "wait", "sign", "settle")
        },
    }
    if source == "binding":
        binding["tool_approval"] = {"pay": "required", "settle": "required"}
    spec = AgentSpec(name="Clerk", capabilities=[binding])
    run_id = uuid.uuid4()
    built = build_agent(
        spec,
        _model_spec(),
        organization_id=uuid.uuid4(),
        agent_id=uuid.uuid4(),
        run_id=run_id,
        request_approval=ApprovalChannel(
            organization_id=uuid.uuid4(),
            agent_id=uuid.uuid4(),
            run_id=run_id,
            decided=dict(decided or {}),
            standing_consent_by=uuid.uuid4() if consent == "approve_all" else None,
            tool_consent=(
                AsyncMock(return_value=uuid.uuid4()) if consent == "remembered" else None
            ),
            plan_consent=(
                AsyncMock(return_value=PlanGrant(uuid.uuid4(), uuid.uuid4()))
                if consent == "plan"
                else None
            ),
            nobody_waits=consent == "nobody_waits",
        ),
        gate_every_tool=source == "conversation",
        extra_toolsets=[_mcp_toolset()] if source == "mcp" else None,
    )
    return built, _calling(tool)


async def _frames(
    built: Any, model: FunctionModel, **run: Any
) -> tuple[list[tuple[str, Any]], list[tuple[str, Any]]]:
    """The live frames a non-author and an author receive."""
    frames: list[tuple[str, dict[str, Any]]] = []

    async def emit(kind: str, payload: dict[str, Any]) -> None:
        frames.append((kind, payload))

    with built.agent.override(model=model):
        async with built.agent.iter(deps=built.deps, **run) as agent_run:
            await RunFrames(emit=emit).drive(agent_run)

    def seen_by(may_see_hidden: bool) -> list[tuple[str, Any]]:
        return [
            (kind, shown)
            for kind, payload in frames
            if (shown := view_frame(kind, payload, may_see_hidden=may_see_hidden)) is not None
        ]

    return seen_by(False), seen_by(True)


async def _live(
    source: str, tool: str, *, consent: str | None = None
) -> tuple[list[tuple[str, Any]], list[tuple[str, Any]]]:
    built, model = _built(source, tool, consent=consent)
    return await _frames(built, model, user_prompt="Pay Ada")


async def _channel_steps(built: Any, model: FunctionModel, **run: Any) -> list[tuple[str, str]]:
    """The steps a channel's progress shows, as (call id, status)."""
    sink = MagicMock(step=AsyncMock(), add=AsyncMock())
    with built.agent.override(model=model):
        async with built.agent.iter(deps=built.deps, **run) as agent_run:
            await channel_stream(sink, "en")(agent_run)
    return [(call.args[0].id, call.args[0].status) for call in sink.step.await_args_list]


async def _channel(source: str, tool: str, *, consent: str | None = None) -> list[str]:
    built, model = _built(source, tool, consent=consent)
    return [call_id for call_id, _status in await _channel_steps(built, model, user_prompt="Pay")]


async def _stored(
    source: str, tool: str, *, consent: str | None = None
) -> tuple[list[ToolCallRead], list[ToolCallRead]]:
    """The transcript a non-author and an author read after the turn."""
    from app.repositories import conversation as conversation_repo

    built, model = _built(source, tool, consent=consent)
    with built.agent.override(model=model):
        result = await built.agent.run("Pay Ada", deps=built.deps)
    parked = isinstance(result.output, DeferredToolRequests)
    db = MagicMock(flush=AsyncMock(), refresh=AsyncMock())
    rows: list[ToolCallRead] = []
    for call in tool_calls_in(
        result.new_messages(),
        identities=built.deps.tool_identities,
        definitions=built.deps.tool_definitions,
    ):
        status = "awaiting_approval" if parked else "completed"
        row = await conversation_repo.create_tool_call(
            db,
            message_id=uuid.uuid4(),
            tool_call_id=call.tool_call_id,
            tool_name=call.tool_name,
            args=call.args,
            started_at=datetime.now(UTC),
            status=status,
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
                status=status,
                started_at=row.started_at,
                ui_visibility=row.ui_visibility,
            )
        )
    return view_tool_calls(rows, may_see_hidden=False), view_tool_calls(rows, may_see_hidden=True)


def _calls(frames: list[tuple[str, Any]]) -> list[tuple[str, Any, Any]]:
    return [
        (payload["tool_name"], payload["args"], payload.get("ui_visibility"))
        for kind, payload in frames
        if kind == "tool_call"
    ]


CARDED = [
    pytest.param("binding", "pay", id="binding-tool-approval"),
    pytest.param("mcp", "transfer", id="mcp-needs-approval"),
    pytest.param("binding", "sign", id="always-asks"),
]


@pytest.mark.parametrize(("source", "tool"), CARDED)
async def test_a_private_call_its_approval_card_names_reads_the_same_everywhere(
    source: str, tool: str
) -> None:
    """Shown redacted once the card names it: live, in a channel and stored."""
    others, author = await _live(source, tool)
    assert _calls(others) == [(tool, {"account": SECRET}, "redacted")]
    assert not any(kind == "part_start" for kind, _payload in others)
    assert _calls(author) == [(tool, {"account": SECRET}, "private")]

    assert await _channel(source, tool) == ["c1"]

    stored_for_others, stored_for_author = await _stored(source, tool)
    assert [(call.tool_name, call.args, call.result) for call in stored_for_others] == [
        (tool, {"account": SECRET}, REDACTED_RESULT)
    ]
    assert [call.result for call in stored_for_author] == [SECRET]


async def test_ask_all_shows_a_private_call_redacted_from_its_first_frame() -> None:
    """No remembered approval or plan answers a conversation that asks about every
    tool, so each private call it makes will be on a card: the person chatting is
    shown it by name and arguments as soon as it starts."""
    others, author = await _live("conversation", "peek")
    assert [kind for kind, _payload in others if kind in TOOL_FRAMES][:1] == ["part_start"]
    assert {
        payload.get("ui_visibility")
        for kind, payload in others
        if kind in ("part_start", "tool_call", "tool_result")
    } == {"redacted"}
    assert _calls(others) == [("peek", {"account": SECRET}, "redacted")]
    assert _calls(author) == _calls(others)

    assert await _channel("conversation", "peek") == ["c1"]

    stored_for_others, _stored_for_author = await _stored("conversation", "peek")
    assert [call.result for call in stored_for_others] == [REDACTED_RESULT]


NO_CARD = [
    pytest.param("binding", "pay", "remembered", id="remembered-approval"),
    pytest.param("binding", "pay", "approve_all", id="approve-all"),
    pytest.param("mcp", "platform_refund", "plan", id="approved-plan"),
    pytest.param("binding", "settle", "remembered", id="check-said-no"),
    pytest.param("binding", "sign", "nobody_waits", id="always-asks-nobody-follows"),
]


@pytest.mark.parametrize(("source", "tool", "consent"), NO_CARD)
async def test_a_private_call_no_card_named_stays_private(
    source: str, tool: str, consent: str
) -> None:
    """Let through, or refused, without a card: nobody but the author sees it."""
    others, author = await _live(source, tool, consent=consent)
    assert tool not in repr(others)
    assert SECRET not in repr(others)
    assert [name for name, _args, _shown in _calls(author)] == [tool]

    assert await _channel(source, tool, consent=consent) == []

    stored_for_others, stored_for_author = await _stored(source, tool, consent=consent)
    assert stored_for_others == []
    assert [call.tool_name for call in stored_for_author] == [tool]


async def test_a_check_that_asks_puts_a_remembered_tool_on_a_card() -> None:
    """The tool and the remembered approval of `check-said-no`: a call its check
    says must always ask parks, so its card names it."""
    SETTLE_ASKS["always"] = True
    try:
        others, _author = await _live("binding", "settle", consent="remembered")
    finally:
        SETTLE_ASKS["always"] = False
    assert _calls(others) == [("settle", {"account": SECRET}, "redacted")]


async def test_a_parked_call_resumed_after_a_reload_stays_redacted_and_shows_once() -> None:
    """The continuation runs the call its card named: redacted, one call frame each."""
    built, model = _built("binding", "pay")
    with built.agent.override(model=model):
        parked = await built.agent.run("Pay Ada", deps=built.deps)
    assert isinstance(parked.output, DeferredToolRequests)
    resume: dict[str, Any] = {
        "message_history": parked.all_messages(),
        "deferred_tool_results": DeferredToolResults(approvals={"c1": ToolApproved()}),
    }
    approved = ApprovalGranted({"account": SECRET}, on_card=True)

    resumed, _model = _built("binding", "pay", decided={"c1": approved})
    others, author = await _frames(resumed, model, **resume)
    assert _calls(others) == [("pay", {"account": SECRET}, "redacted")]
    assert [payload["content"] for kind, payload in others if kind == "tool_result"] == [
        REDACTED_RESULT
    ]
    assert [kind for kind, _payload in author].count("tool_call") == 1
    assert resumed.deps.tool_identities["c1"].ui_visibility == "redacted"

    in_channel, _model = _built("binding", "pay", decided={"c1": approved})
    assert await _channel_steps(in_channel, model, **resume) == [
        ("c1", "in_progress"),
        ("c1", "complete"),
    ]


async def test_a_private_tool_nothing_can_gate_stays_out_of_every_view() -> None:
    others, author = await _live("binding", "peek")
    assert "peek" not in repr(others)
    assert SECRET not in repr(others)
    assert any(kind == "tool_call" and payload["tool_name"] == "peek" for kind, payload in author)

    assert await _channel("binding", "peek") == []


async def test_a_private_call_left_waiting_with_no_card_stays_private() -> None:
    """Deferred for something other than an approval, nobody was shown it."""
    others, author = await _live("binding", "wait")
    assert "wait" not in repr(others)
    assert any(kind == "tool_call" and payload["tool_name"] == "wait" for kind, payload in author)

    assert await _channel("binding", "wait") == []
