"""Which voice each source of a run's instructions reaches the model in.

The agent's published instructions, the exposure prompt and the platform's own
text are the operator speaking, and reach the model as the system prompt. Text
somebody else wrote reaches it below that, through Pydantic AI's
`with_authority`, so it can inform or ask but never outrank the agent's own
instructions:

- `user`: what a member or the person attached for the agent to follow - project
  instructions, skills, context files, the person's own briefing, their local
  instruction files, and the brief a parent model wrote for a dynamic specialist.
  The model reads it as the user's request.
- `none`: text from a third party - an MCP server's instructions, the list of
  delegates other publishers described, a channel's details and members, and the
  names and labels members gave their connected accounts. The model reads it as
  information.

A lowered block is recorded in the run's history as an `InstructionDeltaPart`
carrying its level, so a resumed or compacted run states it again at that level
and never at a higher one. A realtime voice session has no channel for lowered
blocks yet (pydantic/pydantic-ai#14458). A call keeps the members' text and the
account labels in its instructions, which it needs to do its work, and leaves an
MCP server's instructions out.
"""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, replace
from typing import Any, Literal, Protocol, runtime_checkable

from pydantic_ai import Authority, RunContext
from pydantic_ai.capabilities import AbstractCapability, WrapperCapability
from pydantic_ai.messages import InstructionPart

STANDING_TEXTS_RESOURCE = "standing_texts"
"""The run's `StandingText`s, from the runner; a delegate is never handed its parent's."""

TURN_NOTICES_RESOURCE = "turn_notices"
"""What this turn is missing, from the runner; a delegate is never handed its parent's."""

TURN_NOTICE = "turn-notice"
"""The instruction part name `TurnNotices` moves out of the system prompt."""


def turn_notice(text: str) -> InstructionPart:
    """Platform text true of this turn only, which must not change the system prompt."""
    return InstructionPart(text, name=TURN_NOTICE, dynamic=True)


InstructionSourceKind = Literal[
    "project",
    "person",
    "local_instructions",
    "skills",
    "skill_catalog",
    "context_files",
    "mcp_server",
    "delegates",
    "channel_context",
    "account_labels",
    "integration_accounts",
    "specialist_instructions",
]

type StandingSource = Literal[
    "project",
    "person",
    "local_instructions",
    "channel_context",
    "account_labels",
    "specialist_instructions",
]

_LEVELS: dict[StandingSource, Authority] = {
    "project": "user",
    "person": "user",
    "local_instructions": "user",
    "channel_context": "none",
    "account_labels": "none",
    "specialist_instructions": "user",
}


@dataclass(frozen=True)
class StandingText:
    """Text the runner attaches to a run that its agent's publisher did not write.

    Attributes:
        source: What the text is; also the id of the block it is stated as.
        text: The text itself, as the model will read it.
    """

    source: StandingSource
    text: str

    @property
    def authority(self) -> Authority:
        """The level this source is sent at."""
        return _LEVELS[self.source]


@dataclass(frozen=True)
class InstructionSource:
    """A source that reached the model below operator authority, for the run's record.

    Attributes:
        kind: What the source is.
        authority: The level it was sent at.
        name: Which one, where there can be several of a kind: the MCP server's
            name, or the product an integration's accounts belong to.
    """

    kind: InstructionSourceKind
    authority: Authority
    name: str | None = None

    def as_record(self) -> dict[str, str]:
        record = {"kind": self.kind, "authority": self.authority}
        if self.name is not None:
            record["name"] = self.name
        return record


type InstructionText = str | Callable[[RunContext[Any]], Awaitable[str | None]] | None


@dataclass
class LoweredText(AbstractCapability[Any]):
    """Instructions stated as one block of their own, named by the capability's `id`.

    Lowered with `with_authority`; left at operator only for a realtime call,
    which has no channel for lowered blocks.
    """

    text: InstructionText = None

    def get_instructions(self) -> InstructionText:
        return self.text


def lowered_text(
    block: str, text: InstructionText, authority: Authority
) -> AbstractCapability[Any]:
    """`text` stated as the block `block`, at `authority`."""
    return LoweredText(text=text, id=block).with_authority(authority)


@dataclass(frozen=True)
class Lowered:
    """What a capability becomes once its text from other authors is lowered.

    Attributes:
        capabilities: The capabilities that take its place, in order.
        sources: The sources that now reach the model below operator authority.
    """

    capabilities: tuple[AbstractCapability[Any], ...]
    sources: tuple[InstructionSource, ...]


@runtime_checkable
class LowersAuthority(Protocol):
    """A capability that carries text its agent's publisher did not write."""

    def lowered(self) -> Lowered:
        """This capability with that text below operator authority."""


def by_authority(
    capabilities: Sequence[AbstractCapability[Any]],
    texts: Sequence[StandingText],
    *,
    realtime: bool,
) -> tuple[list[AbstractCapability[Any]], list[InstructionSource]]:
    """`capabilities` with every source below operator lowered, and the runner's texts added.

    A realtime call keeps every capability as it is and gets the texts as the
    operator's, because a session would otherwise receive none of them.
    """
    if realtime:
        return [
            *capabilities,
            *(LoweredText(text=text.text, id=_block(text)) for text in texts),
        ], []
    kept: list[AbstractCapability[Any]] = []
    sources: list[InstructionSource] = []
    for capability in capabilities:
        lowered = _lowered(capability)
        if lowered is None:
            kept.append(capability)
        else:
            kept += lowered.capabilities
            sources += lowered.sources
    kept += [lowered_text(_block(text), text.text, text.authority) for text in texts]
    sources += [InstructionSource(text.source, text.authority) for text in texts]
    return kept, sources


def _lowered(capability: AbstractCapability[Any]) -> Lowered | None:
    """`capability` lowered, seeing through the wrappers a binding puts around one."""
    if isinstance(capability, LowersAuthority):
        return capability.lowered()
    if isinstance(capability, WrapperCapability):
        inner = _lowered(capability.wrapped)
        if inner is not None:
            first, *rest = inner.capabilities
            return Lowered((replace(capability, wrapped=first), *rest), inner.sources)
    return None


def _block(text: StandingText) -> str:
    return text.source.replace("_", "-")
