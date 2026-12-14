"""PyMuPDF renders figures drawn out of vector paths and places every picture where it reads.

PDFs are generated here with PyMuPDF itself. Text inserted after a picture comes
after it in the content stream, which is how a picture lands after its caption in
a real document; each case names the geometry it depends on.
"""

import logging
import random
from pathlib import Path
from unittest.mock import patch

import pymupdf
import pytest

from app.services.rag._pictures import picture_token
from app.services.rag._pymupdf_page import reading_slot
from app.services.rag.documents import PyMuPDFParser
from app.services.rag.image_describer import BaseImageDescriber
from app.services.rag.models import Document

pytestmark = pytest.mark.anyio

CAPTION = "Figure 1: Two nodes joined by one shared bus line"


class Describer(BaseImageDescriber):
    async def describe(self, image_bytes: bytes, mime_type: str = "image/png") -> str:
        return "A picture."


def _png(seed: int, side: int = 40) -> bytes:
    pixels = random.Random(seed).randbytes(side * side * 3)
    return bytes(pymupdf.Pixmap(pymupdf.csRGB, side, side, pixels, False).tobytes("png"))


def _diagram(page: pymupdf.Page, x: float, y: float) -> None:
    """Two boxes joined by a line, 300 by 100 points from (x, y), labelled inside and above."""
    page.draw_rect(pymupdf.Rect(x, y, x + 80, y + 100))
    page.draw_rect(pymupdf.Rect(x + 220, y, x + 300, y + 100))
    page.draw_line((x + 80, y + 50), (x + 220, y + 50))
    page.insert_text((x + 10, y + 40), "Node 1", fontsize=9)
    page.insert_text((x + 100, y - 4), "Bus A", fontsize=9)


def _save(tmp_path: Path, build, name: str = "page.pdf") -> Path:
    path = tmp_path / name
    with pymupdf.open() as doc:
        build(doc.new_page())
        doc.save(path)
    return path


async def _parse(path: Path, output_format: str = "markdown") -> Document:
    return await PyMuPDFParser(image_describer=Describer(), output_format=output_format).parse(path)


def _figure_page(page: pymupdf.Page) -> None:
    page.insert_text((72, 200), "Wiring the bus.")
    _diagram(page, 100, 250)
    page.insert_text((72, 380), CAPTION)


@pytest.mark.parametrize("output_format", ["markdown", "text"])
async def test_a_drawn_figure_becomes_a_picture_before_its_caption(
    tmp_path: Path, output_format: str
) -> None:
    document = await _parse(_save(tmp_path, _figure_page), output_format=output_format)

    [figure] = document.pages[0].images
    assert figure.mime_type == "image/png"
    assert figure.image_bytes.startswith(b"\x89PNG")
    assert document.pages[0].content == (
        f"Wiring the bus.\n\nBus A\n\n{picture_token(figure.image_id)}\n\n{CAPTION}"
    )


async def test_a_figure_takes_its_labels_inside_and_renders_the_text_just_outside(
    tmp_path: Path,
) -> None:
    """A label inside the drawing leaves the text; one set just outside is drawn with the
    figure and stays in the text, since nothing says it is not the page's own line."""
    document = await _parse(_save(tmp_path, _figure_page))

    [figure] = document.pages[0].images
    assert figure.bbox is not None
    x0, y0, x1, y1 = figure.bbox
    # The drawing spans 100..400 by 250..350; "Bus A" sits above it.
    assert (x0, x1, y1) == (100.0, 400.0, 350.0)
    assert y0 < 250 - 9
    assert "Node 1" not in document.pages[0].content
    assert "Bus A" in document.pages[0].content


async def test_a_figure_under_the_minimum_size_leaves_its_labels_in_the_text(
    tmp_path: Path,
) -> None:
    """The processor drops a picture this small, so taking its labels would lose them."""
    parser = PyMuPDFParser(image_describer=Describer(), min_picture_area_percent=50.0)

    document = await parser.parse(_save(tmp_path, _figure_page))

    assert document.pages[0].images == []
    assert "Node 1" in document.pages[0].content


async def test_a_figure_over_the_maximum_size_leaves_its_labels_in_the_text(
    tmp_path: Path,
) -> None:
    """The processor drops a picture this large, so taking its labels would lose them."""
    parser = PyMuPDFParser(image_describer=Describer(), max_picture_area_percent=1.0)

    document = await parser.parse(_save(tmp_path, _figure_page))

    assert document.pages[0].images == []
    assert "Node 1" in document.pages[0].content


async def test_without_a_describer_a_drawing_stays_unread(tmp_path: Path) -> None:
    document = await PyMuPDFParser().parse(_save(tmp_path, _figure_page))

    assert document.pages[0].images == []
    assert "Node 1" in document.pages[0].content


async def test_rules_and_underlines_are_not_figures(tmp_path: Path) -> None:
    def build(page: pymupdf.Page) -> None:
        page.insert_text((72, 200), "Underlined heading")
        page.draw_line((72, 204), (400, 204))
        page.draw_rect(pymupdf.Rect(72, 300, 92, 320))

    document = await _parse(_save(tmp_path, build))

    assert document.pages[0].images == []


async def test_a_frame_drawn_round_a_raster_picture_is_not_a_second_figure(tmp_path: Path) -> None:
    def build(page: pymupdf.Page) -> None:
        page.insert_text((72, 200), "A framed photo.")
        page.insert_image(pymupdf.Rect(100, 250, 300, 400), stream=_png(1))
        page.draw_rect(pymupdf.Rect(98, 248, 302, 402))

    document = await _parse(_save(tmp_path, build))

    assert len(document.pages[0].images) == 1
    assert document.pages[0].images[0].mime_type == "image/png"
    assert document.pages[0].images[0].bbox == (100.0, 250.0, 300.0, 400.0)


def _ruled_table(page: pymupdf.Page) -> None:
    page.insert_text((72, 200), "Before the table.")
    for index in range(4):
        page.draw_line((72, 250 + index * 24), (232, 250 + index * 24))
    for x in (72, 152, 232):
        page.draw_line((x, 250), (x, 322))
    for row, (a, b) in enumerate([("Name", "Qty"), ("Alpha", "5"), ("Beta", "6")]):
        page.insert_text((77, 266 + row * 24), a)
        page.insert_text((157, 266 + row * 24), b)


@pytest.mark.parametrize("output_format", ["markdown", "text"])
async def test_a_tables_ruling_is_not_a_figure(tmp_path: Path, output_format: str) -> None:
    document = await _parse(_save(tmp_path, _ruled_table), output_format=output_format)

    assert document.pages[0].images == []
    assert "Alpha" in document.pages[0].content


async def test_plain_text_output_looks_for_tables_only_on_a_page_that_draws(
    tmp_path: Path,
) -> None:
    def build(page: pymupdf.Page) -> None:
        page.insert_text((72, 200), "Only words on this page.")

    with patch.object(PyMuPDFParser, "_detect_tables", autospec=True, return_value=[]) as detect:
        await _parse(_save(tmp_path, build), output_format="text")

    detect.assert_not_called()


async def test_a_figure_that_cannot_be_rendered_is_skipped_without_its_content_in_the_log(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING)

    with patch.object(pymupdf.Page, "get_pixmap", side_effect=RuntimeError("secret text")):
        document = await _parse(_save(tmp_path, _figure_page))

    assert document.pages[0].images == []
    assert "Wiring the bus." in document.pages[0].content
    assert "Rendering a drawn figure on page 1 failed (RuntimeError)" in caplog.text
    assert "secret text" not in caplog.text


async def test_a_rotated_page_draws_no_figures(tmp_path: Path) -> None:
    def build(page: pymupdf.Page) -> None:
        _figure_page(page)
        page.set_rotation(90)

    document = await _parse(_save(tmp_path, build))

    assert document.pages[0].images == []


async def test_a_raster_picture_drawn_after_its_caption_reads_before_it(tmp_path: Path) -> None:
    def build(page: pymupdf.Page) -> None:
        page.insert_text((72, 200), "Connect the cable.")
        page.insert_text((72, 380), CAPTION)
        page.insert_image(pymupdf.Rect(72, 240, 272, 360), stream=_png(2))

    document = await _parse(_save(tmp_path, build))

    [image] = document.pages[0].images
    assert document.pages[0].content == (
        f"Connect the cable.\n\n{picture_token(image.image_id)}\n\n{CAPTION}"
    )


async def test_a_running_footer_first_in_the_stream_does_not_pull_a_picture_up(
    tmp_path: Path,
) -> None:
    """The footer is below the picture, but in a header or footer's place: not an anchor."""

    def build(page: pymupdf.Page) -> None:
        page.insert_text((72, 800), "Footer line")
        page.insert_text((72, 200), "Above the picture.")
        page.insert_image(pymupdf.Rect(72, 240, 272, 360), stream=_png(3))

    document = await _parse(_save(tmp_path, build))

    [image] = document.pages[0].images
    assert document.pages[0].content == (
        f"Footer line\n\nAbove the picture.\n\n{picture_token(image.image_id)}"
    )


async def test_a_picture_reads_within_its_own_column(tmp_path: Path) -> None:
    def build(page: pymupdf.Page) -> None:
        page.insert_text((72, 160), "A title across both columns " * 2)
        page.insert_text((72, 220), "Left column, first.")
        page.insert_text((72, 480), "Left column, second.")
        page.insert_text((320, 400), "Right column text.")
        page.insert_image(pymupdf.Rect(320, 200, 520, 380), stream=_png(4))

    document = await _parse(_save(tmp_path, build))

    [image] = document.pages[0].images
    content = document.pages[0].content
    token = picture_token(image.image_id)
    assert content.index("Left column, second.") < content.index(token)
    assert content.index(token) < content.index("Right column text.")


async def test_a_picture_whose_column_has_no_text_keeps_its_place(tmp_path: Path) -> None:
    def build(page: pymupdf.Page) -> None:
        page.insert_image(pymupdf.Rect(400, 200, 540, 300), stream=_png(5))
        page.insert_text((72, 250), "Text only on the left.")

    document = await _parse(_save(tmp_path, build))

    [image] = document.pages[0].images
    assert document.pages[0].content == (
        f"{picture_token(image.image_id)}\n\nText only on the left."
    )


async def test_a_figure_whose_column_has_no_text_goes_last(tmp_path: Path) -> None:
    def build(page: pymupdf.Page) -> None:
        page.insert_text((72, 250), "Text only on the left.")
        page.draw_circle((470, 250), 50)
        page.draw_line((420, 250), (520, 250))

    document = await _parse(_save(tmp_path, build))

    [figure] = document.pages[0].images
    assert document.pages[0].content == (
        f"Text only on the left.\n\n{picture_token(figure.image_id)}"
    )


class TestReadingSlot:
    """Where a rendered picture reads among the page's blocks (`_reading_slot`)."""

    @staticmethod
    def block(
        y0: float, y1: float, number: int
    ) -> tuple[float, float, float, float, str, int, int]:
        return (72.0, y0, 400.0, y1, "text", number, 0)

    def test_text_drawn_on_the_picture_does_not_decide_where_it_reads(self) -> None:
        # Heading, caption, paragraph, then a label left inside the drawing, which
        # the file drew last of all.
        heading, caption, paragraph = (
            self.block(110, 123, 0),
            self.block(328, 338, 1),
            self.block(430, 443, 2),
        )
        label = (117.0, 277.0, 226.0, 290.0, "RS", 3, 0)
        blocks = [heading, caption, paragraph, label]

        assert reading_slot(blocks, (72.0, 147.0, 435.0, 306.0), 842.0) == 1

    def test_the_picture_reads_after_the_text_above_it_when_none_is_below(self) -> None:
        blocks = [self.block(110, 123, 0), self.block(130, 140, 1)]

        assert reading_slot(blocks, (72.0, 147.0, 435.0, 306.0), 842.0) == 2
