"""Moving an account to another address needs the person, not just their session.

A session can be somebody else's. Asking for a new address therefore needs a
recent sign-in or the password typed again; the current address is sent a link
that cancels the request without signing in; and once a change goes through,
every other session ends and the old address is told. Each against a real
database, because the staging, its nonce and the sessions are rows.
"""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.api import deps
from app.api.routes.v1 import auth as auth_routes
from app.api.routes.v1 import users as users_routes
from app.core.config import settings
from app.core.exceptions import AuthenticationError, AuthorizationError
from app.core.security import create_access_token, get_password_hash
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.user import User
from app.main import app
from app.repositories import session_repo, user_repo
from app.services.session import hash_token
from app.services.user import UserService

pytestmark = [pytest.mark.anyio, pytest.mark.security]

_PASSWORD = "the-right-password"
_ME = f"{settings.API_V1_STR}/users/me"
_STEP_UP = f"{settings.API_V1_STR}/auth/step-up"
_CANCEL = f"{settings.API_V1_STR}/auth/email-change/cancel"
_CONFIRM = f"{settings.API_V1_STR}/auth/email-change/confirm"


class _Mail:
    """Records what would have been sent, by method."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, dict[str, Any]]] = []

    def __getattr__(self, name: str):
        async def send(**kwargs: Any) -> None:
            self.sent.append((name, kwargs))

        return send

    def of(self, name: str) -> list[dict[str, Any]]:
        return [kwargs for sent, kwargs in self.sent if sent == name]


@pytest.fixture
def mail(monkeypatch: pytest.MonkeyPatch) -> _Mail:
    outbox = _Mail()
    monkeypatch.setattr(users_routes, "get_email_service", lambda: outbox)
    monkeypatch.setattr(auth_routes, "get_email_service", lambda: outbox)
    return outbox


@pytest.fixture
async def api(db) -> AsyncIterator[AsyncClient]:
    app.dependency_overrides[deps.get_db_session] = lambda: db
    app.dependency_overrides[deps.get_redis] = lambda: MagicMock()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client
    app.dependency_overrides.clear()


async def _user(db, **fields: Any) -> User:
    return await user_repo.create(
        db,
        email=f"{uuid4().hex}@example.com",
        hashed_password=get_password_hash(_PASSWORD),
        **fields,
    )


async def _signed_in(db, user: User, *, proved: timedelta | None) -> dict[str, str]:
    row = await session_repo.create(
        db,
        user_id=user.id,
        refresh_token_hash=hash_token(uuid4().hex),
        expires_at=datetime.now(UTC) + timedelta(days=1),
        authenticated_at=None if proved is None else datetime.now(UTC) - proved,
    )
    return {"Authorization": f"Bearer {create_access_token(str(user.id), sid=str(row.id))}"}


def _token(url: str) -> str:
    return url.split("token=", 1)[1]


class TestAskingForANewAddress:
    async def test_a_session_that_signed_in_long_ago_cannot_ask(
        self, db, api: AsyncClient, mail: _Mail
    ):
        user = await _user(db)
        headers = await _signed_in(db, user, proved=timedelta(hours=3))

        response = await api.patch(_ME, json={"email": "elsewhere@example.com"}, headers=headers)

        assert response.status_code == 403
        assert response.json()["error"]["code"] == "STEP_UP_REQUIRED"
        assert user.pending_email is None
        assert mail.sent == []

    async def test_typing_the_password_again_lets_the_same_session_ask(
        self, db, api: AsyncClient, mail: _Mail
    ):
        user = await _user(db)
        headers = await _signed_in(db, user, proved=None)

        confirmed = await api.post(_STEP_UP, json={"password": _PASSWORD}, headers=headers)
        response = await api.patch(_ME, json={"email": "moving@example.com"}, headers=headers)

        assert confirmed.status_code == 204
        assert response.status_code == 200
        assert response.json()["pending_email"] == "moving@example.com"
        [notice] = mail.of("send_email_change_notice")
        assert notice["to"] == user.email
        assert "/auth/email-change/cancel?token=" in notice["cancel_url"]

    async def test_the_rest_of_the_profile_needs_no_confirmation(
        self, db, api: AsyncClient, mail: _Mail
    ):
        user = await _user(db)
        headers = await _signed_in(db, user, proved=None)

        renamed = await api.patch(_ME, json={"full_name": "Renamed"}, headers=headers)
        same = await api.patch(_ME, json={"email": user.email}, headers=headers)

        assert renamed.status_code == 200
        assert same.status_code == 200

    async def test_an_api_key_cannot_ask_whatever_it_holds(self, db, api: AsyncClient):
        response = await api.patch(
            _ME,
            json={"email": "elsewhere@example.com"},
            headers={"Authorization": "Bearer aos_0123456789abcdef"},
        )

        assert response.status_code == 403
        assert response.json()["error"]["code"] != "STEP_UP_REQUIRED"


class TestCancellingFromTheCurrentAddress:
    async def _staged(self, db, api: AsyncClient, mail: _Mail, user: User, address: str) -> str:
        headers = await _signed_in(db, user, proved=timedelta(seconds=5))
        response = await api.patch(_ME, json={"email": address}, headers=headers)
        assert response.status_code == 200
        return _token(mail.of("send_email_change_notice")[-1]["cancel_url"])

    async def test_the_link_cancels_without_signing_in_and_is_recorded(
        self, db, api: AsyncClient, mail: _Mail
    ):
        user = await _user(db)
        token = await self._staged(db, api, mail, user, "taker@example.com")

        response = await api.post(_CANCEL, json={"token": token})

        assert response.status_code == 200
        assert user.pending_email is None
        assert user.email_change_nonce is None
        actions = (
            await db.execute(
                select(AppAdminAuditLog.action).where(AppAdminAuditLog.target_id == str(user.id))
            )
        ).scalars()
        assert "user.email_change_cancelled" in list(actions)

    async def test_the_link_works_once(self, db, api: AsyncClient, mail: _Mail):
        user = await _user(db)
        token = await self._staged(db, api, mail, user, "taker@example.com")
        await api.post(_CANCEL, json={"token": token})

        replayed = await api.post(_CANCEL, json={"token": token})

        assert replayed.status_code == 401

    async def test_a_link_for_an_earlier_request_cannot_cancel_a_later_one(
        self, db, api: AsyncClient, mail: _Mail
    ):
        """Even a later request for the very same address is a different staging."""
        user = await _user(db)
        earlier = await self._staged(db, api, mail, user, "same@example.com")
        await api.post(_CANCEL, json={"token": earlier})
        await self._staged(db, api, mail, user, "same@example.com")

        response = await api.post(_CANCEL, json={"token": earlier})

        assert response.status_code == 401
        assert user.pending_email == "same@example.com"

    async def test_a_link_for_another_address_cannot_cancel_this_one(self, db, mail: _Mail):
        user = await _user(db)
        service = UserService(db)
        await service.request_email_change(user, "first@example.com")
        first = service.email_change_cancel_token(user)
        await service.request_email_change(user, "second@example.com")

        assert first is not None
        with pytest.raises(AuthenticationError):
            await service.cancel_email_change(first)
        assert user.pending_email == "second@example.com"

    async def test_a_link_that_is_not_one_is_refused(self, db, api: AsyncClient):
        response = await api.post(_CANCEL, json={"token": "not-a-real-token-at-all"})

        assert response.status_code == 401

    async def test_nothing_staged_means_no_link_to_send(self, db):
        user = await _user(db)

        assert UserService.email_change_cancel_token(user) is None


class TestWhenTheChangeGoesThrough:
    async def test_every_other_session_ends_and_the_old_address_is_told(
        self, db, api: AsyncClient, mail: _Mail
    ):
        user = await _user(db)
        old_address = user.email
        asking = await _signed_in(db, user, proved=timedelta(seconds=5))
        elsewhere = await session_repo.create(
            db,
            user_id=user.id,
            refresh_token_hash=hash_token("other-device"),
            expires_at=datetime.now(UTC) + timedelta(days=1),
        )
        await api.patch(_ME, json={"email": "moved@example.com"}, headers=asking)
        token = _token(mail.of("send_email_change_verification")[0]["confirm_url"])

        response = await api.post(_CONFIRM, json={"token": token})

        assert response.status_code == 200
        assert user.email == "moved@example.com"
        assert elsewhere.is_active is False
        still = await api.get(_ME, headers=asking)
        assert still.status_code == 200
        [told] = mail.of("send_email_change_completed")
        assert told["to"] == old_address
        assert told["new_email"] == "moved@example.com"

    async def test_a_link_from_an_earlier_request_for_the_same_address_is_refused(self, db):
        user = await _user(db)
        service = UserService(db)
        _, earlier = await service.request_email_change(user, "same@example.com")
        cancel = service.email_change_cancel_token(user)
        assert earlier is not None and cancel is not None
        await service.cancel_email_change(cancel)
        await service.request_email_change(user, "same@example.com")

        with pytest.raises(AuthenticationError):
            await service.confirm_email_change(earlier)


class TestSigningInWithAProviderByAddress:
    async def test_an_account_linked_to_another_identity_is_not_relinked(self, db):
        user = await _user(db, oauth_provider="google", oauth_id="the-owners-id")

        with pytest.raises(AuthorizationError):
            await UserService(db).get_or_create_oauth_account(
                provider="google", provider_id="someone-elses-id", email=user.email
            )

        assert user.oauth_id == "the-owners-id"

    async def test_an_account_whose_address_was_confirmed_is_linked_as_before(self, db):
        user = await _user(db, email_verified_at=datetime.now(UTC))

        account = await UserService(db).get_or_create_oauth_account(
            provider="google", provider_id="first-link", email=user.email
        )

        assert account.user.id == user.id
        assert user.oauth_id == "first-link"

    async def test_the_same_identity_signs_in_as_before(self, db):
        user = await _user(db, oauth_provider="google", oauth_id="the-owners-id")

        account = await UserService(db).get_or_create_oauth_account(
            provider="google", provider_id="the-owners-id", email=user.email
        )

        assert account.user.id == user.id
        assert account.is_new_user is False
