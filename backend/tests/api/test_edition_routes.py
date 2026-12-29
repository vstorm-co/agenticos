"""The routes that group files as editions of one document, over the wire (#4304).

What is decided, and by whom it may be, is `tests/integration/test_document_groups.py`'s.
"""

import uuid
from unittest.mock import AsyncMock

import pytest
from httpx import AsyncClient

from app.api import deps
from app.core.config import settings
from app.core.exceptions import AuthorizationError, ConflictError
from app.core.permissions import OrgRoleName
from app.main import app
from app.schemas.document_group import EditionOverview, GroupingPreview, GroupingTotals
from app.services.authz.types import Principal, Execution, Credential

pytestmark = pytest.mark.anyio

_PATH = f"{settings.API_V1_STR}/kb/{uuid.uuid4()}/editions"
_EMPTY = EditionOverview(groups=[], groups_total=0, patterns=[], waiting=[], waiting_total=0)


@pytest.fixture(autouse=True)
def service() -> AsyncMock:
    mocked = AsyncMock()
    app.dependency_overrides[deps.get_document_group_service] = lambda: mocked
    app.dependency_overrides[deps.get_auth_context] = lambda: Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role=OrgRoleName.VIEWER.value,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    yield mocked
    app.dependency_overrides.clear()


async def test_the_overview_takes_its_page_from_the_query(
    client: AsyncClient, service: AsyncMock
) -> None:
    service.overview.return_value = _EMPTY
    response = await client.get(_PATH, params={"skip": 50, "waiting_limit": 0})
    assert response.status_code == 200
    query = service.overview.await_args.args[2]
    assert (query.skip, query.limit, query.waiting_limit) == (50, 50, 0)


async def test_a_preview_answers_its_token(client: AsyncClient, service: AsyncMock) -> None:
    service.preview.return_value = GroupingPreview(
        preview_token="signed",
        groups=[],
        unmatched=[],
        totals=GroupingTotals(
            documents=0, files=0, leaving_search=0, returning_to_search=0, unmatched=0
        ),
    )
    response = await client.post(f"{_PATH}/preview", json={"delete": [str(uuid.uuid4())]})
    assert response.status_code == 200
    assert response.json()["preview_token"] == "signed"


async def test_a_save_without_a_preview_is_no_save(client: AsyncClient, service: AsyncMock) -> None:
    response = await client.post(_PATH, json={"delete": [str(uuid.uuid4())]})
    assert response.status_code == 422
    service.save.assert_not_awaited()


@pytest.mark.security
@pytest.mark.parametrize(
    ("refusal", "status"),
    [(AuthorizationError(message="no"), 403), (ConflictError(message="moved"), 409)],
)
async def test_the_services_refusal_reaches_the_caller(
    client: AsyncClient, service: AsyncMock, refusal: Exception, status: int
) -> None:
    service.save.side_effect = refusal
    response = await client.post(_PATH, json={"preview_token": "signed"})
    assert response.status_code == status
