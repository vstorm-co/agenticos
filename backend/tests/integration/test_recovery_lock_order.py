"""Recovery excludes credential issuance without inverting row/audit locks."""

import asyncio
import contextlib
import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pytest
from httpx import AsyncClient
from pydantic import JsonValue, SecretStr
from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.permissions import AuthContext
from app.core.security import create_email_change_token, create_password_reset_token
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.channel_identity import ChannelIdentity
from app.db.models.event_source import EventSource
from app.db.models.organization import MembershipSource, OrganizationMember
from app.db.models.session import Session
from app.db.models.user import User
from app.repositories import member_repo, session_repo, user_repo
from app.schemas.event_source import EventSourceCreate, SourceAuth, SourceCredentials
from app.services import credential_revocation as revocation_module
from app.services import user as user_module
from app.services.agent_trigger import AgentTriggerService
from app.services.channel_link import ChannelLinkService
from app.services.credential_revocation import CredentialRevocationService
from app.services.event_sources import EventSourceService
from app.services.session import SessionService
from app.services.user import UserService
from tests.integration.test_credential_revocation import (
    _PASSWORD,
    _agent,
    _event,
    _organization,
    _person,
    _signed_in,
    _url,
)
from tests.integration.test_credential_revocation import (
    api as api,
)
from tests.integration.test_workflow_exposures import _ctx

pytestmark = [pytest.mark.anyio, pytest.mark.security]


async def test_recovery_does_not_count_a_discord_unlink_completed_by_another_request(
    db: AsyncSession, engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = await _person(db)
    org = await _organization(db, await _person(db), "Discord")
    db.add(
        OrganizationMember(
            organization_id=org.id, user_id=user.id, role="member", source=MembershipSource.DISCORD
        )
    )
    identity = ChannelIdentity(
        platform="discord", platform_user_id=str(uuid.uuid4().int), user_id=user.id
    )
    db.add(identity)
    await db.commit()
    unlink = ChannelLinkService.unlink

    async def unlink_after_another_request(
        service: ChannelLinkService,
        user_id: uuid.UUID,
        identity_id: uuid.UUID,
        *,
        audit_changes: bool = True,
    ) -> bool:
        async with async_sessionmaker(engine)() as other:
            async with asyncio.timeout(10):
                assert await unlink(ChannelLinkService(other), user_id, identity_id)
                await other.commit()
        return await unlink(service, user_id, identity_id, audit_changes=audit_changes)

    monkeypatch.setattr(ChannelLinkService, "unlink", unlink_after_another_request)
    revoked = await CredentialRevocationService(db).revoke_all(
        user.id, reason="requested", actor_user_id=user.id
    )
    assert revoked.chat_accounts == 0
    assert not await db.scalar(
        select(func.count())
        .select_from(AppAdminAuditLog)
        .where(
            AppAdminAuditLog.organization_id == org.id,
            AppAdminAuditLog.action == "user.credentials_revoked",
        )
    )


@pytest.mark.parametrize("with_sources", [False, True])
@pytest.mark.parametrize(
    "mode", ["requested", "password_changed", "password_reset", "first_reset", "first_link"]
)
async def test_discord_and_sources_finish_before_sorted_aggregate_audit(
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    with_sources: bool,
    mode: str,
    api: AsyncClient,
) -> None:
    user = await _person(db)
    if mode in {"password_changed", "password_reset"}:
        user.email_verified_at = datetime.now(UTC)
    organizations = [
        await _organization(db, user, "First"),
        await _organization(db, user, "Second"),
    ]
    source_ids = []
    # Deliberately discover the organizations in the opposite order to their
    # audit-chain locks; another person's recovery can discover them differently.
    for org in (
        sorted(organizations, key=lambda item: item.id, reverse=True) if with_sources else []
    ):
        source = await EventSourceService(db).create(
            _ctx(user, org),
            EventSourceCreate(
                name="Incoming",
                auth=SourceAuth(method="api_key", header_name="x-key", signature_prefix=""),
                credentials=SourceCredentials(secret=SecretStr("old-source-secret")),
            ),
        )
        source_ids.append(source.id)
    elsewhere = await _organization(db, await _person(db), "Discord")
    db.add(
        OrganizationMember(
            organization_id=elsewhere.id,
            user_id=user.id,
            role="member",
            source=MembershipSource.DISCORD,
        )
    )
    identity = ChannelIdentity(
        platform="discord", platform_user_id=str(uuid.uuid4().int), user_id=user.id
    )
    db.add(identity)
    await db.flush()
    headers = await _signed_in(db, user)
    before = await db.scalar(select(func.max(AppAdminAuditLog.seq))) or 0
    await db.commit()
    adapter = MagicMock()
    monkeypatch.setattr("app.services.channels.discord_roles.discord_adapter", adapter)
    record = revocation_module.record_audit
    order: list[uuid.UUID | None] = []

    async def record_after_mutations(
        db: AsyncSession,
        *,
        actor_user_id: uuid.UUID | None,
        action: str,
        target_type: str,
        target_id: str,
        organization_id: uuid.UUID | None = None,
        details: dict[str, JsonValue] | None = None,
    ) -> AppAdminAuditLog:
        if not order:
            assert not await db.scalar(
                select(func.count())
                .select_from(AppAdminAuditLog)
                .where(AppAdminAuditLog.seq > before)
            )
        assert (
            await db.scalar(
                select(ChannelIdentity.user_id).where(ChannelIdentity.id == identity.id)
            )
            is None
        )
        assert await member_repo.get(db, organization_id=elsewhere.id, user_id=user.id) is None
        assert not await db.scalar(
            select(func.count())
            .select_from(EventSource)
            .where(EventSource.id.in_(source_ids), EventSource.is_active.is_(True))
        )
        if action == "user.credentials_revoked":
            order.append(organization_id)
        return await record(
            db,
            actor_user_id=actor_user_id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            organization_id=organization_id,
            details=details,
        )

    monkeypatch.setattr(revocation_module, "record_audit", record_after_mutations)
    monkeypatch.setattr(user_module, "record_audit", record_after_mutations)
    service = UserService(db)
    reason = "requested"
    if mode == "requested":
        revoked = await CredentialRevocationService(db).revoke_all(
            user.id, reason="requested", actor_user_id=user.id
        )
        assert revoked.chat_accounts == 1 and revoked.event_sources == len(source_ids)
    elif mode == "password_changed":
        response = await api.post(
            _url("/auth/password/change"),
            json={"current_password": _PASSWORD, "new_password": "a-replacement-password"},
            headers=headers,
        )
        assert response.status_code == 200
        reason = "password_changed"
    elif mode in {"password_reset", "first_reset"}:
        await service.confirm_password_reset(
            create_password_reset_token(
                subject=str(user.id), credential_version=user.credential_version
            ),
            "a-replacement-password",
            revoke_credentials=True,
        )
        reason = "address_confirmed" if mode == "first_reset" else "password_reset"
    else:
        issued = await service.issue_magic_link_token(user.email)
        assert issued is not None
        await service.consume_magic_link_token(issued[1])
        reason = "address_confirmed"
    expected_orgs = [org.id for org in organizations] if with_sources else []
    assert order == [*sorted([*expected_orgs, elsewhere.id]), None]
    scoped = await db.scalar(
        select(AppAdminAuditLog).where(
            AppAdminAuditLog.seq > before,
            AppAdminAuditLog.organization_id == elsewhere.id,
        )
    )
    assert scoped is not None and scoped.details == {"reason": reason, "chat_accounts": 1}
    adapter.assert_not_called()


async def test_email_confirmation_lets_an_existing_session_writer_finish_its_user_fk(
    db: AsyncSession, engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = await _person(db)
    new_address = f"{uuid.uuid4().hex}@example.com"
    user.pending_email = new_address
    user.email_change_nonce = "staged-change"
    row = await session_repo.create(
        db,
        user_id=user.id,
        refresh_token_hash=uuid.uuid4().hex,
        expires_at=datetime.now(UTC) + timedelta(days=1),
    )
    token = create_email_change_token(
        subject=str(user.id),
        new_email=user.pending_email,
        credential_version=user.credential_version,
        nonce=user.email_change_nonce,
    )
    await db.commit()
    locked = asyncio.Event()
    strong_read = user_repo.get_by_id_for_update
    weak_read = user_repo.get_by_id_for_no_key_update

    async def strong(db: AsyncSession, user_id: uuid.UUID, *, nowait: bool = False) -> User | None:
        result = await strong_read(db, user_id, nowait=nowait)
        locked.set()
        return result

    async def weak(db: AsyncSession, user_id: uuid.UUID, *, nowait: bool = False) -> User | None:
        result = await weak_read(db, user_id, nowait=nowait)
        locked.set()
        return result

    monkeypatch.setattr(user_repo, "get_by_id_for_update", strong)
    monkeypatch.setattr(user_repo, "get_by_id_for_no_key_update", weak)
    async with async_sessionmaker(engine)() as writer:
        await writer.execute(select(Session).where(Session.id == row.id).with_for_update())
        confirmation = asyncio.create_task(UserService(db).confirm_email_change(token))
        try:
            await asyncio.wait_for(locked.wait(), timeout=10)
            assert (
                await writer.scalar(
                    select(User.id)
                    .where(User.id == user.id)
                    .with_for_update(read=True, key_share=True, nowait=True)
                )
                == user.id
            )
            await writer.commit()
            changed, _ = await asyncio.wait_for(confirmation, timeout=10)
            assert changed.email == new_address and changed.pending_email is None
            await db.refresh(row)
            assert row.is_active is False
        finally:
            if not confirmation.done():
                confirmation.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await confirmation


@pytest.mark.parametrize("mode", ["requested", "password_changed", "password_reset"])
async def test_recovery_does_not_block_foreign_keys_to_its_owner(
    db: AsyncSession, engine: AsyncEngine, mode: str
) -> None:
    user = await _person(db)
    await db.commit()
    if mode == "password_changed":
        await UserService(db).change_password(
            user, current_password=_PASSWORD, new_password="a-replacement-password"
        )
    elif mode == "password_reset":
        await UserService(db).confirm_password_reset(
            create_password_reset_token(
                subject=str(user.id), credential_version=user.credential_version
            ),
            "a-replacement-password",
        )
    await CredentialRevocationService(db).revoke_all(
        user.id, reason="requested", actor_user_id=user.id
    )

    # An ordinary audited edit can reference its actor while recovery holds
    # the account lock; otherwise it can hold a routine that recovery needs.
    async with async_sessionmaker(engine)() as editor:
        row = await editor.scalar(
            select(User.id)
            .where(User.id == user.id)
            .with_for_update(read=True, key_share=True, nowait=True)
        )
        assert row == user.id


async def test_credential_admission_excludes_account_changes(
    db: AsyncSession, engine: AsyncEngine
) -> None:
    user = await _person(db)
    session = await session_repo.create(
        db,
        user_id=user.id,
        refresh_token_hash=uuid.uuid4().hex,
        expires_at=datetime.now(UTC) + timedelta(days=1),
        authenticated_at=datetime.now(UTC),
    )
    await db.commit()
    await SessionService(db).require_recent_sign_in(payload={"sid": str(session.id)}, user=user)

    async with async_sessionmaker(engine)() as recovery:
        with pytest.raises(DBAPIError) as blocked:
            await recovery.execute(
                select(User.id)
                .where(User.id == user.id)
                .with_for_update(key_share=True, nowait=True)
            )
        assert getattr(blocked.value.orig, "sqlstate", None) == "55P03"


async def test_recovery_locks_later_routines_before_the_first_rotation_audit(
    db: AsyncSession, engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = await _person(db)
    organization = await _organization(db, user, "Recovery")
    agent = await _agent(db, organization)
    older = _event(agent, user, created_at=datetime.now(UTC) - timedelta(minutes=1))
    newer = _event(agent, user, created_at=datetime.now(UTC))
    db.add_all([older, newer])
    await db.commit()
    rotate = AgentTriggerService.rotate_secret
    probed = False

    async def rotate_and_probe(
        service: AgentTriggerService,
        ctx: AuthContext,
        agent_id: uuid.UUID,
        trigger_id: uuid.UUID,
        *,
        audit_changes: bool = True,
    ) -> AgentTrigger:
        nonlocal probed
        result = await rotate(service, ctx, agent_id, trigger_id, audit_changes=audit_changes)
        if not probed:
            probed = True
            later_id = older.id if trigger_id == newer.id else newer.id
            async with async_sessionmaker(engine)() as editor:
                with pytest.raises(DBAPIError) as blocked:
                    await editor.execute(
                        select(AgentTrigger.id)
                        .where(AgentTrigger.id == later_id)
                        .with_for_update(nowait=True)
                    )
                assert getattr(blocked.value.orig, "sqlstate", None) == "55P03"
        return result

    monkeypatch.setattr(AgentTriggerService, "rotate_secret", rotate_and_probe)
    result = await CredentialRevocationService(db).revoke_all(
        user.id, reason="requested", actor_user_id=user.id
    )
    assert probed and result.routine_secrets == 2
