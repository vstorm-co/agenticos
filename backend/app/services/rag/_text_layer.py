"""A PyMuPDF page's text blocks rendered with the structure the PDF records.

`PyMuPDFParser` reads each text block as raw lines, spans and characters and
hands them here with what else the page records about its text (its
:class:`PageMarks`). :func:`render_blocks` returns each block's text in the page's
dialect:

- **Symbol fonts.** A span in `Symbol` or `SymbolMT` keeps its glyph codes in the
  private use area (U+F020-U+F0FF); one in `OpenSymbol` (LibreOffice's stand-in
  for a missing Symbol font) keeps them in ASCII. Both are mapped through Adobe's
  Symbol encoding (`symbol.txt`, vendored verbatim), so `m` in a Symbol font reads
  `µ` and `W` reads `Ω`. OpenSymbol's upper half is real Unicode and stays.
- **Headings** (markdown only) are never guessed from font sizes. In a tagged
  PDF whose structure tree names headings (`_structure`), a line drawn for an
  `H1`-`H6` element is a heading of that level, and the outline is not read.
  Otherwise they come from the document outline: an outline entry names the line
  it points at; that line and the ones after it in its block are the heading
  when their text equals the entry's title. An entry with no point, or none
  matching there, is the page's one line run equal to its title; with none or
  several there is no heading.
- **Emphasis** (markdown only): bold, italic and bold italic spans are `**`, `*`
  and `***` runs. Highlighted text is a `==` run: a highlight annotation, or a
  filled rectangle the page draws behind a line (`PageMarks.highlights` holds
  both). Text in a red or orange colour is a warning: bold, and led by `⚠ `. A
  run is written unmarked when its markers could not open and close it in
  CommonMark.
- **Bullets**: a line that is only a bullet glyph, followed on its baseline by
  the item's text, is a list item (`- ` in markdown, `• ` in text). A glyph is a
  bullet character, a Courier `o` (Word's second-level bullet) or a dingbat-font
  private-use code (Wingdings' squares and arrows). The lines after it stay in
  the item while they start at the item text's left edge. An item whose glyph
  sits right of the item before it is nested under that item, across blocks,
  until a block with no item ends the list.
- **Footnotes**: a superscript span that a link on the page covers is a
  reference, and the line the link points at starts its note. The note moves
  right after the block that first refers to it (`[^n]: text` in markdown,
  `[n] text` in text) and its number lines are dropped. A note the page's blocks
  do not hold stays where it is; its references still read `[n]`.
- **Web links** (markdown only): characters a web link's area covers are its
  label, `[label](url)`; consecutive characters with the same address are one
  link, across the lines of a block. Only `http`, `https` and `mailto` addresses
  up to 2048 characters are written (`_links.safe_url`); any other keeps its
  label alone.

Lines a block holds on one baseline are read left to right, whatever order the
exporter drew them in (Pages draws a footnote's text before its number). The
object replacement character an exporter writes for a picture is dropped.

The page marks are in the coordinates of the raw text (before the page's
rotation); the caller derotates them.
"""

import bisect
import colorsys
import itertools
import math
import re
import statistics
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field, replace
from functools import cache
from pathlib import Path
from typing import Literal, NotRequired, TypedDict

from markdown_it.common.utils import isMdAsciiPunct, isPunctChar, isWhiteSpace

from app.services.rag._blocks import PageDialect, escape_block_markup
from app.services.rag._geometry import Box, Point, as_box, centre, holds, meets
from app.services.rag._links import safe_url
from app.services.rag._structure import Heading as TaggedHeading


class RawChar(TypedDict):
    """A character of PyMuPDF's `rawdict` text."""

    c: str
    bbox: Sequence[float]
    origin: Sequence[float]


class RawSpan(TypedDict):
    """A span of PyMuPDF's `rawdict` text: characters in one font and style."""

    font: str
    flags: int
    color: NotRequired[int]
    """sRGB as `0xRRGGBB`; black when absent."""
    size: NotRequired[float]
    """Points; a span without one is never read as letter-spaced."""
    chars: list[RawChar]


class RawLine(TypedDict):
    """A line of PyMuPDF's `rawdict` text."""

    bbox: Sequence[float]
    spans: list[RawSpan]
    fragments: NotRequired[list[Sequence[float]]]
    """The boxes of the pieces `_stream_order` joined into this line, when it did."""
    dir: NotRequired[Sequence[float]]
    """The writing direction, `(1, 0)` for text read left to right."""


class RawBlock(TypedDict):
    """A text block of PyMuPDF's `rawdict` text."""

    bbox: Sequence[float]
    lines: list[RawLine]


@dataclass(frozen=True)
class OutlineEntry:
    """An outline (bookmark) entry pointing into the page; `point` is None when it names none."""

    level: int
    title: str
    point: Point | None


@dataclass(frozen=True)
class PageLink:
    """A link on the page into the document; `target` is None when it leads to another page."""

    source: Box
    target: Point | None


@dataclass(frozen=True)
class WebLink:
    """A link on the page to an address outside the document."""

    source: Box
    uri: str


@dataclass(frozen=True)
class PageMarks:
    """What a page records about its text besides the text itself."""

    outline: Sequence[OutlineEntry] = ()
    links: Sequence[PageLink] = ()
    highlights: Sequence[Box] = ()
    web_links: Sequence[WebLink] = ()
    headings: Sequence[TaggedHeading] | None = None
    """The headings the structure tree names on the page; None reads them from the outline."""
    bullets: Sequence[Box] = ()
    """Small shapes the page draws, any of which may be a list item's bullet (`_drawn_bullet`)."""


NO_MARKS = PageMarks()

SYMBOL_TABLE_URL = "https://www.unicode.org/Public/MAPPINGS/VENDORS/ADOBE/symbol.txt"
"""Where `symbol.txt`, Adobe's Symbol encoding to Unicode, was copied from, unchanged."""

SYMBOL_TABLE_SHA256 = "deb78ca840a429311939b9d165890873f71fb23ef223ceeb144a6c6d641a7e52"

# Adobe maps some codes to two characters and lists them in Unicode order; the
# first is taken. `mu` is listed as MICRO SIGN first, which is what a unit means.
_SYMBOL_OVERRIDES = {0x6D: "µ"}


def _read_symbol_table() -> dict[int, str]:
    table: dict[int, str] = {}
    for row in Path(__file__).with_name("symbol.txt").read_text(encoding="ascii").splitlines():
        if row and not row.startswith("#"):
            unicode_hex, code_hex = row.split("\t")[:2]
            table.setdefault(int(code_hex, 16), chr(int(unicode_hex, 16)))
    return table | _SYMBOL_OVERRIDES


SYMBOL_ENCODING = _read_symbol_table()
"""Adobe Symbol encoding code to the Unicode character it draws."""

_SUBSET_PREFIX = re.compile(r"[A-Z]{6}\+")


@cache
def _symbol_kind(font: str) -> Literal["private", "ascii"] | None:
    name = _SUBSET_PREFIX.sub("", font, count=1).split(",")[0]
    if name in ("Symbol", "SymbolMT"):
        return "private"
    if name == "OpenSymbol":
        return "ascii"
    return None


def symbol_char(font: str, char: str) -> str:
    """`char` as drawn by `font`: a Symbol-font glyph code becomes the character it shows."""
    kind = _symbol_kind(font)
    code = ord(char) if len(char) == 1 else -1
    if kind == "private" and 0xF020 <= code <= 0xF0FF:
        return SYMBOL_ENCODING.get(code - 0xF000, char)
    if kind == "ascii" and 0x20 <= code <= 0x7E:
        return SYMBOL_ENCODING[code]
    return char


def symbol_text(font: str, text: str) -> str:
    """`text` as drawn by `font` (:func:`symbol_char` per character)."""
    return "".join(symbol_char(font, char) for char in text) if _symbol_kind(font) else text


_BOLD, _ITALIC, _HIGHLIGHT, _WARNING = 1, 2, 4, 8
_SUPERSCRIPT_FLAG, _ITALIC_FLAG, _BOLD_FLAG = 1, 2, 16
_EMPHASIS = {_BOLD: "**", _ITALIC: "*", _BOLD | _ITALIC: "***"}
_BULLETS = frozenset(
    "\u2022\u25e6\u25aa\u25ab\u25cf\u25cb\u25a0\u25a1\u2023\u2043\u2219\u00b7\u2013\u2014"
)
"""Bullet glyphs: • ◦ ▪ ▫ ● ○ ■ □ ‣, hyphen bullet, ∙ ·, en and em dash. Not `*`, `†` or `§`."""
_DINGBAT_FONTS = ("Wingdings", "Webdings", "ZapfDingbats", "Dingbats")
"""Fonts whose private-use glyph codes are pictures: one alone before an item is its bullet."""
_NESTING = 2.0
"""Points a bullet glyph must sit right of the one before it to nest under that item."""
_ORDERED = re.compile(r"\s*(\d{1,3})([.)])(?:[ \t]+(?=\S)|\s*$)")
"""A numbered item's marker, `1.` or `1)`, and the space after it; or the marker alone."""
_INLINE_BULLET = re.compile(
    r"\s*[\u2022\u25e6\u25aa\u25ab\u25cf\u25cb\u25a0\u25a1\u2023\u2219][ \t]+(?=\S)"
)
"""A round or square bullet set in the line before its text, and the space after it.

Dashes and the middle dot are bullets only alone on their line: a wrapped line of
running text can start with them."""
_MARK_HEIGHT = 0.6
"""The share of its line's height a drawn bullet is at most."""
_MARK_CENTRE = 0.25
"""The share of its line's height a drawn bullet's middle may sit from the line's middle."""
_MARK_GAP = 2.5
"""Times its line's height a drawn bullet may end left of where the line starts."""
_WARNING_HUES = (345 / 360, 40 / 360)
"""Hues from red to orange, the colours a warning is printed in; blue and green are not."""
_PICTURE_PLACEHOLDER = "\ufffc"
_INVISIBLE = frozenset("\u200b\u2060\ufeff")
"""Zero-width space, word joiner and byte order mark: in a page's text, never on it.

Zero-width (non-)joiners stay: Persian and Indic spelling, and emoji, are written with them.
"""
_SOFT_HYPHEN = "\u00ad"
_HYPHENS = frozenset("\u2010\u00ad")
"""What a typesetter breaks a word with at a line's end: the hyphen, or the soft hyphen shown.

An ASCII `-` there is as often a compound's own (`self-` / `service`), so it stays.
"""
_TRACKED = 0.6
"""Ems of space between letters at most, for single letters in a row to be one spaced-out word."""
_NO_ADVANCE = 0.05
"""The share of the font's size a space moves the pen at most to be no word break."""
_TRACKED_RUN = 4
"""Single letters in a row before their spaces are read as letter spacing."""
_WORD_GAP = 1.5
"""Times the run's usual gap a gap must be to stay a space between spaced-out words."""
_REACH = 1.0
"""Points a link's box is widened by when matching the text it covers."""
_INDENT = 1.0
"""Points a list item's next line may start left of the item's text and stay in it."""
_LABEL = re.compile(r"[^\s\[\]^]+")
_TRAILING_HASHES = re.compile(r"#+$")


def _hsv(rgb: int) -> tuple[float, float, float]:
    red, green, blue = ((rgb >> shift) & 0xFF for shift in (16, 8, 0))
    return colorsys.rgb_to_hsv(red / 255, green / 255, blue / 255)


def warning_colour(rgb: int) -> bool:
    """Whether text in `rgb` (`0xRRGGBB`) reads as a warning: a strong red or orange."""
    hue, saturation, value = _hsv(rgb)
    return (
        saturation >= 0.5 and value >= 0.35 and (hue >= _WARNING_HUES[0] or hue <= _WARNING_HUES[1])
    )


def highlight_colour(rgb: int) -> bool:
    """Whether a fill in `rgb` (`0xRRGGBB`) is a highlighter's: light and coloured, not grey."""
    _, saturation, value = _hsv(rgb)
    return saturation >= 0.25 and value >= 0.6


@dataclass
class _Line:
    box: Box
    baseline: float
    font: str
    """The font of its first character, which a bullet glyph's line holds alone."""
    chars: list[str]
    styles: list[int]
    superscripts: list[tuple[int, int, Box]]
    links: list[int | None]
    """Per character, the index of the web link covering it."""
    drawn: tuple[Box, ...] = ()
    """The boxes of the pieces joined into this one, by `_stream_order` or `_dehyphenated`.

    Empty for a line drawn whole.
    """
    forward: bool = True
    """Drawn left to right; a line drawn at 180 degrees reads from its right edge."""

    @property
    def text(self) -> str:
        return "".join(self.chars)

    @property
    def parts(self) -> tuple[Box, ...]:
        """The boxes of the lines it was drawn as, which the structure tree's boxes name."""
        return self.drawn or (self.box,)

    @property
    def height(self) -> float:
        return self.box[3] - self.box[1]


_Key = tuple[int, int]
"""A line of the page: its block's index and its index in the block."""


def _line(raw: RawLine, highlights: Sequence[Box], web_links: Sequence[WebLink]) -> _Line | None:
    # A character's centre is inside a mark only when the mark overlaps its line, so
    # each line looks at those alone: a page's marks are the uploader's to multiply.
    area = as_box(raw["bbox"])
    highlights = [quad for quad in highlights if meets(quad, area)]
    near = [(k, w.source) for k, w in enumerate(web_links) if meets(w.source, area)]
    chars: list[str] = []
    styles: list[int] = []
    links: list[int | None] = []
    superscripts: list[tuple[int, int, Box]] = []
    edges: list[tuple[float, float, float]] = []
    """Per character, its left and right edge and its font's size."""
    origins: list[tuple[float, float]] = []
    baseline: float | None = None
    font = ""
    for span in raw["spans"]:
        flags = span["flags"]
        style = (
            (_BOLD if flags & _BOLD_FLAG else 0)
            | (_ITALIC if flags & _ITALIC_FLAG else 0)
            | (_WARNING if warning_colour(span.get("color", 0)) else 0)
        )
        start = len(chars)
        boxes: list[Box] = []
        for char in span["chars"]:
            if char["c"] == _PICTURE_PLACEHOLDER or char["c"] in _INVISIBLE:
                continue
            box = as_box(char["bbox"])
            boxes.append(box)
            edges.append((box[0], box[2], span.get("size", 0.0)))
            origins.append((char["origin"][0], char["origin"][1]))
            if baseline is None:
                baseline = char["origin"][1]
                font = span["font"]
            marked = any(holds(quad, centre(box)) for quad in highlights)
            links.append(next((k for k, source in near if holds(source, centre(box))), None))
            chars.append(symbol_char(span["font"], char["c"]))
            styles.append(style | (_HIGHLIGHT if marked else 0))
        if flags & _SUPERSCRIPT_FLAG and boxes:
            union = (
                min(b[0] for b in boxes),
                min(b[1] for b in boxes),
                max(b[2] for b in boxes),
                max(b[3] for b in boxes),
            )
            superscripts.append((start, len(chars), union))
    if baseline is None:
        return None
    drawn = tuple(as_box(piece) for piece in raw.get("fragments", ()))
    direction = raw.get("dir", (1.0, 0.0))
    line = _Line(
        as_box(raw["bbox"]),
        baseline,
        font,
        chars,
        styles,
        superscripts,
        links,
        drawn,
        forward=abs(direction[1]) < 1e-3 and direction[0] > 0,
    )
    gone = _soft_hyphens(chars) | _tracking(chars, edges) | _unadvanced(chars, origins, edges)
    return _without(line, gone)


def _unadvanced(
    chars: list[str], origins: list[tuple[float, float]], edges: list[tuple[float, float, float]]
) -> set[int]:
    """The spaces that do not move the pen: a zero-width space a writer drew as a space.

    PyMuPDF's own HTML writer sets U+200B, which its fonts lack, as a space glyph
    with no advance, so `pass​word` is drawn whole and extracted as `pass word`.
    """
    return {
        i
        for i in range(len(chars) - 1)
        if chars[i] == " "
        and chars[i + 1] != " "
        and math.dist(origins[i], origins[i + 1]) <= _NO_ADVANCE * edges[i][2]
    }


def _soft_hyphens(chars: list[str]) -> set[int]:
    """Soft hyphens that are not shown: all but one ending the line, which is its break."""
    end = len("".join(chars).rstrip())
    return {i for i, char in enumerate(chars) if char == _SOFT_HYPHEN and i != end - 1}


def _tracking(chars: list[str], edges: list[tuple[float, float, float]]) -> set[int]:
    """The spaces inside words set with letter spacing (`Q U A R T E R L Y`).

    A run of at least `_TRACKED_RUN` single letters, each space between them spanning
    no more than `_TRACKED` of the font's size, is a spaced-out heading; its spaces
    go, but for one `_WORD_GAP` times wider than the run's usual gap, which parts
    two of its words. Letters a table's columns set apart sit further than that.

    A word beside the run must sit further from it than that too: letter spacing
    widens the space before a word, so in `Vitamins A B C D E`, where `Vitamins`
    is as close to `A` as the letters are to each other, they are plain words.
    """

    def plain_neighbour(run: list[int], usual: float) -> bool:
        before = run[0] - 1
        while before >= 0 and chars[before] == " ":
            before -= 1
        after = run[-1] + 1
        while after < len(chars) and chars[after] == " ":
            after += 1
        gaps = []
        if before >= 0:
            gaps.append(edges[run[0]][0] - edges[before][1])
        if after < len(chars):
            gaps.append(edges[after][0] - edges[run[-1]][1])
        return any(gap <= _WORD_GAP * usual for gap in gaps)

    def single(i: int) -> bool:
        return (
            0 <= i < len(chars)
            and chars[i].isalpha()
            and (i == 0 or chars[i - 1] == " ")
            and (i == len(chars) - 1 or chars[i + 1] == " ")
        )

    spaced: set[int] = set()
    i = 0
    while i < len(chars):
        if not single(i):
            i += 1
            continue
        run = [i]
        while (
            single(run[-1] + 2)
            and edges[run[-1] + 2][0] - edges[run[-1]][1] <= _TRACKED * edges[run[-1]][2]
        ):
            run.append(run[-1] + 2)
        gaps = [edges[b][0] - edges[a][1] for a, b in itertools.pairwise(run)]
        usual = statistics.median(gaps) if gaps else 0.0
        if len(run) >= _TRACKED_RUN and not plain_neighbour(run, usual):
            spaced |= {
                a + 1
                for (a, _), gap in zip(itertools.pairwise(run), gaps, strict=True)
                if gap <= _WORD_GAP * usual
            }
        i = run[-1] + 1
    return spaced


def _without(line: _Line, gone: set[int]) -> _Line:
    """`line` without the characters at `gone`, which never take all of them.

    A soft hyphen ending the line stays, and a letter-spaced line keeps its letters.
    """
    if not gone:
        return line
    kept = [i for i in range(len(line.chars)) if i not in gone]

    def moved(index: int) -> int:
        # The characters kept before `index`: where it lands, as a range's start or end.
        return bisect.bisect_left(kept, index)

    return replace(
        line,
        chars=[line.chars[i] for i in kept],
        styles=[line.styles[i] for i in kept],
        links=[line.links[i] for i in kept],
        superscripts=[
            (moved(start), moved(end), box)
            for start, end, box in line.superscripts
            if moved(start) < moved(end)
        ],
    )


def _dehyphenated(lines: list[_Line | None]) -> list[_Line | None]:
    """A block's lines with each word a hyphen breaks at a line's end made whole again.

    A line ending in a letter and `_HYPHENS` and followed by one starting with a
    lowercase letter is that word broken by the typesetter (`neigh` and a hyphen, then `bouring`):
    the two become one line without the hyphen, so the word is indexed as it is
    searched for.
    """
    joined: list[_Line | None] = []
    for line in lines:
        before = joined[-1] if joined else None
        text = before.text.rstrip() if before is not None else ""
        if (
            before is None
            or line is None
            or len(text) < 2
            or text[-1] not in _HYPHENS
            or not text[-2].isalpha()
            or not line.text[:1].islower()
        ):
            joined.append(line)
            continue
        cut = len(text) - 1
        joined[-1] = replace(
            before,
            box=(
                min(before.box[0], line.box[0]),
                min(before.box[1], line.box[1]),
                max(before.box[2], line.box[2]),
                max(before.box[3], line.box[3]),
            ),
            chars=before.chars[:cut] + line.chars,
            styles=before.styles[:cut] + line.styles,
            links=before.links[:cut] + line.links,
            superscripts=[s for s in before.superscripts if s[1] <= cut]
            + [(start + cut, end + cut, box) for start, end, box in line.superscripts],
            drawn=before.parts + line.parts,
        )
    return joined


def _normal(text: str) -> str:
    return " ".join(text.split()).casefold()


def _same_baseline(a: _Line, b: _Line) -> bool:
    return abs(a.baseline - b.baseline) < min(a.height, b.height) / 2


@dataclass
class _Reference:
    key: _Key
    start: int
    end: int
    label: str
    note: _Key | None
    source: Box


PAGE_WORK = 1_000_000
"""Comparisons a page may spend matching its marks to its lines, in all.

Matching marks (highlights and web links, outline entries, tagged headings, note
links, drawn bullets, list numbers) to lines costs about their product, and an
upload can draw thousands of each on one page. A pass that would take the page
past this is skipped: its marks are not matched, and the text reads as it would
without them.
"""


@dataclass
class _Page:
    """The page's lines and what the marks made of them, decided before any block is written."""

    blocks: list[list[_Line | None]]
    urls: list[str | None] = field(default_factory=list)
    """Each web link's address as written, None when it is not written."""
    headings: dict[_Key, tuple[int, int]] = field(default_factory=dict)
    """A heading's first line, with the index past its last and its level."""
    in_heading: set[_Key] = field(default_factory=set)
    references: dict[_Key, list[_Reference]] = field(default_factory=dict)
    notes: dict[_Key, tuple[str, list[_Key]]] = field(default_factory=dict)
    """A moved note's first line, with its label and its lines."""
    moved: dict[int, list[_Key]] = field(default_factory=dict)
    """The notes written after each block, by the block's index."""
    dropped: set[_Key] = field(default_factory=set)
    levels: dict[_Key, int] = field(default_factory=dict)
    """How deep each list item nests, from 0, by the item's first line (`_item`)."""
    indents: dict[_Key, int] = field(default_factory=dict)
    """The spaces each item's markdown marker is indented by: its parents' marker widths."""
    bullets: Sequence[Box] = ()
    numbered: dict[_Key, tuple[int, float]] = field(default_factory=dict)
    """Each line that starts with a number: the number and where the line starts."""
    work: int = PAGE_WORK
    """The comparisons left of `PAGE_WORK`."""

    def afford(self, cost: int) -> bool:
        """Whether a pass of `cost` comparisons fits in the page's work, taken from it if so."""
        if cost > self.work:
            return False
        self.work -= cost
        return True

    @property
    def size(self) -> int:
        """How many lines the page holds."""
        return sum(line is not None for block in self.blocks for line in block)

    def lines(self) -> Iterator[tuple[_Key, _Line]]:
        for b, block in enumerate(self.blocks):
            for i, line in enumerate(block):
                if line is not None:
                    yield (b, i), line

    def line(self, key: _Key) -> _Line:
        found = self.blocks[key[0]][key[1]]
        assert found is not None  # Keys are only ever made for lines that exist.
        return found


def _anchor(page: _Page, point: Point) -> _Key | None:
    """The line an outline entry or a link points at.

    Exporters point a little left of a line and a little off its top, so the line
    is the one whose top is nearest the point, less than half its height away,
    with the point inside its horizontal extent widened by half its height.
    """
    best: tuple[float, _Key] | None = None
    for key, line in page.lines():
        half = line.height / 2
        gap = abs(line.box[1] - point[1])
        inside = gap < half and line.box[0] - half <= point[0] <= line.box[2] + half
        if inside and (best is None or gap < best[0]):
            best = (gap, key)
    return None if best is None else best[1]


def _title_run(page: _Page, key: _Key, title: str) -> int | None:
    """The index past the last line of the run from `key` whose text is `title`, if there is one."""
    block = page.blocks[key[0]]
    joined = ""
    for i in range(key[1], len(block)):
        line = block[i]
        if line is None or (key[0], i) in page.in_heading:
            return None
        joined = _normal(f"{joined} {line.text}")
        if joined == title:
            return i + 1
        if not title.startswith(joined):
            return None
    return None


def _find_headings(page: _Page, outline: Sequence[OutlineEntry]) -> None:
    size = page.size
    for entry in outline:
        title = _normal(entry.title)
        # The anchor and the search each look at every line; a run from a line
        # reads on while its words are the title's.
        if not title or not page.afford(size * (2 + title.count(" "))):
            continue
        found: tuple[_Key, int] | None = None
        if entry.point is not None and (anchor := _anchor(page, entry.point)) is not None:
            end = _title_run(page, anchor, title)
            found = None if end is None else (anchor, end)
        if found is None:
            runs = [(key, end) for key, _ in page.lines() if (end := _title_run(page, key, title))]
            found = runs[0] if len(runs) == 1 else None
        if found is not None:
            (b, i), end = found
            page.headings[(b, i)] = (end, max(1, min(entry.level, 3)))
            page.in_heading.update((b, k) for k in range(i, end))


def _find_tagged_headings(page: _Page, headings: Sequence[TaggedHeading]) -> None:
    """Mark the lines drawn for each heading the structure tree names, at its level.

    A line is the heading's when the centre of a line it was drawn as lies in one of
    the heading's line boxes: a word hyphenated over two lines is one line here, and
    the tree names the two. Consecutive lines of one block are one heading; a
    heading whose lines fall in two blocks is one heading in each.
    """
    drawn = sum(len(line.parts) for _, line in page.lines())
    for heading in headings:
        if not page.afford(drawn * len(heading.lines)):
            continue
        keys = [
            key
            for key, line in page.lines()
            if key not in page.in_heading
            and any(
                holds(box, centre(part), _REACH) for box in heading.lines for part in line.parts
            )
        ]
        runs: list[list[_Key]] = []
        for key in keys:
            if runs and runs[-1][-1] == (key[0], key[1] - 1):
                runs[-1].append(key)
            else:
                runs.append([key])
        for run in runs:
            b, first = run[0]
            page.headings[(b, first)] = (run[-1][1] + 1, min(heading.level, 6))
            page.in_heading.update(run)


def _find_notes(page: _Page, links: Sequence[PageLink]) -> None:
    size = page.size
    raised = sum(len(line.superscripts) for _, line in page.lines())
    # At most one note mark per raised text: each is held against the links, the
    # other marks and the page's lines; each link, then, against the marks and lines.
    if not page.afford(
        raised * (len(links) + 2 * raised + 3 * size) + len(links) * (raised + size)
    ):
        return
    marks: list[tuple[_Key, int, int, str, PageLink]] = []
    for key, line in page.lines():
        for start, end, box in line.superscripts:
            link = next((k for k in links if holds(k.source, centre(box), _REACH)), None)
            label = line.text[start:end].strip()
            if link is not None and _LABEL.fullmatch(label):
                marks.append((key, start, end, label, link))
    for key, start, end, label, link in marks:
        # A note's own number linking back to the earlier mark that cites it is no
        # reference: it stays the note's text, whose label is taken off when it moves.
        if link.target is not None and any(
            (other_key, other_start) < (key, start) and holds(other.source, link.target, _REACH)
            for other_key, other_start, _, _, other in marks
        ):
            continue
        note = None if link.target is None else _anchor(page, link.target)
        if note is not None:
            note = _note_text(page, note)
            if note == key or note in page.in_heading:
                note = None
        page.references.setdefault(key, []).append(
            _Reference(key, start, end, label, note, link.source)
        )
    targets = {ref.note for refs in page.references.values() for ref in refs if ref.note}
    starts = {target: _number_start(page, target) for target in targets}
    for refs in page.references.values():
        for ref in refs:
            if ref.note is None or ref.note in page.notes:
                continue
            b, i = ref.note
            block = page.blocks[b]
            end = min([starts[t][1] for t in targets if t[0] == b and t[1] > i] + [len(block)])
            # A line starting left of the note's text is the next note's number.
            left = page.line(ref.note).box[0] - _INDENT
            end = next(
                (k for k in range(i + 1, end) if (ln := block[k]) is not None and ln.box[0] < left),
                end,
            )
            lines = [(b, k) for k in range(i, end) if block[k] is not None]
            page.notes[ref.note] = (ref.label, lines)
            page.moved.setdefault(ref.key[0], []).append(ref.note)
            page.dropped.update(lines)
            page.dropped.update((b, k) for k in range(starts[ref.note][1], i))
    # The note numbers link back to their references; once a note moved they are noise.
    moved_sources = [
        ref.source for refs in page.references.values() for ref in refs if ref.note in page.notes
    ]
    for link in links:
        if link.target is None or not any(holds(s, link.target, _REACH) for s in moved_sources):
            continue
        page.dropped.update(
            key
            for key, line in page.lines()
            if key not in page.in_heading and holds(link.source, centre(line.box), _REACH)
        )


def _note_text(page: _Page, target: _Key) -> _Key:
    """The note's text line when a link points at its number: the last line on its baseline.

    An exporter may point the link at the number drawn before the note rather than at
    its text; the note's indent, and so where it ends, is the text's.
    """
    b, i = target
    block = page.blocks[b]
    while (
        i + 1 < len(block)
        and (nxt := block[i + 1]) is not None
        and (here := block[i]) is not None
        and _same_baseline(nxt, here)
        and nxt.box[0] > here.box[0]
    ):
        i += 1
    return (b, i)


def _number_start(page: _Page, target: _Key) -> _Key:
    """The first line before `target`, on its baseline, that leads it in its block (its number)."""
    b, i = target
    note = page.line(target)
    k = i
    while k > 0 and (line := page.blocks[b][k - 1]) is not None and _same_baseline(line, note):
        k -= 1
    return (b, k)


def _escape_inline(text: str) -> str:
    return re.sub(r"([\\`*_])", r"\\\1", text)


def _punctuation(char: str) -> bool:
    return isMdAsciiPunct(ord(char)) or isPunctChar(char)


def _space(char: str) -> bool:
    return isWhiteSpace(ord(char))


def _can_open(before: str, first: str) -> bool:
    """Whether a `*` run between `before` and `first` is left-flanking (CommonMark)."""
    return not (
        _space(first) or (_punctuation(first) and not (_space(before) or _punctuation(before)))
    )


def _can_close(last: str, after: str) -> bool:
    """Whether a `*` run between `last` and `after` is right-flanking (CommonMark)."""
    return not (_space(last) or (_punctuation(last) and not (_space(after) or _punctuation(after))))


_Piece = tuple[int, str, str | None]
"""Text, its style bits and its link's address; style -1 is markup written as it is."""


@dataclass
class _Run:
    style: int
    text: str
    url: str | None = None


def _pieces(page: _Page, key: _Key, dialect: PageDialect, start: int = 0) -> list[_Piece]:
    """A line from character `start` as styled text, its footnote references in `dialect`."""
    line = page.line(key)
    refs = {ref.start: ref for ref in page.references.get(key, [])}
    pieces: list[_Piece] = []
    style = 0
    link: int | None = None
    i = start
    while i < len(line.chars):
        if i in refs:
            ref = refs[i]
            label = page.notes[ref.note][0] if ref.note in page.notes else ref.label
            moved = ref.note in page.notes and dialect == "markdown"
            pieces.append((-1, f"[^{label}]" if moved else f"[{label}]", None))
            link = None
            i = ref.end
            continue
        char = line.chars[i]
        # A space takes the style and link before it, so it never splits a run.
        if not (char.isspace() and i):
            style, link = line.styles[i], line.links[i]
        url = None if link is None else page.urls[link]
        if pieces and pieces[-1][0] == style and pieces[-1][2] == url:
            pieces[-1] = (style, pieces[-1][1] + char, url)
        else:
            pieces.append((style, char, url))
        i += 1
    return pieces


def _inline(lines: list[list[_Piece]]) -> list[str]:
    """Lines of styled pieces as markdown lines, emphasis carried across line breaks."""
    runs: list[_Run] = []
    current: str | None = None
    opened = 0
    tail = ""
    # A link's closing run index to its opening one.
    links: dict[int, int] = {}

    def close_link(url: str) -> str:
        # A space takes the link before it, so the label's trailing space moves past the link.
        label = runs[-1]
        core = label.text.rstrip()
        moved = label.text[len(core) :]
        label.text = core
        links[len(runs)] = opened
        runs.append(_Run(-1, f"]({url})"))
        return moved

    for n, pieces in enumerate(lines):
        if n:
            if runs and runs[-1].style >= 0:
                runs[-1].text += "\n"
            else:
                runs.append(_Run(0, "\n"))
        for style, text, url in pieces:
            if url != current:
                if current is not None:
                    tail = close_link(current)
                if url is not None:
                    opened = len(runs)
                    runs.append(_Run(-1, "["))
                current = url
            text, tail = tail + text, ""
            if style >= 0 and runs and runs[-1].style == style and runs[-1].url == url:
                runs[-1].text += text
            else:
                runs.append(_Run(style, text, url))
    if current is not None:
        close_link(current)
    styles = [run.style for run in runs]
    # A footnote reference or a link's bracket inside highlighted text keeps the highlight open.
    marked = [style > 0 and bool(style & _HIGHLIGHT) for style in styles]
    lit = [
        marked[n] or (styles[n] < 0 and 0 < n < len(runs) - 1 and marked[n - 1] and marked[n + 1])
        for n in range(len(runs))
    ]
    # The highlight opens and closes on the same side of a link's brackets, never across one.
    for closing, opening in links.items():
        lit[closing] = lit[opening]
    warned = [style > 0 and bool(style & _WARNING) for style in styles]
    fragments: list[tuple[bool, str]] = []  # (is markup, text)
    written = " "
    for n, run in enumerate(runs):
        style, text = run.style, run.text
        lead, trail = text[: len(text) - len(text.lstrip())], text[len(text.rstrip()) :]
        core = text.strip()
        before = lead[-1:] or written[-1:]
        after = trail[:1] or (runs[n + 1].text[:1] if n + 1 < len(runs) else "") or " "
        emphasis = style & (_BOLD | _ITALIC) | (_BOLD if warned[n] else 0)
        marker = _EMPHASIS.get(emphasis, "") if style > 0 else ""
        worded = any(not _punctuation(c) and not _space(c) for c in core)
        if not worded:
            marker = ""
        escaped = _escape_inline(core) if marker else core
        if worded and warned[n] and not (n and warned[n - 1]):
            escaped = f"⚠ {escaped}"
        if marker and (
            before in "*\\"
            or after == "*"
            or not _can_open(before, escaped[0])
            or not _can_close(escaped[-1], after)
        ):
            marker, escaped = "", core
        if run.url is not None:
            # A bracket would end the label; backslashes are escaped first so none pairs with one.
            plain = escaped if marker else core.replace("\\", "\\\\")
            escaped = re.sub(r"([\[\]])", r"\\\1", plain)
        opens = lit[n] and (n == 0 or not lit[n - 1])
        closes = lit[n] and (n == len(runs) - 1 or not lit[n + 1])
        parts = [
            (False, lead),
            (True, ("==" if opens else "") + marker),
            (style < 0, escaped),
            (True, marker + ("==" if closes else "")),
            (False, trail),
        ]
        for markup, part in parts:
            if part:
                fragments.append((markup, part))
                written = part
    out: list[str] = []
    starts = True
    for markup, text in fragments:
        for k, part in enumerate(text.split("\n")):
            if k:
                out.append("")
                starts = True
            if not part:
                continue
            if starts and not markup:
                part = escape_block_markup(part)
            out[-1:] = [(out[-1] if out else "") + part]
            starts = False
    return [line.rstrip() for line in out if line.strip()]


def _plain(page: _Page, keys: list[_Key], start: int = 0) -> list[str]:
    return [
        "".join(text for _, text, _ in _pieces(page, key, "text", start if k == 0 else 0))
        for k, key in enumerate(keys)
    ]


def _paragraph(page: _Page, keys: list[_Key], dialect: PageDialect, start: int = 0) -> list[str]:
    """The lines at `keys` written in `dialect`, the first from its character `start`."""
    if dialect == "text":
        return _plain(page, keys, start)
    return _inline(
        [_pieces(page, key, dialect, start if k == 0 else 0) for k, key in enumerate(keys)]
    )


def _bullet_glyph(line: _Line) -> bool:
    """Whether the line is a bullet glyph alone: a bullet, a Courier `o`, or a dingbat."""
    text = line.text.strip()
    if text in _BULLETS:
        return True
    if text == "o":
        return "Courier" in line.font
    return (
        len(text) == 1
        and 0xF020 <= ord(text) <= 0xF0FF
        and any(name in line.font for name in _DINGBAT_FONTS)
    )


@dataclass(frozen=True)
class _Item:
    """A list item starting at a line: where its text starts and how it is marked."""

    first: int
    """The block's index of the item's first line of text."""
    left: float
    """Where its bullet or number starts, which says how deep it nests."""
    marker: str = ""
    """The number as written (`3.`, `3)`); a bullet's is empty."""
    skip: int = 0
    """Characters of the first line that are the number and the space after it."""


def _glyph_item(page: _Page, block: int, i: int) -> _Item | None:
    """A bullet glyph or a number alone on line `i`, its item's text following on its baseline.

    Word and LibreOffice set a list's bullet or number apart from the item's text.
    A number needs a neighbour like any numbered item (`_continued`).
    """
    lines = page.blocks[block]
    glyph = lines[i]
    if glyph is None or i + 1 >= len(lines):
        return None
    number = _numbered(glyph)
    alone = number is not None and number[2] == len(glyph.text)
    if not (_bullet_glyph(glyph) or (alone and _continued(page, (block, i)))):
        return None
    text = lines[i + 1]
    if (
        text is not None
        and (block, i + 1) not in page.dropped
        and (block, i + 1) not in page.in_heading
        and _same_baseline(glyph, text)
        and text.box[0] >= glyph.box[2] - _INDENT
    ):
        return _Item(i + 1, glyph.box[0], number[1] if number is not None and alone else "")
    return None


def _drawn_bullet(page: _Page, line: _Line) -> Box | None:
    """A shape the page draws as the line's bullet: small, just left of it, on its middle.

    Chrome draws a list's discs, circles and squares as paths, not as characters.
    """
    middle = (line.box[1] + line.box[3]) / 2
    for mark in page.bullets:
        if (
            mark[3] - mark[1] <= _MARK_HEIGHT * line.height
            and abs((mark[1] + mark[3]) / 2 - middle) <= _MARK_CENTRE * line.height
            and line.box[0] - _MARK_GAP * line.height <= mark[2] <= line.box[0]
        ):
            return mark
    return None


def _numbered(line: _Line) -> tuple[int, str, int] | None:
    """A line's number, its marker and the characters they take, when it starts with one."""
    found = _ORDERED.match(line.text)
    if found is None:
        return None
    return int(found.group(1)), found.group(1) + found.group(2), found.end()


def _continued(page: _Page, key: _Key) -> bool:
    """Whether the numbered line at `key` has a line numbered one before or after it in its column.

    A line that merely starts with a number (`12. The next`, wrapped from the line
    above) has none, so it stays text.
    """
    if key not in page.numbered:
        return False  # The page could not afford to look (`PAGE_WORK`).
    number, left = page.numbered[key]
    return any(
        other != key and abs(near - number) == 1 and abs(start - left) <= _NESTING
        for other, (near, start) in page.numbered.items()
    )


def _numbered_item(page: _Page, block: int, i: int) -> _Item | None:
    """Line `i` when it starts with a number, then its text, and the page continues the count."""
    line = page.line((block, i))
    found = _numbered(line)
    if found is None or found[2] == len(line.text) or not _continued(page, (block, i)):
        return None
    return _Item(i, line.box[0], found[1], found[2])


def _inline_bullet(line: _Line, i: int) -> _Item | None:
    """Line `i` when it starts with a round or square bullet and then its text."""
    found = _INLINE_BULLET.match(line.text)
    return None if found is None else _Item(i, line.box[0], "", found.end())


def _item(page: _Page, block: int, i: int) -> _Item | None:
    """The list item starting at line `i` of the block, if one does.

    A bullet glyph or a number with the text after it on its baseline, a line that
    starts with a bullet, a line with a drawn bullet before it, or a numbered line;
    never a dropped line or a heading's.
    """
    line = page.blocks[block][i]
    if line is None or (block, i) in page.dropped or (block, i) in page.in_heading:
        return None
    found = _glyph_item(page, block, i) or _inline_bullet(line, i)
    if found is None and (mark := _drawn_bullet(page, line)) is not None:
        found = _Item(i, mark[0])
    return found or _numbered_item(page, block, i)


def _find_levels(page: _Page) -> None:
    """How deep each list item nests: under the item before it when its bullet sits further right.

    Items are read in page order across blocks; a block that holds text but no
    item ends the list, and the next item starts at the top level again, as does
    one that does not start below the item before it: it is another column's list,
    since a nested item sits under its parent. A nested item's markdown indent is
    the width of its parents' markers, `- ` or `12. `, as CommonMark nests a list
    item under the text of its parent.
    """
    stack: list[tuple[float, int]] = []
    last: _Line | None = None
    for b, block in enumerate(page.blocks):
        items = [(i, item) for i in range(len(block)) if (item := _item(page, b, i)) is not None]
        if not items:
            if any(line is not None and line.text.strip() for line in block):
                stack.clear()
            continue
        for i, item in items:
            line = page.line((b, i))
            if last is not None and line.baseline <= last.baseline:
                stack.clear()
            last = line
            while stack and item.left < stack[-1][0] - _NESTING:
                stack.pop()
            if stack and item.left <= stack[-1][0] + _NESTING:
                stack.pop()
            stack.append((item.left, len(item.marker or "-") + 1))
            page.levels[(b, i)] = len(stack) - 1
            page.indents[(b, i)] = sum(width for _, width in stack[:-1])


def _render_block(page: _Page, b: int, dialect: PageDialect) -> str:
    lines = page.blocks[b]
    units: list[str] = []
    listed: set[int] = set()
    paragraph: list[_Key] = []
    items: list[str] = []

    def close() -> None:
        if paragraph:
            units.append("\n".join(_paragraph(page, paragraph, dialect)))
            paragraph.clear()
        if items:
            listed.add(len(units))
            units.append("\n".join(items))
            items.clear()

    i = 0
    while i < len(lines):
        key = (b, i)
        if lines[i] is None or key in page.dropped:
            close()
            i += 1
        elif key in page.headings and dialect == "markdown":
            close()
            end, level = page.headings[key]
            # Through the inline writer, so a link in the heading keeps its address;
            # emphasis is left out, as the heading's level already sets it apart.
            plain = [
                [(min(style, 0), text, url) for style, text, url in _pieces(page, (b, k), dialect)]
                for k in range(i, end)
            ]
            text = " ".join(" ".join(line.split()) for line in _inline(plain))
            units.append(
                f"{'#' * level} {_TRAILING_HASHES.sub(lambda m: m.group(0)[:-1] + '\\#', text)}"
            )
            i = end
        elif (item := _item(page, b, i)) is not None:
            if paragraph:
                close()
            # A number in the line (`skip`) starts it, so wrapped lines sit past it; a
            # number set apart leaves `first` at the text, where they align.
            inline_number = bool(item.marker and item.skip)
            left = page.line((b, item.first)).box[0] + (_NESTING if inline_number else 0.0)
            end = item.first + 1
            while (
                end < len(lines)
                and (line := lines[end]) is not None
                and (b, end) not in page.dropped
                and (b, end) not in page.in_heading
                and _item(page, b, end) is None
                and line.box[0] >= left - _INDENT
            ):
                end += 1
            keys = [(b, k) for k in range(item.first, end)]
            body = _paragraph(page, keys, dialect, item.skip)
            if dialect == "markdown":
                marker = item.marker or "-"
                indent = " " * page.indents.get((b, i), 0)
                hang = " " * (len(marker) + 1)
                items.append(f"{indent}{marker} " + f"\n{indent}{hang}".join(body))
            else:
                indent = "  " * page.levels.get((b, i), 0)
                marker = item.marker or "•"
                items.append(f"{indent}{marker} " + "\n".join(line.strip() for line in body))
            i = end
            if not (i < len(lines) and _item(page, b, i) is not None):
                close()
        else:
            paragraph.append(key)
            i += 1
    close()
    for note in page.moved.get(b, []):
        label, keys = page.notes[note]
        body = [line.strip() for line in _paragraph(page, keys, dialect)]
        if body and body[0].startswith(f"{label} "):
            body[0] = body[0][len(label) + 1 :].lstrip()
        if dialect == "markdown":
            units.append(f"[^{label}]: " + "\n    ".join(body))
        else:
            units.append(f"[{label}] " + "\n".join(body))
    # A nested item keeps the indent that nests it; any other unit starts at the margin.
    return "\n\n".join(
        unit.rstrip() if k in listed else unit.strip()
        for k, unit in enumerate(units)
        if unit.strip()
    )


def _left_to_right(lines: list[_Line | None]) -> list[_Line | None]:
    """A block's lines with each run sharing a baseline ordered by where it starts.

    Only runs drawn left to right: text at 180 degrees reads from right to left in
    page coordinates and is kept in the order it was drawn, as `_stream_order`
    keeps it (Codex on #3959).
    """
    ordered = list(lines)
    start = 0
    while start < len(ordered):
        first = ordered[start]
        end = start + 1
        if first is not None:
            run = [first]
            while end < len(ordered) and (line := ordered[end]) is not None:
                if not _same_baseline(first, line):
                    break
                run.append(line)
                end += 1
            if all(found.forward for found in run):
                ordered[start:end] = sorted(run, key=lambda found: found.box[0])
        start = end
    return ordered


def render_blocks(
    blocks: Sequence[RawBlock], marks: PageMarks = NO_MARKS, dialect: PageDialect = "markdown"
) -> list[str]:
    """Each text block's text in `dialect`, in the order given.

    Args:
        blocks: The page's text blocks the caller writes, in its reading order. A
            footnote is moved only between these blocks: a note or a reference in
            text the caller writes some other way (a table's cells) stays put.
        marks: The page's outline entries, links, web links and highlights, derotated.
        dialect: `markdown` writes headings, emphasis, list items and footnotes
            as CommonMark, with every line that would open other structure
            escaped; `text` writes list bullets and footnotes as plain text.

    Returns:
        One string per block, `""` for a block left with no text; a moved note
        is in the string of the block that first refers to it.
    """
    work = PAGE_WORK
    highlights, web_links = marks.highlights, marks.web_links
    cost = sum(len(block["lines"]) for block in blocks) * (len(highlights) + len(web_links))
    if cost > work:
        highlights, web_links = (), ()
    else:
        work -= cost
    page = _Page(
        [
            _dehyphenated(
                _left_to_right([_line(ln, highlights, web_links) for ln in block["lines"]])
            )
            for block in blocks
        ],
        [safe_url(link.uri) for link in web_links],
        work=work,
    )
    if page.afford(page.size * len(marks.bullets)):
        page.bullets = marks.bullets
    if marks.headings is None:
        _find_headings(page, marks.outline)
    else:
        _find_tagged_headings(page, marks.headings)
    _find_notes(page, marks.links)
    for key, line in page.lines():
        if (found := _numbered(line)) is not None:
            page.numbered[key] = (found[0], line.box[0])
    # Each numbered line looks for its neighbour among them all (`_continued`).
    if not page.afford(len(page.numbered) ** 2):
        page.numbered.clear()
    _find_levels(page)
    return [_render_block(page, b, dialect) for b in range(len(blocks))]
