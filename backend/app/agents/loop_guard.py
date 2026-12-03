"""Tool-call loops caught while a run is still cheap to stop (#2086, #3571).

An agent sometimes calls the same tool with the same arguments again and again,
or goes round a short cycle of calls, and makes no progress. `max_steps` bounds
that already, but late: the budget is spent, and the run ends as a generic step
limit with no reason given.

Every agent gets this guard. It is the harness's `DetectLoops`, configured from
the agent's `LoopGuardSpec`: a call that returns the same result `repeats` times
in a row, the same call made three times as often without that, and two calls
alternating `cycles` times are loops. The first loop is a warning to the model,
added to that request only (a request-scoped `LoopNudgePart`: kept in the stored
history, never sent again). If the calls after the warning loop again, the run
stops with its own status, `loop_stopped`, and a reason naming the tools - never
their arguments, which may carry what the agent read.

A call is the tool's name and its arguments, so reading ten different pages is
ten calls and no loop. Only this run's calls count, and a person asking the same
thing twice is not the agent looping. With `within_response` on, a loop inside
one response - the same call made many times at once, or a repeated passage - is
caught too: the first rejects the response and retries it and counts as the
warning.

DetectLoops runs outermost (`get_ordering`), so it reads each result before a
compaction rewrites it, wherever this capability sits in the agent's list.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from typing import TYPE_CHECKING, Self

from pydantic import BaseModel, ConfigDict
from pydantic_ai.exceptions import ModelRetry
from pydantic_ai.messages import ModelRequest, OperatorSource, OperatorText
from pydantic_ai.models import ModelRequestContext
from pydantic_ai.tools import RunContext
from pydantic_ai_harness import DetectLoops
from pydantic_ai_harness.detect_loops import DetectedLoop, LoopNudgePart
from pydantic_ai_harness.detect_loops._capability import _Call, _Step

from app.agents.deps import AgentDeps

if TYPE_CHECKING:
    from app.agents.spec import LoopGuardSpec

_IN_RESPONSE = frozenset(
    {"repeated_thinking", "repeated_stream_text", "repeated_tool_args", "repeated_parallel_call"}
)
_REJECTED = "Your previous response was rejected because it kept repeating itself."


class ToolLoopStopped(Exception):
    """A run stopped for looping after it was warned.

    A plain exception, not an `AppException`, for the reason `GuardrailBlocked`
    is: the runner maps it to its own `RunStatus`, and the message - tool names,
    never arguments - is safe to store on the run and show to the person.
    """


class _CallSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True)

    tool_name: str
    tool_call_id: str
    fingerprint: str
    """A hash of the call's arguments, never the arguments."""
    result: str | None


class _StepSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True)

    timestamp: datetime
    calls: tuple[_CallSnapshot, ...]
    text: str | None


class LoopSnapshot(BaseModel):
    """What a loop guard needs to carry a run's loop state into a continuation.

    Hashes and tool names only. Nothing supplies one yet; `LoopGuard.resume_from`
    is where a continuation will.
    """

    model_config = ConfigDict(frozen=True)

    steps: tuple[_StepSnapshot, ...]
    counted_steps: int
    results_pending: bool
    warned: bool


@dataclass
class _WarnThenStop:
    """The first loop warns, the next of any kind stops the run.

    State of one run: `LoopGuard.for_run` gives every run its own.
    """

    warned: bool = False
    deferred: bool = False
    """Whether the last loop was left for a later request, because this one cannot show it."""

    def __call__(self, ctx: RunContext[AgentDeps], loop: DetectedLoop) -> None:
        # A provider-resume turn ends on a suspended response, which is echoed
        # back verbatim: nothing may be added to it, and it is no new request.
        messages = ctx.messages
        if not messages or not isinstance(messages[-1], ModelRequest):
            self.deferred = True
            return
        if self.warned:
            names = " → ".join(f"`{name}`" for name in loop.tool_names) or "its own output"
            raise ToolLoopStopped(
                f"Stopped: the agent looped on {names} after it was told it was looping."
            )
        self.warned = True
        ctx.enqueue(
            LoopNudgePart(
                content=OperatorText(loop.message),
                source=OperatorSource(),
                pattern=loop.pattern,
                tool_names=loop.tool_names,
                scope="request",
            )
        )
        if loop.pattern in _IN_RESPONSE:
            raise ModelRetry(_REJECTED)


@dataclass(kw_only=True)
class LoopGuard(DetectLoops[AgentDeps]):
    """Warns a run that loops on its tool calls, then stops it if it goes on.

    Build it with :meth:`for_spec`. The detector keeps the run's calls itself, as
    each response arrives, so a compaction that cuts the history does not hide a
    loop.
    """

    resume_from: Callable[[RunContext[AgentDeps]], LoopSnapshot | None] | None = None
    """Where a continuing run's earlier loop state comes from, if it has any."""

    @classmethod
    def for_spec(
        cls,
        spec: LoopGuardSpec,
        *,
        resume_from: Callable[[RunContext[AgentDeps]], LoopSnapshot | None] | None = None,
    ) -> Self:
        """The guard for an agent's `loop_guard` settings.

        `repeats` is how many times one call returning the same result is a loop,
        a call made three times as often is one even when its results differ, and
        `cycles` is how many times two calls may alternate.
        """
        repeats, cycles = spec.repeats, spec.cycles
        guard = cls(
            repeated_result_threshold=repeats,
            repeated_call_threshold=3 * repeats,
            alternating_calls_threshold=cycles,
            window=max(10, 3 * repeats, 2 * cycles),
            action=_WarnThenStop(),
            resume_from=resume_from,
        )
        if spec.within_response:
            return guard
        # The harness's stream detector and parallel-call check are its
        # in-response detectors; a spec without `within_response` unsets both.
        return replace(guard, stream_detector=None, repeated_parallel_call_threshold=None)

    async def for_run(self, ctx: RunContext[AgentDeps]) -> Self:
        """A guard of its own for each run: a new handler and new detector state.

        A delegate's built agent is cached and run once per delegation, and the
        harness's own `for_run` is a shallow copy that would share the handler.
        """
        snapshot = self.resume_from(ctx) if self.resume_from is not None else None
        fresh = replace(self, action=_WarnThenStop(warned=snapshot is not None and snapshot.warned))
        if snapshot is not None:
            fresh._steps = [
                _Step(
                    timestamp=step.timestamp,
                    calls=tuple(
                        _Call(call.tool_name, call.tool_call_id, call.fingerprint, call.result)
                        for call in step.calls
                    ),
                    text=step.text,
                )
                for step in snapshot.steps
            ]
            fresh._counted_steps = snapshot.counted_steps
            fresh._results_pending = snapshot.results_pending
        return fresh

    async def before_model_request(
        self, ctx: RunContext[AgentDeps], request_context: ModelRequestContext
    ) -> ModelRequestContext:
        """Detect as the harness does, but keep a loop a provider-resume turn could not show.

        The harness counts a loop as acted on before it calls the handler, so a loop
        the handler had to leave would never be seen again. It is given back to the
        next request, which can carry the warning.
        """
        action = self.action
        assert isinstance(action, _WarnThenStop)
        counted = self._counted_steps
        action.deferred = False
        request_context = await super().before_model_request(ctx, request_context)
        if action.deferred:
            self._counted_steps = counted
        return request_context

    def snapshot(self) -> LoopSnapshot:
        """The state a continuation needs: the detector's window and whether it warned."""
        action = self.action
        assert isinstance(action, _WarnThenStop)
        return LoopSnapshot(
            steps=tuple(
                _StepSnapshot(
                    timestamp=step.timestamp,
                    calls=tuple(
                        _CallSnapshot(
                            tool_name=call.tool_name,
                            tool_call_id=call.tool_call_id,
                            fingerprint=call.fingerprint,
                            result=call.result,
                        )
                        for call in step.calls
                    ),
                    text=step.text,
                )
                for step in self._steps
            ),
            counted_steps=self._counted_steps,
            results_pending=self._results_pending,
            warned=action.warned,
        )
