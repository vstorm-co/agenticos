"""Retrieval and fusion identify a chunk within its document and source page."""

from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import JsonValue

from app.services.rag.config import RAGSettings
from app.services.rag.filters import UnscopedScope
from app.services.rag.models import SearchResult
from app.services.rag.retrieval import RetrievalService
from app.services.rag.vectorstore import BaseVectorStore

pytestmark = pytest.mark.anyio


def _hit(
    content: str,
    metadata: dict[str, JsonValue],
    *,
    parent: str | None = "handbook",
    similarity: float = 0.5,
) -> SearchResult:
    return SearchResult(
        content=content,
        score=0.9,
        similarity=similarity,
        parent_doc_id=parent,
        metadata=metadata,
    )


def _service(store: MagicMock, *, hybrid: bool = False) -> RetrievalService:
    return RetrievalService(vector_store=store, settings=RAGSettings(enable_hybrid_search=hybrid))


@pytest.mark.parametrize("same_text", [False, True])
async def test_page_local_chunk_numbers_do_not_drop_other_pages(same_text: bool) -> None:
    pages = [
        _hit(
            "Repeated heading" if same_text else f"Page {page}",
            {"page_num": page, "chunk_num": page % 2},
        )
        for page in range(1, 12)
    ]
    store = MagicMock(spec=BaseVectorStore)
    store.search = AsyncMock(return_value=[*pages, pages[0].model_copy(deep=True)])

    results = await _service(store).retrieve(
        "handbook", "policies", scope=UnscopedScope(), limit=20, min_score=0
    )

    assert [result.metadata["page_num"] for result in results] == list(range(1, 12))
    assert results[0] is pages[0]


async def test_hybrid_search_keeps_the_pages_that_only_the_vector_leg_found() -> None:
    pages = [
        _hit(content, {"page_num": page, "chunk_num": 0})
        for page, content in enumerate(["safety", "privacy", "benefits"], start=1)
    ]
    store = MagicMock(spec=BaseVectorStore)
    store.search = AsyncMock(return_value=pages)

    results = await _service(store, hybrid=True).retrieve(
        "safety", "policies", scope=UnscopedScope(), limit=20
    )

    assert [result.content for result in results] == ["safety", "privacy", "benefits"]
    assert results[0].score == pytest.approx(2 / 61)


async def test_merging_collections_keeps_distinct_pages_and_removes_true_duplicates() -> None:
    first = _hit("Page one", {"page_num": 1, "chunk_num": 0})
    second = _hit("Page two", {"page_num": 2, "chunk_num": 0})
    store = MagicMock(spec=BaseVectorStore)
    store.search = AsyncMock(side_effect=[[first], [second, first.model_copy(deep=True)]])

    results = await _service(store).retrieve_multi(
        "handbook",
        ["first", "second"],
        scopes={"first": UnscopedScope(), "second": UnscopedScope()},
        limit=20,
    )

    assert [result.content for result in results] == ["Page one", "Page two"]


def test_fusion_combines_votes_for_the_same_page_chunk_only() -> None:
    first = _hit("Page one", {"page_num": 1, "chunk_num": 0}, similarity=0.2)
    second = _hit("Page two", {"page_num": 2, "chunk_num": 0}, similarity=0.7)
    first_again = first.model_copy(update={"content": "Later representation", "similarity": 0.8})

    results = RetrievalService._rrf_fuse([[first, second], [second.model_copy(), first_again]])

    assert [result.content for result in results] == ["Page one", "Page two"]
    assert [result.similarity for result in results] == [0.8, 0.7]
    assert all(result.score == pytest.approx(1 / 61 + 1 / 62) for result in results)
    assert first.score == 0.9 and first.similarity == 0.2


def test_a_duplicate_in_one_ranked_list_does_not_receive_an_extra_fusion_vote() -> None:
    first = _hit("One chunk", {"page_num": 1, "chunk_num": 0}, similarity=0.2)
    repeated = first.model_copy(update={"similarity": 0.8})

    [result] = RetrievalService._rrf_fuse([[first, repeated], [first.model_copy()]])

    assert result.score == pytest.approx(2 / 61)
    assert result.similarity == 0.8


@pytest.mark.parametrize(
    ("first", "second", "distinct"),
    [
        (_hit("First", {"chunk_num": 0}), _hit("Later representation", {"chunk_num": 0}), False),
        (_hit("First", {"chunk_num": 0}), _hit("Second", {"chunk_num": 1}), True),
        (_hit("First", {"chunk_num": 0}), _hit("Later", {"page_num": None, "chunk_num": 0}), False),
        (_hit("First", {"page_num": 0, "chunk_num": 0}), _hit("First", {"chunk_num": 0}), True),
        (_hit("First", {}), _hit("Second", {}), True),
        (_hit("First", {"page_num": 1}), _hit("Second", {"page_num": 1}), True),
        (_hit("First", {"page_num": 1}), _hit("First", {"page_num": 1}), False),
        (_hit("First", {"page_num": 1}), _hit("First", {"page_num": 2}), True),
        (_hit("First", {"chunk_num": None}), _hit("Second", {"chunk_num": None}), True),
        (_hit("First", {"chunk_num": ""}), _hit("Second", {"chunk_num": ""}), True),
        (_hit("First", {"chunk_num": []}), _hit("Second", {"chunk_num": []}), True),
        (_hit("First", {"chunk_num": False}), _hit("Second", {"chunk_num": False}), True),
        (_hit("First", {"chunk_num": "unknown"}), _hit("Second", {"chunk_num": "unknown"}), True),
        (_hit("First", {"chunk_num": -1}), _hit("Second", {"chunk_num": -1}), True),
        (
            _hit("First", {"page_num": {}, "chunk_num": 0}),
            _hit("Second", {"page_num": {}, "chunk_num": 0}),
            True,
        ),
        (
            _hit("First", {"page_num": False, "chunk_num": 0}),
            _hit("Second", {"page_num": False, "chunk_num": 0}),
            True,
        ),
        (_hit("First", {}), _hit("First", {}, parent="other-document"), True),
        (
            _hit("First", {}, parent=None),
            _hit("First", {"page_num": 9, "chunk_num": 0}, parent=None),
            False,
        ),
        (
            _hit("First", {"chunk_num": 0}, parent=None),
            _hit("Second", {"chunk_num": 0}, parent=None),
            True,
        ),
        (
            _hit("First", {"page_num": "1", "chunk_num": "0"}),
            _hit("Later", {"page_num": 1, "chunk_num": 0}),
            False,
        ),
    ],
    ids=[
        "legacy-duplicate",
        "legacy-distinct-chunks",
        "legacy-null-page",
        "unknown-page-is-not-page-zero",
        "missing-position-distinct-text",
        "missing-chunk-distinct-text",
        "missing-chunk-duplicate",
        "missing-chunk-distinct-pages",
        "null-chunk",
        "empty-chunk",
        "malformed-chunk",
        "boolean-chunk-is-not-zero",
        "non-numeric-chunk",
        "negative-chunk-is-not-a-position",
        "malformed-page",
        "boolean-page-is-not-zero",
        "missing-position-distinct-documents",
        "parentless-content-duplicate",
        "parentless-distinct-text",
        "string-and-integer-positions",
    ],
)
def test_legacy_and_incomplete_metadata_keep_their_identity_boundaries(
    first: SearchResult, second: SearchResult, distinct: bool
) -> None:
    results = RetrievalService._rrf_fuse([[first], [second]])

    assert len(results) == (2 if distinct else 1)
    assert results[0].content == first.content


async def test_identical_opted_in_passages_share_a_result_without_dropping_legacy_hits() -> None:
    metadata = {"page_num": 1, "chunk_num": 0, "deduplicate_text": True}
    best = _hit("Annual notice", metadata)
    repeated = _hit("Annual notice", metadata, parent="another-year")
    legacy = _hit("Annual notice", {"page_num": 1, "chunk_num": 0}, parent="legacy")
    distinct = _hit("2026 changes", metadata, parent="report")
    store = MagicMock(spec=BaseVectorStore)
    store.search = AsyncMock(return_value=[best, repeated, legacy, distinct])

    results = await _service(store).retrieve("annual report", "reports", scope=UnscopedScope())

    assert results == [best, legacy, distinct]
