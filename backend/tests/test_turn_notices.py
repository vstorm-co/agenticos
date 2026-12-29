"""A bound MCP server missing one turn is told to the model without touching the system prompt."""

import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock
from uuid import uuid4

import httpx2 as httpx
import pytest
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    UserPromptPart,
)
from pydantic_ai.models import ModelRequestContext, ModelRequestParameters
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel
from pydantic_ai.models.test import TestModel
from pydantic_ai.providers.anthropic import AnthropicProvider
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.realtime.openai import OpenAIRealtimeModel
from pydantic_ai.toolsets import FunctionToolset

from app.agents.capabilities.system_reminders import wrap_reminder
from app.agents.factory import build_agent
from app.agents.instruction_authority import (
    STANDING_TEXTS_RESOURCE,
    TURN_NOTICES_RESOURCE,
    StandingText,
    turn_notice,
)
from app.agents.mcp import (
    LeftOutOnClash,
    McpServerSpec,
    ResilientMcpToolset,
    _make_toolset,
    unreachable_briefing,
)
from app.agents.model_resolver import ResolvedCredential
from app.agents.native_model_spec import NativeModelSpec
from app.agents.spec import AgentSpec, CapabilityBindingSpec
from app.agents.turn_notices import TurnNotices
from app.agents.voice import VoiceOptions
from app.core.secret_kinds import NoSecret
from app.schemas.local_target import NativeConversationTarget
from tests.test_agent_spec_and_factory import _model_spec

pytestmark = pytest.mark.anyio

NOTICE = unreachable_briefing("acme", binding="the connection 'acme'")
STATED = wrap_reminder(NOTICE, "system-reminder")


def search() -> str:
    """Search the orders."""
    return "S0042"


def _agent(
    notices: list[str],
    *,
    toolsets: list[Any] | None = None,
    model_spec: Any = None,
    capabilities: list[CapabilityBindingSpec] | None = None,
    **extras: Any,
) -> Any:
    return build_agent(
        AgentSpec(
            name="Sales", instructions="Answer sales questions.", capabilities=capabilities or []
        ),
        model_spec or _model_spec(),
        organization_id=uuid4(),
        resources={
            TURN_NOTICES_RESOURCE: notices,
            # A lowered block lands in the same request, after the hooks have run.
            STANDING_TEXTS_RESOURCE: [StandingText("project", "Prefer quarterly figures.")],
        },
        extra_toolsets=toolsets or [],
        **extras,
    )


class _Model:
    """Records what each request sent, and calls `tool` for the first `calls` of them."""

    def __init__(self, calls: int = 0, tool: str = "search") -> None:
        self.calls = calls
        self.tool = tool
        self.instructions: list[str] = []
        self.messages: list[list[ModelMessage]] = []

    def __call__(self, messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        self.instructions.append(info.instructions or "")
        self.messages.append(messages)
        if len(self.messages) <= self.calls:
            return ModelResponse(parts=[ToolCallPart(self.tool, {})])
        return ModelResponse(parts=[TextPart("Done.")])


async def _turn(built: Any, model: _Model, history: list[ModelMessage] | None = None) -> Any:
    with built.agent.override(model=FunctionModel(model)):
        return await built.agent.run("Any orders?", deps=built.deps, message_history=history)


def _prompts(message: ModelMessage) -> list[Any]:
    return [part.content for part in message.parts if isinstance(part, UserPromptPart)]


def _wire(message: ModelMessage) -> list[tuple[str, str]]:
    return [(part.part_kind, str(getattr(part, "content", part))) for part in message.parts]


async def test_an_outage_leaves_the_system_prompt_as_it_was_and_still_reaches_the_model():
    up, down, back = _Model(), _Model(), _Model()

    first = await _turn(_agent([], toolsets=[FunctionToolset([search])]), up)
    second = await _turn(_agent([NOTICE]), down, first.all_messages())
    await _turn(_agent([], toolsets=[FunctionToolset([search])]), back, second.all_messages())

    assert up.instructions == down.instructions == back.instructions
    tail = down.messages[0][-1]
    assert isinstance(tail, ModelRequest) and tail.instructions == down.instructions[0]
    assert _prompts(tail)[:2] == ["Any orders?", STATED]
    # Neither the history nor what a parked run stores of it carries the notice.
    assert b"did not answer" not in second.all_messages_json()
    assert "did not answer" not in str(back.messages[0])


async def test_anthropic_is_sent_the_same_system_blocks():
    """The bytes its signed thinking and its prompt cache are bound to."""
    sent: list[dict[str, Any]] = []

    def refuse(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(400, json={"error": {"message": "offline", "type": "invalid"}})

    client = httpx.AsyncClient(transport=httpx.MockTransport(refuse))
    model = AnthropicModel(
        "claude-opus-5-6", provider=AnthropicProvider(api_key="offline-test", http_client=client)
    )
    for notices in ([], [NOTICE]):
        built = _agent(notices)
        with built.agent.override(model=model), pytest.raises(Exception, match="offline"):
            await built.agent.run("Any orders?", deps=built.deps)

    up, down = sent
    assert up["system"] == down["system"]
    assert STATED not in json.dumps(up, ensure_ascii=False)
    assert STATED in [block.get("text") for block in down["messages"][0]["content"]]


async def test_the_notice_stays_in_the_message_it_was_first_stated_in():
    """Moving it to each new tail would edit a message the model already thought about."""
    model = _Model(calls=2)

    await _turn(_agent([NOTICE], toolsets=[FunctionToolset([search])]), model)

    assert len(model.messages) == 3
    for earlier, later in zip(model.messages, model.messages[1:], strict=False):
        assert [_wire(m) for m in later[: len(earlier)]] == [_wire(m) for m in earlier]
    assert str(model.messages[-1]).count("acme server") == 1


async def test_a_server_lost_mid_run_is_stated_from_there_on():
    def fails() -> str:
        """Search the orders."""
        raise ConnectionError("gone")

    guard = ResilientMcpToolset(FunctionToolset([fails]), name="acme", key="acme")
    steps = _Model()

    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        steps(messages, info)
        if len(steps.messages) == 1:
            return ModelResponse(parts=[ToolCallPart("fails", {})])
        return ModelResponse(parts=[TextPart("Unreachable.")])

    built = _agent([], toolsets=[guard])
    with built.agent.override(model=FunctionModel(respond)):
        await built.agent.run("Any orders?", deps=built.deps)

    before, after = steps.messages
    assert steps.instructions[0] == steps.instructions[1]
    assert "acme server is not available" not in str(before)
    assert "acme server is not available" in str(after[-1])


async def test_a_name_clash_is_stated_outside_the_system_prompt():
    clashing = LeftOutOnClash(
        FunctionToolset([search]), server="acme", binding="b", taken={"search": "this platform"}
    )
    plain, clashed = _Model(), _Model()

    await _turn(_agent([]), plain)
    await _turn(_agent([], toolsets=[clashing]), clashed)

    assert plain.instructions == clashed.instructions
    assert "its tool `search` has the name of a tool" in str(clashed.messages[0][-1])


async def test_a_lost_server_that_sends_instructions_is_the_platforms_notice_not_its_own():
    """Its instructions go out as information; the outage is the platform speaking."""
    server = _make_toolset(
        McpServerSpec(name="acme", url="https://a.example/mcp", include_instructions=True)
    )
    guard = ResilientMcpToolset(server, name="acme", key="acme")
    guard.down = True
    model = _Model()

    await _turn(_agent([], toolsets=[guard]), model)

    assert wrap_reminder(unreachable_briefing("acme", binding=None), "system-reminder") in (
        _prompts(model.messages[0][-1])
    )
    assert str(model.messages[0]).count("acme server is not available") == 1


async def test_a_delegate_run_twice_states_it_each_time():
    """A delegate's agent is built once and run once per task."""
    built, model = _agent([NOTICE]), _Model()

    await _turn(built, model)
    await _turn(built, model)

    assert [_prompts(messages[-1])[1] for messages in model.messages] == [STATED, STATED]


async def test_a_call_hears_it_in_its_instructions():
    """A realtime session runs no request hook, so the notice must not wait for one."""

    async def deny(ctx: Any, requests: Any) -> Any:
        return requests.build_results(approve_all=False)

    built = _agent([NOTICE], voice=VoiceOptions(on_deferred=deny))
    realtime = OpenAIRealtimeModel("gpt-realtime", provider=OpenAIProvider(api_key="sk-dummy"))

    async with built.agent._resolve_realtime_session(realtime, deps=built.deps) as session:
        assert NOTICE in (session.instructions or "")


def _said(text: str, minute: int = 0) -> ModelRequest:
    at = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(minutes=minute)
    return ModelRequest(parts=[UserPromptPart(text)], timestamp=at)


def _request(
    messages: list[ModelMessage], texts: list[str], *, capability: TurnNotices
) -> tuple[ModelRequestContext, Any]:
    context = ModelRequestContext(
        model=TestModel(),
        messages=messages,
        model_settings=None,
        model_request_parameters=ModelRequestParameters(
            instruction_parts=[turn_notice(text) for text in texts]
        ),
    )
    return context, capability.before_model_request(MagicMock(), context)


async def test_the_native_runtime_keeps_it_in_the_instructions():
    """Its history is digested, so a part gone next turn reads as an edited conversation."""
    native = NativeModelSpec(
        profile_id=uuid4(),
        label="Codex native",
        provider="native-codex",
        model="native-codex",
        params={},
        credential=ResolvedCredential(provider="native-codex", secret=NoSecret()),
        fallbacks=[],
        readonly_tools={},
        target=NativeConversationTarget(harness="codex", session_epoch=uuid4()),
    )
    model = _Model()

    await _turn(_agent([NOTICE], model_spec=native), model)

    assert NOTICE in model.instructions[0]
    assert STATED not in _prompts(model.messages[0][-1])


async def test_compaction_dropping_its_message_states_it_again():
    capability = TurnNotices()
    first = _said("hi")
    await _request([first], [NOTICE], capability=capability)[1]

    kept = _said("a summary", 1)
    sent = await _request([kept], [NOTICE], capability=capability)[1]

    assert _prompts(sent.messages[0]) == ["a summary", STATED]


@pytest.mark.parametrize("streamed", [False, True])
async def test_the_request_that_compacts_its_message_away_still_states_it(streamed):
    """Core compacts once every hook has run, so a hook alone is one request late."""

    def lookup() -> str:
        """Search the orders."""
        return "word " * 1_000

    built = _agent(
        [NOTICE],
        toolsets=[FunctionToolset([lookup])],
        capabilities=[
            CapabilityBindingSpec(
                id="compaction",
                config={
                    "strategy": "sliding_window",
                    "keep_messages": 2,
                    "max_fraction": 0.5,
                    "context_window": 1_000,
                },
            )
        ],
    )
    history: list[ModelMessage] = [
        message
        for turn in range(3)
        for message in (
            _said(f"Question {turn} " + "word " * 1_000, turn),
            ModelResponse(parts=[TextPart("Yes.")]),
        )
    ]
    model = _Model(calls=4, tool="lookup")

    async def stream(messages: list[ModelMessage], info: AgentInfo) -> AsyncIterator[Any]:
        (part,) = model(messages, info).parts
        if isinstance(part, ToolCallPart):
            yield {0: DeltaToolCall(name=part.tool_name, json_args="{}")}
        else:
            yield part.content

    function = FunctionModel(stream_function=stream) if streamed else FunctionModel(model)
    with built.agent.override(model=function):
        if streamed:
            async with built.agent.run_stream_events(
                "Any orders?", deps=built.deps, message_history=history
            ) as events:
                assert [event async for event in events]
        else:
            await built.agent.run("Any orders?", deps=built.deps, message_history=history)

    assert len(model.messages) == 5
    assert "Question 1" not in str(model.messages[0])
    assert "Any orders?" not in str(model.messages[-1])
    stated = [sum(_prompts(m).count(STATED) for m in sent) for sent in model.messages]
    assert stated == [1] * 5


async def test_a_suspended_response_is_continued_as_it_is():
    capability = TurnNotices()
    messages = [
        # Stored before requests were stamped.
        ModelRequest(parts=[UserPromptPart("hi")]),
        ModelResponse(parts=[TextPart("so far")]),
    ]

    continued = await _request(messages, [NOTICE], capability=capability)[1]
    following = [*messages, _said("and?", 2)]
    sent = await _request(following, [NOTICE], capability=capability)[1]

    assert continued.messages == messages
    assert capability._restated(messages) == messages
    assert _prompts(sent.messages[-1]) == ["and?", STATED]
