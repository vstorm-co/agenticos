"""`GET /agents/presence` and `PUT /agents/{id}/pin`: the chat sidebar's Agents.

What presence holds is the service's (`tests/test_agent_presence.py`); what is
left is the routes - the gate, the shape, the pin body, and that `/presence`
is not read as an agent id.
"""

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.api import deps
from app.core.config import settings
from app.core.permissions import OrgRoleName
from app.main import app
from app.schemas.agent_presence import AgentPresence, AgentPresenceList, PresenceRun
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution

pytestmark = pytest.mark.anyio

AGENT = uuid.uuid4()


def _context(role: str) -> Principal:
    return Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role=role,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


@pytest.fixture
def service() -> Iterator[MagicMock]:
    presence = MagicMock()
    presence.for_person = AsyncMock(
        return_value=AgentPresenceList(
            items=[
                AgentPresence(
                    agent_id=AGENT,
                    name="AgenticOS",
                    slug="agenticos",
                    has_avatar=False,
                    pinned=True,
                    state="working",
                    runs=[
                        PresenceRun(
                            run_id=uuid.uuid4(),
                            state="working",
                            step="search_knowledge",
                            started_at=datetime(2026, 12, 7, tzinfo=UTC),
                            place="chat",
                            place_label="Weekly report",
                        )
                    ],
                )
            ],
            total=1,
        )
    )
    presence.set_pin = AsyncMock()
    app.dependency_overrides[deps.get_auth_context] = lambda: _context(OrgRoleName.MEMBER)
    app.dependency_overrides[deps.get_agent_presence_service] = lambda: presence
    yield presence
    app.dependency_overrides.clear()


async def test_presence_lists_the_callers_agents(service: MagicMock) -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get(f"{settings.API_V1_STR}/agents/presence")

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    item = body["items"][0]
    assert (item["agent_id"], item["state"], item["pinned"]) == (str(AGENT), "working", True)
    assert item["runs"][0]["step"] == "search_knowledge"
    assert item["runs"][0]["place_label"] == "Weekly report"


async def test_a_pin_is_set_for_the_caller(service: MagicMock) -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.put(
            f"{settings.API_V1_STR}/agents/{AGENT}/pin", json={"pinned": False}
        )

    assert response.status_code == 204
    _ctx, agent_id = service.set_pin.await_args.args
    assert agent_id == AGENT
    assert service.set_pin.await_args.kwargs == {"pinned": False}


async def test_presence_requires_agents_view_but_pinning_uses_resource_access(
    service: MagicMock,
) -> None:
    app.dependency_overrides[deps.get_auth_context] = lambda: _context("nobody")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        listed = await client.get(f"{settings.API_V1_STR}/agents/presence")
        pinned = await client.put(
            f"{settings.API_V1_STR}/agents/{AGENT}/pin", json={"pinned": True}
        )

    assert (listed.status_code, pinned.status_code) == (403, 204)
    service.for_person.assert_not_awaited()
    ctx, agent_id = service.set_pin.await_args.args
    assert ctx.active_member_role == "nobody"
    assert agent_id == AGENT
    assert service.set_pin.await_args.kwargs == {"pinned": True}
