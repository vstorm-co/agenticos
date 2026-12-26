"""The pictures kept for indexed descriptions, asked of a real Postgres.

The upsert that hands back the kept row's id, the cascade and the paths a
document's deletion has to unlink are what a mocked session cannot answer.
"""

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.rag_document import DocumentStatus, RAGDocument
from app.db.models.rag_document_picture import RAGDocumentPicture
from app.repositories import rag_document_picture as pictures
from app.repositories import rag_document_repo

pytestmark = pytest.mark.anyio

A, B, C = "1" * 64, "2" * 64, "3" * 64


async def _document(db: AsyncSession, collection: str = "org_handbook") -> RAGDocument:
    doc = RAGDocument(
        id=uuid.uuid4(),
        collection_name=collection,
        filename="a.pdf",
        filesize=1,
        filetype="pdf",
        storage_path=f"rag/{collection}/a.pdf",
        status=DocumentStatus.PROCESSING,
        chunk_count=0,
        ingestion_config={},
    )
    db.add(doc)
    await db.flush()
    return doc


async def _keep(db: AsyncSession, doc: RAGDocument, sha: str, page: int = 1) -> uuid.UUID:
    picture_id, _ = await pictures.keep(
        db,
        rag_document_id=doc.id,
        image_sha256=sha,
        mime_type="image/png",
        page_num=page,
        storage_path=f"rag/pictures/{doc.id}/{sha}",
    )
    return picture_id


class TestKeepingAPicture:
    async def test_a_picture_is_read_back_by_its_id(self, db: AsyncSession) -> None:
        doc = await _document(db)

        picture_id = await _keep(db, doc, A, page=3)
        kept = await pictures.get(db, picture_id)

        assert kept is not None
        assert (kept.rag_document_id, kept.image_sha256, kept.page_num) == (doc.id, A, 3)
        assert kept.storage_path == f"rag/pictures/{doc.id}/{A}"
        assert A[:8] in repr(kept)

    async def test_keeping_the_same_picture_again_returns_the_same_id(
        self, db: AsyncSession
    ) -> None:
        """A retry or a reindex stores the picture again; its tags must keep naming one row."""
        doc = await _document(db)

        first = await _keep(db, doc, A)
        second, path = await pictures.keep(
            db,
            rag_document_id=doc.id,
            image_sha256=A,
            mime_type="image/png",
            page_num=1,
            storage_path="a-different-path",
        )

        assert first == second
        assert path == f"rag/pictures/{doc.id}/{A}"
        rows = await db.scalars(
            select(RAGDocumentPicture.id).where(RAGDocumentPicture.rag_document_id == doc.id)
        )
        assert list(rows) == [first]

    async def test_the_same_picture_in_two_documents_is_two_rows(self, db: AsyncSession) -> None:
        mine, theirs = await _document(db), await _document(db)

        assert await _keep(db, mine, A) != await _keep(db, theirs, A)

    async def test_a_picture_of_a_deleted_document_is_refused(self, db: AsyncSession) -> None:
        doc = await _document(db)
        await db.delete(doc)
        await db.flush()

        with pytest.raises(IntegrityError):
            await _keep(db, doc, A)

    async def test_an_unknown_id_finds_nothing(self, db: AsyncSession) -> None:
        assert await pictures.get(db, uuid.uuid4()) is None


class TestLettingGo:
    async def test_retaining_drops_only_what_the_document_no_longer_holds(
        self, db: AsyncSession
    ) -> None:
        doc, other = await _document(db), await _document(db)
        for sha in (A, B, C):
            await _keep(db, doc, sha)
        await _keep(db, other, A)

        dropped = await pictures.retain(db, rag_document_id=doc.id, digests=[A])

        assert sorted(dropped) == [f"rag/pictures/{doc.id}/{B}", f"rag/pictures/{doc.id}/{C}"]
        assert await pictures.storage_paths(db, [doc.id]) == [f"rag/pictures/{doc.id}/{A}"]
        assert await pictures.storage_paths(db, [other.id]) == [f"rag/pictures/{other.id}/{A}"]

    async def test_no_documents_have_no_paths(self, db: AsyncSession) -> None:
        assert await pictures.storage_paths(db, []) == []

    async def test_a_deleted_documents_pictures_are_among_the_files_to_unlink(
        self, db: AsyncSession
    ) -> None:
        doc = await _document(db, collection="org_pictures")
        await _keep(db, doc, A)

        deleted = await rag_document_repo.delete_by_collection(db, "org_pictures")

        assert sorted(deleted) == sorted([doc.storage_path, f"rag/pictures/{doc.id}/{A}"])
        assert await pictures.storage_paths(db, [doc.id]) == []
