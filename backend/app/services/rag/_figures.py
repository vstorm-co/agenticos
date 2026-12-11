"""Drawn figures: which vector drawings on a page are figures, and which text is theirs.

One rule for every parser that reports a page's vector paths and text lines. It is
pure geometry: the parser's adapter hands in the page box, the paths, the text lines
with the engine's own text block, the engine's tables with their cell boxes and the
visible boxes of the page's raster pictures, all in top-down page points. It gets
back each figure's drawing region, the region to render (the drawing and the labels
set next to it) and the text lines that are the figure's labels and leave the text.

Every tolerance is a relation to the page's own data, never a tuning value:

- A stroke's ink reaches half its width past its geometry, so two paths touch when
  their boxes come within half the wider stroke, and an ink box and a geometry box
  differ by up to one stroke width.
- The body line height is the height of the lines that carry the most characters.
  Ink narrower or flatter than one body line is typographic (a rule, an underline,
  a bullet, a checkbox), and two drawings closer than one body line leave no room
  for a line of text between them, so they read as one drawing.
- A line of text belongs with a figure's render when it sits closer to the drawing
  than its own line height: nearer to the drawing than to the next line of its text.

The only fixed value is the print precision `_STROKE_FLOOR`.

The steps:

1. Tables. An engine table is ruling only when the ink inside it is ruling or the
   table's own content; otherwise the engine took a drawing for a grid
   (`ruling_tables`). Paths inside an accepted table are its own and leave the page.
   Text backgrounds leave it too: a box-like path that a line of text runs into and
   on out of, with no room for a second line of it, is the background of words in
   running text - a code chip, a highlight - and not a drawing (`_text_backgrounds`).
2. Contact components: paths whose ink touches. A rectangle never touches what lies
   strictly inside it, so a panel does not swallow the boxes drawn on it.
3. Proximity groups: components less than a body line apart with no text between
   them, where a container is never its contents' neighbour and a thin straight
   rule joins only what lies past its ends, not what runs alongside it.
4. A structural group - frames, bands, panels, backgrounds, rules, table ruling,
   where every rectangle and segment spans the group's whole width or height - is
   not a figure. A rectangle spans when it reaches within a body line of the
   group's edges (a frame with its drop shadow, a frame whose sides do not meet at
   the corners): no line of text fits beside it. A frame drawn in pieces (its sides
   split where row dividers meet them, each joint a dot of its own, as a word
   processor exports a one-column table) is joined into its lines first; when every
   line spans the frame it is a frame with rows. Nor is a group smaller than a body line, one with an accepted
   table's extent, or one lying on a raster picture (that picture is described).
5. A figure inside another figure is part of it. A structural group whose only text
   is the text of the figures it holds is their frame and joins them into one.
   Figures whose regions overlap are one figure: parts of one drawing that do not
   touch can cross each other's extent, and rendered apart each would show the others.
6. Labels: a line whose centre is inside a figure is a label when it is alone in its
   pair of (engine text block, smallest closed shape holding it), not counting lines
   of that pair beside it rather than above or below it: a paragraph's lines share a
   column, while labels an engine put in one block sit side by side (`RS` and
   `0.1 V` on one row) - unless a vertical rule between them stands on an edge of
   that shape, dividing it into cells: then they are a table's row (a title
   block's `Drawn` and `Scale`) and stay page text. A paragraph of several lines in the same shape, or running
   through the drawing, is page text. A line of the same engine block as a label,
   alone in its own pair and set beside the drawing within its height, is a label
   too: the engine joined it to the figure's text, as a quantity named past the
   arrow that points at it.
"""

import math
from collections import Counter, defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from app.services.rag._text_layer import PAGE_WORK

type Box = tuple[float, float, float, float]

_STROKE_FLOOR = 1.0
"""Print precision, in points: the narrowest a stroke counts as.

A hairline (width 0) is drawn one device pixel wide, and producers write coordinates
rounded to 0.01-0.1 pt, so a stroke counts as at least a point wide and two positions
within half a point are the same position at any print resolution.
"""


@dataclass(frozen=True, slots=True)
class Path:
    """One painted vector path.

    `width` is the stroke width, 0 for a hairline or a fill without a stroke.
    `boxlike` says the geometry is an axis-aligned rectangle (its corners may be
    rounded) or straight segment, so its box is its shape; any other curve or a
    diagonal makes it false.
    """

    box: Box
    width: float
    boxlike: bool


@dataclass(frozen=True, slots=True)
class Line:
    """One line of text: its box, text, height and the engine's text block number."""

    box: Box
    text: str
    size: float
    block: int


@dataclass(frozen=True, slots=True)
class Table:
    """A table an engine found, with the boxes of the cells it read."""

    box: Box
    cells: tuple[Box, ...]


@dataclass(frozen=True, slots=True)
class Figure:
    """A drawn figure.

    `box` is the drawing region; `render` is that region plus the text set next to it,
    clipped to the page. `labels` are indexes into the lines handed in: the lines that
    are the figure's own and leave the page text.
    """

    box: Box
    render: Box
    labels: tuple[int, ...]


def _w(b: Box) -> float:
    return b[2] - b[0]


def _h(b: Box) -> float:
    return b[3] - b[1]


def _stroke(width: float) -> float:
    return max(width, _STROKE_FLOOR)


def _union(a: Box, b: Box) -> Box:
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def _grow(b: Box, d: float) -> Box:
    return (b[0] - d, b[1] - d, b[2] + d, b[3] + d)


def _meets(a: Box, b: Box) -> bool:
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def _inside(inner: Box, outer: Box, d: float = 0.0) -> bool:
    return (
        inner[0] >= outer[0] - d
        and inner[1] >= outer[1] - d
        and inner[2] <= outer[2] + d
        and inner[3] <= outer[3] + d
    )


def _centre_in(inner: Box, outer: Box) -> bool:
    x, y = (inner[0] + inner[2]) / 2, (inner[1] + inner[3]) / 2
    return outer[0] <= x <= outer[2] and outer[1] <= y <= outer[3]


def _gap(a: Box, b: Box) -> float:
    dx = max(b[0] - a[2], a[0] - b[2], 0.0)
    dy = max(b[1] - a[3], a[1] - b[3], 0.0)
    return max(dx, dy)


def _spans(inner: Box, outer: Box, d: float) -> bool:
    """Whether `inner` reaches across the whole width or the whole height of `outer`."""
    return (inner[0] <= outer[0] + d and inner[2] >= outer[2] - d) or (
        inner[1] <= outer[1] + d and inner[3] >= outer[3] - d
    )


def _bbox(boxes: Sequence[Box]) -> Box:
    out = boxes[0]
    for b in boxes[1:]:
        out = _union(out, b)
    return out


class _Grid:
    """Boxes hashed into square cells, to find the boxes near a box without comparing every pair.

    A cell is as wide as the reach, or wider so the grid holds about one cell per box:
    a page-size frame then covers at most the whole grid, one pass over it, and a page
    of thousands of small paths compares each path with its neighbours only. The cell
    is also never narrower than the longer side of the boxes' extent split into
    √n parts, so a flat extent (one long line, a zero area) still has at most about
    n cells rather than one per point of its length.
    """

    def __init__(self, boxes: Sequence[Box], reach: float) -> None:
        self._boxes = boxes
        self._reach = reach
        x0, y0, x1, y1 = _bbox(boxes) if boxes else (0.0, 0.0, 0.0, 0.0)
        count = max(len(boxes), 1)
        side = math.sqrt((x1 - x0) * (y1 - y0) / count)
        flat = max(x1 - x0, y1 - y0) / math.ceil(math.sqrt(count))
        self._side = max(reach, _STROKE_FLOOR, side, flat)
        self._span = (self._cell(x0), self._cell(y0), self._cell(x1), self._cell(y1))
        self._cells: defaultdict[tuple[int, int], list[int]] = defaultdict(list)
        for i, b in enumerate(boxes):
            for key in self._keys(b):
                self._cells[key].append(i)

    def _cell(self, v: float) -> int:
        return math.floor(v / self._side)

    def _keys(self, b: Box) -> Iterator[tuple[int, int]]:
        cx0, cy0, cx1, cy1 = self._span
        for ix in range(max(self._cell(b[0]), cx0), min(self._cell(b[2]), cx1) + 1):
            for iy in range(max(self._cell(b[1]), cy0), min(self._cell(b[3]), cy1) + 1):
                yield ix, iy

    def near(self, box: Box) -> set[int]:
        """The indexes of the boxes within reach of `box`."""
        area = _grow(box, self._reach)
        return {
            i
            for key in self._keys(area)
            for i in self._cells.get(key, ())
            if _meets(area, self._boxes[i])
        }

    def pairs(self) -> Iterator[tuple[int, int]]:
        """Every pair of boxes within reach of each other, once."""
        for i, b in enumerate(self._boxes):
            for j in self.near(b):
                if j > i:
                    yield i, j


class _Sets:
    """Union-find over `n` items."""

    def __init__(self, n: int) -> None:
        self._parent = list(range(n))

    def find(self, i: int) -> int:
        while self._parent[i] != i:
            self._parent[i] = self._parent[self._parent[i]]
            i = self._parent[i]
        return i

    def join(self, i: int, j: int) -> None:
        self._parent[self.find(i)] = self.find(j)

    def groups(self) -> list[list[int]]:
        out: dict[int, list[int]] = {}
        for i in range(len(self._parent)):
            out.setdefault(self.find(i), []).append(i)
        return list(out.values())


def _ink(paths: Sequence[Path]) -> float:
    """The page's widest stroke: how far an ink box may differ from a geometry box."""
    return _stroke(max((p.width for p in paths), default=0.0))


def _strictly_within(inner: Box, outer: Path, t: float) -> bool:
    """Whether `inner` sits on the interior of rectangle `outer` without reaching its edge."""
    o = outer.box
    return (
        outer.boxlike
        and inner[0] > o[0] + t
        and inner[1] > o[1] + t
        and inner[2] < o[2] - t
        and inner[3] < o[3] - t
    )


def _touch(a: Path, b: Path) -> bool:
    """Ink contact: the paths meet, and neither merely lies inside the other's rectangle."""
    t = max(_stroke(a.width), _stroke(b.width)) / 2
    if not _meets(_grow(a.box, t), b.box):
        return False
    return not (_strictly_within(b.box, a, t) or _strictly_within(a.box, b, t))


def _components(paths: Sequence[Path]) -> list[list[int]]:
    sets = _Sets(len(paths))
    grid = _Grid([p.box for p in paths], _ink(paths) / 2)
    for i, j in grid.pairs():
        if _touch(paths[i], paths[j]):
            sets.join(i, j)
    return sets.groups()


def touching(paths: Sequence[Path], boxes: Sequence[Box]) -> list[Box]:
    """The boxes of the drawings (contact components) whose ink touches one of `boxes`.

    A drawing lying strictly inside a box does not touch it, nor does a rectangle
    lying round a box without reaching it: neither reaches past the box.
    """
    probes = [Path(b, 0.0, True) for b in boxes]
    return [
        _bbox([paths[m].box for m in comp])
        for comp in _components(paths)
        if any(_touch(paths[m], probe) for m in comp for probe in probes)
    ]


def _structural(paths: Sequence[Path], members: list[int], box: Box, reach: float) -> bool:
    """Whether a group is a frame, band, panel, background, rule or table ruling.

    Every path is an axis-aligned rectangle or segment (or a rectangle with rounded
    corners), and every rectangle - a fill, a stroked rectangle, or one outlined by
    separate segments - and every remaining segment spans the group's whole width or
    height: nothing is arranged inside it. A path is a segment when it is no thicker
    than two strokes.

    `reach` is the body line height (the widest stroke on a page without text).
    Segments within that of each other outline one rectangle even when their corners do not
    meet, and a rectangle reaching within it of the group's edges spans the group (a
    frame and its drop shadow): no line of text fits in what is left. A lone segment
    must reach the edges within its ink, so a stub or a tick is not a rule.
    """
    group = [paths[i] for i in members]
    if not all(p.boxlike for p in group):
        return False
    ink = _ink(group)
    thin = [p for p in group if min(_w(p.box), _h(p.box)) <= 2 * _stroke(p.width)]
    rects = [p.box for p in group if min(_w(p.box), _h(p.box)) > 2 * _stroke(p.width)]
    segments: list[Box] = []
    for outline in _near(thin, reach):
        members_of = [thin[k] for k in outline]
        ob = _bbox([p.box for p in members_of])
        t = 2 * _stroke(max(p.width for p in members_of))
        on_edge = all(
            abs(p.box[0] - ob[0]) <= t or abs(p.box[2] - ob[2]) <= t
            if _w(p.box) <= t
            else abs(p.box[1] - ob[1]) <= t or abs(p.box[3] - ob[3]) <= t
            for p in members_of
        )
        runs = _runs([p.box for p in members_of], t)
        if len(members_of) > 1 and (
            on_edge or (len(runs) > 1 and all(_spans(r, ob, t) for r in runs))
        ):
            rects.append(ob)
        else:
            segments.extend(runs)
    return all(_spans(r, box, reach) for r in rects) and all(_spans(s, box, ink) for s in segments)


def _runs(boxes: Sequence[Box], t: float) -> list[Box]:
    """Thin boxes joined into the straight lines they draw.

    Exporters draw a ruled line in pieces: a frame's side split where a row divider
    meets it, with each joint a square of its own. Pieces on one line (their cross
    extent within `t`) that touch or overlap along it, within `t`, are one line, and a
    joint no longer than `t` either way belongs to the line it touches. A joint
    touching no line stays a line of its own.
    """
    joints = [b for b in boxes if _w(b) <= t and _h(b) <= t]
    sides = [b for b in boxes if not (_w(b) <= t and _h(b) <= t)]
    merged: list[Box] = []
    for horizontal in (True, False):
        pieces = sorted(
            (b for b in sides if (_w(b) > _h(b)) == horizontal),
            key=lambda b: (b[1], b[0]) if horizontal else (b[0], b[1]),
        )
        for b in pieces:
            for k, run in enumerate(merged):
                if (_w(run) > _h(run)) != horizontal:
                    continue
                across = (
                    (run[1], run[3], b[1], b[3]) if horizontal else (run[0], run[2], b[0], b[2])
                )
                along = (run[0], run[2], b[0], b[2]) if horizontal else (run[1], run[3], b[1], b[3])
                if (
                    abs(across[0] - across[2]) <= t
                    and abs(across[1] - across[3]) <= t
                    and along[2] <= along[1] + t
                    and along[0] <= along[3] + t
                ):
                    merged[k] = _union(run, b)
                    break
            else:
                merged.append(b)
    for joint in joints:
        k = next((k for k, run in enumerate(merged) if _meets(_grow(joint, t), run)), None)
        if k is None:
            merged.append(joint)
        else:
            merged[k] = _union(merged[k], joint)
    return merged


def _near(paths: Sequence[Path], reach: float) -> list[list[int]]:
    """Paths within `reach` of one another, in groups."""
    sets = _Sets(len(paths))
    for i, j in _Grid([p.box for p in paths], reach).pairs():
        sets.join(i, j)
    return sets.groups()


def _body_line(lines: Sequence[Line]) -> float | None:
    """The line height carrying the most characters, to the point (print precision)."""
    weight: Counter[int] = Counter()
    for line in lines:
        weight[round(line.size)] += len(line.text.strip())
    return float(weight.most_common(1)[0][0]) if weight else None


def body_line_height(lines: Sequence[Line], paths: Sequence[Path]) -> float | None:
    """The page's body line height, or None for a page without text.

    Measured on the lines that do not lie on a drawing, so the labels of a dense
    diagram do not outweigh the page's prose; a page whose every line lies on a
    drawing falls back to all its lines.
    """
    grid = _Grid([p.box for p in paths], 0.0)
    free = [ln for ln in lines if not grid.near(_centre(ln.box))]
    return _body_line(free) or _body_line(lines)


def _centre(b: Box) -> Box:
    x, y = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    return (x, y, x, y)


def ruling_tables(tables: Sequence[Table], paths: Sequence[Path]) -> list[int]:
    """The indexes of the tables that are ruled tables rather than drawings.

    Ink inside a table that is not straight ruling (a curve or a diagonal) is the
    table's content when it lies inside one of the engine's cells (a checkmark, a
    diagonal header line), and its frame when it spans the table's width or height
    (a rounded border). Such ink crossing the cell ruling instead (terminal dots on a
    wiring diagram's wires) means the engine read a drawing as a grid.

    Only a cell holding no other cell counts: the cells of a table do not overlap, so
    a "cell" around other cells is a drawing's frame the engine read with its title
    block, and what lies in it is not one cell's content.

    A straight line that starts on the table's frame or inside it and runs out of it
    (a connector or an arrow from a floor plan's room) also makes it a drawing: no
    rule of a table reaches past its frame.
    """
    ink = _ink(paths)
    curved = [p.box for p in paths if not p.boxlike]
    rules = [p.box for p in paths if p.boxlike and min(_w(p.box), _h(p.box)) <= 2 * ink]
    accepted: list[int] = []
    for k, t in enumerate(tables):
        cells = [c for c in t.cells if not any(d != c and _inside(d, c, ink) for d in t.cells)]
        if any(_leaves(b, t.box, ink) for b in rules):
            continue
        if all(
            any(_inside(b, c, ink) for c in cells) or _spans(b, t.box, ink)
            for b in curved
            if _inside(b, t.box, ink)
        ):
            accepted.append(k)
    return accepted


_LEAVING = 10.0
"""Points a line must run past a table's frame to be a connector rather than a rule's overshoot."""


def _leaves(rule: Box, table: Box, d: float) -> bool:
    """Whether a thin straight line starts on or inside `table` and runs out across its frame."""
    if _h(rule) >= _w(rule):
        middle = (rule[0] + rule[2]) / 2
        if not table[0] + d < middle < table[2] - d:
            return False
        down = table[1] - d <= rule[1] <= table[3] + d and rule[3] > table[3] + _LEAVING
        up = table[1] - d <= rule[3] <= table[3] + d and rule[1] < table[1] - _LEAVING
        return down or up
    middle = (rule[1] + rule[3]) / 2
    if not table[1] + d < middle < table[3] - d:
        return False
    right = table[0] - d <= rule[0] <= table[2] + d and rule[2] > table[2] + _LEAVING
    left = table[0] - d <= rule[2] <= table[2] + d and rule[0] < table[0] - _LEAVING
    return right or left


def _text_between(lines: _Grid, boxes: Sequence[Box], a: Box, b: Box) -> bool:
    """Whether a line of text lies in the strip between two boxes, across their shared extent."""
    g = (min(a[2], b[2]), min(a[3], b[3]), max(a[0], b[0]), max(a[1], b[1]))
    if g[0] >= g[2]:
        g = (max(a[0], b[0]), g[1], min(a[2], b[2]), g[3])
    if g[1] >= g[3]:
        g = (g[0], max(a[1], b[1]), g[2], min(a[3], b[3]))
    return any(
        min(g[2], boxes[k][2]) > max(g[0], boxes[k][0])
        and min(g[3], boxes[k][3]) > max(g[1], boxes[k][1])
        for k in lines.near(g)
    )


def _proximity_groups(
    paths: Sequence[Path], comps: list[list[int]], lines: Sequence[Line], line: float
) -> list[list[int]]:
    """Components joined into the drawings they form; one drawing on a page without text."""
    cbox = [_bbox([paths[m].box for m in c]) for c in comps]
    sets = _Sets(len(comps))
    if not line:
        for i in range(1, len(comps)):
            sets.join(0, i)
        return sets.groups()
    line_boxes = [ln.box for ln in lines]
    line_grid = _Grid(line_boxes, 0.0)

    def rule_alongside(k: int, o: int) -> bool:
        """Whether k is a thin straight rule and o lies alongside it, not past one end."""
        b, c = cbox[k], cbox[o]
        if min(_w(b), _h(b)) >= line or not all(paths[m].boxlike for m in comps[k]):
            return False
        if _w(b) >= _h(b):
            return min(b[2], c[2]) > max(b[0], c[0])
        return min(b[3], c[3]) > max(b[1], c[1])

    for i, j in _Grid(cbox, line).pairs():
        a, b = cbox[i], cbox[j]
        if (
            _gap(a, b) < line
            and not rule_alongside(i, j)
            and not rule_alongside(j, i)
            and not _inside(a, b)
            and not _inside(b, a)
            and not _text_between(line_grid, line_boxes, a, b)
        ):
            sets.join(i, j)
    return sets.groups()


def _labels(figure: Box, page: Box, lines: Sequence[Line], alone: list[bool]) -> Figure:
    """The figure with its labels and its render region (see the module's step 6)."""
    render = figure
    labels: list[int] = []
    outside: list[int] = []
    for k, ln in enumerate(lines):
        if _centre_in(ln.box, figure):
            if alone[k]:
                labels.append(k)
                render = _union(render, ln.box)
        else:
            outside.append(k)
            if _gap(ln.box, figure) < ln.size and _w(ln.box) <= _w(figure):
                render = _union(render, ln.box)
    blocks = {lines[k].block for k in labels}
    for k in outside:
        ln = lines[k]
        middle = (ln.box[1] + ln.box[3]) / 2
        if alone[k] and ln.block in blocks and figure[1] <= middle <= figure[3]:
            labels.append(k)
            render = _union(render, ln.box)
    clipped = (
        max(render[0], page[0]),
        max(render[1], page[1]),
        min(render[2], page[2]),
        min(render[3], page[3]),
    )
    return Figure(figure, clipped, tuple(sorted(labels)))


def _held_alone(paths: Sequence[Path], lines: Sequence[Line], ink: float) -> list[bool]:
    """For each line, whether no line of its (text block, smallest closed shape) shares its column."""
    closed = [p.box for p in paths if _w(p.box) > 2 * ink and _h(p.box) > 2 * ink]
    grid = _Grid(closed, ink)
    upright = [p.box for p in paths if p.boxlike and _w(p.box) <= 2 * ink < _h(p.box)]
    rules = _Grid(upright, ink)

    def holder(ln: Line) -> Box | None:
        holders = [closed[c] for c in grid.near(ln.box) if _inside(ln.box, closed[c], ink)]
        return min(holders, key=lambda c: (_w(c) * _h(c), c)) if holders else None

    def cells(left: Box, right: Box, shape: Box | None) -> bool:
        """Whether a vertical rule standing on an edge of `shape` runs between two lines."""
        if shape is None or right[0] <= left[2]:
            return False
        gap = (left[2], min(left[1], right[1]), right[0], max(left[3], right[3]))
        return any(
            left[2] <= (rule[0] + rule[2]) / 2 <= right[0]
            and (abs(rule[1] - shape[1]) <= ink or abs(rule[3] - shape[3]) <= ink)
            for rule in (upright[r] for r in rules.near(gap))
        )

    groups: defaultdict[tuple[int, Box | None], list[int]] = defaultdict(list)
    for k, ln in enumerate(lines):
        groups[(ln.block, holder(ln))].append(k)
    alone = [True] * len(lines)
    for (_, shape), members in groups.items():
        # Sorted by left edge, a line shares its column with an earlier one when the
        # widest reach so far passes its left edge, and with a later one when the next
        # starts before its right edge: one pass, however many lines a block holds.
        ordered = sorted(members, key=lambda k: lines[k].box[0])
        reach = -math.inf
        for at, k in enumerate(ordered):
            box = lines[k].box
            later = ordered[at + 1] if at + 1 < len(ordered) else None
            if reach > box[0] or (later is not None and lines[later].box[0] < box[2]):
                alone[k] = False
            elif later is not None and cells(box, lines[later].box, shape):
                alone[k] = alone[later] = False
            reach = max(reach, box[2])
    return alone


def _text_backgrounds(paths: Sequence[Path], lines: Sequence[Line], ink: float) -> set[int]:
    """The box-like paths that are the background of words inside a line of running text.

    The path holds text - a line whose middle is inside it - with no room for a second
    line of it (less than two of that line's heights tall), and its row of text runs on
    past one of its sides: a line in the same row reaches out of it, or starts or ends
    closer to it than its own height. An engine may give the words on the background
    a line of their own, as LiteParse does for a change of font. A diagram's box holds
    its label without a sentence running on beside it; a legend's swatch holds no text.

    A path two of the page's tallest lines tall holds no background and is not looked
    at. The lines looked at for the rest stop at `PAGE_WORK`: a page of thousands of
    boxes over thousands of lines keeps the backgrounds found by then, and its other
    boxes are read as drawings.
    """
    grid = _Grid([ln.box for ln in lines], ink)
    tallest = max((ln.size for ln in lines), default=0.0)
    work = 0

    def row(b: Box, i: int) -> bool:
        ln = lines[i].box
        return b[1] <= (ln[1] + ln[3]) / 2 <= b[3]

    found: set[int] = set()
    for k, path in enumerate(paths):
        b = path.box
        if not path.boxlike or _h(b) >= 2 * tallest:
            continue
        reach = grid.near(_grow(b, max(_h(b), ink)))
        work += len(reach)
        if work > PAGE_WORK:
            break
        near = [i for i in reach if row(b, i)]
        held = [
            i
            for i in near
            if min(lines[i].box[2], b[2]) > max(lines[i].box[0], b[0]) and _h(b) < 2 * lines[i].size
        ]
        if held and any(
            (ln.box[0] < b[0] - ink or ln.box[2] > b[2] + ink)
            and max(ln.box[0] - b[2], b[0] - ln.box[2]) < ln.size
            for ln in (lines[i] for i in near)
        ):
            found.add(k)
    return found


def figures(
    page: Box,
    paths: Sequence[Path],
    lines: Sequence[Line],
    tables: Sequence[Table],
    rasters: Sequence[Box],
) -> list[Figure]:
    """The drawn figures on a page, with the text lines that are their labels.

    `paths` are the page's painted paths without paint in the page colour (it leaves no
    ink); `tables` are the engine's tables as read, before `ruling_tables`; `rasters`
    are the visible boxes of the page's pictures that are not backgrounds.
    """
    ink = _ink(paths)
    accepted = [tables[k].box for k in ruling_tables(tables, paths)]
    backgrounds = _text_backgrounds(paths, lines, ink)
    paths = [
        p
        for k, p in enumerate(paths)
        if k not in backgrounds and not any(_inside(p.box, t, ink) for t in accepted)
    ]
    if not paths:
        return []
    line = body_line_height(lines, paths) or 0.0
    comps = _components(paths)
    candidates: list[tuple[Box, bool]] = []
    for group in _proximity_groups(paths, comps, lines, line):
        members = [m for c in group for m in comps[c]]
        box = _bbox([paths[m].box for m in members])
        candidates.append((box, _structural(paths, members, box, max(line, ink))))

    def vetoed(box: Box) -> bool:
        if line and (_w(box) < line or _h(box) < line):
            return True
        return any(_inside(box, t, ink) and _inside(t, box, ink) for t in accepted) or any(
            _inside(box, r, ink) for r in rasters
        )

    found = list(dict.fromkeys(b for b, structural in candidates if not structural))
    found = [b for b in found if not vetoed(b)]
    found = [b for b in found if not any(o != b and _inside(b, o) for o in found)]
    for box in (b for b, structural in candidates if structural):
        inner = [f for f in found if _inside(f, box) and f != box]
        if inner and not any(
            _centre_in(ln.box, box) and not any(_centre_in(ln.box, f) for f in inner)
            for ln in lines
        ):
            found = [f for f in found if f not in inner] + [box]
    alone = _held_alone(paths, lines, ink)
    return [_joined([_labels(f, page, lines, alone) for f in part]) for part in _merged(found)]


def _merged(boxes: list[Box]) -> list[list[Box]]:
    """Figures whose regions overlap, gathered into one group until no groups overlap.

    Parts of one drawing that do not touch can still cross each other's extent (the
    connectors of a code fanning out to the boxes that explain it); rendered apart,
    each render would show parts of the others. The parts are kept apart in the
    group: each takes its own labels, so text lying in their union but in none of
    them stays page text.
    """
    groups = [[box] for box in boxes]
    joined = True
    while joined:
        joined = False
        for i in range(len(groups)):
            for j in range(i + 1, len(groups)):
                a, b = _union_all(groups[i]), _union_all(groups[j])
                if min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1]):
                    groups[i] += groups.pop(j)
                    joined = True
                    break
            if joined:
                break
    return groups


def _union_all(boxes: Sequence[Box]) -> Box:
    box = boxes[0]
    for other in boxes[1:]:
        box = _union(box, other)
    return box


def _joined(parts: Sequence[Figure]) -> Figure:
    """One figure from overlapping parts: their regions and renders united, their labels kept."""
    return Figure(
        _union_all([part.box for part in parts]),
        _union_all([part.render for part in parts]),
        tuple(sorted({k for part in parts for k in part.labels})),
    )
