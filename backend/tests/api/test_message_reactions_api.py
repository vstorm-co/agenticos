"""`PUT` and `DELETE .../messages/{id}/reactions/{emoji}` - the wiring.

The emoji travels in the path, so the one thing worth proving through the app
is that a URL-encoded emoji reaches the service as the emoji, for the reader
and in their organization, and that the message's reactions come back.
"""

from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock
from urllib.parse import quote
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.deps import (
    get_active_organization,
    get_auth_context,
    get_current_user,
    get_db_session,
    get_reaction_service,
)
from app.core.config import settings
from app.main import app
from app.schemas.message_reaction import ReactionGroup

pytestmark = pytest.mark.anyio


class _User:
    def __init__(self) -> None:
        self.id = uuid4()
        self.email = "kacper@example.com"
        self.is_app_admin = False
        self.is_active = True
        self.created_at = datetime.now(UTC)


_CTX = object()
"""The reader's context, carried to the service so a routine's run log admits them."""


class _Org:
    def __init__(self) -> None:
        self.id = uuid4()


@pytest.fixture
async def wired() -> AsyncGenerator[tuple[AsyncClient, AsyncMock, Any, Any]]:
    user, org = _User(), _Org()
    groups = [ReactionGroup(emoji="🎉", count=2, mine=True, people=["Anna", "You"])]
    service = AsyncMock(react=AsyncMock(return_value=groups), unreact=AsyncMock(return_value=[]))
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_active_organization] = lambda: org
    app.dependency_overrides[get_db_session] = lambda: AsyncMock()
    app.dependency_overrides[get_reaction_service] = lambda: service
    app.dependency_overrides[get_auth_context] = lambda: _CTX
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client, service, user, org
    app.dependency_overrides.clear()


async def test_an_emoji_in_the_path_reaches_the_service_as_itself(wired) -> None:
    client, service, user, org = wired
    conversation, message = uuid4(), uuid4()
    url = (
        f"{settings.API_V1_STR}/conversations/{conversation}/messages/{message}"
        f"/reactions/{quote('🎉')}"
    )

    added = await client.put(url)
    removed = await client.delete(url)

    assert added.status_code == 200
    assert added.json() == {
        "items": [{"emoji": "🎉", "count": 2, "mine": True, "people": ["Anna", "You"]}]
    }
    assert removed.json() == {"items": []}
    for call in (service.react, service.unreact):
        assert call.await_args.kwargs == {
            "conversation_id": conversation,
            "message_id": message,
            "user_id": user.id,
            "organization_id": org.id,
            "emoji": "🎉",
            "ctx": _CTX,
        }
