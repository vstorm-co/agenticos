"""Leftover authorization results, pinned so a move keeps the same answers.

Custom-role manage and definition, conversation open and change, and org
admission now decide on the engine. Integration coverage lives in
`tests/integration/test_custom_roles.py` and `tests/integration/test_room_access.py`.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.core.audit import set_impersonator
from app.core.exceptions import AuthorizationError, NotFoundError
from app.core.permissions import ROLE_PERMS, OrgRoleName, Perm, Scope
from app.services.authz import (
    Action,
    AuthorizationService,
    CustomRoleAssignTarget,
    CustomRoleDefinitionTarget,
    CustomRoleManageTarget,
)
from app.services.authz.principals import PrincipalService
from app.services.authz.types import Credential, Execution, Principal, Reason
from app.services.custom_role import CustomRoleService

pytestmark = [pytest.mark.anyio, pytest.mark.security]

_ORG = uuid4()
_USER = uuid4()


def _principal(
    *,
    role: str | None = OrgRoleName.OWNER.value,
    user_id=_USER,
    api_key_id=None,
    app_admin: bool = False,
) -> Principal:
    return Principal(
        user_id=user_id,
        organization_id=_ORG,
        active_member_role=role,
        account_is_app_admin=app_admin,
        execution=Execution.REQUEST,
        credential=Credential.API_KEY if api_key_id is not None else Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        api_key_id=api_key_id,
    )


def _membership(role: str) -> SimpleNamespace:
    return SimpleNamespace(role=role, role_perms=None, custom_role=None, custom_role_id=None)


class TestCustomRoleManageContract:
    async def test_an_owner_membership_may_manage_roles(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "app.services.custom_role.member_repo.get",
            AsyncMock(return_value=_membership("owner")),
        )
        held = await CustomRoleService(MagicMock())._manager(_principal())
        assert Perm.ROLES_MANAGE in held

    async def test_a_builder_membership_cannot_manage_roles(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "app.services.custom_role.member_repo.get",
            AsyncMock(return_value=_membership("builder")),
        )
        with pytest.raises(AuthorizationError) as refused:
            await CustomRoleService(MagicMock())._manager(_principal(role="builder"))
        assert refused.value.details == {"permission": Perm.ROLES_MANAGE.value}

    async def test_manage_reads_the_membership_row_not_the_principal_role(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The service re-reads membership. A stale owner principal still fails."""
        monkeypatch.setattr(
            "app.services.custom_role.member_repo.get",
            AsyncMock(return_value=_membership("builder")),
        )
        with pytest.raises(AuthorizationError):
            await CustomRoleService(MagicMock())._manager(_principal(role="owner"))

    async def test_an_app_admin_without_roles_manage_cannot_manage_here(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "app.services.custom_role.member_repo.get",
            AsyncMock(return_value=_membership("member")),
        )
        with pytest.raises(AuthorizationError):
            await CustomRoleService(MagicMock())._manager(_principal(role="member", app_admin=True))

    async def test_an_api_key_cannot_manage_roles(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            "app.services.custom_role.member_repo.get",
            AsyncMock(return_value=_membership("owner")),
        )
        with pytest.raises(AuthorizationError) as refused:
            await CustomRoleService(MagicMock())._manager(_principal(api_key_id=uuid4()))
        assert refused.value.details == {"authentication": "session_required"}

    async def test_impersonation_cannot_manage_roles(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            "app.services.custom_role.member_repo.get",
            AsyncMock(return_value=_membership("owner")),
        )
        set_impersonator(uuid4())
        try:
            with pytest.raises(AuthorizationError) as refused:
                await CustomRoleService(MagicMock())._manager(_principal())
        finally:
            set_impersonator(None)
        assert refused.value.details == {"authentication": "session_required"}

    async def test_a_missing_membership_cannot_manage_roles(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "app.services.custom_role.member_repo.get", AsyncMock(return_value=None)
        )
        with pytest.raises(AuthorizationError):
            await CustomRoleService(MagicMock())._manager(_principal())


class TestAdmissionContract:
    def test_a_non_member_is_told_the_organization_does_not_exist(self) -> None:
        user = SimpleNamespace(id=_USER, is_active=True, is_app_admin=False)
        with pytest.raises(NotFoundError) as refused:
            PrincipalService(MagicMock()).from_request(
                user=user, membership=None, organization_id=_ORG
            )
        assert refused.value.details == {"org_id": _ORG}

    def test_an_anonymous_principal_has_no_person_and_no_role(self) -> None:
        visitor = Principal.anonymous(_ORG)
        assert visitor.user_id is None
        assert visitor.active_member_role is None
        assert visitor.account_is_app_admin is False


class TestCustomRoleManageEngine:
    def test_an_owner_membership_is_allowed(self) -> None:
        decision = AuthorizationService().decide(
            _principal(),
            Action.ROLES_MANAGE,
            CustomRoleManageTarget(
                organization_id=_ORG,
                held={Perm.ROLES_MANAGE: Scope.ALL},
                impersonating=False,
            ),
        )
        assert decision.allowed

    def test_an_app_admin_without_roles_manage_is_refused(self) -> None:
        decision = AuthorizationService().decide(
            _principal(role="member", app_admin=True),
            Action.ROLES_MANAGE,
            CustomRoleManageTarget(organization_id=_ORG, held={}, impersonating=False),
        )
        assert decision.reason is Reason.MISSING_PERMISSION

    def test_an_api_key_needs_a_personal_session(self) -> None:
        decision = AuthorizationService().decide(
            _principal(api_key_id=uuid4()),
            Action.ROLES_MANAGE,
            CustomRoleManageTarget(
                organization_id=_ORG,
                held={Perm.ROLES_MANAGE: Scope.ALL},
                impersonating=False,
            ),
        )
        assert decision.reason is Reason.SESSION_REQUIRED

    def test_another_organization_is_not_admitted(self) -> None:
        decision = AuthorizationService().decide(
            _principal(),
            Action.ROLES_MANAGE,
            CustomRoleManageTarget(
                organization_id=uuid4(),
                held={Perm.ROLES_MANAGE: Scope.ALL},
                impersonating=False,
            ),
        )
        assert decision.reason is Reason.NOT_ADMITTED


class TestCustomRoleDefinitionEngine:
    def test_a_definition_below_the_requester_is_allowed(self) -> None:
        decision = AuthorizationService().decide(
            _principal(),
            Action.ROLES_DEFINE,
            CustomRoleDefinitionTarget(
                organization_id=_ORG,
                held={Perm.ROLES_MANAGE: Scope.ALL, Perm.AGENTS_VIEW: Scope.ALL},
                requested={Perm.AGENTS_VIEW: Scope.SHARED},
            ),
        )
        assert decision.allowed

    def test_administering_roles_is_never_a_custom_role(self) -> None:
        decision = AuthorizationService().decide(
            _principal(),
            Action.ROLES_DEFINE,
            CustomRoleDefinitionTarget(
                organization_id=_ORG,
                held={Perm.ROLES_MANAGE: Scope.ALL, Perm.AGENTS_VIEW: Scope.ALL},
                requested={Perm.ROLES_MANAGE: Scope.ALL},
            ),
        )
        assert decision.reason is Reason.NOT_IN_CUSTOM_ROLES

    def test_a_definition_wider_than_the_requester_is_refused(self) -> None:
        decision = AuthorizationService().decide(
            _principal(role="admin"),
            Action.ROLES_DEFINE,
            CustomRoleDefinitionTarget(
                organization_id=_ORG,
                held={Perm.AGENTS_VIEW: Scope.SHARED},
                requested={Perm.AGENTS_VIEW: Scope.ALL},
            ),
        )
        assert decision.reason is Reason.ROLE_CEILING

    def test_an_existing_role_must_also_stay_below_the_requester(self) -> None:
        decision = AuthorizationService().decide(
            _principal(role="admin"),
            Action.ROLES_DEFINE,
            CustomRoleDefinitionTarget(
                organization_id=_ORG,
                held={Perm.AGENTS_VIEW: Scope.SHARED},
                existing={Perm.AGENTS_VIEW: Scope.ALL},
            ),
        )
        assert decision.reason is Reason.ROLE_CEILING

    def test_an_empty_definition_check_is_allowed(self) -> None:
        decision = AuthorizationService().decide(
            _principal(),
            Action.ROLES_DEFINE,
            CustomRoleDefinitionTarget(
                organization_id=_ORG,
                held={Perm.ROLES_MANAGE: Scope.ALL},
            ),
        )
        assert decision.allowed

    def test_the_service_refuses_a_definition_wider_than_the_requester(self) -> None:
        with pytest.raises(AuthorizationError) as refused:
            CustomRoleService(MagicMock())._definition(
                _principal(role="admin"),
                {Perm.AGENTS_VIEW: Scope.SHARED},
                {"agents:view": "all"},
            )
        assert refused.value.details == {"wider_than_yours": ["agents:view"]}

    def test_another_organization_cannot_define_a_role(self) -> None:
        decision = AuthorizationService().decide(
            _principal(),
            Action.ROLES_DEFINE,
            CustomRoleDefinitionTarget(
                organization_id=uuid4(),
                held={Perm.ROLES_MANAGE: Scope.ALL},
                requested={Perm.AGENTS_VIEW: Scope.SHARED},
            ),
        )
        assert decision.reason is Reason.NOT_ADMITTED


class TestCustomRoleAssignEngine:
    def test_an_owner_may_hand_out_a_role_below_them(self) -> None:
        decision = AuthorizationService().decide(
            _principal(),
            Action.ROLES_ASSIGN,
            CustomRoleAssignTarget(
                organization_id=_ORG,
                custom_role_id=None,
                perms=dict(ROLE_PERMS["member"]),
            ),
        )
        assert decision.allowed

    def test_a_custom_role_needs_roles_manage(self) -> None:
        decision = AuthorizationService().decide(
            _principal(role="builder"),
            Action.ROLES_ASSIGN,
            CustomRoleAssignTarget(
                organization_id=_ORG,
                custom_role_id=uuid4(),
                perms={Perm.AGENTS_VIEW: Scope.OWN},
            ),
        )
        assert decision.reason is Reason.MISSING_PERMISSION

    def test_a_role_at_the_assigners_level_is_refused(self) -> None:
        decision = AuthorizationService().decide(
            _principal(role="admin"),
            Action.ROLES_ASSIGN,
            CustomRoleAssignTarget(
                organization_id=_ORG,
                custom_role_id=None,
                perms=dict(ROLE_PERMS["admin"]),
            ),
        )
        assert decision.reason is Reason.ROLE_CEILING

    def test_another_organization_cannot_hand_out_a_role(self) -> None:
        decision = AuthorizationService().decide(
            _principal(),
            Action.ROLES_ASSIGN,
            CustomRoleAssignTarget(
                organization_id=uuid4(),
                custom_role_id=None,
                perms=dict(ROLE_PERMS["member"]),
            ),
        )
        assert decision.reason is Reason.NOT_ADMITTED

    def test_the_wrong_target_is_not_admitted(self) -> None:
        decision = AuthorizationService().decide(
            _principal(),
            Action.ROLES_ASSIGN,
            CustomRoleManageTarget(
                organization_id=_ORG,
                held={Perm.ROLES_MANAGE: Scope.ALL},
                impersonating=False,
            ),
        )
        assert decision.reason is Reason.NOT_ADMITTED

    def test_the_service_asks_the_engine(self) -> None:
        from app.services.custom_role import RoleChoice, may_hand_out

        choice = RoleChoice(
            role="member",
            custom_role_id=None,
            perms=ROLE_PERMS["member"],
            label="member",
        )
        assert may_hand_out(_principal(), choice)


class TestConversationListAndBatchEngine:
    async def test_a_principal_with_no_person_lists_nothing(self) -> None:
        from app.services.authz.conversation_policy import conversations_view_list_predicate
        from app.services.authz.list_reach import Empty

        visitor = Principal.anonymous(_ORG)
        assert await conversations_view_list_predicate(MagicMock(), visitor) is Empty

    async def test_the_notification_batch_is_empty_without_a_reader(self) -> None:
        from app.services.authz.conversation_policy import accessible_conversation_ids

        visitor = Principal.anonymous(_ORG)
        assert await accessible_conversation_ids(MagicMock(), visitor, []) == set()
        assert await accessible_conversation_ids(MagicMock(), _principal(), []) == set()

    async def test_a_project_list_is_empty_without_a_role(self) -> None:
        from app.services.authz.conversation_policy import visible_project_ids_for

        assert await visible_project_ids_for(MagicMock(), None, _ORG) == []
        assert await visible_project_ids_for(MagicMock(), _principal(role=None), _ORG) == []

    async def test_filter_query_lists_conversations(self) -> None:
        from sqlalchemy import select

        from app.db.models.conversation import Conversation

        engine = AuthorizationService(MagicMock())
        principal = _principal()
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(
                "app.services.authz.conversation_policy.conversations_view_list_predicate",
                AsyncMock(return_value=Conversation.user_id == principal.user_id),
            )
            filtered = await engine.filter_query(
                principal, Action.CONVERSATIONS_VIEW, select(Conversation)
            )
        assert filtered.whereclause is not None

    async def test_a_member_list_predicate_gathers_todays_sidebar_facts(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from app.services.authz.conversation_policy import conversations_view_list_predicate

        principal = _principal()
        monkeypatch.setattr(
            "app.services.channels.membership.confirmed_participant_threads",
            AsyncMock(return_value=set()),
        )
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.visible_project_ids_for",
            AsyncMock(return_value=[]),
        )
        clause = await conversations_view_list_predicate(MagicMock(), principal)
        assert clause is not None

        viewer = _principal(role="viewer")
        clause = await conversations_view_list_predicate(MagicMock(), viewer)
        assert clause is not None

    async def test_visible_projects_come_from_the_project_list(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from app.services.authz.conversation_policy import visible_project_ids_for

        project_id = uuid4()
        db = MagicMock()
        db.execute = AsyncMock(
            return_value=MagicMock(
                scalars=MagicMock(
                    return_value=MagicMock(
                        all=MagicMock(return_value=[SimpleNamespace(id=project_id)])
                    )
                )
            )
        )
        monkeypatch.setattr(
            "app.services.authz.engine.AuthorizationService.filter_query",
            AsyncMock(side_effect=lambda principal, action, query: query),
        )
        assert await visible_project_ids_for(db, _principal(), _ORG) == [project_id]

    def test_sidebar_reach_without_routine_logs_stays_owner_only(self) -> None:
        from app.services.authz.conversation_policy import conversation_list_reach

        assert conversation_list_reach(uuid4(), (), ()) is not None

    async def test_a_room_member_is_in_the_notification_batch(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from app.services.authz.conversation_policy import accessible_conversation_ids

        room = SimpleNamespace(
            id=uuid4(),
            kind="room",
            origin=None,
            project_id=None,
            user_id=None,
            source_room_ids=None,
        )
        outsider = SimpleNamespace(
            id=uuid4(),
            kind="room",
            origin=None,
            project_id=None,
            user_id=None,
            source_room_ids=None,
        )
        monkeypatch.setattr(
            "app.repositories.conversation_share_repo.share_permissions",
            AsyncMock(return_value={}),
        )
        monkeypatch.setattr(
            "app.repositories.conversation_member_repo.roles_of",
            AsyncMock(return_value={room.id: "member"}),
        )
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.organization_repo.rooms_enabled",
            AsyncMock(return_value=True),
        )
        visible = await accessible_conversation_ids(MagicMock(), _principal(), [room, outsider])
        assert visible == {room.id}

    async def test_accessible_ids_asks_the_conversation_batch(self) -> None:
        engine = AuthorizationService(MagicMock())
        principal = _principal()
        row = SimpleNamespace(id=uuid4())
        with pytest.MonkeyPatch.context() as patch:
            asked = AsyncMock(return_value={row.id})
            patch.setattr(
                "app.services.authz.conversation_policy.accessible_conversation_ids",
                asked,
            )
            assert await engine.accessible_ids(principal, Action.CONVERSATIONS_VIEW, [row]) == {
                row.id
            }
        asked.assert_awaited_once()

    def test_sidebar_reach_includes_participation_projects_and_routine_logs(self) -> None:
        from app.services.authz.conversation_policy import conversation_list_reach

        user_id = uuid4()
        clause = conversation_list_reach(
            user_id, {uuid4()}, [uuid4()], Conversation_origin_clause()
        )
        assert clause is not None

    async def test_search_reach_asks_the_engine_facts(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from app.services.authz.conversation_policy import conversation_search_reach

        readable = object()
        monkeypatch.setattr(
            "app.services.channels.membership.confirmed_participant_threads",
            AsyncMock(return_value=set()),
        )
        monkeypatch.setattr(
            "app.services.authz.principals.PrincipalService.for_tool_member",
            AsyncMock(return_value=None),
        )
        monkeypatch.setattr(
            "app.repositories.conversation_search.readable_by",
            lambda *args, **kwargs: readable,
        )
        assert (
            await conversation_search_reach(MagicMock(), user_id=_USER, organization_id=_ORG)
            is readable
        )


def Conversation_origin_clause():
    from app.db.models.conversation import Conversation

    return Conversation.origin.is_distinct_from("workflow")
