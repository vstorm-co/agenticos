"""A knowledge base's content changing is a change to the agents that search it."""

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.db.models.rag_document import RAGDocument
from app.db.vector_tables import VectorScope
from app.repositories import rag_document_repo
from app.services.rag_document import RAGDocumentService

pytestmark = pytest.mark.anyio


async def test_a_documents_knowledge_base_is_what_the_suites_hear_changed() -> None:
    doc = RAGDocument(organization_id=uuid.uuid4(), knowledge_base_id=uuid.uuid4())
    with patch(
        "app.services.eval_suite.EvalSuiteService.dependency_changed", AsyncMock()
    ) as changed:
        await RAGDocumentService(MagicMock())._content_changed(doc)

    changed.assert_awaited_once_with(
        organization_id=doc.organization_id,
        kind="knowledge_base",
        resource_id=doc.knowledge_base_id,
    )


@pytest.mark.parametrize("missing", ["organization_id", "knowledge_base_id"])
async def test_a_document_of_no_organizations_knowledge_base_changes_no_suite(missing: str) -> None:
    doc = RAGDocument(organization_id=uuid.uuid4(), knowledge_base_id=uuid.uuid4())
    setattr(doc, missing, None)
    with patch(
        "app.services.eval_suite.EvalSuiteService.dependency_changed", AsyncMock()
    ) as changed:
        await RAGDocumentService(MagicMock())._content_changed(doc)

    changed.assert_not_awaited()


async def test_a_sync_forgetting_a_document_is_a_change_to_its_knowledge_base() -> None:
    doc = RAGDocument(id=uuid.uuid4(), organization_id=uuid.uuid4(), knowledge_base_id=uuid.uuid4())
    with (
        patch("app.services.rag_document.rag_document_repo.get_by_id", AsyncMock(return_value=doc)),
        patch("app.services.rag_document.rag_document_repo.delete", AsyncMock()) as delete,
        patch(
            "app.services.rag_document.document_picture_repo.storage_paths",
            AsyncMock(return_value=[]),
        ),
        patch(
            "app.services.eval_suite.EvalSuiteService.dependency_changed", AsyncMock()
        ) as changed,
    ):
        await RAGDocumentService(MagicMock()).forget_document(str(doc.id))

    delete.assert_awaited_once()
    changed.assert_awaited_once_with(
        organization_id=doc.organization_id,
        kind="knowledge_base",
        resource_id=doc.knowledge_base_id,
    )


async def test_forgetting_a_document_already_gone_changes_nothing() -> None:
    with (
        patch(
            "app.services.rag_document.rag_document_repo.get_by_id", AsyncMock(return_value=None)
        ),
        patch("app.services.rag_document.rag_document_repo.delete", AsyncMock()) as delete,
        patch(
            "app.services.eval_suite.EvalSuiteService.dependency_changed", AsyncMock()
        ) as changed,
    ):
        await RAGDocumentService(MagicMock()).forget_document(str(uuid.uuid4()))

    delete.assert_not_awaited()
    changed.assert_not_awaited()


async def test_deleting_a_document_keeps_concurrent_vector_cleanup_and_suite_dispatch() -> None:
    doc = RAGDocument(
        id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        knowledge_base_id=uuid.uuid4(),
        collection_name="docs",
        vector_document_id="previous-vector",
    )
    scope = VectorScope(tenant=doc.organization_id, knowledge_base_id=doc.knowledge_base_id)
    service = RAGDocumentService(MagicMock())
    with (
        patch.object(service, "get_document", AsyncMock(return_value=doc)),
        patch.object(service, "vector_scope", AsyncMock(return_value=scope)),
        patch.object(service, "discard_untracked", AsyncMock()) as cleanup,
        patch.object(
            rag_document_repo,
            "delete_with_vectors",
            AsyncMock(
                return_value=rag_document_repo.DeletedDocuments(
                    vector_document_ids=["settled-during-delete"], storage_paths=[]
                )
            ),
        ) as delete,
        patch(
            "app.services.eval_suite.EvalSuiteService.dependency_changed", AsyncMock()
        ) as changed,
    ):
        await service.delete_document(str(doc.id), MagicMock())

    delete.assert_awaited_once_with(service.db, doc.id)
    cleanup.assert_awaited_once_with("docs", "settled-during-delete", scope=scope)
    changed.assert_awaited_once_with(
        organization_id=doc.organization_id,
        kind="knowledge_base",
        resource_id=doc.knowledge_base_id,
    )


async def test_forgetting_a_document_unlinks_its_stored_pictures_after_the_commit() -> None:
    doc = RAGDocument(id=uuid.uuid4(), organization_id=uuid.uuid4(), knowledge_base_id=uuid.uuid4())
    db = MagicMock()
    with (
        patch("app.services.rag_document.rag_document_repo.get_by_id", AsyncMock(return_value=doc)),
        patch("app.services.rag_document.rag_document_repo.delete", AsyncMock()),
        patch(
            "app.services.rag_document.document_picture_repo.storage_paths",
            AsyncMock(return_value=["rag/pictures/x/a"]),
        ),
        patch("app.services.eval_suite.EvalSuiteService.dependency_changed", AsyncMock()),
        patch("app.core.background.spawn_after_commit") as spawned,
        patch(
            "app.services.file_storage.delete_files_best_effort", MagicMock(return_value="unlink")
        ) as unlink,
    ):
        await RAGDocumentService(db).forget_document(str(doc.id))

    unlink.assert_called_once_with(["rag/pictures/x/a"])
    spawned.assert_called_once_with(db, "unlink", name="delete-document-pictures")
