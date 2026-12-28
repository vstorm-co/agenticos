"""A custom OpenAI-compatible endpoint keeps the tool call ids its server numbers per response.

The server here numbers every response's calls from `call_0`, as some self-hosted
servers do. The profile is built through `build_model` and the real
`OpenAIChatModel`, over an `httpx2.MockTransport` that records each request body, so
what the server is sent back is asserted on the wire rather than on a mock.
"""

import json
import re
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any
from unittest.mock import patch

import httpx2
import pytest
from pydantic_ai import Agent, DeferredToolRequests, DeferredToolResults
from pydantic_ai.messages import (
    ModelMessage,
    ModelMessagesTypeAdapter,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models import Model
from pydantic_ai.models.openai import OpenAIChatModel, OpenAIResponsesModel
from pydantic_ai.settings import ModelSettings

from app.agents.deps import AgentDeps
from app.agents.model_fallback import build_chain
from app.agents.model_resolver import (
    PROVIDERS,
    ModelRequestSpec,
    ProfileFallback,
    ResolvedCredential,
    build_model,
)
from app.agents.tool_call_ids import UniqueToolCallIds
from app.core.secret_kinds import ApiKeySecret
from app.services.run_stream import RunFrames
from app.services.transcript import run_messages

pytestmark = pytest.mark.anyio

ENDPOINT = "https://llm.example/v1"
SCOPED = re.compile(r"^call_0_[0-9A-Za-z]{8}$")
ANTHROPIC_TOOL_ID = re.compile(r"^[a-zA-Z0-9_-]+$")

type Answer = Callable[[], httpx2.Response]


def _completion(response_id: str, message: dict[str, Any], finish: str) -> dict[str, Any]:
    return {
        "id": response_id,
        "object": "chat.completion",
        "created": 1,
        "model": "local-model",
        "choices": [{"index": 0, "finish_reason": finish, "message": message}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12},
    }


def call(response_id: str = "", tool: str = "lookup") -> Answer:
    """A response asking for `tool` as `call_0`, whatever it asked for before."""
    message = {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {"id": "call_0", "type": "function", "function": {"name": tool, "arguments": "{}"}}
        ],
    }
    return lambda: httpx2.Response(200, json=_completion(response_id, message, "tool_calls"))


def text(response_id: str = "", content: str = "done") -> Answer:
    message = {"role": "assistant", "content": content}
    return lambda: httpx2.Response(200, json=_completion(response_id, message, "stop"))


def streamed_call(*chunk_ids: str) -> Answer:
    """`call_0` streamed over one chunk per id: the call, its arguments, the finish."""

    def chunk(chunk_id: str, delta: dict[str, Any], finish: str | None) -> str:
        body = {
            "id": chunk_id,
            "object": "chat.completion.chunk",
            "created": 1,
            "model": "local-model",
            "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
        }
        return f"data: {json.dumps(body)}\n\n"

    first, arguments, finish = chunk_ids
    opening = {"index": 0, "id": "call_0", "type": "function", "function": {"name": "lookup"}}
    body = (
        chunk(first, {"role": "assistant", "tool_calls": [opening]}, None)
        + chunk(arguments, {"tool_calls": [{"index": 0, "function": {"arguments": "{}"}}]}, None)
        + chunk(finish, {}, "tool_calls")
        + "data: [DONE]\n\n"
    )
    return lambda: httpx2.Response(200, text=body, headers={"content-type": "text/event-stream"})


def streamed_text(response_id: str) -> Answer:
    body = (
        "data: "
        + json.dumps(
            {
                "id": response_id,
                "object": "chat.completion.chunk",
                "created": 1,
                "model": "local-model",
                "choices": [
                    {
                        "index": 0,
                        "delta": {"role": "assistant", "content": "done"},
                        "finish_reason": "stop",
                    }
                ],
            }
        )
        + "\n\ndata: [DONE]\n\n"
    )
    return lambda: httpx2.Response(200, text=body, headers={"content-type": "text/event-stream"})


def down() -> httpx2.Response:
    return httpx2.Response(
        503, json={"error": {"message": "overloaded"}}, headers={"x-should-retry": "false"}
    )


class Server:
    """A scripted server behind every endpoint a test builds: answers in order, keeps each body."""

    def __init__(self, *answers: Answer) -> None:
        self.answers = list(answers)
        self.bodies: list[tuple[str, dict[str, Any]]] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.bodies.append((request.url.host, json.loads(request.content)))
        return self.answers.pop(0)()

    def sent(self, host: str = "llm.example") -> list[dict[str, Any]]:
        return [body for sent_to, body in self.bodies if sent_to == host]

    @contextmanager
    def serving(self) -> Iterator[None]:
        def client() -> httpx2.AsyncClient:
            return httpx2.AsyncClient(transport=httpx2.MockTransport(self))

        with (
            patch("pydantic_ai.providers._openai_compatible.create_async_httpx2_client", client),
            patch("pydantic_ai.providers.anthropic.create_async_httpx2_client", client),
        ):
            yield

    def model(self, provider: str = "openai_compatible") -> Model:
        """A profile on `provider` whose client reaches this server."""
        with self.serving():
            return build_model(_credential(provider), "local-model")


def _credential(provider: str = "openai_compatible") -> ResolvedCredential:
    return ResolvedCredential(
        provider=provider, secret=ApiKeySecret(api_key="sk-local-test"), base_url=ENDPOINT
    )


def _agent(model: Model, **kwargs: Any) -> Agent[AgentDeps, Any]:
    agent = Agent[AgentDeps, Any](
        model, deps_type=AgentDeps, capabilities=[UniqueToolCallIds()], **kwargs
    )

    @agent.tool_plain
    def lookup() -> str:
        return "found"

    return agent


def _ids(messages: list[ModelMessage]) -> list[str]:
    return [
        part.tool_call_id
        for message in messages
        if isinstance(message, ModelResponse)
        for part in message.parts
        if isinstance(part, ToolCallPart)
    ]


def _wire_ids(body: dict[str, Any]) -> tuple[list[str], list[str]]:
    """The call ids and the result ids a Chat Completions request carries."""
    calls = [
        c["id"]
        for m in body["messages"]
        if m["role"] == "assistant"
        for c in m.get("tool_calls") or []
    ]
    results = [m["tool_call_id"] for m in body["messages"] if m["role"] == "tool"]
    return calls, results


def _round_trip(messages: list[ModelMessage]) -> list[ModelMessage]:
    """As a parked run's state stores it and reads it back."""
    return ModelMessagesTypeAdapter.validate_json(ModelMessagesTypeAdapter.dump_json(messages))


async def test_a_reused_id_is_stored_per_response_and_sent_back_as_the_server_wrote_it():
    server = Server(call("chatcmpl-1"), call("chatcmpl-2"), text("chatcmpl-3"))
    result = await _agent(server.model()).run("look twice", deps=AgentDeps())

    first, second = _ids(result.all_messages())
    assert SCOPED.match(first) and SCOPED.match(second) and first != second
    # Each request gets the server's own `call_0`, paired with its own result.
    assert _wire_ids(server.sent()[1]) == (["call_0"], ["call_0"])
    assert _wire_ids(server.sent()[2]) == (["call_0", "call_0"], ["call_0", "call_0"])


async def test_a_response_without_an_id_is_scoped_by_its_timestamp():
    server = Server(call(), call(), text())
    result = await _agent(server.model()).run("look twice", deps=AgentDeps())

    first, second = _ids(result.all_messages())
    assert SCOPED.match(first) and SCOPED.match(second) and first != second
    assert _wire_ids(server.sent()[2]) == (["call_0", "call_0"], ["call_0", "call_0"])


async def test_a_server_repeating_its_response_id_is_still_kept_apart_by_the_capability():
    """Both responses qualify `call_0` with the same scope, so they collide again;
    `UniqueToolCallIds` renames the second, and that one goes back as stored."""
    server = Server(call("chatcmpl-same"), call("chatcmpl-same"), text("chatcmpl-same"))
    result = await _agent(server.model()).run("look twice", deps=AgentDeps())

    first, second = _ids(result.all_messages())
    assert SCOPED.match(first)
    assert second == f"{first}_r2"
    assert _wire_ids(server.sent()[2]) == (["call_0", second], ["call_0", second])


async def test_the_console_the_transcript_and_the_run_agree_on_a_streamed_id():
    server = Server(
        streamed_call("chatcmpl-1", "chatcmpl-1", "chatcmpl-1"),
        streamed_call("chatcmpl-2", "chatcmpl-2", "chatcmpl-2"),
        streamed_text("chatcmpl-3"),
    )
    frames: list[tuple[str, dict[str, Any]]] = []

    async def emit(kind: str, data: dict[str, Any]) -> None:
        frames.append((kind, data))

    run_frames = RunFrames(emit=emit)
    agent = _agent(server.model())
    async with agent.iter("look twice", deps=AgentDeps()) as agent_run:
        await run_frames.drive(agent_run)
    assert agent_run.result is not None

    shown = [
        data["tool_call_id"]
        for kind, data in frames
        if kind == "part_start" and "tool_call_id" in data
    ]
    recorded = [call["tool_call_id"] for call in run_frames.tool_calls]
    kept = _ids(run_messages(agent_run.result))
    assert shown == recorded == kept
    assert all(SCOPED.match(call_id) for call_id in kept) and len(set(kept)) == 2
    assert _wire_ids(server.sent()[2]) == (["call_0", "call_0"], ["call_0", "call_0"])


async def test_chunks_that_change_their_id_send_the_stored_id_back_and_keep_the_pairs():
    """The call is scoped by the chunk it arrived in and the response by its last
    chunk, so the server's own id cannot be restored; the unique stored one is sent."""
    server = Server(
        streamed_call("chunk-a", "chunk-b", "chunk-c"),
        streamed_call("chunk-d", "chunk-e", "chunk-f"),
        streamed_text("chunk-g"),
    )
    agent = _agent(server.model())
    async with agent.iter("look twice", deps=AgentDeps()) as agent_run:
        await RunFrames(emit=_ignore).drive(agent_run)
    assert agent_run.result is not None

    kept = _ids(agent_run.result.all_messages())
    assert len(set(kept)) == 2
    assert _wire_ids(server.sent()[2]) == (kept, kept)


async def _ignore(_kind: str, _data: dict[str, Any]) -> None:
    return None


async def test_an_approved_call_resumes_under_its_stored_id_and_the_server_gets_its_own():
    server = Server(call("chatcmpl-1", tool="delete_row"), call("chatcmpl-2"), text("chatcmpl-3"))
    agent = _agent(server.model(), output_type=[str, DeferredToolRequests])

    @agent.tool_plain(requires_approval=True)
    def delete_row() -> str:
        return "deleted"

    parked = await agent.run("tidy up", deps=AgentDeps())
    assert isinstance(parked.output, DeferredToolRequests)
    (approval,) = parked.output.approvals
    assert SCOPED.match(approval.tool_call_id)

    resumed = await agent.run(
        deps=AgentDeps(),
        message_history=_round_trip(parked.all_messages()),
        deferred_tool_results=DeferredToolResults(approvals={approval.tool_call_id: True}),
    )

    assert resumed.output == "done"
    first, second = _ids(resumed.all_messages())
    assert first == approval.tool_call_id and SCOPED.match(second) and second != first
    returns = [
        part
        for message in resumed.all_messages()
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, ToolReturnPart)
    ]
    assert [part.tool_call_id for part in returns] == [first, second]
    assert _wire_ids(server.sent()[1]) == (["call_0"], ["call_0"])
    assert _wire_ids(server.sent()[2]) == (["call_0", "call_0"], ["call_0", "call_0"])


def _legacy_history() -> list[ModelMessage]:
    """A history stored before the profile scoped its ids: the reuse renamed `~2`."""

    def asked(call_id: str, response_id: str) -> list[ModelMessage]:
        return [
            ModelResponse(
                parts=[ToolCallPart("lookup", {}, tool_call_id=call_id)],
                model_name="local-model",
                provider_name="openai",
                provider_response_id=response_id,
            ),
            ModelRequest(parts=[ToolReturnPart("lookup", "found", tool_call_id=call_id)]),
        ]

    return [
        ModelRequest(parts=[UserPromptPart("look twice")]),
        *asked("call_0", "chatcmpl-old-1"),
        *asked("call_0~2", "chatcmpl-old-2"),
        ModelResponse(parts=[TextPart("done")], model_name="local-model", provider_name="openai"),
    ]


async def test_a_history_stored_with_renamed_ids_resumes_unchanged_beside_scoped_ones():
    server = Server(call("chatcmpl-new"), text("chatcmpl-end"))
    result = await _agent(server.model()).run(
        "once more", deps=AgentDeps(), message_history=_round_trip(_legacy_history())
    )

    *legacy, new = _ids(result.all_messages())
    assert legacy == ["call_0", "call_0~2"]
    assert SCOPED.match(new)
    assert _wire_ids(server.sent()[0]) == (["call_0", "call_0~2"], ["call_0", "call_0~2"])
    assert _wire_ids(server.sent()[1]) == (
        ["call_0", "call_0~2", "call_0"],
        ["call_0", "call_0~2", "call_0"],
    )


def claude_text() -> httpx2.Response:
    """Anthropic's Messages stream answering `done`."""
    events = [
        (
            "message_start",
            {
                "type": "message_start",
                "message": {
                    "id": "msg_1",
                    "type": "message",
                    "role": "assistant",
                    "model": "claude-sonnet-5-5",
                    "content": [],
                    "stop_reason": None,
                    "stop_sequence": None,
                    "usage": {"input_tokens": 10, "output_tokens": 1},
                },
            },
        ),
        (
            "content_block_start",
            {
                "type": "content_block_start",
                "index": 0,
                "content_block": {"type": "text", "text": ""},
            },
        ),
        (
            "content_block_delta",
            {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "text_delta", "text": "done"},
            },
        ),
        ("content_block_stop", {"type": "content_block_stop", "index": 0}),
        (
            "message_delta",
            {
                "type": "message_delta",
                "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                "usage": {"output_tokens": 2},
            },
        ),
        ("message_stop", {"type": "message_stop"}),
    ]
    body = "".join(f"event: {name}\ndata: {json.dumps(data)}\n\n" for name, data in events)
    return httpx2.Response(200, text=body, headers={"content-type": "text/event-stream"})


async def test_a_fallback_to_anthropic_receives_ids_its_pattern_accepts():
    """Anthropic and Bedrock refuse a tool use id outside `[a-zA-Z0-9_-]`. Another
    provider is sent the stored ids, which are unique and inside that set."""
    server = Server(call("chatcmpl-1"), call("chatcmpl-2"), down, claude_text)
    claude = ResolvedCredential(
        provider="anthropic", secret=ApiKeySecret(api_key="sk-ant-test-key")
    )
    spec = ModelRequestSpec(
        profile_id=uuid.uuid4(),
        label="local",
        provider="openai_compatible",
        model="local-model",
        params={},
        credential=_credential(),
        fallbacks=[ProfileFallback(claude, "claude-sonnet-5-5")],
    )
    with server.serving():
        chain = build_chain(spec, ModelSettings())
        agent = Agent[AgentDeps, Any](
            chain.primary.model,
            deps_type=AgentDeps,
            capabilities=[*chain.capabilities(), UniqueToolCallIds()],
        )

        @agent.tool_plain
        def lookup() -> str:
            return "found"

        result = await agent.run("look twice", deps=AgentDeps())

    assert result.output == "done"
    (sent,) = server.sent("api.anthropic.com")
    uses = [
        b["id"]
        for m in sent["messages"]
        for b in m["content"]
        if isinstance(b, dict) and b["type"] == "tool_use"
    ]
    answers = [
        b["tool_use_id"]
        for m in sent["messages"]
        for b in m["content"]
        if isinstance(b, dict) and b["type"] == "tool_result"
    ]
    assert uses == answers == _ids(result.all_messages())
    assert len(set(uses)) == 2
    assert all(ANTHROPIC_TOOL_ID.match(tool_id) for tool_id in uses)


async def test_a_provider_outside_the_pilot_keeps_renaming_and_sends_the_rename():
    server = Server(call("chatcmpl-1"), call("chatcmpl-2"), text("chatcmpl-3"))
    result = await _agent(server.model("openai")).run("look twice", deps=AgentDeps())

    assert _ids(result.all_messages()) == ["call_0", "call_0_r2"]
    assert _wire_ids(server.sent()[2]) == (["call_0", "call_0_r2"], ["call_0", "call_0_r2"])


def test_the_pilot_is_built_on_an_adapter_that_scopes_ids():
    """Pydantic AI scopes ids only in its OpenAI Chat and Responses adapters; a
    provider added to the pilot on any other adapter would get no protection from it."""
    pilot = {pid for pid, spec in PROVIDERS.items() if spec.response_scoped_tool_call_ids}
    assert pilot == {"openai_compatible"}
    for provider_id in pilot:
        model = build_model(_credential(provider_id), "local-model")
        assert isinstance(model, OpenAIChatModel | OpenAIResponsesModel)
        assert model.profile.get("tool_call_ids_are_response_scoped") is True
