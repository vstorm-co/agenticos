"""Drawn figures and picture groups on a page LiteParse read.

LiteParse reports a page's vector paths (`vector_graphics`), its text items with the
layout blocks that hold them, its tables and its raster pictures, all in the
viewport's top-left space. This module hands them to the drawn-figure rule
(`_figures.figures`) and finds the pictures covering part of one another, the way
the PyMuPDF parser does, and says what each region does to the page text:

- `page_regions`: the regions of one page to describe as one picture each, a drawn
  figure or a picture group, with the text items that are a figure's labels.
- `markdown_with_regions` / `text_layout`: a token where each region sits, before
  the first layout block below its top in its column, and the labels out of the text.
- `render_zoom` / `crop`: one screenshot of the page bounded like a page preview,
  cut to each region.

A label leaves the text by layout block: a block made only of a rendered figure's
labels goes, and only when its paragraph (or each of its text lines) holds exactly
its items' words; a block that is partly labels keeps all its text. A markdown rule
LiteParse read from a figure's line goes too. Nothing else is ever cut.

Limits: LiteParse reports no clip paths, soft masks or hidden pictures, so pictures
are grouped by their reported boxes alone; a page that is not upright has no
regions; and LiteParse reads some flowcharts and framed pages as tables, whose
labels then share a block with page text and stay.
"""

import io
import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from itertools import pairwise
from typing import TYPE_CHECKING

from PIL import Image

from app.services.rag import _figures
from app.services.rag._figures import Box
from app.services.rag._liteparse_pictures import block_items, item_lines
from app.services.rag._picture_regions import MIN_DPI, PRINT_TOLERANCE
from app.services.rag._text_layer import PAGE_WORK
from app.services.rag.page_render import MAX_PIXELS, MAX_SIDE

if TYPE_CHECKING:
    from liteparse.types import (
        ExtractedImage,
        LayoutBlock,
        LayoutCell,
        ParsedPage,
        VectorGraphics,
        VectorShape,
    )

_NO_INK = "ffffffff"
"""White paint, ARGB: the page's own colour, it leaves no ink."""

_PARAGRAPH = "\n\n"


@dataclass(frozen=True, slots=True)
class Region:
    """A part of a page described as one picture: a drawn figure or a picture group.

    `labels` are the indexes in `page.text_items` of a figure's labels; `members` the
    indexes, in the pictures handed in, of the pictures the group renders together.
    """

    box: Box
    zoom: float
    labels: frozenset[int]
    members: tuple[int, ...] = ()


def _image_box(image: ExtractedImage) -> Box:
    b = image.bbox
    return (b.x, b.y, b.x + b.width, b.y + b.height)


def _block_box(block: LayoutBlock | LayoutCell) -> Box | None:
    b = block.bbox
    return None if b is None else (b.x, b.y, b.x + b.width, b.y + b.height)


_RULE = 1.0
"""Points of ruling a cell's box may reach past the shading drawn inside it.

LiteParse measures a ruled cell over its ruling, and a shaded cell's fill sits inside
that ruling: within the width of a rule, which counts as at least a point wide.
"""


def _grow(box: Box, d: float) -> Box:
    return (box[0] - d, box[1] - d, box[2] + d, box[3] + d)


def _area(box: Box) -> float:
    return max(box[2] - box[0], 0.0) * max(box[3] - box[1], 0.0)


def _overlap(a: Box, b: Box) -> tuple[float, float]:
    return min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])


def _union(boxes: Sequence[Box]) -> Box:
    return (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )


def _inside(inner: Box, outer: Box) -> bool:
    t = PRINT_TOLERANCE
    return (
        inner[0] >= outer[0] - t
        and inner[1] >= outer[1] - t
        and inner[2] <= outer[2] + t
        and inner[3] <= outer[3] + t
    )


def _covered(
    edge: float, low: float, high: float, along: Sequence[tuple[float, float, float]], t: float
) -> bool:
    """Whether one of `along` (position, start, end) runs on `edge` from `low` to `high`."""
    return any(
        abs(at - edge) <= t and start <= low + t and end >= high - t for at, start, end in along
    )


def _path(shape: VectorShape, graphics: VectorGraphics) -> _figures.Path | None:
    """A LiteParse shape as the drawn-figure rule reads it; None when it leaves no ink.

    The shape's box is its ink box. Its stroke width is the widest of the stroked
    segments of its colour inside it. LiteParse reports straight segments only along
    the axes, so a shape is box-like when it has no curve and is either one segment
    thin (no thicker than two strokes) or a rectangle whose four edges are such
    segments: a diagonal, a diamond or an arrowhead has no segment along its edges.

    A curved shape is box-like when it is a rounded rectangle, as a web page draws a
    code chip or a callout: its four edges are straight segments that stop short of
    each corner by the corner's radius, less than half its shorter side (as
    PyMuPDF's `_corner_arc`). A circle's or a pill's sides have no straight part.
    """
    colour = (shape.fill_color or "").lower()
    if not shape.stroke and (not shape.fill or colour == _NO_INK or colour.startswith("00")):
        return None
    x, y, w, h = shape.bbox
    box = (x, y, x + w, y + h)
    grown = (box[0] - 1, box[1] - 1, box[2] + 1, box[3] + 1)
    width = (
        max(
            (
                line.stroke_width or 0.0
                for line in graphics.lines
                if line.stroke
                and line.stroke_color == shape.stroke_color
                and _inside(
                    (
                        min(line.x1, line.x2),
                        min(line.y1, line.y2),
                        max(line.x1, line.x2),
                        max(line.y1, line.y2),
                    ),
                    grown,
                )
            ),
            default=0.0,
        )
        if shape.stroke
        else 0.0
    )
    stroke = max(width, 1.0)
    t = stroke + PRINT_TOLERANCE
    if shape.has_curve:
        corner = min(w, h) / 2 - t
        boxlike = corner > 0 and _edged(box, graphics, corner, t)
    else:
        boxlike = min(w, h) <= 2 * stroke + PRINT_TOLERANCE or _edged(box, graphics, t, t)
    return _figures.Path(box, width, boxlike)


def _edged(box: Box, graphics: VectorGraphics, inset: float, t: float) -> bool:
    """Whether each edge of `box` is a straight segment from `inset` of one end to the other.

    A segment's geometry lies up to one stroke (`t`) inside the ink box.
    """
    flat = [
        ((ln.y1 + ln.y2) / 2, min(ln.x1, ln.x2), max(ln.x1, ln.x2))
        for ln in graphics.lines
        if abs(ln.y1 - ln.y2) <= PRINT_TOLERANCE
    ]
    upright = [
        ((ln.x1 + ln.x2) / 2, min(ln.y1, ln.y2), max(ln.y1, ln.y2))
        for ln in graphics.lines
        if abs(ln.x1 - ln.x2) <= PRINT_TOLERANCE
    ]
    return all(
        _covered(edge, box[0] + inset, box[2] - inset, flat, t) for edge in (box[1], box[3])
    ) and all(
        _covered(edge, box[1] + inset, box[3] - inset, upright, t) for edge in (box[0], box[2])
    )


def _picture_zoom(image: ExtractedImage) -> float:
    """The scale that shows a picture at its own resolution, at least `MIN_DPI`."""
    box = _image_box(image)
    return max(
        image.width / max(box[2] - box[0], 1.0),
        image.height / max(box[3] - box[1], 1.0),
        MIN_DPI / 72,
    )


def _under_body_text(box: Box, lines: Sequence[_figures.Line], body: float | None) -> bool:
    """Whether a line of body text (of height `body`) lies inside `box`: the page is printed over it."""
    return body is not None and any(
        round(line.size) == body and _inside(line.box, box) for line in lines
    )


def _table(
    block: LayoutBlock, paths: Sequence[_figures.Path], lines: Sequence[_figures.Line]
) -> _figures.Table | None:
    """A table block as the drawn-figure rule takes it: its extent and its cells.

    LiteParse measures a table, and its cells, by the text read from them, so the
    table's extent is its cells' text grown by the drawings touching it: the ruling
    and the shading around the cells, which are the table's own.

    None for a block with neither, and for a page layout LiteParse read as a grid:
    one whose cell holds a shape that holds a line of text without being the cell or
    its shading (the boxes of a flowchart), which no table cell does, or whose rows no drawn
    edge separates across their text (the two lines of an org chart's box). The
    rows are compared column by column, and a column whose cell in one of the two
    rows holds no text is skipped: that is a cell merged across them, its text in
    the other row. A
    borderless table draws nothing the rule could take for a figure, so leaving
    it out changes nothing.
    """
    cells = tuple(
        box
        for row in ([block.header] if block.header else []) + (block.rows or [])
        for cell in row
        if (box := _block_box(cell)) is not None
    )
    text = _union(cells) if cells else _block_box(block)
    if text is None:
        return None
    for path in paths:
        b = path.box
        if any(
            _inside(b, cell)
            and not _inside(cell, _grow(b, _RULE))
            and any(_inside(ln.box, b) for ln in lines)
            for cell in cells
        ):
            return None
    rows = [
        [(b, bool(cell.text.strip())) for cell in row if (b := _block_box(cell)) is not None]
        for row in ([block.header] if block.header else []) + (block.rows or [])
    ]
    rows = [row for row in rows if row]
    edges = _horizontal_edges(paths)
    for upper, lower in pairwise(rows):
        a, b = max(c[3] for c, _ in upper), min(c[1] for c, _ in lower)
        for cell, written in lower:
            above = [c for c, full in upper if full and min(c[2], cell[2]) > max(c[0], cell[0])]
            if not written or not above:
                # One row of a merged cell: its text sits in the other.
                continue
            pair = [*above, cell]
            held = [ln.box for ln in lines if any(_inside(_middle(ln.box), c) for c in pair)]
            span = _union(held or pair)
            if not _ruled(edges, min(a, b), max(a, b), span[0], span[2]):
                return None
    return _figures.Table(_union([text, *_figures.touching(paths, [text])]), cells)


def _horizontal_edges(paths: Sequence[_figures.Path]) -> list[tuple[float, float, float]]:
    """The horizontal edges the page draws, as (height, left, right): rules and rectangle sides."""
    edges: list[tuple[float, float, float]] = []
    for path in paths:
        x0, y0, x1, y1 = path.box
        if not path.boxlike:
            continue
        if y1 - y0 <= 2 * max(path.width, 1.0) + PRINT_TOLERANCE:
            edges.append(((y0 + y1) / 2, x0, x1))
        else:
            edges += [(y0, x0, x1), (y1, x0, x1)]
    return edges


def _ruled(
    edges: Sequence[tuple[float, float, float]],
    top: float,
    bottom: float,
    left: float,
    right: float,
) -> bool:
    """Whether drawn edges between `top` and `bottom` run across the whole of `left` to `right`.

    Ruling, or the side of a shaded row, separates two rows of a table; a page
    layout LiteParse read as a grid (two lines of a label in one box) has none.
    """
    reach = 1.0 + PRINT_TOLERANCE
    covered = left
    near = [e for e in edges if top - reach <= e[0] <= bottom + reach]
    for _, start, end in sorted(near, key=lambda e: e[1]):
        if start > covered + reach:
            break
        covered = max(covered, end)
    return covered >= right - reach


def _text_blocks(page: ParsedPage) -> dict[int, int]:
    """The text block of each item, by item index: its layout block, or its table cell.

    A table's cells are text blocks of their own (a flowchart LiteParse read as a
    table puts each box's label in a cell); an item a cell does not declare is the
    cell's whose box holds its centre.
    """
    blocks = page.blocks or []
    found: dict[int, int] = {}
    number = len(blocks)
    for k, block in enumerate(blocks):
        if block.kind != "table":
            found.update(dict.fromkeys(block.text_item_indices, k))
            continue
        for row in ([block.header] if block.header else []) + (block.rows or []):
            for cell in row:
                box = _block_box(cell)
                held = list(cell.text_item_indices) or [
                    i
                    for i, item in enumerate(page.text_items)
                    if box is not None
                    and _inside(
                        _middle((item.x, item.y, item.x + item.width, item.y + item.height)), box
                    )
                ]
                found.update(dict.fromkeys(held, number))
                number += 1
    return found


def _middle(b: Box) -> Box:
    """The point at the centre of `b`, as a box."""
    x, y = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    return (x, y, x, y)


def _upright(page: ParsedPage) -> bool:
    """Whether the page reads upright: its text in its frame, most of it unrotated.

    A turned page reports items past the frame its size describes (as
    `_running_text.liteparse_page` tests); a page whose text mostly runs sideways is
    turned as a whole. One slanted caption or stamp does not turn a page.
    """
    if any(item.y + item.height > page.height + 1 for item in page.text_items):
        return False
    turned = sum(len(item.text.strip()) for item in page.text_items if item.rotation)
    return 2 * turned <= sum(len(item.text.strip()) for item in page.text_items)


class _Sets:
    def __init__(self) -> None:
        self._parent: dict[tuple[str, int], tuple[str, int]] = {}

    def find(self, key: tuple[str, int]) -> tuple[str, int]:
        while self._parent.setdefault(key, key) != key:
            key = self._parent[key]
        return key

    def join(self, a: tuple[str, int], b: tuple[str, int]) -> None:
        self._parent[self.find(a)] = self.find(b)

    def __contains__(self, key: tuple[str, int]) -> bool:
        return key in self._parent


def _same_placement(a: ExtractedImage, b: ExtractedImage) -> bool:
    """The same picture placed again at the same box."""
    first_a, first_b = a.duplicate_of or a.id, b.duplicate_of or b.id
    ba, bb = _image_box(a), _image_box(b)
    return first_a == first_b and all(
        abs(u - v) <= PRINT_TOLERANCE for u, v in zip(ba, bb, strict=True)
    )


def page_regions(
    page: ParsedPage,
    images: Sequence[ExtractedImage],
    *,
    min_area_percent: float,
    max_area_percent: float,
) -> list[Region]:
    """The page's drawn figures and picture groups, each rendered as one picture.

    Pictures whose boxes share more than one device pixel at the finer of their
    render scales are one group, with the drawn figures overlapping one of them that
    body text does not lie on, and the drawings whose ink touches one of them. A
    group (of one picture and a figure, or more) is a region unless body text lies
    inside its union or the union is outside `min_area_percent` to `max_area_percent` of the page; then its
    pictures stay pictures of their own. A figure in no group is a region when its
    render is at least `min_area_percent` and at most `max_area_percent` of the page,
    so its labels never leave with a picture the processor would drop.

    Each shape is held against every line of the page to read its stroke and edges,
    so a page whose shapes and lines would cost more than `PAGE_WORK` comparisons -
    a file of thousands of each - has no regions: its pictures stay pictures.
    """
    graphics = page.vector_graphics
    if graphics is None or not _upright(page):
        return []
    if len(graphics.shapes) * len(graphics.lines) > PAGE_WORK:
        return []
    page_box = (0.0, 0.0, page.width, page.height)
    paths = [p for shape in graphics.shapes if (p := _path(shape, graphics)) is not None]
    block_of = _text_blocks(page)
    texts = [i for i, item in enumerate(page.text_items) if item.text.strip()]
    lines = [
        _figures.Line(
            (item.x, item.y, item.x + item.width, item.y + item.height),
            item.text,
            item.height,
            block_of.get(i, -1 - i),
        )
        for i in texts
        for item in (page.text_items[i],)
    ]
    tables = [
        table
        for block in page.blocks or []
        if block.kind == "table" and (table := _table(block, paths, lines)) is not None
    ]
    body = _figures.body_line_height(lines, paths)
    boxes = [_image_box(image) for image in images]
    rasters = [b for b in boxes if not _under_body_text(b, lines, body)]
    figures = _figures.figures(page_box, paths, lines, tables, rasters) if paths else []
    label_lines = {k for figure in figures for k in figure.labels}
    prose = [line for k, line in enumerate(lines) if k not in label_lines]

    sets = _Sets()
    for i, a in enumerate(images):
        for j in range(i + 1, len(images)):
            strip = 1 / max(_picture_zoom(a), _picture_zoom(images[j]))
            wide, tall = _overlap(boxes[i], boxes[j])
            if wide > strip and tall > strip and not _same_placement(a, images[j]):
                sets.join(("p", j), ("p", i))
    free = [i for i, b in enumerate(boxes) if not _under_body_text(b, prose, body)]
    for k, figure in enumerate(figures):
        for i in free:
            wide, tall = _overlap(figure.box, boxes[i])
            if wide > 0 and tall > 0:
                sets.join(("f", k), ("p", i))
    groups: dict[tuple[str, int], tuple[list[int], list[int]]] = {}
    for i in range(len(images)):
        if ("p", i) in sets:
            groups.setdefault(sets.find(("p", i)), ([], []))[0].append(i)
    for k in range(len(figures)):
        if ("f", k) in sets:
            groups.setdefault(sets.find(("f", k)), ([], []))[1].append(k)

    page_area = page.width * page.height
    regions: list[Region] = []
    joined: set[int] = set()
    for members, overlapping in groups.values():
        held = [boxes[i] for i in members]
        union = _union(
            [*held, *(figures[k].render for k in overlapping), *_figures.touching(paths, held)]
        )
        if _under_body_text(union, prose, body) or not (
            page_area * min_area_percent / 100 <= _area(union) <= page_area * max_area_percent / 100
        ):
            continue
        joined.update(overlapping)
        regions.append(
            Region(
                union,
                max(_picture_zoom(images[i]) for i in members),
                frozenset(texts[n] for k in overlapping for n in figures[k].labels),
                tuple(members),
            )
        )
    for k, figure in enumerate(figures):
        if k not in joined and (
            page_area * min_area_percent / 100
            <= _area(figure.render)
            <= page_area * max_area_percent / 100
        ):
            regions.append(
                Region(figure.render, MIN_DPI / 72, frozenset(texts[n] for n in figure.labels))
            )
    return regions


def render_zoom(page: ParsedPage, regions: Sequence[Region]) -> float:
    """The scale to screenshot `page` at: its finest region's, bounded like a page preview.

    The whole page is drawn, so the bound (`MAX_PIXELS` in all, `MAX_SIDE` on a side)
    is the page's, and every region cut from it is within it.
    """
    width, height = max(page.width, 1.0), max(page.height, 1.0)
    return min(
        max(region.zoom for region in regions),
        math.sqrt(MAX_PIXELS / (width * height)),
        MAX_SIDE / max(width, height),
    )


def crop(screenshot: bytes, page: ParsedPage, box: Box) -> bytes:
    """`box` of a page screenshot (a PNG of the whole page) as a PNG of its own."""
    with Image.open(io.BytesIO(screenshot)) as shot:
        sx, sy = shot.width / page.width, shot.height / page.height
        pixels = (
            max(math.floor(box[0] * sx), 0),
            max(math.floor(box[1] * sy), 0),
            min(math.ceil(box[2] * sx), shot.width),
            min(math.ceil(box[3] * sy), shot.height),
        )
        out = io.BytesIO()
        shot.crop(pixels).convert("RGB").save(out, "PNG")
    return out.getvalue()


def _plain(text: str) -> str:
    """`text`'s letters and digits only, so markup and spacing never decide a match."""
    return "".join(char for char in text if char.isalnum())


def _label_blocks(page: ParsedPage, labels: frozenset[int]) -> dict[int, list[int]]:
    """The blocks made only of labels, with their items: they leave the text with their figure.

    A table declares no items, so the items its box holds are its own
    (`_liteparse_pictures.block_items`); a flowchart LiteParse read as a table goes
    when every item in it is a label.
    """
    found: dict[int, list[int]] = {}
    for k, block in enumerate(page.blocks or []):
        if block.kind in ("figure", "rule"):
            continue
        items = block_items(page, block)
        if any(i in labels for i in items) and all(
            i in labels or not page.text_items[i].text.strip() for i in items
        ):
            found[k] = items
    return found


def _slot(page: ParsedPage, box: Box, gone: set[int]) -> tuple[str, int] | None:
    """Where a region at `box` reads among the page's blocks: before or after which one.

    Among the text blocks sharing its column: before the one starting nearest below
    its top; with none, after the one starting last above it. None when its column
    holds no text.
    """
    column: list[tuple[int, Box]] = []
    for k, block in enumerate(page.blocks or []):
        b = _block_box(block)
        if (
            k not in gone
            and block.kind not in ("figure", "rule")
            and b is not None
            and b[0] < box[2]
            and b[2] > box[0]
        ):
            column.append((k, b))
    below = [(k, b) for k, b in column if b[1] > box[1]]
    if below:
        return "before", min(below, key=lambda kb: kb[1][1])[0]
    if column:
        return "after", max(column, key=lambda kb: kb[1][1])[0]
    return None


def markdown_with_regions(
    page: ParsedPage, placed: Sequence[tuple[Box, str]], labels: frozenset[int]
) -> ParsedPage:
    """`page` with each region's token in its markdown and the label blocks out of it.

    The markdown is LiteParse's blocks, one paragraph each, and the page returned
    keeps them aligned: a label block leaves with its paragraph, and each token is a
    paragraph with a figure block of its own, so the running-text rule
    (`_running_text.markdown_without`) steps over it. A label block whose paragraph
    is not exactly its words stays. On a page whose paragraphs and blocks cannot be
    aligned, the labels stay and the tokens go at its end.
    """
    from liteparse.types import AnnotationRect, LayoutBlock

    blocks = page.blocks or []
    paragraphs = page.markdown.split(_PARAGRAPH)
    if len(paragraphs) != len(blocks):
        tail = [token for _, token in placed]
        return replace(
            page,
            markdown=_PARAGRAPH.join([page.markdown, *tail])
            if page.markdown
            else _PARAGRAPH.join(tail),
        )
    texts = [item.text for item in page.text_items]
    gone = {
        k
        for k, items in _label_blocks(page, labels).items()
        if _plain(paragraphs[k]) == _plain("".join(texts[i] for i in items))
    }
    # A rule LiteParse read from a figure's line (a wire, an axis) is the figure's ink.
    gone |= {
        k
        for k, block in enumerate(blocks)
        if block.kind == "rule"
        and (b := _block_box(block)) is not None
        and any(_inside(b, box) for box, _ in placed)
    }
    before: dict[int, list[tuple[Box, str]]] = {}
    for box, token in placed:
        slot = _slot(page, box, gone)
        at = len(blocks) if slot is None else slot[1] + (slot[0] == "after")
        before.setdefault(at, []).append((box, token))
    out_paragraphs: list[str] = []
    out_blocks: list[LayoutBlock] = []
    for k in range(len(blocks) + 1):
        for box, token in before.get(k, []):
            out_paragraphs.append(token)
            out_blocks.append(
                LayoutBlock(
                    kind="figure",
                    bbox=AnnotationRect(box[0], box[1], box[2] - box[0], box[3] - box[1]),
                )
            )
        if k < len(blocks) and k not in gone:
            out_paragraphs.append(paragraphs[k])
            out_blocks.append(blocks[k])
    return replace(page, markdown=_PARAGRAPH.join(out_paragraphs), blocks=out_blocks)


def text_layout(
    page: ParsedPage, placed: Sequence[tuple[Box, str]], labels: frozenset[int]
) -> tuple[dict[int | None, list[str]], set[int]]:
    """Where each region's token goes in `page.text`, and the label lines that leave it.

    Returns the tokens by the line they follow (-1 before the first, None after the
    last) and the lines to leave out, for `_liteparse_pictures.text_with_tokens`. A
    token goes before the first line of the block it reads before (after the last of
    the block it follows), moved down to the first boundary no block runs across. A
    line leaves when every item on it belongs to a label block and the line holds
    exactly their words. A page whose items cannot be found in its text keeps its
    lines and takes the tokens at its end.
    """
    after: dict[int | None, list[str]] = {}
    item_line = item_lines(page)
    if item_line is None:
        after[None] = [token for _, token in placed]
        return after, set()
    blocks = page.blocks or []
    spans: list[tuple[int, int] | None] = []
    for block in blocks:
        found = (
            []
            if block.kind == "figure"
            else [item_line[i] for i in block_items(page, block) if i in item_line]
        )
        spans.append((min(found), max(found)) if found else None)
    last_line = page.text.count("\n")

    def crossed(boundary: int) -> bool:
        return any(span is not None and span[0] <= boundary < span[1] for span in spans)

    label_blocks = _label_blocks(page, labels)
    leaving = {i for items in label_blocks.values() for i in items}
    on_line: dict[int, list[int]] = {}
    for i, number in item_line.items():
        on_line.setdefault(number, []).append(i)
    text_lines = page.text.split("\n")
    gone = {
        number
        for number, items in on_line.items()
        if all(i in leaving for i in items)
        and _plain(text_lines[number])
        == _plain(
            "".join(
                page.text_items[i].text for i in sorted(items, key=lambda i: page.text_items[i].x)
            )
        )
    }
    removed = {
        k
        for k, items in label_blocks.items()
        if all(item_line[i] in gone for i in items if i in item_line)
    }
    for box, token in placed:
        slot = _slot(page, box, removed)
        span = None if slot is None else spans[slot[1]]
        if slot is None or span is None:
            after.setdefault(None, []).append(token)
            continue
        anchor = span[0] - 1 if slot[0] == "before" else span[1]
        while anchor < last_line and crossed(anchor):
            anchor += 1
        after.setdefault(anchor, []).append(token)
    return after, gone
