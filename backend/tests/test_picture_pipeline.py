"""Chunk first, describe after: what indexing does with the pictures of a document."""

import hashlib
from collections.abc import Collection, Mapping

import pytest

from app.services.rag._pictures import TAG_OVERHEAD
from app.services.rag.config import RAGSettings
from app.services.rag.documents import DocumentProcessor
from app.services.rag.image_describer import (
    BaseImageDescriber,
    DeferredDescriber,
    DescriptionKey,
    ImageDescriptionFailed,
    ImageModelUnusable,
)
from app.services.rag.models import (
    Document,
    DocumentImage,
    DocumentMetadata,
    DocumentPage,
    PictureFailures,
)
from app.services.rag.parser_errors import ParserRefused
from tests.rag_processing import process

pytestmark = pytest.mark.anyio

PARAGRAPH = "Words about the wiring of the panel and what each line carries. "


class _Says(BaseImageDescriber):
    def __init__(self, *script: str | BaseException) -> None:
        self.script = list(script)
        self.calls = 0

    async def describe(self, image_bytes: bytes, mime_type: str = "image/png") -> str:
        answer = self.script[min(self.calls, len(self.script) - 1)]
        self.calls += 1
        if isinstance(answer, BaseException):
            raise answer
        return answer


class _Store:
    def __init__(self) -> None:
        self.kept: list[tuple[str, int]] = []
        self.retained: list[set[str]] = []

    async def keep(self, digest: str, data: bytes, mime_type: str, page_num: int) -> str | None:
        self.kept.append((digest, page_num))
        return f"00000000-0000-4000-8000-{len(self.kept):012d}"

    async def retain(self, digests: Collection[str]) -> None:
        self.retained.append(set(digests))


class _NoCache:
    async def load(self, key: DescriptionKey, digests: Collection[str]) -> dict[str, str]:
        return {}

    async def save(
        self, key: DescriptionKey, found: Mapping[str, str], current: Collection[str]
    ) -> None:
        return None


def _id(n: int) -> str:
    return f"{n:08d}-0000-4000-8000-000000000000"


def _document(*pictures: bytes, before: int = 6, after: int = 6) -> Document:
    """A page of prose with each picture's token between two runs of paragraphs."""
    body = "\n\n".join([PARAGRAPH] * before)
    for n in range(len(pictures)):
        body += f"\n\n<!-- agenticos:picture {_id(n)} -->\n\n" + "\n\n".join([PARAGRAPH] * after)
    return Document(
        pages=[
            DocumentPage(
                page_num=2,
                content=body,
                images=[
                    DocumentImage(image_id=_id(n), page_num=2, image_bytes=data)
                    for n, data in enumerate(pictures)
                ],
            )
        ],
        metadata=DocumentMetadata(filename="a.pdf", filetype="pdf", filesize=1),
    )


def _settings() -> RAGSettings:
    return RAGSettings(chunk_size=300, chunk_overlap=0)


async def test_a_description_joins_the_chunk_that_holds_its_picture() -> None:
    long = "The panel's wiring diagram, line by line. " * 20

    document = await process(DocumentProcessor(_settings(), _Says(long)), _document(b"a"))

    [holding] = [c for c in document.chunked_pages if "<image_description>" in c.chunk_content]
    assert holding.image_count == 1
    # Longer than the chunk size by the description: it was not split again.
    assert len(holding.chunk_content) > 300
    assert sum(c.image_count or 0 for c in document.chunked_pages) == 1


async def test_the_chunks_indexed_are_the_chunks_a_preview_showed() -> None:
    previewed = await process(DocumentProcessor(_settings(), DeferredDescriber()), _document(b"a"))
    indexed = await process(DocumentProcessor(_settings(), _Says("A diagram.")), _document(b"a"))

    def shape(document: Document) -> list[str]:
        return [
            chunk.chunk_content.replace("[Image #1]", "PICTURE").replace(
                "<image_description>A diagram.</image_description>", "PICTURE"
            )
            for chunk in document.chunked_pages
        ]

    assert shape(previewed) == shape(indexed)
    assert any("PICTURE" in text for text in shape(indexed))


async def test_a_chunk_that_held_only_a_failed_picture_is_not_indexed() -> None:
    document = _document(b"a", before=1, after=0)
    document.pages[0].content = f"{PARAGRAPH}\n\n" + "x" * 250 + f"\n\n{document.pages[0].content}"
    settings = RAGSettings(chunk_size=80, chunk_overlap=0, chunking_strategy="structured")

    processed = await process(
        DocumentProcessor(settings, _Says(ImageDescriptionFailed())), document
    )

    assert all(chunk.chunk_content.strip() for chunk in processed.chunked_pages)
    assert all("agenticos:picture" not in c.chunk_content for c in processed.chunked_pages)
    assert [c.chunk_num for c in processed.chunked_pages] == list(
        range(len(processed.chunked_pages))
    )


async def test_each_described_picture_is_stored_once_and_named_in_its_tag() -> None:
    store = _Store()
    document = _document(b"a", b"a", b"b")

    processed = await process(
        DocumentProcessor(_settings(), _Says("One.", "Two."), picture_store=store), document
    )

    sha = {data: hashlib.sha256(data).hexdigest() for data in (b"a", b"b")}
    assert store.kept == [(sha[b"a"], 2), (sha[b"b"], 2)]
    page = processed.pages[0].content
    assert page.count('<image_description id="00000000-0000-4000-8000-000000000001">') == 2
    assert page.count('<image_description id="00000000-0000-4000-8000-000000000002">') == 1
    assert store.retained == [set(sha.values())]


async def test_a_picture_left_undescribed_is_not_stored() -> None:
    store = _Store()

    await process(
        DocumentProcessor(_settings(), _Says(ImageDescriptionFailed()), picture_store=store),
        _document(b"a"),
    )

    assert store.kept == []
    assert store.retained == [{hashlib.sha256(b"a").hexdigest()}]


async def test_a_refused_document_drops_nothing_it_stored_before() -> None:
    store = _Store()

    with pytest.raises(ImageModelUnusable):
        await process(
            DocumentProcessor(_settings(), _Says(ImageModelUnusable()), picture_store=store),
            _document(b"a"),
        )

    assert store.retained == []


async def test_a_preview_neither_stores_nor_drops_a_picture() -> None:
    store = _Store()

    await process(
        DocumentProcessor(_settings(), DeferredDescriber(), picture_store=store), _document(b"a")
    )

    assert store.kept == [] and store.retained == []


async def test_a_document_gone_mid_parse_keeps_its_tags_without_an_id() -> None:
    class _Gone(_Store):
        async def keep(self, digest: str, data: bytes, mime_type: str, page_num: int) -> str | None:
            return None

    processed = await process(
        DocumentProcessor(_settings(), _Says("One."), picture_store=_Gone()), _document(b"a")
    )

    assert "<image_description>One.</image_description>" in processed.pages[0].content


def test_a_processor_bound_to_a_document_keeps_its_pictures_there() -> None:
    shared = DocumentProcessor(_settings(), _Says("One."))
    store, cache = _Store(), _NoCache()

    bound = shared.for_document(description_cache=cache, picture_store=store)

    assert (bound.picture_store, bound.description_cache) == (store, cache)
    assert (shared.picture_store, shared.description_cache) == (None, None)


def test_a_processor_that_describes_nothing_is_not_bound() -> None:
    shared = DocumentProcessor(_settings())

    assert shared.for_document(description_cache=_NoCache(), picture_store=_Store()) is shared


async def test_a_description_reaches_the_index_up_to_the_chunk_size() -> None:
    # The whole chunk's worth, not a smaller fixed cut: the details a model wrote
    # at the end of a long description are still searchable.
    settings = RAGSettings(chunk_size=2500, chunk_overlap=0)
    said = "detail " * 500  # 3500 characters

    document = await process(DocumentProcessor(settings, _Says(said)), _document(b"a"))

    [holding] = [c for c in document.chunked_pages if "<image_description" in c.chunk_content]
    body = holding.chunk_content[
        holding.chunk_content.index("<image_description") : holding.chunk_content.index(
            "</image_description>"
        )
    ].split(">", 1)[1]
    assert 2400 < len(body) <= 2500
    assert body.endswith("…")


async def test_long_descriptions_split_their_chunk_between_them() -> None:
    """Each description is cut to the chunk size, and a chunk they overfill is cut between them."""
    settings = RAGSettings(chunk_size=300, chunk_overlap=0)
    document = _document(b"a", b"b", b"c", before=1, after=0)

    processed = await process(DocumentProcessor(settings, _Says("x" * 1000)), document)

    bound = 300 + 300 + TAG_OVERHEAD
    assert all(len(chunk.chunk_content) <= bound for chunk in processed.chunked_pages)
    assert sum(chunk.image_count or 0 for chunk in processed.chunked_pages) == 3
    assert [c.chunk_num for c in processed.chunked_pages] == list(
        range(len(processed.chunked_pages))
    )


@pytest.mark.parametrize("missing", [1, 3])
async def test_retry_asks_only_for_missing_descriptions(missing: int) -> None:
    class Describer(_Says):
        @property
        def cache_key(self) -> DescriptionKey:
            return DescriptionKey("vision", "same-settings")

    images = [bytes([index]) for index in range(8)]
    saved = {hashlib.sha256(data).hexdigest(): "Already saved" for data in images[:-missing]}

    class Cache(_NoCache):
        async def load(self, key: DescriptionKey, digests: Collection[str]) -> dict[str, str]:
            return saved.copy()

    model = Describer("Recovered")
    processor = DocumentProcessor(_settings(), model, description_cache=Cache())
    processor.retry_failures = PictureFailures(failed=missing, total=8)
    result = await process(processor, _document(*images))
    assert model.calls == missing
    assert result.picture_outcome and result.picture_outcome.failed == 0
    assert [image.description for image in result.pages[0].images] == (
        ["Already saved"] * (8 - missing) + ["Recovered"] * missing
    )
    saved.clear()
    with pytest.raises(ParserRefused):
        await process(processor, _document(*images))
    assert model.calls == missing
