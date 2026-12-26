"""PyMuPDF's pictures end to end: picture groups, drawn figures, tables that are drawings, skips.

Every page is generated here with PyMuPDF; nothing comes from a real document.
"""

import io
import logging
import random
from pathlib import Path
from unittest.mock import AsyncMock, call, patch

import pymupdf
import pytest
from PIL import Image, ImageDraw

from app.services.rag._picture_regions import find_placements, overlapping_groups
from app.services.rag.config import RAGSettings
from app.services.rag.documents import DocumentProcessor, PyMuPDFParser
from app.services.rag.image_describer import BaseImageDescriber, DeferredDescriber
from app.services.rag.models import PictureFate
from tests.test_drawn_figures import wiring
from tests.test_pymupdf_picture_regions import shaded_header

pytestmark = pytest.mark.anyio

BODY = "The body text of this page runs on for a while, set in the page's own size. "


class Recording(BaseImageDescriber):
    def __init__(self) -> None:
        self.calls: list[bytes] = []

    async def describe(self, image_bytes: bytes, mime_type: str = "image/png") -> str:
        self.calls.append(image_bytes)
        return f"Picture {len(self.calls)}."


def screenshot(seed: int, width: int = 320, height: int = 200) -> bytes:
    """A busy picture: random blocks, so any two renders that differ show it."""
    rng = random.Random(seed)
    image = Image.new("RGB", (width, height), (240, 240, 240))
    draw = ImageDraw.Draw(image)
    for _ in range(40):
        x, y = rng.randrange(width), rng.randrange(height)
        colour = (rng.randrange(256), rng.randrange(256), rng.randrange(256))
        draw.rectangle((x, y, x + 30, y + 12), fill=colour)
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def save(tmp_path: Path, draw, name: str = "page.pdf") -> Path:
    path = tmp_path / name
    with pymupdf.open() as doc:
        page = doc.new_page(width=595, height=842)
        draw(page)
        doc.save(path)
    return path


def body(page: pymupdf.Page, top: float = 60, rows: int = 5) -> None:
    page.insert_textbox((50, top, 545, top + rows * 14), BODY * 6, fontsize=10)


def inset_zoom(page: pymupdf.Page) -> None:
    """A screenshot, an enlarged inset of one corner laid over it, dashed zoom lines between."""
    body(page)
    page.insert_image(pymupdf.Rect(72, 200, 400, 420), stream=screenshot(1))
    page.draw_rect((150, 250, 200, 290), color=(0.9, 0, 0), width=1.5)
    page.insert_image(pymupdf.Rect(330, 330, 540, 500), stream=screenshot(2))
    page.draw_line((200, 250), (540, 330), color=(0.9, 0, 0), width=1, dashes="[3 3] 0")
    page.draw_line((200, 290), (330, 500), color=(0.9, 0, 0), width=1, dashes="[3 3] 0")
    page.insert_text((72, 540), "Figure 3. The settings screen, its toolbar enlarged.", fontsize=10)


async def test_a_screenshot_with_an_inset_zoom_is_described_once(tmp_path: Path) -> None:
    describer = Recording()

    document = await DocumentProcessor(RAGSettings(), describer).process_file(
        save(tmp_path, inset_zoom)
    )

    [page] = document.pages
    assert len(describer.calls) == 1
    [group] = page.images
    # The pictures keep their proportions (72..400 by 207.5..412.5, 330..540 by
    # 349.5..480.5); the dashed zoom line running down to (330, 500) joins the group.
    assert group.bbox == pytest.approx((72, 207.5, 540, 500), abs=1)
    assert page.content.count("<image_description>Picture 1.</image_description>") == 1
    assert [(p.fate, p.reason, p.refers_to) for p in document.pictures] == [
        (PictureFate.DESCRIBED, None, None),
        (PictureFate.SKIPPED, "grouped", 1),
        (PictureFate.SKIPPED, "grouped", 1),
    ]


async def test_a_group_with_body_text_inside_is_decided_picture_by_picture(
    tmp_path: Path,
) -> None:
    """Body text inside the union means the page is printed over the pictures: no group."""

    def draw(page: pymupdf.Page) -> None:
        body(page)
        page.insert_image(
            pymupdf.Rect(40, 180, 555, 700), stream=screenshot(3), keep_proportion=False
        )
        page.insert_image(
            pymupdf.Rect(400, 600, 540, 690), stream=screenshot(4), keep_proportion=False
        )
        body(page, top=250, rows=6)

    describer = Recording()
    progress = AsyncMock()
    document = await DocumentProcessor(
        RAGSettings(max_image_area_percent=100), describer
    ).process_file(save(tmp_path, draw), progress=progress)

    with pymupdf.open(save(tmp_path, draw, "again.pdf")) as doc:
        assert len(overlapping_groups(find_placements(doc[0]))) == 1
    assert len(document.pages[0].images) == 2
    assert all(p.fate is PictureFate.DESCRIBED for p in document.pictures)
    assert progress.await_args_list == [
        call("reading_pages", 1, 1),
        call("describing_pictures", 0, 2),
        call("describing_pictures", 1, 2),
        call("describing_pictures", 2, 2),
    ]


async def test_a_group_that_cannot_be_rendered_is_decided_picture_by_picture(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING)
    path = save(tmp_path, inset_zoom)

    with patch(
        "app.services.rag._picture_regions.render_region", side_effect=RuntimeError("secret")
    ):
        document = await PyMuPDFParser(image_describer=Recording()).parse(path)

    assert "Rendering a picture group on page 1 failed (RuntimeError)" in caplog.text
    assert "secret" not in caplog.text
    assert all(s.reason != "grouped" for s in document.pages[0].skipped_pictures)


def test_touching_pictures_are_not_a_group(tmp_path: Path) -> None:
    def draw(page: pymupdf.Page) -> None:
        page.insert_image(pymupdf.Rect(72, 200, 272, 320), stream=screenshot(5))
        page.insert_image(pymupdf.Rect(272, 200, 472, 320), stream=screenshot(6))

    with pymupdf.open(save(tmp_path, draw)) as doc:
        assert overlapping_groups(find_placements(doc[0])) == []


@pytest.mark.parametrize("pictures", [True, False])
async def test_a_wiring_diagram_is_never_written_as_a_markdown_table(
    tmp_path: Path, pictures: bool
) -> None:
    def draw(page: pymupdf.Page) -> None:
        body(page)
        wiring(page)

    parser = PyMuPDFParser(image_describer=Recording() if pictures else None)
    document = await parser.parse(save(tmp_path, draw))

    [page] = document.pages
    assert "| --- |" not in page.content
    assert len(page.images) == (1 if pictures else 0)
    if not pictures:
        assert "L1" in page.content


async def test_a_background_with_body_text_does_not_hide_the_figure_drawn_on_it(
    tmp_path: Path,
) -> None:
    def draw(page: pymupdf.Page) -> None:
        page.insert_image(page.rect, stream=screenshot(7, 60, 80), keep_proportion=False)
        body(page)
        page.draw_circle((300, 400), 80, color=(0, 0, 0), width=1)
        page.draw_line((300, 400), (370, 360), color=(0, 0, 0), width=1)

    document = await PyMuPDFParser(image_describer=Recording()).parse(save(tmp_path, draw))

    boxes = [image.bbox for image in document.pages[0].images]
    assert (0.0, 0.0, 595.0, 842.0) in boxes
    assert any(b is not None and b == pytest.approx((220, 320, 380, 480), abs=2) for b in boxes)


async def test_a_line_drawing_with_a_soft_mask_is_described_from_rgb_on_white(
    tmp_path: Path,
) -> None:
    drawing = Image.new("RGBA", (200, 120), (0, 0, 0, 0))
    ImageDraw.Draw(drawing).rectangle((20, 20, 180, 100), outline=(0, 0, 0, 255), width=4)
    out = io.BytesIO()
    drawing.save(out, "PNG")

    def draw(page: pymupdf.Page) -> None:
        body(page)
        page.insert_image(pymupdf.Rect(72, 300, 272, 420), stream=out.getvalue())

    describer = Recording()
    await DocumentProcessor(RAGSettings(), describer).process_file(save(tmp_path, draw))

    [sent] = describer.calls
    picture = Image.open(io.BytesIO(sent))
    assert picture.mode == "RGB"
    assert picture.getpixel((2, 2)) == (255, 255, 255)
    assert picture.getpixel((20, 60)) == (0, 0, 0)


async def test_a_preview_lists_the_skipped_pictures_with_their_reasons(tmp_path: Path) -> None:
    def draw(page: pymupdf.Page) -> None:
        inset_zoom(page)
        xref = page.insert_image(pymupdf.Rect(72, 600, 172, 700), stream=screenshot(8, 100, 100))
        page.insert_image(pymupdf.Rect(72, 600, 172, 700), xref=xref)

    preview = await DocumentProcessor(RAGSettings(), DeferredDescriber()).process_file(
        save(tmp_path, draw)
    )

    assert [(p.fate, p.reason, p.refers_to) for p in preview.pictures] == [
        (PictureFate.PENDING, None, None),
        (PictureFate.PENDING, None, None),
        (PictureFate.SKIPPED, "grouped", 2),
        (PictureFate.SKIPPED, "grouped", 2),
        (PictureFate.SKIPPED, "duplicate", 1),
    ]
    assert all(p.bbox is not None and p.page_size == (595, 842) for p in preview.pictures)


def solid(colour: tuple[int, int, int]) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (240, 90), colour).save(out, "PNG")
    return out.getvalue()


def _shadowed_org_chart(page: pymupdf.Page) -> None:
    """An org chart whose boxes each have a shadow stored as a picture under them."""
    page.insert_text((50, 120), "The team, as of this quarter.", fontsize=10)
    places = [(240, 200), (120, 300), (360, 300)]
    for k, ((x, y), name) in enumerate(zip(places, ["Director", "Finance", "Operations"])):
        page.insert_image(
            pymupdf.Rect(x + 3, y + 3, x + 123, y + 48), stream=solid((200, 220, 240 - 20 * k))
        )
        page.draw_rect((x, y, x + 120, y + 45), color=(0, 0, 0), fill=(1, 1, 1), width=1)
        page.insert_text((x + 10, y + 26), name, fontsize=10)
    page.draw_line((300, 243), (300, 272), color=(0, 0, 0), width=1)
    page.draw_line((180, 272), (420, 272), color=(0, 0, 0), width=1)
    page.draw_line((180, 272), (180, 302), color=(0, 0, 0), width=1)
    page.draw_line((420, 272), (420, 302), color=(0, 0, 0), width=1)


async def test_an_org_chart_whose_boxes_are_pictures_is_one_picture(tmp_path: Path) -> None:
    """Exports write a shape's shadow as a picture under its outline; the names in the
    boxes are the chart's labels, not text printed over a background, so the chart and
    the pictures it overlaps are one."""
    path = save(tmp_path, _shadowed_org_chart)

    document = await PyMuPDFParser(image_describer=Recording()).parse(path)

    [page] = document.pages
    [chart] = page.images
    assert chart.bbox == pytest.approx((120, 200, 483, 348), abs=1)
    assert [s.reason for s in page.skipped_pictures] == ["grouped"] * 3
    assert "Director" not in page.content
    assert "The team" in page.content


async def test_a_picture_group_below_the_minimum_keeps_its_labels(tmp_path: Path) -> None:
    """The chart is about a tenth of its page: under a 20% minimum it is not described, so
    its names stay in the text rather than leave with a picture that is dropped."""
    parser = PyMuPDFParser(image_describer=Recording(), min_picture_area_percent=20.0)

    [page] = (await parser.parse(save(tmp_path, _shadowed_org_chart))).pages

    assert [image.bbox for image in page.images if image.bbox[2] - image.bbox[0] > 200] == []
    assert "Director" in page.content and "Operations" in page.content


async def test_a_logo_on_a_full_page_cover_background_is_still_described(tmp_path: Path) -> None:
    """The group's union is the whole page, past the default maximum: decided one by one."""

    def draw(page: pymupdf.Page) -> None:
        page.insert_image(page.rect, stream=screenshot(11, 600, 840), keep_proportion=False)
        page.insert_image(pymupdf.Rect(220, 300, 380, 400), stream=screenshot(12, 160, 100))
        page.insert_text((220, 440), "Annual report", fontsize=24)

    describer = Recording()
    document = await DocumentProcessor(RAGSettings(), describer).process_file(save(tmp_path, draw))

    fates = sorted(record.fate for record in document.pictures)
    assert fates == sorted([PictureFate.DESCRIBED, PictureFate.TOO_LARGE])


SECTION = [
    "The first paragraph says what the gateway does and why it sits in front",
    "of the services, so a reader knows what the rest of the section is about.",
    "The second paragraph says where the settings are and who may change",
    "them, and what happens to the traffic while they are being changed.",
]
STEPS = ["Open the console", "Operate the switch", "Save the settings"]


def section_frame(page: pymupdf.Page, kind: str, box: tuple[float, float, float, float]) -> None:
    """A frame drawn round a section, the ways exports draw one."""
    x0, y0, x1, y1 = box
    grey = (0.6, 0.6, 0.6)
    if kind == "rounded":
        page.draw_rect(box, color=grey, width=1, radius=0.03)
    elif kind == "corner_gaps":
        page.draw_line((x0 + 3, y0), (x1 - 3, y0), color=grey, width=0.5)
        page.draw_line((x0 + 3, y1), (x1 - 3, y1), color=grey, width=0.5)
        page.draw_line((x0, y0 + 3), (x0, y1 - 3), color=grey, width=0.5)
        page.draw_line((x1, y0 + 3), (x1, y1 - 3), color=grey, width=0.5)
    else:
        page.draw_rect((x0 + 3, y0 + 3, x1 + 3, y1 + 3), color=None, fill=(0.7, 0.7, 0.7))
        page.draw_rect(box, color=grey, fill=(1, 1, 1), width=1)


def framed_section(page: pymupdf.Page, kind: str, top: float = 110, seed: int = 7) -> None:
    """A heading, two paragraphs, a bullet list, a screenshot and its caption in one frame.

    Every line is written on its own, spaced as exports space them, so the engine reads
    each as a block of its own: the shape alone has to tell the frame from a figure.
    """
    section_frame(page, kind, (50, top, 545, top + 450))
    page.insert_text((62, top + 25), "Configuring the gateway", fontsize=14)
    for k, line in enumerate(SECTION):
        page.insert_text((62, top + 50 + k * 17 + (k // 2) * 8), line, fontsize=10)
    for k, step in enumerate(STEPS):
        page.insert_text((72, top + 145 + k * 18), f"• {step}", fontsize=10)
    page.insert_image(
        pymupdf.Rect(120, top + 200, 470, top + 415), stream=screenshot(seed), keep_proportion=False
    )
    page.insert_text((120, top + 435), "Figure 1. The gateway settings screen.", fontsize=9)


SECTION_TEXT = [
    "Configuring the gateway",
    *SECTION,
    *STEPS,
    "Figure 1. The gateway settings screen.",
]


@pytest.mark.parametrize("kind", ["rounded", "corner_gaps", "shadow"])
async def test_a_frame_round_a_section_is_layout_and_only_its_screenshot_is_a_picture(
    tmp_path: Path, kind: str
) -> None:
    def draw(page: pymupdf.Page) -> None:
        body(page, top=40, rows=4)
        framed_section(page, kind)

    describer = Recording()
    document = await DocumentProcessor(RAGSettings(), describer).process_file(save(tmp_path, draw))

    [page] = document.pages
    assert len(describer.calls) == 1
    [picture] = page.images
    assert picture.bbox == pytest.approx((120, 310, 470, 525), abs=1)
    for line in SECTION_TEXT:
        assert line in page.content


async def test_a_framed_section_on_every_page_keeps_its_text(tmp_path: Path) -> None:
    """Running headers and footers outside the frames are the only text off a drawing."""
    path = tmp_path / "pages.pdf"
    with pymupdf.open() as doc:
        for number in range(3):
            page = doc.new_page(width=595, height=842)
            page.insert_text((50, 30), "Gateway handbook", fontsize=8)
            page.insert_text((280, 820), f"Page {number + 1}", fontsize=8)
            framed_section(page, "rounded", top=60 + number * 40, seed=20 + number)
        doc.save(path)

    describer = Recording()
    document = await DocumentProcessor(RAGSettings(), describer).process_file(path)

    assert len(describer.calls) == 3
    for page in document.pages:
        [picture] = page.images
        assert picture.bbox[2] - picture.bbox[0] == pytest.approx(350, abs=1)
        for line in SECTION_TEXT:
            assert line in page.content


async def test_a_gradient_header_bar_is_rendered_once_with_its_title(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A stencil painted with a pattern twice at one box: one render, one duplicate skip."""
    path = tmp_path / "header.pdf"
    with pymupdf.open() as doc:
        shaded_header(doc, doc.new_page(width=595, height=842))
        doc.save(path)

    describer = Recording()
    with caplog.at_level(logging.WARNING):
        document = await PyMuPDFParser(image_describer=describer).parse(path)

    [page] = document.pages
    header, plate = page.images
    assert header.bbox == pytest.approx((50, 40, 545, 100))
    assert plate.bbox == pytest.approx((150, 362, 300, 442))
    assert [s.reason for s in page.skipped_pictures] == ["duplicate"]
    assert "do not match" not in caplog.text

    # The image-mask clips count against the page's picture limit like any draw.
    from app.services.rag import _pymupdf_page

    monkeypatch.setattr(_pymupdf_page, "MAX_PLACEMENTS", 2)
    with caplog.at_level(logging.WARNING, logger="app.services.rag.documents"):
        capped = await PyMuPDFParser(image_describer=Recording()).parse(path)
    assert capped.pages[0].images == []
    assert "draws more than 2 pictures" in caplog.text
