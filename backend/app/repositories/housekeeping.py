"""Housekeeping findings, keeps and snoozes, and the reads the rules are built on."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from pydantic import JsonValue
from sqlalchemy import (
    Boolean,
    ColumnElement,
    ScalarSelect,
    String,
    Table,
    Text,
    and_,
    cast,
    delete,
    exists,
    func,
    literal,
    literal_column,
    not_,
    or_,
    select,
    text,
    true,
    tuple_,
    union_all,
)
from sqlalchemy.dialects.postgresql import JSONB, JSONPATH, array, insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, selectinload

from app.db.models.agent import Agent, AgentKind, AgentStatus, AgentVersion
from app.db.models.agent_exposure import AgentExposure
from app.db.models.agent_run import AgentRun, RunStatus, RunSurface
from app.db.models.agent_trigger import AgentTrigger, ScheduleKind, TriggerType
from app.db.models.api_key import ApiKey
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.channel_bot import ChannelBot
from app.db.models.channel_session import ChannelSession
from app.db.models.conversation_task import ConversationTask
from app.db.models.credential import ModelProfile
from app.db.models.dataset import Dataset
from app.db.models.eval_run import EvalRun, EvalRunArm, EvalRunCase
from app.db.models.eval_suite import EvalSuite, EvalSuiteResult, EvalSuiteTrigger
from app.db.models.housekeeping import (
    READ_DAY_TYPES,
    READ_DAYS_STARTED,
    HousekeepingFinding,
    HousekeepingKeep,
    HousekeepingMute,
    HousekeepingPlannedAction,
    HousekeepingReadDay,
    HousekeepingSnooze,
)
from app.db.models.improvement import ImprovementIteration, ImprovementRun
from app.db.models.ingestion_spend import IngestionSpend
from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.db.models.mcp_connection import McpConnection
from app.db.models.notification import Notification, NotificationEventType
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.organization_assistant import OrganizationAssistant
from app.db.models.organization_secret import OrganizationSecret
from app.db.models.resource_last_use import TRACKING_STARTED, ResourceLastUse, UsageAggregation
from app.db.models.skill import Skill
from app.db.models.skill_version import SkillFork
from app.db.models.sync_log import SyncLog
from app.db.models.sync_source import SyncSource
from app.db.models.system_agent_profile import SystemAgentProfile
from app.db.models.virtual_table import VirtualTable
from app.db.models.watch import Watch
from app.db.models.workflow import Workflow, WorkflowStatus, WorkflowVersion
from app.db.models.workflow_run import WorkflowRetainedSpend, WorkflowRun, WorkflowRunMode
from app.repositories.eval_run import judge_costs
from app.repositories.resource_last_use import COUNTED_RUN

type HousekeepingResource = (
    Agent
    | Workflow
    | AgentTrigger
    | Watch
    | KnowledgeBase
    | Skill
    | SkillFork
    | McpConnection
    | ChannelBot
    | ApiKey
    | OrganizationSecret
    | EvalSuite
    | ModelProfile
    | OrganizationMember
)

RESOURCE_MODELS: dict[str, type[HousekeepingResource]] = {
    "agent": Agent,
    "workflow": Workflow,
    "routine": AgentTrigger,
    "watch": Watch,
    "knowledge_base": KnowledgeBase,
    "skill": Skill,
    "skill_fork": SkillFork,
    "mcp_connection": McpConnection,
    "channel_bot": ChannelBot,
    "api_key": ApiKey,
    "secret": OrganizationSecret,
    "eval_suite": EvalSuite,
    "model_profile": ModelProfile,
    "member": OrganizationMember,
}


def _never_used_agent() -> ColumnElement[bool]:
    """An agent created since uses were first recorded, with none recorded.

    An older agent's uses may be gone with its runs, so it is never taken for unused.
    """
    tracking_started = (
        select(UsageAggregation.aggregated_through)
        .where(UsageAggregation.name == TRACKING_STARTED)
        .scalar_subquery()
    )
    return and_(
        Agent.created_at >= tracking_started,
        ~exists().where(
            ResourceLastUse.organization_id == Agent.organization_id,
            ResourceLastUse.resource_type == "agent",
            ResourceLastUse.resource_id == Agent.id,
            ResourceLastUse.last_used_at.is_not(None),
        ),
    )


async def archived_before(
    db: AsyncSession, *, organization_id: UUID, resource_type: str, cutoff: datetime
) -> list[tuple[UUID, datetime, UUID | None]]:
    """Resources of one type archived at or before `cutoff`: id, archived at, owner.

    A channel bot has no archived state: switched off is how it is put away, so it
    counts from when it was switched off.

    The owner is set for a personal resource only. An agent with any recorded use,
    or created before uses were recorded, is left out, so its history is never
    offered for deletion. A one-off routine ends by itself and is not a routine
    somebody keeps. A default knowledge base cannot be deleted, so it is never offered.
    """
    if resource_type == "knowledge_base":
        bases = await db.execute(
            select(
                KnowledgeBase.id,
                KnowledgeBase.archived_at,
                KnowledgeBase.scope,
                KnowledgeBase.owner_user_id,
            ).where(
                KnowledgeBase.organization_id == organization_id,
                KnowledgeBase.archived_at <= cutoff,
                KnowledgeBase.is_default.is_(False),
            )
        )
        return [
            (row[0], row[1], row[3] if row[2] == KBScope.PERSONAL.value else None)
            for row in bases.all()
            if row[1] is not None
        ]
    if resource_type == "watch":
        watches = await db.execute(
            select(Watch.id, Watch.archived_at, Watch.user_id).where(
                Watch.organization_id == organization_id, Watch.archived_at <= cutoff
            )
        )
        return [(row[0], row[1], row[2]) for row in watches.all() if row[1] is not None]
    if resource_type == "skill":
        statement = select(Skill.id, Skill.archived_at).where(
            Skill.organization_id == organization_id, Skill.archived_at <= cutoff
        )
    elif resource_type == "mcp_connection":
        statement = select(McpConnection.id, McpConnection.archived_at).where(
            _organization_server(organization_id), McpConnection.archived_at <= cutoff
        )
    elif resource_type == "channel_bot":
        statement = select(ChannelBot.id, ChannelBot.deactivated_at).where(
            ChannelBot.organization_id == organization_id,
            ChannelBot.is_active.is_(False),
            ChannelBot.deactivated_at <= cutoff,
        )
    elif resource_type == "routine":
        statement = select(AgentTrigger.id, AgentTrigger.archived_at).where(
            AgentTrigger.organization_id == organization_id,
            AgentTrigger.archived_at <= cutoff,
            AgentTrigger.one_shot.is_(False),
        )
    elif resource_type == "workflow":
        statement = select(Workflow.id, Workflow.archived_at).where(
            Workflow.organization_id == organization_id,
            Workflow.status == WorkflowStatus.ARCHIVED.value,
            Workflow.archived_at <= cutoff,
        )
    else:
        statement = select(Agent.id, Agent.archived_at).where(
            Agent.organization_id == organization_id,
            Agent.kind == AgentKind.AGENT.value,
            Agent.workflow_id.is_(None),
            Agent.status == AgentStatus.ARCHIVED.value,
            Agent.archived_at <= cutoff,
            _never_used_agent(),
        )
    rows = (await db.execute(statement)).all()
    return [(row[0], row[1], None) for row in rows if row[1] is not None]


async def archived_bindable(
    db: AsyncSession, *, organization_id: UUID
) -> list[tuple[str, UUID, str]]:
    """Archived skills, knowledge bases and organization MCP servers: type, id and name.

    Whatever an agent can bind and that is put away, however recently.
    """
    statements = (
        (
            "skill",
            select(Skill.id, Skill.name).where(
                Skill.organization_id == organization_id, Skill.archived_at.is_not(None)
            ),
        ),
        (
            "knowledge_base",
            select(KnowledgeBase.id, KnowledgeBase.name).where(
                KnowledgeBase.organization_id == organization_id,
                KnowledgeBase.archived_at.is_not(None),
            ),
        ),
        (
            "mcp_connection",
            select(McpConnection.id, func.coalesce(McpConnection.label, McpConnection.name)).where(
                _organization_server(organization_id), McpConnection.archived_at.is_not(None)
            ),
        ),
    )
    found: list[tuple[str, UUID, str]] = []
    for resource_type, statement in statements:
        rows = await db.execute(statement.order_by(statement.selected_columns[1]))
        found.extend((resource_type, row[0], row[1]) for row in rows.all())
    return found


async def live_agents(db: AsyncSession, *, organization_id: UUID) -> dict[UUID, datetime]:
    """Catalog agents people use that were published and are not archived, with when
    each was first published.

    A system agent only the platform runs, the AI Architect, which is switched off
    rather than archived, and an agent a workflow step owns are never among them.
    """
    first_published = (
        select(func.min(AgentVersion.created_at))
        .where(AgentVersion.agent_id == Agent.id)
        .scalar_subquery()
    )
    rows = await db.execute(
        select(Agent.id, first_published).where(
            Agent.organization_id == organization_id,
            Agent.kind == AgentKind.AGENT.value,
            Agent.workflow_id.is_(None),
            Agent.status != AgentStatus.ARCHIVED.value,
            Agent.current_version_id.is_not(None),
            ~exists().where(OrganizationAssistant.agent_id == Agent.id),
        )
    )
    return dict(rows.all())


async def evaluation_spend_since(
    db: AsyncSession, *, organization_id: UUID, agent_ids: Sequence[UUID], since: datetime
) -> dict[UUID, Decimal]:
    """What evaluating each agent has cost since `since`; an agent that cost nothing is left out.

    Every eval run is a run with `surface=eval`; an Improve candidate is left out,
    as somebody asked for it. A routine's or a watch's run is not counted here: it
    is a use of the agent, so an agent with one is not unused.
    """
    if not agent_ids:
        return {}
    rows = await db.execute(
        select(AgentRun.agent_id, func.sum(AgentRun.cost_usd))
        .where(
            AgentRun.organization_id == organization_id,
            AgentRun.agent_id.in_(agent_ids),
            AgentRun.started_at >= since,
            AgentRun.surface == RunSurface.EVAL.value,
            AgentRun.improvement_run_id.is_(None),
        )
        .group_by(AgentRun.agent_id)
    )
    return {agent_id: Decimal(amount) for agent_id, amount in rows.all() if amount}


async def unpublished_agent_drafts(
    db: AsyncSession, *, organization_id: UUID, cutoff: datetime
) -> list[tuple[UUID, datetime]]:
    """Agents never published, never used, created at or before `cutoff`.

    An agent created before uses were recorded is left out: whether it was used is not known.
    """
    rows = (
        await db.execute(
            select(Agent.id, Agent.created_at).where(
                Agent.organization_id == organization_id,
                Agent.kind == AgentKind.AGENT.value,
                Agent.workflow_id.is_(None),
                Agent.status == AgentStatus.DRAFT.value,
                Agent.current_version_id.is_(None),
                Agent.created_at <= cutoff,
                _never_used_agent(),
            )
        )
    ).all()
    return [(row[0], row[1]) for row in rows]


async def live_skills(db: AsyncSession, *, organization_id: UUID) -> list[UUID]:
    """The organization's skills that are not archived."""
    rows = await db.execute(
        select(Skill.id).where(
            Skill.organization_id == organization_id, Skill.archived_at.is_(None)
        )
    )
    return list(rows.scalars().all())


async def forks_created_before(
    db: AsyncSession, *, organization_id: UUID, cutoff: datetime
) -> list[SkillFork]:
    """Forks not archived, of skills not archived, created at or before `cutoff`."""
    rows = await db.execute(
        select(SkillFork)
        .join(
            Skill,
            and_(
                Skill.id == SkillFork.skill_id, Skill.organization_id == SkillFork.organization_id
            ),
        )
        .where(
            SkillFork.organization_id == organization_id,
            SkillFork.archived_at.is_(None),
            SkillFork.created_at <= cutoff,
            Skill.archived_at.is_(None),
        )
    )
    return list(rows.scalars().all())


def _organization_server(organization_id: UUID) -> ColumnElement[bool]:
    return and_(
        McpConnection.organization_id == organization_id,
        McpConnection.scope == "org",
        McpConnection.purpose == "mcp",
    )


async def live_mcp_servers(db: AsyncSession, *, organization_id: UUID) -> list[McpConnection]:
    """The organization's own MCP server connections that are not archived.

    A member's personal connection and an account connection (a mailbox a routine
    or watch reads) are not servers an agent calls, so neither is listed.
    """
    rows = await db.execute(
        select(McpConnection).where(
            _organization_server(organization_id), McpConnection.archived_at.is_(None)
        )
    )
    return list(rows.scalars().all())


@dataclass(frozen=True)
class McpHolders:
    """What holds an MCP connection besides an agent's tool calls."""

    routines: int = 0
    watches: int = 0
    workflows: int = 0


async def mcp_holders(
    db: AsyncSession, *, organization_id: UUID, connection_ids: Sequence[UUID]
) -> dict[UUID, McpHolders]:
    """For each connection held by something, the active routines registered through
    it, the active watches reading it and the published workflows calling it.

    None of these leaves a tool call behind, so a connection they hold looks
    unused to the tool-call record.
    """
    if not connection_ids:
        return {}
    routines = await db.execute(
        select(AgentTrigger.connection_id, func.count())
        .where(
            AgentTrigger.organization_id == organization_id,
            AgentTrigger.connection_id.in_(connection_ids),
            AgentTrigger.is_active.is_(True),
        )
        .group_by(AgentTrigger.connection_id)
    )
    watches = await db.execute(
        select(Watch.connection_id, func.count())
        .where(
            Watch.organization_id == organization_id,
            Watch.connection_id.in_(connection_ids),
            Watch.is_active.is_(True),
        )
        .group_by(Watch.connection_id)
    )
    node = func.jsonb_array_elements(
        func.jsonb_path_query_array(WorkflowVersion.graph, cast("$.nodes[*]", JSONPATH))
    ).table_valued("value")
    called = node.c.value.op("->")("config").op("->>")("connection_id")
    workflows = await db.execute(
        select(called, func.count(func.distinct(Workflow.id)))
        .select_from(Workflow)
        .join(WorkflowVersion, WorkflowVersion.id == Workflow.current_version_id)
        .join(node, true())
        .where(
            Workflow.organization_id == organization_id,
            Workflow.status == WorkflowStatus.PUBLISHED.value,
            node.c.value.op("->>")("definition_id") == "mcp.call",
            called.in_([str(connection_id) for connection_id in connection_ids]),
        )
        .group_by(called)
    )
    held: dict[UUID, McpHolders] = {}
    for connection_id, count in routines.all():
        assert connection_id is not None, "the filter names the connection"
        held[connection_id] = replace(held.get(connection_id, McpHolders()), routines=count)
    for connection_id, count in watches.all():
        held[connection_id] = replace(held.get(connection_id, McpHolders()), watches=count)
    for called_id, count in workflows.all():
        connection_id = UUID(called_id)
        held[connection_id] = replace(held.get(connection_id, McpHolders()), workflows=count)
    return held


def _personal_server() -> ColumnElement[bool]:
    return and_(
        McpConnection.organization_id.is_(None),
        McpConnection.scope == "user",
        McpConnection.purpose == "mcp",
    )


async def personal_mcp_connections(
    db: AsyncSession, *, organization_id: UUID, archived: bool
) -> list[McpConnection]:
    """The members' own MCP server connections, archived or not.

    A personal connection belongs to no organization; this lists those whose owner
    belongs to this one, which may be several organizations' members at once.
    """
    members = select(OrganizationMember.user_id).where(
        OrganizationMember.organization_id == organization_id
    )
    rows = await db.execute(
        select(McpConnection).where(
            _personal_server(),
            McpConnection.user_id.in_(members),
            McpConnection.archived_at.is_not(None)
            if archived
            else McpConnection.archived_at.is_(None),
        )
    )
    return list(rows.scalars().all())


@dataclass(frozen=True)
class RecordedUse:
    connection_id: UUID
    organization_id: UUID
    at: datetime


async def mcp_uses_anywhere(
    db: AsyncSession, *, connection_ids: Sequence[UUID]
) -> list[RecordedUse]:
    """Every organization's recorded last use of these connections.

    Across organizations on purpose: a person's own connection is used wherever they
    work, and each organization keeps the uses made in it.
    """
    rows = await db.execute(
        select(
            ResourceLastUse.resource_id,
            ResourceLastUse.organization_id,
            ResourceLastUse.last_used_at,
        ).where(
            ResourceLastUse.resource_type == "mcp_connection",
            ResourceLastUse.resource_id.in_(connection_ids),
            ResourceLastUse.last_used_at.is_not(None),
        )
    )
    return [
        RecordedUse(connection_id, organization_id, at)
        for connection_id, organization_id, at in rows.all()
        if at is not None
    ]


@dataclass(frozen=True)
class Membership:
    user_id: UUID
    organization_id: UUID
    joined_at: datetime
    own_personal: bool
    """Whether this is the person's own personal organization."""


async def memberships_anywhere(db: AsyncSession, *, user_ids: Sequence[UUID]) -> list[Membership]:
    """Every organization each of these people belongs to, in any tenant."""
    rows = await db.execute(
        select(
            OrganizationMember.user_id,
            OrganizationMember.organization_id,
            OrganizationMember.joined_at,
            and_(
                Organization.is_personal.is_(True),
                Organization.created_by_user_id == OrganizationMember.user_id,
            ),
        )
        .join(Organization, Organization.id == OrganizationMember.organization_id)
        .where(OrganizationMember.user_id.in_(user_ids))
    )
    return [Membership(*row) for row in rows.all()]


async def mcp_held_anywhere(db: AsyncSession, *, connection_ids: Sequence[UUID]) -> set[UUID]:
    """The connections an active routine or watch reads, in any organization.

    A person's own mailbox or service may be read by their routines and watches
    wherever they work, and those reads leave no tool call behind.
    """
    if not connection_ids:
        return set()
    routines = select(AgentTrigger.connection_id).where(
        AgentTrigger.connection_id.in_(connection_ids), AgentTrigger.is_active.is_(True)
    )
    watches = select(Watch.connection_id).where(
        Watch.connection_id.in_(connection_ids), Watch.is_active.is_(True)
    )
    rows = await db.execute(routines.union(watches))
    return {connection_id for (connection_id,) in rows.all() if connection_id is not None}


async def ran_personal_bindings(
    db: AsyncSession, *, wanted: Sequence[tuple[UUID, str]], since: datetime
) -> set[tuple[UUID, str]]:
    """Which (person, service) pairs had a counted run since `since`, in any organization,
    of an agent version binding that service to each person's own account."""
    if not wanted:
        return set()
    users = sorted({user_id for user_id, _ in wanted})
    keys = sorted({catalog_key for _, catalog_key in wanted})
    run = AgentRun.__table__.alias("r")
    binding = func.jsonb_array_elements(
        func.coalesce(AgentVersion.spec["mcp_servers"], literal([], JSONB))
    ).table_valued("value")
    rows = await db.execute(
        select(run.c.user_id, binding.c.value.op("->>")("catalog_key"))
        .select_from(run)
        .join(AgentVersion, AgentVersion.id == run.c.agent_version_id)
        .join(binding, true())
        .where(
            run.c.user_id.in_(users),
            run.c.started_at >= since,
            text(COUNTED_RUN),
            binding.c.value.op("->>")("account") == "personal",
            binding.c.value.op("->>")("catalog_key").in_(keys),
        )
        .distinct()
    )
    found = {(user_id, catalog_key) for user_id, catalog_key in rows.all()}
    return found & set(wanted)


async def outage_alerts_since(
    db: AsyncSession, *, organization_id: UUID, connection_ids: Sequence[UUID], since: datetime
) -> dict[UUID, int]:
    """How many outages of each connection were announced since `since`.

    One outage notifies every recipient under one occurrence, `<connection id>:<start>`,
    so outages are counted by occurrence rather than by notification.
    """
    if not connection_ids:
        return {}
    connection = func.split_part(Notification.occurrence_id, ":", 1)
    rows = await db.execute(
        select(connection, func.count(func.distinct(Notification.occurrence_id)))
        .where(
            Notification.organization_id == organization_id,
            Notification.event_type == NotificationEventType.MCP_SERVER_DOWN.value,
            Notification.created_at >= since,
            connection.in_([str(connection_id) for connection_id in connection_ids]),
        )
        .group_by(connection)
    )
    return {UUID(connection_id): count for connection_id, count in rows.all()}


async def resources(
    db: AsyncSession, *, organization_id: UUID, resource_type: str, ids: Sequence[UUID]
) -> list[HousekeepingResource]:
    """The rows of one resource type in this organization, for an access check."""
    if not ids:
        return []
    model = RESOURCE_MODELS[resource_type]
    belongs: ColumnElement[bool] = model.organization_id == organization_id
    if model is McpConnection:
        # A person's own connection belongs to no organization; who may act on it is
        # decided by its owner, not by this filter.
        belongs = or_(belongs, _personal_server())
    statement = select(model).where(belongs, model.id.in_(ids))
    if model is OrganizationMember:
        statement = statement.options(selectinload(OrganizationMember.user))
    result = await db.execute(statement)
    return list(result.scalars().all())


def put_away(row: HousekeepingResource) -> bool:
    """Whether the resource is archived, a channel bot switched off, an API key revoked, or
    an eval suite paused or no longer on a schedule.

    A vault key has no such state: it is only ever deleted.
    """
    if isinstance(row, ChannelBot):
        return not row.is_active
    if isinstance(row, ApiKey):
        return row.revoked_at is not None
    if isinstance(row, EvalSuite):
        return not row.is_active or row.schedule_cron is None
    if isinstance(row, ModelProfile | OrganizationMember):
        return False
    return not isinstance(row, OrganizationSecret) and row.archived_at is not None


def created_at(row: HousekeepingResource) -> datetime:
    """When the resource came to be; for a member, when they joined."""
    return row.joined_at if isinstance(row, OrganizationMember) else row.created_at


def published(row: HousekeepingResource) -> bool:
    """Whether the resource is an agent or a workflow that now has a published version."""
    return isinstance(row, Agent | Workflow) and row.current_version_id is not None


async def live_bots(db: AsyncSession, *, organization_id: UUID) -> list[ChannelBot]:
    """The organization's channel bots that are switched on."""
    rows = await db.execute(
        select(ChannelBot).where(
            ChannelBot.organization_id == organization_id, ChannelBot.is_active.is_(True)
        )
    )
    return list(rows.scalars().all())


async def bot_chats_since(
    db: AsyncSession, *, organization_id: UUID, bot_ids: Sequence[UUID], since: datetime
) -> dict[UUID, int]:
    """Per bot, how many of its chats had a message since `since`."""
    rows = await db.execute(
        select(ChannelSession.bot_id, func.count())
        .join(ChannelBot, ChannelBot.id == ChannelSession.bot_id)
        .where(
            ChannelBot.organization_id == organization_id,
            ChannelSession.bot_id.in_(list(bot_ids)),
            ChannelSession.last_message_at >= since,
        )
        .group_by(ChannelSession.bot_id)
    )
    return dict(rows.all())


async def bound_agents(
    db: AsyncSession, *, organization_id: UUID, bot_ids: Sequence[UUID]
) -> dict[UUID, Agent]:
    """The live agent each of these bots answers as, where one is bound."""
    if not bot_ids:
        return {}
    rows = await db.execute(
        select(AgentExposure.channel_bot_id, Agent)
        .join(Agent, Agent.id == AgentExposure.agent_id)
        .where(
            Agent.organization_id == organization_id,
            AgentExposure.channel_bot_id.in_(list(bot_ids)),
            Agent.status != AgentStatus.ARCHIVED.value,
        )
    )
    return dict(rows.all())


def resource_name(row: HousekeepingResource) -> str:
    """What the console calls one flagged resource; an unnamed routine has no name."""
    if isinstance(row, Watch):
        return row.title
    if isinstance(row, McpConnection):
        return row.label or row.name
    if isinstance(row, ModelProfile):
        return row.label
    if isinstance(row, OrganizationMember):
        return row.user.full_name or row.user.email
    return row.name or ""


def resource_owner(row: HousekeepingResource) -> UUID | None:
    """The person a flagged resource belongs to; none for a bot, a model or a skill fork."""
    if isinstance(row, AgentTrigger | McpConnection):
        return row.created_by_user_id
    if isinstance(row, Watch | ApiKey | OrganizationMember):
        return row.user_id
    if isinstance(row, Agent | Workflow | KnowledgeBase | Skill | EvalSuite | OrganizationSecret):
        return row.owner_user_id
    return None


async def source_types(
    db: AsyncSession, *, organization_id: UUID, knowledge_base_ids: Sequence[UUID]
) -> dict[UUID, list[str]]:
    """The connectors each knowledge base syncs from, earliest source first, each once."""
    if not knowledge_base_ids:
        return {}
    result = await db.execute(
        select(SyncSource.knowledge_base_id, SyncSource.connector_type)
        .where(
            SyncSource.organization_id == organization_id,
            SyncSource.knowledge_base_id.in_(knowledge_base_ids),
        )
        .order_by(SyncSource.created_at, SyncSource.id)
    )
    connectors: dict[UUID, list[str]] = {}
    for kb_id, connector in result.all():
        if kb_id is not None and connector not in connectors.setdefault(kb_id, []):
            connectors[kb_id].append(connector)
    return connectors


def resource_parent(row: HousekeepingResource) -> UUID | None:
    """The resource a routine, a watch, an eval suite or a skill fork belongs to."""
    if isinstance(row, AgentTrigger | Watch | EvalSuite):
        return row.agent_id
    if isinstance(row, SkillFork):
        return row.skill_id
    return None


async def spend_since(
    db: AsyncSession,
    *,
    organization_id: UUID,
    resource_type: str,
    resource_id: UUID,
    since: datetime,
) -> Decimal:
    """What the agent runs of one agent, routine or watch have cost since `since`."""
    statement = select(func.coalesce(func.sum(AgentRun.cost_usd), 0)).where(
        AgentRun.organization_id == organization_id,
        _runs_of(resource_type, resource_id),
        AgentRun.started_at >= since,
    )
    return Decimal((await db.execute(statement)).scalar_one())


def _runs_of(resource_type: str, resource_id: UUID) -> ColumnElement[bool]:
    if resource_type == "agent":
        return AgentRun.agent_id == resource_id
    if resource_type == "routine":
        return AgentRun.trigger_id == resource_id
    return and_(AgentRun.routine_kind == "watch", AgentRun.routine_origin_id == resource_id)


async def fires_since(
    db: AsyncSession,
    *,
    organization_id: UUID,
    resource_type: str,
    resource_id: UUID,
    since: datetime,
) -> int:
    """How many times a routine or watch started a run of its own since `since`."""
    count = await db.scalar(
        select(func.count()).where(
            AgentRun.organization_id == organization_id,
            _runs_of(resource_type, resource_id),
            AgentRun.parent_run_id.is_(None),
            AgentRun.started_at >= since,
        )
    )
    return count or 0


@dataclass(frozen=True)
class LiveWorkflow:
    """A published workflow: when it was first published, and how long its runs are kept."""

    first_published: datetime
    retention_days: int | None
    keeps_succeeded_runs: bool
    retention_changed: datetime | None

    def keeps_runs_for(self, days: int) -> bool:
        """Whether no run that ended in the last `days` days can have been removed.

        Retention keeps the cost of a removed run but not a free one, so a free
        run it removed leaves no trace.
        """
        return self.keeps_succeeded_runs and (
            self.retention_days is None or self.retention_days >= days
        )


def _retention_changed() -> ScalarSelect[datetime]:
    """When the workflow's run retention last changed, by its settings' audit entries.

    Retention set short and then lengthened leaves no trace of the free runs it
    removed meanwhile, so no history before this moment proves anything.
    """
    return (
        select(func.max(AppAdminAuditLog.created_at))
        .where(
            AppAdminAuditLog.organization_id == Workflow.organization_id,
            AppAdminAuditLog.action == "workflow.settings_updated",
            AppAdminAuditLog.target_type == "workflow",
            AppAdminAuditLog.target_id == cast(Workflow.id, String),
            AppAdminAuditLog.details["fields"].has_any(
                array(["run_retention_days", "keep_succeeded_runs"], type_=Text)
            ),
        )
        .scalar_subquery()
    )


async def live_workflows(db: AsyncSession, *, organization_id: UUID) -> dict[UUID, LiveWorkflow]:
    """The organization's published workflows, by id."""
    first_published = (
        select(func.min(WorkflowVersion.created_at))
        .where(WorkflowVersion.workflow_id == Workflow.id)
        .scalar_subquery()
    )
    rows = await db.execute(
        select(
            Workflow.id,
            first_published,
            Workflow.settings["run_retention_days"].as_integer(),
            Workflow.settings["keep_succeeded_runs"].as_boolean(),
            _retention_changed(),
        ).where(
            Workflow.organization_id == organization_id,
            Workflow.status == WorkflowStatus.PUBLISHED.value,
            Workflow.current_version_id.is_not(None),
        )
    )
    return {
        workflow_id: LiveWorkflow(
            first_published=published,
            retention_days=days,
            keeps_succeeded_runs=keeps is not False,
            retention_changed=changed,
        )
        for workflow_id, published, days, keeps, changed in rows.all()
    }


async def last_workflow_runs(
    db: AsyncSession, *, organization_id: UUID, workflow_ids: Sequence[UUID]
) -> dict[UUID, datetime]:
    """When each workflow last started a run on record, or one retention kept the cost of.

    An editor's test run is not a use and is left out; a removed run's mode is not
    kept, so a test run retention kept the cost of still counts. A workflow with
    neither is absent.
    """
    if not workflow_ids:
        return {}
    ids = list(workflow_ids)
    starts = union_all(
        select(WorkflowRun.workflow_id, WorkflowRun.started_at.label("at")).where(
            WorkflowRun.organization_id == organization_id,
            WorkflowRun.workflow_id.in_(ids),
            WorkflowRun.mode != WorkflowRunMode.TEST.value,
            WorkflowRun.started_at.is_not(None),
        ),
        select(WorkflowRetainedSpend.workflow_id, WorkflowRetainedSpend.admitted_at).where(
            WorkflowRetainedSpend.organization_id == organization_id,
            WorkflowRetainedSpend.workflow_id.in_(ids),
        ),
    ).subquery()
    rows = await db.execute(
        select(starts.c.workflow_id, func.max(starts.c.at)).group_by(starts.c.workflow_id)
    )
    return dict(rows.all())


async def unpublished_workflow_drafts(
    db: AsyncSession, *, organization_id: UUID, cutoff: datetime
) -> list[tuple[UUID, datetime]]:
    """Workflows never published and never run, test runs included, created at or before
    `cutoff`.

    One whose settings let retention remove runs, or did after `cutoff`, is left
    out: a removed free test run leaves no trace, so whether it ever ran is not known.
    """
    retention_changed = _retention_changed()
    rows = await db.execute(
        select(Workflow.id, Workflow.created_at).where(
            Workflow.organization_id == organization_id,
            Workflow.status == WorkflowStatus.DRAFT.value,
            Workflow.current_version_id.is_(None),
            Workflow.created_at <= cutoff,
            or_(retention_changed.is_(None), retention_changed <= cutoff),
            Workflow.settings["run_retention_days"].as_integer().is_(None),
            func.coalesce(Workflow.settings["keep_succeeded_runs"].as_boolean(), true()),
            ~exists().where(WorkflowVersion.workflow_id == Workflow.id),
            ~exists().where(WorkflowRun.workflow_id == Workflow.id),
            ~exists().where(WorkflowRetainedSpend.workflow_id == Workflow.id),
        )
    )
    return [(row[0], row[1]) for row in rows.all()]


@dataclass(frozen=True)
class WorkflowActivity:
    """A workflow's runs since a moment, test runs left out, and what started its last one."""

    runs: int
    last_trigger: str | None


async def workflow_activity(
    db: AsyncSession, *, organization_id: UUID, workflow_id: UUID, since: datetime
) -> WorkflowActivity:
    """Runs on record since `since` plus those retention kept the cost of, and the
    trigger of the newest run still on record."""
    live = (
        select(func.count())
        .where(
            WorkflowRun.organization_id == organization_id,
            WorkflowRun.workflow_id == workflow_id,
            WorkflowRun.mode != WorkflowRunMode.TEST.value,
            WorkflowRun.created_at >= since,
        )
        .scalar_subquery()
    )
    retained = (
        select(func.count())
        .where(
            WorkflowRetainedSpend.organization_id == organization_id,
            WorkflowRetainedSpend.workflow_id == workflow_id,
            WorkflowRetainedSpend.admitted_at >= since,
        )
        .scalar_subquery()
    )
    last_trigger = (
        select(WorkflowRun.triggered_by)
        .where(
            WorkflowRun.organization_id == organization_id,
            WorkflowRun.workflow_id == workflow_id,
            WorkflowRun.mode != WorkflowRunMode.TEST.value,
        )
        .order_by(WorkflowRun.created_at.desc(), WorkflowRun.id.desc())
        .limit(1)
        .scalar_subquery()
    )
    runs, trigger = (await db.execute(select(live + retained, last_trigger))).one()
    return WorkflowActivity(runs=runs, last_trigger=trigger)


async def served_graph(
    db: AsyncSession, *, organization_id: UUID, workflow_id: UUID
) -> dict[str, object] | None:
    """The graph of the version a workflow serves; none for a workflow never published."""
    return await db.scalar(
        select(WorkflowVersion.graph)
        .join(Workflow, Workflow.current_version_id == WorkflowVersion.id)
        .where(Workflow.organization_id == organization_id, Workflow.id == workflow_id)
    )


async def virtual_tables(
    db: AsyncSession, *, organization_id: UUID, table_ids: Sequence[UUID]
) -> list[VirtualTable]:
    """These virtual tables of the organization, by name."""
    if not table_ids:
        return []
    rows = await db.execute(
        select(VirtualTable)
        .where(
            VirtualTable.organization_id == organization_id,
            VirtualTable.id.in_(list(table_ids)),
        )
        .order_by(VirtualTable.name)
    )
    return list(rows.scalars().all())


async def routines_of_agent(
    db: AsyncSession, *, organization_id: UUID, agent_id: UUID
) -> list[AgentTrigger]:
    """The agent's routines that are not archived, which stop with it."""
    result = await db.execute(
        select(AgentTrigger)
        .where(
            AgentTrigger.organization_id == organization_id,
            AgentTrigger.agent_id == agent_id,
            AgentTrigger.archived_at.is_(None),
        )
        .order_by(AgentTrigger.created_at)
    )
    return list(result.scalars().all())


async def open_findings(
    db: AsyncSession,
    *,
    organization_id: UUID,
    resource_type: str | None = None,
    resource_id: UUID | None = None,
    rule: str | None = None,
) -> list[HousekeepingFinding]:
    """Open findings of an organization, oldest first, optionally narrowed."""
    statement = select(HousekeepingFinding).where(
        HousekeepingFinding.organization_id == organization_id,
        HousekeepingFinding.closed_at.is_(None),
    )
    if resource_type is not None:
        statement = statement.where(HousekeepingFinding.resource_type == resource_type)
    if resource_id is not None:
        statement = statement.where(HousekeepingFinding.resource_id == resource_id)
    if rule is not None:
        statement = statement.where(HousekeepingFinding.rule == rule)
    result = await db.execute(
        statement.order_by(HousekeepingFinding.first_seen_at, HousekeepingFinding.id)
    )
    return list(result.scalars().all())


async def findings_open_since(
    db: AsyncSession, *, organization_id: UUID, since: datetime
) -> list[HousekeepingFinding]:
    """Findings of an organization still open at `since` or raised after it."""
    result = await db.execute(
        select(HousekeepingFinding).where(
            HousekeepingFinding.organization_id == organization_id,
            or_(HousekeepingFinding.closed_at.is_(None), HousekeepingFinding.closed_at >= since),
        )
    )
    return list(result.scalars().all())


async def get_open_finding(
    db: AsyncSession, finding_id: UUID, *, organization_id: UUID
) -> HousekeepingFinding | None:
    result = await db.execute(
        select(HousekeepingFinding).where(
            HousekeepingFinding.id == finding_id,
            HousekeepingFinding.organization_id == organization_id,
            HousekeepingFinding.closed_at.is_(None),
        )
    )
    return result.scalar_one_or_none()


async def add_finding(
    db: AsyncSession,
    *,
    organization_id: UUID,
    resource_type: str,
    resource_id: UUID,
    rule: str,
    reason_key: str,
    params: dict[str, JsonValue],
    estimated_monthly_usd: Decimal | None,
    owner_user_id: UUID | None,
    evidence_as_of: datetime,
    now: datetime,
) -> HousekeepingFinding:
    finding = HousekeepingFinding(
        organization_id=organization_id,
        resource_type=resource_type,
        resource_id=resource_id,
        rule=rule,
        reason_key=reason_key,
        params=params,
        estimated_monthly_usd=estimated_monthly_usd,
        owner_user_id=owner_user_id,
        evidence_as_of=evidence_as_of,
        first_seen_at=now,
        computed_at=now,
    )
    db.add(finding)
    await db.flush()
    await db.refresh(finding)
    return finding


async def update_finding(
    db: AsyncSession, *, finding: HousekeepingFinding, update_data: dict[str, object]
) -> HousekeepingFinding:
    for field, value in update_data.items():
        setattr(finding, field, value)
    await db.flush()
    await db.refresh(finding)
    return finding


async def closed_by_keep(
    db: AsyncSession, *, keep: HousekeepingKeep
) -> tuple[list[HousekeepingFinding], list[HousekeepingPlannedAction]]:
    """The findings and planned pauses a keep closed: those of its resource closed at the
    instant it was recorded, which is when recording it closes them."""
    findings = await db.execute(
        select(HousekeepingFinding).where(
            HousekeepingFinding.organization_id == keep.organization_id,
            HousekeepingFinding.resource_type == keep.resource_type,
            HousekeepingFinding.resource_id == keep.resource_id,
            HousekeepingFinding.closed_at == keep.created_at,
        )
    )
    actions = await db.execute(
        select(HousekeepingPlannedAction).where(
            HousekeepingPlannedAction.organization_id == keep.organization_id,
            HousekeepingPlannedAction.resource_type == keep.resource_type,
            HousekeepingPlannedAction.resource_id == keep.resource_id,
            HousekeepingPlannedAction.closed_reason == "kept",
            HousekeepingPlannedAction.closed_at == keep.created_at,
        )
    )
    return list(findings.scalars().all()), list(actions.scalars().all())


async def kept_planned_actions(
    db: AsyncSession, *, organization_id: UUID, resource_ids: Sequence[UUID], due_after: datetime
) -> list[HousekeepingPlannedAction]:
    """The planned pauses a keep called off on any of these resources, still due later."""
    result = await db.execute(
        select(HousekeepingPlannedAction).where(
            HousekeepingPlannedAction.organization_id == organization_id,
            HousekeepingPlannedAction.resource_id.in_(resource_ids),
            HousekeepingPlannedAction.closed_reason == "kept",
            HousekeepingPlannedAction.due_at > due_after,
        )
    )
    return list(result.scalars().all())


async def open_planned_actions(
    db: AsyncSession,
    *,
    organization_id: UUID,
    resource_type: str | None = None,
) -> list[HousekeepingPlannedAction]:
    """The organization's planned pauses still pending or still in effect, oldest first."""
    statement = select(HousekeepingPlannedAction).where(
        HousekeepingPlannedAction.organization_id == organization_id,
        HousekeepingPlannedAction.closed_at.is_(None),
    )
    if resource_type is not None:
        statement = statement.where(HousekeepingPlannedAction.resource_type == resource_type)
    result = await db.execute(
        statement.order_by(HousekeepingPlannedAction.warned_at, HousekeepingPlannedAction.id)
    )
    return list(result.scalars().all())


async def add_planned_action(
    db: AsyncSession,
    *,
    organization_id: UUID,
    resource_type: str,
    resource_id: UUID,
    rule: str,
    params: dict[str, JsonValue],
    warned_at: datetime,
    due_at: datetime,
) -> HousekeepingPlannedAction:
    action = HousekeepingPlannedAction(
        organization_id=organization_id,
        resource_type=resource_type,
        resource_id=resource_id,
        rule=rule,
        params=params,
        warned_at=warned_at,
        due_at=due_at,
    )
    db.add(action)
    await db.flush()
    await db.refresh(action)
    return action


async def update_planned_action(
    db: AsyncSession, *, action: HousekeepingPlannedAction, update_data: dict[str, object]
) -> HousekeepingPlannedAction:
    for field, value in update_data.items():
        setattr(action, field, value)
    await db.flush()
    await db.refresh(action)
    return action


async def resumed_since(
    db: AsyncSession, *, organization_id: UUID, since: datetime
) -> list[HousekeepingPlannedAction]:
    """Pauses somebody switched back on after `since`, the latest last."""
    result = await db.execute(
        select(HousekeepingPlannedAction)
        .where(
            HousekeepingPlannedAction.organization_id == organization_id,
            HousekeepingPlannedAction.closed_reason == "resumed",
            HousekeepingPlannedAction.closed_at > since,
        )
        .order_by(HousekeepingPlannedAction.closed_at)
    )
    return list(result.scalars().all())


async def sources_of_bases(
    db: AsyncSession, *, organization_id: UUID, knowledge_base_ids: Sequence[UUID]
) -> list[SyncSource]:
    """Every sync source of these knowledge bases, oldest first."""
    if not knowledge_base_ids:
        return []
    result = await db.execute(
        select(SyncSource)
        .where(
            SyncSource.organization_id == organization_id,
            SyncSource.knowledge_base_id.in_(list(knowledge_base_ids)),
        )
        .order_by(SyncSource.created_at, SyncSource.id)
    )
    return list(result.scalars().all())


def _active_keep(now: datetime) -> ColumnElement[bool]:
    return and_(
        HousekeepingKeep.revoked_at.is_(None),
        or_(HousekeepingKeep.expires_at.is_(None), HousekeepingKeep.expires_at > now),
    )


async def active_keeps(
    db: AsyncSession, *, organization_id: UUID, now: datetime, resource_type: str | None = None
) -> list[HousekeepingKeep]:
    statement = select(HousekeepingKeep).where(
        HousekeepingKeep.organization_id == organization_id, _active_keep(now)
    )
    if resource_type is not None:
        statement = statement.where(HousekeepingKeep.resource_type == resource_type)
    result = await db.execute(statement)
    return list(result.scalars().all())


async def lapsed_keeps(
    db: AsyncSession, *, organization_id: UUID, now: datetime, unrecorded_by: str
) -> list[HousekeepingKeep]:
    """The organization's unwithdrawn keeps whose time ran out, less those with an
    `unrecorded_by` audit entry naming them already."""
    result = await db.execute(
        select(HousekeepingKeep)
        .where(
            HousekeepingKeep.organization_id == organization_id,
            HousekeepingKeep.revoked_at.is_(None),
            HousekeepingKeep.expires_at <= now,
            ~exists().where(
                AppAdminAuditLog.organization_id == organization_id,
                AppAdminAuditLog.action == unrecorded_by,
                AppAdminAuditLog.details["keep_id"].astext == cast(HousekeepingKeep.id, String),
            ),
        )
        .order_by(HousekeepingKeep.expires_at, HousekeepingKeep.id)
    )
    return list(result.scalars().all())


async def unrevoked_keep(
    db: AsyncSession, *, organization_id: UUID, resource_type: str, resource_id: UUID
) -> HousekeepingKeep | None:
    """The keep holding the resource's slot, expired or not, locked for a change."""
    result = await db.execute(
        select(HousekeepingKeep)
        .where(
            HousekeepingKeep.organization_id == organization_id,
            HousekeepingKeep.resource_type == resource_type,
            HousekeepingKeep.resource_id == resource_id,
            HousekeepingKeep.revoked_at.is_(None),
        )
        .with_for_update()
    )
    return result.scalar_one_or_none()


async def get_keep(
    db: AsyncSession, keep_id: UUID, *, organization_id: UUID
) -> HousekeepingKeep | None:
    result = await db.execute(
        select(HousekeepingKeep)
        .where(HousekeepingKeep.id == keep_id, HousekeepingKeep.organization_id == organization_id)
        .with_for_update()
    )
    return result.scalar_one_or_none()


async def create_keep(
    db: AsyncSession,
    *,
    organization_id: UUID,
    resource_type: str,
    resource_id: UUID,
    decided_by_user_id: UUID,
    reason: str,
    note: str | None,
    expires_at: datetime | None,
) -> HousekeepingKeep:
    keep = HousekeepingKeep(
        organization_id=organization_id,
        resource_type=resource_type,
        resource_id=resource_id,
        decided_by_user_id=decided_by_user_id,
        reason=reason,
        note=note,
        expires_at=expires_at,
    )
    db.add(keep)
    await db.flush()
    await db.refresh(keep)
    return keep


async def revoke_keep(
    db: AsyncSession, *, keep: HousekeepingKeep, revoked_by_user_id: UUID | None, now: datetime
) -> HousekeepingKeep:
    keep.revoked_at = now
    keep.revoked_by_user_id = revoked_by_user_id
    await db.flush()
    await db.refresh(keep)
    return keep


async def snoozes(
    db: AsyncSession, *, user_id: UUID, finding_ids: Sequence[UUID], now: datetime
) -> dict[UUID, datetime]:
    """Until when this person snoozed each of these findings, for those still snoozed."""
    if not finding_ids:
        return {}
    result = await db.execute(
        select(HousekeepingSnooze.finding_id, HousekeepingSnooze.until).where(
            HousekeepingSnooze.user_id == user_id,
            HousekeepingSnooze.finding_id.in_(finding_ids),
            HousekeepingSnooze.until > now,
        )
    )
    return {row[0]: row[1] for row in result.all()}


async def set_snooze(
    db: AsyncSession, *, user_id: UUID, finding_id: UUID, organization_id: UUID, until: datetime
) -> HousekeepingSnooze:
    await db.execute(
        insert(HousekeepingSnooze)
        .values(
            user_id=user_id, finding_id=finding_id, organization_id=organization_id, until=until
        )
        .on_conflict_do_update(
            index_elements=[HousekeepingSnooze.user_id, HousekeepingSnooze.finding_id],
            set_={"until": until},
        )
    )
    result = await db.execute(
        select(HousekeepingSnooze)
        .where(HousekeepingSnooze.user_id == user_id, HousekeepingSnooze.finding_id == finding_id)
        .execution_options(populate_existing=True)
    )
    return result.scalar_one()


async def delete_snooze(db: AsyncSession, *, user_id: UUID, finding_id: UUID) -> bool:
    result = await db.execute(
        delete(HousekeepingSnooze).where(
            HousekeepingSnooze.user_id == user_id, HousekeepingSnooze.finding_id == finding_id
        )
    )
    await db.flush()
    return bool(getattr(result, "rowcount", 0))


async def mutes(db: AsyncSession, *, user_id: UUID, organization_id: UUID) -> set[tuple[str, UUID]]:
    """The resources this person chose never to be reminded about in the organization."""
    result = await db.execute(
        select(HousekeepingMute.resource_type, HousekeepingMute.resource_id).where(
            HousekeepingMute.user_id == user_id,
            HousekeepingMute.organization_id == organization_id,
        )
    )
    return {(row[0], row[1]) for row in result.all()}


async def mutes_of_type(
    db: AsyncSession, *, user_id: UUID, organization_id: UUID, resource_type: str | None
) -> list[HousekeepingMute]:
    """One person's mutes on one type of resource, or on every type, the latest first."""
    statement = select(HousekeepingMute).where(
        HousekeepingMute.user_id == user_id,
        HousekeepingMute.organization_id == organization_id,
    )
    if resource_type is not None:
        statement = statement.where(HousekeepingMute.resource_type == resource_type)
    result = await db.execute(
        statement.order_by(HousekeepingMute.created_at.desc(), HousekeepingMute.resource_id)
    )
    return list(result.scalars().all())


async def set_mute(
    db: AsyncSession,
    *,
    user_id: UUID,
    organization_id: UUID,
    resource_type: str,
    resource_id: UUID,
) -> bool:
    """Record the mute; whether it was not there already."""
    added = await db.execute(
        insert(HousekeepingMute)
        .values(
            user_id=user_id,
            organization_id=organization_id,
            resource_type=resource_type,
            resource_id=resource_id,
        )
        .on_conflict_do_nothing(
            index_elements=[
                HousekeepingMute.user_id,
                HousekeepingMute.organization_id,
                HousekeepingMute.resource_type,
                HousekeepingMute.resource_id,
            ]
        )
        .returning(HousekeepingMute.resource_id)
    )
    await db.flush()
    return added.scalar_one_or_none() is not None


async def delete_mute(
    db: AsyncSession, *, user_id: UUID, organization_id: UUID, resource_type: str, resource_id: UUID
) -> bool:
    """Remove the mute; whether there was one."""
    removed = await db.execute(
        delete(HousekeepingMute)
        .where(
            HousekeepingMute.user_id == user_id,
            HousekeepingMute.organization_id == organization_id,
            HousekeepingMute.resource_type == resource_type,
            HousekeepingMute.resource_id == resource_id,
        )
        .returning(HousekeepingMute.resource_id)
    )
    await db.flush()
    return removed.scalar_one_or_none() is not None


async def record_read_days(db: AsyncSession, *, organization_id: UUID) -> None:
    """Add the day of each routine's, watch's and knowledge base's latest use, once per day."""
    day = func.date(func.timezone("UTC", ResourceLastUse.last_used_at))
    await db.execute(
        insert(HousekeepingReadDay)
        .from_select(
            ["resource_type", "resource_id", "day", "organization_id"],
            select(
                ResourceLastUse.resource_type,
                ResourceLastUse.resource_id,
                day,
                ResourceLastUse.organization_id,
            ).where(
                ResourceLastUse.organization_id == organization_id,
                ResourceLastUse.resource_type.in_(READ_DAY_TYPES),
                ResourceLastUse.last_used_at.is_not(None),
            ),
        )
        .on_conflict_do_nothing()
    )


async def prune_read_days(db: AsyncSession, *, organization_id: UUID, before: date) -> None:
    """Drop read days older than `before`, and those of a resource that is gone."""
    await db.execute(
        delete(HousekeepingReadDay).where(
            HousekeepingReadDay.organization_id == organization_id,
            or_(
                HousekeepingReadDay.day < before,
                and_(
                    HousekeepingReadDay.resource_type == "routine",
                    ~exists().where(AgentTrigger.id == HousekeepingReadDay.resource_id),
                ),
                and_(
                    HousekeepingReadDay.resource_type == "watch",
                    ~exists().where(Watch.id == HousekeepingReadDay.resource_id),
                ),
                and_(
                    HousekeepingReadDay.resource_type == "knowledge_base",
                    ~exists().where(KnowledgeBase.id == HousekeepingReadDay.resource_id),
                ),
            ),
        )
    )


async def read_days_started(db: AsyncSession) -> datetime | None:
    """When this deployment began recording read days; none older is known."""
    return await db.scalar(
        select(UsageAggregation.aggregated_through).where(
            UsageAggregation.name == READ_DAYS_STARTED
        )
    )


async def read_day_counts(
    db: AsyncSession, *, organization_id: UUID, resource_type: str, since: date
) -> dict[UUID, int]:
    """How many days since `since` each routine's or watch's output was read, or each base searched."""
    rows = await db.execute(
        select(HousekeepingReadDay.resource_id, func.count())
        .where(
            HousekeepingReadDay.organization_id == organization_id,
            HousekeepingReadDay.resource_type == resource_type,
            HousekeepingReadDay.day >= since,
        )
        .group_by(HousekeepingReadDay.resource_id)
    )
    return dict(rows.all())


@dataclass(frozen=True)
class LiveRoutine:
    """A routine or watch that is not archived, as the routine rules read it."""

    resource_type: str
    resource_id: UUID
    agent_id: UUID | None
    owner_user_id: UUID | None
    is_active: bool
    paused_at: datetime | None
    scheduled: bool
    """Fires on a clock rather than on an event; only these have a cadence to lower."""
    interval_seconds: int | None
    created_at: datetime


async def live_routines(db: AsyncSession, *, organization_id: UUID) -> list[LiveRoutine]:
    """Every repeating routine and watch of the organization that is not archived."""
    triggers = await db.execute(
        select(
            AgentTrigger.id,
            AgentTrigger.agent_id,
            AgentTrigger.is_active,
            AgentTrigger.paused_at,
            AgentTrigger.trigger_type,
            AgentTrigger.schedule_kind,
            AgentTrigger.interval_seconds,
            AgentTrigger.created_at,
        ).where(
            AgentTrigger.organization_id == organization_id,
            AgentTrigger.archived_at.is_(None),
            AgentTrigger.one_shot.is_not(True),
        )
    )
    watches = await db.execute(
        select(
            Watch.id,
            Watch.agent_id,
            Watch.user_id,
            Watch.is_active,
            Watch.paused_at,
            Watch.created_at,
        ).where(Watch.organization_id == organization_id, Watch.archived_at.is_(None))
    )
    return [
        LiveRoutine(
            resource_type="routine",
            resource_id=trigger_id,
            agent_id=agent_id,
            owner_user_id=None,
            is_active=is_active,
            paused_at=paused_at,
            scheduled=trigger_type == TriggerType.SCHEDULE.value,
            interval_seconds=interval_seconds
            if schedule_kind == ScheduleKind.INTERVAL.value
            else None,
            created_at=created_at,
        )
        for (
            trigger_id,
            agent_id,
            is_active,
            paused_at,
            trigger_type,
            schedule_kind,
            interval_seconds,
            created_at,
        ) in triggers
    ] + [
        LiveRoutine(
            resource_type="watch",
            resource_id=watch_id,
            agent_id=agent_id,
            owner_user_id=user_id,
            is_active=is_active,
            paused_at=paused_at,
            scheduled=False,
            interval_seconds=None,
            created_at=created_at,
        )
        for watch_id, agent_id, user_id, is_active, paused_at, created_at in watches
    ]


@dataclass(frozen=True)
class RoutineFires:
    """What one routine's top-level runs did over a window."""

    fires: int
    unread: int
    """Runs that ended after the routine's output was last read, or all of them when never read."""
    cost_usd: Decimal


async def routine_fires_since(
    db: AsyncSession, *, organization_id: UUID, since: datetime
) -> dict[UUID, RoutineFires]:
    """Fires, unread fires and cost of each routine since `since`."""
    last_read = (
        select(ResourceLastUse.last_used_at)
        .where(
            ResourceLastUse.organization_id == organization_id,
            ResourceLastUse.resource_type == "routine",
            ResourceLastUse.resource_id == AgentRun.trigger_id,
        )
        .scalar_subquery()
    )
    unread = or_(last_read.is_(None), AgentRun.ended_at > last_read)
    rows = await db.execute(
        select(
            AgentRun.trigger_id,
            func.count(),
            func.count().filter(unread),
            func.coalesce(func.sum(AgentRun.cost_usd), 0),
        )
        .where(
            AgentRun.organization_id == organization_id,
            AgentRun.trigger_id.is_not(None),
            AgentRun.parent_run_id.is_(None),
            AgentRun.started_at >= since,
        )
        .group_by(AgentRun.trigger_id)
    )
    return {
        trigger_id: RoutineFires(fires=fires, unread=unread_count, cost_usd=Decimal(cost))
        for trigger_id, fires, unread_count, cost in rows
        if trigger_id is not None
    }


async def latest_answers(
    db: AsyncSession, *, organization_id: UUID, count: int
) -> dict[UUID, list[tuple[datetime, str | None]]]:
    """The last `count` completed top-level runs of each routine, newest first.

    Each is its start time and answer fingerprint, which is null for a run made
    before fingerprints were recorded.
    """
    rank = (
        func.row_number()
        .over(partition_by=AgentRun.trigger_id, order_by=AgentRun.started_at.desc())
        .label("rank")
    )
    ranked = (
        select(AgentRun.trigger_id, AgentRun.started_at, AgentRun.answer_fingerprint, rank)
        .where(
            AgentRun.organization_id == organization_id,
            AgentRun.trigger_id.is_not(None),
            AgentRun.parent_run_id.is_(None),
            AgentRun.status == RunStatus.COMPLETED.value,
            AgentRun.started_at.is_not(None),
        )
        .subquery()
    )
    rows = await db.execute(
        select(ranked.c.trigger_id, ranked.c.started_at, ranked.c.answer_fingerprint)
        .where(ranked.c.rank <= count)
        .order_by(ranked.c.trigger_id, ranked.c.started_at.desc())
    )
    answers: dict[UUID, list[tuple[datetime, str | None]]] = {}
    for trigger_id, started_at, fingerprint in rows:
        answers.setdefault(trigger_id, []).append((started_at, fingerprint))
    return answers


@dataclass(frozen=True)
class ScheduledSource:
    """An active connector source that syncs a knowledge base on a schedule."""

    source_id: UUID
    name: str
    schedule_minutes: int


@dataclass(frozen=True)
class SyncedBase:
    """A knowledge base that is not archived and has at least one scheduled source."""

    knowledge_base_id: UUID
    owner_user_id: UUID | None
    """Set for a personal base only."""
    is_default: bool
    created_at: datetime
    sources: tuple[ScheduledSource, ...]


async def synced_knowledge_bases(db: AsyncSession, *, organization_id: UUID) -> list[SyncedBase]:
    """The organization's live knowledge bases with their active scheduled sources."""
    rows = await db.execute(
        select(
            KnowledgeBase.id,
            KnowledgeBase.scope,
            KnowledgeBase.owner_user_id,
            KnowledgeBase.is_default,
            KnowledgeBase.created_at,
            SyncSource.id,
            SyncSource.name,
            SyncSource.schedule_minutes,
        )
        .join(SyncSource, SyncSource.knowledge_base_id == KnowledgeBase.id)
        .where(
            KnowledgeBase.organization_id == organization_id,
            KnowledgeBase.archived_at.is_(None),
            SyncSource.organization_id == organization_id,
            SyncSource.is_active.is_(True),
            SyncSource.schedule_minutes.is_not(None),
        )
        .order_by(KnowledgeBase.id, SyncSource.created_at, SyncSource.id)
    )
    scheduled = [
        (row[0], row[1], row[2], row[3], row[4], ScheduledSource(row[5], row[6], row[7]))
        for row in rows.all()
        if row[7] is not None
    ]
    bases: dict[UUID, SyncedBase] = {}
    for kb_id, scope, owner, is_default, created_at, source in scheduled:
        base = bases.get(kb_id) or SyncedBase(
            knowledge_base_id=kb_id,
            owner_user_id=owner if scope == KBScope.PERSONAL.value else None,
            is_default=is_default,
            created_at=created_at,
            sources=(),
        )
        bases[kb_id] = replace(base, sources=(*base.sources, source))
    return list(bases.values())


@dataclass(frozen=True)
class SyncRun:
    """One finished scheduled sync of a source."""

    started_at: datetime
    done: bool
    """Ended without an error."""
    changed: bool
    """Ingested, updated, removed or failed at least one file."""


async def scheduled_syncs_since(
    db: AsyncSession,
    *,
    organization_id: UUID,
    sources: Sequence[tuple[UUID, UUID]],
    since: datetime,
) -> dict[UUID, list[SyncRun]]:
    """The finished syncs the schedule started since `since`, per source, oldest first.

    `sources` pairs each source with the knowledge base it syncs into now: a run
    from before the source was moved to that base synced another one.
    """
    if not sources:
        return {}
    rows = await db.execute(
        select(
            SyncLog.sync_source_id,
            SyncLog.started_at,
            SyncLog.status,
            SyncLog.ingested + SyncLog.updated + SyncLog.removed + SyncLog.failed,
        )
        .where(
            SyncLog.organization_id == organization_id,
            tuple_(SyncLog.sync_source_id, SyncLog.knowledge_base_id).in_(list(sources)),
            SyncLog.scheduled.is_(True),
            SyncLog.status.in_(("done", "error")),
            SyncLog.completed_at.is_not(None),
            SyncLog.started_at >= since,
        )
        .order_by(SyncLog.started_at)
    )
    runs: dict[UUID, list[SyncRun]] = {}
    for source_id, run in (
        (row[0], SyncRun(started_at=row[1], done=row[2] == "done", changed=row[3] > 0))
        for row in rows
        if row[0] is not None
    ):
        runs.setdefault(source_id, []).append(run)
    return runs


async def sync_spend_since(
    db: AsyncSession,
    *,
    organization_id: UUID,
    since: datetime,
    knowledge_base_id: UUID | None = None,
) -> dict[tuple[UUID, UUID | None], Decimal]:
    """Embedding spend linked to a sync since `since`, per knowledge base and source."""
    statement = (
        select(
            SyncLog.knowledge_base_id,
            SyncLog.sync_source_id,
            func.coalesce(func.sum(IngestionSpend.cost_usd), 0),
        )
        .join(SyncLog, SyncLog.id == IngestionSpend.sync_log_id)
        .where(
            IngestionSpend.organization_id == organization_id,
            IngestionSpend.created_at >= since,
            SyncLog.knowledge_base_id.is_not(None),
        )
        .group_by(SyncLog.knowledge_base_id, SyncLog.sync_source_id)
    )
    if knowledge_base_id is not None:
        statement = statement.where(SyncLog.knowledge_base_id == knowledge_base_id)
    rows = await db.execute(statement)
    return {
        (kb_id, source_id): Decimal(cost) for kb_id, source_id, cost in rows if kb_id is not None
    }


async def syncs_since(
    db: AsyncSession, *, organization_id: UUID, knowledge_base_id: UUID, since: datetime
) -> int:
    """How many syncs, by hand or on schedule, a knowledge base started since `since`."""
    count = await db.scalar(
        select(func.count()).where(
            SyncLog.organization_id == organization_id,
            SyncLog.knowledge_base_id == knowledge_base_id,
            SyncLog.started_at >= since,
        )
    )
    return count or 0


@dataclass(frozen=True)
class ScheduledChecks:
    """One scheduled eval suite's scheduled runs over a window that can be compared."""

    agent_id: UUID
    runs: int
    changed: int
    """Runs that followed a change to what the suite checks."""
    unchanged_run_ids: tuple[UUID, ...]


async def scheduled_checks_since(
    db: AsyncSession, *, organization_id: UUID, since: datetime
) -> dict[UUID, ScheduledChecks]:
    """Per running, scheduled suite: its scheduled runs since `since` that know whether
    they followed a change."""
    rows = await db.execute(
        select(
            EvalSuite.id,
            EvalSuite.agent_id,
            EvalSuiteResult.eval_run_id,
            EvalSuiteResult.after_change,
        )
        .join(EvalSuiteResult, EvalSuiteResult.suite_id == EvalSuite.id)
        .where(
            EvalSuite.organization_id == organization_id,
            EvalSuite.is_active.is_(True),
            EvalSuite.schedule_cron.is_not(None),
            EvalSuiteResult.organization_id == organization_id,
            EvalSuiteResult.trigger == EvalSuiteTrigger.SCHEDULE.value,
            EvalSuiteResult.eval_run_id.is_not(None),
            EvalSuiteResult.after_change.is_not(None),
            EvalSuiteResult.due_at >= since,
        )
    )
    found: dict[UUID, ScheduledChecks] = {}
    for suite_id, agent_id, run_id, after_change in rows:
        assert run_id is not None and after_change is not None, "both are filtered above"
        seen = found.get(
            suite_id, ScheduledChecks(agent_id=agent_id, runs=0, changed=0, unchanged_run_ids=())
        )
        found[suite_id] = replace(
            seen,
            runs=seen.runs + 1,
            changed=seen.changed + int(after_change),
            unchanged_run_ids=seen.unchanged_run_ids + (() if after_change else (run_id,)),
        )
    return found


async def eval_runs_cost(
    db: AsyncSession, *, organization_id: UUID, eval_run_ids: Sequence[UUID]
) -> Decimal:
    """What these eval runs spent: their answers and the judge runs that graded them."""
    cost, _ = await eval_runs_spend(db, organization_id=organization_id, eval_run_ids=eval_run_ids)
    return cost


async def eval_runs_spend(
    db: AsyncSession, *, organization_id: UUID, eval_run_ids: Sequence[UUID]
) -> tuple[Decimal, bool]:
    """`eval_runs_cost`, and whether retention removed the price of a judge run among them."""
    if not eval_run_ids:
        return Decimal(0), False
    answers = await db.scalar(
        select(func.coalesce(func.sum(EvalRunCase.cost_usd), 0)).where(
            EvalRunCase.organization_id == organization_id,
            EvalRunCase.eval_run_id.in_(list(eval_run_ids)),
        )
    )
    judged, short = await judge_costs(
        db,
        select(EvalRun.id).where(
            EvalRun.organization_id == organization_id, EvalRun.id.in_(list(eval_run_ids))
        ),
        organization_id=organization_id,
    )
    return Decimal(answers or 0) + judged, short


@dataclass(frozen=True)
class SuiteActivity:
    """What one eval suite ran over a window, for its Usage card."""

    run_ids: tuple[UUID, ...]
    scheduled: int
    after_change: int


async def suite_activity(
    db: AsyncSession, *, organization_id: UUID, suite_id: UUID, since: datetime
) -> SuiteActivity:
    """The runs the suite started since `since`."""
    rows = await db.execute(
        select(
            EvalSuiteResult.eval_run_id, EvalSuiteResult.trigger, EvalSuiteResult.after_change
        ).where(
            EvalSuiteResult.organization_id == organization_id,
            EvalSuiteResult.suite_id == suite_id,
            EvalSuiteResult.eval_run_id.is_not(None),
            EvalSuiteResult.due_at >= since,
        )
    )
    run_ids: list[UUID] = []
    scheduled = after_change = 0
    for run_id, trigger, changed in rows:
        assert run_id is not None, "filtered above"
        run_ids.append(run_id)
        if trigger == EvalSuiteTrigger.SCHEDULE.value:
            scheduled += 1
            after_change += int(bool(changed))
    return SuiteActivity(run_ids=tuple(run_ids), scheduled=scheduled, after_change=after_change)


PROFILE_CONFIG_TABLES: tuple[Table, ...] = tuple(
    ModelProfile.metadata.tables[model.__tablename__]
    for model in (
        Agent,
        AgentVersion,
        AgentExposure,
        AgentTrigger,
        Workflow,
        WorkflowVersion,
        KnowledgeBase,
        Dataset,
        EvalSuite,
        EvalRun,
        EvalRunArm,
        ImprovementRun,
        ImprovementIteration,
        SystemAgentProfile,
        Organization,
    )
)
"""The tables whose JSON settings can name a model profile, every JSON column of each read."""


def _org_column(table: Table) -> ColumnElement[UUID]:
    return table.c.id if table.name == Organization.__tablename__ else table.c.organization_id


def _profile_references(organization_id: UUID) -> ColumnElement[bool]:
    """Whether anything stored names `ModelProfile`, as a value at any depth or by foreign key.

    A foreign key to a profile is found wherever the schema declares one; a JSON
    value is found in the settings tables above and in another profile's fallbacks.
    None of these proves a profile was used, only that removing it could change what
    something runs on.
    """
    variables = func.jsonb_build_object("id", cast(ModelProfile.id, String))
    path = cast(literal("$.** ? (@ == $id)"), JSONPATH)
    named: list[ColumnElement[bool]] = []
    for table in PROFILE_CONFIG_TABLES:
        documents = [column for column in table.c if isinstance(column.type, JSONB)]
        named.append(
            exists().where(
                _org_column(table) == organization_id,
                or_(*(func.jsonb_path_exists(column, path, variables) for column in documents)),
            )
        )
    for table in ModelProfile.metadata.tables.values():
        for key in table.foreign_keys:
            if key.column.table.name == ModelProfile.__tablename__:
                named.append(
                    exists().where(
                        _org_column(table) == organization_id, key.parent == ModelProfile.id
                    )
                )
    named.append(
        exists().where(
            ConversationTask.organization_id == organization_id,
            ConversationTask.source_model_profile_id == ModelProfile.id,
        )
    )
    falls_back = aliased(ModelProfile)
    named.append(
        exists().where(
            falls_back.organization_id == organization_id,
            falls_back.id != ModelProfile.id,
            falls_back.fallback_profile_ids.has_key(cast(ModelProfile.id, String)),
        )
    )
    return or_(*named)


def _untraced(organization_id: UUID) -> ColumnElement[bool]:
    """Whether `ModelProfile` has no trace of use.

    No trace: nothing stored names it, no run since its creation carries its label,
    and it was never renamed - a run records the label it ran under, so a renamed
    profile's older runs no longer match it.
    """
    ran = exists().where(
        AgentRun.organization_id == organization_id,
        AgentRun.model_label == ModelProfile.label,
        AgentRun.started_at >= ModelProfile.created_at,
    )
    renamed = exists().where(
        AppAdminAuditLog.organization_id == organization_id,
        AppAdminAuditLog.action == "model_profile.updated",
        AppAdminAuditLog.target_id == cast(ModelProfile.id, String),
        AppAdminAuditLog.details["fields"].contains(["label"]),
    )
    return and_(~_profile_references(organization_id), ~ran, ~renamed)


async def never_used_model_profiles(
    db: AsyncSession, *, organization_id: UUID, cutoff: datetime
) -> list[tuple[UUID, datetime]]:
    """Profiles created before `cutoff` with no trace of use, with when each was created."""
    rows = await db.execute(
        select(ModelProfile.id, ModelProfile.created_at)
        .where(
            ModelProfile.organization_id == organization_id,
            ModelProfile.created_at <= cutoff,
            _untraced(organization_id),
        )
        .order_by(ModelProfile.created_at)
    )
    return [(profile_id, created_at) for profile_id, created_at in rows.all()]


async def still_untraced_profiles(
    db: AsyncSession, *, organization_id: UUID, profile_ids: Sequence[UUID]
) -> set[UUID]:
    """Which of these profiles still have no trace of use."""
    if not profile_ids:
        return set()
    rows = await db.execute(
        select(ModelProfile.id).where(
            ModelProfile.organization_id == organization_id,
            ModelProfile.id.in_(list(profile_ids)),
            _untraced(organization_id),
        )
    )
    return set(rows.scalars().all())


async def model_profiles(db: AsyncSession, *, organization_id: UUID) -> list[ModelProfile]:
    """Every model profile of the organization, by label."""
    rows = await db.execute(
        select(ModelProfile)
        .where(ModelProfile.organization_id == organization_id)
        .order_by(ModelProfile.label)
    )
    return list(rows.scalars().all())


@dataclass(frozen=True)
class ServedModel:
    """The model a live agent's served version runs on, and when the agent was first published.

    Attributes:
        names_other_models: Whether the version also names another of the
            organization's model profiles anywhere, as a reviewer's, a specialist's
            or a capability's model.
    """

    profile_id: UUID | None
    first_published: datetime
    names_other_models: bool


async def served_models(db: AsyncSession, *, organization_id: UUID) -> dict[UUID, ServedModel]:
    """Per agent `live_agents` admits, the model profile its served version names as its own."""
    first_published = await live_agents(db, organization_id=organization_id)
    if not first_published:
        return {}
    own = AgentVersion.spec["model_profile_id"].astext
    other = exists().where(
        ModelProfile.organization_id == organization_id,
        cast(ModelProfile.id, String).is_distinct_from(own),
        func.jsonb_path_exists(
            AgentVersion.spec,
            cast(literal("$.** ? (@ == $id)"), JSONPATH),
            func.jsonb_build_object("id", cast(ModelProfile.id, String)),
        ),
    )
    rows = await db.execute(
        select(Agent.id, own, other)
        .join(AgentVersion, AgentVersion.id == Agent.current_version_id)
        .where(Agent.organization_id == organization_id, Agent.id.in_(list(first_published)))
    )
    served: dict[UUID, ServedModel] = {}
    for agent_id, named, names_other in rows.all():
        served[agent_id] = ServedModel(
            profile_id=_uuid_or_none(named),
            first_published=first_published[agent_id],
            names_other_models=bool(names_other),
        )
    return served


def _uuid_or_none(value: str | None) -> UUID | None:
    try:
        return UUID(value) if value else None
    except ValueError:
        return None


@dataclass(frozen=True)
class RunTokens:
    """What an agent's counted runs on one model used, summed."""

    runs: int
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int


async def labelled_run_tokens(
    db: AsyncSession, *, organization_id: UUID, labels: Mapping[UUID, str], since: datetime
) -> dict[UUID, RunTokens]:
    """Per agent, its counted runs since `since` under the model label given for it.

    Counted as the last-use copy counts a run; an agent with none is left out.
    """
    if not labels:
        return {}
    r = AgentRun.__table__.alias("r")
    rows = await db.execute(
        select(
            r.c.agent_id,
            func.count(),
            func.coalesce(func.sum(r.c.input_tokens), 0),
            func.coalesce(func.sum(r.c.output_tokens), 0),
            func.coalesce(func.sum(r.c.cache_read_tokens), 0),
            func.coalesce(func.sum(r.c.cache_write_tokens), 0),
        )
        .where(
            r.c.organization_id == organization_id,
            r.c.started_at >= since,
            tuple_(r.c.agent_id, r.c.model_label).in_(list(labels.items())),
            text(COUNTED_RUN),
        )
        .group_by(r.c.agent_id)
    )
    return {
        agent_id: RunTokens(
            runs=runs,
            input_tokens=int(input_tokens),
            output_tokens=int(output_tokens),
            cache_read_tokens=int(cache_read),
            cache_write_tokens=int(cache_write),
        )
        for agent_id, runs, input_tokens, output_tokens, cache_read, cache_write in rows.all()
    }


@dataclass(frozen=True)
class AgentSpendSplit:
    """What an agent's runs recorded since a date, and the parts a model rule does not count.

    Attributes:
        recorded: Every run of the agent but an evaluation, as its Usage card counts it.
        uncounted: Runs that are no use of it: Builder tests, Improve candidates and the
            platform's own initiative.
        other_models: Counted runs under another model label than the one judged.
    """

    recorded: Decimal
    uncounted: Decimal
    other_models: Decimal


async def agent_spend_split(
    db: AsyncSession, *, organization_id: UUID, labels: Mapping[UUID, str], since: datetime
) -> dict[UUID, AgentSpendSplit]:
    """Per agent, its recorded cost since `since`, with what lies outside its counted runs on the label given.

    An agent with no run is left out.
    """
    if not labels:
        return {}
    r = AgentRun.__table__.alias("r")
    # IS TRUE: a run the filter answers NULL for is uncounted, as a WHERE clause would drop it.
    counted = literal_column(f"({COUNTED_RUN})", Boolean).is_(true())
    on_label = tuple_(r.c.agent_id, r.c.model_label).in_(list(labels.items())).is_(true())
    cost = func.coalesce(r.c.cost_usd, 0)
    rows = await db.execute(
        select(
            r.c.agent_id,
            func.coalesce(func.sum(cost), 0),
            func.coalesce(func.sum(cost).filter(not_(counted)), 0),
            func.coalesce(func.sum(cost).filter(counted, not_(on_label)), 0),
        )
        .where(
            r.c.organization_id == organization_id,
            r.c.agent_id.in_(list(labels)),
            r.c.started_at >= since,
            not_(
                and_(
                    r.c.surface == RunSurface.EVAL.value,
                    r.c.improvement_run_id.is_(None),
                )
            ),
        )
        .group_by(r.c.agent_id)
    )
    return {
        agent_id: AgentSpendSplit(
            recorded=Decimal(recorded), uncounted=Decimal(uncounted), other_models=Decimal(other)
        )
        for agent_id, recorded, uncounted, other in rows.all()
    }


@dataclass(frozen=True)
class AuditTarget:
    """Where one audit action names the housekeeping resource it acted on.

    Attributes:
        resource_type: The housekeeping type of that resource.
        id_key: The `details` key holding its id, or `None` when `target_id` does.
        only_if: A `details` key and the text it must hold for the entry to count.
    """

    resource_type: str
    id_key: str | None = None
    only_if: tuple[str, str] | None = None


# An archive or a revocation closes the resource's suggestion in the same request,
# sometimes a moment before its own audit entry is written.
CLOSED_WITH_THE_ACTION = timedelta(minutes=1)


_AuditLog = type[AppAdminAuditLog]

COUNTED = "housekeeping"
"""The `details` key an entry records the suggestion or planned pause it acted on under."""


async def open_then(
    db: AsyncSession, *, organization_id: UUID, resource_type: str, resource_id: UUID, at: datetime
) -> HousekeepingFinding | HousekeepingPlannedAction | None:
    """The suggestion open on a resource at `at`, else the pause planned for it, the latest
    raised; one closed with the action a moment before still counts."""
    finding = await db.execute(
        select(HousekeepingFinding)
        .where(
            HousekeepingFinding.organization_id == organization_id,
            HousekeepingFinding.resource_type == resource_type,
            HousekeepingFinding.resource_id == resource_id,
            HousekeepingFinding.first_seen_at <= at,
            or_(
                HousekeepingFinding.closed_at.is_(None),
                HousekeepingFinding.closed_at >= at - CLOSED_WITH_THE_ACTION,
            ),
        )
        .order_by(HousekeepingFinding.first_seen_at.desc())
        .limit(1)
    )
    if (found := finding.scalar_one_or_none()) is not None:
        return found
    planned = await db.execute(
        select(HousekeepingPlannedAction)
        .where(
            HousekeepingPlannedAction.organization_id == organization_id,
            HousekeepingPlannedAction.resource_type == resource_type,
            HousekeepingPlannedAction.resource_id == resource_id,
            HousekeepingPlannedAction.warned_at <= at,
            or_(
                HousekeepingPlannedAction.closed_at.is_(None),
                HousekeepingPlannedAction.closed_at >= at - CLOSED_WITH_THE_ACTION,
            ),
        )
        .order_by(HousekeepingPlannedAction.warned_at.desc())
        .limit(1)
    )
    return planned.scalar_one_or_none()


def _audit_resource_id(
    target: AuditTarget, log: _AuditLog = AppAdminAuditLog
) -> ColumnElement[str | None]:
    if target.id_key is None:
        return log.target_id.expression
    return log.details[target.id_key].astext


def _acted_on_a_suggestion(
    action: str, target: AuditTarget, log: _AuditLog = AppAdminAuditLog
) -> ColumnElement[bool]:
    """An entry of this action that recorded the suggestion or planned pause it acted on, or,
    written before entries recorded it, one on a resource with a suggestion open when it was
    written, or a pause housekeeping had planned or made for it that was still open."""
    clauses: list[ColumnElement[bool]] = [
        log.action == action,
        or_(
            log.details.has_key(COUNTED),
            exists().where(
                HousekeepingFinding.organization_id == log.organization_id,
                HousekeepingFinding.resource_type == target.resource_type,
                cast(HousekeepingFinding.resource_id, String) == _audit_resource_id(target, log),
                HousekeepingFinding.first_seen_at <= log.created_at,
                or_(
                    HousekeepingFinding.closed_at.is_(None),
                    HousekeepingFinding.closed_at >= log.created_at - CLOSED_WITH_THE_ACTION,
                ),
            ),
            exists().where(
                HousekeepingPlannedAction.organization_id == log.organization_id,
                HousekeepingPlannedAction.resource_type == target.resource_type,
                cast(HousekeepingPlannedAction.resource_id, String)
                == _audit_resource_id(target, log),
                HousekeepingPlannedAction.warned_at <= log.created_at,
                or_(
                    HousekeepingPlannedAction.closed_at.is_(None),
                    HousekeepingPlannedAction.closed_at >= log.created_at - CLOSED_WITH_THE_ACTION,
                ),
            ),
        ),
    ]
    if target.only_if is not None:
        key, value = target.only_if
        clauses.append(log.details[key].astext == value)
    return and_(*clauses)


def _restored_after_a_counted_entry(
    action: str,
    target: AuditTarget,
    *,
    taken_actions: Mapping[str, AuditTarget],
    policy_actions: Sequence[str],
) -> ColumnElement[bool]:
    """A restore of a resource an earlier counted entry archived, paused or switched off.

    The archive or pause closed the suggestion long before the restore, so the restore
    counts by what came before it rather than by a suggestion open at the moment.
    """
    earlier = aliased(AppAdminAuditLog)
    taken = [
        and_(
            _acted_on_a_suggestion(taken_action, taken_target, earlier),
            _audit_resource_id(taken_target, earlier) == _audit_resource_id(target),
        )
        for taken_action, taken_target in taken_actions.items()
        if taken_target.resource_type == target.resource_type
    ]
    by_policy = and_(
        earlier.action.in_(policy_actions),
        earlier.target_type == target.resource_type,
        earlier.target_id == _audit_resource_id(target),
    )
    clauses: list[ColumnElement[bool]] = [
        AppAdminAuditLog.action == action,
        exists().where(
            earlier.organization_id == AppAdminAuditLog.organization_id,
            earlier.created_at < AppAdminAuditLog.created_at,
            or_(by_policy, *taken),
        ),
    ]
    if target.only_if is not None:
        key, value = target.only_if
        clauses.append(AppAdminAuditLog.details[key].astext == value)
    return and_(*clauses)


def _owned_by(organization_id: UUID, user_id: UUID) -> ColumnElement[bool]:
    """An entry about a key, routine or base the person owns: what the policy acts on alone.

    A routine's own entries name its agent as the target and the routine in
    `details.trigger_id`; housekeeping's name the routine itself.
    """
    owned = (
        ("api_key", ApiKey.id, ApiKey.organization_id, ApiKey.user_id),
        (
            "routine",
            AgentTrigger.id,
            AgentTrigger.organization_id,
            AgentTrigger.created_by_user_id,
        ),
        (
            "knowledge_base",
            KnowledgeBase.id,
            KnowledgeBase.organization_id,
            KnowledgeBase.owner_user_id,
        ),
    )
    return or_(
        *(
            and_(
                AppAdminAuditLog.target_type == resource_type,
                AppAdminAuditLog.target_id.in_(
                    select(cast(id_column, String)).where(
                        organization_column == organization_id, owner_column == user_id
                    )
                ),
            )
            for resource_type, id_column, organization_column, owner_column in owned
        ),
        and_(
            AppAdminAuditLog.target_type == "agent",
            AppAdminAuditLog.details["trigger_id"].astext.in_(
                select(cast(AgentTrigger.id, String)).where(
                    AgentTrigger.organization_id == organization_id,
                    AgentTrigger.created_by_user_id == user_id,
                )
            ),
        ),
    )


@dataclass(frozen=True)
class AuditSubject:
    """One resource, as the audit entries about it name it.

    Attributes:
        parent_id: The agent of a routine or an eval suite, the skill of a fork:
            their own actions are recorded on the parent, with the id in `details`.
    """

    resource_type: str
    resource_id: UUID
    parent_id: UUID | None = None


PARENT_KEYS: dict[str, tuple[str, str]] = {
    "routine": ("agent", "trigger_id"),
    "eval_suite": ("agent", "suite_id"),
    "skill_fork": ("skill", "fork_id"),
}
"""For a resource audited on its parent: the parent's type and the `details` key holding it."""


def _keyed(log: _AuditLog, key: str) -> ColumnElement[bool]:
    return func.coalesce(log.details.has_key(key), False)


def about(subject: AuditSubject, log: _AuditLog = AppAdminAuditLog) -> ColumnElement[bool]:
    """The audit entries about one resource, each arm narrowed by target first so the
    `(organization_id, target_type, target_id, created_at)` index serves it.

    An agent's own entries leave out those of its routines and eval suites, which are
    recorded on it too. A knowledge base's include what was done to its sync sources,
    deleted ones too, which record the base in `details`. A routine moved to another
    agent keeps its earlier entries on the agent it left, which this does not reach.
    One whose row is gone, and with it its parent, is found on any parent of its type.
    """
    resource_id = str(subject.resource_id)
    own = and_(log.target_type == subject.resource_type, log.target_id == resource_id)
    if subject.resource_type == "agent":
        own = and_(
            own,
            *(~_keyed(log, key) for parent, key in PARENT_KEYS.values() if parent == "agent"),
        )
    arms = [own]
    if subject.resource_type in PARENT_KEYS:
        parent_type, key = PARENT_KEYS[subject.resource_type]
        arms.append(
            and_(
                log.target_type == parent_type,
                true() if subject.parent_id is None else log.target_id == str(subject.parent_id),
                log.details[key].astext == resource_id,
            )
        )
    if subject.resource_type == "knowledge_base":
        arms.append(
            and_(
                log.target_type == "sync_source",
                log.details["knowledge_base_id"].astext == resource_id,
            )
        )
    return or_(*arms)


async def last_change(
    db: AsyncSession, *, organization_id: UUID, subject: AuditSubject
) -> AppAdminAuditLog | None:
    """The newest audit entry somebody or something wrote about a resource, Housekeeping's
    own left out: it records what was decided about the resource, not a change to it."""
    result = await db.execute(
        select(AppAdminAuditLog)
        .where(
            AppAdminAuditLog.organization_id == organization_id,
            about(subject),
            ~AppAdminAuditLog.action.startswith("housekeeping."),
        )
        .order_by(AppAdminAuditLog.created_at.desc(), AppAdminAuditLog.seq.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def history(
    db: AsyncSession,
    *,
    organization_id: UUID,
    own_user_id: UUID | None,
    actor_user_id: UUID | None,
    resource_type: str | None,
    housekeeping_actions: Sequence[str],
    personal_actions: Sequence[str],
    automatic: Mapping[str, tuple[str, str]],
    resource_actions: Mapping[str, AuditTarget],
    restore_actions: Mapping[str, AuditTarget],
    taken_actions: Mapping[str, AuditTarget],
    policy_actions: Sequence[str],
    skip: int,
    limit: int,
    subject: AuditSubject | None = None,
) -> tuple[list[AppAdminAuditLog], int]:
    """An organization's housekeeping entries in its audit log, newest first, and their total.

    An entry counts when housekeeping wrote it, when it is one of `automatic` (an
    action written by nobody, with a `details` key holding the given text), or when
    it is one of `resource_actions` on a resource that had an open suggestion then. One
    of `restore_actions` counts like a resource action, and also when an earlier entry
    took the same resource out of use: one of `taken_actions` that counted, or one of
    `policy_actions`.
    With `own_user_id`, only the entries that person wrote, and the ones written by
    nobody about a key, routine or base they own. Without it, none of `personal_actions`,
    one of `housekeeping_actions` that only its author ever reads. `actor_user_id` keeps the entries one
    person wrote, and `resource_type` those about one type; the caller passes only the
    `automatic` and `resource_actions` of that type. `subject` keeps those about one
    resource of that type.
    """
    counted = or_(
        and_(
            AppAdminAuditLog.action.in_(housekeeping_actions),
            true() if resource_type is None else AppAdminAuditLog.target_type == resource_type,
        ),
        *(
            and_(
                AppAdminAuditLog.action == action,
                AppAdminAuditLog.actor_user_id.is_(None),
                AppAdminAuditLog.details[key].astext == value,
            )
            for action, (key, value) in automatic.items()
        ),
        *(_acted_on_a_suggestion(action, target) for action, target in resource_actions.items()),
        *(_acted_on_a_suggestion(action, target) for action, target in restore_actions.items()),
        *(
            _restored_after_a_counted_entry(
                action, target, taken_actions=taken_actions, policy_actions=policy_actions
            )
            for action, target in restore_actions.items()
        ),
    )
    where: list[ColumnElement[bool]] = [
        AppAdminAuditLog.organization_id == organization_id,
        AppAdminAuditLog.action.in_(
            [*housekeeping_actions, *automatic, *resource_actions, *restore_actions],
        ),
        counted,
    ]
    if actor_user_id is not None:
        where.append(AppAdminAuditLog.actor_user_id == actor_user_id)
    if subject is not None:
        where.append(about(subject))
    if own_user_id is None:
        where.append(AppAdminAuditLog.action.not_in(personal_actions))
    else:
        where.append(
            or_(
                AppAdminAuditLog.actor_user_id == own_user_id,
                and_(
                    AppAdminAuditLog.actor_user_id.is_(None),
                    _owned_by(organization_id, own_user_id),
                ),
            )
        )
    result = await db.execute(
        select(AppAdminAuditLog, func.count().over().label("total"))
        .where(*where)
        .order_by(AppAdminAuditLog.created_at.desc(), AppAdminAuditLog.seq.desc())
        .offset(skip)
        .limit(limit)
    )
    rows = result.all()
    if rows:
        return [row[0] for row in rows], rows[0].total
    total = await db.scalar(select(func.count()).select_from(AppAdminAuditLog).where(*where))
    return [], total or 0


async def newest_entries(
    db: AsyncSession, *, organization_id: UUID, action: str, target_ids: Sequence[UUID]
) -> dict[str, UUID]:
    """The id of the newest audit entry of `action` on each of these targets, by target."""
    result = await db.execute(
        select(AppAdminAuditLog.target_id, AppAdminAuditLog.id)
        .where(
            AppAdminAuditLog.organization_id == organization_id,
            AppAdminAuditLog.action == action,
            AppAdminAuditLog.target_id.in_([str(target_id) for target_id in target_ids]),
        )
        .distinct(AppAdminAuditLog.target_id)
        .order_by(
            AppAdminAuditLog.target_id,
            AppAdminAuditLog.created_at.desc(),
            AppAdminAuditLog.seq.desc(),
        )
    )
    return {str(target_id): entry_id for target_id, entry_id in result.tuples()}


async def planned_on(
    db: AsyncSession, *, organization_id: UUID, keys: Sequence[tuple[str, UUID]]
) -> list[HousekeepingPlannedAction]:
    """Every pause housekeeping planned on these resources, for what was planned at a moment."""
    if not keys:
        return []
    result = await db.execute(
        select(HousekeepingPlannedAction)
        .where(
            HousekeepingPlannedAction.organization_id == organization_id,
            tuple_(
                HousekeepingPlannedAction.resource_type, HousekeepingPlannedAction.resource_id
            ).in_(keys),
        )
        .order_by(HousekeepingPlannedAction.warned_at)
    )
    return list(result.scalars().all())


async def findings_on(
    db: AsyncSession, *, organization_id: UUID, keys: Sequence[tuple[str, UUID]]
) -> list[HousekeepingFinding]:
    """Every finding, open or closed, on these resources, for what was suggested at a moment."""
    if not keys:
        return []
    result = await db.execute(
        select(HousekeepingFinding)
        .where(
            HousekeepingFinding.organization_id == organization_id,
            tuple_(HousekeepingFinding.resource_type, HousekeepingFinding.resource_id).in_(keys),
        )
        .order_by(HousekeepingFinding.first_seen_at)
    )
    return list(result.scalars().all())
