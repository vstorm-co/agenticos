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
    body_follows = False
    for part in parts:
        if body_follows:
            body_follows = False
            continue
        if isinstance(part, ChannelReferencePart):
            continue
        if isinstance(part, UserPromptPart | SystemPromptPart) and (
            f"`{CHANNEL_CONTEXT_BLOCK}`" in _text(part)
        ):
            body_follows = True
            continue
        kept.append(part)
    return kept


def _text(part: UserPromptPart | SystemPromptPart) -> str:
    content = part.content
    if isinstance(content, str):
        return content
    return "".join(
        item if isinstance(item, str) else item.content
        for item in content
        if isinstance(item, str | TextContent)
    )
