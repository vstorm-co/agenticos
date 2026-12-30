"""Custom roles: who may define them, what they may hold, and who may hand them out.

Owner and Admin - `roles:manage`, which a custom role can never hold - define a
role from the permission catalog at any scope, never wider than their own role,
and never with :data:`NOT_IN_CUSTOM_ROLES`. Every change is made by a person in
their own name: not by an API key, an MCP client or under impersonation, because
a role definition is the widest escalation lever in an organization.

A change reaches everyone holding the role from their next request, because the
permissions are read with each membership rather than copied onto it. A role
somebody holds, a pending invitation offers, a mapping hands out or new accounts
are given cannot be deleted.

Authority is read off the requester's *membership*, the same way assigning a
built-in role is: an application administrator's deployment-wide bypass does not
reach role management in an organization where their own role does not.
"""

import hashlib
import json
from collections.abc import AsyncGenerator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import current_impersonator, record_audit
from app.core.exceptions import (
    AlreadyExistsError,
    AuthorizationError,
    ConflictError,
    InUseError,
    NotFoundError,
)
from app.core.field_errors import refused_field
from app.core.permissions import (
    CUSTOM_ROLE,
    RESOURCE_PERMS,
    ROLE_PERMS,
    OrgRoleName,
    Perm,
    Scope,
    outranks,
    parse_role_perms,
    role_perms_of,
)
from app.db.models.custom_role import CustomRole
from app.db.models.organization import Invitation, OrganizationMember
from app.repositories import custom_role_repo, member_repo
from app.schemas.custom_role import CustomRoleCreate, CustomRoleRead, CustomRoleUpdate
from app.schemas.permissions import PermissionEntry
from app.services.authz import (
    Action,
    AuthorizationService,
    CustomRoleAssignTarget,
    CustomRoleDefinitionTarget,
    CustomRoleManageTarget,
)
from app.services.authz.types import Principal, Reason


def _version(role: CustomRole) -> str:
    """Identify the editable fields, independent of JSONB order and holder counts."""
    fields = json.dumps([role.name, role.description, role.permissions], sort_keys=True)
    return hashlib.sha256(fields.encode()).hexdigest()


@dataclass(frozen=True)
class RoleChoice:
    """A role somebody is about to be given: a built-in one, or a custom one by id."""

    role: str
    custom_role_id: UUID | None
    perms: Mapping[Perm, Scope]
    label: str


def member_perms(member: OrganizationMember) -> dict[Perm, Scope]:
    """What a membership's role holds, built-in or custom, without any app-admin bypass."""
    return role_perms_of(member.role, member.role_perms)


def entries(perms: Mapping[Perm, Scope]) -> list[PermissionEntry]:
    return [
        PermissionEntry(permission=perm.value, scope=scope.value)
        for perm, scope in sorted(perms.items(), key=lambda item: item[0].value)
    ]


async def resolve_choice(
    db: AsyncSession, *, organization_id: UUID, role: str, custom_role_id: UUID | None
) -> RoleChoice:
    """The role a request names, checked to exist in this organization.

    `role` is a built-in name, or `custom` together with `custom_role_id`.

    Raises:
        BadRequestError: For `custom` without an id or an id without `custom`, an
            unknown built-in name, or a custom role that is not this organization's.
    """
    if role == CUSTOM_ROLE:
        if custom_role_id is None:
            raise refused_field("custom_role_id", "Choose which custom role to give.")
        custom = await custom_role_repo.get(db, custom_role_id, organization_id=organization_id)
        if custom is None:
            raise refused_field("custom_role_id", "That role is not one of this organization's.")
        return RoleChoice(
            role=CUSTOM_ROLE,
            custom_role_id=custom.id,
            perms=parse_role_perms(custom.permissions),
            label=custom.name,
        )
    if custom_role_id is not None:
        raise refused_field("custom_role_id", "A custom role is chosen with the role `custom`.")
    if role not in ROLE_PERMS:
        raise refused_field("role", "Choose one of the organization's roles.")
    return RoleChoice(role=role, custom_role_id=None, perms=ROLE_PERMS[role], label=role)


def may_assign(assigner: Mapping[Perm, Scope], choice: RoleChoice) -> bool:
    """Whether a holder of `assigner` may hand out `choice`.

    The role must be one `assigner` strictly outranks, as for every built-in role,
    and a custom role takes `roles:manage` as well: deciding what somebody may do
    with a role the organization made up is Owner's and Admin's, never something
    `members:manage` alone reaches.
    """
    if choice.custom_role_id is not None and Perm.ROLES_MANAGE not in assigner:
        return False
    return outranks(assigner, choice.perms)


def may_hand_out(ctx: Principal, choice: RoleChoice) -> bool:
    """Ask the engine whether `ctx` may hand out `choice`."""
    return (
        AuthorizationService()
        .decide(
            ctx,
            Action.ROLES_ASSIGN,
            CustomRoleAssignTarget(
                organization_id=ctx.organization_id,
                custom_role_id=choice.custom_role_id,
                perms=dict(choice.perms),
            ),
        )
        .allowed
    )


def choice_of(role: str, custom_role: CustomRole | None) -> RoleChoice:
    """A stored role reference - a membership's, an invitation's or a mapping's - as a choice.

    A `custom` reference whose role did not load grants nothing.
    """
    if role == CUSTOM_ROLE:
        return RoleChoice(
            role=CUSTOM_ROLE,
            custom_role_id=custom_role.id if custom_role else None,
            perms=parse_role_perms(custom_role.permissions) if custom_role else {},
            label=custom_role.name if custom_role else CUSTOM_ROLE,
        )
    return RoleChoice(role=role, custom_role_id=None, perms=ROLE_PERMS.get(role, {}), label=role)


def ctx_role_perms(ctx: Principal) -> dict[Perm, Scope]:
    """What the caller's role holds, without the app-admin bypass or a key's narrowing:
    the same ceiling a membership read gives, for a service that only has a context."""
    return role_perms_of(ctx.active_member_role or "", ctx.role_perms)


def label_of(member: OrganizationMember | Invitation) -> str:
    """How a membership or invitation names its role: a custom role's own name, or the built-in one."""
    if member.role == CUSTOM_ROLE and member.custom_role is not None:
        return member.custom_role.name
    return member.role


def role_snapshot(holder: OrganizationMember | Invitation) -> dict[str, str]:
    """Keep the original role key and retain a readable identity after rename or deletion."""
    details = {"role": holder.role}
    if holder.role == CUSTOM_ROLE:
        details.update(custom_role_id=str(holder.custom_role_id), custom_role_name=label_of(holder))
    return details


def _ceiling_error(held: Mapping[Perm, Scope], perms: Mapping[Perm, Scope]) -> AuthorizationError:
    return AuthorizationError(
        message="A role you define or change must stay below your own",
        details={
            "wider_than_yours": sorted(
                perm.value for perm, scope in perms.items() if held.get(perm, Scope.NONE) < scope
            )
        },
    )


def _require_below(ctx: Principal, held: Mapping[Perm, Scope], perms: Mapping[Perm, Scope]) -> None:
    decision = AuthorizationService().decide(
        ctx,
        Action.ROLES_DEFINE,
        CustomRoleDefinitionTarget(
            organization_id=ctx.organization_id,
            held=dict(held),
            existing=dict(perms),
        ),
    )
    if not decision.allowed:
        raise _ceiling_error(held, perms)


class CustomRoleService:
    """Define, change and delete an organization's custom roles."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def _manager(self, ctx: Principal) -> dict[Perm, Scope]:
        """The requester's own role, once they are shown to be allowed to manage roles."""
        impersonating = current_impersonator() is not None
        membership = None
        if ctx.user_id is not None and ctx.api_key_id is None and not impersonating:
            membership = await member_repo.get(
                self.db, organization_id=ctx.organization_id, user_id=ctx.user_id
            )
        held = member_perms(membership) if membership is not None else {}
        decision = AuthorizationService(self.db).decide(
            ctx,
            Action.ROLES_MANAGE,
            CustomRoleManageTarget(
                organization_id=ctx.organization_id,
                held=held,
                impersonating=impersonating,
            ),
        )
        if decision.reason is Reason.SESSION_REQUIRED:
            raise AuthorizationError(
                message="Roles are changed by a signed-in person in their own name",
                details={"authentication": "session_required"},
            )
        if not decision.allowed:
            raise AuthorizationError(
                message="Managing roles requires roles:manage",
                details={"permission": Perm.ROLES_MANAGE.value},
            )
        return held

    async def _read(self, role: CustomRole, holders: int) -> CustomRoleRead:
        return CustomRoleRead(
            version=_version(role),
            id=role.id,
            organization_id=role.organization_id,
            name=role.name,
            description=role.description,
            permissions=entries(parse_role_perms(role.permissions)),
            holder_count=holders,
            created_at=role.created_at,
            updated_at=role.updated_at,
        )

    async def held(self, ctx: Principal) -> CustomRole | None:
        """The custom role the caller holds here, if any."""
        if ctx.user_id is None:
            return None
        membership = await member_repo.get(
            self.db, organization_id=ctx.organization_id, user_id=ctx.user_id
        )
        return membership.custom_role if membership is not None else None

    async def may_manage(self, ctx: Principal) -> bool:
        """Whether the caller passes the checks :meth:`create` makes before the definition."""
        try:
            await self._manager(ctx)
        except AuthorizationError:
            return False
        return True

    async def list_roles(self, ctx: Principal) -> list[CustomRoleRead]:
        """Every custom role in the organization, for any member: like the built-in
        catalog, it describes what a role means, not anybody's data."""
        counts = await custom_role_repo.holder_counts(self.db, ctx.organization_id)
        return [
            await self._read(role, counts.get(role.id, 0))
            for role in await custom_role_repo.list_for_org(self.db, ctx.organization_id)
        ]

    async def _get(self, ctx: Principal, role_id: UUID) -> CustomRole:
        role = await custom_role_repo.get(
            self.db, role_id, organization_id=ctx.organization_id, for_update=True
        )
        if role is None:
            raise NotFoundError(message="Role not found", details={"role_id": role_id})
        return role

    def _definition(
        self, ctx: Principal, held: Mapping[Perm, Scope], requested: Mapping[str, str]
    ) -> dict[Perm, Scope]:
        """A requested set of permissions, checked against the catalog and the requester."""
        known = {perm.value: perm for perm in Perm}
        perms: dict[Perm, Scope] = {}
        for name, scope_name in requested.items():
            perm = known.get(name)
            if perm is None:
                raise refused_field(f"permissions.{name}", "This permission does not exist.")
            blocked = AuthorizationService(self.db).decide(
                ctx,
                Action.ROLES_DEFINE,
                CustomRoleDefinitionTarget(
                    organization_id=ctx.organization_id,
                    held=dict(held),
                    requested={perm: Scope.ALL},
                ),
            )
            if blocked.reason is Reason.NOT_IN_CUSTOM_ROLES:
                raise refused_field(
                    f"permissions.{name}",
                    "Administering roles and members and deleting the organization stay "
                    "with Owner and Admin.",
                )
            scope = Scope(scope_name)
            if perm not in RESOURCE_PERMS and scope is not Scope.ALL:
                raise refused_field(
                    f"permissions.{name}", "This permission is on or off; give it `all`."
                )
            perms[perm] = scope
        decision = AuthorizationService(self.db).decide(
            ctx,
            Action.ROLES_DEFINE,
            CustomRoleDefinitionTarget(
                organization_id=ctx.organization_id,
                held=dict(held),
                requested=perms,
            ),
        )
        if not decision.allowed:
            raise _ceiling_error(held, perms)
        return perms

    async def _name_free(self, ctx: Principal, name: str, *, excluding: UUID | None) -> None:
        if name.lower() in {role.value for role in OrgRoleName} | {CUSTOM_ROLE}:
            raise refused_field("name", "That is the name of a built-in role.")
        taken = await custom_role_repo.get_by_name(
            self.db, name, organization_id=ctx.organization_id
        )
        if taken is not None and taken.id != excluding:
            raise AlreadyExistsError(
                message="A role with this name already exists", details={"name": name}
            )

    @asynccontextmanager
    async def _claim_name(self, name: str) -> AsyncGenerator[None]:
        """A simultaneous writer can take the name after the friendly preflight."""
        try:
            async with self.db.begin_nested():
                yield
        except IntegrityError as exc:
            constraint = getattr(exc.orig, "constraint_name", None) or getattr(
                getattr(exc.orig, "__cause__", None), "constraint_name", None
            )
            if constraint != "uq_custom_role_org_name":
                raise
            raise AlreadyExistsError(
                message="A role with this name already exists", details={"name": name}
            ) from exc

    async def create(self, ctx: Principal, data: CustomRoleCreate) -> CustomRoleRead:
        held = await self._manager(ctx)
        perms = self._definition(ctx, held, data.permissions)
        await self._name_free(ctx, data.name, excluding=None)
        stored = {perm.value: scope.value for perm, scope in perms.items()}
        async with self._claim_name(data.name):
            role = await custom_role_repo.create(
                self.db,
                organization_id=ctx.organization_id,
                name=data.name,
                description=data.description,
                permissions=stored,
                created_by_user_id=ctx.user_id,
            )
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="custom_role.created",
            target_type="custom_role",
            target_id=str(role.id),
            details={"name": role.name, "permissions": stored},
        )
        return await self._read(role, 0)

    async def update(self, ctx: Principal, role_id: UUID, data: CustomRoleUpdate) -> CustomRoleRead:
        """Change a role. Its current definition must stay below the requester as
        well, so nobody reshapes a role they could not have made."""
        held = await self._manager(ctx)
        role = await self._get(ctx, role_id)
        before = dict(role.permissions)
        _require_below(ctx, held, parse_role_perms(before))
        if data.expected_version is not None and data.expected_version != _version(role):
            raise ConflictError(
                message="This role changed while you were editing it. Reopen it to review the latest permissions.",
                details={"role_id": str(role.id)},
            )
        changes = data.model_fields_set
        name = data.name if "name" in changes and data.name is not None else role.name
        if name != role.name:
            await self._name_free(ctx, name, excluding=role.id)
        perms = (
            self._definition(ctx, held, data.permissions)
            if "permissions" in changes and data.permissions is not None
            else parse_role_perms(before)
        )
        after = {perm.value: scope.value for perm, scope in perms.items()}
        description = data.description if "description" in changes else role.description
        async with self._claim_name(name):
            updated = await custom_role_repo.update(
                self.db, role, name=name, description=description, permissions=after
            )
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="custom_role.updated",
            target_type="custom_role",
            target_id=str(role.id),
            details={"name": name, "permissions_before": before, "permissions_after": after},
        )
        counts = await custom_role_repo.holder_counts(self.db, ctx.organization_id)
        return await self._read(updated, counts.get(updated.id, 0))

    async def delete(self, ctx: Principal, role_id: UUID) -> None:
        """Delete a role nobody holds, nothing offers and nothing hands out.

        Raises:
            InUseError: Naming what still points at it, so it can be moved first.
        """
        held = await self._manager(ctx)
        role = await self._get(ctx, role_id)
        _require_below(ctx, held, parse_role_perms(role.permissions))
        usage = await custom_role_repo.usage(self.db, role.id)
        if usage.in_use:
            raise InUseError(
                message="Move everyone and everything off this role before deleting it",
                details=usage._asdict(),
            )
        await custom_role_repo.delete(self.db, role)
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="custom_role.deleted",
            target_type="custom_role",
            target_id=str(role_id),
            details={"name": role.name, "permissions": dict(role.permissions)},
        )
