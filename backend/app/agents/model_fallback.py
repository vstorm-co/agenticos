"""An agent's fallback profiles, as a `ModelFallback` chain that sends each its own settings.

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

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from pydantic_ai.capabilities import AbstractCapability, ModelFallback
from pydantic_ai.exceptions import ModelAPIError, UnsupportedSettingWarning
from pydantic_ai.messages import CachePoint, ModelRequest, UserPromptPart
from pydantic_ai.models import Model, ModelRequestContext
from pydantic_ai.models.wrapper import WrapperModel
from pydantic_ai.settings import ModelSettings

from app.agents.model_resolver import (
    build_model,
    is_bedrock_anthropic,
    prompt_cache_for,
    refuse_plan_fallbacks,
)

if TYPE_CHECKING:
    from pydantic_ai.messages import ModelMessage
    from pydantic_ai.tools import RunContext

    from app.agents.model_resolver import ModelRequestSpec

FALLBACK_ON = (ModelAPIError, UnsupportedSettingWarning)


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
            CandidateSettings(self),
        ]


def build_chain(spec: ModelRequestSpec, settings: ModelSettings) -> FallbackChain:
    """Build the profile's model and its fallbacks, each with its own settings.

    `settings` are the agent's own model settings, which outrank every profile's.
    Every model in the chain gets the same provider session, so a fallback
    continues the conversation.

    Raises:
        BadRequestError: If an official ChatGPT plan is part of a chain.
    """
    session = spec.provider_session or uuid4().hex
    primary = Candidate(
        spec.build() if not spec.fallbacks else build_model(spec.credential, spec.model, session),
        spec.provider,
        prompt_cache_for(
            spec.provider, spec.model, settings=ModelSettings(**{**spec.params, **settings})
        ),
    )
    if not spec.fallbacks:
        return FallbackChain(primary)
    refuse_plan_fallbacks(spec.credential, spec.fallbacks)
    return FallbackChain(
        primary,
        tuple(
            Candidate(
                build_model(entry.credential, entry.model, session),
                entry.credential.provider,
                prompt_cache_for(
                    entry.credential.provider,
                    entry.model,
                    settings=ModelSettings(**{**entry.params, **settings}),
                ),
            )
            for entry in spec.fallbacks
        ),
    )


@dataclass
class CandidateSettings(AbstractCapability[Any]):
    """Sends a fallback candidate its own profile's settings instead of the primary's.

    The agent's settings are the primary's, resolved before an attempt; a fallback
    attempt replaces each value the primary's profile supplied with its own
    profile's. A value another capability changed for the request is kept.
    """

    chain: FallbackChain

    async def prepare_model_request(
        self, ctx: RunContext[Any], request_context: ModelRequestContext
    ) -> ModelRequestContext:
        candidate = self.chain.serving(request_context.model)
        if candidate is None or candidate is self.chain.primary:
            return request_context
        sent = dict(request_context.model_settings or {})
        primary = self.chain.primary.settings
        inherited = {key for key, value in sent.items() if primary.get(key, _UNSET) == value}
        settings = {key: value for key, value in sent.items() if key not in inherited}
        settings.update(
            {
                key: value
                for key, value in candidate.settings.items()
                if key not in sent or key in inherited
            }
        )
        messages = request_context.messages
        if not candidate.message_cache_points:
            messages = _without_message_cache_points(messages)
        return replace(request_context, model_settings=ModelSettings(**settings), messages=messages)


_UNSET = object()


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
