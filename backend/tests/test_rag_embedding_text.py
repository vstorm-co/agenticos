"""What a chunk is embedded and keyword-scored as: its text without link addresses."""

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.db.vector_tables import VectorScope
from app.services.rag._blocks import InlineMark, PageDialect, read_blocks
from app.services.rag._embedding_text import EMBEDDING_TEXT_VERSION, embedding_text
from app.services.rag.embeddings import _chunk_texts
from app.services.rag.filters import RetrievalQuery, TenantScope
from app.services.rag.models import Document, DocumentMetadata, DocumentPageChunk, SearchResult
from app.services.rag.retrieval import RetrievalService
from app.services.rag.vectorstore import PgVectorStore

pytestmark = pytest.mark.anyio

LINKED = "Prices are on [the pricing page](https://example.com/pricing?utm_source=mail)."


def _embedded(content: str) -> str:
    return embedding_text(content, EMBEDDING_TEXT_VERSION)


@pytest.mark.parametrize(
    ("content", "embedded"),
    [
        (
            'See [the *pricing* page](https://example.com/pricing?utm_source=mail "Pricing").',
            "See the *pricing* page.",
        ),
        (
            "Docs live at <https://docs.example.com/guide>.",
            "Docs live at https://docs.example.com/guide.",
        ),
        ("Write to <support@example.com> for help.", "Write to support@example.com for help."),
        ("1\\. Install the agent \\- then restart it.", "1. Install the agent - then restart it."),
        ("A path like C:\\Users stays as written.", "A path like C:\\Users stays as written."),
        ("[a \\] bracket](https://example.com/b)", "a ] bracket"),
        (
            "| Product | Manual |\n|---|---|\n| Router | [PDF](https://example.com/r.pdf) |",
            "| Product | Manual |\n|---|---|\n| Router | PDF |",
        ),
        (
            "- Read [the guide](https://example.com/g)\n- Then ask",
            "- Read the guide\n- Then ask",
        ),
    ],
)
def test_links_lose_their_address_and_escapes_their_backslash(content: str, embedded: str) -> None:
    assert _embedded(content) == embedded


@pytest.mark.parametrize(
    "content",
    [
        "![The wiring diagram](https://example.com/wiring.png)",
        "<image_description>A router with four ports</image_description>",
        "Call `fetch('[x](https://example.com)')` or `a\\-b`.",
        "```\n[the guide](https://example.com/g) and 1\\. step\n```",
        "See [the guide][guide].\n\n[guide]: https://example.com/g",
        "Ends with a hard break\\\nand goes on.",
    ],
)
def test_images_html_code_and_reference_links_are_left_as_written(content: str) -> None:
    assert _embedded(content) == content


def test_a_chunk_stored_before_the_rules_is_embedded_as_stored() -> None:
    content = "See [the guide](https://example.com/g) and 1\\. step"

    assert embedding_text(content, None) == content


def test_the_block_reader_records_a_links_label_end_in_page_offsets() -> None:
    text = "# Title\n\nRead [the guide](https://example.com/g) \\- now"

    marks = [mark for block in read_blocks(text, "markdown") for mark in block.marks]

    link = text.index("[")
    escape = text.index("\\")
    assert marks == [
        InlineMark("link", link, text.index(")") + 1, text.index("]")),
        InlineMark("escape", escape, escape + 2, escape + 2),
    ]


def _document(content: str, dialect: PageDialect) -> tuple[Document, DocumentPageChunk]:
    chunk = DocumentPageChunk(page_num=1, content=content, chunk_content=content, dialect=dialect)
    document = Document(
        pages=[chunk],
        chunked_pages=[chunk],
        metadata=DocumentMetadata(filename="prices.md", filesize=1, filetype="md"),
    )
    return document, chunk


def test_a_markdown_chunk_is_embedded_without_addresses_and_marked() -> None:
    document, chunk = _document(LINKED, "markdown")

    metadata = PgVectorStore.__new__(PgVectorStore)._build_chunk_metadata(
        chunk, document, VectorScope(tenant=None)
    )

    assert _chunk_texts(document) == ["Prices are on the pricing page."]
    assert metadata["embedding_text"] == EMBEDDING_TEXT_VERSION


def test_a_text_chunk_is_embedded_as_stored_and_not_marked() -> None:
    content = "Copy it from \\\\fileserver\\prices [see](notes) first."
    document, chunk = _document(content, "text")

    metadata = PgVectorStore.__new__(PgVectorStore)._build_chunk_metadata(
        chunk, document, VectorScope(tenant=None)
    )

    assert _chunk_texts(document) == [content]
    assert "embedding_text" not in metadata


async def test_an_address_gives_bm25_no_tokens_even_in_a_chunk_stored_before() -> None:
    store = MagicMock()
    store.search = AsyncMock(
        return_value=[
            SearchResult(content=LINKED, score=0.4, similarity=0.4),
            SearchResult(content="Opening hours are listed below.", score=0.3, similarity=0.3),
            SearchResult(content="Returns are accepted for 30 days.", score=0.2, similarity=0.2),
        ]
    )
    service = RetrievalService(vector_store=store, settings=MagicMock())
    query = RetrievalQuery(scope=TenantScope(organization_id=uuid4()))

    by_address = await service._bm25_search(
        "page](https://example.com/pricing?utm_source=mail).", "prices", 5, query
    )
    by_label = await service._bm25_search("pricing", "prices", 5, query)

    assert by_address == []
    assert [result.content for result in by_label] == [LINKED]
