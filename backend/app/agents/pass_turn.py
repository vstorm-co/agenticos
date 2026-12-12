"""Passing the turn to another agent taking part in a chat.

Several agents may answer in one console chat: the person brings one in with
`@`, and from then on it takes part. An agent that sees part of a request is
better answered by one of the others can say so with `pass_turn`, and that agent
answers next, in the same chat, reading everything said so far.

Not a registry capability, for the reason `request_computer_access` is not: it
belongs to the surface. Only the console chat runs one agent after another in a
thread; every other surface has a single agent answering.

The call is visible - it is a tool call on the transcript like any other - and
it only records who answers next. The chat session runs that turn once this one
has ended, as the person's own, and stops after a few hand-overs per message.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from uuid import UUID

from pydantic_ai import ModelRetry, Tool
from pydantic_ai.toolsets import FunctionToolset

from app.agents.deps import AgentDeps

PASS_TURN = "pass_turn"
"""The tool's name, held off every capability's and MCP server's."""

MAX_HANDOVERS = 3
"""How many turns may follow one person's message: hand-overs and the other agents
it names. Bounds what one message can spend on agents answering each other."""


@dataclass(frozen=True)
class Participant:
    """Another agent taking part in the chat, as the passing agent is told about it."""

    agent_id: UUID
    name: str
    slug: str
    description: str | None = None


@dataclass(frozen=True)
class Handover:
    """Who answers next, and what the agent before it asked of them."""

    to: Participant
    note: str = ""
    from_agent_id: UUID | None = None
    """The agent that passed the turn; `None` when the person named several agents."""
    from_name: str | None = None


@dataclass
class PassTurn:
    """`pass_turn`, for one turn of one agent in a chat others take part in."""

    participants: Sequence[Participant]
    speaker_id: UUID
    speaker_name: str
    passed: Handover | None = field(default=None, init=False)

    def toolset(self) -> FunctionToolset[AgentDeps]:
        """The one tool, described with who it may pass to."""
        listing = "\n".join(
            f"- {one.name} (@{one.slug})" + (f": {one.description}" if one.description else "")
            for one in self.participants
        )
        description = (
            "Pass the turn to another agent taking part in this chat, so it answers next "
            "in this same chat and reads everything said so far. Use it when the person's "
            "request, or a part of it, belongs to one of them; never to dodge work you can "
            "do. You can pass only to:\n"
            f"{listing}\n"
            "After calling it, end your turn with at most one short line saying who takes "
            "over. Do not answer for them."
        )
        return FunctionToolset([Tool(self._pass, name=PASS_TURN, description=description)])

    async def _pass(self, to: str, note: str) -> str:
        """Record who answers next.

        Args:
            to: The agent's name or handle, from the list.
            note: What you want them to do, in a sentence or two.
        """
        if self.passed is not None:
            return f"You already passed the turn to {self.passed.to.name}. End your turn now."
        wanted = to.strip().removeprefix("@").casefold()
        chosen = next(
            (
                one
                for one in self.participants
                if wanted in (one.name.casefold(), one.slug.casefold())
            ),
            None,
        )
        if chosen is None:
            names = ", ".join(one.name for one in self.participants)
            raise ModelRetry(f"No agent called {to!r} takes part in this chat. Pass to: {names}.")
        self.passed = Handover(
            to=chosen, note=note.strip(), from_agent_id=self.speaker_id, from_name=self.speaker_name
        )
        return (
            f"{chosen.name} answers next. End your turn now with at most one short line; "
            "do not answer for them."
        )
