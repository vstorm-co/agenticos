"""What a run's limits have counted, in a form that outlives the run.

A run that parks on an approval is continued by a fresh agent, and every count
the limits keep - steps, tool calls, tool calls per tool, the loop detector's
window - starts again from nothing unless the park carried it. Plain data only:
this is stored in the parked run's state.
"""

from datetime import datetime
from typing import TYPE_CHECKING, Protocol

from pydantic import BaseModel, ConfigDict, Field
from pydantic_ai.usage import RunUsage

if TYPE_CHECKING:
    from app.db.models.agent_run import PartialReason

VERIFICATION_COUNTER = "verification_attempts"
"""The counter `require_verification` registers: how often the run was sent back to test."""

REFINE_COUNTER = "refine_rounds"
GOAL_COUNTER = "goal_rejections"

RUN_COUNTS_RESOURCE = "run_counts"
"""The resource that hands each built agent the run's live counts, shared by every level."""


class ToolBudgetCounts(BaseModel):
    """The calls a run's tool budgets have counted, by the name the model called."""

    model_config = ConfigDict(frozen=True)

    calls: dict[str, int] = Field(default_factory=dict)
    ran: dict[str, str] = Field(default_factory=dict)


class CallSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True)

    tool_name: str
    tool_call_id: str
    fingerprint: str
    """A hash of the call's arguments, never the arguments."""
    result: str | None


class StepSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True)

    timestamp: datetime
    calls: tuple[CallSnapshot, ...]
    text: str | None


class LoopSnapshot(BaseModel):
    """What a loop guard needs to carry a run's loop state into a continuation.

    Tool names, argument hashes, and each step's normalized answer text, which the
    harness compares as it is to catch repeated text. Stored in the parked run's
    state, which already holds the full messages, so it adds nothing new.
    """

    model_config = ConfigDict(frozen=True)

    steps: tuple[StepSnapshot, ...]
    counted_steps: int
    results_pending: bool
    warned: bool


class CarriedRunCounts(BaseModel):
    """A parked run's counts, so the run that continues it goes on from them.

    `requests` and `tool_calls` are the run's usage; the rest is the state of the
    capabilities that keep counts of their own. Absent from an older payload,
    which carried nothing.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    requests: int = Field(default=0, ge=0)
    tool_calls: int = Field(default=0, ge=0)
    tool_budgets: ToolBudgetCounts | None = None
    loop: LoopSnapshot | None = None
    verification_attempts: int = Field(default=0, ge=0, exclude_if=lambda count: count == 0)
    verification_results: dict[str, bool] = Field(
        default_factory=dict, exclude_if=lambda results: not results
    )
    refine_rounds: int = Field(default=0, ge=0, exclude_if=lambda count: count == 0)
    goal_rejections: int = Field(default=0, ge=0, exclude_if=lambda count: count == 0)


class _Snapshots[T](Protocol):
    def snapshot(self) -> T: ...


class LiveRunCounts:
    """The counting capabilities of the runs in flight, by run id.

    One object for a whole run tree. Each run's own `for_run` registers its copy
    here under its run id, so a parent and its delegates - and two delegations of
    one cached delegate - never share state, and a park can read each level's.
    """

    def __init__(self) -> None:
        self._loops: dict[str, _Snapshots[LoopSnapshot]] = {}
        self._budgets: dict[str, _Snapshots[ToolBudgetCounts]] = {}
        self._counters: dict[tuple[str, str], _Snapshots[int]] = {}
        self._partial: dict[str, set[PartialReason]] = {}
        self._results: dict[str, _Snapshots[dict[str, bool]]] = {}

    def add_loop(self, run_id: str | None, guard: _Snapshots[LoopSnapshot]) -> None:
        self._loops[run_id or ""] = guard

    def add_budgets(self, run_id: str | None, budgets: _Snapshots[ToolBudgetCounts]) -> None:
        self._budgets[run_id or ""] = budgets

    def record_partial(self, run_id: str | None, reason: PartialReason) -> None:
        """Note that this run's answer is partial for `reason`, for the runner to store."""
        self._partial.setdefault(run_id or "", set()).add(reason)

    def clear_partial(self, run_id: str | None, reason: PartialReason) -> None:
        """Take a reason back: what made it true no longer is."""
        self._partial.get(run_id or "", set()).discard(reason)

    def partial_reasons(self, run_id: str | None) -> frozenset[PartialReason]:
        """Every reason capabilities recorded for this run."""
        return frozenset(self._partial.get(run_id or "", ()))

    def add_counter(self, run_id: str | None, name: str, source: _Snapshots[int]) -> None:
        """Register a counter a capability keeps for this run, so a park can carry it."""
        self._counters[(run_id or "", name)] = source

    def add_results(self, run_id: str | None, source: _Snapshots[dict[str, bool]]) -> None:
        """Register the verification results a run keeps, so a park can carry them."""
        self._results[run_id or ""] = source

    def snapshot(self, run_id: str | None, usage: RunUsage | None) -> CarriedRunCounts | None:
        """The counts of one run, or `None` when its usage is not known.

        Without the usage nothing can be said about steps, and a guessed count is
        worse than none: the continuation would be granted a fresh limit or refused
        a fair one.
        """
        if usage is None:
            return None
        key = run_id or ""
        guard, budgets = self._loops.get(key), self._budgets.get(key)
        return CarriedRunCounts(
            requests=usage.requests,
            tool_calls=usage.tool_calls,
            tool_budgets=None if budgets is None else budgets.snapshot(),
            loop=None if guard is None else guard.snapshot(),
            verification_attempts=self._count(key, VERIFICATION_COUNTER),
            verification_results=(
                {} if (results := self._results.get(key)) is None else results.snapshot()
            ),
            refine_rounds=self._count(key, REFINE_COUNTER),
            goal_rejections=self._count(key, GOAL_COUNTER),
        )

    def _count(self, key: str, name: str) -> int:
        source = self._counters.get((key, name))
        return 0 if source is None else source.snapshot()


def forces_final_answer(
    carried: CarriedRunCounts | None, *, request_limit: int | None, tool_calls_limit: int | None
) -> bool:
    """Whether the run a continuation resumes has no more than its approved call left, and may only answer.

    A run can park on its last allowed request. Resumed on its carried count it
    would be refused before it could use the approved call's result, so it is
    given exactly one more request - the wrap-up. A tool-call limit (set for native
    models) is the same: a parked call is not counted until it runs, so a run
    that parked with one slot left spends it on the approved call, and anything
    it then asked for would fail the run.
    """
    if carried is None:
        return False
    return (request_limit is not None and carried.requests >= request_limit) or (
        tool_calls_limit is not None and tool_calls_limit - carried.tool_calls <= 1
    )


def carried_usage(
    carried: CarriedRunCounts | None, *, request_limit: int | None, tool_calls_limit: int | None
) -> RunUsage | None:
    """The usage a continuing run starts from: what was counted, one request short of the limit at most.

    `tool_calls_limit` is not applied: the approved call needs the slot its park left.
    """
    if carried is None:
        return None
    requests = carried.requests
    if request_limit is not None and requests >= request_limit:
        requests = max(request_limit - 1, 0)
    return RunUsage(requests=requests, tool_calls=carried.tool_calls)


def merge_usage(usage: RunUsage | None, carried: RunUsage | None) -> RunUsage | None:
    """A caller's own usage and the carried one, never lowering either.

    The caller's object is kept and raised in place, because it may be a tally a
    retry loop adds every attempt to: replacing it would hand back what the loop
    already counted.
    """
    if carried is None:
        return usage
    if usage is None:
        return carried
    usage.requests = max(usage.requests, carried.requests)
    usage.tool_calls = max(usage.tool_calls, carried.tool_calls)
    return usage


__all__ = [
    "GOAL_COUNTER",
    "REFINE_COUNTER",
    "RUN_COUNTS_RESOURCE",
    "VERIFICATION_COUNTER",
    "CallSnapshot",
    "CarriedRunCounts",
    "LiveRunCounts",
    "LoopSnapshot",
    "StepSnapshot",
    "ToolBudgetCounts",
    "carried_usage",
    "forces_final_answer",
    "merge_usage",
]
