"""The owner route is mounted on the kinds that change hands, and only on those."""

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from httpx import AsyncClient

from app.api import deps
from app.core.exceptions import AuthorizationError
from app.core.permissions import AuthContext, OrgRoleName
from app.db.models.skill import Skill
from app.main import app
from app.services import ownership, sharing
from app.services.agent_trigger import AgentTriggerService
from app.services.authz import PrincipalService
from app.services.eval_suite import EvalSuiteService

pytestmark = [pytest.mark.anyio, pytest.mark.security]


@pytest.fixture
def owned_skill(
    mock_db_session: AsyncMock, monkeypatch: pytest.MonkeyPatch
) -> tuple[AuthContext, Skill]:
    ctx = AuthContext(user_id=uuid4(), organization_id=uuid4(), role=OrgRoleName.MEMBER)
    row = Skill(
        id=uuid4(),
        organization_id=ctx.organization_id,
        owner_user_id=ctx.user_id,
        name="refunds",
        description="How refunds work",
        content="",
        visibility="private",
    )
    mock_db_session.get.return_value = row
    mock_db_session.add = MagicMock()
    app.dependency_overrides[deps.get_auth_context] = lambda: ctx
    monkeypatch.setattr(ownership, "record_audit", AsyncMock())
    monkeypatch.setattr(ownership.NotificationService, "resource_owner_changed", AsyncMock())
    monkeypatch.setattr(ownership.resource_grant_repo, "revoke", AsyncMock(return_value=False))
    monkeypatch.setattr(ownership.resource_grant_repo, "upsert", AsyncMock())
    monkeypatch.setattr(
        sharing.resource_grant_repo, "list_for_resource", AsyncMock(return_value=[])
    )
    monkeypatch.setattr(sharing.member_repo, "get_emails_for_users", AsyncMock(return_value={}))
    monkeypatch.setattr(sharing.group_repo, "get_names", AsyncMock(return_value={}))
    return ctx, row


async def test_the_owner_hands_a_skill_over_and_is_told_the_new_state(
    client: AsyncClient,
    owned_skill: tuple[AuthContext, Skill],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx, row = owned_skill
    taker = uuid4()
    monkeypatch.setattr(
        PrincipalService,
        "for_member",
        AsyncMock(
            return_value=AuthContext(
                user_id=taker, organization_id=ctx.organization_id, role=OrgRoleName.BUILDER
            )
        ),
    )
    monkeypatch.setattr(ownership.member_repo, "get_active", AsyncMock(return_value=object()))

    response = await client.put(f"/api/v1/skills/{row.id}/owner", json={"user_id": str(taker)})

    assert response.status_code == 200, response.text
    assert response.json() == {
        "resource_type": "skill",
        "resource_id": str(row.id),
        "owner_user_id": str(taker),
        "previous_owner_user_id": str(ctx.user_id),
        "kept_previous_owner": True,
    }
    assert row.owner_user_id == taker


async def test_a_recipient_who_is_no_member_is_refused_on_the_field(
    client: AsyncClient,
    owned_skill: tuple[AuthContext, Skill],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx, row = owned_skill
    monkeypatch.setattr(PrincipalService, "for_member", AsyncMock(return_value=None))

    response = await client.put(f"/api/v1/skills/{row.id}/owner", json={"user_id": str(uuid4())})

    assert response.status_code == 400
    assert response.json()["error"]["details"]["fields"][0]["field"] == "user_id"
    assert row.owner_user_id == ctx.user_id


_OWNER_PATHS = {path for path in app.openapi()["paths"] if path.endswith("/{resource_id}/owner")}


@pytest.mark.parametrize("prefix", ["agents", "workflows", "kb", "skills", "datasets"])
async def test_the_route_exists_for_every_kind_that_changes_hands(prefix: str) -> None:
    assert f"/api/v1/{prefix}/{{resource_id}}/owner" in _OWNER_PATHS


@pytest.mark.parametrize(
    "prefix", ["secrets", "tables", "context", "mcp-connections", "projects", "event-sources"]
)
async def test_no_route_for_a_kind_that_does_not(prefix: str) -> None:
    assert f"/api/v1/{prefix}/{{resource_id}}/owner" not in _OWNER_PATHS


@pytest.mark.parametrize(
    ("path", "service"),
    [
        ("/api/v1/agents/{agent}/triggers/{row}/owner", AgentTriggerService),
        ("/api/v1/agents/{agent}/eval-suites/{row}/owner", EvalSuiteService),
    ],
)
async def test_a_routine_or_suite_transfer_answers_the_services_refusal(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    path: str,
    service: type[AgentTriggerService] | type[EvalSuiteService],
) -> None:
    ctx = AuthContext(user_id=uuid4(), organization_id=uuid4(), role=OrgRoleName.BUILDER)
    app.dependency_overrides[deps.get_auth_context] = lambda: ctx
    taker = uuid4()
    refuse = AsyncMock(side_effect=AuthorizationError(message="No", details={}))
    monkeypatch.setattr(service, "transfer_owner", refuse)
    agent, row = uuid4(), uuid4()

    response = await client.put(path.format(agent=agent, row=row), json={"user_id": str(taker)})

    assert response.status_code == 403
    refuse.assert_awaited_once_with(ctx, agent, row, to_user_id=taker)
