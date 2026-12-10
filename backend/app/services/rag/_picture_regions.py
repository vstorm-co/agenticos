"""Which raster pictures a PyMuPDF page shows, and whether to describe the stored bytes or a render.

A picture placement used to be described from its embedded bytes alone. That is wrong
when the page changes what the reader sees: another picture pasted on top, vector arrows
or frames, a white box hiding part of it, text drawn over it, or a clip path cropping it.
Here each placement gets one decision:

- `raw`: the embedded picture, with its soft mask applied on white;
- `render`: the page drawn over the picture's visible box, at the picture's own
  resolution;
- `skip`: nothing to describe, with the reason and the picture it refers to.

`find_placements` reads a page's placements once, each with the box the page leaves
visible; `decide` then decides them in draw order:

1. A placement the caller grouped with others: `skip` (`grouped`), the caller
   renders the group.
2. A rotated page, a placement no picture draw of the page matches, or a rotated,
   mirrored or skewed placement: `raw` with the reported box (the visible box is not
   known there, or is only an envelope).
3. The same picture placed again at the same box: `skip` (`duplicate`).
4. Nothing of it visible: `skip` (`clipped`).
5. Visible box running past the page edge: `raw` (a render would be cut).
6. Background, that is body text lies on it: `raw`, flagged.
7. Its visible box inside a later opaque picture's: `skip` (`hidden`).
8. Its visible box inside an earlier picture that is rendered: `skip` (`folded`).
9. Cropped by a clip path: `render` (the stored bytes hold what the page hides).
10. Nothing (a drawing, a text line, a picture inside it) meets its visible box: `raw`
    without rendering, so an ordinary photo costs what it always did.
11. Otherwise the page and the picture drawn alone are rendered over the box: `render`
    when they differ, else `raw`.

Then, once every placement is decided, one whose visible box lies inside a later
placement that ended `render` (a transparent picture laid over it) is folded into it.

Before deciding, the caller finds the pictures covering part of one another with
`overlapping_groups` (a screenshot with an inset zoom) and renders each group once
with `render_region`; `body_height` and `under_body_text` are the background test the
caller applies to a group as `decide` does to one picture.

Only a failure to read the stored bytes skips a picture; a failure after that (a
render, a colour conversion) keeps it `raw`. Logs name the page and picture number,
never the document's content or an exception's message.
"""

import io
import logging
import math
from collections.abc import Collection, Mapping, MutableMapping, Sequence
from dataclasses import dataclass, replace
from functools import cached_property
from typing import TYPE_CHECKING, Any, Literal

from PIL import Image, ImageChops, ImageDraw

from app.services.rag._figures import Line, Path, body_line_height
from app.services.rag.models import SkipReason
from app.services.rag.page_render import MAX_PIXELS, MAX_SIDE

if TYPE_CHECKING:
    from pymupdf import Document as PDFDocument
    from pymupdf import Page as PDFPage
    from pymupdf import Pixmap

logger = logging.getLogger(__name__)

Box = tuple[float, float, float, float]
Decision = Literal["raw", "render", "skip"]
Fallback = Literal["rotated_page", "unmatched", "rotated_placement"]
"""Why a placement's visible box is not known, and its reported box stands in for it."""
Reason = (
    Literal[
        "unchanged",
        "drawn_over",
        "cropped",
        "off_page",
        "background",
        "render_failed",
        "rotated_page",
        "unmatched",
        "rotated_placement",
    ]
    | SkipReason
)
"""Why a placement is described as stored or as rendered, or (`SkipReason`) not at all."""
RawCache = MutableMapping[int | bytes, tuple[bytes, str] | None]
"""Stored bytes and MIME type by xref (or digest for an inline picture); None when unreadable."""

PRINT_TOLERANCE = 0.5
"""Points two edges may differ by and still be the same edge.

Exports place a picture on top of another, or one picture inside a frame, with
rounding residue in the coordinates; half a point is below anything a reader can see
in print, so this is the only geometric tolerance, not a tuning knob.
"""

MIN_DPI = 150
"""The least resolution a picture, a picture group or a drawn figure is rendered at."""

_UPRIGHT_RESIDUE = 1e-4
"""Off-diagonal share of a transform's scale still counted as zero: float residue that
exports leave in an upright picture's matrix (around 1e-5), not a rotation."""

_MIME = {"png": "image/png", "jpeg": "image/jpeg", "jpg": "image/jpeg"}


@dataclass(frozen=True)
class Placement:
    """One picture draw on a page, in draw order."""

    number: int
    """The placement number, the one the page's image blocks carry."""
    xref: int
    """0 for an inline picture."""
    digest: bytes
    box: Box
    """The full box, as `get_image_info` reports it."""
    visible: Box | None
    """The box cut by the active clip paths, None when nothing is left. The reported
    box when `fallback` is set."""
    transform: tuple[float, float, float, float, float, float]
    width: int
    """Stored width in pixels."""
    height: int
    """Stored height in pixels."""
    opaque: bool
    """No soft mask, no mask, and not a stencil mask painted in a colour."""
    fallback: Fallback | None = None


@dataclass(frozen=True)
class PictureDecision:
    """What to describe for one placement, and why."""

    placement: Placement
    decision: Decision
    reason: Reason
    box: Box | None
    """Where the picture shows on the page: its visible box, the reported one under a
    fallback, None when it is clipped away."""
    refers_to: int | None = None
    """The picture number a `duplicate`, `hidden` or `folded` skip refers to."""
    image_bytes: bytes | None = None
    mime_type: str | None = None
    background: bool = False
    """Body text lies on it: the page is printed over the picture."""


def _box(rect: Sequence[float]) -> Box:
    return float(rect[0]), float(rect[1]), float(rect[2]), float(rect[3])


def _area(box: Box) -> float:
    return max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])


def _contains(outer: Box, inner: Box) -> bool:
    """`inner` lies inside `outer`, edges within `PRINT_TOLERANCE`."""
    return (
        inner[0] >= outer[0] - PRINT_TOLERANCE
        and inner[1] >= outer[1] - PRINT_TOLERANCE
        and inner[2] <= outer[2] + PRINT_TOLERANCE
        and inner[3] <= outer[3] + PRINT_TOLERANCE
    )


def _meets(a: Box, b: Box) -> bool:
    """The boxes overlap or touch; a horizontal rule has a box of no height and still meets."""
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def _upright(transform: Sequence[float]) -> bool:
    """Neither rotated, mirrored nor skewed: the only placements whose box is the picture's outline."""
    a, b, c, d = transform[:4]
    scale = max(abs(a), abs(d))
    return (
        a > 0
        and d > 0
        and abs(b) <= _UPRIGHT_RESIDUE * scale
        and abs(c) <= _UPRIGHT_RESIDUE * scale
    )


@dataclass(frozen=True)
class _Draw:
    """One picture draw the clip device saw: its full box and the box the clips leave."""

    full: Box
    visible: Box | None


def _draws(page: PDFPage) -> list[_Draw]:
    """Each picture draw's full box, and that box cut by the clip stack active then, in draw order.

    A clip path narrows to the path's bounds (filled, as a clip is). Text clips, stroke
    clips and image-mask clips narrow only to the scissor MuPDF hands over, and a soft
    mask not at all: their exact shape is not followed, so the visible box can be larger
    than what shows, never smaller. A render then decides what the page shows.

    A stencil mask painted with a pattern or a shading (a gradient bar) is no picture
    draw: MuPDF clips by the mask and paints the pattern through it, so the draw is the
    image-mask clip. `get_image_info` lists it as a picture all the same, so the clip is
    recorded as one too, cut by the clips around it, before it narrows what follows.

    A shading painted on its own (a gradient bar, `sh`) is no picture either, but the
    text extraction behind `get_image_info` turns it into an image block. It is
    recorded with the box its clips let it paint, which is the box reported for it.
    """
    import pymupdf

    mupdf = pymupdf.mupdf

    class _Clips(mupdf.FzDevice2):
        def __init__(self) -> None:
            super().__init__()
            for name in (
                "fill_image",
                "fill_image_mask",
                "fill_shade",
                "clip_path",
                "clip_stroke_path",
                "clip_text",
                "clip_stroke_text",
                "clip_image_mask",
                "end_mask",
                "pop_clip",
            ):
                getattr(self, f"use_virtual_{name}")()
            self.stack = [mupdf.FzRect(mupdf.FzRect.Fixed_INFINITE)]
            self.draws: list[_Draw] = []

        def _push(self, rect: object) -> None:
            self.stack.append(mupdf.fz_intersect_rect(self.stack[-1], rect))

        def clip_path(
            self, _ctx: object, path: object, _even_odd: object, ctm: object, _scissor: object
        ) -> None:
            self._push(mupdf.FzRect(mupdf.ll_fz_bound_path(path, None, ctm)))

        def clip_text(self, *args: object) -> None:
            # The scissor is the last argument of every clip but a path's.
            self._push(mupdf.FzRect(args[-1]))

        clip_stroke_path = clip_stroke_text = clip_text

        def clip_image_mask(self, *args: object) -> None:
            self.fill_image(*args)
            self.clip_text(*args)

        def end_mask(self, *_: object) -> None:
            # A soft mask is popped like a clip; its shape is not followed.
            self.stack.append(self.stack[-1])

        def pop_clip(self, *_: object) -> None:
            self.stack.pop()

        def fill_image(self, *args: object) -> None:
            # `ctm` is the third argument of every picture draw and of the image-mask clip.
            full = mupdf.fz_transform_rect(mupdf.FzRect(0, 0, 1, 1), mupdf.FzMatrix(args[2]))
            seen = mupdf.fz_intersect_rect(full, self.stack[-1])
            box = (seen.x0, seen.y0, seen.x1, seen.y1)
            self.draws.append(
                _Draw((full.x0, full.y0, full.x1, full.y1), box if _area(box) > 0 else None)
            )

        fill_image_mask = fill_image

        def fill_shade(self, _ctx: object, shade: object, ctm: object, *_: object) -> None:
            # A shading extends without end, so its extent is what the clip lets it
            # paint. The text extraction rasterises it on whole points, so the box
            # `get_image_info` reports is that extent rounded outwards.
            bound = mupdf.FzRect(mupdf.ll_fz_bound_shade(shade, ctm))
            seen = mupdf.fz_intersect_rect(bound, self.stack[-1])
            box = (seen.x0, seen.y0, seen.x1, seen.y1)
            if _area(box) > 0:
                whole = (
                    float(math.floor(box[0])),
                    float(math.floor(box[1])),
                    float(math.ceil(box[2])),
                    float(math.ceil(box[3])),
                )
                self.draws.append(_Draw(whole, box))

    device = _Clips()
    mupdf.fz_run_page(page.this, device, mupdf.FzMatrix(), mupdf.FzCookie())
    return device.draws


def _same_box(a: Box, b: Box) -> bool:
    return all(abs(u - v) <= PRINT_TOLERANCE for u, v in zip(a, b, strict=True))


def _paired(boxes: Sequence[Box], draws: Sequence[_Draw]) -> list[_Draw | None]:
    """For each reported box, the draw it is; None when no draw has its box.

    `get_image_info` and the clip device see the page's pictures in the same order,
    but either can see one the other does not, so they are paired by full box: each
    reported box takes the first draw not yet taken with the same box. Pictures placed
    again at one box pair in draw order.
    """
    free = list(draws)
    paired: list[_Draw | None] = []
    for box in boxes:
        draw = next((d for d in free if _same_box(d.full, box)), None)
        if draw is not None:
            free.remove(draw)
        paired.append(draw)
    return paired


def find_placements(
    page: PDFPage, infos: Sequence[Mapping[str, Any]] | None = None
) -> list[Placement]:
    """The page's picture draws in draw order, each with the box the page leaves visible.

    `infos` is `page.get_image_info(xrefs=True, hashes=True)`, read here when not given;
    the caller passes its own so digests are computed once. Each is paired with the clip
    device's draw of the same full box (`_paired`); one without a draw falls back
    to its reported box, logged once for the page with how many. A rotated page falls
    back whole (its device boxes are in another space), and so does a rotated, mirrored
    or skewed placement.
    """
    if infos is None:
        infos = page.get_image_info(xrefs=True, hashes=True)
    if not infos:
        return []
    boxes = [_box(info["bbox"]) for info in infos]
    paired: list[_Draw | None] = [None] * len(infos)
    if not page.rotation:
        paired = _paired(boxes, _draws(page))
        missing = sum(pair is None for pair in paired)
        if missing:
            logger.warning(
                "Page %d: %d picture box(es) do not match a picture draw; they are described as stored",
                (page.number or 0) + 1,
                missing,
            )
    found: list[Placement] = []
    for info, box, pair in zip(infos, boxes, paired, strict=True):
        transform = tuple(float(v) for v in info["transform"])
        fallback: Fallback | None = (
            "rotated_page" if page.rotation else "unmatched" if pair is None else None
        )
        if fallback is None and not _upright(transform):
            fallback = "rotated_placement"
        found.append(
            Placement(
                number=int(info["number"]),
                xref=int(info.get("xref") or 0),
                digest=bytes(info.get("digest") or b""),
                box=box,
                visible=pair.visible if fallback is None and pair is not None else box,
                transform=(
                    transform[0],
                    transform[1],
                    transform[2],
                    transform[3],
                    transform[4],
                    transform[5],
                ),
                width=int(info["width"]),
                height=int(info["height"]),
                opaque=not info.get("has-mask") and int(info.get("colorspace") or 0) > 0,
                fallback=fallback,
            )
        )
    return found


def picture_zoom(placement: Placement) -> float:
    """The scale that shows `placement` at its own resolution, at least `MIN_DPI`."""
    width = max(placement.box[2] - placement.box[0], 1.0)
    height = max(placement.box[3] - placement.box[1], 1.0)
    return max(placement.width / width, placement.height / height, MIN_DPI / 72)


def overlapping_groups(found: Sequence[Placement]) -> list[list[Placement]]:
    """The placements covering part of one another, in groups of two or more, in draw order.

    Two pictures overlap when their visible boxes share more than the anti-aliasing edge
    strip, one device pixel at the finer of their render scales, both ways: touching
    pictures stay apart, and a picture inside another is the same rule. A placement whose
    visible box is not known (a fallback) or is clipped away takes no part, nor does the
    same picture placed again (a duplicate).
    """
    usable = [p for p in found if p.fallback is None and p.visible is not None]
    parent = list(range(len(usable)))

    def root(i: int) -> int:
        while parent[i] != i:
            i = parent[i]
        return i

    for i, a in enumerate(usable):
        for j in range(i + 1, len(usable)):
            b = usable[j]
            assert a.visible is not None and b.visible is not None
            strip = 1 / max(picture_zoom(a), picture_zoom(b))
            wide = min(a.visible[2], b.visible[2]) - max(a.visible[0], b.visible[0])
            tall = min(a.visible[3], b.visible[3]) - max(a.visible[1], b.visible[1])
            if wide > strip and tall > strip and not _same_placement(a, b):
                parent[root(j)] = root(i)
    groups: dict[int, list[Placement]] = {}
    for i, placement in enumerate(usable):
        groups.setdefault(root(i), []).append(placement)
    return [group for group in groups.values() if len(group) > 1]


def bounded_zoom(box: Box, zoom: float) -> float:
    """`zoom`, unless drawing `box` at it would take more pixels than a page preview may.

    A page's size is the uploader's to choose, so the limits are the preview's:
    `MAX_PIXELS` in all and `MAX_SIDE` on a side.
    """
    width, height = max(box[2] - box[0], 1.0), max(box[3] - box[1], 1.0)
    return min(zoom, math.sqrt(MAX_PIXELS / (width * height)), MAX_SIDE / max(width, height))


def _pixmap(page: PDFPage, box: Box, zoom: float) -> Pixmap:
    import pymupdf

    return page.get_pixmap(clip=pymupdf.Rect(box), matrix=pymupdf.Matrix(zoom, zoom), alpha=False)


def render_region(page: PDFPage, box: Box, zoom: float) -> bytes:
    """`box` of `page` as a PNG at `zoom`, held to `bounded_zoom`."""
    return _pixmap(page, box, bounded_zoom(box, zoom)).tobytes("png")


def _on_white(doc: PDFDocument, xref: int, smask: int) -> bytes:
    """The stored picture with its soft mask applied, flattened on white, as a PNG.

    `extract_image` drops the soft mask, so a line drawing stored as black ink plus a
    mask comes back as a black box. Any colour space but RGB (CMYK, grey) is converted
    first, as only RGB takes the mask here. A picture that carries an alpha of its own
    besides the soft mask (a JPEG 2000 one, opaque everywhere) has it dropped first: a
    mask is applied only to a picture without one. A picture that cannot take its mask
    this way raises, and the caller keeps the stored bytes; so does one whose stored
    picture or mask holds more pixels than a page preview may, before either is
    decoded, since their size is the uploader's to choose.
    """
    import pymupdf

    for ref in (xref, smask):
        width, height = (int(doc.xref_get_key(ref, key)[1]) for key in ("Width", "Height"))
        if width * height > MAX_PIXELS:
            raise ValueError("The picture or its soft mask is too large to flatten")
    pix = pymupdf.Pixmap(doc, xref)
    if pix.alpha:
        pix = pymupdf.Pixmap(pix, 0)
    if pix.colorspace.n != 3:
        pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
    masked = pymupdf.Pixmap(pix, pymupdf.Pixmap(doc, smask))
    rgba = Image.frombytes("RGBA", (masked.width, masked.height), masked.samples)
    flat = Image.new("RGB", rgba.size, "white")
    flat.paste(rgba, mask=rgba.getchannel("A"))
    out = io.BytesIO()
    flat.save(out, "PNG")
    return out.getvalue()


def _rgb(pix: Pixmap) -> Image.Image:
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def body_height(lines: Sequence[Line], ink: Sequence[Box]) -> float | None:
    """The page's body line height (`_figures.body_line_height`), with drawings given as boxes."""
    return body_line_height(lines, [Path(box, 0.0, True) for box in ink])


def under_body_text(box: Box, lines: Sequence[Line], body: float | None) -> bool:
    """Whether a line of body text (of height `body`) lies inside `box`: the page is printed over it."""
    return body is not None and any(
        round(line.size) == body and _contains(box, line.box) for line in lines
    )


def _same_placement(a: Placement, b: Placement) -> bool:
    """The same picture placed again at the same box, showing the same part of it.

    Two draws of one picture under different clips show different parts (a page
    may show the halves of one image side by side), so each is its own.
    """
    same_picture = a.xref == b.xref if a.xref > 0 and b.xref > 0 else a.digest == b.digest
    same_view = (
        a.visible == b.visible
        if a.visible is None or b.visible is None
        else _same_box(a.visible, b.visible)
    )
    return same_picture and _same_box(a.box, b.box) and same_view


class _Page:
    """One page's pictures being decided, with what the page reads lazily."""

    def __init__(
        self,
        doc: PDFDocument,
        page: PDFPage,
        found: Sequence[Placement],
        lines: Sequence[Line] | None,
        ink: Sequence[Box] | None,
        raw_cache: RawCache,
    ) -> None:
        self.doc = doc
        self.page = page
        self.number = (page.number or 0) + 1
        self.found = found
        self._lines = lines
        self._ink = ink
        self._inline: dict[int, Mapping[str, Any]] | None = None
        self.cache = raw_cache

    @property
    def lines(self) -> Sequence[Line]:
        if self._lines is None:
            import pymupdf

            self._lines = [
                Line(box, "".join(span["text"] for span in line["spans"]), box[3] - box[1], number)
                for number, block in enumerate(
                    self.page.get_text(
                        "dict", flags=pymupdf.TEXTFLAGS_TEXT & ~pymupdf.TEXT_PRESERVE_LIGATURES
                    )["blocks"]
                )
                for line in block.get("lines", ())
                for box in (_box(line["bbox"]),)
            ]
        return self._lines

    @property
    def ink(self) -> Sequence[Box]:
        if self._ink is None:
            self._ink = [_box(path["rect"]) for path in self.page.get_drawings()]
        return self._ink

    @cached_property
    def body_height(self) -> float | None:
        return body_height(self.lines, self.ink)

    def background(self, box: Box) -> bool:
        """Body text lies on `box`: the page is printed over the picture."""
        return under_body_text(box, self.lines, self.body_height)

    def raw(self, placement: Placement) -> tuple[bytes, str] | None:
        """The stored bytes, soft mask applied, read once per xref or digest."""
        key: int | bytes = placement.xref if placement.xref > 0 else placement.digest
        if key in self.cache:
            return self.cache[key]
        # Cache refusals too: a broken shared logo is not read (or logged) on every page.
        self.cache[key] = None
        try:
            if placement.xref > 0:
                base = self.doc.extract_image(placement.xref)
            else:
                if self._inline is None:
                    self._inline = {
                        int(block["number"]): block
                        for block in self.page.get_text("dict")["blocks"]
                        if block["type"] == 1
                    }
                base = self._inline.get(placement.number)
        except Exception:
            logger.warning("Skipping an unreadable image on page %d", self.number)
            return None
        if not base or not base.get("image"):
            return None
        ext = str(base.get("ext") or "png")
        self.cache[key] = (bytes(base["image"]), _MIME.get(ext, f"image/{ext}"))
        smask = int(base.get("smask") or 0) if placement.xref > 0 else 0
        if smask:
            try:
                self.cache[key] = (_on_white(self.doc, placement.xref, smask), "image/png")
            except Exception:
                logger.warning(
                    "Page %d: the soft mask of picture %d could not be applied; it is described as stored",
                    self.number,
                    placement.number,
                )
        return self.cache[key]

    def _solo(self, placement: Placement) -> PDFPage:
        """The picture alone on a blank page of this page's size, placed at its box.

        The picture's object is copied as it is stored (its colour space, decode array and
        soft mask with it), so both renders take the same path through the rasteriser and
        differ only where the page draws something over the picture or shows something
        through its transparent parts. Re-encoded bytes would not: a CMYK JPEG's colours
        then shift by a few levels everywhere. An inline picture has no object to copy and
        goes in from its bytes.
        """
        import pymupdf

        mupdf = pymupdf.mupdf
        solo_doc = pymupdf.open()
        solo = solo_doc.new_page(width=self.page.rect.width, height=self.page.rect.height)
        rect = pymupdf.Rect(placement.box)
        if placement.xref > 0:
            copied = mupdf.pdf_graft_object(
                mupdf.pdf_document_from_fz_document(solo_doc.this),
                mupdf.pdf_new_indirect(
                    mupdf.pdf_document_from_fz_document(self.doc.this), placement.xref, 0
                ),
            )
            solo.insert_image(rect, xref=mupdf.pdf_to_num(copied), keep_proportion=False)
        else:
            raw = self.raw(placement)
            assert raw is not None  # Read before any render.
            solo.insert_image(rect, stream=raw[0], keep_proportion=False)
        return solo

    def inside(self, placement: Placement) -> list[Placement]:
        """The other pictures drawn inside `placement`'s visible box: they change what it shows."""
        visible = placement.visible
        assert visible is not None
        return [
            other
            for other in self.found
            if other is not placement
            and other.visible is not None
            and not _same_placement(other, placement)
            and _contains(visible, other.visible)
        ]

    def drawn_over(self, placement: Placement, zoom: float) -> Pixmap | None:
        """The page's render over the visible box when it differs from the picture alone.

        Any differing pixel counts, except in a one-pixel strip along the edge (the clip's
        anti-aliasing) and where another picture overlaps only partly (a neighbour whose
        box is not inside this one, or one this lies inside): a neighbour is not something
        drawn over this picture, and one laid over it whole folds this one into its render.
        The same picture placed again at the same box is neither and masks nothing.
        """
        visible = placement.visible
        assert visible is not None
        rendered = _pixmap(self.page, visible, zoom)
        alone = _pixmap(self._solo(placement), visible, zoom)
        delta = ImageChops.difference(_rgb(rendered), _rgb(alone))
        draw = ImageDraw.Draw(delta)
        draw.rectangle((0, 0, delta.width - 1, delta.height - 1), outline=(0, 0, 0))
        inside = self.inside(placement)
        for other in self.found:
            if (
                other is placement
                or other in inside
                or other.visible is None
                or _same_placement(other, placement)
                or not _meets(visible, other.visible)
            ):
                continue
            x0, y0 = (
                (max(other.visible[0], visible[0]) - visible[0]) * zoom,
                (max(other.visible[1], visible[1]) - visible[1]) * zoom,
            )
            x1, y1 = (
                (min(other.visible[2], visible[2]) - visible[0]) * zoom,
                (min(other.visible[3], visible[3]) - visible[1]) * zoom,
            )
            draw.rectangle(
                (math.floor(x0) - 1, math.floor(y0) - 1, math.ceil(x1) + 1, math.ceil(y1) + 1),
                fill=0,
            )
        return rendered if delta.getbbox() is not None else None

    def met(self, placement: Placement) -> bool:
        """A drawing, a text line or a picture inside it meets the visible box."""
        visible = placement.visible
        assert visible is not None
        return (
            any(_meets(visible, box) for box in self.ink)
            or any(_meets(visible, line.box) for line in self.lines)
            or bool(self.inside(placement))
        )


def decide(
    doc: PDFDocument,
    page: PDFPage,
    found: Sequence[Placement],
    *,
    grouped: Collection[int] = (),
    lines: Sequence[Line] | None = None,
    ink: Sequence[Box] | None = None,
    raw_cache: RawCache | None = None,
) -> list[PictureDecision]:
    """One decision per placement in `found` (from `find_placements`), in draw order.

    `grouped` holds the numbers of placements the caller renders together as one region:
    they come back as `skip` (`grouped`) and are not read or rendered. `lines` are
    the page's text lines and `ink` its drawings' boxes, read from the page
    when not given. `raw_cache` keeps stored bytes by xref or digest across pages, the
    parser's own image cache; a fresh one is used when not given.
    """
    state = _Page(doc, page, found, lines, ink, {} if raw_cache is None else raw_cache)
    decisions: list[PictureDecision] = []
    for index, placement in enumerate(found):
        decisions.append(_decide_one(state, index, placement, decisions, grouped))
    return _fold(decisions)


def _raw_decision(
    state: _Page, placement: Placement, reason: Reason, box: Box, *, background: bool = False
) -> PictureDecision:
    raw = state.raw(placement)
    if raw is None:
        return PictureDecision(placement, "skip", "unreadable", box, background=background)
    return PictureDecision(
        placement, "raw", reason, box, image_bytes=raw[0], mime_type=raw[1], background=background
    )


def _decide_one(
    state: _Page,
    index: int,
    placement: Placement,
    earlier: Sequence[PictureDecision],
    grouped: Collection[int],
) -> PictureDecision:
    visible = placement.visible
    if placement.number in grouped:
        return PictureDecision(placement, "skip", "grouped", visible)
    if placement.fallback == "rotated_page":
        return _raw_decision(state, placement, placement.fallback, placement.box)
    if placement.fallback is not None:
        return _raw_decision(
            state,
            placement,
            placement.fallback,
            placement.box,
            background=state.background(placement.box),
        )
    duplicate = next((d for d in earlier if _same_placement(d.placement, placement)), None)
    if duplicate is not None:
        return PictureDecision(
            placement, "skip", "duplicate", visible, refers_to=duplicate.placement.number
        )
    if visible is None:
        return PictureDecision(placement, "skip", "clipped", None)
    background = state.background(visible)
    if not _contains(_box(state.page.rect), visible):
        return _raw_decision(state, placement, "off_page", visible, background=background)
    if background:
        return _raw_decision(state, placement, "background", visible, background=True)
    hidden_by = next(
        (
            later
            for later in state.found[index + 1 :]
            if later.fallback is None
            and later.opaque
            and later.visible is not None
            and not _same_placement(later, placement)
            and _contains(later.visible, visible)
        ),
        None,
    )
    if hidden_by is not None:
        return PictureDecision(placement, "skip", "hidden", visible, refers_to=hidden_by.number)
    host = next(
        (d for d in earlier if d.decision == "render" and d.box and _contains(d.box, visible)), None
    )
    if host is not None:
        return PictureDecision(
            placement, "skip", "folded", visible, refers_to=host.placement.number
        )
    raw = state.raw(placement)
    if raw is None:
        return PictureDecision(placement, "skip", "unreadable", visible)
    unchanged = PictureDecision(
        placement, "raw", "unchanged", visible, image_bytes=raw[0], mime_type=raw[1]
    )
    try:
        zoom = bounded_zoom(visible, picture_zoom(placement))
        if not _contains(visible, placement.box):
            png = _pixmap(state.page, visible, zoom).tobytes("png")
            return PictureDecision(
                placement, "render", "cropped", visible, image_bytes=png, mime_type="image/png"
            )
        if not state.met(placement):
            return unchanged
        rendered = state.drawn_over(placement, zoom)
        if rendered is None:
            return unchanged
        png = rendered.tobytes("png")
        return PictureDecision(
            placement, "render", "drawn_over", visible, image_bytes=png, mime_type="image/png"
        )
    except Exception:
        logger.warning(
            "Page %d: picture %d could not be rendered; it is described as stored",
            state.number,
            placement.number,
        )
        return replace(unchanged, reason="render_failed")


def _fold(decisions: Sequence[PictureDecision]) -> list[PictureDecision]:
    """Fold each picture into the last later render whose box holds it, then follow folds to their end.

    A transparent picture laid over another shows it through: its render holds both, so
    the one underneath is described there. Only a later placement that actually ended
    `render` takes it; otherwise the picture keeps its own decision. A picture folded
    into a render that is itself folded later points at the render that is described.
    """
    final = list(decisions)
    for i in range(len(final) - 1, -1, -1):
        own = final[i]
        if own.decision == "skip" or own.box is None:
            continue
        host = next(
            (
                d
                for d in final[i + 1 :]
                if d.decision == "render" and d.box and _contains(d.box, own.box)
            ),
            None,
        )
        if host is not None:
            final[i] = PictureDecision(
                own.placement,
                "skip",
                "folded",
                own.box,
                refers_to=host.placement.number,
                background=own.background,
            )
    by_number = {d.placement.number: d for d in final}
    for i, own in enumerate(final):
        target = own
        while target.reason == "folded" and target.refers_to is not None:
            target = by_number[target.refers_to]
        if target is not own and target.placement.number != own.refers_to:
            final[i] = replace(own, refers_to=target.placement.number)
    return final
