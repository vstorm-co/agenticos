"""Custom roles: an organization's own named sets of permissions."""

from typing import NamedTuple
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.custom_role import CustomRole
from app.db.models.deployment_settings import DeploymentSettings
from app.db.models.directory_mapping import DirectoryGroupMapping
from app.db.models.discord_role_mapping import DiscordRoleMapping
from app.db.models.organization import Invitation, InvitationStatus, OrganizationMember


class RoleUsage(NamedTuple):
    """Everything still pointing at a custom role, which keeps it from being deleted."""

    members: int
    pending_invitations: int
    directory_mappings: int
    discord_mappings: int
    deployment_default: bool

    @property
    def in_use(self) -> bool:
        return bool(
            self.members
            or self.pending_invitations
            or self.directory_mappings
            or self.discord_mappings
            or self.deployment_default
        )


async def get(
    db: AsyncSession, role_id: UUID, *, organization_id: UUID, for_update: bool = False
) -> CustomRole | None:
    """One of the organization's custom roles; another organization's is not found."""
    query = select(CustomRole).where(
        CustomRole.id == role_id, CustomRole.organization_id == organization_id
    )
    if for_update:
        # Membership lookups can already have populated the session's identity map.
        query = query.with_for_update().execution_options(populate_existing=True)
    return await db.scalar(query)


async def get_by_name(db: AsyncSession, name: str, *, organization_id: UUID) -> CustomRole | None:
    return await db.scalar(
        select(CustomRole).where(
            CustomRole.organization_id == organization_id,
            func.lower(CustomRole.name) == func.lower(name),
        )
    )


async def list_for_org(db: AsyncSession, organization_id: UUID) -> list[CustomRole]:
    result = await db.execute(
        select(CustomRole)
        .where(CustomRole.organization_id == organization_id)
        .order_by(func.lower(CustomRole.name))
    )
    return list(result.scalars().all())


async def names_holding(
    db: AsyncSession, organization_id: UUID, *, permission: str, scopes: list[str]
) -> list[str]:
    """Names of the organization's custom roles holding `permission` at one of `scopes`."""
    result = await db.execute(
        select(CustomRole.name)
        .where(
            CustomRole.organization_id == organization_id,
            CustomRole.permissions[permission].astext.in_(scopes),
        )
        .order_by(func.lower(CustomRole.name))
    )
    return list(result.scalars().all())


async def holder_counts(db: AsyncSession, organization_id: UUID) -> dict[UUID, int]:
    """How many members hold each of the organization's custom roles."""
    result = await db.execute(
        select(OrganizationMember.custom_role_id, func.count())
        .where(
            OrganizationMember.organization_id == organization_id,
            OrganizationMember.custom_role_id.is_not(None),
        )
        .group_by(OrganizationMember.custom_role_id)
    )
    return {row[0]: row[1] for row in result.all() if row[0] is not None}


async def usage(db: AsyncSession, role_id: UUID) -> RoleUsage:
    """What still points at a role. A spent or revoked invitation does not count:
    nobody can accept it any more, so it is deleted with the role."""
    members = await db.scalar(
        select(func.count()).where(OrganizationMember.custom_role_id == role_id)
    )
    pending = await db.scalar(
        select(func.count()).where(
            Invitation.custom_role_id == role_id,
            Invitation.status == InvitationStatus.PENDING.value,
            Invitation.expires_at > func.now(),
        )
    )
    directory = await db.scalar(
        select(func.count()).where(DirectoryGroupMapping.custom_role_id == role_id)
    )
    discord = await db.scalar(
        select(func.count()).where(DiscordRoleMapping.custom_role_id == role_id)
    )
    default = await db.scalar(
        select(func.count()).where(
            DeploymentSettings.default_organization_custom_role_id == role_id
        )
    )
    return RoleUsage(
        members=members or 0,
        pending_invitations=pending or 0,
        directory_mappings=directory or 0,
        discord_mappings=discord or 0,
        deployment_default=bool(default),
    )


async def create(
    db: AsyncSession,
    *,
    organization_id: UUID,
    name: str,
    description: str | None,
    permissions: dict[str, str],
    created_by_user_id: UUID | None,
) -> CustomRole:
    role = CustomRole(
        organization_id=organization_id,
        name=name,
        description=description,
        permissions=permissions,
        created_by_user_id=created_by_user_id,
    )
    db.add(role)
    await db.flush()
    await db.refresh(role)
    return role


async def update(
    db: AsyncSession,
    role: CustomRole,
    *,
    name: str,
    description: str | None,
    permissions: dict[str, str],
) -> CustomRole:
    role.name = name
    role.description = description
    role.permissions = permissions
    await db.flush()
    await db.refresh(role)
    return role


async def delete(db: AsyncSession, role: CustomRole) -> None:
    """Delete a role together with the invitations nobody can accept any more.

    Callers check :func:`usage` first; the `RESTRICT` references refuse anything
    still pointing at it.
    """
    spent = await db.execute(
        select(Invitation).where(
            Invitation.custom_role_id == role.id,
            or_(
                Invitation.status != InvitationStatus.PENDING.value,
                Invitation.expires_at <= func.now(),
            ),
        )
    )
    for invitation in spent.unique().scalars().all():
        await db.delete(invitation)
    await db.flush()
    await db.delete(role)
    await db.flush()
