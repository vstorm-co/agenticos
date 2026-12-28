"""Schemas for the permission catalog and a member's effective permissions."""

from uuid import UUID

from app.schemas.base import BaseSchema


class PlatformContextRead(BaseSchema):
    """Connection metadata only; no bearer, session cookie or credential value."""

    server_version: str
    mcp_contract_version: int
    organization_id: UUID
    user_id: UUID | None
    authentication: str
    granted_scopes: list[str] | None
    features: list[str]
    deployment_admin: bool = False


class PermissionEntry(BaseSchema):
    """One permission the caller holds, and how far it reaches."""

    permission: str
    scope: str


class MyPermissions(BaseSchema):
    """What the caller may do in one organization.

    The frontend uses this to hide actions that would be refused anyway. It is
    a convenience, never the enforcement point - every endpoint re-checks.
    """

    organization_id: str
    user_id: str
    role: str
    custom_role_id: UUID | None = None
    """The custom role the caller holds when `role` is `custom`."""
    custom_role_name: str | None = None
    is_app_admin: bool
    permissions: list[PermissionEntry]
    run_agent_id: UUID | None = None
    """The agent whose run this credential was minted for; null for a signed-in
    session, a key a person issued and an MCP client."""


class RoleDefinition(BaseSchema):
    """A role and the permissions it bundles: built-in, or one of the organization's own."""

    name: str
    permissions: list[PermissionEntry]
    custom_role_id: UUID | None = None
    """Set for a custom role, whose `name` is the organization's label for it."""
    description: str | None = None
    version: str | None = None
    holder_count: int | None = None
    """How many members hold a custom role; null for a built-in one."""


class RoleCatalog(BaseSchema):
    """Every permission the platform defines, and how roles compose them.

    Drives the Users & Roles matrix. Roles can only ever recombine
    `all_permissions`; clients cannot invent new ones.
    """

    all_permissions: list[str]
    resource_permissions: list[str]
    roles: list[RoleDefinition]
    not_in_custom_roles: list[str] = []
    """Permissions a custom role may never hold - administering roles and members, and
    deleting the organization, stay with Owner and Admin."""
    can_manage_roles: bool = False
    """Whether the caller may create, change and delete custom roles here."""
