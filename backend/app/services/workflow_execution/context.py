"""Execution context available to a node handler while the dispatcher calls it.

`app.workflows.contracts.definition.NodeHandler` is frozen by #1786 at
`(config, input) -> NodeResult`, and #1788 does not change it - a handler
that needs to know *which* run and node instance it is executing as (a later
issue's `agent.run` handler, to build an `ApprovalChannel` whose resume token
the dispatcher can find its way back to) reads it from here instead, the same
way `app.agents.capabilities.budget.booked_to`/`_active_ledger` already give a
tool call its ledger without a second parameter every other tool would have
to ignore.

Two directions, both scoped to one dispatch call by `dispatching_as`:

- **In** - `current()` is what a handler is executing *as*: which run, which
  node, which attempt, and the `Principal` resolved at this dispatch (from
  `WorkflowRun.execution_principal_user_id`, never a request that no longer
  exists by the time a parked node wakes), plus what the run was started with
  (`run_input`, `triggered_by`) for `core.input` to hand the graph.
- **Out** - `report_waiting_agent_run` is how a handler that parks on
  `ApprovalGate` tells the dispatcher which `agent_runs` row `NodeRun.
  waiting_agent_run_id` must point at, `report_cost` is how a handler
  that spends money says how much, `report_run_output` is how
  `core.output` names the run's answer, `report_webhook_response` is how
  `webhook.respond` names what its delivery is answered with, and
  `report_agent_stop` is how a stopped agent says whether its last call is
  accounted for. `NodeResult` (#1786's frozen contract)
  carries none of them, so they travel beside the return value rather than in it.
"""

from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any
from uuid import UUID

from app.services.authz.types import Principal
from app.services.workflow_execution import budget
from app.workflows.contracts.io import RunSource
from app.workflows.contracts.script import ScriptResume


@dataclass(slots=True)
class ClaimState:
    """Whether the dispatch claim this handler runs under is still held.

    The worker renews the claim's lease while the handler runs and sets
    `lost` once a renewal finds the claim reclaimed, closed or cancelled.
    From then on nothing the handler returns will be accepted, so a handler
    doing long work can read this and stop early.
    """

    lost: bool = False


@dataclass(frozen=True, slots=True)
class ChatSource:
    """The admitted chat turn; missing IDs mean its source was deleted."""

    conversation_id: UUID | None
    message_id: UUID | None


@dataclass(frozen=True, slots=True)
class ButtonWake:
    """A posted card woke on a reply or on its deadline (choice is None)."""

    choice: str | None
    message_id: str | None


@dataclass(frozen=True, slots=True)
class DispatchContext:
    """Everything a node handler may need to know about where it is running."""

    organization_id: UUID
    workflow_run_id: UUID
    node_run_id: UUID
    node_instance_id: UUID
    attempt_no: int
    auth: Principal
    resumed_agent_run_id: UUID | None
    """The `agent_runs.id` this node previously parked on, when this attempt
    is a wake rather than a first try - `NodeRun.waiting_agent_run_id` as it
    stood when this attempt was dispatched. A handler that calls
    `AgentRunnerService` reads this to choose `resume` over `run`: calling
    `run` again on a wake would silently drop an approved call by re-sending
    the original prompt to a fresh agent."""
    button_wake: ButtonWake | None = None
    script_resume: ScriptResume | None = None
    """Saved state and result for the workflow interpreter after a child action finishes."""
    claim: ClaimState = field(default_factory=ClaimState)
    workflow_id: UUID | None = None
    """The workflow this run executes - what a node checks a recipient's reach against."""
    run_input: dict[str, Any] = field(default_factory=dict)
    """What the run was admitted with - `WorkflowRun.input`, frozen at start."""
    triggered_by: str = "api"
    """Which surface admitted the run - `WorkflowRun.triggered_by`."""
    timezone: str = "UTC"
    """The run's timezone - `WorkflowRun.timezone`, the workflow's when it was
    admitted - that a date step writes a moment in when it names none."""
    budget_remaining: Decimal | None = None
    """Remaining workflow funds frozen for this dispatch; None means no run cap."""
    idempotency_key: str = ""
    """This attempt's `NodeAttempt.idempotency_key` - stable across retries of the
    same logical operation, distinct across loop iterations. What a node sends
    as its call's dedup header, or writes as its own row's unique key."""
    arrived_output: dict[str, Any] | None = None
    """For a `control` node, the output of the one predecessor whose edge
    brought the run here - what `logic.merge` passes on, since it may bind to
    neither of its branches. `None` for every other node."""
    arrived_branches: dict[str, dict[str, Any] | None] | None = None
    """For a `logic.merge` that waits for all its branches, the output of each by its
    key (`logic_merge.branch_keys`) - `None` for a branch that did not run. `None` for
    every other node."""
    public_origin: bool = False
    """Whether nobody answers for the run's input, though it executes as a principal.

    True for a run admitted through an external door (`dispatcher.PUBLIC_TRIGGERS`),
    and for every run in the chain such a run starts: a child run, a failure run, a
    table trigger's run caused by its write, and a retry of any of them - all read
    the causing run's stored flag. Also true for a table trigger's run started by a
    write that had no person behind it, a widget visitor's agent run among them. An
    agent step under it runs with no person behind it."""
    source_conversation_id: UUID | None = None
    """The chat destination authorized at admission; never a payload-supplied id."""
    chat_source: ChatSource | None = None
    """Server-written provenance, preserved across retries and called workflows."""
    test_chat_key: UUID | None = None
    """An opaque test-session token, namespaced by the workflow and principal."""
    nested: bool = False
    """Loop invocations keep separate agent histories and workspaces."""
    impersonated: bool = False
    """Whether an administrator started this run's chain while impersonating its principal -
    `WorkflowRun.impersonated`. An agent step under it carries the fact onto its run."""
    source: RunSource | None = None
    """The page the run was started from - `WorkflowRun.source_artifact_id` and
    `source_version_number`, written by the server, never by the run's input."""
    resuming_wait: bool = False
    """Whether a prior dispatch parked this node and committed a resume token."""
    previous_effect_not_started: bool = False
    """Whether the previous attempt recorded proof that it never sent the effect."""

    def acting_principal(self) -> Principal:
        """The principal this dispatch acts as."""
        return self.auth


@dataclass(slots=True)
class _Outbox:
    """What a handler reports back, out of band, during one dispatch call."""

    waiting_agent_run_id: UUID | None = None
    cost: Decimal = Decimal(0)
    cost_is_partial: bool = False
    run_output: dict[str, Any] | None = None
    webhook_response: dict[str, Any] | None = None
    agent_stop_unknown: bool | None = None


_current: ContextVar[DispatchContext | None] = ContextVar("workflow_dispatch_context", default=None)
_outbox: ContextVar[_Outbox | None] = ContextVar("workflow_dispatch_outbox", default=None)


class DispatchScope:
    """The context manager `dispatching_as` returns.

    A class rather than `@contextmanager` because the dispatcher needs to
    read `waiting_agent_run_id` *after* the block has run the handler but
    before the context variables are gone - a generator-based manager has
    nothing left to read from once it has resumed past its `yield`.
    """

    __slots__ = ("_context", "_context_token", "_outbox", "_outbox_token")

    def __init__(self, context: DispatchContext) -> None:
        self._context = context
        self._outbox = _Outbox()
        self._context_token: Token[DispatchContext | None] | None = None
        self._outbox_token: Token[_Outbox | None] | None = None

    def __enter__(self) -> DispatchScope:
        self._context_token = _current.set(self._context)
        self._outbox_token = _outbox.set(self._outbox)
        return self

    def __exit__(self, *_exc_info: object) -> None:
        if self._context_token is not None:
            _current.reset(self._context_token)
        if self._outbox_token is not None:
            _outbox.reset(self._outbox_token)

    @property
    def waiting_agent_run_id(self) -> UUID | None:
        return self._outbox.waiting_agent_run_id

    @property
    def cost(self) -> Decimal:
        return self._outbox.cost

    @property
    def cost_is_partial(self) -> bool:
        return self._outbox.cost_is_partial

    @property
    def run_output(self) -> dict[str, Any] | None:
        return self._outbox.run_output

    @property
    def webhook_response(self) -> dict[str, Any] | None:
        return self._outbox.webhook_response

    @property
    def agent_stop_unknown(self) -> bool | None:
        """`None` unless the step's agent was stopped; then whether its outcome is unknown."""
        return self._outbox.agent_stop_unknown


def dispatching_as(context: DispatchContext) -> DispatchScope:
    """Make `context` available to whatever a node handler calls, for its duration."""
    return DispatchScope(context)


def active() -> DispatchContext | None:
    """The context of the node handler running now, or None outside one.

    For code a node handler reaches that also runs elsewhere - a record write
    made by a workflow step, by the console or by an agent - and records which
    workflow run caused it only when there is one.
    """
    return _current.get()


def current() -> DispatchContext:
    """The context of the node handler currently running.

    Raises:
        RuntimeError: Called outside `dispatching_as` - a programming error,
            since only the dispatcher ever calls a node handler.
    """
    context = _current.get()
    if context is None:
        raise RuntimeError("No workflow dispatch context is active")
    return context


def report_waiting_agent_run(agent_run_id: UUID) -> None:
    """A handler that parks on `ApprovalGate` calls this before returning
    `Waiting(reason="approval", ...)`, so the dispatcher can link the
    `NodeRun` it is settling to the `agent_runs` row the wake-up needs to
    find. A no-op outside `dispatching_as` rather than a `RuntimeError`: a
    handler under test with no dispatcher around it should not have to stub
    this out to exercise its own approval path.
    """
    outbox = _outbox.get()
    if outbox is not None:
        outbox.waiting_agent_run_id = agent_run_id


def report_cost(amount: Decimal, *, partial: bool = False) -> None:
    """Book `amount` against the run this handler is executing for.

    Call it for every spend, including one made before the handler goes on to
    fail: the dispatcher books whatever was reported onto the run and the
    attempt when it settles, on the failed and uncertain paths as much as the
    completed one - and onto the run and the attempt even when the result
    itself arrives too late to be accepted - and the run's next dispatch is
    refused once the total reaches the workflow's budget. Reports add up. `partial=True` says `amount` is a floor
    rather than an exact figure (a price the snapshot did not know), and marks
    the run's total a floor too.

    A no-op outside `dispatching_as`, for the same reason
    `report_waiting_agent_run` is one.

    A total past what the cost columns hold is capped there and marked
    partial, so it still stops the run at its budget rather than failing to
    be recorded.

    Raises:
        ValueError: `amount` is negative - a spend cannot give money back - or
            not a finite number.
    """
    if not Decimal(amount).is_finite():
        raise ValueError("A reported cost must be a finite amount")
    if amount < 0:
        raise ValueError("A reported cost cannot be negative")
    outbox = _outbox.get()
    if outbox is not None:
        outbox.cost, capped = budget.saturating_add(outbox.cost, amount)
        outbox.cost_is_partial = outbox.cost_is_partial or partial or capped


def report_run_output(output: dict[str, Any]) -> None:
    """Name `output` as the run's answer - what `core.output` does with its input.

    Recorded on the run only if this attempt completes and is accepted: a
    result that arrives after the claim was lost, or a node that fails after
    calling this, leaves the run's output as it was. A later call in the same
    attempt replaces an earlier one. A no-op outside `dispatching_as`, like
    the other reports.
    """
    outbox = _outbox.get()
    if outbox is not None:
        outbox.run_output = output


def report_webhook_response(response: dict[str, Any]) -> None:
    """Name `response` as what the delivery that started the run is answered with.

    Recorded on the run as `report_run_output` records an output - only if this
    attempt completes and is accepted - and only if the run has not answered
    already: the first respond step to complete is the one the sender gets.
    """
    outbox = _outbox.get()
    if outbox is not None:
        outbox.webhook_response = response


def report_agent_stop(*, outcome_unknown: bool) -> None:
    """Say the agent run this handler is executing was stopped before it answered.

    The dispatcher settles the attempt from this rather than from what the handler
    makes of a cancelled run: as stopped, or - when a call that may have acted was cut
    off - as uncertain. A no-op outside `dispatching_as`, like the other reports.
    """
    outbox = _outbox.get()
    if outbox is not None:
        outbox.agent_stop_unknown = bool(outbox.agent_stop_unknown) or outcome_unknown
