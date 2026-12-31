"""Refusals of the group and directory-mapping services, and the small contracts beside them (#1773).

Most of what these services do is proven over a real database in
`tests/integration/test_directory_groups.py`. What is here is what that suite
would need contortions to reach: each refusal, asserted to happen before
anything is written, and the savepoint turning a lost race into a 409.
"""

import uuid
from dataclasses import replace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import AlreadyExistsError, AuthorizationError, NotFoundError
from app.core.permissions import Perm
from app.db.models.directory_mapping import DirectoryGroupMapping
from app.db.models.discord_role_mapping import DiscordRoleMapping
from app.db.models.group import Group, GroupMember
from app.db.models.resource_grant import ResourceGrant
from app.schemas.directory import DirectoryLogin, DirectoryMappingCreate
from app.schemas.group import GroupCreate, GroupUpdate
from app.schemas.resource_grant import ResourceGrantUpsert
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.directory import DirectoryMappingService
from app.services.directory.ldap_directory import _subject
from app.services.group import GroupService

pytestmark = pytest.mark.anyio

ORG, CALLER = uuid.uuid4(), uuid.uuid4()
OWNER = Principal(
    user_id=CALLER,
    organization_id=ORG,
    active_member_role="owner",
    account_is_app_admin=False,
    execution=Execution.REQUEST,
    credential=Credential.SESSION,
    impersonator_id=None,
    key_scopes=None,
    deployment_admin_granted=False,
)


class _Savepoint:
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *exc: object) -> bool:
        return False


def _db() -> MagicMock:
    db = MagicMock()
    db.begin_nested = MagicMock(return_value=_Savepoint())
    return db


def _membership(role: str) -> MagicMock:
    return MagicMock(role=role)


def _race() -> IntegrityError:
    return IntegrityError("insert", {}, Exception())


class TestGroupServiceRefusals:
    @pytest.mark.security
    async def test_an_outsider_is_told_the_organization_does_not_exist(self):
        ctx = Principal(
            user_id=CALLER,
            organization_id=ORG,
            active_member_role="member",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=frozenset(),
            deployment_admin_granted=False,
        )
        with (
            patch("app.services.group.group_repo") as groups,
            pytest.raises(NotFoundError) as refused,
        ):
            await GroupService(_db()).list_groups(ctx)

        assert refused.value.message == "Organization not found"
        groups.list_for_org.assert_not_called()

    @pytest.mark.security
    @pytest.mark.parametrize("role", ["member", "viewer", "builder", "operator"])
    async def test_a_role_without_members_manage_changes_no_group(self, role):
        with (
            patch(
                "app.services.group.member_repo.get", new=AsyncMock(return_value=_membership(role))
            ),
            patch("app.services.group.group_repo") as groups,
            pytest.raises(AuthorizationError),
        ):
            await GroupService(_db()).create(
                Principal(
                    user_id=CALLER,
                    organization_id=ORG,
                    active_member_role=role,
                    account_is_app_admin=False,
                    execution=Execution.REQUEST,
                    credential=Credential.SESSION,
                    impersonator_id=None,
                    key_scopes=None,
                    deployment_admin_granted=False,
                ),
                GroupCreate(name="Finance"),
            )

        groups.create.assert_not_called()

    @pytest.mark.security
    @pytest.mark.parametrize("sets_cap", ["create", "update"])
    async def test_a_key_without_budgets_manage_sets_no_department_cap(self, sets_cap):
        """Codex on #2062: the cap is a budget; a key narrowed to membership work
        reached it through the issuer's whole role."""
        from decimal import Decimal

        from app.core.permissions import Perm
        from app.schemas.group import GroupUpdate

        with (
            patch(
                "app.services.group.member_repo.get",
                new=AsyncMock(return_value=_membership("owner")),
            ),
            patch("app.services.group.group_repo") as groups,
            pytest.raises(AuthorizationError, match="budgets:manage"),
        ):
            service = GroupService(_db())
            membership_key = frozenset({Perm.MEMBERS_MANAGE})
            ctx = Principal(
                user_id=CALLER,
                organization_id=ORG,
                active_member_role="owner",
                account_is_app_admin=False,
                execution=Execution.REQUEST,
                credential=Credential.SESSION,
                impersonator_id=None,
                key_scopes=membership_key,
                deployment_admin_granted=False,
            )
            if sets_cap == "create":
                await service.create(
                    ctx,
                    GroupCreate(name="Finance", monthly_budget_usd=Decimal("10")),
                )
            else:
                await service.update(
                    ctx,
                    uuid.uuid4(),
                    GroupUpdate(monthly_budget_usd=None),
                )

        groups.create.assert_not_called()
        groups.update.assert_not_called()

    @pytest.mark.security
    async def test_a_role_without_members_manage_deletes_no_group(self):
        with (
            patch("app.services.group.group_repo") as groups,
            pytest.raises(AuthorizationError),
        ):
            await GroupService(_db()).delete(
                Principal(
                    user_id=CALLER,
                    organization_id=ORG,
                    active_member_role="builder",
                    account_is_app_admin=False,
                    execution=Execution.REQUEST,
                    credential=Credential.SESSION,
                    impersonator_id=None,
                    key_scopes=None,
                    deployment_admin_granted=False,
                ),
                uuid.uuid4(),
            )

        groups.delete_group.assert_not_called()

    @pytest.mark.security
    async def test_an_app_admin_viewer_may_create_and_delete(self):
        """F-208: manage follows the path-org context, not the stored viewer role."""
        ctx = Principal(
            user_id=CALLER,
            organization_id=ORG,
            active_member_role="viewer",
            account_is_app_admin=True,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        group = MagicMock(id=uuid.uuid4(), name="Finance")
        with (
            patch("app.services.group.group_repo") as groups,
            patch(
                "app.services.group.directory_mapping_repo.list_for_group",
                new=AsyncMock(return_value=[]),
            ),
            patch(
                "app.services.group.discord_role_mapping_repo.list_for_group",
                new=AsyncMock(return_value=[]),
            ),
            patch("app.services.group.MonetaryService") as money,
            patch("app.services.group.set_monetary_terms", new=AsyncMock()),
            patch("app.services.group.record_audit", new=AsyncMock()),
            patch("app.services.tasks.TaskService") as tasks,
        ):
            money.return_value.terms = AsyncMock(return_value={})
            groups.get_by_name = AsyncMock(return_value=None)
            groups.create = AsyncMock(return_value=group)
            groups.get = AsyncMock(return_value=group)
            groups.delete_group = AsyncMock()
            tasks.return_value.purge_scope = AsyncMock()
            created = await GroupService(_db()).create(ctx, GroupCreate(name="Finance"))
            await GroupService(_db()).delete(ctx, group.id)
        assert created is group
        groups.delete_group.assert_awaited_once()

    @pytest.mark.security
    async def test_a_non_member_app_admin_may_create(self):
        """F-208: no membership row is required when the context holds members:manage."""
        ctx = Principal(
            user_id=CALLER,
            organization_id=ORG,
            active_member_role=None,
            account_is_app_admin=True,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        group = MagicMock(id=uuid.uuid4(), name="Finance")
        with (
            patch("app.services.group.member_repo.get", new=AsyncMock(return_value=None)),
            patch("app.services.group.group_repo") as groups,
            patch("app.services.group.MonetaryService") as money,
            patch("app.services.group.set_monetary_terms", new=AsyncMock()),
            patch("app.services.group.record_audit", new=AsyncMock()),
        ):
            money.return_value.terms = AsyncMock(return_value={})
            groups.get_by_name = AsyncMock(return_value=None)
            groups.create = AsyncMock(return_value=group)
            assert await GroupService(_db()).create(ctx, GroupCreate(name="Finance")) is group

    async def test_a_group_of_another_organization_is_not_found(self):
        with (
            patch(
                "app.services.group.member_repo.get",
                new=AsyncMock(return_value=_membership("owner")),
            ),
            patch("app.services.group.group_repo.get", new=AsyncMock(return_value=None)),
            pytest.raises(NotFoundError),
        ):
            await GroupService(_db()).delete(OWNER, uuid.uuid4())

    async def test_a_lost_create_race_is_a_conflict(self):
        with (
            patch(
                "app.services.group.member_repo.get",
                new=AsyncMock(return_value=_membership("owner")),
            ),
            patch("app.services.group.group_repo") as groups,
            pytest.raises(AlreadyExistsError),
        ):
            groups.get_by_name = AsyncMock(return_value=None)
            groups.create = AsyncMock(side_effect=_race())
            await GroupService(_db()).create(OWNER, GroupCreate(name="Finance"))

    async def test_a_lost_rename_race_is_a_conflict(self):
        group = MagicMock(id=uuid.uuid4(), name="Ops", description=None)
        with (
            patch(
                "app.services.group.member_repo.get",
                new=AsyncMock(return_value=_membership("owner")),
            ),
            patch("app.services.group.group_repo") as groups,
            pytest.raises(AlreadyExistsError),
        ):
            groups.get = AsyncMock(return_value=group)
            groups.get_by_name = AsyncMock(return_value=None)
            groups.update = AsyncMock(side_effect=_race())
            await GroupService(_db()).update(OWNER, group.id, GroupUpdate(name="Finance"))

    async def test_a_lost_add_race_is_a_conflict(self):
        group = MagicMock(id=uuid.uuid4())
        with (
            patch(
                "app.services.group.member_repo.get",
                new=AsyncMock(return_value=_membership("owner")),
            ),
            patch("app.services.group.group_repo") as groups,
            pytest.raises(AlreadyExistsError),
        ):
            groups.get = AsyncMock(return_value=group)
            groups.get_member = AsyncMock(return_value=None)
            groups.add_member = AsyncMock(side_effect=_race())
            await GroupService(_db()).add_member(ORG, group.id, uuid.uuid4(), OWNER)

    async def test_adding_someone_already_added_by_hand_changes_nothing(self):
        group = MagicMock(id=uuid.uuid4())
        row = (MagicMock(source="manual"), "a@x", None)
        with (
            patch(
                "app.services.group.member_repo.get",
                new=AsyncMock(return_value=_membership("owner")),
            ),
            patch("app.services.group.group_repo") as groups,
            patch("app.services.group.record_audit", new=AsyncMock()) as audit,
        ):
            groups.get = AsyncMock(return_value=group)
            groups.get_member = AsyncMock(return_value=row[0])
            groups.set_member_source = AsyncMock()
            groups.get_member_row = AsyncMock(return_value=row)
            assert await GroupService(_db()).add_member(ORG, group.id, uuid.uuid4(), OWNER) == row

        groups.set_member_source.assert_not_awaited()
        audit.assert_not_awaited()

    async def test_a_membership_that_vanished_before_it_was_read_back_is_not_found(self):
        group = MagicMock(id=uuid.uuid4())
        with (
            patch(
                "app.services.group.member_repo.get",
                new=AsyncMock(return_value=_membership("owner")),
            ),
            patch("app.services.group.group_repo") as groups,
            patch("app.services.group.record_audit", new=AsyncMock()),
            pytest.raises(NotFoundError),
        ):
            groups.get = AsyncMock(return_value=group)
            groups.get_member = AsyncMock(return_value=None)
            groups.add_member = AsyncMock()
            groups.get_member_row = AsyncMock(return_value=None)
            await GroupService(_db()).add_member(ORG, group.id, uuid.uuid4(), OWNER)

    async def test_removing_someone_who_is_not_in_the_group_is_not_found(self):
        with (
            patch(
                "app.services.group.member_repo.get",
                new=AsyncMock(return_value=_membership("owner")),
            ),
            patch("app.services.group.group_repo") as groups,
            pytest.raises(NotFoundError),
        ):
            groups.get = AsyncMock(return_value=MagicMock(id=uuid.uuid4()))
            groups.get_member = AsyncMock(return_value=None)
            await GroupService(_db()).remove_member(ORG, uuid.uuid4(), uuid.uuid4(), OWNER)


@pytest.mark.security
async def test_a_key_without_members_manage_cannot_change_a_group_even_for_its_lead():
    """Codex on #2062: the issuer's lead standing must not reach through a narrowed key."""
    key = Principal(
        user_id=CALLER,
        organization_id=ORG,
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.API_KEY,
        impersonator_id=None,
        key_scopes=frozenset({Perm.AGENTS_VIEW}),
        deployment_admin_granted=False,
        api_key_id=uuid.uuid4(),
    )
    with (
        patch(
            "app.services.group.member_repo.get",
            new=AsyncMock(return_value=_membership("owner")),
        ),
        patch("app.services.group.group_repo") as groups,
        pytest.raises(AuthorizationError, match="members:manage"),
    ):
        groups.get_member = AsyncMock(return_value=MagicMock(is_lead=True))
        await GroupService(_db()).add_member(ORG, uuid.uuid4(), uuid.uuid4(), key)


@pytest.mark.security
@pytest.mark.parametrize("role", ["owner", "admin"])
@pytest.mark.parametrize("offered", ["member", "builder", "operator"])
async def test_directory_mapping_key_checks_the_assigners_membership(
    role: str, offered: str
) -> None:
    ctx = Principal(
        user_id=CALLER,
        organization_id=ORG,
        active_member_role=role,
        api_key_id=uuid.uuid4(),
        key_scopes=frozenset({Perm.MEMBERS_MANAGE, Perm.ROLES_MANAGE}),
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        deployment_admin_granted=False,
    )
    mapping = DirectoryGroupMapping(
        id=uuid.uuid4(), organization_id=ORG, external_group="g", role=offered
    )
    service = DirectoryMappingService(_db())
    with (
        patch("app.services.directory.mappings.directory_mapping_repo") as mappings,
        patch(
            "app.services.directory.mappings.organization_repo.get_by_id",
            new=AsyncMock(return_value=MagicMock(is_personal=False)),
        ),
        patch("app.services.directory.mappings.record_audit", new=AsyncMock()),
    ):
        mappings.get_by_external_group = AsyncMock(return_value=None)
        mappings.create = AsyncMock(return_value=mapping)
        mappings.get = AsyncMock(return_value=mapping)
        mappings.delete_mapping = AsyncMock()
        await service.create(ctx, DirectoryMappingCreate(external_group="g", role=offered))
        assert mappings.create.await_args.kwargs["role"] == offered
        await service.delete(ctx, mapping.id)
        mappings.delete_mapping.assert_awaited_once_with(service.db, mapping)


@pytest.mark.security
@pytest.mark.parametrize(
    ("scopes", "offered"),
    [
        ({Perm.MEMBERS_MANAGE}, "member"),
        ({Perm.ROLES_MANAGE}, "member"),
        ({Perm.MEMBERS_MANAGE, Perm.ROLES_MANAGE}, "admin"),
    ],
)
async def test_directory_key_needs_both_scopes_and_a_lower_role(
    scopes: set[Perm], offered: str
) -> None:
    ctx = Principal(
        user_id=CALLER,
        organization_id=ORG,
        active_member_role="admin",
        api_key_id=uuid.uuid4(),
        key_scopes=frozenset(scopes),
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        deployment_admin_granted=False,
    )
    service = DirectoryMappingService(_db())
    with patch("app.services.directory.mappings.directory_mapping_repo") as mappings:
        mappings.get = AsyncMock(return_value=DirectoryGroupMapping(role=offered))
        with pytest.raises(AuthorizationError):
            await service.create(ctx, DirectoryMappingCreate(external_group="g", role=offered))
        with pytest.raises(AuthorizationError):
            await service.delete(ctx, uuid.uuid4())
        mappings.create.assert_not_called()
        mappings.delete_mapping.assert_not_called()


@pytest.mark.security
@pytest.mark.parametrize("role", ["owner", "admin"])
@pytest.mark.parametrize("offered", ["member", "builder", "operator"])
@pytest.mark.parametrize("discord", [False, True])
async def test_group_removal_compares_mapped_roles_to_membership_not_key_scopes(
    role: str, offered: str, discord: bool
) -> None:
    scopes = {Perm.MEMBERS_MANAGE, Perm.ROLES_MANAGE}
    if discord:
        scopes.add(Perm.CHANNELS_MANAGE)
    ctx = Principal(
        user_id=CALLER,
        organization_id=ORG,
        active_member_role=role,
        api_key_id=uuid.uuid4(),
        key_scopes=frozenset(scopes),
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        deployment_admin_granted=False,
    )
    group = Group(id=uuid.uuid4(), name="Finance", organization_id=ORG)
    directory = [] if discord else [DirectoryGroupMapping(role=offered)]
    channels = [DiscordRoleMapping(role=offered)] if discord else []
    service = GroupService(_db())
    with (
        patch("app.services.group.group_repo.get", new=AsyncMock(return_value=group)),
        patch(
            "app.services.group.directory_mapping_repo.list_for_group",
            new=AsyncMock(return_value=directory),
        ),
        patch(
            "app.services.group.discord_role_mapping_repo.list_for_group",
            new=AsyncMock(return_value=channels),
        ),
        patch("app.services.group.group_repo.delete_group", new=AsyncMock()) as delete,
        patch("app.services.tasks.TaskService.purge_scope", new=AsyncMock()) as purge,
        patch("app.services.group.record_audit", new=AsyncMock()),
    ):
        for missing in scopes:
            with pytest.raises(AuthorizationError):
                await service.delete(
                    replace(ctx, key_scopes=frozenset(scopes - {missing})), group.id
                )
        delete.assert_not_awaited()
        purge.assert_not_awaited()
        await service.delete(ctx, group.id)
        delete.assert_awaited_once_with(service.db, group)


class TestDirectoryMappingRefusals:
    @pytest.mark.security
    async def test_reading_the_mappings_takes_members_manage(self):
        with (
            pytest.raises(AuthorizationError),
            patch("app.services.directory.mappings.directory_mapping_repo") as mappings,
        ):
            await DirectoryMappingService(_db()).list_mappings(
                Principal(
                    user_id=CALLER,
                    organization_id=ORG,
                    active_member_role="builder",
                    account_is_app_admin=False,
                    execution=Execution.REQUEST,
                    credential=Credential.SESSION,
                    impersonator_id=None,
                    key_scopes=None,
                    deployment_admin_granted=False,
                )
            )

        mappings.list_for_org.assert_not_called()

    @pytest.mark.security
    async def test_changing_them_takes_roles_manage_as_well(self, monkeypatch):
        """`members:manage` alone adds people; a mapping also hands them a role."""
        from app.core.permissions import ROLE_PERMS, Perm, Scope

        monkeypatch.setitem(ROLE_PERMS, "test:members-only", {Perm.MEMBERS_MANAGE: Scope.ALL})
        ctx = Principal(
            user_id=CALLER,
            organization_id=ORG,
            active_member_role="test:members-only",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        with (
            patch("app.services.directory.mappings.directory_mapping_repo") as mappings,
            pytest.raises(AuthorizationError),
        ):
            await DirectoryMappingService(_db()).create(
                ctx, DirectoryMappingCreate(external_group="g", role="viewer")
            )
        with pytest.raises(AuthorizationError):
            await DirectoryMappingService(_db()).delete(ctx, uuid.uuid4())

        mappings.create.assert_not_called()
        mappings.delete_mapping.assert_not_called()

    async def test_deleting_a_mapping_that_is_not_here_is_not_found(self):
        with (
            patch(
                "app.services.directory.mappings.directory_mapping_repo.get",
                new=AsyncMock(return_value=None),
            ),
            pytest.raises(NotFoundError),
        ):
            await DirectoryMappingService(_db()).delete(OWNER, uuid.uuid4())

    async def test_a_lost_create_race_is_a_conflict(self):
        with (
            patch(
                "app.services.directory.mappings.organization_repo.get_by_id",
                new=AsyncMock(return_value=MagicMock(is_personal=False)),
            ),
            patch("app.services.directory.mappings.directory_mapping_repo") as mappings,
            pytest.raises(AlreadyExistsError),
        ):
            mappings.get_by_external_group = AsyncMock(return_value=None)
            mappings.create = AsyncMock(side_effect=_race())
            await DirectoryMappingService(_db()).create(
                OWNER, DirectoryMappingCreate(external_group="g", role="viewer")
            )


class TestSmallContracts:
    def test_every_new_row_says_what_it_is(self):
        group_id, user_id = uuid.uuid4(), uuid.uuid4()

        assert "Finance" in repr(Group(id=group_id, organization_id=ORG, name="Finance"))
        assert "directory" in repr(
            GroupMember(group_id=group_id, user_id=user_id, source="directory")
        )
        assert "cn=g" in repr(
            DirectoryGroupMapping(organization_id=ORG, external_group="cn=g", role="member")
        )
        assert f"group:{group_id}" in repr(
            ResourceGrant(
                subject_group_id=group_id, resource_type="agent", resource_id=user_id, level="read"
            )
        )

    def test_a_mapped_group_is_stored_trimmed_and_a_blank_one_refused(self):
        """Stored the way sign-in normalizes what the provider reports, or it never matches."""
        assert (
            DirectoryMappingCreate(external_group="  CN=A  ", role="member").external_group
            == "cn=a"
        )
        with pytest.raises(ValidationError):
            DirectoryMappingCreate(external_group="   ", role="member")

    def test_a_username_of_only_spaces_is_refused(self):
        with pytest.raises(ValidationError):
            DirectoryLogin(username="   ", password="pw")

    @pytest.mark.parametrize(
        "body",
        [{}, {"subject_user_id": str(uuid.uuid4()), "subject_group_id": str(uuid.uuid4())}],
    )
    def test_a_share_names_exactly_one_subject(self, body):
        with pytest.raises(ValidationError):
            ResourceGrantUpsert(**body)

    @pytest.mark.parametrize("raw", [None, b"\xff\xfe\xfd", b"   "])
    def test_an_identifier_that_cannot_be_read_is_none(self, raw):
        assert _subject(raw) is None


async def test_group_contents_require_member_visibility_even_for_a_known_group() -> None:
    ctx = Principal(
        user_id=CALLER,
        organization_id=ORG,
        active_member_role="owner",
        api_key_id=uuid.uuid4(),
        key_scopes=frozenset({Perm.AGENTS_VIEW}),
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        deployment_admin_granted=False,
    )
    db = _db()
    service = GroupService(db)
    for read in (service.list_members, service.resources):
        with pytest.raises(NotFoundError, match="Organization not found"):
            await read(ctx, uuid.uuid4())
    db.execute.assert_not_called()


async def test_a_former_lead_with_no_membership_cannot_manage_the_group() -> None:
    ctx = Principal(
        user_id=CALLER,
        organization_id=ORG,
        active_member_role="member",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    with (
        patch("app.services.group.member_repo.get", new=AsyncMock(return_value=None)),
        pytest.raises(NotFoundError, match="Organization not found"),
    ):
        await GroupService(_db())._require_member_manager(ORG, uuid.uuid4(), ctx)


async def test_a_key_cannot_give_a_custom_role_through_a_directory_or_discord_mapping() -> None:

    from app.schemas.discord_role_mapping import DiscordRoleMappingCreate
    from app.services.custom_role import RoleChoice
    from app.services.discord_role_mapping import DiscordRoleMappingService

    ctx = replace(
        OWNER,
        api_key_id=uuid.uuid4(),
        key_scopes=frozenset({Perm.MEMBERS_MANAGE, Perm.ROLES_MANAGE}),
    )
    custom_id = uuid.uuid4()
    choice = RoleChoice("custom", custom_id, {}, "Reviewer")
    with (
        patch("app.services.directory.mappings.resolve_choice", new=AsyncMock(return_value=choice)),
        pytest.raises(AuthorizationError, match="signed-in person"),
    ):
        await DirectoryMappingService(_db()).create(
            ctx,
            DirectoryMappingCreate(
                external_group="Reviewers", role="custom", custom_role_id=custom_id
            ),
        )
    service = DiscordRoleMappingService(_db())
    with (
        patch.object(service, "_bot", new=AsyncMock()),
        patch(
            "app.services.discord_role_mapping.resolve_choice", new=AsyncMock(return_value=choice)
        ),
        pytest.raises(AuthorizationError, match="signed-in person"),
    ):
        await service.create(
            ctx,
            uuid.uuid4(),
            DiscordRoleMappingCreate(
                guild_id="12",
                discord_role_id="34",
                group_id=uuid.uuid4(),
                role="custom",
                custom_role_id=custom_id,
            ),
        )


async def test_discord_refuses_a_missing_role_or_a_missing_role_manager() -> None:

    from app.core.exceptions import BadRequestError
    from app.schemas.discord_role_mapping import DiscordRoleMappingCreate
    from app.services.discord_role_mapping import DiscordRoleMappingService

    service = DiscordRoleMappingService(_db())
    data = DiscordRoleMappingCreate(
        guild_id="12", discord_role_id="34", group_id=uuid.uuid4(), custom_role_id=uuid.uuid4()
    )
    manager = replace(OWNER, api_key_id=uuid.uuid4(), key_scopes=frozenset({Perm.MEMBERS_MANAGE}))
    with patch.object(service, "_bot", new=AsyncMock()):
        with pytest.raises(BadRequestError):
            await service.create(OWNER, uuid.uuid4(), data)
        with pytest.raises(AuthorizationError, match="cannot assign roles"):
            await service.create(
                manager,
                uuid.uuid4(),
                data.model_copy(update={"role": "viewer", "custom_role_id": None}),
            )
