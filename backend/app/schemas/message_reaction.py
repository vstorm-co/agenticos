"""Emoji reactions on chat messages."""

from typing import Final

from pydantic import Field

from app.schemas.base import BaseSchema

REACTION_EMOJI: Final = (
    "👍", "❤️", "😂", "🎉", "😮", "👎",
    "🙏", "👀", "✅", "🔥", "💯", "🤔",
    "😕", "😢", "🙌", "👏", "🚀", "💡",
    "⭐", "😅", "🤝", "👌", "❓", "❗",
)  # fmt: skip
"""What a message can be reacted with: the first six are the quick row, the
rest the picker. A closed set, so a reaction is never a place to write text."""

PEOPLE_SHOWN: Final = 10
"""How many reactors a group names; the count says how many there are."""


class ReactionGroup(BaseSchema):
    """One emoji on one message, as the reader sees it."""

    emoji: str
    count: int = Field(ge=1)
    mine: bool = Field(description="Whether the reader is one of those who put it there")
    people: list[str] = Field(
        default_factory=list,
        description=(
            f"The names of the first {PEOPLE_SHOWN} who reacted, the reader included. In a run's "
            "transcript, a reader without `members:view` gets their own name alone"
        ),
    )


class ReactionGroupList(BaseSchema):
    """A message's reactions after a change, in the order they first appeared."""

    items: list[ReactionGroup]
