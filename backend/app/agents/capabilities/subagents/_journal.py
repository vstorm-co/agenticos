"""What one run has delegated: how many are in flight, and what each one cost.

Three questions have to be answered in one place, because all three are about
the *set* of delegations a run has started rather than about any single one:

*How many are running?* `max_fanout` is a ceiling on concurrency, and a
delegation is in flight from the tool call that starts it until its task reaches
a terminal status - which, for a background delegation, is long after the call
returned.

*What did this one cost?* A delegate records into the parent run's ledger by
construction - that is what makes the parent's budget see a delegate's spend
before the next request - so what describes one delegation is the part of that
ledger its own requests booked. `delegating` names the delegation while it runs
and the ledger stamps every entry with the name, so the answer is read back rather
than inferred from when anyone happened to look.

That measurement used to be a *delta*: the total when the delegation opened
subtracted from the total when it was settled. It was wrong twice, and both were
silent (agenticos#180). A background delegation is settled when it is next polled,
so everything the parent spent in between landed on the child - a delegate that
spent $0.01 was recorded at $0.51 if the parent then spent $0.50. And a mid-tree
delegate's window contained what its own delegates spent, which their own rows
record again, so its monthly total counted its grandchildren.

*Which delegation is this event from?* The library resolves an event-stream
handler once per delegation and hands it the task id, which is the only place
that id is available *before* the delegation runs. That is why `stream_for` is
here and why it hands the id back through a context variable: the tool call that
started the delegation needs it to record the outcome, and the library never
returns it for a sync task.

*Where did this delegation stop, and how is it continued?* A delegate whose tool
needs a person parks the whole run, and the run is picked up in another process,
possibly the next day. What has to survive is the delegate's own conversation, the
call it stopped on, and **what it had already spent** - `park` writes all three
into the run's stash and `resuming` reads the first two back on the replay. Both
are here rather than in the toolset because the delegation record and the
library's task handle are both fields of this object.

The spend is the half that is easy to lose, because losing it breaks nothing.
Each turn measures against its own ledger, so a delegation settled after a resume
reported only what it spent *after* the resume - and on a delegate that did the
work and then asked permission to act on it, that is the small half. The child
`AgentRun` row, the delegate's monthly total and any budget alert on it were all
short by the same amount, while the parent's row still held the whole cost, so no
total anywhere disagreed with another. `Delegation.carried` is what the resume
puts back, and `_spent` is the one place the segments are added.

Nothing in this module reads the database or knows what a run row is. It reports
a finished delegation to `SubagentRuntime.record`, which the runner supplied, and
a `None` recorder is not an error - it is a preview, or a test.
"""

import json
import logging
from collections.abc import AsyncIterable, Generator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic_ai.agent import EventStreamHandler
from pydantic_ai.exceptions import ApprovalRequired, CallDeferred, UsageLimitExceeded
from pydantic_ai.messages import AgentStreamEvent, ModelMessagesTypeAdapter
from pydantic_ai.tools import RunContext
from subagents_pydantic_ai import (
    SubAgentConfig,
    TaskCharacteristics,
    TaskHandle,
    TaskManager,
    TaskStatus,
    decide_execution_mode,
)
from subagents_pydantic_ai.registry import DynamicAgentRegistry

from app.agents.capabilities.budget import BudgetExceeded, SpendShare, booked_to
from app.agents.capabilities.subagents._events import FrameLabels, frame_for
from app.agents.deps import AgentDeps
from app.agents.ephemeral_media import without_ephemeral
from app.agents.failures import run_failure_summary
from app.agents.loop_guard import ToolLoopStopped
from app.agents.spec import DelegationMode
from app.agents.subagent_events import (
    SpecialistDefinition,
    SubagentAwaitingApproval,
    SubagentEventSink,
    SubagentFinished,
    SubagentStarted,
)
from app.agents.subagent_runtime import (
    DelegationOutcome,
    DelegationSpend,
    DelegationStatus,
    ParkedDelegation,
    RegisteredSpecialist,
    ResolvedSubagent,
    ResumedDelegation,
    SubagentRuntime,
    partial_reason_of,
)
from app.db.models.agent_run import PartialReason
from app.services.tool_visibility import DelegationStamp, nested_stamp

logger = logging.getLogger(__name__)

_RESOLVED: dict[TaskStatus, DelegationStatus] = {
    TaskStatus.COMPLETED: "completed",
    TaskStatus.FAILED: "failed",
    TaskStatus.CANCELLED: "cancelled",
}
"""The library's terminal statuses, as this platform records them.

`DEFERRED` is deliberately absent, and :func:`_terminal_status` decides it per
delegation instead - because it means two different things depending on the mode.
"""


def _terminal_status(handle: TaskHandle, mode: Literal["sync", "async"]) -> DelegationStatus | None:
    """How this platform records a delegation that reached `handle.status`.

    `None` means "not over": the task is still running, or it suspended in a way
    that is not an outcome to record.

    `DEFERRED` is the whole reason this is a function. It is terminal to the
    library, but it means two different things:

    *A sync delegation* suspended on a tool that needs a person, and the answer is
    still coming - the signal propagates into the parent's own tool call, so the
    parent run parks in the approval queue and is continued from there, this
    delegate included (:meth:`DelegationJournal.park`). Recording it would write a
    run row for work that has not finished, tell whoever reads it to look for a
    defect instead of for the queue, and then count the same delegation twice,
    because the continuation records one of its own when it answers. `None` here
    refuses the *outcome*, not the *frame*: the panel a surface opened still closes,
    with a `SubagentAwaitingApproval` that :meth:`DelegationJournal._narrate_parked`
    sends instead of a run row.

    *A background delegation* cannot suspend at all: the tool call that started it
    returned a task id long ago, so there is no caller left to hand a parked call
    back to, and the library says so on the handle - `handle.error` names the rule
    and tells the model to re-delegate with `mode="sync"`. That is a delegation
    that spent money and delivered nothing, which is `failed`. Reading it as
    "still going" is what the platform did until this function existed, and it
    failed in three ways at once: the spend was attributed to nothing, the
    fan-out slot was never released, and the panel a surface had opened never
    closed - none of which looks like an error anywhere.
    """
    if handle.status is TaskStatus.DEFERRED:
        return "failed" if mode == "async" else None
    return _RESOLVED.get(handle.status)


def _recorded_error(handle: TaskHandle, subagent: str, task_id: str) -> str | None:
    """The error a settled delegation may store and stream.

    `handle.error` is safe only while the library composed every word of it. When
    a delegation fails on an exception, the library embeds that exception's own
    text - and what raises under a delegate is the same model client the parent
    runs on, whose message routinely carries the failing request URL, key still
    in its query string, for a profile on a custom `base_url`. The parent's row
    already refuses that text (#676); this is the same rule for the child's row
    and its closing frame, which used to render the provider's words on the same
    page (#699). `TaskHandle.exception` is how the library hands over the
    exception instead of a formatted string, so the sentence is composed by
    `run_failure_summary` - the one the parent's row gets - and the original goes
    to the log beside it.

    The two ceilings keep the library's text whole. A ceiling is not a
    malfunction, and either message is controlled end to end: `UsageLimitExceeded`
    carries pydantic-ai's own limit sentence - a number, never a request - behind
    the `usage limit exceeded` marker that is the library's telemetry contract
    across both dispatch modes, and `BudgetExceeded` carries this platform's own
    ceiling sentence behind the library's type-name prefix, as does `ToolLoopStopped`
    the loop guard's, which names tools and never their arguments. `BudgetExceeded`
    reaches this settlement because a delegate's requests are budget-checked
    inside the delegate's own run, so the breach lands on the handle rather than
    propagating to the caller the parent's row is written by - and composing it
    away would tell the reader to retry against a breached budget.
    """
    if handle.exception is None or isinstance(
        handle.exception, UsageLimitExceeded | BudgetExceeded | ToolLoopStopped
    ):
        return handle.error
    logger.warning(
        "Delegation %r (task %s) failed: %s",
        subagent,
        task_id,
        handle.error,
        exc_info=handle.exception,
    )
    return run_failure_summary(handle.exception)


_NO_PREFERENCE: SubAgentConfig = SubAgentConfig(name="auto", description="", instructions="")
"""A config carrying no mode preference, for the one library call that wants one.

`decide_execution_mode` consults the config's `preferred_mode` before it looks at
the task - and this capability has already applied the delegate's preference by
the time it asks. Handing over the real config would apply it twice, which is
only harmless while the two agree.
"""

_CURRENT: ContextVar[Delegation | None] = ContextVar("current_delegation", default=None)
"""The delegation whose tool call is executing in this task.

A context variable rather than a field because the value is per delegation and
the toolset is per run: a fan-out of three runs three tool calls in three
asyncio tasks, each with its own copy of the context, so each sees its own. A
field would be whichever one wrote last.
"""


@dataclass(frozen=True)
class ActingDelegate:
    """Which delegate is running in this asyncio task, for a caller outside the run.

    One reader, and it is the approval queue. A delegate's gated tool reaches the
    *parent's* approval channel - that is what makes a gated tool inside a
    delegate usable at all - so the row that channel writes says `send_email`
    without saying who is sending it. A reviewer looking at a queue of tool names
    with no actor is a reviewer approving blind.

    Read from a context variable rather than passed through
    `app.agents.approval.ApprovalRequest`, because the gate that builds that
    request has no way to know: it wraps tool execution on whatever agent it was
    built for, and a delegate is a whole second agent run away from the one that
    owns the channel.
    """

    name: str
    task_id: str | None
    agent_id: UUID | None
    # How deep the delegate is, so work it hands on - a coding agent's task -
    # streams one level inside its panel rather than beside it.
    depth: int
    hidden: DelegationStamp = field(default_factory=DelegationStamp)
    """The delegate's stamp, which work it hands on inherits when its call is hidden."""


def acting_delegate() -> ActingDelegate | None:
    """The delegate whose run is executing here, or `None` for the run's own agent.

    The innermost one: a specialist's own specialist sets the variable again, so a
    grandchild's gated call is attributed to the grandchild rather than to
    whichever delegate the parent addressed.

    Visible from inside a delegate's tool call because `contextvars` are copied
    into every task a delegation spawns, and the value is set around the tool call
    that starts one. A background delegation is never a reader: it is handed no
    approval channel at all, for the reason `in_background` gives.
    """
    delegation = _CURRENT.get()
    if delegation is None:
        return None
    return ActingDelegate(
        name=delegation.name,
        task_id=delegation.public_id,
        agent_id=delegation.agent_id,
        depth=delegation.depth,
        hidden=delegation.hidden,
    )


def enclosing_tool_call_id() -> str | None:
    """The `task` call the delegation now executing was made from, or `None` at the top.

    This is the key a level's kept specialists ride on across a park - the same key
    its conversation, spend and start already use. A nested delegate is built and its
    run wrapped from *inside* the enclosing `delegating` block, so the enclosing
    delegation is the current one at both the moment its registry is seeded
    (`build_delegation`) and the moment it is snapshotted (`record_created_specialists`).
    `None` is the run's own agent, delegated from nowhere and keyed as such.
    """
    delegation = _CURRENT.get()
    return None if delegation is None else delegation.tool_call_id


@dataclass
class Delegation:
    """One delegation, from the tool call that opened it to the outcome recorded for it.

    `task_id` is the handoff: it is `None` until the library resolves this
    delegation's event-stream handler, and it stays `None` when the library
    refused the delegation before starting one - an unknown delegate name, for
    instance. Nothing is recorded and nothing is streamed in that case, which is
    correct: no delegate ran.
    """

    name: str
    prompt: str
    mode: Literal["sync", "async"]
    depth: int
    ledger_key: str
    """What the run's ledger stamps on the requests this delegation makes.

    This platform's own id for the delegation, allocated when it opens, rather than
    the library's `task_id`: the attribution has to be in place *before* the tool
    call that starts the delegation, and no task id exists until the library
    resolves this delegation's event-stream handler inside that call. It is also
    the only handle a delegation the library refuses outright ever gets.

    Not a display value and never shown to anyone - `task_id` is what a surface,
    a run row and a streamed frame all carry.
    """

    tool_call_id: str | None
    """The `task` call in the delegating agent's transcript that opened this.

    What identifies the delegation across a park and a resume: the replayed run
    presents the same call, which is how the toolset knows to continue a delegate
    rather than start one. `None` only where a caller drives the toolset without a
    tool call to name, which is a test.
    """

    parent_task_id: str | None
    """The delegation this one was made inside, or `None` for the run's own agent.

    Read when the delegation opens rather than when it parks: by then this
    delegation is the current one, and the enclosing delegation - the one whose
    tool call this toolset is executing inside - is no longer visible.
    """

    carried: DelegationSpend
    """What this delegation spent before the turn that parked it ended.

    Zero for a delegation this run started, which is all of them until one parks.
    Non-zero only on a replay, where :attr:`ledger_key` is freshly allocated against
    a ledger this turn built empty - so the share read back describes the
    continuation and nothing before it. :meth:`_spent` adds the two.
    """

    carried_started_at: datetime | None = None
    """When this delegation's delegate first began, if an earlier turn recorded it.

    `None` for a delegation this run started, which is all of them until one parks -
    and then :meth:`_span_start` takes the start off this turn's own handle, the
    whole span. Set only on a replay, from the stash the park wrote, so the row this
    delegation eventually writes begins at its first segment rather than at the
    resume. Unlike :attr:`carried` it is not summed - :meth:`_span_start` keeps the
    earlier of it and this segment's start.
    """

    agent_id: UUID | None = None
    agent_version_id: UUID | None = None
    task_id: str | None = None
    """The library's id for this delegation *on this turn*, for looking the live
    handle up. Set when the library resolves the event-stream handler, and fresh on
    every replay - a resumed delegation is a new library task with a new one, which
    is why it is not what a surface keys a panel on. See :attr:`public_id`."""

    stable_id: str | None = None
    """The id this delegation keeps across a park and a resume, or `None` until one.

    Set only when the run is *continuing* a delegation that stopped for a person:
    :meth:`begin` reads it from the resume stash, where it is the `task_id` the
    delegation streamed under before it parked. Everything a surface or a run row
    reads - frames, the recorded outcome, the parked record - carries
    :attr:`public_id`, so the continuation reopens the panel that was left waiting
    rather than opening a second one beside it (agenticos#173)."""

    hidden: DelegationStamp = field(default_factory=DelegationStamp)
    """The stamp every frame carries when the call that opened it is hidden.

    See :func:`~app.services.tool_visibility.delegation_stamp`.
    """

    specialist: SpecialistDefinition | None = None
    """The definition of the specialist a one-shot `delegate` invented for *this* one.

    A `delegate` call carries the whole specialist - instructions, model, the
    description the model wrote - in its own arguments, so the definition is known
    the moment the delegation opens and belongs to the delegation itself. Owned here
    rather than looked up by name because two `delegate` calls in one turn may share
    a name with different instructions, and pydantic-ai may run them concurrently: a
    shared name-keyed store lets the second overwrite the first, so whichever settles
    later stamps the wrong specialist onto its opening frame and the promote offer
    carries someone else's instructions (agenticos#292).

    `None` for every other delegation - a configured delegate, an inline specialist,
    and a `task` to a `create_agent` specialist. The last is genuinely addressed by
    name and registered one-per-name, so it is resolved through
    :attr:`DelegationJournal._dynamic_definitions`; see
    :meth:`DelegationJournal._definition_for`.
    """

    started: bool = False

    @property
    def public_id(self) -> str | None:
        """The delegation's identity for anything outside the library.

        The id it keeps across every park, falling back to the library's id on a
        delegation that has never parked - which is all of them until one does. Used
        wherever the delegation is *named* to a reader: its frames, its recorded
        outcome and the record a park leaves. The library's own :attr:`task_id` is
        used only to find the live task handle, and the two diverge exactly once -
        on the turn a parked delegation is continued.
        """
        return self.stable_id or self.task_id

    async def ensure_started(
        self,
        task_id: str,
        sink: SubagentEventSink,
        specialist: SpecialistDefinition | None = None,
    ) -> None:
        """Announce this delegation, at most once.

        Called both from the stream - where the first event is the earliest
        honest moment to say a delegate is working - and from the settlement,
        so a delegation that produced no events at all still opens its panel
        before closing it. A `subagent_complete` for a panel that was never
        opened is a delegation a reader never learns about.

        `specialist` is the definition of a specialist the model invented at run
        time, and `None` for every configured delegate and inline specialist - the
        journal resolves it through :meth:`DelegationJournal._definition_for`, so the
        announcement of a dynamic delegation carries the only legible copy of what
        nothing else keeps.
        """
        if self.started:
            return
        self.started = True
        await sink(
            SubagentStarted(
                task_id=task_id,
                subagent=self.name,
                depth=self.depth,
                mode=self.mode,
                prompt=self.prompt,
                # The delegation this one was made inside, so a surface nests the
                # panel instead of guessing which one it belongs under. `None` for
                # a delegation the run's own agent started.
                parent_task_id=self.parent_task_id,
                specialist=specialist,
                **self.hidden,
            )
        )


@dataclass
class DelegationJournal:
    """The delegation bookkeeping for one run.

    Held by the capability, which this platform builds once per run, and shared
    by reference with the toolset - so a wrapper that Pydantic AI recreates
    between run steps keeps the same journal rather than starting a fresh count.
    """

    runtime: SubagentRuntime
    mode: DelegationMode
    max_fanout: int
    depth: int
    allow_questions: bool = False
    """Whether a delegate whose configured mode is sync may ask the parent's person.

    The author's decision, read by :func:`~app.agents.capabilities.subagents._capability._config_for`
    to set `can_ask_questions` on each configured delegate. Only a delegation whose
    configured mode is `sync` honours it - a background one has nobody left to
    answer, and `auto` may become one - so this alone does not decide it; the mode
    does too. Off for a specialist the model invents, always.
    """

    tasks: TaskManager = field(init=False, repr=False)
    """The library's task manager, assigned once the library capability exists.

    Late-bound for the same reason `SubagentRuntime.ledger` is: it is created
    inside the capability this journal is passed *into*, so no ordering exists in
    which the constructor could take it. `build_delegation` assigns it on the
    next line.
    """

    registry: DynamicAgentRegistry | None = field(default=None, init=False, repr=False)
    """The library registry `create_agent` writes into, when this agent may invent one.

    `None` when the agent's author did not switch `allow_dynamic` on - then neither
    entry point is offered and nothing registers. Otherwise `build_delegation`
    creates the registry, hands it to the library capability so `create_agent`
    writes into the one this journal can read, and assigns it here. That is what
    lets :meth:`record_created_specialists` snapshot it when the run ends, so a
    kept specialist survives an approval park - at the run's own agent (agenticos#175)
    and at a nested delegate (agenticos#254) alike.
    """

    _running: int = field(default=0, init=False)
    _background: dict[str, Delegation] = field(default_factory=dict, init=False)
    _dynamic_definitions: dict[str, SpecialistDefinition] = field(
        default_factory=dict, init=False, repr=False
    )
    """What each *kept* specialist the model invented was built from, keyed by name.

    Only the specialists a `task` reaches by name: one a `create_agent` registered
    this turn, and one re-registered from the stash on a resume. Both are addressed
    by name and the registry holds one per name, so a name key is exactly right - the
    `task` that delegates to one carries no definition of its own, so this is the only
    place its opening frame can read one from.

    A one-shot `delegate` is deliberately *not* here: it owns its definition on the
    delegation itself (:attr:`Delegation.specialist`), because two `delegate` calls in
    one turn may share a name and a name-keyed store would let one overwrite the
    other's (agenticos#292). :meth:`_definition_for` reads the delegation's own copy
    first and falls back to this.

    This is the streamed half of what :meth:`record_created_specialists` snapshots for
    a park: the registry keeps the kept ones across an approval, this keeps them
    legible to the surface for the length of the turn. Thrown away with the journal
    when the turn ends, because a dynamic specialist is not persisted.
    """

    def in_background(self) -> bool:
        """Whether the delegation executing in this task was started in the background.

        Read from the same context variable `stream_for` resolves a delegation
        through, and it reaches a background delegate for a reason worth stating:
        `asyncio.create_task` copies the current context, and the library creates
        the task inside the `delegating` block - so the whole of a background
        delegation, including its own tool calls, runs with its own `Delegation`
        visible here.

        What consults it is `_LazyAgent._own_deps`, which has to know before the
        delegate's first request. A background delegation is the only kind that
        must not be handed the parent's approval channel: the tool call that
        started it has returned, so nothing is left to park, and asking would
        write an approval row on a session the parent is still using.

        No delegation in flight answers `False`, which is the same answer a sync
        one gets. That is only reachable through an entry point this capability
        does not intercept, and such a delegation has already escaped the mode,
        the fan-out ceiling and the recording - so a defensive branch here would
        guard the smallest of four holes that all close the same way, by routing
        the entry point through `_toolset.py`.
        """
        delegation = _CURRENT.get()
        return delegation is not None and delegation.mode == "async"

    def in_flight(self) -> int:
        """How many delegations this run has going right now.

        Counts background delegations, which is the half that matters: a sync
        delegation holds the run loop and cannot outnumber the model's own
        parallel tool calls, while a run can launch background tasks and keep
        going until it has ten agents running against one budget.
        """
        return self._running + len(self._background)

    def refusal(self) -> str:
        """What the model is told when it asks for one delegation too many.

        A tool result rather than an exception. The model can act on this - wait,
        or do the work itself - and a raise would end the run over a limit that
        is a pacing decision, not a fault.
        """
        return (
            f"Refused: this agent may run {self.max_fanout} delegations at a time and that "
            "many are already running. Wait for one to finish (check_task, wait_tasks) and "
            "ask again, or do this part of the work yourself."
        )

    def begin(
        self,
        *,
        delegate: ResolvedSubagent | None,
        name: str,
        prompt: str,
        tool_args: dict[str, Any],
        tool_call_id: str | None,
        specialist: SpecialistDefinition | None = None,
        hidden: DelegationStamp | None = None,
    ) -> Delegation:
        """Open a delegation, deciding the one thing the model does not get to.

        `delegate` is `None` when the model addressed something this runtime did
        not resolve - a specialist it invented, or a name it invented outright.
        Either way the mode falls back to the spec's, and a name nobody resolved
        is refused by the library a moment later.

        The enclosing delegation is read here, before this one becomes the current
        value, because that is the only moment both exist: from inside
        :meth:`delegating` a nested level can no longer see the level it was
        delegated from, and that relationship is what nests a parked tree.

        A delegation the run is *continuing* opens here too - the replay presents
        the same `task` call - which is why three things it carried are read here:
        what it already spent, when it first began, and the id it streamed under
        before the park. A continuation keeps the delegation's identity so it
        reopens the panel it left waiting rather than opening a second one beside it
        (`stable_id`). The ledger key allocated here is fresh, and this turn's ledger
        has never held an entry under any other, so without `carried` the
        continuation would be the whole of the delegation's recorded cost;
        `carried_started_at` is the same fact for the clock, so the row does not
        begin at the resume.

        `specialist` is set only by the one-shot `delegate` entry point, which reads
        the whole definition off the call's own arguments and hands it here so the
        delegation owns its copy rather than sharing a name-keyed store with any
        same-named sibling (agenticos#292); see :attr:`Delegation.specialist`.
        `hidden` is the stamp of the call that opened it, when its author hid that call;
        inside a hidden delegation it is the enclosing one's (:func:`nested_stamp`).
        """
        self._running += 1
        enclosing = _CURRENT.get()
        resumed = None if tool_call_id is None else self.runtime.stash.resuming.get(tool_call_id)
        return Delegation(
            name=name,
            prompt=prompt,
            mode=self._mode_for(delegate, tool_args),
            depth=self.depth,
            ledger_key=uuid4().hex,
            tool_call_id=tool_call_id,
            parent_task_id=None if enclosing is None else enclosing.public_id,
            carried=self.runtime.stash.already_spent(tool_call_id),
            carried_started_at=self.runtime.stash.already_started(tool_call_id),
            stable_id=None if resumed is None else resumed.task_id,
            specialist=specialist,
            hidden=nested_stamp(
                DelegationStamp() if enclosing is None else enclosing.hidden,
                hidden or DelegationStamp(),
            ),
            agent_id=delegate.agent_id if delegate is not None else None,
            agent_version_id=delegate.agent_version_id if delegate is not None else None,
        )

    def park(
        self, delegation: Delegation, signal: ApprovalRequired | CallDeferred | None = None
    ) -> None:
        """Keep a suspended delegate's place, so the resume continues it.

        Called where the suspension propagates out of the delegation - the parent's
        own `task` call is about to park too - and it is the only moment the
        delegate's conversation is reachable: the library saves a message history
        on the task handle when it records the suspension, and deliberately does
        *not* save it as a chat trace, because a trace resumed from a point whose
        deferred results were never supplied would replay the suspension forever.

        Without this the parent simply delegates again on the resume. That is not
        a slow path, it is a wrong answer: the approval a person granted names the
        delegate's tool call, the replayed parent presents its own `task` call, and
        the delegate starts from nothing with the model free to call something
        else. What a reviewer approved is not what executes, and nothing raises.

        Two states are recorded rather than one, and the difference matters:

        *A delegation with a task id and a saved history* is continued from where
        it stopped.

        *A delegation with a task id and no history* is stashed anyway, with no
        messages. Telemetry on the handle is best-effort upstream, so this is
        reachable, and the frame is still worth writing: the `task` call has to be
        answered on the replay or Pydantic AI refuses the whole resume as
        incomplete. The delegation is then re-run from the start - the old
        behaviour, for a case that used to be the only one.

        *A delegation with no task id at all* stashes nothing. The library assigns
        one before it runs anything, so no delegate can have suspended; a
        suspension arriving here without one came from something that is not a
        delegate, and inventing a frame for it would claim the run's own parked
        calls as a delegate's.

        What the delegation has spent is written whichever of the first two states
        it is in, and it is not the same number as this turn's share of the ledger:
        a delegation on its second park carries the first park's total as well. So
        the frame holds a running sum, and the turn that finally settles the
        delegation records one row for all of it - see :meth:`_spent`.

        When the delegate first began is written the same way, and read back the
        same way on the resume - but the frame keeps the *earliest* start rather
        than a sum (:meth:`_span_start`), because the honest span of a delegation
        that stopped and started again is its first begin to its last end, not the
        length of any one segment.

        `signal` is the suspension on its way out. On the Harness engine its metadata
        names the child state Pydantic AI Harness stored, which the resume hands back.
        """
        task_id = delegation.task_id
        if task_id is None or delegation.tool_call_id is None:
            logger.warning(
                "delegation_suspended_before_it_started",
                extra={"subagent": delegation.name, "task_id": task_id},
            )
            return
        handle = self.tasks.get_handle(task_id)
        history = None if handle is None else handle.message_history
        self.runtime.stash.parked.append(
            ParkedDelegation(
                tool_call_id=delegation.tool_call_id,
                # The id the delegation streamed under, not this turn's library id:
                # a delegation parking for the second time keeps the identity of the
                # first, so the resume reopens one panel rather than a chain of them.
                task_id=delegation.stable_id or task_id,
                parent_task_id=delegation.parent_task_id,
                subagent=delegation.name,
                agent_id=delegation.agent_id,
                agent_version_id=delegation.agent_version_id,
                child_run_id=None if handle is None else handle.run_id,
                # The library stores it as text, because it stores what
                # `all_messages_json` produced. Parsed here rather than at the
                # resume so that a history the runner cannot serialise fails while
                # there is still a run to attribute the failure to.
                messages=[] if history is None else without_ephemeral(list(json.loads(history))),
                spent=self._carried_for_park(delegation),
                started_at=self._span_start(delegation, handle),
                # A suspension without a result leaves the handle no usage, and then
                # nothing is carried: a guessed count would grant or refuse a limit.
                run_counts=(
                    None
                    if handle is None or handle.usage is None
                    else self.runtime.stash.live.snapshot(handle.run_id, handle.usage)
                ),
                forwarded=(
                    signal.metadata
                    if self.runtime.engine == "harness" and isinstance(signal, ApprovalRequired)
                    else None
                ),
            )
        )

    def _partial_reason(self, handle: TaskHandle) -> PartialReason | None:
        """Why this delegate's completed answer is partial, from its own messages and records."""
        messages = (
            []
            if handle.message_history is None
            else ModelMessagesTypeAdapter.validate_python(json.loads(handle.message_history))
        )
        return partial_reason_of(messages, handle.run_id, self.runtime.stash.live)

    def _carried_for_park(self, delegation: Delegation) -> DelegationSpend:
        """Everything this delegation has spent so far, both attributions, for the resume.

        One :class:`DelegationSpend` carrying both numbers the two ends of a park
        read: the panel spend (:meth:`_spent`) the streamed frame keeps, and the
        billed spend (:meth:`_billed`) the row is owed. Kept together because a
        published delegate that parks with an inline specialist below it has to
        resume with both intact - the panel short by the specialist's own pre-park
        spend was agenticos#245, the row short by it is agenticos#228, and a park
        that carried only one would reintroduce whichever it dropped.
        """
        spent = self._spent(delegation)
        billed = self._billed(delegation)
        return DelegationSpend(
            cost_usd=spent.cost_usd,
            input_tokens=spent.input_tokens,
            output_tokens=spent.output_tokens,
            has_unpriced_models=spent.has_unpriced_models,
            billed_cost_usd=billed.cost_usd,
            billed_input_tokens=billed.input_tokens,
            billed_output_tokens=billed.output_tokens,
            billed_cache_read_tokens=billed.cache_read_tokens,
            billed_cache_write_tokens=billed.cache_write_tokens,
            billed_has_unpriced_models=billed.has_unpriced_models,
        )

    def record_created_specialists(self) -> None:
        """Snapshot this level's kept specialists into the stash, so an approval park keeps them.

        Called from `wrap_run` on the way out of *every* level that may invent one,
        and a no-op for an agent that may not (`registry is None`, no `create_agent`
        offered). The library holds each `create_agent` registration in a registry it
        builds per *built* agent, so a resume - a fresh build - starts with an empty
        one; writing what the registry holds now into the stash is what lets the runner
        carry it into `PausedRunState` and re-register it on the replay. See
        :func:`~app.agents.capabilities.subagents._capability.build_delegation`.

        Keyed by the `task` call this level was delegated from - `None` for the run's
        own agent, a nested level's enclosing call otherwise, read off the current
        delegation, which is still the enclosing one here because a nested run is
        wrapped from inside the enclosing `delegating` block. That is the same key the
        level's conversation, spend and start already ride on, and it is what lets a
        nested delegate's kept specialists hang off its own `DelegationFrame` rather
        than being lost with the run's own agent's flat list (agenticos#254).

        The whole registry, not this turn's new registrations only: a resume seeds the
        registry *before* the replay, so what it holds at the end is the seeded ones
        plus any the model added this turn, which is exactly what a second park must
        keep. One writer per key, and the stash is built fresh each turn - a run that
        ends without parking simply throws the snapshot away with the stash.
        """
        if self.registry is None:
            return
        key = None if self.depth == 0 else enclosing_tool_call_id()
        self.runtime.stash.registered[key] = [
            RegisteredSpecialist(
                name=config["name"],
                description=config["description"],
                instructions=config["instructions"],
                model=str(config.get("model", "")),
            )
            for config in self.registry.list_configs()
        ]

    def record_dynamic_definition(
        self, *, name: str, description: str, instructions: str, model: str
    ) -> None:
        """Remember a *kept* specialist, so a `task` that reaches it by name can carry it.

        Called for the two specialists a `task` addresses by name: one a
        `create_agent` just registered (`DelegatingToolset.call_tool`), and one
        re-registered from the stash on a resume (`_seeded_registry`). A one-shot
        `delegate` records nothing here - it owns its definition on the delegation
        (:attr:`Delegation.specialist`), for the collision agenticos#292 describes.

        The definition then rides the opening `SubagentStarted` frame (see
        :meth:`_definition_for` and :meth:`Delegation.ensure_started`), which is the
        only moment a surface can read it: nothing persists a dynamic specialist past
        the turn.
        """
        self._dynamic_definitions[name] = SpecialistDefinition(
            description=description, instructions=instructions, model=model
        )

    def _definition_for(self, delegation: Delegation) -> SpecialistDefinition | None:
        """The definition to announce with this delegation, wherever it is kept.

        A one-shot `delegate` owns its copy on the delegation itself, so a same-name
        sibling in the same turn cannot overwrite it (agenticos#292); a `task` to a
        `create_agent` specialist, and one re-registered on a resume, carry none of
        their own and are resolved by name from :attr:`_dynamic_definitions`. Prefer
        the delegation's own, fall back to the name.

        `None` for a configured delegate or an inline specialist, which own no
        definition and were never recorded - and that `None` is exactly what tells a
        surface the delegation is to something already keepable, needing no promote
        offer.
        """
        return delegation.specialist or self._dynamic_definitions.get(delegation.name)

    def current(self) -> Delegation | None:
        """The delegation whose tool call is executing in this task, if any."""
        return _CURRENT.get()

    def resuming(self) -> ResumedDelegation | None:
        """The place this delegation is being continued from, if it is being continued.

        Consulted by the stand-in agent rather than by the toolset, because the
        substitution is a *run* argument - the delegate's own history and the
        verdicts on its parked calls - and the stand-in is where a delegation's run
        arguments are already decided. The toolset would have to reach into the
        library's task machinery to do the same thing.

        Not consumed on read. Keyed by the `task` call, so a second delegation to
        the same delegate later in the run has a different key and starts fresh,
        while the library's own retry of *this* delegation legitimately continues
        from the same point.
        """
        delegation = _CURRENT.get()
        if delegation is None or delegation.tool_call_id is None:
            return None
        return self.runtime.stash.resuming.get(delegation.tool_call_id)

    async def close(self, delegation: Delegation, sink: SubagentEventSink | None) -> None:
        """Settle a delegation whose tool call has returned, or start watching it.

        A sync delegation is finished by the time its call returns, so this is
        where nearly every outcome is recorded. A background one is not: it is kept
        until its task reaches a terminal status, which `settle_background` looks
        for. *When* the settlement happens no longer decides what the delegation is
        recorded as spending - the ledger already knows which requests were its.

        A sync delegation whose call returned *without* an outcome is the third
        case, and it is not a background one: a sync delegate that stopped for a
        person. :meth:`settle` declines to record it - the continuation records the
        real outcome - but the panel a surface opened still has to close, and the
        fan-out slot still has to be released rather than the delegation being
        filed into `_background` where nothing would ever settle it (agenticos#173).
        `_narrate_parked` does the first; the `_running` decrement above did the
        second. Told apart from a background delegation still running by its handle:
        a parked one is `DEFERRED`, a running one is not.
        """
        self._running -= 1
        task_id = delegation.task_id
        if task_id is None:
            return
        if await self.settle(task_id, delegation, sink):
            return
        if self._parked(delegation, task_id):
            await self._narrate_parked(delegation, task_id, sink)
        else:
            self._background[task_id] = delegation

    def _parked(self, delegation: Delegation, task_id: str) -> bool:
        """Whether a sync delegation's unsettled call stopped for a person.

        The one shape :meth:`settle` refuses that is not "a background task still
        running": a sync delegate whose gated tool suspended, leaving its handle
        `DEFERRED`. A cancelled sync delegation is *not* this - its handle is still
        `RUNNING`, and it belongs in `_background` for :meth:`cancel_in_flight` to
        finish - which is why the status is checked rather than the mode alone.
        """
        handle = self.tasks.get_handle(task_id)
        return (
            delegation.mode == "sync"
            and handle is not None
            and handle.status is TaskStatus.DEFERRED
        )

    async def _narrate_parked(
        self, delegation: Delegation, task_id: str, sink: SubagentEventSink | None
    ) -> None:
        """Close the panel of a sync delegation that stopped for a person.

        A frame, never an outcome: nothing is recorded here (that is the whole point
        of `_terminal_status` answering `None` for a sync `DEFERRED`), and the
        continuation writes the run row when the person decides. `ensure_started`
        first, so a delegation that produced no stream events at all still opens its
        panel before this closes it - a close for a panel nobody opened is a panel a
        reader never learns about. Both frames carry the id the delegation is named
        by (`stable_id` across a park, else this turn's `task_id`), so a resume
        reopens this panel rather than the continuation opening a second one.
        """
        if sink is None:
            return
        public = delegation.stable_id or task_id
        await delegation.ensure_started(public, sink, self._definition_for(delegation))
        await sink(
            SubagentAwaitingApproval(
                task_id=public,
                subagent=delegation.name,
                depth=delegation.depth,
                **delegation.hidden,
            )
        )

    def cancel_in_flight(self) -> None:
        """Finish every delegation still going as cancelled, and report any that ignored it.

        Called from the capability's `wrap_run` before the last settlement, and
        what it exists for is the **sync** delegation of a cancelled turn - the
        default mode, and the one case nothing else covers. `asyncio.CancelledError`
        is a `BaseException`, so the library's `_run_sync` - whose every `except`
        names an `Exception` subclass - never touches the handle when a cancel
        travels through a blocking delegation; and `TaskManager.cancel_all` walks
        `tasks`, which a sync delegation has no entry in, only `handles`. So the
        handle stays `RUNNING`, :func:`_terminal_status` answers `None`,
        :meth:`close` files the delegation into `_background` as "still going" and
        :meth:`settle_background` leaves it there - which is all three failures
        `_terminal_status` exists to prevent, at once: the spend attributed to
        nothing, the fan-out slot never released, and the panel a surface opened
        never closed.

        One sweep on the way out of the run rather than an
        `except asyncio.CancelledError` at each entry point: there are three of
        those, and a `finally` on the run also covers every nesting level, because
        each level wraps its own run with its own journal.

        **A parked delegation is left untouched.** `TaskHandle.finish` records only
        the first terminal transition and `DEFERRED` is already terminal, so a
        delegate waiting on a person keeps that status and stays unrecorded - which
        is the point: the continuation records it when it answers.

        Walked handle-first rather than delegation-first so there is no branch for a
        handle the library has already evicted: there is nothing to finish, and
        :meth:`settle` reads a delegation whose handle is gone as nothing left to
        watch.

        The warning is the honest half of the guarantee. `cancel_all` waits at most
        `cancel_grace_seconds` and then logs and moves on, so a delegate whose
        cleanup swallowed the cancel is *still executing* once the row is written -
        writing into a workspace `finish` closed, and appending to a ledger whose
        `cost_usd` was already persisted. Nothing here can stop it; a line naming
        the delegation is what makes that state diagnosable rather than a cost that
        appears from nowhere.
        """
        for task_id, handle in self.tasks.handles.items():
            if task_id in self._background:
                handle.finish(
                    TaskStatus.CANCELLED, error="The run ended before this delegation finished"
                )
        outlived = [task_id for task_id, task in self.tasks.tasks.items() if not task.done()]
        if outlived:
            logger.warning("delegation_outlived_the_run", extra={"task_ids": outlived})

    async def settle_background(self, sink: SubagentEventSink | None) -> None:
        """Record every background delegation that has finished since the last look.

        Polled rather than pushed, at the two moments the answer is needed: before
        a fan-out check, so a finished task stops occupying a slot, and after the
        run, where the library has already cancelled and awaited whatever was
        still running.

        **The entry is claimed before anything is awaited**, and put back when the
        delegation turns out not to have finished. A plain `del` after the `await`
        was a check-then-act on a dict two coroutines reach: `_delegate` drains
        before its fan-out check and Pydantic AI runs several tool calls from one
        model response concurrently, so two delegations starting together both
        walked the same finished entry the moment the sink yielded. That wrote a
        second child `AgentRun` row for one delegation - double-billing the
        delegate's own monthly total - sent the panel a second `subagent_complete`,
        and raised `KeyError` out of `call_tool` *before* `journal.begin`, where
        nothing settles the delegation and the run dies. Putting the entry back is
        free: :meth:`settle` answers `False` without awaiting anything, so no
        delegation is ever missing from `in_flight` while it is still running.
        """
        for task_id in list(self._background):
            delegation = self._background.pop(task_id, None)
            if delegation is None:
                # A concurrent drain claimed this one and is recording it.
                continue
            if not await self.settle(task_id, delegation, sink):
                self._background[task_id] = delegation

    async def settle(
        self, task_id: str, delegation: Delegation, sink: SubagentEventSink | None
    ) -> bool:
        """Record one delegation if it has ended, answering whether it had.

        `False` means "still going": either the task is running, or it suspended
        on something needing a person, which is not an outcome to record.
        """
        handle = self.tasks.get_handle(task_id)
        if handle is None:
            # The library refused this delegation after resolving its handler but
            # before starting a task - a `chat_trace_id` it does not know. There
            # is no run to attribute anything to, and nothing to keep watching.
            return True
        status = _terminal_status(handle, delegation.mode)
        if status is None:
            return False
        error = _recorded_error(handle, delegation.name, task_id)

        # The id the delegation is *named* by, which is the one it streamed under
        # before any park - so its recorded outcome and its closing frame reach the
        # same panel across a resume. `task_id` above is the library's handle key,
        # which a continuation allocates fresh; see `Delegation.public_id`.
        public = delegation.stable_id or task_id
        spent = self._spent(delegation)
        # The row carries the *billed* share - a published delegate's own spend plus
        # its inline specialists', which the panel below keeps separate (agenticos#228).
        # The two are equal for a delegation with no inline specialist under it, and
        # for an inline specialist the recorder writes no row at all, so its billed
        # number (zero, since it bills to its ancestor) never reaches one.
        billed = self._billed(delegation)
        run_id = await self._record(
            DelegationOutcome(
                subagent=delegation.name,
                task_id=public,
                status=status,
                cost_usd=billed.cost_usd,
                input_tokens=billed.input_tokens,
                output_tokens=billed.output_tokens,
                cache_read_tokens=billed.cache_read_tokens,
                cache_write_tokens=billed.cache_write_tokens,
                cost_is_partial=billed.has_unpriced_models,
                partial_reason=(self._partial_reason(handle) if status == "completed" else None),
                loop_stopped=handle is not None and isinstance(handle.exception, ToolLoopStopped),
                agent_id=delegation.agent_id,
                agent_version_id=delegation.agent_version_id,
                error=error,
                # The delegation's own span, not this settlement. The library
                # stamps both when the delegate starts and when it ends, which for
                # a background one is well before the poll that collects it here.
                # `_span_start` reaches past this handle to the first segment's
                # start when the delegation parked and resumed; the end is always
                # this handle's, the last segment to settle.
                started_at=self._span_start(delegation, handle),
                ended_at=handle.completed_at,
            )
        )
        if sink is not None:
            await delegation.ensure_started(public, sink, self._definition_for(delegation))
            await sink(
                SubagentFinished(
                    task_id=public,
                    subagent=delegation.name,
                    depth=delegation.depth,
                    status=status,
                    run_id=run_id,
                    cost_usd=spent.cost_usd,
                    input_tokens=spent.input_tokens,
                    output_tokens=spent.output_tokens,
                    error=error,
                    **delegation.hidden,
                )
            )
        return True

    def stream_for(
        self, ctx: RunContext[AgentDeps], config: SubAgentConfig, task_id: str
    ) -> EventStreamHandler[AgentDeps] | None:
        """The event-stream handler for one delegation, labelled with its own task id.

        The library calls this once per delegation, synchronously, inside the tool
        call that started it - which is what makes it the place the task id
        becomes known to this platform at all. Stamping it on the delegation is
        therefore not a side effect of streaming: the recording path needs it too,
        and a delegation whose events nobody wants still has to be recorded.

        What the delegate writes passes the delegating run's output check first,
        when it has one. A text part with a blocked term ends the delegation
        before any of it is shown, and the delegating agent hears that it
        failed; its own answer is screened by the same check if it quotes one.

        Returns `None` - no streaming - when there is no sink on this run's deps,
        and when the delegation was started by something this capability does not
        intercept. Unlabelled frames are worse than none: a surface cannot tell
        whose panel they belong to.
        """
        return self.labelled_stream(ctx.deps.subagent_events, task_id)

    def labelled_stream(
        self, sink: SubagentEventSink | None, task_id: str
    ) -> EventStreamHandler[AgentDeps] | None:
        """The current delegation's event-stream handler, naming it `task_id` from here on.

        `stream_for` without the library's arguments, for an engine that hands the
        delegation's deps rather than its run context; see `stream_for`.
        """
        delegation = _CURRENT.get()
        if delegation is None:
            return None
        delegation.task_id = task_id
        if sink is None:
            return None
        # The delegation's public id, not the library's `task_id`: on a continuation
        # the library hands a fresh id, and streaming under it would open a second
        # panel beside the one this delegation left waiting for a person.
        # `delegation.task_id` above stays the library's - the live handle's key.
        public = delegation.stable_id or task_id
        labels = FrameLabels(
            task_id=public,
            subagent=delegation.name,
            depth=delegation.depth,
            hidden=delegation.hidden,
        )

        screen = self.runtime.output_screen

        async def stream(
            delegate_ctx: RunContext[AgentDeps], events: AsyncIterable[AgentStreamEvent]
        ) -> None:
            await delegation.ensure_started(public, sink, self._definition_for(delegation))
            if screen is not None:
                # The delegating run's output check, fresh for this delegation so
                # its released tail is the delegate's own (agenticos#2000).
                fresh = await screen.for_run(delegate_ctx)
                events = fresh.wrap_run_event_stream(delegate_ctx, stream=events)
            async for event in events:
                frame = frame_for(event, labels, delegate_ctx.deps)
                if frame is not None:
                    await sink(frame)

        return stream

    @contextmanager
    def delegating(self, delegation: Delegation) -> Generator[None]:
        """Make `delegation` the current one, for the library and for the ledger.

        Two context variables, set together because they are two halves of one
        fact - which delegation is running here - and any window in which only one
        of them held would attribute a request to a delegation the panel calls
        something else.

        A context manager so both are reset on the way out however the delegation
        ended: a leaked value would attach the next delegation's task id to this
        record, and book the parent's own later requests to a delegate that has
        already answered.
        """
        token = _CURRENT.set(delegation)
        try:
            # A published delegate has an `agent_runs` row and bills to itself; an
            # inline specialist (`agent_id is None`) has none, so its spend bills to
            # its nearest published ancestor - which is what `has_own_row=False`
            # tells `booked_to` to keep pointing at (agenticos#228).
            with booked_to(delegation.ledger_key, has_own_row=delegation.agent_id is not None):
                yield
        finally:
            _CURRENT.reset(token)

    def _mode_for(
        self, delegate: ResolvedSubagent | None, tool_args: dict[str, Any]
    ) -> Literal["sync", "async"]:
        """Whether this delegation blocks the parent or runs in the background.

        The spec decides, not the model. The library's `task` tool takes a `mode`
        argument defaulting to `"sync"`, so "the model chose sync" and "the model
        said nothing" are the same value - there is no way to honour both an
        author's setting and a model's choice, and the author's is the one that
        was reviewed. An author who wants the model to decide sets `auto`.

        `auto` is resolved here rather than left to the library, because
        `SubagentStarted.mode` has to be a concrete answer *before* the
        delegation runs: it is what tells a surface whether to keep the panel
        open after the parent has answered.
        """
        preferred = delegate.preferred_mode if delegate is not None else None
        wanted = preferred or self.mode
        if wanted != "auto":
            return wanted
        return decide_execution_mode(_characteristics(tool_args), _NO_PREFERENCE)

    async def _record(self, outcome: DelegationOutcome) -> UUID | None:
        """Hand a finished delegation to the runner, if there is one listening."""
        if self.runtime.record is None:
            return None
        return await self.runtime.record(outcome)

    def _spent(self, delegation: Delegation) -> DelegationSpend:
        """Everything one delegation has cost, this turn and every earlier one.

        The one place the two are added, read by both ends of a park: by
        :meth:`park`, so the next turn starts from a running total rather than from
        what this turn alone booked, and by :meth:`settle`, so the row written when
        the delegation finally ends describes the whole of it.

        `carried` is zero for every delegation that has not parked, which is nearly
        all of them - so this is the ledger share on the ordinary path, and the
        ordinary path is exactly :meth:`_share`.

        `has_unpriced_models` is OR'd rather than replaced, and that is the whole
        reason a park needs the flag at all: a delegate that made an unpriced
        request, parked on an approval and then resumed onto a priced model has a
        share this turn that is exact and a total that is a floor. Taking only this
        turn's answer would let the row claim a precise cost for money nobody
        priced.
        """
        share = self._share(delegation)
        return DelegationSpend(
            cost_usd=delegation.carried.cost_usd + share.cost_usd,
            input_tokens=delegation.carried.input_tokens + share.input_tokens,
            output_tokens=delegation.carried.output_tokens + share.output_tokens,
            has_unpriced_models=delegation.carried.has_unpriced_models or share.has_unpriced_models,
        )

    def _span_start(self, delegation: Delegation, handle: TaskHandle | None) -> datetime | None:
        """When this delegation first began, across every turn it has run in.

        The clock's counterpart to :meth:`_spent`, and read at the same two moments:
        by :meth:`park`, so the frame carries the earliest start into the next turn
        rather than restamping it, and by :meth:`settle`, so the row begins where the
        delegate first began. Unlike the cost the segments are *not* added - a
        delegation's honest start is its earliest, not the sum of its parts - so this
        is the earlier of what earlier turns carried (`carried_started_at`) and this
        segment's own (`handle.started_at`).

        Either may be `None`: `carried_started_at` for a delegation that never
        parked, and this segment's start when the handle is gone (the park branch
        that stashes without a handle) or telemetry never stamped one. A present
        start always wins over a missing one; both `None` reports `None`, and the
        recorder falls back rather than write a null.
        """
        this_segment = None if handle is None else handle.started_at
        carried = delegation.carried_started_at
        if carried is None:
            return this_segment
        if this_segment is None:
            return carried
        return min(carried, this_segment)

    def _billed(self, delegation: Delegation) -> SpendShare:
        """What this delegation's row is owed: its own spend and its inline specialists'.

        The counterpart to :meth:`_spent`, and read at the one place a *row* is
        written rather than a panel: :meth:`settle` hands this to the recorder as
        :class:`DelegationOutcome`, while :meth:`_spent` still fills the streamed
        frame. For a published delegate with no inline specialist below it the two
        are identical; they diverge only where an inline specialist's spend, stamped
        to the specialist for its panel, has to reach a month through its published
        ancestor (agenticos#228).

        The carried half is the ancestor's, kept across a park the way the panel
        spend is - a published delegate that parked with an inline specialist
        mid-flight resumes with its row's pre-park spend intact rather than short by
        what the specialist had already cost.
        """
        share = self._billed_share(delegation)
        carried = delegation.carried
        return SpendShare(
            cost_usd=carried.billed_cost_usd + share.cost_usd,
            input_tokens=carried.billed_input_tokens + share.input_tokens,
            output_tokens=carried.billed_output_tokens + share.output_tokens,
            cache_read_tokens=carried.billed_cache_read_tokens + share.cache_read_tokens,
            cache_write_tokens=carried.billed_cache_write_tokens + share.cache_write_tokens,
            has_unpriced_models=carried.billed_has_unpriced_models or share.has_unpriced_models,
        )

    def _share(self, delegation: Delegation) -> SpendShare:
        """What this delegation booked into the run's ledger, or zeros if nothing meters.

        A `None` ledger is a preview or a test, and zero is the honest answer
        there - reporting a cost nobody measured would be worse than reporting
        none.
        """
        ledger = self.runtime.ledger
        if ledger is None:
            return SpendShare()
        return ledger.share_of(delegation.ledger_key)

    def _billed_share(self, delegation: Delegation) -> SpendShare:
        """What bills to this delegation's row this turn, or zeros if nothing meters.

        The billed counterpart to :meth:`_share`: the same `None`-ledger fallback,
        read off :meth:`~app.agents.capabilities.budget.SpendLedger.billed_share_of`
        so an inline specialist's spend is inside its published ancestor's number
        rather than lost between the two (agenticos#228).
        """
        ledger = self.runtime.ledger
        if ledger is None:
            return SpendShare()
        return ledger.billed_share_of(delegation.ledger_key)


def _characteristics(tool_args: dict[str, Any]) -> TaskCharacteristics:
    """The task properties the model reported, as the library's auto mode reads them."""
    return TaskCharacteristics(
        estimated_complexity=tool_args.get("complexity") or "moderate",
        requires_user_context=bool(tool_args.get("requires_user_context")),
        may_need_clarification=bool(tool_args.get("may_need_clarification")),
    )
