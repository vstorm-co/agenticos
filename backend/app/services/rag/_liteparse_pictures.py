"""Where a picture sits in a page LiteParse (or Docling) wrote, as a token paragraph.

A parser that reports pictures separately from the page text needs a rule for
where each one goes back in. A markdown page names its pictures: the rule is in
:func:`markdown_with_tokens` and works on any markdown whose image references can be
matched to a picture, which is also how a Docling page is read. A text page names
none, so :func:`text_with_tokens` finds the line each figure follows from the
engine's own reading order and the text it laid out. Both write the tokens
:mod:`app.services.rag._pictures` later replaces, and neither ever cuts a line.
"""

import re
from collections.abc import Callable, Collection, Mapping, Sequence
from typing import TYPE_CHECKING, Protocol

from app.services.rag._blocks import BlockKind, read_blocks, strip_control_characters

if TYPE_CHECKING:
    from liteparse.types import LayoutBlock, ParsedPage


class PlacedImage(Protocol):
    """What the markdown rule reads of a picture the engine extracted."""

    @property
    def id(self) -> str:
        """The name a markdown reference uses for it."""

    @property
    def duplicate_of(self) -> str | None:
        """The first copy's id when this picture repeats another's bytes."""


_PARAGRAPH = "\n\n"
_BLOCK_BREAK = re.compile(r"(\n{2,})")
LITEPARSE_REF = re.compile(r"!\[([^\]]*)\]\(img_([^)\s]+?)\.[A-Za-z0-9]+\)")
"""A reference to a picture LiteParse extracted: alt text, and the id in the file name."""


def place_refs(
    markdown: str,
    ref: re.Pattern[str],
    resolve: Callable[[re.Match[str]], str | None],
    page_end: Callable[[], Sequence[str]] | None = None,
) -> str:
    """Take the picture references out of `markdown`, leaving a token where one is matched.

    `ref`'s first group is the alt text. `resolve` answers a reference with the
    token of the picture it names, or `None` when none matches. A reference that
    is a paragraph of its own becomes its token alone. A reference inside a
    paragraph, or a table row, becomes its alt text and the token follows the
    whole paragraph or table, so a line is never cut and a cell keeps its text. A
    reference nothing matches keeps a non-empty alt text and no more.

    Args:
        markdown: The page.
        ref: The pattern of one picture reference.
        resolve: Called once per reference, in reading order.
        page_end: Called after every reference is resolved; the tokens it returns,
            of pictures the page never refers to, are appended last.

    Returns:
        The page with no reference left that `ref` matches.
    """
    markdown = strip_control_characters(markdown)
    pieces = _units(markdown)
    result = ""
    for index in range(0, len(pieces), 2):
        paragraphs = _rewrite(pieces[index], ref, resolve)
        for position, paragraph in enumerate(paragraphs):
            if result:
                result += pieces[index - 1] if position == 0 else _PARAGRAPH
            result += paragraph
    for token in page_end() if page_end else ():
        result += (_PARAGRAPH if result else "") + token
    return result


def _units(markdown: str) -> list[str]:
    """`markdown` split at blank lines, as paragraphs and the separators between them.

    A code block is one paragraph however many blank lines it holds: a blank line
    inside a fence does not end it, and a token placed there would make the
    description part of the code.
    """
    spans = [
        (block.start, block.end)
        for block in read_blocks(markdown, "markdown")
        if block.kind is BlockKind.CODE
    ]
    pieces = _BLOCK_BREAK.split(markdown)
    units = [pieces[0]]
    offset = len(pieces[0])
    for index in range(1, len(pieces), 2):
        separator, piece = pieces[index], pieces[index + 1]
        if any(start < offset < end for start, end in spans):
            units[-1] += separator + piece
        else:
            units += [separator, piece]
        offset += len(separator) + len(piece)
    return units


def _rewrite(
    block: str, ref: re.Pattern[str], resolve: Callable[[re.Match[str]], str | None]
) -> list[str]:
    """One paragraph of the page, as the paragraphs it becomes."""
    if not ref.search(block):
        return [block]
    alone = not ref.sub("", block).strip()
    tokens: list[str] = []

    def replace(match: re.Match[str]) -> str:
        token = resolve(match)
        if token is None:
            return match.group(1)
        tokens.append(token)
        return "" if alone else match.group(1)

    text = ref.sub(replace, block)
    return [text, *tokens] if text.strip() else tokens


def markdown_with_tokens(
    markdown: str, images: Sequence[PlacedImage], tokens: Mapping[str, str]
) -> tuple[str, int]:
    """A LiteParse markdown page with each picture reference swapped for its token.

    A reference names the first copy of its picture, not the place it is drawn: the
    file name of every copy of a repeated picture is the first one's. So a reference
    takes the picture of that name when it is on this page and not yet placed,
    otherwise the next unplaced picture on the page that repeats it. A picture with
    no reference goes to the page end; a reference with no picture is removed.

    Args:
        markdown: The page's markdown, written with `image_mode="placeholder"`.
        images: The pictures extracted from this page, in the engine's order.
        tokens: The token to write for each picture id; one with none is not placed.

    Returns:
        The page, and how many references named no picture (one LiteParse could
        not extract, say), which the caller counts as pictures lost.
    """
    by_id = {image.id: image for image in images}
    placed: set[str] = set()
    unmatched = 0

    def resolve(match: re.Match[str]) -> str | None:
        name = match.group(2)
        picked = by_id.get(name)
        if picked is None or picked.id in placed:
            picked = next(
                (
                    image
                    for image in images
                    if image.duplicate_of == name and image.id not in placed
                ),
                None,
            )
        if picked is None:
            nonlocal unmatched
            unmatched += 1
            return None
        placed.add(picked.id)
        return tokens.get(picked.id)

    text = place_refs(
        markdown,
        LITEPARSE_REF,
        resolve,
        lambda: [
            tokens[image.id] for image in images if image.id in tokens and image.id not in placed
        ],
    )
    return text, unmatched


def _free_occurrence(line: str, needle: str, taken: Sequence[tuple[int, int]]) -> int | None:
    """The first place `needle` occurs in `line` outside every taken span."""
    start = line.find(needle)
    while start >= 0:
        end = start + len(needle)
        if all(end <= a or start >= b for a, b in taken):
            return start
        start = line.find(needle, start + 1)
    return None


def item_lines(page: ParsedPage) -> dict[int, int] | None:
    """The line of `page.text` each text item sits on, or `None` when one cannot be found.

    The items come in the order the engine wrote its rows, so a cursor moves down
    the lines and each item is looked for on the cursor's line, outside the parts
    earlier items took, and then on later lines. Inside a row the engine may
    reorder items that collide and join neighbours without a space, which is why the
    test is plain containment rather than a word match. An item that is not on the
    page at all means the order cannot be trusted, and the caller falls back.
    """
    lines = page.text.split("\n")
    cursor = 0
    taken: list[tuple[int, int]] = []
    found: dict[int, int] = {}
    for index, item in enumerate(page.text_items):
        needle = item.text.strip()
        if not needle:
            continue
        for number in range(cursor, len(lines)):
            start = _free_occurrence(lines[number], needle, taken if number == cursor else [])
            if start is not None:
                if number != cursor:
                    cursor, taken = number, []
                taken.append((start, start + len(needle)))
                found[index] = number
                break
        else:
            # A short earlier item ("the", "in") may have taken the span inside this
            # one on the same line: the line is still right.
            if needle not in lines[cursor]:
                return None
            found[index] = cursor
    return found


def block_items(page: ParsedPage, block: LayoutBlock) -> list[int]:
    """The text items a block was read from; a table declares none, so its box decides."""
    if block.text_item_indices or block.bbox is None:
        return list(block.text_item_indices)
    box = block.bbox
    return [
        index
        for index, item in enumerate(page.text_items)
        if box.x <= item.x + item.width / 2 <= box.x + box.width
        and box.y <= item.y + item.height / 2 <= box.y + box.height
    ]


def _figure_anchors(page: ParsedPage, wanted: Sequence[str]) -> dict[str, int | None]:
    """For each figure id, the line it follows: -1 for before the first, `None` for page end.

    A figure follows the last line of the nearest block before it that has text,
    moved on to the first boundary between lines that no block's lines run across,
    so a paragraph, a table or a column band is never cut.
    """
    blocks = page.blocks or []
    figures = [block.id for block in blocks if block.kind == "figure" and block.id in wanted]
    anchors: dict[str, int | None] = dict.fromkeys(wanted)
    item_line = item_lines(page)
    if item_line is None:
        return anchors
    last_line = page.text.count("\n")
    spans: list[tuple[int, int] | None] = []
    for block in blocks:
        lines = (
            []
            if block.kind == "figure"
            else [item_line[i] for i in block_items(page, block) if i in item_line]
        )
        spans.append((min(lines), max(lines)) if lines else None)

    def crossed(after: int) -> bool:
        return any(span is not None and span[0] <= after < span[1] for span in spans)

    for index, block in enumerate(blocks):
        if block.kind != "figure" or block.id not in figures:
            continue
        earlier = next((spans[j] for j in range(index - 1, -1, -1) if spans[j]), None)
        anchor = earlier[1] if earlier else -1
        while anchor < last_line and crossed(anchor):
            anchor += 1
        assert block.id is not None
        anchors[block.id] = anchor
    return anchors


def text_with_tokens(
    page: ParsedPage,
    images: Sequence[PlacedImage],
    tokens: Mapping[str, str],
    *,
    placed: Mapping[int | None, Sequence[str]] | None = None,
    gone: Collection[int] = (),
) -> str:
    """A LiteParse text page with a token for each picture, between its lines.

    Needs the page parsed with `extract_blocks=True`: the figure blocks give the
    engine's reading order and `page.text_items` the text each block holds. A
    picture the engine drew no figure block for, and every picture of a page whose
    items cannot be found in its text, goes after the last line.

    Args:
        page: The parsed page.
        images: The pictures extracted from this page.
        tokens: The token to write for each picture id; one with none is not placed.
        placed: More tokens, by the line they follow: -1 before the first, `None`
            after the last. They go after the pictures anchored to the same line.
        gone: The lines of `page.text` to leave out.
    """
    anchors = _figure_anchors(page, [image.id for image in images if image.id in tokens])
    after: dict[int | None, list[str]] = {}
    for name, line in anchors.items():
        after.setdefault(line, []).append(tokens[name])
    for line, more in (placed or {}).items():
        after.setdefault(line, []).extend(more)
    paragraphs = list(after.get(-1, []))
    group: list[str] = []
    for number, line in enumerate(page.text.split("\n")):
        if number not in gone:
            group.append(line)
        if number in after:
            if group:
                paragraphs.append("\n".join(group))
            paragraphs.extend(after[number])
            group = []
    if group:
        paragraphs.append("\n".join(group))
    paragraphs.extend(after.get(None, []))
    return _PARAGRAPH.join(paragraphs)
