"""The retrieval service composes a server scope + business filters for the store.

The public `filter` string is retired in favour of a typed `RetrievalFilters`
plus a server-trusted `RetrievalScope`; the deprecated string is folded into
`filters.parent_doc_id` by a full-match shim. The service composes the two into
one `RetrievalQuery` and threads it to every candidate-producing store call, so
no path (vector or the BM25 rerank) can skip enforcement.
"""

import uuid
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.core.exceptions import BadRequestError
from app.db.vector_tables import VectorScope
from app.services.rag.filters import (
    AppScope,
    RetrievalFilters,
    TenantScope,
    UnscopedScope,
    resolve_legacy_filter,
)
from app.services.rag.models import SearchResult
from app.services.rag.retrieval import RetrievalService

pytestmark = pytest.mark.anyio


def _retrieval_over(store: MagicMock, *, hybrid: bool = False) -> RetrievalService:
    settings = MagicMock()
    settings.enable_hybrid_search = hybrid
    return RetrievalService(vector_store=store, settings=settings)


class TestTheLegacyFilterShim:
    def test_reads_the_document_out_of_a_full_match_string(self):
        filters = resolve_legacy_filter('parent_doc_id == "doc-42"', None)
        assert filters is not None
        assert filters.parent_doc_id == "doc-42"

    def test_tolerates_the_spacing_the_grammar_allows(self):
        filters = resolve_legacy_filter('parent_doc_id=="doc-42"', None)
        assert filters is not None
        assert filters.parent_doc_id == "doc-42"

    def test_an_absent_string_leaves_filters_untouched(self):
        existing = RetrievalFilters(source=["upload"])
        assert resolve_legacy_filter(None, existing) is existing
        assert resolve_legacy_filter("", None) is None

    def test_any_other_string_is_refused_not_silently_ignored(self):
        with pytest.raises(BadRequestError):
            resolve_legacy_filter('filetype == "pdf"', None)

    def test_supplying_both_sources_is_a_conflict(self):
        with pytest.raises(BadRequestError):
            resolve_legacy_filter(
                'parent_doc_id == "doc-1"',
                RetrievalFilters(parent_doc_id="doc-2"),
            )


class TestThreadingScopeAndFiltersToTheStore:
    async def test_scope_and_filters_reach_the_store_typed(self):
        store = MagicMock(older_editions=AsyncMock(return_value=()))
        store.search = AsyncMock(return_value=[SearchResult(content="chunk", score=0.5)])
        org = uuid4()

        await _retrieval_over(store).retrieve(
            query="anything",
            collection_name="handbook",
            scope=TenantScope(organization_id=org),
            filters=RetrievalFilters(parent_doc_id="doc-42", source=["upload"]),
        )

        query_filter = store.search.await_args.kwargs["query_filter"]
        assert query_filter.organization_id == org
        assert query_filter.filters.parent_doc_id == "doc-42"
        assert query_filter.filters.source == ["upload"]

    async def test_no_filters_still_carries_the_scope(self):
        store = MagicMock(older_editions=AsyncMock(return_value=()))
        store.search = AsyncMock(return_value=[])

        await _retrieval_over(store).retrieve(
            query="anything",
            collection_name="handbook",
            scope=UnscopedScope(),
        )

        query_filter = store.search.await_args.kwargs["query_filter"]
        assert query_filter.organization_id is None
        assert query_filter.filters.parent_doc_id is None

    async def test_bm25_rerank_reuses_the_same_query_filter(self):
        # In hybrid mode the BM25 leg reranks the vector store's own candidates,
        # so the same restricted query_filter must reach its store.search call -
        # otherwise fusion could reintroduce an out-of-scope row.
        store = MagicMock(older_editions=AsyncMock(return_value=()))
        store.search = AsyncMock(return_value=[SearchResult(content="chunk", score=0.5)])
        org = uuid4()

        await _retrieval_over(store, hybrid=True).retrieve(
            query="term",
            collection_name="handbook",
            scope=TenantScope(organization_id=org),
        )

        # Every store.search call (vector leg + BM25 rerank) carried the scope.
        assert store.search.await_count >= 2
        for call in store.search.await_args_list:
            assert call.kwargs["query_filter"].organization_id == org
        # The removed probe means get_documents is never consulted.
        assert not store.get_documents.called

    async def test_a_hybrid_result_keeps_the_vector_similarity_of_its_chunk(self):
        store = MagicMock(older_editions=AsyncMock(return_value=()))
        store.search = AsyncMock(
            return_value=[
                SearchResult(content="term here", score=0.37, similarity=0.37),
                SearchResult(content="something else", score=0.31, similarity=0.31),
                SearchResult(content="unrelated text", score=0.30, similarity=0.30),
            ]
        )

        results = await _retrieval_over(store, hybrid=True).retrieve(
            query="term",
            collection_name="handbook",
            scope=TenantScope(organization_id=uuid4()),
        )

        assert results[0].score != pytest.approx(0.37)
        assert results[0].similarity == 0.37

    async def test_retrieve_multi_carries_scope_to_every_collection(self):
        store = MagicMock(older_editions=AsyncMock(return_value=()))
        store.search = AsyncMock(return_value=[])
        org = uuid4()

        scope = TenantScope(organization_id=org)
        await _retrieval_over(store).retrieve_multi(
            query="anything",
            collection_names=["a", "b"],
            scopes={"a": scope, "b": scope},
            filters=RetrievalFilters(document_type=["pdf"]),
        )

        assert store.search.await_count == 2
        for call in store.search.await_args_list:
            query_filter = call.kwargs["query_filter"]
            assert query_filter.organization_id == org
            assert query_filter.filters.document_type == ["pdf"]


@pytest.mark.security
class TestResolvingScopePerCollection:
    """A caller that holds only a name - the agent capability, the CLI - resolves
    its scope through the store's own `resolve_scope` (#1684, #2537) and the
    matching scope shape (FA-039): `AppScope` for an app-scoped base every
    organization reads, `TenantScope` for an org one, each naming the resolved
    base. Built from the *base's* resolved tenant,
    never from the caller's own organization id, which cannot match an app-scoped
    base's untagged rows - the gap a naive FA-039/#1684 merge reopened."""

    async def test_resolve_scope_maps_a_resolved_tenant_to_tenant_scope(self):
        resolved, kb = uuid.uuid4(), uuid.uuid4()
        store = MagicMock(older_editions=AsyncMock(return_value=()))
        store.resolve_scope = AsyncMock(
            return_value=VectorScope(tenant=resolved, knowledge_base_id=kb)
        )

        scope = await _retrieval_over(store).resolve_scope("handbook", uuid.uuid4())

        store.resolve_scope.assert_awaited_once()
        assert scope == TenantScope(organization_id=resolved, knowledge_base_id=kb)

    async def test_resolve_scope_maps_no_tenant_to_app_scope(self):
        """The disclosure case: the resolved base is app-scoped, so its tenant is
        `None`; the scope must read the untagged rows, not one that matches
        nothing."""
        store = MagicMock(older_editions=AsyncMock(return_value=()))
        store.resolve_scope = AsyncMock(
            return_value=VectorScope(tenant=None, operator_unfiled_only=True)
        )

        scope = await _retrieval_over(store).resolve_scope("handbook", uuid.uuid4())

        assert scope == AppScope()

    async def test_a_base_with_no_tenant_that_takes_no_unfiled_rows_keeps_that(self):
        """A personal base outside any organization resolves to `AppScope` - its
        tenant is `None` - but must not read the app scope's unfiled rows (#2537)."""
        kb = uuid.uuid4()
        store = MagicMock(older_editions=AsyncMock(return_value=()))
        store.resolve_scope = AsyncMock(
            return_value=VectorScope(tenant=None, knowledge_base_id=kb, takes_unfiled=False)
        )

        scope = await _retrieval_over(store).resolve_scope("handbook", uuid.uuid4())

        assert scope == AppScope(knowledge_base_id=kb, takes_unfiled=False)

    async def test_retrieve_multi_reads_each_collection_under_its_own_scope(self):
        """A caller that already resolved and authorized each base - the
        `/search` route, through `CollectionAccessService` - passes a `scopes`
        map, so a search spanning an org base and an app-scoped one reads each
        under the scope that matches its own rows rather than one shared scope."""
        org_scope, app_scope = TenantScope(organization_id=uuid.uuid4()), AppScope()
        store = MagicMock(older_editions=AsyncMock(return_value=()))
        store.search = AsyncMock(return_value=[])

        await _retrieval_over(store).retrieve_multi(
            query="q",
            collection_names=["a", "b"],
            scopes={"a": org_scope, "b": app_scope},
        )

        by_collection = {
            call.kwargs["collection_name"]: call.kwargs["query_filter"].scope
            for call in store.search.await_args_list
        }
        assert by_collection == {"a": org_scope, "b": app_scope}

    async def test_a_name_with_no_scope_is_refused_rather_than_read_under_another(self):
        """There is no shared default to fall back to, and that is the point: a
        collection whose scope the caller did not resolve would otherwise be read
        under a *different* collection's tenant - the one mistake the map exists
        to prevent. Both in-tree callers build it from the same bases they build
        the name list from, so a gap is a bug in a caller, not a caller's input."""
        store = MagicMock(older_editions=AsyncMock(return_value=()))
        store.search = AsyncMock(return_value=[])

        with pytest.raises(AssertionError, match="b"):
            await _retrieval_over(store).retrieve_multi(
                query="q",
                collection_names=["a", "b"],
                scopes={"a": AppScope()},
            )

        # Refused before the first collection is read, not part-way through.
        assert not store.search.called


@pytest.mark.parametrize("hybrid", [False, True])
@pytest.mark.security
async def test_retrieval_stops_before_another_embedding_once_the_ambient_budget_is_spent(hybrid):
    from decimal import Decimal

    from app.agents.capabilities.budget import (
        BudgetExceeded,
        BudgetGuard,
        BudgetScope,
        SpendLedger,
        SpendLimit,
        guarded_by,
        metered_by,
        record_ambient_cost,
    )

    store = MagicMock(older_editions=AsyncMock(return_value=()))

    async def search(**_kwargs):
        record_ambient_cost("embedding", Decimal("0.02"))
        return [SearchResult(content="one", score=0.9)]

    store.search = AsyncMock(side_effect=search)
    ledger = SpendLedger()
    guard = BudgetGuard(
        ledger=ledger, limits=[SpendLimit(scope=BudgetScope.RUN, limit_usd=Decimal("0.01"))]
    )
    service = _retrieval_over(store, hybrid=hybrid)
    with metered_by(ledger), guarded_by(guard), pytest.raises(BudgetExceeded):
        await service.retrieve_multi(
            query="policy", collection_names=["a", "b"], scopes={"a": AppScope(), "b": AppScope()}
        )
    assert store.search.await_count == 1
    assert ledger.total_usd == Decimal("0.02")


class TestOneFileStoredTwice:
    @staticmethod
    def _hit(
        content: str, stored_as: str, page: int, *, name: str = "rules.pdf", chunk: int = 0
    ) -> SearchResult:
        return SearchResult(
            content=content,
            score=0.5,
            parent_doc_id=stored_as,
            metadata={"filename": name, "page_num": page, "chunk_num": chunk},
        )

    async def test_its_passages_are_returned_once(self):
        first, again = self._hit("Quiet at ten.", "one", 1), self._hit("Quiet at ten.", "two", 1)
        kept = [
            first,
            # The same words are kept on another page, under another name, or changed.
            self._hit("Quiet at ten.", "one", 7),
            self._hit("Quiet at ten.", "three", 1, name="terms.pdf"),
            self._hit("Quiet at eleven.", "two", 1, chunk=1),
        ]
        store = MagicMock(older_editions=AsyncMock(return_value=()))
        store.search = AsyncMock(return_value=[first, again, *kept[1:]])
        results = await _retrieval_over(store).retrieve(
            query="quiet", collection_name="handbook", scope=TenantScope(organization_id=uuid4())
        )
        assert [(r.content, r.parent_doc_id) for r in results] == [
            (r.content, r.parent_doc_id) for r in kept
        ]
