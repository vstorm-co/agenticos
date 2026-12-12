"""Line breaks in the table cells of a page LiteParse wrote as markdown.

LiteParse joins the lines of a table cell with spaces, so a cell that holds a
four-line SQL statement or a wrapped address reads as one run of words. Its layout
blocks say where each cell sits and its text items where each line sits, so the
lines of a cell are the items whose centre lies in the cell's box. The cell is
rewritten with `<br>` between them only when those lines hold exactly the cell's
text: a line break is the only thing this module ever changes.
"""

from collections.abc import Sequence
from itertools import accumulate
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from liteparse.types import LayoutCell, ParsedPage, TextItem

_BREAK = "<br>"


def markdown_with_cell_breaks(markdown: str, page: ParsedPage) -> str:
    """`markdown`, LiteParse's for `page`, with `<br>` between the lines of each table cell.

    A row is rewritten only where the markdown holds it exactly as LiteParse
    writes a row, so a row this module cannot find keeps LiteParse's text. Rows
    are looked for in reading order, each after the last one found, so two
    identical rows in different tables are each rewritten in their own place.
    Without layout blocks (`extract_blocks` off) the markdown is returned as is.
    """
    lines = markdown.split("\n")
    cursor = 0
    for block in page.blocks or []:
        if block.kind != "table":
            continue
        for row in ([block.header] if block.header else []) + (block.rows or []):
            written = _row([cell.text for cell in row])
            broken = _row([_cell_text(cell, page.text_items) for cell in row])
            try:
                at = lines.index(written, cursor)
            except ValueError:
                continue
            lines[at] = broken
            cursor = at + 1
    return "\n".join(lines)


def _row(cells: Sequence[str]) -> str:
    """A table row as LiteParse writes one: backslashes doubled, pipes escaped."""
    escaped = (cell.replace("\\", "\\\\").replace("|", "\\|") for cell in cells)
    return "| " + " | ".join(escaped) + " |"


def _cell_text(cell: LayoutCell, items: Sequence[TextItem]) -> str:
    """The cell's text with `<br>` where its lines break, or its text unchanged.

    Unchanged when the cell has no box (padding LiteParse added to square a
    grid), when its items are not upright, when they make one line, or when
    their text is not the cell's text: a borderless cell's box can miss a
    wrapped line, and a heading over a table's top row can put its words in a
    cell's box.
    """
    box = cell.bbox
    if box is None:
        return cell.text
    held = [
        item
        for item in items
        if box.x <= item.x + item.width / 2 <= box.x + box.width
        and box.y <= item.y + item.height / 2 <= box.y + box.height
    ]
    if any(item.rotation for item in held):
        return cell.text
    lines = [line for line in _lines(held) if _visible("".join(item.text for item in line))]
    in_order = "".join(_squeezed(item.text) for line in lines for item in line)
    if len(lines) < 2 or in_order != _squeezed(cell.text):
        return cell.text
    return _broken(cell.text, [_visible("".join(item.text for item in line)) for line in lines])


def _lines(items: Sequence[TextItem]) -> list[list[TextItem]]:
    """`items` grouped into lines, top to bottom, each left to right.

    An item starts a new line when its centre lies below the bottom of every
    item already in the current line.
    """
    lines: list[list[TextItem]] = []
    bottom = 0.0
    for item in sorted(items, key=lambda item: (item.y + item.height / 2, item.x)):
        centre = item.y + item.height / 2
        if lines and centre <= bottom:
            lines[-1].append(item)
            bottom = max(bottom, item.y + item.height)
        else:
            lines.append([item])
            bottom = item.y + item.height
    return [sorted(line, key=lambda item: item.x) for line in lines]


def _visible(text: str) -> int:
    """How many characters other than whitespace `text` holds."""
    return sum(not char.isspace() for char in text)


def _squeezed(text: str) -> str:
    """`text` without its whitespace."""
    return "".join(text.split())


def _broken(text: str, lengths: list[int]) -> str:
    """`text` with `<br>` after each line's characters but the last line's.

    `lengths` count each line's characters other than whitespace; the
    whitespace that follows a line in `text` becomes the break.
    """
    ends = iter(accumulate(lengths[:-1]))
    end = next(ends)
    out: list[str] = []
    seen = 0
    i = 0
    while i < len(text):
        if seen == end:
            while i < len(text) and text[i].isspace():
                i += 1
            out.append(_BREAK)
            end = next(ends, -1)
            continue
        char = text[i]
        out.append(char)
        seen += not char.isspace()
        i += 1
    return "".join(out)
