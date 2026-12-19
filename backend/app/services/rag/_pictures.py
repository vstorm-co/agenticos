"""Where a picture's description sits in a page, and the tag that carries it.

A parser that finds a picture writes a token as a paragraph of its own where the
picture sits. The processor keeps the token through chunking, as a span no
chunker cuts, then describes the pictures and :func:`place_pictures` swaps each
token, in every chunk and in the page, for its description tag (or removes it).
A description is added to the chunk that holds its token, never split again, so
a chunk with pictures is longer than the chunk size by their descriptions. The
token never leaves the processor: it is internal.
"""

import html
import re
import unicodedata
import uuid
from bisect import bisect_right
from collections.abc import Collection, Mapping
from itertools import accumulate
from typing import Protocol

from app.services.rag._blocks import Span
from app.services.rag._links import safe_url

PICTURE_LABELS = {"picture": "Image"}
"""The label a preview's placeholder carries, by what the picture is."""

LINK_LIMIT = 300
"""The longest link, as written in a tag, a description tag carries.

The tag is embedded whole, attributes included, so its length counts against
what an embedding model reads; a longer link is left out of the tag."""

_TOKEN = re.compile(r"<!-- agenticos:picture ([0-9a-fA-F-]+) -->")
_WHITESPACE = re.compile(r"\s+")
_ELLIPSIS = "…"
_PARAGRAPH = "\n\n"


class PictureStore(Protocol):
    """Where the pictures of one document are kept, for an agent to open later."""

    async def keep(self, digest: str, data: bytes, mime_type: str, page_num: int) -> str | None:
        """Store a picture once and return its id, or `None` when its document is gone."""

    async def retain(self, digests: Collection[str]) -> None:
        """Drop the pictures this document no longer holds."""


def picture_token(image_id: str) -> str:
    """The marker a parser writes, as a paragraph of its own, where a picture sits."""
    return f"<!-- agenticos:picture {image_id} -->"


def without_tokens(text: str) -> str:
    """`text` with every picture token removed, for measuring what a page says in words."""
    return _TOKEN.sub("", text)


def description_tag(
    description: str,
    *,
    picture_id: str | None,
    limit: int,
    link: str | None = None,
) -> str:
    """The tag that carries a picture's description in indexed text, or `""` when it says nothing.

    `<image_description id="..." link="...">...</image_description>` on one line,
    the id naming the stored picture an agent can open and the link the address the
    picture links to in its document (a full-size file, the page it shows), written
    only when `safe_url` allows it and it is at most :data:`LINK_LIMIT` long. The
    text is collapsed to a single line, stripped of control and invisible format characters (a direction
    override, a zero-width space), and `&`, `<` and `>` are escaped, so a
    description can neither close its tag nor write a token. A description longer
    than `limit` characters - the collection's chunk size - is cut and ends in an
    ellipsis; an escape is never cut in two.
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
    units = [html.escape(char, quote=False) for char in flat]
    if sum(map(len, units)) > limit:
        room = max(limit - len(_ELLIPSIS), 0)
        kept = "".join(units[: bisect_right(list(accumulate(map(len, units))), room)])
        body = kept.rstrip() + _ELLIPSIS
    else:
        body = "".join(units)
    named = f' id="{picture_id}"' if picture_id else ""
    url = safe_url(link) if link else None
    written = None if url is None else html.escape(url, quote=True)
    if written is not None and len(written) <= LINK_LIMIT:
        named += f' link="{written}"'
    return f"<image_description{named}>{body}</image_description>"


def place_pictures(
    text: str, lines: Mapping[str, str], issued_ids: Collection[str]
) -> tuple[str, list[Span]]:
    """Replace each issued token with its line, or remove it.

    Also run with each picture's own token as its line, to make every token a
    paragraph of its own and find the spans a chunker must not cut.

    Args:
        text: A page or a chunk with tokens in it.
        lines: The line to write for each picture id; a picture with none loses
            its token.
        issued_ids: Every id a parser issued. A token text of any other id is the
            document's own words and is left alone.

    Returns:
        The text and where each line sits in it, as offsets, in order. A line is
        always a paragraph of its own.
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
    return out, spans


TAG_OVERHEAD = (
    len(
        description_tag(
            "x",
            picture_id=str(uuid.UUID(int=0)),
            limit=1,
            link="https://" + "a" * (LINK_LIMIT - len("https://")),
        )
    )
    - 1
)
"""What a tag adds around its description, at its longest: the markup, an id and a link."""


def bounded_paragraphs(text: str, bound: int) -> list[str]:
    """`text` in pieces of at most `bound` characters, cut only between paragraphs.

    A chunk the descriptions of its pictures made longer than an embedding model
    may take is split where a description line begins or ends, never inside one;
    a single paragraph longer than `bound` stays whole. Text within the bound is
    returned as it is.
    """
    if len(text) <= bound:
        return [text]
    pieces: list[str] = []
    current = ""
    for paragraph in text.split(_PARAGRAPH):
        joined = f"{current}{_PARAGRAPH}{paragraph}" if current else paragraph
        if current and len(joined) > bound:
            pieces.append(current)
            current = paragraph
        else:
            current = joined
    pieces.append(current)
    return pieces
