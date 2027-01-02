"""Deleting an organization and editing its transcription servers take turns.

A settings PATCH naming a speech field, and a move or a deletion of a `speech`
connection, lock the connection, then the organization's row, then its audit
chain (`OrganizationService._hold_speech_servers`, `ServiceConnectionService`).
Deleting the organization used to take the same locks the other way round: it
audited `organization.deleted` first, holding the chain, then locked the
organization's row, then reached its own connections through the cascade.
Each pairing closed a cycle PostgreSQL broke by aborting one side with
`deadlock detected`. The deletion now locks the organization's connections
before its row and audits last, as `record_audit` asks.

Each competing edit starts at the point where the deletion held the lock it
used to take out of order, and both run against the real database: only
Postgres can show who waits for whom.
"""

import asyncio
import contextlib
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.background import discard_deferred
from app.core.exceptions import NotFoundError
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.organization import Organization
from app.db.models.service_connection import ServiceConnection
from app.repositories import organization_repo
from app.schemas.organization import OrganizationUpdate
from app.schemas.service_connection import ServiceConnectionUpdate
from app.services import organization as organization_service
from app.services.authz.types import Credential, Execution, Principal
from app.services.organization import OrganizationService
from app.services.service_connection import ServiceConnectionService
from app.services.user import UserService
from tests.integration.test_deletion_reconciliation import _org, _user
from tests.integration.test_document_delete_mid_ingest import _until_a_statement_waits_on_a_lock

pytestmark = pytest.mark.anyio

_MODEL = "whisper-large-v3"


def _server(organization_id: uuid.UUID | None) -> ServiceConnection:
    return ServiceConnection(
        id=uuid.uuid4(),
        organization_id=organization_id,
        kind="speech",
        provider="openai_compatible",
        name=f"whisper-{uuid.uuid4().hex[:6]}",
        base_url="http://whisper:8000/v1",
        requires_key=False,
    )


class _World:
    """An organization, its owner and a transcription server, its own or the
    deployment's, that the organization may have chosen."""

    def __init__(self, engine: AsyncEngine) -> None:
        self.factory = async_sessionmaker(engine, expire_on_commit=False)

    async def open(self, *, chosen: bool, platform: bool = False, personal: bool = False) -> None:
        async with self.factory() as s:
            owner = _user()
            admin = _user()
            admin.is_app_admin = True
            s.add_all([owner, admin])
            await s.flush()
            org = await _org(s, owner, is_personal=personal)
            server = _server(None if platform else org.id)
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
        self.admin_ctx = Principal(
            user_id=admin.id,
            organization_id=org.id,
            active_member_role="viewer",
            account_is_app_admin=True,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )

    async def delete_organization(self) -> None:
        async with self.factory() as s:
            await OrganizationService(s).delete(self.organization_id, self.owner_id)
            await s.commit()
            discard_deferred(s)

    async def delete_account(self) -> None:
        async with self.factory() as s:
            await UserService(s).delete(self.owner_id)
            await s.commit()
            discard_deferred(s)

    async def patch(self) -> None:
        async with self.factory() as s:
            await OrganizationService(s).update(
                self.organization_id,
                OrganizationUpdate(speech_to_text_language="fr"),
                self.owner_id,
            )
            await s.commit()

    def moving(self, ctx: Principal) -> Callable[[], Awaitable[None]]:
        async def move() -> None:
            async with self.factory() as s:
                await ServiceConnectionService(s).update(
                    ctx,
                    self.server_id,
                    ServiceConnectionUpdate(base_url="http://elsewhere:8000/v1"),
                )
                await s.commit()

        return move

    def deleting(self, ctx: Principal) -> Callable[[], Awaitable[None]]:
        async def delete() -> None:
            async with self.factory() as s:
                await ServiceConnectionService(s).delete(ctx, self.server_id)
                await s.commit()

        return delete

    async def organization(self) -> Organization | None:
        async with self.factory() as s:
            return await s.get(Organization, self.organization_id)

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


async def _both_finish(
    world: _World,
    first: Callable[[], Awaitable[None]],
    started: list[asyncio.Task[None]],
) -> asyncio.Task[None]:
    """Run `first` to its commit, then the edit it started; the edit's task."""
    try:
        await asyncio.wait_for(first(), timeout=15)
        assert len(started) == 1
        await asyncio.wait({started[0]}, timeout=15)
        return started[0]
    finally:
        for task in started:
            if not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task


async def _edited_once_the_deletion_holds_the_row(
    world: _World,
    monkeypatch: pytest.MonkeyPatch,
    deletion: Callable[[], Awaitable[None]],
    edit: Callable[[], Awaitable[None]],
) -> asyncio.Task[None]:
    """`deletion`, with `edit` started - and waiting on a lock - as soon as the
    deletion holds the organization's row `FOR UPDATE`."""
    started: list[asyncio.Task[None]] = []
    lock = organization_repo.get_by_id_for_update

    async def locked_then_edited(db: AsyncSession, org_id: uuid.UUID) -> Organization | None:
        org = await lock(db, org_id)
        if not started:
            started.append(asyncio.create_task(edit()))
            await _until_a_statement_waits_on_a_lock(world.factory)
        return org

    monkeypatch.setattr(organization_repo, "get_by_id_for_update", locked_then_edited)
    return await _both_finish(world, deletion, started)


async def _edited_once_the_deletion_is_audited(
    world: _World, monkeypatch: pytest.MonkeyPatch, edit: Callable[[], Awaitable[None]]
) -> asyncio.Task[None]:
    """The deletion, with `edit` started - and waiting on a lock - right after it
    audits `organization.deleted`, the moment it holds the organization's chain."""
    started: list[asyncio.Task[None]] = []
    record = organization_service.record_audit

    async def audited_then_edited(db: AsyncSession, **kwargs: Any) -> None:
        await record(db, **kwargs)
        if kwargs["action"] == "organization.deleted":
            started.append(asyncio.create_task(edit()))
            await _until_a_statement_waits_on_a_lock(world.factory)

    monkeypatch.setattr(organization_service, "record_audit", audited_then_edited)
    return await _both_finish(world, world.delete_organization, started)


async def test_a_speech_patch_waits_for_the_deletion_of_its_organization(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The PATCH locks the organization's own server, then its row. The deletion
    held the row and reached the server through the cascade."""
    world = _World(engine)
    await world.open(chosen=True)

    patching = await _edited_once_the_deletion_holds_the_row(
        world, monkeypatch, world.delete_organization, world.patch
    )

    assert isinstance(patching.exception(), NotFoundError)
    assert await world.organization() is None
    assert await world.server() is None


async def test_a_speech_patch_waits_for_the_deletion_of_its_owners_account(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The personal organization goes with the account, whose lock phase holds
    its row before the purge reaches the server."""
    world = _World(engine)
    await world.open(chosen=True, personal=True)

    patching = await _edited_once_the_deletion_holds_the_row(
        world, monkeypatch, world.delete_account, world.patch
    )

    assert isinstance(patching.exception(), NotFoundError)
    assert await world.organization() is None
    assert await world.server() is None


@pytest.mark.parametrize("edit", ["moving", "deleting"])
async def test_an_edit_of_a_deployment_server_it_names_waits_for_the_deletion(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch, edit: str
) -> None:
    """The edit unnames the server from the organization's row, then audits on
    its chain. The deletion held the chain and went on to lock the row."""
    world = _World(engine)
    await world.open(chosen=True, platform=True)

    editing = await _edited_once_the_deletion_is_audited(
        world, monkeypatch, getattr(world, edit)(world.admin_ctx)
    )

    assert editing.exception() is None
    assert await world.organization() is None
    server = await world.server()
    if edit == "moving":
        assert server is not None and server.base_url == "http://elsewhere:8000/v1"
    else:
        assert server is None
    assert await world.actions() == ["organization.deleted"]


async def test_a_deletion_of_its_own_server_waits_for_the_deletion_of_the_organization(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The server is not named, so its deletion locks only the server, then the
    chain - the cycle with an audit taken before the cascade, on any kind."""
    world = _World(engine)
    await world.open(chosen=False)

    deleting = await _edited_once_the_deletion_is_audited(
        world, monkeypatch, world.deleting(world.ctx)
    )

    assert isinstance(deleting.exception(), NotFoundError)
    assert await world.organization() is None
    assert await world.actions() == ["organization.deleted"]
