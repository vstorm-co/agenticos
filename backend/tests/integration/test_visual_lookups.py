"""The transcript reads visuals are rebuilt from, against a real database.

A visual's id and a picture's file name are the model's to choose, so each read
is scoped to one conversation in its WHERE clause - and only reading rows from a
second thread back proves the scope holds.
"""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import pytest
from pydantic_ai import RunContext
from pydantic_ai.models.test import TestModel
from pydantic_ai.usage import RunUsage
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities.visuals._toolset import VisualsToolset
from app.agents.deps import AgentDeps
from app.db.models.agent import Agent
from app.db.models.agent_run import AgentRun
from app.db.models.chat_file import ChatFile
from app.db.models.conversation import Conversation, Message, ToolCall
from app.db.models.organization import Organization
from app.db.models.user import User
from app.repositories import chat_file as chat_file_repo
from app.repositories import conversation as conversation_repo
from app.services import visual as visuals

pytestmark = [pytest.mark.anyio, pytest.mark.security]

NAMES = ("draw", "revise_visual")


async def _thread(db: AsyncSession) -> tuple[User, Message]:
    owner = User(
        id=uuid.uuid4(),
        email=f"{uuid.uuid4().hex}@example.com",
        hashed_password="x",
        is_active=True,
    )
    db.add(owner)
    await db.flush()
    organization = Organization(
        id=uuid.uuid4(),
        name="Acme",
        slug=f"acme-{uuid.uuid4().hex[:8]}",
        created_by_user_id=owner.id,
    )
    db.add(organization)
    await db.flush()
    conversation = Conversation(
        id=uuid.uuid4(), user_id=owner.id, organization_id=organization.id, title="t"
    )
    db.add(conversation)
    await db.flush()
    message = Message(
        id=uuid.uuid4(), conversation_id=conversation.id, role="assistant", content="drew"
    )
    db.add(message)
    await db.flush()
    return owner, message


DREW = ("Drew ", "Revised ")


async def _call(
    db: AsyncSession,
    message: Message,
    call_id: str,
    *,
    name: str = "draw",
    status: str = "completed",
    result: str = "Drew it.",
    at: int,
    ui_visibility: str | None = None,
) -> None:
    db.add(
        ToolCall(
            id=uuid.uuid4(),
            message_id=message.id,
            tool_call_id=call_id,
            tool_name=name,
            args={"title": call_id},
            status=status,
            result=result,
            started_at=datetime(2026, 10, 16, tzinfo=UTC) + timedelta(seconds=at),
            ui_visibility=ui_visibility,
        )
    )
    await db.flush()


class TestToolCalls:
    async def test_the_newest_returned_visuals_come_oldest_first(self, db) -> None:
        _, message = await _thread(db)
        await _call(db, message, "a", at=1)
        await _call(db, message, "b", name="revise_visual", at=2)
        await _call(db, message, "c", at=3)
        await _call(db, message, "failed", status="failed", at=4)
        await _call(db, message, "other", name="web_fetch", at=5)
        await _call(db, message, "refused", result="A drawing may not load a script.", at=6)

        calls = await conversation_repo.visual_call_summaries(
            db, conversation_id=message.conversation_id, names=NAMES, result_prefixes=DREW, limit=2
        )

        assert [call.tool_call_id for call in calls] == ["b", "c"]
        assert calls[0].title == "b"

    async def test_a_call_is_found_only_in_its_own_conversation(self, db) -> None:
        _, mine = await _thread(db)
        _, theirs = await _thread(db)
        await _call(db, theirs, "theirs", at=1)
        await _call(db, mine, "mine", at=1)
        await _call(db, mine, "steered", result="`content` is empty. Pass the whole drawing.", at=2)

        def find(call_id: str):
            return conversation_repo.tool_call_in_conversation(
                db,
                conversation_id=mine.conversation_id,
                tool_call_id=call_id,
                names=NAMES,
                result_prefixes=DREW,
            )

        found = await find("mine")
        reached = await find("theirs")
        # A call steered away is stored completed too, and drew nothing.
        assert await find("steered") is None

        assert found is not None
        assert found.tool_name == "draw"
        assert found.agent_id is None
        assert reached is None

    async def test_a_call_is_read_back_within_its_conversation_and_not_from_a_refused_turn(
        self, db
    ) -> None:
        _, mine = await _thread(db)
        _, theirs = await _thread(db)
        await _call(db, theirs, "theirs", at=1)
        await _call(db, mine, "mine", at=1)

        async def read(call_id: str, *, tool_name: str = "draw", agent_id=None):
            return await conversation_repo.recorded_tool_call(
                db,
                conversation_id=mine.conversation_id,
                tool_call_id=call_id,
                tool_name=tool_name,
                agent_id=agent_id,
            )

        found = await read("mine")
        assert found is not None
        assert (found.tool_name, found.args, found.result) == (
            "draw",
            {"title": "mine"},
            "Drew it.",
        )
        assert await read("theirs") is None
        assert await read("mine", tool_name="execute") is None

        # A call its author hid belongs to the agent that made it.
        thread = await db.get(Conversation, mine.conversation_id)
        assert thread is not None
        agent = Agent(organization_id=thread.organization_id, slug="reader", name="Reader")
        db.add(agent)
        await db.flush()
        mine.agent_id = agent.id
        await _call(db, mine, "hidden", at=2, ui_visibility="private")
        assert await read("hidden", agent_id=uuid.uuid4()) is None
        assert await read("hidden", agent_id=agent.id) is not None

        mine.guardrail_refused = True
        await db.flush()
        assert await read("mine") is None


@pytest.mark.security
async def test_listing_is_scoped_to_the_runs_conversation(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner, mine = await _thread(db)
    conversation = await db.get(Conversation, mine.conversation_id)
    assert conversation is not None
    organization_id = conversation.organization_id
    other = Conversation(user_id=owner.id, organization_id=organization_id, title="Other")
    agent = Agent(organization_id=organization_id, slug="artist", name="Artist")
    db.add_all([other, agent])
    await db.flush()
    theirs = Message(conversation_id=other.id, role="assistant", content="drew")
    run = AgentRun(
        organization_id=organization_id, agent_id=agent.id, conversation_id=conversation.id
    )
    other_run = AgentRun(
        organization_id=organization_id, agent_id=agent.id, conversation_id=other.id
    )
    db.add_all([theirs, run, other_run])
    await db.flush()
    await _call(db, theirs, "other-drawing", at=1)
    earlier_ids = [f"drawing-{index}" for index in range(21)]
    for at, call_id in enumerate(earlier_ids):
        await _call(db, mine, call_id, at=at)
    await _call(db, mine, "current", at=21)

    @asynccontextmanager
    async def same_session() -> AsyncIterator[AsyncSession]:
        yield db

    monkeypatch.setattr(visuals, "get_db_context", same_session)
    tools = VisualsToolset()
    svg = '<svg viewBox="0 0 1 1"/>'
    other_deps = AgentDeps(organization_id=organization_id, agent_id=agent.id, run_id=other_run.id)
    other_ctx = RunContext(
        deps=other_deps, model=TestModel(), usage=RunUsage(), tool_call_id="other-current"
    )
    other_result = await tools.draw(
        other_ctx, title="Other drawing", kind="svg", height=480, content=svg
    )
    assert other_result.startswith("Drew 'Other drawing' as visual `other-current`.")
    deps = AgentDeps(organization_id=organization_id, agent_id=agent.id, run_id=run.id)
    ctx = RunContext(deps=deps, model=TestModel(), usage=RunUsage(), tool_call_id="current")
    result = await tools.draw(ctx, title="Current drawing", kind="svg", height=480, content=svg)
    assert result.startswith("Drew 'Current drawing' as visual `current`.")

    listed = await tools.list_visuals(ctx)
    assert [(item.id, item.title) for item in listed] == [
        *((call_id, call_id) for call_id in earlier_ids),
        ("current", "Current drawing"),
    ]


class TestAttachments:
    async def test_the_newest_attachment_of_a_name_in_the_thread_is_found(self, db) -> None:
        owner, mine = await _thread(db)
        _, theirs = await _thread(db)
        for message, path, at in ((mine, "old", 1), (mine, "new", 2), (theirs, "theirs", 3)):
            db.add(
                ChatFile(
                    id=uuid.uuid4(),
                    user_id=owner.id,
                    message_id=message.id,
                    filename="photo.png",
                    mime_type="image/png",
                    size=8,
                    storage_path=path,
                    file_type="image",
                    created_at=datetime(2026, 10, 16, tzinfo=UTC) + timedelta(seconds=at),
                )
            )
        await db.flush()

        found = await chat_file_repo.latest_named_in_conversation(
            db, "photo.png", conversation_id=mine.conversation_id
        )
        missing = await chat_file_repo.latest_named_in_conversation(
            db, "other.png", conversation_id=mine.conversation_id
        )

        assert found is not None
        assert found.storage_path == "new"
        assert missing is None


class TestTheIndex:
    async def test_a_drawing_is_indexed_once_and_listed_for_its_person(self, db) -> None:
        from app.repositories import visual as visual_repo

        owner, message = await _thread(db)
        conversation = await db.get(Conversation, message.conversation_id)
        assert conversation is not None
        await _call(db, message, "a", at=0)
        await _call(db, message, "b", at=1)
        for call_id, title in (("a", "First"), ("a", "Again"), ("b", "Second")):
            await visual_repo.record(
                db,
                organization_id=conversation.organization_id,
                conversation_id=conversation.id,
                tool_call_id=call_id,
                agent_id=None,
                user_id=owner.id,
                title=title,
                kind="svg",
                revision_of=None,
            )

        listed = await visual_repo.recent(
            db, organization_id=conversation.organization_id, user_id=owner.id, limit=10
        )
        assert sorted(row.title for row, _ in listed) == ["First", "Second"]
        assert {visibility for _, visibility in listed} == {None}

        row = await visual_repo.get_by_call(db, conversation_id=conversation.id, tool_call_id="a")
        assert row is not None
        assert repr(row).startswith("<Visual(")
        await visual_repo.update(db, db_visual=row, thumbnail_path="media/x")
        assert (
            await visual_repo.get(db, row.id, organization_id=conversation.organization_id)
        ).thumbnail_path == "media/x"
        assert await visual_repo.get(db, row.id, organization_id=uuid.uuid4()) is None

    async def test_a_drawing_is_listed_with_its_call_s_visibility_and_only_while_it_has_one(
        self, db
    ) -> None:
        from app.repositories import visual as visual_repo

        owner, message = await _thread(db)
        conversation = await db.get(Conversation, message.conversation_id)
        assert conversation is not None
        await _call(db, message, "hidden", at=0, ui_visibility="private")
        await _call(db, message, "shown", at=1)
        for call_id in ("hidden", "shown", "removed"):
            await visual_repo.record(
                db,
                organization_id=conversation.organization_id,
                conversation_id=conversation.id,
                tool_call_id=call_id,
                agent_id=None,
                user_id=owner.id,
                title=call_id,
                kind="svg",
                revision_of=None,
            )

        listed = await visual_repo.recent(
            db, organization_id=conversation.organization_id, user_id=owner.id, limit=10
        )
        assert {row.title: visibility for row, visibility in listed} == {
            "hidden": "private",
            "shown": None,
        }


async def test_renamed_visuals_keep_their_identity_and_external_names_stay_generic(db) -> None:
    _, message = await _thread(db)
    for call_id, name, tool_id, presentation in [
        ("legacy", "draw", None, None),
        ("renamed", "sketch", "draw", None),
        ("external", "draw", None, "generic"),
    ]:
        row = await conversation_repo.create_tool_call(
            db,
            message_id=message.id,
            tool_call_id=call_id,
            tool_name=name,
            tool_id=tool_id,
            presentation_kind=presentation,
            args={"title": call_id},
            started_at=datetime.now(UTC),
        )
        await conversation_repo.complete_tool_call(
            db, db_tool_call=row, result="Drew it.", completed_at=datetime.now(UTC)
        )
    calls = await conversation_repo.visual_call_summaries(
        db,
        conversation_id=message.conversation_id,
        names=NAMES,
        result_prefixes=DREW,
        limit=10,
    )
    assert [(call.tool_call_id, call.tool_name) for call in calls] == [
        ("legacy", "draw"),
        ("renamed", "draw"),
    ]
    renamed = await conversation_repo.tool_call_in_conversation(
        db,
        conversation_id=message.conversation_id,
        tool_call_id="renamed",
        names=NAMES,
        result_prefixes=DREW,
    )
    assert renamed is not None and renamed.tool_name == "draw"
    assert (
        await conversation_repo.tool_call_in_conversation(
            db,
            conversation_id=message.conversation_id,
            tool_call_id="external",
            names=NAMES,
            result_prefixes=DREW,
        )
        is None
    )
