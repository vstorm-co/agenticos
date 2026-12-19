"""Resource-level access resolution - where role scopes and grants combine.

A role says how much of a resource *type* a member reaches (:class:`Scope`); a
grant says what they may do with one specific row. Effective access is the
better of the two, never the worse:

    effective = max(role scope, grant on this resource)

so sharing a single agent with a Viewer works without promoting them, and a
Builder's org-wide view is not taken away by the absence of a grant.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import AuthContext, Perm, Scope
from app.db.models.resource_grant import GRANT_ORDER, GrantLevel, Visibility
from app.db.models.skill import Skill
from app.db.models.workflow_run import WorkflowRun
from app.repositories import project as project_repo
from app.repositories import resource_grant_repo


def _principal_service():
    from app.services.authz.principals import PrincipalService

    return PrincipalService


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
    return not protected or _principal_service().scope_for(ctx, Perm.AGENTS_EDIT) is Scope.ALL


def _agent_allows(
    ctx: AuthContext, resource: OwnedResource, perm: Perm, resource_type: ResourceType
) -> bool:
    """Whether an agent principal's grants reach this row at the level `perm` needs.

    Everything else with no subject is refused: only a context built by
    :meth:`PrincipalService.for_agent_identity` carries `principal_agent_id`, and its grants are matched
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

    if _scope_allows(_principal_service().scope_for(ctx, perm), resource, subject):
        return True

    required = _PERM_MIN_GRANT.get(perm)
    if required is None or not _principal_service().key_allows(ctx, perm):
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
    if _principal_service().holds(ctx, Perm.RUNS_VIEW):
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

    scope = _principal_service().scope_for(ctx, perm)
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
    if _principal_service().scope_for(ctx, perm) is Scope.ALL:
        return None
    if not _principal_service().key_allows(ctx, perm):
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
