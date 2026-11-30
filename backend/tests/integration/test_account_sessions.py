"""How long a sign-in lasts, and what can be made of one.

A refresh token spent in any earlier rotation ends its session when presented
again, and signing out with any token of a chain ends it. A session lives no
longer than its cap however often it refreshes. A sign-in link works once, and
not past a password change. A pairing code needs a recent sign-in, works only
while the session that showed it is signed in, and is on the person's trail.
Against a real database, through the real routes.
"""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.api import deps
from app.core.config import settings
from app.core.exceptions import AuthenticationError, BadRequestError
from app.core.permissions import AuthContext
from app.core.security import (
    create_access_token,
    create_magic_link_token,
    create_refresh_token,
    get_password_hash,
)
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.event_source import EventSource
from app.db.models.session import Session, SessionRefreshHistory
from app.db.models.user import User
from app.main import app
from app.repositories import event_source as event_source_repo
from app.repositories import session_repo, user_repo
from app.schemas.event_source import (
    EventSourceCreate,
    EventSourceUpdate,
    SourceAuth,
    SourceCredentials,
)
from app.schemas.user import UserUpdate
from app.services import user as user_module
from app.services.device_pairing import DevicePairingService
from app.services.event_sources import EventSourceService
from app.services.session import SessionService, hash_token
from app.services.user import UserService
from app.worker.tasks import session_tasks
from tests.integration.test_workflow_exposures import _ctx, _org, _user

pytestmark = [pytest.mark.anyio, pytest.mark.security]

_PASSWORD = "the-right-password"
_GRACE = timedelta(seconds=settings.REFRESH_REUSE_GRACE_SECONDS)


@pytest.fixture
async def api(db: AsyncSession) -> AsyncIterator[AsyncClient]:
    app.dependency_overrides[deps.get_db_session] = lambda: db
    app.dependency_overrides[deps.get_redis] = lambda: MagicMock()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client
    app.dependency_overrides.clear()


def _url(path: str) -> str:
    return f"{settings.API_V1_STR}{path}"


async def _person(db: AsyncSession, *, app_admin: bool = False) -> User:
    return await user_repo.create(
        db,
        email=f"{uuid.uuid4().hex}@example.com",
        hashed_password=get_password_hash(_PASSWORD),
        is_app_admin=app_admin,
    )


async def _audited(db: AsyncSession, action: str) -> list[AppAdminAuditLog]:
    rows = await db.execute(select(AppAdminAuditLog).where(AppAdminAuditLog.action == action))
    return list(rows.scalars())


class TestARefreshTokenSpentInAnEarlierRotation:
    async def _twice_rotated(self, db: AsyncSession, api: AsyncClient) -> tuple[uuid.UUID, str]:
        """A session whose first token R0 has been rotated away twice; returns R0."""
        user = await _person(db)
        r0 = create_refresh_token(subject=str(user.id), credential_version=0)
        row = await session_repo.create(
            db,
            user_id=user.id,
            refresh_token_hash=hash_token(r0),
            expires_at=datetime.now(UTC) + timedelta(days=1),
        )
        first = await api.post(_url("/auth/refresh"), json={"refresh_token": r0})
        second = await api.post(
            _url("/auth/refresh"), json={"refresh_token": first.json()["refresh_token"]}
        )
        assert first.status_code == second.status_code == 200
        return row.id, r0

    async def test_ends_its_session_even_while_the_chain_keeps_rotating(
        self, db: AsyncSession, api: AsyncClient
    ) -> None:
        """The window is counted from when that token was spent, not from the latest
        rotation, so rotating often does not keep an old token acceptable."""
        session_id, r0 = await self._twice_rotated(db, api)
        spent = await db.get(SessionRefreshHistory, hash_token(r0))
        assert spent is not None
        spent.spent_at = datetime.now(UTC) - _GRACE * 2
        await db.flush()

        replayed = await api.post(_url("/auth/refresh"), json={"refresh_token": r0})

        assert replayed.status_code == 401
        row = await session_repo.get_by_id(db, session_id)
        assert row is not None and row.is_active is False
        [entry] = await _audited(db, "session.refresh_token_reused")
        assert entry.target_id == str(session_id)

    async def test_inside_the_window_it_is_only_refused(
        self, db: AsyncSession, api: AsyncClient
    ) -> None:
        session_id, r0 = await self._twice_rotated(db, api)

        replayed = await api.post(_url("/auth/refresh"), json={"refresh_token": r0})

        assert replayed.status_code == 401
        row = await session_repo.get_by_id(db, session_id)
        assert row is not None and row.is_active is True
        assert await _audited(db, "session.refresh_token_reused") == []

    async def test_signing_out_with_it_ends_the_session(
        self, db: AsyncSession, api: AsyncClient
    ) -> None:
        session_id, r0 = await self._twice_rotated(db, api)

        response = await api.post(_url("/auth/logout"), json={"refresh_token": r0})

        assert response.status_code == 204
        row = await session_repo.get_by_id(db, session_id)
        assert row is not None and row.is_active is False

    async def test_a_token_no_session_spent_ends_nothing(self, db: AsyncSession) -> None:
        assert await SessionService(db).logout_by_refresh_token("never-issued") is None

    async def test_is_forgotten_once_no_session_could_still_hold_it(
        self, db: AsyncSession, api: AsyncClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _, r0 = await self._twice_rotated(db, api)
        spent = await db.get(SessionRefreshHistory, hash_token(r0))
        assert spent is not None
        spent.spent_at = datetime.now(UTC) - timedelta(days=settings.SESSION_MAX_LIFETIME_DAYS + 1)
        await db.flush()

        @asynccontextmanager
        async def same_session() -> AsyncIterator[AsyncSession]:
            yield db

        monkeypatch.setattr(session_tasks, "get_db_context", same_session)

        assert await session_tasks.sweep_refresh_history() == 1
        assert await session_tasks.sweep_refresh_history() == 0
        remaining = (await db.execute(select(SessionRefreshHistory))).scalars().all()
        assert len(remaining) == 1


class TestASessionsLifetime:
    async def test_ends_at_its_cap_however_often_it_refreshes(
        self, db: AsyncSession, api: AsyncClient
    ) -> None:
        user = await _person(db)
        token = create_refresh_token(subject=str(user.id), credential_version=0)
        row = await session_repo.create(
            db,
            user_id=user.id,
            refresh_token_hash=hash_token(token),
            expires_at=datetime.now(UTC) + timedelta(days=5),
        )
        row.created_at = datetime.now(UTC) - timedelta(days=settings.SESSION_MAX_LIFETIME_DAYS)
        await db.flush()

        response = await api.post(_url("/auth/refresh"), json={"refresh_token": token})

        assert response.status_code == 401

    async def test_a_refresh_never_reaches_past_the_cap(
        self, db: AsyncSession, api: AsyncClient
    ) -> None:
        user = await _person(db)
        token = create_refresh_token(subject=str(user.id), credential_version=0)
        row = await session_repo.create(
            db,
            user_id=user.id,
            refresh_token_hash=hash_token(token),
            expires_at=datetime.now(UTC) + timedelta(days=1),
        )
        signed_in = datetime.now(UTC) - timedelta(days=settings.SESSION_MAX_LIFETIME_DAYS - 2)
        row.created_at = signed_in
        await db.flush()

        response = await api.post(_url("/auth/refresh"), json={"refresh_token": token})

        assert response.status_code == 200
        cap = signed_in + timedelta(days=settings.SESSION_MAX_LIFETIME_DAYS)
        assert row.expires_at <= cap


async def _link(service: UserService, email: str) -> str:
    issued = await service.issue_magic_link_token(email)
    assert issued is not None
    return issued[1]


class TestASignInLink:
    @pytest.mark.parametrize("disabled", [False, True])
    async def test_a_recovery_committed_after_reading_the_link_still_refuses_it(
        self,
        db: AsyncSession,
        engine: AsyncEngine,
        monkeypatch: pytest.MonkeyPatch,
        disabled: bool,
    ) -> None:
        user = await _person(db)
        service = UserService(db)
        token = await _link(service, user.email)
        await db.commit()
        read_user = service.get_by_id

        async def recover_after_read(user_id: uuid.UUID) -> User:
            stale = await read_user(user_id)
            async with async_sessionmaker(engine)() as recovery:
                await recovery.execute(
                    update(User)
                    .where(User.id == user_id)
                    .values(
                        credential_version=User.credential_version + (0 if disabled else 1),
                        is_active=not disabled,
                    )
                )
                await recovery.commit()
            return stale

        monkeypatch.setattr(service, "get_by_id", recover_after_read)

        with pytest.raises(AuthenticationError):
            await service.consume_magic_link_token(token)

    async def test_works_once(self, db: AsyncSession) -> None:
        user = await _person(db)
        service = UserService(db)
        token = await _link(service, user.email)

        await service.consume_magic_link_token(token)
        with pytest.raises(AuthenticationError):
            await service.consume_magic_link_token(token)

    async def test_a_newer_link_replaces_it(self, db: AsyncSession) -> None:
        user = await _person(db)
        service = UserService(db)
        older = await _link(service, user.email)
        await service.issue_magic_link_token(user.email)

        with pytest.raises(AuthenticationError):
            await service.consume_magic_link_token(older)

    async def test_a_password_change_revokes_a_link_already_sent(self, db: AsyncSession) -> None:
        user = await _person(db)
        service = UserService(db)
        token = await _link(service, user.email)
        await service.update(user.id, UserUpdate(password="a-brand-new-password"))

        with pytest.raises(AuthenticationError):
            await service.consume_magic_link_token(token)

    async def test_a_link_naming_no_sign_in_is_refused(self, db: AsyncSession) -> None:
        user = await _person(db)

        with pytest.raises(AuthenticationError):
            await UserService(db).consume_magic_link_token(
                create_magic_link_token(subject=str(user.id), email=user.email)
            )

    async def test_an_unknown_address_gets_no_link(self, db: AsyncSession) -> None:
        assert await UserService(db).issue_magic_link_token("nobody@example.com") is None

    async def test_the_link_is_mailed_only_once_its_nonce_has_committed(
        self, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        user = await _person(db)
        deferred = MagicMock()
        monkeypatch.setattr(user_module, "spawn_after_commit", deferred)

        await UserService(db).mail_magic_link(user.email, return_to=None, app_name="AgenticOS")
        await UserService(db).mail_magic_link("nobody@example.com", return_to=None, app_name="x")

        [call] = deferred.call_args_list
        assert call.args[0] is db and call.kwargs["name"] == "sign-in-link-email"
        mail = AsyncMock(side_effect=RuntimeError("smtp down"))
        monkeypatch.setattr(
            user_module, "get_email_service", MagicMock(return_value=MagicMock(send_welcome=mail))
        )
        await call.args[1]
        assert "token=" in mail.await_args.kwargs["login_url"]


class _Redis:
    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    async def set(self, key: str, value: str, ttl: int | None = None) -> None:
        self.store[key] = value

    async def get(self, key: str) -> str | None:
        return self.store.get(key)

    async def getdel(self, key: str) -> str | None:
        return self.store.pop(key, None)


async def _signed_in(
    db: AsyncSession, user: User, *, proved: timedelta | None
) -> tuple[uuid.UUID, dict[str, str]]:
    row = await session_repo.create(
        db,
        user_id=user.id,
        refresh_token_hash=hash_token(uuid.uuid4().hex),
        expires_at=datetime.now(UTC) + timedelta(days=1),
        authenticated_at=None if proved is None else datetime.now(UTC) - proved,
    )
    token = create_access_token(str(user.id), sid=str(row.id))
    return row.id, {"Authorization": f"Bearer {token}"}


async def _impersonating(db: AsyncSession, target: User) -> dict[str, str]:
    admin = await _person(db, app_admin=True)
    session_id = uuid.uuid4()
    token = create_access_token(str(target.id), act=str(admin.id), sid=str(session_id))
    await SessionService(db).open_impersonation(
        session_id=session_id,
        target_id=target.id,
        impersonator_id=admin.id,
        access_token=token,
        expires_at=datetime.now(UTC) + timedelta(hours=1),
        ip_address=None,
        user_agent=None,
    )
    return {"Authorization": f"Bearer {token}"}


class TestPairingADevice:
    async def test_pairing_allows_user_foreign_keys_but_excludes_account_recovery(
        self, db: AsyncSession, engine: AsyncEngine
    ) -> None:
        user = await _person(db)
        issuer, _ = await _signed_in(db, user, proved=timedelta(seconds=5))
        pairing = DevicePairingService(_Redis(), UserService(db), SessionService(db))
        code = await pairing.issue(user, issuer_session_id=issuer)
        await db.commit()
        await pairing.redeem(code.code, ip_address=None, user_agent=None)

        async with async_sessionmaker(engine)() as writer:
            assert (
                await writer.scalar(
                    select(User.id)
                    .where(User.id == user.id)
                    .with_for_update(read=True, key_share=True, nowait=True)
                )
                == user.id
            )
        async with async_sessionmaker(engine)() as recovery:
            with pytest.raises(DBAPIError) as blocked:
                await recovery.execute(
                    select(User.id)
                    .where(User.id == user.id)
                    .with_for_update(key_share=True, nowait=True)
                )
            assert getattr(blocked.value.orig, "sqlstate", None) == "55P03"

    async def test_pairing_keeps_its_issuer_live_until_the_new_session_commits(
        self, db: AsyncSession, engine: AsyncEngine
    ) -> None:
        """Signing out cannot slip between the liveness check and the new session."""
        user = await _person(db)
        issuer, _ = await _signed_in(db, user, proved=timedelta(seconds=5))
        pairing = DevicePairingService(_Redis(), UserService(db), SessionService(db))
        code = await pairing.issue(user, issuer_session_id=issuer)
        await db.commit()

        await pairing.redeem(code.code, ip_address=None, user_agent=None)

        query = select(Session).where(Session.id == issuer).with_for_update(nowait=True)
        async with async_sessionmaker(engine)() as signing_out:
            with pytest.raises(DBAPIError) as blocked:
                await signing_out.execute(query)
            assert getattr(blocked.value.orig, "sqlstate", None) == "55P03"
        await db.commit()
        async with async_sessionmaker(engine)() as signing_out:
            assert (await signing_out.execute(query)).scalar_one().id == issuer

    async def test_needs_a_recent_sign_in(self, db: AsyncSession, api: AsyncClient) -> None:
        user = await _person(db)
        _, headers = await _signed_in(db, user, proved=timedelta(hours=2))

        response = await api.post(_url("/auth/pairing-codes"), headers=headers)

        assert response.status_code == 403
        assert response.json()["error"]["code"] == "STEP_UP_REQUIRED"

    async def test_an_impersonation_cannot_pair_issue_a_key_or_move_the_address(
        self, db: AsyncSession, api: AsyncClient
    ) -> None:
        """What would outlive the impersonation as the person themselves is refused."""
        target = await _person(db)
        org = await _org(db, owner=target)
        headers = {**await _impersonating(db, target), "X-Organization-Id": str(org.id)}

        paired = await api.post(_url("/auth/pairing-codes"), headers=headers)
        moved = await api.patch(
            _url("/users/me"), json={"email": "elsewhere@example.com"}, headers=headers
        )
        keyed = await api.post(
            _url("/api-keys"), json={"name": "x", "scopes": ["agents:view"]}, headers=headers
        )

        assert (paired.status_code, moved.status_code, keyed.status_code) == (403, 403, 403)

    async def test_a_code_dies_with_the_session_that_showed_it(self, db: AsyncSession) -> None:
        user = await _person(db)
        issuer, _ = await _signed_in(db, user, proved=timedelta(seconds=5))
        sessions = SessionService(db)
        pairing = DevicePairingService(_Redis(), UserService(db), sessions)
        code = await pairing.issue(user, issuer_session_id=issuer)
        await session_repo.deactivate(db, issuer)

        with pytest.raises(AuthenticationError):
            await pairing.redeem(code.code, ip_address=None, user_agent=None)

    async def test_a_code_from_no_session_opens_nothing(self, db: AsyncSession) -> None:
        user = await _person(db)
        pairing = DevicePairingService(_Redis(), UserService(db), SessionService(db))
        code = await pairing.issue(user, issuer_session_id=None)

        with pytest.raises(AuthenticationError):
            await pairing.redeem(code.code, ip_address=None, user_agent=None)

    async def test_showing_and_redeeming_are_on_the_trail(
        self, db: AsyncSession, api: AsyncClient
    ) -> None:
        user = await _person(db)
        issuer, headers = await _signed_in(db, user, proved=timedelta(seconds=5))
        redis = _Redis()
        app.dependency_overrides[deps.get_redis] = lambda: redis

        issued = await api.post(_url("/auth/pairing-codes"), headers=headers)
        redeemed = await api.post(
            _url("/auth/pairing-codes/redeem"), json={"code": issued.json()["code"]}
        )

        assert (issued.status_code, redeemed.status_code) == (201, 200)
        [shown] = await _audited(db, "session.pairing_code_issued")
        [paired] = await _audited(db, "session.device_paired")
        assert shown.target_id == str(issuer)
        assert shown.actor_user_id == paired.actor_user_id == user.id


class TestASourceStoppedWhenItsOwnerWasRevoked:
    async def test_an_already_paused_source_cannot_resume_on_its_old_secret(
        self, db: AsyncSession
    ) -> None:
        user = await _user(db)
        org = await _org(db, owner=user)
        ctx = _ctx(user, org)
        service = EventSourceService(db)
        created = await service.create(
            ctx,
            EventSourceCreate(
                name="Previously paused",
                auth=SourceAuth(method="api_key", header_name="x-api-key", signature_prefix=""),
                credentials=SourceCredentials(secret=SecretStr("compromised-key")),
            ),
        )
        await service.update(ctx, created.id, EventSourceUpdate(is_active=False))

        await event_source_repo.deactivate_owned_by(db, user_id=user.id)

        with pytest.raises(BadRequestError):
            await service.update(ctx, created.id, EventSourceUpdate(is_active=True))
        await service.update(
            ctx,
            created.id,
            EventSourceUpdate(
                is_active=True, credentials=SourceCredentials(secret=SecretStr("replacement"))
            ),
        )
        source = await db.get(EventSource, created.id)
        assert source is not None and source.is_active and source.stopped_at is None

    async def _stopped(self, db: AsyncSession) -> tuple[AuthContext, EventSource]:
        user = await _user(db)
        org = await _org(db, owner=user)
        ctx = _ctx(user, org)
        created = await EventSourceService(db).create(
            ctx,
            EventSourceCreate(
                name="Events",
                auth=SourceAuth(method="api_key", header_name="x-api-key", signature_prefix=""),
                credentials=SourceCredentials(secret=SecretStr("old-key")),
            ),
        )
        await event_source_repo.deactivate_owned_by(db, user_id=user.id)
        source = await db.get(EventSource, created.id)
        assert source is not None and source.stopped_at is not None
        return ctx, source

    async def test_does_not_resume_on_its_old_credentials(self, db: AsyncSession) -> None:
        ctx, source = await self._stopped(db)

        with pytest.raises(BadRequestError) as refused:
            await EventSourceService(db).update(ctx, source.id, EventSourceUpdate(is_active=True))

        assert [p["field"] for p in refused.value.details["fields"]] == ["is_active"]
        assert source.is_active is False

    async def test_resumes_with_new_credentials(self, db: AsyncSession) -> None:
        ctx, source = await self._stopped(db)

        await EventSourceService(db).update(
            ctx,
            source.id,
            EventSourceUpdate(
                is_active=True, credentials=SourceCredentials(secret=SecretStr("new-key"))
            ),
        )

        assert source.is_active is True
        assert source.stopped_at is None

    async def test_replacing_its_credentials_lets_it_resume(self, db: AsyncSession) -> None:
        ctx, source = await self._stopped(db)
        service = EventSourceService(db)

        await service.replace_credentials(
            ctx, source.id, SourceCredentials(secret=SecretStr("new-key"))
        )
        await service.update(ctx, source.id, EventSourceUpdate(is_active=True))

        assert source.is_active is True
