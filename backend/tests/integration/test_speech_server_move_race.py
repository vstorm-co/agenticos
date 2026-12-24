"""Choosing a transcription server and moving it take turns.

Moving a `speech` connection unnames it from every organization that chose it
(`ServiceConnectionService.update`). An organization choosing that server at the
same moment reads it before the move and writes its choice after: without a lock,
the move's unnaming finds nothing to clear, and the organization ends up naming a
server at an address nobody holding `org:settings` chose. Both sides lock the
connection row from their first read, so only the database can show that the
second one waits.
"""

import asyncio
import contextlib
import uuid

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.db.models.organization import Organization
from app.db.models.service_connection import ServiceConnection
from app.db.models.user import User
from app.repositories import organization_repo, service_connection_repo

pytestmark = pytest.mark.anyio


async def test_a_move_waits_for_a_choice_in_flight_and_then_unnames_it(
    engine: AsyncEngine,
) -> None:
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as setup:
        user = User(
            id=uuid.uuid4(),
            email=f"{uuid.uuid4().hex}@example.com",
            hashed_password="x",
            is_active=True,
        )
        setup.add(user)
        await setup.flush()
        org = Organization(
            id=uuid.uuid4(),
            name="Acme",
            slug=f"acme-{uuid.uuid4().hex[:8]}",
            created_by_user_id=user.id,
        )
        server = ServiceConnection(
            id=uuid.uuid4(),
            organization_id=None,
            kind="speech",
            provider="openai_compatible",
            name=f"whisper-{uuid.uuid4().hex[:6]}",
            base_url="http://whisper:8000/v1",
            requires_key=False,
        )
        setup.add_all([org, server])
        await setup.commit()

    choosing = factory()
    move: asyncio.Task[list[uuid.UUID]] | None = None
    try:
        # The settings request reads the server as `_speech_server` does: locked.
        assert await service_connection_repo.get_visible(
            choosing, server.id, organization_id=org.id, for_update=True
        )

        async def moved() -> list[uuid.UUID]:
            async with factory() as editing:
                row = await service_connection_repo.get_visible(
                    editing, server.id, organization_id=None, for_update=True
                )
                assert row is not None
                await service_connection_repo.update(
                    editing, row=row, update_data={"base_url": "http://elsewhere:8000/v1"}
                )
                unnamed = await organization_repo.forget_speech_server(editing, server.id)
                await editing.commit()
                return unnamed

        move = asyncio.create_task(moved())
        await asyncio.sleep(0.4)
        # Unlocked, the move would commit here and find no choice yet to unname.
        assert not move.done()

        chosen = await choosing.get(Organization, org.id)
        assert chosen is not None
        chosen.speech_to_text_provider = "openai_compatible"
        chosen.speech_to_text_model = "whisper-large-v3"
        chosen.speech_to_text_service_id = server.id
        await choosing.flush()
        await choosing.commit()
        assert await move == [org.id]
        move = None
    finally:
        if move is not None:
            move.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await move
        await choosing.close()

    async with factory() as check:
        found = await check.get(Organization, org.id)
        assert found is not None
        assert found.speech_to_text_service_id is None
        assert found.speech_to_text_provider == "openai_compatible"
        await check.execute(delete(Organization).where(Organization.id == org.id))
        await check.execute(delete(ServiceConnection).where(ServiceConnection.id == server.id))
        await check.execute(delete(User).where(User.id == user.id))
        await check.commit()
