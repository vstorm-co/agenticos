"""What the parse route hands the service, and what an upload not to be indexed asks for."""

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import AsyncClient

from app.api import deps
from app.core.config import settings
from app.core.permissions import OrgRoleName
from app.main import app
from app.schemas.rag import RAGTrackedDocumentItem
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.ingestion_config import IngestionOverride

pytestmark = pytest.mark.anyio

_DOC = uuid.uuid4()
_URL = f"{settings.API_V1_STR}/rag/documents/{_DOC}/parse"


@pytest.fixture
def service() -> MagicMock:
    svc = MagicMock(request_parse=AsyncMock(return_value=SimpleNamespace(id=_DOC)))
    app.dependency_overrides[deps.get_auth_context] = lambda: Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role=OrgRoleName.OWNER.value,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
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


async def test_one_kb_document_reads_as_the_listing_shows_it(client: AsyncClient) -> None:
    kb = SimpleNamespace(id=uuid.uuid4())
    doc = SimpleNamespace(id=_DOC)
    item = RAGTrackedDocumentItem(
        id=str(_DOC),
        collection_name="handbook",
        filename="manual.pdf",
        filesize=10,
        filetype="application/pdf",
        status="stored",
        parse_state="parsed",
    )
    access = MagicMock(kb_document=AsyncMock(return_value=doc))
    documents = MagicMock(tracked=AsyncMock(return_value=item))
    app.dependency_overrides[deps.get_auth_context] = lambda: Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role=OrgRoleName.OWNER.value,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    app.dependency_overrides[deps.get_knowledge_base_service] = lambda: MagicMock(
        get=AsyncMock(return_value=kb)
    )
    app.dependency_overrides[deps.get_collection_access_service] = lambda: access
    app.dependency_overrides[deps.get_rag_document_service] = lambda: documents

    response = await client.get(f"{settings.API_V1_STR}/kb/{kb.id}/documents/{_DOC}")

    assert response.status_code == 200
    assert response.json()["parse_state"] == "parsed"
    access.kb_document.assert_awaited_once_with(kb, str(_DOC))
    documents.tracked.assert_awaited_once_with(doc)
