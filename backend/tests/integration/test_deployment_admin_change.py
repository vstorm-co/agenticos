"""Deployment access requires fresh proof from a different, active administrator."""

import asyncio
from collections.abc import AsyncIterator
from uuid import uuid4

import pyotp
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.api.deps import get_db_session
from app.core.config import settings
from app.core.security import create_access_token, get_password_hash
from app.core.vault import VaultScope, seal
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.deployment_settings import DeploymentSettings
from app.db.models.user import User
from app.main import app
from tests.integration.test_mfa_policy import _session

pytestmark = [pytest.mark.anyio, pytest.mark.security]
_PASSWORD = "test-admin-current-password"


@pytest.fixture
async def accounts(engine: AsyncEngine, client: AsyncClient):
    sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def transaction() -> AsyncIterator[AsyncSession]:
        async with sessions.begin() as db:
            yield db

    app.dependency_overrides[get_db_session] = transaction
    async with sessions.begin() as db:
        admin = User(
            email=f"{uuid4()}@example.com",
            is_active=True,
            is_app_admin=True,
            hashed_password=get_password_hash(_PASSWORD),
        )
        target = User(email=f"{uuid4()}@example.com", is_active=True)
        db.add_all([admin, target])
        await db.flush()
        token = await _session(db, admin)
        other = await _session(db, target)
    return sessions, admin, target, token, other


def _url(user: User) -> str:
    return f"{settings.API_V1_STR}/admin/users/{user.id}/deployment-admin"


async def test_grant_and_revoke_require_password_every_time_and_close_target_sessions(
    accounts, client: AsyncClient
) -> None:
    sessions, admin, target, token, other = accounts
    headers = {"Authorization": f"Bearer {token}"}
    for enabled in (True, False):
        for body, expected in [
            ({"enabled": enabled}, 422),
            ({"enabled": enabled, "password": "wrong"}, 400),
            ({"enabled": enabled, "password": _PASSWORD}, 204),
        ]:
            response = await client.put(_url(target), headers=headers, json=body)
            assert response.status_code == expected, response.text
            assert _PASSWORD not in response.text
            async with sessions() as db:
                row = await db.get(User, target.id)
                assert row.is_app_admin == (enabled if expected == 204 else not enabled)
        me = await client.get(
            f"{settings.API_V1_STR}/auth/me", headers={"Authorization": f"Bearer {other}"}
        )
        assert me.status_code == 401
        async with sessions.begin() as db:
            other = await _session(db, await db.get(User, target.id))
    async with sessions() as db:
        entries = (
            await db.scalars(
                select(AppAdminAuditLog)
                .where(AppAdminAuditLog.action == "admin.user.deployment_admin")
                .order_by(AppAdminAuditLog.seq)
            )
        ).all()
        assert [e.details for e in entries] == [{"enabled": True}, {"enabled": False}]
        assert all(e.actor_user_id == admin.id and e.target_id == str(target.id) for e in entries)


async def test_own_account_non_admin_and_sessionless_tokens_cannot_grant(
    accounts, client: AsyncClient
) -> None:
    sessions, admin, target, token, other = accounts
    for subject, bearer in [
        (admin, token),
        (target, other),
        (target, create_access_token(str(admin.id))),
    ]:
        response = await client.put(
            _url(subject),
            headers={"Authorization": f"Bearer {bearer}"},
            json={"enabled": True, "password": _PASSWORD},
        )
        assert response.status_code == 403, response.text
    async with sessions.begin() as db:
        (await db.get(User, target.id)).is_active = False
    response = await client.put(
        _url(target),
        headers={"Authorization": f"Bearer {token}"},
        json={"enabled": True, "password": _PASSWORD},
    )
    assert response.status_code == 400
    async with sessions() as db:
        assert not (await db.get(User, target.id)).is_app_admin


async def test_enrolled_admin_must_supply_a_fresh_factor_even_after_mfa(
    accounts, client: AsyncClient
) -> None:
    sessions, admin, target, _, _ = accounts
    seed = pyotp.random_base32()
    async with sessions.begin() as db:
        actor = await db.get(User, admin.id)
        sealed = seal(seed, scope=VaultScope.user(admin.id))
        actor.totp_secret = sealed.ciphertext
        actor.totp_secret_key_version = sealed.key_version
        token = await _session(db, actor, "totp")
    code = pyotp.TOTP(seed).now()
    for factor, enabled, expected in [
        (None, True, 400),
        ("invalid", True, 400),
        (code, True, 204),
        (code, False, 400),
    ]:
        response = await client.put(
            _url(target),
            headers={"Authorization": f"Bearer {token}"},
            json={"enabled": enabled, "password": _PASSWORD, "code": factor},
        )
        assert response.status_code == expected, response.text
    async with sessions() as db:
        assert (await db.get(User, target.id)).is_app_admin


async def test_provider_mfa_cannot_replace_the_fresh_factor_when_required(
    accounts, client: AsyncClient
) -> None:
    sessions, admin, target, _, _ = accounts
    async with sessions.begin() as db:
        db.add(DeploymentSettings(singleton=True, require_mfa=True))
        token = await _session(db, admin, "oidc")
    response = await client.put(
        _url(target),
        headers={"Authorization": f"Bearer {token}"},
        json={"enabled": True, "password": _PASSWORD},
    )
    assert response.status_code == 403
    assert "server command" in response.text


async def test_two_admins_cannot_revoke_each_other(accounts, client: AsyncClient) -> None:
    sessions, admin, target, token, other = accounts
    async with sessions.begin() as db:
        peer = await db.get(User, target.id)
        peer.is_app_admin = True
        peer.hashed_password = get_password_hash(_PASSWORD)

    async def revoke(subject: User, bearer: str) -> int:
        response = await client.put(
            _url(subject),
            headers={"Authorization": f"Bearer {bearer}"},
            json={"enabled": False, "password": _PASSWORD},
        )
        return response.status_code

    results = await asyncio.gather(revoke(admin, other), revoke(target, token))
    assert sorted(results) in ([204, 401], [204, 403])
    async with sessions() as db:
        admins = (await db.scalars(select(User).where(User.is_app_admin.is_(True)))).all()
        assert len(admins) == 1
