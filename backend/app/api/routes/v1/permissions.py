"""Permission introspection routes.

The frontend reads these to decide what to show. They are a convenience for the
UI and nothing more - the server re-checks every permission on the endpoint that
performs the action, so a client that ignores this API gains nothing.
"""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request, status

from app import __version__
from app.api.deps import ApiKeySvc, Auth, CustomRoleSvc, require
from app.api.public_api import PUBLIC
from app.core.permissions import (
    DEPLOYMENT_ADMIN_SCOPE,
    NOT_IN_CUSTOM_ROLES,
    RESOURCE_PERMS,
    ROLE_PERMS,
    Perm,
)
from app.schemas.custom_role import (
    CustomRoleCreate,
    CustomRoleList,
    CustomRoleRead,
    CustomRoleUpdate,
)
from app.schemas.permissions import (
    MyPermissions,
    PermissionEntry,
    PlatformContextRead,
    RoleCatalog,
    RoleDefinition,
)
from app.services.api_key import KeyCaller
from app.services.authz import PrincipalService

router = APIRouter(dependencies=[PUBLIC])


@router.get("/me/platform-context", response_model=PlatformContextRead)
async def get_platform_context(request: Request, ctx: Auth) -> Any:
    """Versioned MCP feature discovery, distinct from effective authorization.

    Null scopes means a signed-in console session, not an unrestricted token.
    A token reports only its granted scopes; all routes still recheck access.
    """
    caller = getattr(request.state, "api_key_caller", None)
    return PlatformContextRead(
        server_version=__version__,
        mcp_contract_version=2,
        organization_id=ctx.organization_id,
        user_id=ctx.user_id,
        authentication=caller.surface if isinstance(caller, KeyCaller) else "session",
        granted_scopes=(
            sorted(
                [
                    *(perm.value for perm in ctx.key_scopes),
                    *(
                        [DEPLOYMENT_ADMIN_SCOPE]
                        if isinstance(caller, KeyCaller) and caller.deployment_admin_granted
                        else []
                    ),
                ]
            )
            if ctx.key_scopes is not None
            else None
        ),
        deployment_admin=PrincipalService.app_admin_bypass_for(ctx),
        features=[
            "dependency_setup",
            "quality_lifecycle",
            "knowledge_sync",
            "solution_bundles",
            "bounded_disclosure",
            "prepared_solutions",
            "account_preferences",
            "platform_tool_policies",
            "administration",
            "deployment_admin_oauth",
        ],
    )


@router.get("/me/permissions", response_model=MyPermissions)
async def get_my_permissions(ctx: Auth, api_keys: ApiKeySvc, roles: CustomRoleSvc) -> Any:
    """Effective permissions for the caller in the active organization."""
    custom = await roles.held(ctx)
    return MyPermissions(
        organization_id=str(ctx.organization_id),
        user_id=str(ctx.user_id),
        role=ctx.active_member_role or "",
        custom_role_id=custom.id if custom else None,
        custom_role_name=custom.name if custom else None,
        is_app_admin=ctx.account_is_app_admin,
        permissions=[
            PermissionEntry(permission=perm.value, scope=scope.value)
            for perm, scope in sorted(
                PrincipalService.effective_permissions(ctx).items(), key=lambda kv: kv[0].value
            )
        ],
        run_agent_id=await api_keys.run_agent_id(ctx),
    )


@router.get("/roles/catalog", response_model=RoleCatalog)
async def get_role_catalog(ctx: Auth, roles: CustomRoleSvc) -> Any:
    """The full permission catalog, what each built-in role bundles, and the
    organization's own custom roles.

    Readable by any member: it describes what roles mean, not the
    organization's data, and the Users & Roles page needs it to render a matrix
    even for someone who cannot change roles.
    """
    return RoleCatalog(
        all_permissions=sorted(perm.value for perm in Perm),
        resource_permissions=sorted(perm.value for perm in RESOURCE_PERMS),
        roles=[
            *(
                RoleDefinition(
                    name=role,
                    permissions=[
                        PermissionEntry(permission=perm.value, scope=scope.value)
                        for perm, scope in sorted(perms.items(), key=lambda kv: kv[0].value)
                    ],
                )
                for role, perms in ROLE_PERMS.items()
            ),
            *(
                RoleDefinition(
                    name=custom.name,
                    permissions=custom.permissions,
                    custom_role_id=custom.id,
                    description=custom.description,
                    holder_count=custom.holder_count,
                    version=custom.version,
                )
                for custom in await roles.list_roles(ctx)
            ),
        ],
        not_in_custom_roles=sorted(perm.value for perm in NOT_IN_CUSTOM_ROLES),
        can_manage_roles=await roles.may_manage(ctx),
    )


@router.get(
    "/roles/custom",
    response_model=CustomRoleList,
    dependencies=[Depends(require(Perm.MEMBERS_VIEW))],
)
async def list_custom_roles(ctx: Auth, roles: CustomRoleSvc) -> Any:
    """The organization's custom roles, with how many members hold each."""
    items = await roles.list_roles(ctx)
    return CustomRoleList(items=items, total=len(items))


@router.post(
    "/roles/custom",
    response_model=CustomRoleRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require(Perm.ROLES_MANAGE))],
)
async def create_custom_role(data: CustomRoleCreate, ctx: Auth, roles: CustomRoleSvc) -> Any:
    """Define a custom role. Only Owner and Admin, signed in as themselves; the role
    must stay strictly below the creator's own and may not administer roles or members."""
    return await roles.create(ctx, data)


@router.patch(
    "/roles/custom/{role_id}",
    response_model=CustomRoleRead,
    dependencies=[Depends(require(Perm.ROLES_MANAGE))],
)
async def update_custom_role(
    role_id: UUID, data: CustomRoleUpdate, ctx: Auth, roles: CustomRoleSvc
) -> Any:
    """Apply the supplied fields to the role. Pass expected_version from the catalog
    to reject a stale edit with 409. Holders see changes from their next request.
    """
    return await roles.update(ctx, role_id, data)


@router.delete(
    "/roles/custom/{role_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    dependencies=[Depends(require(Perm.ROLES_MANAGE))],
)
async def delete_custom_role(role_id: UUID, ctx: Auth, roles: CustomRoleSvc) -> None:
    """Delete a custom role nobody holds, no pending invitation offers and no mapping
    or the deployment default hands out (409 names what still points at it)."""
    await roles.delete(ctx, role_id)
