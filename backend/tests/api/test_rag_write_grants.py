"""The per-resource `/rag` writes leave the decision to the collection, not to the role (F-942).

A role gate cannot see a grant on a row, so `require(collections:edit)` on these
routes refused a Viewer holding an edit grant on the base before
`CollectionAccessService` was asked - the same write `/kb/{id}` allowed. Each
route now hands the caller to the access service, whose answer stands.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from httpx import AsyncClient

from app.api import deps
from app.core.config import settings
from app.core.exceptions import NotFoundError
from app.core.permissions import OrgRoleName
from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.db.models.rag_document import DocumentStatus, RAGDocument
from app.main import app
from app.schemas.rag import RAGIngestResponse
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.collection_access import CollectionAccessService
from app.services.knowledge_base import KnowledgeBaseService
from app.services.rag.ingestion import IngestionService
from app.services.rag_document import RAGDocumentService

pytestmark = pytest.mark.anyio

_V1 = settings.API_V1_STR
_VIEWER = Principal(
    user_id=uuid4(),
    organization_id=uuid4(),
    active_member_role=OrgRoleName.VIEWER.value,
    account_is_app_admin=False,
    execution=Execution.REQUEST,
    credential=Credential.SESSION,
    impersonator_id=None,
    key_scopes=None,
    deployment_admin_granted=False,
)


@dataclass
class _Services:
    access: MagicMock
    kb: MagicMock
    documents: MagicMock
    ingestion: MagicMock


@pytest.fixture
def services() -> Iterator[_Services]:
    """The access service decides; the services behind it only record that they ran."""
    kb = KnowledgeBase(
        id=uuid4(), name="Handbook", collection_name="handbook", scope=KBScope.ORG.value
    )
    access = MagicMock(spec=CollectionAccessService)
    access.writable = AsyncMock(return_value=kb)
    access.writable_document = AsyncMock(
        return_value=RAGDocument(id=uuid4(), status=DocumentStatus.DONE)
    )
    kb_svc = MagicMock(spec=KnowledgeBaseService)
    kb_svc.delete_for_rag_collection = AsyncMock()
    documents = MagicMock(spec=RAGDocumentService)
    documents.delete_document = AsyncMock()
    documents.dispatch_upload = AsyncMock(
        return_value=RAGIngestResponse(
            id="d", status="processing", filename="a.txt", collection="handbook", message="queued"
        )
    )
    ingestion = MagicMock(spec=IngestionService)
    ingestion.remove_document = AsyncMock(return_value=True)
    overrides = {
        deps.get_auth_context: lambda: _VIEWER,
        deps.get_collection_access_service: lambda: access,
        deps.get_knowledge_base_service: lambda: kb_svc,
        deps.get_rag_document_service: lambda: documents,
        deps.get_ingestion_service: lambda: ingestion,
        deps.get_vectorstore: lambda: MagicMock(),
    }
    app.dependency_overrides.update(overrides)
    yield _Services(access=access, kb=kb_svc, documents=documents, ingestion=ingestion)
    for dependency in overrides:
        app.dependency_overrides.pop(dependency, None)


async def _send(client: AsyncClient, route: str) -> int:
    doc_id = str(uuid4())
    if route == "drop":
        response = await client.delete(f"{_V1}/rag/collections/handbook")
    elif route == "delete_in_collection":
        response = await client.delete(f"{_V1}/rag/collections/handbook/documents/{doc_id}")
    elif route == "ingest":
        response = await client.post(
            f"{_V1}/rag/collections/handbook/ingest",
            files={"file": ("a.txt", b"hello", "text/plain")},
        )
    else:
        response = await client.delete(f"{_V1}/rag/documents/{doc_id}")
    return response.status_code


def _written(services: _Services, route: str) -> bool:
    awaited = {
        "drop": services.kb.delete_for_rag_collection,
        "delete_in_collection": services.ingestion.remove_document,
        "ingest": services.documents.dispatch_upload,
        "delete_document": services.documents.delete_document,
    }[route]
    return awaited.await_count == 1


_ROUTES = ["drop", "delete_in_collection", "ingest", "delete_document"]


@pytest.mark.parametrize("route", _ROUTES)
async def test_a_viewer_the_collection_admits_writes_through_rag(
    client: AsyncClient, services: _Services, route: str
) -> None:
    status = await _send(client, route)

    assert status in (202, 204)
    assert _written(services, route)


@pytest.mark.parametrize("route", _ROUTES)
async def test_a_viewer_the_collection_refuses_is_refused_with_nothing_written(
    client: AsyncClient, services: _Services, route: str
) -> None:
    refusal = NotFoundError(message="Collection not found")
    services.access.writable.side_effect = refusal
    services.access.writable_document.side_effect = refusal

    status = await _send(client, route)

    assert status == 404
    assert not _written(services, route)
