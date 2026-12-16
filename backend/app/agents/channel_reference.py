"""Request-only reference parts kept out of retained run snapshots."""

from collections.abc import Sequence
from dataclasses import dataclass, replace

from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelRequestPart,
    SystemPromptPart,
    TextContent,
    UserPromptPart,
)

CHANNEL_CONTEXT_BLOCK = "channel-context"
"""The block a channel's details and members are stated in, below operator authority."""


@dataclass
class ChannelReferencePart(UserPromptPart):
    """Platform reference data for model dispatch, not a stored user message."""


def recorded_channel_messages(messages: list[ModelMessage]) -> list[ModelMessage]:
    """Retain the original message parts, omitting personal channel references.

    The channel context block goes with them: a model request states it as a note
    naming the block followed by its body, and both are left out.
    """
    recorded: list[ModelMessage] = []
    for message in messages:
        if isinstance(message, ModelRequest):
            parts = _kept(message.parts)
            if len(parts) != len(message.parts):
                recorded.append(replace(message, parts=parts))
                continue
        recorded.append(message)
    return recorded


def _kept(parts: Sequence[ModelRequestPart]) -> list[ModelRequestPart]:
    kept: list[ModelRequestPart] = []
    index = 0
    while index < len(parts):
        part = parts[index]
        if _opens_channel_block(part, parts[index + 1] if index + 1 < len(parts) else None):
            index += 2
            continue
        if not isinstance(part, ChannelReferencePart):
            kept.append(part)
        index += 1
    return kept


def _opens_channel_block(part: ModelRequestPart, following: ModelRequestPart | None) -> bool:
    """Whether `part` is the channel block's note and `following` the framed body it introduces.

    Only the pair is the block: a person's message may name the block, and is kept.
    """
    return (
        isinstance(part, UserPromptPart | SystemPromptPart)
        and isinstance(following, UserPromptPart)
        and (isinstance(part, SystemPromptPart) or _text(part).startswith("<system>"))
        and f"`{CHANNEL_CONTEXT_BLOCK}`" in _text(part)
        and _text(following).startswith("<capability_instructions>")
    )


def _text(part: UserPromptPart | SystemPromptPart) -> str:
    content = part.content
    if isinstance(content, str):
        return content
    return "".join(
        item if isinstance(item, str) else item.content
        for item in content
        if isinstance(item, str | TextContent)
    )
