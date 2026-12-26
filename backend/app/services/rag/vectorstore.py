import logging
from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator, Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any
from uuid import UUID

from pydantic import JsonValue, TypeAdapter

# Registers every model table on `Base.metadata`, which `list_collections` judges a
# `rag_` table against and `_table` refuses a collection name against. Another import
# already reaches the models today; this one says the store depends on it, rather than
# leaving that to a chain belonging to a different concern. On an empty metadata both
# answers invert silently: the listing reports the tracking table as a collection, and
# a caller may drop it.
import app.db.models  # noqa: F401
from app.core.blocking import run_blocking_settled
from app.core.exceptions import NotFoundError
from app.db.base import Base
from app.db.locks import LockScope, hold_name
from app.db.vector_tables import (
    RAG_SAFE_TO_DATE_FN,
    VECTOR_CONTENT_HASH_INDEX_SUFFIX,
    VECTOR_DOCDATE_INDEX_SUFFIX,
    VECTOR_DOCTYPE_INDEX_SUFFIX,
    VECTOR_FILENAME_INDEX_SUFFIX,
    VECTOR_INDEX_SUFFIX,
    VECTOR_KB_INDEX_SUFFIX,
    VECTOR_ORG_INDEX_SUFFIX,
    VECTOR_ORGUNIT_INDEX_SUFFIX,
    VECTOR_PARENT_INDEX_SUFFIX,
    VECTOR_SOURCE_INDEX_SUFFIX,
    VECTOR_SOURCE_PATH_INDEX_SUFFIX,
    VECTOR_TABLE_PREFIX,
    VectorScope,
    VectorWriterKind,
    is_runtime_vector_table,
    validate_collection_name,
)
from app.repositories import (
    collection_teardown_repo,
    knowledge_base_repo,
    rag_document_group_repo,
    rag_document_repo,
)
from app.schemas.rag import RAGDocumentItem, RAGDocumentList
from app.schemas.token_pricing import TokenPricing
from app.services.rag._embedding_text import EMBEDDING_TEXT_VERSION, embedding_text
from app.services.rag.activity import capture_calls
from app.services.rag.editions import KnownDocument, OlderEdition, older_editions
from app.services.rag.filters import (
    AppScope,
    DocumentSelection,
    RetrievalQuery,
    RetrievalScope,
    TenantScope,
)
from app.services.rag.models import (
    CollectionInfo,
    Document,
    DocumentChunk,
    DocumentInfo,
    DocumentPageChunk,
    SearchResult,
    StoredChunk,
    VectorDocumentId,
)
from app.services.rag.overlay import active_overlay
from app.services.rag.vector_limits import HNSW_MAX_VECTOR_DIM

logger = logging.getLogger(__name__)


class KnowledgeBaseRemovedError(NotFoundError):
    """The base, the tracked document or the table is going; no chunks were inserted."""


def _document_is_unaddressed(doc: DocumentInfo) -> bool:
    """Whether this document may be matched by its *name* alone.

    Only one that does not already claim an address of its own. A file uploaded
    through the browser stores its filename as its `source_path`, so the two
    agree and it stays reachable by name - which is what the filename fallback is
    for: a document uploaded once and later synced from the folder it came from
    should be replaced rather than duplicated.

    A document that names a *different* address is a different document, and
    matching it by basename loses one of them. An S3 bucket holding
    `a/readme.md` and `b/readme.md` is the case: the second key found the first's
    document by name, so equal contents skipped it and unequal contents replaced
    the first - either way a first sync could not keep both, silently (#990). The
    same collision existed for two local files of the same name in different
    directories.
    """
    stored_path = str((doc.additional_info or {}).get("source_path") or "")
    return not stored_path or stored_path == doc.filename


_PORTABLE_CHUNK_METADATA = TypeAdapter(dict[str, JsonValue])


class BaseVectorStore(ABC):
    supports_knowledge_overlay = False

    @abstractmethod
    async def _ensure_collection(self, name: str) -> None:
        """Create the collection's backing objects if they do not already exist.

        `create_collection` below is the one concrete method every subclass
        shares, and it calls this; declaring it abstract here is what makes a
        subclass that forgets to implement it fail at class definition rather
        than at the first `create_collection` call.
        """

    @abstractmethod
    async def insert_document(
        self,
        collection_name: str,
        document: Document,
        scope: VectorScope,
        *,
        refresh_attempt: int | None = None,
    ) -> None:
        """Write a document's chunks, stamped with the collection's tenant and base.

        `scope` is the knowledge base's own (`KnowledgeBase.vector_scope`), passed
        in by the ingester that resolved the base: its tenant - its organization
        for an org base, `None` for an app-scoped one every organization reads or
        a collection no knowledge base claims (#1684) - and the base itself
        (#2537). Both are recorded on every chunk, so the shared runtime table (a
        collection name is not unique) can be scoped per base afterwards.
        """

    @abstractmethod
    async def search(
        self,
        collection_name: str,
        query: str,
        query_filter: RetrievalQuery,
        limit: int = 4,
    ) -> list[SearchResult]:
        """Nearest chunks, restricted by the composed scope AND business filters.

        `query_filter` carries the server-trusted `RetrievalScope` (the mandatory
        tenant conjunct, or the explicit unscoped maintenance marker) and the
        caller-supplied `RetrievalFilters`. The store ANDs every restriction into
        the backend query before top-k, so a selective filter cannot leak an
        out-of-scope row and top-k is computed over already-restricted rows.
        """

    @abstractmethod
    async def resolve_scope(self, name: str, organization_id: UUID | None) -> VectorScope:
        """The scope a search of this collection reads its rows under (#1684, #2537).

        The retrieval service resolves it from the collection for the searching
        organization and hands it to `search`; see the `PgVectorStore`
        implementation for the semantics.
        """

    async def older_editions(
        self, collection_name: str, scope: RetrievalScope
    ) -> tuple[OlderEdition, ...]:
        """The stored documents a normal search of this scope leaves out for a newer edition.

        Asked on every search rather than kept as a flag on the chunks: chunks and
        document rows are not written in one transaction, and a missed update would
        leave a document with two current editions or none. A store that keeps no
        record of editions has none.
        """
        return ()

    async def known_documents(
        self, collection_name: str, scope: RetrievalScope
    ) -> tuple[KnownDocument, ...]:
        """The stored documents this scope reads, by the names somebody may ask for them.

        Never one outside the scope, `authorized_document_ids` included: what is
        found here is named back to whoever asked. A store that keeps no record of
        its documents' names knows none.
        """
        return ()

    @abstractmethod
    async def delete_collection(self, collection_name: str) -> None:
        pass

    @abstractmethod
    async def delete_document(
        self, collection_name: str, document_id: str, scope: VectorScope
    ) -> None:
        """Remove one document's chunks, only within the knowledge base's tenant.

        `scope` confines the delete to the rows of its tenant filed under that
        base, plus the document's own unfiled rows of the tenant - even for a
        base that reads no unfiled rows, since the document is named by its own
        id (#2537). So a collection name shared across tenants (#1684) or across
        same-tenant bases cannot have one delete another's document.
        """

    @abstractmethod
    async def delete_knowledge_base_chunks(
        self,
        collection_name: str,
        knowledge_base_id: UUID,
        *,
        vector_document_ids: list[str] | None = None,
        unfiled_of: VectorScope | None = None,
    ) -> None:
        """Remove the chunks filed under a deleted knowledge base, or a cleared one.

        For a base deleted while another base still holds its collection name, so
        the shared table is kept (#913): the chunks filed under it are no longer
        read by any scope, and nothing else would ever remove them (#2537). Only
        filed chunks: an unfiled one cannot be attributed to this base and stays
        matched by its tenant. A missing table is a no-op, so a retry is safe.

        `vector_document_ids` narrows it to those documents' chunks, for a base
        that is kept and may hold documents uploaded since (#2560). With them,
        `unfiled_of` also takes those documents' unfiled chunks within its tenant:
        the unfiled document rows the base took went with it, when no other base
        on the name takes them (#2560). It has no effect without the ids.
        """

    @abstractmethod
    async def set_source_revision(
        self, collection_name: str, *, document_id: str, revision: str, scope: VectorScope
    ) -> None:
        """Set `source_revision` on every chunk of one document, within `scope`.

        A document outside the scope, or a missing collection, is left alone.
        """

    @abstractmethod
    async def set_filenames(
        self, collection_name: str, *, names: Mapping[str, str], scope: VectorScope
    ) -> None:
        """Set `filename` on every chunk of each document in `names`, within `scope`.

        `names` maps a document id to its name. One statement for the lot; chunks
        already carrying the name are not rewritten. A document outside the scope,
        or a missing collection, is left alone.
        """

    @abstractmethod
    async def restamp_documents_to_untagged(
        self, collection_name: str, tenant: UUID, knowledge_base_id: UUID
    ) -> None:
        """Strip an organization's tag off a base's own rows, making them untagged.

        Used by an organization purge for a personal base the `SET NULL` orphans:
        its `vector_tenant` flips to `None` while its rows stay stamped with the
        deleted organization, so they must be re-stamped to untagged to match the
        `None` read scope again (#1684). They are filed under the base in the same
        write: an unfiled chunk with no tenant is the app scope's, so untagging
        alone would hand the person's chunks to a same-named app-scoped base, and
        hide them from the person's own base, which takes no unfiled chunks
        (#2537). Scoped to the base's *surviving* documents,
        resolved from `rag_documents` inside the one update statement, *and* to
        `tenant`'s tag - so a shared runtime table's other tenants, the deleted
        org's own torn-down residual rows, and a document deleted before this runs
        are all left alone. Resolving the survivor set in the same statement rather
        than from a list read earlier closes the window in which a document deleted
        between the read and the update would be un-deleted here (#1684). A base with
        no surviving documents or a missing table is a no-op, so the durable
        cleanup's retry is safe.
        """

    @abstractmethod
    async def get_collection_info(
        self,
        collection_name: str,
        scope: VectorScope,
        organization_id: UUID | None = None,
    ) -> CollectionInfo:
        pass

    @abstractmethod
    async def list_collections(self) -> list[str]:
        pass

    @abstractmethod
    async def get_documents(self, collection_name: str, scope: VectorScope) -> list[DocumentInfo]:
        """Every document the scope holds in a collection.

        `scope` confines the listing to one base's rows on a shared runtime table
        (#1684, #2537); `VectorScope(tenant=None)` lists the untagged,
        deployment-wide rows.
        """

    @abstractmethod
    async def get_document_chunks(
        self, collection_name: str, document_id: str, scope: VectorScope
    ) -> list[DocumentChunk]:
        """Every stored chunk of one document, in document order.

        Document order means (page_num, chunk_num) ascending - the order the
        splitter produced them - so callers can reconstruct what the parse
        looked like. An unknown document or collection is an empty list.

        `scope` confines the read to one base's rows, so a shared collection
        name does not expose another tenant's or base's chunks (#1684, #2537).
        """

    def iter_document_chunks(
        self, collection_name: str, document_id: str, scope: VectorScope
    ) -> AsyncGenerator[DocumentChunk]:
        """Bounded export reader; unsupported stores must refuse instead of loading all."""
        raise NotImplementedError("This vector store does not support streamed document exports")

    @abstractmethod
    async def probe_chunks(
        self, collection_name: str, scope: VectorScope, *, min_length: int, shortest: int
    ) -> list[StoredChunk]:
        """The stored chunks an embedding test re-embeds, with the vectors they were indexed at.

        Within `scope` - the base's own rows, so a shared collection name never lends
        another tenant's text to a test - the `shortest` chunks of at least
        `min_length` characters, plus the longest chunk, once each. Ties break by
        chunk id, so the same corpus gives the same pick. An unknown collection is
        an empty list.
        """

    @abstractmethod
    async def get_chunks_around(
        self,
        collection_name: str,
        document_id: str,
        scope: VectorScope,
        *,
        page_num: int,
        chunk_num: int,
        before: int,
        after: int,
    ) -> list[DocumentChunk]:
        """The chunk at one position in a document and its neighbours, in document order.

        At most `before` chunks preceding `(page_num, chunk_num)` and `after`
        following it, plus the chunk at that position when it still exists - a
        read bounded by position, so surrounding a match in a large document
        does not load the document (#1651). Scoped like `get_document_chunks`.
        """

    @abstractmethod
    async def distinct_metadata_values(
        self, collection_name: str, keys: list[str], scope: RetrievalScope
    ) -> dict[str, list[str]]:
        """Distinct in-scope values for whitelisted free-form metadata keys.

        Backs the filter-value facet so a caller can discover the corpus's
        author-supplied values (e.g. `organizational_unit`) rather than guessing.
        Tenant-scoped by the same `RetrievalScope` search carries, so it never
        reveals another organization's values, and empty for an absent collection.
        """

    async def get_document_list(self, collection_name: str, scope: VectorScope) -> RAGDocumentList:
        docs = await self.get_documents(collection_name, scope)
        return RAGDocumentList(
            items=[
                RAGDocumentItem(
                    document_id=doc.document_id,
                    filename=doc.filename,
                    filesize=doc.filesize,
                    filetype=doc.filetype,
                    chunk_count=doc.chunk_count,
                    additional_info=doc.additional_info,
                )
                for doc in docs
            ],
            total=len(docs),
        )

    async def find_existing_document(
        self,
        collection_name: str,
        *,
        source_path: str,
        content_hash: str,
        scope: VectorScope,
    ) -> DocumentInfo | None:
        """The stored document this file refers to, found by one precedence.

        `scope` is the knowledge base's own, passed in by the ingester that
        resolved it: the search is confined to the rows that base holds, so a
        collection name shared across tenants or bases cannot have one match,
        replace or delete another's document (#1684, #2537). This reference
        implementation gets that confinement for free, because `get_documents`
        already applies the scope.

        **One precedence, both answers about one document.** A `source_path`
        match anywhere in the collection beats a `filename` match anywhere in it,
        and a `content_hash` match is the last resort - the order the ingest
        applies to decide whether a file is already held.

        The id and the hash returned are the *same* document's, which is the
        invariant this exists to keep. Computed by two lookups with different
        rules they disagreed: one checked every document for a `source_path`
        match before falling back to `filename` while the other interleaved the
        two, so a caller compared a live file's hash against a different
        document's `content_hash` than the one it was about to replace - an
        unchanged file re-embedded on every sync, or a changed one skipped as
        current (#548). Returning one document forecloses that.

        This reference implementation reads the whole collection; `PgVectorStore`
        overrides it with an indexed lookup per key (#1102). Both answer `None`
        for no match - never an empty document, a stored hash of `""` included.
        """
        docs = await self.get_documents(collection_name, scope)
        filename = Path(source_path).name if source_path else ""
        by_filename: DocumentInfo | None = None
        by_hash: DocumentInfo | None = None
        for doc in docs:
            meta = doc.additional_info or {}
            if source_path and meta.get("source_path") == source_path:
                return doc
            if (
                by_filename is None
                and filename
                and doc.filename == filename
                and _document_is_unaddressed(doc)
            ):
                by_filename = doc
            if by_hash is None and content_hash and meta.get("content_hash") == content_hash:
                by_hash = doc
        return by_filename or by_hash

    async def document_ids_at(
        self, collection_name: str, *, source_path: str, scope: VectorScope
    ) -> list[str]:
        """Every stored document addressed exactly at `source_path`, in id order.

        Not `find_existing_document`, which answers one document and falls back
        to a name or a hash: what is asked here is everything the address holds,
        so that a document nothing tracks can be told apart from one a row does.
        This reference implementation reads the whole collection; `PgVectorStore`
        asks the index.
        """
        docs = await self.get_documents(collection_name, scope)
        return sorted(
            doc.document_id
            for doc in docs
            if (doc.additional_info or {}).get("source_path") == source_path
        )

    async def create_collection(self, name: str) -> None:
        """Make the collection's backing objects, refusing a name that cannot have any.

        The check is here as well as in `_table` because a subclass is free to
        implement `_ensure_collection` without building a table name, and this
        is the method a caller creating a collection reaches.

        Raises:
            BadRequestError: The name is malformed, too long, reserved, or one
                a model table already answers to - see
                :func:`app.db.vector_tables.validate_collection_name`.
        """
        validate_collection_name(name, metadata=Base.metadata)
        await self._ensure_collection(name)

    def _build_chunk_metadata(
        self,
        chunk: DocumentPageChunk,
        document: Document,
        scope: VectorScope,
        writer_kind: VectorWriterKind | None = None,
    ) -> dict[str, Any]:
        image_count = len(chunk.images) if chunk.image_count is None else chunk.image_count
        metadata: dict[str, Any] = {
            "page_num": chunk.page_num,
            "chunk_num": chunk.chunk_num,
            "has_images": image_count > 0,
            "image_count": image_count,
            **document.metadata.model_dump(),
        }
        # The tenant tag. `document.metadata.organization_id` already carries it in
        # the spread above for a caller that set it directly (a store caller with
        # no separate tenant argument to give, like a test seeding rows) - never
        # from parsed file content or an uploaded field, since `DocumentProcessor`
        # leaves it unset and only a trusted caller writes it (#1684). The scope's
        # tenant is an explicit override for a caller that resolved the
        # collection's own knowledge base separately from the `Document` it is
        # inserting - `IngestionService`, which mirrors it onto
        # `document.metadata.organization_id` itself before this is ever reached,
        # so the two cannot disagree in practice. Stored as text so
        # `metadata->>'organization_id'` - what every scoped query reads and what
        # the hash index is built on - compares against it directly. `None` on
        # both leaves the key out of the spread entirely, so the `IS NULL` scope
        # matches it.
        if scope.tenant is not None:
            metadata["organization_id"] = str(scope.tenant)
        # The base the chunk was ingested for (#2537), only ever from the scope:
        # `DocumentMetadata` has no such field, so no parsed or uploaded value can
        # reach the spread above. Absent with no base, which leaves the chunk
        # unfiled and matched by its tenant alone.
        if scope.knowledge_base_id is not None:
            metadata["knowledge_base_id"] = str(scope.knowledge_base_id)
        metadata["writer_kind"] = writer_kind or document.metadata.writer_kind
        # The rules the chunk was embedded under, so the probe rebuilds the same text.
        if chunk.dialect == "markdown":
            metadata["embedding_text"] = EMBEDDING_TEXT_VERSION
        return metadata

    def _sanitize_id(self, document_id: str) -> str:
        """Sanitize document_id to prevent filter injection."""
        return document_id.replace('"', "").replace("\\", "")

    def _group_documents(self, results: list[dict[str, Any]]) -> list[DocumentInfo]:
        doc_map: dict[str, dict[str, Any]] = {}
        for item in results:
            doc_id = item.get("parent_doc_id")
            metadata = item.get("metadata", {})
            if doc_id and doc_id not in doc_map:
                doc_map[doc_id] = {
                    "document_id": doc_id,
                    "filename": metadata.get("filename"),
                    "filesize": metadata.get("filesize"),
                    "filetype": metadata.get("filetype"),
                    "additional_info": {
                        "source_path": metadata.get("source_path", ""),
                        "content_hash": metadata.get("content_hash", ""),
                        "source_revision": metadata.get("source_revision", ""),
                        **(metadata.get("additional_info") or {}),
                    },
                    "chunk_count": 0,
                }
            if doc_id:
                doc_map[doc_id]["chunk_count"] += 1
        return [
            DocumentInfo(
                document_id=d["document_id"],
                filename=d.get("filename"),
                filesize=d.get("filesize"),
                filetype=d.get("filetype"),
                chunk_count=d["chunk_count"],
                additional_info=d.get("additional_info"),
            )
            for d in doc_map.values()
        ]


import json
from collections.abc import Awaitable, Callable
from itertools import batched

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.db.session import agent_vector_engine, vector_engine
from app.services.embedding_resolution import (
    EmbeddingKeySource,
    ResolvedEmbeddings,
    embeddings_for_collection,
)
from app.services.rag.config import EmbeddingsConfig, RAGSettings
from app.services.rag.embeddings import EmbeddingService

# How a store learns which model a collection embeds with. Async because the
# answer lives in the database, injected so the template's store never imports
# platform policy. The organization scopes resolution to the right tenant when a
# collection name is shared, and is None where the caller has none in hand (#913).
EmbeddingResolver = Callable[[str, UUID | None], Awaitable[ResolvedEmbeddings | None]]

# How many chunks go into one `INSERT`. The statement used to run once per chunk,
# so a 200-page PDF at the default `chunk_size` was one to three thousand
# sequential round trips inside one open transaction - a second or two on a local
# socket, five to fifteen against a managed Postgres at 3-5ms (#950).
#
# Batched rather than one statement for the whole document, because the parameter
# list is held in memory and each row carries an embedding rendered as text: at
# 3072 dimensions that is tens of kilobytes a row, so three thousand of them in
# one statement is a parameter list measured in hundreds of megabytes.
_CHUNK_INSERT_BATCH = 200


# The free-form metadata keys the facet read may return distinct values for.
# Whitelisted because the key name is interpolated into SQL (the values are not).
_FACET_KEYS: frozenset[str] = frozenset({"organizational_unit", "source", "document_type"})


def _vector_scope_clause(scope: VectorScope, *, prefix: str = "") -> tuple[str, dict[str, Any]]:
    """The conjunct confining a query to one scope's chunks, and its bound params.

    The tenant rule (#1684): every chunk carries the tenant it was ingested for
    in `metadata->>'organization_id'`, and a scope reads only its own tenant's -
    `IS NULL` for a deployment-wide tenant, deliberately not a dropped predicate,
    which would read and delete across every tenant.

    The base rule (#2537), when the scope names a knowledge base: the tenant
    alone cannot tell an app-scoped base from a personal base outside any
    organization, nor an organization's base from a personal one in it, so a
    chunk filed under the base (`metadata->>'knowledge_base_id'`) matches, a
    chunk filed under another base never does, and an unfiled one matches only
    when the scope `takes_unfiled` - the rule
    `rag_document_repo.in_collection_scope` applies to document rows. The tenant
    rule still holds for a filed chunk: a base's chunks carry its tenant, and a
    chunk that does not - a document deleted before an organization purge
    re-stamped the base's survivors - stays out rather than coming back.

    Built from literals alone; every value is bound, under `prefix` so a caller
    composing it with other conjuncts can keep the names apart.
    """
    if scope.tenant is None:
        tenant_clause, params = "(metadata->>'organization_id') IS NULL", {}
    else:
        tenant_clause = f"(metadata->>'organization_id') = :{prefix}org"
        params = {f"{prefix}org": str(scope.tenant)}
    unfiled = "(metadata->>'knowledge_base_id') IS NULL"
    if scope.operator_unfiled_only:
        unfiled += " AND (metadata->>'writer_kind') = 'operator'"
    if scope.knowledge_base_id is None:
        if scope.operator_unfiled_only:
            return f"{tenant_clause} AND ({unfiled})", params
        return tenant_clause, params
    if scope.additional_knowledge_base_ids:
        filed = f"(metadata->>'knowledge_base_id') = ANY(:{prefix}kbs)"
        params[f"{prefix}kbs"] = [
            str(kb) for kb in (scope.knowledge_base_id, *scope.additional_knowledge_base_ids)
        ]
    else:
        filed = f"(metadata->>'knowledge_base_id') = :{prefix}kb"
        params[f"{prefix}kb"] = str(scope.knowledge_base_id)
    if scope.takes_unfiled:
        filed = (
            f"({filed} OR ({unfiled}))"
            if scope.operator_unfiled_only
            else f"({filed} OR {unfiled})"
        )
    return f"{tenant_clause} AND {filed}", params


def _scope_conjuncts(scope: RetrievalScope) -> tuple[list[str], dict[str, Any]]:
    """The mandatory server-trusted conjuncts for a scope (tenant + FA-037 slot).

    A `TenantScope` contributes the mandatory tenant conjunct as an equality; an
    `AppScope` contributes it as `IS NULL`, since an app-scoped ingest stamps no
    tenant onto its rows (#1688) - the two are mutually exclusive, so a row
    matches at most one. A scope naming its knowledge base narrows that to the
    base's own chunks (#2537, `_vector_scope_clause`). Either way, when the
    authorization slot is populated, the per-document restriction is added too.
    The unscoped maintenance marker contributes nothing. Every value is bound.
    """
    conjuncts: list[str] = []
    params: dict[str, Any] = {}
    authz: frozenset[VectorDocumentId] | None = None
    if isinstance(scope, TenantScope | AppScope):
        clause, params = _vector_scope_clause(scope.vectors(), prefix="scope_")
        conjuncts.append(clause)
        authz = scope.authorized_document_ids
    if authz is not None:
        if authz:
            # Intersected with any business parent_doc_id (both are AND
            # conjuncts), so an id outside the authorized set matches nothing.
            conjuncts.append("parent_doc_id = ANY(:scope_authz)")
            params["scope_authz"] = list(authz)
        else:
            # Populated-but-empty => match nothing (empty-denies-all). Never
            # conflated with None, which leaves the slot unapplied.
            conjuncts.append("FALSE")
    return conjuncts, params


def _retrieval_conjuncts(query_filter: RetrievalQuery) -> tuple[list[str], dict[str, Any]]:
    """Translate a composed scope+filters object into bound SQL conjuncts.

    Every value is a bound parameter; the only literals are the fixed metadata
    key names and the `rag_safe_to_date` helper name, so nothing caller-supplied
    is interpolated. Semantics: OR within a multi-value field (`= ANY(:list)`),
    AND across fields and against the scope. This is the pgvector mapping of the
    backend-neutral contract; another store owns its own translation.
    """
    conjuncts, params = _scope_conjuncts(query_filter.scope)

    filters = query_filter.filters
    if filters.source is not None:
        conjuncts.append("metadata->>'source' = ANY(:f_source)")
        params["f_source"] = list(filters.source)
    if filters.document_type is not None:
        conjuncts.append("metadata->>'document_type' = ANY(:f_doctype)")
        params["f_doctype"] = list(filters.document_type)
    if filters.organizational_unit is not None:
        conjuncts.append("metadata->>'organizational_unit' = ANY(:f_orgunit)")
        params["f_orgunit"] = list(filters.organizational_unit)
    if filters.date_from is not None:
        # A row whose doc_date is missing or malformed yields NULL here, so the
        # comparison is NULL and the row fails closed - excluded from a date
        # filter rather than raising on a bad `::date` cast (FA-039 R7).
        conjuncts.append(f"{RAG_SAFE_TO_DATE_FN}(metadata->>'doc_date') >= :f_date_from")
        params["f_date_from"] = filters.date_from
    if filters.date_to is not None:
        conjuncts.append(f"{RAG_SAFE_TO_DATE_FN}(metadata->>'doc_date') <= :f_date_to")
        params["f_date_to"] = filters.date_to
    if filters.parent_doc_id is not None:
        conjuncts.append("parent_doc_id = :f_parent_doc_id")
        params["f_parent_doc_id"] = filters.parent_doc_id

    selection = query_filter.selection
    if selection.only is not None:
        named = "parent_doc_id = ANY(:sel_only)" if selection.only else "FALSE"
        if selection.only:
            params["sel_only"] = sorted(selection.only)
        conjuncts.append(f"({named} OR parent_doc_id IS NULL)" if selection.or_drafts else named)
    if selection.without:
        # A gap draft being checked has no document id, and `<> ALL` of a null is null.
        conjuncts.append(
            "(parent_doc_id IS NULL OR parent_doc_id <> ALL(CAST(:sel_without AS varchar[])))"
        )
        params["sel_without"] = sorted(selection.without)

    return conjuncts, params


def embedder_for(collection_name: str, resolved: ResolvedEmbeddings) -> EmbeddingService:
    """An embedder on one collection's model, provider and credential."""
    return EmbeddingService(
        settings=RAGSettings(embeddings_config=EmbeddingsConfig(model=resolved.model)),
        api_key=resolved.api_key,
        expected_dim=resolved.dim,
        # So a resolution that ended on an empty key says which key it tried, for
        # which collection, instead of advising an operator to set a variable they
        # may already have set.
        key_origin=resolved.describe(collection_name),
        base_url=resolved.base_url,
        keyless=resolved.key_source is EmbeddingKeySource.KEYLESS,
        require_usage=resolved.require_usage,
        pricing=resolved.pricing,
        provider=resolved.provider,
        aws_credentials=resolved.aws_credentials,
    )


class PgVectorStore(BaseVectorStore):
    """PostgreSQL + pgvector implementation.

    Uses the existing PostgreSQL database with pgvector extension.
    No additional Docker services needed.

    **The store borrows its engine; it never builds or disposes one.** It used
    to call `create_async_engine` in `__init__`, which gave every instance a
    private pool of `DB_POOL_SIZE + DB_MAX_OVERFLOW` connections: the API
    process ran three of them beside the application's own - the lifespan's,
    the knowledge capability's, and one per request when the lifespan's was
    absent - and a worker flow that forgot to dispose its own walked into
    Postgres `max_connections` at around two hundred uploads (#948, #12).
    Injection puts each of those decisions where it can be seen: the API and
    the CLI pass the process engine and dispose nothing, and a background job
    builds an engine for the job and disposes it with the job's own work.

    A pool is still worth having *within* a job: `insert_document` writes a
    document's chunks over one connection each, and a job runs in one event
    loop. Across jobs an engine is not shared, so its pool is bounded by the job
    that opened it.
    """

    supports_knowledge_overlay = True

    def __init__(
        self,
        settings: RAGSettings,
        embedding_service: EmbeddingService,
        resolver: EmbeddingResolver,
        *,
        engine: AsyncEngine,
    ):
        self.settings = settings
        self.embedder = embedding_service
        self.dim = settings.embeddings_config.dim
        # Which model - and whose key - one collection embeds with. Required,
        # and deliberately not defaulted: it used to default to None, and the
        # one construction that forgot it - the worker that ingests every
        # uploaded document - silently ignored every collection's chosen key
        # and model for as long as nobody read the bill (#306). A collection
        # outside the KB table gets this store's own keyless embedder, which
        # refuses on first use - the resolver answering None rather than nobody
        # asking.
        self._resolver = resolver
        self._services: dict[
            tuple[str, str, str, str, str, EmbeddingKeySource, bool],
            tuple[TokenPricing | None, EmbeddingService],
        ] = {}
        self.async_session = async_sessionmaker(engine, expire_on_commit=False)

    def _table(self, name: str) -> str:
        """Get validated table name for a collection.

        The prefix comes from `app/db/vector_tables.py` because `alembic/env.py` has
        to recognise these names to keep them out of `alembic check` - a table created
        here exists in no model and no migration, and read as a table to drop (#288).

        The name is judged here rather than only in `create_collection`, because
        every method funnels through this one and two of them are destructive.
        `rag-drop documents --yes` reaches `delete_collection` with no knowledge
        base, no route and no permission between the operator and
        `DROP TABLE IF EXISTS` on the tracking table (#345), so a guard on the
        create path would not have been on that path. This one used to hold a
        laxer rule than `create_collection`'s - no length bound and no leading
        letter - which is how a name refused at creation reached SQL anyway
        (#368).

        Raises:
            BadRequestError: The name is malformed, too long, reserved, or one a
                model table already answers to.
        """
        validate_collection_name(name, metadata=Base.metadata)
        return f"{VECTOR_TABLE_PREFIX}{name}"

    async def _for_collection(
        self, name: str, organization_id: UUID | None = None
    ) -> tuple[EmbeddingService, int]:
        """The embedder and vector width this one collection uses.

        Cached per collection, target, credential and usage policy: an `EmbeddingService` holds an
        HTTP client, and rebuilding one per chunk would open a connection pool
        per page of a PDF. The collection is in the key because the service
        carries a `key_origin` naming it - two collections on the same key
        would otherwise share a client whose refusal names whichever of them
        embedded first. That bounds a long-lived store's cache by the number
        of collections it has embedded for rather than by the number of
        distinct credentials; each entry builds its `OpenAI` client lazily, so
        a collection only ever read costs an object and no socket.

        The recorded width wins over the catalog's: the table was created at
        that number.
        """
        resolved = await self._resolver(name, organization_id)
        if resolved is None:
            return self.embedder, self.dim
        # Bedrock closes its client after each operation. Resolve its current
        # regional credentials every time without keeping a second copy in this cache.
        if resolved.provider == "bedrock":
            return embedder_for(name, resolved), resolved.dim
        # A collection moved to another provider must not be answered by a client
        # built for the old one, so the provider is part of the key.
        cache_key = (
            name,
            resolved.model,
            resolved.provider,
            resolved.api_key,
            resolved.base_url,
            resolved.key_source,
            resolved.require_usage,
        )
        cached = self._services.get(cache_key)
        if cached is None or cached[0] != resolved.pricing:
            # Keep one client at this target; price edits must replace its metering.
            cached = resolved.pricing, embedder_for(name, resolved)
            self._services[cache_key] = cached
        return cached[1], resolved.dim

    @staticmethod
    def _distance_expr(dim: int) -> str:
        """The expression the index is built on, and searches must match.

        pgvector's HNSW takes at most 2000 dimensions on a `vector` column but
        4000 on `halfvec`, so anything wider is indexed and compared at half
        precision. That is pgvector's own answer for wide embeddings, and the
        alternative is not full precision - it is no index at all.

        Building the index on one expression and ordering by another silently
        costs the index, so both come from here.
        """
        if dim > HNSW_MAX_VECTOR_DIM:
            return f"(embedding::halfvec({dim}))"
        return "embedding"

    async def resolve_scope(self, name: str, organization_id: UUID | None) -> VectorScope:
        """The scope a search of this collection reads its rows under (#1684, #2537).

        Only the search path uses this, and only when the caller carries an
        organization - an agent run - which has one that is never None. It maps
        that organization to the one knowledge base the caller may read for this
        name (its organization's own where a name is shared, an app-scoped base as
        the deployment-wide fallback, #913) and returns that base's vector scope:
        its tenant - its organization for an org base, `None` for an app-scoped
        one every organization reads - and the base itself, so a same-named base
        of the same tenant stays out (#2537). A collection no base claims is the
        deployment-wide tenant alone.

        `None` in short-circuits to the deployment-wide tenant: a caller with no
        organization - the CLI's `rag-search` - must not be handed whichever
        organization's base a name-only lookup happened to match first. Every
        other path is handed the exact scope of the knowledge base it already
        resolved, rather than resolving one from a name.
        """
        if organization_id is None:
            return VectorScope(tenant=None, operator_unfiled_only=True)
        resolved = await self._resolver(name, organization_id)
        return (
            resolved.vector_scope
            if resolved is not None
            else VectorScope(tenant=None, operator_unfiled_only=True)
        )

    async def _ensure_collection(self, name: str) -> None:
        """Create the collection table and indexes under a per-name DDL lock."""
        table = self._table(name)
        _, dim = await self._for_collection(name)
        operator_class = "halfvec_cosine_ops" if dim > HNSW_MAX_VECTOR_DIM else "vector_cosine_ops"
        async with self.async_session() as session:
            # IF NOT EXISTS can still race on PostgreSQL's catalog uniqueness.
            # This transaction must not reacquire COLLECTION_TEARDOWN: an unfiled
            # writer already holds that name on its separate insertion session.
            await hold_name(session, LockScope.COLLECTION_DDL, name)
            await session.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            await session.execute(
                text(f"""
                CREATE TABLE IF NOT EXISTS {table} (
                    id VARCHAR(100) PRIMARY KEY,
                    parent_doc_id VARCHAR(100),
                    content TEXT,
                    embedding vector({dim}),
                    metadata JSONB DEFAULT '{{}}'::jsonb
                )
            """)
            )
            await session.execute(
                text(f"""
                CREATE INDEX IF NOT EXISTS {table}{VECTOR_INDEX_SUFFIX}
                ON {table} USING hnsw ({self._distance_expr(dim)} {operator_class})
            """)
            )
            # The keys `find_existing_document` looks a document up by; without
            # them that check is a full read of the runtime table (#1102).
            #
            # `hash`, not btree: the lookups are equality only, and a btree entry
            # is capped near 2700 bytes - so a btree on `source_path` fails the
            # index-row-size limit the moment a document carries a path longer
            # than that (they are unbounded - `s3://`, `gdrive://`, a deep key -
            # and `RAGDocument.source_path` is a hash index for the same reason),
            # which would fail every ingest into the collection. Hashing the
            # value has no such ceiling. `IF NOT EXISTS` so this is idempotent;
            # `0058_backfill_rag_lookup_indexes` backfills the collections that
            # predate it.
            for suffix, key in (
                (VECTOR_SOURCE_PATH_INDEX_SUFFIX, "source_path"),
                (VECTOR_FILENAME_INDEX_SUFFIX, "filename"),
                (VECTOR_CONTENT_HASH_INDEX_SUFFIX, "content_hash"),
                # The tenant key every row-level op scopes by (#1684), plus the
                # FA-039 equality filter dimensions. Same hash-index shape and
                # reasoning as the lookup keys above: equality only, a value may
                # be unbounded in length, and `0086_scope_rag_rows_by_org`
                # backfills the collections created before `organization_id`
                # existed.
                (VECTOR_ORG_INDEX_SUFFIX, "organization_id"),
                (VECTOR_SOURCE_INDEX_SUFFIX, "source"),
                (VECTOR_DOCTYPE_INDEX_SUFFIX, "document_type"),
                (VECTOR_ORGUNIT_INDEX_SUFFIX, "organizational_unit"),
            ):
                await session.execute(
                    text(
                        f"CREATE INDEX IF NOT EXISTS {table}{suffix} "
                        f"ON {table} USING hash ((metadata->>'{key}'))"
                    )
                )
            # The document key the per-document reads and deletes filter by
            # (#2552); `0252_index_rag_parent_doc_id` says why it is plain and
            # builds it on collections that predate it.
            await session.execute(
                text(
                    f"CREATE INDEX IF NOT EXISTS {table}{VECTOR_PARENT_INDEX_SUFFIX} "
                    f"ON {table} (parent_doc_id)"
                )
            )
            # The base key the scope narrows to (#2537). A btree rather than a hash:
            # the value is a UUID, so bounded, and one table usually holds a
            # handful of bases - a hash bucket of one value grows an overflow
            # chain every insert walks, where a btree deduplicates it. It also
            # answers the `IS NULL` arm of an unfiled-chunk scope.
            # `0180_stamp_rag_rows_by_base` builds it on collections that predate it.
            await session.execute(
                text(
                    f"CREATE INDEX IF NOT EXISTS {table}{VECTOR_KB_INDEX_SUFFIX} "
                    f"ON {table} ((metadata->>'knowledge_base_id'))"
                )
            )
            # The date dimension is a range, so a partial btree on the identical
            # safe expression the WHERE predicate uses, `WHERE` the result is
            # non-NULL - so the index build cannot raise on a bad legacy row
            # (FA-039 R7). `rag_safe_to_date` is created by the prerequisite
            # migration, which must have run before any collection is ensured.
            await session.execute(
                text(
                    f"CREATE INDEX IF NOT EXISTS {table}{VECTOR_DOCDATE_INDEX_SUFFIX} "
                    f"ON {table} (({RAG_SAFE_TO_DATE_FN}(metadata->>'doc_date'))) "
                    f"WHERE {RAG_SAFE_TO_DATE_FN}(metadata->>'doc_date') IS NOT NULL"
                )
            )
            await session.commit()

    async def _collection_exists(self, name: str) -> bool:
        """Return True if the backing table for a collection exists."""
        table = self._table(name)
        async with self.async_session() as session:
            result = await session.execute(
                text(
                    "SELECT 1 FROM information_schema.tables "
                    "WHERE table_name = :table AND table_schema = 'public'"
                ),
                {"table": table},
            )
            return result.scalar() is not None

    async def insert_document(
        self,
        collection_name: str,
        document: Document,
        scope: VectorScope,
        *,
        refresh_attempt: int | None = None,
    ) -> None:
        """Write a document's chunks, a batch of rows per statement.

        One statement per `_CHUNK_INSERT_BATCH` chunks rather than one per chunk:
        SQLAlchemy takes a list of parameter dictionaries and issues an
        `executemany`, which asyncpg pipelines. What that replaces is a Python
        loop of sequential round trips inside one open transaction, holding a
        connection while it waited - and the number of them scaled with the
        document, so the worst case was a long PDF against the slowest database
        (#950).

        **Each batch's rows are built inside the loop, not before it.** The
        embedding is rendered as text here, and at 3072 dimensions that is tens
        of kilobytes a row - so materialising every row first would hold a
        three-thousand-chunk document's parameters, better than 100MB of live
        strings, on top of the float vectors already in hand. Batching the
        statements and not the rows would have bounded what asyncpg receives
        while leaving the worker's memory exactly where it was.
        """
        table = self._table(collection_name)
        if not document.chunked_pages:
            raise ValueError("Document has no chunked pages.")
        # `scope` is the knowledge base's own, passed in by the ingester that
        # resolved it; it is stamped on every chunk so the shared runtime table
        # can be scoped per tenant (#1684) and per base (#2537) afterwards.
        embedder, _ = await self._for_collection(collection_name)
        async with capture_calls(
            "embedding", organization_id=scope.tenant, knowledge_base_id=scope.knowledge_base_id
        ):
            vectors = await run_blocking_settled(embedder.embed_document, document)
        statement = text(f"""
            INSERT INTO {table} (id, parent_doc_id, content, embedding, metadata)
            VALUES (:id, :parent_doc_id, :content, :embedding, :metadata)
            ON CONFLICT (id) DO UPDATE SET content = :content, embedding = :embedding, metadata = :metadata
        """)
        async with self.async_session() as session:
            if scope.knowledge_base_id is None:
                # No base row to hold, and a CLI sync has no tracking row either, so
                # the name is what a last holder's teardown waits on before it asks
                # the table what is in it (#2747). Taken first, as a teardown takes it.
                if not await collection_teardown_repo.hold_unreserved(session, collection_name):
                    raise KnowledgeBaseRemovedError(
                        message="The collection is being deleted",
                        details={"collection": collection_name},
                    )
            # In this transaction, before the rows: see `hold_key_share` (#2561).
            elif not await knowledge_base_repo.hold_key_share(session, scope.knowledge_base_id):
                raise KnowledgeBaseRemovedError(
                    message="The knowledge base was deleted while this file was being indexed",
                    details={
                        "collection": collection_name,
                        "knowledge_base_id": str(scope.knowledge_base_id),
                    },
                )
            writer_kind = document.metadata.writer_kind
            row_id = document.metadata.rag_document_id
            if refresh_attempt is not None and (
                row_id is None
                or await rag_document_repo.get_superseded(
                    session,
                    collection_name=collection_name,
                    vector_document_id=document.id,
                    keep_id=row_id,
                )
            ):
                raise KnowledgeBaseRemovedError(
                    message="The index no longer belongs to this document alone"
                )
            if row_id is not None:
                recorded_kind = await rag_document_repo.hold_for_vector_write(
                    session,
                    row_id,
                    collection=collection_name,
                    knowledge_base_id=scope.knowledge_base_id,
                    refresh=(document.id, refresh_attempt) if refresh_attempt is not None else None,
                    expected_attempt=document.metadata.ingestion_attempt,
                )
                if recorded_kind is None:
                    raise KnowledgeBaseRemovedError(
                        message="The document was cleared while this file was being indexed",
                        details={"collection": collection_name},
                    )
                writer_kind = recorded_kind
            # The target locks remain held through creation and the chunk commit, so
            # a completed teardown cannot be followed by an empty replacement.
            await self._ensure_collection(collection_name)
            if refresh_attempt is not None:
                # The delete and every insert share one transaction. Readers
                # see either the old chunks or the complete replacement.
                await hold_name(session, LockScope.VECTOR_DOCUMENT, document.id)
                clause, params = _vector_scope_clause(scope)
                old = await session.execute(
                    text(f"""
                        WITH removed AS (
                            DELETE FROM {table} WHERE parent_doc_id = :doc_id AND {clause}
                            RETURNING metadata->>'doc_date' AS doc_date
                        )
                        SELECT doc_date FROM removed LIMIT 1
                    """),
                    {"doc_id": document.id, **params},
                )
                previous = old.first()
                if previous is None:
                    # An ordinary replacement can remove the vectors before
                    # retiring their tracking row. Never recreate them here.
                    raise KnowledgeBaseRemovedError(message="The indexed document was replaced")
                document.metadata.doc_date = previous.doc_date
            for batch in batched(
                enumerate(document.chunked_pages), _CHUNK_INSERT_BATCH, strict=False
            ):
                await session.execute(
                    statement,
                    [
                        {
                            "id": chunk.chunk_id,
                            "parent_doc_id": chunk.parent_doc_id,
                            "content": chunk.chunk_content,
                            "embedding": str(vectors[i]),
                            "metadata": json.dumps(
                                self._build_chunk_metadata(chunk, document, scope, writer_kind)
                            ),
                        }
                        for i, chunk in batch
                    ],
                )
            if refresh_attempt is not None and row_id is not None:
                # The row lock guards both writes. A second worker taking over
                # the same attempt sees DONE and cannot publish a different result.
                from app.services.rag_document import RAGDocumentService

                await RAGDocumentService(session).complete_ingestion(
                    str(row_id),
                    document.id,
                    chunk_count=len(document.chunked_pages),
                    replaced_document_id=None,
                    warnings=document.ingestion_warnings(),
                    attempt=refresh_attempt,
                )
            await session.commit()

    async def search(
        self,
        collection_name: str,
        query: str,
        query_filter: RetrievalQuery,
        limit: int = 4,
    ) -> list[SearchResult]:
        """Nearest chunks, restricted by scope AND business filters, absent = empty.

        A collection's table is created by its first ingest, so "no table" and
        "nothing indexed yet" are one state here - the same reasoning
        `get_collection_info` documents below. Without the check, searching a
        knowledge base nobody has uploaded to yet turned asyncpg's
        `UndefinedTableError` into a 500, and it is checked before embedding so
        an empty collection costs no embedding call either.

        `query_filter` carries the server-trusted `RetrievalScope` and the
        caller-supplied `RetrievalFilters`. Every restriction is applied in the
        SQL `WHERE` (not a Python post-filter), so top-k is computed over already
        restricted rows. The tenant conjunct is mandatory for a `TenantScope`
        (`metadata->>'organization_id' = :scope_org`) or an `AppScope`
        (`... IS NULL`), narrowed to the scope's knowledge base when it names one
        (#2537), and absent only for the explicit unscoped maintenance marker.
        `query_filter.organization_id` also scopes which tenant's knowledge base
        the query embeds through, so a name shared across organizations does not
        embed on another tenant's key (#913).
        """
        table = self._table(collection_name)
        overlay = active_overlay()
        documents = () if overlay is None else overlay.matching(collection_name, query_filter)
        exists = await self._collection_exists(collection_name)
        if not exists and not documents:
            return []
        embedder, dim = await self._for_collection(collection_name, query_filter.organization_id)
        overlay_params: dict[str, str] = {}
        async with capture_calls(
            "search_embedding",
            organization_id=query_filter.organization_id,
            knowledge_base_id=query_filter.scope.knowledge_base_id
            if isinstance(query_filter.scope, (AppScope, TenantScope))
            else None,
        ):
            if documents:
                if any(
                    (
                        doc.embedding_model is not None
                        and doc.embedding_model != embedder.provider.model
                    )
                    or (doc.embedding_dim is not None and doc.embedding_dim != dim)
                    for doc in documents
                ):
                    assert overlay is not None
                    overlay.failed = True
                    raise ValueError(
                        "The embedding model changed since the knowledge check was confirmed"
                    )
                vectors = await run_blocking_settled(
                    embedder.embed_query_and_chunks,
                    query,
                    [embedding_text(doc.content, EMBEDDING_TEXT_VERSION) for doc in documents],
                )
                if len(vectors) != len(documents) + 1 or any(
                    len(vector) != dim for vector in vectors
                ):
                    assert overlay is not None
                    overlay.failed = True
                    raise ValueError("The knowledge overlay's embedding dimensions do not match")
                query_vector = vectors[0]
            else:
                query_vector = await run_blocking_settled(embedder.embed_query, query)

        conjuncts, filter_params = _retrieval_conjuncts(query_filter)
        where_clause = f"WHERE {' AND '.join(conjuncts)}" if conjuncts else ""
        # The query vector has to be cast the same way the column is, or Postgres
        # compares a halfvec against a vector and refuses the operator outright.
        query_expr = f"(:query_vec)::halfvec({dim})" if dim > HNSW_MAX_VECTOR_DIM else ":query_vec"
        params: dict[str, Any] = {
            "query_vec": str(query_vector),
            "limit": limit,
            **filter_params,
        }

        distance = self._distance_expr(dim)
        if documents:
            physical_table = table
            candidates = []
            if exists:
                candidates.append(
                    f"(SELECT content, parent_doc_id, metadata, embedding, NULL::uuid AS overlay_token FROM {physical_table} {where_clause} ORDER BY {distance} <=> {query_expr} LIMIT :limit)"
                )
            for index, (doc, vector) in enumerate(zip(documents, vectors[1:], strict=True)):
                candidates.append(
                    f"SELECT :overlay_content_{index} AS content, NULL::varchar AS parent_doc_id, CAST(:overlay_metadata_{index} AS jsonb) AS metadata, CAST(:overlay_vector_{index} AS vector({dim})) AS embedding, CAST(:overlay_token_{index} AS uuid) AS overlay_token"
                )
                overlay_params.update(
                    {
                        f"overlay_content_{index}": doc.content,
                        f"overlay_metadata_{index}": json.dumps(
                            {
                                "organization_id": str(doc.organization_id),
                                "filename": doc.title,
                                "source": "upload",
                                "document_type": "md",
                                "chunk_num": 0,
                            }
                        ),
                        f"overlay_vector_{index}": str(vector),
                        f"overlay_token_{index}": str(doc.token),
                    }
                )
            table = "(" + " UNION ALL ".join(candidates) + ") AS overlay_candidates"
            params.update(overlay_params)
        async with self.async_session() as session:
            await self._apply_search_tuning(session)
            if query_filter.selection != DocumentSelection():
                # Planned with the ids in hand. The plan Postgres would reuse for a
                # prepared statement compares every row with every id in turn, over a
                # second where thousands of editions are left out, and does not know
                # that one document's few rows are quicker read than searched for.
                await session.execute(
                    text("SELECT set_config('plan_cache_mode', 'force_custom_plan', true)")
                )
            # The distance as it is ordered by, so that it is worked out once per row:
            # `1 -` it here would read every candidate's vector a second time.
            result = await session.execute(
                text(f"""
                    SELECT content, parent_doc_id, metadata,
                           {distance} <=> {query_expr} AS distance{", overlay_token" if documents else ""}
                    FROM {table}
                    {where_clause}
                    ORDER BY {distance} <=> {query_expr}
                    LIMIT :limit
                """),
                params,
            )
            rows = result.fetchall()
        results = [
            SearchResult(
                content=row[0],
                score=1 - float(row[3]),
                similarity=1 - float(row[3]),
                metadata=row[2] if isinstance(row[2], dict) else json.loads(row[2]),
                parent_doc_id=row[1],
                overlay_token=row[4] if documents else None,
            )
            for row in rows
        ]
        # Re-sort by score: `hnsw.iterative_scan = 'relaxed_order'` does not
        # guarantee exact distance order, so the store orders the fetched rows
        # rather than trusting the scan's order (FA-039 H1).
        results.sort(key=lambda r: r.score, reverse=True)
        return results

    async def older_editions(
        self, collection_name: str, scope: RetrievalScope
    ) -> tuple[OlderEdition, ...]:
        if not isinstance(scope, TenantScope | AppScope) or scope.knowledge_base_id is None:
            return ()
        async with self.async_session() as session:
            files = await rag_document_group_repo.searchable_editions(
                session,
                collection_name=collection_name,
                knowledge_base_ids=(
                    scope.knowledge_base_id,
                    *scope.additional_knowledge_base_ids,
                ),
            )
        allowed = scope.authorized_document_ids
        return older_editions(
            file for file in files if allowed is None or file.vector_document_id in allowed
        )

    async def known_documents(
        self, collection_name: str, scope: RetrievalScope
    ) -> tuple[KnownDocument, ...]:
        if not isinstance(scope, TenantScope | AppScope):
            return ()
        async with self.async_session() as session:
            files = await rag_document_group_repo.known_documents(
                session, collection_name=collection_name, scope=scope.vectors()
            )
        allowed = scope.authorized_document_ids
        return tuple(
            file for file in files if allowed is None or file.vector_document_id in allowed
        )

    async def _apply_search_tuning(self, session: AsyncSession) -> None:
        """Tune HNSW recall for this search's transaction (FA-039 H1).

        `set_config(name, value, is_local=true)` is `SET LOCAL`, so the knobs
        apply to this search's transaction only and never leak to another
        statement or an unfiltered path on the same connection. Iterative index
        scan (pgvector >= 0.8) keeps the scan expanding past `ef_search` until it
        has `k` rows that pass the mandatory, selective tenant conjunct, bounded
        by `max_scan_tuples`; the raised `ef_search` is the fallback.

        The whole block runs inside a savepoint: on a pgvector older than 0.8
        `hnsw.iterative_scan` is an unknown GUC and setting it aborts the
        (sub)transaction, so the savepoint is rolled back and the search proceeds
        on defaults rather than failing. Set `hnsw_iterative_scan = false` to skip
        the unknown knobs entirely on such an image.
        """
        knobs: list[tuple[str, str]] = []
        if self.settings.hnsw_iterative_scan:
            knobs.append(("hnsw.iterative_scan", "relaxed_order"))
            knobs.append(("hnsw.max_scan_tuples", str(self.settings.hnsw_max_scan_tuples)))
        knobs.append(("hnsw.ef_search", str(self.settings.hnsw_ef_search)))
        try:
            async with session.begin_nested():
                for name, value in knobs:
                    await session.execute(
                        text("SELECT set_config(:name, :value, true)"),
                        {"name": name, "value": value},
                    )
        except Exception:
            logger.warning(
                "HNSW search tuning unavailable (iterative scan needs pgvector >= 0.8); "
                "searching on defaults",
                exc_info=True,
            )

    async def get_collection_info(
        self,
        collection_name: str,
        scope: VectorScope,
        organization_id: UUID | None = None,
    ) -> CollectionInfo:
        """Vector count for a collection, reporting an absent one as empty.

        A collection's table is created lazily by the first ingest, so "no table"
        and "nothing indexed yet" are the same state in this design - which is
        why this reports zero rather than raising. It used to run the COUNT
        unconditionally and let asyncpg's `UndefinedTableError` become a 500,
        so asking about a knowledge base nobody had uploaded to yet looked like
        the server breaking. `get_documents` has always answered the same
        question with an empty list; its comment claimed this method already did
        the same, and now it does.

        `organization_id` scopes the width lookup to the caller's own knowledge
        base, so a collection name shared across tenants does not resolve - and
        unseal the vault key of - another organization's row (#913). `scope`
        confines the count, so a shared name reports the base's own vector total
        rather than every tenant's or base's summed together (#1684, #2537).
        """
        _, dim = await self._for_collection(collection_name, organization_id)
        if not await self._collection_exists(collection_name):
            return CollectionInfo(name=collection_name, total_vectors=0, dim=dim)
        table = self._table(collection_name)
        org_clause, org_params = _vector_scope_clause(scope)
        async with self.async_session() as session:
            result = await session.execute(
                text(f"SELECT COUNT(*) FROM {table} WHERE {org_clause}"),
                org_params,
            )
            count = result.scalar() or 0
        return CollectionInfo(name=collection_name, total_vectors=count, dim=dim)

    async def delete_collection(self, collection_name: str) -> None:
        table = self._table(collection_name)
        async with self.async_session() as session:
            await session.execute(text(f"DROP TABLE IF EXISTS {table}"))
            await session.commit()

    async def delete_document(
        self, collection_name: str, document_id: str, scope: VectorScope
    ) -> None:
        # A missing table is a no-op, as in `delete_knowledge_base_chunks`: a
        # collection dropped while its document indexed already took the chunks
        # the ingest's settlement comes to remove (#2565).
        if not await self._collection_exists(collection_name):
            return
        table = self._table(collection_name)
        sanitized = self._sanitize_id(document_id)
        # The document is named by its own id, so its unfiled chunks - written
        # before chunks recorded their base, or left unfiled by the upgrade - go
        # with it even from a base that reads no unfiled chunks. Left behind, a
        # personal base's document would stay readable through a same-named
        # app-scoped base with nothing tracking it (#2537).
        scope = replace(scope, takes_unfiled=True, operator_unfiled_only=False)
        # The scope conjunct is what stops one org deleting another's document
        # from the shared table (#1684): matching a `parent_doc_id` alone reaches
        # every tenant's rows under that id, which is how the replace path could
        # delete across tenants. `scope` is the knowledge base's own, passed in by
        # the caller that resolved it, so it agrees with the tags the ingest
        # wrote (#2537).
        org_clause, org_params = _vector_scope_clause(scope)
        async with self.async_session() as session:
            # Take this before DELETE obtains its snapshot, so it also sees
            # any refreshed chunks that committed while waiting.
            await hold_name(session, LockScope.VECTOR_DOCUMENT, sanitized)
            await session.execute(
                text(f"DELETE FROM {table} WHERE parent_doc_id = :doc_id AND {org_clause}"),
                {"doc_id": sanitized, **org_params},
            )
            await session.commit()

    async def delete_knowledge_base_chunks(
        self,
        collection_name: str,
        knowledge_base_id: UUID,
        *,
        vector_document_ids: list[str] | None = None,
        unfiled_of: VectorScope | None = None,
    ) -> None:
        if not await self._collection_exists(collection_name):
            return
        table = self._table(collection_name)
        # Keyed on the base alone, not its tenant: a base's id is unique, so a
        # chunk filed under it is its own whatever tenant tag it carries. The
        # btree `_kb_idx` serves the predicate. The only interpolated token is
        # `table`, validated by `_table`.
        clause = "(metadata->>'knowledge_base_id') = :kb"
        params: dict[str, str | list[str]] = {"kb": str(knowledge_base_id)}
        if vector_document_ids is not None:
            if unfiled_of is not None:
                # An unfiled chunk carries no base, so its tenant tag is what
                # keeps another tenant's document of the same id out (#1684).
                tenant_clause, tenant_params = _vector_scope_clause(
                    replace(unfiled_of, operator_unfiled_only=False), prefix="unfiled_"
                )
                params.update(tenant_params)
                clause = (
                    f"({clause} OR ((metadata->>'knowledge_base_id') IS NULL AND {tenant_clause}))"
                )
            clause += " AND parent_doc_id = ANY(:docs)"
            params["docs"] = vector_document_ids
        async with self.async_session() as session:
            await session.execute(text(f"DELETE FROM {table} WHERE {clause}"), params)
            await session.commit()

    async def restamp_documents_to_untagged(
        self, collection_name: str, tenant: UUID, knowledge_base_id: UUID
    ) -> None:
        """Drop the `organization_id` tag from a base's own rows stamped by a tenant.

        `metadata - 'organization_id'` makes `metadata->>'organization_id'` read
        `NULL`, which is exactly what the deployment-wide tenant rule tests -
        so the orphaned personal base's rows match its new `vector_tenant=None`,
        the same as a personal base that never carried an organization (#1684).
        Each row is also filed under the base (`knowledge_base_id`): a personal
        base outside any organization takes no unfiled rows, and an unfiled row
        with no tenant belongs to a same-named app-scoped base (#2537).

        Two conjuncts, both load-bearing on a runtime table a collection name shares
        across tenants (#913). The `parent_doc_id IN (SELECT ...)` subquery confines
        the update to the base's *surviving* documents - the `vector_document_id`s
        `rag_documents` still holds for this knowledge base - so the deleted org's
        own torn-down residual rows, another tenant's rows, and a document deleted
        before this runs (its `rag_documents` row is gone, so it is not in the
        subquery) are never touched. Resolving that set in the *same* statement,
        rather than from a list read in a separate earlier query, is what closes the
        window: a document the owner deletes concurrently is either still tracked
        when this statement's snapshot is taken (untagged here, then removed by its
        own `tenant=None` cleanup) or already gone (left stamped and never
        un-deleted), never un-deleted-and-orphaned as a stale id list allowed
        (#1684). The tenant conjunct then untags only rows still
        stamped with the deleted org. Every value is bound; `_table` validates the
        only interpolated token. A base with no surviving documents or a missing
        table is a no-op, so a retry is safe.
        """
        if not await self._collection_exists(collection_name):
            return
        table = self._table(collection_name)
        org_clause, org_params = _vector_scope_clause(VectorScope(tenant=tenant))
        # The only interpolated token is `table`, validated by `_table`; the tenant
        # and the knowledge-base id are bound. `rag_documents` is a fixed model
        # table name, not caller input. S608 is ignored file-wide for that reason.
        async with self.async_session() as session:
            await session.execute(
                text(
                    f"UPDATE {table} SET metadata = jsonb_set("
                    "metadata - 'organization_id', '{knowledge_base_id}', "
                    "to_jsonb(CAST(:kb_tag AS text)), true) "
                    f"WHERE {org_clause} AND parent_doc_id IN ("
                    "SELECT vector_document_id FROM rag_documents "
                    "WHERE knowledge_base_id = :kb_id AND vector_document_id IS NOT NULL)"
                ),
                {"kb_id": knowledge_base_id, "kb_tag": str(knowledge_base_id), **org_params},
            )
            await session.commit()

    async def set_source_revision(
        self, collection_name: str, *, document_id: str, revision: str, scope: VectorScope
    ) -> None:
        """Stamp one document's chunks with the source's revision, in the scope's rows only.

        The scope conjunct keeps a collection name shared across tenants or bases
        from letting one write another's chunks. Every value is bound; `_table`
        validates the only interpolated token. A missing table is a no-op.
        """
        if not await self._collection_exists(collection_name):
            return
        table = self._table(collection_name)
        org_clause, org_params = _vector_scope_clause(scope)
        async with self.async_session() as session:
            await session.execute(
                text(
                    f"UPDATE {table} SET metadata = jsonb_set("
                    "metadata, '{source_revision}', to_jsonb(CAST(:rev AS text)), true) "
                    f"WHERE parent_doc_id = :doc AND {org_clause}"
                ),
                {"rev": revision, "doc": self._sanitize_id(document_id), **org_params},
            )
            await session.commit()

    async def set_filenames(
        self, collection_name: str, *, names: Mapping[str, str], scope: VectorScope
    ) -> None:
        """Name many documents' chunks in one update, in the scope's rows only.

        The pairs travel as two bound arrays unnested into a relation, so the
        statement's parameter count does not grow with the number of documents;
        the scope conjunct is the one `set_source_revision` uses. A chunk already
        under its name is not rewritten. Nothing to name, or a missing table, is
        a no-op.
        """
        if not names or not await self._collection_exists(collection_name):
            return
        table = self._table(collection_name)
        org_clause, org_params = _vector_scope_clause(scope)
        pairs = sorted((self._sanitize_id(doc), name) for doc, name in names.items())
        async with self.async_session() as session:
            await session.execute(
                text(
                    f"UPDATE {table} SET metadata = jsonb_set("
                    "metadata, '{filename}', to_jsonb(renamed.name), true) "
                    "FROM unnest(CAST(:docs AS text[]), CAST(:names AS text[])) "
                    "AS renamed(doc, name) "
                    "WHERE parent_doc_id = renamed.doc "
                    "AND (metadata->>'filename') IS DISTINCT FROM renamed.name "
                    f"AND {org_clause}"
                ),
                {
                    "docs": [doc for doc, _ in pairs],
                    "names": [name for _, name in pairs],
                    **org_params,
                },
            )
            await session.commit()

    async def get_documents(self, collection_name: str, scope: VectorScope) -> list[DocumentInfo]:
        # Return an empty list for non-existent collections instead of silently
        # creating them via _ensure_collection. `get_collection_info` answers the
        # same question the same way.
        if not await self._collection_exists(collection_name):
            return []
        table = self._table(collection_name)
        # Scoped to the caller's own base on the shared table (#1684, #2537); the
        # reference `find_existing_document` reads this, so the scope reaches the
        # lookup too.
        org_clause, org_params = _vector_scope_clause(scope)
        async with self.async_session() as session:
            # Ordered so a lookup that falls back to a filename match does not
            # depend on heap order (#548).
            result = await session.execute(
                text(
                    f"SELECT parent_doc_id, metadata FROM {table} "
                    f"WHERE {org_clause} ORDER BY parent_doc_id, id"
                ),
                org_params,
            )
            rows = result.fetchall()
        results = [
            {
                "parent_doc_id": row[0],
                "metadata": row[1] if isinstance(row[1], dict) else json.loads(row[1]),
            }
            for row in rows
        ]
        return self._group_documents(results)

    async def distinct_metadata_values(
        self, collection_name: str, keys: list[str], scope: RetrievalScope
    ) -> dict[str, list[str]]:
        """Distinct in-scope values for whitelisted free-form metadata keys.

        Backs the filter-value facet: it makes the corpus-dependent
        `organizational_unit` values discoverable so a caller narrows on values
        that exist rather than guessing one that returns silently empty. The read
        is tenant-scoped by the same `RetrievalScope` every search carries, so it
        never reveals another organization's values. Keys are whitelisted because
        the key name is interpolated into SQL (the values never are).
        """
        unknown = [key for key in keys if key not in _FACET_KEYS]
        if unknown:
            raise ValueError(f"not a facetable metadata key: {', '.join(sorted(unknown))}")
        result: dict[str, list[str]] = {key: [] for key in keys}
        if not await self._collection_exists(collection_name):
            return result
        table = self._table(collection_name)
        scope_conjuncts, params = _scope_conjuncts(scope)
        async with self.async_session() as session:
            for key in keys:
                conjuncts = [f"metadata->>'{key}' IS NOT NULL", *scope_conjuncts]
                rows = await session.execute(
                    text(
                        f"SELECT DISTINCT metadata->>'{key}' AS value FROM {table} "
                        f"WHERE {' AND '.join(conjuncts)} ORDER BY value"
                    ),
                    params,
                )
                result[key] = [row[0] for row in rows.fetchall() if row[0] is not None]
        return result

    async def find_existing_document(
        self,
        collection_name: str,
        *,
        source_path: str,
        content_hash: str,
        scope: VectorScope,
    ) -> DocumentInfo | None:
        """Look the document up by its indexed metadata keys, not a full scan (#1102).

        One indexed statement per key, in the precedence the base class
        documents - `source_path`, then a `filename` the stored document has not
        addressed under another path, then `content_hash` - stopping at the
        first hit. Each statement returns one document, so the id and hash a
        caller reads name one document, which is the #548 invariant.

        Every statement carries the scope conjunct, so the match is confined to
        the rows of the ingesting knowledge base (#1684, #2537): a collection name
        shared across tenants or bases cannot let one find - and then replace or
        delete - another's document. `scope` is the base's own, passed in by the
        ingester that resolved it, the same source the ingest stamped from.

        The expression indexes these lean on are built by `_ensure_collection`;
        a collection predating them still answers correctly, at a scan, until
        its next ingest rebuilds them through that same path.
        """
        if not await self._collection_exists(collection_name):
            return None
        table = self._table(collection_name)
        filename = Path(source_path).name if source_path else ""
        org_clause, org_params = _vector_scope_clause(scope)
        async with self.async_session() as session:
            if source_path:
                hit = await self._first_document(
                    session,
                    table,
                    f"metadata->>'source_path' = :v AND {org_clause}",
                    {"v": source_path, **org_params},
                )
                if hit is not None:
                    return hit
            if filename:
                hit = await self._first_document(
                    session,
                    table,
                    "metadata->>'filename' = :v AND ("
                    "coalesce(metadata->>'source_path', '') = '' "
                    f"OR metadata->>'source_path' = :v) AND {org_clause}",
                    {"v": filename, **org_params},
                )
                if hit is not None:
                    return hit
            if content_hash:
                hit = await self._first_document(
                    session,
                    table,
                    f"metadata->>'content_hash' = :v AND {org_clause}",
                    {"v": content_hash, **org_params},
                )
                if hit is not None:
                    return hit
        return None

    async def document_ids_at(
        self, collection_name: str, *, source_path: str, scope: VectorScope
    ) -> list[str]:
        """The reference answer by the indexed `source_path` key, scoped (#1684, #2537)."""
        if not await self._collection_exists(collection_name):
            return []
        table = self._table(collection_name)
        org_clause, org_params = _vector_scope_clause(scope)
        async with self.async_session() as session:
            result = await session.execute(
                text(
                    f"SELECT DISTINCT parent_doc_id FROM {table} "
                    f"WHERE metadata->>'source_path' = :v AND {org_clause} ORDER BY parent_doc_id"
                ),
                {"v": source_path, **org_params},
            )
            return [str(row[0]) for row in result.fetchall()]

    async def _first_document(
        self, session: AsyncSession, table: str, where: str, params: dict[str, Any]
    ) -> DocumentInfo | None:
        """The first document by `(parent_doc_id, id)` matching `where`, or None.

        The order makes a fallback that matches several rows pick the one the
        reference scan would, rather than whichever the heap returns (#548).
        It sorts by `parent_doc_id || ''`, the same order, so the btree on
        `parent_doc_id` (#2552) cannot serve it: with `LIMIT 1` the planner
        would otherwise walk that whole index in order when the key value is
        common elsewhere in the table and absent from the scope, instead of
        reading the key's own index.
        `where` is built from literals here and every value it reads is bound,
        so the only interpolation is the already-validated `table`.
        """
        result = await session.execute(
            text(
                f"SELECT parent_doc_id, metadata FROM {table} "
                f"WHERE {where} ORDER BY parent_doc_id || '', id LIMIT 1"
            ),
            params,
        )
        row = result.fetchone()
        if row is None:
            return None
        grouped = self._group_documents(
            [
                {
                    "parent_doc_id": row[0],
                    "metadata": row[1] if isinstance(row[1], dict) else json.loads(row[1]),
                }
            ]
        )
        return grouped[0] if grouped else None

    async def get_document_chunks(
        self, collection_name: str, document_id: str, scope: VectorScope
    ) -> list[DocumentChunk]:
        # Same answer for "no such collection" as get_documents: empty, not an
        # UndefinedTableError dressed up as a 500.
        if not await self._collection_exists(collection_name):
            return []
        table = self._table(collection_name)
        # Scoped to the caller's own base, so a shared collection name cannot
        # read back another organization's or base's chunk content (#1684, #2537).
        org_clause, org_params = _vector_scope_clause(scope)
        async with self.async_session() as session:
            result = await session.execute(
                text(
                    f"SELECT content, metadata FROM {table} "
                    f"WHERE parent_doc_id = :doc_id AND {org_clause}"
                ),
                {"doc_id": self._sanitize_id(document_id), **org_params},
            )
            rows = result.fetchall()
        chunks = []
        for row in rows:
            meta = row[1] if isinstance(row[1], dict) else json.loads(row[1])
            chunks.append(
                DocumentChunk(
                    content=row[0] or "",
                    page_num=int(meta.get("page_num", 0)),
                    chunk_num=int(meta.get("chunk_num", 0)),
                )
            )
        # Sorted here rather than in SQL: page_num and chunk_num live inside the
        # metadata JSONB, and a `(metadata->>'page_num')::int` ORDER BY fails on
        # any row where the key is absent instead of sorting it first.
        return sorted(chunks, key=lambda chunk: (chunk.page_num, chunk.chunk_num))

    async def iter_document_chunks(
        self, collection_name: str, document_id: str, scope: VectorScope
    ) -> AsyncGenerator[DocumentChunk]:
        """Keyset batches ordered by immutable row ID; only content and position leave."""
        if not await self._collection_exists(collection_name):
            return
        table = self._table(collection_name)
        predicate, parameters = _vector_scope_clause(scope)
        cursor: str | None = None
        while True:
            async with self.async_session() as session:
                result = await session.execute(
                    text(
                        f"SELECT id, content, metadata FROM {table} "
                        f"WHERE parent_doc_id = :doc AND {predicate} "
                        "AND (CAST(:cursor AS VARCHAR) IS NULL OR id > CAST(:cursor AS VARCHAR)) ORDER BY id LIMIT 100"
                    ),
                    {"doc": self._sanitize_id(document_id), "cursor": cursor, **parameters},
                )
                rows = result.fetchall()
            if not rows:
                return
            for row in rows:
                raw_metadata: object = row[2]
                meta = (
                    _PORTABLE_CHUNK_METADATA.validate_json(raw_metadata)
                    if isinstance(raw_metadata, str)
                    else _PORTABLE_CHUNK_METADATA.validate_python(raw_metadata)
                )
                yield DocumentChunk.model_validate(
                    {
                        "content": row[1] or "",
                        "page_num": meta.get("page_num", 0),
                        "chunk_num": meta.get("chunk_num", 0),
                    }
                )
            cursor = str(rows[-1][0])

    async def probe_chunks(
        self, collection_name: str, scope: VectorScope, *, min_length: int, shortest: int
    ) -> list[StoredChunk]:
        if not await self._collection_exists(collection_name):
            return []
        table = self._table(collection_name)
        clause, params = _vector_scope_clause(scope)
        # Built from literals only; every value is bound. The vector is read back as
        # text (`[0.1,0.2]`, which is JSON) because it is compared in Python.
        scoped = (
            f"SELECT id, content, embedding::text AS vector, "
            f"(metadata->>'embedding_text')::int AS embedding_text FROM {table} "
            f"WHERE {clause} AND content IS NOT NULL AND content <> '' "
            "AND embedding IS NOT NULL"
        )
        async with self.async_session() as session:
            result = await session.execute(
                text(
                    f"WITH scoped AS ({scoped}), "
                    "short AS (SELECT * FROM scoped WHERE char_length(content) >= :min_len "
                    "ORDER BY char_length(content), id LIMIT :shortest), "
                    "longest AS (SELECT * FROM scoped "
                    "ORDER BY char_length(content) DESC, id LIMIT 1) "
                    "SELECT content, vector, embedding_text FROM (SELECT * FROM short UNION SELECT * FROM longest) "
                    "AS picked ORDER BY char_length(content), id"
                ),
                {**params, "min_len": min_length, "shortest": shortest},
            )
            rows = result.fetchall()
        return [
            StoredChunk(content=row[0], embedding=json.loads(row[1]), embedding_text=row[2])
            for row in rows
        ]

    async def get_chunks_around(
        self,
        collection_name: str,
        document_id: str,
        scope: VectorScope,
        *,
        page_num: int,
        chunk_num: int,
        before: int,
        after: int,
    ) -> list[DocumentChunk]:
        if not await self._collection_exists(collection_name):
            return []
        table = self._table(collection_name)
        org_clause, org_params = _vector_scope_clause(scope)
        # The position as `get_document_chunks` sorts it: an absent key is 0.
        # Built from literals only; every value is bound.
        position = (
            "(COALESCE((metadata->>'page_num')::int, 0), "
            "COALESCE((metadata->>'chunk_num')::int, 0))"
        )
        where = f"parent_doc_id = :doc_id AND {org_clause}"
        params = {
            "doc_id": self._sanitize_id(document_id),
            "page": page_num,
            "chunk": chunk_num,
            "before": before,
            "after": after,
            **org_params,
        }
        statement = text(
            f"(SELECT content, metadata FROM {table} WHERE {where} "
            f"AND {position} < (:page, :chunk) ORDER BY {position} DESC LIMIT :before) "
            f"UNION ALL (SELECT content, metadata FROM {table} WHERE {where} "
            f"AND {position} = (:page, :chunk) LIMIT 1) "
            f"UNION ALL (SELECT content, metadata FROM {table} WHERE {where} "
            f"AND {position} > (:page, :chunk) ORDER BY {position} LIMIT :after)"
        )
        async with self.async_session() as session:
            rows = (await session.execute(statement, params)).fetchall()
        chunks = []
        for row in rows:
            meta = row[1] if isinstance(row[1], dict) else json.loads(row[1])
            chunks.append(
                DocumentChunk(
                    content=row[0] or "",
                    page_num=int(meta.get("page_num", 0)),
                    chunk_num=int(meta.get("chunk_num", 0)),
                )
            )
        return sorted(chunks, key=lambda chunk: (chunk.page_num, chunk.chunk_num))

    async def list_collections(self) -> list[str]:
        """Every collection this store holds, and nothing that only looks like one.

        Carrying the prefix is not enough to be a collection: `rag_documents`
        is a model table, so the prefix alone reported a collection called
        `documents` on every deployment since that table existed, and a caller
        that believed it would read chunks out of a schema with none of the
        columns it expects (#339).

        The question is the same one `alembic/env.py` asks from the other side,
        so it is the same predicate rather than a second one - a `rag_` table
        the models have never heard of. `app/db/vector_tables.py` says why both
        halves are load-bearing.
        """
        async with self.async_session() as session:
            result = await session.execute(
                text(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_name LIKE :prefix AND table_schema = 'public'"
                ),
                {"prefix": f"{VECTOR_TABLE_PREFIX}%"},
            )
            # removeprefix strips the leading occurrence only, unlike str.replace,
            # which would also hit the prefix inside a collection's own name.
            return [
                row[0].removeprefix(VECTOR_TABLE_PREFIX)
                for row in result.fetchall()
                if is_runtime_vector_table(row[0], metadata=Base.metadata)
            ]


def process_vector_store(
    settings: RAGSettings, embedding_service: EmbeddingService
) -> PgVectorStore:
    """A store on the process's vector engine, resolving embeddings per collection.

    The one construction the API's lifespan, its per-request fallback, the
    knowledge capability and the CLI all mean. Spelled once because it carries
    two invariants a call site can silently drop: the engine has to be the
    process's shared vector pool - not a private pool per store (#948), and
    not the request pool either, whose connections a handler already holds
    while the store asks for a second (`app.db.session.vector_engine` says why
    that is a circular wait) - and the resolver has to be the platform's, which
    one of five sites once forgot, billing every collection's embeddings to the
    deployment key (#306).

    Two callers are deliberately *not* this, both because a pooled connection
    made on one event loop breaks whoever checks it out on the next: the
    worker's flows, which build an engine per flow
    (`app.worker.tasks.rag_tasks._ingestion_service`), and the knowledge
    capability, which cannot know which loop it is on and takes
    `unpooled_vector_store` instead (#1079).
    """
    return PgVectorStore(
        settings=settings,
        embedding_service=embedding_service,
        resolver=embeddings_for_collection,
        engine=vector_engine,
    )


def unpooled_vector_store(
    settings: RAGSettings, embedding_service: EmbeddingService
) -> PgVectorStore:
    """A store safe to use from any event loop, at one connect per query.

    The same construction as `process_vector_store` and the same resolver, on
    `agent_vector_engine` rather than the process's vector pool. For a caller
    that does not own its event loop and cannot be given one: an agent's
    knowledge search runs on the API's loop in one process and on the worker's
    loop in another, and a pooled store shared between two loops in one process
    hands the second a connection the first opened (#1079).
    `NullPool` keeps no connection to hand over, so one store serves every loop.
    """
    return PgVectorStore(
        settings=settings,
        embedding_service=embedding_service,
        resolver=embeddings_for_collection,
        engine=agent_vector_engine,
    )
