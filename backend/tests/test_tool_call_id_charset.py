"""Anthropic and Bedrock are sent tool call ids their APIs accept, whatever the history holds.

Driven through `build_model`, `build_chain` and the real adapters, over an
`httpx2.MockTransport` for Anthropic and a botocore `before-send` hook for Bedrock,
so the assertions read the request bodies as they would leave the process.
"""

import json
import re
import uuid
from collections.abc import AsyncIterable, AsyncIterator, Callable, Iterator
from contextlib import contextmanager
from typing import Any
from unittest.mock import AsyncMock, patch

import httpx2
import pytest
from botocore.awsrequest import AWSResponse
from pydantic_ai import Agent, DeferredToolRequests, DeferredToolResults
from pydantic_ai.exceptions import FallbackExceptionGroup
from pydantic_ai.messages import (
    AgentStreamEvent,
    ModelMessage,
    ModelRequest,
    ModelResponse,
    NativeToolCallPart,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models import Model, ModelRequestContext, ModelRequestParameters
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.models.bedrock import BedrockConverseModel
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.models.wrapper import WrapperModel
from pydantic_ai.settings import ModelSettings
from pydantic_ai.usage import RequestUsage

from app.agents.deps import AgentDeps
from app.agents.model_fallback import build_chain
from app.agents.model_resolver import (
    ModelRequestSpec,
    ProfileFallback,
    ResolvedCredential,
    build_model,
)
from app.agents.tool_call_id_charset import (
    StrictToolCallIdModel,
    fit_tool_call_ids,
    fitted_call_ids,
)
from app.agents.tool_call_ids import UniqueToolCallIds
from app.core.secret_kinds import ApiKeySecret, AwsCredentialsSecret
from tests.test_response_scoped_tool_call_ids import call, claude_text, down

pytestmark = pytest.mark.anyio

ACCEPTED = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
CLAUDE = ResolvedCredential(provider="anthropic", secret=ApiKeySecret(api_key="sk-ant-test-key"))
BEDROCK = ResolvedCredential(
    provider="bedrock",
    secret=AwsCredentialsSecret(
        aws_access_key_id="AKIATESTKEY",
        aws_secret_access_key="test-secret-access-key",
        region_name="us-east-1",
    ),
)
LOCAL = ResolvedCredential(
    provider="openai",
    secret=ApiKeySecret(api_key="sk-local-test"),
    base_url="https://llm.example/v1",
)

type Answer = Callable[[], httpx2.Response]


class Server:
    """Scripted endpoints behind the HTTP clients a test builds: answers in order, keeps each body."""

    def __init__(self, *answers: Answer) -> None:
        self.answers = list(answers)
        self.raw: list[tuple[str, bytes]] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.raw.append((request.url.host, request.content))
        return self.answers.pop(0)()

    def bodies(self, host: str) -> list[dict[str, Any]]:
        return [json.loads(raw) for sent_to, raw in self.raw if sent_to == host]

    @contextmanager
    def serving(self) -> Iterator[None]:
        def client() -> httpx2.AsyncClient:
            return httpx2.AsyncClient(transport=httpx2.MockTransport(self))

        with (
            patch("pydantic_ai.providers._openai_compatible.create_async_httpx2_client", client),
            patch("pydantic_ai.providers.anthropic.create_async_httpx2_client", client),
        ):
            yield


def claude_call(tool_use_id: str, tool: str = "lookup") -> Answer:
    """Anthropic's Messages stream asking for `tool` under its own id."""

    def answer() -> httpx2.Response:
        events: list[dict[str, Any]] = [
            {
                "type": "message_start",
                "message": {
                    "id": "msg_call",
                    "type": "message",
                    "role": "assistant",
                    "model": "claude-sonnet-5-5",
                    "content": [],
                    "stop_reason": None,
                    "stop_sequence": None,
                    "usage": {"input_tokens": 10, "output_tokens": 1},
                },
            },
            {
                "type": "content_block_start",
                "index": 0,
                "content_block": {"type": "tool_use", "id": tool_use_id, "name": tool, "input": {}},
            },
            {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "input_json_delta", "partial_json": "{}"},
            },
            {"type": "content_block_stop", "index": 0},
            {
                "type": "message_delta",
                "delta": {"stop_reason": "tool_use", "stop_sequence": None},
                "usage": {"output_tokens": 2},
            },
            {"type": "message_stop"},
        ]
        body = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)
        return httpx2.Response(200, text=body, headers={"content-type": "text/event-stream"})

    return answer


def _anthropic_ids(body: dict[str, Any]) -> tuple[list[str], list[str]]:
    """The tool use ids and the tool result ids an Anthropic request carries."""
    blocks = [b for m in body["messages"] for b in m["content"] if isinstance(b, dict)]
    return (
        [b["id"] for b in blocks if b["type"] == "tool_use"],
        [b["tool_use_id"] for b in blocks if b["type"] == "tool_result"],
    )


def _bedrock_ids(body: dict[str, Any]) -> tuple[list[str], list[str]]:
    blocks = [b for m in body["messages"] for b in m["content"]]
    return (
        [b["toolUse"]["toolUseId"] for b in blocks if "toolUse" in b],
        [b["toolResult"]["toolUseId"] for b in blocks if "toolResult" in b],
    )


def _agent(model: Model, **kwargs: Any) -> Agent[AgentDeps, Any]:
    agent = Agent[AgentDeps, Any](
        model, deps_type=AgentDeps, capabilities=[UniqueToolCallIds()], **kwargs
    )

    @agent.tool_plain
    def lookup() -> str:
        return "found"

    return agent


def _asked(call_id: str, tool: str = "lookup") -> list[ModelMessage]:
    """A call another provider made, and its result, as a stored history holds them."""
    return [
        ModelResponse(
            parts=[ToolCallPart(tool, {}, tool_call_id=call_id)],
            model_name="local-model",
            provider_name="openai",
        ),
        ModelRequest(parts=[ToolReturnPart(tool, "found", tool_call_id=call_id)]),
    ]


def _history(*call_ids: str) -> list[ModelMessage]:
    return [
        ModelRequest(parts=[UserPromptPart("look")]),
        *(message for call_id in call_ids for message in _asked(call_id)),
        ModelResponse(parts=[TextPart("done")], model_name="local-model", provider_name="openai"),
    ]


def _ids(messages: list[ModelMessage]) -> list[str]:
    return [
        part.tool_call_id
        for message in messages
        for part in message.parts
        if isinstance(part, ToolCallPart | ToolReturnPart)
    ]


def _unwrapped(model: Model) -> list[type[Model]]:
    """The wrapper classes around `model`'s provider client, outermost first, then its class."""
    chain: list[type[Model]] = []
    while isinstance(model, WrapperModel):
        chain.append(type(model))
        model = model.wrapped
    return [*chain, type(model)]


def test_ids_that_fit_are_kept_and_the_history_is_returned_as_it_is():
    history = _history("call_0", "toolu_01A-b_c")

    assert fit_tool_call_ids(history) is history


def test_a_call_and_its_result_get_one_replacement_inside_the_pattern():
    history = _history("call_0", "call_0~2", "functions.lookup:0")

    fitted = fit_tool_call_ids(history)

    ids = _ids(fitted)
    assert ids[:2] == ["call_0", "call_0"]
    assert ids[2] == ids[3] and ids[4] == ids[5]
    assert ids[2].startswith("call_0_2_") and ids[4].startswith("functions_lookup_0_")
    assert len(set(ids)) == 3
    assert all(ACCEPTED.match(call_id) for call_id in ids)
    assert _ids(history) == [
        "call_0",
        "call_0",
        "call_0~2",
        "call_0~2",
        "functions.lookup:0",
        "functions.lookup:0",
    ]


def test_a_very_long_id_is_cut_to_64_characters_and_stays_unique():
    first, second = "x" * 199 + "~1", "x" * 199 + "~2"

    replacements = fitted_call_ids(_history(first, second))

    assert all(ACCEPTED.match(new) and len(new) == 64 for new in replacements.values())
    assert replacements[first] != replacements[second]


def test_an_empty_id_gets_a_digest_its_call_and_result_share():
    """Left empty, the adapter would fill each part with a random id of its own."""
    fitted = _ids(fit_tool_call_ids(_history("")))

    assert fitted[0] == fitted[1] and ACCEPTED.match(fitted[0]) and len(fitted[0]) == 8


def test_a_replacement_an_id_in_the_history_already_holds_is_rehashed():
    taken = fitted_call_ids(_history("call_0~2"))["call_0~2"]

    replacements = fitted_call_ids(_history(taken, "call_0~2"))

    assert replacements["call_0~2"] != taken
    assert ACCEPTED.match(replacements["call_0~2"])


def test_two_ids_whose_first_replacement_collides_still_get_different_ones():
    first, second = "call\u00ea\u00cf0", "call\u01c8\u00ce0"
    history: list[ModelMessage] = [
        ModelResponse(
            parts=[
                ToolCallPart("lookup", {}, tool_call_id=first),
                ToolCallPart("lookup", {}, tool_call_id=second),
            ],
            provider_name="openai",
        ),
    ]

    replacements = fitted_call_ids(history)

    assert replacements[first] != replacements[second]
    assert all(ACCEPTED.match(new) for new in replacements.values())


def test_an_earlier_ids_replacement_does_not_change_as_the_history_grows():
    short = fitted_call_ids(_history("call_0~2"))
    longer = fitted_call_ids(_history("call_0~2", "call_0~3", "functions.lookup:0"))

    assert longer["call_0~2"] == short["call_0~2"]
    assert fitted_call_ids(_history("call_0~2", "call_0~3")) == fitted_call_ids(
        _history("call_0~2", "call_0~3")
    )


def test_a_native_tool_part_keeps_the_id_its_provider_issued():
    history: list[ModelMessage] = [
        ModelRequest(parts=[UserPromptPart("search")]),
        ModelResponse(
            parts=[NativeToolCallPart("web_search", {}, tool_call_id="srvtoolu~1")],
            provider_name="anthropic",
        ),
    ]

    assert fit_tool_call_ids(history) is history


async def test_every_path_that_sends_the_history_sends_the_same_ids():
    """A request, a stream, a token count and a compaction of one history agree."""
    seen: dict[str, list[str]] = {}

    def respond(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        seen["request"] = _ids(messages)
        return ModelResponse(parts=[TextPart("done")])

    async def stream(messages: list[ModelMessage], _info: AgentInfo) -> AsyncIterator[str]:
        seen["request_stream"] = _ids(messages)
        yield "done"

    async def count_tokens(messages: list[ModelMessage], *_: Any) -> RequestUsage:
        seen["count_tokens"] = _ids(messages)
        return RequestUsage()

    async def compact(context: ModelRequestContext, **_: Any) -> ModelResponse:
        seen["compact_messages"] = _ids(context.messages)
        return ModelResponse(parts=[TextPart("summary")])

    inner = FunctionModel(respond, stream_function=stream)
    history = _history("call_0~2", "functions.lookup:0")
    parameters = ModelRequestParameters()
    model = StrictToolCallIdModel(inner)
    with (
        patch.object(inner, "count_tokens", AsyncMock(side_effect=count_tokens)),
        patch.object(inner, "compact_messages", AsyncMock(side_effect=compact)),
    ):
        await model.request(history, None, parameters)
        async with model.request_stream(history, None, parameters) as response:
            async for _event in response:
                pass
        await model.count_tokens(history, None, parameters)
        await model.compact_messages(
            ModelRequestContext(
                model=inner,
                messages=history,
                model_settings=ModelSettings(),
                model_request_parameters=parameters,
            )
        )

    expected = _ids(fit_tool_call_ids(history))
    assert set(seen) == {"request", "request_stream", "count_tokens", "compact_messages"}
    assert all(ids == expected for ids in seen.values())
    assert expected != _ids(history)


@pytest.mark.parametrize(
    ("credential", "strict"),
    [(CLAUDE, True), (BEDROCK, True), (LOCAL, False)],
    ids=["anthropic", "bedrock", "openai"],
)
def test_only_the_providers_that_refuse_other_ids_are_wrapped(credential, strict):
    model_name = "claude-sonnet-5-5" if credential is CLAUDE else "some-model"
    classes = _unwrapped(build_model(credential, model_name))

    assert (StrictToolCallIdModel in classes) is strict
    if strict:
        assert classes[-1] in {AnthropicModel, BedrockConverseModel}
        assert classes[-2] is StrictToolCallIdModel


def test_every_strict_member_of_a_fallback_chain_is_wrapped():
    spec = ModelRequestSpec(
        profile_id=uuid.uuid4(),
        label="local",
        provider="openai",
        model="local-model",
        params={},
        credential=LOCAL,
        fallbacks=[
            ProfileFallback(CLAUDE, "claude-sonnet-5-5"),
            ProfileFallback(BEDROCK, "anthropic.claude-sonnet-5-5-v1:0"),
        ],
    )

    chain = build_chain(spec, ModelSettings())

    assert StrictToolCallIdModel not in _unwrapped(chain.primary.model)
    for candidate in chain.fallbacks:
        classes = _unwrapped(candidate.model)
        assert classes[-2] is StrictToolCallIdModel
        assert classes[-1] in {AnthropicModel, BedrockConverseModel}


async def test_a_fallback_to_anthropic_with_a_legacy_renamed_history_is_sent_ids_it_accepts():
    server = Server(call("chatcmpl-1"), down, claude_text)
    spec = ModelRequestSpec(
        profile_id=uuid.uuid4(),
        label="local",
        provider="openai",
        model="local-model",
        params={},
        credential=LOCAL,
        fallbacks=[ProfileFallback(CLAUDE, "claude-sonnet-5-5")],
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

    result = await agent.run(
        "once more", deps=AgentDeps(), message_history=_history("call_0", "call_0~2")
    )

    assert result.output == "done"
    stored = _ids(result.all_messages())
    assert stored == ["call_0", "call_0", "call_0~2", "call_0~2", "call_0_r2", "call_0_r2"]
    (sent,) = server.bodies("api.anthropic.com")
    uses, results = _anthropic_ids(sent)
    assert uses == results
    assert uses[0] == "call_0" and uses[2] == "call_0_r2"
    assert uses[1] != "call_0~2" and len(set(uses)) == 3
    assert all(ACCEPTED.match(tool_id) for tool_id in uses)


def _bedrock_refusal(sent: list[dict[str, Any]]) -> Callable[..., AWSResponse]:
    """A `before-send` hook that keeps each Bedrock request body and refuses it locally.

    Registered for every Bedrock operation, so no request leaves the process. The
    refusal ends the run; what is asserted is the body Bedrock would have received.
    """

    class Raw:
        def __init__(self, body: bytes) -> None:
            self.body = body

        def stream(self, **_: Any) -> Iterator[bytes]:
            yield self.body

    refusal = json.dumps({"message": "recorded, not sent"}).encode()

    def before_send(request: Any, **_: Any) -> AWSResponse:
        sent.append(json.loads(request.body))
        headers = {"content-type": "application/json", "x-amzn-errortype": "ValidationException"}
        return AWSResponse(request.url, 400, headers, Raw(refusal))

    return before_send


async def test_a_fallback_to_bedrock_with_a_legacy_renamed_history_is_sent_ids_it_accepts():
    server = Server(call("chatcmpl-1"), down)
    spec = ModelRequestSpec(
        profile_id=uuid.uuid4(),
        label="local",
        provider="openai",
        model="local-model",
        params={},
        credential=LOCAL,
        fallbacks=[ProfileFallback(BEDROCK, "anthropic.claude-sonnet-5-5-v1:0")],
    )
    with server.serving():
        chain = build_chain(spec, ModelSettings())
    bedrock = chain.fallbacks[0].model
    while isinstance(bedrock, WrapperModel):
        bedrock = bedrock.wrapped
    assert isinstance(bedrock, BedrockConverseModel)
    sent: list[dict[str, Any]] = []
    bedrock.client.meta.events.register("before-send.bedrock-runtime", _bedrock_refusal(sent))
    agent = Agent[AgentDeps, Any](
        chain.primary.model,
        deps_type=AgentDeps,
        capabilities=[*chain.capabilities(), UniqueToolCallIds()],
    )

    @agent.tool_plain
    def lookup() -> str:
        return "found"

    with pytest.raises(FallbackExceptionGroup) as refused:
        await agent.run(
            "once more",
            deps=AgentDeps(),
            message_history=_history("call_0", "call_0~2", "functions.lookup:0"),
        )

    assert "recorded, not sent" in str(refused.value.exceptions[-1])
    (body,) = sent
    uses, results = _bedrock_ids(body)
    assert uses == results and len(set(uses)) == 4
    assert uses[0] == "call_0" and uses[3] == "call_0_r2"
    assert uses[2].startswith("functions_lookup_0_")
    assert all(ACCEPTED.match(tool_id) for tool_id in uses)


async def test_a_parked_call_with_a_legacy_id_resumes_on_anthropic_under_its_stored_id():
    server = Server(claude_text)
    with server.serving():
        model = build_model(CLAUDE, "claude-sonnet-5-5")
    agent = _agent(model, output_type=[str, DeferredToolRequests])

    @agent.tool_plain(requires_approval=True)
    def delete_row() -> str:
        return "deleted"

    parked: list[ModelMessage] = [
        ModelRequest(parts=[UserPromptPart("tidy up")]),
        ModelResponse(
            parts=[ToolCallPart("delete_row", {}, tool_call_id="call_0~2")],
            model_name="local-model",
            provider_name="openai",
        ),
    ]

    result = await agent.run(
        deps=AgentDeps(),
        message_history=parked,
        deferred_tool_results=DeferredToolResults(approvals={"call_0~2": True}),
    )

    assert result.output == "done"
    assert _ids(result.all_messages()) == ["call_0~2", "call_0~2"]
    (body,) = server.bodies("api.anthropic.com")
    uses, results = _anthropic_ids(body)
    assert uses == results and uses[0] != "call_0~2"
    assert ACCEPTED.match(uses[0])


async def test_another_providers_id_reaches_a_streamed_anthropic_request_inside_the_pattern():
    server = Server(claude_text)
    with server.serving():
        model = build_model(CLAUDE, "claude-sonnet-5-5")

    async def watch(_ctx: Any, events: AsyncIterable[AgentStreamEvent]) -> None:
        async for _event in events:
            pass

    result = await _agent(model).run(
        "once more",
        deps=AgentDeps(),
        message_history=_history("functions.lookup:0"),
        event_stream_handler=watch,
    )

    assert result.output == "done"
    (body,) = server.bodies("api.anthropic.com")
    uses, results = _anthropic_ids(body)
    assert uses == results and ACCEPTED.match(uses[0])
    assert uses[0] != "functions.lookup:0"


async def test_a_conversation_only_on_anthropic_sends_the_same_bytes_as_the_bare_adapter():
    wrapped_server = Server(claude_call("toolu_01AbC"), claude_text)
    bare_server = Server(claude_call("toolu_01AbC"), claude_text)
    with wrapped_server.serving():
        wrapped = build_model(CLAUDE, "claude-sonnet-5-5")
    with bare_server.serving():
        bare = build_model(CLAUDE, "claude-sonnet-5-5")
    assert isinstance(wrapped, StrictToolCallIdModel) and isinstance(bare, StrictToolCallIdModel)

    await _agent(wrapped).run("look", deps=AgentDeps())
    await _agent(bare.wrapped).run("look", deps=AgentDeps())

    assert [raw for _, raw in wrapped_server.raw] == [raw for _, raw in bare_server.raw]
    assert _anthropic_ids(json.loads(wrapped_server.raw[1][1])) == (
        ["toolu_01AbC"],
        ["toolu_01AbC"],
    )


def test_a_new_rename_keeps_to_the_pattern_next_to_a_legacy_one():
    from app.agents.tool_call_ids import fresh_call_id

    used = {"call_0", "call_0~2"}

    assert fresh_call_id("call_0", used) == "call_0_r2"
    assert ACCEPTED.match("call_0_r2")
