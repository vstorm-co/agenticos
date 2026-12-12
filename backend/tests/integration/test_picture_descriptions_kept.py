"""Kept picture descriptions and the warning column, asked of a real Postgres.

The cascade, the unique key and the `ON CONFLICT` write are what a mocked session
cannot answer: a description is a document's own, goes with it, and writing the
same key twice must neither fail nor replace the first answer.
"""

import uuid

import pytest
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.rag_document import DocumentStatus, RAGDocument
from app.db.models.rag_image_description import RAGImageDescription
from app.repositories import rag_document_repo
from app.repositories import rag_image_description as descriptions

pytestmark = pytest.mark.anyio

MODEL = "openai:gpt-4o"
HASH = "a" * 64
A, B, C = "1" * 64, "2" * 64, "3" * 64


async def _document(db: AsyncSession) -> RAGDocument:
    doc = RAGDocument(
        id=uuid.uuid4(),
        collection_name="org_handbook",
        filename="a.pdf",
        filesize=1,
        filetype="pdf",
        storage_path="",
        status=DocumentStatus.PROCESSING,
        chunk_count=0,
        ingestion_config={},
    )
    db.add(doc)
    await db.flush()
    return doc


async def _kept(db: AsyncSession, doc: RAGDocument) -> dict[tuple[str, str, str], str]:
    rows = await db.execute(
        select(
            RAGImageDescription.image_sha256,
            RAGImageDescription.model,
            RAGImageDescription.settings_hash,
            RAGImageDescription.description,
        ).where(RAGImageDescription.rag_document_id == doc.id)
    )
    return {(sha, model, digest): text for sha, model, digest, text in rows.all()}


class TestWhatIsKept:
    async def test_a_description_is_read_back_by_its_picture(self, db: AsyncSession) -> None:
        doc = await _document(db)

        await descriptions.put_many(
            db,
            rag_document_id=doc.id,
            model=MODEL,
            settings_hash=HASH,
            found={A: "One.", B: "Two."},
        )
        found = await descriptions.get_many(
            db, rag_document_id=doc.id, model=MODEL, settings_hash=HASH, digests=[A, C]
        )

        assert found == {A: "One."}

    async def test_another_model_or_prompt_reads_nothing(self, db: AsyncSession) -> None:
        doc = await _document(db)
        await descriptions.put_many(
            db, rag_document_id=doc.id, model=MODEL, settings_hash=HASH, found={A: "One."}
        )

        other_model = await descriptions.get_many(
            db, rag_document_id=doc.id, model="other", settings_hash=HASH, digests=[A]
        )
        other_settings = await descriptions.get_many(
            db, rag_document_id=doc.id, model=MODEL, settings_hash="b" * 64, digests=[A]
        )

        assert other_model == {} and other_settings == {}

    @pytest.mark.security
    async def test_another_documents_description_is_never_read(self, db: AsyncSession) -> None:
        mine, theirs = await _document(db), await _document(db)
        await descriptions.put_many(
            db, rag_document_id=theirs.id, model=MODEL, settings_hash=HASH, found={A: "Theirs."}
        )

        found = await descriptions.get_many(
            db, rag_document_id=mine.id, model=MODEL, settings_hash=HASH, digests=[A]
        )

        assert found == {}

    async def test_writing_a_key_twice_keeps_the_first_answer_and_does_not_fail(
        self, db: AsyncSession
    ) -> None:
        doc = await _document(db)
        await descriptions.put_many(
            db, rag_document_id=doc.id, model=MODEL, settings_hash=HASH, found={A: "First."}
        )

        await descriptions.put_many(
            db,
            rag_document_id=doc.id,
            model=MODEL,
            settings_hash=HASH,
            found={A: "Second.", B: "New."},
        )

        assert await _kept(db, doc) == {
            (A, MODEL, HASH): "First.",
            (B, MODEL, HASH): "New.",
        }

    async def test_nothing_to_write_or_read_asks_nothing(self, db: AsyncSession) -> None:
        doc = await _document(db)

        await descriptions.put_many(
            db, rag_document_id=doc.id, model=MODEL, settings_hash=HASH, found={}
        )
        found = await descriptions.get_many(
            db, rag_document_id=doc.id, model=MODEL, settings_hash=HASH, digests=[]
        )

        assert found == {} and await _kept(db, doc) == {}

    async def test_the_table_refuses_a_second_row_for_one_key(self, db: AsyncSession) -> None:
        doc = await _document(db)
        for _ in range(2):
            db.add(
                RAGImageDescription(
                    rag_document_id=doc.id,
                    image_sha256=A,
                    model=MODEL,
                    settings_hash=HASH,
                    description="x",
                )
            )
        with pytest.raises(IntegrityError):
            await db.flush()


class TestWhatIsDropped:
    async def test_a_picture_the_document_no_longer_holds_goes(self, db: AsyncSession) -> None:
        doc = await _document(db)
        await descriptions.put_many(
            db, rag_document_id=doc.id, model=MODEL, settings_hash=HASH, found={A: "1", B: "2"}
        )

        await descriptions.retain(
            db, rag_document_id=doc.id, model=MODEL, settings_hash=HASH, digests=[A]
        )

        assert await _kept(db, doc) == {(A, MODEL, HASH): "1"}

    async def test_what_an_earlier_model_or_prompt_said_goes(self, db: AsyncSession) -> None:
        doc = await _document(db)
        await descriptions.put_many(
            db, rag_document_id=doc.id, model="old", settings_hash=HASH, found={A: "old"}
        )
        await descriptions.put_many(
            db, rag_document_id=doc.id, model=MODEL, settings_hash=HASH, found={A: "new"}
        )

        await descriptions.retain(
            db, rag_document_id=doc.id, model=MODEL, settings_hash=HASH, digests=[A]
        )

        assert await _kept(db, doc) == {(A, MODEL, HASH): "new"}

    async def test_another_documents_rows_stay(self, db: AsyncSession) -> None:
        mine, theirs = await _document(db), await _document(db)
        await descriptions.put_many(
            db, rag_document_id=theirs.id, model=MODEL, settings_hash=HASH, found={A: "x"}
        )

        await descriptions.retain(
            db, rag_document_id=mine.id, model=MODEL, settings_hash=HASH, digests=[]
        )

        assert await _kept(db, theirs) == {(A, MODEL, HASH): "x"}

    async def test_deleting_the_document_deletes_them(self, db: AsyncSession) -> None:
        doc = await _document(db)
        await descriptions.put_many(
            db, rag_document_id=doc.id, model=MODEL, settings_hash=HASH, found={A: "x"}
        )

        await db.execute(delete(RAGDocument).where(RAGDocument.id == doc.id))

        assert await _kept(db, doc) == {}

    async def test_a_document_that_is_gone_refuses_the_write(self, db: AsyncSession) -> None:
        """The violation the worker catches when a document is deleted mid-parse."""
        with pytest.raises(IntegrityError):
            await descriptions.put_many(
                db,
                rag_document_id=uuid.uuid4(),
                model=MODEL,
                settings_hash=HASH,
                found={A: "x"},
            )


class TestTheWarningColumn:
    WARNING = {"image_description": {"failed": 2, "total": 5}}

    @pytest.mark.parametrize("conditional", [True, False], ids=["settling", "plain"])
    async def test_it_is_written_then_cleared(self, db: AsyncSession, conditional: bool) -> None:
        doc = await _document(db)
        expected = {"expected_attempt": doc.ingestion_attempt} if conditional else {}

        written = await rag_document_repo.update_status(
            db,
            doc.id,
            status=DocumentStatus.DONE,
            ingestion_warnings=self.WARNING,
            **expected,
        )
        assert written is not None
        await db.refresh(written)
        assert written.ingestion_warnings == self.WARNING

        kept = await rag_document_repo.update_status(
            db, doc.id, status=DocumentStatus.DONE, **expected
        )
        assert kept is not None
        await db.refresh(kept)
        assert kept.ingestion_warnings == self.WARNING, "an update that says nothing keeps it"

        cleared = await rag_document_repo.update_status(
            db, doc.id, status=DocumentStatus.PROCESSING, clear_ingestion_warnings=True, **expected
        )
        assert cleared is not None
        await db.refresh(cleared)
        assert cleared.ingestion_warnings is None
        sql_null = await db.scalar(
            select(RAGDocument.id).where(
                RAGDocument.id == doc.id, RAGDocument.ingestion_warnings.is_(None)
            )
        )
        assert sql_null == doc.id, "SQL NULL, not a JSON null"

    async def test_a_new_row_has_none(self, db: AsyncSession) -> None:
        assert (await _document(db)).ingestion_warnings is None
