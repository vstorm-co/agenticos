"""What `PyMuPDFParser` reads off one page besides its text.

Tables and their cells, the drawings that are figures and the text behind them,
highlights, bullets and links, the pictures a page shows and the records kept for
them. The parser in `documents` puts these together into the page it indexes.
"""

import bisect
import itertools
import math
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple, cast

from app.services.rag import (
    _figures,
    _picture_regions,
    _structure,
    _text_layer,
)
from app.services.rag._blocks import strip_control_characters
from app.services.rag._geometry import (
    Box,
    Point,
    as_box,
    grown,
    holds_centre,
    inside,
    overlaps,
)
from app.services.rag._links import safe_url
from app.services.rag.models import (
    DESCRIPTION_MAX_CHARS,
    DocumentImage,
    DocumentPage,
    PictureFate,
    PictureRecord,
    SkippedPicture,
)

if TYPE_CHECKING:
    from pymupdf import Document as PDFDocument
    from pymupdf import Page as PDFPage
    from pymupdf.table import Table as PDFTable


_SAME_BASELINE = 1.0
"""How far apart, in points, two lines' baselines may be and still be one line of a cell."""

_CellLine = tuple[float, float, float, str]
"""A cell's share of one text line: the line's top and left, its baseline and the text."""


def sits_above(table: Box, block: Box) -> bool:
    """Whether a block overlaps a table's box while its centre is above the table's."""
    return overlaps(table, block) and block[1] + block[3] < table[1] + table[3]


def _cell_line_text(text: str) -> str:
    """One line of a cell, safe inside a markdown row.

    A backslash right before a `|` would otherwise escape the escape and leave the
    pipe a delimiter, so those backslashes are doubled first.
    """
    collapsed = " ".join(strip_control_characters(text).split())
    return re.sub(r"(\\*)\|", lambda found: found.group(1) * 2 + "\\|", collapsed)


def _cell_text(lines: list[_CellLine]) -> str:
    """A cell's text: a space between lines on one baseline, `<br>` between baselines."""
    groups: list[list[_CellLine]] = []
    for line in sorted(lines, key=lambda item: (item[0], item[1])):
        if groups and abs(line[2] - groups[-1][0][2]) <= _SAME_BASELINE:
            groups[-1].append(line)
        else:
            groups.append([line])
    return "<br>".join(
        " ".join(_cell_line_text(line[3]) for line in sorted(group, key=lambda item: item[1]))
        for group in groups
    )


class CellIndex:
    """Finds the cell holding a point without scanning the whole table.

    Rows are kept as vertical bands sorted by their top, with the lowest bottom
    reached so far beside each, so a point's candidate rows are found by bisection
    and only those rows' cells are compared.
    """

    def __init__(self, cells: list[list[Box | None]]) -> None:
        self._cells = cells
        bands = sorted(
            (min(cell[1] for cell in present), max(cell[3] for cell in present), index)
            for index, row in enumerate(cells)
            if (present := [cell for cell in row if cell is not None])
        )
        self._bands = bands
        self._tops = [band[0] for band in bands]
        self._reach: list[float] = []
        for _, bottom, _ in bands:
            self._reach.append(max(bottom, self._reach[-1]) if self._reach else bottom)

    def at(self, x: float, y: float) -> tuple[int, int] | None:
        """The (row, column) of the cell holding the point, if any."""
        position = bisect.bisect_right(self._tops, y) - 1
        while position >= 0 and self._reach[position] >= y:
            _, bottom, row_index = self._bands[position]
            if y <= bottom:
                for column_index, cell in enumerate(self._cells[row_index]):
                    if cell is not None and cell[0] <= x <= cell[2] and cell[1] <= y <= cell[3]:
                        return row_index, column_index
            position -= 1
        return None


def table_cells(table: PDFTable) -> list[list[Box | None]]:
    return [list(row.cells) for row in table.rows]


BlockLine = tuple[float, list[tuple[float, float, str]]]
"""A raw text line of a block: its top, and each character's centre and text."""


def text_flags(base: int) -> int:
    """`base` with ligatures expanded: a page's `ﬂoor` reads as `floor`, as it is searched for."""
    import pymupdf

    return base & ~pymupdf.TEXT_PRESERVE_LIGATURES


def block_lines(page: PDFPage, block: Box) -> list[BlockLine]:
    """The raw lines of a text block, keeping the characters whose centre is in the block.

    PyMuPDF can group a caption or a paragraph with the cell text beside it into
    one block, even across several tables.
    """
    import pymupdf

    lines: list[BlockLine] = []
    flags = text_flags(pymupdf.TEXTFLAGS_RAWDICT)
    for raw in page.get_text("rawdict", clip=block, flags=flags)["blocks"]:
        if raw["type"] != 0:
            continue
        for line in raw["lines"]:
            chars: list[tuple[float, float, str]] = []
            for span in line["spans"]:
                for char in span["chars"]:
                    x0, y0, x1, y1 = char["bbox"]
                    if holds_centre(block, (x0, y0, x1, y1)):
                        text = _text_layer.symbol_char(span["font"], char["c"])
                        chars.append(((x0 + x1) / 2, (y0 + y1) / 2, text))
            lines.append((line["bbox"][1], chars))
    return lines


def outside_cells(lines: list[BlockLine], indexes: list[CellIndex]) -> list[tuple[float, str]]:
    """The lines of a text block that lie outside every cell of the given tables, with their tops.

    The tables keep the characters in their cells; these are the rest.
    """
    found: list[tuple[float, str]] = []
    for top, chars in lines:
        text = " ".join(
            "".join(
                char for x, y, char in chars if all(index.at(x, y) is None for index in indexes)
            ).split()
        )
        if text:
            found.append((top, text))
    return found


def _table_rows(page: PDFPage, table: PDFTable) -> list[list[str]]:
    """A table's cell text, row by row, every row as wide as the table.

    The page's characters are read once for the whole table and each goes to the
    cell its centre is in. Cutting the page at a cell's edge instead would split a
    character that overhangs it and misread a value too wide for its cell. A
    merged cell's covered positions come back empty.
    """
    import pymupdf

    cells = table_cells(table)
    index = CellIndex(cells)
    width = max((len(row) for row in cells), default=0)
    found: dict[tuple[int, int], list[_CellLine]] = {}
    flags = text_flags(pymupdf.TEXTFLAGS_RAWDICT)
    for block in page.get_text("rawdict", clip=table.bbox, flags=flags)["blocks"]:
        if block["type"] != 0:
            continue
        for line in block["lines"]:
            chars_by_cell: dict[tuple[int, int], tuple[float, list[str]]] = {}
            for span in line["spans"]:
                for char in span["chars"]:
                    x0, y0, x1, y1 = char["bbox"]
                    cell = index.at((x0 + x1) / 2, (y0 + y1) / 2)
                    if cell is not None:
                        baseline, chars = chars_by_cell.setdefault(cell, (char["origin"][1], []))
                        chars.append(_text_layer.symbol_char(span["font"], char["c"]))
            for cell, (baseline, chars) in chars_by_cell.items():
                text = "".join(chars)
                if text.strip():
                    found.setdefault(cell, []).append(
                        (line["bbox"][1], line["bbox"][0], baseline, text)
                    )
    return [[_cell_text(found.get((r, c), [])) for c in range(width)] for r in range(len(cells))]


def render_table(page: PDFPage, table: PDFTable) -> str:
    """A table as markdown, its first row as the header; `""` when no cell holds text."""
    rows = _table_rows(page, table)
    if not any(cell for row in rows for cell in row):
        return ""
    lines = ["| " + " | ".join(rows[0]) + " |", "| " + " | ".join(["---"] * len(rows[0])) + " |"]
    lines += ["| " + " | ".join(row) + " |" for row in rows[1:]]
    return "\n".join(lines)


def _displayed(
    box: tuple[float, float, float, float], size: tuple[float, float], rotation: int
) -> tuple[tuple[float, float, float, float], tuple[float, float]]:
    """A box and its page measured before a /Rotate, as the page is displayed after it.

    A preview draws the page as it is displayed, so a picture's frame has to be
    in that space too. Turns are clockwise, about a top-left origin.
    """
    width, height = size
    x0, y0, x1, y1 = box
    match rotation % 360:
        case 90:
            return (height - y1, x0, height - y0, x1), (height, width)
        case 180:
            return (width - x1, height - y1, width - x0, height - y0), (width, height)
        case 270:
            return (y0, width - x1, y1, width - x0), (height, width)
        case _:
            return box, size


def scan_record(page: DocumentPage) -> PictureRecord:
    """A scan the index will read: the whole page, as it is displayed."""
    size = page.page_size
    if size is not None and page.rotation % 180 == 90:
        size = size[1], size[0]
    return PictureRecord(
        page_num=page.page_num,
        fate=PictureFate.PENDING,
        bbox=None if size is None else (0.0, 0.0, size[0], size[1]),
        page_size=size,
        scan=True,
    )


def picture_record(page: DocumentPage, image: DocumentImage, fate: PictureFate) -> PictureRecord:
    box, size = image.bbox, page.page_size
    if box is not None and size is not None:
        box, size = _displayed(box, size, page.rotation)
    return PictureRecord(
        page_num=page.page_num,
        fate=fate,
        bbox=box,
        page_size=size,
        description=image.description[:DESCRIPTION_MAX_CHARS]
        if fate is PictureFate.DESCRIBED
        else "",
    )


def skipped_record(
    page: DocumentPage, skipped: SkippedPicture, numbers: Mapping[str, int]
) -> PictureRecord:
    """A picture not described on its own; `numbers` places the pictures listed before it."""
    box, size = skipped.bbox, page.page_size
    if box is not None and size is not None:
        box, size = _displayed(box, size, page.rotation)
    return PictureRecord(
        page_num=page.page_num,
        fate=PictureFate.SKIPPED,
        bbox=box,
        page_size=size,
        reason=skipped.reason,
        refers_to=None if skipped.refers_to is None else numbers.get(skipped.refers_to),
    )


Drawing = dict[str, Any]
"""One path as `Page.get_drawings` returns it; PyMuPDF types these dicts as untyped."""


def visible_paths(drawings: list[Drawing]) -> list[Drawing]:
    """The paths of a page without the fills painted over the same colour.

    A fill-only path lying inside an earlier kept fill-only path of the same colour
    and opacity shows nothing, so it is left out. Strokes and fills with a stroke are
    always kept.

    Each fill is held against the earlier fills of its colour; once that has taken
    `PAGE_WORK` comparisons, the page's remaining paths are kept as drawn.
    """
    painted: dict[tuple[object, object], list[Box]] = {}
    visible: list[Drawing] = []
    work = 0
    for path in drawings:
        if path["type"] == "f" and work <= _text_layer.PAGE_WORK:
            box = as_box(path["rect"])
            earlier = painted.setdefault((path["fill"], path.get("fill_opacity")), [])
            work += len(earlier)
            if any(inside(box, other) for other in earlier):
                continue
            earlier.append(box)
        visible.append(path)
    return visible


def unrotated_size(page: PDFPage) -> tuple[float, float]:
    """The page's width and height in points, as drawn before its /Rotate is applied."""
    rect = page.rect * page.derotation_matrix
    return float(rect.width), float(rect.height)


def clipped_box(page: PDFPage, box: tuple[float, ...]) -> tuple[float, float, float, float]:
    """A placement's box limited to the unrotated page, so a bleed does not inflate its area."""
    width, height = unrotated_size(page)
    x0, y0, x1, y1 = box
    return max(x0, 0.0), max(y0, 0.0), min(x1, width), min(y1, height)


_PAGE_COLOUR = (1.0, 1.0, 1.0)
"""The colour PyMuPDF reports for white paint, the page's own: it leaves no ink."""

MAX_PLACEMENTS = 1_000
"""Pictures one page may draw before its pictures are skipped.

A page can draw one embedded picture millions of times from a few kilobytes,
and listing those placements costs memory for each; a real page draws far fewer.
"""


def draws_too_many_pictures(page: PDFPage) -> bool:
    """Whether `page` draws more than `MAX_PLACEMENTS` pictures, stopping at the first past it.

    Counted by running the page through a device that only counts picture draws,
    so nothing is kept per placement, and aborted as soon as the count is over. A
    stencil mask painted with a pattern is drawn as an image-mask clip, and
    `get_image_info` lists it as a picture, so the clip counts as one.
    """
    import pymupdf

    mupdf = pymupdf.mupdf
    cookie = mupdf.FzCookie()

    class _Counter(mupdf.FzDevice2):
        def __init__(self) -> None:
            super().__init__()
            self.use_virtual_fill_image()
            self.use_virtual_fill_image_mask()
            self.use_virtual_clip_image_mask()
            self.count = 0

        def _drawn(self) -> None:
            self.count += 1
            if self.count > MAX_PLACEMENTS:
                cookie.m_internal.abort = 1

        def fill_image(self, *_: object) -> None:
            self._drawn()

        def fill_image_mask(self, *_: object) -> None:
            self._drawn()

        def clip_image_mask(self, *_: object) -> None:
            self._drawn()

    counter = _Counter()
    mupdf.fz_run_page(page.this, counter, mupdf.FzMatrix(), cookie)
    return counter.count > MAX_PLACEMENTS


# Running headers and footers start in the top or bottom share of a page this size.
_MARGIN_SHARE = 0.15


def _in_margin(top: float, height: float) -> bool:
    """Whether a block starting at `top` starts where running headers and footers sit."""
    share = top / height if height else 0.0
    return share < _MARGIN_SHARE or share > 1 - _MARGIN_SHARE


class PageLines(NamedTuple):
    """A page's text lines, read once, and which of them leave its text.

    `dropped` holds the indexes of the running header and footer lines and of the
    lines that are a drawn figure's labels, rendered with the figure.
    """

    lines: list[_figures.Line]
    dropped: set[int]


NO_LINES = PageLines([], set())


class PageBlock(NamedTuple):
    """A block of the page in reading order, shaped like PyMuPDF's `blocks` tuples.

    `raw` is a text block's `rawdict` lines, which `_text_layer` renders; an image
    block or a rendered region has none.
    """

    x0: float
    y0: float
    x1: float
    y1: float
    text: str
    number: int
    type: int
    raw: _text_layer.RawBlock | None = None


def page_block(raw: dict[str, Any]) -> PageBlock:
    """A `rawdict` block as a `PageBlock`, its text the lines its characters spell."""
    x0, y0, x1, y1 = raw["bbox"]
    if raw["type"] != 0:
        return PageBlock(x0, y0, x1, y1, "", raw["number"], raw["type"])
    text = "".join(
        "".join(char["c"] for span in line["spans"] for char in span["chars"]) + "\n"
        for line in raw["lines"]
    )
    return PageBlock(x0, y0, x1, y1, text, raw["number"], 0, cast("_text_layer.RawBlock", raw))


_OVERPRINT = 2.0
"""Points a line may sit from an earlier one with its text and still be that line again."""

_NEIGHBOUR_CELLS = tuple(itertools.product((-1, 0, 1), repeat=4))
"""The cells of `_OVERPRINT` points around a box's edges where a copy of it can lie."""


def without_overprint(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """`rawdict` blocks without a line drawn again over an earlier one.

    Some tools fake bold, or a shadow, by drawing the same text twice a fraction of
    a point apart; MuPDF reads the copy as another line of the block, or a block of
    its own, and every word was indexed twice. A line goes when its text equals an
    earlier line's and each edge of its box is within `_OVERPRINT` of that line's;
    a block left with no line goes, and one that lost a line is boxed to the rest.

    A kept line is filed by its text and the cell of `_OVERPRINT` points each edge
    falls in, so a copy is looked for in the cells around its own, never among
    every line with its text: an upload can repeat one word thousands of times.
    No two kept lines share a cell, as the second would be a copy of the first.
    """
    seen: dict[tuple[str, int, int, int, int], Sequence[float]] = {}
    texts: set[str] = set()
    kept: list[dict[str, Any]] = []
    for block in blocks:
        if block["type"] != 0:
            kept.append(block)
            continue
        lines = []
        for line in block["lines"]:
            text = "".join(char["c"] for span in line["spans"] for char in span["chars"])
            box = line["bbox"]
            x0, y0, x1, y1 = (math.floor(edge / _OVERPRINT) for edge in box)
            if (
                text.strip()
                and text in texts
                and any(
                    (earlier := seen.get((text, x0 + a, y0 + b, x1 + c, y1 + d))) is not None
                    and all(abs(e - f) <= _OVERPRINT for e, f in zip(box, earlier, strict=True))
                    for a, b, c, d in _NEIGHBOUR_CELLS
                )
            ):
                continue
            texts.add(text)
            seen.setdefault((text, x0, y0, x1, y1), box)
            lines.append(line)
        if len(lines) == len(block["lines"]):
            kept.append(block)
        elif lines:
            boxes = [line["bbox"] for line in lines]
            bbox = (
                min(b[0] for b in boxes),
                min(b[1] for b in boxes),
                max(b[2] for b in boxes),
                max(b[3] for b in boxes),
            )
            kept.append(block | {"lines": lines, "bbox": bbox})
    return kept


def without_lines(blocks: list[dict[str, Any]], page_lines: PageLines) -> list[dict[str, Any]]:
    """`rawdict` blocks without the page's dropped lines.

    A text block holds the page lines whose centre lies in its box. One that holds
    a dropped line loses the raw lines that dropped line covers, boxed to the rest;
    one left with none goes. Every other block is returned as it was read. This
    runs on the lines as drawn, before `_stream_order` joins a line's fragments,
    whose joined box need not hold the centre of any one of them.
    """
    if not page_lines.dropped:
        return blocks
    kept: list[dict[str, Any]] = []
    for block in blocks:
        own = (
            [
                i
                for i, line in enumerate(page_lines.lines)
                if holds_centre(as_box(tuple(block["bbox"])), line.box)
            ]
            if block["type"] == 0
            else []
        )
        gone = [page_lines.lines[i].box for i in page_lines.dropped.intersection(own)]
        if not gone:
            kept.append(block)
            continue
        rest = [
            line
            for line in block["lines"]
            if not any(holds_centre(box, as_box(line["bbox"])) for box in gone)
        ]
        if rest:
            x0, y0 = min(ln["bbox"][0] for ln in rest), min(ln["bbox"][1] for ln in rest)
            x1, y1 = max(ln["bbox"][2] for ln in rest), max(ln["bbox"][3] for ln in rest)
            kept.append(block | {"bbox": (x0, y0, x1, y1), "lines": rest})
    return kept


def _corner_arc(start: Any, end: Any, rect: Any, reach: float) -> bool:
    """Whether a curve from `start` to `end` rounds one corner of `rect`.

    It runs from one vertical edge to one horizontal edge, and short of the middle of
    either side: a rounded rectangle's corner. A circle's or an ellipse's quarter
    reaches the middle of both sides, so it is not one.
    """
    on_side = [abs(p.x - rect.x0) <= reach or abs(p.x - rect.x1) <= reach for p in (start, end)]
    on_top = [abs(p.y - rect.y0) <= reach or abs(p.y - rect.y1) <= reach for p in (start, end)]
    return (
        ((on_side[0] and on_top[1]) or (on_top[0] and on_side[1]))
        and abs(end.x - start.x) < rect.width / 2 - reach
        and abs(end.y - start.y) < rect.height / 2 - reach
    )


def _figure_path(drawing: Drawing) -> _figures.Path | None:
    """A PyMuPDF path as the drawn-figure rule reads it; None when it leaves no ink.

    A fill in the page colour without a stroke, or a path with neither, paints
    nothing a reader sees. A path is box-like when it is its own box: rectangles and
    segments along its edges, and the arcs rounding its corners (`_corner_arc`);
    nothing else curved or diagonal. A path of several outlines, each inside the one
    before, is a frame (Chrome fills a CSS border as the outline of its outer edge
    and of its inner edge) and box-like when every outline is box-like in its own box.
    """
    stroked = drawing.get("color") is not None and "s" in drawing["type"]
    fill = drawing.get("fill")
    if not stroked and (fill is None or tuple(fill) == _PAGE_COLOUR):
        return None
    width = float(drawing.get("width") or 0.0) if stroked else 0.0
    rect = drawing["rect"]
    reach = max(width, 1.0) / 2
    outlines = _outlines(drawing["items"], reach)
    boxes = [_items_box(items) for items in outlines]
    boxlike = all(
        _boxlike(items, box, reach) for items, box in zip(outlines, boxes, strict=True)
    ) and all(
        inner[0] >= outer[0] - reach
        and inner[1] >= outer[1] - reach
        and inner[2] <= outer[2] + reach
        and inner[3] <= outer[3] + reach
        for outer, inner in itertools.pairwise(boxes)
    )
    return _figures.Path(as_box(rect), width, boxlike)


class _Edges(NamedTuple):
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def width(self) -> float:
        return self.x1 - self.x0

    @property
    def height(self) -> float:
        return self.y1 - self.y0


def _arcs_joined(items: Sequence[Any]) -> list[Any]:
    joined: list[Any] = []
    for item in items:
        if item[0] == "c" and joined and joined[-1][0] == "c":
            joined[-1] = ("c", joined[-1][1], None, None, item[4])
        else:
            joined.append(item)
    return joined


def _outlines(items: Sequence[Any], reach: float) -> list[list[Any]]:
    """A path's items split into its outlines: runs where each item starts at the last's end."""
    outlines: list[list[Any]] = []
    end: Any = None
    for item in items:
        start = item[1] if item[0] in ("l", "c") else None
        if not outlines or start is None or end is None or abs(start - end) > reach:
            outlines.append([])
        outlines[-1].append(item)
        end = item[-1] if item[0] in ("l", "c") else None
    return outlines


def _items_box(items: Sequence[Any]) -> Box:
    """The box of an outline's own geometry: its corners and control points."""
    xs: list[float] = []
    ys: list[float] = []
    for item in items:
        if item[0] in ("re", "qu"):
            r = item[1].rect if item[0] == "qu" else item[1]
            xs += [r.x0, r.x1]
            ys += [r.y0, r.y1]
        else:
            xs += [point.x for point in item[1:]]
            ys += [point.y for point in item[1:]]
    return (min(xs), min(ys), max(xs), max(ys))


def _boxlike(items: Sequence[Any], box: Box, reach: float) -> bool:
    """Whether an outline's items all lie along the edges of `box`, its own box.

    Consecutive curves are one arc from the first one's start to the last one's end:
    Chrome draws a rounded corner as several short curves.
    """
    rect = _Edges(*box)
    for item in _arcs_joined(items):
        if item[0] == "re":
            q = item[1]
            fits = (
                max(
                    abs(q.x0 - rect.x0),
                    abs(q.y0 - rect.y0),
                    abs(q.x1 - rect.x1),
                    abs(q.y1 - rect.y1),
                )
                <= reach
            )
        elif item[0] == "qu":
            fits = bool(item[1].is_rectangular)
        elif item[0] == "c":
            fits = _corner_arc(item[1], item[4], rect, reach)
        elif item[0] == "l":
            a, b = item[1], item[2]
            vertical, horizontal = abs(a.x - b.x) <= reach, abs(a.y - b.y) <= reach
            fits = (vertical and (abs(a.x - rect.x0) <= reach or abs(a.x - rect.x1) <= reach)) or (
                horizontal and (abs(a.y - rect.y0) <= reach or abs(a.y - rect.y1) <= reach)
            )
        else:
            fits = False
        if not fits:
            return False
    return True


def figure_paths(drawings: Sequence[Drawing]) -> list[_figures.Path]:
    return [path for drawing in drawings if (path := _figure_path(drawing)) is not None]


_CAPTION_OVERLAP = 4.0
"""Points a text block may reach into a picture's top and still read above it."""


def reading_slot(blocks: Sequence[Any], box: Box, height: float) -> int | None:
    """Where in `blocks` a picture at `box` reads, or None when its column has no text.

    A PDF's blocks come in content-stream order, which can put a picture after its
    caption and a running footer first, so the slot is found by geometry among the
    text blocks sharing the picture's column: before the nearest one starting below
    its top (a caption may start inside a figure's padding), a header or footer
    aside; with none, after the nearest one ending above it. A block whose middle
    lies in the picture is text drawn on it, which a file may draw last of all, so
    it says nothing about where the picture reads.
    """
    column = [
        i
        for i, b in enumerate(blocks)
        if b[6] == 0 and b[0] < box[2] and b[2] > box[0] and not holds_centre(box, as_box(b[:4]))
    ]
    below = [i for i in column if blocks[i][1] > box[1] and not _in_margin(blocks[i][1], height)]
    if below:
        return min(below, key=lambda i: blocks[i][1])
    above = [i for i in column if blocks[i][3] <= box[1] + _CAPTION_OVERLAP]
    if above:
        return max(above, key=lambda i: blocks[i][3]) + 1
    return None


def engine_table(table: PDFTable) -> _figures.Table:
    """A table `find_tables` read, as the drawn-figure rule takes it: its box and its cells."""
    return _figures.Table(
        as_box(table.bbox), tuple(as_box(c) for c in table.cells if c is not None)
    )


def picture_groups(
    found: Sequence[_picture_regions.Placement],
    figures: Sequence[_figures.Figure],
    rasters: Sequence[_picture_regions.Placement],
) -> list[tuple[list[_picture_regions.Placement], list[int]]]:
    """The page's picture groups: placements and the indexes of the drawn figures with them.

    Placements covering part of one another are one group
    (`_picture_regions.overlapping_groups`), and a drawn figure joins every picture
    of `rasters` (the pictures that are not backgrounds) whose visible box it
    overlaps; a figure and one picture it overlaps are a group too (a shape drawn
    with a shadow exported as a picture). A figure overlapping no picture is not a
    group.
    """
    parent: dict[tuple[str, int], tuple[str, int]] = {}

    def root(key: tuple[str, int]) -> tuple[str, int]:
        while parent.setdefault(key, key) != key:
            key = parent[key]
        return key

    def join(a: tuple[str, int], b: tuple[str, int]) -> None:
        parent[root(a)] = root(b)

    for group in _picture_regions.overlapping_groups(found):
        for placement in group[1:]:
            join(("p", placement.number), ("p", group[0].number))
    for k, figure in enumerate(figures):
        for placement in rasters:
            if (
                placement.fallback is None
                and placement.visible is not None
                and overlaps(figure.box, placement.visible)
            ):
                join(("f", k), ("p", placement.number))
    members: dict[tuple[str, int], tuple[list[_picture_regions.Placement], list[int]]] = {}
    for placement in found:
        if ("p", placement.number) in parent:
            members.setdefault(root(("p", placement.number)), ([], []))[0].append(placement)
    for k in range(len(figures)):
        if ("f", k) in parent:
            members.setdefault(root(("f", k)), ([], []))[1].append(k)
    return [(placements, joined) for placements, joined in members.values() if placements]


_HIGHLIGHT_REACH = 2.2
"""How many times its line's height a highlighter's fill may be."""


def highlight_fills(
    drawings: Sequence[Drawing], lines: Sequence[_figures.Line], tables: Sequence[Box]
) -> list[Box]:
    """The filled rectangles the page draws behind a line of its text to highlight it.

    A fill is a highlight when it is a highlighter's colour (`highlight_colour`),
    lies behind a text line whose middle it covers, and is at most
    `_HIGHLIGHT_REACH` times that line's height (Pages paints the line's leading
    too): a shaded box behind a paragraph, a code block or a banner is taller, and
    a table's shaded cells are left to the table (`tables`, their boxes).
    """
    candidates: list[Box] = []
    for drawing in drawings:
        fill = drawing.get("fill")
        if not fill or len(fill) < 3:
            continue
        red, green, blue = (round(min(max(c, 0.0), 1.0) * 255) for c in fill[:3])
        if not _text_layer.highlight_colour(red << 16 | green << 8 | blue):
            continue
        # A missing opacity is opaque; an explicit 0 is an invisible fill.
        opacity = drawing.get("fill_opacity")
        if opacity is not None and opacity < 0.2:
            continue
        box = as_box(tuple(drawing["rect"]))
        if box[3] > box[1]:
            candidates.append(box)
    # Each fill is held against every table and every line; past the page's bound
    # none is a highlight.
    if len(candidates) * (len(tables) + len(lines)) > _text_layer.PAGE_WORK:
        return []
    found: list[Box] = []
    for box in candidates:
        if any(holds_centre(table, box) for table in tables):
            continue
        height = box[3] - box[1]
        for line in lines:
            middle = (line.box[1] + line.box[3]) / 2
            if (
                line.text.strip()
                and box[1] <= middle <= box[3]
                and box[0] < line.box[2]
                and line.box[0] < box[2]
                and line.size / 2 <= height <= line.size * _HIGHLIGHT_REACH
            ):
                found.append(box)
                break
    return found


_BULLET_MARK = (1.5, 8.0)
"""Points a drawn bullet's sides measure, at least and at most."""
_BULLET_RATIO = 1.6
"""How many times its other side a drawn bullet's longer side is, at most."""


def bullet_marks(drawings: Sequence[Drawing]) -> list[Box]:
    """The small round or square shapes, filled or outlined, a list may draw as bullets.

    Whether one is a bullet is the text layer's to say, by where it sits beside a line.
    """
    found: list[Box] = []
    for drawing in drawings:
        box = as_box(tuple(drawing["rect"]))
        width, height = box[2] - box[0], box[3] - box[1]
        if (
            _BULLET_MARK[0] <= width <= _BULLET_MARK[1]
            and _BULLET_MARK[0] <= height <= _BULLET_MARK[1]
            and max(width, height) <= _BULLET_RATIO * min(width, height)
        ):
            found.append(box)
    return found


def page_marks(
    page: PDFPage,
    toc: Sequence[list[Any]],
    structure: _structure.PageTags | None = None,
    fills: Sequence[Box] = (),
    bullets: Sequence[Box] = (),
) -> _text_layer.PageMarks:
    """What `page` records about its text: outline, links, web links, highlights, headings.

    `toc` is the document's `get_toc(simple=False)`. Outline and link points and
    boxes come in the page's displayed coordinates and are derotated into those of
    its raw text; a highlight's quads already are in them, and so are `fills`, the
    filled rectangles drawn behind lines (`highlight_fills`), `bullets`, the small
    shapes a list may draw (`bullet_marks`), and the headings of `structure`, the
    page's tags when the PDF is tagged.
    """
    import pymupdf

    matrix = page.derotation_matrix

    def point(found: Any) -> Point:
        moved = pymupdf.Point(found) * matrix
        return (moved.x, moved.y)

    def rect(found: Any) -> Box:
        return as_box(tuple(pymupdf.Rect(found) * matrix))

    outline = [
        _text_layer.OutlineEntry(
            entry[0],
            entry[1],
            point(dest["to"])
            if dest.get("kind") == pymupdf.LINK_GOTO and dest.get("to") is not None
            else None,
        )
        for entry in toc
        if entry[2] - 1 == page.number
        for dest in (entry[3] if len(entry) > 3 else {},)
    ]
    links = [
        _text_layer.PageLink(
            rect(link["from"]), point(link["to"]) if link.get("page") == page.number else None
        )
        for link in page.get_links()
        if link.get("kind") == pymupdf.LINK_GOTO and link.get("to") is not None
    ]
    web_links = [
        _text_layer.WebLink(rect(link["from"]), link["uri"])
        for link in page.get_links()
        if link.get("kind") == pymupdf.LINK_URI and link.get("uri")
    ]
    highlights: list[Box] = []
    for annot in page.annots(types=[pymupdf.mupdf.PDF_ANNOT_HIGHLIGHT]):
        vertices = annot.vertices or []
        for k in range(0, len(vertices) - 3, 4):
            quad = [(float(x), float(y)) for x, y in vertices[k : k + 4]]
            highlights.append(
                (
                    min(x for x, _ in quad),
                    min(y for _, y in quad),
                    max(x for x, _ in quad),
                    max(y for _, y in quad),
                )
            )
    return _text_layer.PageMarks(
        outline,
        links,
        [*highlights, *fills],
        web_links,
        None if structure is None else structure.headings,
        bullets,
    )


def with_alt_text(images: Sequence[DocumentImage], structure: _structure.PageTags) -> None:
    """Give each picture the alternative text of the tagged figure it sits in.

    Every picture is compared with every figure that has alternative text, so a
    page where that would take more than `PAGE_WORK` comparisons gives none: its
    pictures are described without a hint, as an untagged document's are.
    """
    figures = [figure for figure in structure.figures if figure.alt]
    if len(images) * len(figures) > _text_layer.PAGE_WORK:
        return
    for image in images:
        if image.bbox is None:
            continue
        figure = next(
            (f for f in figures if holds_centre(grown(f.box, 2.0), image.bbox)),
            None,
        )
        if figure is not None:
            image.alt_text = figure.alt


def with_links(images: Sequence[DocumentImage], links: Sequence[_text_layer.WebLink]) -> None:
    """Give each picture the web link drawn over it (`picture_links`)."""
    areas = [(link.source, link.uri) for link in links]
    for image, link in zip(images, picture_links([i.bbox for i in images], areas), strict=True):
        image.link = link


def picture_links(
    pictures: Sequence[Box | None], links: Sequence[tuple[Box, str]]
) -> list[str | None]:
    """Each placed picture's link (`picture_link`), within the page's bound.

    Each picture is held against every link, so a page whose pictures and links
    would cost more than `PAGE_WORK` comparisons - a file of a thousand pictures
    under two hundred thousand links - gives none of them a link, as the page's
    marks give up past the same bound.
    """
    if sum(box is not None for box in pictures) * len(links) > _text_layer.PAGE_WORK:
        return [None] * len(pictures)
    return [None if box is None else picture_link(box, links) for box in pictures]


def picture_link(picture: Box, links: Sequence[tuple[Box, str]]) -> str | None:
    """The safe address of the first link at least half of whose area lies on `picture`.

    Half the link's area, not the picture's centre: a picture shown through a
    smaller window (a web page's clipped chart) reports its whole box, and the link
    covers only what is shown.
    """
    for box, uri in links:
        area = (box[2] - box[0]) * (box[3] - box[1])
        width = min(box[2], picture[2]) - max(box[0], picture[0])
        height = min(box[3], picture[3]) - max(box[1], picture[1])
        if area > 0 and width > 0 and height > 0 and width * height >= area / 2:
            url = safe_url(uri)
            if url is not None:
                return url
    return None


class Rendered(NamedTuple):
    """A text block's place among the blocks a page renders through `_text_layer`."""

    index: int


class PagePictures(NamedTuple):
    """What a page's pictures came to (`PyMuPDFParser._page_pictures`)."""

    numbered: list[tuple[int, DocumentImage]]
    """Each picture to describe with its number: a placement's, or below zero for a region."""
    regions: dict[int, Box]
    """The rendered regions (picture groups, drawn figures) by number, which have no block."""
    skipped: list[SkippedPicture]
    labels: set[int]
    """The page lines that are labels of a rendered figure and leave the text."""
    tables: list[tuple[PDFTable, str]] | None


def open_pdf(filepath: Path) -> PDFDocument:
    """`filepath` opened as a PDF, or a `ValueError` saying why it cannot be read.

    MuPDF picks a format from the content, so an HTML page or a picture saved as
    `.pdf` used to open as that format and fail later on a PDF-only call with a
    bare `AssertionError`. The library's own messages name the file by its path
    on this machine; these name it by its file name.
    """
    import pymupdf

    unreadable = (
        f"{filepath.name} is not a PDF that can be read: it is empty, damaged or another format"
    )
    try:
        # `filetype` is a hint MuPDF follows only when the content does not name another.
        doc = pymupdf.open(filepath, filetype="pdf")
    except pymupdf.FileDataError as exc:
        raise ValueError(unreadable) from exc
    if not doc.is_pdf:
        doc.close()
        raise ValueError(unreadable)
    if doc.needs_pass:
        doc.close()
        raise ValueError(f"{filepath.name} is protected by a password; upload a copy without one")
    return doc
