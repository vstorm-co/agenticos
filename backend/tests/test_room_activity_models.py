"""What a room's rows say of themselves in a log: ids and counts, never the words (#3902)."""

from datetime import UTC, datetime
from uuid import uuid4

from app.db.models.room_activity import (
    RoomCall,
    RoomMark,
    RoomPoll,
    RoomPollVote,
    RoomScheduledPost,
)


def test_a_rooms_rows_name_their_ids_and_not_what_was_said() -> None:
    message, person = uuid4(), uuid4()
    rows = [
        RoomMark(message_id=message, kind="pin", text="the budget"),
        RoomPoll(message_id=message, question="the budget?", options=["yes", "no"]),
        RoomPollVote(message_id=message, user_id=person, choice=1),
        RoomScheduledPost(id=message, content="the budget", send_at=datetime.now(UTC)),
        RoomCall(id=message, conversation_id=person, notes="the budget"),
    ]
    for row in rows:
        assert str(message) in repr(row)
        assert "budget" not in repr(row)
