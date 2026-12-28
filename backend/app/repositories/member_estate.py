"""What one member owns in an organization, and which of it somebody else used lately.

"Somebody else" reads the same evidence the last-use aggregation does
(`app.repositories.resource_last_use`), filtered to anyone but the member: a run
another person started, or a stranger's through a bot, embed or page; a search, a
skill load or a tool call inside such a run; a routine's output read by another
person. A resource a live agent of another owner binds counts too, since archiving
it would change that agent.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from sqlalchemy import Select, bindparam, distinct, func, select, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models.agent import Agent, AgentStatus
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.agent_workspace import AgentWorkspace
from app.db.models.api_key import ApiKey
from app.db.models.artifact import Artifact
from app.db.models.coding_account import CodingAccount
from app.db.models.conversation_member import ConversationMember
from app.db.models.group import Group, GroupMember
from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.db.models.mcp_connection import McpConnection
from app.db.models.oauth import OAuthGrant
from app.db.models.organization import OrganizationMember
from app.db.models.resource_grant import GrantLevel, ResourceGrant
from app.db.models.skill import Skill
from app.db.models.telephony import PhoneContact
from app.db.models.watch import Watch
from app.db.models.workflow import Workflow
from app.repositories import api_key_repo
from app.repositories.resource_last_use import COUNTED_RUN


async def member(
    db: AsyncSession, *, organization_id: UUID, membership_id: UUID
) -> OrganizationMember | None:
    """One membership of the organization, with its person loaded for naming them."""
    result = await db.execute(
        select(OrganizationMember)
        .where(
            OrganizationMember.organization_id == organization_id,
            OrganizationMember.id == membership_id,
        )
        .options(selectinload(OrganizationMember.user))
    )
    return result.scalar_one_or_none()


@dataclass
class Estate:
    """What one member owns in one organization and has not archived or revoked.

    The lists hold what an administrator may wind down; the counts what only the member
    can stop: their watches and their personal knowledge bases.
    """

    agents: list[Agent] = field(default_factory=list)
    routines: list[AgentTrigger] = field(default_factory=list)
    workflows: list[Workflow] = field(default_factory=list)
    knowledge_bases: list[KnowledgeBase] = field(default_factory=list)
    skills: list[Skill] = field(default_factory=list)
    mcp_connections: list[McpConnection] = field(default_factory=list)
    api_keys: list[ApiKey] = field(default_factory=list)
    personal: int = 0


async def _all[T](db: AsyncSession, statement: Select[T]) -> list[T]:
    return list((await db.execute(statement)).scalars().all())


async def owned(db: AsyncSession, *, organization_id: UUID, user_id: UUID, now: datetime) -> Estate:
    """What the member owns here, each list ordered by name.

    An organization's MCP connection counts for whoever added it; a person's own
    connection belongs to no organization. Channel bots have no owner, so none is
    anybody's. A key is listed while it works and backs no unfinished run.
    """
    bases = await _all(
        db,
        select(KnowledgeBase)
        .where(
            KnowledgeBase.organization_id == organization_id,
            KnowledgeBase.owner_user_id == user_id,
            KnowledgeBase.archived_at.is_(None),
        )
        .order_by(KnowledgeBase.name, KnowledgeBase.id),
    )
    watches = await db.scalar(
        select(func.count())
        .select_from(Watch)
        .where(
            Watch.organization_id == organization_id,
            Watch.user_id == user_id,
            Watch.archived_at.is_(None),
        )
    )
    keys = await api_key_repo.live_issued(
        db, organization_id=organization_id, now=now, user_id=user_id
    )
    return Estate(
        agents=await _all(
            db,
            select(Agent)
            .where(
                Agent.organization_id == organization_id,
                Agent.owner_user_id == user_id,
                Agent.status != AgentStatus.ARCHIVED.value,
            )
            .order_by(Agent.name, Agent.id),
        ),
        routines=await _all(
            db,
            select(AgentTrigger)
            .where(
                AgentTrigger.organization_id == organization_id,
                AgentTrigger.created_by_user_id == user_id,
                AgentTrigger.one_shot.is_(False),
                AgentTrigger.archived_at.is_(None),
            )
            .order_by(AgentTrigger.name, AgentTrigger.id),
        ),
        workflows=await _all(
            db,
            select(Workflow)
            .where(
                Workflow.organization_id == organization_id,
                Workflow.owner_user_id == user_id,
                Workflow.archived_at.is_(None),
            )
            .order_by(Workflow.name, Workflow.id),
        ),
        knowledge_bases=[base for base in bases if base.scope != KBScope.PERSONAL.value],
        skills=await _all(
            db,
            select(Skill)
            .where(
                Skill.organization_id == organization_id,
                Skill.owner_user_id == user_id,
                Skill.archived_at.is_(None),
            )
            .order_by(Skill.name, Skill.id),
        ),
        mcp_connections=await _all(
            db,
            select(McpConnection)
            .where(
                McpConnection.organization_id == organization_id,
                McpConnection.scope == "org",
                McpConnection.created_by_user_id == user_id,
                McpConnection.archived_at.is_(None),
            )
            .order_by(McpConnection.name, McpConnection.id),
        ),
        api_keys=sorted(keys, key=lambda key: (key.name, key.id)),
        personal=(watches or 0) + sum(1 for base in bases if base.scope == KBScope.PERSONAL.value),
    )


_BY_OTHERS = "(r.user_id IS DISTINCT FROM :member OR r.initiated_by_publisher_fallback)"
"""A counted run another person started, or a stranger's that ran as its publisher."""

_OTHERS_USED: dict[str, str] = {
    "agent": f"""
        SELECT DISTINCT r.agent_id FROM agent_runs r
        WHERE r.organization_id = :org AND r.agent_id = ANY(:ids)
          AND r.started_at >= :since AND {COUNTED_RUN} AND {_BY_OTHERS}
    """,  # noqa: S608 - only module constants, never input
    "skill": f"""
        SELECT DISTINCT u.skill_id FROM run_skill_uses u JOIN agent_runs r ON r.id = u.run_id
        WHERE u.organization_id = :org AND u.skill_id = ANY(:ids)
          AND (u.loaded OR u.resource_reads > 0) AND u.created_at >= :since
          AND {COUNTED_RUN} AND {_BY_OTHERS}
    """,  # noqa: S608 - only module constants, never input
    "knowledge_base": f"""
        SELECT DISTINCT base.id FROM knowledge_searches s
        JOIN agent_runs r ON r.id = s.run_id
        CROSS JOIN LATERAL unnest(s.knowledge_base_ids) AS base(id)
        WHERE s.organization_id = :org AND base.id = ANY(:ids) AND s.created_at >= :since
          AND {COUNTED_RUN} AND {_BY_OTHERS}
    """,  # noqa: S608 - only module constants, never input
    "mcp_connection": f"""
        SELECT DISTINCT t.mcp_connection_id FROM tool_calls t
        JOIN messages m ON m.id = t.message_id
        JOIN conversations c ON c.id = m.conversation_id
        JOIN agent_runs r ON r.id = m.run_id
        WHERE c.organization_id = :org AND t.mcp_connection_id = ANY(:ids)
          AND t.started_at >= :since AND {COUNTED_RUN} AND {_BY_OTHERS}
    """,  # noqa: S608 - only module constants, never input
    "routine": """
        SELECT DISTINCT output.routine_id FROM (
            SELECT r.organization_id, r.routine_origin_id AS routine_id, cr.user_id AS reader
            FROM conversation_reads cr
            JOIN messages m ON m.conversation_id = cr.conversation_id
                AND m.run_id IS NOT NULL AND m.created_at <= cr.read_at
            JOIN agent_runs r ON r.id = m.run_id AND r.routine_kind = 'trigger'
            WHERE cr.read_at >= :since
            UNION ALL
            SELECT d.organization_id, d.trigger_id, cr.user_id
            FROM conversation_reads cr
            JOIN routine_deliveries d ON d.conversation_id = cr.conversation_id
                AND d.status = 'delivered'
                AND COALESCE(d.updated_at, d.created_at) <= cr.read_at
            WHERE cr.read_at >= :since
        ) AS output
        WHERE output.organization_id = :org AND output.routine_id = ANY(:ids)
          AND output.reader IS DISTINCT FROM :member
    """,
    "workflow": """
        SELECT DISTINCT w.workflow_id FROM workflow_runs w
        WHERE w.organization_id = :org AND w.workflow_id = ANY(:ids)
          AND w.mode = 'real' AND w.started_at >= :since
          AND (w.public_origin OR w.execution_principal_user_id IS DISTINCT FROM :member)
    """,
}


async def used_by_others(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    since: datetime,
    resource_type: str,
    ids: Sequence[UUID],
) -> set[UUID]:
    """Which of these resources somebody other than the member used since `since`.

    A type nobody but its owner can use - an API key, a watch - yields none.
    """
    query = _OTHERS_USED.get(resource_type)
    if query is None or not ids:
        return set()
    statement = text(query).bindparams(
        bindparam("ids", type_=ARRAY(PG_UUID(as_uuid=True))),
    )
    result = await db.execute(
        statement,
        {"org": organization_id, "ids": list(ids), "since": since, "member": user_id},
    )
    return {row[0] for row in result.all()}


async def owners_of(
    db: AsyncSession, *, organization_id: UUID, agent_ids: Sequence[UUID]
) -> dict[UUID, UUID | None]:
    """Who owns each of these agents."""
    if not agent_ids:
        return {}
    result = await db.execute(
        select(Agent.id, Agent.owner_user_id).where(
            Agent.organization_id == organization_id, Agent.id.in_(list(agent_ids))
        )
    )
    return {row.id: row.owner_user_id for row in result.all()}


async def removal_counts(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID
) -> dict[str, int]:
    """How many rows each step of ending this membership would touch, by the step's own filter.

    The keys are `HousekeepingRemovalStep.what`; subscription sign-ins live outside the
    database and are not counted.
    """
    statements: dict[str, Select[int]] = {
        "groups": select(func.count())
        .select_from(GroupMember)
        .where(
            GroupMember.user_id == user_id,
            GroupMember.group_id.in_(
                select(Group.id).where(Group.organization_id == organization_id)
            ),
        ),
        "shares": select(func.count())
        .select_from(ResourceGrant)
        .where(
            ResourceGrant.organization_id == organization_id,
            ResourceGrant.subject_user_id == user_id,
        ),
        "rooms": select(func.count())
        .select_from(ConversationMember)
        .where(
            ConversationMember.organization_id == organization_id,
            ConversationMember.user_id == user_id,
        ),
        "connected_apps": select(func.count())
        .select_from(OAuthGrant)
        .where(
            OAuthGrant.organization_id == organization_id,
            OAuthGrant.user_id == user_id,
            OAuthGrant.revoked_at.is_(None),
        ),
        "api_keys": select(func.count())
        .select_from(ApiKey)
        .where(
            ApiKey.organization_id == organization_id,
            ApiKey.user_id == user_id,
            ApiKey.revoked_at.is_(None),
        ),
        "coding_workspaces": select(func.count())
        .select_from(AgentWorkspace)
        .join(CodingAccount, CodingAccount.id == AgentWorkspace.coding_account_id)
        .where(AgentWorkspace.organization_id == organization_id, CodingAccount.user_id == user_id),
        "coding_accounts": select(func.count())
        .select_from(CodingAccount)
        .where(CodingAccount.organization_id == organization_id, CodingAccount.user_id == user_id),
        "account_connections": select(func.count())
        .select_from(McpConnection)
        .where(
            McpConnection.scope == "user",
            McpConnection.purpose == "account",
            McpConnection.user_id == user_id,
            McpConnection.account_source_organization_id == organization_id,
        ),
        "routines": select(func.count())
        .select_from(AgentTrigger)
        .where(
            AgentTrigger.organization_id == organization_id,
            AgentTrigger.created_by_user_id == user_id,
        ),
        "phone_contact": select(func.count())
        .select_from(PhoneContact)
        .where(PhoneContact.organization_id == organization_id, PhoneContact.user_id == user_id),
        "page_edit_consents": select(func.count(distinct(ResourceGrant.resource_id)))
        .select_from(ResourceGrant)
        .where(
            ResourceGrant.organization_id == organization_id,
            ResourceGrant.resource_type == "artifact",
            ResourceGrant.level == GrantLevel.EDIT_DATA.value,
            ResourceGrant.resource_id.in_(
                select(Artifact.id).where(
                    Artifact.organization_id == organization_id,
                    Artifact.owner_user_id == user_id,
                )
            ),
        ),
    }
    return {
        what: (await db.execute(statement)).scalar_one() for what, statement in statements.items()
    }
