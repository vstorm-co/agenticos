"""The GitHub App Connect action returns a usable connection to the console."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from httpx import AsyncClient

from app.api import deps
from app.core.config import settings
from app.core.permissions import OrgRoleName
from app.db.models.mcp_connection import McpConnection
from app.main import app
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.mcp_connection import McpConnectionService

pytestmark = pytest.mark.anyio


async def test_connect_returns_github_app_authorization_state(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    context = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role=OrgRoleName.OWNER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    now = datetime.now(UTC)
    connection = McpConnection(
        id=uuid4(),
        name="GitHub (App)",
        url="https://api.github.com",
        scope="org",
        visibility="org",
        purpose="portal",
        portal_key="github_app",
        portal_account_id="42",
        auth_type="none",
        is_enabled=True,
        include_instructions=False,
        mcp_apps=False,
        mcp_app_domains=[],
        is_default=False,
        trust_read_only_hints=False,
        created_at=now,
        updated_at=now,
    )
    connect = AsyncMock(return_value=connection)
    monkeypatch.setitem(app.dependency_overrides, deps.get_auth_context, lambda: context)
    monkeypatch.setattr(McpConnectionService, "connect_github_app", connect)

    response = await client.post(
        f"{settings.API_V1_STR}/mcp-connections/portals/github-app",
        json={"installation_id": "42"},
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["id"] == str(connection.id)
    assert payload["authorized"] is True
    assert payload["has_auth_token"] is False
    assert payload["oauth_authorized"] is False
    assert payload["mcp_apps"] is False
    assert payload["mcp_app_domains"] == []
    connect.assert_awaited_once_with(context, installation_id="42")
