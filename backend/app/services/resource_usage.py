"""Which agents use an organization's skills, context files and knowledge bases,
and which groups each is shared with.

A thing somebody created and cannot see the use of is a thing they cannot tell
is safe to change or delete, and one they cannot tell they still have to give
to an agent (#2075). Which department it belongs to is the other half of that
card (#2072). The listings ask both once per page.
"""

import json
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.spec import AgentSpec
from app.core.permissions import AuthContext, Perm
from app.db.models.agent import Agent, AgentStatus
from app.repositories import agent_environment_repo, agent_repo, group_repo, resource_grant_repo
from app.repositories.agent import BoundResourceField
from app.schemas.eval_suite import DependencyKind
from app.schemas.resource_usage import AgentUsage
from app.services.access import AGENT, ResourceType, accessible_ids
from app.services.authz import PrincipalService


async def agents_using(
    db: AsyncSession,
    ctx: AuthContext,
    *,
    field: BoundResourceField,
    resource_ids: Collection[UUID],
) -> dict[UUID, list[AgentUsage]]:
    """For each resource, the agents binding it that the caller may see.

    A draft binds a resource itself or through an inline specialist it defines. Only
    drafts naming one of these ids are parsed for their specialists, which keeps a
    page's cost to its own cards. Narrowed to what `agents:configuration` reaches:
    discovering an agent does not authorize inspecting its bindings. Every requested
    id is a key, each list in name order.
    """
    found = await agent_repo.binding_resources(
        db, organization_id=ctx.organization_id, field=field, resource_ids=resource_ids
    )
    wanted = frozenset(found)
    kind = _KIND_OF_FIELD[field]
    for agent in await agent_repo.drafts_mentioning(
        db, [str(resource_id) for resource_id in wanted], organization_id=ctx.organization_id
    ):
        for resource_id in _bound(agent.draft_spec, kind) & wanted:
            if all(listed.id != agent.id for listed in found[resource_id]):
                found[resource_id].append(agent)
    for agents in found.values():
        agents.sort(key=lambda agent: agent.name)
    return await _visible_usage(db, ctx, found)


_KIND_OF_FIELD: dict[BoundResourceField, DependencyKind] = {
    "skill_ids": "skill",
    "collection_ids": "knowledge_base",
    "context_ids": "context",
}


async def agents_using_mcp(
    db: AsyncSession, ctx: AuthContext, connection_ids: Collection[UUID]
) -> dict[UUID, list[AgentUsage]]:
    """For each organization MCP connection, the agents binding it that the caller may see."""
    found = await agent_repo.binding_mcp_connections(
        db, organization_id=ctx.organization_id, connection_ids=connection_ids
    )
    return await _visible_usage(db, ctx, found)


async def _visible_usage(
    db: AsyncSession, ctx: AuthContext, found: dict[UUID, list[Agent]]
) -> dict[UUID, list[AgentUsage]]:
    agents = {agent.id: agent for bound in found.values() for agent in bound}
    visible = await accessible_ids(
        db, ctx, agents.values(), Perm.AGENTS_CONFIGURATION, resource_type=AGENT
    )
    return {
        resource_id: [_usage(agent) for agent in bound if agent.id in visible]
        for resource_id, bound in found.items()
    }


def _usage(agent: Agent) -> AgentUsage:
    return AgentUsage(
        id=agent.id,
        name=agent.name,
        slug=agent.slug,
        has_avatar=agent.has_avatar,
        avatar_color=agent.avatar_color,
    )


async def groups_sharing(
    db: AsyncSession,
    ctx: AuthContext,
    *,
    resource_type: ResourceType,
    resource_ids: Collection[UUID],
    member_only: bool = False,
) -> dict[UUID, list[str]]:
    """For each resource, the names of the groups it is shared with, sorted.

    Group names are the member directory - any member lists them, a key only
    when issued `members:view` - so a caller without it is told of no group.
    Every requested id is a key, an unshared one with an empty list.
    """
    if not PrincipalService.holds(ctx, Perm.MEMBERS_VIEW):
        return {resource_id: [] for resource_id in resource_ids}
    pairs = await resource_grant_repo.group_grants_for_resources(
        db,
        organization_id=ctx.organization_id,
        resource_type=resource_type.key,
        resource_ids=list(resource_ids),
    )
    if member_only and pairs:
        if ctx.user_id is None or ctx.subject_is_publisher_fallback:
            return {resource_id: [] for resource_id in resource_ids}
        mine = await group_repo.member_group_ids(
            db, organization_id=ctx.organization_id, user_id=ctx.user_id
        )
        pairs = [(resource, group) for resource, group in pairs if group in mine]
    names = await group_repo.get_names(
        db, organization_id=ctx.organization_id, group_ids=sorted({group for _, group in pairs})
    )
    shared: dict[UUID, list[str]] = {resource_id: [] for resource_id in resource_ids}
    # Every group a grant names is one of this organization's: the grant's
    # foreign key holds the group, and sharing refuses another tenant's.
    for resource_id, group_id in pairs:
        shared[resource_id].append(names[group_id])
    return {resource_id: sorted(groups) for resource_id, groups in shared.items()}


async def shared_with_group(
    db: AsyncSession, ctx: AuthContext, *, resource_type: ResourceType, group_id: UUID | None
) -> list[UUID] | None:
    """The resources of one type shared with a group, or None for no narrowing.

    How a listing is grouped by department (#2124): a group is already who a
    resource reaches, so grouping by one is a filter on its grants rather than
    a second hierarchy beside them. The listing still applies its own
    visibility rules on top, so a group's resource the caller cannot open is
    never listed. A group from another organization names no grants here.
    """
    if group_id is None:
        return None
    return await resource_grant_repo.ids_shared_with_group(
        db, organization_id=ctx.organization_id, resource_type=resource_type.key, group_id=group_id
    )


def in_use_by(named: Sequence[Agent], hidden: int) -> str:
    """Who uses something, for a refusal: the agents the caller may see by name, and a
    count of the rest."""
    names = ", ".join(f"'{agent.name}'" for agent in named)
    if not named:
        return f"{hidden} agent{'' if hidden == 1 else 's'} you cannot see"
    return f"{names} and {hidden} more you cannot see" if hidden else names


def _binds(spec: dict[str, Any], kind: DependencyKind, resource_id: UUID) -> bool:
    """Whether a stored spec that names the resource's id binds it, itself or through an
    inline specialist.

    Callers pass only the specs the database found naming the id. One that no longer
    parses is taken to bind it: nothing is taken from under a draft its owner has yet
    to fix.
    """
    from app.services.eval_suite import binds

    try:
        return binds(AgentSpec.model_validate(spec), kind, resource_id)
    except ValidationError:
        return True


async def agents_using_skill(
    db: AsyncSession, *, organization_id: UUID, skill_id: UUID
) -> list[Agent]:
    """The live agents a skill cannot be deleted from under, in name order.

    Those whose draft binds it, or a version one of their environments serves -
    the agent itself or an inline specialist it defines. Archived agents use
    nothing; nobody runs them.
    """
    return await live_agents_binding(
        db, organization_id=organization_id, kind="skill", resource_id=skill_id
    )


async def agents_binding(
    db: AsyncSession, ctx: AuthContext, *, kind: DependencyKind, resource_id: UUID
) -> tuple[list[AgentUsage], int]:
    """The live agents binding a resource that the caller may see, and how many others do."""
    using = await live_agents_binding(
        db, organization_id=ctx.organization_id, kind=kind, resource_id=resource_id
    )
    visible = await accessible_ids(db, ctx, using, Perm.AGENTS_CONFIGURATION, resource_type=AGENT)
    named = [_usage(agent) for agent in using if agent.id in visible]
    return named, len(using) - len(named)


async def live_agents_binding(
    db: AsyncSession, *, organization_id: UUID, kind: DependencyKind, resource_id: UUID
) -> list[Agent]:
    """The live agents whose draft or a served version binds a resource, in name order."""
    return await _live_agents(
        db,
        organization_id=organization_id,
        resource_id=resource_id,
        binds=lambda spec: _binds(spec, kind, resource_id),
    )


async def live_agents_binding_each(
    db: AsyncSession, *, organization_id: UUID, kind: DependencyKind, resource_ids: Collection[UUID]
) -> dict[UUID, set[UUID]]:
    """The live agents whose draft or a served version binds each of these resources.

    A resource no live agent binds has no entry.

    One read of the drafts and one of the served versions for the whole set, where
    `live_agents_binding` asks per resource. A spec that no longer parses binds every
    one of them it names, as `_binds` takes it to.
    """
    wanted = set(resource_ids)
    needles = sorted(str(resource_id) for resource_id in wanted)
    bound: dict[UUID, set[UUID]] = {}
    for environment, version in await agent_environment_repo.served_mentioning(
        db, needles, organization_id=organization_id
    ):
        bound.setdefault(environment.agent_id, set()).update(_binds_any(version.spec, kind, wanted))
    for agent in await agent_repo.drafts_mentioning(db, needles, organization_id=organization_id):
        bound.setdefault(agent.id, set()).update(_binds_any(agent.draft_spec, kind, wanted))
    agents = await agent_repo.get_many(db, sorted(bound), organization_id=organization_id)
    binding: dict[UUID, set[UUID]] = {}
    for agent in agents.values():
        if agent.status != AgentStatus.ARCHIVED.value:
            for resource_id in bound[agent.id]:
                binding.setdefault(resource_id, set()).add(agent.id)
    return binding


def _binds_any(spec: dict[str, Any], kind: DependencyKind, wanted: set[UUID]) -> set[UUID]:
    from app.services.eval_suite import bound_ids

    try:
        return bound_ids(AgentSpec.model_validate(spec), kind) & wanted
    except ValidationError:
        named = json.dumps(spec)
        return {resource_id for resource_id in wanted if f'"{resource_id}"' in named}


async def agents_binding_mcp(
    db: AsyncSession, ctx: AuthContext, *, connection_id: UUID
) -> tuple[list[AgentUsage], int]:
    """The live agents whose draft or a served version binds an organization MCP
    connection that the caller may see, and how many others do.

    Only the top-level binding is read: an inline specialist binds no connection
    of its own. A version stored before `mcp_servers` names it in `mcp_server_ids`.
    An agent whose environment uses the connection as a test system counts too.
    """
    wanted = {str(connection_id)}
    testing = await agent_environment_repo.agents_testing_with(
        db, connection_id=connection_id, organization_id=ctx.organization_id
    )
    using = await _live_agents(
        db,
        organization_id=ctx.organization_id,
        resource_id=connection_id,
        binds=lambda spec: bool(_binds_mcp(spec, wanted)),
        also=testing,
    )
    visible = await accessible_ids(db, ctx, using, Perm.AGENTS_CONFIGURATION, resource_type=AGENT)
    named = [_usage(agent) for agent in using if agent.id in visible]
    return named, len(using) - len(named)


async def live_agents_binding_mcp_each(
    db: AsyncSession, *, organization_id: UUID, connection_ids: Collection[UUID]
) -> dict[UUID, set[UUID]]:
    """The live agents that bind each of these MCP connections, as `agents_binding_mcp`
    counts them, read once for the whole set. A connection nobody binds has no entry."""
    wanted = {str(connection_id) for connection_id in connection_ids}
    bound: dict[UUID, set[str]] = {}
    for environment, version in await agent_environment_repo.served_mentioning(
        db, sorted(wanted), organization_id=organization_id
    ):
        bound.setdefault(environment.agent_id, set()).update(_binds_mcp(version.spec, wanted))
    for agent in await agent_repo.drafts_mentioning(
        db, sorted(wanted), organization_id=organization_id
    ):
        bound.setdefault(agent.id, set()).update(_binds_mcp(agent.draft_spec, wanted))
    for connection_id, agent_ids in (
        await agent_environment_repo.agents_testing_with_any(
            db, connection_ids=connection_ids, organization_id=organization_id
        )
    ).items():
        for agent_id in agent_ids:
            bound.setdefault(agent_id, set()).add(str(connection_id))
    agents = await agent_repo.get_many(db, sorted(bound), organization_id=organization_id)
    binding: dict[UUID, set[UUID]] = {}
    for agent in agents.values():
        if agent.status != AgentStatus.ARCHIVED.value:
            for connection_id in bound[agent.id]:
                binding.setdefault(UUID(connection_id), set()).add(agent.id)
    return binding


def _binds_mcp(spec: dict[str, Any], wanted: set[str]) -> set[str]:
    """Which of `wanted` a spec binds at its top level; an inline specialist binds no
    connection of its own. A version stored before `mcp_servers` names it in
    `mcp_server_ids`."""
    named = {str(ref) for ref in spec.get("mcp_server_ids") or []}
    named |= {
        str(ref.get("connection_id"))
        for ref in spec.get("mcp_servers") or []
        if isinstance(ref, dict)
    }
    return named & wanted


async def _live_agents(
    db: AsyncSession,
    *,
    organization_id: UUID,
    resource_id: UUID,
    binds: Callable[[dict[str, Any]], bool],
    also: Collection[UUID] = (),
) -> list[Agent]:
    using: set[UUID] = set(also)
    for environment, version in await agent_environment_repo.served_mentioning(
        db, [str(resource_id)], organization_id=organization_id
    ):
        if environment.agent_id not in using and binds(version.spec):
            using.add(environment.agent_id)
    for agent in await agent_repo.drafts_mentioning(
        db, [str(resource_id)], organization_id=organization_id
    ):
        if agent.id not in using and binds(agent.draft_spec):
            using.add(agent.id)
    agents = await agent_repo.get_many(db, sorted(using), organization_id=organization_id)
    return sorted(
        (agent for agent in agents.values() if agent.status != AgentStatus.ARCHIVED.value),
        key=lambda agent: agent.name,
    )


@dataclass(frozen=True, slots=True)
class SkillBindings:
    """Which agents serve or draft which skills, by id, with each agent named once.

    Kept as id sets per agent rather than as a list of agents per skill, so a
    library bound by many agents costs ids, not an agent object per binding: the
    names are drawn only for the cards a listing actually shows.
    """

    serving: dict[UUID, frozenset[UUID]]
    """Per agent the caller may see, the skills a version it serves binds."""

    drafting: dict[UUID, frozenset[UUID]]
    """Per agent the caller may see, the skills its draft binds."""

    agents: dict[UUID, AgentUsage]
    """Every agent above, in name order."""

    def used_by(self, skill_id: UUID) -> list[AgentUsage]:
        """The agents serving one skill, in name order."""
        return [
            agent
            for agent_id, agent in self.agents.items()
            if skill_id in self.serving.get(agent_id, ())
        ]

    def drafted_by(self, skill_id: UUID) -> list[AgentUsage]:
        """The agents whose draft binds one skill, in name order."""
        return [
            agent
            for agent_id, agent in self.agents.items()
            if skill_id in self.drafting.get(agent_id, ())
        ]


async def skill_bindings(
    db: AsyncSession, ctx: AuthContext, *, skill_ids: Collection[UUID]
) -> SkillBindings:
    """Across a whole library: which agents serve each skill, and whose draft binds it.

    What `agents_serving_skills` and `agents_drafting_skills` answer for a page, read for any
    number of skills at once: every served version and every live draft of the
    organization is parsed once, instead of being matched once per skill. A skill
    an inline specialist binds counts, in a draft as in a served version, and only
    agents the caller may see are kept. A draft that does not parse binds nothing
    here - it serves no answer, and a listing is not a deletion check.
    """
    wanted = frozenset(skill_ids)
    if not wanted:
        return SkillBindings(serving={}, drafting={}, agents={})
    live = {
        agent.id: agent
        for agent in await agent_repo.list_live(db, organization_id=ctx.organization_id)
    }
    serving: dict[UUID, set[UUID]] = {}
    for environment, version in await agent_environment_repo.served(
        db, organization_id=ctx.organization_id
    ):
        bound = _bound_skills(version.spec) & wanted
        if bound and environment.agent_id in live:
            serving.setdefault(environment.agent_id, set()).update(bound)
    drafting = {
        agent.id: bound
        for agent in live.values()
        if (bound := _bound_skills(agent.draft_spec) & wanted)
    }
    visible = await accessible_ids(
        db,
        ctx,
        [live[agent_id] for agent_id in serving.keys() | drafting.keys()],
        Perm.AGENTS_CONFIGURATION,
        resource_type=AGENT,
    )
    return SkillBindings(
        serving={key: frozenset(ids) for key, ids in serving.items() if key in visible},
        drafting={key: frozenset(ids) for key, ids in drafting.items() if key in visible},
        agents={
            agent.id: _usage(agent)
            for agent in sorted((live[key] for key in visible), key=lambda agent: agent.name)
        },
    )


def _bound_skills(spec: dict[str, Any]) -> set[UUID]:
    return _bound(spec, "skill")


def _bound(spec: object, kind: DependencyKind) -> set[UUID]:
    """What a stored spec binds of one kind, its specialists included; nothing if it
    does not parse."""
    from app.services.eval_suite import bound_ids

    try:
        return bound_ids(AgentSpec.model_validate(spec), kind)
    except ValidationError:
        return set()


async def agents_drafting_skills(
    db: AsyncSession, ctx: AuthContext, *, skill_ids: Collection[UUID]
) -> dict[UUID, list[AgentUsage]]:
    """For each skill, the live agents whose draft binds it, that the caller may see.

    A draft binds a skill itself or through an inline specialist it defines, as
    `skill_bindings` counts it for an arranged listing, so a card says the same
    whatever the arrangement. Only drafts naming one of these ids are parsed, which
    keeps a page's cost to its own cards. A draft that does not parse binds nothing.
    """
    wanted = frozenset(skill_ids)
    drafting: dict[UUID, list[Agent]] = {skill_id: [] for skill_id in wanted}
    for agent in sorted(
        await agent_repo.drafts_mentioning(
            db, [str(skill_id) for skill_id in wanted], organization_id=ctx.organization_id
        ),
        key=lambda agent: agent.name,
    ):
        for skill_id in _bound_skills(agent.draft_spec) & wanted:
            drafting[skill_id].append(agent)
    return await _visible_usage(db, ctx, drafting)


async def agents_serving_skills(
    db: AsyncSession, ctx: AuthContext, *, skill_ids: Collection[UUID]
) -> dict[UUID, list[AgentUsage]]:
    """For each skill, the agents a served version of which binds it, that the caller may see.

    A skill's agents are the ones that run it: a version one of their environments
    serves binds it, the agent's own or an inline specialist's. A draft that binds
    it runs nothing yet.
    """
    from app.services.eval_suite import binds

    serving: dict[UUID, set[UUID]] = {skill_id: set() for skill_id in skill_ids}
    for environment, version in await agent_environment_repo.served_mentioning(
        db, [str(skill_id) for skill_id in skill_ids], organization_id=ctx.organization_id
    ):
        text = json.dumps(version.spec)
        named = [skill_id for skill_id in skill_ids if str(skill_id) in text]
        try:
            spec = AgentSpec.model_validate(version.spec)
        except ValidationError:
            continue
        for skill_id in named:
            if binds(spec, "skill", skill_id):
                serving[skill_id].add(environment.agent_id)
    agents = await agent_repo.get_many(
        db,
        sorted({agent_id for ids in serving.values() for agent_id in ids}),
        organization_id=ctx.organization_id,
    )
    found = {
        skill_id: sorted(
            (
                agents[agent_id]
                for agent_id in ids
                if agent_id in agents and agents[agent_id].status != AgentStatus.ARCHIVED.value
            ),
            key=lambda agent: agent.name,
        )
        for skill_id, ids in serving.items()
    }
    return await _visible_usage(db, ctx, found)
