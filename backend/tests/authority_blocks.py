"""What a model was sent below operator authority, read back from the messages it received.

Pydantic AI renders a lowered block as its text in a
`<pyai:data kind="pydantic_ai.capability_instructions">` frame on the user channel, after a note in the system voice saying whose it is. A
`FunctionModel` has no inline system prompts, so the note arrives as user text
marked `<system>`; other notes, such as one pointing out text that resembles the
frame, can sit between the two.
"""

from dataclasses import dataclass
from typing import Literal

from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    SystemPromptPart,
    TextContent,
    UserPromptPart,
)

_OPEN = '<pyai:data kind="pydantic_ai.capability_instructions"'
_CLOSE = "</pyai:data>"
_ATTRIBUTION = f"The accompanying {_OPEN}"


@dataclass(frozen=True)
class SentBlock:
    """One lowered block as the model received it."""

    authority: Literal["user", "none"]
    note: str
    text: str


def _text(part: UserPromptPart | SystemPromptPart) -> str:
    content = part.content
    if isinstance(content, str):
        return content
    return "".join(
        item if isinstance(item, str) else item.content
        for item in content
        if isinstance(item, str | TextContent)
    )


def _parts(messages: list[ModelMessage]) -> list[UserPromptPart | SystemPromptPart]:
    return [
        part
        for message in messages
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, UserPromptPart | SystemPromptPart)
    ]


def _is_note(part: UserPromptPart | SystemPromptPart) -> bool:
    return isinstance(part, SystemPromptPart) or _text(part).startswith("<system>")


def sent_blocks(messages: list[ModelMessage]) -> list[SentBlock]:
    """Every block below operator authority in `messages`, in order, with its attribution."""
    blocks: list[SentBlock] = []
    note = ""
    for part in _parts(messages):
        text = _text(part)
        if _is_note(part):
            if _ATTRIBUTION in text:
                note = text
        elif isinstance(part, UserPromptPart) and text.startswith(_OPEN):
            assert note, "a block was sent with no note saying whose it is"
            body = text.partition(">")[2].removesuffix(_CLOSE).strip()
            authority: Literal["user", "none"] = "user" if "is from the user" in note else "none"
            blocks.append(SentBlock(authority=authority, note=note, text=body))
            note = ""
    return blocks


def is_framework_text(text: str) -> bool:
    """Whether user-channel `text` is the application's note or a lowered block, not a prompt."""
    return text.startswith(("<system>", _OPEN))


def user_texts(messages: list[ModelMessage]) -> list[str]:
    """The text of every part sent on the user channel, notes and blocks included."""
    return [_text(part) for part in _parts(messages) if isinstance(part, UserPromptPart)]


def notes(messages: list[ModelMessage]) -> list[str]:
    """Every note the application sent in the system voice inside the conversation."""
    return [_text(part) for part in _parts(messages) if _is_note(part)]


def typed_prompts(messages: list[ModelMessage]) -> list[str]:
    """What the person typed: the user text that is neither a note nor a block."""
    return [
        _text(part)
        for part in _parts(messages)
        if isinstance(part, UserPromptPart) and not is_framework_text(_text(part))
    ]
