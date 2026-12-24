"""The route contract for GET, PUT and DELETE /me/status (#3902).

The service is stubbed: under test is that each verb acts on the caller in
their active organization and nobody else, that the bounds refuse a bad status
before the service sees it, and that clearing answers 204 whether or not there
was a status. The table itself is tests/integration/test_user_status.py.
"""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.api import deps
from app.main import app
from app.schemas.presence import PersonPresence, StatusUpdate

pytestmark = pytest.mark.anyio

USER_ID = uuid4()
ORG_ID = uuid4()


@pytest.fixture
async def service() -> AsyncIterator[MagicMock]:
    service = MagicMock()
    service.clear_status = AsyncMock(return_value=None)
    app.dependency_overrides[deps.get_current_user] = lambda: MagicMock(id=USER_ID)
    app.dependency_overrides[deps.get_active_organization] = lambda: MagicMock(id=ORG_ID)
    app.dependency_overrides[deps.get_presence_service] = lambda: service
    yield service
    app.dependency_overrides.clear()


@pytest.fixture
async def client(service: MagicMock) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


async def test_only_the_callers_status_is_read(client: AsyncClient, service: MagicMock) -> None:
    service.read = AsyncMock(return_value=[PersonPresence(user_id=USER_ID, state="available")])

    response = await client.get("/api/v1/me/status", params={"user_ids": str(uuid4())})

    assert response.status_code == 200
    assert response.json() == {
        "items": [{"user_id": str(USER_ID), "state": "available", "text": None, "until": None}]
    }
    service.read.assert_awaited_once_with(ORG_ID, [USER_ID])


async def test_a_status_is_set_for_the_caller_in_their_organization(
    client: AsyncClient, service: MagicMock
) -> None:
    until = datetime.now(UTC) + timedelta(hours=2)
    service.set_status = AsyncMock(
        return_value=PersonPresence(user_id=USER_ID, state="focus", until=until, text="Report")
    )

    response = await client.put(
        "/api/v1/me/status",
        json={"state": "focus", "until": until.isoformat(), "text": "Report"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "user_id": str(USER_ID),
        "state": "focus",
        "until": until.isoformat(),
        "text": "Report",
    }
    service.set_status.assert_awaited_once_with(
        ORG_ID, USER_ID, StatusUpdate(state="focus", until=until, text="Report")
    )


async def test_a_status_past_its_bound_is_refused_naming_until(
    client: AsyncClient, service: MagicMock
) -> None:
    service.set_status = AsyncMock()
    until = datetime.now(UTC) + timedelta(hours=25)

    response = await client.put(
        "/api/v1/me/status", json={"state": "focus", "until": until.isoformat()}
    )

    assert response.status_code == 422
    assert [problem["field"] for problem in response.json()["error"]["details"]["fields"]] == [
        "until"
    ]
    service.set_status.assert_not_awaited()


async def test_clearing_a_status_answers_no_content(
    client: AsyncClient, service: MagicMock
) -> None:
    response = await client.delete("/api/v1/me/status")

    assert response.status_code == 204
    service.clear_status.assert_awaited_once_with(ORG_ID, USER_ID)
