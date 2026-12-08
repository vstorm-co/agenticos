"""Where a picture's description sits in a page, and the line that carries it.

A parser that finds a picture writes a token as a paragraph of its own where the
picture sits. The processor describes the pictures, then :func:`place_pictures`
swaps each token for its description line (or removes it) and reports where the
lines ended up, so the chunkers can keep a line whole and count the pictures a
chunk holds. The token never leaves this step: it is internal.
"""

import re
import unicodedata
from bisect import bisect_right
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from itertools import accumulate

from app.core.exceptions import AppException
from app.services.rag._blocks import Span
from app.services.rag._splitters import Chunk

PICTURE_LABELS = {"picture": "Image"}
"""The label a description line carries, by what the picture is."""

_TOKEN = re.compile(r"<!-- agenticos:picture ([0-9a-fA-F-]+) -->")
_WHITESPACE = re.compile(r"\s+")
_ESCAPED = re.compile(r"([\\\[\]|])")
_ELLIPSIS = "…"
_PARAGRAPH = "\n\n"


class PicturePlacementError(AppException):
    """A picture marker was still in a page after the descriptions were placed."""

    message = "A picture marker was left in the page text"
    code = "PICTURE_PLACEMENT_ERROR"


def picture_token(image_id: str) -> str:
    """The marker a parser writes, as a paragraph of its own, where a picture sits."""
    return f"<!-- agenticos:picture {image_id} -->"


def without_tokens(text: str) -> str:
    """`text` with every picture token removed, for measuring what a page says in words."""
    return _TOKEN.sub("", text)


def description_line(kind: str, description: str, *, limit: int) -> str:
    """One line of at most `limit` characters carrying a picture's description, or `""`.

    The text is collapsed to a single line, stripped of control and invisible
    format characters (a direction override, a zero-width space) and
    escaped so that `\\`, `[`, `]` and `|` stay literal inside the bracketed
    label and inside a table cell. A description that does not fit is cut and
    ends in an ellipsis; an escape is never cut in two.
    """
    flat = _WHITESPACE.sub(" ", description)
    flat = "".join(
        char
        for char in flat
        if char == " "
        or ((char.isprintable() or char > "\x9f") and unicodedata.category(char) != "Cf")
    ).strip()
    if not flat:
        return ""
    opening = f"[{PICTURE_LABELS[kind]}: "
    units = [_ESCAPED.sub(r"\\\1", char) for char in flat]
    room = limit - len(opening) - 1
    if sum(map(len, units)) > room:
        room -= len(_ELLIPSIS)
        kept = "".join(units[: bisect_right(list(accumulate(map(len, units))), room)])
        body = kept.rstrip() + _ELLIPSIS
    else:
        body = "".join(units)
    return f"{opening}{body}]"


def place_pictures(
    text: str, lines: Mapping[str, str], issued_ids: Collection[str]
) -> tuple[str, list[Span]]:
    """Replace each issued token with its description line, or remove it.

    Args:
        text: A page with tokens in it.
        lines: The line to write for each picture id; a picture with none loses
            its token.
        issued_ids: Every id a parser issued. A token text of any other id is the
            document's own words and is left alone.

    Returns:
        The page and where each description line sits in it, as offsets, in order.
        A line is always a paragraph of its own.

    Raises:
        PicturePlacementError: An issued token is still in the result, which means
            a description quoted one back.
    """
    out = ""
    spans: list[Span] = []
    position = 0
    for match in _TOKEN.finditer(text):
        if match.group(1) not in issued_ids:
            continue
        out += text[position : match.start()]
        position = match.end()
        line = lines.get(match.group(1), "")
        follows = text.startswith(_PARAGRAPH, position)
        if line:
            if out and not out.endswith(_PARAGRAPH):
                out += _PARAGRAPH
            spans.append((len(out), len(out) + len(line)))
            out += line
            if not follows and position < len(text):
                out += _PARAGRAPH
        elif follows:
            position += len(_PARAGRAPH)
        elif out.endswith(_PARAGRAPH):
            out = out[: -len(_PARAGRAPH)]
    out += text[position:]
    for surviving in _TOKEN.finditer(out):
        if surviving.group(1) in issued_ids:
            raise PicturePlacementError(details={"page_offset": surviving.start()})
    return out, spans


def count_pictures(chunk: Chunk, page_text: str, spans: Sequence[Span]) -> int:
    """The description lines a chunk holds.

    A chunk that records the page segments it is made of holds the lines lying
    wholly inside one. One that does not (the `markdown` strategy rewrites its
    text) holds the lines found verbatim in it, as many times as the page has them.
    """
    if chunk.segments:
        return sum(any(start <= a and b <= end for start, end in chunk.segments) for a, b in spans)
    wanted = Counter(page_text[a:b] for a, b in spans)
    return sum(min(chunk.text.count(line), placed) for line, placed in wanted.items())
