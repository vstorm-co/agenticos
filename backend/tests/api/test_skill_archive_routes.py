"""The skill archive routes reach the service with the caller and answer in the skill's shape."""

from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from httpx import AsyncClient

from app.api import deps
from app.core.permissions import AuthContext
from app.main import app
from app.schemas.resource_usage import AgentUsage
from app.schemas.skill import SkillArchiveImpact, SkillList, SkillRead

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
        list_readable=AsyncMock(
            return_value=SkillList(items=[], total=0, categories=[], suggested_categories=[])
        ),
        read=AsyncMock(),
    )
    app.dependency_overrides[deps.get_skill_service] = lambda: fake
    return fake


async def test_the_impact_names_agents_and_the_work_it_cancels(
    client: AsyncClient, ctx: AuthContext, service: SimpleNamespace
) -> None:
    skill_id = uuid4()
    service.archive_impact.return_value = SkillArchiveImpact(
        agents=[AgentUsage(id=uuid4(), name="Clerk", slug="clerk")],
        hidden_agents=1,
        sessions_cancelled=1,
        checks_cancelled=2,
    )

    response = await client.get(f"/api/v1/skills/{skill_id}/archive-impact")

    assert response.status_code == 200
    body = response.json()
    assert (body["hidden_agents"], body["sessions_cancelled"], body["checks_cancelled"]) == (
        1,
        1,
        2,
    )
    service.archive_impact.assert_awaited_once_with(ctx, skill_id)


@pytest.mark.parametrize("action", ["archive", "unarchive"])
async def test_archive_and_restore_answer_with_the_skill(
    client: AsyncClient, ctx: AuthContext, service: SimpleNamespace, action: str
) -> None:
    skill_id = uuid4()
    service.read.return_value = SkillRead(
        id=skill_id, name="refunds", description="Refunds", content="x", version=1, visibility="org"
    )

    response = await client.post(f"/api/v1/skills/{skill_id}/{action}")

    assert response.status_code == 200
    getattr(service, action).assert_awaited_once_with(ctx, skill_id)
    service.read.assert_awaited_once_with(ctx, "row")


@pytest.mark.parametrize(("query", "expected"), [("", False), ("?archived=true", True)])
async def test_the_listing_shows_archived_skills_only_when_asked(
    client: AsyncClient, ctx: AuthContext, service: SimpleNamespace, query: str, expected: bool
) -> None:
    response = await client.get(f"/api/v1/skills{query}")

    assert response.status_code == 200
    assert service.list_readable.await_args.kwargs["archived"] is expected


async def test_the_listing_narrows_to_the_skills_a_review_names(
    client: AsyncClient, ctx: AuthContext, service: SimpleNamespace
) -> None:
    named, other = uuid4(), uuid4()

    response = await client.get(f"/api/v1/skills?id={named}&id={other}&archived=true")
    unnamed = await client.get("/api/v1/skills")

    assert response.status_code == 200
    assert service.list_readable.await_args_list[0].kwargs["ids"] == [named, other]
    assert unnamed.status_code == 200
    assert service.list_readable.await_args.kwargs["ids"] is None
