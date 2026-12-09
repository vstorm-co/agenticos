"""Exercise the browser session contract with the real API and session repository."""

from collections.abc import AsyncIterator
from unittest.mock import MagicMock

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.api.browser_session import ACCESS_COOKIE, MODE_HEADER, REFRESH_COOKIE
from app.core.config import settings
from app.core.security import get_password_hash
from app.main import app
from app.repositories import user_repo

pytestmark = [pytest.mark.anyio, pytest.mark.security]

_ORIGIN = "https://console.example.test"
_BROWSER = {"Origin": _ORIGIN, MODE_HEADER: "1"}


@pytest.fixture
async def browser_api(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AsyncClient]:
    monkeypatch.setattr(settings, "PUBLIC_BASE_URL", _ORIGIN)
    monkeypatch.setitem(app.dependency_overrides, deps.get_db_session, lambda: db)
    monkeypatch.setitem(app.dependency_overrides, deps.get_redis, lambda: MagicMock())
    async with AsyncClient(transport=ASGITransport(app=app), base_url=_ORIGIN) as client:
        yield client


async def test_browser_session_signs_in_rotates_and_revokes(
    browser_api: AsyncClient, db: AsyncSession
) -> None:
    email = "browser-session@example.com"
    password = "test-local-password"
    await user_repo.create(db, email=email, hashed_password=get_password_hash(password))
    auth = f"{settings.API_V1_STR}/auth"

    login = await browser_api.post(
        f"{auth}/login", data={"username": email, "password": password}, headers=_BROWSER
    )
    assert login.status_code == 204, login.text
    assert login.content == b""
    assert login.headers["cache-control"] == "no-store"
    cookies = login.headers.get_list("set-cookie")
    assert {cookie.split("=", 1)[0] for cookie in cookies} == {ACCESS_COOKIE, REFRESH_COOKIE}
    for cookie in cookies:
        assert {"HttpOnly", "Secure", "SameSite=lax", "Path=/"} <= set(cookie.split("; ")[1:])
    previous_refresh = browser_api.cookies[REFRESH_COOKIE]

    me = await browser_api.get(f"{auth}/me")
    assert me.status_code == 200, me.text
    assert me.json()["email"] == email
    assert me.headers["cache-control"] == "no-store"

    explicit = await browser_api.get(f"{auth}/me", headers={"Authorization": "Bearer invalid"})
    assert explicit.status_code == 401

    cross_origin = await browser_api.delete(
        f"{settings.API_V1_STR}/sessions", headers={"Origin": "https://other.example.test"}
    )
    assert cross_origin.status_code == 403

    refreshed = await browser_api.post(f"{auth}/refresh", headers=_BROWSER)
    assert refreshed.status_code == 204, refreshed.text
    assert refreshed.content == b""
    assert browser_api.cookies[REFRESH_COOKIE] != previous_refresh
    previous_access = browser_api.cookies[ACCESS_COOKIE]

    logged_out = await browser_api.post(f"{auth}/logout", headers=_BROWSER)
    assert logged_out.status_code == 204, logged_out.text
    assert not browser_api.cookies
    db.expire_all()
    revoked = await browser_api.get(
        f"{auth}/me", headers={"Cookie": f"{ACCESS_COOKIE}={previous_access}"}
    )
    assert revoked.status_code == 401
