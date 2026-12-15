"""A model response replaced mid-stream, and one whose stream was cut short.

Driven through a real agent rather than hand-made events: the replacement comes
from a `wrap_model_request` hook that stops the model's stream and answers
instead - what a parallel input guardrail does - and the retries from hooks
raising `RetryModelRequest`, which is how fallbacks and retries reach a run.
"""

import asyncio
import json
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from pydantic_ai import Agent, RetryModelRequest
from pydantic_ai.capabilities import AbstractCapability, WrapModelRequestHandler
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequestAttempt,
    ModelResponse,
    ModelResponseOrigin,
    PartDeltaEvent,
    PartStartEvent,
    TextPart,
    TextPartDelta,
    ToolCallPart,
)
from pydantic_ai.models import ModelRequestContext, ModelRequestParameters, StreamedResponse
from pydantic_ai.models.fallback import FallbackModel
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel
from pydantic_ai.models.wrapper import WrapperModel
from pydantic_ai.settings import ModelSettings
from pydantic_ai.tools import RunContext

from app.agents.manifest import (
    MAX_RECORDED_ATTEMPTS,
    RecordingModel,
    RequestAttempts,
    RunRecorder,
    as_payload,
    fit,
)
from app.schemas.conversation import MessagePart
from app.schemas.run_manifest import RunManifestRead
from app.services.channels.live_reply import LiveReply, StreamedReply, channel_stream
from app.services.live_turn import _replay
from app.services.run_stream import RunFrames

pytestmark = pytest.mark.anyio


@dataclass
class _Replace(AbstractCapability[Any]):
    """Stops the first request's stream once it has shown something, and answers itself."""

    shown: asyncio.Event = field(default_factory=asyncio.Event)
    answer: ModelResponse = field(
        default_factory=lambda: ModelResponse(parts=[TextPart("The replacement.")])
    )

    async def wrap_model_request(
        self,
        ctx: RunContext[Any],
        *,
        request_context: ModelRequestContext,
        handler: WrapModelRequestHandler,
    ) -> ModelResponse:
        if ctx.run_step != 1:
            return await handler(request_context)
        streaming = asyncio.ensure_future(handler(request_context))
        await self.shown.wait()
        streaming.cancel()
        return self.answer


def _model(gate: _Replace, *first: str | dict[int, DeltaToolCall]) -> FunctionModel:
    async def stream(
        messages: list[ModelMessage], info: AgentInfo
    ) -> AsyncIterator[str | dict[int, DeltaToolCall]]:
        if len(messages) > 1:
            yield "Done."
            return
        for piece in first:
            yield piece
        gate.shown.set()
        await asyncio.sleep(3600)

    return FunctionModel(stream_function=stream)


async def _frames(agent: Agent[None, str]) -> tuple[RunFrames, list[tuple[str, dict[str, Any]]]]:
    sent: list[tuple[str, dict[str, Any]]] = []

    async def emit(kind: str, payload: dict[str, Any]) -> None:
        sent.append((kind, payload))

    frames = RunFrames(emit=emit)
    async with agent.iter("Question") as run:
        await frames.drive(run)
    return frames, sent


class TestTheSocketAndTheTimeline:
    async def test_what_the_replaced_response_streamed_is_taken_back_on_both(self) -> None:
        gate = _Replace()
        agent = Agent(_model(gate, "A draft ", "nobody should keep"), capabilities=[gate])

        frames, sent = await _frames(agent)

        kinds = [kind for kind, _ in sent]
        replaced = kinds.index("response_replaced")
        assert sent[replaced] == ("response_replaced", {"attempt": 2})
        assert [p["content"] for k, p in sent[:replaced] if k == "text_delta"] == [
            "A draft ",
            "nobody should keep",
        ]
        assert [p["content"] for k, p in sent[replaced:] if k == "text_delta"] == [
            "The replacement."
        ]
        assert frames.timeline.text == "The replacement."
        assert sent[-1] == ("final_result", {"output": "The replacement."})

    async def test_a_previewed_tool_call_is_dropped_and_its_id_is_free_again(self) -> None:
        gate = _Replace(
            answer=ModelResponse(
                parts=[ToolCallPart(tool_name="lookup", args={}, tool_call_id="call-1")]
            )
        )
        agent = Agent(
            _model(gate, {0: DeltaToolCall(name="lookup", json_args="{", tool_call_id="call-1")}),
            capabilities=[gate],
        )

        @agent.tool_plain
        def lookup() -> str:
            return "found"

        frames, sent = await _frames(agent)

        starts = [p["tool_call_id"] for k, p in sent if k == "part_start" and "tool_call_id" in p]
        assert starts == ["call-1", "call-1"]
        assert [p["tool_call_id"] for k, p in sent if k == "tool_call"] == ["call-1"]
        assert [call["tool_call_id"] for call in frames.tool_calls] == ["call-1"]
        assert [part.tool_call_id for part in frames.timeline.parts if part.type == "tool"] == [
            "call-1"
        ]

    async def test_a_stream_with_one_response_sends_no_replacement(self) -> None:
        async def stream(messages: list[ModelMessage], info: AgentInfo) -> AsyncIterator[str]:
            yield "Only answer."

        _, sent = await _frames(Agent(FunctionModel(stream_function=stream)))

        assert "response_replaced" not in [kind for kind, _ in sent]

    async def test_a_late_event_from_the_replaced_response_is_dropped(self) -> None:
        """An engine that runs an attempt again can still deliver the old one's events."""

        def origin(attempt: int) -> ModelResponseOrigin:
            return ModelResponseOrigin(run_id="run", run_step=1, attempt=attempt)

        async def events() -> AsyncIterator[object]:
            yield PartStartEvent(index=0, part=TextPart("Old "), origin=origin(1))
            yield PartStartEvent(index=0, part=TextPart("New"), origin=origin(2))
            yield PartDeltaEvent(index=0, delta=TextPartDelta("late"), origin=origin(1))
            yield PartDeltaEvent(index=0, delta=TextPartDelta("."), origin=origin(2))

        sent: list[tuple[str, dict[str, Any]]] = []

        async def emit(kind: str, payload: dict[str, Any]) -> None:
            sent.append((kind, payload))

        frames = RunFrames(emit=emit)
        await frames.request(events(), set())

        assert frames.timeline.text == "New."
        assert [k for k, _ in sent].count("response_replaced") == 1
        assert "late" not in json.dumps(sent)

    async def test_the_saved_trace_replays_the_replacement_in_order(self) -> None:
        """A follower reading the trace takes the draft back where the live client did."""
        gate = _Replace()
        agent = Agent(_model(gate, "A draft"), capabilities=[gate])
        frames, sent = await _frames(agent)
        trace = [{"seq": i, "type": kind, "data": data} for i, (kind, data) in enumerate(sent)]

        replay = _replay(trace)

        kinds = [frame["type"] for frame in replay]
        replaced = kinds.index("response_replaced")
        assert "A draft" in json.dumps(replay[:replaced])
        assert "A draft" not in json.dumps(replay[replaced:])
        stored = frames.timeline.stored() or frames.timeline.parts
        reread = [MessagePart.model_validate(part.model_dump()) for part in stored]
        assert "".join(part.text or "" for part in reread if part.type == "text") == (
            "The replacement."
        )


class TestAChannelReply:
    async def test_an_edited_reply_shows_only_the_replacement(self) -> None:
        gate = _Replace()
        agent = Agent(_model(gate, "A draft"), capabilities=[gate])
        pushed: list[str] = []

        async def push(text: str) -> None:
            pushed.append(text)

        reply = LiveReply(push, now=lambda: 1000.0)
        async with agent.iter("Question") as run:
            await channel_stream(reply)(run)

        assert reply.text == "The replacement."

    async def test_a_platform_stream_that_already_showed_the_draft_is_rewritten_whole(
        self,
    ) -> None:
        native = _Native()
        clock = iter(range(100, 10_000, 10))
        reply = StreamedReply(native, now=lambda: float(next(clock)))
        gate = _Replace()
        agent = Agent(_model(gate, "A draft"), capabilities=[gate])

        async with agent.iter("Question") as run:
            await channel_stream(reply)(run)

        assert native.appended == ["A draft"]
        assert not await reply.finish(reply.text, failed=False, feedback_run_id=None)
        assert native.finished == [""]

    async def test_a_platform_stream_that_showed_nothing_yet_carries_on(self) -> None:
        native = _Native()
        reply = StreamedReply(native, now=lambda: 0.0)
        await reply.add("A draft")
        await reply.rewind(0)
        await reply.add("The answer.")

        assert await reply.finish("The answer.", failed=False, feedback_run_id=None)
        assert native.appended == ["The answer."]


@dataclass
class _Native:
    appended: list[str] = field(default_factory=list)
    finished: list[str] = field(default_factory=list)
    handle: str = "message-1"

    async def append(self, text: str) -> None:
        self.appended.append(text)

    async def step(self, step: object) -> None:
        return None

    async def finish(self, text: str, *, failed: bool, feedback_run_id: str | None) -> None:
        self.finished.append(text)


@dataclass
class _RejectFirst(AbstractCapability[Any]):
    async def after_model_request(
        self,
        ctx: RunContext[Any],
        *,
        request_context: ModelRequestContext,
        response: ModelResponse,
    ) -> ModelResponse:
        if request_context.attempt == 1:
            raise RetryModelRequest()
        return response


@dataclass
class _RetryOnError(AbstractCapability[Any]):
    async def on_model_request_error(
        self,
        ctx: RunContext[Any],
        *,
        request_context: ModelRequestContext,
        error: Exception,
    ) -> ModelResponse:
        if request_context.attempt == 1:
            raise RetryModelRequest()
        raise error


def _recorded(model: Any, *capabilities: AbstractCapability[Any]) -> tuple[Agent, RunRecorder]:
    recorder = RunRecorder()
    agent = Agent(
        RecordingModel(model, recorder),
        capabilities=[*capabilities, RequestAttempts(recorder)],
    )
    return agent, recorder


def _read(recorder: RunRecorder) -> RunManifestRead:
    payload, _ = fit(as_payload(recorder))
    return RunManifestRead.model_validate(
        {**payload, "run_id": uuid4(), "recorded_at": datetime.now(UTC)}
    )


class TestTheRunManifest:
    async def test_a_rejected_response_is_recorded_as_replaced_by_the_next_attempt(self) -> None:
        def answer(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            return ModelResponse(parts=[TextPart("answer")])

        agent, recorder = _recorded(FunctionModel(answer), _RejectFirst())

        await agent.run("Question")

        requests = _read(recorder).requests
        assert [(r.step, r.attempt, r.replaced) for r in requests] == [
            (1, 1, True),
            (1, 2, False),
        ]
        assert [r.state for r in requests] == ["complete", "complete"]

    async def test_a_stream_that_failed_to_open_is_a_failure_not_a_replacement(self) -> None:
        calls = 0

        async def stream(messages: list[ModelMessage], info: AgentInfo) -> AsyncIterator[str]:
            nonlocal calls
            calls += 1
            if calls == 1:
                raise ModelHTTPError(status_code=503, model_name="m", body="overloaded")
            yield "answer"

        agent, recorder = _recorded(FunctionModel(stream_function=stream), _RetryOnError())

        async with agent.run_stream("Question") as result:
            await result.get_output()

        requests = _read(recorder).requests
        assert [(r.attempt, r.replaced, r.failed) for r in requests] == [
            (1, False, "ModelHTTPError"),
            (2, False, None),
        ]

    async def test_a_fallback_is_attributed_without_the_errors_message(self) -> None:
        def broken(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            raise ModelHTTPError(
                status_code=500, model_name="primary", body="https://api.test/?key=sk-secret"
            )

        def working(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            return ModelResponse(parts=[TextPart("answer")])

        agent, recorder = _recorded(FallbackModel(FunctionModel(broken), FunctionModel(working)))

        await agent.run("Question")

        manifest = _read(recorder)
        [attempt] = manifest.requests[0].failed_attempts
        assert attempt.outcome == "error"
        assert attempt.error == "ModelHTTPError"
        assert attempt.model == "function:broken:"
        assert "sk-secret" not in manifest.model_dump_json()

    async def test_a_stream_cut_before_the_providers_final_event_is_incomplete(self) -> None:
        async def stream(messages: list[ModelMessage], info: AgentInfo) -> AsyncIterator[str]:
            yield "Half an ans"

        agent, recorder = _recorded(_CutShort(FunctionModel(stream_function=stream)))
        sent: list[tuple[str, dict[str, Any]]] = []

        async def emit(kind: str, payload: dict[str, Any]) -> None:
            sent.append((kind, payload))

        frames = RunFrames(emit=emit)
        async with agent.iter("Question") as run:
            await frames.drive(run)

        assert run.result is not None
        assert [r.state for r in _read(recorder).requests] == ["incomplete"]
        assert frames.timeline.text == "Half an ans"

    def test_the_failed_attempts_one_request_keeps_are_bounded(self) -> None:
        recorder = RunRecorder()
        attempt = ModelRequestAttempt(
            model_name="m",
            outcome="rejected",
            timestamp=datetime.now(UTC),
            duration=timedelta(milliseconds=1500),
        )
        recorder.observe_response(
            ModelResponse(parts=[TextPart("x")], failed_attempts=[attempt] * 12),
            started=datetime.now(UTC),
            elapsed_ms=1,
            messages=1,
        )

        [request] = _read(recorder).requests
        assert len(request.failed_attempts) == MAX_RECORDED_ATTEMPTS
        assert request.failed_attempts[0].duration_ms == 1500
        assert request.failed_attempts[0].error is None
        assert request.step is None

    def test_a_manifest_recorded_before_attempts_were_still_reads(self) -> None:
        stored = {
            "run_id": str(uuid4()),
            "recorded_at": datetime.now(UTC).isoformat(),
            "requests": [{"index": 0, "duration_ms": 12, "finish_reason": "stop"}],
        }

        [request] = RunManifestRead.model_validate(stored).requests

        assert (request.step, request.attempt, request.replaced, request.state) == (
            None,
            1,
            False,
            None,
        )
        assert request.failed_attempts == []


class _CutShort(WrapperModel):
    """A provider whose stream ended before its terminal event, as Google reports one."""

    @asynccontextmanager
    async def request_stream(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
        run_context: RunContext[Any] | None = None,
    ) -> AsyncGenerator[StreamedResponse]:
        async with self.wrapped.request_stream(
            messages, model_settings, model_request_parameters, run_context
        ) as stream:
            stream.state = "incomplete"
            yield stream
