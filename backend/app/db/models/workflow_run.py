"""Durable execution: one run of a published (or draft-tested) workflow graph.

Six tables, all `organization_id`-scoped like everything else in the schema.
`WorkflowRun` is the run itself; `NodeRun` is one node's position in it
(one per `(run, node instance, loop scope)`); `NodeAttempt` is append-only,
one row per try, never mutated after it reaches a terminal status - the same
reason `agent_runs` never overwrites a row: an overwritten attempt could not
answer "what did the failed try before this one cost". `DispatchOutbox` is a
transactional outbox - a row naming what is ready to run next, created in the
same transaction as the `NodeResult` that made it runnable, so "the result is
durable" and "the next step is scheduled" can never disagree. `WorkflowEvent`
is an append-only log with a per-run monotonic `seq`, what #1787's run-history
view and any live "watch this run" panel read. `ResourceRef` holds the
`FileRef`/`TableIORef` bindings a run resolved at start.

`app.services.workflow_execution` is the state machine these tables drive;
its dispatcher's module docstring explains the transaction split they serve.
"""

import enum
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    false,
    text,
)
from sqlalchemy import (
    DateTime as SADateTime,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class WorkflowRunMode(enum.StrEnum):
    """Where this run's graph came from.

    `REAL` reads its graph from `WorkflowVersion.graph`, the published,
    frozen definition. `TEST` reads it from `WorkflowRun.draft_graph_snapshot`
    - a snapshot of the *draft* graph taken at start, for #1787's test-run
    feature, since a real `WorkflowVersion` row can only ever be published and
    inventing an unpublished one would break the immutable-once-created
    discipline `create_version` exists to guarantee.
    """

    REAL = "real"
    TEST = "test"


class WorkflowRunTrigger(enum.StrEnum):
    """What admitted this run - who or what asked for it to start."""

    API = "api"
    WEBSOCKET = "websocket"
    WEBHOOK = "webhook"
    CHAT = "chat"
    SCHEDULE = "schedule"
    TABLE_CREATED = "table_created"
    TABLE_UPDATED = "table_updated"
    TABLE_DELETED = "table_deleted"
    WORKFLOW_FAILED = "workflow_failed"
    WORKFLOW_CALL = "workflow_call"
    AGENT = "agent"
    FORM = "form"
    CHANNEL_MESSAGE = "channel_message"
    GITHUB = "github"
    GMAIL = "gmail"
    OUTLOOK = "outlook"
    APP = "app"


class WorkflowRunStatus(enum.StrEnum):
    """Where a run is, coarser than any one node's status.

    Several `NodeRun`s can be live in different ways at once - side by side after
    a fork, or inside a `foreach` body - so a live run's status is derived from
    its live nodes by `run_status.derive_status`, never written by one node's
    transition alone: the most severe of them, ranked `needs_attention` >
    `waiting_for_user` > `waiting_approval` > `waiting_retry` > `running`. The ending statuses
    (`budget_exceeded`, `failed`, `cancelled`, `succeeded`) are written by the
    paths that end a run.
    """

    QUEUED = "queued"
    RUNNING = "running"
    WAITING_APPROVAL = "waiting_approval"
    WAITING_FOR_USER = "waiting_for_user"
    WAITING_RETRY = "waiting_retry"
    NEEDS_ATTENTION = "needs_attention"
    BUDGET_EXCEEDED = "budget_exceeded"
    CANCELLED = "cancelled"
    FAILED = "failed"
    SUCCEEDED = "succeeded"

    @property
    def is_terminal(self) -> bool:
        """Whether nothing further will ever dispatch for this run.

        `BUDGET_EXCEEDED` is terminal: no path resumes a run whose cap is
        spent, so leaving it open would only strand it.
        """
        return self in (
            WorkflowRunStatus.BUDGET_EXCEEDED,
            WorkflowRunStatus.CANCELLED,
            WorkflowRunStatus.FAILED,
            WorkflowRunStatus.SUCCEEDED,
        )


class WaitingReason(enum.StrEnum):
    """Why a `NodeRun` (or, derived from it, a `WorkflowRun`) is parked.

    Mirrors `app.workflows.contracts.results.Waiting.reason` - the same values,
    persisted rather than held only in the return value that produced them.
    """

    APPROVAL = "approval"
    QUESTION = "question"
    EXTERNAL_EVENT = "external_event"
    RETRY_BACKOFF = "retry_backoff"
    TIMER = "timer"


class NodeRunStatus(enum.StrEnum):
    """Where one node's execution, in one run and one loop scope, stands."""

    PENDING = "pending"
    RUNNING = "running"
    WAITING = "waiting"
    NEEDS_ATTENTION = "needs_attention"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"
    CANCELLED = "cancelled"


class RetryGuarantee(enum.StrEnum):
    """Whether repeating a node's effect is safe, and who gets to say so.

    Mirrors `app.workflows.contracts.definition.NodeDefinition.retry_guarantee`.
    A `NodeAttempt` may override the node's own static value - a guarantee is
    sometimes a property of the *call*, not the node kind (`http.request`'s
    safety to retry depends on the method and whether an idempotency header
    was actually sent).
    """

    NONE = "none"
    IDEMPOTENT = "idempotent"
    AT_LEAST_ONCE = "at_least_once"


class NodeAttemptStatus(enum.StrEnum):
    """Where one try at a node's effect stands.

    `IN_FLIGHT` is written, and committed, *before* the handler is called -
    see `app.services.workflow_execution.dispatcher` - so a crash mid-call
    always leaves a row the reconciler can find. `UNCERTAIN` is what an
    orphaned `IN_FLIGHT` attempt becomes when its effect's outcome is unknown
    and unsafe to assume either way.
    """

    IN_FLIGHT = "in_flight"
    COMPLETED = "completed"
    FAILED = "failed"
    UNCERTAIN = "uncertain"


class DispatchOutboxStatus(enum.StrEnum):
    """Where one queued unit of dispatch work stands."""

    PENDING = "pending"
    CLAIMED = "claimed"
    DONE = "done"
    CANCELLED = "cancelled"


class ResourceRefKind(enum.StrEnum):
    """Which `BindingSource` variant a `ResourceRef` was resolved from."""

    FILE = "file"
    TABLE = "table"


class WorkflowRun(Base, TimestampMixin):
    """One execution of one workflow graph."""

    __tablename__ = "workflow_runs"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    # No index of its own: `ix_workflow_run_org_status` leads with it.
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )
    workflow_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("workflows.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Exactly one of this pair is set - a CHECK below enforces it. A `TEST`
    # mode run (#1787) has no `WorkflowVersion` to point at, since a real one
    # can only ever be published; it carries its graph in the snapshot
    # instead. No `ondelete` on either FK: neither a published version nor a
    # run row is ever deleted by this codebase today, so there is nothing to
    # cascade or null out.
    workflow_version_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workflow_versions.id"), nullable=True
    )
    # `none_as_null=True`: without it, assigning Python `None` to a JSONB
    # column stores the *JSON* value `null` (a real, non-NULL row value SQL
    # sees as present) rather than SQL `NULL` - which silently defeats the
    # `ck_workflow_run_graph_source_xor` CHECK below, since `draft_graph_snapshot
    # IS NULL` is then false for a row that looks unset from Python. Reading
    # a stored JSON `null` back still deserializes to Python `None` either
    # way, which is what made this invisible short of asking the database
    # directly whether the column holds SQL NULL.
    entry_node_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    """The selected trigger; older runs use the version's default entry."""
    tested_step_node_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), nullable=True
    )
    """The step a step test ran up to, or from when it went onward; null for a whole-draft
    test and a real run."""
    reused_node_ids: Mapped[list[str] | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )
    """The steps a step test that went onward handed known data to, as ids; null otherwise."""
    draft_graph_snapshot: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )
    mode: Mapped[str] = mapped_column(String(8), nullable=False, default=WorkflowRunMode.REAL.value)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=WorkflowRunStatus.QUEUED.value, index=True
    )
    triggered_by: Mapped[str] = mapped_column(String(16), nullable=False)
    # An outsider is behind this run's chain: it came through a door
    # (`dispatcher.PUBLIC_TRIGGERS`), or a run that did caused it - a call, a
    # failure, a record written with no person - or it retries one. Stored as
    # the effective flag, because a table run and a retry are roots of their own
    # whose `triggered_by` says nothing of where the chain began.
    public_origin: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    # A public App task keeps only a digest of its one visitor's receipt.
    visitor_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)
    visitor_hours: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # An administrator started this run's chain while impersonating its principal,
    # so nothing in it may do what impersonation refuses. Stored on the row because
    # the request that knew is gone by the time a worker runs a node.
    impersonated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    # Pinned once, at admission, by whichever adapter created the run - never
    # re-resolved from a request afterward. SET NULL rather than a hard block
    # on user deletion, matching `agent_runs.user_id`: the run itself is not
    # what a deleted account takes with it.
    execution_principal_user_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # No SET NULL foreign key: deleting a key must refuse its queued work, never
    # turn it into a session run with the issuer's unrestricted authority.
    execution_api_key_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), nullable=True
    )
    key_scopes: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    budget_limit: Mapped[Decimal | None] = mapped_column(Numeric(38, 6), nullable=True)
    # The run's graph node count, stamped at creation. It is the run's worst-case
    # node work, and the admission quota (#1907) sums it over live runs to bound
    # queued work per organization and principal - a run that has barely started
    # still holds its whole reservation, and a run that ends frees it, without
    # counting node rows that materialize only as the graph fans out. The `0`
    # server default is the expand half of an expand/contract migration, so a
    # writer that predates the column can still insert; the service always stamps
    # a real count.
    node_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    spent_cost: Mapped[Decimal] = mapped_column(Numeric(38, 6), nullable=False, default=Decimal(0))
    child_cost: Mapped[Decimal] = mapped_column(
        Numeric(38, 6), nullable=False, default=Decimal(0), server_default="0"
    )
    inline_result_bytes: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )
    cost_is_partial: Mapped[bool] = mapped_column(nullable=False, default=False)
    deadline_at: Mapped[datetime | None] = mapped_column(SADateTime(timezone=True), nullable=True)
    # The workflow's timezone when the run was admitted, like its deadline: what a
    # date step writes a moment in when it names none, the same for the whole run
    # however the settings change while it lasts.
    timezone: Mapped[str] = mapped_column(
        String(64), nullable=False, default="UTC", server_default="UTC"
    )
    # Incremented in the same transaction as each `WorkflowEvent` insert -
    # never a shared sequence, so a cursor for one run stays small, dense and
    # meaningless for another. See `app.services.workflow_execution.events`.
    next_event_seq: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    paused_reason: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # `none_as_null=True` for the same reason `draft_graph_snapshot` above
    # needs it: a truly absent error must be SQL NULL, not a stored JSON
    # `null`, for any future `error IS NULL` query to mean what it says.
    error: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    # What the invoking surface started the run with - an API body, a chat
    # message, a webhook's JSON - as `core.input` hands it to the graph. Frozen at
    # admission like the principal: a node that runs after a restart reads the
    # same payload the run was admitted with.
    input: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    # The run's answer, as `core.output` recorded it - `WorkflowOutputPayload`'s
    # shape. SQL NULL, not JSON `null`, for a run that has not answered (or never
    # does: a graph with no output node), for the same reason `error` needs it.
    output: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    # What the webhook delivery that started this run is answered with, as the
    # first `webhook.respond` step to complete recorded it - status, headers and
    # body. Written once: a second respond step in the same run answers nobody.
    webhook_response: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )
    # This run's own id if it is the root of its causal chain, else the
    # originating run's `root_run_id`. Always set - a root run points at
    # itself - which is what lets every consumer that needs "the run this
    # chain started from" read one column without branching on whether this
    # run happens to be the root.
    root_run_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workflow_runs.id"), nullable=False, index=True
    )
    # The run whose side effect (a node write, a trigger firing) admitted this
    # one. Null for a root run. #1785's cycle protection walks this chain;
    # #1788 only carries the column, so a later migration is not needed to
    # retrofit it.
    causation_run_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("workflow_runs.id", ondelete="SET NULL"),
        nullable=True,
    )
    # The run this one retries: each step that succeeded there hands on the output
    # it had instead of running again, so a side effect is never repeated.
    retry_of_run_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("workflow_runs.id", ondelete="SET NULL"),
        nullable=True,
    )
    # The `workflow.run` step this run was called by, woken when this run ends to
    # hand on its output or its error. Null for a run nothing called.
    parent_node_run_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        # Runs and their node runs point at each other; added after both tables
        # exist, so creating and dropping the schema has an order to follow.
        ForeignKey("node_runs.id", ondelete="SET NULL", use_alter=True),
        nullable=True,
    )
    # Where a chat-started run answers: the conversation the member typed in,
    # frozen at admission from their own session and never read from a payload.
    # The run's result is written there when it ends. Null for every other
    # surface - none of them has a destination a run may write to on its own.
    reply_conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("conversations.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Refusal provenance survives retries and called workflows without giving
    # either a delivery destination or access to the source chat's workspace.
    has_chat_source: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    source_conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("conversations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    source_message_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("messages.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # The page a member started this run from (`triggered_by = 'app'`) and the
    # version of it they were looking at: a number, not a key, as the version may
    # be pruned later. Null for every run a page did not start.
    source_artifact_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("artifacts.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    source_version_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # The Project a run was submitted for, named when it was started (an App task in
    # it) - never inferred from its workflow or its member - and the task it is part of.
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    app_task_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("app_tasks.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # Work done for an App task - the task's own runs, their retries and the workflows
    # they call - is read as the task is: by whoever may view `project_id`, or for a
    # personal task by its principal alone. Kept apart from the two links above, which
    # deleting the task or the Project clears, so a run never falls back to its
    # workflow's audience with the task's files staged on it.
    for_app_task: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    # Whether the person the run acts for is told when it ends: set when an agent that
    # started it stops waiting for it, so a run outliving that wait is not lost.
    notify_when_done: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    visited_trigger_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    depth: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    started_at: Mapped[datetime | None] = mapped_column(SADateTime(timezone=True), nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(SADateTime(timezone=True), nullable=True)

    __table_args__ = (
        # A retention delete of the parent finds these rows through it.
        Index(
            "ix_workflow_runs_causation_run_id",
            "causation_run_id",
            postgresql_where=text("causation_run_id IS NOT NULL"),
        ),
        # A retention delete of the parent finds these rows through it.
        Index(
            "ix_workflow_runs_retry_of_run_id",
            "retry_of_run_id",
            postgresql_where=text("retry_of_run_id IS NOT NULL"),
        ),
        # A retention delete of the parent finds these rows through it.
        Index(
            "ix_workflow_runs_reply_conversation_id",
            "reply_conversation_id",
            postgresql_where=text("reply_conversation_id IS NOT NULL"),
        ),
        CheckConstraint(
            "(workflow_version_id IS NULL) != (draft_graph_snapshot IS NULL)",
            name="ck_workflow_run_graph_source_xor",
        ),
        CheckConstraint("mode IN ('real', 'test')", name="ck_workflow_run_mode"),
        CheckConstraint(
            "status IN ('queued', 'running', 'waiting_approval', 'waiting_for_user', 'waiting_retry', "
            "'needs_attention', 'budget_exceeded', 'cancelled', 'failed', 'succeeded')",
            name="ck_workflow_run_status",
        ),
        CheckConstraint(
            "triggered_by IN ('api', 'websocket', 'webhook', 'chat', 'schedule', 'table_created', "
            "'table_updated', 'table_deleted', 'workflow_failed', 'workflow_call', 'agent', "
            "'form', 'channel_message', 'github', 'gmail', 'outlook', 'app')",
            name="ck_workflow_run_triggered_by",
        ),
        CheckConstraint(
            "paused_reason IS NULL OR paused_reason IN "
            "('approval', 'question', 'external_event', 'retry_backoff', 'timer')",
            name="ck_workflow_run_paused_reason",
        ),
        CheckConstraint("spent_cost >= 0", name="ck_workflow_run_spent_cost"),
        CheckConstraint("depth >= 0", name="ck_workflow_run_depth"),
        CheckConstraint("inline_result_bytes >= 0", name="ck_workflow_run_inline_result_bytes"),
        Index("ix_workflow_run_org_status", "organization_id", "status"),
        # One call per `workflow.run` step: a step re-dispatched while its first
        # attempt was still admitting the call cannot start a second child run.
        Index(
            "uq_workflow_run_parent_node_run",
            "parent_node_run_id",
            unique=True,
            postgresql_where=text("parent_node_run_id IS NOT NULL"),
        ),
    )

    def __repr__(self) -> str:
        return f"<WorkflowRun(id={self.id}, workflow={self.workflow_id}, status={self.status})>"


class NodeRun(Base, TimestampMixin):
    """One node's execution, in one run and one loop scope."""

    __tablename__ = "node_runs"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # No index of its own: `uq_node_run_identity` leads with it.
    workflow_run_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("workflow_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    # A `NodeInstance.id` from the run's own graph blob - not a foreign key,
    # since the graph it names is frozen JSONB, not a row.
    node_instance_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    # `[]` at top level; `[{"loop_node_id": ..., "index": ...}, ...]` inside a
    # `foreach` body. Part of this row's identity - see the unique constraint
    # below - because two loop iterations of the same node are two different
    # `NodeRun`s.
    scope_path: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=NodeRunStatus.PENDING.value, index=True
    )
    waiting_reason: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # Concretely this row's own id, stringified (the dispatcher's
    # `_settle_waiting` writes it). Stored rather than only derived so a
    # waiting `NodeRun` names the token it was issued with even before
    # anything reads it back.
    resume_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    # What a call to the run's resume link sent a Wait step waiting for one: set
    # once, by the call, and read by the step when it is woken (#1947).
    resume_payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    waiting_agent_run_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("agent_runs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    started_at: Mapped[datetime | None] = mapped_column(SADateTime(timezone=True), nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(SADateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "workflow_run_id", "node_instance_id", "scope_path", name="uq_node_run_identity"
        ),
        CheckConstraint(
            "status IN ('pending', 'running', 'waiting', 'needs_attention', 'succeeded', "
            "'failed', 'skipped', 'cancelled')",
            name="ck_node_run_status",
        ),
        CheckConstraint(
            "waiting_reason IS NULL OR waiting_reason IN "
            "('approval', 'question', 'external_event', 'retry_backoff', 'timer')",
            name="ck_node_run_waiting_reason",
        ),
    )

    def __repr__(self) -> str:
        return f"<NodeRun(id={self.id}, run={self.workflow_run_id}, status={self.status})>"


class NodeAttempt(Base, TimestampMixin):
    """One try at a node's effect. Append-only - its verdict is never changed once
    terminal; only a cost a late result reports is still added to it."""

    __tablename__ = "node_attempts"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # No index of its own: `uq_node_attempt_number` leads with it.
    node_run_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("node_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False)
    # Ownership survives a cancelled step clearing its waiting link, so orphan
    # reconciliation can still book the child run's known spend.
    agent_run_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("agent_runs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # Stable across attempts of the same logical operation, distinct across
    # loop iterations - see `dispatcher.py` for the exact format.
    idempotency_key: Mapped[str] = mapped_column(Text, nullable=False)
    # A stored receipt, never the action handler, was selected before dispatch.
    receipt_only: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    # What stood in for the step's own handler, written with the attempt so a read
    # while it runs already has it: `reused` (a retry handed on the original run's
    # output, or a continued test run handed on the failed run's) or `pinned` (a test
    # run handed on the step's pinned output). Null for
    # a step that ran, and for the stand-ins with a presentation of their own.
    stand_in: Mapped[str | None] = mapped_column(String(16), nullable=True)
    retry_guarantee: Mapped[str | None] = mapped_column(String(20), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    # `none_as_null=True` for the same reason `WorkflowRun.draft_graph_snapshot`
    # needs it - an `in_flight` attempt has genuinely no result yet, and that
    # must be SQL NULL, not a stored JSON `null`.
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    cost: Mapped[Decimal] = mapped_column(Numeric(38, 6), nullable=False, default=Decimal(0))
    cost_is_partial: Mapped[bool] = mapped_column(nullable=False, default=False)
    # What the attempt was handed to spend; counted against the run's budget only
    # while it is `in_flight`, so settling or resolving it releases it with no write.
    reserved_usd: Mapped[Decimal | None] = mapped_column(Numeric(38, 6), nullable=True)
    # A result reported after the attempt was resolved `uncertain`, kept for a person
    # to use; never changes the attempt's verdict.
    late_result: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )
    # Someone asked the agent this attempt runs to stop; its worker watches for it.
    stop_requested_at: Mapped[datetime | None] = mapped_column(
        SADateTime(timezone=True), nullable=True
    )
    started_at: Mapped[datetime] = mapped_column(SADateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(SADateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("node_run_id", "attempt_no", name="uq_node_attempt_number"),
        CheckConstraint("attempt_no >= 1", name="ck_node_attempt_number"),
        CheckConstraint(
            "retry_guarantee IS NULL OR retry_guarantee IN ('none', 'idempotent', 'at_least_once')",
            name="ck_node_attempt_retry_guarantee",
        ),
        CheckConstraint(
            "status IN ('in_flight', 'completed', 'failed', 'uncertain')",
            name="ck_node_attempt_status",
        ),
        CheckConstraint("cost >= 0", name="ck_node_attempt_cost"),
        CheckConstraint(
            "reserved_usd IS NULL OR reserved_usd >= 0", name="ck_node_attempt_reserved"
        ),
        # The reconciler's orphan scan and `take_stale_claims_for_resubmission`
        # both ask "is
        # anything in flight for this node run" on every tick.
        Index(
            "ix_node_attempt_in_flight",
            "node_run_id",
            postgresql_where=text("status = 'in_flight'"),
        ),
    )

    def __repr__(self) -> str:
        return f"<NodeAttempt(id={self.id}, node_run={self.node_run_id}, status={self.status})>"


class DispatchOutbox(Base, TimestampMixin):
    """What is ready to run next, and who currently owns it.

    A transactional outbox: a row is inserted in the same transaction that
    records the `NodeResult` which made the next node runnable.
    """

    __tablename__ = "dispatch_outbox"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    workflow_run_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("workflow_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    node_run_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("node_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    available_at: Mapped[datetime] = mapped_column(SADateTime(timezone=True), nullable=False)
    # A fencing token minted fresh per claim - not a job's identity - so a hung
    # job and the job that reclaims the row can never both believe they own it:
    # every status transition after a claim re-checks `claimed_by` (booking a
    # reported cost deliberately does not).
    claimed_by: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        SADateTime(timezone=True), nullable=True
    )
    # When this row was last handed to `workflow-dispatch-node`. The poll and
    # the stale-claim sweep submit only rows not submitted within a lease, and
    # stamp this in the same statement - without it every tick submitted every
    # due row again until a worker finally claimed it.
    submitted_at: Mapped[datetime | None] = mapped_column(SADateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=DispatchOutboxStatus.PENDING.value
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'claimed', 'done', 'cancelled')",
            name="ck_dispatch_outbox_status",
        ),
        Index(
            "ix_dispatch_outbox_pending_claim",
            "available_at",
            postgresql_where=text("status = 'pending'"),
        ),
        # The reconciler's scans for claims whose lease has run out.
        Index(
            "ix_dispatch_outbox_claimed_lease",
            "lease_expires_at",
            postgresql_where=text("status = 'claimed'"),
        ),
        # Every dispatch reads a node run's latest row without a status
        # filter, which the partial indexes cannot serve; this also backs the
        # foreign key's cascade from `node_runs`.
        Index("ix_dispatch_outbox_node_run", "node_run_id"),
        # At most one live (pending/claimed) dispatch per `NodeRun` - what
        # closes the approval double-wake race: a reconciler backstop insert
        # racing a direct wake hits this constraint and is read back as
        # "already dispatched" rather than needing to remember to check first.
        Index(
            "uq_dispatch_outbox_live_node_run",
            "node_run_id",
            unique=True,
            postgresql_where=text("status IN ('pending', 'claimed')"),
        ),
    )

    def __repr__(self) -> str:
        return f"<DispatchOutbox(id={self.id}, node_run={self.node_run_id}, status={self.status})>"


class WorkflowEvent(Base, TimestampMixin):
    """One append-only entry in a run's event stream - what #1787 tails."""

    __tablename__ = "workflow_events"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # No index of its own: `uq_workflow_event_seq` leads with it.
    workflow_run_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("workflow_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    # From `WorkflowRun.next_event_seq`, incremented in the same transaction
    # as this insert - a per-run monotonic counter, never a shared sequence.
    seq: Mapped[int] = mapped_column(BigInteger, nullable=False)
    kind: Mapped[str] = mapped_column(String(64), nullable=False)
    # Indexed for the cascade from `node_runs`: deleting a workflow or an
    # organization checks this table once per deleted node run.
    node_run_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("node_runs.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)

    __table_args__ = (UniqueConstraint("workflow_run_id", "seq", name="uq_workflow_event_seq"),)

    def __repr__(self) -> str:
        return f"<WorkflowEvent(run={self.workflow_run_id}, seq={self.seq}, kind={self.kind})>"


class ResourceRef(Base, TimestampMixin):
    """A `FileRef`/`TableIORef` binding, resolved once at run start."""

    __tablename__ = "resource_refs"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    workflow_run_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("workflow_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    # `FileRef`/`TableIORef.model_dump(mode="json")` - thin and unopinionated,
    # like the reference types themselves (`app.workflows.contracts.io`).
    ref: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    __table_args__ = (CheckConstraint("kind IN ('file', 'table')", name="ck_resource_ref_kind"),)

    def __repr__(self) -> str:
        return f"<ResourceRef(id={self.id}, run={self.workflow_run_id}, kind={self.kind})>"


class WorkflowNodeSpend(Base, TimestampMixin):
    """Direct provider fees outside AgentRunner, retained after run deletion.

    One cumulative fee per attempt. No content and no run/attempt foreign key:
    deleting execution history must not lower the organization's monthly bill.
    Agent nodes already bill agent_runs and never write here.
    """

    __tablename__ = "workflow_node_spend"
    __table_args__ = (Index("ix_workflow_node_spend_org_created", "organization_id", "created_at"),)

    attempt_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(38, 6), nullable=False)
    cost_is_partial: Mapped[bool] = mapped_column(Boolean, nullable=False)


class WorkflowRetainedSpend(Base, TimestampMixin):
    """Content-free monthly accounting for runs removed by history retention.

    Keep the original admission timestamp and inclusive cost, matching the live
    run calculation. The run UUID is an idempotency key, without a run foreign key.
    Deleting the workflow or organization removes its accounting too.
    """

    __tablename__ = "workflow_retained_spend"
    __table_args__ = (
        Index(
            "ix_workflow_retained_spend_org_workflow_admitted",
            "organization_id",
            "workflow_id",
            "admitted_at",
        ),
        Index("ix_workflow_retained_spend_workflow", "workflow_id"),
    )

    run_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    workflow_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workflows.id", ondelete="CASCADE"), nullable=False
    )
    admitted_at: Mapped[datetime] = mapped_column(SADateTime(timezone=True), nullable=False)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(38, 6), nullable=False)

    def __repr__(self) -> str:
        return f"<WorkflowRetainedSpend(run={self.run_id}, cost={self.cost_usd})>"
