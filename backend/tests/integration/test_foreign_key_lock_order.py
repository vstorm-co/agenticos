"""The locks that order settings edits against deletions leave foreign keys alone.

Inserting or updating a row that references another takes `FOR KEY SHARE` on the
referenced row, held to the end of the transaction, in an order no caller
chooses: a table's foreign keys are checked in the order of their triggers'
names, which differs between this suite's schema and a migrated one. `FOR UPDATE`
conflicts with that lock; `FOR NO KEY UPDATE` does not. Each test below was a
cycle Postgres broke with `deadlock detected`:

- a speech PATCH held its server and locked the organization `FOR UPDATE`, which
  waited for a transcription's usage row, or a channel turn's attachment, while
  the usage row waited for the server;
- the same lock waited for a security notice about to reference the
  organization, while the notice's audit entry held the chain the PATCH audits on;
- an organization's or an account's deletion locked the organization's
  connections `FOR UPDATE` before its row, which a PATCH that wrote the row and
  then named one of them as its attachment reader waited for;
- the deletion's cascade could wait, while it held the organization, for a
  connection a PATCH held or a new collection referenced, each waiting for the
  organization;
- the deletion audited `organization.deleted` last, holding the organization,
  while a security notice held the chain and waited for the organization;
- a member's account deletion nulled the creator of a connection the
  organization's deletion held, while holding the memberships the
  organization's cascade then waited for;
- deleting a vault key held the key and nulled the key of each connection
  carrying it, which an account's deletion held while it nulled the creator of
  that key, or an organization's deletion held while its cascade deleted it.

A new row naming a connection and its organization takes both in the order its
foreign keys are checked in unless it takes them first itself, and the tests
that depend on that order take them explicitly, so they mean the same on either
schema.

Two more were a wait rather than a cycle: a PATCH, and an edit of the server
itself, held a transcription server `FOR UPDATE`, waiting for every uncommitted
usage row naming it, another organization's among them when the server is the
deployment's. Moving an embedding connection still waits for its references:
its proof is bound to every collection using it.

Each sets up its interleaving and runs it against the real database: only
Postgres can show who waits for whom.
"""

import asyncio
import contextlib
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.background import discard_deferred
from app.core.exceptions import ConcurrentChangeError, NotFoundError
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.chat_file import ChatFile
from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.db.models.ml_service_call import MLServiceCall
from app.db.models.notification import Notification
from app.db.models.organization import Organization
from app.db.models.organization_secret import OrganizationSecret
from app.db.models.service_connection import ServiceConnection
from app.db.models.user import User
from app.repositories import knowledge_base_repo, organization_repo, service_connection_repo
from app.schemas.organization import OrganizationUpdate
from app.schemas.service_connection import ServiceConnectionUpdate
from app.services import transcription_usage
from app.services.authz.types import Credential, Execution, Principal
from app.services.ingestion_config import IngestionConfigService
from app.services.notifications import NotificationService
from app.services.organization import OrganizationService
from app.services.organization_secret import OrganizationSecretService
from app.services.service_connection import ServiceConnectionService
from app.services.transcription_usage import TranscriptionCall
from app.services.user import UserService
from app.worker.jobs import RetireDropboxGrant
from tests.integration.test_deletion_reconciliation import _member, _org, _org_collection, _user
from tests.integration.test_document_delete_mid_ingest import _until_a_statement_waits_on_a_lock

pytestmark = pytest.mark.anyio

_MODEL = "whisper-large-v3"


def _connection(organization_id: uuid.UUID | None, kind: str, provider: str) -> ServiceConnection:
    return ServiceConnection(
        id=uuid.uuid4(),
        organization_id=organization_id,
        kind=kind,
        provider=provider,
        name=f"{kind}-{uuid.uuid4().hex[:6]}",
        base_url=f"http://{kind}:8000",
        requires_key=False,
    )


class _World:
    """An organization, its owner, a transcription server it may have chosen and
    a document parser of its own."""

    def __init__(self, engine: AsyncEngine) -> None:
        self.factory = async_sessionmaker(engine, expire_on_commit=False)

    async def open(self, *, personal: bool = False, chosen: bool = True) -> None:
        async with self.factory() as s:
            owner = _user()
            s.add(owner)
            await s.flush()
            org = await _org(s, owner, is_personal=personal)
            server = _connection(org.id, "speech", "openai_compatible")
            parser = _connection(org.id, "document_parser", "docling")
            s.add_all([server, parser])
            await s.flush()
            if chosen:
                org.speech_to_text_provider = "openai_compatible"
                org.speech_to_text_model = _MODEL
                org.speech_to_text_service_id = server.id
            await s.commit()
        self.owner_id = owner.id
        self.organization_id = org.id
        self.server_id = server.id
        self.parser_id = parser.id

    async def add_connection(self, kind: str, provider: str) -> uuid.UUID:
        async with self.factory() as s:
            row = _connection(self.organization_id, kind, provider)
            s.add(row)
            await s.commit()
        return row.id

    async def choose_deployment_server(self, server_id: uuid.UUID | None = None) -> uuid.UUID:
        """Name the deployment's server, adding one unless given, in place of the organization's."""
        async with self.factory() as s:
            if server_id is None:
                server = _connection(None, "speech", "openai_compatible")
                s.add(server)
                await s.flush()
                server_id = server.id
            org = await s.get(Organization, self.organization_id)
            assert org is not None
            org.speech_to_text_service_id = server_id
            await s.commit()
        self.server_id = server_id
        return server_id

    async def add_member(self) -> uuid.UUID:
        """A member with an organization of their own."""
        async with self.factory() as s:
            member = _user()
            s.add(member)
            await s.flush()
            await _org(s, member, is_personal=True)
            await _member(s, self.organization_id, member.id, "member")
            await s.commit()
        return member.id

    async def add_app_admin(self) -> Principal:
        """The deployment's administrator, in this organization's context."""
        async with self.factory() as s:
            admin = _user()
            admin.is_app_admin = True
            s.add(admin)
            await s.commit()
        return Principal(
            user_id=admin.id,
            organization_id=self.organization_id,
            active_member_role="viewer",
            account_is_app_admin=True,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )

    async def add_connection_created_by(
        self, user_id: uuid.UUID, *, secret_id: uuid.UUID | None = None
    ) -> uuid.UUID:
        async with self.factory() as s:
            row = _connection(self.organization_id, "document_parser", "docling")
            row.created_by_user_id = user_id
            row.secret_id = secret_id
            row.requires_key = secret_id is not None
            s.add(row)
            await s.commit()
        return row.id

    async def add_key_created_by(self, user_id: uuid.UUID) -> uuid.UUID:
        """A vault key of the organization's that this person stored."""
        async with self.factory() as s:
            key = OrganizationSecret(
                organization_id=self.organization_id,
                name=f"parser-{uuid.uuid4().hex[:6]}",
                purpose="docling",
                visibility="org",
                kind="api_key",
                sealed_secret="{}",
                hint="1234",
                created_by_user_id=user_id,
            )
            s.add(key)
            await s.commit()
        return key.id

    async def delete_key(self, secret_id: uuid.UUID) -> None:
        owner = Principal(
            user_id=self.owner_id,
            organization_id=self.organization_id,
            active_member_role="owner",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        async with self.factory() as s:
            await OrganizationSecretService(s).delete(owner, secret_id)
            await s.commit()
            discard_deferred(s)

    async def key(self, secret_id: uuid.UUID) -> OrganizationSecret | None:
        async with self.factory() as s:
            return await s.get(OrganizationSecret, secret_id)

    async def patch(self, data: OrganizationUpdate) -> None:
        async with self.factory() as s:
            await OrganizationService(s).update(self.organization_id, data, self.owner_id)
            await s.commit()

    async def delete_organization(self) -> None:
        async with self.factory() as s:
            await OrganizationService(s).delete(self.organization_id, self.owner_id)
            await s.commit()
            discard_deferred(s)

    async def delete_account(self, user_id: uuid.UUID | None = None) -> None:
        async with self.factory() as s:
            await UserService(s).delete(user_id or self.owner_id)
            await s.commit()
            discard_deferred(s)

    async def user(self, user_id: uuid.UUID) -> User | None:
        async with self.factory() as s:
            return await s.get(User, user_id)

    async def transcribed(self, s: AsyncSession) -> MLServiceCall | None:
        return await transcription_usage.record(
            s,
            TranscriptionCall(
                organization_id=self.organization_id,
                surface="channel",
                provider="openai_compatible",
                model=_MODEL,
                service_id=self.server_id,
            ),
            input_bytes=1,
            audio_seconds=2.0,
            duration_ms=1,
        )

    async def dictate(self) -> MLServiceCall | None:
        async with self.factory() as s:
            row = await self.transcribed(s)
            await s.commit()
            return row

    async def report_dropbox_grant(self) -> None:
        async with self.factory() as s:
            await OrganizationSecretService(s).report_unretired_dropbox_grant(
                RetireDropboxGrant(
                    organization_id=self.organization_id,
                    sealed="sealed",
                    key_version=1,
                    reason="deleted",
                    name="Dropbox",
                    secret_id=uuid.uuid4(),
                )
            )
            await s.commit()
            discard_deferred(s)

    async def add_collection(self, endpoint_id: uuid.UUID, *, organization_first: bool) -> None:
        """A collection embedding through `endpoint_id`, inserted as the service does.

        With `organization_first`, the transaction already references the
        organization when it gets there - as a schema checking the insert's
        organization before its endpoint would without the insert's own locks.
        """
        async with self.factory() as s:
            if organization_first:
                await organization_repo.hold_key_share(s, self.organization_id)
            await knowledge_base_repo.create(
                s,
                name="Shared docs",
                collection_name=f"kb_{uuid.uuid4().hex[:8]}",
                scope=KBScope.ORG.value,
                organization_id=self.organization_id,
                visibility="org",
                ingestion_config={},
                embedding_model="text-embedding-3-small",
                embedding_dim=1536,
                embedding_provider="openai_compatible",
                embedding_endpoint_id=endpoint_id,
            )
            await s.commit()

    async def organization(self) -> Organization | None:
        async with self.factory() as s:
            return await s.get(Organization, self.organization_id)

    async def connections(self) -> list[uuid.UUID]:
        async with self.factory() as s:
            found = await s.scalars(
                select(ServiceConnection.id).where(
                    ServiceConnection.organization_id == self.organization_id
                )
            )
            return list(found.all())

    async def usage(self) -> list[uuid.UUID | None]:
        async with self.factory() as s:
            found = await s.scalars(
                select(MLServiceCall.service_connection_id).where(
                    MLServiceCall.organization_id == self.organization_id
                )
            )
            return list(found.all())

    async def notified(self) -> int:
        async with self.factory() as s:
            count = await s.scalar(
                select(func.count())
                .select_from(Notification)
                .where(Notification.recipient_user_id == self.owner_id)
            )
            return count or 0

    async def actions(self) -> list[str]:
        async with self.factory() as s:
            found = await s.scalars(
                select(AppAdminAuditLog.action)
                .where(AppAdminAuditLog.organization_id == self.organization_id)
                .order_by(AppAdminAuditLog.seq)
            )
            return list(found.all())

    async def collections(self) -> int:
        async with self.factory() as s:
            count = await s.scalar(
                select(func.count())
                .select_from(KnowledgeBase)
                .where(KnowledgeBase.organization_id == self.organization_id)
            )
            return count or 0


async def _a_lock_is_awaited(factory: async_sessionmaker) -> bool:
    async with factory() as s:
        waiting = await s.scalar(
            text(
                "SELECT count(*) FROM pg_stat_activity "
                "WHERE datname = current_database() AND wait_event_type = 'Lock'"
            )
        )
    return bool(waiting)


async def _until(factory: async_sessionmaker, settled: Callable[[], bool]) -> None:
    """Until `settled()` holds or one of the statements waits on a lock."""
    for _ in range(250):
        if settled() or await _a_lock_is_awaited(factory):
            return
        await asyncio.sleep(0.02)
    raise AssertionError("Nothing settled and no statement waited on a lock")


async def _settled(*tasks: asyncio.Task[Any]) -> None:
    """Wait for every task; cancel what is still running if one never ends."""
    try:
        await asyncio.wait(set(tasks), timeout=15)
    finally:
        for task in tasks:
            if not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task


async def _patched_while(
    world: _World,
    monkeypatch: pytest.MonkeyPatch,
    data: OrganizationUpdate,
    *,
    owner: Any,
    name: str,
    other: Callable[[], Awaitable[Any]],
) -> asyncio.Task[Any]:
    """The PATCH, with `other` started once the PATCH's call to `owner.name`
    returned, and left to finish or to wait on a lock before the PATCH goes on."""
    started: list[asyncio.Task[Any]] = []
    original = getattr(owner, name)

    async def then_other(*args: Any, **kwargs: Any) -> Any:
        result = await original(*args, **kwargs)
        if not started:
            started.append(asyncio.create_task(other()))
            await _until(world.factory, started[0].done)
        return result

    monkeypatch.setattr(owner, name, then_other)
    patching = asyncio.create_task(world.patch(data))
    try:
        await asyncio.wait_for(asyncio.shield(patching), timeout=15)
    finally:
        await _settled(patching, *started)
    assert len(started) == 1
    return started[0]


async def test_a_speech_patch_and_the_usage_row_of_a_transcription_both_finish(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The usage row references the organization, then the server the PATCH
    holds. Under `FOR UPDATE` the PATCH then waited for the organization the
    usage row referenced, and the row was lost in its savepoint."""
    world = _World(engine)
    await world.open()

    dictating = await _patched_while(
        world,
        monkeypatch,
        OrganizationUpdate(speech_to_text_language="fr"),
        owner=service_connection_repo,
        name="get_visible",
        other=world.dictate,
    )

    assert dictating.result() is not None
    assert await world.usage() == [world.server_id]
    organization = await world.organization()
    assert organization is not None and organization.speech_to_text_language == "fr"


async def test_a_speech_patch_and_a_channel_turn_with_a_file_and_a_voice_note_both_finish(
    engine: AsyncEngine,
) -> None:
    """The turn stores the file, transcribes, and commits only after the usage
    row (`ChannelMessageRouter._route_inner`), so it references the organization
    from before the PATCH starts until after the server is held."""
    world = _World(engine)
    await world.open()

    async with world.factory() as turn:
        turn.add(
            ChatFile(
                user_id=world.owner_id,
                organization_id=world.organization_id,
                filename="minutes.pdf",
                mime_type="application/pdf",
                size=1,
                storage_path="chat/minutes.pdf",
                file_type="document",
            )
        )
        await turn.flush()
        patching = asyncio.create_task(
            world.patch(OrganizationUpdate(speech_to_text_language="fr"))
        )
        try:
            await _until(world.factory, patching.done)
            row = await world.transcribed(turn)
            await turn.commit()
        finally:
            await _settled(patching)

    assert patching.exception() is None
    assert row is not None
    assert await world.usage() == [world.server_id]


@pytest.mark.parametrize(
    "naming", [False, True], ids=["keeping-the-server", "naming-the-server-again"]
)
async def test_a_transcription_in_one_organization_does_not_hold_up_anothers_patch(
    engine: AsyncEngine, naming: bool
) -> None:
    """Both organizations chose the deployment's server. A transcription's usage
    row holds it `FOR KEY SHARE` until the transcription commits - a channel
    turn's, after its last voice note. A PATCH locked the server `FOR UPDATE`, so
    one organization's settings waited for another organization's turn."""
    dictating, patching = _World(engine), _World(engine)
    await dictating.open()
    await patching.open()
    server = await dictating.choose_deployment_server()
    await patching.choose_deployment_server(server)
    data = (
        OrganizationUpdate(
            speech_to_text_provider="openai_compatible",
            speech_to_text_model=_MODEL,
            speech_to_text_service_id=server,
        )
        if naming
        else OrganizationUpdate(speech_to_text_language="fr")
    )

    async with dictating.factory() as turn:
        assert await dictating.transcribed(turn) is not None
        patched = asyncio.create_task(patching.patch(data))
        try:
            await _until(patching.factory, patched.done)
            finished_first = patched.done()
        finally:
            await turn.commit()
            await _settled(patched)

    assert finished_first
    assert patched.exception() is None
    organization = await patching.organization()
    assert organization is not None and organization.speech_to_text_service_id == server
    assert await dictating.usage() == [server]


@pytest.mark.parametrize(
    ("field", "value"),
    [("response_format", "verbose_json"), ("is_active", False)],
    ids=["response-format", "turned-off"],
)
async def test_a_transcription_in_one_organization_does_not_hold_up_an_edit_of_the_server(
    engine: AsyncEngine, field: str, value: object
) -> None:
    """One organization is transcribing on the deployment's server, its usage row
    holding the server `FOR KEY SHARE` until the turn commits. An edit locked the
    server `FOR UPDATE`, so the administrator correcting the format the server
    answers in, or turning it off, waited for another organization's turns."""
    dictating = _World(engine)
    await dictating.open()
    server = await dictating.choose_deployment_server()
    admin = await dictating.add_app_admin()

    async def edited() -> None:
        async with dictating.factory() as s:
            await ServiceConnectionService(s).update(
                admin, server, ServiceConnectionUpdate.model_validate({field: value})
            )
            await s.commit()

    async with dictating.factory() as turn:
        assert await dictating.transcribed(turn) is not None
        editing = asyncio.create_task(edited())
        try:
            await _until(dictating.factory, editing.done)
            finished_first = editing.done()
        finally:
            await turn.commit()
            await _settled(editing)

    assert finished_first
    assert editing.exception() is None
    async with dictating.factory() as s:
        row = await s.get(ServiceConnection, server)
        assert row is not None and getattr(row, field) == value
    assert await dictating.usage() == [server]


async def test_a_move_of_an_embedding_connection_waits_for_a_collection_being_attached(
    engine: AsyncEngine,
) -> None:
    """A move's proof is bound to every collection using the connection. One being
    attached holds it `FOR KEY SHARE` until it commits; the move waits for it and
    then counts it, rather than moving the connection under a collection its test
    never saw."""
    world = _World(engine)
    await world.open()
    endpoint = await world.add_connection("embedding", "ollama")
    owner = Principal(
        user_id=world.owner_id,
        organization_id=world.organization_id,
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )

    async def moved() -> None:
        async with world.factory() as s:
            await ServiceConnectionService(s).update(
                owner,
                endpoint,
                ServiceConnectionUpdate(base_url="http://elsewhere:11434", unverified=True),
            )
            await s.commit()

    async with world.factory() as attaching:
        base = _org_collection(world.organization_id, f"kb_{uuid.uuid4().hex[:8]}")
        base.embedding_provider = "ollama"
        base.embedding_endpoint_id = endpoint
        attaching.add(base)
        await attaching.flush()
        moving = asyncio.create_task(moved())
        try:
            await _until(world.factory, moving.done)
            finished_first = moving.done()
        finally:
            await attaching.commit()
            await _settled(moving)

    assert not finished_first
    assert moving.exception() is None
    async with world.factory() as s:
        details = await s.scalar(
            select(AppAdminAuditLog.details).where(
                AppAdminAuditLog.action == "service_connection.updated_unverified",
                AppAdminAuditLog.target_id == str(endpoint),
            )
        )
    assert details is not None and details["knowledge_bases"] == [str(base.id)]


async def test_a_patch_choosing_a_server_and_a_security_notice_both_finish(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The notice audits on the organization's chain and then writes a row that
    references the organization the PATCH holds; the PATCH audits the server it
    chose on the same chain. The notice is mandatory: losing it in its savepoint
    while its audit entry commits is what #1763 closed."""
    world = _World(engine)
    await world.open()
    chosen = await world.add_connection("speech", "openai_compatible")

    reporting = await _patched_while(
        world,
        monkeypatch,
        OrganizationUpdate(
            speech_to_text_provider="openai_compatible",
            speech_to_text_model=_MODEL,
            speech_to_text_service_id=chosen,
        ),
        owner=organization_repo,
        name="hold_speech_settings",
        other=world.report_dropbox_grant,
    )

    assert reporting.exception() is None
    assert await world.notified() == 1
    assert sorted(await world.actions()) == [
        "organization.speech_server_changed",
        "secret.dropbox_revocation_failed",
    ]


async def _deleted_once_the_patch_wrote_the_organization(
    world: _World,
    monkeypatch: pytest.MonkeyPatch,
    deletion: Callable[[], Awaitable[None]],
) -> asyncio.Task[None]:
    """A PATCH of the console defaults and the attachment reader, with `deletion`
    started - and waiting on a lock - once the PATCH has written the organization's
    row and checked the parser, before the write that references the parser."""
    started: list[asyncio.Task[None]] = []
    check = IngestionConfigService.document_parser_service

    async def checked_then_deleted(self: IngestionConfigService, *args: Any, **kwargs: Any) -> Any:
        row = await check(self, *args, **kwargs)
        if not started:
            started.append(asyncio.create_task(deletion()))
            await _until_a_statement_waits_on_a_lock(world.factory)
        return row

    monkeypatch.setattr(IngestionConfigService, "document_parser_service", checked_then_deleted)
    patching = asyncio.create_task(
        world.patch(
            OrganizationUpdate(
                console_role_defaults=None,
                attachment_reader="connection",
                attachment_reader_connection_id=world.parser_id,
            )
        )
    )
    try:
        await asyncio.wait_for(asyncio.shield(patching), timeout=15)
    finally:
        await _settled(patching, *started)
    assert len(started) == 1
    return started[0]


@pytest.mark.parametrize(
    ("deletion", "personal"), [("delete_account", True), ("delete_organization", False)]
)
async def test_a_patch_naming_a_parser_and_the_deletion_of_its_organization_both_finish(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch, deletion: str, personal: bool
) -> None:
    """The deletion locks the organization's connections, then its row; the PATCH
    holds the row it wrote and references the parser. Under `FOR UPDATE` the
    reference waited for the deletion, which waited for the row - and the
    account's deletion, which retries only a lock it could not take, answered 500."""
    world = _World(engine)
    await world.open(personal=personal)

    deleting = await _deleted_once_the_patch_wrote_the_organization(
        world, monkeypatch, getattr(world, deletion)
    )

    assert deleting.exception() is None
    assert await world.organization() is None
    assert await world.connections() == []


async def _deleted_while(
    world: _World,
    monkeypatch: pytest.MonkeyPatch,
    other: Callable[[], Awaitable[Any]],
    *,
    before: Callable[[], Awaitable[Any]] | None = None,
) -> tuple[asyncio.Task[None], asyncio.Task[Any]]:
    """The organization's deletion, with `other` started - and waiting on a lock -
    once the deletion holds the organization's row. `before` runs, to its commit,
    between the deletion's lock on the connections and its lock on the row."""
    started: list[asyncio.Task[Any]] = []
    hold = service_connection_repo.hold_owned
    lock = organization_repo.get_by_id_for_update

    async def held_then_before(db: AsyncSession, organization_ids: list[uuid.UUID]) -> None:
        await hold(db, organization_ids)
        if before is not None and not started:
            await before()

    async def locked_then_other(db: AsyncSession, org_id: uuid.UUID) -> Organization | None:
        org = await lock(db, org_id)
        if not started:
            started.append(asyncio.create_task(other()))
            await _until_a_statement_waits_on_a_lock(world.factory)
        return org

    monkeypatch.setattr(service_connection_repo, "hold_owned", held_then_before)
    monkeypatch.setattr(organization_repo, "get_by_id_for_update", locked_then_other)
    deleting = asyncio.create_task(world.delete_organization())
    try:
        await asyncio.wait({deleting}, timeout=15)
    finally:
        await _settled(deleting, *started)
    assert len(started) == 1
    return deleting, started[0]


async def test_a_server_created_during_the_deletion_and_named_meanwhile_refuses_it(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The server is committed after the deletion locked the connections it
    found, and a PATCH names it - holding it, waiting for the organization - once
    the deletion holds the row. The cascade then waited for the PATCH; now the
    deletion refuses, and the PATCH lands. No server was chosen before, so the
    new one is the only connection the PATCH holds."""
    world = _World(engine)
    await world.open(chosen=False)
    created: list[uuid.UUID] = []

    async def create() -> None:
        created.append(await world.add_connection("speech", "openai_compatible"))

    async def name() -> None:
        await world.patch(
            OrganizationUpdate(
                speech_to_text_provider="openai_compatible",
                speech_to_text_model=_MODEL,
                speech_to_text_service_id=created[0],
            )
        )

    deleting, patching = await _deleted_while(world, monkeypatch, name, before=create)

    assert isinstance(deleting.exception(), ConcurrentChangeError)
    assert patching.exception() is None
    organization = await world.organization()
    assert organization is not None and organization.speech_to_text_service_id == created[0]


async def test_a_collection_referencing_a_connection_first_refuses_the_deletion(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A new collection names one of the organization's embedding connections,
    and holds it before the organization: the deletion holds the row, and the
    collection waits for it holding the connection, which the cascade then
    waited for in turn. Left to its foreign keys, the collection took them in
    their triggers' order, which differs between schemas."""
    world = _World(engine)
    await world.open()
    endpoint = await world.add_connection("embedding", "openai_compatible")

    deleting, creating = await _deleted_while(
        world, monkeypatch, lambda: world.add_collection(endpoint, organization_first=False)
    )

    assert isinstance(deleting.exception(), ConcurrentChangeError)
    assert creating.exception() is None
    assert await world.collections() == 1


async def test_a_collection_referencing_the_organization_first_lets_the_deletion_finish(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The collection's transaction already holds the organization when the
    deletion does: it waits for the deletion holding nothing the deletion needs,
    and fails once the organization is gone."""
    world = _World(engine)
    await world.open()
    endpoint = await world.add_connection("embedding", "openai_compatible")

    deleting, creating = await _deleted_while(
        world, monkeypatch, lambda: world.add_collection(endpoint, organization_first=True)
    )

    assert deleting.exception() is None
    assert isinstance(creating.exception(), IntegrityError)
    assert await world.organization() is None
    assert await world.collections() == 0


async def test_a_transcription_recorded_on_a_server_of_the_organization_refuses_the_deletion(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The usage row names the organization's server and then the organization,
    the order the deletion locks them in, whatever order its foreign keys are
    checked in: the deletion is refused and the transcription counted."""
    world = _World(engine)
    await world.open()

    deleting, dictating = await _deleted_while(world, monkeypatch, world.dictate)

    assert isinstance(deleting.exception(), ConcurrentChangeError)
    assert dictating.result() is not None
    assert await world.usage() == [world.server_id]


async def test_a_members_account_deletion_and_the_deletion_of_the_organization_both_finish(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The member created one of the organization's connections, which their
    account's deletion updates through `created_by_user_id`'s `SET NULL`. The
    organization's deletion held that connection from before its row; the
    account's `DELETE` waited for it holding the member's rows, and the cascade
    then waited for the member's membership - a deadlock, and a 500 for whichever
    of the two Postgres aborted."""
    world = _World(engine)
    await world.open()
    member_id = await world.add_member()
    await world.add_connection_created_by(member_id)

    deleting, leaving = await _deleted_while(
        world, monkeypatch, lambda: world.delete_account(member_id)
    )

    assert deleting.exception() is None
    assert leaving.exception() is None
    assert await world.organization() is None
    assert await world.user(member_id) is None


async def test_a_key_deletion_and_the_account_deletion_of_its_connections_creator_both_finish(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The member stored a vault key and created a connection using it. Their
    account's deletion holds the connection from before any other row and then
    nulls the key's `created_by_user_id`; deleting the key nulled the
    connection's `secret_id` once it held the key's row - a deadlock, and a 500
    for whichever of the two Postgres aborted."""
    world = _World(engine)
    await world.open()
    member_id = await world.add_member()
    key_id = await world.add_key_created_by(member_id)
    connection_id = await world.add_connection_created_by(member_id, secret_id=key_id)
    started: list[asyncio.Task[None]] = []
    lock = UserService._lock_account

    async def locked_then_key_deleted(self: UserService, user_id: uuid.UUID) -> Any:
        locked = await lock(self, user_id)
        if not started:
            started.append(asyncio.create_task(world.delete_key(key_id)))
            await _until_a_statement_waits_on_a_lock(world.factory)
        return locked

    monkeypatch.setattr(UserService, "_lock_account", locked_then_key_deleted)
    leaving = asyncio.create_task(world.delete_account(member_id))
    try:
        await asyncio.wait({leaving}, timeout=15)
    finally:
        await _settled(leaving, *started)

    assert len(started) == 1
    assert leaving.exception() is None
    assert started[0].exception() is None
    assert await world.user(member_id) is None
    assert await world.key(key_id) is None
    async with world.factory() as s:
        connection = await s.get(ServiceConnection, connection_id)
    assert connection is not None
    assert (connection.secret_id, connection.created_by_user_id) == (None, None)


async def test_a_key_deletion_waits_for_the_deletion_of_its_organization_and_finds_it_gone(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One of the organization's connections carries the key. The organization's
    deletion holds that connection from before its row and deletes the key in its
    cascade; deleting the key held the key's row and waited for the connection."""
    world = _World(engine)
    await world.open()
    key_id = await world.add_key_created_by(world.owner_id)
    await world.add_connection_created_by(world.owner_id, secret_id=key_id)

    deleting, removing = await _deleted_while(world, monkeypatch, lambda: world.delete_key(key_id))

    assert deleting.exception() is None
    assert isinstance(removing.exception(), NotFoundError)
    assert await world.organization() is None
    assert await world.key(key_id) is None


async def test_a_connection_created_while_the_account_deletion_locks_refuses_nothing(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The member creates a connection after their account's deletion locked the
    ones they had created, and the organization's deletion then holds it. The
    account's deletion finds it under the user row and starts its lock phase over,
    waiting for it there, rather than in its `DELETE` while holding the member's
    rows the organization's cascade goes on to delete."""
    world = _World(engine)
    await world.open()
    member_id = await world.add_member()
    held = asyncio.Event()
    resume = asyncio.Event()
    started: list[asyncio.Task[None]] = []
    hold = service_connection_repo.hold_owned_or_created
    lock = OrganizationService._lock_connections_to_delete

    async def locked_then_paused(self: OrganizationService, org_id: uuid.UUID) -> None:
        await lock(self, org_id)
        if org_id == world.organization_id:
            held.set()
            await resume.wait()

    async def held_then_created(
        db: AsyncSession, organization_ids: list[uuid.UUID], *, user_id: uuid.UUID
    ) -> None:
        await hold(db, organization_ids, user_id=user_id)
        if not started:
            await world.add_connection_created_by(member_id)
            started.append(asyncio.create_task(world.delete_organization()))
            await asyncio.wait_for(held.wait(), timeout=15)

    monkeypatch.setattr(OrganizationService, "_lock_connections_to_delete", locked_then_paused)
    monkeypatch.setattr(service_connection_repo, "hold_owned_or_created", held_then_created)
    leaving = asyncio.create_task(world.delete_account(member_id))
    try:
        await _until(world.factory, leaving.done)
        resume.set()
        await asyncio.wait({leaving}, timeout=15)
    finally:
        resume.set()
        await _settled(leaving, *started)

    assert len(started) == 1
    assert started[0].exception() is None
    assert leaving.exception() is None
    assert await world.organization() is None
    assert await world.user(member_id) is None


async def test_the_deletion_of_an_organization_and_a_security_notice_both_finish(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The deletion holds the organization and audits last; the notice audits
    on the chain, then writes rows referencing the organization. Held at that
    point until the deletion waits for the chain, the notice then waited for the
    organization, and the deletion was rolled back."""
    world = _World(engine)
    await world.open()
    audited = asyncio.Event()
    resume = asyncio.Event()
    notify = NotificationService.security_event

    async def audited_then_held(self: NotificationService, *args: Any, **kwargs: Any) -> None:
        audited.set()
        await resume.wait()
        await notify(self, *args, **kwargs)

    monkeypatch.setattr(NotificationService, "security_event", audited_then_held)
    started: list[asyncio.Task[None]] = []
    lock = organization_repo.get_by_id_for_update

    async def locked_then_reported(db: AsyncSession, org_id: uuid.UUID) -> Organization | None:
        org = await lock(db, org_id)
        if not started:
            started.append(asyncio.create_task(world.report_dropbox_grant()))
            await _until(world.factory, audited.is_set)
        return org

    monkeypatch.setattr(organization_repo, "get_by_id_for_update", locked_then_reported)
    deleting = asyncio.create_task(world.delete_organization())
    try:
        await _until(world.factory, deleting.done)
        resume.set()
        await asyncio.wait({deleting}, timeout=15)
    finally:
        resume.set()
        await _settled(deleting, *started)

    assert deleting.exception() is None
    assert await world.organization() is None
