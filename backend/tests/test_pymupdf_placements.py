"""PyMuPDF attaches a picture to the pages that draw it, not to every page whose resources list it."""

import logging
import random
from pathlib import Path
from unittest.mock import patch

import pymupdf
import pytest

from app.services.rag._pictures import picture_token
from app.services.rag.config import PdfParser, RAGSettings
from app.services.rag.documents import DocumentProcessor, PyMuPDFParser
from app.services.rag.image_describer import BaseImageDescriber
from app.services.rag.models import (
    Document,
    DocumentImage,
    DocumentMetadata,
    DocumentPage,
    PictureFate,
)
from tests.rag_processing import process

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
    """A `dict` read that keeps images decodes every picture; text lines alone do not."""
    original = pymupdf.Page.get_text
    image_reads: list[str] = []

    def spy(self: pymupdf.Page, option: str = "text", *args: object, **kwargs: object) -> object:
        flags = kwargs.get("flags")
        if option == "dict" and (
            not isinstance(flags, int) or flags & pymupdf.TEXT_PRESERVE_IMAGES
        ):
            image_reads.append(option)
        return original(self, option, *args, **kwargs)  # type: ignore[arg-type]

    with patch.object(pymupdf.Page, "get_text", spy):
        await PyMuPDFParser(image_describer=RecordingDescriber()).parse(museum_pdf)

    assert image_reads == []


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


async def test_a_picture_placed_twice_on_a_page_gets_a_line_at_each_place(tmp_path: Path) -> None:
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
    assert document.pages[0].content.count("<image_description>Picture 1.</image_description>") == 2
    assert sum(chunk.image_count or 0 for chunk in document.chunked_pages) == 2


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

    DocumentProcessor(RAGSettings(min_image_area_percent=100))._drop_by_size(document)

    assert [len(page.images) for page in document.pages] == [1, 1]


class FixedDescriber(BaseImageDescriber):
    def __init__(self, answer: str) -> None:
        self.answer = answer

    async def describe(self, image_bytes: bytes, mime_type: str = "image/png") -> str:
        return self.answer


def _page_with(images: list[bytes]) -> Document:
    pictures = [DocumentImage(page_num=1, image_bytes=data) for data in images]
    tokens = "".join(f"\n\n{picture_token(picture.image_id)}" for picture in pictures)
    return Document(
        pages=[DocumentPage(page_num=1, content="Text." + tokens, images=pictures)],
        metadata=DocumentMetadata(filename="a.pdf", filetype="pdf", filesize=1),
    )


async def test_two_different_pictures_described_alike_keep_a_line_each():
    document = _page_with([_png(1), _png(2)])

    await process(DocumentProcessor(RAGSettings(), FixedDescriber("A bar chart.")), document)

    assert (
        document.pages[0].content.count("<image_description>A bar chart.</image_description>") == 2
    )


async def test_one_picture_drawn_twice_on_a_page_keeps_a_line_for_each_place():
    picture = _png(3)
    document = _page_with([picture, picture])

    await process(DocumentProcessor(RAGSettings(), FixedDescriber("A logo.")), document)

    assert document.pages[0].content.count("<image_description>A logo.</image_description>") == 2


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
    assert "<image_description>A chart with a NUL.</image_description>" in content


class NamedDescriber(BaseImageDescriber):
    """Answers each distinct picture by order of first sight; counts the model calls."""

    def __init__(self, *answers: str) -> None:
        self.answers = list(answers)
        self.calls = 0

    async def describe(self, image_bytes: bytes, mime_type: str = "image/png") -> str:
        self.calls += 1
        return self.answers[self.calls - 1]


def _between(page: pymupdf.Page) -> None:
    page.insert_text((72, 80), "First paragraph above.")
    page.insert_image(pymupdf.Rect(72, 120, 172, 220), stream=_png(11))
    page.insert_text((72, 300), "Second paragraph below.")


def _save(tmp_path: Path, build, name: str = "page.pdf") -> Path:
    path = tmp_path / name
    with pymupdf.open() as doc:
        build(doc.new_page())
        doc.save(path)
    return path


def _settings(output_format: str) -> RAGSettings:
    return RAGSettings(pdf_parser=PdfParser(method="pymupdf", pymupdf_output_format=output_format))


@pytest.mark.parametrize("output_format", ["markdown", "text"])
async def test_a_picture_is_described_between_the_paragraphs_around_it(
    tmp_path: Path, output_format: str
) -> None:
    path = _save(tmp_path, _between)

    document = await DocumentProcessor(
        _settings(output_format), NamedDescriber("A chart.")
    ).process_file(path)

    assert document.pages[0].content == (
        "First paragraph above.\n\n<image_description>A chart.</image_description>\n\nSecond paragraph below."
    )


@pytest.mark.parametrize("output_format", ["markdown", "text"])
async def test_the_parser_leaves_a_token_where_the_picture_sits(
    tmp_path: Path, output_format: str
) -> None:
    path = _save(tmp_path, _between)

    document = await PyMuPDFParser(
        image_describer=NamedDescriber("x"), output_format=output_format
    ).parse(path)

    [image] = document.pages[0].images
    assert document.pages[0].content == (
        f"First paragraph above.\n\n{picture_token(image.image_id)}\n\nSecond paragraph below."
    )


def _words(path: Path, pictures: dict[int, str] | None) -> list[list[str]]:
    with pymupdf.open(path) as doc:
        return [
            " ".join(b[4] for b in PyMuPDFParser._page_blocks(page, pictures) if b[6] == 0).split()
            for page in doc
        ]


async def test_the_picture_flag_keeps_every_word_in_order(tmp_path: Path) -> None:
    """The flag may split a block where a picture sits beside its lines, never lose or move a word."""

    def spaced(page: pymupdf.Page) -> None:
        _between(page)
        page.insert_text((72, 400), "Wide    gap and \ufb01ne ligature\nbroken exam-\nple here")

    def beside(page: pymupdf.Page) -> None:
        page.insert_image(pymupdf.Rect(72, 100, 272, 250), stream=_png(10))
        page.insert_image(pymupdf.Rect(300, 100, 500, 250), stream=_png(11))
        page.insert_text((72, 265), "(a) Left figure")
        page.insert_text((300, 265), "(b) Right figure")

    for path in (_save(tmp_path, spaced, "spaced.pdf"), _save(tmp_path, beside, "beside.pdf")):
        assert _words(path, None) == _words(path, {0: "token"})


async def test_a_picture_above_a_table_is_a_block_of_its_own_not_its_caption(
    tmp_path: Path,
) -> None:
    def build(page: pymupdf.Page) -> None:
        page.insert_text((72, 70), "Intro words.")
        page.insert_image(pymupdf.Rect(72, 100, 172, 190), stream=_png(12))
        for index in range(4):
            page.draw_line((72, 200 + index * 24), (232, 200 + index * 24))
        for x in (72, 152, 232):
            page.draw_line((x, 200), (x, 272))
        for row, (a, b) in enumerate([("Name", "Qty"), ("Alpha", "5"), ("Beta", "6")]):
            page.insert_text((77, 216 + row * 24), a)
            page.insert_text((157, 216 + row * 24), b)

    document = await DocumentProcessor(RAGSettings(), NamedDescriber("A logo.")).process_file(
        _save(tmp_path, build)
    )

    assert document.pages[0].content == (
        "Intro words.\n\n<image_description>A logo.</image_description>\n\n| Name | Qty |\n| --- | --- |\n| Alpha | 5 |\n| Beta | 6 |"
    )


async def test_a_picture_inside_a_table_is_described_after_the_table(tmp_path: Path) -> None:
    def build(page: pymupdf.Page) -> None:
        for index in range(4):
            page.draw_line((72, 200 + index * 60), (232, 200 + index * 60))
        for x in (72, 152, 232):
            page.draw_line((x, 200), (x, 380))
        for row, (a, b) in enumerate([("Name", "Qty"), ("Alpha", "5"), ("Beta", "6")]):
            page.insert_text((77, 216 + row * 60), a)
            page.insert_text((157, 216 + row * 60), b)
        page.insert_image(pymupdf.Rect(160, 262, 200, 302), stream=_png(13))
        page.insert_text((72, 450), "Closing words.")

    document = await DocumentProcessor(
        RAGSettings(min_image_area_percent=0), NamedDescriber("A cell icon.")
    ).process_file(_save(tmp_path, build))

    assert document.pages[0].content == (
        "| Name | Qty |\n| --- | --- |\n| Alpha | 5 |\n| Beta | 6 |"
        "\n\n<image_description>A cell icon.</image_description>\n\nClosing words."
    )


async def test_a_placement_with_no_block_is_described_at_the_end_of_the_page(
    tmp_path: Path,
) -> None:
    original = pymupdf.Page.get_text

    def without_pictures(
        self: pymupdf.Page, option: str = "text", *args: object, **kwargs: object
    ) -> object:
        found = original(self, option, *args, **kwargs)  # type: ignore[arg-type]
        if option == "rawdict":
            blocks = found["blocks"]  # type: ignore[index]
            return {**found, "blocks": [b for b in blocks if b["type"] == 0]}  # type: ignore[dict-item]
        return found

    with patch.object(pymupdf.Page, "get_text", without_pictures):
        document = await DocumentProcessor(RAGSettings(), NamedDescriber("A chart.")).process_file(
            _save(tmp_path, _between)
        )

    assert document.pages[0].content == (
        "First paragraph above.\n\nSecond paragraph below.\n\n<image_description>A chart.</image_description>"
    )


async def test_a_scanned_page_keeps_the_models_markdown_and_its_full_page_picture_is_too_large(
    tmp_path: Path,
) -> None:
    """The scan itself is the whole page: past the default maximum size, so only OCR reads it."""

    def build(page: pymupdf.Page) -> None:
        page.insert_image(pymupdf.Rect(0, 0, 595, 842), stream=_png(14, side=64))

    describer = NamedDescriber("# Scanned title\n\n1. first", "A full-page scan.")

    document = await DocumentProcessor(RAGSettings(enable_ocr=True), describer).process_file(
        _save(tmp_path, build)
    )

    assert document.pages[0].content == "# Scanned title\n\n1. first"


async def test_a_full_page_picture_is_described_when_the_maximum_allows_it(tmp_path: Path) -> None:
    def build(page: pymupdf.Page) -> None:
        page.insert_image(pymupdf.Rect(0, 0, 595, 842), stream=_png(16, side=64))
        page.insert_text((72, 100), "A poster with its own body text over the photo.")

    describer = NamedDescriber("A poster photo.")
    settings = RAGSettings(max_image_area_percent=100)

    document = await DocumentProcessor(settings, describer).process_file(_save(tmp_path, build))

    assert "<image_description>A poster photo.</image_description>" in document.pages[0].content


async def test_a_full_page_picture_is_recorded_as_too_large(tmp_path: Path) -> None:
    def build(page: pymupdf.Page) -> None:
        page.insert_image(pymupdf.Rect(0, 0, 595, 842), stream=_png(17, side=64))
        page.insert_text((72, 100), "Body text over a full-page background picture.")

    document = await DocumentProcessor(RAGSettings(), NamedDescriber("unused")).process_file(
        _save(tmp_path, build)
    )

    assert "image_description" not in document.pages[0].content
    assert [record.fate for record in document.pictures] == [PictureFate.TOO_LARGE]


async def test_a_page_with_only_a_picture_still_falls_back_to_ocr(tmp_path: Path) -> None:
    def build(page: pymupdf.Page) -> None:
        page.insert_image(pymupdf.Rect(0, 0, 595, 842), stream=_png(15, side=64))

    describer = NamedDescriber("Recovered text of the scan, long enough to win.", "A scan.")

    parsed = await PyMuPDFParser(enable_ocr=True, image_describer=describer).parse(
        _save(tmp_path, build)
    )

    assert describer.calls == 1
    assert parsed.pages[0].content.startswith("Recovered text of the scan")


async def test_a_brochure_page_keeps_its_times_with_their_heading(tmp_path: Path) -> None:
    def build(page: pymupdf.Page) -> None:
        page.insert_text((72, 70), "Getting there")
        page.insert_text((72, 100), "07:15 The bus leaves the station.")
        page.insert_image(pymupdf.Rect(72, 130, 272, 330), stream=_png(16))
        page.insert_text((72, 360), "Tickets are sold at the desk.")

    document = await DocumentProcessor(
        RAGSettings(chunk_size=400, chunk_overlap=0), NamedDescriber("A map of the route.")
    ).process_file(_save(tmp_path, build))

    assert document.chunked_pages
    texts = [chunk.chunk_content for chunk in document.chunked_pages]
    assert any("Getting there" in text and "07:15" in text for text in texts)
    assert all("![](img_" not in text and "agenticos:picture" not in text for text in texts)
    assert sum(chunk.image_count or 0 for chunk in document.chunked_pages) == 1


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_a_pictures_frame_is_kept_as_the_page_is_displayed(rotation: int) -> None:
    """The preview draws a rotated page turned, so its pictures' frames have to turn with it."""
    from app.services.rag import _pymupdf_page
    from app.services.rag.models import DocumentImage, DocumentPage, PictureFate

    with pymupdf.open() as doc:
        page = doc.new_page(width=595, height=842)
        page.set_rotation(rotation)
        expected = pymupdf.Rect(10, 20, 110, 70) * page.rotation_matrix
        displayed = (page.rect.width, page.rect.height)

    record = _pymupdf_page.picture_record(
        DocumentPage(page_num=1, content="", page_size=(595.0, 842.0), rotation=rotation),
        DocumentImage(image_bytes=b"x", bbox=(10.0, 20.0, 110.0, 70.0)),
        PictureFate.PENDING,
    )

    assert record.page_size == pytest.approx(displayed)
    assert record.bbox == pytest.approx((expected.x0, expected.y0, expected.x1, expected.y1))
    scan = _pymupdf_page.scan_record(
        DocumentPage(page_num=1, content="", page_size=(595.0, 842.0), rotation=rotation)
    )
    assert scan.bbox == pytest.approx((0.0, 0.0, *displayed))


async def test_a_rotated_page_records_its_rotation(tmp_path: Path) -> None:
    path = tmp_path / "rotated.pdf"
    with pymupdf.open() as doc:
        doc.new_page().insert_text((72, 300), "Rotated " * 12)
        doc[0].set_rotation(270)
        doc.save(path)

    document = await PyMuPDFParser().parse(path)

    assert document.pages[0].rotation == 270


def _drawn_times(path: Path, times: int) -> Path:
    """A page drawing one embedded picture `times` times, beside a line of text."""
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((72, 300), "Repeated " * 12)
        page.insert_image(pymupdf.Rect(10, 20, 110, 70), stream=_png(4))
        name = page.get_images(full=True)[0][7]
        drawn = f"q 100 0 0 50 10 722 cm /{name} Do Q\n" * times
        contents = page.get_contents()
        doc.update_stream(contents[-1], doc.xref_stream(contents[-1]) + drawn.encode())
        doc.save(path, deflate=True)
    return path


@pytest.mark.security
async def test_a_page_drawing_a_picture_too_many_times_keeps_its_text_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A few kilobytes can repeat one picture millions of times; none of them is listed."""
    from app.services.rag import _pymupdf_page

    monkeypatch.setattr(_pymupdf_page, "MAX_PLACEMENTS", 5)

    with caplog.at_level(logging.WARNING, logger="app.services.rag.documents"):
        many = await PyMuPDFParser(image_describer=RecordingDescriber()).parse(
            _drawn_times(tmp_path / "many.pdf", 5)
        )
    few = await PyMuPDFParser(image_describer=RecordingDescriber()).parse(
        _drawn_times(tmp_path / "few.pdf", 4)
    )

    assert many.pages[0].images == []
    assert "Repeated" in many.pages[0].content
    assert "draws more than 5 pictures" in caplog.text
    # The four draws at one box are one picture placed again: described once, the
    # other three listed as duplicates of it.
    assert len(few.pages[0].images) == 2
    assert [p.reason for p in few.pages[0].skipped_pictures] == ["duplicate"] * 3
