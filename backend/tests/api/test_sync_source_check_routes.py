"""`POST /kb/{kb_id}/sync-sources/check` and `POST /org/integrations/check`.

What the routes own is asserted here: who may ask. What a check does is the
service's (`tests/test_sync_source_check.py`), which is mocked.
"""

import uuid
from collections.abc import Iterator
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.api import deps
from app.core.config import settings
from app.core.exceptions import AuthorizationError
from app.core.permissions import OrgRoleName
from app.main import app
from app.services.authz.types import Credential, Execution, Principal
from app.services.rag.connectors import ConnectionCheck

pytestmark = pytest.mark.anyio

_KB_ID = uuid.uuid4()
_BODY = {
    "connector_type": "sharepoint",
    "config": {"site_url": "https://contoso.sharepoint.com/sites/Wiki"},
    "secret_id": str(uuid.uuid4()),
}


class _Fakes:
    def __init__(self) -> None:
        self.kb_service = MagicMock()
        self.kb_service.get_for_write = AsyncMock(return_value=MagicMock())
        self.sources = MagicMock()
        self.sources.check_connection = AsyncMock(
            return_value=ConnectionCheck(ok=False, findings=["The library has no folder 'X'."])
        )
        self.role = OrgRoleName.OWNER


@pytest.fixture
def fakes() -> _Fakes:
    return _Fakes()


@pytest.fixture
def client(mock_db_session: Any, mock_redis: MagicMock, fakes: _Fakes) -> Iterator[Any]:
    user = MagicMock()
    user.id = uuid.uuid4()
    app.dependency_overrides[deps.get_db_session] = lambda: mock_db_session
    app.dependency_overrides[deps.get_redis] = lambda: mock_redis
    app.dependency_overrides[deps.get_current_user] = lambda: user
    app.dependency_overrides[deps.get_auth_context] = lambda: Principal(
        user_id=user.id,
        organization_id=uuid.uuid4(),
        active_member_role=fakes.role,
        credential=Credential.SESSION,
        execution=Execution.REQUEST,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        account_is_app_admin=False,
    )
    app.dependency_overrides[deps.get_knowledge_base_service] = lambda: fakes.kb_service
    app.dependency_overrides[deps.get_sync_source_service] = lambda: fakes.sources
    yield AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    app.dependency_overrides.clear()


async def test_the_kb_route_answers_the_findings_of_a_base_the_caller_may_write(
    client: AsyncClient, fakes: _Fakes
) -> None:
    async with client:
        response = await client.post(
            f"{settings.API_V1_STR}/kb/{_KB_ID}/sync-sources/check", json=_BODY
        )

    assert response.status_code == 200
    assert response.json() == {"ok": False, "findings": ["The library has no folder 'X'."]}
    fakes.sources.check_connection.assert_awaited_once()


async def test_the_kb_route_refuses_a_caller_who_cannot_write_the_base(
    client: AsyncClient, fakes: _Fakes
) -> None:
    fakes.kb_service.get_for_write = AsyncMock(
        side_effect=AuthorizationError(message="No write access")
    )

    async with client:
        response = await client.post(
            f"{settings.API_V1_STR}/kb/{_KB_ID}/sync-sources/check", json=_BODY
        )

    assert response.status_code == 403
    fakes.sources.check_connection.assert_not_awaited()


async def test_the_org_route_checks_for_a_caller_who_manages_connections(
    client: AsyncClient, fakes: _Fakes
) -> None:
    async with client:
        response = await client.post(f"{settings.API_V1_STR}/org/integrations/check", json=_BODY)

    assert response.status_code == 200
    assert response.json()["ok"] is False


async def test_the_org_route_refuses_a_caller_without_manage_connections(
    client: AsyncClient, fakes: _Fakes
) -> None:
    fakes.role = OrgRoleName.VIEWER

    async with client:
        response = await client.post(f"{settings.API_V1_STR}/org/integrations/check", json=_BODY)

    assert response.status_code == 403
    fakes.sources.check_connection.assert_not_awaited()
