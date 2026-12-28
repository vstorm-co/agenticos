"""Request-only reference parts kept out of retained run snapshots."""

from collections.abc import Sequence
from dataclasses import dataclass, replace

from pydantic_ai.messages import (
    CapabilityInstructionSource,
    InstructionDeltaPart,
    ModelMessage,
    ModelRequest,
    ModelRequestPart,
    UserPromptPart,
)

CHANNEL_CONTEXT_BLOCK = "channel-context"
"""The block a channel's details and members are stated in, below operator authority."""


@dataclass
class ChannelReferencePart(UserPromptPart):
    """Platform reference data for model dispatch, not a stored user message."""


def is_channel_context(part: ModelRequestPart) -> bool:
    """Whether `part` states the channel context block, as its instruction delta."""
    if not isinstance(part, InstructionDeltaPart) or part.id is None:
        return False
    source = part.id.source
    return isinstance(source, CapabilityInstructionSource) and source.id == CHANNEL_CONTEXT_BLOCK


def without_channel_context(messages: list[ModelMessage]) -> list[ModelMessage]:
    """`messages` with the channel context block's deltas taken out, or `messages` itself."""
    if not any(
        isinstance(message, ModelRequest) and any(map(is_channel_context, message.parts))
        for message in messages
    ):
        return messages
    return [
        replace(message, parts=[part for part in message.parts if not is_channel_context(part)])
        if isinstance(message, ModelRequest)
        else message
        for message in messages
    ]


def rendered_only_in(
    rendered: list[ModelMessage], without: list[ModelMessage]
) -> list[ModelRequestPart]:
    """The request parts `rendered` has beyond `without`: what one left-out block rendered as.

    Both are one history prepared for the model, with and without the block, so the
    block's note and body are the parts no counterpart matches. Parts are matched by
    value, so a copy the agent makes before the request is still recognised.
    """
    unmatched = [part for message in without for part in _request_parts(message)]
    extra: list[ModelRequestPart] = []
    for part in (part for message in rendered for part in _request_parts(message)):
        index = next((i for i, other in enumerate(unmatched) if other == part), None)
        if index is None:
            extra.append(part)
        else:
            del unmatched[index]
    return extra


def recorded_channel_messages(
    messages: list[ModelMessage], withheld: Sequence[ModelRequestPart] = ()
) -> list[ModelMessage]:
    """Retain the original message parts, omitting personal channel references.

    `withheld` is what the channel context block rendered as in this request, from
    `rendered_only_in`; those parts, and the block's own deltas in a history sent
    unprepared, are left out too.
    """
    pending = list(withheld)
    recorded: list[ModelMessage] = []
    for message in messages:
        if isinstance(message, ModelRequest):
            parts = [part for part in message.parts if not _left_out(part, pending)]
            if len(parts) != len(message.parts):
                recorded.append(replace(message, parts=parts))
                continue
        recorded.append(message)
    return recorded


def _left_out(part: ModelRequestPart, pending: list[ModelRequestPart]) -> bool:
    if isinstance(part, ChannelReferencePart) or is_channel_context(part):
        return True
    index = next((i for i, other in enumerate(pending) if other == part), None)
    if index is None:
        return False
    del pending[index]
    return True


def _request_parts(message: ModelMessage) -> Sequence[ModelRequestPart]:
    return message.parts if isinstance(message, ModelRequest) else ()
