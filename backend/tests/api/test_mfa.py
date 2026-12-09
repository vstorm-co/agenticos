"""A first factor cannot create a session for a member with an authenticator."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pyotp
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.api.browser_session import ACCESS_COOKIE, MODE_HEADER, REFRESH_COOKIE
from app.core import security
from app.core.config import settings
from app.core.vault import VaultScope, unseal
from app.db.models.user import User, UserMfaAttempts
from app.main import app
from app.repositories import deployment_settings_repo
from app.repositories import session as session_repo
from app.repositories import user as user_repo
from app.services.user import SignInLinkUse

pytestmark = [pytest.mark.anyio, pytest.mark.security]

_AUTH = "/api/v1/auth"
_PASSWORD = "test-local-password"


class PendingStore:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}
        self.accept_delete = True

    async def set(self, key: str, value: str, *, ttl: int) -> bool:
        assert ttl in (300, 600)
        self.values[key] = value
        return True

    async def get(self, key: str) -> str | None:
        return self.values.get(key)

    async def delete_if_equal(self, key: str, expected: str) -> bool:
        if not self.accept_delete or self.values.get(key) != expected:
            return False
        del self.values[key]
        return True


@pytest.fixture
def member(client: AsyncClient, monkeypatch: pytest.MonkeyPatch):
    user = User(
        id=uuid4(),
        email="member@example.com",
        hashed_password=security.get_password_hash(_PASSWORD),
        is_active=True,
        credential_version=0,
    )
    session = SimpleNamespace(
        id=uuid4(),
        user_id=user.id,
        is_active=True,
        expires_at=datetime.now(UTC) + timedelta(days=1),
        impersonator_user_id=None,
    )
    users = MagicMock(
        authenticate=AsyncMock(return_value=user),
        consume_magic_link_token=AsyncMock(return_value=SignInLinkUse(user, "/chat")),
    )
    store = PendingStore()

    async def update(_db, *, db_user, update_data):
        for name, value in update_data.items():
            setattr(db_user, name, value)
        return db_user

    monkeypatch.setattr(deployment_settings_repo, "get", AsyncMock(return_value=None))
    monkeypatch.setattr(user_repo, "lock_for_authentication", AsyncMock(return_value=user))
    monkeypatch.setattr(user_repo, "update", update)
    monkeypatch.setattr(session_repo, "get_by_id", AsyncMock(return_value=session))
    created = AsyncMock(return_value=SimpleNamespace(id=uuid4()))
    monkeypatch.setattr(session_repo, "create", created)
    revoked = AsyncMock(return_value=2)
    monkeypatch.setattr(session_repo, "deactivate_all_user_sessions", revoked)
    monkeypatch.setattr("app.services.mfa.record_audit", AsyncMock())
    attempts = UserMfaAttempts(user_id=user.id, totp_failures=0, recovery_failures=0)

    @asynccontextmanager
    async def security_transaction() -> AsyncIterator[AsyncSession]:
        yield AsyncMock()

    monkeypatch.setattr("app.services.mfa.get_independent_db_context", security_transaction)
    monkeypatch.setattr(user_repo, "lock_mfa_attempts", AsyncMock(return_value=attempts))
    app.dependency_overrides[deps.get_redis] = lambda: store
    app.dependency_overrides[deps.get_user_service] = lambda: users
    app.dependency_overrides[deps.get_current_user] = lambda: user
    app.dependency_overrides[deps.get_current_session_id] = lambda: session.id
    return SimpleNamespace(
        user=user,
        store=store,
        created=created,
        revoked=revoked,
        session=session,
        attempts=attempts,
    )


async def _enroll(client: AsyncClient) -> dict[str, str]:
    started = await client.post(f"{_AUTH}/mfa/totp/enroll", json={"password": _PASSWORD})
    assert started.status_code == 200, started.text
    assert started.headers["cache-control"] == "no-store"
    return started.json()


async def _enable(client: AsyncClient, enrollment: dict[str, str]) -> list[str]:
    result = await client.post(
        f"{_AUTH}/mfa/totp/confirm",
        json={
            "enrollment": enrollment["enrollment"],
            "code": pyotp.TOTP(enrollment["manual_key"]).now(),
        },
    )
    assert result.status_code == 200, result.text
    assert result.headers["cache-control"] == "no-store"
    assert "refresh_token" in result.json()
    return result.json()["recovery_codes"]


def _opened_with(created: AsyncMock) -> str | None:
    return created.await_args.kwargs["sign_in_method"]


async def _password_step(client: AsyncClient) -> str:
    resp = await client.post(
        f"{_AUTH}/login", data={"username": "member@example.com", "password": _PASSWORD}
    )
    assert resp.status_code == 200, resp.text
    assert set(resp.json()) == {"mfa_required", "challenge"}
    assert resp.headers["cache-control"] == "no-store"
    return resp.json()["challenge"]


async def test_enrollment_encrypts_seed_and_revokes_old_sessions(client, member):
    status = await client.get(f"{_AUTH}/mfa")
    assert status.json() == {"available": True, "enabled": False}
    enrollment = await _enroll(client)
    assert enrollment["provisioning_uri"].startswith("otpauth://totp/")
    assert all(enrollment["manual_key"] not in value for value in member.store.values.values())
    assert member.user.totp_secret is None

    recovery = await _enable(client, enrollment)
    assert len(set(recovery)) == 10
    assert all(value not in member.user.totp_recovery_hashes for value in recovery)
    assert (
        unseal(
            member.user.totp_secret,
            scope=VaultScope.user(member.user.id),
            key_version=member.user.totp_secret_key_version,
        )
        == enrollment["manual_key"]
    )
    assert member.user.credential_version == 1
    member.revoked.assert_awaited_once()
    assert (await client.get(f"{_AUTH}/mfa")).json() == {"available": True, "enabled": True}


async def test_password_and_email_link_require_the_second_factor_and_spend_recovery_once(
    client, member
):
    enrollment = await _enroll(client)
    recovery = await _enable(client, enrollment)
    member.created.reset_mock()
    challenge = await _password_step(client)
    token = security.create_magic_link_token(str(member.user.id), email=member.user.email)
    magic = await client.post(f"{_AUTH}/magic-link/verify", json={"token": token})
    assert set(magic.json()) == {"mfa_required", "challenge"}
    member.created.assert_not_awaited()

    async def verify(handle: str, code: str):
        return await client.post(f"{_AUTH}/mfa/verify", json={"challenge": handle, "code": code})

    # The enrollment already used this time step.
    old_code = pyotp.TOTP(enrollment["manual_key"]).generate_otp(member.user.totp_last_step)
    rejected = await verify(challenge, old_code)
    assert rejected.status_code == 401
    member.created.assert_not_awaited()
    accepted = await verify(challenge, recovery[0])
    assert accepted.status_code == 200, accepted.text
    assert _opened_with(member.created) == "password"
    assert security.verify_token(accepted.json()["access_token"])["type"] == "access"
    assert (await verify(challenge, recovery[1])).status_code == 401
    assert (await verify(magic.json()["challenge"], recovery[0])).status_code == 401
    accepted = await verify(magic.json()["challenge"], recovery[1])
    assert accepted.status_code == 200
    assert accepted.json()["return_to"] == "/chat"
    assert member.created.await_args.kwargs["proved_email"] == member.user.email
    assert _opened_with(member.created) == "sign_in_link"


async def test_another_session_cannot_confirm_enrollment_and_disabling_requires_both_factors(
    client, member
):
    enrollment = await _enroll(client)
    old_session = member.session.id
    member.session.id = uuid4()
    refused = await client.post(
        f"{_AUTH}/mfa/totp/confirm",
        json={
            "enrollment": enrollment["enrollment"],
            "code": pyotp.TOTP(enrollment["manual_key"]).now(),
        },
    )
    assert refused.status_code == 401
    member.session.id = old_session
    recovery = await _enable(client, enrollment)
    assert _opened_with(member.created) == "password"
    body = {"password": "wrong-password", "code": recovery[0]}
    assert (await client.post(f"{_AUTH}/mfa/totp/disable", json=body)).status_code == 401
    assert member.attempts.totp_failures == member.attempts.recovery_failures == 0
    body["password"] = _PASSWORD
    assert (await client.post(f"{_AUTH}/mfa/totp/disable", json=body)).status_code == 200
    assert _opened_with(member.created) == "password"
    assert member.user.totp_secret is None
    assert member.user.totp_last_step is None
    assert member.user.totp_recovery_hashes is None
    assert member.user.credential_version == 2
    normal_login = await client.post(
        f"{_AUTH}/login", data={"username": member.user.email, "password": _PASSWORD}
    )
    assert "access_token" in normal_login.json()


async def test_an_impersonation_cannot_register_a_factor(client, member):
    member.session.impersonator_user_id = uuid4()
    response = await client.post(f"{_AUTH}/mfa/totp/enroll", json={"password": _PASSWORD})
    assert response.status_code == 401
    assert not member.store.values


async def test_a_pending_first_factor_expires_when_credentials_change(client, member):
    recovery = await _enable(client, await _enroll(client))
    challenge = await _password_step(client)
    member.user.credential_version += 1
    result = await client.post(
        f"{_AUTH}/mfa/verify", json={"challenge": challenge, "code": recovery[0]}
    )
    assert result.status_code == 401
    assert result.json()["error"]["details"]["reason"] == "mfa_expired"


async def test_a_fresh_totp_step_is_accepted_only_once(
    client, member, monkeypatch: pytest.MonkeyPatch
):
    enrollment = await _enroll(client)
    await _enable(client, enrollment)
    next_step = member.user.totp_last_step + 1
    fake_now = MagicMock(now=MagicMock(return_value=datetime.fromtimestamp(next_step * 30, UTC)))
    monkeypatch.setattr("app.services.mfa.datetime", fake_now)
    code = pyotp.TOTP(enrollment["manual_key"]).generate_otp(next_step)
    challenge = await _password_step(client)
    body = {"challenge": challenge, "code": code}
    assert (await client.post(f"{_AUTH}/mfa/verify", json=body)).status_code == 200
    body["challenge"] = await _password_step(client)
    assert (await client.post(f"{_AUTH}/mfa/verify", json=body)).status_code == 401


async def test_invalid_enrollment_code_leaves_setup_available_for_retry(client, member):
    enrollment = await _enroll(client)
    url = f"{_AUTH}/mfa/totp/confirm"
    body = {"enrollment": enrollment["enrollment"], "code": "abcdef"}
    assert (await client.post(url, json=body)).status_code == 401
    assert member.user.totp_secret is None
    assert len(await _enable(client, enrollment)) == 10
    assert (
        await client.post(f"{_AUTH}/mfa/totp/enroll", json={"password": _PASSWORD})
    ).status_code == 400


async def test_enrollment_expires_before_consumption(client, member):
    enrollment = await _enroll(client)
    url = f"{_AUTH}/mfa/totp/confirm"
    member.store.accept_delete = False
    body = {
        "enrollment": enrollment["enrollment"],
        "code": pyotp.TOTP(enrollment["manual_key"]).now(),
    }
    assert (await client.post(url, json=body)).status_code == 401
    assert member.user.totp_secret is None

    member.store.values.clear()
    assert (await client.post(url, json=body)).status_code == 401
    member.created.assert_not_awaited()


async def test_login_refuses_an_account_deactivated_after_password_verification(client, member):
    member.user.is_active = False
    response = await client.post(
        f"{_AUTH}/login", data={"username": member.user.email, "password": _PASSWORD}
    )
    assert response.status_code == 401
    member.created.assert_not_awaited()


async def test_oauth_only_account_cannot_enable_a_local_factor(client, member):
    member.user.hashed_password = None
    assert (await client.get(f"{_AUTH}/mfa")).json() == {"available": False, "enabled": False}
    result = await client.post(f"{_AUTH}/mfa/totp/enroll", json={"password": _PASSWORD})
    assert result.status_code == 401


async def test_disabling_without_an_enrollment_is_refused(client, member):
    resp = await client.post(
        f"{_AUTH}/mfa/totp/disable", json={"password": _PASSWORD, "code": "123456"}
    )
    assert resp.status_code == 401
    member.created.assert_not_awaited()


async def test_missing_vault_version_fails_closed(client, member):
    await _enable(client, await _enroll(client))
    challenge = await _password_step(client)
    member.user.totp_secret_key_version = None
    member.created.reset_mock()
    response = await client.post(
        f"{_AUTH}/mfa/verify", json={"challenge": challenge, "code": "123456"}
    )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "CONFIGURATION_ERROR"
    member.created.assert_not_awaited()


async def test_a_challenge_expiring_during_verification_cannot_create_a_session(client, member):
    codes = await _enable(client, await _enroll(client))
    challenge = await _password_step(client)
    member.created.reset_mock()
    member.store.accept_delete = False
    response = await client.post(
        f"{_AUTH}/mfa/verify", json={"challenge": challenge, "code": codes[0]}
    )
    assert response.status_code == 401
    member.created.assert_not_awaited()


async def test_an_installation_policy_prevents_disabling_the_authenticator(
    client, member, monkeypatch: pytest.MonkeyPatch
):
    recovery = await _enable(client, await _enroll(client))
    monkeypatch.setattr("app.services.mfa.deployment_requires_mfa", AsyncMock(return_value=True))
    response = await client.post(
        f"{_AUTH}/mfa/totp/disable", json={"password": _PASSWORD, "code": recovery[0]}
    )
    assert response.status_code == 400
    assert member.user.totp_secret is not None
    assert len(member.user.totp_recovery_hashes) == 10


@pytest.mark.parametrize(
    ("path", "admitted"),
    [
        ("/auth/mfa/totp/confirm", True),
        ("/users/me/preferences", True),
        ("/users/me/locale", True),
        ("/users/me", False),
        ("/agents", False),
    ],
)
async def test_an_installation_policy_leaves_the_setup_screen_its_own_settings(
    monkeypatch: pytest.MonkeyPatch, path: str, admitted: bool
):
    """The setup screen reads the person's theme and language; refusing them left
    it half-styled and its requests failing while the person was doing what the
    policy asks. Everything else stays refused until they verify."""
    from starlette.requests import Request

    from app.core.exceptions import MfaPolicyError

    user = User(id=uuid4(), email="member@example.com", is_active=True)
    monkeypatch.setattr(
        deps, "verify_token", lambda _token: {"type": "access", "sub": str(user.id)}
    )
    monkeypatch.setattr(deps, "deployment_requires_mfa", AsyncMock(return_value=True))
    request = Request(
        {"type": "http", "path": f"/api/v1{path}", "headers": [], "query_string": b""}
    )

    async def authenticate() -> User:
        return await deps.get_current_user(
            request,
            "a-session-token",
            MagicMock(
                get_by_id=AsyncMock(return_value=user), require_confirmed_address=AsyncMock()
            ),
            MagicMock(verify=AsyncMock()),
            MagicMock(verify_access_session=AsyncMock(return_value=None), db=AsyncMock()),
            MagicMock(),
        )

    if admitted:
        assert await authenticate() is user
    else:
        with pytest.raises(MfaPolicyError):
            await authenticate()
    assert request.state.mfa_required is True


async def test_browser_password_sign_in_sets_cookies_only_after_mfa(client, member, monkeypatch):
    origin = "https://console.example.test"
    monkeypatch.setattr(settings, "PUBLIC_BASE_URL", origin)
    headers = {MODE_HEADER: "1", "Origin": origin}
    enrollment = await _enroll(client)
    recovery = await _enable(client, enrollment)
    first_factor = await client.post(
        f"{_AUTH}/login",
        headers=headers,
        data={"username": "member@example.com", "password": _PASSWORD},
    )
    assert first_factor.status_code == 200
    assert first_factor.json()["mfa_required"] is True
    assert "set-cookie" not in first_factor.headers
    body = {
        "challenge": first_factor.json()["challenge"],
        "code": recovery[0],
    }

    cross_site = await client.post(
        f"{_AUTH}/mfa/verify",
        headers={**headers, "Origin": "https://other.example.test"},
        json=body,
    )
    assert cross_site.status_code == 403
    assert "set-cookie" not in cross_site.headers

    second_factor = await client.post(f"{_AUTH}/mfa/verify", headers=headers, json=body)
    assert second_factor.status_code == 204, second_factor.text
    assert second_factor.content == b""
    assert set(second_factor.cookies.keys()) == {ACCESS_COOKIE, REFRESH_COOKIE}


async def test_cookie_session_replaced_when_totp_is_enabled_and_disabled(
    client: AsyncClient, member: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    origin = "https://console.example.test"
    monkeypatch.setattr(settings, "PUBLIC_BASE_URL", origin)
    # Resolve the real session id from the credential on both mutations.
    del app.dependency_overrides[deps.get_current_session_id]
    access = security.create_access_token(subject=str(member.user.id), sid=str(member.session.id))
    headers = {"Origin": origin, "Cookie": f"{ACCESS_COOKIE}={access}"}
    enrollment = await client.post(
        f"{_AUTH}/mfa/totp/enroll", headers=headers, json={"password": _PASSWORD}
    )
    assert enrollment.status_code == 200, enrollment.text
    data = enrollment.json()
    enabled = await client.post(
        f"{_AUTH}/mfa/totp/confirm",
        headers=headers,
        json={"enrollment": data["enrollment"], "code": pyotp.TOTP(data["manual_key"]).now()},
    )
    assert enabled.status_code == 200, enabled.text
    assert set(enabled.json()) == {"recovery_codes"}
    assert len(set(enabled.json()["recovery_codes"])) == 10
    assert set(enabled.cookies) == {ACCESS_COOKIE, REFRESH_COOKIE}
    new_access = enabled.cookies[ACCESS_COOKIE]
    assert new_access != access
    member.session.id = member.created.return_value.id
    disabled = await client.post(
        f"{_AUTH}/mfa/totp/disable",
        headers={"Origin": origin, "Cookie": f"{ACCESS_COOKIE}={new_access}"},
        json={"password": _PASSWORD, "code": enabled.json()["recovery_codes"][0]},
    )
    assert disabled.status_code == 204, disabled.text
    assert disabled.content == b""
    assert set(disabled.cookies) == {ACCESS_COOKIE, REFRESH_COOKIE}
    assert disabled.cookies[REFRESH_COOKIE] != enabled.cookies[REFRESH_COOKIE]
