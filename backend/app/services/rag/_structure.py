"""What a tagged PDF's structure tree says about a page: its headings and its pictures' alt text.

Word, LibreOffice and Chrome tag the PDFs they export: a structure tree names each
part of the page (`H1`-`H6`, `P`, `L`, `Figure`, `Table`) and points at the text
drawn for it. A heading tag is the author's own statement that a line is a
heading, and of which level, so where the tree has headings they are read from it
and the document outline is not used. A PDF without a tree, or with a tree that
never names a heading, is read as before (`_text_layer`: the outline, never font
sizes).

PyMuPDF's structured text read (`TEXT_COLLECT_STRUCTURE`) gives each page's
elements in reading order with the text blocks inside them, but not a figure's
alternative text (`/Alt`). That is read from the tree's objects: each page's
`Figure` elements in the tree's order, matched to the page's figures in reading
order when there are as many of each.

A figure that holds only a picture is in the structured read only when pictures
are kept in it, and the `dict` read then copies every picture's bytes as a PNG:
80 pages of screenshots took 12 s that way against 0.2 s without. So figures are
found in MuPDF's XML of the same read, which names a picture by its box alone.

The tree is the uploader's: it is walked with a bound on the elements read and a
guard against cycles, and a tree that cannot be read is treated as no tree.
"""

import logging
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from app.services.rag._geometry import Box

if TYPE_CHECKING:
    from pymupdf import Document as PDFDocument
    from pymupdf import Page as PDFPage

logger = logging.getLogger(__name__)

ALT_TEXT_LIMIT = 500
"""The most characters of a figure's alternative text kept, which is what reaches the
describer: a hint, not a description."""


def alt_hint(alt: str) -> str:
    """`alt` on one line and cut at :data:`ALT_TEXT_LIMIT`, reading only what it keeps.

    Cut once, where it is read, because the hint is hashed into each placement's
    cache key and a tagged PDF can give one `/Alt` of megabytes to a thousand of
    them. Eight characters read per one kept leaves room for runs of whitespace.
    """
    return " ".join(alt[: 8 * ALT_TEXT_LIMIT].split())[:ALT_TEXT_LIMIT]


HEADING_LEVELS: Mapping[str, int] = {f"H{n}": n for n in range(1, 7)} | {"H": 1, "Title": 1}
"""The standard structure types that are headings, and their markdown level."""

_MAX_ELEMENTS = 50_000
"""The most structure elements read from one document's tree."""

_REFERENCE = re.compile(r"(\d+) 0 R")

_FIGURE = re.compile(
    r'^<struct idx="\d+" bbox="(\S+) (\S+) (\S+) (\S+)" .* std="Figure">$', re.MULTILINE
)
"""A `Figure` element's opening tag in MuPDF's XML of a page, one tag a line, `std` last."""


@dataclass(frozen=True)
class Heading:
    """A heading the tree names: its level and the boxes of the text lines drawn for it."""

    level: int
    lines: tuple[Box, ...]


@dataclass(frozen=True)
class Figure:
    """A figure the tree names on the page, where it is drawn and its alternative text."""

    box: Box
    alt: str | None


@dataclass(frozen=True)
class PageTags:
    """What the tree says about one page."""

    headings: tuple[Heading, ...] | None = None
    """None when the tree names no heading anywhere: the outline is read instead."""
    figures: tuple[Figure, ...] = ()


@dataclass
class DocumentTags:
    """What the tree says about the whole document, read once before its pages."""

    has_headings: bool = False
    """Whether any element of the tree is a heading; without one the outline is used."""
    alts: dict[int, list[str | None]] = field(default_factory=dict)
    """Each page's `Figure` elements' alternative text in the tree's order, by page xref."""


def _name(value: tuple[str, str]) -> str | None:
    kind, text = value
    return text.lstrip("/") if kind == "name" else None


def _references(value: tuple[str, str]) -> list[int]:
    kind, text = value
    if kind in ("xref", "array"):
        return [int(found) for found in _REFERENCE.findall(text)]
    return []


def _role_map(doc: PDFDocument, root: int) -> dict[str, str]:
    kind, text = doc.xref_get_key(root, "RoleMap")
    if kind != "dict":
        return {}
    return dict(re.findall(r"/([^\s/<>\[\]()]+)\s*/([^\s/<>\[\]()]+)", text))


def _standard(role: str, roles: Mapping[str, str]) -> str:
    """The standard type a structure type maps to through the role map, followed a few steps."""
    for _ in range(5):
        if role in HEADING_LEVELS or role == "Figure" or role not in roles:
            return role
        role = roles[role]
    return role


def _elements(doc: PDFDocument, root: int) -> Iterator[tuple[int, int | None]]:
    """Every structure element of the tree, depth first, with the page it inherits."""
    stack: list[tuple[int, int | None]] = [
        (xref, None) for xref in reversed(_references(doc.xref_get_key(root, "K")))
    ]
    seen: set[int] = set()
    while stack and len(seen) < _MAX_ELEMENTS:
        xref, page = stack.pop()
        if xref in seen or not 0 < xref < doc.xref_length():
            continue
        seen.add(xref)
        own = _references(doc.xref_get_key(xref, "Pg"))
        page = own[0] if own else page
        yield xref, page
        children = _references(doc.xref_get_key(xref, "K"))
        stack += [(child, page) for child in reversed(children)]


def document_tags(doc: PDFDocument) -> DocumentTags | None:
    """What the document's structure tree says, or None when it has none it can read."""
    try:
        kind, value = doc.xref_get_key(doc.pdf_catalog(), "StructTreeRoot")
        roots = _references((kind, value))
        if not roots:
            return None
        root = roots[0]
        roles = _role_map(doc, root)
        tags = DocumentTags()
        for xref, page in _elements(doc, root):
            role = _name(doc.xref_get_key(xref, "S"))
            if role is None:
                continue
            standard = _standard(role, roles)
            if standard in HEADING_LEVELS:
                tags.has_headings = True
            elif standard == "Figure" and page is not None:
                alt_kind, alt = doc.xref_get_key(xref, "Alt")
                text = alt_hint(alt) if alt_kind == "string" else ""
                tags.alts.setdefault(page, []).append(text or None)
    except Exception as exc:
        # A broken tree is the uploader's; the document is read as an untagged one.
        logger.warning("Reading the PDF's structure tree failed (%s)", type(exc).__name__)
        return None
    return tags


def _own_lines(blocks: list[dict[str, Any]]) -> Iterator[Box]:
    """The boxes of the text lines under `blocks`, short of a heading nested in them.

    A nested heading's lines are its own, at its own level.
    """
    stack = list(reversed(blocks))
    while stack:
        block = stack.pop()
        if block.get("type") == 0:
            for line in block.get("lines", []):
                x0, y0, x1, y1 = line["bbox"]
                yield (x0, y0, x1, y1)
        elif block.get("type") == 2 and str(block.get("std") or "") not in HEADING_LEVELS:
            stack += reversed(block.get("blocks", []))


def _walk(blocks: list[dict[str, Any]]) -> list[Heading]:
    """The headings among `blocks`, in reading order, a nested one after the one it is in.

    Walked without recursion, as the uploader sets the depth; each element is read
    once for the heading it is in and once for the walk.
    """
    headings: list[Heading] = []
    stack = list(reversed(blocks))
    while stack:
        block = stack.pop()
        if block.get("type") != 2:
            continue
        role = str(block.get("std") or "")
        if role in HEADING_LEVELS and (lines := tuple(_own_lines(block.get("blocks", [])))):
            headings.append(Heading(HEADING_LEVELS[role], lines))
        stack += reversed(block.get("blocks", []))
    return headings


def page_tags(page: PDFPage, tags: DocumentTags, flags: int, *, figures: bool) -> PageTags:
    """What the tree says about `page`: its headings, and its figures with their alt text.

    `flags` are the text flags the page's own read uses, so the lines found here are
    the lines it finds. Figures are read only when `figures` is asked for and the
    tree gives one of the page's figures alt text, and they get it only when the page
    has as many `Figure` elements in the tree as its structured text shows.
    """
    import pymupdf

    alts = tags.alts.get(page.xref, [])
    flags |= pymupdf.TEXT_COLLECT_STRUCTURE
    headings: list[Heading] = []
    boxes: list[Box] = []
    try:
        if tags.has_headings:
            headings = _walk(page.get_text("dict", flags=flags)["blocks"])
        if figures and any(alts):
            xml = page.get_textpage(flags=flags | pymupdf.TEXT_PRESERVE_IMAGES).extractXML()
            boxes = [
                (float(x0), float(y0), float(x1), float(y1))
                for x0, y0, x1, y1 in _FIGURE.findall(xml)
            ]
    except Exception as exc:
        logger.warning(
            "Reading the structure of page %d failed (%s)",
            (page.number or 0) + 1,
            type(exc).__name__,
        )
        return PageTags()
    matched = len(alts) == len(boxes)
    found = [Figure(box, alts[k] if matched else None) for k, box in enumerate(boxes)]
    return PageTags(tuple(headings) if tags.has_headings else None, tuple(found))
