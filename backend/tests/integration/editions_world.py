"""A knowledge base on real pgvector, whose passages have the vectors a test gives them (#4304)."""

import uuid
from collections.abc import Sequence
from math import sqrt
from unittest.mock import AsyncMock, MagicMock

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.core.permissions import AuthContext
from app.db.models.knowledge_base import KnowledgeBase
from app.db.models.rag_document import DocumentStatus, RAGDocument
from app.services.document_group import DocumentGroupService
from app.services.rag.config import RAGSettings
from app.services.rag.filters import RetrievalScope, scope_for
from app.services.rag.models import Document, DocumentMetadata, DocumentPage, DocumentPageChunk
from app.services.rag.retrieval import RetrievalService
from app.services.rag.vectorstore import PgVectorStore
from app.services.rag_document import RAGDocumentService
from tests.integration.test_document_groups import base, change, confirmed, owner


def towards(similarity: float) -> list[float]:
    """A unit vector this similar to what every query is embedded as."""
    return [similarity, sqrt(1 - similarity**2), 0.0]


class World:
    """One organization's owner, its knowledge bases and the store that searches them."""

    def __init__(self, engine: AsyncEngine) -> None:
        self.factory = async_sessionmaker(engine, expire_on_commit=False)
        self.store = PgVectorStore(
            settings=RAGSettings(),
            embedding_service=MagicMock(),
            resolver=AsyncMock(return_value=None),
            engine=engine,
        )
        self.vectors: dict[str, list[float]] = {}
        self.embedder = MagicMock(
            embed_document=lambda document: [
                self.vectors[chunk.chunk_content] for chunk in document.chunked_pages
            ],
            embed_query=MagicMock(return_value=[1.0, 0.0, 0.0]),
            embed_query_and_chunks=MagicMock(
                side_effect=lambda _query, chunks: [[1.0, 0.0, 0.0]] * (1 + len(chunks))
            ),
        )
        self.store._for_collection = AsyncMock(return_value=(self.embedder, 3))  # type: ignore[method-assign]
        self.service = RetrievalService(self.store, RAGSettings())

    async def open(self) -> World:
        async with self.factory() as db:
            await db.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            self.ctx = await owner(db)
            self.kb = await base(db, self.ctx)
            await db.commit()
        return self

    async def another_base(
        self, *, ctx: AuthContext | None = None, collection: str | None = None
    ) -> KnowledgeBase:
        async with self.factory() as db:
            kb = await base(db, ctx or self.ctx, collection=collection)
            await db.commit()
        return kb

    def scope(self, kb: KnowledgeBase | None = None) -> RetrievalScope:
        return scope_for((kb or self.kb).vector_scope)

    async def open_row(
        self, name: str, *, kb: KnowledgeBase | None = None, source_path: str | None = None
    ) -> uuid.UUID:
        kb = kb or self.kb
        async with self.factory() as db:
            row = RAGDocument(
                organization_id=kb.organization_id,
                knowledge_base_id=kb.id,
                writer_kind="document",
                collection_name=kb.collection_name,
                filename=name,
                filesize=1,
                filetype=name.rsplit(".", 1)[-1],
                source_path=source_path,
                status=DocumentStatus.PROCESSING,
            )
            db.add(row)
            await db.commit()
        return row.id

    async def write(
        self,
        name: str,
        passages: Sequence[tuple[str, float]] | Sequence[Sequence[tuple[str, float]]],
        *,
        row_id: uuid.UUID,
        kb: KnowledgeBase | None = None,
    ) -> str:
        """Write a file's chunks: one page of `(text, similarity)`, or a list of such pages."""
        kb = kb or self.kb
        pages = [passages] if passages and isinstance(passages[0][0], str) else passages
        document = Document(
            pages=[DocumentPage(page_num=n, content="") for n in range(1, len(pages) + 1)],
            metadata=DocumentMetadata(
                filename=name,
                filesize=1,
                filetype=name.rsplit(".", 1)[-1],
                source_path=name,
                rag_document_id=row_id,
                organization_id=str(kb.vector_tenant) if kb.vector_tenant else None,
            ),
        )
        document.chunked_pages = []
        for page_num, page in enumerate(pages, start=1):
            for chunk_num, (content, similarity) in enumerate(page):
                self.vectors[content] = towards(similarity)
                document.chunked_pages.append(
                    DocumentPageChunk(
                        chunk_content=content,
                        chunk_num=chunk_num,
                        page_num=page_num,
                        content=content,
                        parent_doc_id=document.id,
                    )
                )
        await self.store.insert_document(kb.collection_name, document, kb.vector_scope)
        return document.id

    async def settle(
        self, row_id: uuid.UUID, vector_id: str, *, chunks: int = 1, replaced: str | None = None
    ) -> None:
        async with self.factory() as db:
            assert await RAGDocumentService(db).complete_ingestion(
                str(row_id),
                vector_id,
                chunk_count=chunks,
                replaced_document_id=replaced,
                warnings=None,
                attempt=1,
            )
            await db.commit()

    async def add(
        self,
        name: str,
        *passages: tuple[str, float],
        kb: KnowledgeBase | None = None,
        source_path: str | None = None,
    ) -> RAGDocument:
        """Index one file of one page, the way an upload does, and answer its row."""
        row_id = await self.open_row(name, kb=kb, source_path=source_path)
        vector_id = await self.write(name, passages, row_id=row_id, kb=kb)
        await self.settle(row_id, vector_id, chunks=len(passages))
        return await self.row(row_id)

    async def row(self, row_id: uuid.UUID) -> RAGDocument:
        async with self.factory() as db:
            return (await db.scalars(select(RAGDocument).where(RAGDocument.id == row_id))).one()

    async def group(
        self,
        name: str,
        *files: RAGDocument,
        kb: KnowledgeBase | None = None,
        ctx: AuthContext | None = None,
        labels: Sequence[str] = (),
    ) -> None:
        """Save these files as editions of one document, oldest first."""
        asked = change(name, files)
        for file, label in zip(asked.groups[0].files, labels, strict=False):
            file.label = label
        async with self.factory() as db:
            service = DocumentGroupService(db)
            kb_id, ctx = (kb or self.kb).id, ctx or self.ctx
            preview = await service.preview(ctx, kb_id, asked)
            await service.save(ctx, kb_id, confirmed(preview, asked))
            await db.commit()

    async def found(self, limit: int = 5, **more: object) -> list[str]:
        """What a search of the base returns, best first."""
        results = await self.service.retrieve(
            "when must the hall be cleared",
            self.kb.collection_name,
            scope=self.scope(),
            limit=limit,
            **more,  # type: ignore[arg-type]
        )
        return [result.content for result in results]
