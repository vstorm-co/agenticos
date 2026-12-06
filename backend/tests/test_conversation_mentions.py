"""The unit edges of telling people named in a chat; the journeys are integration tests."""

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.core.exceptions import NotFoundError
from app.db.models.user import User
from app.schemas.mention import MentionRef, MentionRequest
from app.services import conversation_mentions as module
from app.services.conversation_mentions import ConversationMentionService, member_ids

pytestmark = pytest.mark.anyio


def test_member_ids_keep_people_only_once_and_drop_malformed_ids() -> None:
    person = uuid4()
    refs = [
        MentionRef(kind="agent", id=str(uuid4())),
        MentionRef(kind="member", id="not-a-uuid"),
        MentionRef(kind="member", id=str(person)),
        MentionRef(kind="member", id=str(person)),
    ]

    assert member_ids(refs) == [person]


@pytest.mark.parametrize("chat_exists", [True, False])
async def test_nobody_is_told_without_a_chat_or_a_named_member(
    monkeypatch: pytest.MonkeyPatch, chat_exists: bool
) -> None:
    """A chat deleted under the turn, or a mention of nobody in the organization,
    tells no one and fails nothing."""
    named = {uuid4(): "Anna"} if not chat_exists else {}
    monkeypatch.setattr(module.member_repo, "get_names_for_users", AsyncMock(return_value=named))
    read_chat = AsyncMock(side_effect=NotFoundError(message="Conversation not found"))
    monkeypatch.setattr(module.ConversationService, "get_conversation", read_chat)
    author = User(id=uuid4(), email="author@example.com")

    delivery = await ConversationMentionService(AsyncMock()).deliver(
        author=author,
        organization_id=uuid4(),
        conversation_id=uuid4(),
        message_id=uuid4(),
        text="@Anna look",
        refs=[MentionRequest(kind="member", id=str(uuid4()))],
    )

    assert delivery.told == [] and delivery.unreached == []
    assert read_chat.await_count == (0 if chat_exists else 1)
