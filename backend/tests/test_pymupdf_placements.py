"""PyMuPDF attaches a picture to the pages that draw it, not to every page whose resources list it."""

import logging
import random
from pathlib import Path
from unittest.mock import patch

import pymupdf
import pytest

from app.services.rag.config import RAGSettings
from app.services.rag.documents import DocumentProcessor, PyMuPDFParser
from app.services.rag.image_describer import BaseImageDescriber
from app.services.rag.models import Document, DocumentImage, DocumentMetadata, DocumentPage

pytestmark = pytest.mark.anyio


class RecordingDescriber(BaseImageDescriber):
    def __init__(self) -> None:
        self.calls: list[bytes] = []

    async def describe(self, image_bytes: bytes, mime_type: str = "image/png") -> str:
        self.calls.append(image_bytes)
        return f"Picture {len(self.calls)}."


def _png(seed: int, side: int = 40) -> bytes:
    pixels = random.Random(seed).randbytes(side * side * 3)
    return bytes(pymupdf.Pixmap(pymupdf.csRGB, side, side, pixels, False).tobytes("png"))


def _inline(doc: pymupdf.Document, page: pymupdf.Page, rect: tuple[int, int, int]) -> None:
    """Draw a 4x4 inline image (no xref) at `rect` = (x, y, side)."""
    contents = page.get_contents()[0]
    x, y, side = rect
    hexdata = bytes(range(48)).hex().encode()
    doc.update_stream(
        contents,
        doc.xref_stream(contents)
        + f"\nq {side} 0 0 {side} {x} {y} cm BI /W 4 /H 4 /BPC 8 /CS /RGB /F /AHx ID ".encode()
        + hexdata
        + b"> EI Q\n",
    )


@pytest.fixture
def museum_pdf(tmp_path: Path) -> Path:
    """Four pictures, each drawn on one page; every page's resources list all four."""
    path = tmp_path / "museum.pdf"
    with pymupdf.open() as doc:
        xrefs: list[int] = []
        for index in range(6):
            page = doc.new_page()
            page.insert_text((72, 300), f"Gallery {index + 1} " + "Exhibit text. " * 10)
            if index < 4:
                xrefs.append(page.insert_image(pymupdf.Rect(72, 72, 172, 172), stream=_png(index)))
        listed = " ".join(f"/Shared{number} {xref} 0 R" for number, xref in enumerate(xrefs))
        for page in doc:
            resources = int(doc.xref_get_key(page.xref, "Resources")[1].split()[0])
            kind, own = doc.xref_get_key(resources, "XObject")
            kept = own[2:-2] if kind == "dict" else ""
            doc.xref_set_key(resources, "XObject", f"<<{kept} {listed}>>")
        doc.save(path)
    return path


async def test_each_page_gets_only_the_picture_it_draws(museum_pdf: Path) -> None:
    document = await PyMuPDFParser(image_describer=RecordingDescriber()).parse(museum_pdf)

    assert [len(page.images) for page in document.pages] == [1, 1, 1, 1, 0, 0]
    assert len({image.image_bytes for page in document.pages for image in page.images}) == 4


async def test_a_placement_carries_its_box_and_the_pages_size(museum_pdf: Path) -> None:
    document = await PyMuPDFParser(image_describer=RecordingDescriber()).parse(museum_pdf)

    assert document.pages[0].page_size == (595.0, 842.0)
    assert document.pages[0].images[0].bbox == (72.0, 72.0, 172.0, 172.0)


async def test_an_inline_image_is_extracted_from_its_text_block(tmp_path: Path) -> None:
    path = tmp_path / "inline.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((72, 300), "Inline picture " * 5)
        _inline(doc, page, (72, 72, 100))
        doc.save(path)

    document = await PyMuPDFParser(image_describer=RecordingDescriber()).parse(path)

    [image] = document.pages[0].images
    assert image.bbox == (72.0, 670.0, 172.0, 770.0)
    assert image.image_bytes.startswith(b"\x89PNG")


async def test_an_inline_image_is_only_looked_up_when_the_page_has_one(museum_pdf: Path) -> None:
    original = pymupdf.Page.get_text
    kinds: list[str] = []

    def spy(self: pymupdf.Page, option: str = "text", *args: object, **kwargs: object) -> object:
        kinds.append(option)
        return original(self, option, *args, **kwargs)  # type: ignore[arg-type]

    with patch.object(pymupdf.Page, "get_text", spy):
        await PyMuPDFParser(image_describer=RecordingDescriber()).parse(museum_pdf)

    assert "dict" not in kinds


async def test_a_picture_placed_on_three_pages_is_extracted_once(tmp_path: Path) -> None:
    path = tmp_path / "logo.pdf"
    with pymupdf.open() as doc:
        xref = 0
        for _ in range(3):
            page = doc.new_page()
            page.insert_text((72, 300), "Logo page " * 6)
            xref = page.insert_image(
                pymupdf.Rect(72, 72, 172, 172), stream=None if xref else _png(7), xref=xref
            )
        doc.save(path)
    original = pymupdf.Document.extract_image

    with patch.object(
        pymupdf.Document, "extract_image", autospec=True, side_effect=original
    ) as extract:
        document = await PyMuPDFParser(image_describer=RecordingDescriber()).parse(path)

    assert extract.call_count == 1
    assert [len(page.images) for page in document.pages] == [1, 1, 1]


async def test_an_image_the_pdf_cannot_give_up_is_skipped_without_its_content_in_the_log(
    museum_pdf: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING)
    with patch.object(pymupdf.Document, "extract_image", side_effect=ValueError("secret text")):
        document = await PyMuPDFParser(image_describer=RecordingDescriber()).parse(museum_pdf)

    assert all(not page.images for page in document.pages)
    assert "Skipping an unreadable image on page 1" in caplog.text
    assert "secret text" not in caplog.text


async def test_a_picture_placed_twice_on_a_page_gets_one_description_line(tmp_path: Path) -> None:
    path = tmp_path / "twice.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((72, 300), "Twice " * 12)
        xref = page.insert_image(pymupdf.Rect(72, 72, 172, 172), stream=_png(3))
        page.insert_image(pymupdf.Rect(272, 72, 372, 172), xref=xref)
        doc.save(path)
    describer = RecordingDescriber()

    document = await DocumentProcessor(RAGSettings(), describer).process_file(path)

    assert len(describer.calls) == 1
    assert document.pages[0].content.count("[Image: Picture 1.]") == 1
    assert {chunk.image_count for chunk in document.chunked_pages} == {1}


def _icon_pdf(tmp_path: Path) -> Path:
    path = tmp_path / "icon.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((72, 300), "Icon page " * 8)
        page.insert_image(pymupdf.Rect(72, 72, 82, 82), stream=_png(5))
        page.insert_image(pymupdf.Rect(100, 400, 300, 600), stream=_png(6))
        doc.save(path)
    return path


async def test_a_tiny_placement_is_dropped_at_the_default_threshold(tmp_path: Path) -> None:
    describer = RecordingDescriber()

    document = await DocumentProcessor(RAGSettings(), describer).process_file(_icon_pdf(tmp_path))

    assert len(document.pages[0].images) == 1
    assert len(describer.calls) == 1
    assert {chunk.image_count for chunk in document.chunked_pages} == {1}


async def test_a_threshold_of_zero_keeps_every_picture(tmp_path: Path) -> None:
    describer = RecordingDescriber()
    settings = RAGSettings(min_image_area_percent=0)

    document = await DocumentProcessor(settings, describer).process_file(_icon_pdf(tmp_path))

    assert len(document.pages[0].images) == 2
    assert len(describer.calls) == 2


async def test_a_background_is_clipped_to_the_page_before_the_percentage(tmp_path: Path) -> None:
    path = tmp_path / "bleed.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((72, 300), "Bleed " * 12)
        page.insert_image(pymupdf.Rect(590, 836, 5000, 5000), stream=_png(8))
        doc.save(path)
    settings = RAGSettings(min_image_area_percent=0.5)

    document = await DocumentProcessor(settings, RecordingDescriber()).process_file(path)

    assert document.pages[0].images == []


async def test_a_rotated_page_measures_in_unrotated_space(tmp_path: Path) -> None:
    path = tmp_path / "rotated.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((72, 300), "Rotated " * 12)
        page.insert_image(pymupdf.Rect(10, 20, 110, 70), stream=_png(9))
        page.set_rotation(90)
        doc.save(path)

    document = await PyMuPDFParser(image_describer=RecordingDescriber()).parse(path)

    assert document.pages[0].page_size == (595.0, 842.0)
    assert document.pages[0].images[0].bbox == (10.0, 20.0, 110.0, 70.0)


async def test_pictures_without_placement_data_pass_the_filter() -> None:
    from app.services.rag.models import Document, DocumentImage, DocumentMetadata, DocumentPage

    unmeasured = DocumentPage(page_num=1, content="a", images=[DocumentImage(image_bytes=b"x")])
    unplaced = DocumentPage(
        page_num=2,
        content="b",
        images=[DocumentImage(image_bytes=b"y")],
        page_size=(100.0, 100.0),
    )
    document = Document(
        pages=[unmeasured, unplaced],
        metadata=DocumentMetadata(filename="a.pdf", filesize=1, filetype="pdf"),
    )

    DocumentProcessor(RAGSettings(min_image_area_percent=100))._drop_small_images(document)

    assert [len(page.images) for page in document.pages] == [1, 1]


class FixedDescriber(BaseImageDescriber):
    def __init__(self, answer: str) -> None:
        self.answer = answer

    async def describe(self, image_bytes: bytes, mime_type: str = "image/png") -> str:
        return self.answer


def _page_with(images: list[bytes]) -> Document:
    return Document(
        pages=[
            DocumentPage(
                page_num=1,
                content="Text.",
                images=[DocumentImage(page_num=1, image_bytes=data) for data in images],
            )
        ],
        metadata=DocumentMetadata(filename="a.pdf", filetype="pdf", filesize=1),
    )


async def test_two_different_pictures_described_alike_keep_a_line_each():
    document = _page_with([_png(1), _png(2)])

    await DocumentProcessor(RAGSettings(), FixedDescriber("A bar chart."))._describe_images(
        document
    )

    assert document.pages[0].content.count("[Image: A bar chart.]") == 2


async def test_one_picture_drawn_twice_on_a_page_is_one_line():
    picture = _png(3)
    document = _page_with([picture, picture])

    await DocumentProcessor(RAGSettings(), FixedDescriber("A logo."))._describe_images(document)

    assert document.pages[0].content.count("[Image: A logo.]") == 1


async def test_control_characters_in_a_description_are_removed_before_chunking(tmp_path: Path):
    path = tmp_path / "a.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((72, 72), "Some page text that is long enough to keep.")
        page.insert_image(pymupdf.Rect(72, 100, 372, 400), stream=_png(4, side=60))
        pdf.save(path)

    document = await DocumentProcessor(
        RAGSettings(), FixedDescriber("A chart\r\nwith a\x00 NUL.")
    ).process_file(path)

    content = document.pages[0].content
    assert "\x00" not in content and "\r" not in content
    assert "[Image: A chart\nwith a NUL.]" in content
