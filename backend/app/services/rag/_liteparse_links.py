"""Web links in a page LiteParse wrote as markdown.

LiteParse's own link output (`extract_links`) drops some links and puts others on
the line above the one the link covers, so it is turned off and the links are
placed here from the page's link annotations instead. A word belongs to a link
when its centre lies in the annotation's box, the rule the PyMuPDF text layer
uses; consecutive words with the same address are one link, so a link wrapped
over two lines (one annotation per line) stays one. A block is rewritten only
where its words are found in its text in order: `[` right before a link's first
word and `](url)` right after its last are all that is ever added, so an inline
tag such as `<u>` around the words stays balanced, and a block this module cannot
align keeps LiteParse's text.
"""

import re
from collections.abc import Sequence
from typing import TYPE_CHECKING

from app.services.rag._text_layer import safe_url

if TYPE_CHECKING:
    from liteparse.types import AnnotationRect, LayoutBlock, ParsedPage, TextItem

_KINDS = frozenset({"heading", "paragraph", "list_item"})
"""The blocks LiteParse writes as running text; tables, code and figures keep theirs."""

_GAP = re.compile(r"(?:\s|<[^<>\n]*>|[*_])*")
"""What LiteParse writes between two words of a block: spaces, inline tags, emphasis."""

_LINE = r"^[ \t]*(?:#{1,6}[ \t]+|(?:[-*+]|\d{1,9}[.)])[ \t]+)?("
"""Where a block's text starts in LiteParse's markdown: a line, after a heading or list marker.

A block found anywhere else is inside another one, such as a table cell or a longer
paragraph that happens to hold the same words.
"""

_TRAILING = frozenset("?!.,:")
"""Punctuation GitHub's autolinks leave out of a link when it ends one, with an unbalanced `)`."""

_Word = tuple[int, int, str | None, bool]
"""A word's start and end in its block's text, its link's address, and whether it runs past it."""


def markdown_with_links(markdown: str, page: ParsedPage) -> str:
    """`markdown`, LiteParse's for `page`, with each web link written as `[label](url)`.

    Blocks are looked for in reading order, each after the last one found, so two
    blocks with the same text are each rewritten in their own place. Only `http`,
    `https` and `mailto` addresses are written (`safe_url`). Without link
    annotations (`extract_annotations` off) or layout blocks the markdown is
    returned as is.
    """
    links = [
        (annotation.rect, url)
        for annotation in page.annotations or []
        if annotation.subtype == "link"
        and annotation.rect is not None
        and annotation.uri
        and (url := safe_url(annotation.uri)) is not None
    ]
    if not links:
        return markdown
    cursor = 0
    for block in page.blocks or []:
        if block.kind not in _KINDS or not block.text:
            continue
        found = re.compile(_LINE + re.escape(block.text) + r")(?=\n|\Z)", re.M).search(
            markdown, cursor
        )
        if found is None:
            continue
        at = found.start(1)
        linked = _linked(block, page.text_items, links)
        markdown = markdown[:at] + linked + markdown[at + len(block.text) :]
        cursor = at + len(linked)
    return markdown


def _linked(
    block: LayoutBlock,
    items: Sequence[TextItem],
    links: Sequence[tuple[AnnotationRect, str]],
) -> str:
    """The block's text with its links written, or its text unchanged when it cannot align."""
    text = block.text or ""
    words = _words(block, items, links, text)
    if words is None or all(url is None for _, _, url, _ in words):
        return text
    out: list[str] = []
    position = 0
    k = 0
    while k < len(words):
        url = words[k][2]
        last = k
        while last + 1 < len(words) and words[last + 1][2] == url:
            last += 1
        if url is not None:
            start, end = words[k][0], words[last][1]
            if words[last][3]:
                end -= _trailing(text[start:end])
            label = text[start:end]
            # An unbalanced bracket would end the label early or open another one.
            if label.count("[") == label.count("]"):
                out += [text[position:start], "[", label, f"]({url})"]
                position = end
        k = last + 1
    out.append(text[position:])
    return "".join(out)


def _words(
    block: LayoutBlock,
    items: Sequence[TextItem],
    links: Sequence[tuple[AnnotationRect, str]],
    text: str,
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
                ((rect, url) for rect, url in links if _holds(rect, centre)), (None, None)
            )
            past = rect is not None and word.x + word.width > rect.x + rect.width
            found.append((start, position, url, past))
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
    while end and (
        label[end - 1] in _TRAILING
        or (label[end - 1] == ")" and label.count("(", 0, end) < label.count(")", 0, end))
    ):
        end -= 1
    return len(label) - end


def _past_gap(text: str, position: int) -> int:
    """Where the next word may start: past the spaces, tags and emphasis at `position`."""
    # The gap can be empty, so its first match is the one at `position`.
    return next(_GAP.finditer(text, position)).end()


def _holds(rect: AnnotationRect, point: tuple[float, float]) -> bool:
    x, y = point
    return rect.x <= x <= rect.x + rect.width and rect.y <= y <= rect.y + rect.height
