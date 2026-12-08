"""Writing a conversation without it counting as activity in it.

`updated_at` is the chat's last activity: the list sorts by it and dates each row
with it. The column's `onupdate` stamps every write, so a status change moved a
chat to the top as "just now". The repository writes the stored value back instead
when the caller says the write is not activity; the real UPDATE is covered in
`tests/integration/test_conversation_work_status.py`.
"""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.db.models.conversation import Conversation
from app.repositories import conversation_repo

pytestmark = pytest.mark.anyio

LAST_ACTIVITY = datetime(2026, 12, 1, 9, 30, tzinfo=UTC)


def _session() -> MagicMock:
    db = MagicMock()
    db.flush = AsyncMock()
    db.refresh = AsyncMock()
    return db


async def test_a_write_that_is_not_activity_writes_the_stored_date_back() -> None:
    chat = Conversation(title="Client letter", updated_at=LAST_ACTIVITY)

    await conversation_repo.update_conversation(
        _session(), db_conversation=chat, update_data={"work_status": "done"}, keep_activity=True
    )

    assert chat.work_status == "done"
    # The column itself: `SET updated_at = conversations.updated_at`, which wins
    # over the column's onupdate stamp.
    assert chat.updated_at is Conversation.updated_at


async def test_any_other_write_leaves_the_date_to_the_column() -> None:
    chat = Conversation(title="Client letter", updated_at=LAST_ACTIVITY)

    await conversation_repo.update_conversation(
        _session(), db_conversation=chat, update_data={"title": "Letter"}
    )

    assert chat.title == "Letter"
    assert chat.updated_at == LAST_ACTIVITY
