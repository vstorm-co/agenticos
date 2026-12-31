"""Conversation open rules, pinned on the engine with the same allow and refuse answers."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.core.permissions import OrgRoleName, Perm
from app.services.authz import Action, AuthorizationService, ConversationTarget
from app.services.authz.conversation_policy import (
    may_read_conversation,
    may_read_trigger_log,
    project_allows,
    project_permits,
)
from app.services.authz.types import Credential, Execution, Principal, Reason

pytestmark = [pytest.mark.anyio, pytest.mark.security]

_ORG = uuid4()
_READER = uuid4()
_OWNER = uuid4()


def _principal(*, user_id=_READER) -> Principal:
    return Principal(
        user_id=user_id,
        organization_id=_ORG,
        active_member_role=OrgRoleName.MEMBER.value,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


def _chat(**overrides: object) -> SimpleNamespace:
    row = SimpleNamespace(
        id=uuid4(),
        kind="chat",
        origin=None,
        project_id=None,
        user_id=_OWNER,
        organization_id=_ORG,
        source_room_ids=None,
    )
    for key, value in overrides.items():
        setattr(row, key, value)
    return row


def _target(row: SimpleNamespace, *, ctx: Principal | None = None) -> ConversationTarget:
    return ConversationTarget(
        conversation_id=row.id,
        row=row,
        reader_id=_READER,
        ctx=ctx,
    )


async def _decide(row: SimpleNamespace, *, ctx: Principal | None = None) -> Reason:
    decision = await may_read_conversation(MagicMock(), _principal(), _target(row, ctx=ctx))
    return decision.reason


class TestConversationReadPolicy:
    async def test_a_missing_row_is_refused(self) -> None:
        decision = await may_read_conversation(
            MagicMock(),
            _principal(),
            ConversationTarget(conversation_id=uuid4(), row=None, reader_id=_READER),
        )
        assert decision.reason is Reason.NOT_ADMITTED

    async def test_a_mismatched_row_is_refused(self) -> None:
        row = _chat()
        decision = await may_read_conversation(
            MagicMock(),
            _principal(),
            ConversationTarget(conversation_id=uuid4(), row=row, reader_id=_READER),
        )
        assert decision.reason is Reason.NOT_ADMITTED

    async def test_a_room_member_may_open_it(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.organization_repo.rooms_enabled",
            AsyncMock(return_value=True),
        )
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.conversation_member_repo.get",
            AsyncMock(return_value=object()),
        )
        assert await _decide(_chat(kind="room", user_id=None)) is Reason.ALLOWED

    async def test_a_room_outsider_is_refused(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.organization_repo.rooms_enabled",
            AsyncMock(return_value=True),
        )
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.conversation_member_repo.get",
            AsyncMock(return_value=None),
        )
        assert await _decide(_chat(kind="room", user_id=_READER)) is Reason.NOT_ADMITTED

    async def test_a_reader_outside_a_quoted_room_is_refused(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.conversation_member_repo.outside_quoted_rooms",
            AsyncMock(return_value=True),
        )
        assert (
            await _decide(_chat(user_id=_READER, source_room_ids=[uuid4()])) is Reason.NOT_ADMITTED
        )

    async def test_a_workflow_thread_stays_closed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.conversation_member_repo.outside_quoted_rooms",
            AsyncMock(return_value=False),
        )
        assert await _decide(_chat(origin="workflow", user_id=_READER)) is Reason.NOT_ADMITTED

    async def test_a_project_chat_follows_project_view(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.conversation_member_repo.outside_quoted_rooms",
            AsyncMock(return_value=False),
        )
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.project_allows",
            AsyncMock(return_value=True),
        )
        assert await _decide(_chat(project_id=uuid4(), user_id=_READER)) is Reason.ALLOWED
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.project_allows",
            AsyncMock(return_value=False),
        )
        assert await _decide(_chat(project_id=uuid4(), user_id=_READER)) is Reason.NOT_ADMITTED

    async def test_a_routine_log_follows_the_trigger(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.conversation_member_repo.outside_quoted_rooms",
            AsyncMock(return_value=False),
        )
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.may_read_trigger_log",
            AsyncMock(return_value=True),
        )
        assert (
            await _decide(_chat(origin="routine", user_id=None), ctx=_principal()) is Reason.ALLOWED
        )
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.may_read_trigger_log",
            AsyncMock(return_value=False),
        )
        assert (
            await _decide(_chat(origin="routine", user_id=None), ctx=_principal())
            is Reason.NOT_ADMITTED
        )

    async def test_the_owner_may_open_their_chat(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.conversation_member_repo.outside_quoted_rooms",
            AsyncMock(return_value=False),
        )
        assert await _decide(_chat(user_id=_READER)) is Reason.ALLOWED

    async def test_a_share_opens_somebody_elses_chat(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.conversation_member_repo.outside_quoted_rooms",
            AsyncMock(return_value=False),
        )
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.conversation_share_repo.get_share",
            AsyncMock(return_value=object()),
        )
        assert await _decide(_chat()) is Reason.ALLOWED

    async def test_confirmed_channel_participation_opens_the_thread(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.conversation_member_repo.outside_quoted_rooms",
            AsyncMock(return_value=False),
        )
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.conversation_share_repo.get_share",
            AsyncMock(return_value=None),
        )
        monkeypatch.setattr(
            "app.services.channels.membership.confirms_participation",
            AsyncMock(return_value=True),
        )
        assert await _decide(_chat(user_id=None)) is Reason.ALLOWED

    async def test_a_stranger_falls_through_to_the_trigger_log(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.conversation_member_repo.outside_quoted_rooms",
            AsyncMock(return_value=False),
        )
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.conversation_share_repo.get_share",
            AsyncMock(return_value=None),
        )
        monkeypatch.setattr(
            "app.services.channels.membership.confirms_participation",
            AsyncMock(return_value=False),
        )
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.may_read_trigger_log",
            AsyncMock(return_value=False),
        )
        assert await _decide(_chat()) is Reason.NOT_ADMITTED


class TestProjectAndTriggerHelpers:
    async def test_a_chat_with_no_project_is_not_opened_through_one(self) -> None:
        assert (
            await project_allows(MagicMock(), _chat(), _READER, None, Perm.PROJECTS_VIEW) is False
        )

    async def test_a_project_chat_asks_whether_the_project_permits(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.project_permits",
            AsyncMock(return_value=True),
        )
        assert (
            await project_allows(
                MagicMock(), _chat(project_id=uuid4()), _READER, _principal(), Perm.PROJECTS_VIEW
            )
            is True
        )

    async def test_a_project_chat_with_no_organization_is_closed(self) -> None:
        assert (
            await project_allows(
                MagicMock(),
                _chat(project_id=uuid4(), organization_id=None),
                _READER,
                None,
                Perm.PROJECTS_VIEW,
            )
            is False
        )

    async def test_project_permits_needs_a_live_member(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.user_repo.get_by_id",
            AsyncMock(return_value=None),
        )
        assert (
            await project_permits(MagicMock(), uuid4(), _ORG, _READER, None, Perm.PROJECTS_VIEW)
            is False
        )

    async def test_project_permits_needs_the_project_row(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.project_repo.get",
            AsyncMock(return_value=None),
        )
        assert (
            await project_permits(
                MagicMock(), uuid4(), _ORG, _READER, _principal(), Perm.PROJECTS_VIEW
            )
            is False
        )

    async def test_project_permits_asks_the_engine(self, monkeypatch: pytest.MonkeyPatch) -> None:
        project = SimpleNamespace(id=uuid4())
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.project_repo.get",
            AsyncMock(return_value=project),
        )
        authorize = AsyncMock(return_value=SimpleNamespace(allowed=True))
        monkeypatch.setattr(
            "app.services.authz.engine.AuthorizationService.authorize",
            authorize,
        )
        assert (
            await project_permits(
                MagicMock(), project.id, _ORG, _READER, _principal(), Perm.PROJECTS_VIEW
            )
            is True
        )
        assert authorize.await_args.args[1] is Action.PROJECTS_VIEW

    async def test_an_unknown_project_perm_is_a_programming_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.project_repo.get",
            AsyncMock(return_value=SimpleNamespace(id=uuid4())),
        )
        with pytest.raises(AssertionError):
            await project_permits(
                MagicMock(), uuid4(), _ORG, _READER, _principal(), Perm.AGENTS_VIEW
            )

    async def test_a_trigger_log_without_context_stays_closed(self) -> None:
        assert await may_read_trigger_log(MagicMock(), _chat(user_id=None), None) is False

    async def test_a_trigger_log_without_runs_view_stays_closed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.PrincipalService.holds",
            lambda *_args, **_kwargs: False,
        )
        assert await may_read_trigger_log(MagicMock(), _chat(user_id=None), _principal()) is False

    async def test_a_thread_that_is_no_trigger_log_stays_closed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.PrincipalService.holds",
            lambda *_args, **_kwargs: True,
        )
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.agent_trigger_repo.get_by_conversation_id",
            AsyncMock(return_value=None),
        )
        assert await may_read_trigger_log(MagicMock(), _chat(user_id=None), _principal()) is False

    async def test_a_trigger_log_whose_agent_has_gone_stays_closed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.PrincipalService.holds",
            lambda *_args, **_kwargs: True,
        )
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.agent_trigger_repo.get_by_conversation_id",
            AsyncMock(return_value=SimpleNamespace(agent_id=uuid4())),
        )
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.agent_repo.get",
            AsyncMock(return_value=None),
        )
        assert await may_read_trigger_log(MagicMock(), _chat(user_id=None), _principal()) is False

    async def test_a_trigger_log_follows_agent_view(self, monkeypatch: pytest.MonkeyPatch) -> None:
        agent = SimpleNamespace(id=uuid4())
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.PrincipalService.holds",
            lambda *_args, **_kwargs: True,
        )
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.agent_trigger_repo.get_by_conversation_id",
            AsyncMock(return_value=SimpleNamespace(agent_id=agent.id)),
        )
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.agent_repo.get",
            AsyncMock(return_value=agent),
        )
        monkeypatch.setattr(
            "app.services.authz.engine.AuthorizationService.authorize",
            AsyncMock(return_value=SimpleNamespace(allowed=True)),
        )
        assert await may_read_trigger_log(MagicMock(), _chat(user_id=None), _principal()) is True

    async def test_live_member_ctx_builds_a_socket_principal(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        user = SimpleNamespace(id=_READER, is_active=True, is_app_admin=False)
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.user_repo.get_by_id",
            AsyncMock(return_value=user),
        )
        built = _principal()
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.PrincipalService.for_socket_member",
            AsyncMock(return_value=built),
        )
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.project_repo.get",
            AsyncMock(return_value=SimpleNamespace(id=uuid4())),
        )
        monkeypatch.setattr(
            "app.services.authz.engine.AuthorizationService.authorize",
            AsyncMock(return_value=SimpleNamespace(allowed=True)),
        )
        assert (
            await project_permits(MagicMock(), uuid4(), _ORG, _READER, None, Perm.PROJECTS_VIEW)
            is True
        )


class TestConversationViewEngine:
    async def test_authorize_uses_the_read_policy(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            "app.services.authz.engine.may_read_conversation",
            AsyncMock(return_value=SimpleNamespace(allowed=True, reason=Reason.ALLOWED)),
        )
        row = _chat(user_id=_READER)
        decision = await AuthorizationService(MagicMock()).authorize(
            _principal(),
            Action.CONVERSATIONS_VIEW,
            _target(row),
        )
        assert decision.allowed

    async def test_authorize_refuses_an_unrelated_target(self) -> None:
        from app.services.authz import OrganizationTarget

        decision = await AuthorizationService(MagicMock()).authorize(
            _principal(), Action.CONVERSATIONS_VIEW, OrganizationTarget(_ORG)
        )
        assert decision.reason is Reason.NOT_ADMITTED

    def test_decide_cannot_answer_a_conversation_read(self) -> None:
        row = _chat(user_id=_READER)
        decision = AuthorizationService().decide(
            _principal(), Action.CONVERSATIONS_VIEW, _target(row)
        )
        assert decision.reason is Reason.NOT_ADMITTED
