"""Conversation write rules, pinned on the engine with the same allow and refuse answers."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.core.permissions import OrgRoleName, Perm
from app.services.authz import Action, AuthorizationService, ConversationTarget
from app.services.authz.conversation_policy import may_write_conversation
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
        is_archived=False,
    )
    for key, value in overrides.items():
        setattr(row, key, value)
    return row


def _target(row: SimpleNamespace, *, turn: bool = False, ctx: Principal | None = None):
    return ConversationTarget(
        conversation_id=row.id,
        row=row,
        reader_id=_READER,
        ctx=ctx,
        turn=turn,
    )


async def _decide(row: SimpleNamespace, *, turn: bool = False) -> Reason:
    decision = await may_write_conversation(MagicMock(), _principal(), _target(row, turn=turn))
    return decision.reason


class TestConversationWritePolicy:
    async def test_a_mismatched_row_is_refused(self) -> None:
        row = _chat()
        decision = await may_write_conversation(
            MagicMock(),
            _principal(),
            ConversationTarget(conversation_id=uuid4(), row=row, reader_id=_READER),
        )
        assert decision.reason is Reason.NOT_ADMITTED

    async def test_a_missing_row_is_refused(self) -> None:
        decision = await may_write_conversation(
            MagicMock(),
            _principal(),
            ConversationTarget(conversation_id=uuid4(), row=None, reader_id=_READER),
        )
        assert decision.reason is Reason.NOT_ADMITTED

    async def test_a_workflow_thread_cannot_be_changed(self) -> None:
        assert await _decide(_chat(origin="workflow", user_id=_READER)) is Reason.NOT_ADMITTED

    async def test_a_routine_log_cannot_be_changed(self) -> None:
        assert await _decide(_chat(origin="routine", user_id=_READER)) is Reason.NOT_ADMITTED

    async def test_a_room_refuses_every_write_except_a_turn(self) -> None:
        assert await _decide(_chat(kind="room", user_id=None)) is Reason.NOT_ADMITTED

    async def test_a_room_member_may_add_a_turn(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.organization_repo.rooms_enabled",
            AsyncMock(return_value=True),
        )
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.conversation_member_repo.current",
            AsyncMock(return_value=object()),
        )
        assert await _decide(_chat(kind="room", user_id=None), turn=True) is Reason.ALLOWED

    async def test_an_archived_room_refuses_a_turn(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.organization_repo.rooms_enabled",
            AsyncMock(return_value=True),
        )
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.conversation_member_repo.current",
            AsyncMock(return_value=object()),
        )
        assert (
            await _decide(_chat(kind="room", user_id=None, is_archived=True), turn=True)
            is Reason.NOT_ADMITTED
        )

    async def test_a_room_outsider_cannot_add_a_turn(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.organization_repo.rooms_enabled",
            AsyncMock(return_value=True),
        )
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.conversation_member_repo.current",
            AsyncMock(return_value=None),
        )
        assert await _decide(_chat(kind="room", user_id=None), turn=True) is Reason.NOT_ADMITTED

    async def test_a_reader_outside_a_quoted_room_is_refused(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.conversation_member_repo.outside_quoted_rooms",
            AsyncMock(return_value=True),
        )
        assert await _decide(_chat(user_id=_READER)) is Reason.NOT_ADMITTED

    async def test_the_owner_may_change_their_chat(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.conversation_member_repo.outside_quoted_rooms",
            AsyncMock(return_value=False),
        )
        assert await _decide(_chat(user_id=_READER)) is Reason.ALLOWED

    async def test_an_edit_share_carries_the_write(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.conversation_member_repo.outside_quoted_rooms",
            AsyncMock(return_value=False),
        )
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.conversation_share_repo.get_share",
            AsyncMock(return_value=SimpleNamespace(permission="edit")),
        )
        assert await _decide(_chat()) is Reason.ALLOWED

    async def test_a_view_share_does_not_carry_the_write(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.conversation_member_repo.outside_quoted_rooms",
            AsyncMock(return_value=False),
        )
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.conversation_share_repo.get_share",
            AsyncMock(return_value=SimpleNamespace(permission="view")),
        )
        assert await _decide(_chat()) is Reason.NOT_ADMITTED

    async def test_participation_writes_only_an_ownerless_thread(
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
        assert await _decide(_chat(user_id=_OWNER)) is Reason.NOT_ADMITTED

    async def test_an_ownerless_thread_without_participation_stays_closed(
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
        assert await _decide(_chat(user_id=None)) is Reason.NOT_ADMITTED

    async def test_a_project_turn_follows_project_use(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.conversation_member_repo.outside_quoted_rooms",
            AsyncMock(return_value=False),
        )
        project_allows = AsyncMock(return_value=True)
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.project_allows",
            project_allows,
        )
        row = _chat(project_id=uuid4(), user_id=_OWNER)
        assert await _decide(row, turn=True) is Reason.ALLOWED
        project_allows.assert_awaited_once()
        assert project_allows.await_args.args[-1] is Perm.PROJECTS_USE

    async def test_an_ownerless_project_log_follows_project_edit(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.conversation_member_repo.outside_quoted_rooms",
            AsyncMock(return_value=False),
        )
        project_allows = AsyncMock(return_value=False)
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.project_allows",
            project_allows,
        )
        assert await _decide(_chat(project_id=uuid4(), user_id=None)) is Reason.NOT_ADMITTED
        assert project_allows.await_args.args[-1] is Perm.PROJECTS_EDIT

    async def test_a_project_chat_rename_stays_the_starters(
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
        assert await _decide(_chat(project_id=uuid4(), user_id=_OWNER)) is Reason.NOT_ADMITTED

    async def test_authorize_uses_the_write_policy(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            "app.services.authz.conversation_policy.conversation_member_repo.outside_quoted_rooms",
            AsyncMock(return_value=False),
        )
        row = _chat(user_id=_READER)
        decision = await AuthorizationService(MagicMock()).authorize(
            _principal(),
            Action.CONVERSATIONS_EDIT,
            _target(row),
        )
        assert decision.allowed

    async def test_authorize_refuses_an_unrelated_target(self) -> None:
        from app.services.authz import OrganizationTarget

        decision = await AuthorizationService(MagicMock()).authorize(
            _principal(), Action.CONVERSATIONS_EDIT, OrganizationTarget(_ORG)
        )
        assert decision.reason is Reason.NOT_ADMITTED

    def test_decide_cannot_answer_a_conversation_write(self) -> None:
        row = _chat(user_id=_READER)
        decision = AuthorizationService().decide(
            _principal(), Action.CONVERSATIONS_EDIT, _target(row)
        )
        assert decision.reason is Reason.NOT_ADMITTED
