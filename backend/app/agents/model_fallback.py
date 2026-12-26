"""An agent's fallback profiles, as a `ModelFallback` chain whose models carry their own settings.

A model profile may list fallback profiles, tried in order when the one serving a
request fails. Inside an agent run the chain is Pydantic AI's `ModelFallback`
capability rather than a `FallbackModel`: every candidate is a model of its own,
so each attempt is recorded, priced and budgeted against the model that served it,
and each candidate is sent its own profile's settings instead of the primary's.

What moves the request on is deliberately narrow (`FALLBACK_ON`): a provider error,
or a candidate that would ignore a setting the request relies on. A refusal
(`ContentFilterError`) is not retried elsewhere - that would send the same prompt
to whichever provider filters least - and neither is a response cut off at
`max_tokens`, which is a limit the agent's author set on purpose.
"""

from collections.abc import AsyncGenerator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from pydantic_ai.capabilities import AbstractCapability, ModelFallback
from pydantic_ai.exceptions import ModelAPIError, UnsupportedSettingWarning
from pydantic_ai.messages import CachePoint, ModelRequest, UserPromptPart
from pydantic_ai.models import AbstractModel, Model, ModelRequestContext
from pydantic_ai.models.fallback import FallbackModel
from pydantic_ai.models.wrapper import WrapperModel
from pydantic_ai.settings import ModelSettings, merge_model_settings

from app.agents.model_resolver import (
    build_model,
    is_bedrock_anthropic,
    prompt_cache_for,
    refuse_plan_fallbacks,
)

if TYPE_CHECKING:
    from pydantic_ai.messages import ModelMessage, ModelResponse
    from pydantic_ai.models import ModelRequestParameters, StreamedResponse
    from pydantic_ai.tools import RunContext
    from pydantic_ai.usage import RequestUsage

    from app.agents.model_resolver import ModelRequestSpec

FALLBACK_ON = (ModelAPIError, UnsupportedSettingWarning)


class ProfileModel(WrapperModel):
    """A model sent its profile's settings under whatever else a request carries.

    They are the model's own `settings`, the layer Pydantic AI puts beneath the
    agent's, the capabilities' and the run's. On an attempt at a fallback they are
    that profile's, and a value any layer above sets still wins.
    """

    def __init__(self, wrapped: Model, profile_settings: ModelSettings) -> None:
        super().__init__(wrapped)
        self.profile_settings = profile_settings

    @property
    def settings(self) -> ModelSettings | None:
        return merge_model_settings(self.wrapped.settings, self.profile_settings)

    def _under(self, model_settings: ModelSettings | None) -> ModelSettings | None:
        return merge_model_settings(self.profile_settings, model_settings)

    async def request(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> ModelResponse:
        return await super().request(
            messages, self._under(model_settings), model_request_parameters
        )

    async def count_tokens(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> RequestUsage:
        return await super().count_tokens(
            messages, self._under(model_settings), model_request_parameters
        )

    @asynccontextmanager
    async def request_stream(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
        run_context: RunContext[Any] | None = None,
    ) -> AsyncGenerator[StreamedResponse]:
        async with super().request_stream(
            messages, self._under(model_settings), model_request_parameters, run_context
        ) as streamed:
            yield streamed

    def prepare_request(
        self,
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> tuple[ModelSettings | None, ModelRequestParameters]:
        return super().prepare_request(self._under(model_settings), model_request_parameters)


@dataclass(frozen=True, slots=True)
class Candidate:
    """One model a request may be sent to, with the settings its profile gives it.

    Attributes:
        model: The built provider client.
        provider: The profile's provider id, which prices what this model answers.
        settings: Its profile's settings under the agent's own, with prompt caching
            as this one model accepts it.
    """

    model: Model
    provider: str
    settings: ModelSettings

    @property
    def message_cache_points(self) -> bool:
        """Whether this model takes a `CachePoint` inside a message (Bedrock's Nova does not)."""
        return not (self.provider == "bedrock" and not is_bedrock_anthropic(self.model.model_name))


@dataclass(frozen=True)
class FallbackChain:
    """The primary model and the fallbacks a run moves to, in order."""

    primary: Candidate
    fallbacks: tuple[Candidate, ...] = ()
    agent_settings: ModelSettings = field(default_factory=ModelSettings)

    @property
    def model_settings(self) -> ModelSettings:
        """What the agent itself is built with.

        A profile on its own sends its settings through the agent. In a chain they
        travel with each model instead, so the agent carries only its own.
        """
        return self.agent_settings if self.fallbacks else self.primary.settings

    def serving(self, model: Model) -> Candidate | None:
        """The candidate behind `model`, looking through the wrappers a run adds."""
        while True:
            for candidate in (self.primary, *self.fallbacks):
                if model is candidate.model:
                    return candidate
            if not isinstance(model, WrapperModel):
                return None
            model = model.wrapped

    def capabilities(self) -> list[AbstractCapability[Any]]:
        """What moves a run along this chain; nothing for a profile without fallbacks."""
        if not self.fallbacks:
            return []
        return [
            ModelFallback(
                *(candidate.model for candidate in self.fallbacks), fallback_on=FALLBACK_ON
            ),
            CandidateCachePoints(self),
        ]


def build_chain(spec: ModelRequestSpec, settings: ModelSettings) -> FallbackChain:
    """Build the profile's model and its fallbacks, each with its own settings.

    `settings` are the agent's own model settings, which outrank every profile's.
    Every model in the chain gets the same provider session, so a fallback
    continues the conversation, and the spec's `member`, whom a profile that
    asserts its members signs each request for.

    Raises:
        BadRequestError: If an official ChatGPT plan is part of a chain.
    """
    session = spec.provider_session or uuid4().hex
    if not spec.fallbacks:
        return FallbackChain(
            Candidate(
                spec.build(),
                spec.provider,
                _profile_settings(spec.provider, spec.model, spec.params, settings),
            )
        )
    refuse_plan_fallbacks(spec.credential, spec.fallbacks)
    entries = [
        (spec.provider, spec.credential, spec.model, spec.params),
        *((entry.credential.provider, *entry) for entry in spec.fallbacks),
    ]
    candidates = []
    for provider, credential, model, params in entries:
        profile = _profile_settings(provider, model, params, settings)
        candidates.append(
            Candidate(
                ProfileModel(build_model(credential, model, session, spec.member), profile),
                provider,
                profile,
            )
        )
    primary, *fallbacks = candidates
    return FallbackChain(primary, tuple(fallbacks), settings)


def _profile_settings(
    provider: str, model: str, params: Mapping[str, Any], settings: ModelSettings
) -> ModelSettings:
    return prompt_cache_for(provider, model, settings=ModelSettings(**{**params, **settings}))


@dataclass
class CandidateCachePoints(AbstractCapability[Any]):
    """Takes the cache points out of the messages a candidate refuses them in (Nova)."""

    chain: FallbackChain

    async def prepare_model_request(
        self, ctx: RunContext[Any], request_context: ModelRequestContext
    ) -> ModelRequestContext:
        candidate = self.chain.serving(request_context.model)
        if candidate is None or candidate.message_cache_points:
            return request_context
        return replace(
            request_context, messages=_without_message_cache_points(request_context.messages)
        )


def inherited_model(ctx: RunContext[Any]) -> AbstractModel:
    """The run's model for a call a capability makes through an agent of its own.

    The chain is a capability of the host agent, which a nested agent does not
    carry, so the nested call gets the profile's fallbacks as a `FallbackModel`.
    Each candidate still adds its own profile's settings, beneath what the call
    sends: send it `inherited_settings`, not the step's settings.
    """
    chain = _chain_of(ctx)
    if chain is None or ctx.model is not chain.primary.model:
        return ctx.model
    return FallbackModel(
        chain.primary.model,
        *(candidate.model for candidate in chain.fallbacks),
        fallback_on=FALLBACK_ON,
    )


def inherited_settings(ctx: RunContext[Any]) -> ModelSettings | None:
    """The settings to send with `inherited_model`, or `None` for a run without a chain.

    The step's settings hold the profile of the model that served it, which would
    win over every other candidate's own; the agent's settings alone leave each
    candidate its profile.
    """
    chain = _chain_of(ctx)
    if chain is None or ctx.model is not chain.primary.model:
        return None
    return chain.agent_settings


def _chain_of(ctx: RunContext[Any]) -> FallbackChain | None:
    if ctx.agent is None:
        return None
    for capability in ctx.agent.root_capability.capabilities:
        if isinstance(capability, CandidateCachePoints):
            return capability.chain
    return None


def _without_message_cache_points(messages: list[ModelMessage]) -> list[ModelMessage]:
    """The messages with every `CachePoint` inside a user prompt taken out."""
    cleaned: list[ModelMessage] = []
    for message in messages:
        if isinstance(message, ModelRequest) and any(
            isinstance(part, UserPromptPart)
            and not isinstance(part.content, str)
            and any(isinstance(item, CachePoint) for item in part.content)
            for part in message.parts
        ):
            message = replace(
                message,
                parts=[
                    replace(
                        part,
                        content=[item for item in part.content if not isinstance(item, CachePoint)],
                    )
                    if isinstance(part, UserPromptPart) and not isinstance(part.content, str)
                    else part
                    for part in message.parts
                ],
            )
        cleaned.append(message)
    return cleaned
