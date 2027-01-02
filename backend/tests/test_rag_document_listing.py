"""GET /rag/documents pages rather than serializing every row (#27).

Unbounded, this selected every `rag_documents` row across the caller's readable
collections and held the whole set in memory to answer one request - multi-second
and tens of MB for a tenant with 50k documents. The service now pages and reports
the collection's own count, and the route takes the standard `skip`/`limit`.
"""

import uuid
from collections.abc import Iterator
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.api import deps
from app.core.config import settings
from app.core.permissions import OrgRoleName
from app.db.models.rag_document import RAGDocument
from app.main import app
from app.repositories import rag_document as rag_document_repo
from app.repositories.rag_document import CollectionScope
from app.schemas.rag import RAGTrackedDocumentList
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.rag_document import RAGDocumentService, _tracked_item

pytestmark = pytest.mark.anyio


def _doc() -> RAGDocument:
    return RAGDocument(
        id=uuid.uuid4(),
        collection_name="docs",
        filename="report.pdf",
        filesize=1024,
        filetype="pdf",
        status="done",
        vector_document_id="vec-1",
        chunk_count=0,
        ingestion_config={},
    )


async def test_the_service_pages_and_reports_the_collection_total(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The total is the collection's count, not the length of the page returned,
    so a client can page the rest (#27). Without the fix the repo took no
    `skip`/`limit` and the service reported `len(docs)`."""
    page = [_doc(), _doc()]
    captured: dict[str, object] = {}

    async def get_all(
        _db: Any, *, scopes: list[CollectionScope], skip: int, limit: int
    ) -> tuple[list[RAGDocument], int]:
        captured.update(scopes=scopes, skip=skip, limit=limit)
        return page, 137

    monkeypatch.setattr(rag_document_repo, "get_all", get_all)

    scopes = [
        CollectionScope(
            knowledge_base_id=uuid.uuid4(), collection_name="c1", tenant=None, takes_unfiled=True
        )
    ]
    result = await RAGDocumentService(db=cast("Any", None)).list_documents(
        scopes=scopes, skip=50, limit=25
    )

    assert captured == {"scopes": scopes, "skip": 50, "limit": 25}
    assert len(result.items) == 2
    assert result.total == 137


@pytest.fixture
def client(mock_db_session: Any, mock_redis: MagicMock) -> Iterator[AsyncClient]:
    context = Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role=OrgRoleName.OWNER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    access = MagicMock(readable_scopes_for=AsyncMock(return_value=[]))
    listing = RAGTrackedDocumentList(
        items=[_tracked_item(_doc()), _tracked_item(_doc())], total=137
    )
    rag_doc_svc = MagicMock(list_documents=AsyncMock(return_value=listing))

    app.dependency_overrides[deps.get_db_session] = lambda: mock_db_session
    app.dependency_overrides[deps.get_redis] = lambda: mock_redis
    app.dependency_overrides[deps.get_auth_context] = lambda: context
    app.dependency_overrides[deps.get_collection_access_service] = lambda: access
    app.dependency_overrides[deps.get_rag_document_service] = lambda: rag_doc_svc

    transport = ASGITransport(app=app)
    opened = AsyncClient(transport=transport, base_url="http://test")
    opened.rag_doc_svc = rag_doc_svc  # type: ignore[attr-defined]
    yield opened
    app.dependency_overrides.clear()


async def test_the_route_respects_limit_and_reports_a_larger_total(client: AsyncClient) -> None:
    async with client as opened:
        response = await opened.get(f"{settings.API_V1_STR}/rag/documents", params={"limit": 2})

    assert response.status_code == 200
    body = response.json()
    assert len(body["items"]) == 2
    assert body["total"] == 137
    opened.rag_doc_svc.list_documents.assert_awaited_once_with(  # type: ignore[attr-defined]
        scopes=[], skip=0, limit=2
    )


async def test_the_route_refuses_a_limit_over_the_ceiling(client: AsyncClient) -> None:
    """`le=100` per api-conventions, so an unbounded response cannot be asked for."""
    async with client as opened:
        response = await opened.get(f"{settings.API_V1_STR}/rag/documents", params={"limit": 5000})

    assert response.status_code == 422


async def test_kb_list_validates_and_forwards_column_filters(
    client: AsyncClient, mock_db_session: AsyncMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    kb_id = uuid.uuid4()
    kb = MagicMock(get=AsyncMock())
    app.dependency_overrides[deps.get_knowledge_base_service] = lambda: kb
    app.dependency_overrides[deps.get_rag_document_service] = lambda: RAGDocumentService(
        db=mock_db_session
    )
    listing = AsyncMock(return_value=([_doc()], 23))
    monkeypatch.setattr(rag_document_repo, "get_for_kb", listing)
    path = f"{settings.API_V1_STR}/kb/{kb_id}/documents"
    filters: dict[str, str | int] = {
        "skip": 20,
        "limit": 20,
        "name_contains": "a_&%",
        "parser": "pymupdf",
        "status": "missing_pictures",
        "sort_by": "filename",
        "direction": "desc",
    }
    async with client:
        for key in ("parser", "status", "direction", "sort_by"):
            assert (await client.get(path, params={key: "invalid"})).status_code == 422
        response = await client.get(path, params=filters)
        assert response.status_code == 200
        assert response.json()["total"] == 23
        kb.get.assert_awaited_once()
        listing.assert_awaited_once_with(
            mock_db_session, kb_id, filename=None, ungrouped=False, only=None, without=(), **filters
        )
        assert (await client.get(path, params={"filename": " report.pdf"})).status_code == 200
        assert listing.await_args_list[-1].kwargs["filename"] == " report.pdf"
