"""Resource-level access resolution - where role scopes and grants combine.

A role says how much of a resource *type* a member reaches (:class:`Scope`); a
grant says what they may do with one specific row. Effective access is the
better of the two, never the worse:

    effective = max(role scope, grant on this resource)

so sharing a single agent with a Viewer works without promoting them, and a
Builder's org-wide view is not taken away by the absence of a grant.
"""

from collections.abc import Iterable
from dataclasses import dataclass, replace
from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import AuthContext, OrgRoleName, Perm, Scope
from app.db.models.resource_grant import GRANT_ORDER, GrantLevel, Visibility
from app.db.models.skill import Skill
from app.db.models.workflow_run import WorkflowRun
from app.repositories import member_repo, resource_grant_repo, user_repo
from app.repositories import project as project_repo


class OwnedResource(Protocol):
    """The shape every shareable resource has: an owner and a visibility.

    `organization_id` is optional because one of the tables that satisfies this
    protocol has it nullable - `knowledge_bases`, inherited from the generator.
    Nothing here treats `None` as a wildcard: `resolve_access` compares it to the
    caller's organization, and a row with no organization matches no caller and
    is refused. Declaring it non-optional would only mean the one resource type
    that needs checking most could not be passed in.
    """

    id: UUID
    owner_user_id: UUID | None
    visibility: str

    # Read-only, so a model declaring it non-nullable still satisfies this. A
    # mutable protocol attribute is invariant, and nothing here assigns a
    # resource's organization - it is what a resource is filed under, not
    # something sharing changes.
    @property
    def organization_id(self) -> UUID | None: ...


@dataclass(frozen=True)
class ResourceType:
    """A resource kind and the permissions that govern it.

    Agents and skills join collections here once their tables exist (sections
    E-G); the resolution rules below are already type-agnostic.
    """

    key: str
    view: Perm
    edit: Perm
    visibilities: tuple[Visibility, ...] = (Visibility.PRIVATE, Visibility.TEAM, Visibility.ORG)


COLLECTION = ResourceType(key="collection", view=Perm.COLLECTIONS_VIEW, edit=Perm.COLLECTIONS_EDIT)
AGENT = ResourceType(key="agent", view=Perm.AGENTS_CONFIGURATION, edit=Perm.AGENTS_EDIT)
SKILL = ResourceType(key="skill", view=Perm.SKILLS_VIEW, edit=Perm.SKILLS_EDIT)
CONTEXT = ResourceType(key="context", view=Perm.CONTEXT_VIEW, edit=Perm.CONTEXT_EDIT)
TABLE = ResourceType(key="table", view=Perm.TABLES_VIEW, edit=Perm.TABLES_EDIT)
WORKFLOW = ResourceType(key="workflow", view=Perm.WORKFLOWS_VIEW, edit=Perm.WORKFLOWS_EDIT)
# A stored key. The same rules as everything else here on purpose: a personal
# key is private to its owner, a team key reaches whoever holds a grant, and an
# organization key is everybody's - decided per row rather than by one
# permission that gated the entire vault.
SECRET = ResourceType(key="secret", view=Perm.SECRETS_VIEW, edit=Perm.SECRETS_EDIT)
ARTIFACT = ResourceType(key="artifact", view=Perm.ARTIFACTS_VIEW, edit=Perm.ARTIFACTS_EDIT)
DATASET = ResourceType(key="dataset", view=Perm.DATASETS_VIEW, edit=Perm.DATASETS_EDIT)
EVENT_SOURCE = ResourceType(
    key="event_source",
    view=Perm.EVENT_SOURCES_VIEW,
    edit=Perm.EVENT_SOURCES_EDIT,
    visibilities=(Visibility.PRIVATE, Visibility.ORG),
)
PROJECT = ResourceType(key="project", view=Perm.PROJECTS_VIEW, edit=Perm.PROJECTS_EDIT)
# An organization's MCP server. One permission both sees and manages it, as it
# always has; what changed is that a server can be narrowed to groups (#2072).
MCP_CONNECTION = ResourceType(key="mcp_connection", view=Perm.MCP_MANAGE, edit=Perm.MCP_MANAGE)


# The grant level a member needs before a scope-based check is even consulted.
_PERM_MIN_GRANT: dict[Perm, GrantLevel] = {
    Perm.AGENTS_VIEW: GrantLevel.USE_ONLY,
    Perm.AGENTS_CONFIGURATION: GrantLevel.READ,
    Perm.AGENTS_RUN: GrantLevel.USE_ONLY,
    Perm.AGENTS_EDIT: GrantLevel.EDIT,
    Perm.AGENTS_PUBLISH: GrantLevel.EDIT,
    Perm.COLLECTIONS_VIEW: GrantLevel.READ,
    Perm.COLLECTIONS_EDIT: GrantLevel.EDIT,
    Perm.SKILLS_VIEW: GrantLevel.READ,
    Perm.SKILLS_EDIT: GrantLevel.EDIT,
    Perm.CONTEXT_VIEW: GrantLevel.READ,
    Perm.CONTEXT_EDIT: GrantLevel.EDIT,
    Perm.TABLES_VIEW: GrantLevel.READ,
    Perm.TABLES_EDIT: GrantLevel.EDIT,
    Perm.WORKFLOWS_VIEW: GrantLevel.READ,
    Perm.WORKFLOWS_EDIT: GrantLevel.EDIT,
    # Same shape as `AGENTS_RUN`: "may invoke" is a `USE` grant, distinct from
    # "may edit", which needs `EDIT`. Without this entry a caller relying on a
    # resource grant rather than role scope would always be refused, since
    # `_PERM_MIN_GRANT.get(perm)` decides what grant level satisfies a
    # resource-scoped permission and an absent entry means none does.
    Perm.WORKFLOWS_RUN: GrantLevel.USE,
    Perm.SECRETS_VIEW: GrantLevel.READ,
    Perm.SECRETS_EDIT: GrantLevel.EDIT,
    Perm.ARTIFACTS_VIEW: GrantLevel.READ,
    Perm.ARTIFACTS_EDIT: GrantLevel.EDIT,
    Perm.DATASETS_VIEW: GrantLevel.READ,
    Perm.DATASETS_RUN: GrantLevel.USE,
    Perm.DATASETS_EDIT: GrantLevel.EDIT,
    Perm.EVENT_SOURCES_VIEW: GrantLevel.READ,
    Perm.EVENT_SOURCES_USE: GrantLevel.USE,
    Perm.EVENT_SOURCES_EDIT: GrantLevel.EDIT,
    Perm.PROJECTS_VIEW: GrantLevel.READ,
    # Working in a project - a chat, a file added - is `use`, the level a
    # project shared with a group grants, so a group can work in it without
    # being able to rename or delete it.
    Perm.PROJECTS_USE: GrantLevel.USE,
    Perm.PROJECTS_EDIT: GrantLevel.EDIT,
    # A group's server is its members' to bind, and so to manage: `use`, the level
    # an audience chosen at creation grants.
    Perm.MCP_MANAGE: GrantLevel.USE,
}


def _scope_allows(scope: Scope, resource: OwnedResource, user_id: UUID) -> bool:
    """Whether a role scope alone reaches this row."""
    if scope is Scope.ALL:
        return True
    is_owner = resource.owner_user_id is not None and resource.owner_user_id == user_id
    if scope is Scope.TEAM:
        return is_owner or resource.visibility in (Visibility.TEAM, Visibility.ORG)
    if scope is Scope.SHARED:
        # "Mine plus what was shared with me" - org-wide visibility counts as
        # shared with everyone; an explicit grant is checked separately.
        return is_owner or resource.visibility == Visibility.ORG
    if scope is Scope.OWN:
        return is_owner
    return False


def platform_skill_write_allowed(ctx: AuthContext, name: str) -> bool:
    """Bundled instructions are part of the shipped assistants' authority boundary."""
    from app.services import skill_library

    protected = (
        name in {entry.name for entry in skill_library.library()}
        or name in skill_library.architect_names()
    )
    return not protected or ctx.scope_for(Perm.AGENTS_EDIT) is Scope.ALL


def _agent_allows(
    ctx: AuthContext, resource: OwnedResource, perm: Perm, resource_type: ResourceType
) -> bool:
    """Whether an agent principal's grants reach this row at the level `perm` needs.

    Everything else with no subject is refused: only a context built by
    :func:`agent_context` carries `principal_agent_id`, and its grants are matched
    on the resource type as well as the id, so a grant on one kind of row never
    reaches another kind that happens to share the id. A role is never consulted.
    """
    if ctx.principal_agent_id is None or resource.organization_id != ctx.organization_id:
        return False
    required = _PERM_MIN_GRANT.get(perm)
    if required is None:
        return False
    return any(
        kind == resource_type.key
        and resource_id == resource.id
        and GRANT_ORDER[GrantLevel(level)] >= GRANT_ORDER[required]
        for kind, resource_id, level in ctx.agent_grants
    )


async def resolve_access(
    db: AsyncSession,
    ctx: AuthContext,
    resource: OwnedResource,
    perm: Perm,
    *,
    resource_type: ResourceType,
) -> bool:
    """Whether `ctx` may exercise `perm` on this specific resource.

    Checks the role scope first (no query in the common case), then falls back
    to an explicit grant. A grant can lift access the role does not give -
    that is the point of sharing - but it never applies across organizations:
    a resource from another tenant is refused before either check runs.

    A context with no subject reaches nothing at all, and is refused before the
    grant table is consulted - except an agent principal, which reaches the rows in
    its own grants (:func:`_agent_allows`) and still never touches the table.
    Both halves matter. Scopes and grants are answers
    to "what may *this person* do", and there is no person here - an anonymous
    visitor's access comes from the exposure that admitted them, not from this
    function. And a lookup keyed on a `NULL` subject asks the database a
    question whose answer depends on what rows happen to exist rather than on
    the invariant, so it is never asked.
    """
    subject = ctx.user_id
    if subject is None:
        return _agent_allows(ctx, resource, perm, resource_type)

    if resource.organization_id != ctx.organization_id:
        return False

    if (
        resource_type is SKILL
        and perm is Perm.SKILLS_EDIT
        and isinstance(resource, Skill)
        and not platform_skill_write_allowed(ctx, resource.name)
    ):
        return False

    if resource_type is TABLE:
        from app.services.task_access import table_access

        managed = await table_access(db, ctx, resource.id, perm)
        if managed is not None:
            return managed

    if _scope_allows(ctx.scope_for(perm), resource, subject):
        return True

    required = _PERM_MIN_GRANT.get(perm)
    if required is None or not ctx.key_allows(perm):
        return False

    granted = await resource_grant_repo.get_level(
        db,
        organization_id=ctx.organization_id,
        subject_user_id=subject,
        resource_type=resource_type.key,
        resource_id=resource.id,
        **(
            {"excluded_levels": frozenset({GrantLevel.READ})}
            if resource_type is AGENT and perm is Perm.AGENTS_RUN
            else {}
        ),
    )
    if granted is None or (perm is Perm.AGENTS_RUN and granted is GrantLevel.READ):
        return False
    return GRANT_ORDER[granted] >= GRANT_ORDER[required]


async def can_read_workflow_task(db: AsyncSession, ctx: AuthContext, run: WorkflowRun) -> bool:
    """Apply the App task's access rules after checking access to the workflow."""
    if not run.for_app_task:
        return True
    if ctx.api_key_id is not None and not run.public_origin:
        return False
    if ctx.has(Perm.RUNS_VIEW):
        return True
    if run.project_id is None:
        return ctx.user_id is not None and run.execution_principal_user_id == ctx.user_id
    project = await project_repo.get(db, run.project_id, organization_id=ctx.organization_id)
    return project is not None and await resolve_access(
        db, ctx, project, Perm.PROJECTS_VIEW, resource_type=PROJECT
    )


async def accessible_ids(
    db: AsyncSession,
    ctx: AuthContext,
    resources: Iterable[OwnedResource],
    perm: Perm,
    *,
    resource_type: ResourceType,
) -> set[UUID]:
    """Which of `resources` the caller may exercise `perm` on, in one grant query.

    The batch counterpart to :func:`resolve_access`, and it applies the same
    `effective = max(role scope, grant on this resource)` rule to a whole set:
    a resource is in when the role scope alone reaches it, or when an explicit
    grant on that specific row does. What it does not do is ask the grant table
    once per row - it reads every grant the caller holds on this resource type in
    a single :func:`visible_resource_ids` lookup, so listing twenty agents costs
    one query rather than twenty. When the role already reaches everything that
    lookup answers `None` and no query is issued at all.

    A context with no subject reaches nothing, the same as `resolve_access`, and
    is answered with the empty set before any lookup - except an agent principal,
    answered row by row from its own grants. An empty `resources` is
    answered the same way, because there is nothing to admit and no reason to pay
    for a grant query to prove it.

    Tenancy is enforced per row exactly as `resolve_access` enforces it: a
    resource whose `organization_id` is not the caller's is excluded before
    either the scope or the grant is consulted, so a stray cross-tenant row in
    the input can never be returned.
    """
    subject = ctx.user_id
    resources = list(resources)
    if subject is None:
        return {
            resource.id
            for resource in resources
            if _agent_allows(ctx, resource, perm, resource_type)
        }
    if not resources:
        return set()

    scope = ctx.scope_for(perm)
    shared = await visible_resource_ids(db, ctx, resource_type=resource_type, perm=perm)
    granted = set(shared) if shared is not None else set()
    allowed = {
        resource.id
        for resource in resources
        if resource.organization_id == ctx.organization_id
        and (_scope_allows(scope, resource, subject) or resource.id in granted)
    }
    if resource_type is SKILL and perm is Perm.SKILLS_EDIT:
        allowed.difference_update(
            resource.id
            for resource in resources
            if isinstance(resource, Skill) and not platform_skill_write_allowed(ctx, resource.name)
        )
    if resource_type is TABLE:
        from app.repositories import task as task_repo
        from app.services.task_access import board_allows

        # A task board's audience decides its table; read every board of the page at once.
        boards = await task_repo.for_tables(
            db,
            [
                resource.id
                for resource in resources
                if resource.organization_id == ctx.organization_id
            ],
            ctx.organization_id,
        )
        for table_id, board in boards.items():
            if await board_allows(db, ctx, board, perm):
                allowed.add(table_id)
            else:
                allowed.discard(table_id)
    return allowed


async def visible_resource_ids(
    db: AsyncSession,
    ctx: AuthContext,
    *,
    resource_type: ResourceType,
    perm: Perm,
) -> list[UUID] | None:
    """Extra resource ids a listing must include beyond the scope predicate.

    Returns `None` when the role already reaches everything, so the caller can
    skip the grant lookup entirely.

    A context with no subject gets the empty list, never `None`. The two are
    opposites here - every caller reads `None` as "no filtering needed" - so
    returning it for an anonymous visitor would widen a listing to the whole
    organization at the exact moment it should be narrowed to nothing.
    """
    subject = ctx.user_id
    if subject is None:
        return []
    if ctx.scope_for(perm) is Scope.ALL:
        return None
    if not ctx.key_allows(perm):
        return []
    required = _PERM_MIN_GRANT.get(perm, GrantLevel.READ)
    return await resource_grant_repo.list_shared_ids(
        db,
        organization_id=ctx.organization_id,
        subject_user_id=subject,
        resource_type=resource_type.key,
        minimum_level=required,
        **(
            {"excluded_levels": frozenset({GrantLevel.READ})}
            if resource_type is AGENT and perm is Perm.AGENTS_RUN
            else {}
        ),
    )


async def member_context(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID
) -> AuthContext | None:
    """`user_id` as the member they are now, or `None` when they are not an active one.

    For a run acting for a member: what it does in the organization is done with the
    role they hold at the moment of the call, not the one they held when the run
    began, so someone removed or deactivated mid-conversation stops acting through it
    at once. Read through `member_repo.get_active` for the reason `publisher_context`
    gives. Unlike that function this never stands anyone in: no member, no context.
    """
    member = await member_repo.get_active(db, organization_id=organization_id, user_id=user_id)
    user = await user_repo.get_by_id(db, user_id) if member is not None else None
    if member is None or user is None:
        return None
    return AuthContext(
        user_id=user_id,
        organization_id=organization_id,
        role=member.role,
        is_app_admin=user.is_app_admin,
    )


async def decider_context(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID
) -> AuthContext | None:
    """`user_id` as their own request was, for work done on their behalf afterwards.

    Rebuilt the way `get_auth_context` builds a console request's context: the
    user must exist and be active, the membership is read with `member_repo.get`
    (not `get_active`, which the request does not use), and an app admin who is no
    member is still accepted, with no role - they hold every permission anyway.
    `None` when none of that holds. A continuation a person's decision started
    runs as exactly who made it, no more and no less.
    """
    user = await user_repo.get_by_id(db, user_id)
    if user is None or not user.is_active:
        return None
    membership = await member_repo.get(db, organization_id=organization_id, user_id=user_id)
    if membership is None and not user.is_app_admin:
        return None
    return AuthContext(
        user_id=user_id,
        organization_id=organization_id,
        role=membership.role if membership else "",
        is_app_admin=user.is_app_admin,
    )


async def acting_member(
    db: AsyncSession, organization_id: UUID | None, user_id: str | None
) -> AuthContext | None:
    """The member a run acts for, with the role they hold now - or `None` when the run
    acts for no member, or they are no longer an active one.

    :func:`member_context` for a run's own identifiers, which arrive as text, or not at
    all: a capability that acts in the organization on a member's behalf - a table
    write, a workflow started, a page bound to data - acts as who they are at the
    moment of the call, so someone removed mid-conversation stops acting through it at
    once.
    """
    if organization_id is None or user_id is None:
        return None
    try:
        member_id = UUID(user_id)
    except ValueError:
        return None
    return await member_context(db, organization_id=organization_id, user_id=member_id)


async def publisher_context(
    db: AsyncSession,
    *,
    organization_id: UUID,
    publisher_user_id: UUID | None,
    channel_identity_id: UUID | None = None,
) -> AuthContext:
    """The role a turn nobody can name runs under: whoever published the surface.

    A widget on somebody's site, a hosted page behind a link, an agent bound to a
    Slack channel - on all three the person in front of it is anonymous or is a chat
    account with no platform user behind it, and a run still takes a subject: the
    role is what resolves what the agent may reach. So it is the member who
    published, which is both the honest record and the only answer available.

    **`viewer` when they are no longer a member, when their account has been
    deactivated, and when there is no publisher recorded at all.** Their departure
    must not silently *widen* what a public surface reaches, and neither must a row
    old enough to predate the column naming who made it. That is the whole reason
    this function exists rather than the two call sites reading a membership each: it
    was written twice - once for `agent_embeds.owner_user_id` and once for
    `agent_exposures.created_by_user_id` - and two copies of an authorization
    decision is one that gets fixed once (#640).

    Deactivation counts as no longer a member, which is why this reads
    `member_repo.get_active` rather than `get`: the membership row survives a
    deactivation, so the plain read left a deactivated Owner's widget, hosted page
    and channel binding running turns at their full authority - an account refused
    on every path a person signs in through, still spending the organization's
    budget.

    `channel_identity_id` is a *different* fact and is only passed through: it
    records who **asked**, while the role comes from who **published**. Merging them
    would make a channel run claim the sender's authority, which is exactly what an
    unlinked sender does not have.
    """
    role = OrgRoleName.VIEWER.value
    if publisher_user_id is not None:
        membership = await member_repo.get_active(
            db, organization_id=organization_id, user_id=publisher_user_id
        )
        if membership is not None:
            role = membership.role
    return AuthContext(
        user_id=publisher_user_id,
        organization_id=organization_id,
        role=role,
        channel_identity_id=channel_identity_id,
        # `user_id` is the publisher standing in for an asker nobody signed in as, so
        # per-user memory must refuse rather than attribute their note to the owner (#788).
        subject_is_publisher_fallback=True,
    )


def agent_context(
    *,
    organization_id: UUID,
    agent_id: UUID,
    channel_identity_id: UUID | None = None,
    grants: Iterable[tuple[ResourceType, UUID, GrantLevel]] = (),
) -> AuthContext:
    """A context for a run that is the agent itself, acting as no member.

    It has no subject and no role, so it holds no permission: it reaches exactly
    the rows in `grants`, plus `use` on its own agent so the agent can be run. A
    run that answers somebody with no account of their own takes this rather than
    a member's standing, so the person's turn never borrows a role the publisher
    holds.

    Synchronous and reads nothing: the caller names the grants, typically the
    tables the agent's spec lists. `channel_identity_id` is passed through to
    record who asked and decides nothing, as in :func:`publisher_context`.
    """
    held = {(AGENT.key, agent_id, GrantLevel.USE.value)}
    held.update(
        (resource_type.key, resource_id, level.value)
        for resource_type, resource_id, level in grants
    )
    return replace(
        AuthContext.anonymous(organization_id),
        channel_identity_id=channel_identity_id,
        subject_is_publisher_fallback=True,
        principal_agent_id=agent_id,
        agent_grants=frozenset(held),
    )
