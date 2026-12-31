"""Custom roles against a real database.

What only Postgres can say: that a membership carrying `custom` must name its role
and nothing else may, that a held role cannot be deleted, that the role's
permissions arrive with the membership so an edit reaches the holder's next
context, and that "who holds this permission" finds a custom role by what it
holds rather than by its name.
"""

import asyncio
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.audit import set_impersonator
from app.core.exceptions import (
    AlreadyExistsError,
    AuthorizationError,
    BadRequestError,
    ConflictError,
    InUseError,
    NotFoundError,
)
from app.core.permissions import CUSTOM_ROLE, ROLE_PERMS, Perm, Scope
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.custom_role import CustomRole
from app.db.models.directory_mapping import DirectoryGroupMapping
from app.db.models.organization import Invitation, Organization, OrganizationMember
from app.db.models.user import User
from app.repositories import (
    custom_role_repo,
    deployment_settings_repo,
    member_repo,
    organization_repo,
)
from app.schemas.custom_role import CustomRoleCreate, CustomRoleUpdate
from app.schemas.deployment_settings import DeploymentSettingsUpdate
from app.services.authz import PrincipalService
from app.services.authz.types import Credential, Execution, Principal
from app.services.custom_role import (
    CustomRoleService,
    choice_of,
    ctx_role_perms,
    label_of,
    may_assign,
    resolve_choice,
)
from app.services.deployment_settings import DeploymentSettingsService
from app.services.invitation import InvitationService
from app.services.member import MemberService
from app.services.session import SessionService

pytestmark = [pytest.mark.anyio, pytest.mark.security]

AUDITOR = {"agents:view": "all", "runs:view": "all", "audit:read": "all"}


@contextmanager
def impersonating(impersonator_id: uuid.UUID) -> Iterator[None]:
    set_impersonator(impersonator_id)
    try:
        yield
    finally:
        set_impersonator(None)


async def _user(db) -> User:
    user = User(id=uuid.uuid4(), email=f"{uuid.uuid4().hex}@example.com", is_active=True)
    db.add(user)
    await db.flush()
    return user


async def _org(db) -> tuple[Organization, User]:
    owner = await _user(db)
    org = Organization(
        id=uuid.uuid4(),
        name="Acme",
        slug=f"acme-{uuid.uuid4().hex[:8]}",
        created_by_user_id=owner.id,
        is_personal=False,
    )
    db.add(org)
    await db.flush()
    db.add(OrganizationMember(organization_id=org.id, user_id=owner.id, role="owner"))
    await db.flush()
    return org, owner


async def _member(db, org: Organization, role: str = "member") -> User:
    user = await _user(db)
    db.add(OrganizationMember(organization_id=org.id, user_id=user.id, role=role))
    await db.flush()
    return user


def _ctx(org: Organization, user: User, role: str, **kwargs) -> Principal:
    kwargs = dict(kwargs)
    if "is_app_admin" in kwargs:
        kwargs["account_is_app_admin"] = kwargs.pop("is_app_admin")
    if "role" in kwargs:
        kwargs["active_member_role"] = kwargs.pop("role")
    kwargs.setdefault("account_is_app_admin", False)
    kwargs.setdefault("execution", Execution.REQUEST)
    kwargs.setdefault("credential", Credential.SESSION)
    kwargs.setdefault("impersonator_id", None)
    kwargs.setdefault("key_scopes", None)
    kwargs.setdefault("deployment_admin_granted", False)
    return Principal(user_id=user.id, organization_id=org.id, active_member_role=role, **kwargs)


async def _auditor(db, org: Organization, owner: User):
    return await CustomRoleService(db).create(
        _ctx(org, owner, "owner"), CustomRoleCreate(name="Auditor", permissions=AUDITOR)
    )


class TestDefiningARole:
    async def test_an_owner_defines_one_and_it_is_audited(self, db):
        org, owner = await _org(db)
        role = await _auditor(db, org, owner)

        assert {(entry.permission, entry.scope) for entry in role.permissions} == {
            ("agents:view", "all"),
            ("runs:view", "all"),
            ("audit:read", "all"),
        }
        entry = await db.scalar(
            select(AppAdminAuditLog).where(AppAdminAuditLog.action == "custom_role.created")
        )
        assert entry is not None and entry.details["permissions"] == AUDITOR

    @pytest.mark.parametrize("held", ["roles:manage", "members:manage", "org:delete"])
    async def test_administering_roles_and_members_is_never_a_custom_role(self, db, held):
        org, owner = await _org(db)
        with pytest.raises(BadRequestError):
            await CustomRoleService(db).create(
                _ctx(org, owner, "owner"),
                CustomRoleCreate(name="Deputy", permissions={held: "all"}),
            )

    async def test_an_admin_defines_roles_below_their_own(self, db):
        org, _owner = await _org(db)
        admin = await _member(db, org, "admin")
        created = await CustomRoleService(db).create(
            _ctx(org, admin, "admin"),
            CustomRoleCreate(name="Ops", permissions={"approvals:decide": "all"}),
        )
        assert created.name == "Ops"

    async def test_nobody_reshapes_a_role_wider_than_their_own(self, db, monkeypatch):
        """The ceiling is the editor's own role, checked before and after the change."""
        org, owner = await _org(db)
        role = await _auditor(db, org, owner)
        monkeypatch.setitem(
            ROLE_PERMS,
            "admin",
            {Perm.ROLES_MANAGE: Scope.ALL, Perm.AGENTS_VIEW: Scope.SHARED},
        )
        admin = await _member(db, org, "admin")
        with pytest.raises(AuthorizationError):
            await CustomRoleService(db).update(
                _ctx(org, admin, "admin"), role.id, CustomRoleUpdate(name="Renamed")
            )

    async def test_a_builder_cannot_manage_roles(self, db):
        org, _owner = await _org(db)
        builder = await _member(db, org, "builder")
        with pytest.raises(AuthorizationError):
            await CustomRoleService(db).create(
                _ctx(org, builder, "builder"),
                CustomRoleCreate(name="Viewerish", permissions={"agents:view": "shared"}),
            )

    async def test_an_app_admin_without_the_role_cannot_manage_roles_here(self, db):
        """Role management reads the membership, not the deployment-wide bypass."""
        org, _owner = await _org(db)
        member = await _member(db, org, "member")
        with pytest.raises(AuthorizationError):
            await CustomRoleService(db).create(
                _ctx(org, member, "member", is_app_admin=True),
                CustomRoleCreate(name="Anything", permissions={"agents:view": "all"}),
            )

    async def test_an_api_key_cannot_define_a_role(self, db):
        org, owner = await _org(db)
        with pytest.raises(AuthorizationError):
            await CustomRoleService(db).create(
                _ctx(org, owner, "owner", api_key_id=uuid.uuid4()),
                CustomRoleCreate(name="Keyed", permissions={"agents:view": "all"}),
            )

    async def test_nobody_defines_a_role_while_impersonated(self, db):
        org, owner = await _org(db)
        with impersonating(uuid.uuid4()), pytest.raises(AuthorizationError):
            await CustomRoleService(db).create(
                _ctx(org, owner, "owner"),
                CustomRoleCreate(name="Borrowed", permissions={"agents:view": "all"}),
            )

    async def test_only_catalog_permissions_are_accepted(self, db):
        org, owner = await _org(db)
        with pytest.raises(BadRequestError):
            await CustomRoleService(db).create(
                _ctx(org, owner, "owner"),
                CustomRoleCreate(name="Invented", permissions={"agents:teleport": "all"}),
            )

    async def test_a_global_permission_is_on_or_off(self, db):
        org, owner = await _org(db)
        with pytest.raises(BadRequestError):
            await CustomRoleService(db).create(
                _ctx(org, owner, "owner"),
                CustomRoleCreate(name="Half", permissions={"budgets:manage": "own"}),
            )

    async def test_a_built_in_name_is_refused(self, db):
        org, owner = await _org(db)
        with pytest.raises(BadRequestError):
            await CustomRoleService(db).create(
                _ctx(org, owner, "owner"), CustomRoleCreate(name="Admin", permissions={})
            )


class TestHoldingARole:
    async def test_the_holder_gets_exactly_the_roles_permissions_and_edits_propagate(self, db):
        org, owner = await _org(db)
        role = await _auditor(db, org, owner)
        person = await _member(db, org, "viewer")
        changed, *_ = await MemberService(db).change_role(
            org.id, person.id, CUSTOM_ROLE, _ctx(org, owner, "owner"), custom_role_id=role.id
        )
        assert changed.custom_role is not None and changed.custom_role.name == "Auditor"

        ctx = await PrincipalService(db).for_member(organization_id=org.id, user_id=person.id)
        assert ctx is not None and ctx.active_member_role == CUSTOM_ROLE
        assert PrincipalService.effective_permissions(ctx) == {
            Perm.AGENTS_VIEW: Scope.ALL,
            Perm.RUNS_VIEW: Scope.ALL,
            Perm.AUDIT_READ: Scope.ALL,
        }

        await CustomRoleService(db).update(
            _ctx(org, owner, "owner"),
            role.id,
            CustomRoleUpdate(permissions={"agents:view": "shared"}),
        )
        org_id, person_id = org.id, person.id
        # As the holder's next request sees it: nothing cached on the membership.
        db.expire_all()
        ctx = await PrincipalService(db).for_member(organization_id=org_id, user_id=person_id)
        assert ctx is not None and PrincipalService.effective_permissions(ctx) == {
            Perm.AGENTS_VIEW: Scope.SHARED
        }

    async def test_who_holds_a_permission_finds_a_custom_role_by_what_it_holds(self, db):
        org, owner = await _org(db)
        approver_role = await CustomRoleService(db).create(
            _ctx(org, owner, "owner"),
            CustomRoleCreate(name="Approver", permissions={"approvals:decide": "all"}),
        )
        approver = await _member(db, org, "viewer")
        await MemberService(db).change_role(
            org.id,
            approver.id,
            CUSTOM_ROLE,
            _ctx(org, owner, "owner"),
            custom_role_id=approver_role.id,
        )
        await _member(db, org, "builder")

        deciders = await member_repo.list_member_ids_holding(
            db, organization_id=org.id, perm=Perm.APPROVALS_DECIDE
        )
        assert set(deciders) == {owner.id, approver.id}

    async def test_a_custom_role_is_given_only_in_person(self, db):
        org, owner = await _org(db)
        role = await _auditor(db, org, owner)
        person = await _member(db, org)
        with pytest.raises(AuthorizationError):
            await MemberService(db).change_role(
                org.id,
                person.id,
                CUSTOM_ROLE,
                _ctx(org, owner, "owner", api_key_id=uuid.uuid4()),
                custom_role_id=role.id,
            )

    async def test_another_organizations_role_cannot_be_given(self, db):
        org, owner = await _org(db)
        other, other_owner = await _org(db)
        foreign = await _auditor(db, other, other_owner)
        person = await _member(db, org)
        with pytest.raises(BadRequestError):
            await MemberService(db).change_role(
                org.id, person.id, CUSTOM_ROLE, _ctx(org, owner, "owner"), custom_role_id=foreign.id
            )
        with pytest.raises(NotFoundError):
            await CustomRoleService(db).delete(_ctx(org, owner, "owner"), foreign.id)

    async def test_an_invitation_admits_with_the_custom_role(self, db):
        org, owner = await _org(db)
        role = await _auditor(db, org, owner)
        invite = await InvitationService(db).create_link(
            org.id, CUSTOM_ROLE, _ctx(org, owner, "owner"), custom_role_id=role.id
        )
        # Read right after the write, the way the route names the role in its reply.
        assert invite.custom_role is not None and invite.custom_role.name == "Auditor"
        newcomer = await _user(db)
        await InvitationService(db).accept(invite.token, accepting_user_id=newcomer.id)
        membership = await member_repo.get(db, organization_id=org.id, user_id=newcomer.id)
        assert membership is not None and membership.custom_role_id == role.id


class TestDeletingARole:
    async def test_a_custom_default_tracks_the_role_until_the_organization_is_deleted(self, db):
        org, owner = await _org(db)
        ctx = _ctx(org, owner, "owner")
        role = await _auditor(db, org, owner)
        second = await CustomRoleService(db).create(
            ctx, CustomRoleCreate(name="Reader", permissions={"agents:view": "all"})
        )
        service = DeploymentSettingsService(db)
        await service.update(
            actor_user_id=owner.id,
            data=DeploymentSettingsUpdate(
                default_organization_id=org.id,
                default_organization_role=CUSTOM_ROLE,
                default_organization_custom_role_id=role.id,
            ),
        )
        with pytest.raises(InUseError):
            await CustomRoleService(db).delete(ctx, role.id)
        await service.update(
            actor_user_id=owner.id,
            data=DeploymentSettingsUpdate(default_organization_custom_role_id=second.id),
        )
        placement = await service.new_account_placement()
        assert placement.role == CUSTOM_ROLE
        assert placement.custom_role_id == second.id
        await organization_repo.delete(db, org)
        row = await deployment_settings_repo.get(db)
        assert row is not None
        assert row.default_organization_id is None
        assert row.default_organization_role == "member"
        assert row.default_organization_custom_role_id is None

    async def test_a_held_role_cannot_be_deleted(self, db):
        org, owner = await _org(db)
        role = await _auditor(db, org, owner)
        person = await _member(db, org)
        await MemberService(db).change_role(
            org.id, person.id, CUSTOM_ROLE, _ctx(org, owner, "owner"), custom_role_id=role.id
        )
        with pytest.raises(InUseError) as refused:
            await CustomRoleService(db).delete(_ctx(org, owner, "owner"), role.id)
        assert refused.value.details["members"] == 1

    async def test_a_pending_invitation_or_a_mapping_keeps_it(self, db):
        org, owner = await _org(db)
        role = await _auditor(db, org, owner)
        await InvitationService(db).create_link(
            org.id, CUSTOM_ROLE, _ctx(org, owner, "owner"), custom_role_id=role.id
        )
        db.add(
            DirectoryGroupMapping(
                organization_id=org.id,
                external_group="cn=audit",
                role=CUSTOM_ROLE,
                custom_role_id=role.id,
            )
        )
        await db.flush()
        with pytest.raises(InUseError) as refused:
            await CustomRoleService(db).delete(_ctx(org, owner, "owner"), role.id)
        assert refused.value.details["pending_invitations"] == 1
        assert refused.value.details["directory_mappings"] == 1

    async def test_an_unused_role_is_deleted(self, db):
        org, owner = await _org(db)
        role = await _auditor(db, org, owner)
        await CustomRoleService(db).delete(_ctx(org, owner, "owner"), role.id)
        assert await CustomRoleService(db).list_roles(_ctx(org, owner, "owner")) == []

    async def test_the_database_itself_refuses_deleting_a_held_role(self, db):
        org, owner = await _org(db)
        role = await _auditor(db, org, owner)
        person = await _member(db, org)
        await MemberService(db).change_role(
            org.id, person.id, CUSTOM_ROLE, _ctx(org, owner, "owner"), custom_role_id=role.id
        )
        from app.db.models.custom_role import CustomRole

        stored = await db.get(CustomRole, role.id)
        with pytest.raises(IntegrityError):
            async with db.begin_nested():
                await db.delete(stored)
                await db.flush()


class TestTheRoleColumnAndItsReferenceAgree:
    async def test_custom_without_a_role_is_refused(self, db):
        org, _owner = await _org(db)
        user = await _user(db)
        with pytest.raises(IntegrityError):
            async with db.begin_nested():
                db.add(OrganizationMember(organization_id=org.id, user_id=user.id, role="custom"))
                await db.flush()

    async def test_a_built_in_role_with_a_reference_is_refused(self, db):
        org, owner = await _org(db)
        role = await _auditor(db, org, owner)
        with pytest.raises(IntegrityError):
            async with db.begin_nested():
                db.add(
                    Invitation(
                        organization_id=org.id,
                        email=None,
                        role="member",
                        custom_role_id=role.id,
                        token=uuid.uuid4().hex,
                        status="pending",
                        expires_at=datetime.now(UTC),
                    )
                )
                await db.flush()


class TestChoosingARole:
    async def test_a_custom_choice_must_name_one_of_the_organizations_roles(self, db):
        org, _owner = await _org(db)
        with pytest.raises(BadRequestError):
            await resolve_choice(db, organization_id=org.id, role=CUSTOM_ROLE, custom_role_id=None)
        with pytest.raises(BadRequestError):
            await resolve_choice(
                db, organization_id=org.id, role="member", custom_role_id=uuid.uuid4()
            )
        with pytest.raises(BadRequestError):
            await resolve_choice(db, organization_id=org.id, role="superuser", custom_role_id=None)
        member = await resolve_choice(
            db, organization_id=org.id, role="member", custom_role_id=None
        )
        assert member.perms == ROLE_PERMS["member"] and member.label == "member"

    async def test_giving_a_custom_role_takes_roles_manage_beyond_the_ceiling(self, db):
        org, owner = await _org(db)
        role = await _auditor(db, org, owner)
        choice = await resolve_choice(
            db, organization_id=org.id, role=CUSTOM_ROLE, custom_role_id=role.id
        )
        everything_but = {perm: Scope.ALL for perm in Perm if perm is not Perm.ROLES_MANAGE}
        assert may_assign(ROLE_PERMS["owner"], choice)
        assert not may_assign(everything_but, choice)

    async def test_a_stored_reference_reads_back_as_a_choice(self, db):
        org, owner = await _org(db)
        role = await _auditor(db, org, owner)
        from app.db.models.custom_role import CustomRole

        stored = await db.get(CustomRole, role.id)
        assert choice_of(CUSTOM_ROLE, stored).label == "Auditor"
        assert "name=Auditor" in repr(stored)
        assert choice_of(CUSTOM_ROLE, None).perms == {}
        assert choice_of("viewer", None).perms == ROLE_PERMS["viewer"]

    async def test_a_context_and_a_membership_name_and_hold_their_role(self, db):
        org, owner = await _org(db)
        role = await _auditor(db, org, owner)
        person = await _member(db, org)
        changed, *_ = await MemberService(db).change_role(
            org.id, person.id, CUSTOM_ROLE, _ctx(org, owner, "owner"), custom_role_id=role.id
        )
        assert label_of(changed) == "Auditor"
        owner_row = await member_repo.get(db, organization_id=org.id, user_id=owner.id)
        assert owner_row is not None and label_of(owner_row) == "owner"
        ctx = _ctx(org, person, CUSTOM_ROLE, role_perms=changed.role_perms)
        assert ctx_role_perms(ctx)[Perm.AUDIT_READ] is Scope.ALL
        service = CustomRoleService(db)
        held = await service.held(_ctx(org, person, CUSTOM_ROLE))
        assert held is not None and held.id == role.id
        assert await service.held(Principal.anonymous(org.id)) is None
        assert await service.may_manage(_ctx(org, owner, "owner"))
        assert not await service.may_manage(_ctx(org, person, CUSTOM_ROLE))


class TestNamingAndFindingRoles:
    async def test_a_name_is_taken_once_per_organization(self, db):
        org, owner = await _org(db)
        role = await _auditor(db, org, owner)
        service = CustomRoleService(db)
        with pytest.raises(AlreadyExistsError):
            await service.create(_ctx(org, owner, "owner"), CustomRoleCreate(name="auditor"))
        other = await service.create(_ctx(org, owner, "owner"), CustomRoleCreate(name="Reader"))
        with pytest.raises(AlreadyExistsError):
            await service.update(
                _ctx(org, owner, "owner"), other.id, CustomRoleUpdate(name="Auditor")
            )
        renamed = await service.update(
            _ctx(org, owner, "owner"), role.id, CustomRoleUpdate(name="Compliance")
        )
        assert renamed.name == "Compliance"
        with pytest.raises(NotFoundError):
            await service.update(_ctx(org, owner, "owner"), uuid.uuid4(), CustomRoleUpdate())

    async def test_the_roles_reading_every_page_are_found_by_what_they_hold(self, db):
        org, owner = await _org(db)
        await CustomRoleService(db).create(
            _ctx(org, owner, "owner"),
            CustomRoleCreate(name="Publisher", permissions={"artifacts:view": "all"}),
        )
        await CustomRoleService(db).create(
            _ctx(org, owner, "owner"),
            CustomRoleCreate(name="Reader", permissions={"artifacts:view": "shared"}),
        )
        assert await custom_role_repo.names_holding(
            db, org.id, permission="artifacts:view", scopes=["all"]
        ) == ["Publisher"]

    async def test_an_expired_link_does_not_wait_for_the_expiration_worker(self, db):
        org, owner = await _org(db)
        ctx = _ctx(org, owner, "owner")
        role = await _auditor(db, org, owner)
        invite = await InvitationService(db).create_link(
            org.id, CUSTOM_ROLE, ctx, custom_role_id=role.id
        )
        invite.expires_at = datetime.now(UTC) - timedelta(days=1)
        await db.flush()
        assert (await custom_role_repo.usage(db, role.id)).pending_invitations == 0
        await CustomRoleService(db).delete(ctx, role.id)
        assert await db.get(Invitation, invite.id) is None

    async def test_the_database_rejects_case_variants_in_the_same_organization(self, db):
        org, owner = await _org(db)
        await _auditor(db, org, owner)
        with pytest.raises(IntegrityError):
            await custom_role_repo.create(
                db,
                organization_id=org.id,
                name="aUDITOR",
                description=None,
                permissions={},
                created_by_user_id=owner.id,
            )

    async def test_a_spent_invitation_goes_with_the_role(self, db):
        org, owner = await _org(db)
        role = await _auditor(db, org, owner)
        invite = await InvitationService(db).create_link(
            org.id, CUSTOM_ROLE, _ctx(org, owner, "owner"), custom_role_id=role.id
        )
        invite.status = "revoked"
        await db.flush()
        await CustomRoleService(db).delete(_ctx(org, owner, "owner"), role.id)
        assert await db.scalar(select(Invitation).where(Invitation.id == invite.id)) is None


async def test_two_editors_cannot_restore_an_old_definition_or_misreport_the_audit(
    db: AsyncSession, engine: AsyncEngine
) -> None:
    org, owner = await _org(db)
    admin = await _member(db, org, "admin")
    role = await _auditor(db, org, owner)
    await db.commit()
    ctx = _ctx(org, admin, "admin")
    async with async_sessionmaker(engine, expire_on_commit=False)() as other:
        stale = await custom_role_repo.get(other, role.id, organization_id=org.id)
        assert stale is not None
        first = await CustomRoleService(db).update(
            _ctx(org, owner, "owner"),
            role.id,
            CustomRoleUpdate(expected_version=role.version, permissions={"agents:view": "own"}),
        )
        await db.commit()
        assert first.version != role.version
        service = CustomRoleService(other)
        with pytest.raises(ConflictError) as conflict:
            await service.update(
                ctx, role.id, CustomRoleUpdate(expected_version=role.version, description="Stale")
            )
        assert conflict.value.status_code == 409
        assert stale.permissions == {"agents:view": "own"}
        assert stale.description is None
        second = await service.update(ctx, role.id, CustomRoleUpdate(description="Current"))
        assert second.permissions == first.permissions
        assert second.description == "Current"
        await other.commit()
    entries = (
        await db.scalars(
            select(AppAdminAuditLog).where(AppAdminAuditLog.action == "custom_role.updated")
        )
    ).all()
    assert len(entries) == 2
    assert all(e.details["permissions_after"] == {"agents:view": "own"} for e in entries)
    assert sum(e.details["permissions_before"] == AUDITOR for e in entries) == 1
    assert sum(e.details["permissions_before"] == {"agents:view": "own"} for e in entries) == 1


@pytest.mark.parametrize("renaming", [False, True])
async def test_competing_role_names_return_one_conflict(
    db: AsyncSession, engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch, renaming: bool
) -> None:
    org, owner = await _org(db)
    ctx = _ctx(org, owner, "owner")
    roles = [
        await CustomRoleService(db).create(ctx, CustomRoleCreate(name=name))
        for name in ("First", "Second")
    ]
    await db.commit()
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    checked = asyncio.Barrier(2)
    original = CustomRoleService._name_free

    async def preflight(
        service: CustomRoleService, ctx: Principal, name: str, *, excluding: uuid.UUID | None
    ) -> None:
        await original(service, ctx, name, excluding=excluding)
        await checked.wait()

    monkeypatch.setattr(CustomRoleService, "_name_free", preflight)

    async def claim(index: int, name: str) -> int:
        async with sessions.begin() as session:
            service = CustomRoleService(session)
            try:
                if renaming:
                    await service.update(ctx, roles[index].id, CustomRoleUpdate(name=name))
                else:
                    await service.create(ctx, CustomRoleCreate(name=name))
            except AlreadyExistsError as exc:
                assert await custom_role_repo.get_by_name(session, name, organization_id=org.id)
                return exc.status_code
            return 200

    async with asyncio.timeout(15):
        assert sorted(await asyncio.gather(claim(0, "Auditor"), claim(1, "auditor"))) == [200, 409]


async def test_other_integrity_errors_are_not_reported_as_name_conflicts(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    org, owner = await _org(db)

    async def unrelated(*args: object, **kwargs: object) -> None:
        raise IntegrityError("insert", {}, ValueError("unrelated"))

    monkeypatch.setattr(custom_role_repo, "create", unrelated)
    with pytest.raises(IntegrityError, match="unrelated"):
        await _auditor(db, org, owner)


async def test_deletion_waits_for_an_inflight_assignment_and_reports_the_holder(
    db: AsyncSession, engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    org, owner = await _org(db)
    role = await _auditor(db, org, owner)
    person = await _member(db, org)
    ctx = _ctx(org, owner, "owner")
    await db.commit()
    await MemberService(db).change_role(org.id, person.id, CUSTOM_ROLE, ctx, custom_role_id=role.id)
    locking = asyncio.Event()
    original = custom_role_repo.get

    async def load(
        session: AsyncSession,
        role_id: uuid.UUID,
        *,
        organization_id: uuid.UUID,
        for_update: bool = False,
    ) -> CustomRole | None:
        assert for_update
        locking.set()
        return await original(
            session, role_id, organization_id=organization_id, for_update=for_update
        )

    monkeypatch.setattr(custom_role_repo, "get", load)

    async def assign() -> None:
        await locking.wait()
        await db.commit()

    async with (
        asyncio.timeout(15),
        async_sessionmaker(engine)() as other,
        asyncio.TaskGroup() as tasks,
    ):
        tasks.create_task(assign())
        with pytest.raises(InUseError) as conflict:
            await CustomRoleService(other).delete(ctx, role.id)
        assert conflict.value.status_code == 409
        assert conflict.value.details["members"] == 1


async def test_custom_role_invites_keep_their_identity_after_rename_and_deletion(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    org, owner = await _org(db)
    ctx = _ctx(org, owner, "owner")
    roles = CustomRoleService(db)
    invites = InvitationService(db)
    mailer = MagicMock(delivers=True)
    mailer.send_invitation = AsyncMock(return_value=MagicMock(accepted=True))
    monkeypatch.setattr("app.services.invitation.get_email_service", lambda: mailer)
    monkeypatch.setattr(SessionService, "has_mailbox_proof", AsyncMock(return_value=True))
    for label in ("QA Lead", "API Reviewer"):
        role = await roles.create(ctx, CustomRoleCreate(name=label, permissions=AUDITOR))
        recipient = await _user(db)
        invitation, _ = await invites.invite(
            org.id, recipient.email, CUSTOM_ROLE, ctx, custom_role_id=role.id
        )
        assert mailer.send_invitation.await_args.kwargs["custom_role_name"] == label
        assert (await invites.preview(invitation.token)).custom_role_name == label
        assert (await invites.received(recipient.id))[0].custom_role_name == label
        link = await invites.create_link(org.id, CUSTOM_ROLE, ctx, custom_role_id=role.id)
        await invites.revoke_by_id(org.id, link.id, ctx)
        await invites.accept(invitation.token, accepting_user_id=recipient.id)
        await roles.update(ctx, role.id, CustomRoleUpdate(name=f"{label} V2"))
        await MemberService(db).remove(org.id, recipient.id, ctx)
        await roles.delete(ctx, role.id)
        saved = (await db.scalars(select(AppAdminAuditLog))).all()
        history = {
            e.action: e.details["custom_role_name"]
            for e in saved
            if (e.details or {}).get("custom_role_id") == str(role.id)
            and e.action != "member.role_changed"
        }
        assert history == {
            "invitation.created": label,
            "invitation.link_created": label,
            "invitation.revoked": label,
            "invitation.accepted": label,
            "member.added": label,
            "member.removed": f"{label} V2",
        }
