"""Tests for the permission catalog and the require() dependency.

The catalog is the single source of truth for authorization, so these tests
guard its invariants rather than restating the role table: a role that drifts
into holding a permission the platform does not define, or a scope attached to
a permission that has no rows to scope, is a bug the tests should catch before
an endpoint does.
"""

import dataclasses
import operator
import uuid

import pytest

from app.api.deps import require, require_any
from app.core.exceptions import AuthorizationError
from app.core.permissions import (
    CUSTOM_ROLE,
    NOT_IN_CUSTOM_ROLES,
    RESOURCE_PERMS,
    ROLE_PERMS,
    OrgRoleName,
    Perm,
    Scope,
    assignable_by,
    assignable_roles,
    outranks,
    parse_role_perms,
    role_has,
)
from app.services.authz import Principal, PrincipalService
from app.services.authz.personal_policy import in_person_for
from app.services.authz.types import Credential, Execution

pytestmark = pytest.mark.security


def _ctx(role: str, *, is_app_admin: bool = False) -> Principal:
    return Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role=role,
        account_is_app_admin=is_app_admin,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


class TestCatalogInvariants:
    def test_every_role_is_defined(self):
        assert set(ROLE_PERMS) == {role.value for role in OrgRoleName}

    def test_roles_only_use_catalog_permissions(self):
        for role, perms in ROLE_PERMS.items():
            unknown = set(perms) - set(Perm)
            assert not unknown, f"{role} holds permissions outside the catalog: {unknown}"

    def test_no_role_holds_a_permission_at_scope_none(self):
        """Absence means "not held" - an explicit NONE would be a second way to say it."""
        for role, perms in ROLE_PERMS.items():
            empty = [perm for perm, scope in perms.items() if scope is Scope.NONE]
            assert not empty, f"{role} lists {empty} at scope none; drop the entry instead"

    def test_global_permissions_are_never_partially_scoped(self):
        """A global permission is binary - org-wide or not held at all."""
        for role, perms in ROLE_PERMS.items():
            for perm, scope in perms.items():
                if perm not in RESOURCE_PERMS:
                    assert scope is Scope.ALL, f"{role}.{perm} is global but scoped {scope}"

    def test_every_editable_resource_has_its_own_create(self):
        """Adding a row is never read off `edit`, which a grant widens on one row."""
        editable = {
            perm.value.split(":")[0] for perm in RESOURCE_PERMS if perm.value.endswith(":edit")
        }
        missing = {resource for resource in editable if f"{resource}:create" not in set(Perm)}
        assert not missing, f"{sorted(missing)} can be edited but have no create permission"

    def test_create_is_global(self):
        creates = [perm for perm in Perm if perm.value.endswith(":create")]
        assert creates and not set(creates) & RESOURCE_PERMS

    def test_a_built_in_role_creates_exactly_where_it_edits(self):
        """Splitting create from edit changed nobody's access, and a later edit must not either."""
        for role, perms in ROLE_PERMS.items():
            for create in (perm for perm in Perm if perm.value.endswith(":create")):
                edit = f"{create.value.removesuffix(':create')}:edit"
                if edit not in set(Perm):
                    continue
                assert (create in perms) == (Perm(edit) in perms), (
                    f"{role} holds {create.value} and {edit} differently"
                )

    def test_owner_holds_everything(self):
        assert set(ROLE_PERMS[OrgRoleName.OWNER]) == set(Perm)

    def test_admin_cannot_delete_the_organization(self):
        assert Perm.ORG_DELETE not in ROLE_PERMS[OrgRoleName.ADMIN]

    def test_viewer_cannot_edit_anything(self):
        viewer = ROLE_PERMS[OrgRoleName.VIEWER]
        assert Perm.AGENTS_EDIT not in viewer
        assert Perm.COLLECTIONS_EDIT not in viewer
        assert Perm.SKILLS_EDIT not in viewer

    def test_everyone_who_chats_may_open_a_room_and_a_viewer_may_not(self):
        """A room is a conversation people start among themselves (#3902).

        Opening one is everyday work for whoever chats, operators included, so it
        is not a builder's authority. A viewer reads and does not start things.
        """
        holders = {role for role, perms in ROLE_PERMS.items() if Perm.ROOMS_CREATE in perms}
        assert holders == {
            OrgRoleName.OWNER,
            OrgRoleName.ADMIN,
            OrgRoleName.BUILDER,
            OrgRoleName.OPERATOR,
            OrgRoleName.MEMBER,
        }
        assert Perm.ROOMS_CREATE not in RESOURCE_PERMS


class TestScopeOrdering:
    def test_scopes_are_ordered(self):
        assert Scope.NONE < Scope.OWN < Scope.SHARED < Scope.TEAM < Scope.ALL

    def test_every_comparison_orders_by_reach_rather_than_alphabetically(self):
        """`Scope` is a `str`, and each of the four operators has to override it.

        Left to string comparison these all invert - `"all" < "none" < "own"` -
        so an operator that was forgotten reads as "narrower" for the widest
        scope there is. Each one is checked in the direction where the two
        orderings disagree.
        """
        assert Scope.ALL > Scope.NONE
        assert Scope.ALL >= Scope.TEAM
        assert Scope.NONE < Scope.ALL
        assert Scope.NONE <= Scope.ALL
        assert not Scope.OWN >= Scope.SHARED

    def test_no_comparison_falls_back_to_string_ordering(self):
        """A mixed comparison must raise rather than answer, in every direction.

        `Scope.OWN < "shared"` is `True` as strings and `TypeError` here;
        a silent wrong answer inside an authorization check is the failure this
        exists to prevent.
        """
        for compare in (operator.lt, operator.le, operator.gt, operator.ge):
            with pytest.raises(TypeError, match="only be compared to Scope"):
                compare(Scope.OWN, "shared")


class TestPrincipalPermissions:
    def test_member_edits_only_their_own(self):
        ctx = _ctx(OrgRoleName.MEMBER)
        assert PrincipalService.scope_for(ctx, Perm.AGENTS_EDIT) is Scope.OWN
        assert PrincipalService.scope_for(ctx, Perm.AGENTS_VIEW) is Scope.SHARED

    def test_builder_sees_all_but_edits_shared(self):
        ctx = _ctx(OrgRoleName.BUILDER)
        assert PrincipalService.scope_for(ctx, Perm.AGENTS_VIEW) is Scope.ALL
        assert PrincipalService.scope_for(ctx, Perm.AGENTS_EDIT) is Scope.SHARED

    def test_operator_runs_but_does_not_build(self):
        ctx = _ctx(OrgRoleName.OPERATOR)
        assert PrincipalService.holds(ctx, Perm.AGENTS_RUN)
        assert PrincipalService.holds(ctx, Perm.APPROVALS_DECIDE)
        assert not PrincipalService.holds(ctx, Perm.AGENTS_EDIT)

    def test_operator_watches_connections_but_does_not_manage_them(self):
        """The whole point of splitting the permission: an operator can read a
        host's sessions and ceilings without being handed create, edit and delete
        - which is what pointing a connection at an address and attaching its
        vault secret would have been."""
        ctx = _ctx(OrgRoleName.OPERATOR)
        assert PrincipalService.holds(ctx, Perm.CONNECTIONS_VIEW)
        assert not PrincipalService.holds(ctx, Perm.CONNECTIONS_MANAGE)

    @pytest.mark.parametrize("role", [OrgRoleName.OWNER, OrgRoleName.ADMIN, OrgRoleName.BUILDER])
    def test_managing_connections_carries_watching_them(self, role: OrgRoleName):
        """Nothing in the catalog implies one permission from another, so a role
        that manages connections is given the read explicitly or loses the
        listing it had before the split."""
        ctx = _ctx(role)
        assert PrincipalService.holds(ctx, Perm.CONNECTIONS_MANAGE)
        assert PrincipalService.holds(ctx, Perm.CONNECTIONS_VIEW)

    @pytest.mark.parametrize("role", list(OrgRoleName))
    def test_model_profile_split_preserves_built_in_access(self, role: OrgRoleName):
        ctx = _ctx(role)
        was_manager = role in {OrgRoleName.OWNER, OrgRoleName.ADMIN, OrgRoleName.BUILDER}
        assert PrincipalService.holds(ctx, Perm.MODELS_MANAGE) is was_manager

    @pytest.mark.parametrize("role", list(OrgRoleName))
    def test_api_key_split_preserves_built_in_access(self, role: OrgRoleName):
        ctx = _ctx(role)
        was_manager = role in {OrgRoleName.OWNER, OrgRoleName.ADMIN}
        assert PrincipalService.holds(ctx, Perm.API_KEYS_VIEW) is was_manager
        assert PrincipalService.holds(ctx, Perm.API_KEYS_REVOKE) is was_manager

    def test_unknown_role_holds_nothing(self):
        ctx = _ctx("not-a-role")
        assert PrincipalService.effective_permissions(ctx) == {}
        assert not PrincipalService.holds(ctx, Perm.AGENTS_VIEW)

    def test_app_admin_holds_everything_regardless_of_role(self):
        ctx = _ctx(OrgRoleName.VIEWER, is_app_admin=True)
        assert all(PrincipalService.holds(ctx, perm) for perm in Perm)


class TestAssignableRoles:
    """Which roles a role may hand out, derived from the catalog (#672).

    The rule is "strictly weaker than mine", so the interesting cases are the
    two it refuses: a role cannot clone itself, and no role at all can assign
    `owner` - ownership moves through transfer-ownership, which demotes the
    outgoing owner in the same breath.
    """

    def test_no_role_can_assign_owner(self):
        assert not any(
            OrgRoleName.OWNER.value in assignable_roles(role.value) for role in OrgRoleName
        )

    @pytest.mark.parametrize("role", list(OrgRoleName))
    def test_no_role_can_assign_its_own(self, role: OrgRoleName):
        assert role.value not in assignable_roles(role.value)

    def test_an_owner_may_assign_every_role_below_them(self):
        assert assignable_roles(OrgRoleName.OWNER.value) == {
            OrgRoleName.ADMIN.value,
            OrgRoleName.BUILDER.value,
            OrgRoleName.OPERATOR.value,
            OrgRoleName.MEMBER.value,
            OrgRoleName.VIEWER.value,
        }

    def test_an_admin_may_not_assign_admin(self):
        assert assignable_roles(OrgRoleName.ADMIN.value) == {
            OrgRoleName.BUILDER.value,
            OrgRoleName.OPERATOR.value,
            OrgRoleName.MEMBER.value,
            OrgRoleName.VIEWER.value,
        }

    def test_a_role_cannot_hand_out_a_permission_it_lacks(self):
        """An operator holds `approvals:decide` at ALL; a builder does not."""
        assert OrgRoleName.OPERATOR.value not in assignable_roles(OrgRoleName.BUILDER.value)

    def test_a_wider_scope_is_not_assignable_from_a_narrower_one(self):
        """A member edits their own agents; a builder edits every shared one."""
        assert OrgRoleName.BUILDER.value not in assignable_roles(OrgRoleName.MEMBER.value)

    def test_a_custom_role_is_bounded_by_what_it_actually_holds(self, monkeypatch):
        """The reason this is not keyed on a role name.

        A custom role (Phase 2) holding `roles:manage` is exactly what a check
        written against the literal `admin` cannot see, and it is the path by
        which `owner` would have been mintable.
        """
        monkeypatch.setitem(ROLE_PERMS, "test:role-admin", {Perm.ROLES_MANAGE: Scope.ALL})
        assert assignable_roles("test:role-admin") == frozenset()

    def test_an_unknown_role_may_assign_nothing(self):
        assert assignable_roles("nonexistent") == frozenset()


class TestRequireDependency:
    @pytest.mark.anyio
    async def test_passes_when_permission_held(self):
        ctx = _ctx(OrgRoleName.ADMIN)
        dependency = require(Perm.MEMBERS_MANAGE)
        assert await dependency(ctx) is ctx

    @pytest.mark.anyio
    async def test_raises_when_permission_missing(self):
        ctx = _ctx(OrgRoleName.MEMBER)
        dependency = require(Perm.MEMBERS_MANAGE)
        with pytest.raises(AuthorizationError) as exc:
            await dependency(ctx)
        assert exc.value.details is not None
        assert "members:manage" in exc.value.details["required"]

    @pytest.mark.anyio
    async def test_reports_every_missing_permission(self):
        """The error names all of them so a caller fixes the role once, not twice."""
        ctx = _ctx(OrgRoleName.VIEWER)
        dependency = require(Perm.MEMBERS_MANAGE, Perm.BUDGETS_MANAGE)
        with pytest.raises(AuthorizationError) as exc:
            await dependency(ctx)
        assert exc.value.details is not None
        assert set(exc.value.details["required"]) == {"members:manage", "budgets:manage"}


@pytest.mark.parametrize(
    ("changes", "in_person"),
    [
        ({}, True),
        ({"api_key_id": uuid.uuid4(), "key_scopes": frozenset()}, False),
        ({"api_key_id": uuid.uuid4(), "key_scopes": frozenset({Perm.PERSONAL_CONSENT})}, True),
        ({"api_key_id": uuid.uuid4()}, False),
        (
            {
                "api_key_id": uuid.uuid4(),
                "key_scopes": frozenset({Perm.PERSONAL_CONSENT}),
                "active_member_role": "viewer",
            },
            False,
        ),
        ({"api_key_id": uuid.uuid4(), "key_scopes": frozenset(), "key_internal": True}, False),
        (
            {
                "api_key_id": uuid.uuid4(),
                "key_internal": True,
                "source_conversation_id": uuid.uuid4(),
            },
            True,
        ),
        ({"key_scopes": frozenset()}, False),
        ({"subject_is_publisher_fallback": True}, False),
        ({"fired_as_creator": "schedule"}, False),
        ({"routine_id": uuid.uuid4()}, False),
        ({"user_id": None}, False),
    ],
    ids=[
        "session",
        "ordinary-key",
        "consent-key",
        "missing-scopes",
        "narrowed-role",
        "run-credential",
        "private-chat",
        "resumed-scopes",
        "publisher",
        "fired",
        "routine",
        "nobody",
    ],
)
def test_acts_in_person_is_the_person_or_a_key_they_issued(changes, in_person) -> None:
    """Standing consent needs its explicit key scope; a private chat keeps its live authority."""
    ctx = Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    assert in_person_for(dataclasses.replace(ctx, **changes)) is in_person


@pytest.mark.parametrize(
    ("changes", "member"),
    [
        ({}, True),
        ({"subject_is_publisher_fallback": True, "routine_id": uuid.uuid4()}, True),
        ({"subject_is_publisher_fallback": True}, False),
        ({"user_id": None}, False),
    ],
    ids=["person", "routine-author", "publisher-fallback", "anonymous"],
)
def test_runs_for_member_is_a_person_or_a_routines_author(changes, member) -> None:
    """A publisher standing in for a visitor lends authority nobody chose to lend."""
    ctx = Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    assert dataclasses.replace(ctx, **changes).runs_for_member is member


@pytest.mark.anyio
async def test_any_permission_gate_accepts_workflow_key_but_preserves_key_ceiling() -> None:
    ctx = Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.API_KEY,
        impersonator_id=None,
        key_scopes=frozenset({Perm.WORKFLOWS_CREATE}),
        deployment_admin_granted=False,
        api_key_id=uuid.uuid4(),
    )
    dependency = require_any(Perm.AGENTS_EDIT, Perm.WORKFLOWS_CREATE)
    assert await dependency(ctx) is ctx
    narrowed = dataclasses.replace(ctx, key_scopes=frozenset({Perm.AGENTS_VIEW}))
    with pytest.raises(AuthorizationError) as exc:
        await dependency(narrowed)
    assert exc.value.details == {"required_any": ["agents:edit", "workflows:create"]}


class TestCustomRoles:
    def test_a_context_holds_exactly_its_custom_roles_grants(self):
        grants = ((Perm.AGENTS_VIEW, Scope.ALL), (Perm.BUDGETS_MANAGE, Scope.ALL))
        ctx = Principal(
            user_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            active_member_role=CUSTOM_ROLE,
            role_perms=grants,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        assert PrincipalService.effective_permissions(ctx) == dict(grants)
        assert PrincipalService.holds(ctx, Perm.BUDGETS_MANAGE) and not PrincipalService.holds(
            ctx, Perm.AGENTS_EDIT
        )

    def test_custom_without_its_grants_holds_nothing(self):
        """A `custom` context built without the role's row must fail closed."""
        ctx = Principal(
            user_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            active_member_role=CUSTOM_ROLE,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        assert PrincipalService.effective_permissions(ctx) == {}
        assert not role_has(CUSTOM_ROLE, Perm.MEMBERS_VIEW)

    def test_a_built_in_role_ignores_stray_grants(self):
        ctx = Principal(
            user_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            active_member_role=OrgRoleName.VIEWER,
            role_perms=((Perm.ORG_SETTINGS, Scope.ALL),),
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        assert not PrincipalService.holds(ctx, Perm.ORG_SETTINGS)

    def test_a_stored_role_keeps_only_what_the_catalog_knows(self):
        assert parse_role_perms(
            {"agents:view": "shared", "agents:teleport": "all", "runs:view": "none", "x": "y"}
        ) == {Perm.AGENTS_VIEW: Scope.SHARED}

    def test_role_has_reads_a_custom_roles_grants(self):
        assert role_has(CUSTOM_ROLE, Perm.RUNS_VIEW, ((Perm.RUNS_VIEW, Scope.ALL),))

    def test_outranking_is_strict(self):
        viewer = ROLE_PERMS[OrgRoleName.VIEWER]
        assert outranks(ROLE_PERMS[OrgRoleName.MEMBER], viewer)
        assert not outranks(viewer, viewer)
        assert assignable_by(ROLE_PERMS[OrgRoleName.ADMIN]) == assignable_roles(OrgRoleName.ADMIN)

    def test_no_custom_role_may_administer_roles_or_members(self):
        assert {Perm.ROLES_MANAGE, Perm.MEMBERS_MANAGE, Perm.ORG_DELETE} == NOT_IN_CUSTOM_ROLES
