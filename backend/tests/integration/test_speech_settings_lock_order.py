"""A settings PATCH and a move or deletion of its transcription server take turns.

Moving a `speech` connection, or deleting it, locks the connection, then unnames
it from every organization that chose it - their rows - then audits on each one's
chain (`ServiceConnectionService.update` / `.delete`). A PATCH of the
organization's settings that also names a speech field used to write the
organization and audit first, then lock the server: the same locks in the
opposite order, which PostgreSQL breaks by aborting one side with `deadlock
detected`. The PATCH now locks the server before it writes or audits anything.

The competing edit starts once the PATCH has audited a change of its own -
the point where it held the organization's row and its chain - and runs to
completion against the real database: only Postgres can show who waits for whom.
"""

import asyncio
import contextlib
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.exceptions import BadRequestError, ConcurrentChangeError
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.organization import Organization
from app.db.models.service_connection import ServiceConnection
from app.repositories import organization_repo, service_connection_repo
from app.schemas.organization import OrganizationUpdate
from app.schemas.service_connection import ServiceConnectionUpdate
from app.services import organization as organization_service
from app.services.authz.types import Credential, Execution, Principal
from app.services.organization import OrganizationService
from app.services.service_connection import ServiceConnectionService
from tests.integration.test_deletion_reconciliation import _org, _user
from tests.integration.test_document_delete_mid_ingest import _until_a_statement_waits_on_a_lock
from tests.integration.test_foreign_key_lock_order import _until

pytestmark = pytest.mark.anyio

_MODEL = "whisper-large-v3"


class _World:
    """An organization, its owner and the organization's own transcription server."""

    def __init__(self, engine: AsyncEngine) -> None:
        self.factory = async_sessionmaker(engine, expire_on_commit=False)

    async def open(self, *, chosen: bool) -> None:
        async with self.factory() as s:
            owner = _user()
            s.add(owner)
            await s.flush()
            org = await _org(s, owner)
            server = ServiceConnection(
                id=uuid.uuid4(),
                organization_id=org.id,
                kind="speech",
                provider="openai_compatible",
                name=f"whisper-{uuid.uuid4().hex[:6]}",
                base_url="http://whisper:8000/v1",
                requires_key=False,
            )
            s.add(server)
            await s.flush()
            if chosen:
                org.speech_to_text_provider = "openai_compatible"
                org.speech_to_text_model = _MODEL
                org.speech_to_text_service_id = server.id
            await s.commit()
        self.owner_id = owner.id
        self.organization_id = org.id
        self.server_id = server.id
        self.ctx = Principal(
            user_id=owner.id,
            organization_id=org.id,
            active_member_role="owner",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )

    async def patch(self, data: OrganizationUpdate) -> None:
        async with self.factory() as s:
            await OrganizationService(s).update(self.organization_id, data, self.owner_id)
            await s.commit()

    async def move(self) -> None:
        async with self.factory() as s:
            await ServiceConnectionService(s).update(
                self.ctx,
                self.server_id,
                ServiceConnectionUpdate(base_url="http://elsewhere:8000/v1"),
            )
            await s.commit()

    async def delete(self) -> None:
        async with self.factory() as s:
            await ServiceConnectionService(s).delete(self.ctx, self.server_id)
            await s.commit()

    async def organization(self) -> Organization:
        async with self.factory() as s:
            org = await s.get(Organization, self.organization_id)
            assert org is not None
            return org

    async def server(self) -> ServiceConnection | None:
        async with self.factory() as s:
            return await s.get(ServiceConnection, self.server_id)

    async def actions(self) -> list[str]:
        async with self.factory() as s:
            found = await s.scalars(
                select(AppAdminAuditLog.action)
                .where(AppAdminAuditLog.organization_id == self.organization_id)
                .order_by(AppAdminAuditLog.seq)
            )
            return list(found.all())


async def _while_the_patch_holds_its_audit(
    world: _World,
    monkeypatch: pytest.MonkeyPatch,
    data: OrganizationUpdate,
    edit: Callable[[], Awaitable[None]],
) -> None:
    """The PATCH, with `edit` started - and waiting on a lock - right after the
    PATCH audits `public_live_data`; both must then finish."""
    started: list[asyncio.Task[None]] = []
    record = organization_service.record_audit

    async def audited_then_edited(db: AsyncSession, **kwargs: Any) -> None:
        await record(db, **kwargs)
        if kwargs["action"] == "organization.public_live_data_changed":
            started.append(asyncio.create_task(edit()))
            await _until_a_statement_waits_on_a_lock(world.factory)

    monkeypatch.setattr(organization_service, "record_audit", audited_then_edited)
    try:
        await asyncio.wait_for(world.patch(data), timeout=15)
        assert len(started) == 1
        await asyncio.wait_for(started[0], timeout=15)
    finally:
        for task in started:
            if not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task


async def test_a_patch_and_a_move_of_the_server_it_keeps_both_finish(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The PATCH changes `public_live_data` and only the model; the move of the
    server the organization names waits for it, then unnames the server."""
    world = _World(engine)
    await world.open(chosen=True)

    await _while_the_patch_holds_its_audit(
        world,
        monkeypatch,
        OrganizationUpdate(public_live_data=True, speech_to_text_model="whisper-1"),
        world.move,
    )

    org = await world.organization()
    assert org.public_live_data is True
    assert org.speech_to_text_model == "whisper-1"
    assert org.speech_to_text_service_id is None
    server = await world.server()
    assert server is not None and server.base_url == "http://elsewhere:8000/v1"
    actions = await world.actions()
    assert actions.count("organization.speech_server_unnamed") == 1
    assert "organization.speech_server_changed" not in actions


async def test_a_patch_and_a_deletion_of_the_server_it_keeps_both_finish(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = _World(engine)
    await world.open(chosen=True)

    await _while_the_patch_holds_its_audit(
        world,
        monkeypatch,
        OrganizationUpdate(public_live_data=True, speech_to_text_model="whisper-1"),
        world.delete,
    )

    org = await world.organization()
    assert org.public_live_data is True
    assert org.speech_to_text_service_id is None
    assert await world.server() is None
    actions = await world.actions()
    assert actions.count("organization.speech_server_unnamed") == 1
    assert actions[-1] == "service_connection.deleted"


async def test_a_patch_and_a_deletion_of_the_server_it_names_both_finish(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The server is not named yet: the deletion audits only on the organization's
    chain, which the PATCH used to hold while it went on to lock the server."""
    world = _World(engine)
    await world.open(chosen=False)

    await _while_the_patch_holds_its_audit(
        world,
        monkeypatch,
        OrganizationUpdate(
            public_live_data=True,
            speech_to_text_provider="openai_compatible",
            speech_to_text_model=_MODEL,
            speech_to_text_service_id=world.server_id,
        ),
        world.delete,
    )

    org = await world.organization()
    assert org.public_live_data is True
    assert org.speech_to_text_service_id is None
    assert await world.server() is None
    actions = await world.actions()
    assert actions.index("organization.speech_server_changed") < actions.index(
        "organization.speech_server_unnamed"
    )


async def _after_the_patch_reads_the_organization(
    monkeypatch: pytest.MonkeyPatch, edit: Callable[[], Awaitable[None]]
) -> None:
    """`edit` run to its commit right after the PATCH read the organization, so the
    PATCH's session holds the settings as they were before it."""
    read = organization_repo.get_by_id
    done: list[bool] = []

    async def read_then_edited(db: AsyncSession, org_id: uuid.UUID) -> Organization | None:
        org = await read(db, org_id)
        if not done:
            done.append(True)
            await edit()
        return org

    monkeypatch.setattr(organization_repo, "get_by_id", read_then_edited)


async def test_a_model_change_racing_a_move_does_not_audit_the_unnaming_as_its_own(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The move committed after the PATCH read the organization: the server is no
    longer named. The PATCH, which named no server, used to record
    `speech_server_changed` from the server to nothing in its author's name - the
    move's unnaming, already audited as `speech_server_unnamed`. It now reads the
    settings again under its locks and asks for a server, as the console would."""
    world = _World(engine)
    await world.open(chosen=True)
    await _after_the_patch_reads_the_organization(monkeypatch, world.move)

    with pytest.raises(BadRequestError) as refused:
        await world.patch(OrganizationUpdate(speech_to_text_model="whisper-1"))

    assert refused.value.details["fields"][0]["field"] == "speech_to_text_model"
    org = await world.organization()
    assert org.speech_to_text_model == _MODEL
    assert org.speech_to_text_service_id is None
    assert await world.actions() == [
        "organization.speech_server_unnamed",
        "service_connection.updated",
    ]


async def test_a_server_another_patch_named_meanwhile_is_not_validated_unlocked(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another PATCH named a second server after this one read the organization.
    This one holds only the server it read; locking the new one now would take
    it after the organization's row, the inverted order, so it is refused."""
    world = _World(engine)
    await world.open(chosen=True)
    async with world.factory() as s:
        other = ServiceConnection(
            id=uuid.uuid4(),
            organization_id=world.organization_id,
            kind="speech",
            provider="openai_compatible",
            name=f"whisper-{uuid.uuid4().hex[:6]}",
            base_url="http://other-whisper:8000/v1",
            requires_key=False,
        )
        s.add(other)
        await s.commit()

    async def named_the_other() -> None:
        await world.patch(OrganizationUpdate(speech_to_text_service_id=other.id))

    await _after_the_patch_reads_the_organization(monkeypatch, named_the_other)

    with pytest.raises(ConcurrentChangeError):
        await world.patch(OrganizationUpdate(speech_to_text_model="whisper-1"))

    org = await world.organization()
    assert org.speech_to_text_model == _MODEL
    assert org.speech_to_text_service_id == other.id


async def test_two_patches_naming_different_servers_take_turns(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The organization's row is held from the moment its settings are re-read, not
    only from its first write: a second PATCH naming another server waits there,
    then finds the first one's server stored and not held, and is refused rather
    than writing a choice checked against settings that are no longer there."""
    world = _World(engine)
    await world.open(chosen=False)
    async with world.factory() as s:
        other = ServiceConnection(
            id=uuid.uuid4(),
            organization_id=world.organization_id,
            kind="speech",
            provider="openai_compatible",
            name=f"whisper-{uuid.uuid4().hex[:6]}",
            base_url="http://other-whisper:8000/v1",
            requires_key=False,
        )
        s.add(other)
        await s.commit()

    def naming(server_id: uuid.UUID) -> OrganizationUpdate:
        return OrganizationUpdate(
            speech_to_text_provider="openai_compatible",
            speech_to_text_model=_MODEL,
            speech_to_text_service_id=server_id,
        )

    second: list[asyncio.Task[None]] = []
    hold = organization_repo.hold_speech_settings

    async def held_then_raced(db: AsyncSession, org: Organization) -> Organization:
        held = await hold(db, org)
        if not second:
            second.append(asyncio.create_task(world.patch(naming(other.id))))
            await _until_a_statement_waits_on_a_lock(world.factory)
        return held

    monkeypatch.setattr(organization_repo, "hold_speech_settings", held_then_raced)
    try:
        await asyncio.wait_for(world.patch(naming(world.server_id)), timeout=15)
        with pytest.raises(ConcurrentChangeError):
            await asyncio.wait_for(second[0], timeout=15)
    finally:
        for task in second:
            if not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task

    org = await world.organization()
    assert org.speech_to_text_service_id == world.server_id
    assert (await world.actions()).count("organization.speech_server_changed") == 1


async def test_two_patches_swapping_two_servers_take_them_in_one_order(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two organizations on two deployment servers each name the other's. Each
    PATCH holds the server it stores and the one it names: taken in the order
    each request lists them, the first holds one and waits for the second while
    the other holds the second and waits for the first."""
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as s:
        owner = _user()
        s.add(owner)
        await s.flush()
        servers = sorted(
            (
                ServiceConnection(
                    id=uuid.uuid4(),
                    organization_id=None,
                    kind="speech",
                    provider="openai_compatible",
                    name=f"whisper-{uuid.uuid4().hex[:6]}",
                    base_url=f"http://whisper-{n}:8000/v1",
                    requires_key=False,
                )
                for n in range(2)
            ),
            key=lambda server: server.id,
        )
        s.add_all(servers)
        await s.flush()
        orgs = [await _org(s, owner), await _org(s, owner)]
        for org, server in zip(orgs, servers, strict=True):
            org.speech_to_text_provider = "openai_compatible"
            org.speech_to_text_model = _MODEL
            org.speech_to_text_service_id = server.id
        await s.commit()
    low, high = (server.id for server in servers)

    async def naming(org: Organization, server_id: uuid.UUID) -> None:
        async with factory() as s:
            await OrganizationService(s).update(
                org.id, OrganizationUpdate(speech_to_text_service_id=server_id), owner.id
            )
            await s.commit()

    second: list[asyncio.Task[None]] = []
    lock = service_connection_repo.get_visible

    async def locked_then_raced(
        db: AsyncSession, service_id: uuid.UUID, **kwargs: Any
    ) -> ServiceConnection | None:
        row = await lock(db, service_id, **kwargs)
        if not second:
            second.append(asyncio.create_task(naming(orgs[1], low)))
            await _until_a_statement_waits_on_a_lock(factory)
        return row

    monkeypatch.setattr(service_connection_repo, "get_visible", locked_then_raced)
    try:
        await asyncio.wait_for(naming(orgs[0], high), timeout=15)
        await asyncio.wait_for(second[0], timeout=15)
    finally:
        for task in second:
            if not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task

    async with factory() as s:
        named = await s.scalars(
            select(Organization.speech_to_text_service_id)
            .where(Organization.id.in_([org.id for org in orgs]))
            .order_by(Organization.id == orgs[1].id)
        )
        assert list(named) == [high, low]


async def test_a_patch_of_other_settings_waits_for_a_speech_patch_holding_the_row(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The speech settings re-read under the organization's row stay the row's
    until the PATCH commits: a PATCH naming no speech field writes the same row,
    and waits from the re-read on, not only from the speech PATCH's own write."""
    world = _World(engine)
    await world.open(chosen=True)
    other: list[asyncio.Task[None]] = []
    waited: list[bool] = []
    hold = organization_repo.hold_speech_settings

    async def held_then_raced(db: AsyncSession, org: Organization) -> Organization | None:
        held = await hold(db, org)
        if not other:
            other.append(asyncio.create_task(world.patch(OrganizationUpdate(name="Renamed"))))
            await _until(world.factory, other[0].done)
            waited.append(not other[0].done())
        return held

    monkeypatch.setattr(organization_repo, "hold_speech_settings", held_then_raced)
    try:
        await asyncio.wait_for(
            world.patch(OrganizationUpdate(speech_to_text_language="fr")), timeout=15
        )
        await asyncio.wait_for(other[0], timeout=15)
    finally:
        for task in other:
            if not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task

    assert waited == [True]
    org = await world.organization()
    assert (org.name, org.speech_to_text_language) == ("Renamed", "fr")
