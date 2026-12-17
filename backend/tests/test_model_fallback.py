"""A profile's fallbacks as an agent run moves between them.

Each scenario runs a real `Agent` over `FunctionModel` candidates, and the ones
the issue asks to compare run on the bare-model `FallbackModel` too, so a
difference between the two is a decision rather than an accident.
"""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from pydantic import SecretStr
from pydantic_ai import Agent, FallbackExceptionGroup
from pydantic_ai.capabilities import AbstractCapability, ModelFallback
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import (
    CachePoint,
    ModelMessage,
    ModelRequest,
    ModelRequestAttempt,
    ModelResponse,
    TextPart,
    ToolCallPart,
    UserPromptPart,
)
from pydantic_ai.models import Model, ModelRequestContext, ModelRequestParameters
from pydantic_ai.models.fallback import FallbackModel
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.settings import ModelSettings
from pydantic_ai.tools import RunContext
from pydantic_ai.usage import RequestUsage, RunUsage

from app.agents.capabilities import load_builtins
from app.agents.capabilities._ambient import run_model_settings
from app.agents.capabilities.budget import (
    BudgetExceeded,
    BudgetGuard,
    BudgetScope,
    SpendLedger,
    SpendLimit,
)
from app.agents.factory import build_agent
from app.agents.manifest import RequestAttempts, RunRecorder, as_payload
from app.agents.model_fallback import (
    Candidate,
    CandidateCachePoints,
    FallbackChain,
    ProfileModel,
    build_chain,
    inherited_model,
)
from app.agents.model_resolver import ModelRequestSpec, ProfileFallback, ResolvedCredential
from app.agents.spec import AgentSpec, ModelSettingsSpec
from app.core.exceptions import BadRequestError
from app.core.secret_kinds import ApiKeySecret

pytestmark = pytest.mark.anyio


def _failing(calls: list[str], name: str) -> FunctionModel:
    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        calls.append(name)
        raise ModelHTTPError(503, name, body="https://api.example/v1?key=sk-secret")

    async def stream(messages: list[ModelMessage], info: AgentInfo) -> AsyncIterator[str]:
        calls.append(name)
        raise ModelHTTPError(503, name)
        yield ""

    return FunctionModel(respond, stream_function=stream, model_name=name)


def _answering(
    calls: list[str], name: str, text: str = "The answer.", **response: Any
) -> FunctionModel:
    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        calls.append(name)
        return ModelResponse(parts=[TextPart(text)], model_name=name, **response)

    async def stream(messages: list[ModelMessage], info: AgentInfo) -> AsyncIterator[str]:
        calls.append(name)
        yield text

    return FunctionModel(respond, stream_function=stream, model_name=name)


def _chain(*models: Model, settings: ModelSettings | None = None) -> FallbackChain:
    primary, *fallbacks = models
    return FallbackChain(
        _candidate(primary, "primary-provider", settings or ModelSettings()),
        tuple(
            _candidate(model, f"provider-{index}", ModelSettings())
            for index, model in enumerate(fallbacks, start=1)
        ),
    )


def _candidate(model: Model, provider: str, settings: ModelSettings) -> Candidate:
    return Candidate(ProfileModel(model, settings), provider, settings)


def _agent(
    chain: FallbackChain, *extra: AbstractCapability[Any], recorder: RunRecorder | None = None
) -> Agent[None, str]:
    return Agent(
        chain.primary.model,
        model_settings=chain.model_settings,
        capabilities=[*chain.capabilities(), RequestAttempts(recorder or RunRecorder()), *extra],
    )


def _requests(recorder: RunRecorder) -> list[tuple[Any, ...]]:
    return [
        (request["model"], request["step"], request["attempt"], request["failed"])
        for request in as_payload(recorder)["requests"]
    ]


class _Ledger(SpendLedger):
    """A ledger that keeps which provider priced each entry."""

    def __init__(self) -> None:
        super().__init__()
        self.providers: list[tuple[str, str | None]] = []

    def record(self, model_name: str, usage: Any, provider: str | None = None, **kwargs: Any):
        self.providers.append((model_name, provider))
        return super().record(model_name, usage, provider, **kwargs)


def _guard(chain: FallbackChain, ledger: SpendLedger, *limits: SpendLimit) -> BudgetGuard:
    guard = BudgetGuard(ledger=ledger, provider=chain.primary.provider, limits=list(limits))
    guard.serving_provider = lambda model: (
        None if (candidate := chain.serving(model)) is None else candidate.provider
    )
    return guard


class TestAProviderError:
    async def test_moves_the_request_to_the_next_profile(self):
        calls: list[str] = []
        recorder = RunRecorder()
        chain = _chain(_failing(calls, "primary"), _answering(calls, "fallback"))

        result = await _agent(chain, recorder=recorder).run("hello")

        assert result.output == "The answer."
        assert calls == ["primary", "fallback"]
        assert _requests(recorder) == [
            ("primary", 1, 1, "ModelHTTPError"),
            ("fallback", 1, 2, None),
        ]

    async def test_is_priced_under_the_provider_that_answered(self):
        calls: list[str] = []
        ledger = _Ledger()
        chain = _chain(_failing(calls, "primary"), _answering(calls, "fallback"))

        await _agent(chain, _guard(chain, ledger)).run("hello")

        assert ledger.providers == [("fallback", "provider-1")]

    async def test_with_every_profile_failing_ends_after_one_attempt_each(self):
        calls: list[str] = []
        chain = _chain(_failing(calls, "primary"), _failing(calls, "fallback"))

        with pytest.raises(FallbackExceptionGroup):
            await _agent(chain).run("hello")

        assert calls == ["primary", "fallback"]

    @pytest.mark.parametrize("implementation", ["FallbackModel", "ModelFallback"])
    async def test_streamed_before_the_first_event_falls_back_in_both(self, implementation: str):
        calls: list[str] = []
        primary, fallback = _failing(calls, "primary"), _answering(calls, "fallback")
        if implementation == "FallbackModel":
            agent: Agent[None, str] = Agent(FallbackModel(primary, fallback))
        else:
            agent = _agent(_chain(primary, fallback))

        async with agent.run_stream("hello") as streamed:
            output = await streamed.get_output()

        assert output == "The answer."
        assert calls == ["primary", "fallback"]


class TestWhatDoesNotFallBack:
    @pytest.mark.parametrize("implementation", ["FallbackModel", "ModelFallback"])
    async def test_a_response_cut_off_at_max_tokens_is_the_answer(self, implementation: str):
        calls: list[str] = []
        primary = _answering(calls, "primary", "Cut", finish_reason="length")
        fallback = _answering(calls, "fallback")
        agent = (
            Agent(FallbackModel(primary, fallback))
            if implementation == "FallbackModel"
            else _agent(_chain(primary, fallback))
        )

        result = await agent.run("hello")

        assert result.output == "Cut"
        assert calls == ["primary"]

    @pytest.mark.parametrize("implementation", ["FallbackModel", "ModelFallback"])
    async def test_a_refusal_is_not_sent_to_another_provider(self, implementation: str):
        calls: list[str] = []
        primary = _answering(calls, "primary", "I can't help.", finish_reason="content_filter")
        fallback = _answering(calls, "fallback")
        agent = (
            Agent(FallbackModel(primary, fallback))
            if implementation == "FallbackModel"
            else _agent(_chain(primary, fallback))
        )

        result = await agent.run("hello")

        assert result.output == "I can't help."
        assert calls == ["primary"]

    @pytest.mark.parametrize("implementation", ["FallbackModel", "ModelFallback"])
    async def test_an_empty_response_is_retried_on_the_same_model(self, implementation: str):
        calls: list[str] = []

        def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            calls.append("primary")
            return ModelResponse(parts=[] if len(calls) == 1 else [TextPart("Second try.")])

        primary = FunctionModel(respond, model_name="primary")
        fallback = _answering(calls, "fallback")
        agent = (
            Agent(FallbackModel(primary, fallback))
            if implementation == "FallbackModel"
            else _agent(_chain(primary, fallback))
        )

        result = await agent.run("hello")

        assert result.output == "Second try."
        assert calls == ["primary", "primary"]

    async def test_after_the_first_streamed_event_an_error_ends_the_run(self):
        calls: list[str] = []

        async def stream(messages: list[ModelMessage], info: AgentInfo) -> AsyncIterator[str]:
            calls.append("primary")
            yield "Half an answer"
            raise ModelHTTPError(503, "primary")

        primary = FunctionModel(stream_function=stream, model_name="primary")
        agent = _agent(_chain(primary, _answering(calls, "fallback")))

        with pytest.raises(ModelHTTPError):
            async with agent.run_stream("hello") as streamed:
                await streamed.get_output()

        assert calls == ["primary"]


class _IgnoresStopSequences(FunctionModel):
    unsupported_settings = frozenset({"stop_sequences"})


async def test_a_profile_that_would_ignore_a_setting_is_skipped_before_sending():
    calls: list[str] = []
    recorder = RunRecorder()

    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        calls.append("primary")
        return ModelResponse(parts=[TextPart("Ran past the stop.")])

    primary = _IgnoresStopSequences(respond, model_name="primary")
    chain = _chain(
        primary, _answering(calls, "fallback"), settings=ModelSettings(stop_sequences=["END"])
    )

    result = await _agent(chain, recorder=recorder).run("hello")

    assert result.output == "The answer."
    assert calls == ["fallback"]
    assert _requests(recorder)[0] == ("primary", 1, 1, "UnsupportedSettingWarning")


async def test_a_primary_that_keeps_failing_costs_one_attempt_per_step():
    calls: list[str] = []
    executed: list[str] = []

    def fallback(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        calls.append("fallback")
        if sum(isinstance(message, ModelResponse) for message in messages) < 2:
            return ModelResponse(parts=[ToolCallPart("lookup", {"q": str(len(calls))})])
        return ModelResponse(parts=[TextPart("Done.")])

    agent = _agent(_chain(_failing(calls, "primary"), FunctionModel(fallback)))

    @agent.tool_plain
    def lookup(q: str) -> str:
        executed.append(q)
        return "found"

    result = await agent.run("hello")

    assert result.output == "Done."
    assert calls == ["primary", "fallback"] * 3
    # Each tool ran once, in the step that asked for it: a later fallback does not re-run it.
    assert executed == ["2", "4"]


class TestEachProfilesSettings:
    def test_build_chain_gives_each_profile_its_own_settings_under_the_agents(self):
        key = ResolvedCredential(
            provider="openai", secret=ApiKeySecret(api_key=SecretStr("sk-test-primary"))
        )
        spec = ModelRequestSpec(
            profile_id=uuid.uuid4(),
            label="primary",
            provider="openai",
            model="gpt-4.1",
            params={"temperature": 0.1, "max_tokens": 100},
            credential=key,
            fallbacks=[ProfileFallback(key, "gpt-4.1-mini", {"temperature": 0.9})],
        )

        chain = build_chain(spec, ModelSettings(top_p=0.5, max_tokens=200))

        assert chain.primary.settings == {
            "cache": True,
            "temperature": 0.1,
            "max_tokens": 200,
            "top_p": 0.5,
        }
        assert chain.fallbacks[0].settings == {
            "cache": True,
            "temperature": 0.9,
            "max_tokens": 200,
            "top_p": 0.5,
        }
        assert chain.model_settings == {"top_p": 0.5, "max_tokens": 200}
        assert chain.primary.model.settings == chain.primary.settings
        assert chain.fallbacks[0].model.settings == chain.fallbacks[0].settings

    async def test_a_fallback_is_sent_its_profiles_settings_not_the_primarys(self):
        sent: list[ModelSettings | None] = []
        calls: list[str] = []

        def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            sent.append(info.model_settings)
            return ModelResponse(parts=[TextPart("ok")])

        primary = _failing(calls, "primary")
        fallback = FunctionModel(respond, model_name="fallback")
        chain = FallbackChain(
            _candidate(primary, "a", ModelSettings(temperature=0.1, seed=7, top_p=0.5)),
            (_candidate(fallback, "b", ModelSettings(temperature=0.9, top_p=0.5)),),
        )

        class Thrifty(AbstractCapability[Any]):
            def get_model_settings(self) -> ModelSettings:
                return ModelSettings(max_tokens=64)

        await _agent(chain, Thrifty()).run("hello")

        assert sent == [{"temperature": 0.9, "top_p": 0.5, "max_tokens": 64}]

    async def test_a_capability_s_value_wins_even_where_it_equals_the_primary_s(self):
        sent: list[ModelSettings | None] = []
        calls: list[str] = []

        def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            sent.append(info.model_settings)
            return ModelResponse(parts=[TextPart("ok")])

        chain = FallbackChain(
            _candidate(_failing(calls, "primary"), "a", ModelSettings(temperature=0.1)),
            (_candidate(FunctionModel(respond), "b", ModelSettings(temperature=0.9)),),
        )

        class Precise(AbstractCapability[Any]):
            def get_model_settings(self) -> ModelSettings:
                return ModelSettings(temperature=0.1)

        await _agent(chain, Precise()).run("hello")

        assert sent == [{"temperature": 0.1}]

    async def test_cache_points_reach_a_model_that_takes_them_and_an_unknown_one(self):
        chain = _chain(_idle(), _idle())
        history: list[ModelMessage] = [
            ModelRequest(parts=[UserPromptPart(content=[CachePoint(), "focus"])])
        ]
        for model in (chain.primary.model, chain.fallbacks[0].model, _idle()):
            context = ModelRequestContext(
                model=model,
                messages=history,
                model_settings=None,
                model_request_parameters=ModelRequestParameters(),
            )
            prepared = await CandidateCachePoints(chain).prepare_model_request(_ctx(), context)
            assert prepared is context

    async def test_a_nova_fallback_is_sent_no_cache_point_inside_a_message(self):
        nova = _idle("eu.amazon.nova-pro-v1:0")
        chain = FallbackChain(
            Candidate(_idle(), "anthropic", ModelSettings()),
            (Candidate(nova, "bedrock", ModelSettings()),),
        )
        reminder = UserPromptPart(content=[CachePoint(), "focus"])
        history: list[ModelMessage] = [
            ModelRequest(parts=[UserPromptPart(content="hi")]),
            ModelRequest(parts=[UserPromptPart(content="hello"), reminder]),
        ]
        context = ModelRequestContext(
            model=nova,
            messages=history,
            model_settings=None,
            model_request_parameters=ModelRequestParameters(),
        )

        prepared = await CandidateCachePoints(chain).prepare_model_request(_ctx(), context)

        last = prepared.messages[-1]
        assert isinstance(last, ModelRequest)
        assert [part.content for part in last.parts] == ["hello", ["focus"]]
        assert prepared.messages[0] is history[0]
        assert reminder.content[0] == CachePoint()


class TestACallOfTheRunsOwn:
    async def test_keeps_the_profile_s_fallbacks(self):
        calls: list[str] = []
        chain = _chain(_failing(calls, "primary"), _answering(calls, "fallback"))
        context = RunContext(
            deps=None, model=chain.primary.model, usage=RunUsage(), agent=_agent(chain)
        )

        model = inherited_model(context)

        assert isinstance(model, FallbackModel)
        assert (await Agent(model).run("summarise")).output == "The answer."
        assert calls == ["primary", "fallback"]

    async def test_sends_each_fallback_its_own_profile_not_the_step_s(self):
        sent: list[ModelSettings | None] = []
        calls: list[str] = []

        def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            sent.append(info.model_settings)
            return ModelResponse(parts=[TextPart("ok")])

        primary = ModelSettings(extra_headers={"x-gateway-a": "1"}, temperature=0.1)
        chain = FallbackChain(
            _candidate(_failing(calls, "primary"), "a", primary),
            (
                _candidate(
                    FunctionModel(respond),
                    "b",
                    ModelSettings(extra_headers={"x-provider-b": "2"}, temperature=0.9),
                ),
            ),
            ModelSettings(max_tokens=64),
        )
        context = RunContext(
            deps=None,
            model=chain.primary.model,
            usage=RunUsage(),
            agent=_agent(chain),
            model_settings={**primary, "max_tokens": 64},
        )

        await Agent(inherited_model(context)).run(
            "summarise", model_settings=run_model_settings(context)
        )

        assert sent == [
            {"extra_headers": {"x-provider-b": "2"}, "temperature": 0.9, "max_tokens": 64}
        ]

    def test_without_a_chain_is_the_run_s_model_and_settings(self):
        model = _idle()
        for agent in (Agent(model), None):
            context = RunContext(
                deps=None,
                model=model,
                usage=RunUsage(),
                agent=agent,
                model_settings=ModelSettings(temperature=0.3),
            )
            assert inherited_model(context) is model
            assert run_model_settings(context) == {"temperature": 0.3}


class _CountsTokens(FunctionModel):
    counted: list[ModelSettings | None]

    async def count_tokens(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> RequestUsage:
        self.counted.append(model_settings)
        return RequestUsage(input_tokens=1)


async def test_a_profile_s_settings_reach_a_token_count_under_the_request_s():
    counter = _CountsTokens(lambda messages, info: ModelResponse(parts=[]))
    counter.counted = []
    model = ProfileModel(counter, ModelSettings(temperature=0.9, top_p=0.5))

    await model.count_tokens([], ModelSettings(temperature=0.1), ModelRequestParameters())

    assert counter.counted == [{"temperature": 0.1, "top_p": 0.5}]


def _idle(name: str = "idle") -> FunctionModel:
    return FunctionModel(lambda messages, info: ModelResponse(parts=[]), model_name=name)


def _ctx() -> RunContext[None]:
    return RunContext(deps=None, model=_idle(), usage=RequestUsage())  # type: ignore[arg-type]


class TestTheBudget:
    @pytest.mark.security
    async def test_an_exhausted_budget_stops_the_fallback(self):
        calls: list[str] = []
        ledger = SpendLedger()

        def spend_then_fail(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            calls.append("primary")
            # Spent elsewhere in the run while this request was in flight.
            ledger.entries.append(_entry(Decimal(5)))
            raise ModelHTTPError(503, "primary")

        chain = _chain(FunctionModel(spend_then_fail), _answering(calls, "fallback"))
        guard = _guard(chain, ledger, SpendLimit(scope=BudgetScope.RUN, limit_usd=Decimal(1)))

        with pytest.raises(BudgetExceeded):
            await _agent(chain, guard).run("hello")

        assert calls == ["primary"]

    def test_a_rejected_attempt_is_booked_under_its_own_model(self):
        ledger = _Ledger()
        guard = BudgetGuard(ledger=ledger, provider="openai")
        rejected = ModelRequestAttempt(
            model_name="gpt-4.1",
            provider_name="openai",
            outcome="rejected",
            timestamp=datetime.now(UTC),
            duration=timedelta(seconds=1),
            usage=RequestUsage(input_tokens=1000, output_tokens=10),
        )
        answer = ModelResponse(
            parts=[TextPart("ok")],
            model_name="claude-sonnet-4-5",
            provider_name="anthropic",
            usage=RequestUsage(input_tokens=1000, output_tokens=10),
            failed_attempts=[rejected],
        )

        guard._record(answer)

        assert ledger.providers == [("gpt-4.1", "openai"), ("claude-sonnet-4-5", "openai")]
        assert len(ledger.entries) == 2


def _entry(cost: Decimal) -> Any:
    from app.agents.capabilities.budget import SpendEntry

    return SpendEntry(model_name="m", input_tokens=0, output_tokens=0, cost_usd=cost, priced=True)


class TestTheAgentFactory:
    @staticmethod
    def _spec(*fallbacks: ProfileFallback) -> ModelRequestSpec:
        key = ResolvedCredential(
            provider="openai", secret=ApiKeySecret(api_key=SecretStr("sk-test-primary"))
        )
        return ModelRequestSpec(
            profile_id=uuid.uuid4(),
            label="primary",
            provider="openai",
            model="gpt-4.1",
            params={"temperature": 0.1},
            credential=key,
            fallbacks=list(fallbacks),
        )

    def test_a_profile_with_fallbacks_runs_its_own_model_under_model_fallback(self):
        load_builtins()
        key = ResolvedCredential(
            provider="openai", secret=ApiKeySecret(api_key=SecretStr("sk-test-fallback"))
        )
        built = build_agent(
            AgentSpec(name="x", model_settings=ModelSettingsSpec(top_p=0.5)),
            self._spec(ProfileFallback(key, "gpt-4.1-mini")),
            organization_id=uuid.uuid4(),
        )

        assert isinstance(built.agent.model, ProfileModel)
        assert built.agent.model.settings == {"cache": True, "temperature": 0.1, "top_p": 0.5}
        assert built.agent.model_settings == {"top_p": 0.5}
        fallbacks = [
            capability
            for capability in built.agent.root_capability.capabilities
            if isinstance(capability, ModelFallback)
        ]
        assert [model.model_name for model in fallbacks[0].models] == ["gpt-4.1-mini"]

    def test_a_profile_without_fallbacks_has_no_chain(self):
        load_builtins()
        built = build_agent(AgentSpec(name="x"), self._spec(), organization_id=uuid.uuid4())

        assert not any(
            isinstance(capability, ModelFallback | CandidateCachePoints)
            for capability in built.agent.root_capability.capabilities
        )

    @pytest.mark.security
    def test_an_official_chatgpt_plan_never_joins_a_chain(self):
        plan = ResolvedCredential(
            provider="openai_chatgpt", secret=ApiKeySecret(api_key=SecretStr("sk-test-plan"))
        )

        with pytest.raises(BadRequestError, match="automatic model fallbacks"):
            build_chain(self._spec(ProfileFallback(plan, "gpt-6.1-sol")), ModelSettings())
