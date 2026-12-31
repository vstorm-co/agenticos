"""The route contract for GET /people/{user_id} (#3902).

The service is stubbed: under test is that the route asks for the caller's own
organization, answers a person it cannot show with a plain 404, and is out of
reach of organization keys. What the card holds is
`tests/integration/test_person_card.py`.
"""

from collections.abc import AsyncIterator
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient

from app.api import deps
from app.api.public_api import is_assistant_route, is_public_route
from app.api.routes.v1.people import router
from app.core.exceptions import NotFoundError
from app.main import app
from app.schemas.person import PersonCardProject, PersonCardRead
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
    service.read = AsyncMock()
    app.dependency_overrides[deps.get_auth_context] = lambda: CTX
    app.dependency_overrides[deps.get_person_card_service] = lambda: service
    yield service
    app.dependency_overrides.clear()


@pytest.fixture
async def client(service: MagicMock) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


async def test_a_card_is_read_for_the_callers_organization(
    client: AsyncClient, service: MagicMock
) -> None:
    bob, project = uuid4(), uuid4()
    service.read.return_value = PersonCardRead(
        user_id=bob,
        name="Bob Nowak",
        has_avatar=False,
        avatar_color=3,
        role="builder",
        job_title="Data engineer",
        time_zone="Europe/Warsaw",
        shared_projects=[PersonCardProject(id=project, name="Pipeline")],
        shared_projects_total=1,
    )

    response = await client.get(f"/api/v1/people/{bob}")

    assert response.status_code == 200
    assert response.json() == {
        "user_id": str(bob),
        "name": "Bob Nowak",
        "has_avatar": False,
        "avatar_color": 3,
        "role": "builder",
        "custom_role_name": None,
        "job_title": "Data engineer",
        "time_zone": "Europe/Warsaw",
        "shared_projects": [{"id": str(project), "name": "Pipeline"}],
        "shared_projects_total": 1,
    }
    service.read.assert_awaited_once_with(CTX, bob)


async def test_a_person_the_caller_cannot_see_is_not_found(
    client: AsyncClient, service: MagicMock
) -> None:
    stranger = uuid4()
    service.read.side_effect = NotFoundError(
        message="Person not found", details={"user_id": stranger}
    )

    response = await client.get(f"/api/v1/people/{stranger}")

    assert response.status_code == 404


async def test_a_malformed_id_is_refused_before_the_service(
    client: AsyncClient, service: MagicMock
) -> None:
    response = await client.get("/api/v1/people/not-a-uuid")

    assert response.status_code == 422
    service.read.assert_not_awaited()


@pytest.mark.security
def test_no_organization_key_reaches_the_route() -> None:
    """Keys are refused before they are looked up on a route outside the public API,
    so no integration can harvest the organization's job titles and time zones."""
    [route] = [route for route in router.routes if isinstance(route, APIRoute)]

    assert not is_public_route(route)
    assert not is_assistant_route(route)
