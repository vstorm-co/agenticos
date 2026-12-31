"""Agent runs and the approvals that pause them.

A run is the unit everything else hangs off: it is what a user waits on, what a
budget is charged to, what a trace is attached to, and what an approval belongs
to. It records the *version* it executed, not just the agent, so the question
"why did it answer that" stays answerable after the agent has been rewritten.

Costs are stored on the run rather than in a separate ledger table. A run is
already the natural grain - one row per thing a person can point at - and a
per-request table would be a hundred times the volume for a level of detail the
trace in Logfire already holds.
"""

import enum
import uuid
from collections.abc import Collection
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    DDL,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    and_,
    case,
    event,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, column_property, mapped_column

from app.core.exceptions import ValidationError
from app.db.base import Base, TimestampMixin
from app.db.chat_json import ChatJSONB


class RunStatus(enum.StrEnum):
    """Where a run ended up.

    `AWAITING_APPROVAL` is a real terminal-ish state, not a transient one: the
    run is parked until a human decides, which may be tomorrow. `BUDGET_EXCEEDED`,
    `GUARDRAIL_BLOCKED` and `LOOP_STOPPED` are separated from `FAILED` for the same reason - each
    is not a malfunction but the platform working, and an operator filtering for
    problems should not have to wade through them. A guardrail that redacted rather
    than blocked leaves no trace here: the run `COMPLETED`, which is the point.
    """

    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    AWAITING_APPROVAL = "awaiting_approval"
    AWAITING_ANSWER = "awaiting_answer"
    """Parked on an unanswered `ask_user` question (#2064).
    It resumes when they answer and ends, the agent told so, after a day."""
    BUDGET_EXCEEDED = "budget_exceeded"
    GUARDRAIL_BLOCKED = "guardrail_blocked"
    LOOP_STOPPED = "loop_stopped"
    """Stopped for looping on its tool calls after it was warned (#2086)."""

    @classmethod
    def parse_csv(cls, raw: str | None) -> list[str] | None:
        """A comma-separated status filter, validated against the known values.

        An unknown value is refused by name rather than ignored: a filter that
        silently matches nothing looks exactly like an organization with nothing
        wrong.
        """
        if raw is None:
            return None
        values = [part.strip() for part in raw.split(",") if part.strip()]
        known = {member.value for member in cls}
        unknown = sorted(set(values) - known)
        if unknown:
            raise ValidationError(
                message="Unknown run status",
                details={"unknown": unknown, "expected": sorted(known)},
            )
        return values or None


class RunSurface(enum.StrEnum):
    """Where a run came from. The same agent, many faces.

    **Every member here is assigned by something, and that is a rule rather than
    an observation.** This is a public vocabulary: anything that enumerates it
    offers a filter, so a value nobody writes is a filter that answers with
    nothing on every deployment for ever - and a reader reasonably concludes that
    scheduled runs exist and none have happened yet. `PLAYGROUND` is absent for
    exactly that reason (#207); `SCHEDULE` was too until agenticos#44 gave it a
    writer - the agent-triggers heartbeat stamps every run it fires, so the member
    now earns its place.

    `EMBED` is the other half of the same lesson from the other direction. It did
    not exist, so an embedded-widget run was stamped `WEB` - and a widget on a
    client's public site and an employee in the dashboard are not the same thing
    to anybody asking how the product is used (#208).

    A delegation is deliberately not one of them: a Slack mention that delegated
    to a researcher is still Slack, and adding a member here would make "where
    did this come from" and "was this delegated" the same column with room for
    only one answer. `parent_run_id IS NOT NULL` is the second question, and it
    is the one people actually ask.
    """

    WEB = "web"
    EMBED = "embed"
    API = "api"
    SLACK = "slack"
    TELEGRAM = "telegram"
    MATTERMOST = "mattermost"
    # Another system's agent sent it a task over A2A (#2092).
    A2A = "a2a"
    TEAMS = "teams"
    SMS = "sms"
    EMAIL = "email"
    IMESSAGE = "imessage"

    WHATSAPP = "whatsapp"
    DISCORD = "discord"
    MATRIX = "matrix"
    GOOGLE_CHAT = "google_chat"
    ZALO = "zalo"
    FEISHU = "feishu"
    # A run nobody typed into: the agent-triggers heartbeat fired it on a
    # schedule. The one member here assigned by a machine rather than a surface a
    # person reached the agent through (agenticos#44).
    SCHEDULE = "schedule"
    # Kept apart so a filter can leave evaluation out of production traffic.
    EVAL = "eval"
    # A workflow's `agent.run` step: the run a graph asked for, at the version the
    # step pins, as the workflow run's principal (#1789).
    WORKFLOW = "workflow"
    # Work the platform did for a person on its own initiative, in the background
    # (#2301): noticing a request they keep repeating, writing their first
    # messages. Metered against the organization's per-person proactivity limit.
    FOLLOW_UPS = "follow_ups"
    """Optional next-step generation after a saved answer; never an active chat turn."""
    PROACTIVE = "proactive"
    # An agent filling a table column's cells, one run a cell (#3900), as the member
    # who set the column up.
    TABLE = "table"


# The chat platforms a person reaches an agent through. A run parked on one of
# them can be continued in the chat it was asked in.
CHANNEL_SURFACES = frozenset(
    {
        RunSurface.SLACK,
        RunSurface.TELEGRAM,
        RunSurface.MATTERMOST,
        RunSurface.TEAMS,
        RunSurface.DISCORD,
        RunSurface.MATRIX,
        RunSurface.GOOGLE_CHAT,
        RunSurface.FEISHU,
        RunSurface.SMS,
        RunSurface.EMAIL,
        RunSurface.IMESSAGE,
        RunSurface.WHATSAPP,
        RunSurface.ZALO,
    }
)


class RunKind(enum.StrEnum):
    """Whose work a run is, as far as its surface alone can say.

    `USE` is a person asking an agent for something. `AUTOMATION` is an agent
    working because somebody set it up to: a routine, a table column, a workflow.
    `PLATFORM` is what the platform does on its own to look after people, and
    `MEASUREMENT` an eval. The marks on the run refine it - a watch works in the
    background on the platform's surface, and a check of it that found something is
    an agent's own work - so ask `platform_work` and `own_use` in
    `app.repositories.agent_run` rather than this mapping.
    """

    USE = "use"
    AUTOMATION = "automation"
    PLATFORM = "platform"
    MEASUREMENT = "measurement"


KIND_OF_SURFACE: dict[RunSurface, RunKind] = {
    RunSurface.WEB: RunKind.USE,
    RunSurface.EMBED: RunKind.USE,
    RunSurface.API: RunKind.USE,
    RunSurface.A2A: RunKind.USE,
    **dict.fromkeys(CHANNEL_SURFACES, RunKind.USE),
    RunSurface.SCHEDULE: RunKind.AUTOMATION,
    RunSurface.WORKFLOW: RunKind.AUTOMATION,
    RunSurface.TABLE: RunKind.AUTOMATION,
    RunSurface.PROACTIVE: RunKind.PLATFORM,
    RunSurface.FOLLOW_UPS: RunKind.PLATFORM,
    RunSurface.EVAL: RunKind.MEASUREMENT,
}
"""Every surface has a kind: one without would leave its runs out of what people use."""


class ProactiveWork(enum.StrEnum):
    """What a run on the `proactive` surface was: three kinds of work share it.

    `WATCH_CHECK` is an agent's look through somebody's watch, `CHANNEL_REPLY` its own
    message in a channel it watches, and `PLATFORM_WORK` what the platform did on its
    own to look after people. A run carries it as `AgentRun.surface_name`.
    """

    WATCH_CHECK = "watch_check"
    CHANNEL_REPLY = "channel_reply"
    PLATFORM_WORK = "platform_work"


class PlatformWorkKind(enum.StrEnum):
    """Which of the platform's own jobs a run of platform work did.

    Together they hold all of it: `OTHER` is a run that no job put its name on, such as
    one recorded before runs carried a role. `WATCH_CHECK` is only a check that found
    nothing, as any other is the agent's work.
    """

    DAILY_BRIEFING = "daily_briefing"
    MEMORY_MAINTENANCE = "memory_maintenance"
    CHANNEL_DECISION = "channel_decision"
    FOLLOW_UPS = "follow_ups"
    WATCH_CHECK = "watch_check"
    OTHER = "other"


class RunOrder(enum.StrEnum):
    """What run history is sorted by.

    A closed set, rather than a column name a caller supplies: an `ORDER BY`
    assembled from a query string is an injection surface, and these are the
    orders the page has a reason to offer - the feed, the slowest, the most
    expensive and the heaviest. Newest-first is the default because run history
    is read as a feed.

    Here beside the statuses rather than with the query it parameterises, because
    it is vocabulary about a run: a route validates a query parameter against it
    and a repository turns it into an `ORDER BY`, and neither owns it.
    """

    STARTED_AT = "started_at"
    DURATION = "duration"
    COST = "cost"
    TOKENS = "tokens"


class RunRating(enum.StrEnum):
    """Which way a run's answer was rated, as run history asks about it.

    `DOWN` is the reason this exists: `message_ratings` holds a thumb and an
    optional comment per assistant message, and it is the highest-signal
    debugging queue the platform will ever have - the answers real people said
    were wrong, in their own words. Nothing below the app admin could reach any
    of it, which is what makes "quality fell four points" a number nobody can
    act on. `UP` is here because it costs one comparison and "what did people
    like" is the same question from the other side.
    """

    UP = "up"
    DOWN = "down"


class RunSource(enum.StrEnum):
    """Whose work a run was, as Activity's Source filter asks.

    `CONVERSATION` is what a person, a client, a schedule, a workflow or a table asked
    an agent for: every run but an eval's and platform work. `PERSON` is the part of it
    that the person a run names started themselves, which is what the dashboard counts as
    their use. `EVALUATION` is one of the organization's agents answering an eval case -
    an eval run, Improve measuring a candidate, or a workflow step tried on its cases.
    `SYSTEM` is a platform agent (`AgentKind` other than `AGENT`) at work: the judge, the
    improver, the knowledge-gap classifier and drafter, the case generator.
    `PLATFORM_WORK` is what the platform did on its own to look after people and a watch's
    checks that found nothing, a run that waits for a person's decision included.
    """

    CONVERSATION = "conversation"
    PERSON = "person"
    EVALUATION = "evaluation"
    SYSTEM = "system"
    PLATFORM_WORK = "platform_work"


class PartialReason(enum.StrEnum):
    """Why a `COMPLETED` run's answer is only part of what was asked for.

    Declared in precedence order: when several apply, the first wins. The cause
    comes before its consequences - a run that wrapped up at the step limit also
    skipped verification, and "stopped at the limit" is the reason worth showing.
    """

    REQUEST_LIMIT = "request_limit"
    TOOL_CALLS_LIMIT = "tool_calls_limit"
    GOAL_UNMET = "goal_unmet"
    UNVERIFIED = "unverified"


def winning_partial_reason(reasons: Collection[PartialReason]) -> PartialReason | None:
    """Pick the reason to store from every one that applies, by precedence.

    Returns `None` for an empty set. Run events keep the full set; the column
    holds this one.
    """
    for reason in PartialReason:
        if reason in reasons:
            return reason
    return None


class AgentRun(Base, TimestampMixin):
    """One execution of one agent version."""

    __tablename__ = "agent_runs"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    improvement_run_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("improvement_runs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    agent_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("agents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Kept even if the version is later deleted: a run must not lose the record
    # of what it executed.
    agent_version_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("agent_versions.id", ondelete="SET NULL"),
        nullable=True,
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # Whether `user_id` above is a real initiator or the publisher standing in
    # for one (`AuthContext.subject_is_publisher_fallback`, #788) - a widget,
    # a hosted page or an unlinked channel message runs as whoever published
    # the surface, not as the anonymous visitor in front of it. A consumer
    # reading `user_id` back without this flag cannot tell the two apart,
    # which is how #1598's run-finished notifications ended up emailing a
    # public embed's publisher after every anonymous visitor's run.
    initiated_by_publisher_fallback: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )
    # On a workflow step's run and what it delegated: a person started the workflow.
    # `user_id` is the member it runs as whoever started it. Null means not such a run,
    # or not known.
    workflow_started_by_person: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # The run acted as its agent with only its spec's grants; `user_id` is NULL.
    runs_as_agent: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )
    # The scopes of the API key that started the run, null for a session. A run
    # resumed later - by whoever approved its parked call - is rebuilt on its
    # owner's current role, and this is the ceiling that keeps it under what the
    # key could do: without it the continuation acted with the owner's full role.
    key_scopes: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    # The trigger that fired this run, when one did - "trigger X, acting as member
    # Y" with `user_id` (#2027). SET NULL: the run is the record of what happened
    # and outlives the trigger that started it.
    trigger_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("agent_triggers.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    routine_origin_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), nullable=True
    )
    """Immutable routine provenance; survives deletion so a parked run cannot lose its guard."""
    routine_kind: Mapped[str] = mapped_column(
        String(16), nullable=False, default="trigger", server_default="trigger"
    )
    routine_activation_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    routine_policy: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    found_nothing: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )
    """A watch's check that read its source, answered in full and had nothing for anybody.

    Written when the check ends and never worked out later: a finding moves to the
    newer run that updates it, and would leave the check that made it looking empty.
    False on every other run, and on a check from before this was kept.
    """
    # All agents in a handover answer the same prompt. Its own run_id stays
    # attached to the first agent, even when a later one is retried.
    room_prompt_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey(
            "messages.id", name="fk_agent_run_room_prompt", ondelete="SET NULL", use_alter=True
        ),
        nullable=True,
    )
    # The room's history stays private when retention clears the conversation link.
    was_in_room: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # An isolated run can quote several rooms without having a conversation
    # or a lasting link to the search that started it. Keep the source ids even
    # if a room is deleted. A null element denotes an already removed source.
    source_room_ids: Mapped[list[uuid.UUID | None] | None] = mapped_column(
        ARRAY(PG_UUID(as_uuid=True)), nullable=True
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("conversations.id", ondelete="SET NULL", deferrable=True, initially="DEFERRED"),
        nullable=True,
    )
    # Who asked, when who asked is not a person: the chat account a channel turn
    # arrived from. In a group chat `user_id` is the binding's creator - the role
    # the turn ran as - and without this column three of four speakers in a
    # channel are unattributable, because `channel_sessions` is one row per chat
    # and its identity is whoever opened it (#639).
    #
    # Linking an account later sets `channel_identities.user_id`, which is what
    # makes attribution retroactive through this column without a backfill.
    channel_identity_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("channel_identities.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # Which binding admitted this run, when one did. Null for the dashboard, the
    # playground and the API, which are reached as a person rather than through
    # a place the agent was published to. Attribution: "where did this run come
    # from" is the first question asked about a run nobody recognizes.
    #
    # SET NULL, not CASCADE: deleting a binding must not delete the record of
    # what it spent. The run still happened.
    exposure_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("agent_exposures.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Which named environment resolved the version this run answered with.
    # NULL means the default - the run still records the version itself in
    # `agent_version_id`, so a deleted environment loses only the label.
    environment_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("agent_environments.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Started from the Builder's test panel, or by trying a workflow step on its
    # cases, with everything such a run delegates: budgeted and recorded like any
    # run, and marked so Activity can tell somebody trying an agent from somebody
    # using it. A workflow step's own **Test step** does not set it.
    is_test: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false"), index=True
    )
    # The unpublished draft a test ran, frozen as it was when the run started.
    # Null for every run of a published version, which `agent_version_id` names;
    # a test of the draft has no version, and a run parked on an approval has to
    # continue on exactly what it was running.
    test_spec: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    text_to_speech_defaults: Mapped[dict[str, str | bool | None] | None] = mapped_column(
        JSONB, nullable=True
    )

    # The skill versions this run served, its inline specialists' included; null for
    # a run from before skills were versioned.
    skill_version_ids: Mapped[list[uuid.UUID] | None] = mapped_column(
        ARRAY(PG_UUID(as_uuid=True)), nullable=True
    )

    # Only a completed run that reached workspace attachment setup closes their window.
    earlier_attachments_checked: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # Null until a run's finish records the skills it used; false for good once a
    # segment's write failed, and for every run from before `run_skill_uses`. Only
    # true says what the run used - the others are unknown, which is not none.
    skill_uses_recorded: Mapped[bool | None] = mapped_column(
        Boolean, nullable=True, default=True, server_default=text("true")
    )

    # The run this one was delegated from, and the delegation's own id inside it.
    # Both null for a run somebody started, which is every run except a
    # delegation to a published agent - an inline specialist has no agent to
    # attribute a row to, so it gets none.
    #
    # `SET NULL`, not `CASCADE`, and the reason is arithmetic rather than
    # sentiment. The parent's row already contains the delegation's tokens (one
    # shared ledger per run), which is why the organization's monthly total
    # counts only rows where this is null. Delete the parent and that containment
    # is gone: the child's cost is no longer inside anything, and a row that
    # becomes top-level is exactly what should start counting. Cascading would
    # instead delete the record of money that was spent.
    parent_run_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("agent_runs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # The task id the delegation library handed the parent's model, so a row
    # joins to the handle the parent saw - `check_task('4f2a1b8c')` in a
    # transcript and this row are then the same delegation rather than two
    # things that look related.
    subagent_task_id: Mapped[str | None] = mapped_column(String(32), nullable=True)

    surface: Mapped[str] = mapped_column(String(16), nullable=False, default=RunSurface.WEB.value)
    # `voice` for a call (#54). Its own column rather than a `RunSurface` member,
    # for the reason that enum's docstring gives: where a run came from and how
    # it was held are two questions, and a call in the widget is still the widget.
    modality: Mapped[str] = mapped_column(
        String(8), nullable=False, default="text", server_default="text"
    )
    system_role: Mapped[str | None] = mapped_column(String(32), nullable=True)
    """The platform role that did this work, when no agent's instructions ran (#2575).

    A system role's model call is recorded under the starter agent so it has a row,
    a cost and a trace, but it is not the starter's work: this says whose it was,
    so Activity can name `memory_maintenance` rather than an agent that never ran,
    and a role's spend is counted apart from a person's own proactivity limit.
    """
    surface_name: Mapped[str] = column_property(
        case(
            (surface != RunSurface.PROACTIVE.value, surface),
            (routine_kind == "watch", ProactiveWork.WATCH_CHECK.value),
            (
                and_(system_role.is_(None), initiated_by_publisher_fallback.is_(True)),
                ProactiveWork.CHANNEL_REPLY.value,
            ),
            (parent_run_id.is_not(None), ProactiveWork.WATCH_CHECK.value),
            else_=ProactiveWork.PLATFORM_WORK.value,
        )
    )
    """What the console calls the run where it shows its surface: the surface itself, or
    on `proactive` which `ProactiveWork` it was.

    A channel reply names the member who turned that on only as a stand-in. The marker
    says so rather than `exposure_id`, which deleting the channel's binding clears; the
    check whether to answer at all carries the marker too, and a role. A run delegated
    by a channel reply keeps the marker. Neither the platform's work nor a watch ever
    delegates, so any other delegated run here is an agent's own work and is not called
    the platform's.
    """
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default=RunStatus.RUNNING.value, index=True
    )

    model_label: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # The provider and the stored key this run actually used. `model_label` is a
    # display name somebody chose - "GPT-4.1 (prod)" - so it cannot answer "what
    # did we spend at OpenAI" or "which key is costing the most", which are the
    # two questions a bill arrives with.
    #
    # Recorded on the run rather than joined through the model profile, because
    # a profile can be repointed at a different provider or key and the run's
    # own history must not change when it is. SET NULL on the key: deleting a
    # credential must not delete the record of what it spent.
    provider: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    secret_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organization_secrets.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Of `input_tokens`, which by Pydantic AI's convention includes them: those
    # served from the provider's cache, and those written to it. Priced apart, so
    # a run is reconciled with a provider's console from these (#2170).
    cache_read_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    cache_write_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    # Numeric, not float: costs are summed into monthly totals that must not drift.
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(38, 6), nullable=False, default=Decimal(0))
    # True when some model in the run had no price - the cost is then a floor.
    cost_is_partial: Mapped[bool] = mapped_column(nullable=False, default=False)
    # Set only on a COMPLETED run whose answer is incomplete; null otherwise.
    partial_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    # Tool calls whose arguments arrived as malformed JSON and were repaired
    # before validation (#2105) - how often a model needed it.
    tool_args_repaired: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    # Gated calls refused because nobody followed the run, whose content the
    # answer carries for the person to act on by hand (#3959). Read by the
    # morning briefing's "waiting for you".
    held_back_calls: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )

    # Prompt-cache collapses on this run's own requests (#2109): a *bust* is a
    # prefix that moved while the provider should still have held it, an
    # *expiry* one whose retention had passed, and the missed tokens what earlier
    # requests had cached that these did not read back. On the row, beside the
    # cost they explain, so they can be counted per agent and model; each
    # request's own mark is in the run's manifest.
    cache_busts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    cache_expiries: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    cache_missed_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )

    # The trace lives in Logfire; we keep the id so the UI can deep-link into it
    # instead of duplicating spans into our database.
    logfire_project_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    logfire_trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # Everything the run needs to pick up where it stopped: the message history
    # as of the parked tool call, and which call each approval belongs to. Set
    # only while the status is `awaiting_approval` and cleared when the run
    # ends, because state left behind on a finished run is state somebody will
    # eventually replay.
    paused_state: Mapped[dict[str, Any] | None] = mapped_column(ChatJSONB, nullable=True)

    workspace_origins: Mapped[list[dict[str, str]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )

    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The transactions committed when the row was inserted, before the run reads any
    # memory: an erasure missing from it was still running, so what the run read may
    # predate it. Prefixed with the database boot so restarts and restores invalidate
    # older visibility evidence. Null only on runs predating this column.
    memory_snapshot: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        server_default=text("agenticos_memory_snapshot()"),
    )
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Stamped every few seconds by the process executing the run
    # (`app.services.run_heartbeat`), so a run whose process died is told apart
    # from a slow one in minutes rather than hours. A raw UPDATE, not the ORM,
    # so it leaves `updated_at` - the run's last transition - alone.
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The tool the run is executing right now, and since when, written by the
    # same beat as `heartbeat_at` (`app.core.run_progress`). Null while the
    # model itself is working; meaningless once the run leaves `running`, which
    # is the only status the beat writes in. A view for whoever is watching the
    # agent from elsewhere, never a record: the transcript is that.
    current_step: Mapped[str | None] = mapped_column(String(128), nullable=True)
    current_step_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Why a run's answer has not reached its chat, when the platform refused it
    # for a reason the run page can explain (WhatsApp's 24-hour window:
    # `window_no_template`, `window_template_failed`). Set only while nothing of
    # the answer was delivered, together with a held run; cleared when it is. A
    # raw UPDATE (`agent_run_repo.mark_undelivered`), so `updated_at` is left alone.
    undelivered_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)

    # Set when the chat was told this park could not continue, so the safety net
    # does not tell it a second time; cleared when the run leaves the queue. A
    # column rather than a `paused_state` key: `PausedRunState` is
    # `extra="forbid"`, so a key there would make the run unreadable to an older
    # process on a rollback or a rolling deploy.
    channel_stop_requested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    """A verified channel sender asked this active run to stop at its next model boundary."""
    chat_notice_sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        # A retention delete of the parent finds these rows through it.
        Index(
            "ix_agent_runs_conversation_id",
            "conversation_id",
            postgresql_where=text("conversation_id IS NOT NULL"),
        ),
        Index(
            "ix_agent_runs_room_prompt_id",
            "room_prompt_id",
            postgresql_where=text("room_prompt_id IS NOT NULL"),
        ),
        CheckConstraint(
            "routine_kind IN ('trigger', 'watch') AND "
            "(routine_kind != 'watch' OR (routine_origin_id IS NOT NULL AND routine_policy IS NOT NULL))",
            name="ck_agent_runs_routine_policy",
        ),
        # Monthly spend, per organization. Read before *every* model request to
        # check the budget, so it is the most frequently served query here. The
        # included columns are what the budget sums and filters on, so the check
        # reads the index alone instead of fetching every run of the month. `id`
        # is among them because the guard leaves the asking run out by it.
        Index(
            "ix_agent_runs_org_started",
            "organization_id",
            "started_at",
            postgresql_include=["cost_usd", "agent_id", "parent_run_id", "id"],
        ),
        Index(
            "ix_agent_runs_routine_activation",
            "organization_id",
            text("(routine_policy ->> 'activation_id')"),
            postgresql_where=text("(routine_policy ->> 'activation_id') IS NOT NULL"),
        ),
        # The same window broken down by provider - "what did we spend at OpenAI"
        # is the question a bill arrives with.
        Index(
            "ix_agent_runs_org_started_provider",
            "organization_id",
            "started_at",
            "provider",
        ),
        CheckConstraint("modality IN ('text', 'voice')", name="ck_agent_runs_modality"),
        CheckConstraint(
            "partial_reason IS NULL OR partial_reason IN "
            "('request_limit', 'tool_calls_limit', 'goal_unmet', 'unverified')",
            name="ck_agent_runs_partial_reason",
        ),
    )

    def __repr__(self) -> str:
        return f"<AgentRun(agent={self.agent_id}, status={self.status}, cost=${self.cost_usd})>"


# The functions `memory_snapshot`'s default calls, for a schema built from the models;
# 0336_run_memory_snapshot.py creates the same ones for a migrated database.
_MEMORY_CLUSTER_FUNCTION = DDL(
    """
CREATE OR REPLACE FUNCTION agenticos_memory_cluster() RETURNS text
LANGUAGE sql STABLE AS $$
    SELECT 'boot:' || md5(extract(epoch FROM pg_postmaster_start_time())::text
                         || '/' || oid::text)
    FROM pg_database WHERE datname = current_database()
$$
"""
)
_MEMORY_SNAPSHOT_FUNCTION = DDL(
    """
CREATE OR REPLACE FUNCTION agenticos_memory_snapshot() RETURNS text
LANGUAGE sql VOLATILE AS $$
    SELECT agenticos_memory_cluster() || '/' || pg_current_snapshot()::text
$$
"""
)
event.listen(AgentRun.__table__, "before_create", _MEMORY_CLUSTER_FUNCTION)
event.listen(AgentRun.__table__, "before_create", _MEMORY_SNAPSHOT_FUNCTION)


class ApprovalStatus(enum.StrEnum):
    """Where a parked tool call ended up.

    `EXPIRED` is assigned by `ApprovalService.expire_stale`, which denies by
    timeout everything still pending past `APPROVAL_EXPIRY_HOURS` and then settles
    the run behind it. It is a decision nobody made rather than a decision made by
    nobody: `decided_by_user_id` stays null, which is what tells an expiry from a
    rejection in the accountability trail.

    This page's design argued for deleting the value instead, on the grounds that
    a call nobody decides stayed `pending` for ever and no settlement semantics
    had been chosen. The second half is what changed - #457 chose them - so the
    value stays and the Activity page reads it. The *age* of the oldest wait is
    still surfaced, because a queue under its expiry window is the one somebody
    can still act on.
    """

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"


class ApprovalDecidedVia(enum.StrEnum):
    """How a decision was made, which is not the same question as what it was.

    A waived run and an agent nobody ever gated look identical unless the row
    says which: `APPROVE_ALL` on a chat session grants every gated call in
    advance, and a queue of `approved` rows with no way to tell a click from a
    standing consent is an audit trail that quietly stopped being one (#925).

    Attributes:
        CLICK: Somebody read the arguments and pressed a button - every approval
            there has ever been, and the default for a row nothing else says
            about.
        STANDING: Granted by the conversation's approval mode, by the account
            `decided_by_user_id` names. Nobody saw these arguments before they
            ran; the row is what lets somebody see them afterwards.
        PLAN: Granted by the person's click on a plan that listed this exact call
            (#3904); `plan_approval_id` names that plan's own row.
        REVIEWER: Approved inside the run by the agent's approval reviewer, a
            second model its spec opted into; `decided_by_reviewer` names it, and
            no person decided.
        JUDGE: Refused before anybody was asked by the agent's tool-call judge, a
            second model its spec opted into; `decided_by_judge` names it, and no
            person decided. Only ever `rejected`: a judge never approves.
    """

    CLICK = "click"
    STANDING = "standing"
    PLAN = "plan"
    REVIEWER = "reviewer"
    JUDGE = "judge"


class ToolApproval(Base, TimestampMixin):
    """A side-effecting tool call waiting on a human.

    The arguments are stored so the approver sees exactly what will happen -
    approving "send_email" without seeing the recipient is not approval, it is a
    rubber stamp. They are also what the run replays on approval, so the model
    cannot change its mind between asking and acting.
    """

    __tablename__ = "tool_approvals"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("agent_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    agent_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("agents.id", ondelete="CASCADE"),
        nullable=False,
    )
    tool_id: Mapped[str] = mapped_column(String(128), nullable=False)
    tool_args: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    mcp_app_tool_call_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("tool_calls.id", ondelete="CASCADE"), nullable=True
    )
    mcp_app_requester_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    mcp_app_consumed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # The stable id the capability declares the tool under. `tool_id` is the name the
    # model called, which a binding may have renamed, so a surface that words the
    # call by tool reads this one. Null for a tool no capability owns, and on rows
    # parked before it was stored.
    capability_tool_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # The ids in `tool_args` as names - `{"view": "Closed tickets"}` - resolved by
    # the tool's describer as the run's person when the call was parked, so the
    # card and the queue can say what is being approved in words. Null when the
    # tool has no describer or describing it failed; the arguments stay the record.
    context: Mapped[dict[str, str] | None] = mapped_column(JSONB, nullable=True)

    # Which delegate asked, when the ask came from inside a delegation. `agent_id`
    # above is the agent whose *run* this is - the one the queue is scoped by and
    # the one a budget alert names - so it answers "whose run" and not "who is
    # acting". Both questions have to be answerable at once: a delegate's gated
    # tool reaches the parent's approval channel, which is what makes a gated tool
    # inside a delegate usable at all, and the row it writes would otherwise say
    # `send_email` without saying who is sending it. A queue of tool names with no
    # actor is a queue people approve blind.
    #
    # Null for the run's own agent, which is every approval on a run that did not
    # delegate. `subagent_agent_id` is additionally null for an inline specialist:
    # it is not versioned, nothing outside its parent's spec can reference it, and
    # inventing an identity for it would create a second notion of "agent" the
    # permission model cannot see. `subagent_name` is what a reviewer reads either
    # way.
    #
    # SET NULL, not CASCADE: deleting the delegate must not delete the record of
    # what somebody authorised it to do.
    subagent_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Which account of an MCP service the call acts as, where its binding names one:
    # two Outlook accounts make "Send mail" a question of which mailbox. Copied from
    # the binding when the call is parked, so it reads the same after a rename.
    account: Mapped[str | None] = mapped_column(String(64), nullable=True)
    subagent_agent_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("agents.id", ondelete="SET NULL"),
        nullable=True,
    )

    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=ApprovalStatus.PENDING.value, index=True
    )
    decided_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    decided_by_judge: Mapped[str | None] = mapped_column(String(40), nullable=True)
    """The tool-call judge that refused the call, by its spec name, when `decided_via` is `judge`.
    A name and not a reference: the agent's spec may drop or rename it, and the row
    has to keep saying who decided."""
    decided_by_reviewer: Mapped[str | None] = mapped_column(String(40), nullable=True)
    """The approval reviewer that approved the call, by its spec name, when `decided_via` is `reviewer`.
    A name and not a reference: the agent's spec may drop or rename it, and the row
    has to keep saying who decided."""
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    remember_scope: Mapped[str | None] = mapped_column(String(16), nullable=True)
    always_asks: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    """Whether only a person's answer to this call could let it run, so it is never remembered.

    Written when the call is parked rather than looked up from the tool later,
    because a tool may ask always for some calls and not others.
    """
    plan_approval_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("tool_approvals.id", ondelete="SET NULL"),
        nullable=True,
    )
    """The approved plan this call ran under, when a plan stood in for its click (#3904)."""
    tool_call_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    """The call in the run's transcript this row decided, as the model numbered it.

    What a receipt reads to say how each call of a plan was let run, rather than
    guessing from the tool's name (#3959 review). `None` on rows written before it,
    and on a page action's, which names its source call by `mcp_app_tool_call_id`.
    """
    platform_call: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    """Whether this is a call of the platform's own tools, as the platform binding marked it.

    Written when the call is parked, from the tool definition's marker: a name says
    nothing, because a binding may rename a capability's tool to anything. Such a call
    that always asks runs with its run's person's platform authority, so only that
    person may approve it.
    """
    person_may_answer: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    """Whether the run's own person may answer this call without `approvals:decide`.

    Set when a call through that person's own MCP account parks in an organization
    whose `members_approve_own_accounts` is on. Switching that off clears it on
    every call still waiting.
    """

    # How, not what. A row approved by a click and one granted in advance by a
    # conversation's approval mode are both `approved`, and telling them apart is
    # the difference between an audit trail and a list of green ticks (#925).
    #
    # Its own column rather than a sentence in `note`: `note` is what a reviewer
    # typed, and a machine-written marker in a free-text field is one a filter
    # has to parse and a person can forge by typing it.
    decided_via: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=ApprovalDecidedVia.CLICK.value,
        server_default=ApprovalDecidedVia.CLICK.value,
    )

    __table_args__ = (
        # A retention delete of the parent finds these rows through it.
        Index(
            "ix_tool_approvals_mcp_app_tool_call_id",
            "mcp_app_tool_call_id",
            postgresql_where=text("mcp_app_tool_call_id IS NOT NULL"),
        ),
        CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'expired')",
            name="ck_tool_approval_status",
        ),
        CheckConstraint(
            "decided_via IN ('click', 'standing', 'plan', 'reviewer', 'judge')",
            name="ck_tool_approval_decided_via",
        ),
        CheckConstraint(
            "(decided_via = 'judge') = (decided_by_judge IS NOT NULL)",
            name="ck_tool_approval_judge",
        ),
        CheckConstraint(
            "decided_via <> 'judge' OR status = 'rejected'",
            name="ck_tool_approval_judge_rejects",
        ),
        CheckConstraint(
            "(decided_via = 'reviewer') = (decided_by_reviewer IS NOT NULL)",
            name="ck_tool_approval_reviewer",
        ),
        CheckConstraint(
            "(decided_via = 'plan') = (plan_approval_id IS NOT NULL)",
            name="ck_tool_approval_plan",
        ),
        Index(
            "ix_tool_approvals_plan_approval_id",
            "plan_approval_id",
            postgresql_where=text("plan_approval_id IS NOT NULL"),
        ),
        Index(
            "ix_tool_approvals_run_call",
            "run_id",
            "tool_call_id",
            postgresql_where=text("tool_call_id IS NOT NULL"),
        ),
        # The approvals queue: one organization's pending decisions. The single
        # `status` index the column declares cannot serve it - every row in the
        # deployment shares four status values.
        Index("ix_tool_approvals_org_status", "organization_id", "status"),
        Index(
            "ix_tool_approval_consent",
            "organization_id",
            "decided_by_user_id",
            "tool_id",
            postgresql_where=text("remember_scope IS NOT NULL"),
        ),
        CheckConstraint(
            "remember_scope IS NULL OR (remember_scope IN ('conversation', 'agent') AND status = 'approved' AND decided_via = 'click')",
            name="ck_tool_approval_consent",
        ),
    )

    def __repr__(self) -> str:
        actor = self.subagent_name or "the agent"
        return f"<ToolApproval({self.tool_id} by {actor} on run {self.run_id}: {self.status})>"
