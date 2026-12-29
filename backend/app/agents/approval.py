"""What is asked of a human, and what they can answer.

Deliberately *outside* the capability that enforces them. These types are the
contract between four parties: the gate raises the question, a surface carries
it to a person, the approvals service records what they said, and
`AgentDeps` carries the callback that joins them. Only one of those four is
the capability.

They lived in the gate's own module, which made `app/agents/deps.py` - the
module every capability imports - depend on a capability that imports it back.
The cycle survived only because the annotation hid behind `TYPE_CHECKING` and
a lazily-evaluated alias, with a comment apologising for it. Moving the types
down a layer, below both, removes the cycle rather than tiptoeing around it.

Of `app` this module imports the tool rules alone, which import no agent module.
"""

from collections.abc import Awaitable, Callable, Generator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol, runtime_checkable
from uuid import UUID

from app.agents.tool_rules import StandingConsent


class ApprovalMode(StrEnum):
    """How much a chat session wants to be asked, whatever the agent's spec says.

    The spec decides which tools are gated at publish time, per agent and per
    tool, and that is the right place for it: it is a statement about what the
    agent *is*. What it cannot express is the mood of one session - somebody
    working through twenty turns with an agent that gates three tools answers the
    same three questions every turn, and their only way out was to republish the
    agent and change it for everybody, permanently, to fix an afternoon (#925).

    The old wire value remains valid for saved runs and clients that offered
    consent only for optional approvals.

    Attributes:
        FOLLOW_AGENT: The spec decides, which is exactly today's behaviour and
            the default for a client that sends nothing.
        APPROVE_ALL: Legacy consent for optional approvals only.
        APPROVE_EVERYTHING: Explicit web chat consent. Every eligible gated call is
            granted without parking - and each one still writes its row, naming
            who consented, or a waived run would be indistinguishable from an
            agent nobody ever gated.
        ASK_ALL: Gate every tool the agent can reach, including the ones the spec
            left ungated. It only ever tightens, so it needs no permission and no
            ceiling - and it is the honest answer to "I do not trust this agent
            yet", which is the same person's other mood.
    """

    FOLLOW_AGENT = "follow_agent"
    APPROVE_ALL = "approve_all"
    APPROVE_EVERYTHING = "approve_everything"
    ASK_ALL = "ask_all"


@dataclass(frozen=True)
class ApprovalRequest:
    """One tool call put to a human.

    Carries the tool call id because that is what identifies the parked call
    when the run is resumed - the tool name is not unique within a run, and the
    arguments are not either.
    """

    capability_id: str | None
    """The capability that owns the tool, or `None` for one no capability does -
    an MCP server's. A stricter session or routine policy can produce the second: the spec-driven gate
    reaches capability tools alone, because an MCP tool's approval is a property
    of the connection. A person tightening their own session is asking about
    everything the agent can reach, which includes those."""

    tool_name: str
    tool_call_id: str
    tool_args: dict[str, Any]
    account: str | None = None
    """Which account of an MCP service the call acts as, where its binding names one -
    see `app.agents.mcp.ACCOUNT`."""

    capability_tool_id: str | None = None
    """The stable id the owning capability declares the tool under, or `None` for a
    tool no capability owns. `tool_name` is what the model called, which a binding
    may have renamed; a surface that words the call by tool reads this instead."""

    describe: Callable[[], Awaitable[dict[str, str] | None]] | None = field(
        default=None, compare=False, repr=False
    )
    """Names the ids in `tool_args` - `{"view": "Closed tickets"}` - as the run's
    person may see them, or `None` when the tool has no describer. Never raises, and
    answers `None` when describing failed.

    Lazy, so the channel awaits it only for a call it is about to record: a call it
    already has a decision for - a resumed run's - would pay a database session and
    up to the gate's timeout for a description nobody reads. Shown beside the
    arguments, never instead of them: the arguments are what runs."""

    routine_consented_by: UUID | None = None
    """A human named by the trusted routine policy for this exact action."""

    always_asks: bool = False
    """Require a personal decision, including explicit full web chat consent.

    Remembered tool choices, legacy optional waivers and routine consent
    cannot authorize these calls."""

    gated_by_spec_alone: bool = False
    """Whether the agent's own tool policy is all that put this call in front of a
    person: no session that asks about everything, no routine's "Ask first", no
    always-asking tool, no script continuation. Only such a call may be approved by
    the agent's approval reviewer; a floor a person or a routine set stays theirs."""

    platform_call: bool = False
    """Whether the tool is one of the platform's own, as the platform binding marked
    its definition - see `app.agents.mcp.PLATFORM_TOOL`. Never read off the name."""

    required_by_org: bool = False
    """Whether an organization's tool rule asks for a person's answer to this call.

    No consent given in advance answers for it, except the rule's own: full chat consent,
    a remembered choice, a routine's **Run freely** and the approval reviewer all leave it
    to a person. Apart from `always_asks`, because a voice call and a live card may still
    decide it."""

    rule_consent: StandingConsent | None = None
    """The standing consent that answers the organization's rules for this call, when they
    are all that asks about it."""

    approved_in_run: tuple[str, ...] | None = None
    """Set when pydantic-ai runs this call again as approved within the run: the run's
    capabilities that can approve a deferred call, by class name. `None` otherwise.

    Never authority by itself - a resume replays every parked call as approved, the
    rejected ones too - so the channel reads it only for a call it already recorded in
    this run, which a resumed call never is."""


@dataclass(frozen=True)
class ApprovalGranted:
    """A human authorised the call, against these arguments."""

    tool_args: dict[str, Any]

    decided_by: UUID | None = None
    """The member who decided it, for a run that acts as its agent: an approved table
    write runs as them. `None` for a standing consent, which no member decided."""

    on_result: Callable[[object | None], None] | None = None
    """Told what the call returned once it has run, or `None` when it raised: a step
    of an approved plan settles before the plan's next step may run (#3959 review)."""

    on_card: bool = False
    """Whether a person decided it on an approval card, which named the call to them."""

    by_person: bool = False
    """Whether a person answered this very call, on a card or aloud, rather than a consent
    given in advance or the approval reviewer."""

    withdraw: Callable[[], None] | None = field(default=None, compare=False)
    """Takes the call out of the run's record as approved, for one that a rule then kept
    from running. `None` where a person's answer is the record, or a plan counts it."""

    def call_off(self) -> None:
        """Tell whoever granted the call that it does not run after all."""
        if self.on_result is not None:
            self.on_result(None)
        if self.withdraw is not None:
            self.withdraw()


@dataclass(frozen=True)
class ApprovalRejected:
    """A human refused the call."""

    note: str | None = None

    on_card: bool = False
    """Whether a person decided it on an approval card, which named the call to them."""


@dataclass(frozen=True)
class ApprovalPending:
    """Nobody has decided yet, so the run cannot continue."""


# A union rather than one class with a status field: "granted without arguments"
# and "rejected with arguments" are states that should not be expressible.
ApprovalDecision = ApprovalGranted | ApprovalRejected | ApprovalPending


@runtime_checkable
class PlanSteps(Protocol):
    """A channel that keeps an approved plan's place (#3959 review).

    A plan lists calls that need no approval beside ones that do. Those run without
    reaching the channel, so it is told of each: one that is the plan's next step
    takes its place, or the next step that asks would still point at it.
    """

    async def ran_unasked(self, request: ApprovalRequest) -> Callable[[object | None], None] | None:
        """Count `request` as its plan's next step, returning what to tell of its
        result, or `None` when no approved plan lists it next."""
        ...


_unseen_by_judge: ContextVar[str | None] = ContextVar("call_unseen_by_judge", default=None)


@contextmanager
def left_to_a_person(tool_call_id: str) -> Generator[None]:
    """Make the approval gate ask a person about this one call, for the block's duration.

    Opened by the tool-call judge around the gate for a call whose arguments it could
    not show its model whole. Bound to the call, so a call made inside this one, such
    as a delegate's, is not asked about for it.
    """
    token = _unseen_by_judge.set(tool_call_id)
    try:
        yield
    finally:
        _unseen_by_judge.reset(token)


def needs_a_person(tool_call_id: str) -> bool:
    """Whether the call now at the gate was left to a person by the tool-call judge."""
    return _unseen_by_judge.get() == tool_call_id


_by_person: ContextVar[tuple[str, dict[str, Any]] | None] = ContextVar(
    "call_approved_by_a_person", default=None
)


@contextmanager
def approved_by_a_person(tool_call_id: str, args: dict[str, Any]) -> Generator[None]:
    """Mark the call now running as answered by a person, against these arguments.

    Opened by the approval gate around a tool that may ask about its own call as well. The
    channel gives each decision once, so without it the tool would ask the same person the
    same question for as long as they kept saying yes.
    """
    token = _by_person.set((tool_call_id, args))
    try:
        yield
    finally:
        _by_person.reset(token)


def person_approved(tool_call_id: str, args: dict[str, Any]) -> bool:
    """Whether a person already allowed this call with exactly these arguments."""
    return _by_person.get() == (tool_call_id, args)


@runtime_checkable
class JudgedCalls(Protocol):
    """A channel that records a tool-call judge's refusals and knows a person's decisions.

    The judge asks before the gate, so it has to know which calls are not its to
    judge any more, and its refusal has to land in the approvals queue beside a
    person's, decided by the judge rather than by anybody's click.
    """

    def already_decided(self, request: ApprovalRequest) -> bool:
        """Whether the run already holds a decision on `request`'s call: a person's, for a
        resume that replays it, or a grant given inside the run, for a released call's replay."""
        ...

    def record_judged_refusal(self, request: ApprovalRequest, *, judge: str) -> None:
        """Record `request`'s call as refused by the tool-call judge `judge`."""
        ...


@runtime_checkable
class ReviewedRelease(Protocol):
    """A channel that lets an in-run approval reviewer decide a call it parked.

    The only way something inside the run may approve a gated call: the channel
    records the decision, so the call's row names the reviewer and the replay runs
    the parked arguments once. Anything else that approves inside the run is
    refused by the channel.
    """

    def reviewable(self, tool_call_id: str) -> dict[str, Any] | None:
        """The arguments `tool_call_id` parked with, which a release would run, when
        `release_reviewed` would release it; `None` otherwise. Asked before the
        reviewer spends a model call on it, and what the reviewer is shown."""
        ...

    def release_reviewed(self, tool_call_id: str, *, reviewer: str) -> bool:
        """Approve the parked call `tool_call_id` as `reviewer`. `False` when it is not
        this run's to release: not parked at the asking level, or a call that only a
        person may approve."""
        ...


NOBODY_WAITS = (
    "nobody is following this run to approve it. Do not wait for a decision: finish the "
    "rest of the work, and put what this call would have sent, written or saved in your "
    "answer, word for word, so the person can do it themselves"
)
"""Why an unattended run's gated call was refused rather than parked (#3959)."""

NOBODY_ANSWERS = (
    "Nobody is following this run to answer. Do not wait for an answer: make a reasonable "
    "choice, say which one you made, and finish the rest of the work."
)
"""What an unattended run's model reads for a question nobody is there to answer."""

NOBODY_IN_AN_EVAL = "an evaluation run cannot ask anyone to approve it"
"""Why an isolated eval's gated call was refused: it never has anybody to ask."""

NOBODY_ANSWERS_IN_AN_EVAL = (
    "An evaluation run cannot ask anyone a question. Do not wait for an answer: make a "
    "reasonable choice, say which one you made, and finish the rest of the work."
)
"""What an isolated eval's model reads for a question it cannot put to anyone."""


def refusal(tool_name: str, reason: str) -> str:
    """What the model reads when a gated call does not happen.

    Phrased as a final outcome rather than an error: a model that reads "failed"
    retries, and retrying a rejected side effect is how an agent sends the email
    a person just said no to.
    """
    return (
        f"'{tool_name}' was not performed: {reason}. "
        "This is final - do not call it again. "
        "Tell the user what you were about to do and that it needs a person to approve it."
    )


def rule_refusal(tool_name: str) -> str:
    """What the model reads for a call the organization's rules refuse.

    Neither the arguments nor the rule: the refusal goes into a conversation that other
    people's text may reach, and what a rule compares is the organization's to know.
    """
    return (
        f"'{tool_name}' was not performed: the organization's rules do not allow this call. "
        "This is final and nobody can approve it - do not call it again. Continue without "
        "it, and tell the user what you were about to do and that the organization's rules "
        "do not allow it."
    )


def rule_asks_now(tool_name: str) -> str:
    """What the model reads when a rule began to ask about a call that nobody was asked about.

    Unlike a refusal it is not final: the next call is the one a person answers.
    """
    return (
        f"'{tool_name}' was not performed: the organization's rules changed and now need a "
        "person's approval for this call. Call it again with the same arguments to ask for it."
    )
