"""Which of a model request's streamed responses is still the one being shown.

One request step can stream more than one response. A capability that retries or
falls back attempts the model again, and a hook can stop a response and stream
its own in its place. Every model-stream event names the response it came from
(`ModelResponseOrigin`), and a later attempt at the same step supersedes an
earlier one: whatever the earlier one streamed is no longer the answer. Its
events can keep arriving after the replacement started, so each one is checked,
not only the first of an attempt.
"""

from typing import Literal

from pydantic_ai.messages import ModelResponseOrigin

type Admission = Literal["keep", "replaced", "drop"]
"""What to do with one event: show it, show it after discarding the superseded
response, or discard it because its response was superseded."""


class ResponseOrigins:
    """The response a request node's stream is currently showing.

    One per request node: an origin is scoped to its run and request step, and a
    node streams exactly one step.
    """

    def __init__(self) -> None:
        self._current: ModelResponseOrigin | None = None

    def admit(self, event: object) -> Admission:
        """Classify an event by the origin it carries.

        An event without one - from outside an agent run's model stream, or not a
        model-stream event at all - has no attempt to compare and is always shown.
        """
        origin = getattr(event, "origin", None)
        if not isinstance(origin, ModelResponseOrigin):
            return "keep"
        current = self._current
        if current is None:
            self._current = origin
            return "keep"
        if origin.supersedes(current):
            self._current = origin
            return "replaced"
        if current.supersedes(origin):
            return "drop"
        return "keep"
