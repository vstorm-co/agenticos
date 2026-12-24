"""What a run is missing for this turn only, told to the model outside its system prompt.

A bound MCP server that misses its probe is back a turn later. Stated in the
instructions, that would change the system prompt twice, and a provider binds
both its prompt cache and the model's signed thinking to the prompt: Anthropic
refuses the replayed thinking with a 400. So the notice goes into the request's
messages, framed as the reminders are, and never into the history.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any

from pydantic_ai import RunContext
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import InstructionPart, ModelMessage, ModelRequest, UserPromptPart
from pydantic_ai.models import Model, ModelRequestContext

from app.agents.capabilities.system_reminders import wrap_reminder
from app.agents.instruction_authority import TURN_NOTICE, turn_notice
from app.agents.reattached_request import ReattachingModel


@dataclass
class TurnNotices(AbstractCapability[Any]):
    """Move every `turn_notice` part from the system prompt into the messages.

    The parts are `texts`, known when the run was assembled, and what a toolset
    adds when its server fails later. A realtime call runs no request hook, so it
    keeps them in its instructions, as a run does without `in_messages`.

    A notice stays where it was first stated for the rest of the run: following
    the tail, as a reminder does, would edit a message the model has already
    thought about.
    """

    texts: Sequence[str] = ()
    in_messages: bool = True
    _placed: dict[str, tuple[datetime | None, int]] = field(default_factory=dict, init=False)
    _stating: list[str] = field(default_factory=list, init=False)
    """The notices of the request being sent."""

    async def for_run(self, ctx: RunContext[Any]) -> TurnNotices:
        return replace(self)

    def get_instructions(self) -> list[InstructionPart]:
        return [turn_notice(text) for text in self.texts]

    async def before_model_request(
        self, ctx: RunContext[Any], request_context: ModelRequestContext
    ) -> ModelRequestContext:
        parameters = request_context.model_request_parameters
        parts = parameters.instruction_parts or []
        notices = [part.content for part in parts if part.name == TURN_NOTICE]
        self._stating = notices if self.in_messages else []
        if not self._stating:
            return request_context
        kept = [part for part in parts if part.name != TURN_NOTICE]
        # Rewritten as a new list, so nothing is added to the history.
        messages = list(request_context.messages)
        tail = messages[-1]
        # A suspended response is continued as it is; the next request states what is new.
        if isinstance(tail, ModelRequest):
            sent = {message.timestamp for message in messages if isinstance(message, ModelRequest)}
            for text in notices:
                if text not in self._placed or self._placed[text][0] not in sent:
                    self._placed[text] = (tail.timestamp, len(tail.parts))
            # What the run's manifest records as the prompt, which lowered blocks are not in.
            prompt = [p for p in kept if parameters.instruction_visibility_of(p) != "via_history"]
            messages[-1] = replace(tail, instructions=InstructionPart.join(prompt))
        return replace(
            request_context,
            messages=[self._stated(message, notices) for message in messages],
            model_request_parameters=replace(parameters, instruction_parts=kept),
        )

    def get_wrapper_model(self, model: Model) -> Model | None:
        return ReattachingModel(model, self._restated) if self._stating else None

    def _restated(self, messages: list[ModelMessage]) -> list[ModelMessage]:
        """`messages`, with every notice a compaction dropped stated in the last request."""
        tail = messages[-1]
        if not isinstance(tail, ModelRequest):
            return messages
        sent = [
            part.content
            for message in messages
            for part in message.parts
            if isinstance(part, UserPromptPart)
        ]
        parts = list(tail.parts)
        for text in self._stating:
            if (stated := wrap_reminder(text, "system-reminder")) not in sent:
                self._placed[text] = (tail.timestamp, len(parts))
                parts.append(UserPromptPart(stated))
        return [*messages[:-1], replace(tail, parts=parts)]

    def _stated(self, message: ModelMessage, notices: list[str]) -> ModelMessage:
        """`message` with the notices that were first stated in it."""
        if not isinstance(message, ModelRequest):
            return message
        parts = list(message.parts)
        for text in reversed(notices):
            placed = self._placed.get(text)
            if placed is not None and placed[0] == message.timestamp:
                parts.insert(placed[1], UserPromptPart(wrap_reminder(text, "system-reminder")))
        return replace(message, parts=parts) if len(parts) > len(message.parts) else message
