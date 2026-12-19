"""Running headers and footers: text a document repeats at the edge of its pages.

One rule for every parser that reports where its text sits (PyMuPDF and
LiteParse); only taking the found text out of a page is the parser's own. A
parser hands each page's text items with their vertical extent, and gets back the
items to drop.

The rule, over the items grouped into rows:

- A row is a candidate when it starts in the top or bottom 15% of its page.
- Candidates are the same running line when their text is equal, or when it
  differs in one number only and that number is the page's: the page label the
  document declares, else the page's position plus one constant offset. So
  "Spring Forum 2026 - page 3" runs, while "Day 1 - 13 May" over "Day 2 - 14 May"
  (two numbers change) and "doors open 08:30" over "doors open 09:00" do not.
- A line runs when it is on at least 70% of the pages with text, or of the odd
  or the even ones (a book's alternating headers), in a document of three pages
  or more.
- On a page, rows are peeled from each edge inward while they run: a running row
  with a page's own text between it and the edge is that page's text and stays.
- The first page a running line is peeled from keeps it, so a name that only a
  running header carries stays in the document once. A line that is nothing but
  its page number is dropped everywhere: it carries nothing to keep.
- A page that is not upright is neither read nor changed.
"""

import re
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from itertools import takewhile
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from liteparse.types import ParsedPage

_MARGIN_SHARE = 0.15
_MIN_PAGES = 3
_SHARE = 0.7
_MAX_LENGTH = 200
_NUMBER = re.compile(r"\d+")
_WORD = re.compile(r"[^\W\d_]")


@dataclass(frozen=True)
class TextItem:
    """One piece of a page's text and where it sits, top-left origin."""

    text: str
    x: float
    top: float
    bottom: float


@dataclass(frozen=True)
class PageText:
    """A page as the rule reads it."""

    height: float
    items: Sequence[TextItem]
    label: str | None = None
    """The page label the document declares ("7", "iv"), if any."""
    upright: bool = True


@dataclass
class _Row:
    page: int
    items: list[int]
    text: str
    top: float
    bottom: float
    band: str = ""
    identity: tuple[str, str] | None = field(default=None)


def running_items(pages: Sequence[PageText]) -> list[set[int]]:
    """For each page, the indexes of its items that are running headers or footers to drop."""
    dropped: list[set[int]] = [set() for _ in pages]
    if len(pages) < _MIN_PAGES:
        return dropped
    rows = [_rows(index, page) if page.upright else [] for index, page in enumerate(pages)]
    candidates = [row for page_rows in rows for row in page_rows if row.band]
    running = _running(candidates, pages, [bool(page_rows) for page_rows in rows])
    kept: set[tuple[str, str]] = set()
    for page_rows in rows:
        for row in _peeled(page_rows, running):
            assert row.identity is not None  # Peeled rows are running, so identified.
            if row.identity not in kept and _WORD.search(_NUMBER.sub("", row.text)):
                kept.add(row.identity)
                continue
            kept.add(row.identity)
            dropped[row.page].update(row.items)
    return dropped


def _rows(index: int, page: PageText) -> list[_Row]:
    """The page's items grouped into rows, top to bottom, each read left to right.

    An item starts a new row when its centre lies below the bottom of every item
    already in the current row.
    """
    order = sorted(
        (i for i, item in enumerate(page.items) if item.text.strip()),
        key=lambda i: ((page.items[i].top + page.items[i].bottom) / 2, page.items[i].x),
    )
    groups: list[list[int]] = []
    bottom = 0.0
    for i in order:
        item = page.items[i]
        if groups and (item.top + item.bottom) / 2 <= bottom:
            groups[-1].append(i)
            bottom = max(bottom, item.bottom)
        else:
            groups.append([i])
            bottom = item.bottom
    rows: list[_Row] = []
    for group in groups:
        group.sort(key=lambda i: page.items[i].x)
        text = " ".join(page.items[i].text.strip() for i in group)
        top = min(page.items[i].top for i in group)
        row = _Row(index, group, text, top, max(page.items[i].bottom for i in group))
        if page.height and len(text) < _MAX_LENGTH:
            share = top / page.height
            row.band = (
                "top" if share < _MARGIN_SHARE else "bottom" if share > 1 - _MARGIN_SHARE else ""
            )
        rows.append(row)
    return rows


def _running(
    candidates: Sequence[_Row], pages: Sequence[PageText], with_text: Sequence[bool]
) -> set[tuple[str, str]]:
    """The identities of the running lines; sets each candidate's `identity`."""
    groups: dict[tuple[str, str], list[_Row]] = defaultdict(list)
    for row in candidates:
        groups[row.band, _NUMBER.sub("#", row.text)].append(row)
    for (band, shape), rows in groups.items():
        paged = _paged(rows, pages)
        for position, row in enumerate(rows):
            row.identity = (band, shape) if position in paged else (band, row.text)
    pages_of: dict[tuple[str, str], set[int]] = defaultdict(set)
    for row in candidates:
        assert row.identity is not None  # Set just above for every candidate.
        pages_of[row.identity].add(row.page)
    textual = [index for index, has in enumerate(with_text) if has]
    return {identity for identity, on in pages_of.items() if _often(on, textual)}


def _paged(rows: Sequence[_Row], pages: Sequence[PageText]) -> set[int]:
    """The positions in `rows`, one text shape, of those that differ in nothing but the page's number.

    Only one number of the shape may change between them. It must be the label
    the page declares, where every page declares a number; else the page's
    position plus an offset, the one most of the rows share.
    """
    numbers = [[int(found) for found in _NUMBER.findall(row.text)] for row in rows]
    varying = [
        position
        for position in range(len(numbers[0]))
        if len({row_numbers[position] for row_numbers in numbers}) > 1
    ]
    if len(varying) != 1:
        return set()
    values = [row_numbers[varying[0]] for row_numbers in numbers]
    labels = [pages[row.page].label for row in rows]
    if all(label and label.isdigit() for label in labels):
        return {
            position
            for position, (value, label) in enumerate(zip(values, labels, strict=True))
            if value == int(label or 0)
        }
    offsets = [value - row.page for value, row in zip(values, rows, strict=True)]
    common = max(set(offsets), key=offsets.count)
    return {position for position, offset in enumerate(offsets) if offset == common}


def _often(on: set[int], textual: Sequence[int]) -> bool:
    """Whether a line on pages `on` is on enough of the pages with text, or of their odd or even ones."""
    if len(on) < 2:
        return False
    odd = [index for index in textual if index % 2 == 0]
    even = [index for index in textual if index % 2 == 1]
    for pages in (textual, odd, even):
        if len(pages) >= 2 and len(on & set(pages)) >= _SHARE * len(pages):
            return True
    return False


def _peeled(rows: Sequence[_Row], running: set[tuple[str, str]]) -> list[_Row]:
    """The running rows of one page reached from its top and bottom edges without crossing its text."""
    peeled: list[_Row] = []
    for band, ordered in (("top", rows), ("bottom", list(reversed(rows)))):
        for row in ordered:
            if row.band != band or row.identity not in running:
                break
            peeled.append(row)
    return peeled


def liteparse_page(page: ParsedPage) -> PageText:
    """A LiteParse page as the rule reads it.

    A turned page reports its items in a frame its height does not describe, so
    a page with a rotated item, or one reaching past its bottom, is not upright.
    """
    items = [TextItem(item.text, item.x, item.y, item.y + item.height) for item in page.text_items]
    upright = all(not item.rotation for item in page.text_items) and all(
        item.bottom <= page.height + 1 for item in items
    )
    return PageText(page.height, items, page.page_label, upright)


def markdown_without(page: ParsedPage, dropped: set[int]) -> str:
    """`page.markdown` without the `dropped` items at the start and end of the page.

    The markdown is LiteParse's layout blocks, one paragraph each, in order. From
    each end, a block made only of dropped items leaves; a block that starts (or,
    from the end, finishes) with them loses that text and the walk stops; a
    picture or a rule is stepped over. A paragraph whose words are not its block's
    stops the walk too, so nothing is taken out that cannot be matched exactly.
    """
    paragraphs = page.markdown.split("\n\n")
    blocks = page.blocks or []
    if not dropped or len(paragraphs) != len(blocks):
        return page.markdown
    texts = [item.text for item in page.text_items]
    gone: set[int] = set()
    for order in (range(len(blocks)), range(len(blocks) - 1, -1, -1)):
        for index in order:
            block = blocks[index]
            if index in gone:
                break
            if block.kind in ("figure", "rule"):
                continue
            items = block.text_item_indices
            words = "".join(texts[i] for i in items)
            if not items or _plain(paragraphs[index]) != _plain(words):
                break
            if all(i in dropped for i in items):
                gone.add(index)
                continue
            front = order.step == 1
            edge = items if front else list(reversed(items))
            taken = [texts[i] for i in takewhile(lambda i: i in dropped, edge)]
            if taken:
                paragraphs[index] = _trimmed(paragraphs[index], taken, front=front)
            break
    return "\n\n".join(paragraph for index, paragraph in enumerate(paragraphs) if index not in gone)


def text_without(
    text: str, page: PageText, dropped: set[int], *, skip: Callable[[str], bool]
) -> str:
    """A text page without the rows of `dropped` items at its start and end.

    The rows are matched to the page's first and last lines by their words; a
    blank line or one `skip` accepts (a picture's token) is stepped over, and the
    walk stops at the first line that is not the next dropped row.
    """
    if not dropped:
        return text
    rows = [row for row in _rows(0, page) if set(row.items) <= dropped]
    lines = text.split("\n")
    gone: set[int] = set()
    for order, wanted in (
        (range(len(lines)), [row.text for row in rows if row.top < page.height / 2]),
        (
            range(len(lines) - 1, -1, -1),
            [row.text for row in reversed(rows) if row.top >= page.height / 2],
        ),
    ):
        for index in order:
            if not wanted or index in gone:
                break
            line = lines[index]
            if not line.strip() or skip(line):
                continue
            if _plain(line) != _plain(wanted[0]):
                break
            gone.add(index)
            wanted = wanted[1:]
    return "\n".join(line for index, line in enumerate(lines) if index not in gone).strip("\n")


def _plain(text: str) -> str:
    """`text`'s letters and digits only, so markup and spacing never decide a match."""
    return "".join(char for char in text if char.isalnum())


def _trimmed(paragraph: str, taken: Sequence[str], *, front: bool) -> str:
    """`paragraph` without the `taken` texts at its start (or end), or unchanged.

    `taken` runs from that edge inward. Whitespace between and around the texts
    is free; any other character in the way leaves the paragraph whole.
    """
    in_order = taken if front else list(reversed(taken))
    words = "".join("".join(text.split()) for text in in_order)
    spaced = r"\s*".join(re.escape(char) for char in words)
    if front:
        found = re.match(rf"\s*{spaced}\s*", paragraph)
        return paragraph[found.end() :] if found else paragraph
    found = re.search(rf"\s*{spaced}\s*$", paragraph)
    return paragraph[: found.start()] if found else paragraph
