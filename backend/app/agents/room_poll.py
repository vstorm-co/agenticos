"""An agent asking a room to vote.

People in a room settle small questions by voting, and an agent asked to help them
decide can put the choices to them itself. Added to a room's turns by the surface,
for the reason `pass_turn` is: nowhere else is there a room to ask.

The call only records the poll. The chat session hangs it on the agent's answer once
that is saved, so a poll is always read under the words that explain it, and an
answer that never came asks nobody.
"""

from dataclasses import dataclass, field

from pydantic import ValidationError
from pydantic_ai import ModelRetry, Tool
from pydantic_ai.toolsets import FunctionToolset

from app.agents.deps import AgentDeps
from app.schemas.room_activity import RoomPollCreate

START_POLL = "start_poll"
"""The tool's name, held off every capability's and MCP server's."""


@dataclass
class RoomPollTool:
    """`start_poll`, for one turn of one agent in a room."""

    asked: RoomPollCreate | None = field(default=None, init=False)

    def toolset(self) -> FunctionToolset[AgentDeps]:
        return FunctionToolset([Tool(self._start, name=START_POLL)])

    async def _start(self, question: str, options: list[str], multiple: bool = False) -> str:
        """Put a question to everybody in this room as a poll under your answer.

        Use it when people here have to choose between a few clear answers, or ask
        you to run a vote. Never to approve an action of yours: a vote approves
        nothing. One poll per answer. You do not see the votes as they come in.

        Args:
            question: The question, in one sentence.
            options: Two to ten short answers to choose from.
            multiple: Whether one person may choose several.
        """
        if self.asked is not None:
            return "This answer already carries a poll. Finish your answer."
        try:
            self.asked = RoomPollCreate(question=question, options=options, multiple=multiple)
        except ValidationError as error:
            raise ModelRetry(
                "A poll needs a question of at most 300 characters and two to ten different "
                "answers of at most 200 characters each."
            ) from error
        return "The poll appears under your answer. Do not repeat its answers in your text."
