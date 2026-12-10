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

import re
import unicodedata

_URL_SCHEMES = frozenset({"http", "https", "mailto"})
_URL_LIMIT = 2048
_URL_ESCAPES = str.maketrans({" ": "%20", "(": "%28", ")": "%29", "<": "%3C", ">": "%3E"})

_CODE = r"(?P<code>(?P<ticks>`+)[^`]*?(?P=ticks))"
_LINK = (
    r"(?P<image>!?)\[(?P<label>(?:\\.|[^\[\]\\\n])*)\]"
    r"\(\s*(?P<target><[^<>\n]*>|(?:[^\s()\\]|\\.|\([^\s()]*\))*)"
    r"(?:\s+(?:\"[^\"\n]*\"|'[^'\n]*'|\([^()\n]*\)))?\s*\)"
)
_INLINE = re.compile(f"{_CODE}|{_LINK}")
_FENCE = re.compile(r"^[ \t]{0,3}(`{3,}|~{3,})", re.M)
_INDENTED = re.compile(r"^(?: {4}|\t)")
_LIST_ITEM = re.compile(r"^[ \t]{0,3}(?:[-*+]|\d{1,9}[.)])(?:[ \t]|$)")


def safe_url(uri: str) -> str | None:
    """`uri` as a markdown link destination, or None when it is not one to write."""
    cleaned = "".join(c for c in uri if unicodedata.category(c) != "Cc").strip()
    scheme = cleaned.split(":", 1)[0].lower() if ":" in cleaned else ""
    url = cleaned.translate(_URL_ESCAPES)
    return url if scheme in _URL_SCHEMES and len(url) <= _URL_LIMIT else None


def _inline(text: str) -> str:
    def keep(match: re.Match[str]) -> str:
        if match.group("code") is not None:
            return match.group(0)
        target = match.group("target")
        if target.startswith("<") and target.endswith(">"):
            target = target[1:-1]
        if safe_url(target) is not None:
            return match.group(0)
        return match.group("label")

    return _INLINE.sub(keep, text)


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
