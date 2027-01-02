"""`PrincipalService`: each identity origin's principal, and every way it refuses.

The repositories are mocked; the M0 matrices (`tests/integration/test_authz_matrix_*`)
pin the same rules against a real database. These cover the branches one method at a
time: not a member, deactivated, departed publisher, revoked key, missing user, and an
app admin's key with and without `deployment:admin`.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from types import SimpleNamespace
from typing import Any
from unittest.mock import ANY, AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest

from app.core.exceptions import AuthenticationError, AuthorizationError, NotFoundError
from app.core.permissions import CUSTOM_ROLE, OrgRoleName, Perm, Scope
from app.db.models.resource_grant import GrantLevel
from app.repositories import member as member_repo
from app.repositories import user as user_repo
from app.services.access import AGENT, TABLE
from app.services.api_key import KEY_GONE, ApiKeyService
from app.services.authz import Principal, PrincipalService
from app.services.authz.policies import app_admin_bypass
from app.services.authz.types import Credential, Execution
from app.services.workflow_execution.exceptions import PrincipalRevokedError

pytestmark = [pytest.mark.anyio, pytest.mark.security]

_ORG = uuid4()
_USER = uuid4()


def _service() -> PrincipalService:
    return PrincipalService(MagicMock())


def _user(*, active: bool = True, app_admin: bool = False) -> SimpleNamespace:
    return SimpleNamespace(id=_USER, is_active=active, is_app_admin=app_admin)


def _member(role: str = "builder") -> SimpleNamespace:
    return SimpleNamespace(role=role)


@contextmanager
def _rows(
    *, user: object = None, active: object = None, member: object = None
) -> Iterator[dict[str, AsyncMock]]:
    """Patch the three reads the service makes; `active` is `get_active`, `member` is `get`."""
    mocks = {
        "user": AsyncMock(return_value=user),
        "get_active": AsyncMock(return_value=active),
        "get": AsyncMock(return_value=member),
    }
    with (
        patch.object(user_repo, "get_by_id", mocks["user"]),
        patch.object(member_repo, "get_active", mocks["get_active"]),
        patch.object(member_repo, "get", mocks["get"]),
    ):
        yield mocks


class TestFromRequest:
    def test_a_member_acts_with_their_role(self) -> None:
        ctx = _service().from_request(
            user=_user(), membership=_member("admin"), organization_id=_ORG
        )

        assert (
            ctx.user_id,
            ctx.organization_id,
            ctx.active_member_role,
            ctx.account_is_app_admin,
        ) == (
            _USER,
            _ORG,
            "admin",
            False,
        )

    def test_an_app_admin_outside_the_organization_is_admitted_with_no_role(self) -> None:
        ctx = _service().from_request(
            user=_user(app_admin=True), membership=None, organization_id=_ORG
        )

        assert (ctx.active_member_role, ctx.account_is_app_admin) == (None, True)

    def test_anybody_else_outside_the_organization_is_told_it_does_not_exist(self) -> None:
        with pytest.raises(NotFoundError) as refused:
            _service().from_request(user=_user(), membership=None, organization_id=_ORG)

        assert refused.value.details == {"org_id": _ORG}


def _key(*, scopes: list[str], internal: bool = False) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid4(),
        user_id=_USER,
        organization_id=_ORG,
        scopes=scopes,
        internal=internal,
        source_run_id=uuid4(),
        source_conversation_id=uuid4(),
    )


class TestForApiKey:
    def _context(self, key: SimpleNamespace, *, app_admin: bool, granted: bool) -> Any:
        return _service().for_api_key(
            key,
            issuer=_user(app_admin=app_admin),
            membership=_member("editor"),
            deployment_admin_granted=granted,
        )

    def test_the_issuer_acts_narrowed_to_the_keys_scopes(self) -> None:
        key = _key(scopes=["agents:view", "not-a-permission"])

        ctx = self._context(key, app_admin=False, granted=False)

        assert (ctx.user_id, ctx.organization_id, ctx.active_member_role, ctx.api_key_id) == (
            _USER,
            _ORG,
            "editor",
            key.id,
        )
        assert ctx.key_scopes == frozenset({Perm.AGENTS_VIEW})
        assert (ctx.key_internal, ctx.source_run_id, ctx.source_conversation_id) == (
            False,
            None,
            None,
        )

    def test_an_internal_key_carries_the_run_it_belongs_to(self) -> None:
        key = _key(scopes=[], internal=True)

        ctx = self._context(key, app_admin=False, granted=False)

        assert (ctx.key_internal, ctx.source_run_id, ctx.source_conversation_id) == (
            True,
            key.source_run_id,
            key.source_conversation_id,
        )

    @pytest.mark.parametrize(
        ("app_admin", "granted", "bypass"),
        [(True, True, True), (True, False, False), (False, True, False)],
    )
    def test_an_app_admins_key_bypasses_only_with_deployment_admin(
        self, app_admin: bool, granted: bool, bypass: bool
    ) -> None:
        ctx = self._context(_key(scopes=[]), app_admin=app_admin, granted=granted)

        assert ctx.account_is_app_admin is app_admin
        assert ctx.deployment_admin_granted is granted
        assert PrincipalService.app_admin_bypass_for(ctx) is bypass


class TestForMember:
    async def test_a_deactivation_between_membership_and_account_read_stops_access(self) -> None:
        with _rows(user=_user(active=False), active=_member()) as reads:
            assert await _service().for_member(organization_id=_ORG, user_id=_USER) is None
            reads["user"].assert_awaited_once_with(ANY, _USER, refresh=True)

    async def test_an_active_member_acts_with_their_current_role_and_flag(self) -> None:
        with _rows(user=_user(app_admin=True), active=_member("viewer")):
            ctx = await _service().for_member(organization_id=_ORG, user_id=_USER)

        assert ctx is not None
        assert (ctx.user_id, ctx.active_member_role, ctx.account_is_app_admin) == (
            _USER,
            "viewer",
            True,
        )

    async def test_somebody_no_longer_an_active_member_is_nobody(self) -> None:
        with _rows(user=_user(), active=None) as reads:
            assert await _service().for_member(organization_id=_ORG, user_id=_USER) is None

        reads["user"].assert_not_awaited()

    async def test_a_member_whose_account_is_gone_is_nobody(self) -> None:
        with _rows(user=None, active=_member()):
            assert await _service().for_member(organization_id=_ORG, user_id=_USER) is None

    async def test_org_act_refuse_maps_to_nobody(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(PrincipalService, "_admitted", lambda self, facts: False)
        with _rows(user=_user(), active=_member()):
            assert await _service().for_member(organization_id=_ORG, user_id=_USER) is None
            assert await _service().for_deferred_member(organization_id=_ORG, user_id=_USER) is None
            assert await _service().for_socket_member(organization_id=_ORG, user=_user()) is None
            assert await _service().for_tool_member(organization_id=_ORG, user_id=_USER) is None
            assert (
                await _service().for_job(organization_id=_ORG, user_id=_USER, api_key_id=None)
                is None
            )


class TestForDeferredMember:
    async def test_deferred_work_never_carries_the_app_admin_bypass(self) -> None:
        with _rows(user=_user(app_admin=True), active=_member("viewer")):
            ctx = await _service().for_deferred_member(organization_id=_ORG, user_id=_USER)

        assert ctx is not None
        assert (ctx.active_member_role, ctx.account_is_app_admin) == ("viewer", True)
        assert PrincipalService.app_admin_bypass_for(ctx) is False

    async def test_a_removed_member_is_nobody(self) -> None:
        with _rows(active=None):
            assert await _service().for_deferred_member(organization_id=_ORG, user_id=_USER) is None


class TestForSocketMember:
    async def test_a_handshake_cannot_keep_a_revoked_admin_flag(self) -> None:
        db = MagicMock(get=AsyncMock(return_value=_user(app_admin=False)))
        with patch.object(member_repo, "get_active", AsyncMock(return_value=_member("viewer"))):
            ctx = await PrincipalService(db).for_socket_member(
                organization_id=_ORG, user=_user(app_admin=True)
            )
        assert ctx is not None
        assert not PrincipalService.app_admin_bypass_for(ctx)
        assert not ctx.account_is_app_admin
        assert db.get.await_args.kwargs["populate_existing"] is True

    @pytest.mark.parametrize("account", [None, _user(active=False)])
    async def test_account_lost_after_membership_lookup(self, account: object) -> None:
        with _rows(user=account, active=_member("viewer")):
            ctx = await _service().for_socket_member(organization_id=_ORG, user=_user())
        assert ctx is None

    async def test_live_socket_carries_socket_execution_and_admin_bypass(self) -> None:
        with _rows(user=_user(app_admin=True), active=_member("viewer")):
            ctx = await _service().for_socket_member(
                organization_id=_ORG, user=_user(app_admin=True)
            )

        assert ctx is not None
        assert (ctx.active_member_role, ctx.account_is_app_admin, ctx.execution) == (
            "viewer",
            True,
            "socket",
        )
        assert PrincipalService.app_admin_bypass_for(ctx) is True

    async def test_inactive_membership_is_nobody(self) -> None:
        with _rows(active=None):
            assert await _service().for_socket_member(organization_id=_ORG, user=_user()) is None


class TestForToolMember:
    async def test_tool_reads_force_the_admin_fact_off(self) -> None:
        with _rows(user=_user(app_admin=True), active=_member("admin")):
            ctx = await _service().for_tool_member(organization_id=_ORG, user_id=_USER)

        assert ctx is not None
        assert (ctx.active_member_role, ctx.account_is_app_admin) == ("admin", False)
        assert PrincipalService.app_admin_bypass_for(ctx) is False


class TestPrincipalHasNoDecisionMethods:
    def test_auth_context_has_no_has(self) -> None:
        assert not hasattr(Principal, "has")


class TestForAgentTool:
    @pytest.mark.parametrize(
        ("org", "user"),
        [(None, str(_USER)), (_ORG, None), (_ORG, "not-a-uuid")],
        ids=["no-organization", "no-person", "not-a-uuid"],
    )
    async def test_a_run_acting_for_no_member_is_nobody(
        self, org: UUID | None, user: str | None
    ) -> None:
        with _rows(user=_user(), active=_member()) as reads:
            assert await _service().for_agent_tool(org, user) is None

        reads["get_active"].assert_not_awaited()

    async def test_the_runs_person_acts_as_the_member_they_are_now(self) -> None:
        with _rows(user=_user(), active=_member("admin")):
            ctx = await _service().for_agent_tool(_ORG, str(_USER))

        assert ctx is not None
        assert (ctx.user_id, ctx.active_member_role) == (_USER, "admin")

    async def test_tools_never_get_app_admin_bypass(self) -> None:
        """Q7-A: agent tools act as the member; account admin does not bypass."""
        with _rows(user=_user(app_admin=True), active=_member("viewer")):
            ctx = await _service().for_agent_tool(_ORG, str(_USER))

        assert ctx is not None
        assert (ctx.active_member_role, ctx.account_is_app_admin) == ("viewer", False)
        assert PrincipalService.app_admin_bypass_for(ctx) is False

    async def test_a_departed_person_stops_acting(self) -> None:
        with _rows(user=_user(), active=None):
            assert await _service().for_agent_tool(_ORG, str(_USER)) is None


class TestForJob:
    async def test_the_starter_acts_with_their_role_and_no_personal_memory(self) -> None:
        with _rows(user=_user(), active=_member("builder")):
            ctx = await _service().for_job(organization_id=_ORG, user_id=_USER, api_key_id=None)

        assert ctx is not None
        assert (
            ctx.user_id,
            ctx.active_member_role,
            ctx.account_is_app_admin,
            ctx.subject_is_publisher_fallback,
        ) == (
            _USER,
            "builder",
            False,
            True,
        )
        assert PrincipalService.app_admin_bypass_for(ctx) is False

    async def test_a_departed_starter_is_nobody(self) -> None:
        with _rows(active=None):
            assert (
                await _service().for_job(organization_id=_ORG, user_id=_USER, api_key_id=None)
                is None
            )

    async def test_work_nobody_started_is_nobody(self) -> None:
        with _rows(active=_member()) as reads:
            assert (
                await _service().for_job(organization_id=_ORG, user_id=None, api_key_id=None)
                is None
            )

        reads["get_active"].assert_not_awaited()

    async def test_a_key_started_job_acts_as_the_key_does_now(self) -> None:
        key_ctx = _service().for_api_key(
            _key(scopes=["agents:view"]),
            issuer=_user(),
            membership=_member(),
            deployment_admin_granted=False,
        )
        key_id = uuid4()
        with patch.object(
            ApiKeyService, "context_for_key", AsyncMock(return_value=key_ctx)
        ) as rebuilt:
            ctx = await _service().for_job(organization_id=_ORG, user_id=_USER, api_key_id=key_id)

        rebuilt.assert_awaited_once_with(key_id, organization_id=_ORG)
        assert ctx is not None
        assert ctx.key_scopes == frozenset({Perm.AGENTS_VIEW})
        assert ctx.subject_is_publisher_fallback is True

    async def test_a_revoked_key_stops_the_job_with_the_rows_message(self) -> None:
        refused = AsyncMock(side_effect=AuthenticationError(message="refused"))
        with (
            patch.object(ApiKeyService, "context_for_key", refused),
            pytest.raises(AuthenticationError) as stopped,
        ):
            await _service().for_job(organization_id=_ORG, user_id=_USER, api_key_id=uuid4())

        assert stopped.value.message == KEY_GONE


def _trigger(*, creator: UUID | None = _USER, as_creator: bool = False) -> Any:
    return SimpleNamespace(
        id=uuid4(),
        organization_id=_ORG,
        created_by_user_id=creator,
        runs_as_creator=as_creator,
        trigger_type="schedule",
    )


class TestForTriggerFire:
    async def test_a_fire_runs_under_the_creators_current_role(self) -> None:
        trigger = _trigger()
        with _rows(active=_member("editor")):
            ctx = await _service().for_trigger_fire(trigger)

        assert ctx is not None
        assert (ctx.user_id, ctx.active_member_role, ctx.routine_id, ctx.account_is_app_admin) == (
            _USER,
            "editor",
            trigger.id,
            False,
        )
        assert (ctx.subject_is_publisher_fallback, ctx.fired_as_creator) == (True, None)

    async def test_a_trigger_acting_as_its_creator_says_how_it_fired(self) -> None:
        with _rows(active=_member()):
            ctx = await _service().for_trigger_fire(_trigger(as_creator=True))

        assert ctx is not None
        assert (ctx.subject_is_publisher_fallback, ctx.fired_as_creator) == (False, "schedule")

    async def test_a_departed_creator_is_nobody(self) -> None:
        with _rows(active=None):
            assert await _service().for_trigger_fire(_trigger()) is None

    async def test_a_trigger_with_no_creator_is_nobody(self) -> None:
        with _rows(active=_member()) as reads:
            assert await _service().for_trigger_fire(_trigger(creator=None)) is None

        reads["get_active"].assert_not_awaited()


def _run(
    *, principal: UUID | None = _USER, key: UUID | None = None, scopes: list[str] | None = None
) -> Any:
    return SimpleNamespace(
        organization_id=_ORG,
        execution_principal_user_id=principal,
        execution_api_key_id=key,
        key_scopes=scopes,
    )


class TestForWorkflowDispatch:
    async def test_the_starter_acts_with_their_current_role_without_bypass(self) -> None:
        with _rows(user=_user(app_admin=True), active=_member("admin")):
            ctx = await _service().for_workflow_dispatch(_run())

        assert (ctx.user_id, ctx.active_member_role, ctx.account_is_app_admin, ctx.key_scopes) == (
            _USER,
            "admin",
            True,
            None,
        )
        assert PrincipalService.app_admin_bypass_for(ctx) is False

    @pytest.mark.parametrize(
        ("principal", "user", "member"),
        [
            (None, _user(), _member()),
            (_USER, None, _member()),
            (_USER, _user(active=False), _member()),
            (_USER, _user(), None),
        ],
        ids=["deleted-account", "missing-user", "deactivated", "departed"],
    )
    async def test_a_starter_who_no_longer_stands_is_revoked(
        self, principal: UUID | None, user: object, member: object
    ) -> None:
        with _rows(user=user, active=member), pytest.raises(PrincipalRevokedError):
            await _service().for_workflow_dispatch(_run(principal=principal))

    async def test_a_key_started_run_is_narrowed_to_the_key_and_the_runs_ceiling(self) -> None:
        key_ctx = _service().for_api_key(
            _key(scopes=["agents:view", "workflows:run"]),
            issuer=_user(),
            membership=_member(),
            deployment_admin_granted=False,
        )
        with (
            _rows(user=_user(), active=_member()),
            patch.object(ApiKeyService, "context_for_key", AsyncMock(return_value=key_ctx)),
        ):
            ctx = await _service().for_workflow_dispatch(
                _run(key=uuid4(), scopes=["workflows:run", "x"])
            )

        assert ctx.key_scopes == frozenset({Perm.WORKFLOWS_RUN})

    async def test_a_session_started_run_takes_the_runs_ceiling_alone(self) -> None:
        with _rows(user=_user(), active=_member()):
            ctx = await _service().for_workflow_dispatch(_run(scopes=["workflows:run"]))

        assert ctx.key_scopes == frozenset({Perm.WORKFLOWS_RUN})

    async def test_a_revoked_key_revokes_the_run(self) -> None:
        refused = AsyncMock(side_effect=AuthenticationError(message="refused"))
        with (
            _rows(user=_user(), active=_member()),
            patch.object(ApiKeyService, "context_for_key", refused),
            pytest.raises(PrincipalRevokedError),
        ):
            await _service().for_workflow_dispatch(_run(key=uuid4()))

    async def test_a_key_now_standing_for_somebody_else_revokes_the_run(self) -> None:
        other = SimpleNamespace(user_id=uuid4())
        with (
            _rows(user=_user(), active=_member()),
            patch.object(ApiKeyService, "context_for_key", AsyncMock(return_value=other)),
            pytest.raises(PrincipalRevokedError),
        ):
            await _service().for_workflow_dispatch(_run(key=uuid4()))


class TestForPublicSurface:
    async def test_the_publisher_lends_their_current_role(self) -> None:
        asker = uuid4()
        with _rows(active=_member("editor")):
            ctx = await _service().for_public_surface(
                organization_id=_ORG, publisher_user_id=_USER, channel_identity_id=asker
            )

        assert (ctx.user_id, ctx.active_member_role, ctx.channel_identity_id) == (
            _USER,
            "editor",
            asker,
        )
        assert (ctx.subject_is_publisher_fallback, ctx.account_is_app_admin) == (True, False)

    async def test_a_departed_or_deactivated_publisher_lends_only_viewer(self) -> None:
        with _rows(active=None):
            ctx = await _service().for_public_surface(organization_id=_ORG, publisher_user_id=_USER)

        assert ctx.active_member_role == OrgRoleName.VIEWER.value

    async def test_a_surface_with_no_publisher_recorded_runs_as_viewer(self) -> None:
        with _rows(active=_member("owner")) as reads:
            ctx = await _service().for_public_surface(organization_id=_ORG, publisher_user_id=None)

        assert (ctx.user_id, ctx.active_member_role) == (None, OrgRoleName.VIEWER.value)
        reads["get_active"].assert_not_awaited()


class TestForContinuation:
    async def test_a_member_decider_is_rebuilt_with_their_role(self) -> None:
        with _rows(user=_user(), member=_member("admin")):
            ctx = await _service().for_continuation(organization_id=_ORG, user_id=_USER)

        assert ctx is not None
        assert (ctx.user_id, ctx.active_member_role, ctx.account_is_app_admin) == (
            _USER,
            "admin",
            False,
        )

    async def test_an_app_admin_outside_the_organization_is_rebuilt_with_no_role(self) -> None:
        with _rows(user=_user(app_admin=True), member=None):
            ctx = await _service().for_continuation(organization_id=_ORG, user_id=_USER)

        assert ctx is not None
        assert (ctx.active_member_role, ctx.account_is_app_admin) == (None, True)

    @pytest.mark.parametrize(
        "user", [None, _user(active=False, app_admin=True)], ids=["missing", "deactivated"]
    )
    async def test_a_missing_or_deactivated_decider_is_nobody(self, user: object) -> None:
        with _rows(user=user, member=_member("owner")):
            assert await _service().for_continuation(organization_id=_ORG, user_id=_USER) is None

    async def test_somebody_neither_a_member_nor_an_app_admin_is_nobody(self) -> None:
        with _rows(user=_user(), member=None):
            assert await _service().for_continuation(organization_id=_ORG, user_id=_USER) is None


class TestForProvisioningOwner:
    def test_named_owner_gets_owner_role_without_membership_read(self) -> None:
        with _rows(user=_user(), active=_member("builder")) as reads:
            ctx = _service().for_provisioning_owner(organization_id=_ORG, owner_id=_USER)

        assert (
            ctx.user_id,
            ctx.organization_id,
            ctx.active_member_role,
            ctx.account_is_app_admin,
        ) == (
            _USER,
            _ORG,
            OrgRoleName.OWNER,
            False,
        )
        reads["get_active"].assert_not_awaited()
        reads["user"].assert_not_awaited()

    def test_account_admin_fact_is_carried(self) -> None:
        ctx = _service().for_provisioning_owner(
            organization_id=_ORG, owner_id=_USER, account_is_app_admin=True
        )
        assert ctx.account_is_app_admin is True


class TestForNotificationVisibility:
    def test_recipient_standing_for_content_gate(self) -> None:
        recipient = _user(app_admin=True)
        ctx = _service().for_notification_visibility(
            recipient=recipient, organization_id=_ORG, role="admin"
        )
        assert (ctx.user_id, ctx.active_member_role, ctx.account_is_app_admin, ctx.execution) == (
            _USER,
            "admin",
            True,
            "request",
        )


class TestForChannelPromptReader:
    def test_synthetic_viewer_on_channel_execution(self) -> None:
        ctx = _service().for_channel_prompt_reader(organization_id=_ORG, user_id=_USER)
        assert (ctx.user_id, ctx.active_member_role, ctx.execution, ctx.account_is_app_admin) == (
            _USER,
            OrgRoleName.VIEWER,
            "channel",
            False,
        )


class TestForAgentIdentity:
    def test_the_agent_reaches_its_own_use_and_the_grants_named_and_nothing_else(self) -> None:
        agent, table, asker = uuid4(), uuid4(), uuid4()

        ctx = _service().for_agent_identity(
            organization_id=_ORG,
            agent_id=agent,
            channel_identity_id=asker,
            grants=[(TABLE, table, GrantLevel.EDIT)],
        )

        assert ctx.agent_grants == frozenset(
            {(AGENT.key, agent, GrantLevel.USE.value), (TABLE.key, table, GrantLevel.EDIT.value)}
        )
        assert (ctx.user_id, ctx.active_member_role, ctx.account_is_app_admin) == (
            None,
            None,
            False,
        )
        assert (
            ctx.principal_agent_id,
            ctx.channel_identity_id,
            ctx.subject_is_publisher_fallback,
        ) == (
            agent,
            asker,
            True,
        )


def test_session_principal_keeps_the_account_admin_fact() -> None:
    principal = Principal(
        user_id=_USER,
        organization_id=_ORG,
        active_member_role=OrgRoleName.OWNER.value,
        account_is_app_admin=True,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
    )
    assert principal.account_is_app_admin is True
    assert principal.credential is Credential.SESSION
    assert not principal.deployment_admin_granted


def test_key_principal_bypass_uses_the_deployment_admin_grant() -> None:
    principal = Principal(
        user_id=_USER,
        organization_id=_ORG,
        active_member_role=OrgRoleName.OPERATOR.value,
        account_is_app_admin=True,
        execution=Execution.REQUEST,
        credential=Credential.API_KEY,
        impersonator_id=None,
        key_scopes=frozenset({Perm.APPROVALS_DECIDE}),
        deployment_admin_granted=True,
        api_key_id=uuid4(),
        custom_role_id=None,
        role_perms=None,
    )
    assert principal.account_is_app_admin is True
    assert principal.deployment_admin_granted is True
    assert app_admin_bypass(principal)


def test_account_admin_fact_stays_separate_from_key_bypass() -> None:
    principal = Principal(
        user_id=_USER,
        organization_id=_ORG,
        active_member_role=OrgRoleName.OPERATOR.value,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.API_KEY,
        impersonator_id=None,
        key_scopes=frozenset({Perm.APPROVALS_DECIDE}),
        deployment_admin_granted=False,
        api_key_id=uuid4(),
        custom_role_id=None,
        role_perms=None,
    )
    assert principal.account_is_app_admin is False
    assert not principal.deployment_admin_granted
    assert not app_admin_bypass(principal)

    with_account = replace(principal, account_is_app_admin=True)
    assert with_account.account_is_app_admin is True
    assert not with_account.deployment_admin_granted
    assert not app_admin_bypass(with_account)


async def test_custom_permissions_follow_the_actor_but_stay_inside_key_and_job_limits() -> None:
    grants = ((Perm.AGENTS_VIEW, Scope.SHARED), (Perm.AGENTS_CREATE, Scope.ALL))
    member = SimpleNamespace(role=CUSTOM_ROLE, custom_role_id=uuid4(), role_perms=grants)
    svc = _service()
    person = _user()
    ctx = svc.from_request(user=person, membership=member, organization_id=_ORG)
    assert svc.effective_permissions(ctx) == dict(grants)
    assert ctx.custom_role_id == member.custom_role_id
    key = svc.for_api_key(
        _key(scopes=[Perm.AGENTS_VIEW.value]),
        issuer=person,
        membership=member,
        deployment_admin_granted=False,
    )
    assert svc.effective_permissions(key) == {Perm.AGENTS_VIEW: Scope.SHARED}
    assert ApiKeyService._grantable(key) == [Perm.AGENTS_VIEW]
    with _rows(user=_user(app_admin=True), active=member):
        job = await svc.for_deferred_member(organization_id=_ORG, user_id=_USER)
        assert job is not None and svc.effective_permissions(job) == dict(grants)
        surface = await svc.for_public_surface(organization_id=_ORG, publisher_user_id=_USER)
        assert svc.effective_permissions(surface) == dict(grants)


async def test_a_routine_stops_before_a_tool_when_its_unchanged_role_id_loses_a_grant() -> None:
    from app.services.routine_authority import RoutineAuthority

    role_id = uuid4()
    authority = RoutineAuthority(
        routine_id=uuid4(),
        organization_id=_ORG,
        user_id=_USER,
        root_agent_id=uuid4(),
        role=CUSTOM_ROLE,
        acts_as_creator=True,
        custom_role_id=role_id,
        role_perms=((Perm.AGENTS_RUN, Scope.ALL), (Perm.SECRETS_VIEW, Scope.ALL)),
    )
    narrowed = SimpleNamespace(
        role=CUSTOM_ROLE, custom_role_id=role_id, role_perms=((Perm.AGENTS_RUN, Scope.ALL),)
    )
    with _rows(user=_user(), active=narrowed), pytest.raises(AuthorizationError):
        await authority._actor_in(AsyncMock(), authority.root_agent_id)


def test_an_explicit_impersonator_survives_projection_of_a_custom_membership() -> None:
    admin, role_id = uuid4(), uuid4()
    grants = ((Perm.PROJECTS_VIEW, Scope.OWN),)
    ctx = _service().for_membership_role(
        organization_id=_ORG,
        user_id=_USER,
        role=CUSTOM_ROLE,
        custom_role_id=role_id,
        role_perms=grants,
    )
    facts = PrincipalService.request_facts(
        user=_user(), admitted=ctx, impersonator_id=admin, deployment_admin_granted=False
    )
    assert (facts.impersonator_id, facts.custom_role_id, facts.role_perms) == (
        admin,
        role_id,
        grants,
    )


def test_anonymous_role_projections_grant_nothing() -> None:
    visitor = Principal.anonymous(_ORG)
    assert PrincipalService.effective_permissions(visitor) == {}
    assert PrincipalService.scope_for(visitor, Perm.PROJECTS_VIEW) is Scope.NONE


async def test_absent_members_never_receive_tool_authority() -> None:
    with _rows(active=None) as reads:
        assert await _service().for_tool_member(organization_id=_ORG, user_id=_USER) is None
        reads["user"].assert_not_awaited()


@pytest.mark.parametrize(
    ("org", "user"),
    [(None, str(_USER)), (_ORG, None), (_ORG, "invalid")],
    ids=["missing-organization", "missing-user", "malformed-user"],
)
async def test_deferred_tools_refuse_missing_or_malformed_identity(
    org: UUID | None, user: str | None
) -> None:
    with _rows() as reads:
        assert await _service().for_deferred_agent_tool(org, user) is None
        reads["get_active"].assert_not_awaited()


async def test_deferred_tools_rebuild_the_current_role_without_admin_bypass() -> None:
    with _rows(user=_user(app_admin=True), active=_member("viewer")):
        ctx = await _service().for_deferred_agent_tool(_ORG, str(_USER))
    assert ctx is not None and ctx.execution == Execution.JOB and ctx.user_id == _USER
    assert not PrincipalService.holds(ctx, Perm.ORG_SETTINGS)


async def test_dispatch_refuses_facts_from_another_organization() -> None:
    service = _service()
    with _rows(user=_user(), active=_member()):
        facts = await service.workflow_dispatch_facts(_run())
    run = _run()
    run.organization_id = uuid4()
    with (
        patch.object(service, "workflow_dispatch_facts", AsyncMock(return_value=facts)),
        pytest.raises(PrincipalRevokedError),
    ):
        await service.for_workflow_dispatch(run)


@pytest.mark.parametrize("user", [None, _user(active=False)])
async def test_a_link_does_not_restore_a_lost_account(user: SimpleNamespace | None) -> None:
    with _rows(user=user, active=_member()):
        assert await _service().linked_sender_facts(organization_id=_ORG, user_id=_USER) is None


async def test_a_linked_sender_carries_custom_grants_without_interactive_bypass() -> None:
    grants = ((Perm.AGENTS_RUN, Scope.SHARED),)
    member = SimpleNamespace(role=CUSTOM_ROLE, custom_role_id=uuid4(), role_perms=grants)
    with _rows(user=_user(app_admin=True), active=member):
        facts = await _service().linked_sender_facts(organization_id=_ORG, user_id=_USER)
    assert facts is not None
    assert (facts.custom_role_id, facts.role_perms) == (member.custom_role_id, grants)
    assert facts.credential is Credential.NONE
    assert not app_admin_bypass(facts)


def test_principal_keeps_non_authorization_metadata() -> None:
    asker, routine, conversation = uuid4(), uuid4(), uuid4()
    principal = Principal(
        user_id=_USER,
        organization_id=_ORG,
        active_member_role=OrgRoleName.MEMBER.value,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
        channel_identity_id=asker,
        subject_is_publisher_fallback=True,
        routine_id=routine,
        source_conversation_id=conversation,
    )
    assert principal.user_id == _USER
    assert principal.channel_identity_id == asker
    assert principal.subject_is_publisher_fallback is True
    assert principal.routine_id == routine
    assert principal.source_conversation_id == conversation


def test_principal_subject_id_requires_a_person() -> None:
    principal = Principal(
        user_id=None,
        organization_id=_ORG,
        active_member_role=None,
        account_is_app_admin=False,
        execution=Execution.CHANNEL,
        credential=Credential.NONE,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
        principal_agent_id=uuid4(),
    )
    with pytest.raises(AuthorizationError):
        _ = principal.subject_id


def test_permission_helpers_can_override_the_app_admin_fact() -> None:
    principal = Principal(
        user_id=_USER,
        organization_id=_ORG,
        active_member_role=OrgRoleName.VIEWER.value,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    assert PrincipalService.holds(principal, Perm.ORG_SETTINGS, account_is_app_admin=True)
    visitor = Principal.anonymous(_ORG)
    assert PrincipalService.app_admin_bypass_for(visitor) is False
