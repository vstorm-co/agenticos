"""A session started through a sign-in provider keeps refreshing after a password change.

The refresh route refuses a token minted at another credential version than the
account's. A provider sign-in after the version moved must therefore mint the
current one, while a token from before the change stays refused. Against a real
database, through the callback, the code exchange and the refresh route.
"""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlparse

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.core.config import settings
from app.core.oauth import oauth
from app.core.security import create_refresh_token
from app.main import app
from app.repositories import session_repo, user_repo
from app.services.oauth_exchange import OAuthExchangeService
from app.services.session import hash_token
from app.services.user import OAuthAccount, UserService
from tests.test_oauth_signin_exchange import _FakeRedis

pytestmark = [pytest.mark.anyio, pytest.mark.security]


@pytest.fixture
async def api(db: AsyncSession) -> AsyncIterator[tuple[AsyncClient, _FakeRedis]]:
    redis = _FakeRedis()
    app.dependency_overrides[deps.get_db_session] = lambda: db
    app.dependency_overrides[deps.get_redis] = lambda: redis
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client, redis
    app.dependency_overrides.clear()


async def test_a_provider_sign_in_after_a_password_change_refreshes_and_the_old_one_does_not(
    db: AsyncSession,
    api: tuple[AsyncClient, _FakeRedis],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, redis = api
    user = await user_repo.create(
        db,
        email=f"{uuid.uuid4().hex}@example.com",
        hashed_password=None,
        oauth_provider="google",
        oauth_id="the-owners-id",
    )
    earlier = create_refresh_token(subject=str(user.id), credential_version=0)
    await session_repo.create(
        db,
        user_id=user.id,
        refresh_token_hash=hash_token(earlier),
        expires_at=datetime.now(UTC) + timedelta(days=1),
    )
    await user_repo.update(db, db_user=user, update_data={"credential_version": 1})
    monkeypatch.setattr(
        oauth.google,
        "authorize_access_token",
        AsyncMock(
            return_value={
                "userinfo": {
                    "sub": "the-owners-id",
                    "email": user.email,
                    "name": "U",
                    "email_verified": True,
                }
            }
        ),
    )
    monkeypatch.setattr(
        UserService,
        "get_or_create_oauth_account",
        AsyncMock(return_value=OAuthAccount(user, False)),
    )

    callback = await client.get(f"{settings.API_V1_STR}/oauth/google/callback")
    code = parse_qs(urlparse(callback.headers["location"]).query)["code"][0]
    tokens = await OAuthExchangeService(redis).redeem(code)
    assert tokens is not None

    fresh = await client.post(
        f"{settings.API_V1_STR}/auth/refresh", json={"refresh_token": tokens.refresh_token}
    )
    stale = await client.post(
        f"{settings.API_V1_STR}/auth/refresh", json={"refresh_token": earlier}
    )

    assert fresh.status_code == 200
    assert stale.status_code == 401
