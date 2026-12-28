"""The archive routes reach the service with the caller and answer in the base's own shape."""

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from httpx import AsyncClient

from app.api import deps
from app.core.permissions import AuthContext
from app.main import app
from app.schemas.knowledge_base import (
    KnowledgeBaseArchiveImpact,
    KnowledgeBaseDetailRead,
    KnowledgeBaseList,
)
from app.schemas.resource_usage import AgentUsage
from app.services.ingestion_config import deployment_defaults

pytestmark = pytest.mark.anyio


@pytest.fixture
def ctx() -> AuthContext:
    caller = AuthContext(user_id=uuid4(), organization_id=uuid4(), role="owner")
    app.dependency_overrides[deps.get_auth_context] = lambda: caller
    return caller


@pytest.fixture
def service() -> SimpleNamespace:
    fake = SimpleNamespace(
        archive=AsyncMock(return_value="row"),
        unarchive=AsyncMock(return_value="row"),
        archive_impact=AsyncMock(),
        list_readable=AsyncMock(return_value=KnowledgeBaseList(items=[], total=0)),
        describe=AsyncMock(),
    )
    app.dependency_overrides[deps.get_knowledge_base_service] = lambda: fake
    return fake


async def test_the_impact_names_agents_and_counts_the_rest(
    client: AsyncClient, ctx: AuthContext, service: SimpleNamespace
) -> None:
    kb_id = uuid4()
    agent = AgentUsage(id=uuid4(), name="Support", slug="support")
    service.archive_impact.return_value = KnowledgeBaseArchiveImpact(
        agents=[agent], hidden_agents=2
    )

    response = await client.get(f"/api/v1/kb/{kb_id}/archive-impact")

    assert response.status_code == 200
    assert response.json()["hidden_agents"] == 2
    assert response.json()["agents"][0]["name"] == "Support"
    service.archive_impact.assert_awaited_once_with(kb_id, ctx=ctx)


@pytest.mark.parametrize("action", ["archive", "unarchive"])
async def test_archive_and_restore_answer_with_the_described_base(
    client: AsyncClient, ctx: AuthContext, service: SimpleNamespace, action: str
) -> None:
    kb_id = uuid4()
    archived_at = datetime(2026, 12, 1, tzinfo=UTC) if action == "archive" else None
    service.describe.return_value = KnowledgeBaseDetailRead(
        id=kb_id,
        name="Handbook",
        scope="org",
        collection_name="handbook",
        ingestion_config=deployment_defaults(),
        embedding_model="text-embedding-3-small",
        embedding_dim=1536,
        embedding_provider="openrouter",
        archived_at=archived_at,
        can_edit=True,
        created_at=datetime(2026, 11, 1, tzinfo=UTC),
    )

    response = await client.post(f"/api/v1/kb/{kb_id}/{action}")

    assert response.status_code == 200
    assert (response.json()["archived_at"] is None) is (archived_at is None)
    getattr(service, action).assert_awaited_once_with(kb_id, ctx=ctx)
    service.describe.assert_awaited_once_with("row", ctx=ctx)


@pytest.mark.parametrize(("query", "expected"), [("", False), ("?include_archived=true", True)])
async def test_the_listing_leaves_archived_bases_out_unless_asked(
    client: AsyncClient, ctx: AuthContext, service: SimpleNamespace, query: str, expected: bool
) -> None:
    response = await client.get(f"/api/v1/kb{query}")

    assert response.status_code == 200
    service.list_readable.assert_awaited_once_with(
        ctx, shared_with_me=False, group_id=None, include_archived=expected
    )
