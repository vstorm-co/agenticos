"""Auxiliary model calls are traced the way their host run is, with global instrumentation on.

The deployment turns Pydantic AI instrumentation on globally at startup, content
included. An `Agent` built for an auxiliary call - a compaction summary, a system
reminder - honours its host's policy only when that policy arrives as the
outermost `InstrumentedModel`; anything wrapped around it sends the call to the
global default instead. These run the real auxiliary agents with a global
exporter beside the host's own.
"""

import json
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic_ai import Agent
from pydantic_ai._compaction_requests import CompactionRequests
from pydantic_ai.capabilities import CompactionModelRequest, CompactionRequest
from pydantic_ai.messages import ModelMessage, ModelRequest, ModelResponse, TextPart, UserPromptPart
from pydantic_ai.models import ModelRequestParameters
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.models.instrumented import InstrumentationSettings
from pydantic_ai.models.test import TestModel
from pydantic_ai.tools import RunContext
from pydantic_ai.usage import RequestUsage, RunUsage

from app.agents.capabilities._ambient import run_ambient_agent
from app.agents.capabilities.budget import SpendLedger, metered_by
from app.agents.capabilities.compaction import CompactionConfig, MeteredCompaction, build_strategy

pytestmark = pytest.mark.anyio

_PRIVATE = "the salary review for Dana"
_ANSWER = "WRITTEN-BY-THE-AUXILIARY-MODEL"


def _exporter() -> tuple[InMemorySpanExporter, TracerProvider]:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    return exporter, provider


def _recorded(exporter: InMemorySpanExporter) -> str:
    return json.dumps(
        [dict(span.attributes or {}) for span in exporter.get_finished_spans()], default=str
    )


@dataclass
class _Tracing:
    global_spans: InMemorySpanExporter
    host_spans: InMemorySpanExporter
    host_provider: TracerProvider


@pytest.fixture
def tracing() -> Iterator[_Tracing]:
    """Global instrumentation on, content included, as `app/main.py` sets it."""
    global_spans, global_provider = _exporter()
    host_spans, host_provider = _exporter()
    before = Agent._instrument_default
    Agent.instrument_all(InstrumentationSettings(tracer_provider=global_provider))
    try:
        yield _Tracing(global_spans, host_spans, host_provider)
    finally:
        Agent.instrument_all(before)


def _host(tracing: _Tracing, *, include_content: bool) -> Agent[None, str]:
    """A run whose traces go to a project of its own, with or without content."""
    host = Agent(TestModel())
    host.instrument = InstrumentationSettings(
        tracer_provider=tracing.host_provider, include_content=include_content
    )
    return host


def _answering(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
    return ModelResponse(
        parts=[TextPart(_ANSWER)],
        usage=RequestUsage(input_tokens=100, output_tokens=7),
        model_name="gpt-4o",
    )


def _history() -> list[ModelMessage]:
    return [
        message
        for index in range(10)
        for message in (
            ModelRequest(parts=[UserPromptPart(f"turn {index}: {_PRIVATE}")]),
            ModelResponse(parts=[TextPart("ok")]),
        )
    ]


async def _summarise(host: Agent[None, str]) -> None:
    model = FunctionModel(_answering, model_name="gpt-4o")
    history = _history()
    ctx: RunContext[Any] = RunContext(
        deps=None,
        model=model,
        usage=RunUsage(),
        messages=list(history),
        agent=host,
        _compaction_requests=CompactionRequests(),
    )
    request = CompactionRequest(
        reason="threshold",
        messages=history,
        conversation_request=CompactionModelRequest(
            model=model, settings=None, parameters=ModelRequestParameters()
        ),
    )
    capability = MeteredCompaction(wrapped=build_strategy(CompactionConfig(keep_messages=2)))
    assert await capability.compact_history(ctx, request) is not None


async def _remind(host: Agent[None, str]) -> None:
    ctx: RunContext[Any] = RunContext(
        deps=None,
        model=FunctionModel(_answering, model_name="gpt-4o"),
        usage=RunUsage(),
        agent=host,
    )
    assert await run_ambient_agent(ctx, output_type=str, user_prompt=_PRIVATE) == _ANSWER


@pytest.mark.parametrize("call", [_summarise, _remind], ids=["compaction-summary", "ambient-call"])
@pytest.mark.parametrize("include_content", [False, True], ids=["content-none", "content-on"])
async def test_an_auxiliary_call_is_traced_to_the_hosts_project_with_its_content_policy(
    tracing: _Tracing, call: Any, include_content: bool
) -> None:
    ledger = SpendLedger()
    with metered_by(ledger):
        await call(_host(tracing, include_content=include_content))

    assert tracing.global_spans.get_finished_spans() == ()
    recorded = _recorded(tracing.host_spans)
    assert tracing.host_spans.get_finished_spans()
    assert (_PRIVATE in recorded) is include_content
    assert (_ANSWER in recorded) is include_content
    assert [(entry.input_tokens, entry.output_tokens) for entry in ledger.entries] == [(100, 7)]
