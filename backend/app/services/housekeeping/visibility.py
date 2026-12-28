"""Who may act on a flagged resource, and so who is shown its finding.

A finding is shown to whoever could carry out what it suggests through the
resource's own page, decided per type by that page's own rule. A personal
resource's finding goes to its owner alone and is decided before any of this.
"""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import current_impersonator
from app.core.permissions import AuthContext, Perm
from app.db.models.agent import Agent, AgentKind
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.api_key import ApiKey
from app.db.models.eval_suite import EvalSuite
from app.db.models.knowledge_base import KnowledgeBase
from app.db.models.mcp_connection import McpConnection
from app.db.models.organization import OrganizationMember
from app.db.models.organization_secret import OrganizationSecret
from app.db.models.resource_grant import Visibility
from app.db.models.skill import Skill
from app.db.models.skill_version import SkillFork
from app.db.models.watch import Watch
from app.db.models.workflow import Workflow
from app.repositories import housekeeping_repo
from app.services.access import AGENT, MCP_CONNECTION, SECRET, SKILL, WORKFLOW, accessible_ids
from app.services.authz import PrincipalService
from app.services.collection_access import writable_kb
from app.services.personal_policy import consenting_for


async def actionable_ids(
    db: AsyncSession, ctx: AuthContext, resource_type: str, ids: list[UUID]
) -> set[UUID]:
    """Which of these resources the caller may act on; an unknown type yields none."""
    if ctx.user_id is None or resource_type not in housekeeping_repo.RESOURCE_MODELS:
        return set()
    rows = await housekeeping_repo.resources(
        db, organization_id=ctx.organization_id, resource_type=resource_type, ids=ids
    )
    if resource_type == "agent":
        agents = [row for row in rows if isinstance(row, Agent)]
        return await accessible_ids(db, ctx, agents, Perm.AGENTS_EDIT, resource_type=AGENT)
    if resource_type == "workflow":
        workflows = [row for row in rows if isinstance(row, Workflow)]
        return await accessible_ids(db, ctx, workflows, Perm.WORKFLOWS_EDIT, resource_type=WORKFLOW)
    if resource_type == "knowledge_base":
        return {
            row.id
            for row in rows
            if isinstance(row, KnowledgeBase) and await writable_kb(db, ctx, row)
        }
    if resource_type == "api_key":
        if not _manages_keys(ctx):
            return set()
        return {row.id for row in rows if isinstance(row, ApiKey) and row.user_id == ctx.user_id}
    if resource_type == "secret":
        secrets = [row for row in rows if isinstance(row, OrganizationSecret)]
        return await accessible_ids(db, ctx, secrets, Perm.SECRETS_EDIT, resource_type=SECRET)
    if resource_type == "watch":
        if not _decides_for_their_watches(ctx):
            return set()
        return {row.id for row in rows if isinstance(row, Watch) and row.user_id == ctx.user_id}
    if resource_type == "skill":
        skills = [row for row in rows if isinstance(row, Skill)]
        return await accessible_ids(db, ctx, skills, Perm.SKILLS_EDIT, resource_type=SKILL)
    if resource_type == "skill_fork":
        return await _editable_forks(db, ctx, [row for row in rows if isinstance(row, SkillFork)])
    if resource_type == "channel_bot":
        return (
            {row.id for row in rows} if PrincipalService.holds(ctx, Perm.CHANNELS_MANAGE) else set()
        )
    if resource_type == "model_profile":
        return (
            {row.id for row in rows} if PrincipalService.holds(ctx, Perm.MODELS_MANAGE) else set()
        )
    if resource_type == "member":
        return _reviewable_members(
            ctx, [row for row in rows if isinstance(row, OrganizationMember)]
        )
    if resource_type == "eval_suite":
        return await _editable_suites(db, ctx, [row for row in rows if isinstance(row, EvalSuite)])
    if resource_type == "mcp_connection":
        connections = [row for row in rows if isinstance(row, McpConnection)]
        return await _manageable_servers(db, ctx, connections) | _own_connections(ctx, connections)
    return await _manageable_routines(db, ctx, [r for r in rows if isinstance(r, AgentTrigger)])


async def keepable_ids(
    db: AsyncSession, ctx: AuthContext, resource_type: str, ids: list[UUID]
) -> set[UUID]:
    """Which of these resources the caller may see housekeeping's planned action on, and keep.

    Whoever may act on a resource, and for an API key also whoever holds
    `api_keys:revoke`: they may revoke anyone's key, so they are told before the
    policy revokes one, while its suggestion stays its owner's.
    """
    if resource_type != "api_key" or not (
        _manages_keys(ctx) and PrincipalService.holds(ctx, Perm.API_KEYS_REVOKE)
    ):
        return await actionable_ids(db, ctx, resource_type, ids)
    rows = await housekeeping_repo.resources(
        db, organization_id=ctx.organization_id, resource_type=resource_type, ids=ids
    )
    return {row.id for row in rows}


def _reviewable_members(ctx: AuthContext, members: list[OrganizationMember]) -> set[UUID]:
    """The members page's own rule, `members:manage`, and never the member about themselves."""
    if not PrincipalService.holds(ctx, Perm.MEMBERS_MANAGE):
        return set()
    return {member.id for member in members if member.user_id != ctx.user_id}


def _manages_keys(ctx: AuthContext) -> bool:
    """The API keys page's own rule: a signed-in session, since a key never manages keys."""
    return ctx.api_key_id is None and ctx.key_scopes is None


def _decides_for_their_watches(ctx: AuthContext) -> bool:
    """The watch pages' own rule: a key issued for `agents:run`, and the person in person."""
    return PrincipalService.key_allows(ctx, Perm.AGENTS_RUN) and consenting_for(ctx)


def _own_connections(ctx: AuthContext, connections: list[McpConnection]) -> set[UUID]:
    """The caller's own connections, to the caller deciding in person: signed in, in
    their own private chat or through a key issued for `personal:consent`. Any other
    key, and an administrator acting as them, is not shown what only the person decides."""
    if not consenting_for(ctx):
        return set()
    return {
        connection.id
        for connection in connections
        if connection.scope == "user"
        and connection.organization_id is None
        and connection.user_id == ctx.user_id
    }


async def _editable_forks(db: AsyncSession, ctx: AuthContext, forks: list[SkillFork]) -> set[UUID]:
    """The forks whose skill the caller may edit, which is what archiving a fork needs."""
    skills = await housekeeping_repo.resources(
        db,
        organization_id=ctx.organization_id,
        resource_type="skill",
        ids=list({fork.skill_id for fork in forks}),
    )
    editable = await accessible_ids(
        db,
        ctx,
        [skill for skill in skills if isinstance(skill, Skill)],
        Perm.SKILLS_EDIT,
        resource_type=SKILL,
    )
    return {fork.id for fork in forks if fork.skill_id in editable}


async def _manageable_servers(
    db: AsyncSession, ctx: AuthContext, servers: list[McpConnection]
) -> set[UUID]:
    """The servers page's own rule: `mcp:manage`, and a server narrowed to groups only
    for whoever its grants reach."""
    if not PrincipalService.holds(ctx, Perm.MCP_MANAGE):
        return set()
    organization = [server for server in servers if server.scope == "org"]
    narrowed = [server for server in organization if server.visibility != Visibility.ORG.value]
    reached = await accessible_ids(db, ctx, narrowed, Perm.MCP_MANAGE, resource_type=MCP_CONNECTION)
    return {
        server.id
        for server in organization
        if server.visibility == Visibility.ORG.value or server.id in reached
    }


async def _manageable_routines(
    db: AsyncSession, ctx: AuthContext, routines: list[AgentTrigger]
) -> set[UUID]:
    """The routines the caller may manage, by the routine page's own rule.

    Its creator with `agents:run` on the agent, or anyone with `agents:edit` on
    it; a one-off routine is its creator's alone.
    """
    agents = await housekeeping_repo.resources(
        db,
        organization_id=ctx.organization_id,
        resource_type="agent",
        ids=list({routine.agent_id for routine in routines}),
    )
    owned = [agent for agent in agents if isinstance(agent, Agent)]
    may_run = await accessible_ids(db, ctx, owned, Perm.AGENTS_RUN, resource_type=AGENT)
    may_edit = await accessible_ids(db, ctx, owned, Perm.AGENTS_EDIT, resource_type=AGENT)
    return {
        routine.id
        for routine in routines
        if (routine.created_by_user_id == ctx.user_id and routine.agent_id in may_run)
        or (not routine.one_shot and routine.agent_id in may_edit)
    }


async def _editable_suites(
    db: AsyncSession, ctx: AuthContext, suites: list[EvalSuite]
) -> set[UUID]:
    """The suites the caller may change, by the suite editor's own rule.

    A suite spends as whoever saves it, so only a person signed in, not a key nor
    an administrator acting as them, with `runs:view` and both edit and run access
    to an agent of the `agent` kind.
    """
    if ctx.api_key_id is not None or current_impersonator() is not None:
        return set()
    if not PrincipalService.holds(ctx, Perm.RUNS_VIEW):
        return set()
    rows = await housekeeping_repo.resources(
        db,
        organization_id=ctx.organization_id,
        resource_type="agent",
        ids=list({suite.agent_id for suite in suites}),
    )
    agents = [row for row in rows if isinstance(row, Agent) and row.kind == AgentKind.AGENT.value]
    may_edit = await accessible_ids(db, ctx, agents, Perm.AGENTS_EDIT, resource_type=AGENT)
    may_run = await accessible_ids(db, ctx, agents, Perm.AGENTS_RUN, resource_type=AGENT)
    return {suite.id for suite in suites if suite.agent_id in may_edit & may_run}


def may_see_money(ctx: AuthContext) -> bool:
    return PrincipalService.holds(ctx, Perm.RUNS_VIEW) or PrincipalService.holds(
        ctx, Perm.BUDGETS_MANAGE
    )
