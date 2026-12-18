"""Schemas for an organization's custom roles."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints

from app.schemas.base import BaseSchema
from app.schemas.permissions import PermissionEntry

RoleName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
GrantedScope = Literal["own", "shared", "team", "all"]


class CustomRoleCreate(BaseSchema):
    name: RoleName
    description: str | None = Field(default=None, max_length=500)
    permissions: dict[str, GrantedScope] = Field(
        default_factory=dict,
        description="`{permission: scope}`. A global permission takes `all`.",
    )


class CustomRoleUpdate(BaseSchema):
    """A change to a custom role. Everyone holding it is affected from their next request."""

    expected_version: str | None = Field(
        default=None,
        description="Version from the role catalog. A stale version returns 409 without applying changes.",
    )
    name: RoleName | None = None
    description: str | None = Field(default=None, max_length=500)
    permissions: dict[str, GrantedScope] | None = None


class CustomRoleRead(BaseSchema):
    version: str
    id: UUID
    organization_id: UUID
    name: str
    description: str | None = None
    permissions: list[PermissionEntry]
    holder_count: int = 0
    created_at: datetime
    updated_at: datetime | None = None


class CustomRoleList(BaseSchema):
    items: list[CustomRoleRead]
    total: int
