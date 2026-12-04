"""Conservative layout reconstruction for the PyMuPDF parser."""

import logging
import re
from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING, TypedDict

if TYPE_CHECKING:
    from pymupdf import Document, Page, Rect

logger = logging.getLogger(__name__)
_PageBox = tuple[float, float, float, float]
_PAGE_NUMBER = re.compile(r"(?:\bpage\s+|^)\d+(?:\s*(?:/|of)\s*\d+)?$", re.IGNORECASE)
_SYMBOL_FONT = re.compile(r"(?:[A-Z]{6}\+)?Symbol(?:MT)?$", re.IGNORECASE)
# Microsoft Symbol fonts store single-byte codes at U+F000 plus the code.
# These letters follow Adobe Symbol encoding. Preserve unknown glyphs verbatim.
_SYMBOL_LETTERS = str.maketrans(
    {
        **dict(zip(map(chr, range(0xF041, 0xF05B)), "ΑΒΧΔΕΦΓΗΙϑΚΛΜΝΟΠΘΡΣΤΥςΩΞΨΖ", strict=True)),
        **dict(zip(map(chr, range(0xF061, 0xF07B)), "αβχδεφγηιϕκλµνοπθρστυϖωξψζ", strict=True)),
        "\uf0b0": "°",
        "\uf0b1": "±",
        "\uf0b4": "\u00d7",
        "\uf0b8": "÷",
    }
)


class _Span(TypedDict):
    text: str
    font: str
    flags: int
    bbox: _PageBox
    color: int
    origin: tuple[float, float]


class _Line(TypedDict):
    bbox: _PageBox
    spans: list[_Span]


class _TextBlock(TypedDict):
    lines: list[_Line]


@dataclass(frozen=True)
class LayoutText:
    box: _PageBox
    text: str
    covered_boxes: tuple[_PageBox, ...] = ()
    baseline: float | None = None


def _text_blocks(page: Page) -> list[_TextBlock]:
    from pymupdf import TEXT_PRESERVE_IMAGES, TEXTFLAGS_DICT

    return page.get_text("dict", flags=TEXTFLAGS_DICT & ~TEXT_PRESERVE_IMAGES)["blocks"]


def _span_text(span: _Span) -> str:
    text = span["text"]
    if _SYMBOL_FONT.fullmatch(span["font"]):
        return text.translate(_SYMBOL_LETTERS)
    return text


def _furniture(page: Page, blocks: list[_TextBlock]) -> dict[_PageBox, tuple[str, str]]:
    """Only explicit pagination on the outermost line is safe to remove."""
    from pymupdf import TEXT_FONT_BOLD

    lines = [line for block in blocks for line in block["lines"] if line["spans"]]
    if not lines:
        return {}
    bounds = page.rect * page.derotation_matrix
    result: dict[_PageBox, tuple[str, str]] = {}
    for edge, line in (
        ("top", min(lines, key=lambda line: line["bbox"][1])),
        ("bottom", max(lines, key=lambda line: line["bbox"][3])),
    ):
        box = line["bbox"]
        margin = box[3] - bounds.y0 if edge == "top" else bounds.y1 - box[1]
        if margin > bounds.height * 0.06 or any(
            span["flags"] & TEXT_FONT_BOLD for span in line["spans"]
        ):
            continue
        text = "".join(_span_text(span) for span in line["spans"]).strip()
        match = _PAGE_NUMBER.search(text)
        if match:
            result[box] = (edge, text[: match.start()].casefold().strip())
    return result


def repeated_furniture(document: Document) -> set[tuple[str, str]]:
    if len(document) < 3:
        return set()
    counts: Counter[tuple[str, str]] = Counter()
    for page in document:
        counts.update(set(_furniture(page, _text_blocks(page)).values()))
    return {key for key, count in counts.items() if count >= len(document) * 0.7}


def page_tables(page: Page) -> list[LayoutText]:
    """Convert found tables in place and keep native line breaks inside cells."""
    page_number = page.number
    assert page_number is not None
    try:
        tables = page.find_tables()
    except RuntimeError, ValueError:
        logger.warning("Could not detect tables on PDF page %d", page_number + 1)
        return []

    parts: list[LayoutText] = []
    for table in tables.tables:
        try:
            content = table.to_markdown(fill_empty=False).strip()
        except RuntimeError, ValueError:
            logger.warning("Could not read a table on PDF page %d", page_number + 1)
            continue
        if content:
            boxes = (table.bbox, table.header.bbox) if table.header.external else (table.bbox,)
            parts.append(LayoutText(boxes[-1], content, boxes))
    return parts


def _inside(box: _PageBox, region: _PageBox) -> bool:
    # Font metrics can put a glyph fractionally beyond a rule.
    left, top, right, bottom = box
    return (
        region[0] - 1 <= left
        and region[1] - 1 <= top
        and right <= region[2] + 1
        and bottom <= region[3] + 1
    )


_FOOTNOTE = re.compile(r"^(\d{1,2})[.)]?\s+(\S.*)$")
_LIST_ITEM = re.compile(r"^([•◦▪‣·])(?:[ \t]+(.*))?$")
_MONOSPACE_BULLET = re.compile(r"(?:[A-Z]{6}\+)?(?:Courier|CourierNew)(?:[-,].*)?$", re.I)


def _note_map(
    blocks: list[_TextBlock], bottom: float
) -> tuple[dict[str, tuple[_PageBox, str]], set[str]]:
    """Match explicit superscript references to numbered notes in the page footer."""
    from pymupdf import TEXT_FONT_SUPERSCRIPT

    notes: dict[str, tuple[_PageBox, str]] = {}
    ambiguous: set[str] = set()
    references: set[str] = set()
    for block in blocks:
        if len(block["lines"]) != 1:
            continue
        line = block["lines"][0]
        text = "".join(_span_text(span) for span in line["spans"]).strip()
        if line["bbox"][1] >= bottom and (match := _FOOTNOTE.match(text)):
            number, note = match.groups()
            if number in notes:
                ambiguous.add(number)
            notes[number] = (line["bbox"], note)
    for block in blocks:
        for line in block["lines"]:
            if line["bbox"][1] < bottom:
                references.update(
                    _span_text(span).strip()
                    for span in line["spans"]
                    if span["flags"] & TEXT_FONT_SUPERSCRIPT
                )
    return notes, references - ambiguous


def _join_list_items(parts: list[LayoutText]) -> list[str]:
    """Join isolated bullets to same-line text and keep relative indentation."""
    result: list[str] = []
    items: list[str] = []
    root: float | None = None
    index = 0
    while index < len(parts):
        part = parts[index]
        index += 1
        match = _LIST_ITEM.match(part.text)
        if match is None:
            if items:
                result.append("\n".join(items))
                items.clear()
                root = None
            result.append(part.text)
            continue
        marker, text = match.groups()
        if text is None and index < len(parts):
            following = parts[index]
            if (
                abs(following.box[1] - part.box[1]) <= 5
                and 0 < following.box[0] - part.box[0] <= 30
                and _LIST_ITEM.match(following.text) is None
            ):
                text = following.text
                index += 1
        if not text:
            result.append(marker)
            continue
        root = part.box[0] if root is None else min(root, part.box[0])
        indent = "    " if part.box[0] - root > 8 else ""
        items.append(f"{indent}- {text}")
    if items:
        result.append("\n".join(items))
    return result


def _format_line(line: _Line, links: list[tuple[_PageBox, str]], highlights: list[_PageBox]) -> str:
    spans = line["spans"]
    text = "".join(_span_text(span) for span in spans).strip()
    if not text:
        return text
    if text == "o" and _MONOSPACE_BULLET.fullmatch(spans[0]["font"]):
        return "◦"
    bbox = line["bbox"]
    for link_box, uri in links:
        if _inside(bbox, link_box):
            text = f"[{text}](<{uri}>)"
            break
        # A link may cover just one of the line's spans.
        linked = "".join(
            _span_text(span) for span in spans if _inside(span["bbox"], link_box)
        ).strip()
        if linked and text.count(linked) == 1:
            text = text.replace(linked, f"[{linked}](<{uri}>)", 1)
    if any(_inside(bbox, highlight) for highlight in highlights):
        text = f"**{text}**"
    if all(
        span["color"] >> 16 >= 128 and span["color"] & 0xFFFF == 0
        for span in spans
        if span["text"].strip()
    ):
        text = f"**Warning:** {text}"
    return text


def _text_annotations(page: Page) -> tuple[list[tuple[_PageBox, str]], list[_PageBox]]:
    from pymupdf import Quad
    from pymupdf.mupdf import PDF_ANNOT_HIGHLIGHT

    # Link destinations are document content. They are displayed, never opened by ingestion.
    links = [
        (tuple(link["from"] * page.derotation_matrix), link["uri"])
        for link in page.get_links()
        if link.get("uri", "").startswith(("http://", "https://"))
        and not any(char in link["uri"] for char in "<>\r\n")
    ]
    highlights = [
        tuple(path["rect"])
        for path in page.get_drawings()
        if path.get("fill") == (1.0, 1.0, 0.0)
        and 8 <= path["rect"].height <= 60
        and any(item[0] == "re" for item in path["items"])
    ]
    for annotation in page.annots(types=(PDF_ANNOT_HIGHLIGHT,)):
        vertices = annotation.vertices
        if vertices:
            highlights.extend(
                tuple(Quad(vertices[i : i + 4]).rect) for i in range(0, len(vertices) - 3, 4)
            )
    return links, highlights


def vector_regions(page: Page) -> list[Rect]:
    """Find bounded line art with diagonals or curves, excluding grids and rules."""
    bounds = page.rect * page.derotation_matrix
    page_number = page.number
    assert page_number is not None
    try:
        paths = page.get_drawings()
        if not paths or len(paths) > 400:
            return []
        nonlinear = [
            path["rect"]
            for path in paths
            if any(
                item[0] == "c"
                or (item[0] == "l" and item[1].x != item[2].x and item[1].y != item[2].y)
                for item in path["items"]
            )
        ]
        if not nonlinear:
            return []
        clusters = page.cluster_drawings(
            clip=bounds, drawings=paths, x_tolerance=10, y_tolerance=10
        )
    except RuntimeError, ValueError:
        logger.warning("Could not read vector drawings on PDF page %d", page_number + 1)
        return []
    return [
        box
        for box in clusters
        if box.width >= 32
        and box.height >= 20
        and any(nonlinear_box in box for nonlinear_box in nonlinear)
    ][:12]


def page_text(page: Page, repeated: set[tuple[str, str]], regions: list[LayoutText]) -> str:
    from pymupdf import TEXT_FONT_SUPERSCRIPT

    blocks = _text_blocks(page)
    bounds = page.rect * page.derotation_matrix
    footnote_start = bounds.y1 - bounds.height * 0.18
    notes, references = _note_map(blocks, footnote_start)
    attached_notes: set[_PageBox] = set()
    furniture = _furniture(page, blocks) if repeated else {}
    covered = [box for region in regions for box in region.covered_boxes]
    parts = list(regions)
    links, highlights = _text_annotations(page)
    for block in blocks:
        lines: list[LayoutText] = []
        for line in block["lines"]:
            box = line["bbox"]
            if furniture.get(box) in repeated or any(_inside(box, region) for region in covered):
                continue
            text = _format_line(line, links, highlights)
            if text:
                applied = dict.fromkeys(
                    _span_text(span).strip()
                    for span in line["spans"]
                    if span["flags"] & TEXT_FONT_SUPERSCRIPT and box[1] < footnote_start
                )
                attached = []
                for key in applied:
                    if key in references and key in notes:
                        note_box, note = notes[key]
                        attached_notes.add(note_box)
                        attached.append(f"[Footnote {key}: {note}]")
                lines.append(
                    LayoutText(
                        box, " ".join((text, *attached)), baseline=line["spans"][0]["origin"][1]
                    )
                )
        if lines and _LIST_ITEM.match(lines[0].text):
            parts.extend(lines)
        elif lines:
            parts.append(
                LayoutText(
                    lines[0].box,
                    "\n".join(line.text for line in lines),
                    baseline=lines[0].baseline,
                )
            )
    parts = [part for part in parts if part.box not in attached_notes]
    parts.sort(
        key=lambda part: (
            part.baseline if part.baseline is not None else part.box[1],
            part.box[0],
        )
    )
    return "\n\n".join(_join_list_items(parts))
