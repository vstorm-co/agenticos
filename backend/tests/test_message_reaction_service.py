"""`MessageReactionService` asks the transcript's own question with the reader's context."""

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.message_reaction import MessageReactionService

pytestmark = pytest.mark.anyio


async def test_a_reaction_is_checked_with_the_readers_context() -> None:
    """A routine's run log admits its reader only through their context, so a
    reaction that dropped it was refused where reading the same message was not."""
    conversation_id, message_id = uuid.uuid4(), uuid.uuid4()
    ctx = MagicMock()
    read = AsyncMock()
    message = MagicMock(conversation_id=conversation_id, role="assistant")
    with (
        patch("app.services.message_reaction.ConversationService") as service,
        patch(
            "app.services.message_reaction.conversation_repo.get_message_by_id",
            new=AsyncMock(return_value=message),
        ),
        patch("app.services.message_reaction.reaction_repo.add", new=AsyncMock()),
        patch("app.services.message_reaction.reactions_by_message", new=AsyncMock(return_value={})),
    ):
        service.return_value.get_conversation = read
        groups = await MessageReactionService(MagicMock()).react(
            conversation_id=conversation_id,
            message_id=message_id,
            user_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            emoji="👍",
            ctx=ctx,
        )

    assert groups == []
    assert read.await_args.kwargs["ctx"] is ctx
