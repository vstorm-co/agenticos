"""Web links, warnings and highlights in a page LiteParse wrote as markdown.

LiteParse's markdown keeps none of what a page says with its marks rather than its
words: its own link output (`extract_links`) drops some links and puts others on
the line above the one the link covers, and colour and highlighting are not
written at all. So its links are turned off, and this module writes all three from
the page's own records, the way the PyMuPDF text layer does:

- **Web links**, from the page's link annotations: a word belongs to a link when
  its centre lies in the annotation's box; consecutive words with the same address
  are one link, so a link wrapped over two lines (one annotation per line) stays
  one. Only `http`, `https` and `mailto` addresses are written (`safe_url`).
- **Warnings**: the words of a text item LiteParse read in a red or orange colour
  (`extract_text_metadata`) are bold and led by `⚠ `. LiteParse gives an item the
  colour of its first character, so a coloured phrase inside a black line is not
  seen.
- **Highlights**: words whose centre lies on a filled rectangle in a highlighter's
  colour, no taller than about two of the word's lines (`extract_vector_graphics`),
  are a `==` run.

A block is rewritten only where its words are found in its text in order: markers
before a run's first word and after its last are all that is ever added, so an
inline tag such as `<u>` around the words stays balanced, and a block this module
cannot align keeps LiteParse's text. A block LiteParse wrote bold as a whole keeps
its own `**` and a warning only adds its sign inside them.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.services.rag._links import safe_url
from app.services.rag._text_layer import PAGE_WORK, highlight_colour, warning_colour

if TYPE_CHECKING:
    from liteparse.types import AnnotationRect, LayoutBlock, ParsedPage, TextItem

_KINDS = frozenset({"heading", "paragraph", "list_item"})
"""The blocks LiteParse writes as running text; tables, code and figures keep theirs."""

_GAP = re.compile(r"(?:\s|<[^<>\n]*>|[*_])*")
"""What LiteParse writes between two words of a block: spaces, inline tags, emphasis."""

_LINE = r"^[ \t]*(?:#{1,6}[ \t]+|(?:[-*+]|\d{1,9}[.)])[ \t]+)?(\*\*)?("
"""Where a block's text starts in LiteParse's markdown: a line, after a heading or list marker.

A block found anywhere else is inside another one, such as a table cell or a longer
paragraph that happens to hold the same words. LiteParse writes a block that is bold
as a whole inside `**`, outside the text its layout block reports.
"""

_TRAILING = frozenset("?!.,:")
"""Punctuation GitHub's autolinks leave out of a link when it ends one, with an unbalanced `)`."""

_HIGHLIGHT_REACH = 2.2
"""How many times a word's height a highlighter's fill may be (Pages paints the leading too)."""

_SEARCH_WORK = 20_000_000
"""Characters of a page's markdown its blocks may be looked for in, in all.

A block is looked for from the last one found to the end, so a page of thousands of
marked blocks its markdown does not hold would read the rest of it once for each.
Past this, the page's other blocks keep LiteParse's text without their marks.
"""

_Rect = tuple[float, float, float, float]


@dataclass(frozen=True)
class _Word:
    """A word's place in its block's text and what marks it carries."""

    start: int
    end: int
    url: str | None
    past: bool
    """Whether the word runs past its link's box (and may end in the sentence's punctuation)."""
    warning: bool
    lit: bool

    @property
    def marks(self) -> tuple[str | None, bool, bool]:
        return (self.url, self.warning, self.lit)


@dataclass(frozen=True)
class _PageMarks:
    links: Sequence[tuple[AnnotationRect, str]]
    fills: Sequence[_Rect]
    warned: frozenset[int]
    """The indexes of the text items printed in a warning colour."""


def _argb(colour: str | None) -> int | None:
    """`0xRRGGBB` from LiteParse's `aarrggbb` colour, or None when it is not one.

    None too when its alpha is zero: a fill or a text colour that paints nothing
    marks nothing, whatever its RGB says. A translucent one still paints.
    """
    if colour is None or len(colour) != 8:
        return None
    try:
        alpha, rgb = int(colour[:2], 16), int(colour[2:], 16)
    except ValueError:
        return None
    return None if alpha == 0 else rgb


def _page_marks(page: ParsedPage) -> _PageMarks:
    links = [
        (annotation.rect, url)
        for annotation in page.annotations or []
        if annotation.subtype == "link"
        and annotation.rect is not None
        and annotation.uri
        and (url := safe_url(annotation.uri)) is not None
    ]
    fills: list[_Rect] = []
    for shape in page.vector_graphics.shapes if page.vector_graphics else []:
        rgb = _argb(shape.fill_color) if shape.fill else None
        if rgb is not None and highlight_colour(rgb):
            x, y, width, height = shape.bbox
            fills.append((x, y, x + width, y + height))
    warned = frozenset(
        k
        for k, item in enumerate(page.text_items)
        if (rgb := _argb(item.fill_color)) is not None and warning_colour(rgb)
    )
    return _PageMarks(links, fills, warned)


def markdown_with_marks(markdown: str, page: ParsedPage) -> str:
    """`markdown`, LiteParse's for `page`, with its links, warnings and highlights written.

    Blocks are looked for in reading order, each after the last one found, so two
    blocks with the same text are each rewritten in their own place. Without link annotations, coloured text or
    filled shapes (the extraction options off) or layout blocks the markdown is
    returned as is. Links and highlights are left out when matching the page's
    words to them would cost more than `PAGE_WORK` comparisons, and the search
    stops after `_SEARCH_WORK` characters.
    """
    marks = _page_marks(page)
    blocks = [block for block in page.blocks or [] if block.kind in _KINDS and block.text]
    words = sum(
        len(page.text_items[index].words or [])
        for block in blocks
        for index in block.text_item_indices
    )
    if words * (len(marks.links) + len(marks.fills)) > PAGE_WORK:
        marks = _PageMarks((), (), marks.warned)
    if not (marks.links or marks.fills or marks.warned):
        return markdown
    out: list[str] = []
    cursor = searched = 0
    for block in blocks:
        text = block.text or ""
        searched += len(markdown) - cursor
        if searched > _SEARCH_WORK:
            break
        found = re.compile(_LINE + re.escape(text) + r")(?=\**(?:\n|\Z))", re.M).search(
            markdown, cursor
        )
        if found is None:
            continue
        # Every block found moves the search on, marked or not, so a later block
        # with the same text is never taken for an earlier one.
        at = found.start(2)
        words = _words(block, page.text_items, marks, text)
        if words is not None and any(w.url or w.warning or w.lit for w in words):
            out += [markdown[cursor:at], _marked(text, words, bold=found.group(1) is not None)]
        else:
            out.append(markdown[cursor : at + len(text)])
        cursor = at + len(text)
    out.append(markdown[cursor:])
    return "".join(out)


def _marked(text: str, words: Sequence[_Word], *, bold: bool) -> str:
    """A block's text with the marks its `words` carry written."""
    out: list[str] = []
    position = 0
    warned = False
    k = 0
    while k < len(words):
        last = k
        while last + 1 < len(words) and words[last + 1].marks == words[k].marks:
            last += 1
        url, warning, lit = words[k].marks
        start, end = words[k].start, words[last].end
        if url is not None and words[last].past:
            end -= _trailing(text[start:end])
        core = text[start:end]
        # An unbalanced bracket would end the label early or open another one.
        if url is not None and core.count("[") == core.count("]"):
            core = f"[{core}]({url})"
        if warning:
            sign = "" if warned else "⚠ "
            core = f"{sign}{core}" if bold else f"**{sign}{core}**"
        if lit:
            core = f"=={core}=="
        out += [text[position:start], core]
        position = end
        warned = warning
        k = last + 1
    out.append(text[position:])
    return "".join(out)


def _words(
    block: LayoutBlock, items: Sequence[TextItem], marks: _PageMarks, text: str
) -> list[_Word] | None:
    """The block's words where its text holds them, in order, or None when it does not."""
    found: list[_Word] = []
    position = 0
    for index in block.text_item_indices:
        item = items[index]
        if item.rotation:
            return None
        for word in item.words or []:
            start = _past_gap(text, position)
            if not text.startswith(word.text, start):
                return None
            position = start + len(word.text)
            centre = (word.x + word.width / 2, word.y + word.height / 2)
            rect, url = next(
                ((rect, url) for rect, url in marks.links if _holds(rect, centre)), (None, None)
            )
            past = rect is not None and word.x + word.width > rect.x + rect.width
            lit = any(
                fill[0] <= centre[0] <= fill[2]
                and fill[1] <= centre[1] <= fill[3]
                and fill[3] - fill[1] <= word.height * _HIGHLIGHT_REACH
                for fill in marks.fills
            )
            found.append(_Word(start, position, url, past, index in marks.warned, lit))
    if _past_gap(text, position) != len(text):
        return None
    return found


def _trailing(label: str) -> int:
    """How many characters at the end of `label` are punctuation after the link, not in it.

    LiteParse's word boxes take a full stop or a comma with the word, so a word that
    runs past its link's box ends in the sentence's punctuation rather than the
    link's; GitHub's rule for where an autolink ends says which characters those are.
    """
    end = len(label)
    # The parentheses in `label[:end]`, kept as `end` moves back: one pass, not a
    # recount for every character a word of closing parentheses gives up.
    opened, closed = label.count("("), label.count(")")
    while end and (label[end - 1] in _TRAILING or (label[end - 1] == ")" and opened < closed)):
        end -= 1
        opened -= label[end] == "("
        closed -= label[end] == ")"
    return len(label) - end


def _past_gap(text: str, position: int) -> int:
    """Where the next word may start: past the spaces, tags and emphasis at `position`."""
    # The gap can be empty, so its first match is the one at `position`.
    return next(_GAP.finditer(text, position)).end()


def _holds(rect: AnnotationRect, point: tuple[float, float]) -> bool:
    x, y = point
    return rect.x <= x <= rect.x + rect.width and rect.y <= y <= rect.y + rect.height
