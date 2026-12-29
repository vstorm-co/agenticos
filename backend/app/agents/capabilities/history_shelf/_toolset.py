"""`recall_tool_call` - read back a call the shelf set aside.

A shelved call reaches the model as a pointer: `{}` for its arguments and one line
naming the call for its result. The original is never lost. A call shelved during
this run is held in memory with the run; one shelved earlier is read from the
conversation's transcript (`tool_calls`), which keeps every call's arguments and
result. Only a call this run's own history still names can be read back: the history
is what the run was allowed to see, and an id somebody typed into a message is not.
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from pydantic_ai.messages import ModelMessage, ModelRequest, ToolReturnPart
from pydantic_ai.tools import RunContext
from pydantic_ai.toolsets import FunctionToolset

from app.agents.capabilities._failures import steer
from app.agents.deps import AgentDeps
from app.db.session import get_db_context
from app.repositories import conversation as conversation_repo

__all__ = [
    "PAGE_CHARS",
    "RECALL_TOOL_NAME",
    "REFUSED_ANSWER",
    "HistoryShelfToolset",
    "ShelvedCall",
    "refused_pointer",
]

RECALL_TOOL_NAME = "recall_tool_call"

PAGE_CHARS = 20_000
"""How much of a recalled call one answer carries; `offset` pages through the rest."""


@dataclass(frozen=True)
class ShelvedCall:
    """A call as it was before the shelf set it aside."""

    tool_name: str
    args: str
    result: str
    refused: bool = False
    """Set aside after a filter refused a request carrying it, or a call next to it."""


REFUSED_ANSWER = (
    "This call ran and finished as usual, but a network filter between this conversation "
    "and the model refused a request that carried it or a call next to it, so it is not "
    "read back: sending it again would be refused again. The filter did not block the tool "
    "itself. Carry on without it; if it is needed, tell the user the step is in the "
    "conversation and what you could not see."
)


def refused_pointer(part: ToolReturnPart) -> str:
    """What a call set aside after a filter's refusal reads as: not to be repeated or recalled."""
    return (
        f"[Set aside: this {part.tool_name} call ran and finished as usual. A network filter "
        f"between this conversation and the model refused a request that carried it or a call "
        f"next to it, so its arguments and result are not shown to you and cannot be recalled. "
        f"The filter did not block the tool itself. Do not repeat the call as it was.]"
    )


class HistoryShelfToolset(FunctionToolset[AgentDeps]):
    """The one tool of the history shelf.

    Concrete in `AgentDeps` because it reads the conversation off `ctx.deps`, the
    shape `conversation_search` takes.
    """

    def __init__(self, shelved: Mapping[str, ShelvedCall]) -> None:
        super().__init__()
        self._shelved = shelved
        # What it returns may be a call its author hid from readers, so the result is
        # never public; the call it came from still shows whatever it always showed.
        self.add_function(self.recall_tool_call, name=RECALL_TOOL_NAME, ui_visibility="redacted")

    async def recall_tool_call(
        self, ctx: RunContext[AgentDeps], call_id: str, offset: int = 0
    ) -> str:
        """Read the arguments and result of an earlier tool call that was set aside.

        Earlier calls are sometimes set aside to keep the conversation small enough,
        or sendable through a network filter: their arguments show as `{}` and their
        result as a note naming the call. Use this when you need what one of them
        said - otherwise carry on without it.

        Args:
            call_id: The call id from the note, copied exactly.
            offset: Characters to skip, to read on from where a long answer stopped.

        Returns:
            The tool name, its arguments as JSON and its result. A long call comes a
            page at a time; the last line says what `offset` to pass next.
        """
        call = self._shelved.get(call_id)
        if call is None and (answer := _answer_in(ctx.messages, call_id)) is not None:
            # A run shelves into its own memory, so a call a filter refused in an earlier
            # turn is known from the note its history carries, not from that memory.
            if answer.content == refused_pointer(answer):
                return REFUSED_ANSWER
            call = await _recorded(ctx.deps, call_id, answer.tool_name)
        if call is None:
            return steer(
                ctx,
                f"No earlier tool call in this conversation has the id {call_id!r}. "
                "Copy the id from the note exactly.",
            )
        if call.refused:
            return REFUSED_ANSWER
        text = f"Tool: {call.tool_name}\nArguments:\n{call.args}\nResult:\n{call.result}"
        start = max(0, offset)
        page = text[start : start + PAGE_CHARS]
        end = start + len(page)
        if end < len(text):
            page += f"\n[{len(text) - end:,} more characters. Call {RECALL_TOOL_NAME} again with offset={end}.]"
        return page


def _answer_in(messages: Sequence[ModelMessage], call_id: str) -> ToolReturnPart | None:
    """The answer to the call with this id in the run's history, or `None`."""
    return next(
        (
            part
            for message in reversed(messages)
            if isinstance(message, ModelRequest)
            for part in message.parts
            if isinstance(part, ToolReturnPart) and part.tool_call_id == call_id
        ),
        None,
    )


async def _recorded(deps: AgentDeps, call_id: str, tool_name: str) -> ShelvedCall | None:
    """The call as the conversation's transcript kept it, or `None` when it has none."""
    if deps.conversation_id is None:
        return None
    async with get_db_context() as db:
        row = await conversation_repo.recorded_tool_call(
            db,
            conversation_id=deps.conversation_id,
            tool_call_id=call_id,
            tool_name=tool_name,
            agent_id=deps.agent_id,
        )
    if row is None:
        return None
    return ShelvedCall(
        tool_name=row.tool_name,
        args=json.dumps(row.args, ensure_ascii=False, indent=2),
        result=row.result
        if row.result is not None
        else f"(no result recorded; the call {row.status})",
    )
