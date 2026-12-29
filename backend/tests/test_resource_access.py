"""Tests for resource-level access - role scopes combined with explicit grants.

The rule under test is `effective = max(role scope, grant on this resource)`:
a grant widens access for one row, and no scope ever reaches across tenants.
"""

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.exceptions import AuthorizationError
from app.core.permissions import ROLE_PERMS, OrgRoleName, Perm, Scope
from app.db.models.resource_grant import GrantLevel, Visibility
from app.services.access import AGENT, COLLECTION, TABLE
from app.services.authz import (
    AuthorizationService,
    Empty,
    Principal,
    PrincipalService,
    SeeAll,
    action_and_target,
    action_for,
)
from app.services.authz.list_reach import shareable_list_reach
from app.services.authz.shareable import agent_allows, allows_shareable
from app.services.authz.types import Credential, Execution
from app.services.authz.types import Principal, Execution, Credential

pytestmark = pytest.mark.security


def _ctx(role: str, org_id=None, user_id=None) -> Principal:
    return Principal(
        user_id=user_id or uuid.uuid4(),
        organization_id=org_id or uuid.uuid4(),
        active_member_role=role,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


def _resource(org_id, owner_user_id=None, visibility=Visibility.PRIVATE):
    resource = MagicMock()
    resource.id = uuid.uuid4()
    resource.organization_id = org_id
    resource.owner_user_id = owner_user_id
    resource.visibility = visibility.value if isinstance(visibility, Visibility) else visibility
    return resource


def _no_grant():
    return patch(
        "app.services.authz.shareable.resource_grant_repo.get_level",
        new=AsyncMock(return_value=None),
    )


def _grant(level: GrantLevel):
    return patch(
        "app.services.authz.shareable.resource_grant_repo.get_level",
        new=AsyncMock(return_value=level),
    )


def _shared_ids(ids):
    return patch(
        "app.services.authz.list_reach.resource_grant_repo.list_shared_ids",
        new=AsyncMock(return_value=ids),
    )


async def _allows(ctx: Principal, resource, perm: Perm, *, resource_type=COLLECTION) -> bool:
    """Row check via the engine for members; agent grants via shareable predicates."""
    if ctx.user_id is None:
        return await allows_shareable(MagicMock(), ctx, resource, perm, resource_type=resource_type)
    action = action_for(resource_type.key, perm)
    if action is None:
        return await allows_shareable(MagicMock(), ctx, resource, perm, resource_type=resource_type)
    principal = ctx
    _, target = action_and_target(resource_type.key, resource, perm)
    return (await AuthorizationService(MagicMock()).authorize(principal, action, target)).allowed


async def _accessible(ctx: Principal, resources, perm: Perm, *, resource_type=COLLECTION) -> set:
    resources = list(resources)
    if ctx.user_id is None:
        return {
            resource.id
            for resource in resources
            if agent_allows(ctx, resource, perm, resource_type)
        }
    action = action_for(resource_type.key, perm)
    if action is None:
        return set()
    principal = ctx
    return await AuthorizationService(MagicMock()).accessible_ids(principal, action, resources)


async def _list_reach(ctx: Principal, *, resource_type=COLLECTION, perm=Perm.COLLECTIONS_VIEW):
    if ctx.user_id is None:
        return Empty
    principal = ctx
    return await shareable_list_reach(
        MagicMock(), principal, resource_type_key=resource_type.key, perm=perm
    )


class TestScopeRules:
    @pytest.mark.anyio
    async def test_owner_role_reaches_everything(self):
        ctx = _ctx(OrgRoleName.OWNER)
        resource = _resource(ctx.organization_id, owner_user_id=uuid.uuid4())

        with _no_grant():
            assert await _allows(ctx, resource, Perm.COLLECTIONS_EDIT, resource_type=COLLECTION)

    @pytest.mark.anyio
    async def test_member_edits_own_resource(self):
        ctx = _ctx(OrgRoleName.MEMBER)
        resource = _resource(ctx.organization_id, owner_user_id=ctx.user_id)

        with _no_grant():
            assert await _allows(ctx, resource, Perm.COLLECTIONS_EDIT, resource_type=COLLECTION)

    @pytest.mark.anyio
    async def test_member_cannot_edit_someone_elses(self):
        ctx = _ctx(OrgRoleName.MEMBER)
        resource = _resource(ctx.organization_id, owner_user_id=uuid.uuid4())

        with _no_grant():
            assert not await _allows(ctx, resource, Perm.COLLECTIONS_EDIT, resource_type=COLLECTION)

    @pytest.mark.anyio
    async def test_member_cannot_see_a_private_resource_of_another(self):
        ctx = _ctx(OrgRoleName.MEMBER)
        resource = _resource(ctx.organization_id, owner_user_id=uuid.uuid4())

        with _no_grant():
            assert not await _allows(ctx, resource, Perm.COLLECTIONS_VIEW, resource_type=COLLECTION)

    @pytest.mark.anyio
    async def test_org_visibility_counts_as_shared_with_everyone(self):
        ctx = _ctx(OrgRoleName.MEMBER)
        resource = _resource(
            ctx.organization_id, owner_user_id=uuid.uuid4(), visibility=Visibility.ORG
        )

        with _no_grant():
            assert await _allows(ctx, resource, Perm.COLLECTIONS_VIEW, resource_type=COLLECTION)

    @pytest.mark.anyio
    async def test_builder_views_all_but_cannot_edit_a_private_one(self):
        ctx = _ctx(OrgRoleName.BUILDER)
        resource = _resource(ctx.organization_id, owner_user_id=uuid.uuid4())

        with _no_grant():
            assert await _allows(ctx, resource, Perm.COLLECTIONS_VIEW, resource_type=COLLECTION)
            assert not await _allows(ctx, resource, Perm.COLLECTIONS_EDIT, resource_type=COLLECTION)


class TestTeamScope:
    """`team` sits between `shared` and `all`: mine, plus what the team can see.

    No built-in role carries it yet - it exists for the custom roles a client
    composes, which may only recombine the scopes defined here. The resolution
    rule has to be right before the first role uses it, because the failure mode
    is silent over-exposure rather than an error.
    """

    def _team_lead(self):
        return patch.dict(ROLE_PERMS, {"team-lead": {Perm.COLLECTIONS_VIEW: Scope.TEAM}})

    @pytest.mark.anyio
    async def test_a_team_scope_reaches_a_resource_its_owner_shared_with_the_team(self):
        ctx = _ctx("team-lead")
        resource = _resource(
            ctx.organization_id, owner_user_id=uuid.uuid4(), visibility=Visibility.TEAM
        )

        with self._team_lead(), _no_grant():
            assert await _allows(ctx, resource, Perm.COLLECTIONS_VIEW, resource_type=COLLECTION)

    @pytest.mark.anyio
    async def test_a_team_scope_still_does_not_reach_another_members_private_resource(self):
        """Team-wide is not org-wide-with-extra-steps; private stays private."""
        ctx = _ctx("team-lead")
        resource = _resource(ctx.organization_id, owner_user_id=uuid.uuid4())

        with self._team_lead(), _no_grant():
            assert not await _allows(ctx, resource, Perm.COLLECTIONS_VIEW, resource_type=COLLECTION)


class TestPermissionsGrantsCannotWiden:
    @pytest.mark.anyio
    async def test_sharing_a_resource_cannot_hand_over_an_org_wide_permission(self):
        """`runs:view` is binary and org-wide - there is no single row to widen.

        Without this guard, the grant lookup would run for a permission whose
        grant level is undefined, and the first level that happened to compare
        favourably would turn "you may see this collection" into "you may read
        the organization's entire run history".
        """
        ctx = _ctx(OrgRoleName.MEMBER)
        resource = _resource(ctx.organization_id, owner_user_id=ctx.user_id)

        with _grant(GrantLevel.EDIT) as lookup:
            assert not await _allows(ctx, resource, Perm.RUNS_VIEW, resource_type=COLLECTION)

        assert lookup.await_count == 0


class TestGrantsWidenAccess:
    @pytest.mark.anyio
    async def test_edit_grant_lets_a_viewer_edit_one_resource(self):
        """The point of sharing: reach beyond the role, for this row only."""
        ctx = _ctx(OrgRoleName.VIEWER)
        resource = _resource(ctx.organization_id, owner_user_id=uuid.uuid4())

        with _grant(GrantLevel.EDIT):
            assert await _allows(ctx, resource, Perm.COLLECTIONS_EDIT, resource_type=COLLECTION)

    @pytest.mark.anyio
    async def test_read_grant_is_not_enough_to_edit(self):
        ctx = _ctx(OrgRoleName.MEMBER)
        resource = _resource(ctx.organization_id, owner_user_id=uuid.uuid4())

        with _grant(GrantLevel.READ):
            assert not await _allows(ctx, resource, Perm.COLLECTIONS_EDIT, resource_type=COLLECTION)
            assert await _allows(ctx, resource, Perm.COLLECTIONS_VIEW, resource_type=COLLECTION)


class TestAKeyIsNotWidenedByAGrant:
    """A grant answers what a *person* may do to one row; an API key is that
    person's authority narrowed to what it was issued for (#1794). A read-only key
    held by somebody with an edit grant must still not edit."""

    @pytest.mark.anyio
    async def test_an_edit_grant_does_not_let_a_read_only_key_edit(self):
        ctx = Principal(
            user_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            active_member_role=OrgRoleName.VIEWER,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=frozenset({Perm.COLLECTIONS_VIEW}),
            deployment_admin_granted=False,
        )
        resource = _resource(ctx.organization_id, owner_user_id=uuid.uuid4())

        with _grant(GrantLevel.EDIT) as lookup:
            assert not await _allows(ctx, resource, Perm.COLLECTIONS_EDIT, resource_type=COLLECTION)
            assert await _allows(ctx, resource, Perm.COLLECTIONS_VIEW, resource_type=COLLECTION)
        lookup.assert_awaited_once()

    @pytest.mark.anyio
    async def test_a_listing_through_grants_is_empty_for_a_key_without_the_permission(self):
        ctx = Principal(
            user_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            active_member_role=OrgRoleName.MEMBER,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=frozenset({Perm.AGENTS_VIEW}),
            deployment_admin_granted=False,
        )
        with patch(
            "app.services.authz.list_reach.resource_grant_repo.list_shared_ids", new=AsyncMock()
        ) as lookup:
            result = await _list_reach(ctx, resource_type=COLLECTION, perm=Perm.COLLECTIONS_VIEW)
        assert result is Empty
        lookup.assert_not_awaited()


class TestTenantBoundary:
    @pytest.mark.anyio
    async def test_another_organizations_resource_is_never_reachable(self):
        ctx = _ctx(OrgRoleName.OWNER)
        resource = _resource(uuid.uuid4(), owner_user_id=ctx.user_id)

        with _grant(GrantLevel.EDIT):
            assert not await _allows(ctx, resource, Perm.COLLECTIONS_VIEW, resource_type=COLLECTION)


class TestListingHelper:
    @pytest.mark.anyio
    async def test_all_scope_skips_the_grant_lookup(self):
        ctx = _ctx(OrgRoleName.BUILDER)
        with patch(
            "app.services.authz.list_reach.resource_grant_repo.list_shared_ids", new=AsyncMock()
        ) as lookup:
            result = await _list_reach(ctx, resource_type=COLLECTION, perm=Perm.COLLECTIONS_VIEW)
        assert result is SeeAll
        lookup.assert_not_awaited()

    @pytest.mark.anyio
    async def test_narrow_scope_returns_shared_ids(self):
        ctx = _ctx(OrgRoleName.MEMBER)
        shared = [uuid.uuid4()]
        with patch(
            "app.services.authz.list_reach.resource_grant_repo.list_shared_ids",
            new=AsyncMock(return_value=shared),
        ):
            result = await _list_reach(ctx, resource_type=COLLECTION, perm=Perm.COLLECTIONS_VIEW)
        assert result == shared


class TestAccessibleIdsBatch:
    """`AuthorizationService.accessible_ids` - the batch counterpart of row authorize.

    It answers "which of these rows may the caller touch with this permission"
    for a whole set, applying the same `max(role scope, grant)` rule per row but
    reading every grant in one lookup rather than one per row. The refusals it
    inherits are the ones that matter: a cross-tenant row is never returned, and
    a context with no subject is answered empty before any query.
    """

    def _shared(self, ids):
        return _shared_ids(ids)

    @pytest.mark.anyio
    async def test_a_role_that_reaches_everything_admits_all_without_a_grant_query(self):
        ctx = _ctx(OrgRoleName.OWNER)
        rows = [_resource(ctx.organization_id, owner_user_id=uuid.uuid4()) for _ in range(3)]

        with patch(
            "app.services.authz.list_reach.resource_grant_repo.list_shared_ids", new=AsyncMock()
        ) as lookup:
            result = await _accessible(ctx, rows, Perm.COLLECTIONS_VIEW, resource_type=COLLECTION)

        assert result == {row.id for row in rows}
        lookup.assert_not_awaited()

    @pytest.mark.anyio
    async def test_a_narrow_scope_admits_the_owned_and_org_visible_rows(self):
        """`shared` reaches mine plus what is org-wide, without any grant."""
        ctx = _ctx(OrgRoleName.MEMBER)
        mine = _resource(ctx.organization_id, owner_user_id=ctx.user_id)
        org_wide = _resource(
            ctx.organization_id, owner_user_id=uuid.uuid4(), visibility=Visibility.ORG
        )
        private_other = _resource(ctx.organization_id, owner_user_id=uuid.uuid4())

        with self._shared([]):
            result = await _accessible(
                ctx,
                [mine, org_wide, private_other],
                Perm.COLLECTIONS_VIEW,
                resource_type=COLLECTION,
            )

        assert result == {mine.id, org_wide.id}

    @pytest.mark.anyio
    async def test_an_own_scope_admits_only_the_callers_rows(self):
        ctx = _ctx(OrgRoleName.MEMBER)
        mine = _resource(ctx.organization_id, owner_user_id=ctx.user_id)
        theirs = _resource(ctx.organization_id, owner_user_id=uuid.uuid4())

        with self._shared([]):
            result = await _accessible(
                ctx,
                [mine, theirs],
                Perm.COLLECTIONS_EDIT,
                resource_type=COLLECTION,
            )

        assert result == {mine.id}

    @pytest.mark.anyio
    async def test_a_grant_admits_a_row_the_role_scope_does_not_reach(self):
        """The point of the batch: a shared row rides in beside the scope ones."""
        ctx = _ctx(OrgRoleName.VIEWER)
        granted = _resource(ctx.organization_id, owner_user_id=uuid.uuid4())
        ungranted = _resource(ctx.organization_id, owner_user_id=uuid.uuid4())

        with self._shared([granted.id]):
            result = await _accessible(
                ctx,
                [granted, ungranted],
                Perm.COLLECTIONS_VIEW,
                resource_type=COLLECTION,
            )

        assert result == {granted.id}

    @pytest.mark.anyio
    async def test_another_organizations_row_is_never_admitted(self):
        ctx = _ctx(OrgRoleName.OWNER)
        foreign = _resource(uuid.uuid4(), owner_user_id=ctx.user_id)

        with self._shared([foreign.id]):
            result = await _accessible(
                ctx, [foreign], Perm.COLLECTIONS_VIEW, resource_type=COLLECTION
            )

        assert result == set()

    @pytest.mark.anyio
    async def test_a_subjectless_context_admits_nothing_without_a_query(self):
        ctx = Principal(
            user_id=None,
            organization_id=uuid.uuid4(),
            active_member_role=OrgRoleName.OWNER.value,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        row = _resource(ctx.organization_id, owner_user_id=None, visibility=Visibility.ORG)

        with patch(
            "app.services.authz.list_reach.resource_grant_repo.list_shared_ids", new=AsyncMock()
        ) as lookup:
            result = await _accessible(ctx, [row], Perm.COLLECTIONS_VIEW, resource_type=COLLECTION)

        assert result == set()
        lookup.assert_not_awaited()

    @pytest.mark.anyio
    async def test_an_empty_input_is_answered_empty_without_a_query(self):
        """Nothing to admit, and no reason to pay for a grant lookup proving it."""
        ctx = _ctx(OrgRoleName.MEMBER)

        with patch(
            "app.services.authz.list_reach.resource_grant_repo.list_shared_ids", new=AsyncMock()
        ) as lookup:
            result = await _accessible(ctx, [], Perm.COLLECTIONS_VIEW, resource_type=COLLECTION)

        assert result == set()
        lookup.assert_not_awaited()


class TestARunWithNobodyBehindIt:
    """A context with no subject must reach nothing, by construction.

    Every run on this platform has a subject: a person with a role in an
    organization. Budgets, resource grants, the audit trail and the approval
    gate all key on it, and `mentions.py` refuses an unlinked Slack identity
    for exactly that reason - a run with no subject is one nobody is
    accountable for.

    A public surface breaks that invariant: its visitors are anonymous. The
    answer is not a fallback user, it is that a subject-less context resolves to
    *no access at all* and the exposure row carries what a person would have
    carried. This class is where that is nailed down, because the alternative is
    a convention every future caller has to remember.

    The two failures it forecloses are different. A subject-less context whose
    `role` string happens to name a real role would sail through the scope
    check and reach everything - nothing structural stops one being built. And a
    grant lookup keyed on a `NULL` subject asks the database a question whose
    answer depends on what rows exist rather than on the invariant.
    """

    @pytest.mark.anyio
    @pytest.mark.parametrize("role", list(OrgRoleName), ids=lambda role: role.value)
    async def test_no_role_string_lets_a_subjectless_context_reach_a_row(self, role):
        """Including `owner`, which is the whole point.

        The refusal cannot be "an anonymous context happens to carry a role with
        no permissions" - that is a property of the string it was built with. It
        has to hold whatever the role says.
        """
        org_id = uuid.uuid4()
        ctx = Principal(
            user_id=None,
            organization_id=org_id,
            active_member_role=role.value,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        resource = _resource(org_id, owner_user_id=None, visibility=Visibility.ORG)

        with _grant(GrantLevel.EDIT):
            assert not await _allows(ctx, resource, Perm.COLLECTIONS_EDIT, resource_type=COLLECTION)

    @pytest.mark.anyio
    async def test_a_subjectless_context_never_asks_the_grant_table(self):
        """A query keyed on NULL is a question with no right answer.

        Refusing before the lookup is what makes the guarantee independent of
        what rows exist - a grant with a null subject would otherwise be
        inherited by every anonymous visitor at once.
        """
        org_id = uuid.uuid4()
        ctx = Principal(
            user_id=None,
            organization_id=org_id,
            active_member_role=OrgRoleName.MEMBER.value,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        resource = _resource(org_id, owner_user_id=None)
        lookup = AsyncMock(return_value=None)

        with patch("app.services.authz.shareable.resource_grant_repo.get_level", new=lookup):
            await _allows(ctx, resource, Perm.COLLECTIONS_VIEW, resource_type=COLLECTION)

        lookup.assert_not_called()

    @pytest.mark.anyio
    async def test_a_subjectless_context_owns_nothing_even_when_the_row_does_not_either(self):
        """`owner_user_id IS NULL` must not read as "owned by nobody, so mine".

        Ownership is compared by value, and two absent values are equal. A row
        whose owner was deleted - `ON DELETE SET NULL` leaves plenty - would
        otherwise belong to every anonymous visitor.
        """
        org_id = uuid.uuid4()
        ctx = Principal(
            user_id=None,
            organization_id=org_id,
            active_member_role=OrgRoleName.MEMBER.value,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        orphaned = _resource(org_id, owner_user_id=None)

        with _no_grant():
            assert not await _allows(ctx, orphaned, Perm.COLLECTIONS_EDIT, resource_type=COLLECTION)

    @pytest.mark.anyio
    async def test_a_listing_for_a_subjectless_context_is_empty_rather_than_unfiltered(self):
        """`SeeAll` means "the role reaches everything" to every caller of this.

        Returning it for a context with no subject would widen a listing to the
        whole organization - the opposite of the intent - so `Empty` is the only
        safe answer, and it is reached without a query.
        """
        ctx = Principal(
            user_id=None,
            organization_id=uuid.uuid4(),
            active_member_role=OrgRoleName.OWNER.value,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        lookup = AsyncMock(return_value=[uuid.uuid4()])

        with patch("app.services.authz.list_reach.resource_grant_repo.list_shared_ids", new=lookup):
            visible = await _list_reach(ctx, resource_type=COLLECTION, perm=Perm.COLLECTIONS_VIEW)

        assert visible is Empty
        lookup.assert_not_called()


class TestTheAnonymousContext:
    """The one way to build a context with no subject, so it is greppable."""

    def test_it_holds_no_permission_at_all(self):
        ctx = Principal.anonymous(uuid.uuid4())

        assert not any(PrincipalService.holds(ctx, perm) for perm in Perm)

    def test_its_role_names_no_real_role(self):
        """Otherwise a future edit to ROLE_PERMS could hand it permissions."""
        assert Principal.anonymous(uuid.uuid4()).active_member_role not in ROLE_PERMS

    def test_it_says_it_has_no_subject(self):
        """Read by the code that has to behave differently, rather than `is None`."""
        anonymous = Principal.anonymous(uuid.uuid4())
        somebody = _ctx(OrgRoleName.MEMBER)

        assert (anonymous.is_anonymous, somebody.is_anonymous) == (True, False)

    def test_it_is_not_an_app_admin(self):
        """`is_app_admin` short-circuits to every permission at Scope.ALL."""
        assert Principal.anonymous(uuid.uuid4()).account_is_app_admin is False


class TestOperationsThatNeedAPerson:
    """`subject_id` - the accessor for work that cannot be done by nobody.

    Most of what a service does keys on a person: an audit entry names an actor,
    an approval names who decided, a listing of "mine plus what was shared with
    me" is meaningless without a me. Those sites read `subject_id` rather than
    `user_id`, which keeps their `UUID` typing honest and - more usefully -
    makes "this needs a person" something the code says out loud.

    It raises rather than returning `None` because the alternatives are worse.
    The audit actor column is `NOT NULL`, so passing the absence through
    surfaces four layers down as an `IntegrityError` naming a constraint, at
    which point the audit entry is lost and the request has already half
    happened. A refusal at the top says what was attempted and by whom.
    """

    def test_it_is_the_user_when_there_is_one(self):
        ctx = _ctx(OrgRoleName.MEMBER)

        assert ctx.subject_id == ctx.user_id

    def test_it_refuses_rather_than_letting_the_absence_travel(self):
        with pytest.raises(AuthorizationError) as refused:
            _ = Principal.anonymous(uuid.uuid4()).subject_id

        assert "signed-in subject" in refused.value.message

    def test_the_refusal_names_the_organization_it_happened_in(self):
        """A log line saying only "anonymous" is a log line nobody can trace."""
        org_id = uuid.uuid4()

        with pytest.raises(AuthorizationError) as refused:
            _ = Principal.anonymous(org_id).subject_id

        assert refused.value.details == {"org_id": str(org_id)}


class TestWhatAnAnonymousSurfaceRunsAs:
    """The role a turn takes when nobody in front of it can be named.

    A widget on somebody's site, a hosted page behind a link, an agent bound to a
    Slack channel: the person is anonymous, or a chat account with no platform user
    behind it, and a run still needs a subject because the role is what resolves
    what the agent may reach. So it is whoever published the surface.

    It was written twice before #640 - once against `agent_embeds.owner_user_id`
    and once against `agent_exposures.created_by_user_id` - and two copies of an
    authorization decision is one that gets fixed once. The per-surface tests still
    assert it through their own entry points; what this class owns is the rule.
    """

    @staticmethod
    def _reading(*, membership: object | None, active: bool | None = True):
        """The two rows this reads, as a pair of patches.

        `active=None` stands for a user row that is not there at all, which is a
        different failure from a deactivated one and has to answer the same way.
        """
        return (
            patch("app.repositories.member.get", new=AsyncMock(return_value=membership)),
            patch(
                "app.repositories.user.get_by_id",
                new=AsyncMock(return_value=None if active is None else MagicMock(is_active=active)),
            ),
        )

    @pytest.mark.anyio
    async def test_a_publisher_who_is_still_a_member_lends_their_role(self):
        organization, publisher = uuid.uuid4(), uuid.uuid4()

        with (
            patch(
                "app.repositories.member.get_active",
                new=AsyncMock(return_value=MagicMock(role=OrgRoleName.BUILDER.value)),
            ),
            patch(
                "app.repositories.user.get_by_id",
                new=AsyncMock(return_value=MagicMock(is_app_admin=False)),
            ),
        ):
            ctx = await PrincipalService(MagicMock()).for_public_surface(
                organization_id=organization, publisher_user_id=publisher
            )

        assert (ctx.active_member_role, ctx.user_id, ctx.organization_id) == (
            OrgRoleName.BUILDER.value,
            publisher,
            organization,
        )

    @pytest.mark.anyio
    async def test_a_publisher_who_left_drops_the_turn_to_viewer(self):
        """Their departure must not silently *widen* what a public surface reaches.
        A widget on a customer's site outlives the person who pasted it."""
        with (
            patch("app.repositories.member.get_active", new=AsyncMock(return_value=None)),
            patch(
                "app.repositories.user.get_by_id",
                new=AsyncMock(return_value=MagicMock(is_app_admin=False)),
            ),
        ):
            ctx = await PrincipalService(MagicMock()).for_public_surface(
                organization_id=uuid.uuid4(), publisher_user_id=uuid.uuid4()
            )

        assert ctx.active_member_role == OrgRoleName.VIEWER.value

    @pytest.mark.anyio
    async def test_the_role_is_read_off_a_membership_that_can_still_sign_in(self):
        """Deactivating a user leaves their membership row exactly where it was, so
        `get` answered with the authority of an account refused everywhere a person
        signs in - a deactivated Owner's widget still reaching every agent. The read
        that decides this must be the joined one; `get` here is the defect.
        """
        read = AsyncMock(return_value=None)

        with (
            patch("app.repositories.member.get_active", new=read),
            patch("app.repositories.member.get", new=AsyncMock(side_effect=AssertionError)),
            patch(
                "app.repositories.user.get_by_id",
                new=AsyncMock(return_value=MagicMock(is_app_admin=False)),
            ),
        ):
            ctx = await PrincipalService(MagicMock()).for_public_surface(
                organization_id=uuid.uuid4(), publisher_user_id=uuid.uuid4()
            )

        assert ctx.active_member_role == OrgRoleName.VIEWER.value
        read.assert_awaited_once()

    @pytest.mark.anyio
    async def test_a_surface_with_no_publisher_recorded_drops_too(self):
        """A row old enough to predate the column naming who made it. `viewer` is
        the answer for the same reason, and no membership is read at all."""
        read = AsyncMock()

        with patch("app.repositories.member.get_active", new=read):
            ctx = await PrincipalService(MagicMock()).for_public_surface(
                organization_id=uuid.uuid4(), publisher_user_id=None
            )

        assert (ctx.active_member_role, ctx.user_id) == (OrgRoleName.VIEWER.value, None)
        read.assert_not_awaited()

    @pytest.mark.anyio
    async def test_who_asked_is_carried_and_is_not_who_published(self):
        """Two different facts. The role comes from the publisher; the chat identity
        records who *spoke*, and merging them would make a channel run claim the
        sender's authority - which an unlinked sender does not have."""
        asker = uuid.uuid4()

        with patch("app.repositories.member.get_active", new=AsyncMock(return_value=None)):
            ctx = await PrincipalService(MagicMock()).for_public_surface(
                organization_id=uuid.uuid4(),
                publisher_user_id=None,
                channel_identity_id=asker,
            )

        assert ctx.channel_identity_id == asker
        assert ctx.user_id is None


@pytest.mark.anyio
async def test_for_member_reads_the_current_role_and_refuses_a_deactivated_member():
    """The role is the one held now, read off a membership that can still sign in."""
    organization, person = uuid.uuid4(), uuid.uuid4()
    active = AsyncMock(return_value=MagicMock(role=OrgRoleName.BUILDER.value))
    account = AsyncMock(return_value=MagicMock(is_app_admin=True))

    with (
        patch("app.repositories.member.get_active", new=active),
        patch("app.repositories.user.get_by_id", new=account),
    ):
        ctx = await PrincipalService(MagicMock()).for_member(
            organization_id=organization, user_id=person
        )
    with (
        patch("app.repositories.member.get_active", new=AsyncMock(return_value=None)),
        patch("app.repositories.user.get_by_id", new=AsyncMock()) as unread,
    ):
        deactivated = await PrincipalService(MagicMock()).for_member(
            organization_id=organization, user_id=person
        )
    with (
        patch("app.repositories.member.get_active", new=active),
        patch("app.repositories.user.get_by_id", new=AsyncMock(return_value=None)),
    ):
        gone = await PrincipalService(MagicMock()).for_member(
            organization_id=organization, user_id=person
        )

    assert ctx is not None
    assert (ctx.user_id, ctx.organization_id, ctx.active_member_role, ctx.account_is_app_admin) == (
        person,
        organization,
        OrgRoleName.BUILDER.value,
        True,
    )
    assert active.await_args.kwargs == {"organization_id": organization, "user_id": person}
    assert (deactivated, gone) == (None, None)
    unread.assert_not_awaited()


class TestAnAgentPrincipal:
    """A run that is the agent itself holds its grants and nothing else."""

    @pytest.mark.anyio
    async def test_it_runs_its_own_agent(self):
        org = uuid.uuid4()
        agent = _resource(org)
        ctx = PrincipalService(MagicMock()).for_agent_identity(
            organization_id=org, agent_id=agent.id
        )

        assert await _allows(ctx, agent, Perm.AGENTS_RUN, resource_type=AGENT)
        assert await _allows(ctx, agent, Perm.AGENTS_VIEW, resource_type=AGENT)
        assert not await _allows(ctx, agent, Perm.AGENTS_EDIT, resource_type=AGENT)

    @pytest.mark.anyio
    async def test_another_agent_is_not_reached(self):
        org = uuid.uuid4()
        ctx = PrincipalService(MagicMock()).for_agent_identity(
            organization_id=org, agent_id=uuid.uuid4()
        )

        assert not await _allows(ctx, _resource(org), Perm.AGENTS_RUN, resource_type=AGENT)

    @pytest.mark.anyio
    async def test_a_granted_table_is_read_and_never_edited(self):
        org = uuid.uuid4()
        table = _resource(org)
        ctx = PrincipalService(MagicMock()).for_agent_identity(
            organization_id=org,
            agent_id=uuid.uuid4(),
            grants=[(TABLE, table.id, GrantLevel.READ)],
        )

        assert await _allows(ctx, table, Perm.TABLES_VIEW, resource_type=TABLE)
        assert not await _allows(ctx, table, Perm.TABLES_EDIT, resource_type=TABLE)

    @pytest.mark.anyio
    async def test_a_grant_of_one_type_does_not_reach_another_type(self):
        org = uuid.uuid4()
        shared_id = uuid.uuid4()
        agent = _resource(org)
        agent.id = shared_id
        ctx = Principal(
            user_id=None,
            organization_id=org,
            active_member_role=None,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            principal_agent_id=uuid.uuid4(),
            agent_grants=frozenset({("table", shared_id, "edit")}),
        )

        assert not await _allows(ctx, agent, Perm.AGENTS_VIEW, resource_type=AGENT)
        assert await _accessible(ctx, [agent], Perm.AGENTS_VIEW, resource_type=AGENT) == set()

    @pytest.mark.anyio
    async def test_nothing_crosses_an_organization(self):
        org = uuid.uuid4()
        agent = _resource(uuid.uuid4())
        ctx = PrincipalService(MagicMock()).for_agent_identity(
            organization_id=org, agent_id=agent.id
        )

        assert not await _allows(ctx, agent, Perm.AGENTS_RUN, resource_type=AGENT)
        assert await _accessible(ctx, [agent], Perm.AGENTS_RUN, resource_type=AGENT) == set()

    def test_it_holds_no_role(self):
        ctx = PrincipalService(MagicMock()).for_agent_identity(
            organization_id=uuid.uuid4(), agent_id=uuid.uuid4()
        )

        assert ctx.acts_as_agent is True
        assert ctx.is_anonymous is True
        assert ctx.active_member_role == Principal.anonymous(ctx.organization_id).active_member_role
        assert ctx.active_member_role not in ROLE_PERMS
        assert PrincipalService.effective_permissions(ctx) == {}
        assert PrincipalService.holds(ctx, Perm.CHANNELS_MANAGE) is False
        assert ctx.subject_is_publisher_fallback is True
        with pytest.raises(AuthorizationError):
            _ = ctx.subject_id

    @pytest.mark.anyio
    async def test_a_subject_less_context_without_a_principal_still_reaches_nothing(self):
        org = uuid.uuid4()
        agent = _resource(org)
        ctx = Principal(
            user_id=None,
            organization_id=org,
            active_member_role="owner",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            agent_grants=frozenset({("agent", agent.id, "use")}),
        )

        assert ctx.acts_as_agent is False
        assert not await _allows(ctx, agent, Perm.AGENTS_RUN, resource_type=AGENT)
        assert await _accessible(ctx, [agent], Perm.AGENTS_RUN, resource_type=AGENT) == set()

    @pytest.mark.anyio
    async def test_the_batch_check_answers_the_same(self):
        org = uuid.uuid4()
        own = _resource(org)
        read_table = _resource(org)
        other_org_table = _resource(uuid.uuid4())
        ungranted = _resource(org)
        ctx = PrincipalService(MagicMock()).for_agent_identity(
            organization_id=org,
            agent_id=own.id,
            grants=[
                (TABLE, read_table.id, GrantLevel.READ),
                (TABLE, other_org_table.id, GrantLevel.EDIT),
            ],
        )
        tables = [read_table, other_org_table, ungranted]

        assert await _accessible(ctx, tables, Perm.TABLES_VIEW, resource_type=TABLE) == {
            read_table.id
        }
        assert await _accessible(ctx, tables, Perm.TABLES_EDIT, resource_type=TABLE) == set()
        assert await _accessible(ctx, [own, ungranted], Perm.AGENTS_RUN, resource_type=AGENT) == {
            own.id
        }

    @pytest.mark.anyio
    async def test_it_lists_nothing(self):
        ctx = PrincipalService(MagicMock()).for_agent_identity(
            organization_id=uuid.uuid4(), agent_id=uuid.uuid4()
        )

        assert await _list_reach(ctx, resource_type=AGENT, perm=Perm.AGENTS_VIEW) is Empty

    @pytest.mark.anyio
    async def test_it_never_asks_the_grant_table(self):
        org = uuid.uuid4()
        agent = _resource(org)
        ctx = PrincipalService(MagicMock()).for_agent_identity(
            organization_id=org, agent_id=agent.id
        )
        lookup = AsyncMock(return_value=GrantLevel.EDIT_DATA)

        with patch("app.services.authz.shareable.resource_grant_repo.get_level", new=lookup):
            allowed = await _allows(ctx, agent, Perm.AGENTS_EDIT, resource_type=AGENT)

        assert allowed is False
        lookup.assert_not_awaited()

    @pytest.mark.anyio
    async def test_a_permission_no_grant_satisfies_is_refused(self):
        org = uuid.uuid4()
        agent = _resource(org)
        ctx = PrincipalService(MagicMock()).for_agent_identity(
            organization_id=org, agent_id=agent.id
        )

        assert not await _allows(ctx, agent, Perm.CHANNELS_MANAGE, resource_type=AGENT)
