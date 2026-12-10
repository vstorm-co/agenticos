"""A page's `rawdict` blocks in the order a reader takes them, when the file draws them otherwise.

MuPDF builds lines and blocks from the content stream in the order it draws, and
most producers draw a page as it reads. Some do not: a design tool exports each
word as an object of its own, in the order they were placed, and a report engine
can draw a page bottom first. MuPDF then makes a block of every word, or a block
whose lines run upward, and the text comes out in the order the file was written.

Three repairs, each made only where the stream shows it is needed:

- **Fragments of a line** (`_rejoined`): lines of different blocks on one baseline,
  each starting where the one before it ends give or take a word space, are one
  line drawn piece by piece. They become one line in the first fragment's block,
  and the page's one-line blocks, stacked as a paragraph's lines are, become one
  block.
- **Lines that run upward** (`_top_down`): a block whose next line sits wholly above
  the one before it, in the same column, has its lines put top first.
- **Blocks that run upward** (`_ordered`): on a page where at least two blocks in a
  row, and a quarter of all of them, sit wholly above the block before them in the
  same column (once is enough on a page drawn piece by piece), a block is read after
  every block above it that shares its column; blocks that share no column keep
  their order. A page read in order but for one block drawn last (a heading added
  after its body) is left as it was.
"""

import heapq
import itertools
from collections.abc import Sequence
from typing import Any

_Block = dict[str, Any]
_Line = dict[str, Any]

_WORD_SPACE = 0.6
"""Ems a fragment may start right of the one before it and still continue its line."""
_OVERLAP = 0.2
"""Ems a fragment may start left of the one before it's end (kerning) and continue it."""
_SPACE = 0.15
"""Ems of gap between two fragments that a space between them stands for."""
_BASELINE = 0.15
"""Ems two fragments' baselines may differ by and be one line."""
_LEADING = 1.5
"""Times a line's height the next line's top may sit below its top, for one paragraph."""
_UPWARD = 0.25
"""The share of a page's block pairs that must run upward for the page to be reordered."""
_TOUCH = 0.25
"""The share of the lower box's height one box may reach into the next and sit above it."""
_COLUMN = 0.5
"""The share of the narrower box's width two boxes must overlap across to share a column."""
_MAX_BLOCKS = 1000
"""Blocks, or lines of a block, past which MuPDF's order is kept: reordering costs their square."""


def _horizontal(line: _Line) -> bool:
    direction = line.get("dir", (1.0, 0.0))
    return abs(direction[1]) < 1e-3 and direction[0] > 0


def _size(line: _Line) -> float:
    return max((span["size"] for span in line["spans"]), default=0.0)


def _baseline(line: _Line) -> float:
    return float(line["spans"][0]["origin"][1])


def _column(a: Sequence[float], b: Sequence[float]) -> bool:
    """Whether two boxes share a column: they overlap across half the narrower one's width.

    Columns that touch, or a hanging bullet reaching into the next column, share less.
    """
    narrower = min(a[2] - a[0], b[2] - b[0])
    return narrower > 0 and min(a[2], b[2]) - max(a[0], b[0]) >= _COLUMN * narrower


def _above(a: Sequence[float], b: Sequence[float]) -> bool:
    """Whether box `a` sits above box `b`, in a column they share.

    Lines set tight overlap their neighbours' boxes by a little, so `a` may reach into
    `b` by `_TOUCH` of the lower of the two and still be above it.
    """
    reach = _TOUCH * min(a[3] - a[1], b[3] - b[1])
    return a[1] < b[1] and a[3] - b[1] <= reach and _column(a, b)


def _union(boxes: Sequence[Sequence[float]]) -> tuple[float, float, float, float]:
    return (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )


def _joined(fragments: list[_Line]) -> _Line:
    """Fragments of one line, left to right, as one line; a gap wider than a space is one."""
    spans: list[dict[str, Any]] = []
    for before, fragment in zip([None, *fragments], fragments, strict=False):
        copied = [span | {"chars": list(span["chars"])} for span in fragment["spans"]]
        if before is not None:
            gap = fragment["bbox"][0] - before["bbox"][2]
            if gap > _SPACE * _size(fragment) and not _ends_spaced(spans):
                last = spans[-1]
                last["chars"].append(
                    {
                        "c": " ",
                        "bbox": (
                            before["bbox"][2],
                            before["bbox"][1],
                            fragment["bbox"][0],
                            before["bbox"][3],
                        ),
                        "origin": (before["bbox"][2], _baseline(before)),
                    }
                )
        spans.extend(copied)
    # The pieces' boxes stay with the line: the structure tree names them, not the union.
    pieces = [box for f in fragments for box in f.get("fragments", [f["bbox"]])]
    return fragments[0] | {
        "spans": spans,
        "bbox": _union([f["bbox"] for f in fragments]),
        "fragments": pieces,
    }


def _ends_spaced(spans: list[dict[str, Any]]) -> bool:
    chars = spans[-1]["chars"]
    return bool(chars) and chars[-1]["c"].isspace()


def _rejoined(blocks: list[_Block]) -> tuple[list[_Block], bool]:
    """`blocks` with the fragments of each line drawn piece by piece made one line again.

    Also whether any was: a page drawn piece by piece is not drawn in reading order.
    """
    placed: list[tuple[float, float, int, int]] = []
    for b, block in enumerate(blocks):
        if block["type"] != 0:
            continue
        for i, line in enumerate(block["lines"]):
            if line["spans"] and _horizontal(line) and _size(line) > 0:
                placed.append((_baseline(line), line["bbox"][0], b, i))
    placed.sort()
    rows: list[list[tuple[float, float, int, int]]] = []
    for found in placed:
        line = blocks[found[2]]["lines"][found[3]]
        if rows and found[0] - rows[-1][0][0] <= _BASELINE * _size(line):
            rows[-1].append(found)
        else:
            rows.append([found])
    chains: list[list[tuple[int, int]]] = []
    for row in rows:
        last: _Line | None = None
        for _, _, b, i in sorted(row, key=lambda found: found[1]):
            line = blocks[b]["lines"][i]
            size = _size(line)
            if (
                last is not None
                and abs(_size(last) - size) <= 0.25 * size
                and -_OVERLAP * size <= line["bbox"][0] - last["bbox"][2] <= _WORD_SPACE * size
            ):
                chains[-1].append((b, i))
            else:
                chains.append([(b, i)])
            last = line
    long = [chain for chain in chains if len(chain) > 1]
    if not long:
        return blocks, False
    gone: set[tuple[int, int]] = set()
    replaced: dict[tuple[int, int], _Line] = {}
    for chain in long:
        replaced[chain[0]] = _joined([blocks[b]["lines"][i] for b, i in chain])
        gone.update(chain[1:])
    out: list[_Block] = []
    for b, block in enumerate(blocks):
        if block["type"] != 0:
            out.append(block)
            continue
        lines = [
            replaced.get((b, i), line)
            for i, line in enumerate(block["lines"])
            if (b, i) not in gone
        ]
        if not lines:
            continue
        if len(lines) == len(block["lines"]) and all(
            (b, i) not in replaced for i in range(len(lines))
        ):
            out.append(block)
            continue
        out.append(block | {"lines": lines, "bbox": _union([line["bbox"] for line in lines])})
    return _paragraphs(out), True


def _paragraphs(blocks: list[_Block]) -> list[_Block]:
    """A pieced page's one-line blocks, stacked as a paragraph's lines are, as one block.

    The next line's top is at most `_LEADING` of the line's height below its top, and
    it starts within an em of the paragraph's first line.
    """
    singles = sorted(
        (k for k, block in enumerate(blocks) if block["type"] == 0 and len(block["lines"]) == 1),
        key=lambda k: (blocks[k]["bbox"][1], blocks[k]["bbox"][0]),
    )
    into: dict[int, int] = {}
    for before, after in itertools.pairwise(singles):
        head = blocks[into.get(before, before)]["bbox"]
        above, below = blocks[before]["bbox"], blocks[after]["bbox"]
        if 0 < below[1] - above[1] <= _LEADING * (above[3] - above[1]) and abs(
            below[0] - head[0]
        ) <= _size(blocks[after]["lines"][0]):
            into[after] = into.get(before, before)
    if not into:
        return blocks
    gathered: dict[int, list[_Line]] = {}
    for k in singles:
        gathered.setdefault(into.get(k, k), []).extend(blocks[k]["lines"])
    out: list[_Block] = []
    for k, block in enumerate(blocks):
        if k in into:
            continue
        if k in gathered and len(gathered[k]) > 1:
            lines = gathered[k]
            block = block | {"lines": lines, "bbox": _union([line["bbox"] for line in lines])}
        out.append(block)
    return out


def _column_order(boxes: Sequence[Sequence[float]]) -> list[int]:
    """The indexes of `boxes`, each after every box above it in its column, else as given.

    Boxes in different columns keep their order, so a column is never interleaved
    with the one beside it. Costs the square of the boxes.
    """
    waiting = [0] * len(boxes)
    after: list[list[int]] = [[] for _ in boxes]
    for a, first in enumerate(boxes):
        for b, second in enumerate(boxes):
            if _above(first, second):
                after[a].append(b)
                waiting[b] += 1
    ready = [k for k in range(len(boxes)) if not waiting[k]]
    heapq.heapify(ready)
    order: list[int] = []
    while ready:
        k = heapq.heappop(ready)
        order.append(k)
        for b in after[k]:
            waiting[b] -= 1
            if not waiting[b]:
                heapq.heappush(ready, b)
    return order


def _top_down(block: _Block) -> _Block:
    """A text block's lines top first in each column, when one sits above the line before it.

    MuPDF can put two columns in one block; each keeps its lines together.
    """
    lines = block.get("lines", [])
    if block["type"] != 0 or not all(_horizontal(line) for line in lines):
        return block
    if len(lines) > _MAX_BLOCKS or not any(
        _above(after["bbox"], before["bbox"]) for before, after in itertools.pairwise(lines)
    ):
        return block
    return block | {"lines": [lines[k] for k in _column_order([ln["bbox"] for ln in lines])]}


def _ordered(blocks: list[_Block], *, pieced: bool) -> list[_Block]:
    """The blocks with each after every block above it in its column, on a page drawn upward.

    A page is drawn upward when a block sits above the one before it twice, and in a
    quarter of the pairs; one drawn `pieced` (`_rejoined`) needs it only once.
    """
    boxes = [block["bbox"] for block in blocks]
    upward = sum(_above(after, before) for before, after in itertools.pairwise(boxes))
    enough = upward >= 1 if pieced else upward >= 2 and upward >= _UPWARD * (len(boxes) - 1)
    if not enough or len(boxes) > _MAX_BLOCKS:
        return blocks
    return [blocks[k] for k in _column_order(boxes)]


def in_reading_order(blocks: list[_Block]) -> list[_Block]:
    """`rawdict` blocks with lines rejoined and put in reading order where the stream was not.

    Image blocks take part in the order like text blocks do; their numbers and every
    block's lines are kept, so a block's text is the same characters it was read with.
    """
    rejoined, pieced = _rejoined(blocks)
    return _ordered([_top_down(block) for block in rejoined], pieced=pieced)
