"""What the parse route hands the service, and what an upload not to be indexed asks for."""

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import AsyncClient

from app.api import deps
from app.core.config import settings
from app.core.permissions import AuthContext, OrgRoleName
from app.main import app
from app.services.ingestion_config import IngestionOverride

pytestmark = pytest.mark.anyio

_DOC = uuid.uuid4()
_URL = f"{settings.API_V1_STR}/rag/documents/{_DOC}/parse"


@pytest.fixture
def service() -> MagicMock:
    svc = MagicMock(request_parse=AsyncMock(return_value=SimpleNamespace(id=_DOC)))
    app.dependency_overrides[deps.get_auth_context] = lambda: AuthContext(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        role=OrgRoleName.OWNER.value,
        is_app_admin=False,
    )
    app.dependency_overrides[deps.get_collection_access_service] = lambda: MagicMock(
        writable_document=AsyncMock(return_value=SimpleNamespace(id=_DOC))
    )
    app.dependency_overrides[deps.get_rag_document_service] = lambda: svc
    return svc


async def test_a_parse_with_no_body_keeps_the_files_own_settings(
    client: AsyncClient, service: MagicMock
) -> None:
    response = await client.post(_URL)

    assert response.status_code == 202
    assert response.json()["status"] == "parsing"
    service.request_parse.assert_awaited_once_with(str(_DOC), override=None)


async def test_a_parse_carries_the_departures_it_is_given(
    client: AsyncClient, service: MagicMock
) -> None:
    response = await client.post(_URL, json={"ingestion_override": {"pdf_parser": "liteparse"}})

    assert response.status_code == 202
    service.request_parse.assert_awaited_once_with(
        str(_DOC), override=IngestionOverride(pdf_parser="liteparse")
    )
