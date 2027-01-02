"""Telling an agent what time it is."""

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic_ai import RunContext
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import (
    CompactionSurvival,
    DataCapabilityPart,
    InstructionPart,
    ModelMessage,
    ModelRequest,
    OperatorSource,
)
from pydantic_ai.models import ModelRequestContext
from pydantic_ai.tools import AgentDepsT

# Weekday, date, time, offset and zone name, in an unambiguous order. ISO-8601 rather
# than prose because a model asked to compute "14 days from now" does
# noticeably better arithmetic on 2026-07-27 than on "27 July 2026".
_FORMAT = "%A, %Y-%m-%d %H:%M:%S %z (%Z)"

_RUNS_REMEMBERED = 64

CLOCK_INSTRUCTION = "now"
"""The instruction part name `Clock` moves out of the system prompt on a text run."""


@dataclass(repr=False, kw_only=True)
class ClockPart(
    DataCapabilityPart[str],
    namespace="agenticos",
    tag="clock",
    note="The accompanying {frame} gives the platform's current date and time for this turn.",
    compaction_survival=CompactionSurvival(keep_latest_by=()),
):
    """Platform time kept with the turn that first received it."""


@dataclass
class Clock(AbstractCapability[AgentDepsT]):
    """Puts the current time in the agent's instructions.

    This was a tool, and a tool is the wrong shape for it. The current time is
    not something an agent should have to *decide* to look up - it is context,
    and a model that has to choose to ask usually does not: it answers from
    whatever date its training left it with, confidently and wrongly. A tool
    call also spends a whole extra round trip retrieving one line the server
    already knew before the run started.

    So it goes in the instructions, resolved per run rather than once at build
    time. A conversation open for an hour would otherwise keep repeating the
    minute it started with, which is the same bug wearing a smaller hat.

    Per run, not per request: a line that changed every second would rewrite
    the request on every step. Frozen for the run, every request after the
    first sees the same time. The next message in the conversation is a new
    run and reads the time again.

    On a text run the line is moved out of the system prompt and into that
    turn's message, then kept there. The system prompt heads the provider's
    prompt cache, so a new second on the next turn would otherwise rewrite the
    cached conversation. A realtime call runs no request hook, so it keeps the
    line in its instructions.

    Timezone is configuration because "today" is not a UTC question. For a team
    in Warsaw a run at 00:30 CEST is still the previous day in UTC, and an
    agent quietly reporting yesterday's date is wrong in a way nobody catches
    until it schedules something.
    """

    timezone: str = "UTC"
    """IANA zone the agent should think in, for example `Europe/Warsaw`."""

    _zone: ZoneInfo = field(init=False, repr=False, compare=False)
    _lines: dict[str, str] = field(init=False, repr=False, compare=False, default_factory=dict)

    def __post_init__(self) -> None:
        # Resolved here rather than per request, so a bad zone fails while
        # somebody is looking at the Builder instead of mid-run in front of a
        # user. Configuration arrives from JSON, so the annotation guarantees
        # nothing on its own.
        try:
            self._zone = ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"Unknown timezone: {self.timezone!r}") from exc

    def now(self) -> datetime:
        """The current time in the configured zone."""
        return datetime.now(UTC).astimezone(self._zone)

    def get_instructions(self) -> Callable[[RunContext[AgentDepsT]], InstructionPart]:
        """A callable, not a string - so each run gets the time it started at."""
        return self._part

    def _part(self, ctx: RunContext[AgentDepsT]) -> InstructionPart:
        return InstructionPart(self._line(ctx), name=CLOCK_INSTRUCTION, dynamic=True)

    async def before_model_request(
        self, ctx: RunContext[AgentDepsT], request_context: ModelRequestContext
    ) -> ModelRequestContext:
        parameters = request_context.model_request_parameters
        parts = parameters.instruction_parts or []
        clock_parts = [part for part in parts if part.name == CLOCK_INSTRUCTION]
        if not clock_parts:
            return request_context
        line = clock_parts[-1].content
        kept = [part for part in parts if part.name != CLOCK_INSTRUCTION]
        history_tail = ctx.messages[-1] if ctx.messages else None
        messages = list(request_context.messages)
        tail = messages[-1]
        if isinstance(tail, ModelRequest):
            self._state(messages, tail, line, history_tail)
            prompt = [
                part for part in kept if parameters.instruction_visibility_of(part) != "via_history"
            ]
            messages[-1] = replace(tail, instructions=InstructionPart.join(prompt))
        return replace(
            request_context,
            messages=messages,
            model_request_parameters=replace(parameters, instruction_parts=kept),
        )

    def _state(
        self,
        messages: list[ModelMessage],
        tail: ModelRequest,
        line: str,
        history_tail: ModelMessage | None,
    ) -> None:
        """Keep the time on the request that first carried it, or add it to the tail."""
        if _contains(messages, line):
            return
        part = ClockPart(content=line, source=OperatorSource())
        tail.parts = [*tail.parts, part]
        # TurnNotices copies the request to keep its notice out of history.
        # Keep the clock line on the corresponding saved request as well.
        if (
            isinstance(history_tail, ModelRequest)
            and history_tail is not tail
            and history_tail.timestamp == tail.timestamp
            and not _contains([history_tail], line)
        ):
            history_tail.parts = [*history_tail.parts, part]

    def _line(self, ctx: RunContext[AgentDepsT]) -> str:
        # A platform run carries its start on its deps, read from its row. A run
        # that parks on an approval or a question is rebuilt on resume, possibly
        # in another process, so this instance's memory is gone by then; the
        # stored start gives the same line and the cached prefix still holds.
        started = getattr(ctx.deps, "run_started_at", None)
        if isinstance(started, datetime):
            return self._format(started)
        run_id = ctx.run_id
        if run_id is None:
            return self._read()
        line = self._lines.get(run_id)
        if line is None:
            # A built agent can serve many runs; keep only the most recent few
            # so a long-lived instance does not grow without bound.
            if len(self._lines) >= _RUNS_REMEMBERED:
                del self._lines[next(iter(self._lines))]
            line = self._lines[run_id] = self._read()
        return line

    def _read(self) -> str:
        return self._format(self.now())

    def _format(self, moment: datetime) -> str:
        return f"The current date and time is {moment.astimezone(self._zone).strftime(_FORMAT)}."


def _contains(messages: list[ModelMessage], stated: str) -> bool:
    return any(
        isinstance(part, ClockPart) and part.content == stated
        for message in messages
        if isinstance(message, ModelRequest)
        for part in message.parts
    )
