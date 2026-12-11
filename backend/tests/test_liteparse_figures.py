"""Drawn figures and picture groups on pages LiteParse reads.

The PDFs are made here; PyMuPDF only authors them, LiteParse reads them, and
`LiteParseParser` renders what the drawn-figure rule finds from LiteParse's own
screenshot of the page.
"""

import io
import random
import re
from collections.abc import Callable
from pathlib import Path

import pymupdf
import pytest
from liteparse.types import (
    AnnotationRect,
    ExtractedImage,
    ImageRect,
    LayoutBlock,
    LayoutCell,
    ParsedPage,
    TextItem,
    VectorGraphics,
    VectorLine,
    VectorShape,
)
from PIL import Image, ImageDraw

from app.services.rag import _figures, documents
from app.services.rag._liteparse_figures import (
    Region,
    _path,
    _table,
    crop,
    markdown_with_regions,
    page_regions,
    render_zoom,
    text_layout,
)
from app.services.rag._pictures import without_tokens
from app.services.rag.config import PdfParser, RAGSettings
from app.services.rag.documents import DocumentProcessor, LiteParseParser
from app.services.rag.image_describer import DeferredDescriber
from app.services.rag.models import Document, DocumentPage, PictureFate

pytestmark = pytest.mark.anyio

_TOKEN = re.compile(r"<!-- agenticos:picture ([0-9a-f-]+) -->")
BODY = "The body text of this page runs on for a while, set in the page's own size. "

type Draw = Callable[[pymupdf.Page], None]


def save(tmp_path: Path, draw: Draw, name: str = "page.pdf") -> Path:
    path = tmp_path / name
    with pymupdf.open() as doc:
        page = doc.new_page(width=595, height=842)
        draw(page)
        doc.save(path)
    return path


def body(page: pymupdf.Page, top: float, rows: int = 3, words: str = BODY) -> None:
    assert page.insert_textbox((50, top, 545, top + rows * 14), words * 3, fontsize=10) >= 0


def box(page: pymupdf.Page, rect: tuple[float, float, float, float], *labels: str) -> None:
    page.draw_rect(rect, color=(0, 0, 0), fill=(0.85, 0.9, 0.97), width=1)
    for k, label in enumerate(labels):
        page.insert_text((rect[0] + 8, rect[1] + 18 + k * 14), label, fontsize=10)


def arrow(page: pymupdf.Page, start: tuple[float, float], end: tuple[float, float]) -> None:
    page.draw_line(start, end, color=(0, 0, 0), width=1)
    x, y = end
    head = [(x, y), (x - 8, y - 4), (x - 8, y + 4), (x, y)] if start[1] == end[1] else None
    if head is None:
        head = [(x, y), (x - 4, y - 8), (x + 4, y - 8), (x, y)]
    page.draw_polyline(head, color=(0, 0, 0), fill=(0, 0, 0), width=1, closePath=True)


def flowchart(page: pymupdf.Page) -> None:
    body(page, 60, words="Requests arrive by mail and are logged. ")
    box(page, (80, 200, 200, 250), "Intake")
    box(page, (260, 200, 380, 250), "Review")
    box(page, (440, 200, 540, 250), "Approve")
    box(page, (260, 310, 380, 360), "Reject")
    arrow(page, (200, 225), (260, 225))
    arrow(page, (380, 225), (440, 225))
    arrow(page, (320, 250), (320, 310))
    body(page, 420, words="Approved requests are archived for a year. ")


def org_chart(page: pymupdf.Page) -> None:
    body(page, 60, words="The team as of this quarter. ")
    box(page, (230, 160, 370, 205), "Jane Doe", "Director")
    for k, (name, role) in enumerate(
        [("Al Smith", "Finance"), ("Bo Chen", "Sales"), ("Cy Ruiz", "Support")]
    ):
        x = 70 + k * 170
        box(page, (x, 270, x + 140, 315), name, role)
        page.draw_line((x + 70, 240), (x + 70, 270), color=(0, 0, 0), width=1)
    page.draw_line((300, 205), (300, 240), color=(0, 0, 0), width=1)
    page.draw_line((140, 240), (480, 240), color=(0, 0, 0), width=1)
    body(page, 380, words="Each lead reports to the director. ")


def wiring(page: pymupdf.Page) -> None:
    body(page, 60, words="Connect the controller to the module as shown. ")
    box(page, (80, 200, 200, 280), "Controller")
    box(page, (380, 200, 500, 280), "I/O module")
    for k, name in enumerate(["CAN H", "CAN L", "GND"]):
        y = 215 + k * 25
        page.draw_line((200, y), (380, y), color=(0.6, 0, 0), width=1.2)
        for x in (200, 380):
            page.draw_circle((x, y), 2.5, color=(0, 0, 0), fill=(0, 0, 0))
        page.insert_text((270, y - 3), name, fontsize=8)
    body(page, 340, words="Terminate the bus at both ends. ")


def chart(page: pymupdf.Page) -> None:
    body(page, 60, words="Sales grew in every quarter. ")
    page.draw_line((100, 200), (100, 380), color=(0, 0, 0), width=1)
    page.draw_line((100, 380), (420, 380), color=(0, 0, 0), width=1)
    for k, height in enumerate([60, 90, 120, 150]):
        x = 130 + k * 70
        page.draw_rect((x, 380 - height, x + 40, 380), color=None, fill=(0.2, 0.4, 0.8))
        page.insert_text((x + 12, 395), f"Q{k + 1}", fontsize=9)
    for k, value in enumerate(["0", "50", "100", "150"]):
        page.insert_text((78, 383 - k * 50), value, fontsize=9)
    body(page, 430, words="The last quarter was the best. ")


def layout(page: pymupdf.Page) -> None:
    page.draw_rect((30, 30, 565, 812), color=(0, 0, 0), width=1.5)
    page.draw_rect((30, 30, 565, 90), color=None, fill=(0.1, 0.2, 0.5))
    page.insert_text((50, 68), "Annual report", fontsize=18, color=(1, 1, 1))
    body(page, 120, words="The year went well for every team. ")
    page.draw_rect((50, 200, 545, 260), color=(0.8, 0.6, 0), fill=(1, 0.97, 0.85), width=1)
    page.insert_textbox(
        (60, 210, 535, 255), "Note: this callout holds a paragraph. " * 3, fontsize=10
    )
    body(page, 290, words="The closing paragraph of the page. ")


def png(seed: int, width: int = 320, height: int = 200) -> bytes:
    """A busy picture: random blocks."""
    rng = random.Random(seed)
    image = Image.new("RGB", (width, height), (240, 240, 240))
    draw = ImageDraw.Draw(image)
    for _ in range(40):
        x, y = rng.randrange(width), rng.randrange(height)
        draw.rectangle(
            (x, y, x + 30, y + 12),
            fill=(rng.randrange(256), rng.randrange(256), rng.randrange(256)),
        )
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def framed_section(page: pymupdf.Page) -> None:
    page.draw_rect((40, 50, 555, 420), color=(0.3, 0.3, 0.3), width=1)
    page.insert_text((60, 85), "Installation", fontsize=16)
    body(page, 100, words="Mount the unit on a flat wall before wiring it. ")
    page.insert_image(pymupdf.Rect(60, 170, 300, 320), stream=png(3))
    body(page, 340, words="Tighten every screw by hand. ")


def table_beside_figure(page: pymupdf.Page) -> None:
    body(page, 60, words="Parts and how they connect. ")
    for k in range(4):
        page.draw_line((50, 200 + k * 25), (260, 200 + k * 25), color=(0, 0, 0), width=0.7)
    for x in (50, 155, 260):
        page.draw_line((x, 200), (x, 275), color=(0, 0, 0), width=0.7)
    for row, (part, qty) in enumerate([("Part", "Qty"), ("Pump", "2"), ("Valve", "6")]):
        page.insert_text((58, 217 + row * 25), part, fontsize=10)
        page.insert_text((163, 217 + row * 25), qty, fontsize=10)
    box(page, (330, 190, 430, 230), "Pump")
    box(page, (330, 280, 430, 320), "Tank")
    arrow(page, (380, 230), (380, 280))
    body(page, 380, words="The pump fills the tank. ")


def inset_zoom(page: pymupdf.Page) -> None:
    """A screenshot, an enlarged inset of one corner laid over it, dashed zoom lines between."""
    body(page, 60)
    page.insert_image(pymupdf.Rect(72, 200, 400, 420), stream=png(1))
    page.draw_rect((150, 250, 200, 290), color=(0.9, 0, 0), width=1.5)
    page.insert_image(pymupdf.Rect(330, 330, 540, 500), stream=png(2))
    page.draw_line((200, 250), (540, 330), color=(0.9, 0, 0), width=1, dashes="[3 3] 0")
    page.draw_line((200, 290), (330, 500), color=(0.9, 0, 0), width=1, dashes="[3 3] 0")
    page.insert_text((72, 540), "Figure 3. The settings screen, its toolbar enlarged.", fontsize=10)


def parser(output_format: str = "markdown", **options: float) -> LiteParseParser:
    return LiteParseParser(
        enable_ocr=False, auto_ocr=False, output_format=output_format, pictures=True, **options
    )


async def parse(
    tmp_path: Path, draw: Draw, output_format: str = "markdown", **options: float
) -> Document:
    return await parser(output_format, **options).parse(save(tmp_path, draw))


def tokens(page: DocumentPage) -> list[str]:
    return _TOKEN.findall(page.content)


def labels_gone(page: DocumentPage, *labels: str) -> bool:
    text = without_tokens(page.content)
    return not any(re.search(rf"\b{re.escape(label)}\b", text) for label in labels)


def reads_before(page: DocumentPage, *parts: str) -> bool:
    positions = [page.content.index(part) for part in parts]
    return positions == sorted(positions)


async def test_a_flowchart_is_one_picture_and_its_labels_leave_the_text(tmp_path: Path) -> None:
    [page] = (await parse(tmp_path, flowchart)).pages

    [image] = page.images
    assert image.mime_type == "image/png"
    assert image.bbox == pytest.approx((80, 200, 540, 360), abs=2)
    with Image.open(io.BytesIO(image.image_bytes)) as shown:
        # Cut from a 150 dpi screenshot of the page.
        assert shown.width == pytest.approx((image.bbox[2] - image.bbox[0]) * 150 / 72, abs=3)
    assert tokens(page) == [image.image_id]
    assert labels_gone(page, "Intake", "Review", "Approve", "Reject")
    assert reads_before(page, "Requests arrive", "<!-- agenticos:picture", "Approved requests")


async def test_an_org_chart_is_one_picture_and_a_name_with_its_role_stays_text(
    tmp_path: Path,
) -> None:
    """The leads' boxes LiteParse read as a table: each name is alone in its cell and box,
    so it is a label. The director's name and role are one paragraph in one box: the
    drawn-figure rule keeps a paragraph in a shape as page text."""
    [page] = (await parse(tmp_path, org_chart)).pages

    [image] = page.images
    assert image.bbox == pytest.approx((70, 160, 550, 315), abs=2)
    assert labels_gone(page, "Al Smith", "Finance", "Bo Chen", "Sales", "Cy Ruiz", "Support")
    assert "|" not in page.content
    assert "Jane Doe Director" in page.content
    assert reads_before(page, "The team as of", "<!-- agenticos:picture", "Each lead reports")


async def test_a_wiring_diagram_with_terminal_dots_is_one_picture(tmp_path: Path) -> None:
    [page] = (await parse(tmp_path, wiring)).pages

    [image] = page.images
    assert image.bbox == pytest.approx((80, 200, 500, 280), abs=2)
    assert labels_gone(page, "Controller", "CAN H", "CAN L", "GND")
    # The wires LiteParse read as rules are the picture's ink, not breaks in the text.
    assert "---" not in page.content
    assert reads_before(
        page, "Connect the controller", "<!-- agenticos:picture", "Terminate the bus"
    )


async def test_a_chart_keeps_its_axis_labels_and_is_one_picture(tmp_path: Path) -> None:
    [page] = (await parse(tmp_path, chart)).pages

    [image] = page.images
    assert image.bbox == pytest.approx((78, 200, 421, 397), abs=3)
    assert "Q1 Q2 Q3 Q4" in page.content
    assert reads_before(page, "Sales grew", "<!-- agenticos:picture", "150", "The last quarter")


async def test_a_page_border_header_band_and_callout_are_layout_not_figures(tmp_path: Path) -> None:
    [page] = (await parse(tmp_path, layout)).pages

    assert page.images == []
    assert page.page_size is None
    for text in (
        "Annual report",
        "The year went well",
        "Note: this callout",
        "The closing paragraph",
    ):
        assert text in page.content


async def test_a_frame_around_a_section_is_layout_and_its_text_and_picture_stay(
    tmp_path: Path,
) -> None:
    [page] = (await parse(tmp_path, framed_section)).pages

    [image] = page.images
    assert image.bbox == pytest.approx((60, 170, 300, 320), abs=1)
    assert page.skipped_pictures == []
    assert reads_before(
        page, "Installation", "Mount the unit", "<!-- agenticos:picture", "Tighten every"
    )


async def test_a_table_beside_a_figure_stays_a_table(tmp_path: Path) -> None:
    [page] = (await parse(tmp_path, table_beside_figure)).pages

    [image] = page.images
    assert image.bbox == pytest.approx((330, 190, 430, 320), abs=2)
    assert "| Pump | 2 |" in page.content
    assert labels_gone(page, "Tank")
    assert reads_before(page, "| Valve | 6 |", "<!-- agenticos:picture", "The pump fills")


async def test_overlapping_screenshots_with_zoom_lines_are_one_picture(tmp_path: Path) -> None:
    [page] = (await parse(tmp_path, inset_zoom)).pages

    [group] = page.images
    # Both screenshots, as placed (their proportions kept), and the dashed zoom
    # line running down to (330, 500).
    assert group.bbox == pytest.approx((72, 207.5, 540, 500), abs=2)
    assert [(s.reason, s.refers_to) for s in page.skipped_pictures] == [
        ("grouped", group.image_id),
        ("grouped", group.image_id),
    ]
    assert [s.bbox for s in page.skipped_pictures] == [
        pytest.approx((72, 207.5, 400, 412.5), abs=1),
        pytest.approx((330, 349.5, 540, 480.5), abs=1),
    ]
    assert tokens(page) == [group.image_id]
    assert page.page_size == (595, 842)
    assert reads_before(page, "The body text", "<!-- agenticos:picture", "Figure 3.")


async def test_a_text_page_takes_the_figure_token_and_loses_the_label_lines(tmp_path: Path) -> None:
    [page] = (await parse(tmp_path, flowchart, "text")).pages

    [image] = page.images
    assert page.dialect == "text"
    assert tokens(page) == [image.image_id]
    assert labels_gone(page, "Intake", "Review", "Approve", "Reject")
    assert reads_before(page, "Requests arrive", "<!-- agenticos:picture", "Approved requests")


async def test_a_text_page_groups_overlapping_screenshots(tmp_path: Path) -> None:
    [page] = (await parse(tmp_path, inset_zoom, "text")).pages

    [group] = page.images
    assert [s.reason for s in page.skipped_pictures] == ["grouped", "grouped"]
    assert tokens(page) == [group.image_id]
    assert reads_before(page, "The body text", "<!-- agenticos:picture", "Figure 3.")


async def test_a_preview_lists_the_group_and_its_members_as_grouped(tmp_path: Path) -> None:
    settings = RAGSettings(pdf_parser=PdfParser(method="liteparse", liteparse_auto_ocr=False))

    preview = await DocumentProcessor(settings, DeferredDescriber()).process_file(
        save(tmp_path, inset_zoom)
    )

    assert [(p.fate, p.reason, p.refers_to) for p in preview.pictures] == [
        (PictureFate.PENDING, None, None),
        (PictureFate.SKIPPED, "grouped", 1),
        (PictureFate.SKIPPED, "grouped", 1),
    ]
    assert all(p.page_size == (595, 842) for p in preview.pictures)


async def test_a_figure_below_the_minimum_keeps_its_labels(tmp_path: Path) -> None:
    [page] = (await parse(tmp_path, flowchart, min_picture_area_percent=20.0)).pages

    assert page.images == []
    assert "Intake" in page.content


async def test_a_figure_above_the_maximum_keeps_its_labels(tmp_path: Path) -> None:
    [page] = (await parse(tmp_path, flowchart, max_picture_area_percent=1.0)).pages

    assert page.images == []
    assert "Intake" in page.content


def shadowed_org_chart(page: pymupdf.Page) -> None:
    """An org chart whose boxes each have a shadow stored as a picture under them."""
    body(page, 60)
    places = [(240, 200), (120, 300), (360, 300)]
    for k, ((x, y), name) in enumerate(zip(places, ["Director", "Finance", "Operations"])):
        page.insert_image(pymupdf.Rect(x + 3, y + 3, x + 123, y + 48), stream=png(k, 120, 45))
        box(page, (x, y, x + 120, y + 45), name)
    arrow(page, (300, 245), (300, 300))


async def test_a_picture_group_below_the_minimum_keeps_its_labels(tmp_path: Path) -> None:
    [page] = (await parse(tmp_path, shadowed_org_chart, min_picture_area_percent=20.0)).pages

    assert not any(s.reason == "grouped" for s in page.skipped_pictures)
    assert "Director" in page.content and "Operations" in page.content


async def test_a_group_past_the_maximum_leaves_its_pictures_their_own(tmp_path: Path) -> None:
    """Each screenshot is a picture again, and the zoom lines between them, a drawing of
    their own, are rendered as a figure, as the PyMuPDF parser does."""
    [page] = (await parse(tmp_path, inset_zoom, max_picture_area_percent=20.0)).pages

    shots, lines = page.images[:2], page.images[2:]
    assert [image.bbox for image in shots] == [
        pytest.approx((72, 207.5, 400, 412.5), abs=1),
        pytest.approx((330, 349.5, 540, 480.5), abs=1),
    ]
    assert [image.mime_type for image in lines] == ["image/png"]
    assert page.skipped_pictures == []


async def test_a_turned_page_has_no_figures(tmp_path: Path) -> None:
    def turned(page: pymupdf.Page) -> None:
        flowchart(page)
        page.set_rotation(90)

    [page] = (await parse(tmp_path, turned)).pages

    assert page.images == []
    assert "Intake" in page.content


async def test_a_screenshot_that_fails_leaves_the_page_as_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    class Broken:
        def screenshot(self, *_: object, **__: object) -> list[object]:
            raise RuntimeError("Intake")

    monkeypatch.setattr(LiteParseParser, "_screens", staticmethod(lambda _dpi: Broken()))

    [page] = (await parse(tmp_path, inset_zoom)).pages
    [flow] = (await parse(tmp_path, flowchart)).pages

    assert len(page.images) == 2
    assert page.skipped_pictures == []
    assert flow.images == []
    assert "Intake" in flow.content
    assert "failed (RuntimeError)" in caplog.text
    assert "Intake" not in caplog.text


async def test_a_region_that_cannot_be_cut_is_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(*_: object) -> bytes:
        raise OSError("bad")

    monkeypatch.setattr(documents, "crop", broken)

    [page] = (await parse(tmp_path, flowchart)).pages

    assert page.images == []
    assert "Intake" in page.content
    assert "cutting a drawn figure from page 1 failed (OSError)" in caplog.text


async def test_without_a_describer_nothing_is_rendered(tmp_path: Path) -> None:
    plain = LiteParseParser(enable_ocr=False, auto_ocr=False, pictures=False)

    [page] = (await plain.parse(save(tmp_path, flowchart))).pages

    assert page.images == []
    assert "Intake" in page.content


def item(
    text: str, x: float, y: float, width: float = 40.0, height: float = 12.0, rotation: float = 0.0
) -> TextItem:
    return TextItem(text=text, x=x, y=y, width=width, height=height, rotation=rotation)


def rect(box: tuple[float, float, float, float]) -> AnnotationRect:
    return AnnotationRect(box[0], box[1], box[2] - box[0], box[3] - box[1])


def block(kind: str, box: tuple[float, float, float, float] | None, *indices: int) -> LayoutBlock:
    return LayoutBlock(
        kind=kind, bbox=None if box is None else rect(box), text_item_indices=list(indices)
    )


def outlined(box: tuple[float, float, float, float]) -> tuple[VectorShape, list[VectorLine]]:
    """A stroked rectangle and the four segments LiteParse reports along its edges."""
    x0, y0, x1, y1 = box
    shape = VectorShape(
        (x0 - 1, y0 - 1, x1 - x0 + 2, y1 - y0 + 2), True, "ff000000", False, None, False
    )
    edges = [(x0, y0, x1, y0), (x0, y1, x1, y1), (x0, y0, x0, y1), (x1, y0, x1, y1)]
    return shape, [VectorLine(*e, True, 1.0, "ff000000", False, None) for e in edges]


def drawn_page(
    items: list[TextItem],
    blocks: list[LayoutBlock],
    shapes: list[VectorShape],
    lines: list[VectorLine],
    *,
    text: str = "",
    markdown: str = "",
) -> ParsedPage:
    return ParsedPage(
        page_num=1,
        width=595.0,
        height=842.0,
        text=text,
        markdown=markdown,
        text_items=items,
        blocks=blocks,
        vector_graphics=VectorGraphics(shapes, lines),
    )


def two_boxes() -> tuple[list[VectorShape], list[VectorLine]]:
    """Two labelled boxes joined by a connector: a figure at (100, 300, 400, 350)."""
    left, left_lines = outlined((100, 300, 200, 350))
    right, right_lines = outlined((300, 300, 400, 350))
    wire = VectorShape((199, 324, 102, 2), True, "ff000000", False, None, False)
    return [left, right, wire], [*left_lines, *right_lines]


def picture(
    name: str, box: tuple[float, float, float, float], duplicate_of: str | None = None
) -> ExtractedImage:
    return ExtractedImage(
        id=name,
        name=f"img_{name}.png",
        path=None,
        page=1,
        bbox=ImageRect(box[0], box[1], box[2] - box[0], box[3] - box[1]),
        width=int(box[2] - box[0]),
        height=int(box[3] - box[1]),
        rotation=0.0,
        format="png",
        bytes=b"png",
        duplicate_of=duplicate_of,
    )


def body_items() -> list[TextItem]:
    return [item(f"Body line {k} of the page.", 60, 100 + k * 14, width=300) for k in range(4)]


def labelled(*extra: TextItem) -> ParsedPage:
    items = [*body_items(), item("Pump", 120, 318), item("Tank", 320, 318), *extra]
    blocks = [
        block("paragraph", (60, 100, 360, 156), 0, 1, 2, 3),
        block("paragraph", (120, 318, 360, 330), 4, 5),
    ]
    shapes, lines = two_boxes()
    return drawn_page(items, blocks, shapes, lines, markdown="Body\n\nPump Tank")


def test_paint_in_the_page_colour_or_transparent_paint_is_no_drawing() -> None:
    shapes = [
        VectorShape((0, 0, 595, 842), False, None, True, "ffffffff", False),
        VectorShape((100, 300, 200, 50), False, None, True, "00ff0000", False),
        VectorShape((100, 400, 200, 50), False, None, False, None, False),
    ]
    page = drawn_page(body_items(), [], shapes, [])

    assert page_regions(page, [], min_area_percent=0, max_area_percent=100) == []


def test_a_diagonal_or_a_shape_without_edge_segments_is_not_boxlike() -> None:
    diagonal = VectorShape((100, 100, 200, 150), True, "ff000000", False, None, False)
    curve = VectorShape((100, 100, 200, 150), True, "ff000000", False, None, True)
    graphics = VectorGraphics([diagonal, curve], [])

    assert _path(diagonal, graphics) == _figures.Path((100, 100, 300, 250), 0.0, False)
    assert _path(curve, graphics) == _figures.Path((100, 100, 300, 250), 0.0, False)


def test_a_rounded_rectangle_is_boxlike_and_a_pill_or_a_circle_is_not() -> None:
    # Chrome's code chip: a filled curve whose straight edges stop 1.5 pt short of
    # each corner. A pill's ends are all curve; a circle has no straight part.
    chip = VectorShape((333, 132, 130.5, 11.25), False, None, True, "fff5f5f5", True)
    edges = [
        (334.5, 132.0, 462.0, 132.0),
        (334.5, 143.25, 462.0, 143.25),
        (333.0, 133.5, 333.0, 141.75),
        (463.5, 133.5, 463.5, 141.75),
    ]
    pill = VectorShape((100, 200, 120, 20), False, None, True, "fff5f5f5", True)
    flat = [(110.0, 200.0, 210.0, 200.0), (110.0, 220.0, 210.0, 220.0)]
    dot = VectorShape((300, 300, 2, 2), False, None, True, "ff000000", True)
    graphics = VectorGraphics(
        [chip, pill, dot],
        [VectorLine(*e, False, None, None, False, None) for e in [*edges, *flat]],
    )

    assert _path(chip, graphics) == _figures.Path((333, 132, 463.5, 143.25), 0.0, True)
    assert _path(pill, graphics) == _figures.Path((100, 200, 220, 220), 0.0, False)
    assert _path(dot, graphics) == _figures.Path((300, 300, 302, 302), 0.0, False)


def test_a_page_with_text_past_its_frame_or_mostly_sideways_has_no_regions() -> None:
    shapes, lines = two_boxes()
    past = drawn_page([item("Pump", 120, 900)], [], shapes, lines)
    sideways = drawn_page(
        [item("A long label turned on its side", 120, 400, rotation=90.0)], [], shapes, lines
    )
    none = drawn_page([], [], shapes, lines)
    none.vector_graphics = None

    for page in (past, sideways, none):
        assert page_regions(page, [], min_area_percent=0, max_area_percent=100) == []


def test_a_page_past_the_work_bound_has_no_drawn_figures(monkeypatch: pytest.MonkeyPatch) -> None:
    # Each shape is held against every line: a file of thousands of each would
    # make the page's work their product, so past the bound it finds no figure.
    from app.services.rag import _liteparse_figures

    page = labelled()
    graphics = page.vector_graphics
    assert graphics is not None
    assert len(page_regions(page, [], min_area_percent=0, max_area_percent=100)) == 1
    monkeypatch.setattr(
        _liteparse_figures, "PAGE_WORK", len(graphics.shapes) * len(graphics.lines) - 1
    )

    assert page_regions(page, [], min_area_percent=0, max_area_percent=100) == []


def test_pictures_apart_or_placed_twice_at_one_box_are_not_a_group() -> None:
    page = labelled()
    apart = [picture("a", (60, 500, 160, 560)), picture("b", (300, 500, 400, 560))]
    twice = [picture("c", (60, 600, 160, 660)), picture("d", (60, 600, 160, 660), duplicate_of="c")]

    regions = page_regions(page, [*apart, *twice], min_area_percent=0, max_area_percent=100)

    assert [region.members for region in regions] == [()]


def test_a_group_with_body_text_inside_is_left_picture_by_picture() -> None:
    page = labelled()
    under = [picture("a", (50, 90, 400, 170)), picture("b", (300, 120, 500, 200))]

    regions = page_regions(page, under, min_area_percent=0, max_area_percent=100)

    assert [region.members for region in regions] == [()]


def test_a_table_block_without_cells_or_box_is_not_a_table() -> None:
    assert _table(LayoutBlock(kind="table"), [], []) is None


def test_a_grid_whose_cell_holds_a_labelled_box_is_a_layout_not_a_table() -> None:
    cell = LayoutCell(text="Pump", bbox=rect((90, 290, 210, 360)))
    grid = LayoutBlock(kind="table", rows=[[cell]])
    box = _figures.Path((100, 300, 200, 350), 1.0, True)
    label = _figures.Line((120, 318, 160, 330), "Pump", 12.0, 0)

    assert _table(grid, [box], [label]) is None


def test_rows_with_no_ruling_between_them_are_not_a_table() -> None:
    upper = [LayoutCell(text="Al Smith", bbox=rect((100, 300, 160, 312)))]
    lower = [LayoutCell(text="Finance", bbox=rect((100, 314, 160, 326)))]
    grid = LayoutBlock(kind="table", rows=[upper, lower])
    short = _figures.Path((150, 312, 300, 313), 1.0, True)

    assert _table(grid, [short], []) is None
    assert _table(grid, [_figures.Path((90, 312, 300, 313), 1.0, True)], []) is not None


def test_markdown_that_does_not_align_with_its_blocks_takes_the_tokens_at_its_end() -> None:
    page = labelled()
    page.markdown = "Body\n\nPump\n\nTank"
    empty = labelled()
    empty.markdown = ""
    box = (100.0, 300.0, 400.0, 350.0)

    assert (
        markdown_with_regions(page, [(box, "<T>")], frozenset({4, 5})).markdown
        == "Body\n\nPump\n\nTank\n\n<T>"
    )
    assert markdown_with_regions(empty, [(box, "<T>")], frozenset({4, 5})).markdown == "<T>"


def test_a_label_block_whose_paragraph_is_not_its_words_stays() -> None:
    page = labelled()
    page.markdown = "Body\n\nPump Tank Valve"

    shown = markdown_with_regions(page, [((100.0, 300.0, 400.0, 350.0), "<T>")], frozenset({4, 5}))

    assert shown.markdown == "Body\n\n<T>\n\nPump Tank Valve"


def test_a_region_reads_after_the_text_above_it_or_last_when_its_column_has_none() -> None:
    page = labelled()
    above = ((60.0, 400.0, 360.0, 450.0), "<A>")
    aside = ((450.0, 100.0, 550.0, 150.0), "<B>")

    shown = markdown_with_regions(page, [above, aside], frozenset({4, 5}))

    assert shown.markdown == "Body\n\n<A>\n\n<B>"
    assert [b.kind for b in shown.blocks or []] == ["paragraph", "figure", "figure"]


def test_a_text_page_whose_items_are_not_in_its_text_takes_the_tokens_last() -> None:
    page = labelled()
    page.text = "nothing of the page"

    assert text_layout(page, [((100.0, 300.0, 400.0, 350.0), "<T>")], frozenset()) == (
        {None: ["<T>"]},
        set(),
    )


def test_a_text_token_never_cuts_a_block_and_goes_last_without_a_place() -> None:
    items = [
        item("Left one", 60, 100),
        item("Right one", 300, 100),
        item("Left two", 60, 114),
        item("Right two", 300, 114),
        item("Right three", 300, 128),
    ]
    blocks = [
        block("paragraph", (60, 100, 100, 112), 0),
        block("paragraph", (60, 114, 100, 126), 2),
        block("paragraph", (300, 100, 360, 140), 1, 3, 4),
        block("paragraph", (60, 600, 100, 612)),
    ]
    text = "Left one    Right one\nLeft two    Right two\n            Right three"
    page = drawn_page(items, blocks, [], [], text=text)
    beside = ((60.0, 105.0, 400.0, 110.0), "<A>")
    under = ((60.0, 500.0, 100.0, 550.0), "<B>")
    aside = ((450.0, 300.0, 550.0, 350.0), "<C>")

    after, gone = text_layout(page, [beside, under, aside], frozenset())

    assert after == {2: ["<A>"], None: ["<B>", "<C>"]}
    assert gone == set()


def test_the_screenshot_scale_is_held_to_the_preview_bound() -> None:
    poster = ParsedPage(page_num=1, width=5000.0, height=5000.0, text="")
    region = Region((0.0, 0.0, 10.0, 10.0), 4.0, frozenset())

    assert render_zoom(poster, [region]) == pytest.approx((12_000_000 / 25_000_000) ** 0.5)


def test_a_cut_is_clipped_to_the_screenshot() -> None:
    page = ParsedPage(page_num=1, width=100.0, height=50.0, text="")
    shot = io.BytesIO()
    Image.new("RGBA", (200, 100), (255, 0, 0, 255)).save(shot, "PNG")

    with Image.open(io.BytesIO(crop(shot.getvalue(), page, (-10.0, 10.0, 60.0, 80.0)))) as cut:
        assert (cut.mode, cut.size) == ("RGB", (120, 80))


def test_a_shaded_cell_inside_its_ruling_is_the_cell_not_a_box_in_it() -> None:
    """Chrome shades a cell inside its 0.75 pt ruling; LiteParse boxes the cell over it."""
    cells = [
        [
            LayoutCell(text="North", bbox=rect((100, 300, 160, 317))),
            LayoutCell(text="12", bbox=rect((160, 300, 200, 317))),
        ],
        [
            LayoutCell(text="South", bbox=rect((100, 317, 160, 334))),
            LayoutCell(text="9", bbox=rect((160, 317, 200, 334))),
        ],
    ]
    grid = LayoutBlock(kind="table", rows=cells)
    lines = [_figures.Line((104, 320, 140, 330), "South", 10.0, 0)]
    rule = _figures.Path((100, 316.6, 200, 317.4), 0.0, True)
    shading = _figures.Path((100.75, 317.4, 159.25, 334), 0.0, True)
    box_in_cell = _figures.Path((102, 318.5, 150, 333), 1.0, True)

    assert _table(grid, [rule, shading], lines) is not None
    assert _table(grid, [rule, box_in_cell], lines) is None


def test_a_cell_merged_across_two_rows_needs_no_rule_between_them() -> None:
    upper = [
        LayoutCell(text="Crew", bbox=rect((100, 300, 160, 312))),
        LayoutCell(text="Spring", bbox=rect((160, 300, 220, 312))),
    ]
    lower = [
        LayoutCell(text="", bbox=rect((100, 312, 160, 324))),
        LayoutCell(text="4:51", bbox=rect((160, 312, 220, 324))),
    ]
    grid = LayoutBlock(kind="table", rows=[upper, lower])
    beside = _figures.Path((160, 311.6, 220, 312.4), 1.0, True)

    assert _table(grid, [beside], []) is not None
    assert _table(grid, [_figures.Path((100, 311.6, 150, 312.4), 1.0, True)], []) is None
