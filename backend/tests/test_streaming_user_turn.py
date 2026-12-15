"""What the streaming socket writes as the user's turn.

`persist_user_turn` is the one write site that does not go through
`TranscriptService.record`, so it composes the same named body itself when a
message arrives blank beside its files (#750). The dashboard's composer
substitutes a placeholder before sending, so only a raw WebSocket client ever
reaches this - which is exactly why it went unnoticed.
"""

import uuid
from contextlib import asynccontextmanager
from unittest.mock import MagicMock, create_autospec, patch

import pytest

from app.core.exceptions import BadRequestError, NotFoundError
from app.services.agent import persist_user_turn
from app.services.conversation import ConversationService

pytestmark = pytest.mark.anyio


@asynccontextmanager
async def _db_context():
    yield MagicMock()


def _service(attached):
    service = create_autospec(ConversationService, instance=True)
    service.create_conversation.return_value = MagicMock(id=uuid.uuid4())
    service.add_message.return_value = MagicMock(id=uuid.uuid4())
    service.list_attached_files.return_value = attached
    return service


async def _persist(service, message, file_ids, client_message_id: str | None = None):
    with (
        patch("app.services.agent.get_db_context", _db_context),
        patch("app.services.agent.ConversationService", return_value=service),
    ):
        return await persist_user_turn(
            MagicMock(id=uuid.uuid4()),
            message,
            file_ids,
            requested_conversation_id=None,
            current_conversation_id=None,
            organization_id=uuid.uuid4(),
            client_message_id=client_message_id,
        )


async def test_a_blank_message_beside_files_is_written_naming_what_arrived():
    """A photo sent with no words off a raw client is a turn somebody took.

    Same body, same vocabulary as `TranscriptService.record` writes for the
    non-streaming surfaces - a blank user message reads as somebody sending
    nothing (#750).
    """
    service = _service(
        [
            MagicMock(file_type="image", filename="photo.jpg"),
            MagicMock(file_type="spreadsheet", filename="q3.xlsx"),
        ]
    )

    await _persist(service, "", ["f1", "f2"])

    written = service.add_message.call_args.args[1]
    assert (written.role, written.content) == (
        "user",
        "Attached image: photo.jpg\nAttached file: q3.xlsx",
    )


async def test_a_typed_message_is_never_replaced():
    """The naming fills only a turn that said nothing; words stay verbatim."""
    service = _service([MagicMock(file_type="image", filename="photo.jpg")])

    await _persist(service, "co tu widzisz", ["f1"])

    assert service.add_message.call_args.args[1].content == "co tu widzisz"
    service.list_attached_files.assert_not_called()


async def test_a_blank_message_with_no_files_stays_blank():
    """The session refuses this frame before persisting, but the write site must
    not invent a body on its own: nothing arrived, so there is nothing to name."""
    service = _service([])

    await _persist(service, "", [])

    assert service.add_message.call_args.args[1].content == ""
    service.list_attached_files.assert_not_called()


async def test_submission_correlation_survives_a_lost_persistence_frame():
    service = _service([])
    await _persist(service, "same prompt", [], client_message_id="client-123")
    written = service.add_message.call_args.args[1]
    assert written.client_message_id == "client-123"


@pytest.mark.security
@pytest.mark.parametrize("value", ["", " ", " padded", "x" * 129, 1, []])
async def test_invalid_submission_correlation_is_refused_before_persisting(value):
    service = _service([])
    with pytest.raises(BadRequestError, match="Invalid client message id"):
        await _persist(service, "prompt", [], client_message_id=value)
    service.add_message.assert_not_called()


@pytest.mark.parametrize(
    "case",
    ["ok", "missing", "archived", "deleted", "foreign", "other_user", "assistant", "changed"],
)
async def test_retry_reuses_only_an_unchanged_prompt_owned_by_the_caller(case: str) -> None:
    service = _service([])
    user = MagicMock(id=uuid.uuid4())
    thread = uuid.uuid4()
    organization = uuid.uuid4()
    service.get_conversation.return_value = MagicMock(is_archived=case == "archived")
    original = MagicMock(
        id=uuid.uuid4(),
        conversation_id=uuid.uuid4() if case == "foreign" else thread,
        author_user_id=uuid.uuid4() if case == "other_user" else user.id,
        role="assistant" if case == "assistant" else "user",
        content="changed" if case == "changed" else "hello",
    )
    service.get_message.return_value = original
    if case == "deleted":
        service.get_message.side_effect = NotFoundError(message="Message not found")
    service.model_text.return_value = "Original speaker: hello"
    with (
        patch("app.services.agent.get_db_context", _db_context),
        patch("app.services.agent.ConversationService", return_value=service),
        patch("app.services.agent.ChatParticipantService", autospec=True) as participants,
    ):
        agent = uuid.uuid4()
        operation = persist_user_turn(
            user,
            "hello",
            ["file"],
            None if case == "missing" else str(thread),
            None,
            organization,
            participant_agent_ids=[agent],
            retry_of=str(original.id),
        )
        if case == "ok":
            prompt = await operation
            assert prompt.message_id == original.id
            assert prompt.for_model == "Original speaker: hello"
            service.get_conversation.assert_awaited_once_with(
                thread,
                organization_id=organization,
                user_id=user.id,
                for_write=True,
                turn=True,
                include_favourite=False,
            )
            participants.return_value.reserve.assert_awaited_once_with(
                conversation_id=thread, organization_id=organization, agent_ids=[agent]
            )
        else:
            with pytest.raises(BadRequestError):
                await operation
            participants.return_value.reserve.assert_not_awaited()
    service.add_message.assert_not_called()
    service.link_files_to_message.assert_not_called()
