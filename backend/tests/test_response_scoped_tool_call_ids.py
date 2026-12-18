"""Response-scoped tool call ids on the verified OpenAI-compatible profiles (#3560).

A self-hosted server that speaks Chat Completions may name every response's first
call `call_0`. On a verified profile Pydantic AI qualifies each id with its
response as it arrives (`call_0_<8 base62>`) and strips that again on the copy it
sends back, so the history, the stream, the transcript and an approval all hold a
unique id while the server is handed back the one it issued. Every other profile
keeps AgenticOS's own renaming (`call_0~2`), which also stays behind the verified
ones as a backstop - see `app/agents/tool_call_ids.py`.

The server here is a real HTTP server on loopback, scripted to do exactly the
thing that breaks: every response that calls a tool calls it `call_0`.
"""

import json
import re
import threading
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.tools import DeferredToolRequests, DeferredToolResults, ToolApproved
from pydantic_ai.toolsets import AbstractToolset, FunctionToolset

from app.agents.capabilities import (
    REGISTRY,
    CapabilityBuildContext,
    CapabilityToolInfo,
    load_builtins,
    register,
)
from app.agents.capabilities.approval import ApprovalGranted
from app.agents.factory import BuiltAgent, build_agent
from app.agents.model_resolver import ModelRequestSpec, ResolvedCredential, build_model
from app.agents.spec import AgentSpec
from app.core.secret_kinds import ApiKeySecret, NoSecret, SecretValue
from app.services.agent_runner import ApprovalChannel
from app.services.run_stream import RunFrames
from app.services.transcript import run_messages, settled_calls_in, tool_calls_in

pytestmark = pytest.mark.anyio

VERIFIED = ("openai_compatible", "ollama", "litellm")
QUALIFIED = re.compile(r"^call_0_[0-9A-Za-z]{8}$")
LOOKUP = "lookup"
GATED_CAPABILITY = "test_response_scoped_gated"
GATED_TOOL = "send_report"


@dataclass
class RepeatingServer:
    """A Chat Completions server that names every response's tool call `call_0`.

    It calls `tool` unless the conversation it is sent ends on a tool result, and
    answers `done` then. `response_id` is the `id` of each completion: unique by
    default, the same on every one when `constant_response_id` is set - which is
    what makes Pydantic AI's per-response scope collide.

    Attributes:
        requests: Every request body it was sent, in order.
    """

    tool: str = LOOKUP
    constant_response_id: bool = False
    requests: list[dict[str, Any]] = field(default_factory=list)
    url: str = ""
    _served: int = 0

    def respond(self, body: dict[str, Any]) -> tuple[str, list[dict[str, Any]] | None]:
        self.requests.append(body)
        self._served += 1
        response_id = "chatcmpl-same" if self.constant_response_id else f"chatcmpl-{self._served}"
        if body["messages"][-1]["role"] == "tool":
            return response_id, None
        return response_id, [
            {
                "index": 0,
                "id": "call_0",
                "type": "function",
                "function": {"name": self.tool, "arguments": "{}"},
            }
        ]

    def sent_call_ids(self, request: int = -1) -> list[str]:
        """The tool call ids one request carried, on the calls and on their results, in order."""
        ids: list[str] = []
        for message in self.requests[request]["messages"]:
            ids.extend(call["id"] for call in message.get("tool_calls") or [])
            if message["role"] == "tool":
                ids.append(message["tool_call_id"])
        return ids


def _completion(response_id: str, calls: list[dict[str, Any]] | None) -> dict[str, Any]:
    message: dict[str, Any] = {"role": "assistant", "content": None if calls else "done"}
    if calls:
        message["tool_calls"] = [{k: v for k, v in c.items() if k != "index"} for c in calls]
    return {
        "id": response_id,
        "object": "chat.completion",
        "created": 1_766_000_000,
        "model": "local-model",
        "choices": [
            {"index": 0, "message": message, "finish_reason": "tool_calls" if calls else "stop"}
        ],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
    }


def _chunks(response_id: str, calls: list[dict[str, Any]] | None) -> Iterator[dict[str, Any]]:
    def chunk(delta: dict[str, Any], finish: str | None = None) -> dict[str, Any]:
        return {
            "id": response_id,
            "object": "chat.completion.chunk",
            "created": 1_766_000_000,
            "model": "local-model",
            "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
        }

    if calls is None:
        yield chunk({"role": "assistant", "content": "do"})
        yield chunk({"content": "ne"})
        yield chunk({}, "stop")
        return
    # The id and name first, the arguments after, the way a real server splits them.
    yield chunk(
        {
            "role": "assistant",
            "tool_calls": [{**calls[0], "function": {**calls[0]["function"], "arguments": ""}}],
        }
    )
    yield chunk({"tool_calls": [{"index": 0, "function": {"arguments": "{}"}}]})
    yield chunk({}, "tool_calls")


@pytest.fixture
def server() -> Iterator[RepeatingServer]:
    scripted = RepeatingServer()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            response_id, calls = scripted.respond(body)
            if not body.get("stream"):
                payload = json.dumps(_completion(response_id, calls)).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for chunk in _chunks(response_id, calls):
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")

        def log_message(self, *_args: object) -> None:
            return

    http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    scripted.url = f"http://127.0.0.1:{http.server_address[1]}/v1"
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    yield scripted
    http.shutdown()
    http.server_close()


class _Gated(AbstractCapability[Any]):
    """One side-effecting tool, so a park and a resume are the gate's alone."""

    def get_toolset(self) -> AbstractToolset[Any]:
        def send_report() -> str:
            """Send the report, once a person has said yes."""
            return "sent"

        toolset: FunctionToolset[Any] = FunctionToolset()
        toolset.add_function(send_report, takes_ctx=False)
        return toolset


@pytest.fixture(autouse=True)
def gated_capability() -> Iterator[None]:
    load_builtins()

    @register(
        id=GATED_CAPABILITY,
        name="Send report",
        category="test",
        description="A side-effecting action that must be approved",
        side_effecting=True,
        tools=(CapabilityToolInfo(id=GATED_TOOL, description="Sends the report."),),
    )
    def _build(_ctx: CapabilityBuildContext) -> _Gated:
        return _Gated()

    yield
    REGISTRY.pop(GATED_CAPABILITY)


def _secret(provider: str) -> SecretValue:
    return NoSecret() if provider in {"ollama", "litellm"} else ApiKeySecret(api_key="sk-local")


def _credential(provider: str, url: str) -> ResolvedCredential:
    return ResolvedCredential(provider=provider, secret=_secret(provider), base_url=url)


def _model_spec(provider: str, url: str) -> ModelRequestSpec:
    return ModelRequestSpec(
        profile_id=uuid.uuid4(),
        label="Local",
        provider=provider,
        model="local-model",
        params={},
        credential=_credential(provider, url),
        fallbacks=[],
    )


def _lookup_toolset() -> FunctionToolset[Any]:
    def lookup() -> str:
        """Look the thing up."""
        return "found"

    toolset: FunctionToolset[Any] = FunctionToolset()
    toolset.add_function(lookup, takes_ctx=False)
    return toolset


def _agent(provider: str, url: str, channel: ApprovalChannel | None = None) -> BuiltAgent:
    spec = AgentSpec(name="Clerk", capabilities=[{"id": GATED_CAPABILITY, "approval": "required"}])
    return build_agent(
        spec,
        _model_spec(provider, url),
        organization_id=uuid.uuid4() if channel is None else channel.organization_id,
        run_id=None if channel is None else channel.run_id,
        request_approval=channel,
        extra_toolsets=[_lookup_toolset()],
    )


def _channel(run_id: uuid.UUID, **decided: Any) -> ApprovalChannel:
    return ApprovalChannel(
        organization_id=uuid.uuid4(), agent_id=uuid.uuid4(), run_id=run_id, decided=decided
    )


def _ids(messages: list[ModelMessage]) -> list[str]:
    return [
        part.tool_call_id
        for message in messages
        if isinstance(message, ModelResponse)
        for part in message.parts
        if isinstance(part, ToolCallPart)
    ]


async def _streamed(
    built: BuiltAgent, prompt: str, history: list[ModelMessage]
) -> tuple[RunFrames, list[tuple[str, dict[str, Any]]], list[ModelMessage], Any]:
    """One streamed turn through `RunFrames`, as the console drives it."""
    frames: list[tuple[str, dict[str, Any]]] = []

    async def emit(kind: str, data: dict[str, Any]) -> None:
        frames.append((kind, data))

    runner = RunFrames(emit=emit, prompt=prompt)
    async with built.agent.iter(prompt, deps=built.deps, message_history=history) as run:
        await runner.drive(run)
    assert run.result is not None
    return runner, frames, run.result.all_messages(), run.result


@pytest.mark.parametrize("provider", VERIFIED)
def test_a_verified_profile_scopes_tool_call_ids_to_their_response(provider: str) -> None:
    model = build_model(_credential(provider, "http://127.0.0.1:9/v1"), "local-model")
    assert model.profile.get("tool_call_ids_are_response_scoped") is True


@pytest.mark.parametrize(
    ("provider", "base_url", "model_name"),
    [
        ("openai", "http://127.0.0.1:9/v1", "local-model"),
        ("opencode_go", None, "local-model"),
        ("openrouter", None, "openai/local-model"),
    ],
)
def test_an_unverified_profile_keeps_the_provider_s_ids(
    provider: str, base_url: str | None, model_name: str
) -> None:
    credential = ResolvedCredential(
        provider=provider, secret=ApiKeySecret(api_key="sk-local"), base_url=base_url
    )
    model = build_model(credential, model_name)
    assert model.profile.get("tool_call_ids_are_response_scoped", False) is False


@pytest.mark.parametrize("provider", VERIFIED)
async def test_a_repeated_id_is_stored_unique_and_sent_back_as_the_server_issued_it(
    provider: str, server: RepeatingServer
) -> None:
    built = _agent(provider, server.url)
    first = await built.agent.run("one", deps=built.deps)
    second = await built.agent.run("two", deps=built.deps, message_history=first.all_messages())

    ids = _ids(second.all_messages())
    assert len(ids) == 2
    assert len(set(ids)) == 2
    assert all(QUALIFIED.match(call_id) for call_id in ids)
    # Both calls and both results, under the id the server gave each of them.
    assert server.sent_call_ids() == ["call_0", "call_0", "call_0", "call_0"]
    recorded = tool_calls_in(run_messages(second))
    assert [(call.tool_call_id, call.result) for call in recorded] == [(ids[1], "found")]


@pytest.mark.parametrize("provider", VERIFIED)
async def test_the_stream_the_final_response_and_the_transcript_agree_on_the_id(
    provider: str, server: RepeatingServer
) -> None:
    built = _agent(provider, server.url)
    _, _, history, _ = await _streamed(built, "one", [])
    runner, frames, messages, result = await _streamed(built, "two", history)

    first_id, second_id = _ids(messages)
    assert first_id != second_id
    assert QUALIFIED.match(second_id)
    started = [
        data["tool_call_id"]
        for kind, data in frames
        if kind == "part_start" and "tool_call_id" in data
    ]
    called = [data["tool_call_id"] for kind, data in frames if kind == "tool_call"]
    returned = [data["tool_call_id"] for kind, data in frames if kind == "tool_result"]
    assert started == called == returned == [second_id]
    assert [call["tool_call_id"] for call in runner.tool_calls] == [second_id]
    assert [call.tool_call_id for call in tool_calls_in(run_messages(result))] == [second_id]
    assert server.sent_call_ids() == ["call_0", "call_0", "call_0", "call_0"]


@pytest.mark.parametrize("stream", [False, True])
async def test_a_server_repeating_its_response_id_is_still_kept_apart_by_the_backstop(
    stream: bool, server: RepeatingServer
) -> None:
    """The same response `id` every time gives Pydantic AI the same scope, so the
    qualified ids collide, and AgenticOS's own renaming tells them apart."""
    server.constant_response_id = True
    built = _agent("openai_compatible", server.url)
    if stream:
        _, _, history, _ = await _streamed(built, "one", [])
        _, frames, messages, _ = await _streamed(built, "two", history)
        started = [
            d["tool_call_id"] for k, d in frames if k == "part_start" and "tool_call_id" in d
        ]
        assert started == [_ids(messages)[1]]
    else:
        first = await built.agent.run("one", deps=built.deps)
        second = await built.agent.run("two", deps=built.deps, message_history=first.all_messages())
        messages = second.all_messages()

    first_id, second_id = _ids(messages)
    assert QUALIFIED.match(first_id)
    assert second_id == f"{first_id}~2"


@pytest.mark.security
@pytest.mark.parametrize("stream", [False, True])
async def test_an_approval_parks_and_resumes_the_call_it_was_asked_about(
    stream: bool, server: RepeatingServer
) -> None:
    """Two `call_0`s in one conversation, and the decision reaches the gated one."""
    built = _agent("openai_compatible", server.url)
    looked_up = await built.agent.run("look it up", deps=built.deps)

    server.tool = GATED_TOOL
    run_id = uuid.uuid4()
    parking = _channel(run_id)
    parked_build = _agent("openai_compatible", server.url, parking)
    if stream:
        _, _, parked_history, parked = await _streamed(
            parked_build, "send it", looked_up.all_messages()
        )
    else:
        parked = await parked_build.agent.run(
            "send it", deps=parked_build.deps, message_history=looked_up.all_messages()
        )
        parked_history = parked.all_messages()

    assert isinstance(parked.output, DeferredToolRequests)
    lookup_id, gated_id = _ids(parked_history)
    assert lookup_id != gated_id
    assert QUALIFIED.match(gated_id)
    assert [call.tool_call_id for call in parked.output.approvals] == [gated_id]
    assert list(parking.parked.values()) == [gated_id]

    resuming = _channel(run_id, **{gated_id: ApprovalGranted(tool_args={})})
    resumed_build = _agent("openai_compatible", server.url, resuming)
    resumed = await resumed_build.agent.run(
        deps=resumed_build.deps,
        message_history=parked_history,
        deferred_tool_results=DeferredToolResults(approvals={gated_id: ToolApproved()}),
    )

    assert resumed.output == "done"
    assert settled_calls_in(run_messages(resumed)) == {gated_id: "sent"}
    assert server.sent_call_ids() == ["call_0", "call_0", "call_0", "call_0"]


def _legacy_history() -> list[ModelMessage]:
    """A conversation stored before #3560: the second `call_0` renamed `call_0~2`, and parked."""
    return [
        ModelRequest(parts=[UserPromptPart("look it up")]),
        ModelResponse(parts=[ToolCallPart(LOOKUP, {}, tool_call_id="call_0")]),
        ModelRequest(parts=[ToolReturnPart(LOOKUP, "found", tool_call_id="call_0")]),
        ModelResponse(parts=[TextPart("done")]),
        ModelRequest(parts=[UserPromptPart("send it")]),
        ModelResponse(parts=[ToolCallPart(GATED_TOOL, {}, tool_call_id="call_0~2")]),
    ]


async def test_a_legacy_suffix_resumes_unchanged_and_a_new_call_does_not_collide(
    server: RepeatingServer,
) -> None:
    run_id = uuid.uuid4()
    resuming = _channel(run_id, **{"call_0~2": ApprovalGranted(tool_args={})})
    resumed_build = _agent("openai_compatible", server.url, resuming)
    resumed = await resumed_build.agent.run(
        deps=resumed_build.deps,
        message_history=_legacy_history(),
        deferred_tool_results=DeferredToolResults(approvals={"call_0~2": ToolApproved()}),
    )

    assert resumed.output == "done"
    assert settled_calls_in(run_messages(resumed)) == {"call_0~2": "sent"}
    # A suffix this release did not write is not one it strips.
    assert server.sent_call_ids() == ["call_0", "call_0", "call_0~2", "call_0~2"]

    built = _agent("openai_compatible", server.url)
    later = await built.agent.run("again", deps=built.deps, message_history=resumed.all_messages())
    ids = _ids(later.all_messages())
    assert ids[:2] == ["call_0", "call_0~2"]
    assert QUALIFIED.match(ids[2])
    assert server.sent_call_ids() == [
        "call_0",
        "call_0",
        "call_0~2",
        "call_0~2",
        "call_0",
        "call_0",
    ]


async def test_an_unverified_profile_still_renames_a_repeated_id_itself(
    server: RepeatingServer,
) -> None:
    built = _agent("openai", server.url)
    first = await built.agent.run("one", deps=built.deps)
    second = await built.agent.run("two", deps=built.deps, message_history=first.all_messages())

    assert _ids(second.all_messages()) == ["call_0", "call_0~2"]
    assert server.sent_call_ids() == ["call_0", "call_0", "call_0~2", "call_0~2"]
