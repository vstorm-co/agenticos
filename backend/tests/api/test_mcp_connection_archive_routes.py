"""The MCP archive routes reach the service with the caller and answer in the connection's shape."""

from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from httpx import AsyncClient

from app.api import deps
from app.core.permissions import AuthContext, Perm
from app.db.models.mcp_connection import McpConnection
from app.db.models.user import User
from app.main import app
from app.schemas.mcp_connection import McpConnectionArchiveImpact
from app.schemas.resource_usage import AgentUsage

pytestmark = pytest.mark.anyio


def _row(**fields: object) -> McpConnection:
    now = datetime.now(UTC)
    return McpConnection(
        **(
            {
                "id": uuid4(),
                "name": "wiki",
                "url": "https://mcp.example.com/mcp",
                "is_enabled": True,
                "auth_type": "bearer",
                "mcp_apps": False,
                "mcp_app_domains": [],
                "include_instructions": False,
                "trust_read_only_hints": False,
                "is_default": False,
                "secret_key_version": 1,
                "created_at": now,
                "updated_at": now,
            }
            | fields
        )
    )


@pytest.fixture
def ctx() -> AuthContext:
    caller = AuthContext(user_id=uuid4(), organization_id=uuid4(), role="owner")
    app.dependency_overrides[deps.get_auth_context] = lambda: caller
    return caller


@pytest.fixture
def user(ctx: AuthContext) -> User:
    member = User(id=ctx.user_id, email="member@example.com", hashed_password="x", is_active=True)
    app.dependency_overrides[deps.get_current_user] = lambda: member
    return member


@pytest.fixture
def service() -> SimpleNamespace:
    fake = SimpleNamespace(
        archive_for_org=AsyncMock(),
        unarchive_for_org=AsyncMock(),
        archive_impact_for_org=AsyncMock(),
        archive=AsyncMock(),
        unarchive=AsyncMock(),
        archive_impact=AsyncMock(),
        list_for_org=AsyncMock(return_value=([], 0)),
        list_for_user=AsyncMock(return_value=([], 0)),
        used_by=AsyncMock(return_value={}),
    )
    app.dependency_overrides[deps.get_mcp_connection_service] = lambda: fake
    return fake


async def test_the_organization_impact_names_agents_routines_and_watches(
    client: AsyncClient, ctx: AuthContext, service: SimpleNamespace
) -> None:
    connection_id = uuid4()
    service.archive_impact_for_org.return_value = McpConnectionArchiveImpact(
        agents=[AgentUsage(id=uuid4(), name="Clerk", slug="clerk")],
        hidden_agents=1,
        routines=2,
        watches=3,
        workflows=4,
    )

    response = await client.get(f"/api/v1/mcp-connections/{connection_id}/archive-impact")

    assert response.status_code == 200
    body = response.json()
    assert (body["hidden_agents"], body["routines"], body["watches"], body["workflows"]) == (
        1,
        2,
        3,
        4,
    )
    service.archive_impact_for_org.assert_awaited_once_with(ctx, connection_id=connection_id)


async def test_archiving_an_organization_server_answers_with_it(
    client: AsyncClient, ctx: AuthContext, service: SimpleNamespace
) -> None:
    row = _row(archived_at=datetime.now(UTC))
    service.archive_for_org.return_value = row

    response = await client.post(f"/api/v1/mcp-connections/{row.id}/archive")

    assert response.status_code == 200
    assert response.json()["archived_at"] is not None
    service.archive_for_org.assert_awaited_once_with(ctx, connection_id=row.id)


@pytest.mark.parametrize("needs_reconnect", [False, True])
async def test_restoring_says_whether_the_server_must_be_connected_again(
    client: AsyncClient, ctx: AuthContext, service: SimpleNamespace, needs_reconnect: bool
) -> None:
    row = _row()
    service.unarchive_for_org.return_value = (row, needs_reconnect)

    response = await client.post(f"/api/v1/mcp-connections/{row.id}/unarchive")

    assert response.status_code == 200
    assert response.json()["needs_reconnect"] is needs_reconnect
    assert response.json()["archived_at"] is None


@pytest.mark.parametrize(("query", "expected"), [("", False), ("?include_archived=true", True)])
async def test_the_organization_listing_includes_archived_servers_only_when_asked(
    client: AsyncClient, ctx: AuthContext, service: SimpleNamespace, query: str, expected: bool
) -> None:
    response = await client.get(f"/api/v1/mcp-connections{query}")

    assert response.status_code == 200
    service.list_for_org.assert_awaited_once_with(ctx, include_archived=expected)


async def test_a_member_archives_impacts_and_restores_their_own_connection(
    client: AsyncClient, user: User, service: SimpleNamespace
) -> None:
    row = _row(scope="user", user_id=user.id)
    service.archive_impact.return_value = McpConnectionArchiveImpact(
        agents=[], hidden_agents=0, routines=0, watches=1, workflows=0
    )
    service.archive.return_value = row
    service.unarchive.return_value = (row, True)

    impact = await client.get(f"/api/v1/me/mcp-connections/{row.id}/archive-impact")
    archived = await client.post(f"/api/v1/me/mcp-connections/{row.id}/archive")
    restored = await client.post(f"/api/v1/me/mcp-connections/{row.id}/unarchive")
    listed = await client.get("/api/v1/me/mcp-connections?include_archived=true")

    assert impact.json()["watches"] == 1
    assert archived.status_code == 200
    assert restored.json()["needs_reconnect"] is True
    assert listed.status_code == 200
    service.archive.assert_awaited_once_with(user_id=user.id, connection_id=row.id)
    service.list_for_user.assert_awaited_once_with(user_id=user.id, include_archived=True)


@pytest.mark.parametrize(
    "scopes",
    [frozenset({Perm.AGENTS_RUN}), frozenset({Perm.AGENTS_RUN, Perm.AGENTS_VIEW})],
    ids=["runs-only", "runs-and-view"],
)
async def test_a_key_without_personal_consent_cannot_archive_a_members_connection(
    client: AsyncClient,
    ctx: AuthContext,
    user: User,
    service: SimpleNamespace,
    scopes: frozenset[Perm],
) -> None:
    key = replace(ctx, api_key_id=uuid4(), key_scopes=scopes)
    app.dependency_overrides[deps.get_auth_context] = lambda: key

    response = await client.post(f"/api/v1/me/mcp-connections/{uuid4()}/archive")

    assert response.status_code == 403
    service.archive.assert_not_awaited()


@pytest.mark.parametrize(
    "fields",
    [
        {"key_scopes": frozenset({Perm.AGENTS_RUN, Perm.PERSONAL_CONSENT})},
        {
            "key_scopes": frozenset({Perm.AGENTS_RUN}),
            "key_internal": True,
            "source_conversation_id": uuid4(),
        },
    ],
    ids=["own-key-for-consent", "own-private-chat"],
)
async def test_the_person_through_a_consenting_key_or_their_private_chat_archives_it(
    client: AsyncClient,
    ctx: AuthContext,
    user: User,
    service: SimpleNamespace,
    fields: dict[str, object],
) -> None:
    key = replace(ctx, api_key_id=uuid4(), **fields)
    app.dependency_overrides[deps.get_auth_context] = lambda: key
    row = _row(archived_at=datetime.now(UTC))
    service.archive.return_value = row

    response = await client.post(f"/api/v1/me/mcp-connections/{row.id}/archive")

    assert response.status_code == 200
    service.archive.assert_awaited_once_with(user_id=user.id, connection_id=row.id)
