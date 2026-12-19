"""A conversation's work status: To do, In progress or Done (#3745).

One value for everyone who reads the thread, written the way its title is: by its
owner, or by a member it was shared with to edit. A share to view reads the
status and cannot change it, and the column refuses anything but the three.
"""

import uuid
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.db.models.conversation import Conversation
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.user import User
from app.repositories import conversation_share as conversation_share_repo
from app.schemas.conversation import ConversationUpdate
from app.services.conversation import ConversationService

pytestmark = [pytest.mark.anyio, pytest.mark.security]


async def _user(db: AsyncSession) -> User:
    user = User(email=f"{uuid.uuid4().hex}@example.com", hashed_password="x", is_active=True)
    db.add(user)
    await db.flush()
    return user


async def _shared_chat(db: AsyncSession) -> tuple[Conversation, User, User, User]:
    """A chat, its owner, a member who may edit it and one who may only read it."""
    owner, editor, reader = await _user(db), await _user(db), await _user(db)
    org = Organization(
        name="Acme", slug=f"acme-{uuid.uuid4().hex[:8]}", created_by_user_id=owner.id
    )
    db.add(org)
    await db.flush()
    db.add_all(
        [
            OrganizationMember(organization_id=org.id, user_id=member.id)
            for member in (owner, editor, reader)
        ]
    )
    chat = Conversation(user_id=owner.id, organization_id=org.id, title="Client letter")
    db.add(chat)
    await db.flush()
    await conversation_share_repo.create(
        db, conversation_id=chat.id, shared_by=owner.id, shared_with=editor.id, permission="edit"
    )
    await conversation_share_repo.create(
        db, conversation_id=chat.id, shared_by=owner.id, shared_with=reader.id, permission="view"
    )
    return chat, owner, editor, reader


async def test_an_editor_of_a_shared_chat_sets_its_status_for_everyone(db: AsyncSession) -> None:
    chat, owner, editor, _reader = await _shared_chat(db)
    service = ConversationService(db)

    updated = await service.update_conversation(
        chat.id,
        ConversationUpdate(work_status="in_progress"),
        organization_id=chat.organization_id,
        user_id=editor.id,
    )

    assert updated.work_status == "in_progress"
    seen_by_owner = await service.get_conversation(
        chat.id, organization_id=chat.organization_id, user_id=owner.id
    )
    assert seen_by_owner.work_status == "in_progress"


async def test_a_share_to_view_cannot_change_the_status(db: AsyncSession) -> None:
    chat, _owner, _editor, reader = await _shared_chat(db)

    with pytest.raises(NotFoundError):
        await ConversationService(db).update_conversation(
            chat.id,
            ConversationUpdate(work_status="done"),
            organization_id=chat.organization_id,
            user_id=reader.id,
        )

    await db.refresh(chat)
    assert chat.work_status is None


async def test_null_clears_the_status_and_an_absent_field_keeps_it(db: AsyncSession) -> None:
    chat, owner, _editor, _reader = await _shared_chat(db)
    service = ConversationService(db)
    scope = {"organization_id": chat.organization_id, "user_id": owner.id}

    await service.update_conversation(chat.id, ConversationUpdate(work_status="done"), **scope)
    kept = await service.update_conversation(chat.id, ConversationUpdate(title="Letter"), **scope)
    assert kept.work_status == "done"

    cleared = await service.update_conversation(
        chat.id, ConversationUpdate.model_validate({"work_status": None}), **scope
    )
    assert cleared.work_status is None


async def test_only_the_three_statuses_are_accepted(db: AsyncSession) -> None:
    with pytest.raises(ValidationError):
        ConversationUpdate.model_validate({"work_status": "blocked"})

    chat, *_ = await _shared_chat(db)
    chat.work_status = "blocked"
    with pytest.raises(IntegrityError):
        await db.flush()


async def test_a_status_change_keeps_the_chats_last_activity(db: AsyncSession) -> None:
    """Marking a chat Done files it; the list must not date it "just now" and lift it."""
    chat, owner, _editor, _reader = await _shared_chat(db)
    service = ConversationService(db)
    scope = {"organization_id": chat.organization_id, "user_id": owner.id}
    chat.updated_at = datetime(2026, 12, 1, 9, 30, tzinfo=UTC)
    await db.flush()

    filed = await service.update_conversation(
        chat.id, ConversationUpdate(work_status="done"), **scope
    )
    assert filed.work_status == "done"
    assert filed.updated_at == datetime(2026, 12, 1, 9, 30, tzinfo=UTC)

    renamed = await service.update_conversation(
        chat.id, ConversationUpdate(title="Letter"), **scope
    )
    assert renamed.updated_at != datetime(2026, 12, 1, 9, 30, tzinfo=UTC)
