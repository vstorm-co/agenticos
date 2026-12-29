"""Keeping a run's history inside the model's context window.

The strategies themselves come from `pydantic-ai-harness`; what this module adds
is the two things a platform has to add to them.

**A budget that can see the summary.** `SummarizingCompaction` writes its summary
through an `Agent` it constructs itself, so that request never passes
`BudgetGuard.wrap_model_request` - the guard is a capability on *our* agent, not
on the one the strategy builds. Core adds what the summary cost to the run's usage
as a response of its own, which no hook of the guard sees, so a run would
under-report its cost and no cap could stop a compaction loop.
:class:`MeteredCompaction` books it against the run's ledger, and
:meth:`NotifyingSummarizingCompaction.compact_history` re-checks the run's caps
before the summary and skips it at a ceiling, pins the summariser to a
content-free copy of the run's model so the summary honours `content="none"`, and
runs it under the run's own model settings.

**A trigger the platform owns.** The strategies decide how to compact and core
decides when to ask; :class:`CompactionTrigger` asks at the share of the window an
author configured, against the window resolved the way it always was here.

**One conversation history.** Completed turns checkpoint structured model messages
through `ConversationService.keep_summary`, including discovery and tool results.
The next run continues that same history, so summaries survive turn boundaries.
A separate storage ceiling bounds the checkpoint without charging a model call.

What *does* cross the boundary is what each replayed answer cost, and it is what
makes any of this fire. The estimator anchors on the most recent response carrying
provider usage - that request's `input_tokens` counted the instructions, every
tool schema and every prior message - and estimates only what came after. Replayed
as bare text there is nothing to anchor on and it counts characters instead: a real
agent here measured 9 tokens where the provider had charged for 3,859, so a
window the gauge showed at 77% sat beside a trigger that had noticed nothing.
"""

import logging
import math
from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from typing import Any, Literal, cast

from pydantic import BaseModel, Field, field_validator
from pydantic_ai.capabilities import (
    AbstractCapability,
    CompactionRequest,
    CompactionResult,
    WrapperCapability,
)
from pydantic_ai.messages import ModelMessage, ModelRequest, ModelResponse, ToolReturnPart
from pydantic_ai.models import (
    AbstractModel,
    Model,
    ModelRequestContext,
    ModelRequestParameters,
    StreamedResponse,
)
from pydantic_ai.models.wrapper import WrapperModel
from pydantic_ai.settings import ModelSettings
from pydantic_ai.tools import AgentDepsT, RunContext
from pydantic_ai_harness.compaction import (
    DEFAULT_CONTEXT_WINDOW,
    ClearToolResults,
    SlidingWindowCompaction,
    SummarizingCompaction,
    TieredCompaction,
    estimate_context_tokens,
    estimate_token_count,
    resolve_context_window,
)

from app.agents.capabilities._ambient import ambient_wait_seconds, run_model_settings
from app.agents.capabilities.budget import (
    ambient_call_admission,
    assert_ambient_budget,
    record_ambient_usage,
    usage_counts,
    usage_delta,
)
from app.agents.compaction_events import CompactionEvent
from app.agents.observability import auxiliary_model
from app.agents.stream_usage import final_stream_usage
from app.agents.tool_errors import controlled_tool_error

logger = logging.getLogger(__name__)

CONTEXT_GAUGE_RESOURCE = "context_gauge"
"""Where the factory puts the run's own gauge, for the strip and the guard to read.

A resource rather than a config field, for the reason the window is one: it is
not a decision an author makes. The gauge measures what every request actually
carried, which is what the chat reports - and what it carried *before a single
message*, which is what says whether a window has room for a summary at all; see
:func:`MeteredCompaction._has_no_room`.
"""

MODEL_CONTEXT_WINDOW_RESOURCE = "model_context_window"
"""Where the factory puts the window the run's model profile recorded.

A resource rather than a config field, because it is not a decision an author
makes - it is what the provider's own listing said when somebody added the
model. `CompactionConfig.context_window` still beats it, for the deployment that
knows better than both the provider and us.
"""

DEFAULT_SUMMARY_PROMPT: str = SummarizingCompaction().summary_prompt
"""The prompt the summary is written with, unless a binding replaces it.

Read off an instance rather than out of the dataclass's field metadata, which
answers `Any | _MISSING_TYPE` and would need a cast to become a string again.

Read off the library rather than copied, so the two cannot drift: a copy here
would go on being offered to authors long after the upstream one had changed, and
the difference between the prompt they edit and the prompt that runs is invisible.

It is a *default* rather than a stored value, so a spec that never touched it
keeps tracking the library and only an edit freezes anything.
"""

StrategyName = Literal["summarize", "tiered", "clear_tool_results", "sliding_window"]
"""Which strategy a binding picked.

Stored in published specs and exported into a client's git repository, so these
four strings are as permanent as the capability id. A strategy that stops making
sense is deprecated in the documentation; the value keeps resolving.
"""


class CompactionConfig(BaseModel):
    """How an agent should keep its history inside the window.

    Flat scalars and one enum, deliberately. The Builder generates this form from
    `config_json_schema` and renders string, number, boolean and enum fields - a
    nested list of tiers would arrive as a text box, so the tiers are chosen by
    `strategy` rather than composed by the author.

    There is no field naming a cheaper model to summarise with. The summary
    inherits the run's model because that is the one whose credential was
    resolved from the vault; a model named here as a string would be looked up
    against process environment variables, which on this platform is either
    nothing or somebody else's key. It inherits the run's model *settings* and its
    `content` mode too, and is skipped at a budget cap - see
    :meth:`NotifyingSummarizingCompaction.compact_history`.
    """

    strategy: StrategyName = Field(
        title="Strategy",
        default="summarize",
        description="Which strategy to apply when the history approaches the window",
        # What the Builder puts in the picker. The values are spec format and
        # cannot say what they do; `clear_tool_results` in a dropdown is a
        # choice somebody makes by guessing, and the guess that costs money is
        # the one that picks `summarize`. See `x-enum-labels` in `schema-form`.
        json_schema_extra={
            "x-enum-labels": {
                "summarize": "Summarise older messages, keeping what they said",
                "tiered": "Clear old tool results first, summarise only if that was not enough",
                "clear_tool_results": "Clear old tool results - no model call",
                "sliding_window": "Drop the oldest messages - no model call",
            }
        },
    )
    max_fraction: float = Field(
        title="Start at this share of the window",
        default=0.9,
        ge=0.05,
        le=0.95,
        description="Fraction of the model's context window at which compaction starts",
    )
    keep_messages: int = Field(
        title="Recent messages kept",
        default=20,
        ge=1,
        le=500,
        description="How many recent messages survive a summary or a sliding window",
    )
    keep_tool_pairs: int = Field(
        title="Recent tool results kept",
        default=3,
        ge=0,
        le=50,
        description="How many recent tool calls keep their results when results are cleared",
        json_schema_extra={"x-advanced": True},
    )
    summary_prompt: str = Field(
        title="Summary prompt",
        default=DEFAULT_SUMMARY_PROMPT,
        min_length=1,
        max_length=8_000,
        description=(
            "What the summarising model is told. `{messages}` is where the conversation "
            "being replaced is inserted, and it is required - a prompt without it "
            "summarises nothing. Edit it to keep what your agent's work depends on: the "
            "default keeps intent, decisions and open threads, which is not the same as "
            "what a support transcript or a code review needs"
        ),
        # Rendered as the Markdown editor the agent's own instructions get, not
        # as a one-line box: this is paragraphs, and it is read as much as it is
        # written.
        json_schema_extra={"x-advanced": True, "x-multiline": True},
    )
    trigger_tokens: int | None = Field(
        title="Compact past this many tokens",
        default=None,
        ge=1_000,
        description=(
            "A fixed token count past which the history is compacted, whatever the "
            "model's window. The lower of this and the share of the window applies, so "
            "a model with a smaller window still compacts before it is full. Also what "
            "the chat's context gauge divides by. Leave empty to compact at the share "
            "of the window alone"
        ),
    )
    context_window: int | None = Field(
        title="Context window override",
        default=None,
        ge=1_000,
        description=(
            "Override the window this triggers against. Also what the chat's context "
            "gauge divides by, so the two describe one ceiling. Set it when the "
            "resolved number is wrong for your deployment - a beta or a tier can be "
            "given less than the provider publishes - or to make an agent compact "
            "earlier than its model would require"
        ),
        json_schema_extra={"x-advanced": True},
    )
    fallback_context_window: int = Field(
        title="Fallback context window",
        default=DEFAULT_CONTEXT_WINDOW,
        ge=1_000,
        description="Window to assume when the model's own cannot be resolved",
        json_schema_extra={"x-advanced": True},
    )

    @field_validator("summary_prompt")
    @classmethod
    def _must_place_the_conversation(cls, prompt: str) -> str:
        """A prompt with no `{messages}` summarises nothing.

        Refused here rather than at run time, which is where it would otherwise
        surface: the strategy formats this string mid-turn, so the mistake would
        be a turn that quietly summarised an empty conversation and threw the real
        one away - and it would be the *long* turns, on the agents that compact.
        """
        if "{messages}" not in prompt:
            raise ValueError(
                "The summary prompt must contain {messages}, which is where the "
                "conversation being summarised is inserted"
            )
        return prompt


class _MeteredSummaryModel(WrapperModel):
    """The summary's model, booking every response the provider bills for it.

    The summary runs on its own `Agent`, which no `BudgetGuard` wraps, and what
    core hands back for it is a token count stripped of the provider's own bill.
    Booked here, at the model, because the summary agent's own hooks reject a
    response cut off at its token cap before any later hook sees it - billed all
    the same, and retried.
    """

    def _book(self, response: ModelResponse) -> None:
        for attempt in response.failed_attempts or ():
            if attempt.usage is not None:
                record_ambient_usage(attempt.model_name, attempt.usage, attempt.provider_name)
        name = response.model_name or self.model_name or "unknown"
        record_ambient_usage(name, response.usage, response.provider_name)

    async def request(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> ModelResponse:
        response = await self.wrapped.request(messages, model_settings, model_request_parameters)
        self._book(response)
        return response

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
            try:
                yield stream
            finally:
                final_stream_usage(stream)
                self._book(stream.get())


@dataclass
class NotifyingSummarizingCompaction(SummarizingCompaction[AgentDepsT]):
    """`SummarizingCompaction` that says it is working, because it takes a while.

    The one strategy worth narrating. The zero-LLM ones edit a list and return, so
    a frame for them would be a spinner that appears and vanishes within a frame;
    this makes a whole model request over a history that is by definition long,
    between two of the turn's own requests, where nothing else streams. The chat
    stopped dead for the length of it with nothing said.

    Core emits its own start and end events around every strategy, the zero-LLM
    ones included, so the surfaces listen for these frames instead. Hooked on
    `compact_history`, which core calls only once compaction was asked for, so a
    frame from here is never a false alarm on a request that compacted nothing. It
    also covers the summarising *tier* of `tiered`, because `TieredCompaction`
    drives its tiers through the same method.

    The finish frame is sent in a `finally`. A summary that raised would otherwise
    leave a surface spinning for ever, and the run carries on either way.
    """

    gauge: ContextGauge | None = None
    """The run's reading, so a summary that ran can be *kept*.

    A dataclass field rather than an argument to `compact_history`, because the
    surface needs the answer after the run has finished and nothing else carries
    it that far. `None` in a test that builds a strategy on its own."""

    async def compact_history(
        self, ctx: RunContext[AgentDepsT], request: CompactionRequest
    ) -> CompactionResult | None:
        if isinstance(ctx.model, Model):
            # A content-free copy of the run's model, on the run's settings. A realtime
            # run is left alone, and the harness raises its own error.
            if self.model is None:
                self.model = cast(Model, auxiliary_model(ctx, beneath=_MeteredSummaryModel))
            self.model_settings = run_model_settings(ctx)
        wait_seconds = ambient_wait_seconds(run_model_settings(ctx))
        async with ambient_call_admission(wait_seconds=wait_seconds) as admitted:
            if not admitted:
                # The summary would spend past the cap. A zero-LLM tier of `tiered` is a
                # different object that never reaches here, so it still runs.
                return None
            return await self._compact_announced(ctx, request)

    async def _compact_announced(
        self, ctx: RunContext[AgentDepsT], request: CompactionRequest
    ) -> CompactionResult | None:
        before = len(request.messages)
        sink = getattr(ctx.deps, "on_compaction", None)
        compacted: CompactionResult | None = None
        if sink is not None:
            await sink(
                CompactionEvent(
                    kind="compaction_started", messages_before=before, reason=request.reason
                )
            )
        try:
            compacted = await super().compact_history(ctx, request)
            return compacted
        finally:
            if compacted is not None and self.gauge is not None:
                self.gauge.summarized = True
            if sink is not None:
                await sink(
                    CompactionEvent(
                        kind="compaction_finished",
                        messages_before=before,
                        reason=request.reason,
                        # A summary that raised or was declined compacted nothing.
                        messages_after=None if compacted is None else len(compacted.messages),
                    )
                )


@dataclass
class _ErrorPreservingClearToolResults(ClearToolResults[AgentDepsT]):
    """Keep actionable failures when ordinary tool output is cleared.

    A failed return does not spend the framework's retry budget, but unlike a
    retried return the harness considers it clearable before the model has read
    it. Preserve the small controlled envelope so its first correction and the
    transcript cannot disappear at a zero-pair setting or in a batch of failures.
    """

    async def compact_history(
        self, ctx: RunContext[AgentDepsT], request: CompactionRequest
    ) -> CompactionResult | None:
        protected = {
            part.tool_call_id: part
            for message in request.messages
            for part in message.parts
            if isinstance(part, ToolReturnPart) and controlled_tool_error(part) is not None
        }
        compacted = await super().compact_history(ctx, request)
        if compacted is None or not protected:
            return compacted
        # The harness clears by copying parts, leaving these originals intact.
        restored = [
            replace(
                message,
                parts=[
                    protected.get(part.tool_call_id, part)
                    if isinstance(part, ToolReturnPart)
                    else part
                    for part in message.parts
                ],
            )
            if isinstance(message, ModelRequest)
            else message
            for message in compacted.messages
        ]
        if not _clears_anything(request.messages, restored):
            # Every result it cleared was a protected failure: nothing is reclaimed,
            # and the note it adds would say otherwise.
            return None
        return replace(compacted, messages=restored)


def _clears_anything(before: Sequence[ModelMessage], after: Sequence[ModelMessage]) -> bool:
    """Whether a tool return in `before` reads differently in `after`."""
    returned = {
        part.tool_call_id: part.content
        for message in before
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, ToolReturnPart)
    }
    return any(
        returned.get(part.tool_call_id, part.content) != part.content
        for message in after
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, ToolReturnPart)
    )


def build_strategy(
    config: CompactionConfig,
    *,
    recorded_window: int | None = None,
    gauge: ContextGauge | None = None,
) -> AbstractCapability[Any]:
    """The harness strategy this configuration asks for: how to compact, not when.

    `summarize` is the default because it is the only one that keeps what the
    older turns *said*. The zero-LLM strategies are cheaper because they throw
    information away - a sliding window drops the oldest messages outright, and
    clearing a tool result blanks an answer the agent may still need - and an
    agent that silently forgets what it was told mid-run is a worse failure than
    a summary nobody asked for. `tiered` is the frugal choice, and one binding
    away.

    The strategies carry no trigger; :func:`build_trigger` asks for compaction.
    `tiered` is the exception that keeps a window, because it escalates through
    its tiers until the history is under `max_fraction` of it.
    """
    window = config.context_window or recorded_window
    if config.trigger_tokens is not None:
        # `tiered` aims under `max_fraction` of its window, so the window that puts
        # that aim at the fixed trigger - or the real one, where it is smaller.
        fixed = math.ceil(config.trigger_tokens / config.max_fraction)
        window = fixed if window is None else min(window, fixed)

    def clearing() -> ClearToolResults[Any]:
        return _ErrorPreservingClearToolResults(keep_pairs=config.keep_tool_pairs)

    def summarizing() -> NotifyingSummarizingCompaction[Any]:
        return NotifyingSummarizingCompaction(
            gauge=gauge,
            keep_messages=config.keep_messages,
            summary_prompt=config.summary_prompt,
        )

    if config.strategy == "clear_tool_results":
        return clearing()
    if config.strategy == "sliding_window":
        return SlidingWindowCompaction(keep_messages=config.keep_messages)
    if config.strategy == "summarize":
        return summarizing()
    return TieredCompaction(
        tiers=[clearing(), summarizing()],
        target_fraction=config.max_fraction,
        context_window=window,
        fallback_context_window=config.fallback_context_window,
    )


@dataclass
class CompactionTrigger(AbstractCapability[Any]):
    """Asks core to compact once a request would fill `fraction` of the window.

    At 0.9 of the window by default rather than lower: compaction is the point at
    which a run starts losing detail, so it is worth deferring until the window is
    nearly full.

    A fraction rather than an absolute token count, resolved per request against
    the model the request goes to: an absolute number is correct only for the
    model it was measured against, and the same agent here runs on whatever
    profile its spec points at - and a chat can switch model between turns.

    **The window.** `context_window` when one is known, which is the author's own
    override or else what the model profile recorded from its provider's listing.
    The profile beats resolving the window from the pricing snapshot, which is
    wrong for Sonnet-class Anthropic models and answers nothing at all for a
    profile with fallbacks; the author beats both, because the provider publishes
    the maximum a model *can* be made to accept and a beta- or tier-gated
    deployment gets less. Without either, the model's own window, then the
    pricing snapshot, then `fallback_context_window`. Core's `CompactionThreshold`
    stops compacting where no window resolves, which would silently switch
    compaction off for a local model; this compacts against the fallback instead.

    **What is measured is the provider's own number, where a history carries one.**
    The estimator anchors on the most recent response with usage on it - that
    request's `input_tokens` counted the instructions, every tool schema and every
    prior message - and estimates only what came after. What makes that true here
    is `app.services.agent.build_message_history` replaying each answer with what
    it cost; replayed as bare text there is nothing to anchor on, and a real agent
    here measured 9 tokens where the provider had charged for 3,859.

    It measures the run's history rather than the request: what other capabilities
    add to one request only is not what a compaction can reclaim.
    """

    fraction: float
    context_window: int | None = None
    fallback_context_window: int = DEFAULT_CONTEXT_WINDOW
    limit_tokens: int | None = None
    """A fixed count past which to compact, whatever the window. The lower of this
    and `fraction` of the window applies: a fixed number alone would let a model
    with a smaller window fill it and be refused by its provider first."""

    def window(self, model: AbstractModel) -> int:
        """The window `fraction` is of, for a request to `model`."""
        if self.context_window is not None:
            return self.context_window
        resolved = resolve_context_window(model)
        return resolved if resolved is not None else self.fallback_context_window

    def limit(self, model: AbstractModel) -> int:
        """The token count past which a request to `model` is compacted."""
        by_window = max(1, int(self.window(model) * self.fraction))
        return by_window if self.limit_tokens is None else min(self.limit_tokens, by_window)

    async def prepare_model_request(
        self, ctx: RunContext[Any], request_context: ModelRequestContext
    ) -> ModelRequestContext:
        size = estimate_context_tokens(
            ctx.messages, model_request_parameters=request_context.model_request_parameters
        )
        if size > self.limit(request_context.model):
            ctx.request_compaction(reason="threshold")
        return request_context


def build_trigger(
    config: CompactionConfig, *, recorded_window: int | None = None
) -> CompactionTrigger:
    """When the configured strategy is asked to compact."""
    return CompactionTrigger(
        fraction=config.max_fraction,
        context_window=config.context_window or recorded_window,
        fallback_context_window=config.fallback_context_window,
        limit_tokens=config.trigger_tokens,
    )


@dataclass
class ContextGauge:
    """How many tokens the last request of a run actually carried.

    **Measured, not estimated.** The obvious way to answer this is to count the
    message parts about to be sent, and the harness ships a capability that does
    - but a character heuristic cannot see the tool definitions, and those are
    billed on every request. On an agent with knowledge, a sandbox and delegation
    that is thousands of tokens of schema: a real conversation here measured
    1,688 by the estimate against 5,007 the provider charged for, on every turn.
    Three times short is not a rounding error at 90% of a window.

    So the number comes off the response. `RequestUsage.input_tokens` is exactly
    what the request occupied - instructions, tool schemas, every prior message,
    cached or not - as the provider counted it, and it costs nothing to read.

    The newest reading wins, which for a run is the last request it made: a tool
    loop grows the context with every step, so the last one is the peak and the
    one worth reporting. A `None` means the run reached no model at all.
    """

    latest: int | None = None

    summarized: bool = False
    """Whether a summary replaced part of this run's history.

    Read after the run, by the surface that persists the conversation: a summary
    is a model request paid for over a history that is by definition long, and
    rebuilding the thread from the transcript next turn throws it away and buys
    it again on a history one turn longer. Two consecutive turns of a real
    conversation here each bought one (#49).

    Only a *summary* sets it. Dropping the oldest messages and clearing tool
    results cost nothing to redo, and persisting them would make a loss permanent
    that is currently reconsidered against the window on every turn.
    """

    overhead: int | None = None
    """What every request carries before a single message: instructions and tool
    schemas.

    The difference between what the provider charged for a request and what the
    character heuristic counts in the same messages - a real agent here: 3,865
    against 60. It is fixed for the run, it is billed every time, and no strategy
    can compact it away, which is what makes it the one number that says whether a
    window has room for a summary at all.

    `None` until a response has been seen, because it cannot be measured before
    one."""


@dataclass
class ReportContextSize(AbstractCapability[AgentDepsT]):
    """Fills a :class:`ContextGauge` from what each response says it was sent.

    Attached to every agent, not only to one that compacts: the warning matters
    most to the agent that will *not*, because that is the one that reaches the
    ceiling and is refused by the provider mid-answer.

    It only observes. Nothing here edits history, and a response with no usage on
    it - a provider that reported none - leaves the previous reading standing
    rather than blanking it.
    """

    gauge: ContextGauge

    async def after_model_request(
        self,
        ctx: RunContext[AgentDepsT],
        *,
        request_context: ModelRequestContext,
        response: ModelResponse,
    ) -> ModelResponse:
        if response.usage.input_tokens:
            self.gauge.latest = response.usage.input_tokens
            # And what of it was there before any message: the same request, as
            # the compaction estimator counts it, subtracted from what the
            # provider charged. Instructions and tool schemas, which no strategy
            # can compact and which the trigger must therefore allow for.
            self.gauge.overhead = max(
                0, response.usage.input_tokens - estimate_token_count(request_context.messages)
            )
        return response


def build_gauge(gauge: ContextGauge) -> ReportContextSize[Any]:
    """The capability that fills `gauge`, for the factory to attach."""
    return ReportContextSize(gauge=gauge)


@dataclass
class MeteredCompaction(WrapperCapability[AgentDepsT]):
    """The configured strategy, asked to compact by its trigger, and held to the budget.

    Wrapped around every strategy, including the two that provably never call a
    model, so the activity log and the budget see every compaction the same way.

    **What is billed, and where.** The summary is booked by its own model, response
    by response, with the provider's own bill on it - see `_MeteredSummaryModel`.
    Core also adds the summary's cost to the run's usage, as a response of its own
    that `BudgetGuard.wrap_model_request` never sees, so nothing here books it a
    second time.

    **What stops it.** :meth:`NotifyingSummarizingCompaction.compact_history` is
    admitted by :func:`~app.agents.capabilities.budget.ambient_call_admission`
    before the summary and skips it at a cap; delegates compacting at once hold
    their estimated cost like any other ambient call. A summary that was paid for is followed by a
    second check here: core compacts inside `wrap_model_request`, so `BudgetGuard`
    asked before the summary was bought, and the request it was bought for would
    otherwise go out past a cap the summary crossed. Whether anything was paid for
    is read off `ctx.usage`, where the harness counts every summary request,
    whether its answer was used or not.
    """

    trigger: CompactionTrigger | None = None
    """What asks for compaction. `None` in a test that drives `compact_history`
    directly; core then still compacts a request the provider rejects as too long."""

    gauge: ContextGauge | None = None
    """The run's reading, for the trigger correction below. `None` in a test that
    only cares about the metering, and the correction is then not applied."""

    _said_it_cannot: bool = False
    """Whether this run has already reported that its window has no room.

    A configuration, not an event: repeating it on every request of a hundred-step
    loop would bury the turn's own steps under the same sentence."""

    async def prepare_model_request(
        self,
        ctx: RunContext[AgentDepsT],
        request_context: ModelRequestContext,
    ) -> ModelRequestContext:
        if self.trigger is not None and not await self._has_no_room(ctx):
            request_context = await self.trigger.prepare_model_request(ctx, request_context)
        return await super().prepare_model_request(ctx, request_context)

    async def compact_history(
        self, ctx: RunContext[AgentDepsT], request: CompactionRequest
    ) -> CompactionResult | None:
        from app.services.rag.activity import single_call

        model = request.conversation_request.model
        before = usage_counts(ctx.usage)
        async with single_call(
            "context_summary",
            # At least one implementation answers `''`, which reads as a missing field.
            model.model_name or "unknown",
            model.system or "unknown",
            {"messages_before": len(request.messages)},
        ) as exchange:
            try:
                compacted = await self.wrapped.compact_history(ctx, request)
            finally:
                paid = usage_delta(before, ctx.usage) is not None
            if compacted is not None:
                exchange.response = {"messages_after": len(compacted.messages)}
        if paid:
            await assert_ambient_budget()
        return compacted

    async def _has_no_room(self, ctx: RunContext[AgentDepsT]) -> bool:
        """Whether this window is too small for a summary to ever get under it.

        The overhead - instructions and tool schemas - is billed on every request
        and is not in the history, so no strategy can compact it away. Once it is
        past the trigger on its own, every request is over the line, every request
        buys a summary, and not one of them can bring the next below it. That is an
        unbounded paid loop, so compaction is not asked for.

        **Only where a summary is bought.** Dropping messages and clearing tool
        results call no model, so running them on a window they can never get under
        costs nothing and still keeps the request smaller than not running them -
        skipping those would trade a warning for an unbounded history.

        Said once per run, on the channel the summary already narrates itself on,
        because it describes a configuration rather than an event - and because
        silence here is indistinguishable from a setting that works, which is what
        it looked like for two rounds of testing.

        A request the provider rejects as too long is still compacted: core retries
        it once, which is bounded.
        """
        if not isinstance(self.wrapped, SummarizingCompaction | TieredCompaction):
            return False
        overhead = None if self.gauge is None else self.gauge.overhead
        if self.trigger is None or not overhead:
            return False
        window = self.trigger.context_window
        limits = [] if not window else [int(window * self.trigger.fraction)]
        if self.trigger.limit_tokens is not None:
            limits.append(self.trigger.limit_tokens)
        if not limits:
            return False
        trigger = min(limits)
        window = window or trigger
        if overhead < trigger:
            return False
        if self._said_it_cannot:
            return True
        self._said_it_cannot = True
        logger.warning(
            "Compaction cannot help: %s tokens of instructions and tool schemas "
            "against a %s-token trigger in a %s-token window",
            overhead,
            trigger,
            window,
        )
        sink = getattr(ctx.deps, "on_compaction", None)
        if sink is not None:
            await sink(
                CompactionEvent(
                    kind="compaction_impossible",
                    overhead_tokens=overhead,
                    window_tokens=window,
                )
            )
        return True
