"""Line breaks and columns in the tables of a page LiteParse wrote as markdown.

LiteParse joins the lines of a table cell with spaces, so a cell that holds a
four-line SQL statement or a wrapped address reads as one run of words. Its layout
blocks say where each cell sits and its text items where each line sits, so the
lines of a cell are the items whose centre lies in the cell's box. The cell is
rewritten with `<br>` between them only when those lines hold exactly the cell's
text (`markdown_with_cell_breaks`).

A borderless table's columns are guessed from where its words sit, and a header
set further right than its values splits one column in two: the header in one,
the values in the next, and a column of nothing between others.
`markdown_with_tidy_columns` joins those back.
"""

import re
from collections.abc import Sequence
from itertools import accumulate
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from liteparse.types import LayoutCell, ParsedPage, TextItem

_BREAK = "<br>"
_SEPARATOR = re.compile(r"^\|(?:\s*:?-+:?\s*\|)*\s*:?-+:?\s*\|?\s*$")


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


def markdown_with_tidy_columns(markdown: str) -> str:
    """`markdown` with each table's empty columns dropped and split columns joined.

    A column empty in every row, the header's included, goes. Two neighbouring
    columns are one column the layout split, and are joined, when one holds a
    header over nothing and the other values under no header: LiteParse set the
    header apart from its values. Any other pair stays apart, even when no row fills
    both - a sparse table's debit and credit columns are two columns. A table whose
    rows differ in length is left as written, and so is a table written inside a
    fenced code block: it is an example, not a table.
    """
    lines = markdown.split("\n")
    out: list[str] = []
    fenced = False
    i = 0
    while i < len(lines):
        if lines[i].lstrip().startswith("```"):
            fenced = not fenced
        if fenced:
            out.append(lines[i])
            i += 1
        elif lines[i].startswith("|") and i + 1 < len(lines) and _SEPARATOR.match(lines[i + 1]):
            end = i + 2
            while end < len(lines) and lines[end].startswith("|"):
                end += 1
            out.extend(_tidy(lines[i:end]))
            i = end
        else:
            out.append(lines[i])
            i += 1
    return "\n".join(out)


def _tidy(table: list[str]) -> list[str]:
    """One table's lines, header and separator first, with its columns tidied."""
    rows = [_cells(line) for line in [table[0], *table[2:]]]
    width = len(rows[0])
    if any(len(row) != width for row in rows):
        return table
    columns = [[row[c] for row in rows] for c in range(width) if any(row[c] for row in rows)]
    c = 0
    while c + 1 < len(columns):
        left, right = columns[c], columns[c + 1]
        if not (_header_only(left) and not right[0]) and not (_header_only(right) and not left[0]):
            c += 1
        else:
            columns[c] = [a or b for a, b in zip(left, right, strict=True)]
            del columns[c + 1]
    if len(columns) == width or not columns:
        return table
    tidied = [[column[r] for column in columns] for r in range(len(rows))]
    header, *body = (_line(row) for row in tidied)
    return [header, "|" + "---|" * len(columns), *body]


def _header_only(column: Sequence[str]) -> bool:
    """Whether a column is a header with nothing under it."""
    return bool(column[0]) and not any(column[1:])


def _cells(line: str) -> list[str]:
    """A row's cells as written, stripped, an escaped pipe kept inside its cell."""
    cells: list[str] = []
    cell: list[str] = []
    chars = iter(line.strip().removeprefix("|"))
    for char in chars:
        if char == "\\":
            cell.append(char + next(chars, ""))
        elif char == "|":
            cells.append("".join(cell).strip())
            cell = []
        else:
            cell.append(char)
    if "".join(cell).strip():
        cells.append("".join(cell).strip())
    return cells


def _line(cells: Sequence[str]) -> str:
    """Cells already escaped, written as a row."""
    return "| " + " | ".join(cells) + " |"
