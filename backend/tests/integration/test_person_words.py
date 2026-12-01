"""What one member wrote in a conversation, read as a page fetch may be released by it."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories import conversation as conversation_repo
from tests.integration.test_conversation_fork import _source, _turn, _user

pytestmark = [pytest.mark.anyio, pytest.mark.security]


async def test_only_the_members_own_words_newest_first(db: AsyncSession) -> None:
    conversation = await _source(db)
    person, other = conversation.user_id, (await _user(db)).id
    await _turn(db, conversation, "user", "read example.com", author_user_id=person)
    await _turn(
        db,
        conversation,
        "user",
        "read https://example.com/pricing",
        author_user_id=person,
        model_content="read https://example.com/pricing\n\n[file: https://attached.example/]",
    )
    await _turn(db, conversation, "assistant", "see https://agent.example/")
    await _turn(db, conversation, "user", "and https://other.example/", author_user_id=other)

    words = await conversation_repo.words_of(db, conversation.id, author_user_id=person, limit=10)

    assert words == ["read https://example.com/pricing", "read example.com"]


async def test_it_reads_no_further_back_than_asked(db: AsyncSession) -> None:
    conversation = await _source(db)
    for number in range(3):
        await _turn(db, conversation, "user", f"turn {number}", author_user_id=conversation.user_id)

    words = await conversation_repo.words_of(
        db, conversation.id, author_user_id=conversation.user_id, limit=2
    )

    assert words == ["turn 2", "turn 1"]
