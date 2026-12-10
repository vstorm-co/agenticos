"""Per-placement decisions for PyMuPDF's raster pictures: raw bytes, a render, or nothing.

One generated PDF per case; nothing here comes from a real document. The pictures are
patterns (a "recipe card" set: a plate diagram, a herb photo, a shop logo), so a render
that differs from the stored picture is easy to see.
"""

import io
import logging
import time

import pymupdf
import pytest
from PIL import Image, ImageDraw

from app.services.rag import _picture_regions
from app.services.rag._picture_regions import (
    Box,
    PictureDecision,
    Placement,
    RawCache,
    bounded_zoom,
    decide,
    find_placements,
    picture_zoom,
    render_region,
)
from app.services.rag.page_render import MAX_PIXELS, MAX_SIDE


def picture(width: int, height: int, colour: tuple[int, int, int], *, alpha: bool = False) -> bytes:
    """A pattern picture: a fill with a diagonal, a frame and a dot grid, so any change shows."""
    mode = "RGBA" if alpha else "RGB"
    image = Image.new(mode, (width, height), (*colour, 0) if alpha else colour)
    draw = ImageDraw.Draw(image)
    if alpha:
        draw.ellipse((width * 0.1, height * 0.1, width * 0.9, height * 0.9), fill=(*colour, 255))
    draw.line((0, 0, width, height), fill=(20, 20, 20, 255) if alpha else (20, 20, 20), width=3)
    draw.rectangle(
        (2, 2, width - 3, height - 3), outline=(60, 60, 60, 255) if alpha else (60, 60, 60)
    )
    for x in range(10, width, 25):
        for y in range(10, height, 25):
            draw.ellipse((x, y, x + 4, y + 4), fill=(0, 90, 0, 255) if alpha else (0, 90, 0))
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def cmyk_jpeg(width: int, height: int) -> bytes:
    image = Image.new("CMYK", (width, height), (10, 200, 40, 0))
    ImageDraw.Draw(image).line((0, 0, width, height), fill=(0, 0, 0, 255), width=4)
    out = io.BytesIO()
    image.save(out, "JPEG")
    return out.getvalue()


def ink_drawing(width: int, height: int, mode: str = "RGBA") -> bytes:
    """A line drawing stored the way some exports store it: black everywhere, the lines only in the alpha."""
    image = Image.new(mode, (width, height), (0, 0, 0, 0) if mode == "RGBA" else (0, 0))
    draw = ImageDraw.Draw(image)
    ink = (0, 0, 0, 255) if mode == "RGBA" else (0, 255)
    draw.rectangle((20, 20, width - 20, height - 20), outline=ink, width=4)
    draw.line((20, height // 2, width - 20, height // 2), fill=ink, width=4)
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def arrow(width: int, height: int) -> bytes:
    """A transparent overlay: a red arrow on nothing."""
    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    ImageDraw.Draw(image).line((10, height - 10, width - 10, 10), fill=(220, 0, 0, 255), width=6)
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


PLATE = picture(600, 300, (200, 220, 255))
HERB = picture(80, 80, (255, 200, 0))
LOGO = picture(120, 40, (240, 120, 120))
BACKDROP = picture(595, 842, (250, 245, 230))
BODY = "A paragraph of menu text that runs well past forty characters, set as body text."


def new_page(doc: pymupdf.Document, *, width: float = 595, height: float = 842) -> pymupdf.Page:
    return doc.new_page(width=width, height=height)


def add_body_text(page: pymupdf.Page, *, top: float = 600, lines: int = 4) -> None:
    for i in range(lines):
        page.insert_text((60, top + i * 16), BODY, fontsize=11)


def rewrite(doc: pymupdf.Document, page: pymupdf.Page, content: str) -> None:
    """Replace the page's content stream, keeping the resources it registered."""
    streams = page.get_contents()
    doc.update_stream(streams[0], content.encode("latin-1"))
    for xref in streams[1:]:
        doc.update_stream(xref, b"")


def image_name(page: pymupdf.Page, xref: int) -> str:
    return next(img[7] for img in page.get_images(full=True) if img[0] == xref)


def decisions(
    doc: pymupdf.Document,
    page_number: int = 0,
    *,
    lines: list[tuple[Box, str]] | None = None,
    ink: list[Box] | None = None,
    raw_cache: RawCache | None = None,
) -> list[PictureDecision]:
    page = doc[page_number]
    return decide(doc, page, find_placements(page), lines=lines, ink=ink, raw_cache=raw_cache)


def no_render(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_: object) -> None:
        raise AssertionError("rendered")

    monkeypatch.setattr(_picture_regions, "_pixmap", refuse)


def test_plain_picture_stays_raw_with_its_own_bytes() -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    page.insert_image(pymupdf.Rect(100, 100, 400, 250), stream=PLATE)

    [only] = decisions(doc)

    assert (only.decision, only.reason) == ("raw", "unchanged")
    assert only.image_bytes == doc.extract_image(only.placement.xref)["image"]
    assert only.mime_type == "image/png"
    assert only.box == pytest.approx((100, 100, 400, 250))
    assert only.background is False


def test_composite_renders_the_outer_and_folds_the_inner() -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    page.insert_image(pymupdf.Rect(100, 100, 400, 250), stream=PLATE)
    page.insert_image(pymupdf.Rect(300, 180, 340, 220), stream=HERB)
    page.insert_image(pymupdf.Rect(450, 600, 570, 640), stream=LOGO)

    outer, inner, logo = decisions(doc)

    assert (outer.decision, outer.reason) == ("render", "drawn_over")
    assert outer.mime_type == "image/png"
    assert (inner.decision, inner.reason, inner.refers_to) == (
        "skip",
        "folded",
        outer.placement.number,
    )
    assert logo.decision == "raw"
    assert outer.image_bytes is not None
    rendered = Image.open(io.BytesIO(outer.image_bytes)).convert("RGB")
    _red, _green, blue = rendered.split()
    herb_blue = blue.getpixel((int(rendered.width * 0.75), int(rendered.height * 0.6)))
    assert isinstance(herb_blue, int)
    assert herb_blue < 100, "the pasted picture is in the render"


def test_inner_drawn_below_the_outer_is_hidden_and_the_outer_stays_raw() -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    page.insert_image(pymupdf.Rect(300, 180, 340, 220), stream=HERB)
    page.insert_image(pymupdf.Rect(100, 100, 400, 250), stream=PLATE)

    hidden, outer = decisions(doc)

    assert (hidden.decision, hidden.reason, hidden.refers_to) == (
        "skip",
        "hidden",
        outer.placement.number,
    )
    assert (outer.decision, outer.reason) == ("raw", "unchanged")


def test_same_size_picture_pasted_with_float_noise_hides_the_one_below() -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    page.insert_image(pymupdf.Rect(100, 100, 400, 250), stream=PLATE)
    page.insert_image(
        pymupdf.Rect(100.3, 99.7, 399.8, 250.4), stream=picture(600, 300, (90, 200, 90))
    )

    below, above = decisions(doc)

    assert (below.decision, below.reason, below.refers_to) == (
        "skip",
        "hidden",
        above.placement.number,
    )
    assert (above.decision, above.reason) == ("raw", "unchanged")


def test_vector_arrow_over_a_screenshot_renders() -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    page.insert_image(pymupdf.Rect(100, 100, 400, 250), stream=PLATE)
    page.draw_line((150, 200), (260, 140), color=(1, 0, 0), width=4)
    page.draw_rect(pymupdf.Rect(250, 125, 330, 160), color=(1, 0, 0), width=3)

    [only] = decisions(doc)

    assert (only.decision, only.reason) == ("render", "drawn_over")


def test_drawing_under_a_picture_does_not_change_it() -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    page.draw_rect(pymupdf.Rect(80, 80, 420, 270), color=(0, 0, 1), fill=(0.9, 0.9, 1))
    page.insert_image(pymupdf.Rect(100, 100, 400, 250), stream=PLATE)

    [only] = decisions(doc)

    assert (only.decision, only.reason) == ("raw", "unchanged")


def test_white_box_hiding_part_of_a_picture_renders_without_the_hidden_part() -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    page.insert_image(pymupdf.Rect(100, 100, 400, 250), stream=PLATE)
    page.draw_rect(pymupdf.Rect(300, 100, 400, 250), color=(1, 1, 1), fill=(1, 1, 1))

    [only] = decisions(doc)

    assert only.decision == "render"
    assert only.image_bytes is not None
    rendered = Image.open(io.BytesIO(only.image_bytes)).convert("RGB")
    assert rendered.getpixel((int(rendered.width * 0.85), int(rendered.height * 0.5))) == (
        255,
        255,
        255,
    )


def test_text_label_over_a_picture_renders() -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    page.insert_image(pymupdf.Rect(100, 100, 400, 250), stream=PLATE)
    page.insert_text((180, 180), "SAUCE", fontsize=18, color=(0, 0, 0.6))
    add_body_text(page)

    [only] = decisions(doc)

    assert (only.decision, only.reason) == ("render", "drawn_over")
    assert only.background is False


def test_lines_and_ink_given_by_the_caller_are_used(monkeypatch: pytest.MonkeyPatch) -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    page.insert_image(pymupdf.Rect(100, 100, 400, 250), stream=PLATE)
    page.insert_text((180, 180), "SAUCE", fontsize=18)
    no_render(monkeypatch)

    [only] = decisions(doc, lines=[], ink=[])

    assert (only.decision, only.reason) == ("raw", "unchanged")


def test_picture_cropped_by_a_clip_path_renders_only_the_visible_part() -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    xref = page.insert_image(pymupdf.Rect(100, 100, 400, 250), stream=PLATE)
    rewrite(
        doc,
        page,
        f"q 150 642 100 50 re W n q 300 0 0 150 100 592 cm /{image_name(page, xref)} Do Q Q",
    )

    [only] = decisions(doc)

    assert only.placement.visible == pytest.approx((150, 150, 250, 200), abs=0.5)
    assert (only.decision, only.reason) == ("render", "cropped")
    assert only.box == only.placement.visible
    assert only.image_bytes is not None
    rendered = Image.open(io.BytesIO(only.image_bytes))
    assert rendered.width / rendered.height == pytest.approx(2, rel=0.05)


def test_picture_clipped_away_is_skipped() -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    xref = page.insert_image(pymupdf.Rect(100, 100, 400, 250), stream=PLATE)
    name = image_name(page, xref)
    rewrite(
        doc,
        page,
        f"q 500 50 20 20 re W n q 300 0 0 150 100 592 cm /{name} Do Q Q "
        f"q 300 0 0 150 100 200 cm /{name} Do Q 0 0 1 RG 4 w 150 300 m 300 400 l S",
    )

    clipped, drawn = decisions(doc)

    assert (clipped.decision, clipped.reason, clipped.box) == ("skip", "clipped", None)
    assert (drawn.decision, drawn.reason) == ("render", "drawn_over")


def test_clipped_page_drawn_as_a_form_reports_its_visible_box() -> None:
    source = pymupdf.open()
    new_page(source).insert_image(pymupdf.Rect(0, 0, 595, 842), stream=PLATE)
    doc = pymupdf.open()
    page = new_page(doc)
    page.show_pdf_page(
        pymupdf.Rect(100, 100, 500, 300), source, 0, clip=pymupdf.Rect(0, 0, 300, 420)
    )

    [only] = find_placements(page)

    assert only.visible is not None
    assert pymupdf.Rect(only.visible).get_area() < 0.6 * pymupdf.Rect(only.box).get_area()


def test_text_clip_narrows_to_its_scissor() -> None:
    doc = pymupdf.open()
    page = new_page(doc, width=200, height=200)
    xref = page.insert_image(pymupdf.Rect(10, 10, 50, 50), stream=HERB)
    page.insert_text((0, 0), " ")
    font = page.get_fonts()[0][4]
    rewrite(
        doc,
        page,
        f"q BT /{font} 20 Tf 7 Tr 10 150 Td (AB) Tj ET "
        f"q 40 0 0 40 10 150 cm /{image_name(page, xref)} Do Q Q",
    )

    [only] = find_placements(page)

    assert only.visible is not None
    assert pymupdf.Rect(only.box).contains(pymupdf.Rect(only.visible))


def test_soft_mask_over_a_picture_keeps_the_clip_stack_in_step() -> None:
    doc = pymupdf.open()
    page = new_page(doc, width=200, height=200)
    xref = page.insert_image(pymupdf.Rect(10, 10, 50, 50), stream=HERB)
    page.insert_image(pymupdf.Rect(100, 10, 140, 50), stream=LOGO)
    names = [img[7] for img in page.get_images(full=True)]
    form = doc.get_new_xref()
    doc.update_object(
        form,
        "<< /Type /XObject /Subtype /Form /BBox [0 0 200 200] /Group << /S /Transparency /CS /DeviceGray >> >>",
    )
    doc.update_stream(form, b"1 g 0 150 25 50 re f")
    state = doc.get_new_xref()
    doc.update_object(state, f"<< /Type /ExtGState /SMask << /S /Luminosity /G {form} 0 R >> >>")
    resources = doc.xref_get_key(page.xref, "Resources")[1].split()[0]
    doc.xref_set_key(int(resources), "ExtGState", f"<< /GS1 {state} 0 R >>")
    rewrite(
        doc,
        page,
        f"q 0 100 100 100 re W n q /GS1 gs q 40 0 0 40 10 150 cm /{names[0]} Do Q Q Q "
        f"q 40 0 0 40 100 150 cm /{names[1]} Do Q",
    )

    masked, logo = decisions(doc)

    assert masked.placement.xref == xref
    assert masked.placement.visible == pytest.approx((10, 10, 50, 50))
    assert (masked.decision, masked.reason) == ("render", "drawn_over"), "the mask hides part of it"
    assert logo.placement.visible == pytest.approx((100, 10, 140, 50)), (
        "the clip stack is back in step"
    )


def test_picture_running_off_the_page_stays_raw() -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    page.insert_image(pymupdf.Rect(400, 100, 800, 300), stream=PLATE, keep_proportion=False)

    [only] = decisions(doc)

    assert (only.decision, only.reason) == ("raw", "off_page")


def test_full_page_background_with_text_stays_raw_and_its_seal_is_described() -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    page.insert_image(page.rect, stream=BACKDROP)
    add_body_text(page, top=200, lines=6)
    page.insert_image(pymupdf.Rect(200, 700, 300, 760), stream=LOGO)

    background, seal = decisions(doc)

    assert (background.decision, background.reason, background.background) == (
        "raw",
        "background",
        True,
    )
    assert (seal.decision, seal.reason, seal.background) == ("raw", "unchanged", False)


def test_background_bleeding_past_the_edge_stays_raw_and_flagged() -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    page.insert_image(pymupdf.Rect(-5, -5, 600, 847), stream=BACKDROP, keep_proportion=False)
    add_body_text(page)

    [only] = decisions(doc)

    assert (only.decision, only.reason, only.background) == ("raw", "off_page", True)


def test_background_by_body_text_when_smaller_than_half_the_page() -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    page.insert_image(pymupdf.Rect(40, 100, 555, 500), stream=BACKDROP, keep_proportion=False)
    add_body_text(page, top=150, lines=5)

    [only] = decisions(doc)

    assert (only.decision, only.reason, only.background) == ("raw", "background", True)


def test_body_height_falls_back_to_every_line_when_all_lie_on_drawings() -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    page.draw_rect(page.rect, color=None, fill=(1, 1, 1))
    page.insert_image(pymupdf.Rect(40, 100, 555, 500), stream=BACKDROP, keep_proportion=False)
    add_body_text(page, top=150, lines=5)

    [only] = decisions(doc)

    assert only.background is True


def test_repeated_logo_stays_raw_on_every_page_and_is_read_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    doc = pymupdf.open()
    xref = 0
    for i in range(6):
        page = new_page(doc)
        offset = i * 0.37
        rect = pymupdf.Rect(40 + offset, 30 + offset, 160 + offset, 70 + offset)
        xref = (
            page.insert_image(rect, stream=LOGO) if i == 0 else page.insert_image(rect, xref=xref)
        )
        page.insert_text((60, 200), BODY, fontsize=11)
    reads: list[int] = []
    extract = doc.extract_image
    monkeypatch.setattr(doc, "extract_image", lambda x: reads.append(x) or extract(x))
    cache: dict[int | bytes, tuple[bytes, str] | None] = {}

    found = [d for n in range(doc.page_count) for d in decisions(doc, n, raw_cache=cache)]

    assert {d.decision for d in found} == {"raw"}
    assert len({d.image_bytes for d in found}) == 1, "one picture, described once"
    assert reads == [xref]
    assert cache[xref] is not None


def test_duplicate_placement_is_described_once() -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    rect = pymupdf.Rect(100, 100, 400, 250)
    xref = page.insert_image(rect, stream=PLATE)
    page.insert_image(rect, xref=xref)

    first, second = decisions(doc)

    assert first.decision == "raw"
    assert (second.decision, second.reason, second.refers_to) == (
        "skip",
        "duplicate",
        first.placement.number,
    )


def test_rotated_placement_falls_back_to_raw_with_its_reported_box() -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    page.insert_image(pymupdf.Rect(200, 200, 400, 300), stream=PLATE)
    xref = page.get_images()[0][0]
    rewrite(doc, page, f"q 173.2 100 -50 86.6 250 450 cm /{image_name(page, xref)} Do Q")
    page.insert_image(pymupdf.Rect(260, 380, 300, 420), stream=HERB)
    add_body_text(page, top=380, lines=1)

    rotated, _herb = decisions(doc)

    assert rotated.placement.xref == xref
    assert (rotated.decision, rotated.reason) == ("raw", "rotated_placement")
    assert rotated.box == rotated.placement.box
    assert rotated.background is False


def test_mirrored_placement_falls_back_to_raw() -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    xref = page.insert_image(pymupdf.Rect(100, 100, 400, 250), stream=PLATE)
    rewrite(doc, page, f"q -300 0 0 150 400 592 cm /{image_name(page, xref)} Do Q")

    [only] = decisions(doc)

    assert (only.decision, only.reason) == ("raw", "rotated_placement")


def test_rotated_page_falls_back_to_raw() -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    page.insert_image(pymupdf.Rect(100, 100, 400, 250), stream=PLATE)
    page.insert_image(pymupdf.Rect(300, 180, 340, 220), stream=HERB)
    page.set_rotation(90)

    found = decisions(doc)

    assert [(d.decision, d.reason) for d in found] == [("raw", "rotated_page")] * 2
    assert [d.box for d in found] == [d.placement.box for d in found]
    assert all(d.placement.fallback == "rotated_page" for d in found)


def test_unmatched_boxes_fall_back_to_raw_logged_once(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    page.insert_image(pymupdf.Rect(100, 100, 400, 250), stream=PLATE)
    page.insert_image(pymupdf.Rect(300, 180, 340, 220), stream=HERB)
    page.insert_text((110, 120), "Menu text on the card.", fontsize=11)
    monkeypatch.setattr(_picture_regions, "_draws", lambda _page: [])

    with caplog.at_level(logging.WARNING, logger=_picture_regions.__name__):
        found = decisions(doc)

    assert [(d.decision, d.reason) for d in found] == [("raw", "unmatched")] * 2
    assert [d.background for d in found] == [True, False]
    assert len(caplog.records) == 1
    assert caplog.records[0].getMessage().startswith("Page 1:")


def shaded_header(doc: pymupdf.Document, page: pymupdf.Page) -> None:
    """A header bar the way some exports draw it, and a cropped picture below it.

    The bar is an inline stencil mask painted twice at the same box with a gradient
    (a shading pattern), its title in white over it. MuPDF draws a stencil filled with
    a pattern as a clip by the mask, then the pattern: no picture draw at all, though
    `get_image_info` lists both. The plate below is cropped by a clip path.
    """
    page.insert_text((0, 0), " ")
    xref = page.insert_image(pymupdf.Rect(100, 300, 400, 450), stream=PLATE)
    plate = image_name(page, xref)
    shading = doc.get_new_xref()
    doc.update_object(
        shading,
        "<< /ShadingType 2 /ColorSpace /DeviceRGB /Coords [0 0 1 0] /Extend [true true]"
        " /Function << /FunctionType 2 /Domain [0 1] /C0 [0 0 0.5] /C1 [0.5 0.7 1] /N 1 >> >>",
    )
    pattern = doc.get_new_xref()
    doc.update_object(
        pattern, f"<< /PatternType 2 /Shading {shading} 0 R /Matrix [495 0 0 60 50 742] >>"
    )
    resources = int(doc.xref_get_key(page.xref, "Resources")[1].split()[0])
    doc.xref_set_key(resources, "Pattern", f"<< /P0 {pattern} 0 R >>")
    font = page.get_fonts()[0][4]
    stencil = "BI /W 8 /H 8 /IM true /BPC 1 ID " + "\x00" * 8 + " EI"
    bar = f"q /Pattern cs /P0 scn 495 0 0 60 50 742 cm {stencil} Q "
    rewrite(
        doc,
        page,
        bar
        + bar
        + f"BT /{font} 20 Tf 1 1 1 rg 70 765 Td (Quarterly report) Tj ET "
        + "".join(f"BT /{font} 11 Tf 0 g 60 {200 - k * 16} Td ({BODY}) Tj ET " for k in range(4))
        + f"q 150 400 150 80 re W n 300 0 0 150 100 392 cm /{plate} Do Q",
    )


def test_a_stencil_painted_with_a_pattern_is_matched_to_its_placement(
    caplog: pytest.LogCaptureFixture,
) -> None:
    doc = pymupdf.open()
    shaded_header(doc, new_page(doc))
    doc = pymupdf.open("pdf", doc.tobytes())

    with caplog.at_level(logging.WARNING, logger=_picture_regions.__name__):
        first, second, plate = decisions(doc)

    assert [p.placement.fallback for p in (first, second, plate)] == [None] * 3
    assert first.box == pytest.approx((50, 40, 545, 100))
    assert (first.decision, first.reason) == ("render", "drawn_over")
    assert (second.decision, second.reason, second.refers_to) == (
        "skip",
        "duplicate",
        first.placement.number,
    )
    assert plate.box == pytest.approx((150, 362, 300, 442))
    assert (plate.decision, plate.reason) == ("render", "cropped")
    assert caplog.records == []


def gradient_header(doc: pymupdf.Document, page: pymupdf.Page, *, masked: bool) -> None:
    """A header bar painted as a gradient (`sh`) clipped to the bar, its title over it.

    MuPDF's text extraction turns a shading into an image block, so `get_image_info`
    lists the bar as an inline picture. `masked` paints it through a luminosity soft
    mask whose group paints the same gradient: two placements at one box, as some
    exports write a faded bar.
    """
    add_body_text(page)
    shading = doc.get_new_xref()
    doc.update_object(
        shading,
        "<< /ShadingType 2 /ColorSpace /DeviceRGB /Coords [50 0 545 0] /Extend [true true]"
        " /Function << /FunctionType 2 /Domain [0 1] /C0 [1 1 1] /C1 [0.6 0.6 0.8] /N 1 >> >>",
    )
    resources = int(doc.xref_get_key(page.xref, "Resources")[1].split()[0])
    doc.xref_set_key(resources, "Shading", f"<< /Sh0 {shading} 0 R >>")
    font = page.get_fonts()[0][4]
    state = ""
    if masked:
        group = doc.get_new_xref()
        doc.update_object(
            group,
            "<< /Type /XObject /Subtype /Form /BBox [0 0 595 842]"
            " /Group << /S /Transparency /CS /DeviceGray >>"
            f" /Resources << /Shading << /Sh0 {shading} 0 R >> >> >>",
        )
        doc.update_stream(group, b"q 50 742 495 60 re W n /Sh0 sh Q")
        gstate = doc.get_new_xref()
        doc.update_object(
            gstate, f"<< /Type /ExtGState /SMask << /Type /Mask /S /Luminosity /G {group} 0 R >> >>"
        )
        doc.xref_set_key(resources, "ExtGState", f"<< /GS0 {gstate} 0 R >>")
        state = "/GS0 gs "
    existing = doc.xref_stream(page.get_contents()[0]).decode()
    rewrite(
        doc,
        page,
        existing
        + f" q {state}50 742 495 60 re W n /Sh0 sh Q"
        + f" BT /{font} 20 Tf 0 0 0 rg 70 765 Td (Spring menu) Tj ET",
    )


@pytest.mark.parametrize("masked", [False, True])
def test_a_gradient_bar_is_matched_to_its_placement(
    masked: bool, caplog: pytest.LogCaptureFixture
) -> None:
    doc = pymupdf.open()
    gradient_header(doc, new_page(doc), masked=masked)
    doc = pymupdf.open("pdf", doc.tobytes())

    with caplog.at_level(logging.WARNING, logger=_picture_regions.__name__):
        found = decisions(doc)

    assert [d.placement.fallback for d in found] == [None] * (2 if masked else 1)
    assert found[0].box == pytest.approx((50, 40, 545, 100))
    assert (found[0].decision, found[0].reason) == ("render", "drawn_over")
    if masked:
        assert (found[1].decision, found[1].reason) == ("skip", "duplicate")
    assert caplog.records == []


def test_a_gradient_clipped_to_nothing_is_no_draw() -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    gradient_header(doc, page, masked=False)
    content = doc.xref_stream(page.get_contents()[0]).decode()
    rewrite(doc, page, content.replace("50 742 495 60 re W n", "50 742 0 0 re W n"))
    doc = pymupdf.open("pdf", doc.tobytes())

    assert _picture_regions._draws(doc[0]) == []


def test_a_placement_without_a_draw_alone_falls_back_logged_once(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    doc = pymupdf.open()
    shaded_header(doc, new_page(doc))
    doc = pymupdf.open("pdf", doc.tobytes())
    draws = _picture_regions._draws

    def one_bar_draw(page: pymupdf.Page) -> list[object]:
        # MuPDF paints the bar's pattern through the stencil too, so the bar has a
        # draw per stencil and per shading: keep one, leaving one placement without.
        found = draws(page)
        bar = [d for d in found if d.full == pytest.approx((50, 40, 545, 100), abs=1)]
        return [d for d in found if d not in bar] + bar[:1]

    monkeypatch.setattr(_picture_regions, "_draws", one_bar_draw)

    with caplog.at_level(logging.WARNING, logger=_picture_regions.__name__):
        first, second, plate = find_placements(doc[0])

    assert [p.fallback for p in (first, second, plate)] == [None, "unmatched", None]
    assert second.visible == second.box
    assert plate.visible == pytest.approx((150, 362, 300, 442))
    assert [r.getMessage() for r in caplog.records] == [
        "Page 1: 1 picture box(es) do not match a picture draw; they are described as stored"
    ]


def test_transparent_picture_on_white_stays_raw_with_white_not_black_corners() -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    page.insert_image(
        pymupdf.Rect(100, 100, 300, 300), stream=picture(200, 200, (40, 160, 80), alpha=True)
    )

    [only] = decisions(doc)

    assert only.decision == "raw"
    assert only.placement.opaque is False
    assert only.image_bytes is not None
    corner = Image.open(io.BytesIO(only.image_bytes)).convert("RGB").getpixel((193, 6))
    assert corner == (255, 255, 255)


def test_transparent_cut_out_on_a_diagram_renders_the_diagram() -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    page.insert_image(pymupdf.Rect(100, 100, 400, 250), stream=PLATE)
    page.insert_image(
        pymupdf.Rect(280, 150, 360, 230), stream=picture(80, 80, (40, 160, 80), alpha=True)
    )

    outer, inner = decisions(doc)

    assert outer.decision == "render"
    assert (inner.decision, inner.reason) == ("skip", "folded")


def test_transparent_overlay_over_a_photo_folds_the_photo_into_its_render() -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    page.insert_image(pymupdf.Rect(150, 150, 250, 200), stream=HERB, keep_proportion=False)
    page.insert_image(pymupdf.Rect(100, 100, 400, 250), stream=arrow(300, 150))

    photo, overlay = decisions(doc)

    assert (overlay.decision, overlay.reason) == ("render", "drawn_over")
    assert (photo.decision, photo.reason, photo.refers_to) == (
        "skip",
        "folded",
        overlay.placement.number,
    )


def test_later_transparent_picture_not_rendered_leaves_the_earlier_one_its_own_decision() -> None:
    """The earlier picture lies under the later one's opaque middle: nothing shows through."""
    doc = pymupdf.open()
    page = new_page(doc)
    page.insert_image(pymupdf.Rect(200, 160, 300, 190), stream=HERB, keep_proportion=False)
    page.insert_image(
        pymupdf.Rect(100, 100, 400, 250), stream=picture(300, 150, (40, 160, 80), alpha=True)
    )

    earlier, later = decisions(doc)

    assert (later.decision, later.reason) == ("raw", "unchanged")
    assert (earlier.decision, earlier.reason) == ("raw", "unchanged")


def test_fold_into_a_render_that_is_folded_itself_points_at_the_described_render() -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    page.insert_image(pymupdf.Rect(150, 150, 300, 220), stream=PLATE, keep_proportion=False)
    page.insert_image(pymupdf.Rect(200, 170, 240, 210), stream=HERB)
    page.insert_image(pymupdf.Rect(100, 100, 400, 250), stream=arrow(300, 150))

    plate, herb, overlay = decisions(doc)

    assert overlay.decision == "render"
    assert (plate.reason, plate.refers_to) == ("folded", overlay.placement.number)
    assert (herb.reason, herb.refers_to) == ("folded", overlay.placement.number)


def test_side_by_side_pictures_touching_stay_separate_and_raw(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    page.insert_image(pymupdf.Rect(100, 100, 300, 200), stream=PLATE, keep_proportion=False)
    page.insert_image(pymupdf.Rect(299, 100, 499, 200), stream=PLATE, keep_proportion=False)
    no_render(monkeypatch)

    found = decisions(doc)

    assert [(d.decision, d.reason) for d in found] == [("raw", "unchanged")] * 2


def test_neighbour_overlapping_a_corner_is_not_drawn_over() -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    page.draw_rect(pymupdf.Rect(110, 110, 390, 240), color=None, fill=(1, 0.9, 0.9))
    page.insert_image(pymupdf.Rect(100, 100, 400, 250), stream=PLATE)
    page.insert_image(pymupdf.Rect(370, 220, 450, 300), stream=HERB)

    plate, herb = decisions(doc)

    assert (plate.decision, plate.reason) == ("raw", "unchanged")
    assert (herb.decision, herb.reason) == ("raw", "unchanged")


def test_tiles_are_not_merged() -> None:
    """Strips of one picture abut without overlapping: each stays raw."""
    doc = pymupdf.open()
    page = new_page(doc)
    for i in range(3):
        page.insert_image(
            pymupdf.Rect(100, 100 + i * 50, 400, 150 + i * 50), stream=PLATE, keep_proportion=False
        )

    assert [d.decision for d in decisions(doc)] == ["raw", "raw", "raw"]


def test_line_drawing_with_a_soft_mask_is_not_sent_as_a_black_box() -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    page.insert_image(pymupdf.Rect(100, 100, 400, 250), stream=ink_drawing(600, 300))
    xref = page.get_images()[0][0]
    stored = Image.open(io.BytesIO(doc.extract_image(xref)["image"])).convert("L")
    assert stored.getextrema() == (0, 0), "what extract_image hands over: all black"

    [only] = decisions(doc)

    assert (only.decision, only.mime_type) == ("raw", "image/png")
    assert only.image_bytes is not None
    described = Image.open(io.BytesIO(only.image_bytes)).convert("L")
    assert described.getextrema() == (0, 255), "the lines on white"
    assert described.getpixel((5, 5)) == 255


def test_grey_line_drawing_with_a_soft_mask_is_converted_and_masked() -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    page.insert_image(pymupdf.Rect(100, 100, 400, 250), stream=ink_drawing(600, 300, mode="LA"))

    [only] = decisions(doc)

    assert only.image_bytes is not None
    described = Image.open(io.BytesIO(only.image_bytes)).convert("L")
    assert described.getextrema() == (0, 255)


def test_line_drawing_with_an_opaque_alpha_and_a_soft_mask_is_lines_on_white() -> None:
    """A JPEG 2000 picture carries its own alpha, opaque everywhere, besides the soft mask:
    the picture comes back with an alpha channel the mask cannot be applied over."""
    doc = pymupdf.open()
    page = new_page(doc)
    ink = io.BytesIO()
    Image.new("RGBA", (600, 300), (0, 0, 0, 255)).save(ink, "JPEG2000")
    xref = page.insert_image(pymupdf.Rect(100, 100, 400, 250), stream=ink.getvalue())
    holder = page.insert_image(pymupdf.Rect(100, 400, 400, 550), stream=ink_drawing(600, 300))
    smask = doc.extract_image(holder)["smask"]
    doc.xref_set_key(xref, "SMask", f"{smask} 0 R")
    assert pymupdf.Pixmap(doc, xref).alpha, "the case: the stored picture has an alpha"

    first, _ = decisions(doc)

    assert (first.decision, first.mime_type) == ("raw", "image/png")
    assert first.image_bytes is not None
    described = Image.open(io.BytesIO(first.image_bytes)).convert("L")
    assert described.getextrema() == (0, 255), "the lines on white, not a black box"
    assert described.getpixel((5, 5)) == 255


def test_soft_mask_too_large_to_flatten_keeps_the_stored_bytes_undecoded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A stored picture or mask past the preview's pixels is not flattened."""
    doc = pymupdf.open()
    page = new_page(doc)
    xref = page.insert_image(pymupdf.Rect(100, 100, 400, 250), stream=ink_drawing(600, 300))
    stored = doc.extract_image(xref)["image"]
    flattened = decisions(doc)[0].image_bytes
    monkeypatch.setattr(_picture_regions, "MAX_PIXELS", 600 * 300 - 1)

    [only] = decisions(doc)

    assert flattened != stored, "the case: below the bound the picture is flattened"
    assert only.image_bytes == stored


def test_soft_mask_that_cannot_be_applied_keeps_the_stored_bytes(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    page.insert_image(pymupdf.Rect(100, 100, 400, 250), stream=ink_drawing(600, 300))

    def broken(*_: object) -> bytes:
        raise RuntimeError("secret document words")

    monkeypatch.setattr(_picture_regions, "_on_white", broken)
    with caplog.at_level(logging.WARNING, logger=_picture_regions.__name__):
        [only] = decisions(doc)

    assert only.decision == "raw"
    assert only.image_bytes == doc.extract_image(only.placement.xref)["image"]
    assert "secret" not in caplog.text


def test_cmyk_jpeg_alone_stays_raw_as_stored() -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    data = cmyk_jpeg(300, 150)
    page.insert_image(pymupdf.Rect(100, 100, 400, 250), stream=data)

    [only] = decisions(doc)

    assert (only.decision, only.reason, only.mime_type) == ("raw", "unchanged", "image/jpeg")
    assert only.image_bytes == doc.extract_image(only.placement.xref)["image"]


def test_cmyk_jpeg_is_compared_in_its_own_colour_space() -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    page.draw_rect(pymupdf.Rect(80, 80, 420, 270), color=None, fill=(0.9, 0.9, 1))
    page.insert_image(pymupdf.Rect(100, 100, 400, 250), stream=cmyk_jpeg(300, 150))
    page.insert_image(pymupdf.Rect(100, 400, 400, 550), stream=cmyk_jpeg(300, 150))
    page.draw_line((150, 500), (260, 440), color=(1, 0, 0), width=4)

    plain, marked = decisions(doc)

    assert (plain.decision, plain.reason) == ("raw", "unchanged")
    assert (marked.decision, marked.reason) == ("render", "drawn_over")


def test_render_failure_falls_back_to_the_stored_picture(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    page.insert_image(pymupdf.Rect(100, 100, 400, 250), stream=cmyk_jpeg(300, 150))
    page.insert_text((180, 180), "SAUCE", fontsize=18)
    add_body_text(page)

    def broken(*_: object) -> None:
        raise ValueError("unsupported colorspace for 'png': secret")

    monkeypatch.setattr(_picture_regions, "_pixmap", broken)
    with caplog.at_level(logging.WARNING, logger=_picture_regions.__name__):
        [only] = decisions(doc)

    assert (only.decision, only.reason, only.mime_type) == ("raw", "render_failed", "image/jpeg")
    assert only.image_bytes == doc.extract_image(only.placement.xref)["image"]
    assert caplog.records[0].getMessage() == (
        f"Page 1: picture {only.placement.number} could not be rendered; it is described as stored"
    )


def test_unreadable_picture_is_skipped_and_logged_once(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    xref = page.insert_image(pymupdf.Rect(100, 100, 400, 250), stream=PLATE)
    page.insert_image(pymupdf.Rect(100, 400, 400, 550), xref=xref)
    page.set_rotation(90)

    def broken(_xref: int) -> dict[str, object]:
        raise RuntimeError("secret")

    monkeypatch.setattr(doc, "extract_image", broken)
    with caplog.at_level(logging.WARNING, logger=_picture_regions.__name__):
        found = decisions(doc)

    assert [(d.decision, d.reason) for d in found] == [("skip", "unreadable")] * 2
    assert [r.getMessage() for r in caplog.records] == ["Skipping an unreadable image on page 1"]


def test_empty_stored_picture_is_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    page.insert_image(pymupdf.Rect(100, 100, 400, 250), stream=PLATE)
    monkeypatch.setattr(doc, "extract_image", lambda _xref: {"image": b"", "ext": "png"})

    [only] = decisions(doc)

    assert (only.decision, only.reason) == ("skip", "unreadable")


def test_inline_picture_is_read_from_the_page_and_compared() -> None:
    doc = pymupdf.open()
    page = new_page(doc, width=200, height=200)
    page.insert_text((0, 0), " ")
    rows = bytes(range(0, 240, 30)) * 3 * 8
    rewrite(
        doc,
        page,
        "q 80 0 0 80 10 110 cm BI /W 8 /H 8 /CS /RGB /BPC 8 ID "
        + rows.decode("latin-1")
        + " EI Q 1 0 0 RG 3 w 20 130 m 80 180 l S "
        "q 40 0 0 40 120 150 cm BI /W 8 /H 8 /CS /RGB /BPC 8 ID "
        + rows[::-1].decode("latin-1")
        + " EI Q",
    )

    marked, plain = decisions(doc)

    assert marked.placement.xref == 0
    assert (marked.decision, marked.reason) == ("render", "drawn_over")
    assert (plain.decision, plain.reason) == ("raw", "unchanged")
    assert plain.image_bytes


def test_grouped_placements_are_skipped_unread(monkeypatch: pytest.MonkeyPatch) -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    page.insert_image(pymupdf.Rect(100, 100, 300, 250), stream=PLATE)
    page.insert_image(pymupdf.Rect(250, 200, 350, 300), stream=HERB)
    page.insert_image(pymupdf.Rect(100, 500, 400, 650), stream=LOGO)
    found = find_placements(page)
    logo_bytes = doc.extract_image(found[2].xref)["image"]
    reads: list[int] = []
    extract = doc.extract_image
    monkeypatch.setattr(doc, "extract_image", lambda x: reads.append(x) or extract(x))

    first, second, logo = decide(doc, page, found, grouped={found[0].number, found[1].number})

    assert [(d.decision, d.reason) for d in (first, second)] == [("skip", "grouped")] * 2
    assert first.box == found[0].visible
    assert (logo.decision, logo.image_bytes) == ("raw", logo_bytes)
    assert reads == [found[2].xref]


def test_find_placements_reuses_the_callers_image_info() -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    page.insert_image(pymupdf.Rect(100, 100, 400, 250), stream=PLATE)
    infos = page.get_image_info(xrefs=True, hashes=True)

    [only] = find_placements(page, infos)

    assert only.digest == infos[0]["digest"]
    assert (only.width, only.height, only.opaque, only.fallback) == (600, 300, True, None)
    assert find_placements(new_page(doc)) == []
    assert decide(doc, page, []) == []


def test_big_photo_with_nothing_over_it_is_not_rendered(monkeypatch: pytest.MonkeyPatch) -> None:
    gradient = Image.linear_gradient("L").resize((4000, 3000)).convert("RGB")
    out = io.BytesIO()
    gradient.save(out, "JPEG", quality=80)
    doc = pymupdf.open()
    page = new_page(doc)
    page.insert_image(pymupdf.Rect(50, 100, 545, 470), stream=out.getvalue())
    add_body_text(page)
    no_render(monkeypatch)

    started = time.perf_counter()
    [only] = decisions(doc)
    elapsed = time.perf_counter() - started

    assert (only.decision, only.reason, only.mime_type) == ("raw", "unchanged", "image/jpeg")
    assert elapsed < 0.5


def test_render_scale_is_the_pictures_own_resolution_within_the_preview_bounds() -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    page.insert_image(pymupdf.Rect(100, 100, 250, 175), stream=PLATE)
    page.insert_image(pymupdf.Rect(100, 300, 400, 450), stream=HERB, keep_proportion=False)
    sharp, small = find_placements(page)

    assert picture_zoom(sharp) == pytest.approx(4.0)
    assert picture_zoom(small) == pytest.approx(150 / 72)
    assert bounded_zoom((0, 0, 100, 100), 3.0) == 3.0
    huge = (0.0, 0.0, 14_000.0, 14_000.0)
    assert bounded_zoom(huge, 3.0) == pytest.approx(
        min(MAX_SIDE / 14_000, (MAX_PIXELS / 14_000**2) ** 0.5)
    )
    rendered = Image.open(io.BytesIO(render_region(page, (100, 100, 400, 250), 2.0)))
    assert rendered.size == (600, 300)


def test_fold_into_a_cropped_render_that_is_folded_itself_points_at_the_described_render() -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    xref = page.insert_image(pymupdf.Rect(100, 100, 400, 250), stream=PLATE)
    rewrite(
        doc,
        page,
        f"q 150 600 200 100 re W n q 300 0 0 150 100 592 cm /{image_name(page, xref)} Do Q Q",
    )
    page.insert_image(pymupdf.Rect(200, 170, 240, 210), stream=HERB)
    page.insert_image(pymupdf.Rect(100, 100, 400, 250), stream=arrow(300, 150))

    plate, herb, overlay = decisions(doc)

    assert (overlay.decision, overlay.reason) == ("render", "drawn_over")
    assert (plate.decision, plate.reason, plate.refers_to) == (
        "skip",
        "folded",
        overlay.placement.number,
    )
    assert (herb.decision, herb.reason, herb.refers_to) == (
        "skip",
        "folded",
        overlay.placement.number,
    )


def test_one_picture_drawn_twice_under_different_clips_is_not_a_duplicate() -> None:
    """Each draw shows its own half of the picture, so neither may be skipped."""

    def drawn(number: int, visible: tuple[float, float, float, float]) -> Placement:
        return Placement(
            number,
            7,
            b"same",
            (100, 100, 400, 250),
            visible,
            (300, 0, 0, 150, 100, 100),
            600,
            300,
            True,
        )

    left, right = drawn(0, (100, 100, 250, 250)), drawn(1, (250, 100, 400, 250))

    assert not _picture_regions._same_placement(left, right)
    assert _picture_regions._same_placement(left, drawn(1, (100, 100, 250, 250)))
