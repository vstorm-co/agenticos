"""The block reader: where each heading, paragraph, list, table and code block sits.

A parser gives the chunker a page of text. The `structured` chunking strategy needs
to know what that text is made of - which lines are a table, where a list item
ends, whether a `#` opens a heading or sits inside a code fence - and it needs the
answer as offsets into the page, so a chunk can be sliced out of it unchanged.
:func:`read_blocks` returns that: a :class:`Block` per structural element, in page
order, with the character offsets of the element and of its parts.

A page is read in one of two dialects. `markdown` is parsed with markdown-it
(CommonMark, tables and footnotes); `text` has no syntax, so blank lines are the
only structure. The dialect is the parser's claim about its own output and is
never guessed from the content.

Every non-blank line of a page is part of a block or is a thematic break, so no
text is lost between the reader and the chunker. Lines markdown-it consumes
without a token - link reference definitions - come back as paragraphs.
"""

import re
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import StrEnum
from itertools import takewhile
from typing import Literal, NamedTuple

from markdown_it import MarkdownIt, rules_inline
from markdown_it.helpers import parseLinkLabel
from markdown_it.rules_inline import StateInline
from markdown_it.token import Token
from markdown_it.utils import EnvType
from mdit_py_plugins.footnote import footnote_plugin

PageDialect = Literal["markdown", "text"]
"""What syntax a page's text uses: the parser that produced it decides, not the content."""

Span = tuple[int, int]
"""A `(start, end)` slice of a page: `text[start:end]`."""

_SOURCE_KEY = "_atomic_source"
_SPANS_KEY = "_atomic_spans"
_MARKS_KEY = "_inline_marks"

_ATOMIC_RULES = frozenset({"link", "image", "autolink", "html_inline"})
_MARKED_RULES = frozenset({"link", "autolink", "escape"})

_DELIMITER_CELL = re.compile(r":?-+:?")
_HTML_TAG = re.compile(r"<[^<>]*>")
_PIPE_ROW = re.compile(r"^ {0,3}\|")

_BLOCK_OPENERS = (">", "<", "|", "[", "```", "~~~")
_ATX_HEADING = re.compile(r"#{1,6}(\s|$)")
_BULLET_ITEM = re.compile(r"[-*+](\s|$)")
_ORDERED_ITEM = re.compile(r"(\d{1,9})[.)](\s|$)")
_RULE_LINE = re.compile(r"[-=_*][-=_* \t]*$")


def _is_delimiter_row(line: str) -> bool:
    """Whether a line is a pipe table's delimiter row (`|---|:-:|`), at most 3 spaces in.

    Split on `|` rather than matched by one pattern: a pattern with the cell
    repeated, whitespace on both sides of it, backtracks quadratically on a long
    line of dashes that is not a delimiter row - an uploaded page can be one.
    """
    if len(line) - len(line.lstrip(" ")) > 3:
        return False
    body = line.strip()
    body = body.removeprefix("|").removesuffix("|")
    return all(_DELIMITER_CELL.fullmatch(cell.strip()) is not None for cell in body.split("|"))


class InlineMark(NamedTuple):
    """A link, autolink or backslash escape markdown-it parsed, in page offsets.

    Attributes:
        rule: `link`, `autolink` or `escape`.
        start: Offset of its first character.
        end: Offset just past its last character.
        label_end: For a link, the offset of the `]` closing its label; `end`
            for the other rules.
    """

    rule: str
    start: int
    end: int
    label_end: int


class BlockKind(StrEnum):
    """The structural elements a page is read into."""

    HEADING = "heading"
    PARAGRAPH = "paragraph"
    LIST = "list"
    TABLE = "table"
    CODE = "code"
    FOOTNOTE = "footnote"
    HTML = "html"
    QUOTE = "quote"


@dataclass(frozen=True, slots=True)
class Block:
    """One structural element of a page, as offsets into the page text.

    `end` excludes the block's final newline and any trailing blank lines, so
    `text[start:end]` is the block. Every span is in page offsets.

    Attributes:
        kind: What the block is.
        start: Offset of the block's first character.
        end: Offset just past the block's last character.
        level: A heading's level, 1 to 6; 0 for every other kind.
        head: A table's header and delimiter rows, or a fenced code block's
            opening fence line; `None` otherwise.
        tail: A fenced code block's closing fence line; `None` when the fence is
            unclosed, for indented code and for every other kind.
        parts: What the block can be split between without cutting a unit: a
            table's body rows, a list's top-level items, a code block's body
            lines. Empty for other kinds.
        atomic: Links, images and inline HTML inside the block that must not be
            cut; for an HTML block, its tags. Empty for code.
        label: A footnote's label; `None` for every other kind.
        marks: Links, autolinks and backslash escapes inside the block, one per
            parse, not merged: what the embedded text leaves out. Empty where
            `atomic` is not parsed inline (code, HTML).
    """

    kind: BlockKind
    start: int
    end: int
    level: int = 0
    head: Span | None = None
    tail: Span | None = None
    parts: tuple[Span, ...] = ()
    atomic: tuple[Span, ...] = ()
    label: str | None = None
    marks: tuple[InlineMark, ...] = ()


def strip_control_characters(text: str) -> str:
    """Normalise line endings and drop control characters from a page.

    `\\r\\n` and a lone `\\r` become `\\n`, then every character of Unicode category
    `Cc` other than tab and newline is removed. Characters that only look like
    controls survive: no-break spaces (`Zs`), private-use characters (`Co`, the
    glyph codes some PDFs carry), the line and paragraph separators, and all
    indentation.
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return "".join(char for char in text if char in "\t\n" or unicodedata.category(char) != "Cc")


def escape_block_markup(text: str) -> str:
    """Make plain text read as paragraphs: escape each line that would open other structure.

    A PDF's text is prose that happens to look like markdown now and then: a line
    that starts `# 3`, `1. `, `> `, `- ` or `|`, a `---` rule, a `[1]: ...` line.
    Written into a markdown page as is, those become headings, lists, quotes, tables
    and reference definitions the document never had. A backslash before the first
    character makes the line text again.

    Control characters and line endings are normalised first
    (:func:`strip_control_characters`), and each line loses its leading spaces and
    tabs: PyMuPDF and OCR text can carry indented lines after whitespace-only ones,
    and four columns of indent would open a code block. The characters escaped are
    all ASCII punctuation, so the backslash is always an escape and never a literal.
    Inline markup (`*`, `_`, links) is left alone.
    """
    return "\n".join(
        _escape_line(line.lstrip(" \t")) for line in strip_control_characters(text).split("\n")
    )


def _escape_line(line: str) -> str:
    """One indentation-free line with a backslash where it would open a block."""
    ordered = _ORDERED_ITEM.match(line)
    if ordered:
        end = ordered.end(1)
        return f"{line[:end]}\\{line[end:]}"
    opens_block = (
        line.startswith(_BLOCK_OPENERS)
        or _ATX_HEADING.match(line)
        or _BULLET_ITEM.match(line)
        or _RULE_LINE.match(line)
        or (line[:1] in ("|", ":", "-") and _is_delimiter_row(line))
    )
    return f"\\{line}" if opens_block else line


def _recording(
    name: str, rule: Callable[[StateInline, bool], bool]
) -> Callable[[StateInline, bool], bool]:
    """Wrap an inline rule so the span it consumes is noted in the parse's `env`.

    Only the top-level source is recorded: the image rule parses its alt text in a
    nested state whose offsets mean nothing to the caller. Recording into `env`
    rather than module state keeps concurrent parses apart. Links, images,
    autolinks and inline HTML go to the atomic spans; links, autolinks and
    escapes to the marks.
    """

    def recorded(state: StateInline, silent: bool) -> bool:
        start = state.pos
        matched = rule(state, silent)
        if matched and not silent and state.src == state.env.get(_SOURCE_KEY):
            if name in _ATOMIC_RULES:
                state.env[_SPANS_KEY].append((start, state.pos))
            if name in _MARKED_RULES:
                # The label was already matched once, so this finds the same `]`.
                label_end = parseLinkLabel(state, start, True) if name == "link" else state.pos
                state.env[_MARKS_KEY].append(InlineMark(name, start, state.pos, label_end))
        return matched

    return recorded


_MARKDOWN = (
    MarkdownIt("commonmark", {"html": True})
    .enable("table")
    .use(footnote_plugin, move_to_end=False, inline=False)
)
for _name, _rule in (
    ("link", rules_inline.link),
    ("image", rules_inline.image),
    ("autolink", rules_inline.autolink),
    ("html_inline", rules_inline.html_inline),
    ("escape", rules_inline.escape),
):
    _MARKDOWN.inline.ruler.at(_name, _recording(_name, _rule))


class _Lines:
    """A page's lines and where each starts, from splitting on `\\n` alone.

    `str.splitlines` would also break on U+2028 and similar, which markdown-it
    does not, and every later offset would drift.
    """

    def __init__(self, text: str) -> None:
        self.lines = text.split("\n")
        self.starts: list[int] = []
        position = 0
        for line in self.lines:
            self.starts.append(position)
            position += len(line) + 1

    def trim(self, first: int, last: int) -> int:
        """The end (exclusive) of lines `first` to `last` without trailing blank lines."""
        while last > first + 1 and not self.lines[last - 1].strip():
            last -= 1
        return last

    def span(self, first: int, last: int) -> Span:
        """Lines `first` up to `last` (exclusive) as offsets, trailing blank lines excluded."""
        end = self.trim(first, last)
        return self.starts[first], self.starts[end - 1] + len(self.lines[end - 1])

    def line(self, number: int) -> Span:
        return self.span(number, number + 1)


def _inline(
    sources: list[Span], text: str, env: EnvType
) -> tuple[tuple[Span, ...], tuple[InlineMark, ...]]:
    """The atomic spans and the marks inside each of the `sources` slices of `text`.

    Atomic spans are links, images, autolinks and inline HTML, overlaps merged.
    Each source is parsed on its own, with the page's `env` so reference-style
    links resolve against the page's definitions.
    """
    found: list[Span] = []
    marks: list[InlineMark] = []
    for base, end in sources:
        source = text[base:end]
        spans: list[Span] = []
        recorded: list[InlineMark] = []
        _MARKDOWN.parseInline(
            source, {**env, _SOURCE_KEY: source, _SPANS_KEY: spans, _MARKS_KEY: recorded}
        )
        found.extend((base + start, base + stop) for start, stop in spans)
        marks.extend(
            InlineMark(mark.rule, base + mark.start, base + mark.end, base + mark.label_end)
            for mark in recorded
        )
    merged: list[Span] = []
    for start, stop in sorted(found):
        if merged and start < merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], stop))
        else:
            merged.append((start, stop))
    return tuple(merged), tuple(marks)


def _is_closed_fence(lines: _Lines, marker: str, first: int, last: int) -> bool:
    """Whether the fence on lines `first` to `last` ends with its own closing line."""
    if last - first < 2:
        return False
    closing = lines.lines[last - 1].strip()
    return (
        len(closing) >= len(marker)
        and closing[0] == marker[0]
        and closing == closing[0] * len(closing)
    )


def _is_ragged_table(lines: _Lines, first: int, last: int) -> bool:
    """Whether a paragraph is a pipe table markdown-it rejected for ragged columns."""
    rows = lines.lines[first:last]
    return (
        len(rows) >= 2 and all(_PIPE_ROW.match(row) for row in rows) and _is_delimiter_row(rows[1])
    )


def _table(lines: _Lines, text: str, first: int, last: int, env: EnvType) -> Block:
    """A table block: the header and delimiter rows, then one part per body row."""
    end = lines.trim(first, last)
    span = lines.span(first, last)
    parts = tuple(lines.line(number) for number in range(first + 2, end))
    atomic, marks = _inline([lines.line(first), *parts], text, env)
    return Block(
        kind=BlockKind.TABLE,
        start=span[0],
        end=span[1],
        head=(lines.starts[first], lines.line(first + 1)[1]),
        parts=parts,
        atomic=atomic,
        marks=marks,
    )


def _fence(lines: _Lines, token: Token, first: int, last: int) -> Block:
    end = lines.trim(first, last)
    span = lines.span(first, last)
    closed = _is_closed_fence(lines, token.markup, first, end)
    body_end = end - 1 if closed else end
    return Block(
        kind=BlockKind.CODE,
        start=span[0],
        end=span[1],
        head=lines.line(first),
        tail=lines.line(end - 1) if closed else None,
        parts=tuple(lines.line(number) for number in range(first + 1, body_end)),
    )


def _list(
    lines: _Lines, text: str, first: int, last: int, items: list[Span], env: EnvType
) -> Block:
    span = lines.span(first, last)
    atomic, marks = _inline([span], text, env)
    return Block(
        kind=BlockKind.LIST,
        start=span[0],
        end=span[1],
        parts=tuple(items),
        atomic=atomic,
        marks=marks,
    )


def _simple(
    kind: BlockKind,
    lines: _Lines,
    text: str,
    first: int,
    last: int,
    env: EnvType,
    *,
    level: int = 0,
    label: str | None = None,
) -> Block:
    span = lines.span(first, last)
    atomic, marks = _inline([span], text, env)
    return Block(
        kind=kind,
        start=span[0],
        end=span[1],
        level=level,
        label=label,
        atomic=atomic,
        marks=marks,
    )


def _read_markdown(text: str) -> list[Block]:
    lines = _Lines(text)
    env: EnvType = {}
    tokens = _MARKDOWN.parse(text, env)

    blocks: list[Block] = []
    covered: set[int] = set()
    for index, token in enumerate(tokens):
        if token.level != 0 or token.map is None:
            continue
        first, last = token.map
        covered.update(range(first, last))
        kind = token.type
        if kind == "heading_open":
            blocks.append(
                _simple(BlockKind.HEADING, lines, text, first, last, env, level=int(token.tag[1]))
            )
        elif kind == "paragraph_open":
            if _is_ragged_table(lines, first, lines.trim(first, last)):
                blocks.append(_table(lines, text, first, last, env))
            else:
                blocks.append(_simple(BlockKind.PARAGRAPH, lines, text, first, last, env))
        elif kind in ("bullet_list_open", "ordered_list_open"):
            items: list[Span] = []
            for later in takewhile(lambda inner: inner.level != 0, tokens[index + 1 :]):
                if later.type == "list_item_open" and later.level == 1 and later.map:
                    items.append(lines.span(*later.map))
            blocks.append(_list(lines, text, first, last, items, env))
        elif kind == "table_open":
            blocks.append(_table(lines, text, first, last, env))
        elif kind == "fence":
            blocks.append(_fence(lines, token, first, last))
        elif kind == "code_block":
            span = lines.span(first, last)
            blocks.append(
                Block(
                    kind=BlockKind.CODE,
                    start=span[0],
                    end=span[1],
                    parts=tuple(
                        lines.line(number) for number in range(first, lines.trim(first, last))
                    ),
                )
            )
        elif kind == "html_block":
            span = lines.span(first, last)
            # Its tags are not parsed as inline markup, so they are found here: a
            # split through `<a href="...">` would leave half a tag in each chunk.
            tags = tuple(tag.span() for tag in _HTML_TAG.finditer(text, span[0], span[1]))
            blocks.append(Block(kind=BlockKind.HTML, start=span[0], end=span[1], atomic=tags))
        elif kind == "blockquote_open":
            blocks.append(_simple(BlockKind.QUOTE, lines, text, first, last, env))
        elif kind == "footnote_reference_open":
            blocks.append(
                _simple(
                    BlockKind.FOOTNOTE,
                    lines,
                    text,
                    first,
                    last,
                    env,
                    label=str(token.meta["label"]),
                )
            )

    blocks.extend(_paragraphs(lines, (n for n in range(len(lines.lines)) if n not in covered)))
    return sorted(blocks, key=lambda block: block.start)


def _paragraphs(lines: _Lines, numbers: Iterable[int]) -> list[Block]:
    """Paragraph blocks for runs of consecutive non-blank lines among `numbers`.

    These are the lines markdown-it consumed without a token - link reference
    definitions - kept so the page's text is never lost. They carry no atomic spans.
    """
    blocks: list[Block] = []
    run: list[int] = []
    for number in [*numbers, -1]:
        if number >= 0 and lines.lines[number].strip() and (not run or number == run[-1] + 1):
            run.append(number)
            continue
        if run:
            span = lines.span(run[0], run[-1] + 1)
            blocks.append(Block(kind=BlockKind.PARAGRAPH, start=span[0], end=span[1]))
        run = [number] if number >= 0 and lines.lines[number].strip() else []
    return blocks


def _read_text(text: str) -> list[Block]:
    lines = _Lines(text)
    return _paragraphs(lines, range(len(lines.lines)))


def read_blocks(text: str, dialect: PageDialect) -> list[Block]:
    """Read a page into blocks, in page order.

    Args:
        text: The page, already passed through :func:`strip_control_characters`.
        dialect: `markdown` for CommonMark with tables and footnotes; `text` for a
            page with no syntax, where blank lines alone separate paragraphs.

    Returns:
        The blocks with non-overlapping offsets. Every non-blank line is in one,
        except thematic breaks, which only separate.
    """
    if dialect == "markdown":
        return _read_markdown(text)
    return _read_text(text)
