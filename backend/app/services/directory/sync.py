"""Reconciling a person's memberships with what their directory says, at sign-in.

Every organization's directory group mappings are read against the groups the
identity provider reported, and the person's *directory-managed* memberships are
made to match: joined where a mapping names them, given the mapped role, put in
the mapped groups - and taken out again where no mapping names them any more.

Four rules keep that from undoing anybody's decision:

- **Manual memberships stay manual.** A membership an administrator created
  or took over (`source = manual`) keeps its role whatever the directory says;
  a group membership added by hand stays when the directory would remove it.
- **An owner is never demoted or removed by it.** Ownership moves through
  `transfer_ownership` and nothing else, and a directory that dropped the owner
  from a group must not leave an organization without one.
- **No mapping can make an owner.** The schema refuses `owner` as a mapped role.
- **A personal organization is never joined.** `list_matching` excludes them.

An Admin mapping takes precedence. Otherwise the mapping with the highest
`priority` wins, and among equals the first of `ROLE_PRECEDENCE`, a custom role
after every built-in one. Roles are not totally ordered by authority - `builder`
and `operator` each hold something the other does not, and a custom role can be
anything - so the order is stated rather than derived, and it is written down in
`docs/directory.md`.

The sync runs in the sign-in's own transaction: the memberships it writes commit
with the session they are for, or not at all.
"""

import asyncio
import logging
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, replace
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.permissions import (
    CUSTOM_ROLE,
    ROLE_PERMS,
    OrgRoleName,
    Perm,
    RoleGrants,
    Scope,
    covers_permissions,
    role_perms_of,
)
from app.db.models.custom_role import CustomRole
from app.db.models.directory_mapping import DirectoryGroupMapping
from app.db.models.organization import MembershipSource, OrganizationMember, custom_role_grants
from app.repositories import directory_mapping_repo, group_repo, member_repo
from app.services.member import end_membership
from app.services.proactive import ProactiveService
from app.services.room import RoomService

logger = logging.getLogger(__name__)

#: Which role wins when one person matches several mappings in one organization.
ROLE_PRECEDENCE: tuple[OrgRoleName, ...] = (
    OrgRoleName.ADMIN,
    OrgRoleName.BUILDER,
    OrgRoleName.OPERATOR,
    OrgRoleName.MEMBER,
    OrgRoleName.VIEWER,
)


def normalize_groups(groups: Iterable[str]) -> frozenset[str]:
    """Directory groups the way mappings store them: trimmed and case-folded."""
    return frozenset(folded for group in groups if (folded := group.strip().casefold()))


@dataclass(frozen=True)
class MappedRole:
    """A role a mapping hands out, or a membership holds, as the sync compares them."""

    role: str
    custom_role_id: UUID | None = None
    priority: int = 0
    grants: RoleGrants | None = None
    name: str | None = None

    @property
    def label(self) -> str:
        """How the audit trail names it: a custom role by its own name."""
        return self.name or self.role

    def perms(self) -> dict[Perm, Scope]:
        return role_perms_of(self.role, self.grants)

    def same_role(self, other: MappedRole) -> bool:
        return (self.role, self.custom_role_id) == (other.role, other.custom_role_id)


def mapped_role(
    role: str | None, custom_role: CustomRole | None, priority: int = 0
) -> MappedRole | None:
    """A mapping's role, or None for a Discord mapping that only places people in a group."""
    if role is None:
        return None
    return MappedRole(
        role=role,
        custom_role_id=custom_role.id if role == CUSTOM_ROLE and custom_role else None,
        priority=priority,
        grants=custom_role_grants(role, custom_role),
        name=custom_role.name if role == CUSTOM_ROLE and custom_role else None,
    )


def held_role(membership: OrganizationMember) -> MappedRole:
    """The role a membership holds now."""
    held = mapped_role(membership.role, membership.custom_role)
    assert held is not None
    return held


def _precedence(role: MappedRole) -> tuple[int, int, int, str]:
    built_in = [precedence.value for precedence in ROLE_PRECEDENCE]
    rank = built_in.index(role.role) if role.role in built_in else len(built_in)
    # Only an owner can grant Admin. A lower mapping added by a peer
    # must never displace that grant, even with a higher priority.
    return (
        0 if role.role == OrgRoleName.ADMIN else 1,
        -role.priority,
        rank,
        str(role.custom_role_id or ""),
    )


def winning_role(mapped: Iterable[MappedRole]) -> MappedRole:
    """The role several matching mappings resolve to: Admin, then the highest priority, then
    `ROLE_PRECEDENCE`, a custom role after the built-in ones.

    Shared with the Discord sync (#2569) for each source's matching mappings.
    Directory ownership takes priority separately when both sources admit.
    """
    candidates = [
        role
        for role in mapped
        if role.custom_role_id is not None
        or (role.role in ROLE_PERMS and role.role != OrgRoleName.OWNER)
    ]
    if candidates:
        return min(candidates, key=_precedence)
    # A mapping row holding a role outside the catalog - the schema forbids it,
    # so this is a row written some other way. The least a member can hold.
    logger.warning(
        "directory_mapping_unknown_role", extra={"roles": sorted(role.role for role in mapped)}
    )
    return MappedRole(role=OrgRoleName.VIEWER.value)


def retained_role(
    previous: MappedRole, confirmed: MappedRole | None, unread: frozenset[MappedRole]
) -> MappedRole | None:
    """Keep only authority both the prior role and an unread mapping could justify.

    Builder and operator are not ordered by authority, nor is a custom role
    against anything. A candidate is any role - built-in, the prior one or the
    unread one - whose permissions both sides cover. Keep the prior assignment
    when two different roles grant the same authority. Proven grants may still
    promote. Uncertain grants never add permissions.
    """
    candidates = {confirmed} if confirmed is not None else set()
    built_in = [MappedRole(role=name) for name in ROLE_PERMS if name != OrgRoleName.OWNER]
    held = previous.perms()
    for role in unread:
        offered = role.perms()
        if offered == held:
            candidates.add(replace(previous, priority=role.priority))
            continue
        for candidate in [*built_in, previous, role]:
            required = candidate.perms()
            if covers_permissions(held, required) and covers_permissions(offered, required):
                candidates.add(candidate)
    return winning_role(candidates) if candidates else None


class DirectorySyncService:
    """Applies the organizations' directory group mappings to one person."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def admits(self, groups: Iterable[str]) -> bool:
        """Whether any organization maps one of these groups.

        A match is an invitation: somebody holding `members:manage` and
        `roles:manage` decided that everyone in that group belongs in their
        organization. `check_may_register` reads it the way it reads one.
        """
        return bool(
            await directory_mapping_repo.list_matching(
                self.db, external_groups=normalize_groups(groups)
            )
        )

    async def apply(self, user_id: UUID, groups: Iterable[str], *, provider: str) -> None:
        """Make the person's directory-managed memberships match `groups`.

        Args:
            user_id: Who signed in.
            groups: The groups the identity provider reported for them, verbatim.
            provider: Which sign-in reported them (`ldap`, `oidc`), for the audit trail.
        """
        from app.services.channels.discord_roles import DiscordRoleSync

        matched = await directory_mapping_repo.list_matching(
            self.db, external_groups=normalize_groups(groups)
        )
        by_organization: dict[UUID, list[DirectoryGroupMapping]] = defaultdict(list)
        for mapping in matched:
            by_organization[mapping.organization_id].append(mapping)

        for organization_id, mappings in sorted(by_organization.items()):
            await self._place(
                user_id,
                organization_id,
                winning_role(
                    mapped_role(mapping.role, mapping.custom_role, mapping.priority)
                    or MappedRole(role=OrgRoleName.VIEWER.value)
                    for mapping in mappings
                ),
                provider=provider,
            )
            await self._sync_groups(
                user_id,
                organization_id,
                {mapping.group_id for mapping in mappings if mapping.group_id is not None},
                provider=provider,
            )

        handover_deadline = asyncio.get_running_loop().time() + 10
        for membership in await member_repo.list_for_user_by_source(
            self.db, user_id=user_id, source=MembershipSource.DIRECTORY
        ):
            if membership.organization_id in by_organization:
                continue
            if membership.role == OrgRoleName.OWNER:
                continue
            grant = await DiscordRoleSync(self.db).membership_grant(
                membership.organization_id, user_id, deadline=handover_deadline
            )
            # Discord was read without a row lock. Re-read ownership under the lock:
            # an administrator may have taken this membership over during that call.
            membership = await member_repo.get(
                self.db,
                organization_id=membership.organization_id,
                user_id=user_id,
                for_update=True,
            )
            if (
                membership is None
                or membership.source != MembershipSource.DIRECTORY
                or membership.role == OrgRoleName.OWNER
            ):
                continue
            role = (
                retained_role(held_role(membership), grant.role, grant.unread_roles)
                if grant.uncertain
                else grant.role
            )
            if role is not None:
                previous = held_role(membership).label
                # Discord owns even an uncertain handover so its sweep retries it
                # without requiring another directory sign-in.
                await member_repo.update_role(
                    self.db,
                    membership,
                    role=role.role,
                    custom_role_id=role.custom_role_id,
                    source=MembershipSource.DISCORD,
                )
                await self._audit(
                    "directory.member_handed_to_discord",
                    user_id,
                    membership.organization_id,
                    {
                        "from": previous,
                        "to": role.label,
                        "provider": provider,
                        "certainty": "unconfirmed" if grant.uncertain else "confirmed",
                    },
                )
                continue
            await end_membership(self.db, membership, actor_user_id=None)
            await self._audit(
                "directory.member_removed",
                user_id,
                membership.organization_id,
                {"role": held_role(membership).label, "provider": provider},
            )

        for organization_id in await group_repo.organizations_with_directory_groups(
            self.db, user_id=user_id
        ):
            if organization_id not in by_organization:
                await self._sync_groups(user_id, organization_id, set(), provider=provider)

    async def _place(
        self, user_id: UUID, organization_id: UUID, role: MappedRole, *, provider: str
    ) -> None:
        """Join the organization with `role`, or bring a directory-managed role up to date."""
        membership = await member_repo.get(
            self.db, organization_id=organization_id, user_id=user_id, for_update=True
        )
        if membership is None:
            try:
                async with self.db.begin_nested():
                    await member_repo.create(
                        self.db,
                        organization_id=organization_id,
                        user_id=user_id,
                        role=role.role,
                        custom_role_id=role.custom_role_id,
                        source=MembershipSource.DIRECTORY,
                    )
            except IntegrityError:
                # A second sign-in by the same person got there first, and its
                # membership says what this one would have.
                logger.info("directory_member_created_concurrently")
                return
            await RoomService(self.db).join_global(organization_id, user_id)
            await ProactiveService(self.db).queue_welcome(organization_id, user_id)
            await self._audit(
                "directory.member_added",
                user_id,
                organization_id,
                {"role": role.label, "provider": provider},
            )
            return
        if membership.role == OrgRoleName.OWNER or membership.source == MembershipSource.MANUAL:
            return
        if membership.source == MembershipSource.DISCORD:
            previous = held_role(membership).label
            await member_repo.update_role(
                self.db,
                membership,
                role=role.role,
                custom_role_id=role.custom_role_id,
                source=MembershipSource.DIRECTORY,
            )
            await self._audit(
                "directory.member_taken_over",
                user_id,
                organization_id,
                {"from": previous, "to": role.label, "provider": provider},
            )
            return
        if held_role(membership).same_role(role):
            return
        previous = held_role(membership).label
        await member_repo.update_role(
            self.db, membership, role=role.role, custom_role_id=role.custom_role_id
        )
        await self._audit(
            "directory.role_changed",
            user_id,
            organization_id,
            {"from": previous, "to": role.label, "provider": provider},
        )

    async def _sync_groups(
        self, user_id: UUID, organization_id: UUID, wanted: set[UUID], *, provider: str
    ) -> None:
        """Add the directory group memberships `wanted` names and drop the ones it does not."""
        current = await group_repo.list_memberships_in_org(
            self.db, organization_id=organization_id, user_id=user_id
        )
        held = {member.group_id for member in current}
        for member in current:
            if member.source == MembershipSource.DIRECTORY and member.group_id not in wanted:
                await group_repo.remove_member(self.db, member)
                await self._audit(
                    "directory.group_left",
                    user_id,
                    organization_id,
                    {"group_id": str(member.group_id), "provider": provider},
                )
        for group_id in sorted(wanted - held):
            try:
                async with self.db.begin_nested():
                    await group_repo.add_member(
                        self.db,
                        group_id=group_id,
                        user_id=user_id,
                        source=MembershipSource.DIRECTORY,
                        added_by_user_id=None,
                    )
            except IntegrityError:
                logger.info("directory_group_member_created_concurrently")
                continue
            await self._audit(
                "directory.group_joined",
                user_id,
                organization_id,
                {"group_id": str(group_id), "provider": provider},
            )

    async def _audit(
        self, action: str, user_id: UUID, organization_id: UUID, details: dict[str, str]
    ) -> None:
        """Record a change the sync made, attributed to the sign-in that caused it."""
        await record_audit(
            self.db,
            actor_user_id=user_id,
            organization_id=organization_id,
            action=action,
            target_type="member",
            target_id=str(user_id),
            details=details,
        )
