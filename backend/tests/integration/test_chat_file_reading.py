"""A chat attachment's read, against a real database (#3986).

The fence on `settle_reading` is SQL: a background read that finishes after a turn
switched the file to another reader must settle nothing. And the columns the reading
state lives in are CHECK-constrained, which only Postgres enforces.
"""

import uuid

import pytest
from sqlalchemy.exc import IntegrityError

from app.db.models.chat_file import ChatFile
from app.db.models.user import User
from app.repositories import chat_file_repo

pytestmark = pytest.mark.anyio


async def _pending(db, read_by: str) -> ChatFile:
    user = User(
        id=uuid.uuid4(),
        email=f"{uuid.uuid4().hex}@example.com",
        hashed_password="x",
        is_active=True,
    )
    db.add(user)
    await db.flush()
    chat_file = await chat_file_repo.create(
        db,
        user_id=user.id,
        filename="scan.pdf",
        mime_type="application/pdf",
        size=10,
        storage_path="u/1/scan.pdf",
        file_type="pdf",
    )
    return await chat_file_repo.start_reading(
        db, db_file=chat_file, read_by=read_by, read_status="pending", parsed_content=None
    )


async def test_a_read_settles_the_file_it_was_queued_for(db) -> None:
    chat_file = await _pending(db, "connection:one")

    settled = await chat_file_repo.settle_reading(
        db,
        chat_file.id,
        read_by="connection:one",
        read_status="ready",
        parsed_content="# Contract",
        read_error=None,
    )
    await db.refresh(chat_file)

    assert settled is True
    assert (chat_file.read_status, chat_file.parsed_content) == ("ready", "# Contract")


async def test_a_read_a_turn_took_over_settles_nothing(db) -> None:
    chat_file = await _pending(db, "connection:one")
    await chat_file_repo.start_reading(
        db, db_file=chat_file, read_by="builtin", read_status="ready", parsed_content="built-in"
    )

    settled = await chat_file_repo.settle_reading(
        db,
        chat_file.id,
        read_by="connection:one",
        read_status="ready",
        parsed_content="late answer",
        read_error=None,
    )
    await db.refresh(chat_file)

    assert settled is False
    assert (chat_file.read_by, chat_file.parsed_content) == ("builtin", "built-in")


async def test_a_new_row_is_ready_and_a_status_outside_the_four_is_refused(db) -> None:
    chat_file = await _pending(db, "builtin")
    await chat_file_repo.start_reading(
        db, db_file=chat_file, read_by="builtin", read_status="ready", parsed_content=None
    )
    assert chat_file.read_status == "ready"

    with pytest.raises(IntegrityError):
        await chat_file_repo.start_reading(
            db, db_file=chat_file, read_by="builtin", read_status="reading", parsed_content=None
        )
