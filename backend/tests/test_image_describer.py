"""What a failed picture description means: this picture, or the whole document."""

import logging
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic_ai.exceptions import (
    ContentFilterError,
    FallbackExceptionGroup,
    ModelAPIError,
    ModelAuthenticationError,
    ModelConnectionError,
    ModelHTTPError,
    ModelNotFoundError,
    ModelQuotaExceededError,
    ModelRateLimitError,
    ModelRequestRejectedError,
    ModelRequestTimeout,
    ModelServerError,
    ModelTimeoutError,
    ModelUnavailableError,
    UnexpectedModelBehavior,
)

from app.core.exceptions import AppException, BadRequestError
from app.services.rag._structure import ALT_TEXT_LIMIT
from app.services.rag.config import RAGSettings
from app.services.rag.documents import DocumentProcessor
from app.services.rag.image_describer import (
    BaseImageDescriber,
    DeferredDescriber,
    DescriptionDeferred,
    ImageDescriptionFailed,
    ImageModelUnusable,
    PydanticAIImageDescriber,
    hinted_prompt,
)
from app.services.rag.ingestion import IngestionService
from app.services.rag.models import (
    Document,
    DocumentImage,
    DocumentMetadata,
    DocumentPage,
    PictureFate,
)
from tests.rag_processing import process

pytestmark = pytest.mark.anyio

SECRET = "sk-secret-provider-text"


def _api(cls: type[ModelAPIError]) -> ModelAPIError:
    return cls("m", SECRET)


TEMPORARY = [
    _api(ModelRateLimitError),
    _api(ModelUnavailableError),
    _api(ModelServerError),
    _api(ModelConnectionError),
    ModelTimeoutError("m", SECRET),
    ModelRequestTimeout("m", 30.0),
    ModelHTTPError(429, "m", SECRET),
    ModelHTTPError(503, "m", SECRET),
]
UNUSABLE = [
    _api(ModelAuthenticationError),
    _api(ModelNotFoundError),
    _api(ModelQuotaExceededError),
]
THIS_PICTURE = [
    _api(ModelRequestRejectedError),
    ModelHTTPError(400, "m", SECRET),
    _api(ModelAPIError),
    ContentFilterError(SECRET),
    UnexpectedModelBehavior(SECRET),
]


async def _describe(error: BaseException) -> str:
    describer = PydanticAIImageDescriber(MagicMock(model_name="gpt-4.1", system="openai"))
    with patch("pydantic_ai.Agent") as agent_cls:
        agent_cls.return_value.run = AsyncMock(side_effect=error)
        return await describer.describe(b"png")


@pytest.mark.parametrize("error", TEMPORARY, ids=lambda e: type(e).__name__)
async def test_a_temporary_failure_fails_the_picture_only(error: BaseException) -> None:
    with pytest.raises(ImageDescriptionFailed) as raised:
        await _describe(error)

    assert SECRET not in raised.value.message
    assert SECRET not in str(raised.value.details)
    assert raised.value.details is not None and raised.value.details["kind"] == "temporary"


@pytest.mark.parametrize("error", UNUSABLE, ids=lambda e: type(e).__name__)
async def test_an_unusable_model_refuses_the_document(error: BaseException) -> None:
    with pytest.raises(ImageModelUnusable) as raised:
        await _describe(error)

    assert SECRET not in raised.value.message
    assert SECRET not in str(raised.value.details)
    assert raised.value.details is not None
    assert raised.value.details["kind"] == type(error).__name__


@pytest.mark.parametrize("error", THIS_PICTURE, ids=lambda e: type(e).__name__)
async def test_a_rejected_picture_fails_that_picture_only(error: BaseException) -> None:
    with pytest.raises(ImageDescriptionFailed) as raised:
        await _describe(error)

    assert SECRET not in raised.value.message
    assert SECRET not in str(raised.value.details)


def _group(*leaves: BaseException) -> FallbackExceptionGroup:
    return FallbackExceptionGroup("all models failed", list(leaves))


async def test_a_fallback_group_with_an_unusable_leaf_refuses_the_document() -> None:
    group = _group(
        _api(ModelRateLimitError), _api(ModelAuthenticationError), ContentFilterError("x")
    )

    with pytest.raises(ImageModelUnusable):
        await _describe(group)


async def test_a_fallback_group_of_temporary_leaves_is_temporary() -> None:
    group = _group(_api(ModelRateLimitError), ContentFilterError("x"))

    with pytest.raises(ImageDescriptionFailed) as raised:
        await _describe(group)

    assert raised.value.details is not None and raised.value.details["kind"] == "temporary"


async def test_a_fallback_group_of_rejections_fails_the_picture() -> None:
    with pytest.raises(ImageDescriptionFailed) as raised:
        await _describe(_group(ContentFilterError("x"), UnexpectedModelBehavior("y")))

    assert raised.value.details is not None and raised.value.details["kind"] == "rejected"


async def test_our_own_errors_pass_through() -> None:
    with pytest.raises(BadRequestError):
        await _describe(BadRequestError(message="over budget"))


async def test_an_empty_answer_is_no_description_not_a_failure() -> None:
    describer = PydanticAIImageDescriber(MagicMock(model_name="gpt-4.1", system="openai"))
    with patch("pydantic_ai.Agent") as agent_cls:
        agent_cls.return_value.run = AsyncMock(return_value=MagicMock(output="", usage=MagicMock()))
        with patch("app.services.rag.image_describer.record_ambient_usage"):
            assert await describer.describe(b"png") == ""


async def test_the_failure_log_names_the_class_not_the_provider_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING), pytest.raises(ImageDescriptionFailed):
        await _describe(_api(ModelServerError))

    assert SECRET not in caplog.text


class _Scripted(BaseImageDescriber):
    """Answers per call: an exception is raised, a string is returned."""

    def __init__(self, *script: str | BaseException) -> None:
        self.script = list(script)
        self.calls = 0

    async def describe(self, image_bytes: bytes, mime_type: str = "image/png") -> str:
        answer = self.script[self.calls]
        self.calls += 1
        if isinstance(answer, BaseException):
            raise answer
        return answer


def _document(*pictures: bytes) -> Document:
    tokens = "".join(
        f"\n\n<!-- agenticos:picture {n:08d}-0000-0000-0000-000000000000 -->"
        for n in range(len(pictures))
    )
    return Document(
        pages=[
            DocumentPage(
                page_num=1,
                content="Text of the page." + tokens,
                images=[
                    DocumentImage(
                        image_id=f"{n:08d}-0000-0000-0000-000000000000",
                        page_num=1,
                        image_bytes=data,
                    )
                    for n, data in enumerate(pictures)
                ],
            )
        ],
        metadata=DocumentMetadata(filename="a.pdf", filetype="pdf", filesize=1),
    )


async def test_a_failed_picture_is_counted_and_the_next_is_described() -> None:
    failed = ImageDescriptionFailed(details={"kind": "temporary"})
    describer = _Scripted(failed, failed, failed, "Second.", failed, failed, failed)
    document = _document(b"a", b"b", b"c")

    await process(DocumentProcessor(RAGSettings(), describer), document)

    assert describer.calls == 7
    assert document.pages[0].content == (
        "Text of the page.\n\n<image_description>Second.</image_description>"
    )
    assert document.picture_outcome is not None
    assert (document.picture_outcome.failed, document.picture_outcome.total) == (2, 3)


async def test_an_unusable_model_stops_the_calls_and_fails_the_document() -> None:
    describer = _Scripted("One.", ImageModelUnusable(), "never")

    with pytest.raises(ImageModelUnusable):
        await process(DocumentProcessor(RAGSettings(), describer), _document(b"a", b"b", b"c"))

    assert describer.calls == 2


@pytest.mark.security
async def test_a_budget_error_fails_the_document() -> None:
    describer = _Scripted(BadRequestError(message="budget"), "never")

    with pytest.raises(AppException):
        await process(DocumentProcessor(RAGSettings(), describer), _document(b"a", b"b"))

    assert describer.calls == 1


async def test_an_empty_answer_leaves_no_line_and_no_failure() -> None:
    document = _document(b"a")

    await process(DocumentProcessor(RAGSettings(), _Scripted("")), document)

    assert document.pages[0].content == "Text of the page."
    assert document.picture_outcome is not None
    assert (document.picture_outcome.failed, document.picture_outcome.total) == (0, 1)


async def test_ocr_lets_an_unusable_model_through_and_swallows_a_failed_picture() -> None:
    from app.services.rag.documents import PyMuPDFParser

    parser = PyMuPDFParser(enable_ocr=True)
    page = MagicMock(number=0)
    page.get_pixmap.return_value.tobytes.return_value = b"png"

    with pytest.raises(ImageModelUnusable):
        await parser._ocr_page(page, _Scripted(ImageModelUnusable()))
    assert await parser._ocr_page(page, _Scripted(ImageDescriptionFailed())) is None


async def test_ingest_file_refuses_without_retry_when_the_model_is_unusable(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    unusable = ImageModelUnusable(
        message="The image description model cannot be used (ModelAuthenticationError)"
    )
    processor = MagicMock(process_file=AsyncMock(side_effect=unusable))
    service = IngestionService(processor=processor, vector_store=MagicMock())
    path = tmp_path / "a.pdf"
    path.write_bytes(b"%PDF-1.4")

    with caplog.at_level(logging.WARNING, logger="app.services.rag.ingestion"):
        result = await service.ingest_file(filepath=path, collection_name="kb")

    assert result.refused
    assert result.error_message == unusable.message
    assert all(r.exc_info is None for r in caplog.records)


@pytest.mark.parametrize(
    "error",
    [RuntimeError(SECRET), BadRequestError(message="budget")],
    ids=lambda e: type(e).__name__,
)
async def test_an_error_that_is_not_the_models_is_not_a_picture_failure(
    error: BaseException,
) -> None:
    with pytest.raises(type(error)):
        await _describe(error)


async def test_a_picture_the_parser_named_but_could_not_extract_counts_as_failed() -> None:
    document = _document(b"a")
    document.pages[0].missing_pictures = 2

    await process(DocumentProcessor(RAGSettings(), _Scripted("A chart.")), document)

    assert document.picture_outcome is not None
    assert (document.picture_outcome.failed, document.picture_outcome.total) == (2, 3)


async def test_without_a_describer_nothing_is_counted() -> None:
    document = _document()
    document.pages[0].missing_pictures = 2

    await process(DocumentProcessor(RAGSettings(), None), document)

    assert document.picture_outcome is None


async def test_a_fallback_group_reports_the_status_of_the_failure_that_decided_it() -> None:
    group = FallbackExceptionGroup(
        "all failed", [ModelHTTPError(400, "a", SECRET), ModelHTTPError(503, "b", SECRET)]
    )

    with pytest.raises(ImageDescriptionFailed) as raised:
        await _describe(group)

    assert raised.value.details is not None
    assert (raised.value.details["kind"], raised.value.details["status"]) == ("temporary", 503)


async def test_every_picture_found_is_recorded_with_what_became_of_it() -> None:
    document = _document(b"small", b"a", b"b", b"c")
    page = document.pages[0]
    page.page_size = (100.0, 100.0)
    boxes = [(0.0, 0.0, 1.0, 1.0), (0.0, 0.0, 50.0, 50.0), None, (10.0, 10.0, 60.0, 60.0)]
    for image, box in zip(page.images, boxes, strict=True):
        image.bbox = box
    failed = ImageDescriptionFailed()
    describer = _Scripted("A chart.", failed, failed, failed, "")

    await process(DocumentProcessor(RAGSettings(min_image_area_percent=1), describer), document)

    assert [(p.fate, p.bbox, p.description) for p in document.pictures] == [
        (PictureFate.TOO_SMALL, (0.0, 0.0, 1.0, 1.0), ""),
        (PictureFate.DESCRIBED, (0.0, 0.0, 50.0, 50.0), "A chart."),
        (PictureFate.FAILED, None, ""),
        (PictureFate.FAILED, (10.0, 10.0, 60.0, 60.0), ""),
    ]
    assert {(p.page_num, p.page_size) for p in document.pictures} == {(1, (100.0, 100.0))}


@pytest.mark.parametrize(
    ("text", "fate"),
    [
        # A background or a scan behind its own text layer repeats what the page says.
        ("The page says this in words of its own, long enough to read. " * 2, "too_large"),
        # A page that is one picture (an image export, a scan read with OCR off): the
        # picture is all it says, and dropping it would leave the document empty.
        ("Page 3", "too_large"),
        ("", "described"),
        ("  \n\n  ", "described"),
    ],
)
async def test_the_maximum_size_keeps_a_page_sized_picture_that_is_all_the_page_says(
    text: str, fate: str
) -> None:
    document = _document(b"page")
    page = document.pages[0]
    page.content = page.content.replace("Text of the page.", text)
    page.page_size = (100.0, 100.0)
    page.images[0].bbox = (0.0, 0.0, 100.0, 100.0)

    await process(DocumentProcessor(RAGSettings(), _Scripted("Invoice 114, 4 350 EUR.")), document)

    assert [p.fate for p in document.pictures] == [PictureFate(fate)]


async def test_a_recorded_description_is_kept_to_its_limit() -> None:
    document = _document(b"a")

    await process(DocumentProcessor(RAGSettings(), _Scripted("x" * 5000)), document)

    [picture] = document.pictures
    assert picture.description == "x" * 4000


async def test_a_model_without_image_input_is_named_as_the_likely_cause() -> None:
    """OpenRouter answers a text-only model with 404, which reads as "not found"."""
    with pytest.raises(ImageModelUnusable) as raised:
        await _describe(_api(ModelNotFoundError))

    assert "does not accept images" in raised.value.message
    assert "Choose a model that reads images" in raised.value.message


async def test_a_deferred_describer_asks_nothing_and_marks_every_picture_pending() -> None:
    """A preview is the parser alone: where each picture sits, never what it shows."""
    document = _document(b"small", b"a", b"a")
    page = document.pages[0]
    page.page_size = (100.0, 100.0)
    for image, box in zip(
        page.images,
        [(0.0, 0.0, 1.0, 1.0), (0.0, 0.0, 50.0, 50.0), (0.0, 50.0, 50.0, 100.0)],
        strict=True,
    ):
        image.bbox = box

    await process(
        DocumentProcessor(RAGSettings(min_image_area_percent=1), DeferredDescriber()), document
    )

    assert [p.fate for p in document.pictures] == [
        PictureFate.TOO_SMALL,
        PictureFate.PENDING,
        PictureFate.PENDING,
    ]
    # Each place a picture is drawn keeps a label numbered by its record.
    assert page.content == "Text of the page.\n\n[Image #2]\n\n[Image #3]"
    # Nothing was asked, so nothing failed.
    assert document.picture_outcome is None


async def test_a_deferred_scan_is_recorded_as_a_whole_page_pending() -> None:
    document = _document()
    page = document.pages[0]
    page.page_size = (595.0, 842.0)
    page.scan_deferred = True

    await process(DocumentProcessor(RAGSettings(), DeferredDescriber()), document)

    assert [(p.fate, p.scan, p.bbox) for p in document.pictures] == [
        (PictureFate.PENDING, True, (0, 0, 595.0, 842.0))
    ]


async def test_ocr_leaves_a_scan_to_the_index() -> None:
    from app.services.rag.documents import PyMuPDFParser

    parser = PyMuPDFParser(enable_ocr=True)
    page = MagicMock(number=0)
    page.get_pixmap.return_value.tobytes.return_value = b"png"

    with pytest.raises(DescriptionDeferred):
        await parser._ocr_page(page, DeferredDescriber())


async def test_alt_text_reaches_the_model_as_data_after_the_prompt() -> None:
    describer = PydanticAIImageDescriber(
        MagicMock(model_name="gpt-4.1", system="openai"), prompt="Describe."
    )
    with patch("pydantic_ai.Agent") as agent_cls:
        run = AsyncMock(return_value=MagicMock(output="A timetable.", usage=MagicMock()))
        agent_cls.return_value.run = run
        with patch("app.services.rag.image_describer.record_ambient_usage"):
            said = await describer.describe_with_hint(b"png", "image/png", "Shuttle\n  times")

    assert said == "A timetable."
    asked = run.call_args.args[0][1]
    assert asked.startswith("Describe.\n\n")
    assert "<alt_text>Shuttle times</alt_text>" in asked


def test_a_hint_is_one_line_cut_to_its_limit() -> None:
    asked = hinted_prompt("Describe.", "word " * ALT_TEXT_LIMIT)
    quoted = asked.split("<alt_text>")[1].split("</alt_text>")[0]

    assert len(quoted) == ALT_TEXT_LIMIT
    assert "\n" not in quoted


async def test_a_describer_without_hints_describes_the_picture_alone() -> None:
    class Plain(BaseImageDescriber):
        async def describe(self, image_bytes: bytes, mime_type: str = "image/png") -> str:
            return f"{len(image_bytes)} bytes of {mime_type}"

    assert await Plain().describe_with_hint(b"png", "image/jpeg", "ignored") == (
        "3 bytes of image/jpeg"
    )
