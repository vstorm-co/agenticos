"""Concurrent account writes must not upgrade shared account locks together."""

import asyncio
from typing import Literal
from unittest.mock import AsyncMock, MagicMock

import pyotp
import pytest
from httpx import AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncEngine

from app.api.routes.v1 import users as routes
from app.core.config import settings
from app.core.security import create_access_token, create_refresh_token
from app.services.session import SessionService
from tests.integration.test_mfa_step_up import _account, _requests

pytestmark = [pytest.mark.anyio, pytest.mark.security]


@pytest.mark.parametrize("surface", ["pairing", "email"])
async def test_two_recent_account_actions_do_not_deadlock(
    engine: AsyncEngine,
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    surface: Literal["pairing", "email"],
) -> None:
    sessions = _requests(engine)
    async with sessions.begin() as db:
        user = await _account(db, pyotp.random_base32())
        user.email = "account-action@example.com"
        session = await SessionService(db).create_session(
            user.id,
            create_refresh_token(str(user.id), credential_version=user.credential_version),
            signed_in=True,
            mfa_method="totp",
        )
        access = create_access_token(str(user.id), sid=str(session.id))
    monkeypatch.setattr(
        routes,
        "get_email_service",
        lambda: MagicMock(
            send_email_change_verification=AsyncMock(),
            send_email_change_notice=AsyncMock(),
        ),
    )
    barrier = asyncio.Barrier(2)

    async def request(number: int) -> Response:
        await barrier.wait()
        headers = {"Authorization": f"Bearer {access}"}
        if surface == "pairing":
            return await client.post(f"{settings.API_V1_STR}/auth/pairing-codes", headers=headers)
        return await client.patch(
            f"{settings.API_V1_STR}/users/me",
            headers=headers,
            json={"email": f"new-{number}@example.com"},
        )

    async with asyncio.timeout(12):
        results = await asyncio.gather(request(1), request(2), return_exceptions=True)
    outcomes = [
        result.status_code if isinstance(result, Response) else type(result).__name__
        for result in results
    ]
    assert outcomes == ([201, 201] if surface == "pairing" else [200, 200]), outcomes
