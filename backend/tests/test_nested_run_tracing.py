"""A delegate's spans name the conversation that started it, and nothing else moves."""

from collections.abc import Iterator
from typing import Any
from uuid import uuid4

import pytest
from logfire._internal.baggage import DirectBaggageAttributesSpanProcessor
from opentelemetry import baggage, context
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic_ai import Agent
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.models.instrumented import InstrumentationSettings

from app.agents.capabilities.budget import SpendLedger
from app.agents.capabilities.subagents import Delegation
from app.agents.deps import AgentDeps
from tests.test_subagents_capability import (
    Recorder,
    a_capability,
    a_delegate,
    a_runtime,
    answering,
)

pytestmark = pytest.mark.anyio

ROOT = "the-root-conversation"
ATTRIBUTE = "pydantic_ai.root_conversation_id"


@pytest.fixture
def spans() -> Iterator[InMemorySpanExporter]:
    """Instrumentation on for every agent, with Logfire's copying of baggage onto spans."""
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(DirectBaggageAttributesSpanProcessor())
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    before = Agent._instrument_default
    Agent.instrument_all(InstrumentationSettings(tracer_provider=provider))
    try:
        yield exporter
    finally:
        Agent.instrument_all(before)


def _delegating(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    if len(messages) == 1:
        return ModelResponse(
            parts=[
                ToolCallPart(
                    "task",
                    {"description": "find the price", "subagent_type": "researcher"},
                    tool_call_id="call-1",
                )
            ]
        )
    return ModelResponse(parts=[TextPart("The researcher found it.")])


async def _run(capability: Delegation) -> None:
    parent = Agent(FunctionModel(_delegating), deps_type=AgentDeps, capabilities=[capability])
    deps = AgentDeps(organization_id=uuid4(), run_id=uuid4())
    await parent.run("What does it cost?", deps=deps, conversation_id=ROOT)


def _delegation() -> tuple[Delegation, Recorder, SpendLedger]:
    ledger = SpendLedger()
    recorder = Recorder(run_id=uuid4())
    capability = a_capability(
        a_runtime(a_delegate(model=answering(ledger=ledger)), ledger=ledger, record=recorder)
    )
    return capability, recorder, ledger


def _agent_runs(spans: list[ReadableSpan]) -> list[dict[str, Any]]:
    return [
        dict(span.attributes or {})
        for span in spans
        if (span.attributes or {}).get("gen_ai.operation.name") == "invoke_agent"
    ]


async def test_the_delegates_spans_name_the_root_conversation(
    spans: InMemorySpanExporter,
) -> None:
    capability, _, _ = _delegation()

    await _run(capability)

    runs = _agent_runs(list(spans.get_finished_spans()))
    root = [run for run in runs if run.get("gen_ai.conversation.id") == ROOT]
    nested = [run for run in runs if run.get("gen_ai.conversation.id") != ROOT]
    assert len(root) == 1 and ATTRIBUTE not in root[0]
    assert nested and all(run[ATTRIBUTE] == ROOT for run in nested)


async def test_the_delegates_model_and_tool_spans_carry_it_too(
    spans: InMemorySpanExporter,
) -> None:
    capability, _, _ = _delegation()

    await _run(capability)

    finished = list(spans.get_finished_spans())
    correlated = [span for span in finished if (span.attributes or {}).get(ATTRIBUTE) == ROOT]
    assert any(span.name.startswith("chat ") for span in correlated)
    assert all(
        ATTRIBUTE not in (span.attributes or {})
        for span in finished
        if (span.attributes or {}).get("gen_ai.conversation.id") == ROOT
    )


async def test_a_client_chosen_root_never_reaches_a_span(spans: InMemorySpanExporter) -> None:
    capability, _, _ = _delegation()
    sent = baggage.set_baggage("client.request", "copied-onto-spans")
    token = context.attach(baggage.set_baggage(ATTRIBUTE, "chosen-by-a-client", context=sent))
    try:
        await _run(capability)
    finally:
        context.detach(token)

    values = {
        str(value)
        for span in spans.get_finished_spans()
        for key, value in (span.attributes or {}).items()
        if key.endswith(ATTRIBUTE)
    }
    assert values == {ROOT}
    assert any(
        (span.attributes or {}).get("client.request") == "copied-onto-spans"
        for span in spans.get_finished_spans()
    )


async def test_tracing_changes_nothing_the_delegation_records_or_costs(
    spans: InMemorySpanExporter,
) -> None:
    traced, traced_record, traced_ledger = _delegation()
    await _run(traced)

    Agent.instrument_all(False)
    untraced, untraced_record, untraced_ledger = _delegation()
    await _run(untraced)

    def costed(recorder: Recorder) -> list[tuple[object, ...]]:
        return [
            (o.status, o.cost_usd, o.input_tokens, o.output_tokens, o.error)
            for o in recorder.outcomes
        ]

    assert costed(traced_record) == costed(untraced_record) != []
    assert (traced_ledger.total_usd, traced_ledger.input_tokens) == (
        untraced_ledger.total_usd,
        untraced_ledger.input_tokens,
    )
