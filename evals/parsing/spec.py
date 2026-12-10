"""A synthetic document: what it says, apart from how a producer draws it.

A `Spec` is a flow of blocks - headings, paragraphs, lists, tables and pictures -
that every producer in `producers.py` draws in its own way: Chrome from HTML,
LibreOffice from a Word file, PyMuPDF's HTML engine, a scanner. What a reader of
the page should get back does not depend on the producer, so the truth a parse
is scored against (`Truth`) is derived from the spec alone.

Text drawn inside a picture is not the document's text: it reaches an index only
through the picture's description, which this benchmark does not score. A
running header or footer is page furniture a parser should leave out, so it is
not in the truth either.
"""

import re
from dataclasses import dataclass, field
from typing import Literal

Span = Literal["plain", "bold", "code", "mark", "sup", "sub"]
_INLINE = re.compile(r"\*\*(.+?)\*\*|`(.+?)`|==(.+?)==|\^\^(.+?)\^\^|,,(.+?),,")
_INVISIBLE = str.maketrans(dict.fromkeys("\u00ad\u200b\u2060\ufeff"))
"""Soft hyphens and zero-width characters: in the text a producer is given, never seen."""


def spans(text: str) -> list[tuple[Span, str]]:
    """`text` split at its marks: `**bold**`, `` `code` ``, `==highlight==`, `^^sup^^`, `,,sub,,`."""
    found: list[tuple[Span, str]] = []
    at = 0
    for match in _INLINE.finditer(text):
        if match.start() > at:
            found.append(("plain", text[at : match.start()]))
        bold, code, mark, sup, sub = match.groups()
        if bold is not None:
            found.append(("bold", bold))
        elif code is not None:
            found.append(("code", code))
        elif mark is not None:
            found.append(("mark", mark))
        elif sup is not None:
            found.append(("sup", sup))
        else:
            found.append(("sub", sub or ""))
        at = match.end()
    if at < len(text):
        found.append(("plain", text[at:]))
    return found


def plain(text: str) -> str:
    """`text` as a reader sees it, without its marks or its invisible characters."""
    return "".join(part for _, part in spans(text)).translate(_INVISIBLE)


Tone = Literal["plain", "warning", "highlight", "code", "small"]


@dataclass(frozen=True)
class Heading:
    level: int
    text: str


@dataclass(frozen=True)
class Paragraph:
    text: str
    tone: Tone = "plain"
    """How a producer sets it: a warning in red, a highlight, code, small print."""


@dataclass(frozen=True)
class Item:
    text: str
    depth: int = 0


@dataclass(frozen=True)
class ListBlock:
    items: tuple[Item, ...]
    ordered: bool = False


@dataclass(frozen=True)
class Cell:
    text: str
    rowspan: int = 1
    colspan: int = 1


TableStyle = Literal["grid", "rules", "none", "zebra"]


@dataclass(frozen=True)
class Table:
    rows: tuple[tuple[Cell, ...], ...]
    header_rows: int = 1
    style: TableStyle = "grid"
    """`grid` rules every cell, `rules` only rows, `none` nothing, `zebra` shades rows."""
    caption: str | None = None
    small: bool = False
    """Set in a small font, as a wide table is to fit the page."""


PictureKind = Literal["photo", "chart", "diagram", "logo"]


@dataclass(frozen=True)
class Picture:
    kind: PictureKind
    label: str
    """Drawn inside the raster; not the document's text."""
    caption: str | None = None
    width: float = 0.6
    """Share of the text column's width."""


@dataclass(frozen=True)
class PageBreak:
    pass


Block = Heading | Paragraph | ListBlock | Table | Picture | PageBreak


@dataclass(frozen=True)
class Spec:
    id: str
    summary: str
    blocks: tuple[Block, ...]
    columns: int = 1
    """Text columns the body flows through; a level-1 heading spans them all."""
    header: str | None = None
    """A running header on every page: furniture, not truth."""
    page_numbers: bool = False
    language: str = "en"
    landscape: bool = False
    css: str = ""
    """More CSS for the HTML producers: letter spacing, hyphenation, justification."""


def table(
    *rows: tuple[str | Cell, ...],
    header_rows: int = 1,
    style: TableStyle = "grid",
    caption: str | None = None,
    small: bool = False,
) -> Table:
    """A table from rows of strings or cells."""
    return Table(
        tuple(tuple(c if isinstance(c, Cell) else Cell(c) for c in row) for row in rows),
        header_rows=header_rows,
        style=style,
        caption=caption,
        small=small,
    )


def bullets(*items: str | tuple[int, str], ordered: bool = False) -> ListBlock:
    """A list from item texts, or `(depth, text)` pairs for nested items."""
    return ListBlock(
        tuple(Item(i) if isinstance(i, str) else Item(i[1], i[0]) for i in items),
        ordered=ordered,
    )


Grid = list[list[str | None]]
"""A table's cells by row and column; None where a merged cell covers the slot."""


def width(t: Table) -> int:
    return sum(c.colspan for c in t.rows[0])


def anchors(t: Table) -> list[tuple[int, int, Cell]]:
    """Each cell with the row and column of its top-left slot."""
    columns = width(t)
    taken = [[False] * columns for _ in t.rows]
    placed: list[tuple[int, int, Cell]] = []
    for r, row in enumerate(t.rows):
        col = 0
        for cell in row:
            while col < columns and taken[r][col]:
                col += 1
            if col + cell.colspan > columns or r + cell.rowspan > len(t.rows):
                raise ValueError(f"a cell of row {r} runs past the table")
            placed.append((r, col, cell))
            for dr in range(cell.rowspan):
                for dc in range(cell.colspan):
                    taken[r + dr][col + dc] = True
            col += cell.colspan
    return placed


def grid(t: Table, *, filled: bool = False) -> Grid:
    """The table as the slots a reader sees, a merged cell's text in its first slot.

    `filled` repeats a merged cell's text in every slot it covers, as some parsers
    write it.
    """
    slots: Grid = [[None] * width(t) for _ in t.rows]
    for r, c, cell in anchors(t):
        for dr in range(cell.rowspan if filled else 1):
            for dc in range(cell.colspan if filled else 1):
                slots[r + dr][c + dc] = plain(cell.text)
    return slots


@dataclass(frozen=True)
class TableTruth:
    rows: Grid
    filled: Grid


Expectation = Literal["ok", "refused", "any"]
"""What a parse must do: give text, refuse with a stated reason, or either."""


@dataclass
class Truth:
    """What a parse of one PDF should give back, and how it is judged."""

    case: str
    producer: str
    category: str
    summary: str
    text: list[str] = field(default_factory=list)
    """The document's text in reading order, a block or a table cell an entry."""
    headings: list[tuple[int, str]] = field(default_factory=list)
    tables: list[TableTruth] = field(default_factory=list)
    lists: list[list[tuple[int, str]]] = field(default_factory=list)
    ocr_text: list[str] = field(default_factory=list)
    """Text only in pixels: scored for a parse with OCR, excused for one without."""
    pictures: int | None = 0
    """Pictures a describer should be asked about; None where any count is fair."""
    expect: Expectation = "ok"
    structure: bool = True
    """Headings, lists and tables are scored; off where the PDF has none to score."""
    optional: list[str] = field(default_factory=list)
    """Text a parse may give or leave out: a drawn figure's labels, a form's values."""
    forbidden: list[str] = field(default_factory=list)
    """Strings that must not reach the index, such as a `javascript:` address."""

    @property
    def key(self) -> str:
        return f"{self.case}/{self.producer}"

    def expected(self, *, ocr: bool) -> Expectation:
        """What a parse with or without OCR must do with this PDF.

        A page that is only pixels may be refused or handed to the describer whole
        by a parse without OCR; with OCR it is to be read.
        """
        if self.expect != "ok":
            return self.expect
        if not self.text and not (ocr and self.ocr_text):
            return "any"
        return "ok"


def truth(spec: Spec, *, producer: str, category: str) -> Truth:
    """What any producer's PDF of `spec` should parse to."""
    result = Truth(case=spec.id, producer=producer, category=category, summary=spec.summary)
    pictures = 0
    for block in spec.blocks:
        if isinstance(block, Heading):
            result.text.append(plain(block.text))
            result.headings.append((block.level, plain(block.text)))
        elif isinstance(block, Paragraph):
            result.text.append(plain(block.text))
        elif isinstance(block, ListBlock):
            result.text.extend(plain(item.text) for item in block.items)
            result.lists.append([(item.depth, plain(item.text)) for item in block.items])
        elif isinstance(block, Table):
            if block.caption:
                result.text.append(plain(block.caption))
            rows = grid(block)
            result.text.extend(text for row in rows for text in row if text)
            result.tables.append(TableTruth(rows, grid(block, filled=True)))
        elif isinstance(block, Picture):
            pictures += 1
            if block.caption:
                result.text.append(plain(block.caption))
    result.pictures = pictures
    return result
