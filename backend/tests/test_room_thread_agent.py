"""A reply in a room thread whose first message is gone belongs to no agent."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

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
