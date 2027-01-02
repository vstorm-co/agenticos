"""Conversation and message models for AI chat persistence."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any, NotRequired, TypedDict

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin
from app.db.chat_json import ChatJSONB

if TYPE_CHECKING:
    from app.db.models.chat_file import ChatFile


class Conversation(Base, TimestampMixin):
    """Conversation model - groups messages in a chat session.

    Attributes:
        id: Unique conversation identifier
        user_id: Optional user who owns this conversation (if auth enabled)
        project_id: Optional project this conversation belongs to (if pydantic_deep)
        title: Auto-generated or user-defined title
        is_archived: Whether the conversation is archived
        messages: List of messages in this conversation
    """

    if TYPE_CHECKING:
        can_fork_routine_log: bool

    __tablename__ = "conversations"
    __table_args__ = (
        Index(
            "conversations_room_creator_user_idx",
            "room_creator_id",
            postgresql_where=text("room_creator_id IS NOT NULL"),
        ),
        Index(
            "conversations_room_creator_idx",
            "organization_id",
            "room_creator_id",
            postgresql_where=text("kind = 'room'"),
        ),
        Index(
            "conversations_room_storage_idx",
            "organization_id",
            postgresql_where=text("room_post_bytes > 0"),
        ),
        Index(
            "conversations_fork_storage_idx",
            "organization_id",
            "user_id",
            postgresql_where=text("fork_copy_bytes > 0"),
        ),
        UniqueConstraint("organization_id", "id", name="uq_conversation_org_id"),
        CheckConstraint(
            "work_status IN ('todo', 'in_progress', 'done')", name="ck_conversation_work_status"
        ),
        CheckConstraint("kind IN ('chat', 'room', 'direct')", name="ck_conversation_kind"),
        # A room is named and open or private; nothing else carries a visibility,
        # so a chat cannot be made to look like a room by setting one (#3902). It
        # is in no project: every path that reads a project's chats would show it
        # to the project's members, and a project's room is #3901's to design.
        CheckConstraint(
            "(kind = 'room') = (visibility IS NOT NULL)"
            " AND (kind <> 'room' OR (title IS NOT NULL AND project_id IS NULL))"
            " AND (visibility IS NULL OR visibility IN ('open', 'private'))",
            name="ck_conversation_room_shape",
        ),
        # Two people have one direct conversation, whoever opens it first.
        Index(
            "uq_conversation_direct_key",
            "organization_id",
            "direct_key",
            unique=True,
            postgresql_where=text("direct_key IS NOT NULL"),
        ),
        CheckConstraint(
            "direct_key IS NULL OR (kind = 'room' AND visibility = 'private')",
            name="ck_conversation_direct",
        ),
        # One room holds the whole organization, for as long as there is one.
        Index(
            "uq_conversation_global",
            "organization_id",
            unique=True,
            postgresql_where=text("is_global"),
        ),
        CheckConstraint(
            "NOT is_global OR (kind = 'room' AND visibility = 'open' AND NOT is_archived)",
            name="ck_conversation_global",
        ),
        # Conflicts on private names would reveal rooms to non-members.
        Index(
            "uq_conversation_room_name",
            "organization_id",
            text("lower(title)"),
            unique=True,
            postgresql_where=text("kind = 'room' AND visibility = 'open'"),
        ),
        ForeignKeyConstraint(
            ["organization_id", "workflow_id"],
            ["workflows.organization_id", "workflows.id"],
            ondelete="CASCADE",
            name="fk_conversation_workflow",
        ),
        ForeignKeyConstraint(
            ["organization_id", "source_conversation_id"],
            ["conversations.organization_id", "conversations.id"],
            ondelete="CASCADE",
            name="fk_conversation_source",
        ),
    )

    workflow_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True, index=True
    )
    source_conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True, index=True
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    admitted_agent_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), nullable=False, server_default=text("'{}'::uuid[]")
    )
    """Agents reserved when their console prompt is committed, before the first answer."""
    container_upload_bytes: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    """Cumulative direct uploads, which have no chat_files blob to count."""

    title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    forked_from_conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("conversations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    """The conversation this one was forked from, when its owner forked it (#2762).

    Not `source_conversation_id`: that one belongs to workflow threads and
    cascades, and a fork must outlive its source. Shown only to a reader who owns
    both, so a fork shared onwards does not name where it came from."""
    forked_from_message_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        # `use_alter`: messages already reference conversations, and the cycle
        # needs one of the two keys added after both tables exist.
        ForeignKey("messages.id", ondelete="SET NULL", use_alter=True),
        nullable=True,
        # Deleting a message has to find the forks naming it; unindexed, every
        # message of a deleted conversation scanned the whole table.
        index=True,
    )
    """The answer of the source conversation the fork's copied history ends with."""
    room_creator_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    """Quota attribution only. Leaving or transferring ownership does not release a slot."""
    room_post_bytes: Mapped[int] = mapped_column(
        BigInteger, default=0, server_default="0", nullable=False
    )
    """Space reserved for human room posts, held until room deletion."""
    fork_copy_bytes: Mapped[int] = mapped_column(
        BigInteger, default=0, server_default="0", nullable=False
    )
    """Copied payload and row reservations charged until the fork itself is deleted."""
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    kind: Mapped[str] = mapped_column(
        String(16), nullable=False, default="chat", server_default="chat"
    )
    """`chat` for a person's conversation with agents, `room` for one people share
    by membership (#3902), two people writing directly included (`direct_key`).
    `direct` is unused. A room has no
    `user_id`: who owns it is its `owner` members, so it outlives its creator."""
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    """What a room is for, shown where people find it. Rooms only."""
    visibility: Mapped[str | None] = mapped_column(String(16), nullable=True)
    """A room's `open` (anyone in the organization may find and join it) or
    `private` (members add people). Null for everything that is not a room.
    Either way only members read and write it."""
    is_global: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    """The organization's own room: everybody joins it with the organization and
    leaves it with the organization, never on their own."""
    direct_key: Mapped[str | None] = mapped_column(String(73), nullable=True)
    """The two people of a direct conversation, ids in order; null for a room.

    A direct conversation is a private room of two, so everything that decides who
    reads a room, and keeps what is said there out of traces, holds for it unchanged."""
    source_room_ids: Mapped[list[uuid.UUID | None] | None] = mapped_column(
        ARRAY(UUID(as_uuid=True)), nullable=True
    )
    """The rooms whose text this chat holds without being one: a task made from a room's
    message, and a copy of such a chat. Kept here because the runs that brought the text
    in may be deleted before the chat is."""
    work_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    """Where the work this chat holds stands: `todo`, `in_progress` or `done` (#3745).

    One value for everyone who reads the thread, set by whoever may write it, as
    its title is. Null until somebody sets one; the chat list files such a chat
    under no status."""
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    """The project this chat was started in: its runs work in the project's
    container and read its instructions. A deleted project leaves its chats as
    ordinary ones, without the files they were working on."""
    origin: Mapped[str | None] = mapped_column(String(16), nullable=True)
    """Where a conversation was opened from, when it was not the console: `api`
    for one an organization key's run opened (#2122). Shown in its owner's chat
    list with that label, and filterable out of it."""

    summary_messages: Mapped[dict[str, Any] | list[dict[str, Any]] | None] = mapped_column(
        ChatJSONB, nullable=True
    )
    """The latest bounded model-history checkpoint, including tool discovery.

    The historical column name also holds ordinary completed turns. Compaction
    reduces the same history; parked runs keep their separate resume state.
    Null for conversations predating checkpoints until a turn completes.
    """

    guardrail_revision: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    """Fences summaries built before a turn became refused, including in-flight compaction."""

    summary_ordinal: Mapped[int | None] = mapped_column(Integer, nullable=True)
    """The last transcript row `summary_messages` accounts for.

    The next turn replays the summary and the rows written after this, which is
    what makes the two halves one history rather than a duplicate of the tail.
    """

    overhead_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    """What a request here carries before a single message.

    The instructions and every tool schema, which the provider bills every time
    and no summary can compact away, so this is the number that says whether a
    window has room for a summary at all. Measured from a response, which is why
    it is written down: within one run it is unknown until one arrives, and a
    one-request chat turn - most of them - never gets that far. Recorded, the
    next turn starts knowing it (#49).
    """

    reminder_state: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    """How far the system-reminders cadence has advanced in this conversation.

    A reminder fires every N model requests to counter instruction fade, but a
    request's counter lives only as long as the run that made it - so on the next
    turn it would reset to zero and a reminder set to fire "every 10 requests"
    never would in a chat of ten one-request turns. Recorded here, the cadence is
    the conversation's rather than one run's: `request_count` and the per-reminder
    `fire_counts` are seeded from this at build time and written back after the
    turn, so leaving and reloading a conversation resumes where it left off.

    The reminder text itself is never stored - it is injected ephemerally per
    request and never enters the transcript. Only the counters are durable.

    Null until a system-reminders capability has fired once, which for a
    conversation whose agent has none is for ever.
    """

    plan_items: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB, nullable=True)
    """The checklist the planning capability is keeping for this conversation.

    A plan's store is one run's, and in a chat every message is a run - so an
    agent wrote three steps, was asked to work on the first, and answered that no
    plan existed and it had never made one (#1077). Recorded here, the plan is the
    conversation's: the run seeds a store from this and writes it back when it
    ends, the way `reminder_state` above carries a cadence.

    Each entry is a `PlanItem` dump - the same shape `PausedRunState.plan` holds,
    which is what carries a plan across an approval park. The two are separate on
    purpose: a parked run's copy is newer than the conversation's and wins on
    resume.

    A finished checklist is kept rather than cleared, because that is what the run
    that finished it saw too: the tail reminder shows every step ticked until
    `write_plan` replaces the plan wholesale, which is what starting new work does.

    Null until an agent with the planning capability plans something, which for a
    conversation whose agent has none is for ever.
    """

    messages: Mapped[list[Message]] = relationship(
        "Message",
        back_populates="conversation",
        # Named because `forked_from_message_id` is a second key between the two tables.
        foreign_keys="Message.conversation_id",
        cascade="all, delete-orphan",
        order_by="Message.ordinal",
    )

    @property
    def requires_rooms(self) -> bool:
        return self.kind == "room" or bool(self.source_room_ids)

    def __repr__(self) -> str:
        return f"<Conversation(id={self.id}, title={self.title})>"


class RoomMessageHide(Base):
    """A reader's own dismissal. Membership still controls access to the room."""

    __tablename__ = "room_message_hides"

    message_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("messages.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True
    )


class Message(Base, TimestampMixin):
    """Message model - individual message in a conversation.

    Attributes:
        id: Unique message identifier
        ordinal: Where this turn sits in the order they were written
        conversation_id: The conversation this message belongs to
        run_id: The agent run this turn belongs to, when one produced it
        role: Message role (user, assistant, system)
        content: Message text content
        model_name: AI model used (for assistant messages)
        tokens_used: Token count for this message
        tool_calls: List of tool calls made in this message
    """

    if TYPE_CHECKING:
        room_hidden: bool

    room_removed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false"), default=False
    )
    __tablename__ = "messages"
    __table_args__ = (
        Index("messages_conversation_id_ordinal_idx", "conversation_id", "ordinal"),
        # Few messages quote another; it is there for deleting the quoted one.
        Index(
            "messages_quoted_message_id_idx",
            "quoted_message_id",
            postgresql_where=text("quoted_message_id IS NOT NULL"),
        ),
        Index("messages_search_vector_idx", "search_vector", postgresql_using="gin"),
        # A spoken turn lands once per conversation (#54). Partial: typed turns have
        # no `turn_id`, and the index would otherwise cover the whole table.
        Index(
            "uq_messages_conversation_turn",
            "conversation_id",
            "turn_id",
            unique=True,
            postgresql_where=text("turn_id IS NOT NULL"),
        ),
        CheckConstraint(
            "partial_reason IS NULL OR partial_reason IN "
            "('request_limit', 'tool_calls_limit', 'goal_unmet', 'unverified')",
            name="ck_messages_partial_reason",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # What order the turns were written in, and the only column that can say.
    # `created_at` defaults to `func.now()`, which in Postgres is the
    # *transaction's* start time - and one turn writes the question and the answer
    # inside a single transaction, so both rows carry the same timestamp to the
    # microsecond and `ORDER BY created_at` returns whichever the planner prefers.
    # `id` cannot break the tie either: it is `uuid4`.
    #
    # Allocated by the database from one deployment-wide identity, not counted per
    # conversation: `MAX(ordinal) + 1` is a read two writers get the same answer to,
    # and the loser either violates a constraint - losing the transcript, whose
    # write is wrapped in a savepoint that swallows the failure - or writes the tie
    # back. Gaps are the price and cost nothing; only the order is read (#634).
    ordinal: Mapped[int] = mapped_column(
        BigInteger, Identity(always=False, start=1, increment=1), nullable=False
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    client_message_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    """The submitting tab's correlation id, scoped by conversation and author.

    Lets a transcript reconcile a prompt even when its persistence frame was lost.
    It grants no authority and is not an idempotency key.
    """
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    model_content: Mapped[str | None] = mapped_column(Text, nullable=True)
    thinking: Mapped[str | None] = mapped_column(Text, nullable=True)
    model_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # Which configured agent answered, when one did. Null for the plain
    # assistant and for user messages.
    #
    # On the message rather than the conversation because a conversation is not
    # had with one agent: the picker can be changed mid-thread, and a thread
    # that recorded a single agent would attribute every earlier answer to
    # whoever was selected last.
    agent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("agents.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # Who wrote this turn, when the writer was a chat account rather than somebody
    # signed in. A channel thread has several people in it, so a row with only
    # `role="user"` cannot say which of them spoke - and a `DISTINCT` over this
    # column is also what decides whose conversation list the thread appears in,
    # which is why there is no participants table beside it (#639).
    #
    # Null on every assistant turn and on anything typed into the dashboard.
    channel_identity_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("channel_identities.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # Who typed this turn, when they were signed in. A project's chat is
    # continued by whoever works in the project, so the conversation's owner no
    # longer says whose words a user turn is. Null on assistant turns, on
    # channel turns (`channel_identity_id` says who) and on turns written before
    # this was kept.
    author_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        # Deleting an account finds every message it wrote through this column.
        index=True,
    )
    # The earlier message this turn answers, when somebody replied to one - in a
    # chat several people talk in at once, "yes, do that" has to say to what.
    # `SET NULL`: a deleted message leaves the reply standing, unanchored.
    reply_to_message_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("messages.id", ondelete="SET NULL"),
        nullable=True,
        # Every message deletion looks its replies up through this column.
        index=True,
    )
    # In a room's thread, the reply this one answers. The thread itself is
    # `reply_to_message_id`: a thread is one level deep, so this only quotes.
    quoted_message_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("messages.id", ondelete="SET NULL"),
        nullable=True,
    )
    # The passage a reply quotes, when the person selected one rather than the
    # whole message. Kept on the reply so the quote stays readable if the
    # answered message is later rewritten. Null means quote the start, as before.
    quoted_excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Which frozen spec answered, not just which agent. An agent is rewritten;
    # what it said last Tuesday was said by one version of it, and "why did it
    # answer that" is a question about the version. Runs have recorded this
    # since they existed - messages had only the agent, so a transcript could
    # name the agent and never the thing that produced the words in it.
    agent_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("agent_versions.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Which run produced this turn. A conversation holds many runs, so
    # "the steps of *this* run" is a question the conversation cannot answer:
    # two runs started in one thread interleave, and windowing by the run's
    # `started_at`/`ended_at` yields the wrong rows for the first and no rows
    # at all for a run that never ended.
    #
    # Null means the turn was written outside a run - a system message, or a
    # prompt whose run row could not be opened. Not "old data": there is no
    # deployment whose history predates this column.
    #
    # SET NULL, not CASCADE: deleting a run must not delete the transcript. The
    # words were still said, and the conversation is what a person reads them in.
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("agent_runs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # A spoken turn's identity within its call (#54): `<call id>:<n>:<role>`. A
    # reconnect replays nothing, and a retried write must not double a turn, so
    # (conversation_id, turn_id) is unique. Null for everything typed.
    turn_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    # An answer the caller talked over, trimmed to roughly what was heard.
    interrupted: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # The turn's timeline, in the order it happened: reasoning, the text the model
    # wrote, and the tools it called, interleaved as they occurred. See
    # `app.schemas.conversation.MessagePart` for the entry shape and why this is
    # stored rather than reconstructed.
    #
    # `content` and `thinking` above are unchanged and remain the turn's text -
    # this says where it sat. So a row is readable without it, which is what makes
    # the column nullable rather than backfilled: an assistant turn written before
    # this existed has no recorded order and never will, and a client that finds
    # null reconstructs one instead of rendering nothing.
    parts: Mapped[list[dict[str, object]] | None] = mapped_column(ChatJSONB, nullable=True)

    search_vector: Mapped[str | None] = mapped_column(
        TSVECTOR,
        Computed("to_tsvector('simple'::regconfig, coalesce(content, ''))", persisted=True),
        nullable=True,
        deferred=True,
    )
    """What `conversation_search` matches against, maintained by PostgreSQL itself.

    Declared here so `alembic check` can see it, and `deferred` so no ordinary read
    of a transcript drags a tokenised copy of every message body across the wire.
    Nothing assigns it - the database generates it from `content` - and
    `0074_message_search_vector` says why the configuration is `simple`."""

    tokens_used: Mapped[int | None] = mapped_column(Integer, nullable=True)

    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    """What this turn cost, split, because the two are priced an order of magnitude
    apart: one total cannot say whether an answer was expensive because of a long
    context or a long answer.

    Beside `tokens_used` rather than replacing it - that column is written by the
    template's own path and read by nothing here, and dropping a column to tidy a
    model is a migration somebody else's fork has to run."""

    cache_read_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    """Of `input_tokens`, those served from the provider's cache (#2170)."""
    cache_write_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    """Of `input_tokens`, those written to the provider's cache (#2170)."""

    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(38, 6), nullable=True)
    """Money, at the same scale as `agent_runs.cost_usd` and the organization's cap.

    Null on every message written before it was recorded, and on any turn whose cost
    could not be read. Null means "not recorded" - a client draws nothing, because
    "$0.0000" under an answer that cost money is worse than saying nothing."""

    cost_is_partial: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    """Whether `cost_usd` is a floor rather than the whole of it.

    Set when the turn reached a model `genai-prices` has no entry for: the ledger
    books that request with `cost_usd = 0` and `priced = False`, so the total is
    short by however much it cost. `agent_runs` has recorded this since it existed;
    a message did not, and an answer whose real cost is unknown rendered exactly
    like one measured to the cent (#772).

    Null is "not recorded", the same as the three columns above: every message
    written before this existed has no answer, and `false` would claim a precision
    nobody measured. A client draws the caveat on `true` alone."""

    partial_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    """Why this answer is only part of what was asked, or null when it is whole.

    Copied from the run when its answer row is written, and kept on the row for
    the reason `guardrail_refused` is: run retention deletes runs and `run_id` is
    `SET NULL`, so a flag read through the run would end with it. Null on every
    row that is not the answer of a run that completed partially, and on every
    message written before the column existed - none of them recorded a reason."""

    context_used_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    """How many tokens the history sent with this turn occupied.

    Only the tokens. How much history there is is a fact about the conversation
    and survives a model change; the *window* it is a share of belongs to the
    model answering next, and the chat lets somebody switch that between turns.
    Stored together, a 500,000-token history measured on a 1M model would go on
    reading "50%" after a switch to a 128K one, where it is really 390% and the
    next request is refused - a number that lies in the one direction that costs
    a run (#774).

    Null is not recorded: a message older than the column, and any turn that
    never reached a model."""

    attachment_context: Mapped[str | None] = mapped_column(Text, nullable=True)
    """What this turn's attachments added to the prompt the model read.

    The file pasted whole where the agent has no workspace, its path and first
    lines where it has one - whatever `AttachmentRouter` appended. `content` is
    what the person typed and what the transcript shows; this is replayed after
    it when a later turn rebuilds the history, so a follow-up question about a
    file reaches a model that still knows the file is there.

    Null on every message that carried no attachment."""

    guardrail_refused: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    """This row belongs to a turn a guardrail stopped, so no later history replays it (#2578).

    Kept on the row rather than read off `run_id`: run retention deletes a
    `guardrail_blocked` run like any other, `run_id` is `SET NULL`, and a refusal
    read through the run would end with it - the prompt the input edge stopped
    then reached the model on the next turn. Set on every row of the run when it
    ends `guardrail_blocked`, and on a row written for such a run afterwards."""

    nightly_read_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    """A successful nightly read, independent of run settlement and retention.

    The digest detects changed text without copying it. Keeping the person's id
    prevents a reassigned or newly unattributed message inheriting another
    person's receipt; the foreign key clears that association on account deletion.
    Missing receipts are deliberately unread after upgrade.
    """
    nightly_read_content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)

    conversation: Mapped[Conversation] = relationship(
        "Conversation", back_populates="messages", foreign_keys=[conversation_id]
    )
    tool_calls: Mapped[list[ToolCall]] = relationship(
        "ToolCall",
        back_populates="message",
        cascade="all, delete-orphan",
        order_by="ToolCall.started_at",
    )
    files: Mapped[list[ChatFile]] = relationship(
        "ChatFile",
        foreign_keys="ChatFile.message_id",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return f"<Message(id={self.id}, role={self.role})>"


class ScriptCallEntry(TypedDict):
    """One call a `run_code` script made, as its row keeps it.

    `result` is what a direct call's row would hold; `outcome` is `success`,
    `failed` or `denied`.
    """

    tool_call_id: str
    tool_name: str
    args: dict[str, Any]
    result: str
    outcome: str
    ui_visibility: NotRequired[str]


class ScriptCalls(TypedDict):
    """What a `run_code` script called, in the order it asked, and how many were not kept."""

    calls: list[ScriptCallEntry]
    omitted: int


class ToolCall(Base):
    """ToolCall model - record of a tool invocation.

    Attributes:
        id: Unique tool call identifier
        message_id: The assistant message that triggered this call
        tool_call_id: External ID from PydanticAI
        tool_name: Name of the tool that was called
        args: JSON arguments passed to the tool
        result: Result returned by the tool
        status: Current status (pending, running, completed, failed,
            awaiting_approval - the run parked on this call and a person has
            not decided yet)
        started_at: When the tool call started
        completed_at: When the tool call completed
        duration_ms: Execution time in milliseconds
        mcp_connection_id: The organization's MCP connection that served the
            call, when one did - what a server's call log reads (#2072). Not
            inferred from the tool name: a member's own connection can share
            the server's name and so its prefix.
        script_calls: For a `run_code` call, every call its script made, as
            `{"calls": [...], "omitted": n}` - what an eval scores and a recording
            answers. Not separate rows, so nothing that lists a turn's calls
            shows them or sends them back to the model.
    """

    __tablename__ = "tool_calls"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    message_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("messages.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    tool_call_id: Mapped[str] = mapped_column(String(100), nullable=False)
    tool_name: Mapped[str] = mapped_column(String(100), nullable=False)
    tool_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    presentation_kind: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # `redacted` or `private`; NULL is public.
    ui_visibility: Mapped[str | None] = mapped_column(String(8), nullable=True)
    args: Mapped[dict[str, object]] = mapped_column(ChatJSONB, nullable=False, default=dict)
    result: Mapped[str | None] = mapped_column(Text, nullable=True)
    script_calls: Mapped[ScriptCalls | None] = mapped_column(ChatJSONB, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    mcp_connection_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("mcp_connections.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # The MCP Apps page this call is shown with, when its connection has pages on:
    # the page's `ui://` address, the call's input and the server's whole result,
    # and which connection to read the page from (`app.agents.mcp_apps.McpAppRecord`).
    # `none_as_null`: a call without a page stores SQL NULL, not JSON `null`, which
    # `IS NOT NULL` would read as a call with one.
    mcp_app: Mapped[dict[str, Any] | None] = mapped_column(
        ChatJSONB(none_as_null=True), nullable=True
    )

    message: Mapped[Message] = relationship("Message", back_populates="tool_calls")

    def __repr__(self) -> str:
        return f"<ToolCall(id={self.id}, tool_name={self.tool_name}, status={self.status})>"
