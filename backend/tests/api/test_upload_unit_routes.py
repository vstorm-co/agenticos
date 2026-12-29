"""The organizational unit an upload names, at both addresses it can arrive at.

`organizational_unit` is one of the four FA-039 filter dimensions, and until
#1777 nothing wrote it: the filter matched nothing and the facet answered empty
for every collection. An upload names one in the multipart body, beside
`ingestion` and for the same reason - it has no schema of its own, because the
body already carries a file.

Both routes, because there are two and a field added to one of them is the
defect #560 was: the same operation answering differently depending on which
address a client reached it at.
"""

import uuid
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient

from app.api import deps
from app.core.config import settings
from app.core.permissions import OrgRoleName
from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.db.models.resource_grant import Visibility
from app.main import app
from app.schemas.rag import RAGIngestResponse
from app.services.authz.types import Credential, Execution, Principal
from app.services.rag_document import RAGDocumentService

pytestmark = pytest.mark.anyio

_ORGANIZATION = uuid.uuid4()
_CALLER = uuid.uuid4()
# Fixed, because it is part of a parametrized route and so part of a test id.
_KB_ID = uuid.UUID("2c51f0a4-7b6d-4f3e-8a19-5d0e7c4b1f62")

_PATHS = [
    f"{settings.API_V1_STR}/rag/collections/handbook/ingest",
    f"{settings.API_V1_STR}/kb/{_KB_ID}/documents",
]


@pytest.fixture(autouse=True)
def caller() -> None:
    app.dependency_overrides[deps.get_auth_context] = lambda: Principal(
        user_id=_CALLER,
        organization_id=_ORGANIZATION,
        active_member_role=OrgRoleName.OWNER.value,
        account_is_app_admin=False,
        credential=Credential.SESSION,
        execution=Execution.REQUEST,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


@pytest.fixture(autouse=True)
def collection() -> KnowledgeBase:
    """Reachable through both routes' resolvers; who may write here is settled
    elsewhere and is not what these are about."""
    row = KnowledgeBase(
        id=_KB_ID,
        name="Handbook",
        collection_name="handbook",
        scope=KBScope.ORG.value,
        organization_id=_ORGANIZATION,
        owner_user_id=None,
        visibility=Visibility.ORG.value,
        ingestion_config={},
        embedding_model="text-embedding-3-large",
        embedding_dim=3072,
    )
    access = MagicMock(writable=AsyncMock(return_value=row))
    app.dependency_overrides[deps.get_collection_access_service] = lambda: access
    knowledge_bases = MagicMock(get_for_write=AsyncMock(return_value=row))
    app.dependency_overrides[deps.get_knowledge_base_service] = lambda: knowledge_bases
    app.dependency_overrides[deps.get_vectorstore] = lambda: MagicMock(
        create_collection=AsyncMock()
    )
    return row


@pytest.fixture(autouse=True)
def documents() -> MagicMock:
    """The service stubbed, because the question is what the *route* forwards."""
    service = MagicMock()
    service.dispatch_upload = AsyncMock(
        return_value=RAGIngestResponse(
            id=str(uuid.uuid4()),
            status="processing",
            filename="handbook.pdf",
            collection="handbook",
            message="File accepted. Processing in background.",
        )
    )
    app.dependency_overrides[deps.get_rag_document_service] = lambda: service
    return service


def _upload() -> dict[str, Any]:
    return {"file": ("handbook.pdf", b"%PDF-1.4", "application/pdf")}


@pytest.mark.parametrize("path", _PATHS)
class TestTheUnitAnUploadNames:
    async def test_it_reaches_the_service(
        self, client: AsyncClient, documents: MagicMock, path: str
    ) -> None:
        response = await client.post(path, files=_upload(), data={"organizational_unit": "Legal"})

        assert response.status_code == 202
        assert documents.dispatch_upload.await_args.kwargs["organizational_unit"] == "Legal"

    async def test_an_upload_that_names_none_forwards_none(
        self, client: AsyncClient, documents: MagicMock, path: str
    ) -> None:
        """Which is what every upload sent before the field existed, and what a
        client that has never heard of it still sends."""
        response = await client.post(path, files=_upload())

        assert response.status_code == 202
        assert documents.dispatch_upload.await_args.kwargs["organizational_unit"] is None

    async def test_one_longer_than_the_column_is_refused_rather_than_truncated(
        self, client: AsyncClient, documents: MagicMock, path: str
    ) -> None:
        """`String(255)`. A value silently cut to fit is a unit nobody can
        filter on, because what they typed is not what was stored."""
        response = await client.post(path, files=_upload(), data={"organizational_unit": "L" * 256})

        assert response.status_code == 422
        documents.dispatch_upload.assert_not_awaited()


@pytest.mark.parametrize("path", _PATHS)
async def test_upload_override_to_docling_without_connection_refused(
    client: AsyncClient, path: str
) -> None:
    """The uploader never sent a connection id, so the refusal names no field.

    Naming `parser_connection_id` would mark a control the upload form does not
    have; the message says what is true of the collection instead.
    """
    service = RAGDocumentService(MagicMock())
    app.dependency_overrides[deps.get_rag_document_service] = lambda: service

    with (
        patch("app.services.rag_document.assert_organization_within_budget", new=AsyncMock()),
        patch(
            "app.services.rag_document.IngestionConfigService.check_embedding_model",
            new=MagicMock(),
        ),
    ):
        response = await client.post(
            path, files=_upload(), data={"ingestion": '{"pdf_parser": "docling"}'}
        )

    assert response.status_code == 400
    error = response.json()["error"]
    assert "Docling" in error["message"]
    assert "fields" not in (error.get("details") or {})


@pytest.mark.parametrize("path", _PATHS)
@pytest.mark.parametrize(
    "data", [{}, {"ingestion": '{"ocr": true}'}], ids=["no-override", "override"]
)
async def test_upload_to_a_docling_collection_with_a_paused_connection_refused(
    client: AsyncClient, collection: KnowledgeBase, path: str, data: dict[str, str]
) -> None:
    """Checked on every upload, and named without a field the uploader never sent."""
    collection.ingestion_config = {
        "pdf_parser": "docling",
        "parser_connection_id": str(uuid.uuid4()),
    }
    service = RAGDocumentService(MagicMock())
    app.dependency_overrides[deps.get_rag_document_service] = lambda: service
    paused = MagicMock(kind="document_parser", provider="docling", is_active=False)
    paused.name = "Docling"

    with (
        patch("app.services.rag_document.assert_organization_within_budget", new=AsyncMock()),
        patch(
            "app.services.rag_document.IngestionConfigService.check_embedding_model",
            new=MagicMock(),
        ),
        patch(
            "app.services.ingestion_config.service_connection_repo.get_visible",
            new=AsyncMock(return_value=paused),
        ),
    ):
        response = await client.post(path, files=_upload(), data=data)

    assert response.status_code == 400
    assert "turned off" in response.json()["error"]["message"]
    assert "fields" not in (response.json()["error"].get("details") or {})


@pytest.mark.security
@pytest.mark.parametrize("path", _PATHS)
async def test_an_app_collection_checks_its_docling_connection_as_the_collection(
    client: AsyncClient, collection: KnowledgeBase, path: str
) -> None:
    """An app-scoped collection belongs to no organization, so the uploader's own
    organization's private connection is not one it can reach - even through an
    upload override that turns Docling on."""
    collection.scope = KBScope.APP.value
    collection.organization_id = None
    collection.ingestion_config = {"parser_connection_id": str(uuid.uuid4())}
    service = RAGDocumentService(MagicMock())
    app.dependency_overrides[deps.get_rag_document_service] = lambda: service
    lookup = AsyncMock(return_value=None)

    with (
        patch("app.services.rag_document.assert_organization_within_budget", new=AsyncMock()),
        patch(
            "app.services.rag_document.IngestionConfigService.check_embedding_model",
            new=MagicMock(),
        ),
        patch("app.services.ingestion_config.service_connection_repo.get_visible", new=lookup),
    ):
        response = await client.post(
            path, files=_upload(), data={"ingestion": '{"pdf_parser": "docling"}'}
        )

    assert response.status_code == 400
    assert lookup.await_args.kwargs["organization_id"] is None


@pytest.mark.parametrize("path", _PATHS)
async def test_an_upload_is_handed_on_as_a_stream_and_never_read_whole(
    client: AsyncClient, documents: MagicMock, path: str
) -> None:
    """`UploadFile.read()` would hold the whole file in the API worker's memory."""
    received: list[bytes] = []
    accepted = documents.dispatch_upload.return_value

    async def dispatch(**kwargs: Any) -> RAGIngestResponse:
        received.append(kwargs["file_data"].read())
        return accepted

    documents.dispatch_upload.side_effect = dispatch
    whole = AsyncMock(side_effect=AssertionError("the route read the upload whole"))
    with patch("starlette.datastructures.UploadFile.read", whole):
        response = await client.post(path, files=_upload())

    assert response.status_code == 202
    assert received == [b"%PDF-1.4"]
    whole.assert_not_awaited()


async def test_a_kb_upload_can_ask_not_to_be_indexed(
    client: AsyncClient, documents: MagicMock
) -> None:
    path = next(path for path in _PATHS if "/kb/" in path)

    indexed = await client.post(path, files=_upload())
    stored = await client.post(f"{path}?index=false", files=_upload())

    assert (indexed.status_code, stored.status_code) == (202, 202)
    flags = [call.kwargs["index"] for call in documents.dispatch_upload.await_args_list]
    assert flags == [True, False]


async def test_import_uses_original_bytes_and_the_authorized_destination(
    client: AsyncClient, documents: MagicMock, collection: KnowledgeBase
) -> None:
    project_id = uuid.uuid4()
    original = b"%PDF-1.4\x00\xff"
    project = MagicMock(file_bytes=AsyncMock(return_value=original))
    app.dependency_overrides[deps.get_project_service] = lambda: project
    response = await client.post(
        f"{_PATHS[1]}/from-project",
        json={"project_id": str(project_id), "path": "kb/handbook.pdf"},
    )
    assert response.status_code == 202
    assert response.json()["status"] == "processing"
    args = documents.dispatch_upload.await_args.kwargs
    project.file_bytes.assert_awaited_once_with(args["ctx"], project_id, path="kb/handbook.pdf")
    assert args["collection"] is collection
    assert args["knowledge_base_id"] == collection.id
    assert args["organization_id"] == _ORGANIZATION
    assert args["file_data"] == original
    assert args["filename"] == "handbook.pdf"
    assert args["index"] and not args["replace"]


@pytest.mark.parametrize("reason", ["project", "base", "path"])
async def test_project_import_requires_both_resources_and_a_valid_path(
    client: AsyncClient, documents: MagicMock, reason: str
) -> None:
    from app.core.exceptions import NotFoundError

    denied = NotFoundError(message="Not found", details={})
    project = MagicMock(file_bytes=AsyncMock(side_effect=denied))
    app.dependency_overrides[deps.get_project_service] = lambda: project
    if reason == "base":
        app.dependency_overrides[deps.get_knowledge_base_service] = lambda: MagicMock(
            get_for_write=AsyncMock(side_effect=denied)
        )
    response = await client.post(
        f"{_PATHS[1]}/from-project",
        json={
            "project_id": str(uuid.uuid4()),
            "path": "../outside.pdf" if reason == "path" else "kb/file.pdf",
        },
    )
    assert response.status_code == (400 if reason == "path" else 404)
    if reason != "project":
        project.file_bytes.assert_not_awaited()
    documents.dispatch_upload.assert_not_awaited()
