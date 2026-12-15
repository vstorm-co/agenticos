"""The PyMuPDF OCR fallback and the loop it runs on (#550).

`_ocr_page` used to drive the image describer through a second event loop
(`asyncio.new_event_loop().run_until_complete`) while `parse` was already
awaiting on the running one. The nested loop raised `RuntimeError`, a broad
`except` logged it as "LLM OCR failed", and every scanned page OCR'd to
`""` - the document indexed empty, indistinguishable from a PDF that
genuinely had no text.
"""

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pymupdf
import pytest

from app.services.rag.config import RAGSettings
from app.services.rag.documents import DocumentProcessor, PyMuPDFParser
from app.services.rag.image_describer import (
    BaseImageDescriber,
    DeferredDescriber,
    ImageDescriptionFailed,
)
from app.services.rag.models import PictureFailures
from app.services.rag.parser_errors import ParserRefused

pytestmark = pytest.mark.anyio


class LoopRecordingDescriber(BaseImageDescriber):
    def __init__(self, text: str) -> None:
        self.text = text
        self.loops: list[asyncio.AbstractEventLoop] = []

    async def describe(self, image_bytes: bytes, mime_type: str = "image/png") -> str:
        self.loops.append(asyncio.get_running_loop())
        return self.text


def _scanned_pdf(path: Path) -> Path:
    doc = pymupdf.open()
    doc.new_page()
    doc.save(str(path))
    doc.close()
    return path


async def test_a_scanned_page_indexes_with_its_ocr_text(tmp_path: Path) -> None:
    describer = LoopRecordingDescriber("Text the vision model recovered from the scan.")
    parser = PyMuPDFParser(enable_ocr=True, image_describer=describer)

    document = await parser.parse(_scanned_pdf(tmp_path / "scan.pdf"))

    assert document.pages[0].content == describer.text


async def test_ocr_runs_on_the_callers_loop_not_a_nested_one(tmp_path: Path) -> None:
    describer = LoopRecordingDescriber("Recovered text long enough to beat the empty page.")
    parser = PyMuPDFParser(enable_ocr=True, image_describer=describer)

    await parser.parse(_scanned_pdf(tmp_path / "scan.pdf"))

    assert describer.loops == [asyncio.get_running_loop()]


async def test_a_page_that_cannot_render_skips_ocr_without_failing_the_parse() -> None:
    describer = LoopRecordingDescriber("never reached")
    parser = PyMuPDFParser(enable_ocr=True, image_describer=describer)
    page = SimpleNamespace(
        number=0,
        get_pixmap=lambda dpi: (_ for _ in ()).throw(RuntimeError("render failed")),
    )

    assert await parser._ocr_page(page, describer) is None
    assert describer.loops == []


async def test_ocr_without_a_describer_returns_nothing(tmp_path: Path) -> None:
    parser = PyMuPDFParser(enable_ocr=True)

    document = await parser.parse(_scanned_pdf(tmp_path / "scan.pdf"))

    assert document.pages[0].content == ""


def _scan_with_a_picture(path: Path) -> Path:
    doc = pymupdf.open()
    page = doc.new_page()
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 40), False)
    pixmap.set_rect(pixmap.irect, (200, 30, 30))
    page.insert_image(pymupdf.Rect(100, 100, 400, 400), pixmap=pixmap)
    doc.save(str(path))
    doc.close()
    return path


async def test_ocr_reads_a_scan_with_the_model_while_pictures_are_left_alone(
    tmp_path: Path,
) -> None:
    describer = LoopRecordingDescriber("Text the vision model recovered from the scan.")
    parser = PyMuPDFParser(enable_ocr=True, image_describer=describer, pictures=False)

    document = await parser.parse(_scan_with_a_picture(tmp_path / "scan.pdf"))

    assert document.pages[0].content == describer.text
    assert document.pages[0].images == []
    assert len(describer.loops) == 1


async def test_with_pictures_on_the_same_scan_also_yields_its_picture(tmp_path: Path) -> None:
    describer = LoopRecordingDescriber("Text the vision model recovered from the scan.")
    parser = PyMuPDFParser(enable_ocr=True, image_describer=describer)

    document = await parser.parse(_scan_with_a_picture(tmp_path / "scan.pdf"))

    assert len(document.pages[0].images) == 1


async def test_a_preview_leaves_a_scan_unread_and_says_so(tmp_path: Path) -> None:
    """A preview parse asks no model: the scan stays empty, marked for the index."""
    parser = PyMuPDFParser(enable_ocr=True, image_describer=DeferredDescriber(), pictures=False)

    document = await parser.parse(_scanned_pdf(tmp_path / "scan.pdf"))

    assert document.pages[0].content == ""
    assert document.pages[0].scan_deferred is True


async def test_a_page_with_text_is_not_marked_as_a_scan(tmp_path: Path) -> None:
    path = tmp_path / "text.pdf"
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "A page that carries its own text layer. " * 3)
    doc.save(str(path))
    doc.close()
    parser = PyMuPDFParser(enable_ocr=True, image_describer=DeferredDescriber(), pictures=False)

    document = await parser.parse(path)

    assert document.pages[0].scan_deferred is False


async def test_a_preview_of_a_scan_alone_ends_with_its_pages_pending(tmp_path: Path) -> None:
    """No text before the model reads it is not a failure for a preview: indexing reads it."""
    processor = DocumentProcessor(
        RAGSettings(enable_ocr=True, enable_image_description=False),
        image_describer=DeferredDescriber(),
    )

    document = await processor.process_file(_scanned_pdf(tmp_path / "scan.pdf"))

    assert document.chunked_pages == []
    assert [record.scan for record in document.pictures] == [True]


async def test_a_scan_nobody_reads_is_still_refused(tmp_path: Path) -> None:
    processor = DocumentProcessor(RAGSettings(enable_ocr=False, enable_image_description=False))

    with pytest.raises(ValueError, match="produced no indexable text"):
        await processor.process_file(_scanned_pdf(tmp_path / "scan.pdf"))


async def test_picture_retry_cannot_replace_text_after_ocr_failure(tmp_path: Path) -> None:
    class BrokenOCR(BaseImageDescriber):
        async def describe(self, image_bytes: bytes, mime_type: str = "image/png") -> str:
            raise ImageDescriptionFailed()

    describer = BrokenOCR()
    processor = DocumentProcessor(RAGSettings(), describer)
    processor.pdf_parser = PyMuPDFParser(enable_ocr=True, image_describer=describer)
    processor.retry_failures = PictureFailures(failed=1, total=1)
    with pytest.raises(ParserRefused, match="OCR failed"):
        await processor.process_file(_scan_with_a_picture(tmp_path / "scan.pdf"))
