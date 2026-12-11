"""The one rule for which link addresses reach a document's indexed text.

Every place that writes a markdown link into a document's text writes its address
through :func:`safe_url`: the PyMuPDF text layer, LiteParse's link annotations, a
picture's link and a Word document's hyperlinks. The markdown other parsers and
uploaded files write themselves (Docling, LlamaParse, a web page, a `.md` file) is
held to the same rule by :func:`markdown_with_safe_links`, which the processor runs
over every page: a link or picture reference whose address is not `http`, `https`
or `mailto` keeps its label alone. A `javascript:` or `data:` address is never
indexed, nor is a relative one that means nothing outside the document.
"""

import bisect
import re
import unicodedata

_URL_SCHEMES = frozenset({"http", "https", "mailto"})
_URL_LIMIT = 2048
_URL_ESCAPES = str.maketrans({" ": "%20", "(": "%28", ")": "%29", "<": "%3C", ">": "%3E"})

_TICKS = re.compile(r"`+")
_LINK = re.compile(
    r"(?P<image>!?)\[(?P<label>(?:\\.|[^\[\]\\\n])*)\]"
    r"\(\s*(?P<target><[^<>\n]*>|(?:[^\s()\\]|\\.|\([^\s()]*\))*)"
    r"(?:\s+(?:\"[^\"\n]*\"|'[^'\n]*'|\([^()\n]*\)))?\s*\)"
)
_FENCE = re.compile(r"^([ \t]{0,3}(?:`{3,}|~{3,}))", re.M)
_INDENTED = re.compile(r"^(?: {4}|\t)")
_LIST_ITEM = re.compile(r"^[ \t]{0,3}(?:[-*+]|\d{1,9}[.)])(?:[ \t]|$)")


def safe_url(uri: str) -> str | None:
    """`uri` as a markdown link destination, or None when it is not one to write.

    An address longer than `_URL_LIMIT` is refused before it is read: the same
    oversized target behind thousands of links would otherwise be scanned for each.
    """
    if len(uri) > _URL_LIMIT:
        return None
    cleaned = "".join(c for c in uri if unicodedata.category(c) != "Cc").strip()
    scheme = cleaned.split(":", 1)[0].lower() if ":" in cleaned else ""
    url = cleaned.translate(_URL_ESCAPES)
    return url if scheme in _URL_SCHEMES and len(url) <= _URL_LIMIT else None


def _code_spans(text: str) -> list[tuple[int, int]]:
    """Where `text`'s code spans start and end, in order.

    As CommonMark reads them: a run of backticks opens a span that the next run of
    exactly as many closes, so a span can hold shorter or longer runs, and a run no
    later run matches is literal backticks. Runs are found once and matched by
    length, never by searching on from each one.
    """
    runs = [(found.start(), found.end()) for found in _TICKS.finditer(text)]
    by_length: dict[int, list[int]] = {}
    for k, (start, end) in enumerate(runs):
        by_length.setdefault(end - start, []).append(k)
    spans: list[tuple[int, int]] = []
    k = 0
    while k < len(runs):
        start, end = runs[k]
        same = by_length[end - start]
        later = bisect.bisect_right(same, k)
        if later == len(same):
            k += 1
            continue
        closing = same[later]
        spans.append((start, runs[closing][1]))
        k = closing + 1
    return spans


def _escaped(text: str, at: int) -> bool:
    """Whether the character at `at` follows an odd run of backslashes.

    A link starts at a bracket or a `!`, never a backslash, so the runs looked at
    for a page's links do not overlap: reading them costs the page's length once.
    """
    start = at
    while start and text[start - 1] == "\\":
        start -= 1
    return (at - start) % 2 == 1


def _kept(link: re.Match[str]) -> str:
    """A link as written when its address is safe, else its label alone."""
    target = link.group("target")
    if target.startswith("<") and target.endswith(">"):
        target = target[1:-1]
    return link.group(0) if safe_url(target) is not None else link.group("label")


def _inline(text: str) -> str:
    """`text` with its unsafe links cut to their labels, its code spans as written.

    Whichever starts first wins, as when both were one pattern: a link whose label
    holds a code span is a link, and a code span holding a link is code.
    """
    out: list[str] = []
    pos = 0
    link = _LINK.search(text)
    for start, end in [*_code_spans(text), (len(text), len(text))]:
        while link is not None and link.start() < start:
            if link.start() < pos:
                # A code span already written covered where it starts.
                link = _LINK.search(text, pos)
                continue
            if _escaped(text, link.start()):
                # `\[` is a literal bracket and `\!` a literal mark, so no link
                # opens here; one may still open at the bracket after a `\!`.
                link = _LINK.search(text, link.start() + 1)
                continue
            out += [text[pos : link.start()], _kept(link)]
            pos = link.end()
            link = _LINK.search(text, pos)
        if start >= pos:
            out.append(text[pos:end])
            pos = end
    return "".join(out)


def _outside_indented_code(text: str) -> str:
    """`text` cleaned by `_inline`, except the indented code blocks in it.

    A line indented four spaces or a tab is code when it follows a blank line or
    another code line. Inside a list such a line continues the item instead, so it
    is cleaned: a list's indented code is the rarer reading, and an unclean link the
    worse mistake.
    """
    out: list[str] = []
    prose: list[str] = []
    blank, in_list, in_code = True, False, False
    for line in text.splitlines(keepends=True):
        if not line.strip():
            prose.append(line)
            blank = True
            continue
        indented = _INDENTED.match(line) is not None
        if indented and (in_code or (blank and not in_list)):
            out.append(_inline("".join(prose)))
            prose = []
            out.append(line)
            in_code = True
        else:
            if _LIST_ITEM.match(line):
                in_list = True
            elif blank and not indented:
                in_list = False
            prose.append(line)
            in_code = False
        blank = False
    out.append(_inline("".join(prose)))
    return "".join(out)


def _closes(opening: str, marker: str, after: str) -> bool:
    """Whether `marker`, followed on its line by `after`, closes the fence `opening` opened.

    As CommonMark has it: the same character, at least as many of them, and nothing
    but spaces after it, so a four-backtick fence can show a three-backtick one.
    """
    rest = after.split("\n", 1)[0]
    marker, opening = marker.lstrip(" \t"), opening.lstrip(" \t")
    return marker[0] == opening[0] and len(marker) >= len(opening) and not rest.strip()


def markdown_with_safe_links(text: str) -> str:
    """`text` with each inline link and picture reference to an unsafe address cut to its label.

    Code blocks (fenced or indented) and code spans are left as they are: a link
    written inside one is code, not a link. A link to a safe address is left exactly as written.
    """
    if "](" not in text:
        return text
    parts = _FENCE.split(text)
    # `split` with one group alternates text and fence markers: text, marker, text...
    # A marker keeps the spaces before it, so a fence in a list item stays in it.
    out: list[str] = []
    fenced: str | None = None
    for k, part in enumerate(parts):
        if k % 2:
            if fenced is None:
                fenced = part
            elif _closes(fenced, part, parts[k + 1]):
                fenced = None
            out.append(part)
        elif fenced is None:
            out.append(_outside_indented_code(part))
        else:
            # The fence's own line, then the code up to the next fence marker.
            out.append(part)
    return "".join(out)
