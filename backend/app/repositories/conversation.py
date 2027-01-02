"""Conversation repository."""

from collections.abc import Collection, Mapping, Sequence
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal, NamedTuple
from uuid import UUID, uuid5

from pydantic import JsonValue
from sqlalchemy import (
    BigInteger,
    ColumnElement,
    DateTime,
    Integer,
    Numeric,
    Select,
    Text,
    and_,
    case,
    cast,
    distinct,
    exists,
    func,
    literal,
    or_,
    select,
    true,
    type_coerce,
    union_all,
)
from sqlalchemy import delete as sql_delete
from sqlalchemy import update as sql_update
from sqlalchemy.dialects.postgresql import JSONB, distinct_on
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, defer, load_only, raiseload, selectinload
from sqlalchemy.orm.attributes import set_committed_value

from app.db.locks import LockScope, hold_subject
from app.db.models.agent import Agent
from app.db.models.agent_run import (
    AgentRun,
    ApprovalStatus,
    PartialReason,
    RunStatus,
    RunSurface,
    ToolApproval,
)
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.channel_identity import ChannelIdentity
from app.db.models.channel_session import ChannelMessageSource, ChannelSession
from app.db.models.chat_file import ChatFile
from app.db.models.conversation import Conversation, Message, ScriptCalls, ToolCall
from app.db.models.conversation_favourite import ConversationFavourite
from app.db.models.conversation_last_read import ConversationLastRead
from app.db.models.conversation_share import ConversationShare
from app.db.models.message_reaction import MessageReaction
from app.db.models.notification import Notification
from app.db.models.room_activity import RoomMark, RoomPoll
from app.db.models.user import User
from app.repositories._search import contains_ci
from app.repositories.conversation_member import is_member, sources_visible
from app.repositories.organization import rooms_allowed
from app.schemas.conversation import HistoryCheckpointFrontier, WorkStatusFilter

# What `MessageFileRead` serializes, plus the key selectin groups rows by. A
# transcript never needs `parsed_content`, the upload's whole extracted text. It is
# narrowed per query rather than deferred on the model because `services/attachments.py`
# and `routes/v1/files.py` read it, and under asyncio a deferred load is a `MissingGreenlet`.
_MESSAGE_FILE_COLUMNS = (
    ChatFile.message_id,
    ChatFile.filename,
    ChatFile.mime_type,
    ChatFile.file_type,
)


type CodingHarness = Literal["claude_code", "codex"]


async def coding_agents_in_conversations(
    db: AsyncSession, conversation_ids: list[UUID]
) -> dict[UUID, list[CodingHarness]]:
    """Coding harnesses actually invoked here, newest first, once each.

    Read saved tool reports for the authorized page in one query. Refusals are
    plain text, and older reports may omit kind; neither current preferences nor
    an agent's edited spec can identify who worked in a historical conversation.
    """
    if not conversation_ids:
        return {}
    # PostgreSQL 16's soft validation lets plain refusals coexist with JSON
    # reports. Aggregate in SQL so only two labels per conversation cross the DB
    # boundary, rather than loading every coding task's answer into a list view.
    report = cast(
        case((func.pg_input_is_valid(ToolCall.result, "jsonb"), ToolCall.result), else_="{}"),
        JSONB,
    )
    harness = report["harness"].astext.label("harness")
    result = await db.execute(
        select(Message.conversation_id, harness)
        .join(ToolCall, ToolCall.message_id == Message.id)
        .where(
            Message.conversation_id.in_(conversation_ids),
            _tool_named(("run_coding_agent",)),
            harness.in_(("claude_code", "codex")),
            report["outcome"].astext.in_(("completed", "failed", "timed_out")),
        )
        .group_by(Message.conversation_id, harness)
        .order_by(Message.conversation_id, func.max(ToolCall.started_at).desc(), harness)
    )
    found: dict[UUID, list[CodingHarness]] = {}
    for conversation_id, harness_name in result.all():
        named: CodingHarness = "codex" if harness_name == "codex" else "claude_code"
        found.setdefault(conversation_id, []).append(named)
    return found


async def agents_in_conversations(
    db: AsyncSession, conversation_ids: list[UUID]
) -> dict[UUID, list[Agent]]:
    """Which agents each conversation was with, most recently used first.

    One query for the whole page rather than one per row: a conversation list is
    fifty rows, and the alternative is fifty round trips to render a chip.

    An agent appears once however many times it answered - the list says who took
    part, not how often. Ordering by its latest message or top-level run moves a
    reused agent back to the front; agent ids break ties across refreshes.

    **Two sources, and the second is why history works at all.** The message is the
    accurate one: `messages.agent_id` says which agent produced *that answer*, which
    is what a transcript needs. But it was written by a call that silently dropped
    the field for as long as web chat has existed, so every row before that fix has
    it null - and for those rows the attribution is not recoverable. `run_id` links a
    turn to its run from here on; nothing links the ones written before it.

    A *run* is recoverable: `agent_runs` has carried `conversation_id` and `agent_id`
    since it existed. It cannot say which answer came from which agent, and it does
    not have to - the question here is only "who took part in this conversation", and
    a completed run in it is exactly that evidence. So the two are merged, and a
    conversation from before the fix shows its agents.

    Every run, whatever it ended as. The list is read as "who is this thread with",
    and a run that failed, was stopped or is still going is a message addressed to
    that agent: counting only completed ones left a thread whose agent broke on its
    first turn without a face in the sidebar, as if nobody had been asked.

    And only *top-level* runs. A delegation gets an `agent_runs` row carrying the
    parent's `conversation_id` and a terminal status, so without the null test on
    `parent_run_id` every delegate the orchestrator called would appear as a
    participant the user never picked. A delegate answered the parent, not the
    conversation. The message-sourced half needs no such filter: `messages.agent_id`
    is the agent that produced the visible answer, and a delegation produces none.
    """
    if not conversation_ids:
        return {}

    # Both sources in one statement, aggregated on ids before the agents are
    # joined: the chip needs five columns, and grouping whole rows carried each
    # agent's draft spec through the aggregate, once per conversation (#2248).
    evidence = union_all(
        select(
            Message.conversation_id.label("conversation_id"),
            Message.agent_id.label("agent_id"),
            Message.created_at.label("at"),
        ).where(Message.conversation_id.in_(conversation_ids), Message.agent_id.is_not(None)),
        select(AgentRun.conversation_id, AgentRun.agent_id, AgentRun.created_at).where(
            AgentRun.conversation_id.in_(conversation_ids),
            AgentRun.parent_run_id.is_(None),
        ),
    ).subquery()
    latest = func.max(evidence.c.at).label("latest")
    latest_use = (
        select(evidence.c.conversation_id, evidence.c.agent_id, latest)
        .where(evidence.c.conversation_id.is_not(None))
        .group_by(evidence.c.conversation_id, evidence.c.agent_id)
        .subquery()
    )
    result = await db.execute(
        select(latest_use.c.conversation_id, Agent)
        .join(Agent, Agent.id == latest_use.c.agent_id)
        .options(
            load_only(Agent.id, Agent.slug, Agent.name, Agent.avatar_url, Agent.avatar_color),
            raiseload("*"),
        )
        .order_by(latest_use.c.conversation_id, latest_use.c.latest.desc(), Agent.id)
    )
    found: dict[UUID, list[Agent]] = {}
    for conversation_id, agent in result.all():
        found.setdefault(conversation_id, []).append(agent)
    return found


class ConversationHead(NamedTuple):
    """What a listing needs of a conversation it references: its name, and whose it is."""

    title: str
    user_id: UUID | None


async def titles_for(
    db: AsyncSession, conversation_ids: list[UUID], *, organization_id: UUID
) -> dict[UUID, ConversationHead]:
    """The title and owner of each of these conversations, inside one organization.

    One query for a whole page, and scoped: an id from somewhere else answers
    with nothing rather than with a title, which is what stops a listing from
    confirming that a conversation exists in an organization the caller is not in.

    The owner travels with the title because the chat page lists its owner's
    threads: a link offered to anybody else lands on an empty sidebar dressed
    as the conversation, so a listing has to know whose thread it is naming.
    """
    if not conversation_ids:
        return {}
    result = await db.execute(
        select(Conversation.id, Conversation.title, Conversation.user_id).where(
            Conversation.id.in_(conversation_ids),
            Conversation.organization_id == organization_id,
        )
    )
    return {row.id: ConversationHead(row.title, row.user_id) for row in result.all()}


async def count_by_agent(
    db: AsyncSession, agent_ids: list[UUID], *, organization_id: UUID
) -> dict[UUID, int]:
    """How many conversations each of these agents has answered in.

    Counted through `messages` and not off the conversation, because a
    conversation is not had with one agent - the picker can be changed mid-thread,
    which is why `agent_id` sits on the message. `distinct` is what keeps a long
    thread from counting as fifty.

    For the workspaces a whole agent shares: "how many chats reach these files" is
    a number a table can show, and asking it per row would be one query per
    workspace.
    """
    if not agent_ids:
        return {}
    result = await db.execute(
        select(Message.agent_id, func.count(distinct(Message.conversation_id)))
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(
            Message.agent_id.in_(agent_ids),
            Conversation.organization_id == organization_id,
        )
        .group_by(Message.agent_id)
    )
    return {agent_id: count for agent_id, count in result.all() if agent_id is not None}


async def lock_for_agent_admission(
    db: AsyncSession, *, conversation_id: UUID, organization_id: UUID
) -> Conversation | None:
    """Serialize reservations against other prompts and assistant message writes."""
    return await db.scalar(
        select(Conversation)
        .where(
            Conversation.id == conversation_id,
            Conversation.organization_id == organization_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )


async def answering_agents(db: AsyncSession, conversation_id: UUID) -> list[UUID]:
    """The agents that have answered in a conversation, in the order each first did.

    A conversation is not had with one agent: a person may bring another in with
    `@`, and one agent may pass the turn to another, so this is who takes part.
    Unscoped by organization for the reason `get_recent_messages` is: callers pass
    a conversation they have already resolved inside one.
    """
    first = func.min(Message.ordinal).label("first")
    result = await db.execute(
        select(Message.agent_id, first)
        .where(
            Message.conversation_id == conversation_id,
            Message.role == "assistant",
            Message.agent_id.is_not(None),
        )
        .group_by(Message.agent_id)
        .order_by(first)
    )
    return [agent_id for agent_id, _ in result.all() if agent_id is not None]


async def get_conversation_by_id(
    db: AsyncSession,
    conversation_id: UUID,
    *,
    include_messages: bool = False,
    include_summary: bool = False,
    fresh: bool = False,
) -> Conversation | None:
    """Get a conversation by ID without a tenant filter.

    Deliberately unscoped, like :func:`app.repositories.channel_bot.get_for_inbound`:
    callers that serve a member must go through
    :meth:`app.services.conversation.ConversationService.get_conversation`, which
    takes the active organization and enforces it. Grep for this function when
    auditing cross-tenant reads.

    The large model summary is excluded and refuses implicit loading unless
    `include_summary` is requested. Only model-history reconstruction needs it.
    """
    summary_options = (
        () if include_summary else (defer(Conversation.summary_messages, raiseload=True),)
    )
    if include_messages or include_summary:
        query = (
            select(Conversation).options(*summary_options).where(Conversation.id == conversation_id)
        )
        if include_messages:
            query = query.options(
                selectinload(Conversation.messages).selectinload(Message.tool_calls),
                selectinload(Conversation.messages)
                .selectinload(Message.files)
                .load_only(*_MESSAGE_FILE_COLUMNS, raiseload=True),
            )
        result = await db.execute(query.execution_options(populate_existing=fresh))
        return result.scalar_one_or_none()
    if fresh:
        return await db.get(
            Conversation, conversation_id, options=summary_options, populate_existing=True
        )
    return await db.get(Conversation, conversation_id, options=summary_options)


async def lock_for_deletion(
    db: AsyncSession, *, conversation_id: UUID, organization_id: UUID
) -> Conversation | None:
    """Lock the authorized tenant's parent before workspace deletion takes child locks.

    Refresh the identity-map row so authorization after the wait sees current ownership.
    """
    return await db.scalar(
        select(Conversation)
        .where(Conversation.id == conversation_id, Conversation.organization_id == organization_id)
        .options(defer(Conversation.summary_messages, raiseload=True))
        .execution_options(populate_existing=True)
        .with_for_update()
    )


async def get_guardrail_revision(db: AsyncSession, conversation_id: UUID) -> int | None:
    """The current refusal revision, independent of the session's identity map."""
    return await db.scalar(
        select(Conversation.guardrail_revision).where(Conversation.id == conversation_id)
    )


async def words_of(
    db: AsyncSession, conversation_id: UUID, *, author_user_id: UUID, limit: int
) -> list[str]:
    """What one member wrote in a conversation, newest first, as they wrote it.

    `content` only: `model_content` is the turn as the model received it, with a
    briefing about each attached file added by this deployment.
    """
    rows = await db.scalars(
        select(Message.content)
        .where(
            Message.conversation_id == conversation_id,
            Message.role == "user",
            Message.author_user_id == author_user_id,
        )
        .order_by(Message.ordinal.desc())
        .limit(limit)
    )
    return list(rows)


def with_work_status(work_status: WorkStatusFilter | None) -> tuple[ColumnElement[bool], ...]:
    """What narrows a listing to one work status; `none` is the chats without one."""
    if work_status is None:
        return ()
    if work_status == "none":
        return (Conversation.work_status.is_(None),)
    return (Conversation.work_status == work_status,)


def _list_filters(
    *,
    search: str | None = None,
    agent_id: UUID | None = None,
    include_archived: bool = False,
    archived_only: bool = False,
    hide_api: bool = False,
    hide_channels: bool = False,
    project_id: UUID | None = None,
    for_model: bool = False,
    project_scope: Literal["include", "only", "exclude"] = "include",
    work_status: WorkStatusFilter | None = None,
) -> list[ColumnElement[bool]]:
    """The predicates both conversation listings narrow by.

    Written once because the two listings have to agree: the member sidebar and
    `/admin/conversations` ask the same three questions of a thread, and a
    difference between them would read as data missing from one screen rather
    than as two queries.

    `agent_id` narrows to threads *an agent answered in*, which is an EXISTS on
    messages rather than a column on the conversation: an agent is not a
    property of a thread - the picker can be changed mid-conversation, so one
    thread can have several. A join would multiply the rows and quietly inflate
    every message count on the admin page.

    Tenancy is **not** here. Each caller owns its own scope - the member listing
    filters on `organization_id` before any of this, the admin listing
    deliberately does not - and a predicate that sometimes carries a tenant
    filter is one nobody can read a guarantee out of. An `agent_id` belonging to
    another organization needs no special case: the EXISTS runs against messages
    of conversations the caller's own scope already narrowed, so it matches
    nothing rather than confirming the agent exists.
    """
    filters: list[ColumnElement[bool]] = [Conversation.origin.is_distinct_from("workflow")]
    if for_model:
        filters.append(
            ~select(Message.id)
            .where(Message.conversation_id == Conversation.id, Message.guardrail_refused.is_(True))
            .correlate(Conversation)
            .exists()
        )
    if project_id is not None:
        filters.append(Conversation.project_id == project_id)
    if project_scope == "only":
        filters.append(Conversation.project_id.is_not(None))
    elif project_scope == "exclude":
        filters.append(Conversation.project_id.is_(None))
    filters.extend(with_work_status(work_status))
    if hide_api:
        # Null for every conversation opened in the console or a channel.
        filters.append(or_(Conversation.origin.is_(None), Conversation.origin != "api"))
    if hide_channels:
        # A thread a bot answers in belongs to its channel, not to the console's
        # list. An EXISTS on the session rather than a join, for the reason the
        # agent filter below gives: a join would multiply the rows.
        filters.append(
            ~select(ChannelSession.id)
            .where(ChannelSession.conversation_id == Conversation.id)
            .correlate(Conversation)
            .exists()
        )
    if search:
        filters.append(contains_ci(Conversation.title, search))
    if agent_id is not None:
        # `select_from` and `correlate` are both load-bearing. Left to itself
        # SQLAlchemy correlates *every* table it recognises from the enclosing
        # query - including `messages` - and the subquery ends up with no FROM
        # clause at all, which raises rather than returning wrong rows. Only
        # `conversations` may be correlated; `messages` is what this selects.
        filters.append(
            select(Message.id)
            .select_from(Message)
            .where(Message.conversation_id == Conversation.id, Message.agent_id == agent_id)
            .correlate(Conversation)
            .exists()
        )
    if archived_only:
        filters.append(Conversation.is_archived.is_(True))
    elif not include_archived:
        filters.append(Conversation.is_archived.is_(False))
    return filters


async def authors_of(db: AsyncSession, identity_ids: list[UUID]) -> dict[UUID, ChannelIdentity]:
    """The chat accounts behind a page of messages, keyed by id.

    One query for the whole transcript rather than one per turn, for the reason
    :func:`agents_in_conversations` gives: a thread is a hundred messages and the
    alternative is a hundred round trips to render a hundred names.

    An empty list asks nothing - a dashboard thread has no chat accounts in it at
    all, which is the common case.
    """
    if not identity_ids:
        return {}
    result = await db.execute(
        select(ChannelIdentity).where(ChannelIdentity.id.in_(set(identity_ids)))
    )
    return {identity.id: identity for identity in result.scalars().all()}


class RoutineLogAccess(NamedTuple):
    visible_agent_ids: Select[tuple[UUID]]


def _own_routine_log(user_id: UUID, access: RoutineLogAccess) -> ColumnElement[bool]:
    allowed: ColumnElement[bool] = Agent.id.in_(access.visible_agent_ids)
    return and_(
        Conversation.user_id.is_(None),
        Conversation.project_id.is_(None),
        select(AgentTrigger.id)
        .join(Agent, Agent.id == AgentTrigger.agent_id)
        .where(
            AgentTrigger.conversation_id == Conversation.id,
            AgentTrigger.organization_id == Conversation.organization_id,
            Agent.organization_id == Conversation.organization_id,
            AgentTrigger.created_by_user_id == user_id,
            allowed,
        )
        .correlate(Conversation)
        .exists(),
    )


def _reachable_by(
    user_id: UUID,
    participant_ids: Collection[UUID],
    project_ids: Collection[UUID],
    routine_access: RoutineLogAccess | None = None,
) -> ColumnElement[bool]:
    """Whose conversation list a thread appears in.

    Theirs if they own it, and theirs if they are a *confirmed* participant of
    the room it came from. Participation used to be a correlated `EXISTS` over
    `messages.channel_identity_id` - who spoke - and speaking once kept the
    thread readable after the platform removed them from the channel (#641). So
    the ids arrive vetted instead: the caller runs :func:`participation_claims`
    through `app.services.channels.membership`, which asks the platform, and
    hands over only the threads whose membership held up.

    The default is therefore the narrow one. A caller that passes nothing gets
    owner-only, which fails safe - forgetting the participation step hides a
    thread rather than showing it to somebody who was removed.

    Owning reaches only a chat outside any project. One in a project is
    reached through the project, its starter's included: a person who lost the
    project would otherwise still list a chat that answers 404 when opened.
    `project_ids` are the projects this person may see, decided by the caller
    on the projects as they stand - a predicate over them rather than a list of
    their chats, which grows with every chat a busy project holds.
    """
    from app.services.authz.conversation_policy import conversation_list_reach

    routine_clause = None if routine_access is None else _own_routine_log(user_id, routine_access)
    return conversation_list_reach(user_id, participant_ids, project_ids, routine_clause)


async def waiting_chat_questions(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    usable_project_ids: Collection[UUID],
    participant_ids: Collection[UUID],
    asked_since: datetime,
    skip: int,
    limit: int,
    reach: ColumnElement[bool] | None = None,
) -> tuple[Sequence[tuple[UUID, UUID, str | None, str, datetime]], int]:
    """Page this person's unexpired web questions in chats they can continue."""
    edit_share = select(ConversationShare.id).where(
        ConversationShare.conversation_id == Conversation.id,
        ConversationShare.shared_with == user_id,
        ConversationShare.permission == "edit",
    )
    waiting = (
        select(
            AgentRun.id.label("run_id"),
            Conversation.id.label("conversation_id"),
            Conversation.title,
            Agent.name,
            type_coerce(AgentRun.ended_at, DateTime(timezone=True)).label("asked_at"),
        )
        .join(Conversation, Conversation.id == AgentRun.conversation_id)
        .join(Agent, Agent.id == AgentRun.agent_id)
        .where(
            AgentRun.organization_id == organization_id,
            Conversation.organization_id == organization_id,
            Agent.organization_id == organization_id,
            AgentRun.user_id == user_id,
            AgentRun.surface == RunSurface.WEB.value,
            AgentRun.parent_run_id.is_(None),
            AgentRun.is_test.is_(False),
            or_(AgentRun.key_scopes.is_(None), AgentRun.key_scopes == JSONB.NULL),
            AgentRun.status == RunStatus.AWAITING_ANSWER.value,
            AgentRun.ended_at > asked_since,
            AgentRun.paused_state["questions"] != [],
            # Resume refuses nonempty private history without destination proof.
            # Do not turn the navigation read into a broader stored-state validator.
            or_(
                AgentRun.paused_state["messages"].astext.is_(None),
                AgentRun.paused_state["messages"] == [],
                func.jsonb_typeof(AgentRun.paused_state["history_provenance"]) == "object",
            ),
            or_(
                AgentRun.paused_state["question_results"].astext.is_(None),
                AgentRun.paused_state["question_results"] == {},
            ),
            Conversation.origin.is_distinct_from("workflow"),
            Conversation.is_archived.is_(False),
            or_(Conversation.project_id.is_(None), Conversation.project_id.in_(usable_project_ids)),
            reach
            if reach is not None
            else or_(
                _reachable_by(user_id, participant_ids, usable_project_ids),
                and_(Conversation.project_id.is_(None), edit_share.exists()),
            ),
            sources_visible(Conversation.source_room_ids, organization_id, user_id),
        )
    )
    rows = await db.execute(
        waiting.order_by(AgentRun.ended_at, AgentRun.id).offset(skip).limit(limit)
    )
    total = await db.scalar(select(func.count()).select_from(waiting.subquery()))
    return [
        (run_id, conversation_id, title, agent, asked_at)
        for run_id, conversation_id, title, agent, asked_at in rows
    ], total or 0


class ParticipationClaim(NamedTuple):
    """One "I spoke there" fact, addressed well enough to check it.

    The conversation a chat account of the user's wrote in, and the bot and
    platform chat the thread belongs to - which is what
    `app.services.channels.membership` needs to ask the platform whether the
    account is *still* in that channel. A claim is who spoke, never who may
    read (#641); nothing may treat one as access without that check.
    """

    conversation_id: UUID
    platform_user_id: str
    bot_id: UUID
    platform_chat_id: str


async def participation_claims(
    db: AsyncSession,
    *,
    user_id: UUID,
    organization_id: UUID | None = None,
    conversation_id: UUID | None = None,
) -> list[ParticipationClaim]:
    """Every channel this user's chat accounts have spoken in, by conversation.

    One query for the whole listing: messages joined to the identity that wrote
    them, to the session that names the room, distinct over the four scalars -
    scalars because `channel_bots` carries `json` columns, which have no
    equality operator, so a `DISTINCT` over the row itself is a 500 on a real
    database (see :func:`app.repositories.channel_session.bots_by_identity`).

    The join to `channel_sessions` is inner on purpose. A thread the session no
    longer points at - `/new` re-points `conversation_id` at a fresh row - has
    no channel anybody can ask about, and a claim that cannot be checked is
    refused rather than trusted (#641). The owner and an explicit share still
    reach such a thread; participation alone does not.
    """
    query = (
        select(
            Message.conversation_id,
            ChannelIdentity.platform_user_id,
            ChannelSession.bot_id,
            ChannelSession.platform_chat_id,
        )
        .join(ChannelIdentity, ChannelIdentity.id == Message.channel_identity_id)
        .join(ChannelSession, ChannelSession.conversation_id == Message.conversation_id)
        .where(ChannelIdentity.user_id == user_id)
        .distinct()
    )
    if organization_id is not None:
        query = query.join(Conversation, Conversation.id == Message.conversation_id).where(
            Conversation.organization_id == organization_id
        )
    if conversation_id is not None:
        query = query.where(Message.conversation_id == conversation_id)
    result = await db.execute(query)
    return [ParticipationClaim(*row) for row in result.all()]


# What a listing reads of each row - what `ConversationRead` draws, and no more.
# The rest is a run's working state: `summary_messages` is the summarised history
# itself, 3.7 KB on average in production and over 500 KB on a long thread, and a
# sidebar fetched and decoded it for thirty rows on every refresh. `raiseload`, so a
# caller that starts reading one of them from a listed row fails in a test rather
# than lazily loading per row.
LISTED_COLUMNS = (
    Conversation.id,
    Conversation.user_id,
    Conversation.organization_id,
    Conversation.title,
    Conversation.is_archived,
    # Whether the row may be opened at all, asked of rows a listing loaded first.
    Conversation.source_room_ids,
    Conversation.work_status,
    Conversation.project_id,
    Conversation.origin,
    Conversation.kind,
    Conversation.created_at,
    Conversation.updated_at,
    Conversation.forked_from_conversation_id,
    Conversation.forked_from_message_id,
)


def _sort_columns() -> dict[str, Any]:
    """The columns a conversation listing can be ordered by, before the extras.

    Three of the sortable columns are nullable, and Postgres sorts NULL *first*
    on a descending order - so the default page opened on every thread that had
    never been written to, above the one updated a second ago, and they held the
    top of page one permanently. `updated_at` is null until the first edit,
    which is why it is coalesced here; `title` is null until one is generated.
    """
    return {
        "title": Conversation.title,
        "created_at": Conversation.created_at,
        "updated_at": func.coalesce(Conversation.updated_at, Conversation.created_at),
    }


def _ordering(columns: dict[str, Any], sort_by: str, sort_dir: str) -> Any:
    """One `ORDER BY`, defaulting to recency when the key is not one we sort on.

    A row with nothing in the sorted column sorts last whichever way the column
    is pointing: "no title" is not the largest title.
    """
    column = columns.get(sort_by, columns["updated_at"])
    column = column.desc() if sort_dir == "desc" else column.asc()
    return column.nulls_last()


def favourited_by(user_id: UUID) -> ColumnElement[bool]:
    """Whether this reader has starred the conversation the query is over.

    An `EXISTS` rather than a join, for the reason `agent_id` is one in
    :func:`_list_filters`: a join against a table keyed on `(user_id,
    conversation_id)` cannot multiply a row today, and would the moment anything
    else is keyed differently. Correlated on `Conversation` alone, or SQLAlchemy
    correlates every table it recognises and the subquery loses its FROM.
    """
    return (
        select(ConversationFavourite.conversation_id)
        .select_from(ConversationFavourite)
        .where(
            ConversationFavourite.conversation_id == Conversation.id,
            ConversationFavourite.user_id == user_id,
        )
        .correlate(Conversation)
        .exists()
    )


# A run left "running" by a worker that died is not a run anybody is waiting on;
# past this the conversation stops showing as at work rather than spinning forever.
RUNNING_HORIZON = timedelta(hours=2)


class RunningActivity(NamedTuple):
    since: datetime
    run_ids: list[UUID]


async def running_activity(
    db: AsyncSession, conversation_ids: Collection[UUID]
) -> dict[UUID, RunningActivity]:
    """Active top-level run identities and their earliest start, in one page query."""
    if not conversation_ids:
        return {}
    result = await db.execute(
        select(AgentRun.conversation_id, func.min(AgentRun.started_at), func.array_agg(AgentRun.id))
        .where(
            AgentRun.conversation_id.in_(list(conversation_ids)),
            AgentRun.parent_run_id.is_(None),
            AgentRun.status == RunStatus.RUNNING,
            AgentRun.surface != RunSurface.FOLLOW_UPS.value,
            AgentRun.ended_at.is_(None),
            AgentRun.started_at >= datetime.now(UTC) - RUNNING_HORIZON,
        )
        .group_by(AgentRun.conversation_id)
    )
    return {
        identifier: RunningActivity(since, list(run_ids))
        for identifier, since, run_ids in result.all()
        if identifier is not None and since is not None
    }


async def running_since(
    db: AsyncSession, conversation_ids: Collection[UUID]
) -> dict[UUID, datetime]:
    """Earliest start of active runs; callers needing identities use running_activity."""
    return {
        identifier: activity.since
        for identifier, activity in (await running_activity(db, conversation_ids)).items()
    }


async def running_users(db: AsyncSession, conversation_ids: Collection[UUID]) -> dict[UUID, UUID]:
    """Who started the run still at work in each of these conversations.

    The same runs `running_since` counts, so a list saying a thread is busy and
    one saying who is busy in it agree. The earliest, where two are running.
    """
    if not conversation_ids:
        return {}
    result = await db.execute(
        select(AgentRun.conversation_id, AgentRun.user_id)
        .where(
            AgentRun.conversation_id.in_(list(conversation_ids)),
            AgentRun.parent_run_id.is_(None),
            AgentRun.status == RunStatus.RUNNING,
            AgentRun.surface != RunSurface.FOLLOW_UPS.value,
            AgentRun.ended_at.is_(None),
            AgentRun.started_at >= datetime.now(UTC) - RUNNING_HORIZON,
            AgentRun.user_id.is_not(None),
        )
        .order_by(AgentRun.started_at.desc())
    )
    # Newest first, so the earliest run's person is the one left standing.
    return dict(result.all())


async def readers_of(
    db: AsyncSession, conversation_ids: Collection[UUID]
) -> dict[UUID, list[tuple[User, datetime]]]:
    """Who has had each of these conversations open, and when last - newest first.

    One query for a page. Read from the rows `mark_read` keeps for the unread
    mark, which is exactly the record of somebody having had the thread open.
    """
    if not conversation_ids:
        return {}
    result = await db.execute(
        select(ConversationLastRead.conversation_id, User, ConversationLastRead.read_at)
        .join(User, User.id == ConversationLastRead.user_id)
        .where(ConversationLastRead.conversation_id.in_(list(conversation_ids)))
        .order_by(ConversationLastRead.read_at.desc())
    )
    readers: dict[UUID, list[tuple[User, datetime]]] = {}
    for conversation_id, user, read_at in result.all():
        readers.setdefault(conversation_id, []).append((user, read_at))
    return readers


async def messages_by_id(db: AsyncSession, message_ids: Collection[UUID]) -> dict[UUID, Message]:
    """These messages, keyed by id; one query, and none for an empty set."""
    if not message_ids:
        return {}
    result = await db.execute(select(Message).where(Message.id.in_(set(message_ids))))
    return {message.id: message for message in result.scalars().all()}


async def release_project_chats(db: AsyncSession, *, user_id: UUID) -> None:
    """Take this person off the project chats they started, so the chats outlive them.

    Called as their account goes: the `users` cascade deletes the rows that
    still name them, and a project's chat is its members' to keep.
    """
    await db.execute(
        sql_update(Conversation)
        .where(Conversation.user_id == user_id, Conversation.project_id.is_not(None))
        .values(user_id=None)
    )
    await db.flush()


async def users_by_id(db: AsyncSession, user_ids: Collection[UUID]) -> dict[UUID, User]:
    """These people, keyed by id; one query, and none for an empty set."""
    if not user_ids:
        return {}
    result = await db.execute(select(User).where(User.id.in_(set(user_ids))))
    return {user.id: user for user in result.scalars().all()}


async def favourite_ids(
    db: AsyncSession, *, user_id: UUID, conversation_ids: Collection[UUID]
) -> set[UUID]:
    """Which of these conversations this reader has starred.

    One query for a whole page rather than a column on each row: the flag is the
    caller's, so it cannot be selected with the conversation without putting the
    reader into every query that reads one.
    """
    if not conversation_ids:
        return set()
    result = await db.execute(
        select(ConversationFavourite.conversation_id).where(
            ConversationFavourite.user_id == user_id,
            ConversationFavourite.conversation_id.in_(conversation_ids),
        )
    )
    return set(result.scalars().all())


async def mark_read(
    db: AsyncSession, *, user_id: UUID, conversation_id: UUID, through: Collection[UUID] = ()
) -> datetime:
    """Record that this reader has the conversation open now, and say how far they have read.

    An upsert that only ever moves forward, so a retried or late request cannot
    make an answer the reader has seen look new again; the database's clock, the
    one an answer's `created_at` was stamped by, so the two compare.

    `through` are the last messages they were shown, in no order: the newest of them
    counts. One written while this was on its way is still unread, and still told to
    their phone. With none, everything the conversation holds by now is read.
    """
    newest = (
        select(func.max(Message.ordinal))
        .where(
            Message.conversation_id == conversation_id,
            Message.id.in_(list(through)) if through else true(),
        )
        .scalar_subquery()
    )
    stmt = pg_insert(ConversationLastRead).values(
        user_id=user_id, conversation_id=conversation_id, read_ordinal=newest
    )
    return (
        await db.execute(
            stmt.on_conflict_do_update(
                index_elements=["user_id", "conversation_id"],
                set_={
                    "read_at": func.greatest(ConversationLastRead.read_at, stmt.excluded.read_at),
                    "read_ordinal": func.greatest(
                        ConversationLastRead.read_ordinal, stmt.excluded.read_ordinal
                    ),
                },
            ).returning(ConversationLastRead.read_at)
        )
    ).scalar_one()


async def unread_ids(
    db: AsyncSession, *, user_id: UUID, conversation_ids: Collection[UUID]
) -> set[UUID]:
    """Which of these conversations have an answer this reader has not seen.

    One query for a page. Unread while the newest assistant message is newer than
    the reader's last read of it, or when they have never opened it and it has an
    answer - a routine's run-log, a thread somebody shared.
    """
    if not conversation_ids:
        return set()
    last_answer = (
        select(Message.conversation_id, func.max(Message.created_at).label("at"))
        .where(Message.conversation_id.in_(list(conversation_ids)), Message.role == "assistant")
        .group_by(Message.conversation_id)
        .subquery()
    )
    result = await db.execute(
        select(last_answer.c.conversation_id)
        .outerjoin(
            ConversationLastRead,
            (ConversationLastRead.conversation_id == last_answer.c.conversation_id)
            & (ConversationLastRead.user_id == user_id),
        )
        .where(
            or_(
                ConversationLastRead.read_at.is_(None),
                last_answer.c.at > ConversationLastRead.read_at,
            )
        )
    )
    return set(result.scalars().all())


async def count_unread_chats(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    reach: ColumnElement[bool] | None = None,
) -> int:
    """How many of this person's own chats hold an answer they have not seen.

    The chats they started in the console and did not archive, by the rule of
    `unread_ids`. Threads of a channel or the API, and rooms, are not among them.
    """
    seen = (
        select(ConversationLastRead.read_at)
        .where(
            ConversationLastRead.conversation_id == Conversation.id,
            ConversationLastRead.user_id == user_id,
        )
        .correlate(Conversation)
        .scalar_subquery()
    )
    new_answer = (
        select(Message.id)
        .where(
            Message.conversation_id == Conversation.id,
            Message.role == "assistant",
            Message.created_at > func.coalesce(seen, datetime.min.replace(tzinfo=UTC)),
        )
        .correlate(Conversation)
        .exists()
    )
    return (
        await db.scalar(
            select(func.count())
            .select_from(Conversation)
            .where(
                Conversation.organization_id == organization_id,
                Conversation.kind == "chat",
                reach if reach is not None else _reachable_by(user_id, (), ()),
                *_list_filters(hide_api=True, hide_channels=True),
                new_answer,
            )
        )
        or 0
    )


async def read_times(
    db: AsyncSession, *, user_id: UUID, conversation_ids: Collection[UUID]
) -> dict[UUID, datetime]:
    """When this reader last opened each of these conversations; unopened ones are absent."""
    if not conversation_ids:
        return {}
    result = await db.execute(
        select(ConversationLastRead.conversation_id, ConversationLastRead.read_at).where(
            ConversationLastRead.user_id == user_id,
            ConversationLastRead.conversation_id.in_(list(conversation_ids)),
        )
    )
    return dict(result.tuples().all())


async def set_favourite(
    db: AsyncSession, *, user_id: UUID, conversation_id: UUID, favourite: bool
) -> None:
    """Star or unstar one conversation for one reader.

    Idempotent in both directions, and under contention as well as on a retry.
    A star is a preference rather than a transaction, and a toast saying
    "already a favourite" would be the interface apologising for agreeing.

    **A read-then-insert is not enough.** Two overlapping POSTs for the same
    pair both saw `existing is None` and the second `flush()` raised on the
    primary key - an integrity error out of an endpoint that promises success,
    which a double-click or a retried request reaches (#1254). `ON CONFLICT DO
    NOTHING` is the shape `channel_identity_repo.get_or_create` already uses for
    this: `DO NOTHING` waits on a concurrent *uncommitted* insert of the same
    key, because it cannot decide until that transaction ends, and then writes
    nothing.

    The delete is a statement rather than a fetch-then-delete for the same
    reason: `DELETE ... WHERE` on a row another transaction is removing affects
    zero rows instead of raising, and "it was already gone" is the outcome the
    caller asked for.
    """
    if favourite:
        await db.execute(
            pg_insert(ConversationFavourite)
            .values(user_id=user_id, conversation_id=conversation_id)
            .on_conflict_do_nothing(index_elements=["user_id", "conversation_id"])
        )
    else:
        await db.execute(
            sql_delete(ConversationFavourite).where(
                ConversationFavourite.user_id == user_id,
                ConversationFavourite.conversation_id == conversation_id,
            )
        )
    await db.flush()


async def get_conversations_by_user(
    db: AsyncSession,
    user_id: UUID | None = None,
    *,
    organization_id: UUID,
    skip: int = 0,
    limit: int = 50,
    search: str | None = None,
    agent_id: UUID | None = None,
    include_archived: bool = False,
    archived_only: bool = False,
    sort_by: str = "updated_at",
    sort_dir: str = "desc",
    favourites_first_for: UUID | None = None,
    participant_conversation_ids: Collection[UUID] = frozenset(),
    visible_project_ids: Collection[UUID] = frozenset(),
    routine_access: RoutineLogAccess | None = None,
    reach: ColumnElement[bool] | None = None,
    hide_api: bool = False,
    hide_channels: bool = False,
    project_id: UUID | None = None,
    for_model: bool = False,
    project_scope: Literal["include", "only", "exclude"] = "include",
    work_status: WorkStatusFilter | None = None,
) -> list[Conversation]:
    """Get one organization's conversations, optionally narrowed to one user.

    `organization_id` is a required keyword with no default: a call that omits
    the tenant would return every tenant's rows, and that mistake must not look
    like an ordinary call. The narrowing arguments after it are shared with the
    admin listing - see :func:`_list_filters` for what each one means.

    `favourites_first_for` puts this reader's starred threads at the top, and it
    has to happen **here** rather than by grouping the page after it arrives: the
    list is paged, so a favourite sorted into page two by recency would sit under
    fifty threads that are not favourites (#929). Within each band the chosen
    sort still applies, because "the order you starred them in" is a second
    ordering nobody asked for.

    `participant_conversation_ids` widens a user's list to channel threads whose
    membership the caller has already confirmed against the platform - see
    :func:`_reachable_by` for why they arrive vetted rather than derived here.
    `visible_project_ids` widens it to every chat in the projects the caller
    decided this person may see.
    """
    query = (
        select(Conversation)
        .options(load_only(*LISTED_COLUMNS, raiseload=True))
        .where(Conversation.organization_id == organization_id)
    )
    if reach is not None:
        query = query.where(reach)
    elif user_id:
        query = query.where(
            _reachable_by(
                user_id, participant_conversation_ids, visible_project_ids, routine_access
            )
        )
    for condition in _list_filters(
        search=search,
        agent_id=agent_id,
        include_archived=include_archived,
        archived_only=archived_only,
        hide_api=hide_api,
        hide_channels=hide_channels,
        project_id=project_id,
        for_model=for_model,
        project_scope=project_scope,
        work_status=work_status,
    ):
        query = query.where(condition)
    orders = [] if favourites_first_for is None else [favourited_by(favourites_first_for).desc()]
    orders.append(_ordering(_sort_columns(), sort_by, sort_dir))
    query = query.order_by(*orders, Conversation.id.asc()).offset(skip).limit(limit)
    result = await db.execute(query)
    return list(result.scalars().all())


async def admin_list_with_users(
    db: AsyncSession,
    *,
    skip: int = 0,
    limit: int = 50,
    search: str | None = None,
    user_id: UUID | None = None,
    agent_id: UUID | None = None,
    include_archived: bool = False,
    archived_only: bool = False,
    sort_by: str = "updated_at",
    sort_dir: str = "desc",
) -> tuple[list[tuple[Conversation, int, str | None]], int]:
    """Admin: list conversations across all users with message counts and owner email.

    Returns list of (conversation, message_count, user_email) tuples and total count.

    Narrows by the same predicates as the member listing - :func:`_list_filters`
    says what each one means, and `agent_id` in particular - and sorts by the
    same columns plus the two only this listing has.
    """
    msg_count_col = func.count(Message.id).label("message_count")
    query = (
        select(Conversation, msg_count_col, User.email.label("user_email"))
        .outerjoin(Message, Message.conversation_id == Conversation.id)
        .outerjoin(User, User.id == Conversation.user_id)
        .group_by(Conversation.id, User.email)
    )
    count_query = select(func.count()).select_from(Conversation)

    if user_id is not None:
        query = query.where(Conversation.user_id == user_id)
        count_query = count_query.where(Conversation.user_id == user_id)
    for condition in _list_filters(
        search=search,
        agent_id=agent_id,
        include_archived=include_archived,
        archived_only=archived_only,
    ):
        query = query.where(condition)
        count_query = count_query.where(condition)

    # `owner` is null for every conversation that arrived through a channel
    # rather than a user, which is why this listing sorts nulls last too.
    sort_columns: dict[str, Any] = {
        **_sort_columns(),
        "owner": User.email,
        "messages": msg_count_col,
    }
    query = query.order_by(_ordering(sort_columns, sort_by, sort_dir)).offset(skip).limit(limit)

    total = await db.scalar(count_query) or 0
    rows = (await db.execute(query)).all()
    return [(conv, msg_count, email) for conv, msg_count, email in rows], total


async def count_conversations(
    db: AsyncSession,
    user_id: UUID | None = None,
    *,
    organization_id: UUID,
    search: str | None = None,
    agent_id: UUID | None = None,
    include_archived: bool = False,
    archived_only: bool = False,
    participant_conversation_ids: Collection[UUID] = frozenset(),
    visible_project_ids: Collection[UUID] = frozenset(),
    routine_access: RoutineLogAccess | None = None,
    reach: ColumnElement[bool] | None = None,
    hide_api: bool = False,
    hide_channels: bool = False,
    project_id: UUID | None = None,
    for_model: bool = False,
    project_scope: Literal["include", "only", "exclude"] = "include",
    work_status: WorkStatusFilter | None = None,
) -> int:
    """Count one organization's conversations, optionally narrowed to one user.

    Takes the same narrowing as :func:`get_conversations_by_user` because it
    answers a question about that page: a total counted without the filters the
    page was fetched with is a number that contradicts the rows under it -
    which includes the vetted participation set.
    """
    query = select(func.count(Conversation.id)).where(
        Conversation.organization_id == organization_id
    )
    if reach is not None:
        query = query.where(reach)
    elif user_id:
        query = query.where(
            _reachable_by(
                user_id, participant_conversation_ids, visible_project_ids, routine_access
            )
        )
    for condition in _list_filters(
        search=search,
        agent_id=agent_id,
        include_archived=include_archived,
        archived_only=archived_only,
        hide_api=hide_api,
        hide_channels=hide_channels,
        project_id=project_id,
        for_model=for_model,
        project_scope=project_scope,
        work_status=work_status,
    ):
        query = query.where(condition)
    result = await db.execute(query)
    return result.scalar() or 0


async def create_conversation(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID | None = None,
    title: str | None = None,
    origin: str | None = None,
    project_id: UUID | None = None,
) -> Conversation:
    """Create a new conversation owned by an organization.

    `organization_id` has no default on purpose: every conversation belongs to
    a tenant, and a caller that cannot name one has a bug rather than a default.
    `user_id` stays optional - channel conversations have no user.
    """
    conversation = Conversation(
        user_id=user_id,
        organization_id=organization_id,
        title=title,
        origin=origin,
        project_id=project_id,
    )
    db.add(conversation)
    await db.flush()
    await db.refresh(conversation)
    return conversation


class ForkRowCounts(NamedTuple):
    """Counts in a bounded prefix, saturated at each requested limit plus one."""

    messages: int
    tool_calls: int


async def lock_fork_history(
    db: AsyncSession,
    *,
    source: Conversation,
    through: Message,
    message_limit: int,
    tool_call_limit: int,
) -> ForkRowCounts | None:
    """Lock the source and its bounded prefix without loading any transcript payload.

    Parent and message locks also fence new messages and calls through their foreign
    keys. Existing call rows are locked separately, so a draft edit cannot grow the
    payload between measurement and copying. Missing source/answer means it was
    deleted since authorization; oversized prefixes return counts above a limit.
    The caller holds these locks through its transaction, including the copy.
    """
    parent = await db.scalar(
        select(Conversation)
        .options(defer(Conversation.summary_messages, raiseload=True), raiseload("*"))
        .execution_options(populate_existing=True)
        .where(
            Conversation.id == source.id,
            Conversation.user_id == source.user_id,
            Conversation.organization_id == source.organization_id,
        )
        .with_for_update()
    )
    if parent is None:
        return None
    answer = await db.scalar(
        select(Message)
        .options(
            load_only(
                Message.id, Message.conversation_id, Message.role, Message.ordinal, raiseload=True
            ),
            raiseload("*"),
        )
        .execution_options(populate_existing=True)
        .where(
            Message.id == through.id,
            Message.conversation_id == source.id,
            Message.role == "assistant",
        )
        .with_for_update()
    )
    if answer is None:
        return None
    message_ids = list(
        (
            await db.scalars(
                select(Message.id)
                .where(Message.conversation_id == source.id, Message.ordinal <= through.ordinal)
                .order_by(Message.ordinal)
                .limit(message_limit + 1)
                .with_for_update()
            )
        ).all()
    )
    tool_ids = (
        await db.scalars(
            select(ToolCall.id)
            .where(ToolCall.message_id.in_(message_ids))
            .order_by(ToolCall.id)
            .limit(tool_call_limit + 1)
            .with_for_update()
        )
    ).all()
    return ForkRowCounts(len(message_ids), len(tool_ids))


async def has_message_after(db: AsyncSession, *, source_id: UUID, ordinal: int) -> bool:
    """Whether the current checklist could include work after this fork point."""
    return bool(
        await db.scalar(
            select(
                exists().where(
                    Message.conversation_id == source_id,
                    Message.ordinal > ordinal,
                )
            )
        )
    )


async def fork_payload_bytes(db: AsyncSession, *, source_id: UUID, ordinal: int) -> int:
    """Measure the locked prefix's UTF-8 payload in SQL, before loading or inserting it.

    Called only after `lock_fork_history` has bounded and locked every row. Include
    tool arguments/results, attachment text and the summary when it will be copied.
    """
    message_ids = select(Message.id).where(
        Message.conversation_id == source_id, Message.ordinal <= ordinal
    )
    message_bytes = (
        select(
            func.coalesce(
                func.sum(
                    func.octet_length(func.coalesce(Message.content, ""))
                    + func.octet_length(func.coalesce(Message.quoted_excerpt, ""))
                    + func.octet_length(func.coalesce(Message.thinking, ""))
                    + func.octet_length(func.coalesce(Message.attachment_context, ""))
                    + func.octet_length(func.coalesce(Message.model_content, ""))
                    + func.octet_length(func.coalesce(cast(Message.parts, Text), ""))
                ),
                0,
            )
        )
        .where(Message.id.in_(message_ids))
        .scalar_subquery()
    )
    tool_bytes = (
        select(
            func.coalesce(
                func.sum(
                    func.octet_length(func.coalesce(cast(ToolCall.args, Text), ""))
                    + func.octet_length(func.coalesce(ToolCall.result, ""))
                    + func.octet_length(ToolCall.tool_name)
                    + func.octet_length(ToolCall.tool_call_id)
                    + func.octet_length(func.coalesce(ToolCall.tool_id, ""))
                ),
                0,
            )
        )
        .where(ToolCall.message_id.in_(message_ids))
        .scalar_subquery()
    )
    summary_bytes = (
        select(
            func.octet_length(func.coalesce(Conversation.title, ""))
            + func.octet_length(func.coalesce(cast(Conversation.plan_items, Text), ""))
            + case(
                (
                    Conversation.summary_ordinal <= ordinal,
                    func.octet_length(func.coalesce(cast(Conversation.summary_messages, Text), "")),
                ),
                else_=0,
            )
        )
        .where(Conversation.id == source_id)
        .scalar_subquery()
    )
    return (
        await db.execute(select(cast(message_bytes + tool_bytes + summary_bytes, BigInteger())))
    ).scalar_one()


class ForkSummary(NamedTuple):
    messages: object
    stored_bytes: int


async def fork_summary(db: AsyncSession, *, source_id: UUID, ordinal: int) -> ForkSummary | None:
    """Read only an eligible summary, after the prefix has passed its SQL byte quota."""
    row = (
        await db.execute(
            select(
                Conversation.summary_messages,
                func.octet_length(cast(Conversation.summary_messages, Text)),
            ).where(
                Conversation.id == source_id,
                Conversation.summary_ordinal <= ordinal,
                Conversation.summary_messages.is_not(None),
            )
        )
    ).one_or_none()
    return ForkSummary(row[0], row[1]) if row is not None else None


async def has_fork_visual_images(db: AsyncSession, *, source_id: UUID, ordinal: int) -> bool:
    """Whether copying this prefix would retain references to source-only visual blobs."""
    images = ToolCall.args["images"]
    return bool(
        await db.scalar(
            select(
                exists().where(
                    ToolCall.message_id.in_(
                        select(Message.id).where(
                            Message.conversation_id == source_id, Message.ordinal <= ordinal
                        )
                    ),
                    _tool_named(("draw", "revise_visual")),
                    case(
                        (func.jsonb_typeof(images) == "array", func.jsonb_array_length(images)),
                        else_=0,
                    )
                    > 0,
                )
            )
        )
    )


async def read_candidates(
    db: AsyncSession, *, organization_id: UUID, ids: Collection[UUID]
) -> list[Conversation]:
    """Tenant-scoped metadata for one bounded access-gate batch."""
    return list(
        (
            await db.scalars(
                select(Conversation)
                .options(load_only(*LISTED_COLUMNS, raiseload=True))
                .where(Conversation.organization_id == organization_id, Conversation.id.in_(ids))
            )
        ).all()
    )


def _author_history_ids(user_id: UUID) -> Select[UUID]:
    identities = select(ChannelIdentity.id).where(ChannelIdentity.user_id == user_id)
    return select(Message.conversation_id).where(
        Message.role == "user",
        or_(Message.author_user_id == user_id, Message.channel_identity_id.in_(identities)),
    )


async def lock_authored_histories(db: AsyncSession, *, user_id: UUID) -> None:
    """Lock owned and authored histories without waiting while deletion holds the user row."""
    await db.execute(
        select(Conversation.id)
        .where(
            or_(Conversation.user_id == user_id, Conversation.id.in_(_author_history_ids(user_id)))
        )
        .order_by(Conversation.id)
        .with_for_update(nowait=True)
    )


async def invalidate_author_checkpoints(db: AsyncSession, *, user_id: UUID) -> None:
    """Fence checkpoints before erasure removes the author that made them unsafe to replay.

    Account deletion spans organizations. Own private conversations cascade;
    other people's and retained project conversations lose only their checkpoint.
    A run that began before the erasure cannot write it back with its old revision.
    """
    await db.execute(
        sql_update(Conversation)
        .where(
            Conversation.id.in_(_author_history_ids(user_id)),
            Conversation.user_id.is_distinct_from(user_id),
        )
        .values(
            guardrail_revision=Conversation.guardrail_revision + 1,
            summary_messages=None,
            summary_ordinal=None,
        )
    )
    await db.flush()


async def has_non_owner_author(
    db: AsyncSession,
    *,
    conversation_id: UUID,
    owner_user_id: UUID,
) -> bool:
    """Detect another author even after an edit share or identity link is revoked."""
    return bool(
        await db.scalar(
            select(
                exists().where(
                    Message.conversation_id == conversation_id,
                    Message.role == "user",
                    or_(
                        Message.author_user_id.is_not(None)
                        & (Message.author_user_id != owner_user_id),
                        Message.channel_identity_id.is_not(None)
                        & ~exists().where(
                            ChannelIdentity.id == Message.channel_identity_id,
                            ChannelIdentity.user_id == owner_user_id,
                        ),
                    ),
                )
            )
        )
    )


async def has_shared_channel_history(db: AsyncSession, *, conversation_id: UUID) -> bool:
    """Keep room checkpoints private even after a bot resets its session elsewhere."""
    room = exists().where(
        ChannelSession.conversation_id == conversation_id,
        ChannelSession.chat_type != "private",
    )
    multiple_authors = (
        select(Message.conversation_id)
        .where(Message.conversation_id == conversation_id, Message.channel_identity_id.is_not(None))
        .group_by(Message.conversation_id)
        .having(func.count(distinct(Message.channel_identity_id)) > 1)
        .exists()
    )
    return bool(await db.scalar(select(or_(room, multiple_authors))))


async def channel_thread_ids(db: AsyncSession, ids: Collection[UUID]) -> set[UUID]:
    """Which candidate threads still have a channel whose membership can be checked."""
    return set(
        (
            await db.scalars(
                select(Conversation.id)
                .join(ChannelSession, ChannelSession.conversation_id == Conversation.id)
                .where(Conversation.id.in_(ids))
                .distinct()
            )
        ).all()
    )


async def trigger_log_ids(db: AsyncSession, ids: Collection[UUID]) -> set[UUID]:
    """Narrow ownerless candidates to actual trigger logs before per-agent access checks."""
    return set(
        (
            await db.scalars(
                select(Conversation.id)
                .join(AgentTrigger, AgentTrigger.conversation_id == Conversation.id)
                .where(Conversation.id.in_(ids))
                .distinct()
            )
        ).all()
    )


class ForkVolume(NamedTuple):
    member_bytes: int
    organization_bytes: int


async def retained_fork_volume(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID
) -> ForkVolume:
    """Serialize admission and count retained copies, including source-less forks.

    The transaction lock remains held through insertion and commit. Deletion
    removes a charge with its row; rollback cannot leave a reservation behind.
    """
    await hold_subject(db, LockScope.CONVERSATION_FORK_STORAGE_PER_ORG, organization_id)
    row = (
        await db.execute(
            select(
                func.coalesce(
                    func.sum(Conversation.fork_copy_bytes).filter(Conversation.user_id == user_id),
                    0,
                ),
                func.coalesce(func.sum(Conversation.fork_copy_bytes), 0),
            ).where(
                Conversation.organization_id == organization_id, Conversation.fork_copy_bytes > 0
            )
        )
    ).one()
    return ForkVolume(int(row[0]), int(row[1]))


async def fork_summary_bytes(db: AsyncSession, summary: dict[str, JsonValue]) -> int:
    """Measure exactly what PostgreSQL will store, including expanded JSONB numbers."""
    return (
        await db.execute(select(func.octet_length(cast(literal(summary, type_=JSONB), Text))))
    ).scalar_one()


async def _fork_agent_attribution(
    db: AsyncSession, *, source_id: UUID, through: Message, messages: Sequence[Message]
) -> dict[UUID, tuple[UUID | None, UUID | None]]:
    """Recover missing assistant attribution without inventing an ambiguous author.

    Linked runs identify an exact version. Older unlinked rows can recover only
    the sole agent known in the prefix; delegates and later runs are not evidence.
    """
    missing = [
        message for message in messages if message.role == "assistant" and message.agent_id is None
    ]
    if not missing:
        return {}
    run_ids = {message.run_id for message in missing if message.run_id is not None}
    linked = {
        run_id: (agent_id, version_id)
        for run_id, agent_id, version_id in (
            await db.execute(
                select(AgentRun.id, AgentRun.agent_id, AgentRun.agent_version_id).where(
                    AgentRun.id.in_(run_ids),
                    AgentRun.conversation_id == source_id,
                    AgentRun.parent_run_id.is_(None),
                )
            )
        ).all()
    }
    evidence = union_all(
        select(Message.agent_id).where(
            Message.conversation_id == source_id,
            Message.ordinal <= through.ordinal,
            Message.agent_id.is_not(None),
        ),
        select(AgentRun.agent_id).where(
            AgentRun.conversation_id == source_id,
            AgentRun.created_at <= through.created_at,
            AgentRun.parent_run_id.is_(None),
        ),
    ).subquery()
    agents = (await db.scalars(select(evidence.c.agent_id).distinct().limit(2))).all()
    fallback = (agents[0], None) if len(agents) == 1 else (None, None)
    return {message.id: linked.get(message.run_id, fallback) for message in missing}


async def fork_conversation(
    db: AsyncSession,
    *,
    source: Conversation,
    through: Message,
    copy_bytes: int,
    owner_user_id: UUID | None = None,
    restored_summary: dict[str, JsonValue] | None = None,
    copy_summary: bool = True,
) -> Conversation:
    """A new conversation holding `source`'s messages up to and including `through`.

    Owned by the source's owner unless the service supplies the authorized
    routine creator, in the source organization and project, with the same title. Each message is copied with its tool calls, in the order it was
    written, and flushed one at a time: the ordinal comes from an identity, and
    one multi-row insert does not promise to hand it out in the order of the
    rows.

    What a copy leaves behind is what belongs to the source's runs, readers or
    storage rather than to its history: the run and its cost, attachments, the
    server a tool call reached and the MCP Apps page it was shown with (whose
    record carries that run's connection and allowances), and a part's pointer
    at the source's workspace -
    which would name the source to anybody the fork is shared with, and lead
    them to files they cannot open. A reply to a message that was not copied
    loses its target.

    The source's summary comes too when it ends at or before the fork point:
    a long conversation replays its summary and the turns after it, and
    without it the fork's model would read only the recent window of turns
    and lose everything older. It is re-anchored on the copy of the last turn
    it covers, since ordinals are new. The service restores externalized media
    before supplying `restored_summary`, so its bytes survive source deletion.
    `copy_summary=False` deliberately omits both checkpoint and frontier for a
    shared source: the clone then replays its visible transcript. A summary that
    reaches past the fork point covers turns the fork does not have, and is left behind.
    """
    fork = Conversation(
        user_id=owner_user_id if owner_user_id is not None else source.user_id,
        organization_id=source.organization_id,
        title=source.title,
        project_id=source.project_id,
        forked_from_conversation_id=source.id,
        forked_from_message_id=through.id,
        fork_copy_bytes=copy_bytes,
        plan_items=deepcopy(source.plan_items),
        source_room_ids=source.source_room_ids,
    )
    db.add(fork)
    await db.flush()
    originals = (
        (
            await db.execute(
                select(Message)
                .where(Message.conversation_id == source.id, Message.ordinal <= through.ordinal)
                .options(selectinload(Message.tool_calls))
                .execution_options(populate_existing=True)
                .order_by(Message.ordinal.asc())
            )
        )
        .scalars()
        .all()
    )
    attribution = await _fork_agent_attribution(
        db, source_id=source.id, through=through, messages=originals
    )
    copied: dict[UUID, UUID] = {}
    for original in originals:
        agent_id, version_id = attribution.get(
            original.id, (original.agent_id, original.agent_version_id)
        )
        copy = Message(
            conversation_id=fork.id,
            role=original.role,
            content=original.content,
            thinking=original.thinking,
            model_name=original.model_name,
            parts=_without_source_workspace(original.parts, source.id),
            attachment_context=original.attachment_context,
            context_used_tokens=original.context_used_tokens,
            agent_id=agent_id,
            agent_version_id=version_id,
            channel_identity_id=original.channel_identity_id,
            author_user_id=original.author_user_id,
            reply_to_message_id=copied.get(original.reply_to_message_id)
            if original.reply_to_message_id is not None
            else None,
            quoted_excerpt=original.quoted_excerpt,
            interrupted=original.interrupted,
            guardrail_refused=original.guardrail_refused,
            model_content=original.model_content,
            created_at=original.created_at,
            tool_calls=[
                ToolCall(
                    tool_call_id=call.tool_call_id,
                    tool_name=call.tool_name,
                    tool_id=call.tool_id,
                    presentation_kind=call.presentation_kind,
                    ui_visibility=call.ui_visibility,
                    args=call.args,
                    result=call.result,
                    status=call.status,
                    started_at=call.started_at,
                    completed_at=call.completed_at,
                    duration_ms=call.duration_ms,
                    # Not the MCP Apps page: its record carries the original run's
                    # connection and allowances, and the fork's owner may hold
                    # neither. The fork shows the call's text result.
                )
                for call in original.tool_calls
            ],
        )
        db.add(copy)
        await db.flush()
        copied[original.id] = copy.id
    summary, summary_ordinal = (
        await db.execute(
            select(Conversation.summary_messages, Conversation.summary_ordinal).where(
                Conversation.id == source.id
            )
        )
    ).one()
    if (
        copy_summary
        and summary is not None
        and summary_ordinal is not None
        and summary_ordinal <= through.ordinal
    ):
        covered = [original.id for original in originals if original.ordinal <= summary_ordinal]
        fork.summary_messages = restored_summary if restored_summary is not None else summary
        fork.summary_ordinal = (
            await db.scalar(select(Message.ordinal).where(Message.id == copied[covered[-1]]))
            if covered
            else 0
        )
        await db.flush()
    await db.refresh(fork)
    return fork


def _without_source_workspace(
    parts: list[dict[str, object]] | None, source_id: UUID
) -> list[dict[str, object]] | None:
    """A message's parts with any pointer at the source conversation's workspace removed."""
    if parts is None:
        return None
    kept: list[dict[str, object]] = []
    for part in parts:
        origin = part.get("file_source")
        if (
            isinstance(origin, dict)
            and origin.get("kind") == "conversation"
            and str(origin.get("id")) == str(source_id)
        ):
            part = {key: value for key, value in part.items() if key != "file_source"}
        kept.append(part)
    return kept


async def run_ids_through(db: AsyncSession, *, conversation_id: UUID, ordinal: int) -> set[UUID]:
    """The runs that wrote this conversation's messages up to and including `ordinal`."""
    result = await db.execute(
        select(Message.run_id)
        .where(
            Message.conversation_id == conversation_id,
            Message.ordinal <= ordinal,
            Message.run_id.is_not(None),
        )
        .distinct()
    )
    return {run_id for run_id in result.scalars().all() if run_id is not None}


async def owned_titles(
    db: AsyncSession, *, owner_id: UUID, conversation_ids: Collection[UUID]
) -> dict[UUID, str | None]:
    """The title of each of these conversations that `owner_id` owns, by id.

    One query for a page of forks naming their sources: a source that is gone or
    belongs to somebody else is simply absent.
    """
    if not conversation_ids:
        return {}
    result = await db.execute(
        select(Conversation.id, Conversation.title).where(
            Conversation.id.in_(list(conversation_ids)), Conversation.user_id == owner_id
        )
    )
    return dict(result.tuples().all())


async def ensure_workflow_conversation(
    db: AsyncSession,
    *,
    conversation_id: UUID,
    organization_id: UUID,
    workflow_id: UUID,
    source_conversation_id: UUID | None,
    project_id: UUID | None,
) -> Conversation | None:
    """Create a server-addressed internal thread once, without changing an existing row."""
    await db.execute(
        pg_insert(Conversation)
        .values(
            id=conversation_id,
            organization_id=organization_id,
            user_id=None,
            origin="workflow",
            workflow_id=workflow_id,
            source_conversation_id=source_conversation_id,
            project_id=project_id,
        )
        .on_conflict_do_nothing(index_elements=[Conversation.id])
    )
    await db.flush()
    result = await db.execute(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.organization_id == organization_id,
            Conversation.workflow_id == workflow_id,
            Conversation.origin == "workflow",
            Conversation.user_id.is_(None),
        )
    )
    return result.scalar_one_or_none()


async def update_conversation(
    db: AsyncSession,
    *,
    db_conversation: Conversation,
    update_data: dict[str, Any],
    keep_activity: bool = False,
) -> Conversation:
    """Update a conversation.

    `keep_activity` leaves `updated_at` - the chat's last activity, which the list
    sorts and dates by - where it was. Without it the column's `onupdate` stamps
    the write as activity; an explicit value in the same UPDATE wins over it.
    """
    for field, value in update_data.items():
        setattr(db_conversation, field, value)
    if keep_activity:
        # The column itself, so the UPDATE writes back the stored value whether or
        # not this instance has it loaded.
        db_conversation.updated_at = Conversation.updated_at

    db.add(db_conversation)
    await db.flush()
    await db.refresh(db_conversation)
    return db_conversation


async def archive_conversation(
    db: AsyncSession,
    *,
    db_conversation: Conversation,
) -> Conversation:
    """Archive a conversation."""
    db_conversation.is_archived = True
    db.add(db_conversation)
    await db.flush()
    await db.refresh(db_conversation)
    return db_conversation


async def get_owner(db: AsyncSession, conversation_id: UUID | None) -> UUID | None:
    """Whose conversation this is, or `None` for one with no owner or none at all."""
    if conversation_id is None:
        return None
    return await db.scalar(select(Conversation.user_id).where(Conversation.id == conversation_id))


async def delete_conversation(db: AsyncSession, *, db_conversation: Conversation) -> None:
    """Delete a conversation and all related messages/tool_calls (cascades)."""
    await db.delete(db_conversation)
    await db.flush()


class ToolCallSeen(NamedTuple):
    """One recorded tool call, with the agent that made it, for an audit list."""

    tool_name: str
    status: str
    started_at: datetime
    duration_ms: int | None
    agent_id: UUID | None
    agent_name: str | None
    run_id: UUID | None


async def recent_tool_calls(
    db: AsyncSession, *, organization_id: UUID, connection_id: UUID, limit: int
) -> list[ToolCallSeen]:
    """The organization's latest tool calls one MCP connection served (#2072).

    What the server was asked to do, newest first, by the connection recorded on
    each call - not by the tool-name prefix, which a member's own connection to
    the same service shares. Calls written before the connection was recorded
    have none and are not listed. The arguments and results are not read - they
    are the conversation's, and an audit of the server is not a window into it.
    """
    result = await db.execute(
        select(
            ToolCall.tool_name,
            ToolCall.status,
            ToolCall.started_at,
            ToolCall.duration_ms,
            Message.agent_id,
            Agent.name,
            Message.run_id,
        )
        .join(Message, Message.id == ToolCall.message_id)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .outerjoin(Agent, Agent.id == Message.agent_id)
        .where(
            Conversation.organization_id == organization_id,
            ToolCall.mcp_connection_id == connection_id,
        )
        .order_by(ToolCall.started_at.desc())
        .limit(limit)
    )
    return [ToolCallSeen(*row) for row in result.all()]


class ToolCallArgs(NamedTuple):
    """A recorded call's name, arguments and visibility, and the agent and run that made it."""

    tool_call_id: str
    tool_name: str
    args: dict[str, Any]
    agent_id: UUID | None = None
    run_id: UUID | None = None
    ui_visibility: str | None = None


def _tool_named(names: Collection[str]) -> ColumnElement[bool]:
    return or_(
        ToolCall.tool_id.in_(names),
        and_(
            ToolCall.tool_id.is_(None),
            ToolCall.presentation_kind.is_distinct_from("generic"),
            ToolCall.tool_name.in_(names),
        ),
    )


def _succeeded(result_prefixes: Collection[str]) -> ColumnElement[bool]:
    """A completed call whose result says it did its work.

    `completed` alone does not: a call refused with a retry prompt, or steered
    away with a sentence, is stored completed too.
    """
    return or_(*(ToolCall.result.startswith(prefix, autoescape=True) for prefix in result_prefixes))


class VisualCallSummary(NamedTuple):
    tool_call_id: str
    tool_name: str
    title: str
    kind: str
    visual_id: str
    characters: int


def _text_tool_arg(name: str) -> ColumnElement[str]:
    value = ToolCall.args[name]
    return case((func.jsonb_typeof(value) == "string", value.astext), else_="")


async def visual_call_summaries(
    db: AsyncSession,
    *,
    conversation_id: UUID,
    names: Collection[str],
    result_prefixes: Collection[str],
    limit: int | None,
) -> list[VisualCallSummary]:
    """Summaries of succeeded visual calls in one conversation, oldest first.

    A call succeeded when it completed with a result opening on one of
    `result_prefixes` - see `_succeeded`.
    """
    result = await db.execute(
        select(
            ToolCall.tool_call_id,
            func.coalesce(ToolCall.tool_id, ToolCall.tool_name),
            _text_tool_arg("title"),
            _text_tool_arg("kind"),
            _text_tool_arg("visual_id"),
            func.char_length(_text_tool_arg("content")),
        )
        .join(Message, Message.id == ToolCall.message_id)
        .where(
            Message.conversation_id == conversation_id,
            _tool_named(names),
            ToolCall.status == "completed",
            _succeeded(result_prefixes),
        )
        .order_by(ToolCall.started_at.desc(), ToolCall.id.desc())
        .limit(limit)
    )
    return [VisualCallSummary(*row) for row in reversed(result.all())]


async def tool_call_in_conversation(
    db: AsyncSession,
    *,
    conversation_id: UUID,
    tool_call_id: str,
    names: Collection[str],
    result_prefixes: Collection[str],
) -> ToolCallArgs | None:
    """One succeeded call of these tools, by the provider's id, within one conversation.

    A call must have completed with one of the given result prefixes.

    The conversation is the boundary: the id is the model's to name, and a call in
    any other conversation is not one it may reach.
    """
    result = await db.execute(
        select(
            ToolCall.tool_call_id,
            func.coalesce(ToolCall.tool_id, ToolCall.tool_name),
            ToolCall.args,
            Message.agent_id,
            Message.run_id,
            ToolCall.ui_visibility,
        )
        .join(Message, Message.id == ToolCall.message_id)
        .where(
            Message.conversation_id == conversation_id,
            ToolCall.tool_call_id == tool_call_id,
            _tool_named(names),
            ToolCall.status == "completed",
            _succeeded(result_prefixes),
        )
        .order_by(ToolCall.started_at.desc())
        .limit(1)
    )
    row = result.first()
    return ToolCallArgs(*row) if row is not None else None


class RecordedToolCall(NamedTuple):
    """A recorded call's name, arguments, result and status, as the transcript kept them."""

    tool_name: str
    args: dict[str, Any]
    result: str | None
    status: str


async def recorded_tool_call(
    db: AsyncSession,
    *,
    conversation_id: UUID,
    tool_call_id: str,
    tool_name: str,
    agent_id: UUID | None,
) -> RecordedToolCall | None:
    """The newest call of this tool with this provider id, whatever its outcome.

    The conversation is the boundary, as in :func:`tool_call_in_conversation`: the
    id is the model's to name, and a call in another conversation is not one it may
    reach. A turn a guardrail refused is left out, as it is from the replayed
    history, and so is a call another agent's author hid: `agent_id` may read back
    only its own. Newest first, because a provider may reuse an id across turns.
    """
    result = await db.execute(
        select(ToolCall.tool_name, ToolCall.args, ToolCall.result, ToolCall.status)
        .join(Message, Message.id == ToolCall.message_id)
        .where(
            Message.conversation_id == conversation_id,
            Message.guardrail_refused.is_(False),
            ToolCall.tool_call_id == tool_call_id,
            ToolCall.tool_name == tool_name,
            or_(ToolCall.ui_visibility.is_(None), Message.agent_id == agent_id),
        )
        .order_by(ToolCall.started_at.desc())
        .limit(1)
    )
    row = result.first()
    return RecordedToolCall(*row) if row is not None else None


class PersonRequest(NamedTuple):
    """A prompt `person_requests_since` found, and the run that took it, if one still exists."""

    message: Message
    run: AgentRun | None


def retained_prompt_admitted() -> ColumnElement[bool]:
    following = aliased(Message)
    preceding = aliased(Message)
    answered_by_a_lost_run = (
        select(
            and_(
                following.role == "assistant",
                following.model_name.is_not(None),
                following.run_id.is_(None),
            )
        )
        .where(
            following.conversation_id == Message.conversation_id,
            following.ordinal > Message.ordinal,
        )
        .order_by(following.ordinal)
        .limit(1)
        .scalar_subquery()
    )
    under_a_prompt = (
        select(preceding.role == "user")
        .where(
            preceding.conversation_id == Message.conversation_id,
            preceding.ordinal < Message.ordinal,
        )
        .order_by(preceding.ordinal.desc())
        .limit(1)
        .scalar_subquery()
    )
    return and_(
        Message.run_id.is_(None),
        answered_by_a_lost_run,
        func.coalesce(under_a_prompt, False).is_(False),
    )


async def person_requests_since(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID, since: datetime, limit: int
) -> list[PersonRequest]:
    """What one person asked agents here since `since`, newest first (#2301).

    Their own messages: written by them in a shared chat, or unattributed in a
    conversation that is theirs - a one-person chat records no author per turn.

    Only a prompt that can have reached the input edge, because the nightly job
    hands what this returns to a model with no guardrails of its own (#2746). The
    row is committed before that edge reads it, so a row says nothing by being
    there. Left out:

    - A prompt a guardrail refused (`guardrail_refused`, set by the run and by
      `link_message_to_run`).
    - A prompt whose run is still going: marked only when the run ends.
    - A prompt with no run. It is a turn still being prepared, one refused before
      its run existed - an archived agent, a build that failed, a file the edge
      stopped - or one sent to a workflow, whose agent step keeps its own run.
      The exception is a turn that run retention took the run of: `run_id` is
      `SET NULL`, on the answer too, and an answer a model wrote is what shows
      the edge was passed. That also separates a row older than the mark, whose
      run is gone: the input edge left no answer under what it stopped. Nothing
      ties an answer to its prompt, so the turn must stand alone: a prompt under
      another prompt can be sitting inside that one's turn, above its answer.
      A spoken turn records no model, so it is left out once its run is gone.

    A run that ended is returned with its row for the caller to judge: one that
    stopped before its first request - a budget, a failure, a stop, a crash -
    never reached the edge either, and only the run's spec can say what it would
    have done.
    """
    result = await db.execute(
        select(Message, AgentRun)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .outerjoin(AgentRun, AgentRun.id == Message.run_id)
        .where(
            Conversation.organization_id == organization_id,
            Message.role == "user",
            Message.guardrail_refused.is_(False),
            or_(
                AgentRun.status != RunStatus.RUNNING,
                retained_prompt_admitted(),
            ),
            Message.created_at >= since,
            or_(
                Message.author_user_id == user_id,
                and_(Message.author_user_id.is_(None), Conversation.user_id == user_id),
            ),
        )
        .order_by(Message.created_at.desc())
        .limit(limit)
    )
    return [PersonRequest(message, run) for message, run in result.tuples().all()]


async def mark_nightly_reads(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    content_hashes: Mapping[UUID, str],
) -> None:
    """Remember the source snapshots read by a successful look in this transaction.

    Recheck ownership and refusal after the model call. A changed message keeps
    its old digest, so its new content remains unread. Sorted row locks keep
    overlapping batches from taking the message locks in opposite orders.
    """
    if not content_hashes:
        return
    owned = (
        select(Message.id)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(
            Conversation.organization_id == organization_id,
            Message.role == "user",
            Message.guardrail_refused.is_(False),
            or_(
                Message.author_user_id == user_id,
                and_(Message.author_user_id.is_(None), Conversation.user_id == user_id),
            ),
        )
    )
    for message_id in sorted(content_hashes):
        await db.execute(
            sql_update(Message)
            .where(Message.id == message_id, Message.id.in_(owned))
            .values(
                nightly_read_by_user_id=user_id,
                nightly_read_content_hash=content_hashes[message_id],
            )
            .execution_options(synchronize_session="fetch")
        )
    await db.flush()


async def get_fork_point(db: AsyncSession, message_id: UUID) -> Message | None:
    """Read only an answer's identity and position before applying copy quotas."""
    return await db.scalar(
        select(Message)
        .where(Message.id == message_id)
        .options(
            load_only(
                Message.id,
                Message.conversation_id,
                Message.role,
                Message.ordinal,
                Message.run_id,
                raiseload=True,
            ),
            raiseload("*"),
        )
    )


async def get_message_by_id(db: AsyncSession, message_id: UUID) -> Message | None:
    """Get message by ID."""
    return await db.get(Message, message_id)


def room_line() -> ColumnElement[bool]:
    """A room's main line: what is outside a thread, and each answer to it.

    An agent answers under the question it was asked, so its answer is a reply. It
    stays part of what was said in the room; what follows in the thread does not.
    """
    return or_(
        Message.reply_to_message_id.is_(None),
        exists().where(
            AgentRun.id == Message.run_id,
            AgentRun.room_prompt_id == Message.reply_to_message_id,
        ),
    )


async def last_answer_before(
    db: AsyncSession,
    conversation_id: UUID,
    ordinal: int,
    *,
    in_room: bool = False,
    root_id: UUID | None = None,
) -> Message | None:
    """The latest answer on this line. A thread can start at an agent's answer."""
    query = select(Message).where(
        Message.conversation_id == conversation_id,
        Message.role == "assistant",
        Message.ordinal < ordinal,
    )
    if in_room:
        query = query.where(
            or_(Message.reply_to_message_id == root_id, Message.id == root_id)
            if root_id is not None
            else room_line()
        )
    return await db.scalar(query.order_by(Message.ordinal.desc()).limit(1))


async def get_messages_by_conversation(
    db: AsyncSession,
    conversation_id: UUID,
    *,
    skip: int = 0,
    limit: int = 100,
    include_tool_calls: bool = False,
    latest: bool = False,
    before: UUID | None = None,
    for_model: bool = False,
    fresh: bool = False,
) -> list[Message]:
    """Get messages for a conversation, in the order they were written.

    `latest` selects the newest page, still returned oldest first; `before` selects
    messages older than that message of this conversation (a conversation-scoped
    ordinal cursor). Combine both to page backwards without concurrent appends
    shifting offsets. The default is ascending offset pagination.

    Ordered by `ordinal` rather than `created_at`: one turn writes the question
    and the answer in a single transaction, and `func.now()` gives both the same
    timestamp - so this used to return the answer above the question whenever the
    planner felt like it. See `Message.ordinal`.
    """
    query = select(Message).where(Message.conversation_id == conversation_id)
    if for_model:
        query = query.where(Message.guardrail_refused.is_(False))
    if include_tool_calls or fresh:
        query = query.options(selectinload(Message.tool_calls))
    query = query.options(
        selectinload(Message.files).load_only(*_MESSAGE_FILE_COLUMNS, raiseload=True)
    )
    if before is not None:
        boundary = (
            select(Message.ordinal)
            .where(Message.id == before, Message.conversation_id == conversation_id)
            .scalar_subquery()
        )
        query = query.where(Message.ordinal < boundary)
    order = Message.ordinal.desc() if latest else Message.ordinal.asc()
    query = query.order_by(order).offset(skip).limit(limit)
    result = await db.execute(query.execution_options(populate_existing=fresh))
    items = list(result.scalars().all())
    return list(reversed(items)) if latest else items


async def count_messages(
    db: AsyncSession, conversation_id: UUID, *, for_model: bool = False
) -> int:
    """Count messages in a conversation."""
    query = select(func.count(Message.id)).where(Message.conversation_id == conversation_id)
    if for_model:
        query = query.where(Message.guardrail_refused.is_(False))
    result = await db.execute(query)
    return result.scalar() or 0


async def conversation_cost(
    db: AsyncSession, conversation_id: UUID
) -> tuple[int, int, Decimal, bool | None] | None:
    """Input tokens, output tokens, money and whether the money is a floor.

    Aggregated here rather than summed by a client, because a client only holds
    the page it asked for: the transcript endpoint pages at 100, so adding up
    what is on screen answers "the first hundred turns" while reading as "this
    conversation".

    `None` when nothing in the thread was ever measured - a conversation older
    than the columns, or one whose every turn failed before a cost was read.
    Zeroes would be a claim, and this has none to make.

    The partial flag is `bool_or`: one unpriced turn makes the whole total a
    floor. It stays `None` where no turn recorded the flag at all, which is the
    honest "nobody knows" rather than "exact".
    """
    # Follow-up runs have no transcript message of their own. Count them once
    # beside the measured messages, without changing the main answer's cost.
    costs = union_all(
        select(
            Message.input_tokens, Message.output_tokens, Message.cost_usd, Message.cost_is_partial
        ).where(Message.conversation_id == conversation_id),
        select(
            AgentRun.input_tokens,
            AgentRun.output_tokens,
            AgentRun.cost_usd,
            AgentRun.cost_is_partial,
        ).where(
            AgentRun.conversation_id == conversation_id,
            AgentRun.surface == RunSurface.FOLLOW_UPS.value,
            AgentRun.ended_at.is_not(None),
        ),
    ).subquery()
    result = await db.execute(
        select(
            type_coerce(func.coalesce(func.sum(costs.c.input_tokens), 0), Integer()),
            type_coerce(func.coalesce(func.sum(costs.c.output_tokens), 0), Integer()),
            type_coerce(func.coalesce(func.sum(costs.c.cost_usd), 0), Numeric()),
            func.bool_or(costs.c.cost_is_partial),
            func.count(costs.c.input_tokens),
        )
    )
    input_tokens, output_tokens, cost_usd, partial, measured = result.one()
    if not measured:
        return None
    return int(input_tokens), int(output_tokens), Decimal(cost_usd), partial


class Attributed(NamedTuple):
    """What a run's messages already claim of what the run spent."""

    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: Decimal = Decimal(0)
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0


async def thread_of_run(db: AsyncSession, run_id: UUID) -> UUID | None:
    """The room thread this run's messages were written in, if they were (#3902).

    A run asked in a room's thread writes its first half there; a run that parks
    and is resumed writes its continuation as another row, which belongs in the
    same thread. `None` for a run whose rows are in the main line, or who wrote none.
    """
    result = await db.execute(
        select(Message.reply_to_message_id)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(
            Conversation.kind == "room",
            Message.run_id == run_id,
            Message.reply_to_message_id.is_not(None),
        )
        .limit(1)
    )
    return result.scalar_one_or_none()


async def attributed_to_run(db: AsyncSession, run_id: UUID) -> Attributed:
    """What this run's messages already claim of what the run spent.

    A run row carries *cumulative* totals, and one run can write more than one
    assistant turn: a run that parks and is resumed writes the parked half and the
    continuation, and the resume's row says what the whole run has cost by then.
    Stamping each with the row's figure would count the parked half twice, so each
    turn is written with the difference - and the messages of a run then sum to
    exactly what the run says it spent.

    Zero for a run that has written nothing yet, which is every ordinary turn.
    """
    result = await db.execute(
        select(
            type_coerce(func.coalesce(func.sum(Message.input_tokens), 0), Integer()),
            type_coerce(func.coalesce(func.sum(Message.output_tokens), 0), Integer()),
            type_coerce(func.coalesce(func.sum(Message.cost_usd), 0), Numeric()),
            type_coerce(func.coalesce(func.sum(Message.cache_read_tokens), 0), Integer()),
            type_coerce(func.coalesce(func.sum(Message.cache_write_tokens), 0), Integer()),
        ).where(Message.run_id == run_id)
    )
    input_tokens, output_tokens, cost_usd, cache_read, cache_write = result.one()
    return Attributed(
        int(input_tokens), int(output_tokens), Decimal(cost_usd), int(cache_read), int(cache_write)
    )


class RunOutcome(NamedTuple):
    """How a run ended and how long it took, for the turns it produced."""

    status: str
    duration_ms: int | None
    started_at: datetime | None = None
    error: str | None = None


class CallDecision(NamedTuple):
    """How an approved tool call was let run: its approval row, and by what (#3959 review)."""

    approval_id: UUID
    decided_via: str
    plan_approval_id: UUID | None


async def call_decisions(
    db: AsyncSession,
    *,
    organization_id: UUID,
    run_ids: Collection[UUID],
    tool_call_ids: Collection[str],
) -> dict[tuple[UUID, str | None], CallDecision]:
    """The approved decision behind each of these runs' gated calls, by run and call id.

    One query for a page of messages. A call that was never gated has none, and a
    call decided more than once - parked again after a resume - takes its latest.
    """
    rows = await db.execute(
        select(
            ToolApproval.run_id,
            ToolApproval.tool_call_id,
            ToolApproval.id,
            ToolApproval.decided_via,
            ToolApproval.plan_approval_id,
        )
        .where(
            ToolApproval.organization_id == organization_id,
            ToolApproval.run_id.in_(list(run_ids)),
            ToolApproval.tool_call_id.in_(list(tool_call_ids)),
            # A delegate numbers its own calls; its rows are not the transcript's.
            ToolApproval.subagent_name.is_(None),
            ToolApproval.status == ApprovalStatus.APPROVED.value,
        )
        .order_by(ToolApproval.created_at)
    )
    return {
        (run_id, call_id): CallDecision(approval_id, decided_via, plan_id)
        for run_id, call_id, approval_id, decided_via, plan_id in rows.tuples()
    }


async def run_outcomes(db: AsyncSession, run_ids: Collection[UUID]) -> dict[UUID, RunOutcome]:
    """How each of these runs ended and how long it took, for the turns they produced.

    One query for a page of messages, the same bargain the rating counts make. A
    transcript needs the status to say that a turn was *stopped*: a cancelled run
    leaves a half-written answer that reads exactly like a complete one. It needs the
    duration to fold the work before an answer into "Worked for 12s" - a span that
    includes any wait for an approval, because the run was open all that time.
    """
    if not run_ids:
        return {}
    result = await db.execute(
        select(
            AgentRun.id, AgentRun.status, AgentRun.started_at, AgentRun.ended_at, AgentRun.error
        ).where(AgentRun.id.in_(list(run_ids)))
    )
    return {
        run_id: RunOutcome(
            status=status,
            started_at=started,
            error=error,
            duration_ms=(
                round((ended - started).total_seconds() * 1000)
                if started is not None and ended is not None
                else None
            ),
        )
        for run_id, status, started, ended, error in result.all()
    }


def _refused(run_id: UUID) -> ColumnElement[bool]:
    """Whether `run_id` ended `guardrail_blocked`, for a row written after it did (#2578)."""
    return exists().where(
        AgentRun.id == run_id, AgentRun.status == RunStatus.GUARDRAIL_BLOCKED.value
    )


async def get_recent_messages(
    db: AsyncSession, conversation_id: UUID, *, limit: int
) -> list[Message]:
    """The last `limit` messages of a conversation, still oldest first.

    The window every surface reminds a model of, in one place because the offset
    has been got wrong from both ends already. `get_messages_by_conversation`
    orders oldest-first, so a bare `limit` returns a thread's *opening*
    exchanges and drops what was just said: that is how the widget forgot the
    question before the one it was answering (#39), and how a channel bot past
    200 messages came to answer plausibly from a conversation that had stopped
    hundreds of turns ago (#638). Neither errored.

    One `COUNT(*)` on an indexed column is what the right offset costs.
    """
    total = await count_messages(db, conversation_id)
    return await get_messages_by_conversation(
        db, conversation_id, skip=max(0, total - limit), limit=limit, fresh=True
    )


async def get_recent_room_messages(
    db: AsyncSession, conversation_id: UUID, *, thread_root_id: UUID | None, limit: int
) -> list[Message]:
    """The last `limit` messages of one line of a room, still oldest first.

    With no thread, the room's own line (`room_line`). With one, the room as it stood when the thread began, its first message included,
    then the thread's replies; later room messages and other threads are left out.
    Loaded as `get_recent_messages` loads its window, for the same history.
    """
    query = select(Message).where(
        Message.conversation_id == conversation_id,
        # That somebody joined is for the people; a model would read it as an instruction.
        Message.role != "system",
    )
    if thread_root_id is None:
        query = query.where(room_line())
    else:
        began = (
            select(Message.ordinal)
            .where(Message.id == thread_root_id, Message.conversation_id == conversation_id)
            .scalar_subquery()
        )
        query = query.where(
            or_(
                and_(room_line(), Message.ordinal <= began),
                Message.reply_to_message_id == thread_root_id,
            )
        )
    query = (
        query.options(
            # Only public calls belong to another participant's model history.
            selectinload(Message.tool_calls.and_(ToolCall.ui_visibility.is_(None))),
            selectinload(Message.files).load_only(*_MESSAGE_FILE_COLUMNS, raiseload=True),
        )
        .order_by(Message.ordinal.desc())
        .limit(limit)
    )
    result = await db.execute(query.execution_options(populate_existing=True))
    return list(reversed(result.scalars().all()))


async def get_messages_before(
    db: AsyncSession, conversation_id: UUID, *, organization_id: UUID, ordinal: int, limit: int
) -> list[Message]:
    """The last `limit` messages written before `ordinal`, still oldest first.

    The conversation so far at one turn - what a test case taken from that turn
    replays as its prefix. Bounded for the same reason `get_messages_after` is,
    and without the attachments for the same reason too.
    """
    in_conversation = (
        Message.conversation_id == conversation_id,
        Message.ordinal < ordinal,
        Message.conversation_id.in_(
            select(Conversation.id).where(Conversation.organization_id == organization_id)
        ),
    )
    total = await db.scalar(select(func.count(Message.id)).where(*in_conversation))
    query = (
        select(Message)
        .where(*in_conversation)
        .order_by(Message.ordinal.asc())
        .offset(max(0, (total or 0) - limit))
        .limit(limit)
    )
    result = await db.execute(query)
    return list(result.scalars().all())


async def get_messages_following(
    db: AsyncSession, conversation_id: UUID, *, organization_id: UUID, ordinal: int, limit: int
) -> list[Message]:
    """The first `limit` messages written after `ordinal`, oldest first.

    The rest of one turn: the steps an agent wrote after one of its own, up to
    the next question. Without the attachments, as `get_messages_before`.
    """
    query = (
        select(Message)
        .where(
            Message.conversation_id == conversation_id,
            Message.ordinal > ordinal,
            Message.conversation_id.in_(
                select(Conversation.id).where(Conversation.organization_id == organization_id)
            ),
        )
        .order_by(Message.ordinal.asc())
        .limit(limit)
    )
    result = await db.execute(query)
    return list(result.scalars().all())


async def tool_calls_of_messages(db: AsyncSession, message_ids: list[UUID]) -> list[ToolCall]:
    """The tool calls these messages made, in the order they were made."""
    query = (
        select(ToolCall)
        .join(Message, Message.id == ToolCall.message_id)
        .where(ToolCall.message_id.in_(message_ids))
        .order_by(Message.ordinal.asc(), ToolCall.started_at.asc())
    )
    result = await db.execute(query)
    return list(result.scalars().all())


async def get_messages_after(
    db: AsyncSession, conversation_id: UUID, *, ordinal: int, limit: int
) -> list[Message]:
    """The last `limit` messages written after `ordinal`, still oldest first.

    What a conversation has said since its summary was taken, which is the half
    of the history the summary does not account for. Bounded like
    `get_recent_messages` is, and for the same reason: a thread nobody compacts
    again must not grow into an unbounded prompt.

    Refresh the refusal flag while keeping serializable relationships loaded:
    the same identity-map rows can still be returned by the turn that wrote them.
    """
    total = await db.scalar(
        select(func.count(Message.id)).where(
            Message.conversation_id == conversation_id, Message.ordinal > ordinal
        )
    )
    query = (
        select(Message)
        .where(Message.conversation_id == conversation_id, Message.ordinal > ordinal)
        .options(
            selectinload(Message.tool_calls),
            selectinload(Message.files).load_only(*_MESSAGE_FILE_COLUMNS, raiseload=True),
        )
        .order_by(Message.ordinal.asc())
        .offset(max(0, (total or 0) - limit))
        .limit(limit)
    )
    result = await db.execute(query.execution_options(populate_existing=True))
    return list(result.scalars().all())


async def capability_loads_in_messages(
    db: AsyncSession, message_ids: Collection[UUID]
) -> list[ToolCall]:
    """Completed capability loads in an already-authorized history window.

    Read only these calls, not every potentially large tool result in the thread.
    The service verifies the recorded return before restoring the load state.
    """
    if not message_ids:
        return []
    result = await db.scalars(
        select(ToolCall)
        .where(
            ToolCall.message_id.in_(message_ids),
            ToolCall.tool_name.in_(("load_capability", "read_skill")),
            ToolCall.status == "completed",
            ToolCall.result.is_not(None),
        )
        .order_by(ToolCall.started_at, ToolCall.id)
    )
    return list(result.all())


async def set_summary(
    db: AsyncSession,
    *,
    db_conversation: Conversation,
    messages: dict[str, Any],
    ordinal: int,
    expected_revision: int,
    expected_frontier: HistoryCheckpointFrontier,
    through_message: Message | None = None,
) -> bool:
    """Replace only the checkpoint and transcript frontier this turn actually read.

    A concurrent turn cannot replace a checkpoint it did not build on or cover
    intervening rows it never saw. The turn's own run may persist its prompt
    after reading history; those rows are already in its model result.
    """
    unseen = select(Message.id).where(
        Message.conversation_id == db_conversation.id,
        Message.ordinal > expected_frontier.message_ordinal,
        Message.ordinal <= ordinal,
        Message.guardrail_refused.is_(False),
    )
    if through_message is not None:
        unseen = unseen.where(
            Message.run_id.is_distinct_from(through_message.run_id)
            if through_message.run_id is not None
            else Message.id != through_message.id
        )
    updated = await db.scalar(
        sql_update(Conversation)
        .where(
            Conversation.id == db_conversation.id,
            Conversation.guardrail_revision == expected_revision,
            Conversation.summary_ordinal.is_not_distinct_from(expected_frontier.summary_ordinal),
            literal(ordinal) >= expected_frontier.message_ordinal,
            ~exists(unseen),
        )
        .values(summary_messages=messages, summary_ordinal=ordinal)
        .returning(Conversation.id)
    )
    await db.flush()
    await db.refresh(db_conversation)
    return updated is not None


async def set_overhead(
    db: AsyncSession, *, db_conversation: Conversation, tokens: int
) -> Conversation:
    """Record what a request here carries before a single message."""
    db_conversation.overhead_tokens = tokens
    await db.flush()
    await db.refresh(db_conversation)
    return db_conversation


async def set_reminder_state(
    db: AsyncSession, *, db_conversation: Conversation, state: dict[str, Any]
) -> Conversation:
    """Record how far this conversation's system-reminders cadence has advanced."""
    db_conversation.reminder_state = state
    await db.flush()
    await db.refresh(db_conversation)
    return db_conversation


async def set_plan(
    db: AsyncSession, *, db_conversation: Conversation, items: list[dict[str, Any]]
) -> Conversation:
    """Record the checklist this conversation's agent is working to."""
    db_conversation.plan_items = items
    await db.flush()
    await db.refresh(db_conversation)
    return db_conversation


async def last_ordinal(db: AsyncSession, conversation_id: UUID) -> int:
    """The ordinal of the newest message, or 0 for a conversation with none."""
    highest = await db.scalar(
        select(func.max(Message.ordinal)).where(Message.conversation_id == conversation_id)
    )
    return highest or 0


async def get_messages_by_run(
    db: AsyncSession,
    run_id: UUID,
    *,
    skip: int = 0,
    limit: int = 100,
    include_tool_calls: bool = False,
    newest: bool = False,
    for_model: bool = False,
) -> list[Message]:
    """The turns one run produced, chronologically; optionally select its newest page.

    Narrowed by `messages.run_id` rather than by a time window over the
    conversation: two runs started in one thread interleave, so windowing by the
    run's `started_at`/`ended_at` returns the wrong rows for the first and none
    for a run that never ended.
    """
    query = select(Message).where(Message.run_id == run_id)
    if for_model:
        query = query.where(Message.guardrail_refused.is_(False))
    if include_tool_calls:
        query = query.options(selectinload(Message.tool_calls))
    query = query.options(
        selectinload(Message.files).load_only(*_MESSAGE_FILE_COLUMNS, raiseload=True)
    )
    query = (
        query.order_by(Message.ordinal.desc() if newest else Message.ordinal.asc())
        .offset(skip)
        .limit(limit)
    )
    result = await db.execute(query.execution_options(populate_existing=for_model))
    rows = list(result.scalars().all())
    return list(reversed(rows)) if newest else rows


def visible_to_run_reviewer(reader_id: UUID | None) -> ColumnElement[bool]:
    """Run reviewers need current membership for room turns, including their own, and for
    a chat that quotes rooms, in each of them."""
    ordinary = and_(
        Conversation.kind != "room",
        sources_visible(Conversation.source_room_ids, Conversation.organization_id, reader_id),
    )
    if reader_id is None:
        return ordinary
    return or_(ordinary, and_(rooms_allowed(Conversation.organization_id), is_member(reader_id)))


async def rooms_quoted_in(db: AsyncSession, conversation_id: UUID) -> tuple[UUID | None, ...]:
    """The rooms whose text this chat holds: what answers in it is those rooms' too."""
    rooms = await db.scalar(
        select(Conversation.source_room_ids).where(Conversation.id == conversation_id)
    )
    return tuple(rooms or ())


async def quote_rooms(
    db: AsyncSession, conversation_id: UUID, room_ids: Collection[UUID | None]
) -> None:
    """Remember that a chat now holds these rooms' text too. Rooms already kept write nothing."""
    kept = func.coalesce(Conversation.source_room_ids, cast([], Conversation.source_room_ids.type))
    added = cast(list(room_ids), Conversation.source_room_ids.type)
    await db.execute(
        sql_update(Conversation)
        .where(Conversation.id == conversation_id, ~kept.contains(added))
        .values(source_room_ids=func.array_cat(kept, added))
        .execution_options(synchronize_session=False)
    )


async def may_review_transcript(
    db: AsyncSession, conversation_id: UUID, *, organization_id: UUID, reader_id: UUID | None
) -> bool:
    """Check the same live membership as list previews, even in a long-lived session."""
    return bool(
        await db.scalar(
            select(
                exists().where(
                    Conversation.id == conversation_id,
                    Conversation.organization_id == organization_id,
                    visible_to_run_reviewer(reader_id),
                )
            )
        )
    )


async def first_user_turns(
    db: AsyncSession,
    run_ids: Collection[UUID],
    *,
    chars: int,
    organization_id: UUID,
    reader_id: UUID | None,
) -> dict[UUID, str]:
    """The first user turn per run, excluding room text the reader cannot see."""
    if not run_ids:
        return {}
    result = await db.execute(
        select(Message.run_id, func.left(Message.content, chars))
        .join(Conversation, Conversation.id == Message.conversation_id)
        .join(AgentRun, AgentRun.id == Message.run_id)
        .where(
            Message.run_id.in_(run_ids),
            Message.role == "user",
            Conversation.organization_id == organization_id,
            visible_to_run_reviewer(reader_id),
            sources_visible(AgentRun.source_room_ids, organization_id, reader_id),
        )
        .distinct(Message.run_id)
        .order_by(Message.run_id, Message.ordinal)
    )
    return {run_id: content for run_id, content in result.tuples().all() if run_id}


async def last_answers_of_runs(
    db: AsyncSession, run_ids: Collection[UUID], *, organization_id: UUID
) -> dict[UUID, UUID]:
    """The id of the last assistant turn each of this organization's runs recorded."""
    if not run_ids:
        return {}
    result = await db.execute(
        select(Message.run_id, Message.id)
        .join(AgentRun, AgentRun.id == Message.run_id)
        .where(
            Message.run_id.in_(run_ids),
            Message.role == "assistant",
            AgentRun.organization_id == organization_id,
        )
        .ext(distinct_on(Message.run_id))
        .order_by(Message.run_id, Message.ordinal.desc())
    )
    return {run_id: message_id for run_id, message_id in result.tuples().all() if run_id}


async def last_answer_of_run(db: AsyncSession, run_id: UUID) -> str | None:
    """The latest assistant turn one run wrote that says something, or `None`."""
    result = await db.execute(
        select(Message.content)
        .where(
            Message.run_id == run_id,
            Message.role == "assistant",
            Message.content.is_not(None),
            Message.content != "",
        )
        .order_by(Message.ordinal.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def count_messages_by_run(db: AsyncSession, run_id: UUID, *, for_model: bool = False) -> int:
    """Count the turns one run produced."""
    query = select(func.count(Message.id)).where(Message.run_id == run_id)
    if for_model:
        query = query.where(Message.guardrail_refused.is_(False))
    result = await db.execute(query)
    return result.scalar() or 0


async def _lock_message_order(db: AsyncSession, conversation_id: UUID) -> None:
    """Serialize ordinal allocation with checkpoint publication in this transaction."""
    # Locking after INSERT lets an uncommitted older ordinal appear below a
    # checkpoint already published by another transaction.
    await db.execute(
        select(Conversation.id).where(Conversation.id == conversation_id).with_for_update()
    )


async def create_message(
    db: AsyncSession,
    *,
    conversation_id: UUID,
    role: str,
    content: str,
    model_content: str | None = None,
    client_message_id: str | None = None,
    thinking: str | None = None,
    parts: list[dict[str, object]] | None = None,
    model_name: str | None = None,
    tokens_used: int | None = None,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    cache_read_tokens: int | None = None,
    cache_write_tokens: int | None = None,
    cost_usd: Decimal | None = None,
    cost_is_partial: bool | None = None,
    partial_reason: PartialReason | None = None,
    context_used_tokens: int | None = None,
    agent_id: UUID | None = None,
    agent_version_id: UUID | None = None,
    run_id: UUID | None = None,
    channel_identity_id: UUID | None = None,
    author_user_id: UUID | None = None,
    reply_to_message_id: UUID | None = None,
    quoted_message_id: UUID | None = None,
    quoted_excerpt: str | None = None,
    attachment_context: str | None = None,
) -> Message:
    """Create a new message."""
    await _lock_message_order(db, conversation_id)
    if role == "assistant":
        # PostgreSQL text cannot store NULs an assistant echoes from tool output.
        content = content.replace("\x00", "")
        if model_content is not None:
            model_content = model_content.replace("\x00", "")
        if thinking is not None:
            thinking = thinking.replace("\x00", "")
    message = Message(
        conversation_id=conversation_id,
        role=role,
        content=content,
        model_content=model_content,
        client_message_id=client_message_id,
        attachment_context=attachment_context,
        channel_identity_id=channel_identity_id,
        author_user_id=author_user_id,
        reply_to_message_id=reply_to_message_id,
        quoted_message_id=quoted_message_id,
        quoted_excerpt=quoted_excerpt,
        thinking=thinking,
        parts=parts,
        model_name=model_name,
        tokens_used=tokens_used,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_read_tokens=cache_read_tokens,
        cache_write_tokens=cache_write_tokens,
        cost_usd=cost_usd,
        cost_is_partial=cost_is_partial,
        partial_reason=None if partial_reason is None else partial_reason.value,
        context_used_tokens=context_used_tokens,
        agent_id=agent_id,
        agent_version_id=agent_version_id,
        run_id=run_id,
        guardrail_refused=False if run_id is None else _refused(run_id),
    )
    db.add(message)
    await db.flush()
    await db.refresh(message)
    # Nothing hangs off a message that was just written, so say so rather than
    # leave both collections to a lazy load: a route serializing the new row
    # read them outside the session's async context and answered 500.
    set_committed_value(message, "tool_calls", [])
    set_committed_value(message, "files", [])

    await db.execute(
        sql_update(Conversation)
        .where(Conversation.id == conversation_id)
        .values(updated_at=message.created_at)
    )

    if message.guardrail_refused:
        await _invalidate_history_from(db, conversation_id, message.ordinal)
    return message


async def save_workflow_message(
    db: AsyncSession,
    *,
    conversation_id: UUID,
    workflow_run_id: UUID,
    content: str,
    parts: list[dict[str, object]],
) -> Message:
    """Keep the pending workflow card and its final answer in the same chat message.

    A stable identity lets a reloaded chat discover a waiting workflow and keeps
    terminal delivery from adding a second copy of the card.

    The card is admitted early in the thread, but its answer can arrive after the
    person has sent more turns and those turns have been compacted into a summary.
    Left at its admission `ordinal`, the answer would sit at or below the summary
    cutoff and vanish from the next turn's history - it is in neither the saved
    summary nor the rows replayed after it. On a material change the row moves to
    the `ordinal` this INSERT allocated: PostgreSQL evaluates the identity default
    before `ON CONFLICT`, so `excluded.ordinal` is a fresh position even when no
    row is inserted. An identical redelivery keeps its ordinal, so a terminal
    answer already compacted into a summary is not replayed a second time.
    """
    content = content.replace("\x00", "")
    await _lock_message_order(db, conversation_id)
    statement = pg_insert(Message).values(
        id=uuid5(workflow_run_id, "workflow-chat-message"),
        conversation_id=conversation_id,
        role="assistant",
        content=content,
        parts=parts,
    )
    advanced = case(
        (
            or_(
                Message.content.is_distinct_from(statement.excluded.content),
                Message.parts.is_distinct_from(statement.excluded.parts),
            ),
            statement.excluded.ordinal,
        ),
        else_=Message.ordinal,
    )
    statement = statement.on_conflict_do_update(
        index_elements=[Message.id],
        set_={
            "content": content,
            "parts": parts,
            "ordinal": advanced,
        },
    ).returning(Message)
    message = (await db.execute(statement)).scalar_one()
    await db.execute(
        sql_update(Conversation)
        .where(Conversation.id == conversation_id)
        .values(updated_at=datetime.now(UTC))
    )
    await db.flush()
    await db.refresh(message)
    return message


async def create_voice_turn(
    db: AsyncSession,
    *,
    conversation_id: UUID,
    role: Literal["user", "assistant"],
    content: str,
    turn_id: str,
    interrupted: bool,
    run_id: UUID,
    agent_id: UUID | None,
    agent_version_id: UUID | None,
    parts: list[dict[str, object]] | None,
) -> Message | None:
    """Write one spoken turn, or nothing when this turn is already written (#54).

    `ON CONFLICT DO NOTHING` on (conversation_id, turn_id): the voice service
    writes each turn the moment it finishes, from its own session, and a
    retried write after a timeout must not leave the turn twice. Like
    :func:`create_message`, a written turn moves the conversation up the list.
    """
    if role == "assistant":
        content = content.replace("\x00", "")
    await _lock_message_order(db, conversation_id)
    statement = (
        pg_insert(Message)
        .values(
            conversation_id=conversation_id,
            role=role,
            content=content,
            turn_id=turn_id,
            interrupted=interrupted,
            run_id=run_id,
            agent_id=agent_id,
            agent_version_id=agent_version_id,
            parts=parts,
        )
        .on_conflict_do_nothing(
            index_elements=[Message.conversation_id, Message.turn_id],
            index_where=Message.turn_id.is_not(None),
        )
        .returning(Message)
    )
    message = (await db.execute(statement)).scalar_one_or_none()
    if message is None:
        return None
    await db.execute(
        sql_update(Conversation)
        .where(Conversation.id == conversation_id)
        .values(updated_at=message.created_at)
    )
    await db.flush()
    return message


async def link_message_to_run(
    db: AsyncSession, *, message_id: UUID, run_id: UUID, conversation_id: UUID
) -> None:
    """Stamp `run_id` on a message that was already written.

    The prompt is persisted before the run row exists, on purpose: a build that
    refuses - a deleted secret, a removed model profile - must not lose what
    somebody typed. So the link is made once there is a run to link to.

    `conversation_id` narrows the statement rather than being taken on trust. A
    message id belonging to another thread then updates nothing, instead of
    moving that thread's turn into this run's transcript.
    """
    await db.execute(
        sql_update(Message)
        .where(Message.id == message_id, Message.conversation_id == conversation_id)
        .values(run_id=run_id)
    )
    await _mark_refused(
        db,
        and_(
            Message.id == message_id, Message.conversation_id == conversation_id, _refused(run_id)
        ),
    )


async def forget_history_from_file(db: AsyncSession, file_id: UUID) -> None:
    """Drop a checkpoint that covers the message this file was sent with (#3986).

    A document parser connection can settle a file after its turn: the checkpoint
    saved then holds the "still being read" briefing, and only the transcript path
    adds what the read came to. The revision moves too, so a run in flight cannot
    store a checkpoint built before the read settled (Codex on #3991).
    """
    await _forget_history_from(
        db,
        Message.id == select(ChatFile.message_id).where(ChatFile.id == file_id).scalar_subquery(),
    )


async def forget_history_from_message(db: AsyncSession, message_id: UUID) -> None:
    """`forget_history_from_file` for a message whose files are linked only now: an
    API or channel turn records them with its transcript, after the model answered."""
    await _forget_history_from(db, Message.id == message_id)


async def _forget_history_from(db: AsyncSession, sent_as: ColumnElement[bool]) -> None:
    sent = (
        await db.execute(select(Message.conversation_id, Message.ordinal).where(sent_as))
    ).one_or_none()
    if sent is not None:
        await _invalidate_history_from(db, sent.conversation_id, sent.ordinal)


async def _invalidate_history_from(db: AsyncSession, conversation_id: UUID, ordinal: int) -> None:
    covered = Conversation.summary_ordinal >= ordinal
    await db.execute(
        sql_update(Conversation)
        .where(Conversation.id == conversation_id)
        .values(
            guardrail_revision=Conversation.guardrail_revision + 1,
            summary_messages=case((covered, None), else_=Conversation.summary_messages),
            summary_ordinal=case((covered, None), else_=Conversation.summary_ordinal),
        )
    )


async def _mark_refused(db: AsyncSession, predicate: ColumnElement[bool]) -> None:
    rows = await db.execute(
        sql_update(Message)
        .where(predicate, Message.guardrail_refused.is_(False))
        .values(guardrail_refused=True, attachment_context=None)
        .returning(Message.conversation_id, Message.ordinal)
    )
    earliest: dict[UUID, int] = {}
    for conversation_id, ordinal in rows.all():
        earliest[conversation_id] = min(earliest.get(conversation_id, ordinal), ordinal)
    for conversation_id, ordinal in earliest.items():
        await _invalidate_history_from(db, conversation_id, ordinal)


async def mark_run_messages_refused(db: AsyncSession, *, run_id: UUID) -> None:
    """Mark the run's rows and fence summaries built before its verdict."""
    await _mark_refused(db, Message.run_id == run_id)


async def message_refusal(
    db: AsyncSession, *, message_id: UUID, conversation_id: UUID
) -> bool | None:
    """Read a source verdict freshly; None means the exact source no longer exists."""
    return await db.scalar(
        select(Message.guardrail_refused).where(
            Message.id == message_id,
            Message.conversation_id == conversation_id,
            Message.role == "user",
        )
    )


async def mark_message_refused(
    db: AsyncSession, *, message_id: UUID, conversation_id: UUID
) -> None:
    """Record a workflow refusal on its exact source and fence summaries covering it."""
    await _mark_refused(
        db,
        and_(
            Message.id == message_id,
            Message.conversation_id == conversation_id,
            Message.role == "user",
        ),
    )


async def set_attachment_context(
    db: AsyncSession, *, message_id: UUID, conversation_id: UUID, context: str | None
) -> None:
    """Record what a prompt's attachments added for the model - see `Message.attachment_context`.

    Written after the prompt row, because where a file goes depends on whether
    the agent has a workspace and that is known only once the run is prepared.
    Narrowed by `conversation_id` for the reason `link_message_to_run` is.
    `None` takes it back off a turn a guardrail refused (#2578).
    """
    await db.execute(
        sql_update(Message)
        .where(Message.id == message_id, Message.conversation_id == conversation_id)
        .values(attachment_context=context)
    )


async def delete_message(db: AsyncSession, message_id: UUID) -> bool:
    """Delete a message."""
    message = await get_message_by_id(db, message_id)
    if message:
        await db.delete(message)
        await db.flush()
        return True
    return False


async def answer_segments(db: AsyncSession, message: Message) -> list[Message]:
    """The rows one answer is drawn from: every segment its run wrote for the same agent.

    A run that calls tools between texts writes several assistant rows, and the
    console shows them as one answer. Anything other than a run's answer is itself.
    """
    if message.role != "assistant" or message.run_id is None:
        return [message]
    rows = await db.scalars(
        select(Message)
        .where(
            Message.conversation_id == message.conversation_id,
            Message.run_id == message.run_id,
            Message.role == "assistant",
            Message.agent_id.is_not_distinct_from(message.agent_id),
        )
        .order_by(Message.ordinal)
    )
    return list(rows)


async def withdraw_room_messages(db: AsyncSession, messages: list[Message]) -> list[str]:
    """Preserve ordinals, thread links, accounting and client ids, never the payload."""
    await _invalidate_history_from(db, messages[0].conversation_id, messages[0].ordinal)
    ids = [row.id for row in messages]
    # What told somebody they were named quotes the message.
    named = {
        (str(part.get("mention_id")), f"message:{row.id}:{part.get('mention_id')}")
        for row in messages
        for part in row.parts or []
        if part.get("type") == "mention" and part.get("mention_kind") == "member"
    }
    if named:
        await db.execute(
            sql_delete(Notification).where(
                Notification.recipient_user_id.in_([UUID(person) for person, _ in named]),
                Notification.event_type == "mentioned",
                Notification.occurrence_id.in_([occurrence for _, occurrence in named]),
            )
        )
    files = await db.scalars(
        sql_delete(ChatFile).where(ChatFile.message_id.in_(ids)).returning(ChatFile.storage_path)
    )
    await db.execute(sql_delete(MessageReaction).where(MessageReaction.message_id.in_(ids)))
    await db.execute(sql_delete(ToolCall).where(ToolCall.message_id.in_(ids)))
    # A pin quotes the message and a poll asks it: neither outlives its words.
    await db.execute(sql_delete(RoomMark).where(RoomMark.message_id.in_(ids)))
    await db.execute(sql_delete(RoomPoll).where(RoomPoll.message_id.in_(ids)))
    # Replies can hold both the excerpt and a screened prompt containing it.
    # Do not fall back to replaying raw content in place of a screened prompt.
    await db.execute(
        sql_update(Message)
        .where(
            Message.conversation_id == messages[0].conversation_id,
            func.coalesce(Message.quoted_message_id, Message.reply_to_message_id).in_(ids),
            Message.quoted_excerpt.is_not(None),
        )
        .values(
            quoted_excerpt=None,
            model_content=case((Message.model_content.is_not(None), ""), else_=None),
        )
    )
    for row in messages:
        row.quoted_excerpt = None
        row.room_removed = True
        row.content = ""
        row.model_content = row.thinking = row.attachment_context = row.parts = None
    await db.flush()
    for row in messages:
        await db.refresh(row, ["files", "tool_calls"])
    return list(files)


async def remove_message_from_history(db: AsyncSession, message: Message) -> None:
    """Delete a message, and the checkpoint that would still replay it to the model."""
    await _invalidate_history_from(db, message.conversation_id, message.ordinal)
    # The foreign key clears `quoted_message_id` and leaves `quoted_excerpt`. A
    # surviving reply would then show the deleted words as a quote of the thread
    # root, and replay them to the model. Clear the quote while the id still
    # names the message being removed.
    await db.execute(
        sql_update(Message)
        .where(
            Message.conversation_id == message.conversation_id,
            func.coalesce(Message.quoted_message_id, Message.reply_to_message_id) == message.id,
            Message.quoted_excerpt.is_not(None),
        )
        .values(
            quoted_excerpt=None,
            model_content=case((Message.model_content.is_not(None), ""), else_=None),
        )
    )
    await db.delete(message)
    await db.flush()


async def get_tool_call_by_id(db: AsyncSession, tool_call_id: UUID) -> ToolCall | None:
    """Get tool call by ID."""
    return await db.get(ToolCall, tool_call_id)


async def get_app_tool_call(
    db: AsyncSession, *, conversation_id: UUID, message_id: UUID, tool_call_id: str
) -> ToolCall | None:
    """The exact saved turn's call, never a newer turn reusing the provider's id."""
    query = (
        select(ToolCall)
        .join(Message, Message.id == ToolCall.message_id)
        .where(
            Message.conversation_id == conversation_id,
            Message.id == message_id,
            ToolCall.tool_call_id == tool_call_id,
            ToolCall.mcp_app.is_not(None),
        )
    )
    return (await db.execute(query)).scalar_one_or_none()


async def get_app_tool_call_by_id(db: AsyncSession, tool_call_id: UUID) -> ToolCall | None:
    """A stored call with an MCP Apps page, by its row id."""
    query = select(ToolCall).where(ToolCall.id == tool_call_id, ToolCall.mcp_app.is_not(None))
    return (await db.execute(query)).scalar_one_or_none()


async def get_open_tool_call_in_run(
    db: AsyncSession, *, run_id: UUID, tool_call_id: str
) -> ToolCall | None:
    """A call this run made that has not returned yet, by the provider's own id.

    The row a gated call leaves behind. It is written when the run parks - with no
    result, because it has not run - and the thing that finally runs it is a
    *resume*, whose messages carry the return without the call it belongs to. So
    the only way back to the row is this lookup.

    Scoped by run rather than by conversation: a provider's `tool_call_id` is
    unique within a run and a conversation holds many runs, so the run is the
    boundary that is true rather than the one that happens to work.
    """
    query = (
        select(ToolCall)
        .join(Message, Message.id == ToolCall.message_id)
        .where(
            Message.run_id == run_id,
            ToolCall.tool_call_id == tool_call_id,
            ToolCall.completed_at.is_(None),
        )
        .order_by(ToolCall.started_at.asc())
        .limit(1)
    )
    result = await db.execute(query)
    return result.scalar_one_or_none()


async def question_of_run(db: AsyncSession, *, run_id: UUID, organization_id: UUID) -> str | None:
    """The last turn a person wrote in one run - the question it answered - or None."""
    return await db.scalar(
        select(Message.content)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(
            Message.run_id == run_id,
            Message.role == "user",
            Conversation.organization_id == organization_id,
        )
        .order_by(Message.ordinal.desc())
        .limit(1)
    )


async def list_tool_calls_for_run(
    db: AsyncSession, *, run_id: UUID, organization_id: UUID
) -> list[tuple[ToolCall, Message]]:
    """Every call one run's transcript holds, with its turn, in the order made.

    By start time, then turn. A turn writes every call it made with one
    `started_at`, so inside a turn the order is the call's position in the
    turn's `parts`, which record it as it happened. Only the chat writes
    `parts`; a turn written without them - the API, a channel - falls back to
    the provider's call id, which is stable but not the order the calls ran in.
    """
    result = await db.execute(
        select(ToolCall, Message)
        .join(Message, Message.id == ToolCall.message_id)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(Message.run_id == run_id, Conversation.organization_id == organization_id)
        .order_by(ToolCall.started_at, Message.created_at, Message.id)
    )
    rows = [(row[0], row[1]) for row in result.all()]
    turns = {message.id: index for index, (_, message) in reversed(list(enumerate(rows)))}
    return sorted(rows, key=lambda row: _call_order(row, turns))


def _call_order(
    row: tuple[ToolCall, Message], turns: dict[UUID, int]
) -> tuple[datetime, int, int, str]:
    call, message = row
    positions = [
        part.get("tool_call_id") for part in message.parts or [] if part.get("type") == "tool"
    ]
    position = (
        positions.index(call.tool_call_id) if call.tool_call_id in positions else len(positions)
    )
    return call.started_at, turns[message.id], position, call.tool_call_id


async def create_tool_call(
    db: AsyncSession,
    *,
    message_id: UUID,
    tool_call_id: str,
    tool_name: str,
    args: dict[str, Any],
    started_at: datetime,
    status: str = "running",
    mcp_connection_id: UUID | None = None,
    tool_id: str | None = None,
    presentation_kind: Literal["draft", "generic", "platform"] | None = None,
    ui_visibility: str | None = None,
    mcp_app: Mapping[str, Any] | None = None,
    script_calls: ScriptCalls | None = None,
) -> ToolCall:
    """Create a new tool call record.

    `status` is `awaiting_approval` for a call the run parked on: the parked
    state otherwise lives only on `agent_runs` and the `approvals` rows, so a
    reloaded conversation read the one call somebody has to decide about as a
    step that ran (#601). `complete_tool_call` closes the row whichever way the
    call ends - a resume, a rejection replayed, or an expiry.

    A `private` call that parks is stored `redacted`: the person asked to decide
    had to see the call, so it stays shown once decided.
    """
    if ui_visibility == "private" and status in ("awaiting_approval", "awaiting_answer"):
        ui_visibility = "redacted"
    tool_call = ToolCall(
        message_id=message_id,
        tool_call_id=tool_call_id,
        tool_name=tool_name,
        args=args,
        started_at=started_at,
        status=status,
        mcp_connection_id=mcp_connection_id,
        tool_id=tool_id,
        presentation_kind=presentation_kind,
        ui_visibility=ui_visibility,
        mcp_app=dict(mcp_app) if mcp_app is not None else None,
        script_calls=script_calls,
    )
    db.add(tool_call)
    await db.flush()
    await db.refresh(tool_call)
    return tool_call


async def record_script_calls(
    db: AsyncSession, *, db_tool_call: ToolCall, script_calls: ScriptCalls | None
) -> ToolCall:
    """Keep what a `run_code` script called on its row, which stays as it is otherwise."""
    db_tool_call.script_calls = script_calls
    db.add(db_tool_call)
    await db.flush()
    await db.refresh(db_tool_call)
    return db_tool_call


async def complete_tool_call(
    db: AsyncSession,
    *,
    db_tool_call: ToolCall,
    result: str,
    completed_at: datetime,
    success: bool = True,
    mcp_app: Mapping[str, Any] | None = None,
    script_calls: ScriptCalls | None = None,
) -> ToolCall:
    """Mark a tool call as completed, with what its script called when it is `run_code`."""
    db_tool_call.result = result.replace("\x00", "")
    if mcp_app is not None:
        db_tool_call.mcp_app = dict(mcp_app)
    db_tool_call.completed_at = completed_at
    db_tool_call.status = "completed" if success else "failed"
    if script_calls is not None:
        db_tool_call.script_calls = script_calls

    if db_tool_call.started_at:
        delta = completed_at - db_tool_call.started_at
        db_tool_call.duration_ms = int(delta.total_seconds() * 1000)

    db.add(db_tool_call)
    await db.flush()
    await db.refresh(db_tool_call)
    return db_tool_call


async def prompt_for_answer(db: AsyncSession, message: Message) -> str:
    """The prompt of this run, never a different person's interleaved question."""
    result = await db.execute(
        select(Message.content)
        .where(
            Message.run_id == message.run_id,
            Message.conversation_id == message.conversation_id,
            Message.role == "user",
            Message.ordinal < message.ordinal,
        )
        .order_by(Message.ordinal.desc())
        .limit(1)
    )
    return result.scalar_one_or_none() or ""


async def store_next_steps(
    db: AsyncSession, *, message_id: UUID, organization_id: UUID, steps: list[str]
) -> bool:
    """Append one persisted synthetic call, scoped and locked against duplicate completion."""
    import json

    result = await db.execute(
        select(Message)
        .join(Conversation, Message.conversation_id == Conversation.id)
        .where(
            Message.id == message_id,
            Conversation.organization_id == organization_id,
            Conversation.is_archived.is_(False),
        )
        .with_for_update(of=Message)
        .execution_options(populate_existing=True)
    )
    message = result.scalar_one_or_none()
    if message is None:
        return False
    call_id = f"next_steps_{message_id}"
    found = await db.execute(
        select(ToolCall.id).where(
            ToolCall.message_id == message_id, ToolCall.tool_call_id == call_id
        )
    )
    if found.scalar_one_or_none() is not None:
        return False
    now = datetime.now(UTC)
    call = await create_tool_call(
        db,
        message_id=message_id,
        tool_call_id=call_id,
        tool_name="suggest_next_steps",
        args={"steps": steps},
        started_at=now,
    )
    await complete_tool_call(
        db,
        db_tool_call=call,
        result=json.dumps({"steps": steps}, ensure_ascii=False),
        completed_at=now,
    )
    if message.parts is not None:
        message.parts = [*message.parts, {"type": "tool", "tool_call_id": call_id}]
        await db.flush()
    return True


async def last_answer_message(
    db: AsyncSession, run_id: UUID, *, organization_id: UUID
) -> Message | None:
    """The latest saved answer of this tenant's run, regardless of transcript length."""
    result = await db.execute(
        select(Message)
        .join(Conversation, Message.conversation_id == Conversation.id)
        .where(
            Message.run_id == run_id,
            Message.role == "assistant",
            Conversation.organization_id == organization_id,
        )
        .order_by(Message.ordinal.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def set_model_content(
    db: AsyncSession, *, message_id: UUID, conversation_id: UUID, content: str
) -> None:
    """Save the current user's screened projection before the run's opening commit."""
    await db.execute(
        sql_update(Message)
        .where(
            Message.id == message_id,
            Message.conversation_id == conversation_id,
            Message.role == "user",
        )
        .values(model_content=content)
    )
    await db.flush()


async def answer_message(
    db: AsyncSession, message_id: UUID, *, run_id: UUID, organization_id: UUID
) -> Message | None:
    """One saved answer of this tenant's run, by its id; `None` for any other message."""
    result = await db.execute(
        select(Message)
        .join(Conversation, Message.conversation_id == Conversation.id)
        .where(
            Message.id == message_id,
            Message.run_id == run_id,
            Message.role == "assistant",
            Conversation.organization_id == organization_id,
        )
    )
    return result.scalar_one_or_none()


async def add_channel_reference(
    db: AsyncSession,
    *,
    conversation_id: UUID,
    source_id: str,
    content: str,
    identity_id: UUID | None,
    posted_at: datetime | None,
) -> bool:
    """Import a native post at most once, including after its transcript was compacted."""
    if not await remember_channel_source(db, conversation_id=conversation_id, source_id=source_id):
        return False
    stamp = posted_at.isoformat() if posted_at is not None else "unknown"
    result = await db.execute(
        pg_insert(Message)
        .values(
            conversation_id=conversation_id,
            role="user",
            content=content,
            channel_identity_id=identity_id,
            model_content=f"[Thread reference, posted {stamp}]\n{content}",
        )
        .returning(Message.id)
    )
    return result.scalar_one_or_none() is not None


async def bind_channel_source(
    db: AsyncSession,
    *,
    run_id: UUID,
    role: Literal["user", "assistant"],
    source_id: str | None,
) -> None:
    """Associate the native prompt/reply with the turn already written by the runner."""
    if source_id is None:
        return
    conversation_id = await db.scalar(
        select(Message.conversation_id)
        .where(Message.run_id == run_id, Message.role == role)
        .limit(1)
    )
    if conversation_id is not None:
        await remember_channel_source(db, conversation_id=conversation_id, source_id=source_id)


async def remember_channel_source(
    db: AsyncSession, *, conversation_id: UUID, source_id: str
) -> bool:
    result = await db.execute(
        pg_insert(ChannelMessageSource)
        .values(conversation_id=conversation_id, post_id=source_id)
        .on_conflict_do_nothing()
        .returning(ChannelMessageSource.post_id)
    )
    return result.scalar_one_or_none() is not None


async def known_channel_posts(
    db: AsyncSession, *, conversation_id: UUID, source_ids: Sequence[str]
) -> set[str]:
    result = await db.execute(
        select(ChannelMessageSource.post_id).where(
            ChannelMessageSource.conversation_id == conversation_id,
            ChannelMessageSource.post_id.in_(source_ids),
        )
    )
    return set(result.scalars())


async def native_question_answers(
    db: AsyncSession, *, organization_id: UUID, run_id: UUID
) -> list[ToolCall]:
    """Bounded human answers identified by server-owned identity, never an MCP name."""
    result = await db.scalars(
        select(ToolCall)
        .join(Message, Message.id == ToolCall.message_id)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(
            Conversation.organization_id == organization_id,
            Message.run_id == run_id,
            Message.guardrail_refused.is_(False),
            ToolCall.tool_id == "ask_user_question",
            ToolCall.presentation_kind.is_(None),
            ToolCall.mcp_connection_id.is_(None),
            ToolCall.status == "completed",
        )
        .order_by(ToolCall.started_at.desc(), ToolCall.id)
        .limit(60)
    )
    return list(reversed(result.all()))
