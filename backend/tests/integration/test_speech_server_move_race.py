"""Choosing a transcription server and moving it take turns; so do sending to it and moving it.

Moving a `speech` connection unnames it from every organization that chose it
(`ServiceConnectionService.update`). An organization choosing that server at the
same moment reads it before the move and writes its choice after: without a lock,
the move's unnaming finds nothing to clear, and the organization ends up naming a
server at an address nobody holding `org:settings` chose. Both sides lock the
connection row from their first read, so only the database can show that the
second one waits.

A recording inherits the default the same way: it reads the organization's
choice, and the connection's address later. A move committed in between would
hand it the new address, so the two are read in one statement
(`service_connection_repo.get_speech_default`), and only the database can show
that one snapshot never pairs a choice with an address the move gave.
"""

import asyncio
import contextlib
import uuid
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.exceptions import ConfigurationError
from app.db.models.organization import Organization
from app.db.models.service_connection import ServiceConnection
from app.db.models.user import User
from app.repositories import organization_repo, service_connection_repo
from app.services.transcription import Recording, TranscriptionService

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


async def _a_server_the_organization_chose(
    factory: async_sessionmaker[AsyncSession],
) -> tuple[Organization, ServiceConnection]:
    """An organization whose speech-to-text default names a keyless server, committed."""
    async with factory() as setup:
        user = User(
            id=uuid.uuid4(),
            email=f"{uuid.uuid4().hex}@example.com",
            hashed_password="x",
            is_active=True,
        )
        setup.add(user)
        await setup.flush()
        server = ServiceConnection(
            id=uuid.uuid4(),
            organization_id=None,
            kind="speech",
            provider="openai_compatible",
            name=f"whisper-{uuid.uuid4().hex[:6]}",
            base_url="http://whisper:8000/v1",
            requires_key=False,
        )
        setup.add(server)
        await setup.flush()
        org = Organization(
            id=uuid.uuid4(),
            name="Acme",
            slug=f"acme-{uuid.uuid4().hex[:8]}",
            created_by_user_id=user.id,
            speech_to_text_provider="openai_compatible",
            speech_to_text_model="whisper-large-v3",
            speech_to_text_service_id=server.id,
        )
        setup.add(org)
        await setup.commit()
    return org, server


async def _move(editing: AsyncSession, server_id: uuid.UUID) -> list[uuid.UUID]:
    """What `ServiceConnectionService.update` does to a `speech` connection's address."""
    row = await service_connection_repo.get_visible(
        editing, server_id, organization_id=None, for_update=True
    )
    assert row is not None
    await service_connection_repo.update(
        editing, row=row, update_data={"base_url": "http://elsewhere:8000/v1"}
    )
    return await organization_repo.forget_speech_server(editing, server_id)


async def test_a_recording_resolved_before_a_move_is_not_sent_to_the_new_address(
    engine: AsyncEngine,
) -> None:
    """The recording read the organization's default, then the connection moved and
    the move committed: the connection at its new address is not sent a byte."""
    factory = async_sessionmaker(engine, expire_on_commit=False)
    org, server = await _a_server_the_organization_chose(factory)

    async with factory() as transcribing:
        # What `speech_to_text_settings.resolve` reads: the default names the server.
        resolved = await transcribing.get(Organization, org.id)
        assert resolved is not None
        service_id = resolved.speech_to_text_service_id
        assert service_id == server.id

        async with factory() as editing:
            assert await _move(editing, server.id) == [org.id]
            await editing.commit()

        # The connection alone now reads at an address nobody holding org:settings chose.
        moved = await service_connection_repo.get_visible(
            transcribing, service_id, organization_id=org.id
        )
        assert moved is not None and moved.base_url == "http://elsewhere:8000/v1"

        client = MagicMock()
        with (
            patch("app.services.transcription.httpx.AsyncClient", return_value=client) as made,
            pytest.raises(ConfigurationError) as raised,
        ):
            await TranscriptionService(transcribing).transcribe(
                Recording(content=b"OggS", filename="voice.ogg", mime_type="audio/ogg"),
                organization_id=org.id,
                provider="openai_compatible",
                model="whisper-large-v3",
                secret_id=None,
                shared_key=True,
                service_id=service_id,
            )

        assert raised.value.details["reason"] == "not_configured"
        made.assert_not_called()
        assert not await TranscriptionService(transcribing).has_key(
            org.id,
            provider="openai_compatible",
            secret_id=None,
            shared_key=True,
            service_id=service_id,
        )


async def test_a_move_in_flight_neither_stalls_a_recording_nor_lends_it_its_address(
    engine: AsyncEngine,
) -> None:
    """Until the move commits, the address chosen is the one read, without waiting
    for the move's lock; once it commits, nothing is - and once the organization
    chooses the server again, the new address is, over the session's stale copy."""
    factory = async_sessionmaker(engine, expire_on_commit=False)
    org, server = await _a_server_the_organization_chose(factory)

    async with factory() as transcribing, factory() as editing:
        service = TranscriptionService(transcribing)
        assert await _move(editing, server.id) == [org.id]

        # The move holds the connection and the organization, uncommitted.
        before = await asyncio.wait_for(
            service.usable_server(org.id, server.id, provider="openai_compatible"), timeout=5
        )
        assert before is not None and before.base_url == "http://whisper:8000/v1"

        await editing.commit()
        assert await service.usable_server(org.id, server.id, provider="openai_compatible") is None

        chosen = await editing.get(Organization, org.id)
        assert chosen is not None
        chosen.speech_to_text_service_id = server.id
        await editing.commit()

        again = await service.usable_server(org.id, server.id, provider="openai_compatible")
        assert again is before
        assert again.base_url == "http://elsewhere:8000/v1"


async def test_a_platform_server_one_organization_chose_is_not_anothers_to_use(
    engine: AsyncEngine,
) -> None:
    """A platform server is visible to every organization, but only the ones whose
    default names it send to it: another organization's choice lends it nothing."""
    factory = async_sessionmaker(engine, expire_on_commit=False)
    chooser, server = await _a_server_the_organization_chose(factory)
    async with factory() as setup:
        other = Organization(
            id=uuid.uuid4(),
            name="Globex",
            slug=f"globex-{uuid.uuid4().hex[:8]}",
            created_by_user_id=chooser.created_by_user_id,
        )
        setup.add(other)
        await setup.commit()

    async with factory() as transcribing:
        service = TranscriptionService(transcribing)
        chosen = await service.usable_server(chooser.id, server.id, provider="openai_compatible")
        borrowed = await service.usable_server(other.id, server.id, provider="openai_compatible")

    assert chosen is not None and chosen.id == server.id
    assert borrowed is None
