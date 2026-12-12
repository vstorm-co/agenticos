"""The `structured` chunking strategy: cut a page between its blocks, not through them.

:func:`read_blocks` says where each heading, paragraph, list, table and code block
is. This splitter packs whole blocks into chunks, and when one block alone is
longer than a chunk it cuts it along its own seams instead of at a character
count: a table between rows, a list between items, a code block between lines.

- **A heading never ends a chunk.** A run of headings travels with the block
  below it; a run at the very end of a page is a unit of its own.
- **Chunks are slices of the page.** A chunk is a list of page segments; its text
  is the page between them when they are adjacent and the segments joined with a
  newline when they are not. So a table piece reads as the heading, the header
  rows, then its own rows, and no text is written that the page does not hold -
  except the closing fence of an unclosed code block that had to be split.
- **Overlap is whole blocks.** A chunk starts with the previous chunk's trailing
  whole blocks when they fit `chunk_overlap` and leave room for the next unit.
  Tables are never repeated, and a piece of a split block is not a whole block.
- **A block longer than a chunk closes the one being built**, then is cut so that
  its headings and its repeated header or fence fit in `chunk_size`. The last
  piece stays open so the blocks after it can pack behind it.

A chunk is no longer than `chunk_size` except where a warning was logged: a link
or image that is longer than a chunk, or a table whose header leaves no room for a
row, which is cut as text.
"""

import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from itertools import chain

from app.services.rag._blocks import Block, BlockKind, PageDialect, Span, read_blocks
from app.services.rag._splitters import Chunk, RecursiveCharacterSplitter

logger = logging.getLogger(__name__)

Item = Span | str
"""One piece of a chunk: a page slice, or text the page does not hold (a closing fence)."""

_RULE = re.compile(r"([-*_])(?:[ \t]*\1){2,}")
"""A thematic break line, stripped."""


def _is_gap(page: str, start: int, end: int) -> bool:
    """Whether `page[start:end]` is only blank lines and thematic breaks.

    Checked line by line: one pattern over the whole gap, with the rule repeated
    inside it, backtracks exponentially on a long run of dashes that is not a rule.
    """
    return all(
        not line.strip() or _RULE.fullmatch(line.strip()) is not None
        for line in page[start:end].split("\n")
    )


@dataclass(frozen=True, slots=True)
class _Entry:
    """What a chunk is built from: a whole block, or a piece of one (`block` is `None`)."""

    items: tuple[Item, ...]
    block: Block | None


def _joins(page: str, items: list[Item]) -> list[tuple[Item, int | None]]:
    """Each item with where it continues the one before it, or `None` if it starts a new line."""
    joined: list[tuple[Item, int | None]] = []
    previous: int | None = None
    for item in items:
        if isinstance(item, str):
            joined.append((item, None))
            previous = None
            continue
        start, end = item
        adjacent = previous is not None and start >= previous and _is_gap(page, previous, start)
        joined.append((item, previous if adjacent else None))
        previous = end
    return joined


def _length(page: str, items: list[Item]) -> int:
    """The length of the text :func:`_render` builds, without building it."""
    total = 0
    lines = 0
    for item, join in _joins(page, items):
        if join is not None and not isinstance(item, str):
            total += item[1] - join
            continue
        lines += 1
        total += len(item) if isinstance(item, str) else item[1] - item[0]
    return total + max(lines - 1, 0)


def _render(page: str, items: list[Item]) -> str:
    lines: list[str] = []
    for item, join in _joins(page, items):
        if isinstance(item, str):
            lines.append(item)
        elif join is None:
            lines.append(page[item[0] : item[1]])
        else:
            lines[-1] += page[join : item[1]]
    return "\n".join(lines)


def _whole(block: Block) -> _Entry:
    return _Entry(((block.start, block.end),), block)


def _units(blocks: list[Block]) -> list[list[Block]]:
    """Group blocks so a heading is never left behind its content.

    A unit is a run of headings and the non-heading block after them. Only a run
    at the end of the page has no block to go with.
    """
    units: list[list[Block]] = []
    run: list[Block] = []
    for block in blocks:
        run.append(block)
        if block.kind is not BlockKind.HEADING:
            units.append(run)
            run = []
    if run:
        units.append(run)
    return units


class StructuredSplitter:
    """Chunk a page by its blocks.

    Args:
        chunk_size: The length no chunk may exceed, in characters.
        chunk_overlap: The most a chunk may repeat of the one before it. Only whole
            blocks are repeated.

    Raises:
        ValueError: If the sizes cannot produce chunks, as for
            :class:`RecursiveCharacterSplitter`.
    """

    def __init__(self, *, chunk_size: int, chunk_overlap: int) -> None:
        RecursiveCharacterSplitter(chunk_size=chunk_size, chunk_overlap=chunk_overlap)
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap

    def split_page(
        self, text: str, dialect: PageDialect, atomic: Sequence[Span] = ()
    ) -> list[Chunk]:
        """Chunk a page, each chunk with the page segments it is made of.

        `atomic` spans (picture description lines) are never cut: each joins the
        atomic spans of the block that holds it.
        """
        chunks: list[list[_Entry]] = []
        current: list[_Entry] = []
        for unit in _units(_with_atomic(read_blocks(text, dialect), atomic)):
            entries = [_whole(block) for block in unit]
            if _length(text, _items(entries)) > self.chunk_size:
                if current:
                    chunks.append(current)
                pieces = self._unit_pieces(text, unit)
                chunks.extend([_Entry(tuple(piece), None)] for piece in pieces[:-1])
                current = [_Entry(tuple(pieces[-1]), None)]
            elif not current or _length(text, _items(current) + _items(entries)) <= self.chunk_size:
                current.extend(entries)
            else:
                chunks.append(current)
                current = [*self._overlap(text, current, entries), *entries]
        if current:
            chunks.append(current)
        return [self._chunk(text, _items(entries)) for entries in chunks]

    def _chunk(self, page: str, items: list[Item]) -> Chunk:
        return Chunk(
            _render(page, items), tuple(item for item in items if not isinstance(item, str))
        )

    def _overlap(self, page: str, current: list[_Entry], entries: list[_Entry]) -> list[_Entry]:
        """The trailing whole blocks of `current` to repeat before `entries`, or none."""
        tail: list[_Entry] = []
        for entry in reversed(current):
            if entry.block is None or entry.block.kind is BlockKind.TABLE:
                break
            candidate = [entry, *tail]
            if _length(page, _items(candidate)) > self.chunk_overlap:
                break
            tail = candidate
        if _length(page, _items(tail) + _items(entries)) <= self.chunk_size:
            return tail
        return []

    def _unit_pieces(self, page: str, unit: list[Block]) -> list[list[Item]]:
        """Cut a unit longer than a chunk into pieces that each fit one.

        The unit's headings are written into the first piece (a table's into every
        piece that carries its header), and what they cost is taken from the
        room the body has. When they leave none, they are cut as text of their
        own and the body gets the whole chunk.
        """
        body = unit[-1]
        heads = unit[:-1] if body.kind is not BlockKind.HEADING else unit
        prefix: list[Item] = [(head.start, head.end) for head in heads]
        # The body's pieces may start after a line's indentation (a split code line is
        # stripped), which the slice from the headings still carries: reserve it too.
        indent = max(
            (len(line) - len(line.lstrip()) for line in page[body.start : body.end].split("\n")),
            default=0,
        )
        limit = self.chunk_size - (body.start - heads[0].start + indent if heads else 0)
        if body.kind is BlockKind.HEADING or limit < 1:
            standalone: list[list[Item]] = [
                [span]
                for span in self._plain(page, (heads[0].start, heads[-1].end), (), self.chunk_size)
            ]
            if body.kind is BlockKind.HEADING:
                return standalone
            return standalone + self._body_pieces(page, body, self.chunk_size)
        pieces = self._body_pieces(page, body, limit)
        return [
            [*prefix, *piece]
            if index == 0 or (body.kind is BlockKind.TABLE and piece[0] == body.head)
            else piece
            for index, piece in enumerate(pieces)
        ]

    def _body_pieces(self, page: str, body: Block, limit: int) -> list[list[Item]]:
        match body.kind:
            case BlockKind.LIST:
                return self._pack_parts(page, body, [], [], limit)
            case BlockKind.TABLE:
                return self._pack_parts(page, body, [body.head] if body.head else [], [], limit)
            case BlockKind.CODE:
                if body.head is None:
                    return self._pack_parts(page, body, [], [], limit)
                return self._pack_parts(page, body, [body.head], [self._closing(page, body)], limit)
            case _:
                return [
                    [span] for span in self._plain(page, (body.start, body.end), body.atomic, limit)
                ]

    @staticmethod
    def _closing(page: str, body: Block) -> Item:
        """A fenced block's closing line; an unclosed fence gets one made from its opening run."""
        if body.tail is not None:
            return body.tail
        assert body.head is not None
        opening = page[body.head[0] : body.head[1]].lstrip()
        return opening[0] * (len(opening) - len(opening.lstrip(opening[0])))

    def _pack_parts(
        self, page: str, body: Block, lead: list[Item], trail: list[Item], limit: int
    ) -> list[list[Item]]:
        """Pieces of `body`: its parts packed to `limit`, each between `lead` and `trail`."""
        parts = [part for part in body.parts if page[part[0] : part[1]].strip()]
        span = (body.start, body.end)
        if not parts or (
            lead
            and _length(page, [*lead, min(parts, key=lambda part: part[1] - part[0]), *trail])
            > limit
        ):
            logger.warning(
                "A %s block has no room for one of its parts in %d characters; "
                "splitting it as text",
                body.kind.value,
                limit,
            )
            return [[piece] for piece in self._plain(page, span, body.atomic, limit)]

        pieces: list[list[Item]] = []
        chosen: list[Item] = []
        for part in parts:
            if _length(page, [*lead, *chosen, part, *trail]) <= limit:
                chosen.append(part)
                continue
            if chosen:
                pieces.append([*lead, *chosen, *trail])
                chosen = []
            if _length(page, [*lead, part, *trail]) <= limit:
                chosen.append(part)
                continue
            if lead:
                logger.warning(
                    "A part of a %s block is longer than %d characters; splitting it without "
                    "its header",
                    body.kind.value,
                    limit,
                )
            pieces.extend([piece] for piece in self._plain(page, part, body.atomic, limit))
        if chosen:
            pieces.append([*lead, *chosen, *trail])
        return pieces

    def _plain(self, page: str, span: Span, atomic: tuple[Span, ...], limit: int) -> list[Span]:
        """`span` cut as text to `limit`, links inside it kept whole."""
        start, end = span
        # The overlap shrinks with the room: kept whole under a long heading, it
        # could fill nearly all of `limit`, and each piece would add almost nothing.
        splitter = RecursiveCharacterSplitter(
            chunk_size=limit, chunk_overlap=self.chunk_overlap * limit // self.chunk_size
        )
        inside = [(a - start, b - start) for a, b in atomic if a >= start and b <= end]
        return [(start + a, start + b) for a, b in splitter.split_spans(page[start:end], inside)]


def _with_atomic(blocks: list[Block], atomic: Sequence[Span]) -> list[Block]:
    """`blocks` with each given span added to the block that wholly contains it."""
    if not atomic:
        return blocks
    return [
        replace(
            block,
            atomic=(
                *block.atomic,
                *(span for span in atomic if block.start <= span[0] and span[1] <= block.end),
            ),
        )
        for block in blocks
    ]


def _items(entries: list[_Entry]) -> list[Item]:
    return list(chain.from_iterable(entry.items for entry in entries))
