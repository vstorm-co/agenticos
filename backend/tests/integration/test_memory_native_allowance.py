"""An agent's own memory tools are held to the person's note allowance (#3959 review).

`write_memory` and `edit_memory` write through `_native`, apart from the person's own
saves and from maintenance; without the check they filled the room a person's next
save was then refused for. Each call opens its own session; here it is the test's.
"""

import uuid
from contextlib import asynccontextmanager

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.memory_keys import person_owner_key, room_owner_key
from app.db.models.agent import Agent
from app.db.models.memory import AgentMemoryFile
from app.db.models.organization import Organization
from app.db.models.user import User
from app.services import memory as memory_store
from app.services.memory import _native, facade

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def _own_session(monkeypatch: pytest.MonkeyPatch, db: AsyncSession) -> None:
    @asynccontextmanager
    async def reuse():
        yield db

    monkeypatch.setattr(_native, "get_db_context", reuse)


async def _world(db: AsyncSession) -> tuple[User, Organization, Agent]:
    user = User(email=f"{uuid.uuid4()}@example.com", hashed_password="x", full_name="Ada")
    db.add(user)
    await db.flush()
    org = Organization(name="Acme", slug=f"acme-{uuid.uuid4().hex[:8]}", created_by_user_id=user.id)
    db.add(org)
    await db.flush()
    agent = Agent(
        organization_id=org.id,
        name="Helper",
        created_by_user_id=user.id,
        slug=f"a-{uuid.uuid4().hex[:8]}",
    )
    db.add(agent)
    await db.flush()
    return user, org, agent


async def test_an_agent_s_notes_about_a_person_stop_at_their_allowance(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(facade, "MAX_PERSONAL_NOTE_CHARS", 20)
    user, org, agent = await _world(db)
    person = person_owner_key(user.id)

    async def write(name: str, content: str, owner_key: str = person) -> bool:
        return await memory_store.write_file(
            organization_id=org.id,
            agent_id=agent.id,
            owner_key=owner_key,
            name=name,
            content=content,
            description=None,
            kind="note",
            run_id=None,
        )

    async def edit(content: str) -> bool:
        return await memory_store.edit_file(
            organization_id=org.id,
            agent_id=agent.id,
            owner_key=person,
            name="prefs",
            content=content,
            run_id=None,
        )

    written = await write("prefs", "x" * 15)
    assert written
    with pytest.raises(memory_store.NotesFull):
        await write("more", "y" * 10)
    assert await db.scalar(select(AgentMemoryFile).where(AgentMemoryFile.name == "more")) is None

    # The 15-character body an edit replaces stays in the history: 15 + 3 kept.
    edited = await edit("z" * 3)
    assert edited
    with pytest.raises(memory_store.NotesFull):
        await edit("z" * 5)
    note = await db.scalar(select(AgentMemoryFile).where(AgentMemoryFile.name == "prefs"))
    assert note is not None and note.content == "zzz"

    # A room's notes are nobody's, so its allowance is not the person's.
    in_room = await write("room", "r" * 50, owner_key=room_owner_key("slack", "C1"))
    assert in_room
