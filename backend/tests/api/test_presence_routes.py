"""The route contract for GET /presence (#3902).

The service is stubbed: under test is that the route asks for the caller's own
organization, is out of reach of organization keys, and bounds what can be asked.
Who counts as a member is `tests/test_presence_service.py`.
"""

from collections.abc import AsyncIterator
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient

from app.api import deps
from app.api.public_api import is_assistant_route, is_public_route
from app.api.routes.v1.presence import router
from app.main import app
from app.schemas.presence import MAX_PEOPLE, PersonPresence
from app.services.authz.types import Credential, Execution, Principal

pytestmark = pytest.mark.anyio

CTX = Principal(
    organization_id=uuid4(),
    user_id=uuid4(),
    active_member_role="member",
    account_is_app_admin=False,
    execution=Execution.REQUEST,
    credential=Credential.SESSION,
    impersonator_id=None,
    key_scopes=None,
    deployment_admin_granted=False,
)


@pytest.fixture
async def service() -> AsyncIterator[MagicMock]:
    service = MagicMock()
    service.read = AsyncMock(return_value=[])
    app.dependency_overrides[deps.get_auth_context] = lambda: CTX
    app.dependency_overrides[deps.get_presence_service] = lambda: service
    yield service
    app.dependency_overrides.clear()


@pytest.fixture
async def client(service: MagicMock) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


async def test_presence_is_read_for_the_callers_organization(
    client: AsyncClient, service: MagicMock
) -> None:
    anna, kacper = uuid4(), uuid4()
    service.read.return_value = [
        PersonPresence(user_id=anna, state="available"),
        PersonPresence(user_id=kacper, state="offline"),
    ]

    response = await client.get(
        "/api/v1/presence", params=[("user_ids", str(anna)), ("user_ids", str(kacper))]
    )

    assert response.status_code == 200
    assert response.json() == {
        "items": [
            {"user_id": str(anna), "state": "available", "until": None, "text": None},
            {"user_id": str(kacper), "state": "offline", "until": None, "text": None},
        ]
    }
    service.read.assert_awaited_once_with(CTX.organization_id, [anna, kacper])


@pytest.mark.security
def test_no_organization_key_reaches_the_route() -> None:
    """Keys are refused before they are looked up on a route outside the public API,
    so no integration can poll who is online."""
    [route] = [route for route in router.routes if isinstance(route, APIRoute)]

    assert not is_public_route(route)
    assert not is_assistant_route(route)


@pytest.mark.parametrize("count", [0, MAX_PEOPLE + 1])
async def test_asking_about_nobody_or_too_many_people_is_refused(
    client: AsyncClient, service: MagicMock, count: int
) -> None:
    params = [("user_ids", str(uuid4())) for _ in range(count)]

    response = await client.get("/api/v1/presence", params=params)

    assert response.status_code == 422
    service.read.assert_not_awaited()
