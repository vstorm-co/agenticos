"""Tests for the memory erasure service.

Erasure is the whole of what a person does to memory directly, so this file is
almost entirely refusals: who may erase whom, and what a "forgotten" answer is
allowed to claim.

Native memory is the only store, so one delete is the whole erasure (#2090).
"""

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.exceptions import AuthorizationError, NotFoundError
from app.core.memory_keys import group_owner_key, organization_owner_key, person_owner_key
from app.core.permissions import CUSTOM_ROLE, OrgRoleName, Perm, Scope
from app.repositories.memory_claim import ClaimScope
from app.services.authz import Principal, PrincipalService
from app.services.authz.types import Credential, Execution
from app.services.memory import MemoryService, runtime
from app.services.memory_inbox_policy import current_inbox_scopes

pytestmark = pytest.mark.anyio

FACADE = "app.services.memory.facade"
CLAIMS = "app.repositories.memory_claim"
REPO = "app.repositories.memory"
ORG = uuid.uuid4()
PERSON = uuid.uuid4()
ADMIN = uuid.uuid4()


@pytest.fixture(autouse=True)
def _erasure_marks():
    """What an erasure records of its transaction; the database here is a mock."""
    marks = {"transaction": "1/100", "finished_at": "2026-11-13 12:00:00+00"}
    with patch(f"{FACADE}.audit_log_repo.erasure_marks", new=AsyncMock(return_value=marks)):
        yield


def _ctx(user_id: uuid.UUID, *, role: OrgRoleName = OrgRoleName.MEMBER) -> Principal:
    return Principal(
        user_id=user_id,
        organization_id=ORG,
        active_member_role=role,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


def _agent():
    agent = MagicMock()
    agent.id = uuid.uuid4()
    return agent


def _service() -> MemoryService:
    return MemoryService(AsyncMock())


@pytest.mark.security
@pytest.mark.parametrize("scope", [Scope.OWN, Scope.SHARED, Scope.TEAM, Scope.ALL])
async def test_shared_library_and_inbox_require_shared_view_and_current_membership(
    scope: Scope, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.repositories import group_repo

    ctx = Principal(
        user_id=PERSON,
        organization_id=ORG,
        active_member_role=CUSTOM_ROLE,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=uuid.uuid4(),
        role_perms=((Perm.CONTEXT_VIEW, scope),),
    )
    group = uuid.uuid4()
    memberships = AsyncMock(return_value=[MagicMock(group_id=group)])
    monkeypatch.setattr(group_repo, "list_memberships_in_org", memberships)
    monkeypatch.setattr(PrincipalService, "for_tool_member", AsyncMock(return_value=ctx))
    library = _service()
    assert await library._library_keys(ctx, "personal") == [person_owner_key(PERSON)]
    inbox = await current_inbox_scopes(library.db, organization_id=ORG, user_id=PERSON)
    if scope is Scope.OWN:
        with pytest.raises(AuthorizationError, match="context:view"):
            await library._library_keys(ctx, "organization")
        assert inbox == set()
        memberships.assert_not_awaited()
    else:
        expected = [organization_owner_key(ORG), group_owner_key(group)]
        assert await library._library_keys(ctx, "organization") == expected
        assert inbox == set(expected)
        memberships.return_value = []
        assert await library._library_keys(ctx, "organization") == [organization_owner_key(ORG)]


@pytest.mark.security
@pytest.mark.parametrize(
    ("scope", "groups"),
    [(Scope.OWN, True), (Scope.SHARED, True), (Scope.ALL, False)],
)


async def test_recall_replaces_stale_groups_and_respects_the_current_view_scope(
    scope: Scope, groups: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.repositories import group_repo

    ctx = Principal(
        user_id=PERSON,
        organization_id=ORG,
        active_member_role=CUSTOM_ROLE,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=uuid.uuid4(),
        role_perms=((Perm.CONTEXT_VIEW, scope),),
    )
    group = uuid.uuid4()
    monkeypatch.setattr(PrincipalService, "for_deferred_agent_tool", AsyncMock(return_value=ctx))
    memberships = AsyncMock(return_value=[MagicMock(group_id=group)])
    monkeypatch.setattr(group_repo, "list_memberships_in_org", memberships)
    recall = AsyncMock(return_value=[])
    monkeypatch.setattr("app.services.memory._claims.recall", recall)
    monkeypatch.setattr(runtime, "get_db_context", MagicMock())
    personal = ClaimScope(person_owner_key(PERSON))
    org = ClaimScope(organization_owner_key(ORG))
    old_group = ClaimScope(group_owner_key(uuid.uuid4()))
    await runtime.recall(
        organization_id=ORG,
        scopes=[personal, org, old_group],
        query="handoff",
        reading_member=PERSON,
        include_groups=groups,
    )
    expected = [personal]
    if scope is not Scope.OWN:
        expected.append(org)
        if groups:
            expected.append(ClaimScope(group_owner_key(group)))
    assert recall.await_args.kwargs["scopes"] == expected


class TestForgettingAPerson:
    async def test_anybody_may_erase_themselves(self):
        service = _service()
        with (
            patch(f"{REPO}.delete_for_person", new=AsyncMock(return_value=3)),
            patch(f"{CLAIMS}.delete_for_scope", new=AsyncMock(return_value=0)),
            patch(f"{FACADE}.record_audit", new=AsyncMock()),
        ):
            result = await service.forget_person(_ctx(PERSON), PERSON)

        assert result.notes_deleted == 3

    @pytest.mark.security
    @pytest.mark.parametrize("role", [OrgRoleName.MEMBER, OrgRoleName.ADMIN])
    async def test_a_key_for_something_else_may_not_erase_its_issuer(self, role):
        """A key carries its issuer for audit, not this irreversible decision (#3892).

        An admin's issuer holds `members:manage`, and the key's narrower scope
        still decides: the role is intersected with the key, never added to it."""
        service = _service()
        ctx = Principal(
            user_id=PERSON,
            organization_id=ORG,
            active_member_role=role,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.API_KEY,
            impersonator_id=None,
            key_scopes=frozenset({Perm.AGENTS_VIEW}),
            deployment_admin_granted=False,
            api_key_id=uuid.uuid4(),
        )
        with (
            patch(f"{REPO}.delete_for_person", new=AsyncMock()) as deleted,
            patch(f"{CLAIMS}.delete_for_scope", new=AsyncMock()) as claims,
            patch(f"{FACADE}.record_audit", new=AsyncMock()),
            pytest.raises(AuthorizationError, match="issued for personal consent"),
        ):
            await service.forget_person(ctx, PERSON)

        assert not deleted.await_count
        assert not claims.await_count

    async def test_a_key_issued_for_personal_consent_may_erase_its_issuer(self):
        service = _service()
        ctx = Principal(
            user_id=PERSON,
            organization_id=ORG,
            active_member_role=OrgRoleName.MEMBER,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.API_KEY,
            impersonator_id=None,
            key_scopes=frozenset({Perm.PERSONAL_CONSENT}),
            deployment_admin_granted=False,
            api_key_id=uuid.uuid4(),
        )
        with (
            patch(f"{REPO}.delete_for_person", new=AsyncMock(return_value=1)) as deleted,
            patch(f"{CLAIMS}.delete_for_scope", new=AsyncMock(return_value=0)),
            patch(f"{FACADE}.record_audit", new=AsyncMock()),
        ):
            await service.forget_person(ctx, PERSON)

        assert deleted.await_args.kwargs["owner_key"] == person_owner_key(PERSON)

    @pytest.mark.security
    async def test_a_run_credential_in_their_private_chat_may_not_erase_its_person(self):
        """`in_person_for` admits it for consent to their own sources; erasure is
        irreversible, and the agent holding it may be following text nobody vetted."""
        service = _service()
        ctx = Principal(
            user_id=PERSON,
            organization_id=ORG,
            active_member_role=OrgRoleName.MEMBER,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.API_KEY,
            impersonator_id=None,
            key_scopes=frozenset(),
            deployment_admin_granted=False,
            api_key_id=uuid.uuid4(),
            key_internal=True,
            source_conversation_id=uuid.uuid4(),
        )
        with (
            patch(f"{REPO}.delete_for_person", new=AsyncMock()) as deleted,
            patch(f"{CLAIMS}.delete_for_scope", new=AsyncMock()),
            patch(f"{FACADE}.record_audit", new=AsyncMock()),
            pytest.raises(AuthorizationError, match="run credential"),
        ):
            await service.forget_person(ctx, PERSON)

        assert not deleted.await_count

    @pytest.mark.security
    @pytest.mark.parametrize("target", [ADMIN, PERSON], ids=["its issuer", "a colleague"])
    async def test_an_admins_run_credential_may_not_erase_despite_members_manage(self, target):
        """A run credential inherits every scope its issuer may grant, so an
        admin's holds `members:manage`; the manager's alternative is still closed
        to it, because the agent holding it may be following text nobody vetted."""
        service = _service()
        ctx = Principal(
            user_id=ADMIN,
            organization_id=ORG,
            active_member_role=OrgRoleName.ADMIN,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.API_KEY,
            impersonator_id=None,
            key_scopes=frozenset({Perm.MEMBERS_MANAGE, Perm.AGENTS_RUN}),
            deployment_admin_granted=False,
            api_key_id=uuid.uuid4(),
            key_internal=True,
        )
        assert PrincipalService.holds(ctx, Perm.MEMBERS_MANAGE), "the fixture must actually hold it"
        with (
            patch(f"{REPO}.delete_for_person", new=AsyncMock()) as deleted,
            patch(f"{CLAIMS}.delete_for_scope", new=AsyncMock()),
            patch(f"{FACADE}.record_audit", new=AsyncMock()),
            pytest.raises(AuthorizationError, match="run credential"),
        ):
            await service.forget_person(ctx, target)

        assert not deleted.await_count

    async def test_a_key_for_members_manage_may_erase_its_issuer(self):
        """The manager's alternative covers the issuer too, without personal consent."""
        service = _service()
        ctx = Principal(
            user_id=ADMIN,
            organization_id=ORG,
            active_member_role=OrgRoleName.ADMIN,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.API_KEY,
            impersonator_id=None,
            key_scopes=frozenset({Perm.MEMBERS_MANAGE}),
            deployment_admin_granted=False,
            api_key_id=uuid.uuid4(),
        )
        with (
            patch(f"{REPO}.delete_for_person", new=AsyncMock(return_value=1)) as deleted,
            patch(f"{CLAIMS}.delete_for_scope", new=AsyncMock(return_value=0)),
            patch(f"{FACADE}.record_audit", new=AsyncMock()),
        ):
            await service.forget_person(ctx, ADMIN)

        assert deleted.await_args.kwargs["owner_key"] == person_owner_key(ADMIN)

    @pytest.mark.security
    async def test_a_personal_consent_key_may_not_erase_a_colleague(self):
        service = _service()
        ctx = Principal(
            user_id=PERSON,
            organization_id=ORG,
            active_member_role=OrgRoleName.MEMBER,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.API_KEY,
            impersonator_id=None,
            key_scopes=frozenset({Perm.PERSONAL_CONSENT}),
            deployment_admin_granted=False,
            api_key_id=uuid.uuid4(),
        )
        with (
            patch(f"{REPO}.delete_for_person", new=AsyncMock()) as deleted,
            patch(f"{CLAIMS}.delete_for_scope", new=AsyncMock()),
            patch(f"{FACADE}.record_audit", new=AsyncMock()),
            pytest.raises(AuthorizationError, match="only erase your own"),
        ):
            await service.forget_person(ctx, ADMIN)

        assert not deleted.await_count

    async def test_erasing_somebody_else_needs_members_manage(self):
        """Deliberately not an agent permission. This is about a human being, and
        somebody who may edit one agent should not thereby be able to reach into
        what every other agent learned about a colleague."""
        service = _service()
        with (
            patch(f"{REPO}.delete_for_person", new=AsyncMock()) as deleted,
            patch(f"{CLAIMS}.delete_for_scope", new=AsyncMock(return_value=0)),
            patch(f"{FACADE}.record_audit", new=AsyncMock()),
            pytest.raises(AuthorizationError),
        ):
            await service.forget_person(_ctx(ADMIN), PERSON)

        assert not deleted.await_count

    async def test_a_member_manager_may_erase_a_colleague(self):
        service = _service()
        ctx = _ctx(ADMIN, role=OrgRoleName.ADMIN)
        assert PrincipalService.holds(ctx, Perm.MEMBERS_MANAGE), "the fixture must actually hold it"

        with (
            patch(f"{REPO}.delete_for_person", new=AsyncMock(return_value=1)) as deleted,
            patch(f"{CLAIMS}.delete_for_scope", new=AsyncMock(return_value=0)),
            patch(f"{FACADE}.record_audit", new=AsyncMock()),
        ):
            await service.forget_person(ctx, PERSON)

        assert deleted.await_args.kwargs["owner_key"] == person_owner_key(PERSON)

    async def test_it_erases_one_person_and_never_a_room(self):
        """A room's notes are a colleague's as much as they are this person's, so
        "forget me" must not empty a channel. The repository asserts the prefix;
        this is the caller half of the same rule."""
        service = _service()
        with (
            patch(f"{REPO}.delete_for_person", new=AsyncMock(return_value=0)) as deleted,
            patch(f"{CLAIMS}.delete_for_scope", new=AsyncMock(return_value=0)),
            patch(f"{FACADE}.record_audit", new=AsyncMock()),
        ):
            await service.forget_person(_ctx(PERSON), PERSON)

        assert deleted.await_args.kwargs["owner_key"].startswith("person:")

    async def test_it_is_recorded_in_the_audit_log(self):
        """A deletion nobody can evidence is a deletion nobody can prove happened,
        which is the whole point of asking for one."""
        service = _service()
        with (
            patch(f"{REPO}.delete_for_person", new=AsyncMock(return_value=2)),
            patch(f"{CLAIMS}.delete_for_scope", new=AsyncMock(return_value=0)),
            patch(f"{FACADE}.record_audit", new=AsyncMock()) as audit,
        ):
            await service.forget_person(_ctx(PERSON), PERSON)

        assert audit.await_args.kwargs["action"] == "memory.person.forgotten"
        assert audit.await_args.kwargs["target_id"] == str(PERSON)
        assert audit.await_args.kwargs["details"]["notes"] == 2


class TestClearingOneAgent:
    async def test_it_deletes_every_note_that_agent_holds(self):
        service = _service()
        agent = _agent()
        with (
            patch(f"{FACADE}.agent_repo.get", new=AsyncMock(return_value=agent)),
            patch(
                "app.services.authz.engine.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            patch(f"{REPO}.delete_all_for_agent", new=AsyncMock(return_value=7)) as deleted,
            patch(f"{CLAIMS}.delete_for_agent", new=AsyncMock(return_value=0)),
            patch(f"{FACADE}.record_audit", new=AsyncMock()) as audit,
        ):
            result = await service.clear_agent(_ctx(PERSON), agent.id)

        assert result.notes_deleted == 7
        assert deleted.await_args.kwargs["agent_id"] == agent.id
        assert audit.await_args.kwargs["action"] == "memory.agent.cleared"

    async def test_an_agent_in_another_organization_is_not_found(self):
        service = _service()
        with (
            patch(f"{FACADE}.agent_repo.get", new=AsyncMock(return_value=None)),
            patch(f"{REPO}.delete_all_for_agent", new=AsyncMock()) as deleted,
            patch(f"{CLAIMS}.delete_for_agent", new=AsyncMock(return_value=0)),
            pytest.raises(NotFoundError),
        ):
            await service.clear_agent(_ctx(PERSON), uuid.uuid4())

        assert not deleted.await_count

    async def test_a_caller_who_may_not_edit_the_agent_is_told_it_does_not_exist(self):
        """Whether an agent exists is itself something a caller may not learn, so
        the denial and the miss are the same answer."""
        service = _service()
        with (
            patch(f"{FACADE}.agent_repo.get", new=AsyncMock(return_value=_agent())),
            patch(
                "app.services.authz.engine.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=False)),
            ),
            patch(f"{REPO}.delete_all_for_agent", new=AsyncMock()) as deleted,
            patch(f"{CLAIMS}.delete_for_agent", new=AsyncMock(return_value=0)),
            pytest.raises(NotFoundError),
        ):
            await service.clear_agent(_ctx(PERSON), uuid.uuid4())

        assert not deleted.await_count

    async def test_the_gate_is_per_row_so_a_grant_can_widen_it(self):
        """A route-level `require(...)` would refuse a viewer holding an explicit
        edit grant on this agent before `resolve_access` ever ran."""
        service = _service()
        agent = _agent()
        with (
            patch(f"{FACADE}.agent_repo.get", new=AsyncMock(return_value=agent)),
            patch(
                "app.services.authz.engine.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ) as access,
            patch(f"{REPO}.delete_all_for_agent", new=AsyncMock(return_value=0)),
            patch(f"{CLAIMS}.delete_for_agent", new=AsyncMock(return_value=0)),
            patch(f"{FACADE}.record_audit", new=AsyncMock()),
        ):
            await service.clear_agent(_ctx(PERSON, role=OrgRoleName.VIEWER), agent.id)

        from app.services.authz import Action

        assert access.await_args.args[1] is Action.AGENTS_EDIT
