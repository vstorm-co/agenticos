"""An agent's Markdown as text the Zalo Bot API can format.

Zalo's `parse_mode=markdown` draws bold, italic, strikethrough, headings, lists and
quotes, and keeps the inside of a one-line `code` span as written. It documents no
fenced block, link or table, so those are rewritten here: a fence becomes one code span
per line, a link becomes its text and address, and a table row becomes a plain line.
An address holding `_`, `*` or `~` goes in a code span too, so it is never read as
emphasis and broken.
"""

import re

from app.services.channels.whatsapp_format import split_message

TOKEN_PATTERN = re.compile(r"[0-9]+:[A-Za-z0-9._~-]+")
"""`12345689:abc-xyz`. The token is part of the request path, so nothing else is accepted."""

MAX_TEXT_UNITS = 2000
"""What one Zalo message may hold; counted in UTF-16 units, the strictest reading."""

_FENCE = re.compile(
    r"^[ \t]*(?P<mark>`{3,}|~{3,})[^\n`]*\n(?P<body>.*?)^[ \t]*(?P=mark)[ \t]*$", re.M | re.S
)
_CODE = re.compile(r"`[^`\n]+`")
_LINK = re.compile(r"!?\[([^\]\n]+)\]\((https?://[^)\s]+)\)")
_URL = re.compile(r"https?://[^\s<>()`]+")
_URL_TAIL = "*_~.,;:!?'\""
_TABLE_RULE = re.compile(
    r"^[ \t]*\|?[ \t]*:?-{3,}:?[ \t]*(?:\|[ \t]*:?-{3,}:?[ \t]*)+\|?[ \t]*\n?", re.M
)
_TABLE_ROW = re.compile(r"^[ \t]*\|(.+)\|[ \t]*$", re.M)


def _code_line(line: str) -> str:
    return f"`{line}`" if line.strip() and "`" not in line else line


def to_zalo(markdown: str) -> str:
    """The answer in the subset of Markdown Zalo documents."""
    kept: list[str] = []

    def keep(literal: str) -> str:
        kept.append(literal)
        return f"\x00{len(kept) - 1}\x00"

    def address(match: re.Match[str]) -> str:
        found = match.group(0)
        url = found.rstrip(_URL_TAIL)
        literal = f"`{url}`" if any(mark in url for mark in "_*~") else url
        return keep(literal) + found[len(url) :]

    text = markdown.replace("\x00", "")
    text = _FENCE.sub(
        lambda m: keep("\n".join(map(_code_line, m["body"].rstrip("\n").split("\n")))), text
    )
    text = _CODE.sub(lambda m: keep(m.group(0)), text)
    text = _LINK.sub(lambda m: m[2] if m[1] == m[2] else f"{m[1]} ({m[2]})", text)
    text = _URL.sub(address, text)
    text = _TABLE_RULE.sub("", text)
    text = _TABLE_ROW.sub(lambda m: " | ".join(cell.strip() for cell in m[1].split("|")), text)
    return re.sub(r"\x00(\d+)\x00", lambda m: kept[int(m[1])], text)


def to_messages(markdown: str) -> list[str]:
    """The answer as Zalo messages, each within the limit; none for blank text."""
    return split_message(to_zalo(markdown).strip(), MAX_TEXT_UNITS)
