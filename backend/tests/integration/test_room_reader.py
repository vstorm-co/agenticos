"""An agent reading the room it works in, against real rows.

Every part of the room is within reach - other threads, an old message, any file -
a window at a time, and only while whoever asked is still in the room.
"""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest
from pydantic_ai import BinaryContent, ModelRetry, ToolReturn
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import room_reader
from app.agents.room_reader import RoomReader
from app.db.models.chat_file import ChatFile
from app.db.models.conversation import Message
from app.repositories import room_reading as reading_repo
from app.services import attachments, room_reading
from app.services.attachments import InlineResult
from app.services.room import RoomService
from app.services.room_reading import RoomReading
from tests.integration.room_world import RoomWorld, room_world

pytestmark = [pytest.mark.anyio, pytest.mark.security]

CTX: Any = SimpleNamespace(retry=0, max_retries=1, last_attempt=False)


@pytest.fixture
async def world(db: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> RoomWorld:
    @asynccontextmanager
    async def shared() -> AsyncIterator[AsyncSession]:
        yield db

    monkeypatch.setattr(room_reading, "get_db_context", shared)
    return await room_world(db)


def _reader(world: RoomWorld, name: str = "ada", **more: Any) -> RoomReader:
    return RoomReader(RoomReading(world.organization.id, world.room.id, world.id(name)), **more)


async def _file(world: RoomWorld, message_id: uuid.UUID, name: str, **more: Any) -> ChatFile:
    values: dict[str, Any] = {
        "mime_type": "text/plain",
        "size": 12,
        "storage_path": f"x/{name}",
        "file_type": "text",
        **more,
    }
    file = ChatFile(user_id=world.id("ada"), message_id=message_id, filename=name, **values)
    world.db.add(file)
    await world.db.flush()
    return file


class TestReading:
    async def test_the_room_names_its_threads_and_files_without_opening_them(self, world):
        head = await world.say("ada", "Budget for spring")
        reply = await world.say("grace", "Forty thousand", reply_to=head)
        file = await _file(world, head, "plan.txt")

        page = await _reader(world)._read(CTX)

        assert "Ada" in page and "Budget for spring" in page
        assert "1 replies: read_room(thread_id)" in page
        assert f"file {file.id}: plan.txt" in page
        assert "Forty thousand" not in page and str(reply) not in page
        assert "This is the beginning." in page

    async def test_another_thread_opens_by_the_message_it_is_under(self, world):
        head = await world.say("ada", "Budget for spring")
        await world.say("grace", "Forty thousand", reply_to=head)

        page = await _reader(world)._read(CTX, thread_id=str(head))

        assert page.index("Budget for spring") < page.index("Forty thousand")
        assert "read_room(thread_id)" not in page

    async def test_a_long_room_is_read_backwards_a_window_at_a_time(self, world):
        for number in range(5):
            await world.say("ada", f"line {number}")
        reader = _reader(world)

        newest = await reader._read(CTX, limit=2)
        before = int(newest.rsplit("before=", 1)[1].rstrip("."))
        older = await reader._read(CTX, limit=50, before=before)

        assert "line 3" in newest and "line 4" in newest and "line 2" not in newest
        assert "line 2" in older and "line 3" not in older
        assert "This is the beginning." in older

    async def test_a_window_too_large_ends_early_and_says_where_to_go_on(self, world, monkeypatch):
        monkeypatch.setattr(room_reader, "_MAX_WINDOW_CHARS", 150)
        for number in range(3):
            await world.say("ada", f"line {number} " + "x" * 60)

        page = await _reader(world)._read(CTX)

        assert "line 2" in page and "line 0" not in page
        assert "pass before=" in page

    async def test_a_long_message_is_cut_in_the_room_and_whole_on_its_own(self, world, monkeypatch):
        monkeypatch.setattr(room_reader, "_MAX_LINE_CHARS", 10)
        monkeypatch.setattr(room_reader, "_MAX_WINDOW_CHARS", 20)
        said = await world.say("ada", "0123456789" + "abcdefghij" + "the end")
        reader = _reader(world)

        assert "read_room(message_id)" in await reader._read(CTX)
        first = await reader._read(CTX, message_id=str(said))
        assert "abcdefghij" in first and "pass offset=20" in first
        assert "the end" in await reader._read(CTX, message_id=str(said), offset=20)

    async def test_a_search_finds_words_and_file_names_in_every_thread(self, world):
        head = await world.say("ada", "Budget for spring")
        reply = await world.say("grace", "Forty thousand", reply_to=head)
        await _file(world, reply, "Invoice-07.pdf")
        reader = _reader(world)

        by_words = await reader._read(CTX, search="forty")
        assert f"in thread {head}" in by_words
        assert "Forty thousand" in await reader._read(CTX, search="invoice-07")
        assert "No messages here" in await reader._read(CTX, search="50%")

    async def test_what_was_taken_back_is_not_read(self, world):
        said = await world.say("ada", "Wrong number")
        file = await _file(world, said, "wrong.txt", parsed_content="secret")
        await world.db.execute(update(Message).where(Message.id == said).values(room_removed=True))

        assert "No messages here" in await _reader(world)._read(CTX)
        with pytest.raises(ModelRetry):
            await _reader(world)._open(CTX, str(file.id))

    async def test_an_agents_answer_is_marked_as_one(self, world):
        world.db.add(
            Message(conversation_id=world.room.id, role="assistant", content="Done", ordinal=99)
        )
        await world.db.flush()

        assert "an agent, agent" in await _reader(world)._read(CTX)

    @pytest.mark.parametrize("wrong", [{"thread_id": "x"}, {"message_id": "x"}])
    async def test_a_wrong_id_is_answered_with_where_ids_come_from(self, world, wrong):
        with pytest.raises(ModelRetry, match="read_room"):
            await _reader(world)._read(CTX, **wrong)


class TestWhoMayRead:
    async def test_somebody_outside_the_room_reads_nothing(self, world):
        said = await world.say("ada", "Private")
        file = await _file(world, said, "a.txt", parsed_content="Private")
        reader = _reader(world, "eve")

        assert "can no longer be read" in await reader._read(CTX)
        with pytest.raises(ModelRetry):
            await reader._read(CTX, message_id=str(said))
        with pytest.raises(ModelRetry):
            await reader._open(CTX, str(file.id))

    @pytest.mark.parametrize("change", ["left", "disabled"])
    async def test_losing_access_to_the_room_ends_the_reading(self, world, change: str):
        await world.say("ada", "Private")
        reader = _reader(world, "grace")
        assert "Private" in await reader._read(CTX)

        if change == "disabled":
            world.organization.rooms_enabled = False
            await world.db.flush()
        else:
            await RoomService(world.db).remove_member(
                world.ctx("ada"), world.room.id, world.id("grace")
            )

        assert "can no longer be read" in await reader._read(CTX)

    async def test_a_file_of_another_conversation_is_not_opened(self, world):
        file = ChatFile(
            user_id=world.id("ada"),
            filename="mine.txt",
            mime_type="text/plain",
            size=1,
            storage_path="x",
            file_type="text",
        )
        world.db.add(file)
        await world.db.flush()

        assert await reading_repo.file(world.db, world.room.id, file.id) is None


class TestFiles:
    async def test_a_document_is_read_in_parts(self, world, monkeypatch):
        monkeypatch.setattr(room_reader, "_MAX_WINDOW_CHARS", 10)
        said = await world.say("ada", "The plan")
        file = await _file(world, said, "plan.txt", parsed_content="0123456789rest")
        reader = _reader(world)

        assert "pass offset=10" in str(await reader._open(CTX, str(file.id)))
        assert "rest" in str(await reader._open(CTX, str(file.id), offset=10))

    async def test_a_file_without_text_says_why(self, world):
        said = await world.say("ada", "Files")
        pending = await _file(world, said, "scan.pdf", read_status="pending")
        blob = await _file(world, said, "x.bin", mime_type="application/octet-stream")
        reader = _reader(world)

        assert "still being read" in str(await reader._open(CTX, str(pending.id)))
        assert "no text to show" in str(await reader._open(CTX, str(blob.id)))

    async def test_a_picture_comes_back_as_one(self, world, monkeypatch):
        said = await world.say("ada", "Look")
        file = await _file(world, said, "a.png", mime_type="image/png", file_type="image")
        picture = BinaryContent(data=b"png", media_type="image/png")
        shown = AsyncMock(return_value=InlineResult(images=[picture]))
        monkeypatch.setattr(room_reader, "inline_images", shown)
        reader = _reader(world)

        answer = await reader._open(CTX, str(file.id))
        assert isinstance(answer, ToolReturn) and answer.content == [picture]

        shown.return_value = InlineResult(images=[])
        assert "too large" in str(await reader._open(CTX, str(file.id)))

    async def test_pictures_share_what_one_turn_may_show(self, world, monkeypatch):
        said = await world.say("ada", "Look")
        file = await _file(world, said, "a.png", mime_type="image/png", file_type="image", size=3)
        storage: Any = SimpleNamespace(load=AsyncMock(return_value=b"png"))
        monkeypatch.setattr(attachments, "get_file_storage", lambda: storage)
        monkeypatch.setattr(attachments.settings, "CHAT_TURN_INLINE_MAX_BYTES", 5)
        reader = _reader(world)

        first, second = [await reader._open(CTX, str(file.id)) for _ in range(2)]
        assert isinstance(first, ToolReturn)
        assert "already reached the limit" in str(second)

    async def test_a_document_is_read_the_way_the_agent_reads_them(self, world):
        said = await world.say("ada", "The plan")
        file = await _file(world, said, "plan.pdf", parsed_content="as stored")
        mine: Any = SimpleNamespace(
            file_type="pdf", filename="plan.pdf", parsed_content="as this agent reads it"
        )
        read = AsyncMock(return_value=[mine])

        assert "as this agent reads it" in str(
            await _reader(world, read=read)._open(CTX, str(file.id))
        )
        assert read.await_args.args == ([file],)

    async def test_a_workspace_gets_the_file_as_well(self, world, monkeypatch):
        said = await world.say("ada", "The plan")
        file = await _file(world, said, "plan.txt", parsed_content="text")
        restore = AsyncMock()
        monkeypatch.setattr(attachments.AttachmentRouter, "restore", restore)
        workspace: Any = SimpleNamespace(exists=AsyncMock(side_effect=[True, False]))
        reader = _reader(world, workspace=workspace)

        assert "In your workspace: " in str(await reader._open(CTX, str(file.id)))
        assert "In your workspace" not in str(await reader._open(CTX, str(file.id)))
        assert restore.await_args.args == ([file],)

    async def test_a_file_the_agents_rules_refuse_stays_closed(self, world):
        said = await world.say("ada", "The plan")
        file = await _file(world, said, "plan.txt", parsed_content="forbidden")
        verdict: Any = SimpleNamespace(action="block")

        answer = await _reader(world, screen=lambda _: verdict)._open(CTX, str(file.id))

        assert "forbidden" not in str(answer) and "breaks a rule" in str(answer)


class TestReplyingInsideAThread:
    async def test_the_reply_stays_in_the_thread_and_quotes_what_it_answers(self, world):
        from app.schemas.room import RoomMessagePost

        head = await world.say("ada", "Budget")
        answer = await world.say("grace", "Forty thousand", reply_to=head)

        posted, _ = await RoomService(world.db).post_message(
            world.ctx("ada"),
            world.room.id,
            RoomMessagePost(content="Too much", reply_to_message_id=answer),
        )

        assert posted.reply_to is not None and posted.reply_to.message_id == head
        assert posted.reply_to.quoted is not None
        assert posted.reply_to.quoted.message_id == answer
        assert posted.reply_to.quoted.excerpt == "Forty thousand"

    async def test_answering_the_threads_head_quotes_nothing(self, world):
        from app.schemas.room import RoomMessagePost

        head = await world.say("ada", "Budget")
        posted, _ = await RoomService(world.db).post_message(
            world.ctx("ada"),
            world.room.id,
            RoomMessagePost(content="More", reply_to_message_id=head),
        )

        assert posted.reply_to is not None and posted.reply_to.quoted is None
