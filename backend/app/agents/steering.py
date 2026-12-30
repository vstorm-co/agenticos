"""What a person adds to a task while the agent is still working on it (#2087).

A correction sent mid-run - "use the EU numbers" - used to wait for the turn to
end, by which time the agent had finished the wrong thing. The surface puts it in
the run's `SteeringInbox` instead, and `Steering` hands whatever has arrived to
the model at its next request, as the person's own words delivered with that
request. The agent adjusts course without starting over, and the transcript says
where the correction arrived.

A message that arrives after the agent's last request has nothing left to steer.
It stays unapplied, and the surface sends it as an ordinary message once the turn
is over rather than losing it.
"""

from collections.abc import Awaitable, Callable, Generator
from contextlib import AbstractAsyncContextManager, contextmanager, nullcontext
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import ModelRequest, ToolCallPart
from pydantic_ai.tools import RunContext

if TYPE_CHECKING:
    from pydantic_ai.models import ModelRequestContext
    from pydantic_ai_harness.guardrails import GuardrailResult

    from app.agents.deps import AgentDeps
    from app.schemas.conversation import ChatPerson

__all__ = [
    "STEER_PREFIX",
    "Steer",
    "Steering",
    "SteeringInbox",
    "from_the_room",
    "screen_steer",
]

STEER_PREFIX = "[Added by the person while you were working - take it into account from here]"


class ChannelTurnStopped(Exception):
    """End a queued turn without another paid model request."""

    def __init__(self, reason: Literal["sender", "lease_lost"] = "sender") -> None:
        self.reason = reason
        super().__init__(
            "Stopped by the sender in the channel."
            if reason == "sender"
            else "The channel worker lost its execution lease; inspect existing actions before asking again."
        )


@dataclass
class Steer:
    """One message, and whether a model request has carried it yet."""

    text: str
    by: ChatPerson | None = None
    """Who wrote it, where that is not the person whose turn it is."""
    source_id: str | None = None
    """The chat app's own id for the message, where it came from one."""
    applied: bool = False


@dataclass
class SteeringInbox:
    """The messages a person sent to the run they are watching.

    `on_applied` is told each one as it reaches the model, with who wrote it, so
    the surface can show it in place in the turn.
    """

    on_applied: Callable[[str, ChatPerson | None], Awaitable[None]] | None = None
    poll: Callable[[AgentDeps], AbstractAsyncContextManager[list[str]]] | None = None
    """A durable source may settle its receipts on successful exit after screening.
    The context ends before the model call, so it never holds a lock across it."""
    screen: Callable[[str], GuardrailResult] | None = None
    """The agent's input guardrail, set by the runner: a steer reaches the model
    from the second request on, past where the harness's input edge looks, so it
    is screened here - redacted, or the run refused - before it is appended."""
    transcript: dict[str | None, list[str]] | None = None
    """Screened corrections by preceding tool call for a non-streaming transcript."""
    delivered: list[str] = field(default_factory=list)
    """Every correction a model request has carried, as screened - the person's words."""
    _steers: list[Steer] = field(default_factory=list)

    _listeners: list[tuple[str, SteeringInbox]] = field(default_factory=list, repr=False)

    @contextmanager
    def listen(self, session: str) -> Generator[SteeringInbox]:
        """Give a coding session its own cursor over targeted corrections.

        `[session:api] ...` targets sessions named api. With a single active
        session, an unaddressed correction reaches it as before. With several,
        unaddressed corrections stay with the parent rather than changing the
        wrong task. The parent records the correction once when it continues.
        """
        child = SteeringInbox(screen=self.screen)
        for text in self.unapplied():
            target, words = _session_correction(text)
            if target == session or (target is None and not self._listeners):
                child.add(words)
        listener = (session, child)
        self._listeners.append(listener)
        try:
            yield child
        finally:
            self._listeners = [entry for entry in self._listeners if entry is not listener]

    def add(
        self, text: str, *, by: ChatPerson | None = None, source_id: str | None = None
    ) -> Steer:
        steer = Steer(text=text, by=by, source_id=source_id)
        self._steers.append(steer)
        target, words = _session_correction(text)
        for session, listener in self._listeners:
            if target == session or (target is None and len(self._listeners) == 1):
                listener.add(words)
        return steer

    def take(self) -> list[Steer]:
        """Everything not yet handed to the model, marked as handed now."""
        waiting = [steer for steer in self._steers if not steer.applied]
        for steer in waiting:
            steer.applied = True
        return waiting

    def applied_sources(self) -> list[str]:
        """The chat app's ids of the messages a model request has carried."""
        return [steer.source_id for steer in self._steers if steer.applied and steer.source_id]

    def unapplied(self) -> list[str]:
        """What arrived too late for any request - to be sent as a message of its own."""
        return [steer.text for steer in self._steers if not steer.applied]


def from_the_room(name: str, text: str) -> str:
    """What another person in the room added, as the model reads it."""
    return f"{name} (also in this room): {text}"


def _session_correction(text: str) -> tuple[str | None, str]:
    """An explicit session address, or unaddressed text for the parent."""
    if text.startswith("[session:"):
        address, separator, words = text.partition("]")
        if separator and words.strip():
            return address.removeprefix("[session:"), words.lstrip()
    return None, text


class Steering(AbstractCapability["AgentDeps"]):
    """Hands the person's mid-run messages to the model at its next request.

    On every agent, like the budget, and a no-op without an inbox - which is every
    surface but the ones somebody is watching. Enqueued from this hook, Pydantic AI
    delivers it with the request being prepared and appends it to the run's
    history as a request of its own, so later requests and the transcript keep it
    and a history the run was given is never rewritten.
    """

    async def before_model_request(
        self,
        ctx: RunContext[AgentDeps],
        request_context: ModelRequestContext,
    ) -> ModelRequestContext:
        inbox = ctx.deps.steering
        if inbox is None:
            return request_context
        messages = request_context.messages
        # Only onto a real request: a provider-resume tail is a suspended
        # response echoed back verbatim, and nothing may be added to it.
        if not messages or not isinstance(messages[-1], ModelRequest):
            return request_context
        async with inbox.poll(ctx.deps) if inbox.poll is not None else nullcontext([]) as polled:
            for text in polled:
                inbox.add(text)
            steers = inbox.take()
            if not steers:
                return request_context
            # Screened once, and the screened words are what the transcript keeps
            # too: a redacted secret must not come back in the next turn's history.
            said = [screen_steer(inbox, steer.text) for steer in steers]
            inbox.delivered.extend(said)
            if inbox.on_applied is not None:
                for steer, text in zip(steers, said, strict=True):
                    await inbox.on_applied(text, steer.by)
        if inbox.transcript is not None:
            after = next(
                (
                    part.tool_call_id
                    for message in reversed(ctx.messages)
                    for part in reversed(message.parts)
                    if isinstance(part, ToolCallPart)
                ),
                None,
            )
            inbox.transcript.setdefault(after, []).extend(said)
        ctx.enqueue("\n\n".join([STEER_PREFIX, *said]))
        return request_context


def screen_steer(inbox: SteeringInbox, text: str) -> str:
    """The steer as the input guardrail leaves it; a blocked one raises, ending the run."""
    if inbox.screen is None:
        return text
    verdict = inbox.screen(text)
    return str(verdict.replacement) if verdict.action == "replace" else text
