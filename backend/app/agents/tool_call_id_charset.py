"""Tool call ids a provider that restricts their characters will accept.

Anthropic's Messages API and Bedrock's Converse API refuse a request whose tool
use ids are not made of `[a-zA-Z0-9_-]`, and Bedrock refuses one longer than 64
characters. A history reaches them from elsewhere: a fallback after another
provider's calls, a parked run resumed after its profile changed. Its ids are
whatever that provider wrote (`functions.lookup:0`) or what
:mod:`app.agents.tool_call_ids` renamed a reused one to before renames kept to
that set (`call_0~2`).

Pydantic AI fits the ids itself for a request through Anthropic's own client,
before this wrapper sees them, so this wrapper's replacements reach only Bedrock
and Anthropic-compatible endpoints.

Only the copy of the history a request sends is rewritten. The stored history,
the transcript and parked approvals keep the id they hold, and an id that already
fits is sent as it is, so a conversation that never left these providers sends
the same bytes as before. The mapping depends on nothing but the history it is
given, so a retry, a token count and a compaction of the same history send the
same ids, and an earlier id's replacement does not change as the history grows.
"""

import hashlib
import re
from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from dataclasses import replace
from typing import Any

from pydantic_ai.messages import (
    ModelMessage,
    ModelResponse,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.models import ModelRequestContext, ModelRequestParameters, StreamedResponse
from pydantic_ai.models.wrapper import WrapperModel
from pydantic_ai.settings import ModelSettings
from pydantic_ai.tools import RunContext
from pydantic_ai.usage import RequestUsage

STRICT_TOOL_CALL_ID_PROVIDERS = frozenset({"anthropic", "anthropic_compatible", "bedrock"})
"""Providers whose API refuses a tool use id outside :data:`FITTING_ID`."""

FITTING_ID = re.compile(r"[a-zA-Z0-9_-]{1,64}")
_OUTSIDE = re.compile(r"[^a-zA-Z0-9_-]")
_DIGEST = 8
_PREFIX = 64 - 1 - _DIGEST


def _replacement(call_id: str, attempt: int) -> str:
    """A readable prefix of `call_id` and a digest of it, 64 characters at most."""
    digest = hashlib.sha256(f"{call_id}#{attempt}".encode()).hexdigest()[:_DIGEST]
    prefix = _OUTSIDE.sub("_", call_id)[:_PREFIX]
    return f"{prefix}_{digest}" if prefix else digest


def fitted_call_ids(messages: Sequence[ModelMessage]) -> dict[str, str]:
    """The replacement for each function tool call id in `messages` that does not fit.

    Ids are assigned in history order. A replacement never equals an id that fits or
    an earlier replacement; one that would is rehashed with a counter.
    """
    ids = [
        part.tool_call_id
        for message in messages
        for part in message.parts
        if isinstance(part, ToolCallPart | ToolReturnPart)
    ]
    taken = {call_id for call_id in ids if FITTING_ID.fullmatch(call_id)}
    replacements: dict[str, str] = {}
    for call_id in ids:
        if call_id in taken or call_id in replacements:
            continue
        attempt = 0
        candidate = _replacement(call_id, attempt)
        while candidate in taken:
            attempt += 1
            candidate = _replacement(call_id, attempt)
        replacements[call_id] = candidate
        taken.add(candidate)
    return replacements


def fit_tool_call_ids(messages: list[ModelMessage]) -> list[ModelMessage]:
    """`messages` with every function tool call id outside :data:`FITTING_ID` replaced.

    A call and its results, a retried one included, get the same replacement. Native tool parts
    keep theirs: the provider that ran them issued them. The input is not changed,
    and is returned as it is when every id already fits.
    """
    replacements = fitted_call_ids(messages)
    if not replacements:
        return messages

    def fitted[Part](part: Part) -> Part:
        if isinstance(part, ToolCallPart | ToolReturnPart) and (
            new := replacements.get(part.tool_call_id)
        ):
            return replace(part, tool_call_id=new)
        return part

    return [
        replace(message, parts=[fitted(part) for part in message.parts]) for message in messages
    ]


class StrictToolCallIdModel(WrapperModel):
    """Sends the wrapped model a history whose tool call ids its API accepts.

    Every path that sends the history is covered: a request, a stream, a token
    count and a native compaction.
    """

    async def request(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> ModelResponse:
        return await self.wrapped.request(
            fit_tool_call_ids(messages), model_settings, model_request_parameters
        )

    @asynccontextmanager
    async def request_stream(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
        run_context: RunContext[Any] | None = None,
    ) -> AsyncGenerator[StreamedResponse]:
        async with self.wrapped.request_stream(
            fit_tool_call_ids(messages), model_settings, model_request_parameters, run_context
        ) as stream:
            yield stream

    async def count_tokens(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> RequestUsage:
        return await self.wrapped.count_tokens(
            fit_tool_call_ids(messages), model_settings, model_request_parameters
        )

    async def compact_messages(
        self,
        request_context: ModelRequestContext,
        *,
        instructions: str | None = None,
    ) -> ModelResponse:
        fitted = replace(request_context, messages=fit_tool_call_ids(request_context.messages))
        return await self.wrapped.compact_messages(fitted, instructions=instructions)
