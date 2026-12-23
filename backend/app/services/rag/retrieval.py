import hashlib
import logging
import time
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable, Iterable, Mapping
from uuid import UUID

from rank_bm25 import BM25Okapi

from app.agents.capabilities.budget import assert_ambient_budget
from app.core.blocking import run_blocking
from app.core.exceptions import BadRequestError
from app.core.field_errors import refused_field
from app.db.vector_tables import VectorScope
from app.services.rag._embedding_text import EMBEDDING_TEXT_VERSION, embedding_text
from app.services.rag.config import RAGSettings
from app.services.rag.document_lookup import (
    FoundDocument,
    Reading,
    find_document,
    require_document_for,
)
from app.services.rag.editions import OlderEdition
from app.services.rag.filters import (
    DocumentSelection,
    RetrievalFilters,
    RetrievalQuery,
    RetrievalScope,
    UnscopedScope,
    compose,
    scope_for,
)
from app.services.rag.models import ParentContextMode, SearchResult
from app.services.rag.overlay import active_overlay
from app.services.rag.parent_context import expand_context, expansion_scope
from app.services.rag.vectorstore import BaseVectorStore

logger = logging.getLogger(__name__)

type _ResultKey = tuple[str | None, str | None, str]


def _position_key(value: object) -> str | None:
    if isinstance(value, str):
        try:
            value = int(value)
        except ValueError:
            return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return str(value)


def _result_key(r: SearchResult) -> _ResultKey:
    """Identify page-local chunks; incomplete positions use their matched text.

    Older stores without a page keep their document-local chunk identity. A
    content fallback stays within any known document and page; an absent
    document keeps the content-only fallback.
    """
    parent = r.parent_doc_id or None
    page = None
    if parent is not None:
        raw_page: object = r.metadata.get("page_num")
        page = _position_key(raw_page)
        chunk = _position_key(r.metadata.get("chunk_num"))
        if chunk is not None and (raw_page is None or page is not None):
            return parent, page, f"chunk:{chunk}"
    return parent, page, f"content:{hashlib.md5(r.content.encode()).hexdigest()}"


class BaseRetrievalService(ABC):
    @abstractmethod
    async def retrieve(
        self,
        query: str,
        collection_name: str,
        *,
        scope: RetrievalScope,
        filters: RetrievalFilters | None = None,
        limit: int = 5,
        min_score: float = 0.0,
        parent_context: ParentContextMode = ParentContextMode.OFF,
        selection: DocumentSelection | None = None,
    ) -> list[SearchResult]:
        pass


class RetrievalService(BaseRetrievalService):
    def __init__(
        self,
        vector_store: BaseVectorStore,
        settings: RAGSettings,
    ):
        self.store = vector_store
        self.settings = settings
        self._hybrid_enabled = settings.enable_hybrid_search

    async def resolve_scope(
        self, collection_name: str, organization_id: UUID | None
    ) -> RetrievalScope:
        """The scope a search of this collection should carry, resolved by name.

        For a caller that holds only a collection name and its own organization -
        the agent capability - not an already-authorized knowledge base row. It
        asks the store's own `resolve_scope` (the base the name resolves to for
        that organization, and its tenant - its organization for an org base,
        `None` for an app-scoped one every organization reads or a collection no
        base claims, #1684, #2537) and converts that into the matching scope shape
        (`TenantScope` or `AppScope`, FA-039). A caller that already resolved and
        authorized the base for this name - the `/search` route, through
        `CollectionAccessService` - builds its scope directly from that base's own
        `vector_scope` with `scope_for` instead, so it never re-resolves a name the
        resolver could prefer a different, same-named base for (#1684).
        """
        return scope_for(await self.store.resolve_scope(collection_name, organization_id))

    @staticmethod
    def _rrf_fuse(
        result_lists: list[list[SearchResult]],
        k: int = 60,
    ) -> list[SearchResult]:
        """Reciprocal Rank Fusion of any number of ranked result lists.

        Two lists are the hybrid case (vector then BM25); more are the expanded
        case, one per query variant (#1649). A row's fused score is the sum of its
        `1 / (k + rank)` over every list it appears in, and the earliest list it
        appears in provides its representative - which for the hybrid case is the
        vector leg, exactly as before this generalised past two lists.
        A repeated chunk in one list contributes only its first rank, rather
        than receiving an extra vote from that same search.

        The representative is copied with its score replaced and its similarity
        raised to the closest any list found the row at, so every other field a
        store or a later stage put on the result survives fusion, and a row one
        query variant matched well is not judged by a variant that matched it
        poorly.
        """
        scores: dict[_ResultKey, float] = {}
        similarities: dict[_ResultKey, float | None] = {}
        result_map: dict[_ResultKey, SearchResult] = {}

        for results in result_lists:
            ranked_keys: set[_ResultKey] = set()
            for rank, r in enumerate(results):
                key = _result_key(r)
                if key not in ranked_keys:
                    scores[key] = scores.get(key, 0) + 1.0 / (k + rank + 1)
                    ranked_keys.add(key)
                if key not in result_map:
                    result_map[key] = r
                    similarities[key] = r.similarity
                elif r.similarity is not None:
                    best = similarities[key]
                    similarities[key] = r.similarity if best is None else max(best, r.similarity)

        sorted_keys = sorted(scores, key=lambda x: scores[x], reverse=True)
        return [
            result_map[key].model_copy(
                update={"score": scores[key], "similarity": similarities[key]}
            )
            for key in sorted_keys
        ]

    async def _bm25_search(
        self, query: str, collection_name: str, limit: int, query_filter: RetrievalQuery
    ) -> list[SearchResult]:
        """Rerank the vector store's own filtered candidates by BM25 score.

        This is **rerank-over-filtered-candidates**, not a corpus-wide keyword
        search: it scores only the rows the vector `store.search` returns
        (`limit=min(limit*10,100)`), and those are already restricted by the same
        `query_filter` the vector leg used. So the security guarantee holds - the
        candidate set is pre-filtered before BM25 sees it, and fusion can never
        reintroduce an out-of-scope row. A true corpus-wide keyword query is
        deferred (and is where an OpenSearch adapter would land). The old unscoped
        `get_documents()` non-empty probe was removed: on a shared table it read
        across tenants, and an empty `store.search` already answers the same
        "nothing to rank" question fail-closed.
        """
        await assert_ambient_budget()
        all_results = await self.store.search(
            collection_name=collection_name,
            query=query,
            query_filter=query_filter,
            limit=min(limit * 10, 100),
        )
        if not all_results:
            return []

        # Every result, with the rules' marker or without and in either dialect: no
        # stored score has to agree, and a text chunk only loses a backslash here.
        corpus = [
            embedding_text(r.content, EMBEDDING_TEXT_VERSION).lower().split() for r in all_results
        ]
        bm25 = BM25Okapi(corpus)
        query_tokens = query.lower().split()
        bm25_scores = bm25.get_scores(query_tokens)

        scored = sorted(zip(all_results, bm25_scores), key=lambda x: x[1], reverse=True)
        return [
            SearchResult(
                content=r.content,
                score=float(s),
                similarity=r.similarity,
                metadata=r.metadata,
                parent_doc_id=r.parent_doc_id,
                overlay_token=r.overlay_token,
            )
            for r, s in scored[:limit]
            if s > 0
        ]

    async def find(
        self, scopes: Mapping[str, RetrievalScope], document: str, edition: str | None
    ) -> FoundDocument:
        """The document somebody named, among those the scopes read, by collection.

        Raises:
            DocumentChoiceError: The name fits several documents or none, or the
                document has no such edition.
        """
        known = {
            name: await self.store.known_documents(name, scope) for name, scope in scopes.items()
        }
        # Off the loop: telling the closest of thousands of names apart takes a while.
        return await run_blocking(find_document, known, document, edition)

    async def select(
        self, scopes: Mapping[str, RetrievalScope], document: str, edition: str | None
    ) -> dict[str, DocumentSelection]:
        """What a search of one named document reads, per collection that holds it.

        Its current edition, or the one named. A collection without the document is
        left out and is not to be searched - except while a gap draft is being
        checked, which every search must be able to find: a good draft would
        otherwise look useless to an agent that names the document it belongs beside.

        Raises:
            DocumentChoiceError: As `find` does.
        """
        return _selections(scopes, await self.find(scopes, document, edition))

    async def reading(
        self,
        scopes: Mapping[str, RetrievalScope],
        *,
        document: str | None = None,
        edition: str | None = None,
        filters: RetrievalFilters | None = None,
    ) -> Reading:
        """What one search reads, and which older editions it leaves out.

        Asked once per search, before its queries: a search that is rephrased three
        times looks the document up once, and what it says was left out is what was.

        Raises:
            DocumentChoiceError: As `find` does.
            BadRequestError: For an `edition` without a `document`, and for a
                `document` beside `filters.parent_doc_id`, which names one too.
        """
        require_document_for(edition, document)
        by_id = filters is not None and filters.parent_doc_id is not None
        if document is not None:
            if by_id:
                raise refused_field(
                    "document", "Name the document or give its parent_doc_id, not both."
                )
            found = await self.find(scopes, document, edition)
            return Reading(
                selections=_selections(scopes, found), older=found.older, document=found.name
            )
        selections: dict[str, DocumentSelection] = {}
        older: list[OlderEdition] = []
        for name, scope in scopes.items():
            left_out = () if by_id else await self.older_editions(name, scope)
            selections[name] = DocumentSelection(without=_ids(left_out))
            older += left_out
        return Reading(selections=selections, older=tuple(older))

    async def older_editions(
        self, collection_name: str, scope: RetrievalScope
    ) -> tuple[OlderEdition, ...]:
        """The older editions a search nobody narrowed to one document leaves out.

        The newest edition is chosen before the other filters, so a date range that
        only an older one falls in finds nothing rather than outdated text. The
        operator's unscoped search reads everything.
        """
        if isinstance(scope, UnscopedScope):
            return ()
        return await self.store.older_editions(collection_name, scope)

    async def retrieve(
        self,
        query: str,
        collection_name: str,
        *,
        scope: RetrievalScope,
        filters: RetrievalFilters | None = None,
        limit: int = 5,
        min_score: float = 0.0,
        parent_context: ParentContextMode = ParentContextMode.OFF,
        selection: DocumentSelection | None = None,
    ) -> list[SearchResult]:
        """The passages of one collection nearest to `query`, within `scope` and `filters`.

        `selection` is which stored documents are read. Without one, every document
        but the older editions of a document that has several: every caller gets that
        default here, so none can forget it.
        """
        await assert_ambient_budget()
        # Overfetch so min-score filtering and dedup still leave `limit` results.
        fetch_multiplier = 2

        # Composed once and threaded through every candidate-producing query
        # (the vector leg and the BM25 rerank), so no path can skip enforcement.
        if selection is None:
            reading = await self.reading({collection_name: scope}, filters=filters)
            selection = reading.selections[collection_name]
        query_filter = compose(scope, filters, selection)
        overlay = active_overlay()
        if (
            overlay is not None
            and overlay.matching(collection_name, query_filter)
            and not self.store.supports_knowledge_overlay
        ):
            overlay.failed = True
            raise BadRequestError(
                message="This vector store does not support run-only knowledge drafts"
            )

        logger.info(
            "[RETRIEVAL] Query: '%.50s...', collection: %s, limit: %d",
            query,
            collection_name,
            limit,
        )

        start_time = time.time()

        pipeline_results = await self.store.search(
            collection_name=collection_name,
            query=query,
            query_filter=query_filter,
            limit=limit * fetch_multiplier,
        )

        search_time = time.time() - start_time
        logger.info(
            "[RETRIEVAL] Vector search completed in %.3fs, found %d results",
            search_time,
            len(pipeline_results),
        )

        if self._hybrid_enabled:
            bm25_results = await self._bm25_search(
                query, collection_name, limit * fetch_multiplier, query_filter
            )
            if bm25_results:
                pipeline_results = self._rrf_fuse([pipeline_results, bm25_results])
                logger.info("[RETRIEVAL] Hybrid search: fused %d results", len(pipeline_results))

        for i, r in enumerate(pipeline_results[:3]):
            logger.debug(
                "[RETRIEVAL] Initial result #%d: score=%.4f, content='%.50s...'",
                i + 1,
                r.score,
                r.content,
            )

        filtered_results = [res for res in pipeline_results if res.score >= min_score]

        seen_keys: set[_ResultKey] = set()
        said: dict[tuple[str, str], str | None] = {}
        deduped_results: list[SearchResult] = []
        for r in filtered_results:
            key = _result_key(r)
            if key in seen_keys:
                continue
            seen_keys.add(key)
            # The same words in a file of the same name: one file stored twice. A
            # passage a file repeats on another page is kept, for its page.
            filename = r.metadata.get("filename")
            if r.parent_doc_id and isinstance(filename, str) and filename:
                stored_in = said.setdefault((filename, r.content), r.parent_doc_id)
                if stored_in != r.parent_doc_id:
                    continue
            deduped_results.append(r)

        if len(deduped_results) < len(filtered_results):
            logger.info(
                "[RETRIEVAL] Deduplicated: %d -> %d results",
                len(filtered_results),
                len(deduped_results),
            )

        for i, r in enumerate(deduped_results[:3]):
            logger.debug(
                "[RETRIEVAL] Final result #%d: score=%.4f, content='%.50s...'",
                i + 1,
                r.score,
                r.content,
            )

        final_results = deduped_results[:limit]

        # Which collection answered, on every result rather than only when several
        # were searched. A caller cannot derive it - one search may span bases and
        # two bases may share a collection - and a chunk whose origin is unknown
        # cannot be cited, which is the whole job of a retrieval result.
        for r in final_results:
            r.metadata["collection"] = collection_name

        # Return-path expansion only (#1651). Matching, ranking, min-score and
        # dedup above are untouched and operate on the small chunks; this only
        # attaches surrounding context to what was already selected, so `OFF`
        # returns exactly what the pre-#1651 path did.
        siblings = expansion_scope(scope)
        if siblings is not None:
            await expand_context(
                self.store, final_results, parent_context, lambda _: (collection_name, siblings)
            )

        total_time = time.time() - start_time
        logger.info(
            "[RETRIEVAL] Total retrieval time: %.3fs, returning %d results",
            total_time,
            len(final_results),
        )

        return final_results

    async def retrieve_multi(
        self,
        query: str,
        collection_names: list[str],
        *,
        scopes: Mapping[str, RetrievalScope],
        filters: RetrievalFilters | None = None,
        limit: int = 5,
        min_score: float = 0.0,
        parent_context: ParentContextMode = ParentContextMode.OFF,
        selections: Mapping[str, DocumentSelection] | None = None,
    ) -> list[SearchResult]:
        """Search several collections and merge what they return.

        A collection that fails takes the whole search with it. Skipping it would
        answer 200 with the collections that happened to work, and a partial
        answer presented as a complete one is the same untruth as an empty state
        standing in for an error - worse here, because the caller is asking "is
        this in our knowledge" and would read a shortfall as "no".

        A collection nobody has ingested into is not a failure: its table does
        not exist yet, and the store reports that as no results.

        `scopes` maps each name to the `RetrievalScope` the caller resolved and
        authorized for it - its own `TenantScope` for an org base, `AppScope` for
        an app-scoped one (#1684, FA-039) - so each collection is read under the
        scope that matches its own rows rather than one shared scope built from
        the caller's raw organization, which cannot match an app-scoped base's
        untagged rows.

        One per name, with no fallback: a shared default would read a collection
        whose scope the caller did not resolve under a *different* collection's
        tenant, which is the one mistake this whole parameter exists to prevent.
        A name with no scope is refused instead.

        `selections` is `retrieve`'s `selection` per name; a name without one gets
        the default.

        Raises:
            AssertionError: A name in `collection_names` has no scope. Not a
                caller's input error - both in-tree callers build the map from
                the same bases they build the name list from - so it is a bug in
                a caller rather than something to answer with a 4xx.
        """
        missing = [name for name in collection_names if name not in scopes]
        if missing:
            raise AssertionError(f"no retrieval scope resolved for: {', '.join(sorted(missing))}")
        all_results: list[SearchResult] = []
        for name in collection_names:
            this_scope = scopes[name]
            all_results.extend(
                await self.retrieve(
                    query=query,
                    collection_name=name,
                    scope=this_scope,
                    filters=filters,
                    limit=limit,
                    min_score=min_score,
                    # Expansion is deferred to a single post-merge pass below so
                    # the per-turn character budget is shared across collections
                    # rather than granted afresh to each one.
                    parent_context=ParentContextMode.OFF,
                    selection=None if selections is None else selections.get(name),
                )
            )

        all_results.sort(key=lambda r: r.score, reverse=True)

        seen_keys: set[_ResultKey] = set()
        deduped: list[SearchResult] = []
        for r in all_results:
            key = _result_key(r)
            if key not in seen_keys:
                seen_keys.add(key)
                deduped.append(r)

        final = deduped[:limit]
        await self.expand(final, parent_context=parent_context, scopes=scopes)
        return final

    async def expand(
        self,
        results: list[SearchResult],
        *,
        parent_context: ParentContextMode,
        scopes: Mapping[str, RetrievalScope],
    ) -> None:
        """Attach surrounding context to already-selected results, in place, under one budget.

        For a caller that merged results itself - several collections here, or
        several query variants fused by `fuse_over_queries` - so the passage
        budget is spent once over the final list rather than granted to each
        search that fed it (#1651). Each result's siblings are read under the
        scope resolved for that result's own collection - `retrieve` stamps
        `metadata["collection"]` - so scope is preserved exactly as in the
        single-collection path.
        """

        def resolve_fetch(result: SearchResult) -> tuple[str, VectorScope] | None:
            collection = str(result.metadata["collection"])
            siblings = expansion_scope(scopes[collection])
            return (collection, siblings) if siblings is not None else None

        await expand_context(self.store, results, parent_context, resolve_fetch)


def _ids(editions: Iterable[OlderEdition]) -> frozenset[str]:
    return frozenset(edition.document_id for edition in editions)


def _selections(
    scopes: Mapping[str, RetrievalScope], found: FoundDocument
) -> dict[str, DocumentSelection]:
    drafts = active_overlay() is not None
    return {
        name: DocumentSelection(only=found.only.get(name, frozenset()), or_drafts=drafts)
        for name in scopes
        if name in found.only or drafts
    }


async def fuse_over_queries(
    queries: list[str],
    retrieve_one: Callable[[str], Awaitable[list[SearchResult]]],
    *,
    limit: int,
) -> list[SearchResult]:
    """Retrieve for each of an expanded set of queries and fuse the results (#1649).

    `retrieve_one` is a closure the caller builds over `RetrievalService.retrieve`
    (or `retrieve_multi`) with the scope and filters **already bound**, so every
    query in `queries` is searched under the same server-trusted `RetrievalScope`
    and the same business filters. Query analysis supplies alternative query
    *text* only and never reaches the scope or the filters, so a produced query
    cannot widen access past the caller's tenant and collection - the whole point
    of expanding here rather than inside the store (FA-039).

    A single query is returned exactly as `retrieve_one` gave it, with no fusion
    pass, so an agent with analysis off retrieves byte-for-byte as it did before
    this existed. Several queries are each retrieved, RRF-fused so a chunk found
    by more than one variant ranks above one found by a single variant, and cut
    to `limit`. This is the seam a reranker (#142) slots into: expansion widens
    the candidate set, fusion orders it, and a reranker would reorder what fusion
    returned.

    The queries are retrieved one after another, and each embeds its own string:
    the store embeds inside `search`, per collection and with that collection's
    own embedder, so embedding every variant in one batched call would need a
    search that takes a vector, which the store does not offer.
    """
    if len(queries) == 1:
        return await retrieve_one(queries[0])
    result_lists = [await retrieve_one(query) for query in queries]
    return RetrievalService._rrf_fuse(result_lists)[:limit]
