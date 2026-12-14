"""What a tagged PDF's structure tree says about a page LiteParse read.

LiteParse writes a markdown heading for a line it judges by its size and weight.
A tagged PDF says itself which lines are headings (`H1`-`H6`, `_structure`), so
where the document's tree names headings, they replace LiteParse's: a heading line
the tree does not name becomes a paragraph, a line the tree names gets its level,
and a line LiteParse wrote as a paragraph that the tree names as a heading becomes
one. A document whose tree names no heading keeps LiteParse's headings.

An element's text is the text of the items whose marked-content id
(`extract_text_metadata`) the element or its children hold
(`extract_structure_tree`), short of a heading nested in it, which holds its own. Lines are compared by their words alone, so the
emphasis, links and escapes in LiteParse's markdown do not stop a match.

A `Figure` element's alternative text is the document author's description of a
picture; it goes to the describer as a hint (`DocumentImage.alt_text`). The tree
does not say where a figure is drawn, so a page's figures are matched to its
pictures in reading order, only when there are as many of each.
"""

import bisect
import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.services.rag._structure import HEADING_LEVELS, alt_hint
from app.services.rag._text_layer import PAGE_WORK

if TYPE_CHECKING:
    from liteparse.types import ParsedPage, StructureTreeElement

# A closing run of `#` follows a space; `# C#` is a heading about C#.
_HEADING_LINE = re.compile(r"^(#{1,6})[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$")
_MARKUP = re.compile(r"\]\([^)\s]*\)|<[^<>\n]*>|[*_`=\[\]\\#⚠]")


@dataclass(frozen=True)
class TaggedHeading:
    """A heading the tree names on a page: its level and its words."""

    level: int
    words: str


def _elements(elements: Sequence[StructureTreeElement]) -> Iterator[StructureTreeElement]:
    """Every element under `elements`, depth first, without recursion (an upload sets the depth)."""
    stack = list(reversed(elements))
    while stack:
        element = stack.pop()
        yield element
        stack += reversed(element.children)


def _ids(heading: StructureTreeElement) -> set[int]:
    """The ids `heading` holds, not counting a heading nested in it, which holds its own.

    Stopping there visits each element for one heading at most, so a tree of
    headings nested in headings costs its size, not its size squared.
    """
    ids: set[int] = set(heading.marked_content_ids)
    stack = [child for child in heading.children if child.type not in HEADING_LEVELS]
    while stack:
        element = stack.pop()
        ids.update(element.marked_content_ids)
        stack += (child for child in element.children if child.type not in HEADING_LEVELS)
    return ids


def _words(text: str) -> str:
    return " ".join(_MARKUP.sub(" ", text).split()).casefold()


def has_headings(pages: Sequence[ParsedPage]) -> bool:
    """Whether the document's tree names a heading on any of its pages."""
    return any(
        element.type in HEADING_LEVELS
        for page in pages
        if page.structure_tree is not None
        for element in _elements(page.structure_tree.roots)
    )


def page_headings(page: ParsedPage) -> list[TaggedHeading] | None:
    """The headings the tree names on `page`, in its order, with the words drawn for them.

    None when gathering their words would read more than `PAGE_WORK` text items -
    headings that all name one marked run drawn as thousands of items - and the
    page keeps the headings LiteParse wrote.
    """
    if page.structure_tree is None:
        return []
    drawn: dict[int, list[int]] = {}
    for index, item in enumerate(page.text_items):
        if item.mcid is not None:
            drawn.setdefault(item.mcid, []).append(index)
    found: list[TaggedHeading] = []
    work = 0
    for element in _elements(page.structure_tree.roots):
        if element.type not in HEADING_LEVELS:
            continue
        ids = _ids(element)
        work += sum(len(drawn.get(mcid, ())) for mcid in ids)
        if work > PAGE_WORK:
            return None
        held = sorted(index for mcid in ids for index in drawn.get(mcid, ()))
        words = _words(" ".join(page.text_items[index].text for index in held))
        if words:
            found.append(TaggedHeading(HEADING_LEVELS[element.type], words))
    return found


def markdown_with_headings(markdown: str, headings: Sequence[TaggedHeading]) -> str:
    """`markdown` with the tree's headings in place of LiteParse's.

    Each tree heading is matched to the first line after the previous match whose
    words are its words. Where more lines than headings have those words - a
    paragraph repeating a heading's - the lines LiteParse already wrote as
    headings are the ones that may match, so an earlier paragraph does not take a
    later heading's place. A heading line nothing matched is written as a
    paragraph. Code blocks and table rows are left alone.
    """
    lines = markdown.split("\n")
    # Each heading's place among `headings`, by its words, so a line looks its
    # words up instead of reading every heading still pending.
    places: dict[str, list[int]] = {}
    for index, heading in enumerate(headings):
        places.setdefault(heading.words, []).append(index)
    read: list[tuple[int, re.Match[str] | None, str, str]] = []
    fenced = False
    for k, line in enumerate(lines):
        if line.lstrip().startswith("```"):
            fenced = not fenced
        if fenced or line.lstrip().startswith(("|", "```")):
            continue
        shaped = _HEADING_LINE.match(line)
        body = shaped.group(2) if shaped else line
        read.append((k, shaped, body, _words(body)))
    allowed = _candidates(read, places)
    start = 0
    for k, shaped, body, words in read:
        same = places.get(words, []) if words and k in allowed else []
        later = bisect.bisect_left(same, start)
        if later < len(same):
            heading = headings[same[later]]
            start = same[later] + 1
            lines[k] = f"{'#' * min(heading.level, 6)} {body.strip()}"
        elif shaped:
            lines[k] = body
    return "\n".join(lines)


def _candidates(
    read: Sequence[tuple[int, re.Match[str] | None, str, str]], places: dict[str, list[int]]
) -> set[int]:
    """The lines that may take a tree heading: per heading's words, the shaped ones first."""
    by_words: dict[str, list[tuple[int, bool]]] = {}
    for k, shaped, _, words in read:
        if words in places:
            by_words.setdefault(words, []).append((k, shaped is not None))
    allowed: set[int] = set()
    for words, found in by_words.items():
        wanted = len(places[words])
        if len(found) <= wanted:
            allowed.update(k for k, _ in found)
            continue
        shaped = [k for k, is_heading in found if is_heading]
        rest = [k for k, is_heading in found if not is_heading]
        allowed.update((shaped + rest)[:wanted])
    return allowed


def figure_alts(page: ParsedPage) -> list[str | None]:
    """Each `Figure` element's alternative text on `page`, in the tree's order."""
    if page.structure_tree is None:
        return []
    return [
        alt_hint(element.alt_text) or None if element.alt_text else None
        for element in _elements(page.structure_tree.roots)
        if element.type == "Figure"
    ]
