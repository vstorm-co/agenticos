"""Resource-level access resolution - where role scopes and grants combine.

A role says how much of a resource *type* a member reaches (:class:`Scope`); a
grant says what they may do with one specific row. Effective access is the
better of the two, never the worse:

    effective = max(role scope, grant on this resource)

so sharing a single agent with a Viewer works without promoting them, and a
Builder's org-wide view is not taken away by the absence of a grant.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import Perm, Scope
from app.db.models.resource_grant import GrantLevel, Visibility
from app.db.models.workflow_run import WorkflowRun
from app.repositories import project as project_repo

if TYPE_CHECKING:
    from app.services.authz.types import Principal


def _principal_service():
    from app.services.authz.principals import PrincipalService

    return PrincipalService


class OwnedResource(Protocol):
    """The shape every shareable resource has: an owner and a visibility.

    `organization_id` is optional because one of the tables that satisfies this
    protocol has it nullable - `knowledge_bases`, inherited from the generator.
    Nothing here treats `None` as a wildcard: row checks compare it to the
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


def platform_skill_write_allowed(principal: Principal, name: str) -> bool:
    """Bundled instructions are part of the shipped assistants' authority boundary."""
    from app.services import skill_library
    from app.services.authz.policies import current_scope

    protected = (
        name in {entry.name for entry in skill_library.library()}
        or name in skill_library.architect_names()
    )
    return not protected or current_scope(principal, Perm.AGENTS_EDIT) is Scope.ALL


async def can_read_workflow_task(db: AsyncSession, ctx: Principal, run: WorkflowRun) -> bool:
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
    if project is None:
        return False
    from app.services.authz import Action, AuthorizationService, ProjectTarget

    decision = await AuthorizationService(db).authorize(
        ctx,
        Action.PROJECTS_VIEW,
        ProjectTarget(project_id=project.id, row=project),
    )
    return decision.allowed
