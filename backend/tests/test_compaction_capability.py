"""Tests for the compaction capability.

What is guarded: the configuration reaches the strategy it names and the trigger
that asks for it, compaction is asked for at the same point it always was, a
summary the strategy pays for is booked once against the run that paid for it,
and compaction never leaves a tool return without the call it answers - which is
what a resumed approval replays through.
"""

import asyncio
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from pydantic import ValidationError
from pydantic_ai import Agent
from pydantic_ai._compaction_requests import CompactionRequests
from pydantic_ai._run_context import RunContext
from pydantic_ai.capabilities import CompactionModelRequest, CompactionRequest, CompactionResult
from pydantic_ai.exceptions import ModelContextWindowExceededError
from pydantic_ai.messages import (
    CompactionPart,
    ModelMessage,
    ModelRequest,
    ModelRequestAttempt,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models import Model, ModelRequestContext, ModelRequestParameters
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.models.instrumented import InstrumentedModel
from pydantic_ai.models.test import TestModel
from pydantic_ai.profiles import ModelProfile
from pydantic_ai.usage import RequestUsage, RunUsage
from pydantic_ai_harness.compaction import (
    ClearToolResults,
    SlidingWindowCompaction,
    SummarizingCompaction,
    TieredCompaction,
    estimate_context_tokens,
)

from app.agents.capabilities import CapabilityBinding, build, get
from app.agents.capabilities.budget import (
    BudgetExceeded,
    BudgetGuard,
    BudgetScope,
    SpendLedger,
    SpendLimit,
    guarded_by,
    metered_by,
)
from app.agents.capabilities.compaction import (
    CONTEXT_GAUGE_RESOURCE,
    DEFAULT_SUMMARY_PROMPT,
    MODEL_CONTEXT_WINDOW_RESOURCE,
    CompactionConfig,
    ContextGauge,
    MeteredCompaction,
    NotifyingSummarizingCompaction,
    build_gauge,
    build_strategy,
    build_trigger,
)
from app.agents.capabilities.compaction._capability import _MeteredSummaryModel
from app.agents.compaction_events import CompactionEvent

pytestmark = pytest.mark.anyio


def _request_context(messages: list[ModelMessage], *, model: Any = None) -> ModelRequestContext:
    return ModelRequestContext(
        model=model if model is not None else TestModel(),
        messages=messages,
        model_settings=None,
        model_request_parameters=ModelRequestParameters(),
    )


def _response(*, input_tokens: int) -> ModelResponse:
    """A model response carrying what the provider said the request occupied."""
    return ModelResponse(
        parts=[TextPart(content="ok")], usage=RequestUsage(input_tokens=input_tokens)
    )


def _run_context(
    messages: list[ModelMessage] | None = None, *, deps: Any = None, model: Any = None
) -> RunContext[Any]:
    """A run a hook can ask to compact. `messages` is its history - what the
    trigger measures, rather than the request other capabilities may add to."""
    return RunContext(
        deps=deps,
        model=model if model is not None else TestModel(),
        usage=RunUsage(),
        messages=list(messages or []),
        _compaction_requests=CompactionRequests(),
    )


def _asked(ctx: RunContext[Any]) -> bool:
    """Whether a hook asked core to compact the next request."""
    requests = ctx._compaction_requests
    return requests is not None and requests.requested is not None


def _compaction(messages: list[ModelMessage], *, model: Model | None = None) -> CompactionRequest:
    """What core hands a strategy once something asked for compaction."""
    return CompactionRequest(
        reason="threshold",
        messages=list(messages),
        conversation_request=CompactionModelRequest(
            model=model if model is not None else TestModel(),
            settings=None,
            parameters=ModelRequestParameters(),
        ),
    )


def _summarised(messages: list[ModelMessage]) -> CompactionResult:
    """A result a summary could have produced, for a strategy whose model is stubbed."""
    part = CompactionPart(content="summary")
    return CompactionResult(
        messages=[ModelRequest(parts=[part]), *messages], part=part, handler="summarizing"
    )


def _summary_model(
    text: str = "SUMMARY", *, name: str = "gpt-4o", model: type[FunctionModel] = FunctionModel
) -> FunctionModel:
    """A model that writes the summary it is asked for, billed as a real one would be."""

    def answer(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        return ModelResponse(
            parts=[TextPart(text)],
            usage=RequestUsage(input_tokens=100, output_tokens=7),
            model_name=name,
        )

    return model(answer, model_name=name)


def _long_history(turns: int = 10) -> list[ModelMessage]:
    """`turns` exchanges. A run merges consecutive requests into one, so each is
    answered - otherwise a whole history is a single message nothing can shorten."""
    return [
        message
        for index in range(turns)
        for message in (
            _user(f"turn {index}: " + "words " * 30),
            ModelResponse(parts=[TextPart("ok")]),
        )
    ]


async def _compact(
    capability: MeteredCompaction[Any], history: list[ModelMessage], model: Model
) -> CompactionResult | None:
    """Compact `history` the way core does once the trigger asked."""
    return await capability.compact_history(
        _run_context(history, model=model), _compaction(history, model=model)
    )


class TestConfiguration:
    def test_the_default_strategy_keeps_what_the_old_turns_said(self):
        """The cheap strategies are cheap because they throw information away.

        A sliding window drops the oldest messages outright and clearing a tool
        result blanks an answer the agent may still need; an agent that silently
        forgets what it was told mid-run is a worse failure than a summary
        nobody asked for.
        """
        assert isinstance(build_strategy(CompactionConfig()), SummarizingCompaction)

    def test_compaction_is_deferred_until_the_window_is_nearly_full(self):
        """It is the point at which a run starts losing detail, so it waits."""
        assert CompactionConfig().max_fraction == 0.9
        assert build_trigger(CompactionConfig()).fraction == 0.9

    @pytest.mark.parametrize(
        ("strategy", "expected"),
        [
            ("clear_tool_results", ClearToolResults),
            ("sliding_window", SlidingWindowCompaction),
            ("summarize", SummarizingCompaction),
            ("tiered", TieredCompaction),
        ],
    )
    def test_each_strategy_name_reaches_the_strategy_it_names(self, strategy, expected):
        built = build_strategy(CompactionConfig(strategy=strategy))
        assert isinstance(built, expected)

    def test_the_tiered_strategy_clears_before_it_summarizes(self):
        """Order is the whole point of tiering: the cheap tier has to run first."""
        tiered = build_strategy(CompactionConfig(strategy="tiered"))
        assert isinstance(tiered, TieredCompaction)
        assert len(tiered.tiers) == 2
        assert isinstance(tiered.tiers[0], ClearToolResults)
        assert isinstance(tiered.tiers[1], NotifyingSummarizingCompaction)

    def test_the_window_override_reaches_the_trigger_and_the_tiered_target(self):
        """The trigger asks and `tiered` escalates until it is under its target, so
        a window left on the registry's number in either is a different line."""
        config = CompactionConfig(
            strategy="tiered", context_window=32_000, fallback_context_window=8_000
        )
        tiered = build_strategy(config)
        trigger = build_trigger(config)

        assert isinstance(tiered, TieredCompaction)
        assert (tiered.context_window, tiered.fallback_context_window) == (32_000, 8_000)
        assert (trigger.context_window, trigger.fallback_context_window) == (32_000, 8_000)

    def test_a_fixed_trigger_sets_the_tiered_target_under_it(self):
        """`tiered` aims under `max_fraction` of its window; with a fixed trigger
        that aim lands on the trigger, or under the real window where it is smaller."""
        fixed = build_strategy(CompactionConfig(strategy="tiered", trigger_tokens=200_000))
        smaller = build_strategy(
            CompactionConfig(strategy="tiered", trigger_tokens=200_000), recorded_window=128_000
        )

        assert isinstance(fixed, TieredCompaction)
        assert isinstance(smaller, TieredCompaction)
        assert fixed.context_window == 222_223
        assert smaller.context_window == 128_000

    def test_the_profiles_recorded_window_is_used_when_nobody_overrode_it(self):
        """The provider's own number beats resolving one from the pricing snapshot.

        The snapshot records 1,000,000 for `anthropic:claude-sonnet-4-5` against
        a real 200,000, and answers nothing for the composite id a spec with
        fallbacks builds.
        """
        config = CompactionConfig(strategy="tiered")
        tiered = build_strategy(config, recorded_window=128_000)

        assert isinstance(tiered, TieredCompaction)
        assert tiered.context_window == 128_000
        assert build_trigger(config, recorded_window=128_000).context_window == 128_000

    def test_an_author_who_names_a_window_beats_the_recorded_one(self):
        """A provider publishes the maximum a model *can* be made to accept, and a
        beta- or tier-gated deployment gets less."""
        trigger = build_trigger(
            CompactionConfig(strategy="summarize", context_window=32_000),
            recorded_window=1_000_000,
        )

        assert trigger.context_window == 32_000

    def test_a_profile_with_no_recorded_window_leaves_resolution_alone(self):
        """`None` has to reach the trigger as `None`, not as a number: that is
        what puts it back on resolving the window itself."""
        trigger = build_trigger(CompactionConfig(strategy="summarize"), recorded_window=None)

        assert trigger.context_window is None

    def test_the_knobs_reach_the_strategies_and_the_trigger(self):
        clearing = build_strategy(
            CompactionConfig(strategy="clear_tool_results", keep_tool_pairs=7, max_fraction=0.5)
        )
        assert isinstance(clearing, ClearToolResults)
        assert clearing.keep_pairs == 7
        assert build_trigger(CompactionConfig(max_fraction=0.5)).fraction == 0.5

        window = build_strategy(CompactionConfig(strategy="sliding_window", keep_messages=9))
        assert isinstance(window, SlidingWindowCompaction)
        assert window.keep_messages == 9

        config = CompactionConfig(
            strategy="summarize", keep_messages=4, fallback_context_window=64_000
        )
        summary = build_strategy(config)
        assert isinstance(summary, SummarizingCompaction)
        assert summary.keep_messages == 4
        assert build_trigger(config).fallback_context_window == 64_000

    @pytest.mark.parametrize(
        "blob",
        [
            {"strategy": "compact_everything"},
            {"max_fraction": 1.5},
            {"max_fraction": 0.0},
            {"keep_messages": 0},
            {"keep_tool_pairs": -1},
            {"context_window": 10},
            {"fallback_context_window": 10},
        ],
    )
    def test_a_configuration_that_cannot_work_is_refused_at_publish(self, blob):
        """Every one of these produces a strategy or a trigger that cannot work.

        Refused here rather than there: the schema is what the Builder renders a
        form from, so a bound that only exists inside the harness is a bound
        somebody meets mid-run instead of while looking at the field.
        """
        with pytest.raises(ValidationError):
            CompactionConfig.model_validate(blob)


class _CatalogModel(TestModel):
    """A model the pricing snapshot knows: 128,000 tokens for `openai:gpt-4o`."""

    @property
    def model_id(self) -> str:
        return "openai:gpt-4o"


class TestTheTriggerFiresWhereItAlwaysDid:
    """Every shape of stored configuration asks at the token count it did before.

    Harness 0.81 moved the trigger out of the strategies. These are the limits
    harness 0.80 computed for the same configurations - `int(window *
    max_fraction)`, the window being the author's, else the profile's recorded
    one, else the model's own or the pricing snapshot's, else the fallback - so an
    agent nobody touched compacts neither earlier nor later after the upgrade.
    """

    @pytest.mark.parametrize(
        ("config", "recorded", "model", "limit"),
        [
            pytest.param({"context_window": 32_000}, None, TestModel(), 28_800, id="author"),
            pytest.param(
                {"context_window": 32_000}, 1_000_000, TestModel(), 28_800, id="author-over-profile"
            ),
            pytest.param({"max_fraction": 0.5}, 128_000, TestModel(), 64_000, id="profile"),
            pytest.param(
                {},
                None,
                TestModel(profile=ModelProfile(context_window=100_000)),
                90_000,
                id="model-own-window",
            ),
            pytest.param({}, None, _CatalogModel(), 115_200, id="pricing-snapshot"),
            pytest.param({}, None, TestModel(), 180_000, id="default-fallback"),
            pytest.param(
                {"max_fraction": 0.75, "fallback_context_window": 64_000},
                None,
                TestModel(),
                48_000,
                id="configured-fallback",
            ),
            pytest.param(
                {"max_fraction": 0.05, "context_window": 1_000}, None, TestModel(), 50, id="small"
            ),
        ],
    )
    async def test_it_asks_past_the_same_count(self, config, recorded, model, limit):
        for strategy in ("summarize", "tiered", "clear_tool_results", "sliding_window"):
            trigger = build_trigger(
                CompactionConfig.model_validate({**config, "strategy": strategy}),
                recorded_window=recorded,
            )

            assert trigger.limit(model) == limit
            assert not await self._asks_at(trigger, model, limit)
            assert await self._asks_at(trigger, model, limit + 1)

    @pytest.mark.parametrize(
        ("config", "recorded", "limit"),
        [
            pytest.param({"trigger_tokens": 200_000}, 1_000_000, 200_000, id="fixed-under-window"),
            pytest.param({"trigger_tokens": 200_000}, 128_000, 115_200, id="window-under-fixed"),
            pytest.param({"trigger_tokens": 150_000}, None, 150_000, id="fixed-against-fallback"),
        ],
    )
    async def test_a_fixed_trigger_asks_at_the_lower_of_the_two(self, config, recorded, limit):
        """A fixed count bounds what a turn sends however large the window; the
        share of the window still applies where the window is the smaller."""
        trigger = build_trigger(CompactionConfig.model_validate(config), recorded_window=recorded)

        assert trigger.limit(TestModel()) == limit
        assert not await self._asks_at(trigger, TestModel(), limit)
        assert await self._asks_at(trigger, TestModel(), limit + 1)

    @staticmethod
    async def _asks_at(trigger: Any, model: Model, tokens: int) -> bool:
        """Whether a history the estimator measures at `tokens` is compacted.

        The history ends on a response carrying the provider's own count, which
        is what the estimator anchors on, so the size can be set to the token.
        """

        def history(anchor: int) -> list[ModelMessage]:
            return [
                _user("hello"),
                ModelResponse(parts=[TextPart("")], usage=RequestUsage(input_tokens=anchor)),
            ]

        def size(anchor: int) -> int:
            return estimate_context_tokens(
                history(anchor), model_request_parameters=ModelRequestParameters()
            )

        offset = size(10_000) - 10_000
        messages = history(tokens - offset)
        assert size(tokens - offset) == tokens
        ctx = _run_context(messages)
        await trigger.prepare_model_request(ctx, _request_context(list(messages), model=model))
        return _asked(ctx)

    async def test_a_request_the_provider_refuses_as_too_long_is_compacted_and_sent_again(self):
        """Core compacts and retries a request the provider rejected for its size,
        whatever the trigger said - so a window the profile overstated does not
        fail the turn."""
        sent: list[int] = []

        def answer(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
            sent.append(len(messages))
            if len(sent) == 1:
                raise ModelContextWindowExceededError("test", "too long")
            return ModelResponse(parts=[TextPart("ok")])

        [capability] = build(
            [
                CapabilityBinding(
                    capability_id="compaction",
                    config={"strategy": "sliding_window", "keep_messages": 2},
                )
            ]
        )
        result = await Agent(FunctionModel(answer), capabilities=[capability]).run(
            "go", message_history=_long_history()
        )

        assert result.output == "ok"
        assert sent[1] < sent[0]


class TestRegistration:
    def test_it_is_registered_without_tools(self):
        """Rewriting a history is not an action anybody approves, so it declares none."""
        definition = get("compaction")
        assert definition.tools == ()
        assert definition.side_effecting is False
        assert definition.config_schema is CompactionConfig

    def test_an_empty_config_blob_still_builds(self):
        """A capability that answers `None` drops out of the registry's drift check."""
        built = build([CapabilityBinding(capability_id="compaction")])
        assert isinstance(built[0], MeteredCompaction)
        assert built[0].id == "compaction"
        assert built[0].trigger is not None

    def test_an_agent_that_does_not_bind_it_gets_nothing(self):
        """Binding is the decision to compact; there is no other way to switch it on."""
        assert build([]) == []

    def test_the_run_hands_over_the_window_its_model_profile_recorded(self):
        """A capability must never reach for the model itself, which is what
        `resources` exists to prevent - so the factory puts the number there."""
        built = build(
            [CapabilityBinding(capability_id="compaction", config={"strategy": "summarize"})],
            resources={MODEL_CONTEXT_WINDOW_RESOURCE: 128_000},
        )

        assert built[0].trigger.context_window == 128_000

    def test_a_resource_that_is_not_a_number_is_ignored_rather_than_passed_on(self):
        """`resources` is an untyped bag several subsystems write into, and a
        trigger handed a string for a token count fails inside a run."""
        built = build(
            [CapabilityBinding(capability_id="compaction")],
            resources={MODEL_CONTEXT_WINDOW_RESOURCE: "128k"},
        )

        assert built[0].trigger.context_window is None


class TestMetering:
    """The summary runs on an `Agent` the harness builds, which no `BudgetGuard`
    wraps, and core adds its cost to the run as a response no hook sees."""

    async def test_a_summary_is_booked_once_against_the_run_that_paid_for_it(self):
        """Once, not zero times and not twice: the turn's own request is booked by
        the guard and the summary by the summariser, and core's record of the
        summary is not booked a second time."""
        ledger = SpendLedger()
        guard = BudgetGuard(ledger=ledger, limits=[])
        gauge = ContextGauge()
        [capability] = build(
            [CapabilityBinding(capability_id="compaction", config=_triggers_immediately())],
            resources={CONTEXT_GAUGE_RESOURCE: gauge},
        )
        summaries: list[str] = []

        def answer(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
            prompt = str(messages[-1].parts[-1].content)
            summary = prompt.startswith(DEFAULT_SUMMARY_PROMPT[:40])
            if summary:
                summaries.append(prompt)
            return ModelResponse(
                parts=[TextPart("SUMMARY" if summary else "ok")],
                usage=RequestUsage(input_tokens=100, output_tokens=7),
                model_name="gpt-4o",
            )

        agent = Agent(FunctionModel(answer, model_name="gpt-4o"), capabilities=[guard, capability])
        with metered_by(ledger):
            await agent.run("go", message_history=_long_history())

        assert len(summaries) == 1
        assert gauge.summarized is True
        assert len(ledger.entries) == 2
        assert (ledger.input_tokens, ledger.output_tokens) == (200, 14)

    async def test_a_failed_summary_is_still_booked_and_the_request_goes_out(self):
        """A summary the model answered with nothing is retried, then declined, and
        every response it was billed for is booked. The request is sent as it was:
        a failed summary costs the turn nothing but the summary."""
        ledger = SpendLedger()
        capability = MeteredCompaction(wrapped=build_strategy(CompactionConfig(keep_messages=2)))

        with metered_by(ledger):
            result = await _compact(capability, _long_history(), _summary_model(""))

        assert result is None
        assert len(ledger.entries) == 2
        assert ledger.output_tokens == 14

    @pytest.mark.security
    async def test_a_summary_that_reaches_a_cap_refuses_the_request_after_it(self):
        """Core compacts inside `BudgetGuard.wrap_model_request`, so the guard's
        check ran before the summary was bought. Without a second one, the request
        the summary was made for would go out past the cap and be billed."""
        ledger = SpendLedger()
        guard = BudgetGuard(
            ledger=ledger,
            limits=[SpendLimit(scope=BudgetScope.AGENT, limit_usd=Decimal("0.000001"))],
        )
        capability = MeteredCompaction(wrapped=build_strategy(CompactionConfig(keep_messages=2)))

        with metered_by(ledger), guarded_by(guard), pytest.raises(BudgetExceeded):
            await _compact(capability, _long_history(), _summary_model())

        assert ledger.output_tokens == 7

    @pytest.mark.security
    async def test_a_strategy_that_paid_nothing_does_not_ask_the_budget_again(self):
        """A cap is the next request's to refuse, through `BudgetGuard`: a strategy
        that spent nothing has changed nothing the guard already checked."""
        ledger = SpendLedger()
        exhausted = BudgetGuard(
            ledger=ledger, limits=[SpendLimit(scope=BudgetScope.AGENT, limit_usd=Decimal(0))]
        )
        capability = MeteredCompaction(
            wrapped=build_strategy(CompactionConfig(strategy="sliding_window", keep_messages=2))
        )

        with metered_by(ledger), guarded_by(exhausted):
            result = await _compact(capability, _long_history(), TestModel())

        assert result is not None
        assert ledger.entries == []

    async def test_the_wrapped_strategy_still_compacts(self):
        """Metering is a wrapper, not a replacement - the compaction has to happen."""
        capability = MeteredCompaction(
            wrapped=build_strategy(CompactionConfig(strategy="sliding_window", keep_messages=2))
        )
        history = _long_history(20)

        result = await _compact(capability, history, TestModel())

        assert result is not None
        assert len(result.messages) < len(history)

    async def test_a_providers_own_bill_is_what_is_booked(self):
        """A model outside the catalog bills through its provider, and that bill is
        stamped on the response's usage. What core hands back for a summary is a
        bare token count, so it is booked from the summary's own responses."""
        ledger = SpendLedger()
        model = _summary_model(name="stav/unlisted-model")
        capability = MeteredCompaction(wrapped=build_strategy(CompactionConfig(keep_messages=2)))

        with (
            metered_by(ledger),
            patch.object(type(model), "request", _billed_by_the_provider(model.request)),
        ):
            await _compact(capability, _long_history(), model)

        assert ledger.total_usd == Decimal("0.5")
        assert ledger.entries[0].provider_reported
        assert not ledger.has_unpriced_models

    async def test_a_model_the_registry_cannot_price_is_booked_as_partial(self):
        """Not dropped, and not attributed to a guess.

        A spec with fallbacks builds a `FallbackModel` whose composite id prices
        against nothing. The entry still exists, so the run reports its tokens and
        marks its cost partial rather than reporting a total that is quietly short.
        """
        ledger = SpendLedger()
        capability = MeteredCompaction(wrapped=build_strategy(CompactionConfig(keep_messages=2)))

        with metered_by(ledger):
            await _compact(
                capability, _long_history(), _summary_model(name="fallback:test:one,test:two")
            )

        assert ledger.has_unpriced_models
        assert ledger.input_tokens == 100

    async def test_a_fallback_attempt_the_summary_moved_past_is_booked_too(self):
        """A fallback model that failed after the provider billed it rides on the
        response that finally answered."""
        ledger = SpendLedger()
        failed = ModelRequestAttempt(
            model_name="gpt-4o",
            outcome="error",
            timestamp=datetime.now(UTC),
            duration=timedelta(seconds=1),
            usage=RequestUsage(input_tokens=30),
        )
        unbilled = replace(failed, usage=None)

        def answer(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
            return ModelResponse(
                parts=[TextPart("SUMMARY")],
                usage=RequestUsage(input_tokens=100, output_tokens=7),
                model_name="gpt-4o",
                failed_attempts=[failed, unbilled],
            )

        with metered_by(ledger):
            await _MeteredSummaryModel(FunctionModel(answer)).request(
                [_user("x")], None, ModelRequestParameters()
            )

        assert [entry.input_tokens for entry in ledger.entries] == [30, 100]

    @pytest.mark.parametrize(
        ("cut_off", "booked"),
        [
            pytest.param(1, [(100, 50), (120, 10)], id="cut-off-then-complete"),
            pytest.param(None, [(100, 50), (100, 50)], id="always-cut-off"),
        ],
    )
    async def test_a_summary_cut_off_at_its_token_cap_is_booked(self, cut_off, booked):
        """The summary agent rejects a summary that hit its token cap and asks again.

        The provider billed the rejected one, and the summary agent's own hooks
        drop it before any later hook sees it - so it is booked at the model. A
        summary cut off every time is declined after its retries, and every
        attempt is still booked, once.
        """
        ledger = SpendLedger()
        answered: list[int] = []

        def answer(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
            answered.append(1)
            cut = cut_off is None or len(answered) <= cut_off
            return ModelResponse(
                parts=[TextPart("SUMMARY")],
                usage=RequestUsage(
                    input_tokens=100 if cut else 120, output_tokens=50 if cut else 10
                ),
                model_name="gpt-4o",
                finish_reason="length" if cut else "stop",
            )

        capability = MeteredCompaction(wrapped=build_strategy(CompactionConfig(keep_messages=2)))
        with metered_by(ledger):
            result = await _compact(
                capability, _long_history(), FunctionModel(answer, model_name="gpt-4o")
            )

        assert (result is None) is (cut_off is None)
        assert [(entry.input_tokens, entry.output_tokens) for entry in ledger.entries] == booked

    async def test_a_streamed_summary_is_booked_when_its_stream_closes(self):
        ledger = SpendLedger()

        async def stream(_messages: list[ModelMessage], _info: AgentInfo) -> AsyncIterator[str]:
            yield "SUMMARY"

        model = _MeteredSummaryModel(FunctionModel(stream_function=stream, model_name="gpt-4o"))
        with metered_by(ledger):
            async with model.request_stream(
                [_user("x")], None, ModelRequestParameters()
            ) as response:
                async for _event in response:
                    pass

        assert len(ledger.entries) == 1
        assert ledger.entries[0].model_name == "gpt-4o"

    async def test_a_model_that_names_itself_with_nothing_is_booked_as_unknown(self):
        """A blank name prices against nothing and reads in a log as an absent field.

        `model_name` is abstract, so it is always there - but at least one core
        implementation answers `''` for a response that carried none.
        """
        ledger = SpendLedger()
        capability = MeteredCompaction(wrapped=build_strategy(CompactionConfig(keep_messages=2)))

        with metered_by(ledger):
            await _compact(
                capability, _long_history(), _summary_model(name="", model=_NamelessModel)
            )

        assert [entry.model_name for entry in ledger.entries] == ["unknown"]


def _billed_by_the_provider(request: Any) -> Any:
    """A model's `request`, with the provider's own USD bill stamped on its usage."""

    async def stamped(self: Any, *args: Any, **kwargs: Any) -> ModelResponse:
        response = await request(*args, **kwargs)
        setattr(response.usage, "provider_reported_cost_usd", Decimal("0.5"))  # noqa: B010
        setattr(response.usage, "provider_reported_requests", 1)  # noqa: B010
        return response

    return stamped


class TestSwitchingToASmallerModel:
    async def test_the_same_history_is_compacted_on_the_smaller_window(self):
        """The reason the trigger is a fraction resolved per request.

        The chat lets somebody switch model between turns, so a history that sat
        comfortably in a 1M-context window can be over the ceiling of a 128K one
        the moment they do - and the provider answers that by refusing the
        request, not by warning. Resolved per request, the very next turn
        compacts; fixed at build time, it would go on measuring against the model
        the agent was assembled with.
        """
        history = [_user("w " * 2_000) for _ in range(250)]

        async def asked_on(window: int) -> bool:
            capability = MeteredCompaction(
                trigger=build_trigger(CompactionConfig(), recorded_window=window),
                wrapped=build_strategy(CompactionConfig(strategy="sliding_window")),
            )
            ctx = _run_context(history)
            await capability.prepare_model_request(ctx, _request_context(list(history)))
            return _asked(ctx)

        assert not await asked_on(1_000_000)
        assert await asked_on(128_000)

    async def test_an_agent_that_binds_nothing_is_only_told_how_bad_it_is(self):
        """The gauge reports; it never edits. An agent with no compaction bound
        reaches the ceiling and is refused, which is exactly why the reading is
        attached to every agent rather than only to the ones that compact."""
        gauge = ContextGauge()

        await build_gauge(gauge).after_model_request(
            _run_context(),
            request_context=_request_context([]),
            response=_response(input_tokens=250_000),
        )

        assert gauge.latest == 250_000


class TestAWindowWithNoRoomForASummary:
    """The overhead - instructions and every tool schema - is billed on every
    request and is not in the history, so no strategy can compact it away.

    Once it is past the trigger on its own, every request is over the line, every
    request buys a summary, and not one of them can bring the next below it. The
    platform does not ask for that loop, and says why: doing nothing silently is
    what a working setting also looks like.
    """

    @staticmethod
    def _wrapper(
        window: int | None, overhead: int | None, *, strategy: str = "summarize"
    ) -> tuple[MeteredCompaction[Any], list[ModelMessage]]:
        """A wrapped strategy, and a history well past any trigger here."""
        history: list[ModelMessage] = [_user("x" * 2_000) for _ in range(12)]
        config = CompactionConfig(
            strategy=strategy, max_fraction=0.5, keep_messages=2, context_window=window
        )
        capability = MeteredCompaction(
            trigger=build_trigger(config),
            wrapped=build_strategy(config),
            gauge=ContextGauge(overhead=overhead),
        )
        return capability, history

    @staticmethod
    async def _asks(
        capability: MeteredCompaction[Any], history: list[ModelMessage], sink: object = None
    ) -> bool:
        ctx = _run_context(history, deps=SimpleNamespace(on_compaction=sink))
        await capability.prepare_model_request(ctx, _request_context(list(history)))
        return _asked(ctx)

    async def test_an_overhead_under_the_trigger_compacts_as_configured(self):
        # 3,865 against a trigger of 5,000: there is room for a summary to land in.
        capability, history = self._wrapper(10_000, 3_865)

        assert await self._asks(capability, history)

    async def test_an_overhead_past_the_trigger_asks_for_nothing(self):
        # 3,865 against a trigger of 2,500: no summary can get under it, so buying
        # one on this request and on every request after it is pure spend.
        capability, history = self._wrapper(5_000, 3_865)

        assert not await self._asks(capability, history)

    async def test_a_reading_from_an_earlier_turn_is_enough_to_refuse(self):
        """The reading comes off a *response*, so a one-request turn - which is
        most chat turns - never measures one of its own before it has to decide.
        The conversation carries it, and `build_agent` seeds the gauge with it."""
        capability, history = self._wrapper(5_000, None)
        capability.gauge = ContextGauge(overhead=3_865)

        assert not await self._asks(capability, history)

    async def test_without_a_reading_nothing_is_skipped(self):
        """Nothing is measured until a response has been seen, and skipping on a
        guess is a run that never compacts for a reason nobody can see."""
        capability, history = self._wrapper(5_000, None)

        assert await self._asks(capability, history)

    async def test_it_says_so_rather_than_going_quiet(self):
        seen: list[CompactionEvent] = []

        async def sink(event: CompactionEvent) -> None:
            seen.append(event)

        capability, history = self._wrapper(5_000, 3_865)

        await self._asks(capability, history, sink)

        assert [event.kind for event in seen] == ["compaction_impossible"]
        # The window, not the trigger: it is what the author set and can raise.
        assert (seen[0].overhead_tokens, seen[0].window_tokens) == (3_865, 5_000)

    async def test_it_says_so_once_rather_than_on_every_request(self):
        """A configuration, not an event: repeated on a hundred-step loop it would
        bury the turn's own steps under the same sentence."""
        seen: list[CompactionEvent] = []

        async def sink(event: CompactionEvent) -> None:
            seen.append(event)

        capability, history = self._wrapper(5_000, 3_865)

        for _ in range(3):
            await self._asks(capability, history, sink)

        assert len(seen) == 1

    async def test_a_window_that_works_says_nothing(self):
        seen: list[CompactionEvent] = []

        async def sink(event: CompactionEvent) -> None:
            seen.append(event)

        capability, history = self._wrapper(10_000, 3_865)

        await self._asks(capability, history, sink)

        assert seen == []

    async def test_a_tiered_strategy_is_judged_on_the_same_line(self):
        """`tiered` buys a summary in its last tier, so the loop is the same one."""
        capability, history = self._wrapper(5_000, 3_865, strategy="tiered")

        assert not await self._asks(capability, history)

    async def test_a_strategy_that_buys_nothing_is_left_to_run(self):
        """Dropping messages calls no model, so there is no loop to prevent - and
        a smaller request is still better than an unbounded one, however far past
        the trigger the overhead is."""
        capability, history = self._wrapper(5_000, 3_865, strategy="sliding_window")

        assert await self._asks(capability, history)

    async def test_a_fixed_trigger_is_the_line_without_a_window(self):
        """No window is known, but a fixed trigger is a line all the same - and an
        overhead past it buys a summary on every request just as surely."""
        seen: list[CompactionEvent] = []

        async def sink(event: CompactionEvent) -> None:
            seen.append(event)

        history: list[ModelMessage] = [_user("x" * 2_000) for _ in range(12)]
        config = CompactionConfig(keep_messages=2, trigger_tokens=3_000)
        capability = MeteredCompaction(
            trigger=build_trigger(config),
            wrapped=build_strategy(config),
            gauge=ContextGauge(overhead=3_865),
        )

        assert not await self._asks(capability, history, sink)
        assert (seen[0].overhead_tokens, seen[0].window_tokens) == (3_865, 3_000)

    async def test_a_fixed_trigger_under_the_window_is_the_line(self):
        history: list[ModelMessage] = [_user("x" * 2_000) for _ in range(12)]
        config = CompactionConfig(keep_messages=2, context_window=100_000, trigger_tokens=3_000)
        capability = MeteredCompaction(
            trigger=build_trigger(config),
            wrapped=build_strategy(config),
            gauge=ContextGauge(overhead=3_865),
        )

        assert not await self._asks(capability, history)

    async def test_a_window_that_could_not_be_resolved_skips_nothing(self):
        """No window is no line to be past, and a run that silently stops
        compacting is the failure this whole area kept producing."""
        seen: list[CompactionEvent] = []

        async def sink(event: CompactionEvent) -> None:
            seen.append(event)

        capability, history = self._wrapper(None, 3_865)

        await self._asks(capability, history, sink)

        assert seen == []


class TestWhatEveryRequestCarries:
    async def test_the_overhead_is_what_the_provider_charged_less_what_was_counted(self):
        gauge = ContextGauge()

        await build_gauge(gauge).after_model_request(
            _run_context(),
            request_context=_request_context([_user("x" * 400)]),
            response=_response(input_tokens=4_000),
        )

        # ~100 estimated tokens of message against 4,000 charged.
        assert gauge.overhead is not None
        assert 3_800 < gauge.overhead < 4_000


class TestTheSummaryPrompt:
    """What the summarising model is told, and why a binding may replace it."""

    def test_the_default_is_the_librarys_own_rather_than_a_copy(self):
        """A copy would go on being offered to authors long after the upstream one
        changed, and the difference between the prompt they edit and the prompt
        that runs would be invisible."""
        assert CompactionConfig().summary_prompt == DEFAULT_SUMMARY_PROMPT
        assert SummarizingCompaction().summary_prompt == DEFAULT_SUMMARY_PROMPT

    def test_an_edited_prompt_reaches_the_strategy(self):
        built = build_strategy(CompactionConfig(summary_prompt="Keep the numbers: {messages}"))

        assert isinstance(built, SummarizingCompaction)
        assert built.summary_prompt == "Keep the numbers: {messages}"

    def test_a_prompt_that_places_no_conversation_is_refused_at_publish(self):
        """The strategy formats this mid-turn, so the mistake would otherwise be a
        turn that summarised an empty conversation and threw the real one away -
        on exactly the long turns that compact."""
        with pytest.raises(ValidationError):
            CompactionConfig(summary_prompt="Summarise everything above.")


class TestEachSummaryIsNarratedOnce:
    """Real runs: one start and one finish per compaction that calls a model, and
    none for the strategies that only edit the list. Core's own start event is
    sent for every compaction attempt, before a tier is chosen, so the frames are
    sent from the summary itself."""

    @staticmethod
    def _summary_model() -> FunctionModel:
        return FunctionModel(
            lambda _messages, _info: ModelResponse(parts=[TextPart("SUMMARY")]),
            model_name="summary",
        )

    async def _frames(
        self,
        config: CompactionConfig,
        history: list[ModelMessage],
        *,
        overflow: bool = False,
    ) -> tuple[list[CompactionEvent], int]:
        seen: list[CompactionEvent] = []

        async def sink(event: CompactionEvent) -> None:
            seen.append(event)

        strategy = build_strategy(config)
        for summariser in (strategy, *getattr(strategy, "tiers", ())):
            if isinstance(summariser, NotifyingSummarizingCompaction):
                summariser.model = self._summary_model()
        sent: list[int] = []

        def answer(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
            sent.append(len(messages))
            if overflow and len(sent) == 1:
                raise ModelContextWindowExceededError("test", "too long")
            return ModelResponse(parts=[TextPart("ok")])

        trigger = None if overflow else build_trigger(config)
        capability = MeteredCompaction(trigger=trigger, wrapped=strategy)
        result = await Agent(FunctionModel(answer), capabilities=[capability]).run(
            "go", message_history=history, deps=SimpleNamespace(on_compaction=sink)
        )
        return seen, len(result.compactions)

    @staticmethod
    def _tool_history(results: int) -> list[ModelMessage]:
        return [
            message
            for index in range(results)
            for message in (
                ModelResponse(parts=[ToolCallPart("lookup", "{}", tool_call_id=f"t{index}")]),
                ModelRequest(
                    parts=[ToolReturnPart("lookup", "result " * 400, tool_call_id=f"t{index}")]
                ),
            )
        ]

    async def test_a_summary_at_the_trigger_says_so_once(self):
        config = CompactionConfig(keep_messages=2, context_window=1_000, max_fraction=0.5)

        seen, _compacted = await self._frames(config, _long_history(40))

        assert [(event.kind, event.reason) for event in seen] == [
            ("compaction_started", "threshold"),
            ("compaction_finished", "threshold"),
        ]
        assert seen[1].messages_after is not None

    async def test_a_request_refused_as_too_long_says_it_is_being_sent_again(self):
        config = CompactionConfig(keep_messages=2)

        seen, _compacted = await self._frames(config, _long_history(), overflow=True)

        assert [(event.kind, event.reason) for event in seen] == [
            ("compaction_started", "context_overflow"),
            ("compaction_finished", "context_overflow"),
        ]

    async def test_tiered_says_so_once_when_it_reaches_its_summary(self):
        config = CompactionConfig(
            strategy="tiered", keep_messages=2, context_window=1_000, max_fraction=0.5
        )

        seen, _compacted = await self._frames(config, _long_history(40))

        assert [event.kind for event in seen] == ["compaction_started", "compaction_finished"]

    async def test_tiered_says_nothing_when_clearing_was_enough(self):
        config = CompactionConfig(
            strategy="tiered",
            keep_tool_pairs=0,
            context_window=2_000,
            max_fraction=0.5,
        )

        seen, compacted = await self._frames(config, [_user("go"), *self._tool_history(3)])

        assert compacted == 1
        assert seen == []

    @pytest.mark.parametrize("strategy", ["clear_tool_results", "sliding_window"])
    async def test_a_strategy_that_only_edits_the_list_says_nothing(self, strategy):
        config = CompactionConfig(
            strategy=strategy,
            keep_messages=2,
            keep_tool_pairs=0,
            context_window=1_000,
            max_fraction=0.5,
        )

        seen, compacted = await self._frames(
            config, [_user("go"), *self._tool_history(3), *_long_history()]
        )

        assert compacted >= 1
        assert seen == []


class TestSayingItIsWorking:
    """The frames a summary emits, and the two it deliberately does not.

    Compaction happens between a turn's model requests, where nothing streams. A
    summary is a whole request over a history that is by definition long, so the
    chat stopped dead for the length of it with nothing said - and waiting with no
    idea whether anything is happening is what makes somebody reload and lose the
    turn.
    """

    @staticmethod
    def _ctx(sink: object) -> RunContext[Any]:
        return _run_context(deps=SimpleNamespace(on_compaction=sink))

    async def test_it_says_it_started_and_what_it_came_to(self):
        seen: list[CompactionEvent] = []

        async def sink(event: CompactionEvent) -> None:
            seen.append(event)

        strategy = build_strategy(CompactionConfig(keep_messages=2))
        history = _long_history(10)

        with patch.object(
            SummarizingCompaction,
            "compact_history",
            AsyncMock(return_value=_summarised(history[-2:])),
        ):
            await strategy.compact_history(self._ctx(sink), _compaction(history))

        assert [event.kind for event in seen] == ["compaction_started", "compaction_finished"]
        assert seen[0].messages_before == 20
        assert (seen[1].messages_before, seen[1].messages_after) == (20, 3)

    async def test_a_summary_that_raised_still_closes_the_frame(self):
        """Otherwise a surface spins for ever, and the run carries on either way."""
        seen: list[CompactionEvent] = []

        async def sink(event: CompactionEvent) -> None:
            seen.append(event)

        strategy = build_strategy(CompactionConfig())

        with (
            patch.object(
                SummarizingCompaction, "compact_history", AsyncMock(side_effect=RuntimeError)
            ),
            pytest.raises(RuntimeError),
        ):
            await strategy.compact_history(self._ctx(sink), _compaction([_user("x")]))

        assert [event.kind for event in seen] == ["compaction_started", "compaction_finished"]
        # Not a number: the history is whatever it was, and one here would report
        # a compaction that did not happen.
        assert seen[1].messages_after is None

    async def test_a_summary_that_was_declined_closes_the_frame_with_nothing(self):
        """A summary that failed or was no smaller is declined rather than raised,
        and the request goes out as it was."""
        seen: list[CompactionEvent] = []

        async def sink(event: CompactionEvent) -> None:
            seen.append(event)

        gauge = ContextGauge()
        strategy = build_strategy(CompactionConfig(), gauge=gauge)

        with patch.object(SummarizingCompaction, "compact_history", AsyncMock(return_value=None)):
            await strategy.compact_history(self._ctx(sink), _compaction([_user("x")]))

        assert [event.kind for event in seen] == ["compaction_started", "compaction_finished"]
        assert seen[1].messages_after is None
        assert gauge.summarized is False

    async def test_a_summary_that_ran_is_marked_so_the_surface_can_keep_it(self):
        """Read off the built agent once the run is over. Without it the summary
        dies at the turn boundary and the next turn buys another over a history
        one turn longer."""
        gauge = ContextGauge()
        strategy = build_strategy(CompactionConfig(keep_messages=2), gauge=gauge)
        history = [_user("x") for _ in range(5)]

        with patch.object(
            SummarizingCompaction,
            "compact_history",
            AsyncMock(return_value=_summarised(history[-2:])),
        ):
            await strategy.compact_history(self._ctx(None), _compaction(history))

        assert gauge.summarized is True

    async def test_a_summary_that_raised_is_not_marked(self):
        """Nothing was reduced, so there is nothing to keep - and keeping the
        pre-summary history would freeze the thread at its longest."""
        gauge = ContextGauge()
        strategy = build_strategy(CompactionConfig(), gauge=gauge)

        with (
            patch.object(
                SummarizingCompaction, "compact_history", AsyncMock(side_effect=RuntimeError)
            ),
            pytest.raises(RuntimeError),
        ):
            await strategy.compact_history(self._ctx(None), _compaction([_user("x")]))

        assert gauge.summarized is False

    async def test_dropping_messages_is_not_worth_writing_down(self):
        """A sliding window costs nothing to redo, and persisting it would make
        permanent a loss the next turn would otherwise reconsider."""
        gauge = ContextGauge()
        strategy = build_strategy(
            CompactionConfig(strategy="sliding_window", keep_messages=2), gauge=gauge
        )
        history = _long_history(5)

        compacted = await strategy.compact_history(self._ctx(None), _compaction(history))

        assert compacted is not None, "the strategy has to have run for this to mean anything"
        assert gauge.summarized is False

    async def test_a_surface_that_cannot_narrate_gets_a_silent_summary(self):
        """A progress report, not a permission: the summary still happens."""
        strategy = build_strategy(CompactionConfig(keep_messages=2))
        history = [_user("x") for _ in range(5)]

        with patch.object(
            SummarizingCompaction,
            "compact_history",
            AsyncMock(return_value=_summarised(history[-2:])),
        ) as summarised:
            compacted = await strategy.compact_history(self._ctx(None), _compaction(history))

        assert summarised.await_count == 1
        assert compacted is not None
        assert len(compacted.messages) == 3

    def test_the_strategies_that_return_at_once_say_nothing(self):
        """A frame for them would be a spinner that appears and vanishes within a
        frame. Only the one that makes a model request is narrated."""
        for name in ("clear_tool_results", "sliding_window"):
            built = build_strategy(CompactionConfig(strategy=name))
            assert not isinstance(built, NotifyingSummarizingCompaction)

    def test_the_summarising_tier_of_tiered_is_narrated_too(self):
        """`TieredCompaction` drives its tiers through the same `compact_history`,
        so the hook covers the escalating strategy without a second implementation."""
        tiered = build_strategy(CompactionConfig(strategy="tiered"))

        assert isinstance(tiered, TieredCompaction)
        assert isinstance(tiered.tiers[-1], NotifyingSummarizingCompaction)


class TestTheGauge:
    """What the context gauge reports, and where the number comes from.

    Attached to every agent rather than to one that compacts, because the warning
    matters most to the agent that will *not*: that is the one that reaches the
    ceiling and is refused by the provider.
    """

    async def test_it_reports_what_the_provider_says_the_request_carried(self):
        """Measured, not estimated.

        Counting the message parts is the obvious way and it is short by the tool
        schemas, which are billed on every request: a real conversation here
        measured 1,688 by the estimate against 5,007 the provider charged for.
        Three times short is not a rounding error at 90% of a window.
        """
        gauge = ContextGauge()
        capability = build_gauge(gauge)

        await capability.after_model_request(
            _run_context(),
            request_context=_request_context([]),
            response=_response(input_tokens=5_007),
        )

        assert gauge.latest == 5_007

    async def test_the_newest_reading_wins_because_a_tool_loop_grows(self):
        """Every step adds to the history, so the last request is the peak."""
        gauge = ContextGauge()
        capability = build_gauge(gauge)

        for size in (900, 4_100, 12_600):
            await capability.after_model_request(
                _run_context(),
                request_context=_request_context([]),
                response=_response(input_tokens=size),
            )

        assert gauge.latest == 12_600

    async def test_a_response_that_reported_nothing_leaves_the_last_reading_alone(self):
        """Blanking it would report an empty context for a run that had one."""
        gauge = ContextGauge()
        capability = build_gauge(gauge)

        await capability.after_model_request(
            _run_context(),
            request_context=_request_context([]),
            response=_response(input_tokens=4_100),
        )
        await capability.after_model_request(
            _run_context(),
            request_context=_request_context([]),
            response=_response(input_tokens=0),
        )

        assert gauge.latest == 4_100

    async def test_it_observes_and_never_edits(self):
        """A gauge that rewrote a response would be a compaction nobody asked for."""
        gauge = ContextGauge()
        answered = _response(input_tokens=10)

        returned = await build_gauge(gauge).after_model_request(
            _run_context(), request_context=_request_context([]), response=answered
        )

        assert returned is answered

    def test_a_run_that_made_no_request_leaves_it_empty(self):
        """Refused before it started, or stopped by a budget on the first check."""
        assert ContextGauge().latest is None


class TestToolPairingSurvives:
    async def test_a_parked_tool_call_keeps_the_call_its_return_answers(self):
        """What a resumed approval replays through.

        A parked run dumps `all_messages()` into `paused_state`, and the resume
        hands it back as history with the approved call's result keyed on the
        tool-call id. Compaction that dropped the `ModelResponse` holding that
        `ToolCallPart` would leave an orphaned return, which every provider
        rejects - and it would do so on the one request a person has just
        approved.
        """
        history: list[ModelMessage] = []
        for index in range(30):
            history.append(_user(f"do thing {index}"))
            history.append(
                ModelResponse(
                    parts=[ToolCallPart(tool_name="ls", args={}, tool_call_id=f"c{index}")]
                )
            )
            history.append(
                ModelRequest(
                    parts=[ToolReturnPart(tool_name="ls", content="ok", tool_call_id=f"c{index}")]
                )
            )
        history.append(_user("and now?"))

        capability = MeteredCompaction(
            wrapped=build_strategy(CompactionConfig(strategy="sliding_window", keep_messages=3))
        )
        result = await _compact(capability, history, TestModel())

        assert result is not None
        assert len(result.messages) < len(history)
        assert _orphaned_returns(result.messages) == set()


class TestTheSummaryInheritsTheRun:
    """The summariser writes through an `Agent` no `BudgetGuard` wraps, so it
    inherits the run's content mode and model settings and is refused at a cap."""

    @staticmethod
    def _summariser() -> NotifyingSummarizingCompaction[Any]:
        strategy = build_strategy(CompactionConfig())
        assert isinstance(strategy, NotifyingSummarizingCompaction)
        return strategy

    @staticmethod
    def _exhausted() -> BudgetGuard:
        return BudgetGuard(
            limits=[SpendLimit(scope=BudgetScope.ORGANIZATION, limit_usd=Decimal(0))]
        )

    async def test_content_off_pins_a_content_free_summary_model(self):
        strategy = self._summariser()
        ctx: RunContext[None] = RunContext(
            deps=None, model=TestModel(), usage=RunUsage(), trace_include_content=False
        )
        with patch.object(SummarizingCompaction, "compact_history", AsyncMock(return_value=None)):
            await strategy.compact_history(ctx, _compaction([_user("x")]))
            first = strategy.model
            # A second pass leaves the wrapped model in place rather than re-wrapping.
            await strategy.compact_history(ctx, _compaction([_user("x")]))
        assert strategy.model is first
        assert isinstance(strategy.model, InstrumentedModel)
        assert strategy.model.instrumentation_settings.include_content is False
        assert isinstance(strategy.model.wrapped, _MeteredSummaryModel)

    async def test_the_summary_inherits_the_runs_model_settings(self):
        strategy = self._summariser()
        ctx: RunContext[None] = RunContext(
            deps=None, model=TestModel(), usage=RunUsage(), model_settings={"temperature": 0.2}
        )
        with patch.object(SummarizingCompaction, "compact_history", AsyncMock(return_value=None)):
            await strategy.compact_history(ctx, _compaction([_user("x")]))
        assert strategy.model_settings == {"temperature": 0.2}

    async def test_a_realtime_run_leaves_the_summary_model_unset(self):
        """The `isinstance(ctx.model, Model)` guard: a non-request-response model is
        left for the harness to reject, and `self.model` stays `None`."""
        strategy = self._summariser()
        ctx: RunContext[None] = RunContext(deps=None, model=object(), usage=RunUsage())
        with patch.object(SummarizingCompaction, "compact_history", AsyncMock(return_value=None)):
            await strategy.compact_history(ctx, _compaction([_user("x")]))
        assert strategy.model is None

    async def test_at_a_cap_the_summary_is_declined_and_the_request_goes_out_as_it_was(self):
        strategy = self._summariser()
        ctx: RunContext[None] = RunContext(deps=None, model=TestModel(), usage=RunUsage())
        with (
            patch.object(
                SummarizingCompaction, "compact_history", AsyncMock(return_value=None)
            ) as summary,
            guarded_by(self._exhausted()),
        ):
            result = await strategy.compact_history(ctx, _compaction(_long_history(5)))
        assert result is None
        assert summary.await_count == 0

    @pytest.mark.security
    async def test_delegates_compacting_at_once_near_a_cap_make_one_summary(self):
        """Delegates share the run's ledger and may compact together; near a cap
        their summaries take turns, and the rest are declined as at a cap."""
        guard = BudgetGuard(
            ledger=SpendLedger(),
            limits=[SpendLimit(scope=BudgetScope.RUN, limit_usd=Decimal("4.00"))],
        )
        guard.ledger.record("gpt-4.1", RequestUsage(input_tokens=1_000_000), "openai")

        async def summarise(*_args: Any, **_kwargs: Any) -> None:
            guard.ledger.record("gpt-4.1", RequestUsage(input_tokens=1_000_000), "openai")

        with (
            patch.object(
                SummarizingCompaction, "compact_history", side_effect=summarise
            ) as summary,
            guarded_by(guard),
        ):
            await asyncio.gather(
                *(
                    self._summariser().compact_history(
                        RunContext(deps=None, model=TestModel(), usage=RunUsage()),
                        _compaction(_long_history(5)),
                    )
                    for _ in range(5)
                )
            )

        assert summary.await_count == 1
        assert guard.ledger.total_usd == Decimal("4.00")

    async def test_a_zero_llm_strategy_still_runs_at_a_cap(self):
        """Clearing and sliding call no model, so a cap does not reach them - only
        the summary is skipped."""
        strategy = build_strategy(CompactionConfig(strategy="sliding_window", keep_messages=2))
        history = _long_history(5)
        ctx: RunContext[None] = RunContext(deps=None, model=TestModel(), usage=RunUsage())
        with guarded_by(self._exhausted()):
            compacted = await strategy.compact_history(ctx, _compaction(history))
        assert compacted is not None
        assert len(compacted.messages) < len(history)


def _triggers_immediately(strategy: str = "summarize", *, keep_messages: int = 2) -> dict[str, Any]:
    """A configuration whose trigger a handful of short messages can reach.

    `TestModel` and `FunctionModel` are not in the pricing registry, so a fraction
    is taken of `fallback_context_window`, and the default 200K puts the trigger
    far beyond anything a test would build. Pinning the window is what the harness
    documents for exactly this - the alternative is a test that passes because
    compaction never ran.
    """
    return {
        "strategy": strategy,
        "keep_messages": keep_messages,
        "max_fraction": 0.05,
        "context_window": 1_000,
    }


def _user(text: str) -> ModelRequest:
    return ModelRequest(parts=[UserPromptPart(content=text)])


def _orphaned_returns(messages: list[ModelMessage]) -> set[str]:
    """Tool-call ids answered by a return whose call is no longer in the history."""
    called = {
        part.tool_call_id
        for message in messages
        if isinstance(message, ModelResponse)
        for part in message.parts
        if isinstance(part, ToolCallPart)
    }
    returned = {
        part.tool_call_id
        for message in messages
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, ToolReturnPart)
    }
    return returned - called


class _NamelessModel(FunctionModel):
    """A model that answers `''` for its name and its responses' names, which at
    least one core implementation can do."""

    @property
    def model_name(self) -> str:
        return ""

    async def request(self, *args: Any, **kwargs: Any) -> ModelResponse:
        return replace(await super().request(*args, **kwargs), model_name="")
