"""An agent's archived MCP connections reach any reader of the agent, not only `mcp:manage`."""

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from httpx import AsyncClient

from app.api import deps
from app.core.exceptions import NotFoundError
from app.core.permissions import AuthContext, OrgRoleName
from app.main import app
from app.schemas.agent import ArchivedConnectionRef

pytestmark = pytest.mark.anyio


@pytest.fixture
def ctx() -> AuthContext:
    caller = AuthContext(user_id=uuid4(), organization_id=uuid4(), role=OrgRoleName.MEMBER)
    app.dependency_overrides[deps.get_auth_context] = lambda: caller
    return caller


@pytest.fixture
def service() -> SimpleNamespace:
    fake = SimpleNamespace(archived_connections=AsyncMock(return_value=[]))
    app.dependency_overrides[deps.get_agent_registry_service] = lambda: fake
    return fake


async def test_a_member_without_mcp_manage_reads_the_agents_archived_connections(
    client: AsyncClient, ctx: AuthContext, service: SimpleNamespace
) -> None:
    agent_id = uuid4()
    wiki = ArchivedConnectionRef(id=uuid4(), name="wiki", archived_at=datetime.now(UTC))
    service.archived_connections.return_value = [wiki]

    response = await client.get(f"/api/v1/agents/{agent_id}/archived-connections")

    assert response.status_code == 200
    assert [(row["id"], row["name"]) for row in response.json()] == [(str(wiki.id), "wiki")]
    service.archived_connections.assert_awaited_once_with(ctx, agent_id)


async def test_an_agent_the_caller_may_not_read_is_not_found(
    client: AsyncClient, ctx: AuthContext, service: SimpleNamespace
) -> None:
    service.archived_connections.side_effect = NotFoundError(message="Agent not found")

    response = await client.get(f"/api/v1/agents/{uuid4()}/archived-connections")

    assert response.status_code == 404
