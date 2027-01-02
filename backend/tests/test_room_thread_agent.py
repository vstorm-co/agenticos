"""Room replies need a source to identify what they answer."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from app.core.exceptions import BadRequestError
from app.core.permissions import OrgRoleName
from app.schemas.room import RoomMessagePost
from app.services.authz.types import Credential, Execution, Principal
from app.services.room import RoomService

pytestmark = pytest.mark.anyio


async def test_a_thread_whose_first_message_was_deleted_is_nobodys() -> None:
    room_id = uuid4()
    reply = SimpleNamespace(
        id=uuid4(), conversation_id=room_id, reply_to_message_id=uuid4(), role="user"
    )
    rooms = RoomService(MagicMock())

    with (
        patch.object(RoomService, "is_room", AsyncMock(return_value=True)),
        patch(
            "app.services.room.conversation_repo.get_message_by_id",
            AsyncMock(side_effect=[reply, None]),
        ) as read,
    ):
        assert await rooms.thread_agent(uuid4(), room_id, reply.id) is None

    assert read.await_args is not None
    assert read.await_args.args[1] == reply.reply_to_message_id


async def test_a_room_post_cannot_quote_a_passage_without_a_source() -> None:
    room = SimpleNamespace(id=uuid4(), is_archived=False)
    ctx = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role=OrgRoleName.OWNER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )

    with (
        patch("app.services.room.room_repo.lock", AsyncMock()),
        patch("app.services.room.organization_repo.rooms_enabled", AsyncMock(return_value=True)),
        patch("app.services.room.room_repo.get", AsyncMock(return_value=room)),
        patch(
            "app.services.room.conversation_member_repo.current", AsyncMock(return_value=object())
        ),
        patch("app.services.room.conversation_repo.create_message", AsyncMock()) as create,
        pytest.raises(BadRequestError, match="Quote a passage of the message this turn answers"),
    ):
        await RoomService(MagicMock()).post_message(
            ctx, room.id, RoomMessagePost(content="About that", quoted_excerpt="Friday")
        )

    create.assert_not_awaited()
