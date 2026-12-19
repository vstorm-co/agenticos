"""What an account's own trail records, who may read it, and what its address is told.

Sign-ins with how and where from, signing out, password changes and resets, chat
accounts linked and unlinked and personal MCP connections changed are recorded
against the account. The person reads their own, with where each sign-in came
from; an organization's Owners read its members', without the details or the
addresses. Lasting changes are mailed to the account's address. Against a real
database.
"""

import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.core.audit import record_audit
from app.core.config import settings
from app.core.exceptions import ExternalServiceError
from app.core.permissions import Perm
from app.core.security import create_access_token, create_password_reset_token, get_password_hash
from app.core.vault import current_key_version
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.background_job import BackgroundJob
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.user import User
from app.main import app
from app.repositories import audit_log, mcp_connection_repo, session_repo, user_repo
from app.schemas.api_key import ApiKeyCreate
from app.schemas.mcp_connection import McpConnectionCreate, McpConnectionUpdate
from app.services.api_key import ApiKeyService
from app.services.audit import AuditService
from app.services.channel_link import ChannelLinkService
from app.services.channels.base import IncomingMessage
from app.services.credential_revocation import CredentialRevocationService
from app.services.email.providers.base import SendResult
from app.services.mcp_connection import McpConnectionService
from app.services.session import SessionService, hash_token
from app.services.user import UserService
from app.worker import jobs
from app.worker.tasks import account_mail_tasks
from tests.integration.test_discord_role_groups import _bot, _linked
from tests.integration.test_workflow_exposures import _ctx, _member, _org

pytestmark = [pytest.mark.anyio, pytest.mark.security]

_PASSWORD = "the-right-password"


@pytest.fixture
async def api(db: AsyncSession) -> AsyncIterator[AsyncClient]:
    app.dependency_overrides[deps.get_db_session] = lambda: db
    app.dependency_overrides[deps.get_redis] = lambda: MagicMock()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client
    app.dependency_overrides.clear()


async def _person(db: AsyncSession) -> User:
    return await user_repo.create(
        db, email=f"{uuid.uuid4().hex}@example.com", hashed_password=get_password_hash(_PASSWORD)
    )


async def _audited(db: AsyncSession, action: str) -> list[AppAdminAuditLog]:
    rows = await db.execute(select(AppAdminAuditLog).where(AppAdminAuditLog.action == action))
    return list(rows.scalars())


async def _notices(db: AsyncSession, user: User) -> list[str]:
    rows = await db.execute(
        select(BackgroundJob).where(BackgroundJob.kind == jobs.SEND_SECURITY_NOTICE.kind)
    )
    return sorted(
        str(job.payload["event"])
        for job in rows.scalars()
        if job.payload.get("user_id") == str(user.id)
    )


def _same_session(db: AsyncSession) -> Callable[[], AbstractAsyncContextManager[AsyncSession]]:
    """A stand-in for `get_db_context` handing out the test's own session."""

    @asynccontextmanager
    async def same() -> AsyncIterator[AsyncSession]:
        yield db

    return same


async def _headers(db: AsyncSession, user: User) -> dict[str, str]:
    row = await session_repo.create(
        db,
        user_id=user.id,
        refresh_token_hash=hash_token(uuid.uuid4().hex),
        expires_at=datetime.now(UTC) + timedelta(days=1),
        authenticated_at=datetime.now(UTC),
    )
    return {"Authorization": f"Bearer {create_access_token(str(user.id), sid=str(row.id))}"}


class TestWhatTheTrailRecords:
    async def test_a_personal_mcp_connection_has_a_complete_secret_free_lifecycle(
        self, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        user = await _person(db)
        monkeypatch.setattr(
            "app.services.mcp_connection._checked_url",
            AsyncMock(return_value="https://mcp.example.com"),
        )
        service = McpConnectionService(db)
        connection = await service.create(
            user_id=user.id,
            data=McpConnectionCreate(
                name="personal-account", url="https://mcp.example.com", auth_token="provider-secret"
            ),
        )
        await service.update(
            user_id=user.id, connection_id=connection.id, data=McpConnectionUpdate(name="renamed")
        )
        await service.delete(user_id=user.id, connection_id=connection.id)

        history = await AuditService(db).account_activity(user.id)
        assert [item.action for item in history.items] == [
            "mcp_connection.deleted",
            "mcp_connection.updated",
            "mcp_connection.created",
        ]
        rows = (await db.scalars(select(AppAdminAuditLog))).all()
        assert all("provider-secret" not in str(row.details) for row in rows)
        assert all(row.target_id == str(connection.id) for row in rows)

    @pytest.mark.parametrize("spent", [False, True])
    async def test_browser_sign_out_is_recorded_once_without_the_token(
        self, db: AsyncSession, api: AsyncClient, spent: bool
    ) -> None:
        user = await _person(db)
        session = await SessionService(db).create_session(user.id, "browser-refresh")
        if spent:
            await session_repo.rotate(
                db,
                session=session,
                refresh_token_hash=hash_token("rotated-refresh"),
                expires_at=datetime.now(UTC) + timedelta(days=1),
            )
        for _ in range(2):
            response = await api.post(
                f"{settings.API_V1_STR}/auth/logout", json={"refresh_token": "browser-refresh"}
            )
            assert response.status_code == 204
        history = await AuditService(db).account_activity(user.id)
        assert [entry.action for entry in history.items] == ["session.revoked"]
        assert "browser-refresh" not in str(await _audited(db, "session.revoked"))

    async def test_spent_token_reuse_stays_on_its_owners_trail(self, db: AsyncSession) -> None:
        user = await _person(db)
        row = await SessionService(db).create_session(user.id, "unused")
        await record_audit(
            db,
            actor_user_id=None,
            action="session.refresh_token_reused",
            target_type="session",
            target_id=str(row.id),
            details={"session_user_id": str(user.id)},
        )

        history = await AuditService(db).account_activity(user.id)
        assert history.total == 1
        assert history.items[0].user_id == user.id
        assert history.items[0].action == "session.refresh_token_reused"
        assert (await AuditService(db).account_activity(uuid.uuid4())).total == 0
        org = await _org(db, owner=user)
        member_history = await AuditService(db).member_account_activity(_ctx(user, org))
        assert member_history.total == 1 and member_history.items[0].user_id == user.id
        outsider = await _person(db)
        elsewhere = await _org(db, owner=outsider)
        assert (
            await AuditService(db).member_account_activity(_ctx(outsider, elsewhere))
        ).total == 0

    async def test_a_sign_in_with_how_and_where_from(self, db: AsyncSession):
        user = await _person(db)

        session = await SessionService(db).create_session(
            user.id, "a-refresh-token", ip_address="203.0.113.7", signed_in=True, method="password"
        )

        [entry] = await _audited(db, "session.signed_in")
        assert entry.actor_user_id == user.id and entry.target_id == str(session.id)
        assert entry.details == {"method": "password"}
        assert entry.ip_address == "203.0.113.7"

    async def test_a_session_opened_without_signing_in_is_not_a_sign_in(self, db: AsyncSession):
        user = await _person(db)

        await SessionService(db).create_session(user.id, "a-refresh-token")

        assert await _audited(db, "session.signed_in") == []

    async def test_signing_out_one_session_and_every_session(self, db: AsyncSession):
        user = await _person(db)
        service = SessionService(db)
        one = await service.create_session(user.id, "first")
        await service.create_session(user.id, "second")

        await service.logout_session(one.id, user.id)
        await service.logout_all_sessions(user.id)

        [ended] = await _audited(db, "session.revoked")
        [everywhere] = await _audited(db, "session.revoked_all")
        assert ended.target_id == str(one.id)
        assert everywhere.details == {"sessions": 1}

    async def test_a_password_change_and_a_reset_are_recorded_and_mailed(self, db: AsyncSession):
        user = await _person(db)
        user.email_verified_at = datetime.now(UTC)
        service = UserService(db)

        changed = await service.change_password(
            user, current_password=_PASSWORD, new_password="another-password-1"
        )
        token = create_password_reset_token(
            subject=str(user.id), credential_version=changed.credential_version
        )
        await service.confirm_password_reset(token, "a-third-password-1")

        assert len(await _audited(db, "user.password_changed")) == 1
        assert len(await _audited(db, "user.password_reset")) == 1
        assert await _notices(db, user) == ["password_changed", "password_reset"]

    async def test_linking_and_unlinking_a_chat_account(self, db: AsyncSession):
        org = await _org(db, owner=await _person(db))
        bot = await _bot(db, org, platform="telegram")
        user = await _person(db)
        url = await ChannelLinkService(db).request(
            IncomingMessage(
                platform="telegram",
                bot_id=str(bot.id),
                platform_user_id="4242",
                platform_chat_id="dm-1",
                chat_type="private",
                text="/link",
            )
        )
        await ChannelLinkService(db).confirm(url.rsplit("/", 1)[1], user.id)
        other = await _linked(db, user, platform="slack")

        assert await ChannelLinkService(db).unlink(user.id, other.id)

        [linked] = await _audited(db, "channel.account_linked")
        [unlinked] = await _audited(db, "channel.account_unlinked")
        assert linked.actor_user_id == unlinked.actor_user_id == user.id
        assert (linked.details, unlinked.details) == (
            {"platform": "telegram"},
            {"platform": "slack"},
        )

    async def test_a_personal_mcp_connection_change_names_the_fields_not_their_values(
        self, db: AsyncSession
    ):
        user = await _person(db)
        connection = await mcp_connection_repo.create(
            db,
            user_id=user.id,
            name="mine",
            url="https://mcp.example.com",
            auth_token=None,
            secret_key_version=current_key_version(),
            allowed_tools=None,
        )

        await McpConnectionService(db).update(
            user_id=user.id,
            connection_id=connection.id,
            data=McpConnectionUpdate(name="renamed", auth_token="a-new-secret"),
        )

        [entry] = await _audited(db, "mcp_connection.updated")
        assert entry.organization_id is None and entry.actor_user_id == user.id
        assert entry.details == {"fields": ["auth_token", "name"]}
        assert "a-new-secret" not in str(entry.details)

    async def test_signing_out_with_a_refresh_token_is_recorded(self, db: AsyncSession):
        user = await _person(db)
        session = await SessionService(db).create_session(user.id, "the-console-token")

        await SessionService(db).logout_by_refresh_token("the-console-token")

        [entry] = await _audited(db, "session.revoked")
        assert entry.actor_user_id is None and entry.target_id == str(user.id)
        assert entry.target_type == "user" and entry.details == {"session_id": str(session.id)}

    async def test_a_chat_account_taken_over_is_recorded_for_the_account_it_left(
        self, db: AsyncSession
    ):
        org = await _org(db, owner=await _person(db))
        bot = await _bot(db, org, platform="telegram")
        before, after = await _person(db), await _person(db)
        identity = await _linked(db, before, platform="telegram")
        url = await ChannelLinkService(db).request(
            IncomingMessage(
                platform="telegram",
                bot_id=str(bot.id),
                platform_user_id=identity.platform_user_id,
                platform_chat_id="dm-1",
                chat_type="private",
                text="/link",
            )
        )

        await ChannelLinkService(db).confirm(url.rsplit("/", 1)[1], after.id)

        [left] = await _audited(db, "channel.account_unlinked")
        assert (left.actor_user_id, left.target_id) == (after.id, str(before.id))
        activity = await AuditService(db).account_activity(before.id)
        assert [item.action for item in activity.items] == ["channel.account_unlinked"]

    async def test_removing_a_personal_mcp_connection_is_recorded(self, db: AsyncSession):
        user = await _person(db)
        connection = await mcp_connection_repo.create(
            db,
            user_id=user.id,
            name="mine",
            url="https://mcp.example.com",
            auth_token=None,
            secret_key_version=1,
            allowed_tools=None,
        )

        await McpConnectionService(db).delete(user_id=user.id, connection_id=connection.id)

        [entry] = await _audited(db, "mcp_connection.deleted")
        assert entry.organization_id is None and entry.details == {"name": "mine"}


class TestWhatTheAddressIsTold:
    @pytest.mark.parametrize("proof", [False, True])
    async def test_a_rejected_delivery_remains_a_failure_for_the_job_to_retry(
        self, db: AsyncSession, monkeypatch: pytest.MonkeyPatch, proof: bool
    ) -> None:
        user = await _person(db)
        monkeypatch.setattr(account_mail_tasks, "get_db_context", _same_session(db))
        rejected = AsyncMock(return_value=SendResult(provider_message_id="", accepted=False))
        with patch.object(account_mail_tasks, "get_email_service") as service:
            service.return_value.send_security_notice = rejected
            service.return_value.send_email_verification = rejected
            with pytest.raises(ExternalServiceError):
                if proof:
                    await account_mail_tasks.send_address_proof(jobs.AddressProof(user_id=user.id))
                else:
                    await account_mail_tasks.send_security_notice(
                        jobs.SecurityNotice(user_id=user.id, event="device_paired")
                    )

    async def test_a_new_api_key(self, db: AsyncSession):
        user = await _person(db)
        org = await _org(db, owner=user)

        await ApiKeyService(db).create(
            _ctx(user, org), ApiKeyCreate(name="deploy", scopes=[Perm.AGENTS_VIEW])
        )

        assert await _notices(db, user) == ["api_key_issued"]

    async def test_revoking_everything_on_request_but_not_on_a_password_change(
        self, db: AsyncSession
    ):
        user = await _person(db)
        service = CredentialRevocationService(db)

        await service.revoke_all(user.id, reason="password_changed", actor_user_id=user.id)
        await service.revoke_all(user.id, reason="requested", actor_user_id=user.id)

        assert await _notices(db, user) == ["credentials_revoked"]

    async def test_the_mail_says_what_happened_and_where_to_act(
        self, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
    ):
        user = await _person(db)
        monkeypatch.setattr(account_mail_tasks, "get_db_context", _same_session(db))
        mail = AsyncMock(return_value=SendResult(provider_message_id="accepted", accepted=True))
        with patch.object(account_mail_tasks, "get_email_service") as service:
            service.return_value.send_security_notice = mail
            await account_mail_tasks.send_security_notice(
                jobs.SecurityNotice(user_id=user.id, event="device_paired")
            )
            await account_mail_tasks.send_security_notice(
                jobs.SecurityNotice(user_id=uuid.uuid4(), event="device_paired")
            )

        mail.assert_awaited_once()
        sent = mail.await_args.kwargs
        assert sent["to"] == user.email
        assert sent["headline"] == "A device was paired"
        assert sent["settings_url"].endswith("/settings/account")

    async def test_a_mail_the_provider_refuses_fails_the_job_so_it_is_retried(
        self, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
    ):
        user = await _person(db)
        monkeypatch.setattr(account_mail_tasks, "get_db_context", _same_session(db))
        refused = AsyncMock(
            return_value=SendResult(provider_message_id="", accepted=False, error="busy")
        )
        with patch.object(account_mail_tasks, "get_email_service") as service:
            service.return_value.send_security_notice = refused
            with pytest.raises(ExternalServiceError):
                await account_mail_tasks.send_security_notice(
                    jobs.SecurityNotice(user_id=user.id, event="device_paired")
                )


class TestWhoReadsTheTrail:
    async def _history(self, db: AsyncSession) -> tuple[User, User, Organization]:
        """A member who signed in and changed a password, and somebody from elsewhere."""
        owner = await _person(db)
        member = await _person(db)
        outsider = await _person(db)
        org = await _org(db, owner=owner)
        await _member(db, org=org, user=member, role="member")
        sessions = SessionService(db)
        await sessions.create_session(
            member.id, "m", ip_address="203.0.113.7", signed_in=True, method="sign_in_link"
        )
        await sessions.create_session(
            outsider.id, "o", ip_address="198.51.100.1", signed_in=True, method="password"
        )
        await record_audit(
            db,
            actor_user_id=member.id,
            action="user.credentials_revoked",
            target_type="user",
            target_id=str(member.id),
            details={"reason": "requested", "api_keys": 3},
        )
        await record_audit(
            db,
            actor_user_id=member.id,
            organization_id=org.id,
            action="api_key.created",
            target_type="api_key",
            target_id=str(uuid.uuid4()),
        )
        return owner, member, org

    async def test_the_person_reads_their_own_with_where_sign_ins_came_from(
        self, db: AsyncSession, api: AsyncClient
    ):
        _owner, member, _org_of_member = await self._history(db)

        response = await api.get(
            f"{settings.API_V1_STR}/users/me/security-activity",
            headers=await _headers(db, member),
        )

        assert response.status_code == 200
        body = response.json()
        assert body["total"] == 2
        assert [item["action"] for item in body["items"]] == [
            "user.credentials_revoked",
            "session.signed_in",
        ]
        signed_in = body["items"][1]
        assert (signed_in["method"], signed_in["ip_address"]) == ("sign_in_link", "203.0.113.7")
        assert {item["user_email"] for item in body["items"]} == {member.email}

    async def test_an_owner_reads_current_members_without_details_or_addresses(
        self, db: AsyncSession
    ):
        owner, member, org = await self._history(db)

        listed = await AuditService(db).member_account_activity(_ctx(owner, org))

        assert {item.user_id for item in listed.items} == {member.id}
        assert {item.action for item in listed.items} == {
            "session.signed_in",
            "user.credentials_revoked",
        }
        assert all(item.ip_address is None for item in listed.items)
        assert "api_keys" not in listed.model_dump_json()

    async def test_an_owner_sees_a_personal_mcp_connection_removed_but_not_its_name(
        self, db: AsyncSession
    ):
        owner, member, org = await self._history(db)
        connection = await mcp_connection_repo.create(
            db,
            user_id=member.id,
            name="private-crm",
            url="https://mcp.example.com",
            auth_token=None,
            secret_key_version=1,
            allowed_tools=None,
        )
        await McpConnectionService(db).delete(user_id=member.id, connection_id=connection.id)

        listed = await AuditService(db).member_account_activity(_ctx(owner, org))

        assert "mcp_connection.deleted" in {item.action for item in listed.items}
        assert "private-crm" not in listed.model_dump_json()

    async def test_a_reused_refresh_token_is_on_its_owners_list(self, db: AsyncSession):
        user = await _person(db)
        session = await SessionService(db).create_session(user.id, "a-token")
        await record_audit(
            db,
            actor_user_id=None,
            action="session.refresh_token_reused",
            target_type="session",
            target_id=str(session.id),
            details={"session_user_id": str(user.id)},
        )

        activity = await AuditService(db).account_activity(user.id)

        assert [item.action for item in activity.items] == ["session.refresh_token_reused"]

    async def test_an_owner_sees_nothing_from_before_the_member_joined(self, db: AsyncSession):
        owner, member, org = await self._history(db)
        await db.execute(
            update(OrganizationMember)
            .where(OrganizationMember.user_id == member.id)
            .values(joined_at=datetime.now(UTC) + timedelta(hours=1))
        )

        listed = await AuditService(db).member_account_activity(_ctx(owner, org))

        assert listed.items == [] and listed.total == 0
        assert (await AuditService(db).account_activity(member.id)).total == 2

    async def test_only_an_owner_may_read_the_members(self, db: AsyncSession, api: AsyncClient):
        owner, _member_user, org = await self._history(db)
        admin = await _person(db)
        await _member(db, org=org, user=admin, role="admin")
        route = f"{settings.API_V1_STR}/audit/member-accounts"
        scoped = {"X-Organization-Id": str(org.id)}

        as_owner = await api.get(route, headers={**await _headers(db, owner), **scoped})
        as_admin = await api.get(route, headers={**await _headers(db, admin), **scoped})

        assert (as_owner.status_code, as_admin.status_code) == (200, 403)

    async def test_admin_can_only_read_redacted_history_of_one_current_member(
        self, db: AsyncSession, api: AsyncClient
    ):
        _owner, member, org = await self._history(db)
        admin = await _person(db)
        outsider = await _person(db)
        await _member(db, org=org, user=admin, role="admin")
        await SessionService(db).create_session(outsider.id, "outside", signed_in=True)
        scoped = {"X-Organization-Id": str(org.id)}
        admin_headers = {**await _headers(db, admin), **scoped}
        member_headers = {**await _headers(db, member), **scoped}
        base = f"{settings.API_V1_STR}/audit/member-accounts"

        response = await api.get(f"{base}/{member.id}", headers=admin_headers)
        assert response.status_code == 200
        assert response.json()["total"] == 2
        assert {item["user_id"] for item in response.json()["items"]} == {str(member.id)}
        assert all(item["ip_address"] is None for item in response.json()["items"])

        outside = await api.get(f"{base}/{outsider.id}", headers=admin_headers)
        assert outside.status_code == 200
        assert outside.json() == {"items": [], "total": 0}
        assert (await api.get(f"{base}/{member.id}", headers=member_headers)).status_code == 403

        await db.execute(
            update(OrganizationMember)
            .where(OrganizationMember.user_id == member.id)
            .values(joined_at=datetime.now(UTC) + timedelta(hours=1))
        )
        before_join = await api.get(f"{base}/{member.id}", headers=admin_headers)
        assert before_join.json() == {"items": [], "total": 0}

    async def test_account_activity_requires_a_scope(self, db: AsyncSession):
        with pytest.raises(ValueError, match="An account or organization is required"):
            await audit_log.list_account_activity(db, actions=("session.signed_in",))
