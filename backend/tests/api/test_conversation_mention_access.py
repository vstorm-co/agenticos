"""`POST /conversations/mention-access`: who the composer is about to mention (#3746).

The route's job is to ask as the signed-in member, in their organization, and
to refuse a request that names nobody or more people than a message can.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.api import deps
from app.core.config import settings
from app.main import app
from app.schemas.mention import MentionAccess
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution

pytestmark = pytest.mark.anyio

URL = f"{settings.API_V1_STR}/conversations/mention-access"


@asynccontextmanager
async def _client(
    *, service: MagicMock, user_id: UUID, organization_id: UUID
) -> AsyncIterator[AsyncClient]:
    app.dependency_overrides[deps.get_current_user] = lambda: MagicMock(
        id=user_id, is_app_admin=False
    )
    app.dependency_overrides[deps.get_active_organization] = lambda: MagicMock(id=organization_id)
    app.dependency_overrides[deps.get_auth_context] = lambda: Principal(
        user_id=user_id,
        organization_id=organization_id,
        active_member_role="member",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    app.dependency_overrides[deps.get_conversation_mention_service] = lambda: service
    app.dependency_overrides[deps.get_db_session] = lambda: MagicMock()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client
    finally:
        app.dependency_overrides.clear()


async def test_access_is_asked_as_the_member_in_their_organization() -> None:
    user_id, organization_id, chat, tom = uuid4(), uuid4(), uuid4(), uuid4()
    service = MagicMock(
        access=AsyncMock(return_value=[MentionAccess(user_id=tom, can_open=False, can_share=True)])
    )

    async with _client(service=service, user_id=user_id, organization_id=organization_id) as client:
        response = await client.post(
            URL, json={"conversation_id": str(chat), "user_ids": [str(tom)]}
        )

    assert response.status_code == 200
    assert response.json() == {
        "items": [{"user_id": str(tom), "can_open": False, "can_share": True}]
    }
    assert service.access.await_args.kwargs == {
        "user_id": user_id,
        "organization_id": organization_id,
        "conversation_id": chat,
        "project_id": None,
        "people": [tom],
    }


@pytest.mark.parametrize("count", [0, 11])
async def test_nobody_or_more_than_a_message_names_is_refused(count: int) -> None:
    service = MagicMock(access=AsyncMock())

    async with _client(service=service, user_id=uuid4(), organization_id=uuid4()) as client:
        response = await client.post(URL, json={"user_ids": [str(uuid4()) for _ in range(count)]})

    assert response.status_code == 422
    service.access.assert_not_awaited()
