"""Where a routine may post in Teams, asked for by the person setting it up (#1985, #3854)."""

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.api import deps
from app.core.config import settings
from app.core.permissions import OrgRoleName
from app.main import app
from app.services.authz.types import Credential, Execution, Principal

pytestmark = pytest.mark.anyio


async def _get(
    query: str, *, role: str = OrgRoleName.MEMBER
) -> tuple[int, dict, AsyncMock, Principal]:
    ctx = Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role=role,
        credential=Credential.SESSION,
        execution=Execution.REQUEST,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        account_is_app_admin=False,
    )
    service = AsyncMock()
    service.teams_conversations.return_value = [
        SimpleNamespace(
            id=uuid.uuid4(),
            bot_id=uuid.uuid4(),
            name=None,
            conversation_type="groupChat",
            last_activity_at=datetime.now(UTC),
        )
    ]
    app.dependency_overrides[deps.get_org_channel_bot_service] = lambda: service
    app.dependency_overrides[deps.get_auth_context] = lambda: ctx
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http:
            answer = await http.get(f"{settings.API_V1_STR}/channels/teams-conversations{query}")
    finally:
        app.dependency_overrides.clear()
    return answer.status_code, answer.json(), service, ctx


@pytest.mark.security
async def test_the_list_is_the_callers_own_for_the_agent_named() -> None:
    agent_id = uuid.uuid4()
    status, body, service, ctx = await _get(f"?agent_id={agent_id}")

    assert status == 200
    assert body["items"][0]["conversation_type"] == "groupChat"
    assert service.teams_conversations.await_args.kwargs == {
        "user_id": ctx.user_id,
        "agent_id": agent_id,
    }


async def test_without_an_agent_every_bot_is_listed() -> None:
    _status, _body, service, _ctx = await _get("")

    assert service.teams_conversations.await_args.kwargs["agent_id"] is None
