"""Per-document indexing honors resource grants without promoting the caller's role."""

from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from httpx import AsyncClient

from app.api import deps
from app.core.config import settings
from app.core.exceptions import AuthorizationError
from app.db.models.rag_document import DocumentStatus, RAGDocument
from app.main import app
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.collection_access import CollectionAccessService
from app.services.ingestion_config import IngestionOverride
from app.services.rag_document import RAGDocumentService

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize("allowed", [True, False])
@pytest.mark.parametrize("override", [None, IngestionOverride(ocr=True), "pictures"])
async def test_indexing_delegates_to_the_document_access_decision(
    client: AsyncClient, allowed: bool, override: IngestionOverride | str | None
) -> None:
    ctx = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role="viewer",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    document = RAGDocument(id=uuid4(), status=DocumentStatus.STORED)
    access = MagicMock(spec=CollectionAccessService)
    access.writable_document = AsyncMock(return_value=document)
    if not allowed:
        access.writable_document.side_effect = AuthorizationError(
            message="No edit access to this document"
        )
    service = MagicMock(spec=RAGDocumentService)
    service.retry_ingestion = AsyncMock(return_value=document)
    with patch.dict(
        app.dependency_overrides,
        {
            deps.get_auth_context: lambda: ctx,
            deps.get_collection_access_service: lambda: access,
            deps.get_rag_document_service: lambda: service,
        },
    ):
        arguments = (
            {}
            if not isinstance(override, IngestionOverride)
            else {"ingestion_override": override.model_dump(exclude_unset=True)}
        )
        action = "retry-pictures" if override == "pictures" else "retry"
        url = f"{settings.API_V1_STR}/rag/documents/{document.id}/{action}"
        response = await client.post(url, json=arguments) if arguments else await client.post(url)
    success = 202 if override == "pictures" else 200
    assert response.status_code == (success if allowed else 403)
    access.writable_document.assert_awaited_once_with(ctx, str(document.id))
    if allowed:
        if override == "pictures":
            service.retry_ingestion.assert_awaited_once_with(str(document.id), pictures_only=True)
        else:
            service.retry_ingestion.assert_awaited_once_with(str(document.id), override=override)
        assert response.json()["status"] == "processing"
    else:
        service.retry_ingestion.assert_not_awaited()
