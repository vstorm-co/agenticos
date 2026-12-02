"""A completed factor starts fresh proof; rotating an existing session does not."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import Literal
from uuid import UUID, uuid4

import pyotp
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.api.deps import get_db_session, get_redis
from app.core.config import settings
from app.core.security import (
    create_access_token,
    create_refresh_token,
    get_password_hash,
    verify_token,
)
from app.core.vault import VaultScope, seal
from app.db.models.session import Session
from app.db.models.user import User
from app.main import app
from app.services.session import SessionService
from tests.integration.test_mfa_sign_in import PendingSignIns

pytestmark = [pytest.mark.anyio, pytest.mark.security]
_PASSWORD = "local-account-password"
_RECOVERY = "5d137007557843aba815a54377c7e55f"


def _requests(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def request_db() -> AsyncIterator[AsyncSession]:
        async with sessions.begin() as db:
            yield db

    app.dependency_overrides[get_db_session] = request_db
    app.dependency_overrides[get_redis] = PendingSignIns
    return sessions


async def _account(db: AsyncSession, seed: str) -> User:
    user = User(
        email=f"{uuid4()}@example.test",
        hashed_password=get_password_hash(_PASSWORD),
        is_active=True,
    )
    db.add(user)
    await db.flush()
    sealed = seal(seed, scope=VaultScope.user(user.id))
    user.totp_secret = sealed.ciphertext
    user.totp_secret_key_version = sealed.key_version
    user.totp_recovery_hashes = [sha256(_RECOVERY.encode()).hexdigest()]
    return user


@pytest.mark.parametrize("factor", ["totp", "recovery"])
async def test_password_and_factor_completion_start_recent_proof(
    engine: AsyncEngine, client: AsyncClient, factor: Literal["totp", "recovery"]
) -> None:
    sessions = _requests(engine)
    pending = PendingSignIns()
    app.dependency_overrides[get_redis] = lambda: pending
    seed = pyotp.random_base32()
    async with sessions.begin() as db:
        user = await _account(db, seed)
        email = user.email
    before = datetime.now(UTC)
    base = settings.API_V1_STR
    primary = await client.post(
        f"{base}/auth/login", data={"username": email, "password": _PASSWORD}
    )
    assert primary.status_code == 200, primary.text
    assert "access_token" not in primary.json()
    code = pyotp.TOTP(seed).now() if factor == "totp" else _RECOVERY
    completed = await client.post(
        f"{base}/auth/mfa/verify", json={"challenge": primary.json()["challenge"], "code": code}
    )
    assert completed.status_code == 200, completed.text
    payload = verify_token(completed.json()["access_token"])
    assert payload is not None
    async with sessions() as db:
        row = await db.get(Session, UUID(payload["sid"]))
        assert row is not None and row.mfa_method == "totp"
        assert row.authenticated_at is not None and before <= row.authenticated_at <= datetime.now(
            UTC
        )
    paired = await client.post(
        f"{base}/auth/pairing-codes",
        headers={"Authorization": f"Bearer {completed.json()['access_token']}"},
    )
    assert paired.status_code == 201, paired.text


async def test_refresh_does_not_make_an_older_verified_session_recent(
    engine: AsyncEngine, client: AsyncClient
) -> None:
    sessions = _requests(engine)
    proved_at = datetime.now(UTC) - timedelta(minutes=11)
    async with sessions.begin() as db:
        user = await _account(db, pyotp.random_base32())
        refresh = create_refresh_token(str(user.id), credential_version=user.credential_version)
        row = await SessionService(db).create_session(
            user.id, refresh, mfa_method="totp", signed_in=True
        )
        row.authenticated_at = proved_at
        session_id = row.id
        access = create_access_token(str(user.id), sid=str(row.id))
    base = settings.API_V1_STR
    denied = await client.post(
        f"{base}/auth/pairing-codes", headers={"Authorization": f"Bearer {access}"}
    )
    assert denied.status_code == 403 and denied.json()["error"]["code"] == "STEP_UP_REQUIRED"
    refreshed = await client.post(f"{base}/auth/refresh", json={"refresh_token": refresh})
    assert refreshed.status_code == 200, refreshed.text
    async with sessions() as db:
        stored = await db.get(Session, session_id)
        assert (
            stored is not None
            and stored.authenticated_at == proved_at
            and stored.mfa_method == "totp"
        )
    still_denied = await client.post(
        f"{base}/auth/pairing-codes",
        headers={"Authorization": f"Bearer {refreshed.json()['access_token']}"},
    )
    assert (
        still_denied.status_code == 403
        and still_denied.json()["error"]["code"] == "STEP_UP_REQUIRED"
    )
