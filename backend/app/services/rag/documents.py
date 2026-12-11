import asyncio
import bisect
import copy
import hashlib
import itertools
import logging
import math
import os
import re
import tempfile
from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple, cast

from app.core.office_convert import (
    OfficeConversionError,
    OfficeConversionTimeout,
    convert_to_pdf,
    soffice_command,
)
from app.services.office_archive import safe_unzip
from app.services.rag import (
    _figures,
    _picture_regions,
    _stream_order,
    _structure,
    _text_layer,
)
from app.services.rag._blocks import PageDialect, escape_block_markup, strip_control_characters
from app.services.rag._links import markdown_with_safe_links, safe_url
from app.services.rag._liteparse_figures import (
    Region,
    crop,
    markdown_with_regions,
    page_regions,
    render_zoom,
    text_layout,
)
from app.services.rag._liteparse_marks import markdown_with_marks
from app.services.rag._liteparse_pictures import markdown_with_tokens, text_with_tokens
from app.services.rag._liteparse_tables import (
    markdown_with_cell_breaks,
    markdown_with_tidy_columns,
)
from app.services.rag._liteparse_tags import (
    figure_alts,
    has_headings,
    markdown_with_headings,
    page_headings,
)
from app.services.rag._pictures import (
    PICTURE_LABELS,
    TAG_OVERHEAD,
    PictureStore,
    bounded_paragraphs,
    description_tag,
    picture_token,
    place_pictures,
    without_tokens,
)
from app.services.rag._running_text import (
    PageText,
    liteparse_page,
    markdown_without,
    running_items,
    text_without,
)
from app.services.rag._running_text import TextItem as RunningItem
from app.services.rag._splitters import (
    Chunk,
    MarkdownHeaderSplitter,
    RecursiveCharacterSplitter,
    TextSplitter,
)
from app.services.rag._structured import StructuredSplitter
from app.services.rag.config import (
    LITEPARSE_OFFICE_FORMATS,
    LITEPARSE_PDF_FORMATS,
    LLAMAPARSE_PDF_FORMATS,
    PYMUPDF_PDF_FORMATS,
    TEXT_FORMATS,
    DocumentExtensions,
    PdfParser,
    RAGSettings,
)
from app.services.rag.image_describer import (
    BaseImageDescriber,
    DescriptionCache,
    DescriptionDeferred,
    ImageDescriptionFailed,
)
from app.services.rag.models import (
    DESCRIPTION_MAX_CHARS,
    Document,
    DocumentImage,
    DocumentMetadata,
    DocumentPage,
    DocumentPageChunk,
    PictureFate,
    PictureOutcome,
    PictureRecord,
    SkippedPicture,
    SkipReason,
)
from app.services.rag.parser_errors import ParserEndpoint

if TYPE_CHECKING:
    from pymupdf import Document as PDFDocument
    from pymupdf import Page as PDFPage
    from pymupdf.table import Table as PDFTable

    from app.services.rag.docling import ParserTaskStore


logger = logging.getLogger(__name__)

# Markdown reconstruction wraps a page with no text in an empty fenced block, so
# ``"```text\n\n```"`` is what an unreadable scan looks like once it reaches us.
# It is not whitespace, so a plain `.strip()` keeps it, and the page goes on to
# be embedded as a chunk that says nothing and matches nothing.
_MARKDOWN_NOISE = re.compile(r"```[a-z]*|`|\s+")


def has_indexable_text(content: str) -> bool:
    """Whether a parsed page carries anything worth embedding.

    Public because it is also the honest answer to "did this document parse to
    anything" when the stored chunks are read back for display.
    """
    return bool(_MARKDOWN_NOISE.sub("", content))


class BaseDocumentParser(ABC):
    allowed = [f"{ext.value}" for ext in DocumentExtensions]

    def is_file_existing(self, filepath: Path) -> bool:
        return Path.exists(filepath)

    def is_extension_allowed(self, filepath: Path) -> bool:
        return filepath.suffix.lower() in self.allowed and self.is_file_existing(filepath)

    def get_document_metadata(self, filepath: Path) -> DocumentMetadata:
        content_hash = hashlib.sha256(filepath.read_bytes()).hexdigest()
        return DocumentMetadata(
            filename=filepath.name,
            filesize=filepath.stat().st_size,
            filetype=filepath.suffix.replace(".", ""),
            source_path=str(filepath.resolve()),
            content_hash=content_hash,
        )

    @abstractmethod
    async def parse(self, filepath: Path) -> Document:
        """Parse a file and read its content into a Document object.
        Args:
            filepath: Path to the file to parse.
        Returns:
            Document object with parsed content and metadata.
        """


class TextDocumentParser(BaseDocumentParser):
    """Parser for text-based documents (TXT, MD).
    Uses Python's built-in file reading capabilities to extract
    text content from plain text and Markdown files.
    """

    # Narrower than the base class, which lists everything the pipeline reads.
    # `is_extension_allowed` lower-cases before comparing, so this is also what
    # makes `README.MD` work: the upload endpoint validates a lower-cased
    # extension, and a parser that then compared `filepath.suffix` verbatim
    # refused in a worker the file the API had just accepted.
    allowed = [".txt", ".md"]

    def _parse_text_file(self, filepath: Path) -> Document:
        """Extract raw text from a TXT or MD file.
        Args:
            filepath: Path to the text file.
        Returns:
            Document object with the file content.
        """
        with open(filepath, encoding="utf-8") as f:
            page = DocumentPage(
                page_num=1,
                content=f.read(),
                # A `.txt` upload has no markup; `#` and indentation in it are text.
                dialect="text" if filepath.suffix.lower() == ".txt" else "markdown",
            )

        return Document(pages=[page], metadata=self.get_document_metadata(filepath))

    async def parse(self, filepath: Path) -> Document:
        """Parse a text file (TXT or MD).

        Args:
            filepath: Path to the text file.

        Returns:
            Document object with parsed content.

        Raises:
            ValueError: If the file extension is not supported.
        """
        if not self.is_extension_allowed(filepath):
            raise ValueError(f"Extension {filepath.suffix} not supported by TextDocumentParser")

        return self._parse_text_file(filepath)


def _markdown_cell(text: str) -> str:
    """One table cell's text, safe inside a markdown row."""
    return " ".join(text.split()).replace("|", "\\|")


def _markdown_table(table: Any) -> str:
    """A Word table as a markdown table, its first row as the header.

    Merged cells repeat their text in every grid position they span - that is
    how python-docx reports them, and it keeps every row the same width.
    """
    rows = [[_markdown_cell(cell.text) for cell in row.cells] for row in table.rows]
    if not rows:
        return ""
    width = max(len(row) for row in rows)
    rows = [row + [""] * (width - len(row)) for row in rows]
    lines = ["| " + " | ".join(rows[0]) + " |", "|" + "---|" * width]
    lines += ["| " + " | ".join(row) + " |" for row in rows[1:]]
    return "\n".join(lines)


def _linked_text(paragraph: Any) -> str:
    """A paragraph's text with each hyperlink to a web address as `[text](url)`.

    A link to a bookmark in the document, or to an address `safe_url` refuses,
    keeps its text alone; so does one whose text would close the label early.
    """
    from docx.text.hyperlink import Hyperlink

    parts: list[str] = []
    for inner in paragraph.iter_inner_content():
        text = inner.text
        if isinstance(inner, Hyperlink) and text.strip():
            url = safe_url(inner.url) if inner.address else None
            if url is not None and text.count("[") == text.count("]"):
                lead, core, trail = _around(text)
                parts.append(f"{lead}[{core}]({url}){trail}")
                continue
        parts.append(text)
    return "".join(parts)


def _around(text: str) -> tuple[str, str, str]:
    """`text` split into its leading spaces, its words and its trailing spaces."""
    core = text.strip()
    start = text.index(core)
    return text[:start], core, text[start + len(core) :]


def _markdown_heading(paragraph: Any) -> str:
    """A paragraph's text, as a markdown heading when its style is one; links kept in a body."""
    text = paragraph.text.strip()
    if not text:
        return ""
    style = (paragraph.style.name if paragraph.style is not None else "") or ""
    if style == "Title":
        return f"# {text}"
    if style.startswith("Heading "):
        level = style.removeprefix("Heading ")
        if level.isdigit():
            return f"{'#' * min(int(level), 6)} {text}"
    return _linked_text(paragraph).strip()


class DocxDocumentParser(BaseDocumentParser):
    """Reads a Word document when the collection's parser does not.

    PyMuPDF opens a `.docx` but lays it out without its tables - a free MuPDF
    renders a Word table as a column of cells with no borders and no structure
    (`find_tables` finds nothing), and only the commercial PyMuPDF Pro reads
    Office layout faithfully. So a `.docx` under PyMuPDF comes here instead, and
    the body is read in document order: headings as markdown headings, tables
    as markdown tables, every other paragraph as text with its web links as
    markdown links. One page: Word has no
    pages until something lays it out, and citations treat `.docx` as unpaged.
    """

    allowed = [".docx"]

    async def parse(self, filepath: Path) -> Document:
        """Read a `.docx` into one page of markdown.

        Raises:
            ValueError: If the file is not a `.docx`, or unpacks past the
                archive bounds.
        """
        if not self.is_extension_allowed(filepath):
            raise ValueError(f"Extension {filepath.suffix} not supported by DocxDocumentParser")
        # Unzipping and parsing a large document is CPU work; off the event loop.
        return await asyncio.to_thread(self._read, filepath)

    def _read(self, filepath: Path) -> Document:
        # Imported where a .docx is read: every worker loads this module, and most
        # never read one (#2225).
        from docx import Document as WordDocument
        from docx.table import Table

        # Through the bounded unzip the chat's office files take: a DOCX is a ZIP,
        # and a few megabytes can inflate to gigabytes (#2248). Over a bound is a
        # `ValueError`, the document's own failure.
        word: Any = WordDocument(safe_unzip(filepath.read_bytes()))
        blocks = [
            _markdown_table(block) if isinstance(block, Table) else _markdown_heading(block)
            for block in word.iter_inner_content()
        ]
        content = "\n\n".join(block for block in blocks if block)
        return Document(
            pages=[DocumentPage(page_num=1, content=content)],
            metadata=self.get_document_metadata(filepath),
        )


_SAME_BASELINE = 1.0
"""How far apart, in points, two lines' baselines may be and still be one line of a cell."""

_CellLine = tuple[float, float, float, str]
"""A cell's share of one text line: the line's top and left, its baseline and the text."""

_Box = tuple[float, float, float, float]


def _box(bbox: Sequence[float]) -> _Box:
    return (bbox[0], bbox[1], bbox[2], bbox[3])


def _holds_centre(outer: _Box, inner: _Box) -> bool:
    """Whether the centre of `inner` is inside `outer`."""
    x, y = (inner[0] + inner[2]) / 2, (inner[1] + inner[3]) / 2
    return outer[0] <= x <= outer[2] and outer[1] <= y <= outer[3]


def _overlaps(table: _Box, block: _Box) -> bool:
    """Whether a block and a table's box share an area; touching edges do not count."""
    return (
        block[0] < table[2] and block[2] > table[0] and block[1] < table[3] and block[3] > table[1]
    )


def _sits_above(table: _Box, block: _Box) -> bool:
    """Whether a block overlaps a table's box while its centre is above the table's."""
    return _overlaps(table, block) and block[1] + block[3] < table[1] + table[3]


def _cell_line_text(text: str) -> str:
    """One line of a cell, safe inside a markdown row.

    A backslash right before a `|` would otherwise escape the escape and leave the
    pipe a delimiter, so those backslashes are doubled first.
    """
    collapsed = " ".join(strip_control_characters(text).split())
    return re.sub(r"(\\*)\|", lambda found: found.group(1) * 2 + "\\|", collapsed)


def _cell_text(lines: list[_CellLine]) -> str:
    """A cell's text: a space between lines on one baseline, `<br>` between baselines."""
    groups: list[list[_CellLine]] = []
    for line in sorted(lines, key=lambda item: (item[0], item[1])):
        if groups and abs(line[2] - groups[-1][0][2]) <= _SAME_BASELINE:
            groups[-1].append(line)
        else:
            groups.append([line])
    return "<br>".join(
        " ".join(_cell_line_text(line[3]) for line in sorted(group, key=lambda item: item[1]))
        for group in groups
    )


class _CellIndex:
    """Finds the cell holding a point without scanning the whole table.

    Rows are kept as vertical bands sorted by their top, with the lowest bottom
    reached so far beside each, so a point's candidate rows are found by bisection
    and only those rows' cells are compared.
    """

    def __init__(self, cells: list[list[_Box | None]]) -> None:
        self._cells = cells
        bands = sorted(
            (min(cell[1] for cell in present), max(cell[3] for cell in present), index)
            for index, row in enumerate(cells)
            if (present := [cell for cell in row if cell is not None])
        )
        self._bands = bands
        self._tops = [band[0] for band in bands]
        self._reach: list[float] = []
        for _, bottom, _ in bands:
            self._reach.append(max(bottom, self._reach[-1]) if self._reach else bottom)

    def at(self, x: float, y: float) -> tuple[int, int] | None:
        """The (row, column) of the cell holding the point, if any."""
        position = bisect.bisect_right(self._tops, y) - 1
        while position >= 0 and self._reach[position] >= y:
            _, bottom, row_index = self._bands[position]
            if y <= bottom:
                for column_index, cell in enumerate(self._cells[row_index]):
                    if cell is not None and cell[0] <= x <= cell[2] and cell[1] <= y <= cell[3]:
                        return row_index, column_index
            position -= 1
        return None


def _table_cells(table: PDFTable) -> list[list[_Box | None]]:
    return [list(row.cells) for row in table.rows]


_BlockLine = tuple[float, list[tuple[float, float, str]]]
"""A raw text line of a block: its top, and each character's centre and text."""


def _text_flags(base: int) -> int:
    """`base` with ligatures expanded: a page's `ﬂoor` reads as `floor`, as it is searched for."""
    import pymupdf

    return base & ~pymupdf.TEXT_PRESERVE_LIGATURES


def _block_lines(page: PDFPage, block: _Box) -> list[_BlockLine]:
    """The raw lines of a text block, keeping the characters whose centre is in the block.

    PyMuPDF can group a caption or a paragraph with the cell text beside it into
    one block, even across several tables.
    """
    import pymupdf

    lines: list[_BlockLine] = []
    flags = _text_flags(pymupdf.TEXTFLAGS_RAWDICT)
    for raw in page.get_text("rawdict", clip=block, flags=flags)["blocks"]:
        if raw["type"] != 0:
            continue
        for line in raw["lines"]:
            chars: list[tuple[float, float, str]] = []
            for span in line["spans"]:
                for char in span["chars"]:
                    x0, y0, x1, y1 = char["bbox"]
                    if _holds_centre(block, (x0, y0, x1, y1)):
                        text = _text_layer.symbol_char(span["font"], char["c"])
                        chars.append(((x0 + x1) / 2, (y0 + y1) / 2, text))
            lines.append((line["bbox"][1], chars))
    return lines


def _outside_cells(lines: list[_BlockLine], indexes: list[_CellIndex]) -> list[tuple[float, str]]:
    """The lines of a text block that lie outside every cell of the given tables, with their tops.

    The tables keep the characters in their cells; these are the rest.
    """
    found: list[tuple[float, str]] = []
    for top, chars in lines:
        text = " ".join(
            "".join(
                char for x, y, char in chars if all(index.at(x, y) is None for index in indexes)
            ).split()
        )
        if text:
            found.append((top, text))
    return found


def _table_rows(page: PDFPage, table: PDFTable) -> list[list[str]]:
    """A table's cell text, row by row, every row as wide as the table.

    The page's characters are read once for the whole table and each goes to the
    cell its centre is in. Cutting the page at a cell's edge instead would split a
    character that overhangs it and misread a value too wide for its cell. A
    merged cell's covered positions come back empty.
    """
    import pymupdf

    cells = _table_cells(table)
    index = _CellIndex(cells)
    width = max((len(row) for row in cells), default=0)
    found: dict[tuple[int, int], list[_CellLine]] = {}
    flags = _text_flags(pymupdf.TEXTFLAGS_RAWDICT)
    for block in page.get_text("rawdict", clip=table.bbox, flags=flags)["blocks"]:
        if block["type"] != 0:
            continue
        for line in block["lines"]:
            chars_by_cell: dict[tuple[int, int], tuple[float, list[str]]] = {}
            for span in line["spans"]:
                for char in span["chars"]:
                    x0, y0, x1, y1 = char["bbox"]
                    cell = index.at((x0 + x1) / 2, (y0 + y1) / 2)
                    if cell is not None:
                        baseline, chars = chars_by_cell.setdefault(cell, (char["origin"][1], []))
                        chars.append(_text_layer.symbol_char(span["font"], char["c"]))
            for cell, (baseline, chars) in chars_by_cell.items():
                text = "".join(chars)
                if text.strip():
                    found.setdefault(cell, []).append(
                        (line["bbox"][1], line["bbox"][0], baseline, text)
                    )
    return [[_cell_text(found.get((r, c), [])) for c in range(width)] for r in range(len(cells))]


def _render_table(page: PDFPage, table: PDFTable) -> str:
    """A table as markdown, its first row as the header; `""` when no cell holds text."""
    rows = _table_rows(page, table)
    if not any(cell for row in rows for cell in row):
        return ""
    lines = ["| " + " | ".join(rows[0]) + " |", "| " + " | ".join(["---"] * len(rows[0])) + " |"]
    lines += ["| " + " | ".join(row) + " |" for row in rows[1:]]
    return "\n".join(lines)


def _box_area(box: tuple[float, float, float, float]) -> float:
    return max(box[2] - box[0], 0.0) * max(box[3] - box[1], 0.0)


def _displayed(
    box: tuple[float, float, float, float], size: tuple[float, float], rotation: int
) -> tuple[tuple[float, float, float, float], tuple[float, float]]:
    """A box and its page measured before a /Rotate, as the page is displayed after it.

    A preview draws the page as it is displayed, so a picture's frame has to be
    in that space too. Turns are clockwise, about a top-left origin.
    """
    width, height = size
    x0, y0, x1, y1 = box
    match rotation % 360:
        case 90:
            return (height - y1, x0, height - y0, x1), (height, width)
        case 180:
            return (width - x1, height - y1, width - x0, height - y0), (width, height)
        case 270:
            return (y0, width - x1, y1, width - x0), (height, width)
        case _:
            return box, size


def _scan_record(page: DocumentPage) -> PictureRecord:
    """A scan the index will read: the whole page, as it is displayed."""
    size = page.page_size
    if size is not None and page.rotation % 180 == 90:
        size = size[1], size[0]
    return PictureRecord(
        page_num=page.page_num,
        fate=PictureFate.PENDING,
        bbox=None if size is None else (0.0, 0.0, size[0], size[1]),
        page_size=size,
        scan=True,
    )


def _picture_record(page: DocumentPage, image: DocumentImage, fate: PictureFate) -> PictureRecord:
    box, size = image.bbox, page.page_size
    if box is not None and size is not None:
        box, size = _displayed(box, size, page.rotation)
    return PictureRecord(
        page_num=page.page_num,
        fate=fate,
        bbox=box,
        page_size=size,
        description=image.description[:DESCRIPTION_MAX_CHARS]
        if fate is PictureFate.DESCRIBED
        else "",
    )


def _skipped_record(
    page: DocumentPage, skipped: SkippedPicture, numbers: Mapping[str, int]
) -> PictureRecord:
    """A picture not described on its own; `numbers` places the pictures listed before it."""
    box, size = skipped.bbox, page.page_size
    if box is not None and size is not None:
        box, size = _displayed(box, size, page.rotation)
    return PictureRecord(
        page_num=page.page_num,
        fate=PictureFate.SKIPPED,
        bbox=box,
        page_size=size,
        reason=skipped.reason,
        refers_to=None if skipped.refers_to is None else numbers.get(skipped.refers_to),
    )


def _answer_id(sha: str, alt_text: str | None) -> str:
    """What identifies a picture's description: its bytes, and the hint it was asked with.

    A tagged PDF's alternative text goes to the model with the picture
    (`describe_with_hint`), so the same picture under other alternative text is
    another question, with an answer of its own in the cache.
    """
    if not alt_text:
        return sha
    return hashlib.sha256(f"{sha}\n{alt_text}".encode()).hexdigest()


DESCRIBE_ATTEMPTS = 3
"""How many times one picture is sent to the model before it is left undescribed."""

DESCRIBE_BACKOFF_SECONDS = (2.0, 8.0)
"""The wait before the second and the third attempt."""


async def _describe(describer: BaseImageDescriber, image: DocumentImage) -> str | None:
    """The model's description of one picture, or `None` when it could not be had.

    Only a temporary failure (a timeout, a rate limit, a server error) is tried
    again; a picture the provider rejected would be rejected again. An empty
    answer is an answer: the model saw nothing worth saying.

    Raises:
        ImageModelUnusable: The model cannot be used at all; retrying cannot help.
        DescriptionDeferred: A preview parse, which asks the model nothing.
    """
    for attempt in range(DESCRIBE_ATTEMPTS):
        if attempt:
            await asyncio.sleep(DESCRIBE_BACKOFF_SECONDS[attempt - 1])
        try:
            if image.alt_text:
                return await describer.describe_with_hint(
                    image.image_bytes, image.mime_type, image.alt_text
                )
            return await describer.describe(image.image_bytes, image.mime_type)
        except ImageDescriptionFailed as exc:
            if (exc.details or {}).get("kind") != "temporary":
                return None
    return None


def _with_pictures(chunk: Chunk, lines: Mapping[str, str], issued: set[str]) -> tuple[str, int]:
    """A chunk's text with its tokens replaced by their lines, and how many lines it holds."""
    text, spans = place_pictures(chunk.text, lines, issued)
    return text, len(spans)


def _bounded(
    text: str, image_count: int, lines: Mapping[str, str], bound: int
) -> list[tuple[str, int]]:
    """A placed chunk, or its pieces when its descriptions took it past `bound`, with their counts."""
    pieces = bounded_paragraphs(text, bound)
    if len(pieces) == 1:
        return [(text, image_count)]
    placed = {line for line in lines.values() if line}
    return [(piece, sum(piece.count(line) for line in placed)) for piece in pieces]


_Drawing = dict[str, Any]
"""One path as `Page.get_drawings` returns it; PyMuPDF types these dicts as untyped."""


def _encloses(outer: _Box, inner: _Box) -> bool:
    return (
        outer[0] <= inner[0]
        and outer[1] <= inner[1]
        and outer[2] >= inner[2]
        and outer[3] >= inner[3]
    )


def _visible_paths(drawings: list[_Drawing]) -> list[_Drawing]:
    """The paths of a page without the fills painted over the same colour.

    A fill-only path lying inside an earlier kept fill-only path of the same colour
    and opacity shows nothing, so it is left out. Strokes and fills with a stroke are
    always kept.
    """
    painted: dict[tuple[object, object], list[_Box]] = {}
    visible: list[_Drawing] = []
    for path in drawings:
        if path["type"] == "f":
            box = _box(path["rect"])
            earlier = painted.setdefault((path["fill"], path.get("fill_opacity")), [])
            if any(_encloses(other, box) for other in earlier):
                continue
            earlier.append(box)
        visible.append(path)
    return visible


def _unrotated_size(page: PDFPage) -> tuple[float, float]:
    """The page's width and height in points, as drawn before its /Rotate is applied."""
    rect = page.rect * page.derotation_matrix
    return float(rect.width), float(rect.height)


def _clipped_box(page: PDFPage, box: tuple[float, ...]) -> tuple[float, float, float, float]:
    """A placement's box limited to the unrotated page, so a bleed does not inflate its area."""
    width, height = _unrotated_size(page)
    x0, y0, x1, y1 = box
    return max(x0, 0.0), max(y0, 0.0), min(x1, width), min(y1, height)


_PAGE_COLOUR = (1.0, 1.0, 1.0)
"""The colour PyMuPDF reports for white paint, the page's own: it leaves no ink."""

_MAX_PLACEMENTS = 1_000
"""Pictures one page may draw before its pictures are skipped.

A page can draw one embedded picture millions of times from a few kilobytes,
and listing those placements costs memory for each; a real page draws far fewer.
"""


def _draws_too_many_pictures(page: PDFPage) -> bool:
    """Whether `page` draws more than `_MAX_PLACEMENTS` pictures, stopping at the first past it.

    Counted by running the page through a device that only counts picture draws,
    so nothing is kept per placement, and aborted as soon as the count is over. A
    stencil mask painted with a pattern is drawn as an image-mask clip, and
    `get_image_info` lists it as a picture, so the clip counts as one.
    """
    import pymupdf

    mupdf = pymupdf.mupdf
    cookie = mupdf.FzCookie()

    class _Counter(mupdf.FzDevice2):
        def __init__(self) -> None:
            super().__init__()
            self.use_virtual_fill_image()
            self.use_virtual_fill_image_mask()
            self.use_virtual_clip_image_mask()
            self.count = 0

        def _drawn(self) -> None:
            self.count += 1
            if self.count > _MAX_PLACEMENTS:
                cookie.m_internal.abort = 1

        def fill_image(self, *_: object) -> None:
            self._drawn()

        def fill_image_mask(self, *_: object) -> None:
            self._drawn()

        def clip_image_mask(self, *_: object) -> None:
            self._drawn()

    counter = _Counter()
    mupdf.fz_run_page(page.this, counter, mupdf.FzMatrix(), cookie)
    return counter.count > _MAX_PLACEMENTS


# Running headers and footers start in the top or bottom share of a page this size.
_MARGIN_SHARE = 0.15


def _in_margin(top: float, height: float) -> bool:
    """Whether a block starting at `top` starts where running headers and footers sit."""
    share = top / height if height else 0.0
    return share < _MARGIN_SHARE or share > 1 - _MARGIN_SHARE


class _PageLines(NamedTuple):
    """A page's text lines, read once, and which of them leave its text.

    `dropped` holds the indexes of the running header and footer lines and of the
    lines that are a drawn figure's labels, rendered with the figure.
    """

    lines: list[_figures.Line]
    dropped: set[int]


_NO_LINES = _PageLines([], set())


class _PageBlock(NamedTuple):
    """A block of the page in reading order, shaped like PyMuPDF's `blocks` tuples.

    `raw` is a text block's `rawdict` lines, which `_text_layer` renders; an image
    block or a rendered region has none.
    """

    x0: float
    y0: float
    x1: float
    y1: float
    text: str
    number: int
    type: int
    raw: _text_layer.RawBlock | None = None


def _page_block(raw: dict[str, Any]) -> _PageBlock:
    """A `rawdict` block as a `_PageBlock`, its text the lines its characters spell."""
    x0, y0, x1, y1 = raw["bbox"]
    if raw["type"] != 0:
        return _PageBlock(x0, y0, x1, y1, "", raw["number"], raw["type"])
    text = "".join(
        "".join(char["c"] for span in line["spans"] for char in span["chars"]) + "\n"
        for line in raw["lines"]
    )
    return _PageBlock(x0, y0, x1, y1, text, raw["number"], 0, cast("_text_layer.RawBlock", raw))


_OVERPRINT = 2.0
"""Points a line may sit from an earlier one with its text and still be that line again."""

_NEIGHBOUR_CELLS = tuple(itertools.product((-1, 0, 1), repeat=4))
"""The cells of `_OVERPRINT` points around a box's edges where a copy of it can lie."""


def _without_overprint(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """`rawdict` blocks without a line drawn again over an earlier one.

    Some tools fake bold, or a shadow, by drawing the same text twice a fraction of
    a point apart; MuPDF reads the copy as another line of the block, or a block of
    its own, and every word was indexed twice. A line goes when its text equals an
    earlier line's and each edge of its box is within `_OVERPRINT` of that line's;
    a block left with no line goes, and one that lost a line is boxed to the rest.

    A kept line is filed by its text and the cell of `_OVERPRINT` points each edge
    falls in, so a copy is looked for in the cells around its own, never among
    every line with its text: an upload can repeat one word thousands of times.
    No two kept lines share a cell, as the second would be a copy of the first.
    """
    seen: dict[tuple[str, int, int, int, int], Sequence[float]] = {}
    texts: set[str] = set()
    kept: list[dict[str, Any]] = []
    for block in blocks:
        if block["type"] != 0:
            kept.append(block)
            continue
        lines = []
        for line in block["lines"]:
            text = "".join(char["c"] for span in line["spans"] for char in span["chars"])
            box = line["bbox"]
            x0, y0, x1, y1 = (math.floor(edge / _OVERPRINT) for edge in box)
            if (
                text.strip()
                and text in texts
                and any(
                    (earlier := seen.get((text, x0 + a, y0 + b, x1 + c, y1 + d))) is not None
                    and all(abs(e - f) <= _OVERPRINT for e, f in zip(box, earlier, strict=True))
                    for a, b, c, d in _NEIGHBOUR_CELLS
                )
            ):
                continue
            texts.add(text)
            seen.setdefault((text, x0, y0, x1, y1), box)
            lines.append(line)
        if len(lines) == len(block["lines"]):
            kept.append(block)
        elif lines:
            boxes = [line["bbox"] for line in lines]
            bbox = (
                min(b[0] for b in boxes),
                min(b[1] for b in boxes),
                max(b[2] for b in boxes),
                max(b[3] for b in boxes),
            )
            kept.append(block | {"lines": lines, "bbox": bbox})
    return kept


def _without_lines(blocks: list[dict[str, Any]], page_lines: _PageLines) -> list[dict[str, Any]]:
    """`rawdict` blocks without the page's dropped lines.

    A text block holds the page lines whose centre lies in its box. One that holds
    a dropped line loses the raw lines that dropped line covers, boxed to the rest;
    one left with none goes. Every other block is returned as it was read. This
    runs on the lines as drawn, before `_stream_order` joins a line's fragments,
    whose joined box need not hold the centre of any one of them.
    """
    if not page_lines.dropped:
        return blocks
    kept: list[dict[str, Any]] = []
    for block in blocks:
        own = (
            [
                i
                for i, line in enumerate(page_lines.lines)
                if _holds_centre(_box(tuple(block["bbox"])), line.box)
            ]
            if block["type"] == 0
            else []
        )
        gone = [page_lines.lines[i].box for i in page_lines.dropped.intersection(own)]
        if not gone:
            kept.append(block)
            continue
        rest = [
            line
            for line in block["lines"]
            if not any(_holds_centre(box, _box(line["bbox"])) for box in gone)
        ]
        if rest:
            x0, y0 = min(ln["bbox"][0] for ln in rest), min(ln["bbox"][1] for ln in rest)
            x1, y1 = max(ln["bbox"][2] for ln in rest), max(ln["bbox"][3] for ln in rest)
            kept.append(block | {"bbox": (x0, y0, x1, y1), "lines": rest})
    return kept


def _corner_arc(start: Any, end: Any, rect: Any, reach: float) -> bool:
    """Whether a curve from `start` to `end` rounds one corner of `rect`.

    It runs from one vertical edge to one horizontal edge, and short of the middle of
    either side: a rounded rectangle's corner. A circle's or an ellipse's quarter
    reaches the middle of both sides, so it is not one.
    """
    on_side = [abs(p.x - rect.x0) <= reach or abs(p.x - rect.x1) <= reach for p in (start, end)]
    on_top = [abs(p.y - rect.y0) <= reach or abs(p.y - rect.y1) <= reach for p in (start, end)]
    return (
        ((on_side[0] and on_top[1]) or (on_top[0] and on_side[1]))
        and abs(end.x - start.x) < rect.width / 2 - reach
        and abs(end.y - start.y) < rect.height / 2 - reach
    )


def _figure_path(drawing: _Drawing) -> _figures.Path | None:
    """A PyMuPDF path as the drawn-figure rule reads it; None when it leaves no ink.

    A fill in the page colour without a stroke, or a path with neither, paints
    nothing a reader sees. A path is box-like when it is its own box: rectangles and
    segments along its edges, and the arcs rounding its corners (`_corner_arc`);
    nothing else curved or diagonal. A path of several outlines, each inside the one
    before, is a frame (Chrome fills a CSS border as the outline of its outer edge
    and of its inner edge) and box-like when every outline is box-like in its own box.
    """
    stroked = drawing.get("color") is not None and "s" in drawing["type"]
    fill = drawing.get("fill")
    if not stroked and (fill is None or tuple(fill) == _PAGE_COLOUR):
        return None
    width = float(drawing.get("width") or 0.0) if stroked else 0.0
    rect = drawing["rect"]
    reach = max(width, 1.0) / 2
    outlines = _outlines(drawing["items"], reach)
    boxes = [_items_box(items) for items in outlines]
    boxlike = all(
        _boxlike(items, box, reach) for items, box in zip(outlines, boxes, strict=True)
    ) and all(
        inner[0] >= outer[0] - reach
        and inner[1] >= outer[1] - reach
        and inner[2] <= outer[2] + reach
        and inner[3] <= outer[3] + reach
        for outer, inner in itertools.pairwise(boxes)
    )
    return _figures.Path(_box(rect), width, boxlike)


class _Edges(NamedTuple):
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def width(self) -> float:
        return self.x1 - self.x0

    @property
    def height(self) -> float:
        return self.y1 - self.y0


def _arcs_joined(items: Sequence[Any]) -> list[Any]:
    joined: list[Any] = []
    for item in items:
        if item[0] == "c" and joined and joined[-1][0] == "c":
            joined[-1] = ("c", joined[-1][1], None, None, item[4])
        else:
            joined.append(item)
    return joined


def _outlines(items: Sequence[Any], reach: float) -> list[list[Any]]:
    """A path's items split into its outlines: runs where each item starts at the last's end."""
    outlines: list[list[Any]] = []
    end: Any = None
    for item in items:
        start = item[1] if item[0] in ("l", "c") else None
        if not outlines or start is None or end is None or abs(start - end) > reach:
            outlines.append([])
        outlines[-1].append(item)
        end = item[-1] if item[0] in ("l", "c") else None
    return outlines


def _items_box(items: Sequence[Any]) -> _Box:
    """The box of an outline's own geometry: its corners and control points."""
    xs: list[float] = []
    ys: list[float] = []
    for item in items:
        if item[0] in ("re", "qu"):
            r = item[1].rect if item[0] == "qu" else item[1]
            xs += [r.x0, r.x1]
            ys += [r.y0, r.y1]
        else:
            xs += [point.x for point in item[1:]]
            ys += [point.y for point in item[1:]]
    return (min(xs), min(ys), max(xs), max(ys))


def _boxlike(items: Sequence[Any], box: _Box, reach: float) -> bool:
    """Whether an outline's items all lie along the edges of `box`, its own box.

    Consecutive curves are one arc from the first one's start to the last one's end:
    Chrome draws a rounded corner as several short curves.
    """
    rect = _Edges(*box)
    for item in _arcs_joined(items):
        if item[0] == "re":
            q = item[1]
            fits = (
                max(
                    abs(q.x0 - rect.x0),
                    abs(q.y0 - rect.y0),
                    abs(q.x1 - rect.x1),
                    abs(q.y1 - rect.y1),
                )
                <= reach
            )
        elif item[0] == "qu":
            fits = bool(item[1].is_rectangular)
        elif item[0] == "c":
            fits = _corner_arc(item[1], item[4], rect, reach)
        elif item[0] == "l":
            a, b = item[1], item[2]
            vertical, horizontal = abs(a.x - b.x) <= reach, abs(a.y - b.y) <= reach
            fits = (vertical and (abs(a.x - rect.x0) <= reach or abs(a.x - rect.x1) <= reach)) or (
                horizontal and (abs(a.y - rect.y0) <= reach or abs(a.y - rect.y1) <= reach)
            )
        else:
            fits = False
        if not fits:
            return False
    return True


def _figure_paths(drawings: Sequence[_Drawing]) -> list[_figures.Path]:
    return [path for drawing in drawings if (path := _figure_path(drawing)) is not None]


_CAPTION_OVERLAP = 4.0
"""Points a text block may reach into a picture's top and still read above it."""


def _reading_slot(blocks: Sequence[Any], box: _Box, height: float) -> int | None:
    """Where in `blocks` a picture at `box` reads, or None when its column has no text.

    A PDF's blocks come in content-stream order, which can put a picture after its
    caption and a running footer first, so the slot is found by geometry among the
    text blocks sharing the picture's column: before the nearest one starting below
    its top (a caption may start inside a figure's padding), a header or footer
    aside; with none, after the nearest one ending above it. A block whose middle
    lies in the picture is text drawn on it, which a file may draw last of all, so
    it says nothing about where the picture reads.
    """
    column = [
        i
        for i, b in enumerate(blocks)
        if b[6] == 0 and b[0] < box[2] and b[2] > box[0] and not _holds_centre(box, _box(b[:4]))
    ]
    below = [i for i in column if blocks[i][1] > box[1] and not _in_margin(blocks[i][1], height)]
    if below:
        return min(below, key=lambda i: blocks[i][1])
    above = [i for i in column if blocks[i][3] <= box[1] + _CAPTION_OVERLAP]
    if above:
        return max(above, key=lambda i: blocks[i][3]) + 1
    return None


def _engine_table(table: PDFTable) -> _figures.Table:
    """A table `find_tables` read, as the drawn-figure rule takes it: its box and its cells."""
    return _figures.Table(_box(table.bbox), tuple(_box(c) for c in table.cells if c is not None))


def _picture_groups(
    found: Sequence[_picture_regions.Placement],
    figures: Sequence[_figures.Figure],
    rasters: Sequence[_picture_regions.Placement],
) -> list[tuple[list[_picture_regions.Placement], list[int]]]:
    """The page's picture groups: placements and the indexes of the drawn figures with them.

    Placements covering part of one another are one group
    (`_picture_regions.overlapping_groups`), and a drawn figure joins every picture
    of `rasters` (the pictures that are not backgrounds) whose visible box it
    overlaps; a figure and one picture it overlaps are a group too (a shape drawn
    with a shadow exported as a picture). A figure overlapping no picture is not a
    group.
    """
    parent: dict[tuple[str, int], tuple[str, int]] = {}

    def root(key: tuple[str, int]) -> tuple[str, int]:
        while parent.setdefault(key, key) != key:
            key = parent[key]
        return key

    def join(a: tuple[str, int], b: tuple[str, int]) -> None:
        parent[root(a)] = root(b)

    for group in _picture_regions.overlapping_groups(found):
        for placement in group[1:]:
            join(("p", placement.number), ("p", group[0].number))
    for k, figure in enumerate(figures):
        for placement in rasters:
            if (
                placement.fallback is None
                and placement.visible is not None
                and _overlaps(figure.box, placement.visible)
            ):
                join(("f", k), ("p", placement.number))
    members: dict[tuple[str, int], tuple[list[_picture_regions.Placement], list[int]]] = {}
    for placement in found:
        if ("p", placement.number) in parent:
            members.setdefault(root(("p", placement.number)), ([], []))[0].append(placement)
    for k in range(len(figures)):
        if ("f", k) in parent:
            members.setdefault(root(("f", k)), ([], []))[1].append(k)
    return [(placements, joined) for placements, joined in members.values() if placements]


def _union_box(boxes: Sequence[_Box]) -> _Box:
    return (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )


_HIGHLIGHT_REACH = 2.2
"""How many times its line's height a highlighter's fill may be."""


def _highlight_fills(
    drawings: Sequence[_Drawing], lines: Sequence[_figures.Line], tables: Sequence[_Box]
) -> list[_Box]:
    """The filled rectangles the page draws behind a line of its text to highlight it.

    A fill is a highlight when it is a highlighter's colour (`highlight_colour`),
    lies behind a text line whose middle it covers, and is at most
    `_HIGHLIGHT_REACH` times that line's height (Pages paints the line's leading
    too): a shaded box behind a paragraph, a code block or a banner is taller, and
    a table's shaded cells are left to the table (`tables`, their boxes).
    """
    candidates: list[_Box] = []
    for drawing in drawings:
        fill = drawing.get("fill")
        if not fill or len(fill) < 3:
            continue
        red, green, blue = (round(min(max(c, 0.0), 1.0) * 255) for c in fill[:3])
        if not _text_layer.highlight_colour(red << 16 | green << 8 | blue):
            continue
        # A missing opacity is opaque; an explicit 0 is an invisible fill.
        opacity = drawing.get("fill_opacity")
        if opacity is not None and opacity < 0.2:
            continue
        box = _box(tuple(drawing["rect"]))
        height = box[3] - box[1]
        if height > 0 and not any(_holds_centre(table, box) for table in tables):
            candidates.append(box)
    # Each fill is held against every line; past the page's bound none is a highlight.
    if len(candidates) * len(lines) > _text_layer.PAGE_WORK:
        return []
    found: list[_Box] = []
    for box in candidates:
        height = box[3] - box[1]
        for line in lines:
            middle = (line.box[1] + line.box[3]) / 2
            if (
                line.text.strip()
                and box[1] <= middle <= box[3]
                and box[0] < line.box[2]
                and line.box[0] < box[2]
                and line.size / 2 <= height <= line.size * _HIGHLIGHT_REACH
            ):
                found.append(box)
                break
    return found


_BULLET_MARK = (1.5, 8.0)
"""Points a drawn bullet's sides measure, at least and at most."""
_BULLET_RATIO = 1.6
"""How many times its other side a drawn bullet's longer side is, at most."""


def _bullet_marks(drawings: Sequence[_Drawing]) -> list[_Box]:
    """The small round or square shapes, filled or outlined, a list may draw as bullets.

    Whether one is a bullet is the text layer's to say, by where it sits beside a line.
    """
    found: list[_Box] = []
    for drawing in drawings:
        box = _box(tuple(drawing["rect"]))
        width, height = box[2] - box[0], box[3] - box[1]
        if (
            _BULLET_MARK[0] <= width <= _BULLET_MARK[1]
            and _BULLET_MARK[0] <= height <= _BULLET_MARK[1]
            and max(width, height) <= _BULLET_RATIO * min(width, height)
        ):
            found.append(box)
    return found


def _page_marks(
    page: PDFPage,
    toc: Sequence[list[Any]],
    structure: _structure.PageTags | None = None,
    fills: Sequence[_Box] = (),
    bullets: Sequence[_Box] = (),
) -> _text_layer.PageMarks:
    """What `page` records about its text: outline, links, web links, highlights, headings.

    `toc` is the document's `get_toc(simple=False)`. Outline and link points and
    boxes come in the page's displayed coordinates and are derotated into those of
    its raw text; a highlight's quads already are in them, and so are `fills`, the
    filled rectangles drawn behind lines (`_highlight_fills`), `bullets`, the small
    shapes a list may draw (`_bullet_marks`), and the headings of `structure`, the
    page's tags when the PDF is tagged.
    """
    import pymupdf

    matrix = page.derotation_matrix

    def point(found: Any) -> _text_layer.Point:
        moved = pymupdf.Point(found) * matrix
        return (moved.x, moved.y)

    def rect(found: Any) -> _Box:
        return _box(tuple(pymupdf.Rect(found) * matrix))

    outline = [
        _text_layer.OutlineEntry(
            entry[0],
            entry[1],
            point(dest["to"])
            if dest.get("kind") == pymupdf.LINK_GOTO and dest.get("to") is not None
            else None,
        )
        for entry in toc
        if entry[2] - 1 == page.number
        for dest in (entry[3] if len(entry) > 3 else {},)
    ]
    links = [
        _text_layer.PageLink(
            rect(link["from"]), point(link["to"]) if link.get("page") == page.number else None
        )
        for link in page.get_links()
        if link.get("kind") == pymupdf.LINK_GOTO and link.get("to") is not None
    ]
    web_links = [
        _text_layer.WebLink(rect(link["from"]), link["uri"])
        for link in page.get_links()
        if link.get("kind") == pymupdf.LINK_URI and link.get("uri")
    ]
    highlights: list[_Box] = []
    for annot in page.annots(types=[pymupdf.mupdf.PDF_ANNOT_HIGHLIGHT]):
        vertices = annot.vertices or []
        for k in range(0, len(vertices) - 3, 4):
            quad = [(float(x), float(y)) for x, y in vertices[k : k + 4]]
            highlights.append(
                (
                    min(x for x, _ in quad),
                    min(y for _, y in quad),
                    max(x for x, _ in quad),
                    max(y for _, y in quad),
                )
            )
    return _text_layer.PageMarks(
        outline,
        links,
        [*highlights, *fills],
        web_links,
        None if structure is None else structure.headings,
        bullets,
    )


def _with_alt_text(images: Sequence[DocumentImage], structure: _structure.PageTags) -> None:
    """Give each picture the alternative text of the tagged figure it sits in.

    Every picture is compared with every figure that has alternative text, so a
    page where that would take more than `PAGE_WORK` comparisons gives none: its
    pictures are described without a hint, as an untagged document's are.
    """
    figures = [figure for figure in structure.figures if figure.alt]
    if len(images) * len(figures) > _text_layer.PAGE_WORK:
        return
    for image in images:
        if image.bbox is None:
            continue
        figure = next(
            (f for f in figures if _holds_centre(_grown(f.box, 2.0), image.bbox)),
            None,
        )
        if figure is not None:
            image.alt_text = figure.alt


def _with_links(images: Sequence[DocumentImage], links: Sequence[_text_layer.WebLink]) -> None:
    """Give each picture the web link drawn over it (`picture_links`)."""
    areas = [(link.source, link.uri) for link in links]
    for image, link in zip(images, picture_links([i.bbox for i in images], areas), strict=True):
        image.link = link


def picture_links(
    pictures: Sequence[_Box | None], links: Sequence[tuple[_Box, str]]
) -> list[str | None]:
    """Each placed picture's link (`picture_link`), within the page's bound.

    Each picture is held against every link, so a page whose pictures and links
    would cost more than `PAGE_WORK` comparisons - a file of a thousand pictures
    under two hundred thousand links - gives none of them a link, as the page's
    marks give up past the same bound.
    """
    if sum(box is not None for box in pictures) * len(links) > _text_layer.PAGE_WORK:
        return [None] * len(pictures)
    return [None if box is None else picture_link(box, links) for box in pictures]


def picture_link(picture: _Box, links: Sequence[tuple[_Box, str]]) -> str | None:
    """The safe address of the first link at least half of whose area lies on `picture`.

    Half the link's area, not the picture's centre: a picture shown through a
    smaller window (a web page's clipped chart) reports its whole box, and the link
    covers only what is shown.
    """
    for box, uri in links:
        area = (box[2] - box[0]) * (box[3] - box[1])
        width = min(box[2], picture[2]) - max(box[0], picture[0])
        height = min(box[3], picture[3]) - max(box[1], picture[1])
        if area > 0 and width > 0 and height > 0 and width * height >= area / 2:
            url = safe_url(uri)
            if url is not None:
                return url
    return None


def _grown(box: _Box, by: float) -> _Box:
    return (box[0] - by, box[1] - by, box[2] + by, box[3] + by)


class _Rendered(NamedTuple):
    """A text block's place among the blocks a page renders through `_text_layer`."""

    index: int


class _PagePictures(NamedTuple):
    """What a page's pictures came to (`PyMuPDFParser._page_pictures`)."""

    numbered: list[tuple[int, DocumentImage]]
    """Each picture to describe with its number: a placement's, or below zero for a region."""
    regions: dict[int, _Box]
    """The rendered regions (picture groups, drawn figures) by number, which have no block."""
    skipped: list[SkippedPicture]
    labels: set[int]
    """The page lines that are labels of a rendered figure and leave the text."""
    tables: list[tuple[PDFTable, str]] | None


def _open_pdf(filepath: Path) -> PDFDocument:
    """`filepath` opened as a PDF, or a `ValueError` saying why it cannot be read.

    MuPDF picks a format from the content, so an HTML page or a picture saved as
    `.pdf` used to open as that format and fail later on a PDF-only call with a
    bare `AssertionError`. The library's own messages name the file by its path
    on this machine; these name it by its file name.
    """
    import pymupdf

    unreadable = (
        f"{filepath.name} is not a PDF that can be read: it is empty, damaged or another format"
    )
    try:
        # `filetype` is a hint MuPDF follows only when the content does not name another.
        doc = pymupdf.open(filepath, filetype="pdf")
    except pymupdf.FileDataError as exc:
        raise ValueError(unreadable) from exc
    if not doc.is_pdf:
        doc.close()
        raise ValueError(unreadable)
    if doc.needs_pass:
        doc.close()
        raise ValueError(f"{filepath.name} is protected by a password; upload a copy without one")
    return doc


class PyMuPDFParser(BaseDocumentParser):
    """Smart PDF parser using PyMuPDF.

    Features:
    - Text extraction with layout preservation (blocks)
    - Table detection -> markdown tables where they sit on the page (`markdown` output)
    - Running header and footer removal (`remove_headers_footers`)
    - Figures drawn out of vector paths, rendered as pictures
    - OCR fallback for scanned pages (optional, requires tesseract)
    - Image extraction for LLM-based description
    - Document metadata (author, title, TOC)
    """

    MIN_TEXT_LENGTH = 50  # below this -> likely a scan, try OCR

    # PDFs and `.docx`. The base class allows what the *pipeline* reads, which
    # includes the formats the built-in text reader takes; this parser is never
    # routed them, and saying so here keeps `is_extension_allowed` honest.
    allowed = sorted(PYMUPDF_PDF_FORMATS)

    def __init__(
        self,
        enable_ocr: bool = False,
        image_describer: BaseImageDescriber | None = None,
        output_format: str = "markdown",
        remove_headers_footers: bool = True,
        pictures: bool = True,
        min_picture_area_percent: float = 0.0,
        max_picture_area_percent: float = 100.0,
    ):
        self.output_format = output_format
        # A picture group past this is decided picture by picture instead.
        self.max_picture_area_percent = max_picture_area_percent
        # A drawn figure smaller than this is never rendered, so its labels stay in
        # the text instead of leaving with a picture the processor then drops.
        self.min_picture_area_percent = min_picture_area_percent
        self.enable_ocr = enable_ocr
        self.remove_headers_footers = remove_headers_footers
        self._image_describer = image_describer
        # The describer also reads scanned pages for OCR; pictures are extracted
        # for it only when the collection describes them.
        self._pictures = pictures and image_describer is not None

    def _page_lines(self, doc: PDFDocument) -> list[_PageLines]:
        """For each page, its text lines and the running header and footer lines among them.

        Each page's text is read once here, and the drawn-figure rule reads the same
        lines. The running rule is `running_items`', over every page's text lines.
        Off (`remove_headers_footers`), nothing is dropped.
        """
        import pymupdf

        pages: list[PageText] = []
        lines: list[list[_figures.Line]] = []
        for page in doc:
            found = [
                _figures.Line(
                    box,
                    "".join(
                        _text_layer.symbol_text(span["font"], span["text"])
                        for span in line["spans"]
                    ),
                    box[3] - box[1],
                    number,
                )
                for number, block in enumerate(
                    page.get_text("dict", flags=_text_flags(pymupdf.TEXTFLAGS_BLOCKS))["blocks"]
                )
                if block["type"] == 0
                for line in block["lines"]
                for box in (_box(line["bbox"]),)
            ]
            lines.append(found)
            label = page.get_label()
            pages.append(
                PageText(
                    height=page.rect.height,
                    items=[RunningItem(ln.text, ln.box[0], ln.box[1], ln.box[3]) for ln in found],
                    label=label or None,
                    upright=page.rotation == 0,
                )
            )
        if not self.remove_headers_footers:
            return [_PageLines(found, set()) for found in lines]
        dropped = running_items(pages)
        return [_PageLines(found, drop) for found, drop in zip(lines, dropped, strict=True)]

    def _extract_text(
        self,
        page: PDFPage,
        page_lines: _PageLines,
        pictures: Mapping[int, str] | None = None,
        regions: Mapping[int, _Box] | None = None,
        tables: list[tuple[PDFTable, str]] | None = None,
        marks: _text_layer.PageMarks = _text_layer.NO_MARKS,
    ) -> tuple[str, str]:
        """The page's text in the configured output format, and the same text without markup.

        `pictures` maps a placement's number on the page to the token written where
        the page's own reading order puts it. `regions` are the rendered regions among
        them (drawn figures, picture groups), by the same number, with their boxes;
        they have no block of their own on the page. `tables` are the page's tables
        when the caller has already detected them. `marks` are the page's outline
        entries, links and highlights (`_page_marks`).

        The second text is what the OCR threshold measures: the headings, emphasis,
        list and footnote markup markdown adds is not text the page has.
        """
        if self.output_format == "text":
            text = self._extract_plain(page, page_lines, pictures, regions, marks)
            return text, text
        return self._markdown_page(page, page_lines, pictures, regions, tables, marks)

    @staticmethod
    def _page_blocks(
        page: PDFPage,
        pictures: Mapping[int, str] | None,
        regions: Mapping[int, _Box] | None = None,
        page_lines: _PageLines = _NO_LINES,
    ) -> list[_PageBlock]:
        """The page's blocks; with pictures to place, image blocks come in reading order.

        The flag adds image blocks. Beside a picture it can also split a text block
        in two (the lines on either side of the picture's column); the words and
        their order stay the same.

        Each picture is then moved to where it reads on the page (`_reading_slot`),
        top to bottom; one whose column holds no text keeps its place. A rendered
        region (a drawn figure, a picture group) has no block of its own, so one is
        made for it, typed as an image, and goes last when its column holds no text.
        The dropped lines (running headers and footers, figure labels) leave their
        blocks first, before a line's fragments are joined.

        Blocks are read as `rawdict`, with the flags a `blocks` read takes, so their
        numbers and lines are the same and `_text_layer` sees fonts and styles.
        """
        import pymupdf

        flags = _text_flags(pymupdf.TEXTFLAGS_BLOCKS)
        if pictures:
            flags |= pymupdf.TEXT_PRESERVE_IMAGES
        raw = page.get_text("rawdict", flags=flags)["blocks"]
        drawn_lines = _without_lines(_without_overprint(raw), page_lines)
        kept = [_page_block(block) for block in _stream_order.in_reading_order(drawn_lines)]
        if not pictures:
            return kept
        drawn = [
            _PageBlock(box[0], box[1], box[2], box[3], "", number, 1)
            for number, box in (regions or {}).items()
        ]
        placed = [b for b in kept if b[6] != 0] + drawn
        for block in sorted(placed, key=lambda b: (b[1], b[0])):
            index = next((i for i, b in enumerate(kept) if b is block), len(kept))
            if index < len(kept):
                del kept[index]
            slot = _reading_slot(kept, _box(block[:4]), page.rect.height)
            kept.insert(index if slot is None else slot, block)
        return kept

    def _extract_plain(
        self,
        page: PDFPage,
        page_lines: _PageLines,
        pictures: Mapping[int, str] | None = None,
        regions: Mapping[int, _Box] | None = None,
        marks: _text_layer.PageMarks = _text_layer.NO_MARKS,
    ) -> str:
        """Text blocks joined, headers and footers filtered; no tables, no escaping.

        Bullets and footnotes are written as plain text (`_text_layer`).
        """
        texts: list[str] = []
        placed: set[int] = set()
        blocks = self._page_blocks(page, pictures, regions, page_lines)
        raws = [b.raw for b in blocks if b.raw is not None]
        rendered = iter(_text_layer.render_blocks(raws, marks, "text"))
        for b in blocks:
            if b[6] != 0:
                token = (pictures or {}).get(int(b[5]))
                if token is not None:
                    texts.append(token)
                    placed.add(int(b[5]))
                continue
            text = next(rendered)
            if text:
                texts.append(text)
        texts += [token for number, token in (pictures or {}).items() if number not in placed]
        return str("\n\n".join(texts))

    def _detect_tables(
        self, page: PDFPage, drawings: list[_Drawing] | None = None
    ) -> list[tuple[PDFTable, str]]:
        """The page's ruled tables with their markdown; one that fails is left as plain text.

        A shaded cell that an exporter paints twice, once inset by the cell margin,
        would make the edges of the inset fill read as column lines. Fills painted
        over the same colour are therefore left out of the search. A rotated page is
        searched as it is, because the paths given to the search are not derotated.
        A fill hidden under a different colour that covers it is still left out.

        A table whose cell ruling a curve or a diagonal crosses is a drawing the
        search read as a grid (a wiring diagram): it is not a table, its text stays
        plain (`_figures.ruling_tables`). `drawings` are the page's paths when the
        caller has read them.

        Only the page number is logged: a table's text is the document's.
        """
        assert page.number is not None  # Pages are attached to the open PDF throughout extraction.
        number = page.number + 1
        try:
            if drawings is None:
                drawings = page.get_drawings() if page.rotation == 0 else []
            visible = _visible_paths(drawings)
            if len(visible) == len(drawings):
                found = page.find_tables().tables
            else:
                found = page.find_tables(paths=visible).tables
        except Exception as exc:
            logger.warning(
                "Reading tables on page %d failed (%s); the page is read without them",
                number,
                type(exc).__name__,
            )
            return []
        ruled = _figures.ruling_tables([_engine_table(t) for t in found], _figure_paths(drawings))
        tables: list[tuple[PDFTable, str]] = []
        for table in (found[k] for k in ruled):
            try:
                rendered = _render_table(page, table)
            except Exception as exc:
                logger.warning(
                    "Rendering a table on page %d failed (%s); its text stays plain",
                    number,
                    type(exc).__name__,
                )
                continue
            if rendered:
                tables.append((table, rendered))
        return tables

    def _markdown_page(
        self,
        page: PDFPage,
        page_lines: _PageLines,
        pictures: Mapping[int, str] | None = None,
        regions: Mapping[int, _Box] | None = None,
        tables: list[tuple[PDFTable, str]] | None = None,
        marks: _text_layer.PageMarks = _text_layer.NO_MARKS,
    ) -> tuple[str, str]:
        """The page as markdown: each table where its text sat, and the same page without markup.

        A table writes every character that lies in one of its cells, and no other
        text writes it again. A text block belongs to the table its centre is inside
        and to every table holding one of its characters in a cell; each such table
        takes the place of the first block that belongs to it. The block's other
        lines are kept, escaped as plain text: a line goes before the first of those
        tables that starts below it, else after the last. A block that has no
        character in a cell but overlaps a table's box with its centre above the
        table's is a caption and goes before that table as a whole. A table covering
        no block goes after the text.

        Every block no table touches is rendered by `_text_layer` with the page's
        `marks` (headings, emphasis, lists, footnotes). The second text renders those
        blocks in its text dialect instead, for the OCR threshold.

        A picture's token goes where its block sits, skipping the caption rule; one
        whose centre is inside a table goes right after that table, and one with no
        block goes after everything.
        """
        if tables is None:
            tables = self._detect_tables(page)
        boxes = [_box(table.bbox) for table, _ in tables]
        indexes: dict[int, _CellIndex] = {}

        def cells_of(table: int) -> _CellIndex:
            if table not in indexes:
                indexes[table] = _CellIndex(_table_cells(tables[table][0]))
            return indexes[table]

        # Text, the index of a table that sits there, or a rendered block's position.
        flow: list[str | int | _Rendered] = []
        captions: dict[int, list[tuple[float, str | _Rendered]]] = {}
        trailing: dict[int, list[tuple[float, str]]] = {}
        after: dict[int, list[str]] = {}
        placed: set[int] = set()
        raws: list[_text_layer.RawBlock] = []
        blocks = self._page_blocks(page, pictures, regions, page_lines)
        for b in blocks:
            if b.raw is None:
                token = (pictures or {}).get(int(b[5]))
                if token is None:
                    continue
                placed.add(int(b[5]))
                holder = next(
                    (i for i, other in enumerate(boxes) if _holds_centre(other, _box(b[:4]))), None
                )
                if holder is None:
                    flow.append(token)
                else:
                    after.setdefault(holder, []).append(token)
                continue
            if not b[4].strip():
                continue
            box = _box(b[:4])
            near = [
                i
                for i, other in enumerate(boxes)
                if _overlaps(other, box) or _holds_centre(other, box)
            ]
            touched: list[int] = []
            lines: list[_BlockLine] = []
            if near:
                lines = _block_lines(page, box)
                centred = next((i for i in near if _holds_centre(boxes[i], box)), None)
                touched = [
                    i
                    for i in near
                    if i == centred
                    or any(
                        cells_of(i).at(x, y) is not None for _, chars in lines for x, y, _ in chars
                    )
                ]
            if not touched:
                rendered = _Rendered(len(raws))
                raws.append(b.raw)
                above = next((i for i, other in enumerate(boxes) if _sits_above(other, box)), None)
                if above is None:
                    flow.append(rendered)
                else:
                    captions.setdefault(above, []).append((box[1], rendered))
                continue
            flow += [i for i in touched if i not in flow]
            for top, line in _outside_cells(lines, [cells_of(i) for i in touched]):
                before = next((i for i in touched if boxes[i][1] > top), None)
                if before is None:
                    trailing.setdefault(touched[-1], []).append((top, escape_block_markup(line)))
                else:
                    captions.setdefault(before, []).append((top, escape_block_markup(line)))
        flow += [index for index in range(len(tables)) if index not in flow]

        def assemble(rendered: list[str]) -> str:
            def text_of(item: str | _Rendered) -> str:
                return rendered[item.index] if isinstance(item, _Rendered) else item

            parts: list[str] = []
            for item in flow:
                if isinstance(item, int):
                    ordered = sorted(captions.get(item, []), key=lambda caption: caption[0])
                    parts += [text_of(text) for _, text in ordered]
                    parts.append(tables[item][1])
                    parts += after.get(item, [])
                    parts += [text for _, text in sorted(trailing.get(item, []))]
                else:
                    parts.append(text_of(item))
            parts += [token for number, token in (pictures or {}).items() if number not in placed]
            return "\n\n".join(part for part in parts if part)

        return (
            assemble(_text_layer.render_blocks(raws, marks, "markdown")),
            assemble(_text_layer.render_blocks(raws, marks, "text")),
        )

    async def _ocr_page(self, page: Any, image_describer: BaseImageDescriber | None = None) -> str:
        """OCR a scanned page by rendering it as an image and sending it to LLM vision.

        A page the model fails on comes back as `""`; a model that cannot be used
        at all raises `ImageModelUnusable`, which fails the document.

        Awaited on the caller's loop: a second loop via `run_until_complete`
        raised `RuntimeError` inside an already-running loop, so every
        scanned page OCR'd to `""` and the document indexed empty (#550).
        """
        if not image_describer:
            return ""
        try:
            pix = page.get_pixmap(dpi=200)
            image_bytes = pix.tobytes("png")
        except Exception as e:
            logger.warning("Rendering page %d as an image for OCR failed: %s", page.number + 1, e)
            return ""
        try:
            return await image_describer.describe(image_bytes, "image/png")
        except ImageDescriptionFailed:
            # This page only: the model is usable (an unusable one is not caught
            # and fails the document), so the page is read without OCR.
            return ""

    def _find_figures(
        self,
        page: PDFPage,
        paths: Sequence[_figures.Path],
        drawings: list[_Drawing],
        page_lines: _PageLines,
        tables: list[tuple[PDFTable, str]] | None,
        rasters: Sequence[_Box],
    ) -> tuple[list[_figures.Figure], list[tuple[PDFTable, str]] | None]:
        """The figures `page` draws out of vector paths, and the page's tables.

        `tables` are the page's tables, or None where the output detects none; then
        they are detected only once a figure is found, since a table's ruling is
        drawn too and is not a figure. `rasters` are the visible boxes of the page's
        pictures that are not backgrounds: a drawing lying on one is that picture's.
        A figure's labels are indexes into `page_lines`. A rotated page draws none:
        the drawings and the rendered region would disagree about where it sits.
        """
        if page.rotation or not paths:
            return [], tables
        text = [k for k, line in enumerate(page_lines.lines) if line.text.strip()]
        lines = [page_lines.lines[k] for k in text]

        def find(found: Sequence[tuple[PDFTable, str]]) -> list[_figures.Figure]:
            return _figures.figures(
                _box(tuple(page.rect)), paths, lines, [_engine_table(t) for t, _ in found], rasters
            )

        if tables is None:
            if not find([]):
                return [], None
            tables = self._detect_tables(page, drawings)
        return [
            replace(figure, labels=tuple(text[k] for k in figure.labels)) for figure in find(tables)
        ], tables

    def _page_pictures(
        self,
        doc: PDFDocument,
        page: PDFPage,
        page_lines: _PageLines,
        drawings: list[_Drawing],
        image_cache: _picture_regions.RawCache,
    ) -> _PagePictures:
        """What `page` shows as pictures: its raster pictures, picture groups and drawn figures.

        Each raster placement is decided by `_picture_regions.decide`: the stored
        bytes (shared through `image_cache` by xref or digest, never a render), a
        render of what the page shows over it, or nothing, with the reason kept for
        the preview. Placement numbers are the ones the page's image blocks carry.

        Pictures covering part of one another (a screenshot with an inset zoom) are
        one picture group with the drawn figures overlapping them and the drawings
        whose ink touches them, and so are a drawn figure and the pictures it
        overlaps (an org chart whose boxes were exported as pictures): the union is
        rendered once and its members are skipped as grouped. A group with body text
        inside its union is printed over (a background) and its pictures are decided
        one by one. A figure's labels are not body text there.

        Drawn figures and groups are numbered from -1 down, so they never collide
        with placement numbers. One that cannot be rendered is skipped and logged by
        page number only; its labels stay in the text.
        """
        assert page.number is not None  # Pages are attached to the open PDF throughout extraction.
        number = page.number + 1
        tables = None if self.output_format == "text" else self._detect_tables(page, drawings)
        found: list[_picture_regions.Placement] = []
        if _draws_too_many_pictures(page):
            logger.warning(
                "Page %d draws more than %d pictures; its pictures are skipped",
                number,
                _MAX_PLACEMENTS,
            )
        else:
            found = _picture_regions.find_placements(page)
        lines = page_lines.lines
        ink = [_box(drawing["rect"]) for drawing in drawings]
        body = _picture_regions.body_height(lines, ink)
        rasters = [
            p
            for p in found
            if p.visible is not None
            and not _picture_regions.under_body_text(p.visible, lines, body)
        ]
        paths = _figure_paths(drawings)
        figures, tables = self._find_figures(
            page, paths, drawings, page_lines, tables, [p.visible for p in rasters if p.visible]
        )

        # A figure's labels are the figure's text, not the page's: a picture they lie
        # on is no background, and they do not keep a group from forming.
        labels = {k for figure in figures for k in figure.labels}
        prose = [line for k, line in enumerate(lines) if k not in labels]
        free = [
            p
            for p in found
            if p.visible is not None
            and not _picture_regions.under_body_text(p.visible, prose, body)
        ]
        result = _PagePictures([], {}, [], set(), tables)
        group_of: dict[int, str] = {}
        joined: set[int] = set()
        for group, overlapping in _picture_groups(found, figures, free):
            members = [p.visible for p in group if p.visible is not None]
            union = _union_box(
                [
                    *members,
                    *(figures[k].render for k in overlapping),
                    *_figures.touching(paths, members),
                ]
            )
            if _picture_regions.under_body_text(union, prose, body):
                continue
            width, height = _unrotated_size(page)
            area = _box_area(union)
            if not (
                width * height * self.min_picture_area_percent / 100
                <= area
                <= width * height * self.max_picture_area_percent / 100
            ):
                # Outside the collection's bounds (a cover background with a logo on it,
                # or a small chart): the group would not be described at all, so its
                # pictures and figures are decided one by one and its labels stay in the
                # text unless one of those is described.
                continue
            zoom = max(_picture_regions.picture_zoom(p) for p in group)
            image = self._render_region(page, union, zoom, "a picture group")
            if image is None:
                continue
            result.numbered.append((-(len(result.numbered) + 1), image))
            result.regions[result.numbered[-1][0]] = union
            group_of.update((p.number, image.image_id) for p in group)
            joined.update(overlapping)
            for k in overlapping:
                result.labels.update(figures[k].labels)

        width, height = _unrotated_size(page)
        smallest = width * height * self.min_picture_area_percent / 100
        largest = width * height * self.max_picture_area_percent / 100
        for k, figure in enumerate(figures):
            # Kept out before its labels leave the text: the processor would drop a
            # picture this small or this large, and its labels with it.
            if k in joined or not smallest <= _box_area(figure.render) <= largest:
                continue
            image = self._render_region(
                page, figure.render, _picture_regions.MIN_DPI / 72, "a drawn figure"
            )
            if image is None:
                continue
            result.numbered.append((-(len(result.numbered) + 1), image))
            result.regions[result.numbered[-1][0]] = figure.render
            result.labels.update(figure.labels)

        decisions = _picture_regions.decide(
            doc, page, found, grouped=group_of.keys(), lines=lines, ink=ink, raw_cache=image_cache
        )
        shown = dict(group_of)
        rasters_out: list[tuple[int, DocumentImage]] = []
        for decision in decisions:
            if decision.decision == "skip":
                continue
            assert decision.box is not None and decision.image_bytes is not None
            assert decision.mime_type is not None  # A raw or render decision carries its bytes.
            image = DocumentImage(
                page_num=number,
                image_bytes=decision.image_bytes,
                mime_type=decision.mime_type,
                bbox=_clipped_box(page, decision.box),
            )
            rasters_out.append((decision.placement.number, image))
            shown[decision.placement.number] = image.image_id
        refers = {d.placement.number: d.refers_to for d in decisions}
        for decision in decisions:
            if decision.decision != "skip":
                continue
            target: int | None = decision.placement.number
            seen: set[int] = set()
            while target is not None and target not in shown and target not in seen:
                seen.add(target)
                target = refers.get(target)
            result.skipped.append(
                SkippedPicture(
                    bbox=None if decision.box is None else _clipped_box(page, decision.box),
                    reason=cast(SkipReason, decision.reason),
                    refers_to=shown.get(target) if target is not None else None,
                )
            )
        result.numbered[:0] = rasters_out
        return result

    @staticmethod
    def _render_region(page: PDFPage, box: _Box, zoom: float, what: str) -> DocumentImage | None:
        """`box` of `page` drawn as a picture, or None (logged by page number) when it cannot be."""
        assert page.number is not None  # Pages are attached to the open PDF throughout extraction.
        try:
            data = _picture_regions.render_region(page, box, zoom)
        except Exception as exc:
            logger.warning(
                "Rendering %s on page %d failed (%s); it is skipped",
                what,
                page.number + 1,
                type(exc).__name__,
            )
            return None
        return DocumentImage(
            page_num=page.number + 1, image_bytes=data, mime_type="image/png", bbox=box
        )

    async def _parse_pdf_file(self, filepath: Path) -> Document:
        """Parse PDF with smart extraction pipeline."""
        # Imported where a PDF is parsed: every API worker and background worker loads
        # this module, and most never parse a document (#2225). The OOXML bound for
        # `.docx` is applied by `DocumentProcessor.process_file` before this runs.
        import pymupdf

        # `find_tables` otherwise prints a nudge to install a package we do not use.
        pymupdf.no_recommend_layout()
        dialect: PageDialect = "text" if self.output_format == "text" else "markdown"
        with _open_pdf(filepath) as doc:
            meta = doc.metadata or {}
            toc = doc.get_toc(simple=False)
            tags = _structure.document_tags(doc)

            all_lines = self._page_lines(doc)

            image_cache: _picture_regions.RawCache = {}
            pages: list[DocumentPage] = []
            for page in doc:
                assert (
                    page.number is not None
                )  # Pages are attached to the open PDF throughout extraction.
                page_lines = all_lines[page.number]
                drawings: list[_Drawing] = (
                    page.get_drawings()
                    if page.rotation == 0 and (self._pictures or self.output_format != "text")
                    else []
                )
                found = (
                    self._page_pictures(doc, page, page_lines, drawings, image_cache)
                    if self._pictures
                    else _PagePictures([], {}, [], set(), None)
                )
                tables = found.tables
                if tables is None and self.output_format != "text":
                    tables = self._detect_tables(page, drawings)
                images = [image for _, image in found.numbered]
                structure = (
                    None
                    if tags is None
                    else _structure.page_tags(
                        page,
                        tags,
                        _text_flags(pymupdf.TEXTFLAGS_BLOCKS),
                        figures=self._pictures,
                    )
                )
                if structure is not None:
                    _with_alt_text(images, structure)
                fills = (
                    _highlight_fills(
                        drawings, page_lines.lines, [_box(table.bbox) for table, _ in tables or []]
                    )
                    if self.output_format != "text"
                    else []
                )
                marks = _page_marks(page, toc, structure, fills, _bullet_marks(drawings))
                _with_links(images, marks.web_links)
                tokens = {number: picture_token(image.image_id) for number, image in found.numbered}
                page_lines = _PageLines(page_lines.lines, page_lines.dropped | found.labels)
                text, measured = self._extract_text(
                    page, page_lines, tokens, found.regions, tables, marks
                )

                bare = without_tokens(measured).strip()
                scan_deferred = False
                if self.enable_ocr and len(bare) < self.MIN_TEXT_LENGTH:
                    try:
                        ocr_text = await self._ocr_page(page, self._image_describer)
                    except DescriptionDeferred:
                        scan_deferred, ocr_text = True, ""
                    if len(ocr_text.strip()) > len(bare):
                        # The model's own markdown, unescaped; the pictures follow it.
                        text = "\n\n".join([ocr_text, *tokens.values()])
                        logger.info("OCR fallback used for page %d", page.number + 1)

                pages.append(
                    DocumentPage(
                        page_num=page.number + 1,
                        content=text,
                        images=images,
                        skipped_pictures=found.skipped,
                        page_size=_unrotated_size(page),
                        rotation=page.rotation,
                        scan_deferred=scan_deferred,
                        # Markdown mode writes markdown, and so does the describer
                        # model behind the OCR fallback; plain text mode writes none.
                        dialect=dialect,
                    )
                )

        additional: dict[str, Any] = {}
        if meta.get("title"):
            additional["pdf_title"] = meta["title"]
        if meta.get("author"):
            additional["pdf_author"] = meta["author"]
        if toc:
            additional["toc"] = [{"level": t[0], "title": t[1], "page": t[2]} for t in toc[:20]]

        doc_meta = self.get_document_metadata(filepath)
        if additional:
            doc_meta.additional_info = {**(doc_meta.additional_info or {}), **additional}

        return Document(pages=pages, metadata=doc_meta)

    async def parse(self, filepath: Path) -> Document:
        if not self.is_extension_allowed(filepath):
            raise ValueError(f"Extension {filepath.suffix} not supported by PyMuPDFParser")
        return await self._parse_pdf_file(filepath)


class LlamaParseParser(BaseDocumentParser):
    """Advanced document parser using LlamaParse cloud API.

    Provides AI-powered document parsing with support for 130+ formats
    including PDF, DOCX, PPTX, XLSX, images (OCR), and more.
    Returns markdown-formatted content.
    """

    allowed = sorted(LLAMAPARSE_PDF_FORMATS)

    def __init__(self, api_key: str, tier: str = "agentic"):
        """Initialize the LlamaParse parser.

        Args:
            api_key: LlamaCloud API key for authentication.
            tier: Parsing tier (fast, cost_effective, agentic, agentic_plus).
        """
        from llama_cloud import AsyncLlamaCloud

        self.parser = AsyncLlamaCloud(api_key=api_key)
        self.tier = tier

    async def parse(self, filepath: Path) -> Document:
        """Parse a document using LlamaParse.

        Supports PDF, DOCX, PPTX, XLSX, images, and many more formats.
        See https://developers.llamaindex.ai/python/cloud/llamaparse/supported_document_types/

        Args:
            filepath: Path to the file to parse.

        Returns:
            Document object with parsed markdown content.

        Raises:
            ValueError: If the file extension is not supported.
        """
        if not self.is_extension_allowed(filepath):
            raise ValueError(f"Extension {filepath.suffix} not supported by LlamaParse")

        file_obj = await self.parser.files.create(file=filepath, purpose="parse")
        result = await self.parser.parsing.parse(
            file_id=file_obj.id,
            tier=self.tier,
            version="latest",
            expand=["text", "markdown"],
        )
        if result.markdown is None:
            raise ValueError(f"LlamaParse returned no markdown result for {filepath.name}")

        pages = []
        for page in result.markdown.pages:
            if not page.success:
                raise ValueError(
                    f"LlamaParse failed to parse page {page.page_number} of "
                    f"{filepath.name}: {page.error}"
                )
            pages.append(DocumentPage(page_num=page.page_number, content=page.markdown))

        return Document(pages=pages, metadata=self.get_document_metadata(filepath))


_TESSDATA_ROOTS = (
    Path("/usr/share/tesseract-ocr"),
    Path("/usr/share"),
    Path("/opt/homebrew/share"),
    Path("/usr/local/share"),
)
"""Where a package manager puts Tesseract's language data: apt under a version, Homebrew."""


def _version(path: Path) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", path.parent.name))


def installed_tessdata(roots: Sequence[Path] = _TESSDATA_ROOTS) -> str | None:
    """The machine's Tesseract language data, for LiteParse's OCR; None when there is none.

    LiteParse carries its own Tesseract, which reads `TESSDATA_PREFIX` and otherwise
    downloads `tessdata_best` from GitHub when it first OCRs. Our image installs the
    language packs with apt and set no prefix, so OCR failed for every page of a
    deployment without access to GitHub, and one with access fetched a model other
    than the one installed. `TESSDATA_PREFIX` wins; then apt's newest version, then
    Homebrew's. A language with no pack there is a failed OCR, not a download.
    """
    prefix = os.environ.get("TESSDATA_PREFIX")
    if prefix:
        return prefix
    for root in roots:
        found = sorted(root.glob("*/tessdata"), key=_version, reverse=True)
        found += [root / "tessdata"]
        for candidate in found:
            if any(candidate.glob("*.traineddata")):
                return str(candidate)
    return None


def turned_pages(path: Path, max_pages: int) -> list[tuple[int, int]]:
    """Each turned page among the first `max_pages` of the PDF at `path`, with its `/Rotate`.

    Pages are numbered from 1, and only the ones LiteParse reads are looked at: a
    file's page tree can hold far more pages than its bytes suggest.

    LiteParse reads a page as it is stored, not as it is shown: a page turned a
    quarter or half way comes out with its lines in reverse or its words in
    columns. Told the turn, it reads the page as a reader sees it. Anything that
    is not a readable PDF (an image, a damaged or locked file) has no turned page,
    and LiteParse reports it as it would.
    """
    import pymupdf

    try:
        with pymupdf.open(path) as doc:
            if not doc.is_pdf or doc.needs_pass:
                return []
            return [
                (number + 1, rotation)
                for number in range(min(doc.page_count, max_pages))
                if (rotation := doc[number].rotation)
            ]
    except RuntimeError, ValueError:
        return []


_UNDERLINE = re.compile(r"<u>(.*?)</u>")


def without_underline(markdown: str) -> str:
    """LiteParse's markdown without its `<u>` tags, the text they held kept.

    LiteParse marks text drawn over a ruling as underlined, and most rulings are not
    underlines: a table's rule below its header row, or its top rule under the line
    of text above it. An underline tells a reader and a search nothing, so none is
    written, as PyMuPDF writes none. A tag pair is removed only within one line.
    """
    return _UNDERLINE.sub(r"\1", markdown)


class LiteParseParser(BaseDocumentParser):
    """Document parser using LiteParse -- fast, local, layout-aware parsing.

    LiteParse reads PDFs through PDFium and converts everything else to PDF
    first: images natively in its Rust core, office documents by shelling out to
    LibreOffice. Nothing leaves the machine and there is no API key, which is
    what makes it the useful middle between PyMuPDF and LlamaParse.

    Configuration is passed to the **constructor**, not to `parse()`, which
    takes the file and nothing else. The previous version of this class passed
    `ocr_enabled`/`ocr_server_url`/`ocr_language`/`timeout` as keyword
    arguments to `parse()` and read `page.pageNum` (the Node binding's
    spelling; Python exposes `page_num`). Both are hard errors, so every
    LiteParse ingestion raised `TypeError` on the first call - and since
    `TypeError` was outside the `except` clauses below, it surfaced as an
    unhandled worker crash rather than a parse failure. The parser was
    selectable in the UI and had never once run.

    Requires: `pip install liteparse` (ships its own native binary; there is
    no Node.js CLI to pre-install). Office formats additionally need LibreOffice
    on PATH -- see :meth:`libreoffice_available`.
    """

    allowed = sorted(LITEPARSE_PDF_FORMATS)

    # Probed once per process. Resolving the command is a handful of stat calls,
    # but this is consulted per document to explain a failure, and the answer
    # cannot change without the container being replaced.
    _libreoffice: bool | None = None

    def __init__(
        self,
        *,
        enable_ocr: bool = True,
        auto_ocr: bool = True,
        ocr_server_url: str | None = None,
        ocr_language: str = "eng",
        timeout_seconds: float = 600.0,
        output_format: str = "markdown",
        dpi: float = 150.0,
        max_pages: int = 1000,
        num_workers: int | None = None,
        pictures: bool = False,
        remove_headers_footers: bool = True,
        min_picture_area_percent: float = 0.0,
        max_picture_area_percent: float = 100.0,
    ) -> None:
        self.pictures = pictures
        # A drawn figure smaller than this is never rendered, so its labels stay in
        # the text; a picture group past the maximum is left picture by picture.
        self.min_picture_area_percent = min_picture_area_percent
        self.max_picture_area_percent = max_picture_area_percent
        self.remove_headers_footers = remove_headers_footers
        self.enable_ocr = enable_ocr
        self.auto_ocr = auto_ocr
        self.ocr_language = ocr_language
        self.timeout_seconds = timeout_seconds
        self.output_format = output_format
        # An OCR server reads the pages itself; LiteParse's Tesseract needs the data.
        self._tessdata = installed_tessdata() if enable_ocr and not ocr_server_url else None
        self._options: dict[str, Any] = {
            "ocr_server_url": ocr_server_url,
            "ocr_language": ocr_language,
            "output_format": output_format,
            "dpi": dpi,
            "max_pages": max_pages,
            "num_workers": num_workers,
            # Progress output goes to stdout, where it interleaves with the
            # worker's logs and belongs to no request in particular.
            "quiet": True,
            # LiteParse's own removal also drops body lines near the page's edge
            # ("Hall B, doors open 08:30" under each day's heading, #3751); the
            # shared rule in `_running_text` removes headers and footers instead.
            "keep_headers_footers": True,
        }
        if pictures:
            # Bytes for the pictures, and the layout blocks that say where each one sits
            # in a page written as plain text; the vector paths for drawn figures.
            self._options["extract_images"] = True
            self._options["extract_blocks"] = True
            self._options["extract_vector_graphics"] = True
        if output_format == "markdown" or pictures:
            # A tagged PDF's tree: its headings, and its figures' alternative text; the
            # text items' metadata says which element each item was drawn for.
            self._options["extract_structure_tree"] = True
            self._options["extract_text_metadata"] = True
        if output_format == "markdown":
            # The layout blocks say where each table cell sits, so its lines get `<br>`.
            self._options["extract_blocks"] = True
            # LiteParse's own links drop some and misplace others; `_liteparse_marks`
            # writes them from the page's link annotations instead, and writes the
            # warnings (text colour) and highlights (filled shapes) LiteParse drops.
            self._options["extract_links"] = False
            self._options["extract_annotations"] = True
            self._options["extract_vector_graphics"] = True

    @classmethod
    def libreoffice_available(cls) -> bool:
        """Whether office documents can be converted on this machine.

        Delegates to `office_convert.soffice_command`, the single owner of the
        discovery order (the two command names, then the macOS bundle), so this
        gate and the converter that actually spawns `soffice` cannot disagree
        about whether a machine can convert.
        """
        if cls._libreoffice is None:
            cls._libreoffice = soffice_command() is not None
        return cls._libreoffice

    def _build(self, *, ocr: bool, turned: Sequence[tuple[int, int]] = ()) -> Any:
        """A LiteParse with OCR on or off, told how far each of `turned` pages is turned."""
        from liteparse import LiteParse

        options = dict(self._options)
        if turned:
            options["page_orientation_corrections"] = list(turned)
        if ocr and self._tessdata:
            return LiteParse(ocr_enabled=True, tessdata_path=self._tessdata, **options)
        return LiteParse(ocr_enabled=ocr, **options)

    async def _needs_ocr(self, filepath: Path, *, deadline: float) -> bool:
        """Ask the cheap text-layer pass whether OCR is worth running.

        This is the single biggest saving LiteParse offers. OCR dominates the
        cost of a parse, and most PDFs are born digital and need none of it;
        `is_complex` reads only the text layer and reports per page. Running it
        first turns "OCR every page of every document" into "OCR the documents
        that are actually scans".

        Like the parse itself, `is_complex` is a synchronous native call, so it
        runs in a thread bounded by `deadline` rather than on the event loop -
        otherwise a slow probe would block the worker and spend time the
        whole-document ceiling does not account for. A failure or a probe that
        overruns the deadline is not a parse failure: the honest thing is to
        parse with OCR on rather than to refuse, and the parse's own remaining
        budget then enforces the ceiling.
        """
        budget = max(deadline - asyncio.get_running_loop().time(), 0.0)
        try:
            stats = await asyncio.wait_for(
                asyncio.to_thread(lambda: self._build(ocr=False).is_complex(str(filepath))),
                timeout=budget,
            )
        except Exception:
            logger.warning("LiteParse: complexity check failed for %s", filepath.name)
            return True
        return any(page.needs_ocr for page in stats)

    async def parse(self, filepath: Path) -> Document:
        """Parse a document using LiteParse.

        Office formats are converted to PDF first, by a LibreOffice subprocess we
        own and can kill on timeout, and then read as PDFs; everything else goes
        straight to LiteParse's native pipeline. Catches the parser's exceptions
        and re-raises as RuntimeError so callers can surface them as a structured
        ingestion failure instead of an opaque subprocess error.
        """
        if filepath.suffix.lower() in LITEPARSE_OFFICE_FORMATS:
            if not self.libreoffice_available():
                raise RuntimeError(
                    f"LiteParse converts {filepath.suffix} through LibreOffice, which is not "
                    f"installed. Install it (`apt-get install libreoffice`), or choose a parser "
                    f"that reads {filepath.suffix} directly."
                )
            return await self._parse_office(filepath)

        return await self._parse_pdf(filepath, source=filepath)

    async def _parse_office(self, filepath: Path) -> Document:
        """Convert an office document to PDF ourselves, then parse the PDF.

        LiteParse would shell out to LibreOffice from its Rust core with no way
        to kill it on timeout (#1685), so a hung conversion leaves an orphaned
        `soffice` and ties up the worker. Converting through
        `app.core.office_convert` runs `soffice` in a process group we tear down
        on timeout or cancellation; the resulting PDF then goes through the
        ordinary native pipeline - no further LibreOffice - while the document
        keeps the original file's name and type in its metadata.
        """
        # One deadline spans conversion *and* parsing, so `timeout_seconds` is a
        # ceiling on the whole document rather than one each: a slow conversion
        # leaves the native parse only the remaining budget.
        deadline = asyncio.get_running_loop().time() + self.timeout_seconds
        with tempfile.TemporaryDirectory(prefix="liteparse-office-") as tmp:
            try:
                pdf_path = await convert_to_pdf(
                    filepath, Path(tmp), timeout_seconds=self.timeout_seconds
                )
            except OfficeConversionTimeout as e:
                raise RuntimeError(
                    f"LiteParse: LibreOffice conversion timed out after "
                    f"{self.timeout_seconds}s for {filepath.name}"
                ) from e
            except OfficeConversionError as e:
                raise RuntimeError(
                    f"LiteParse: LibreOffice could not convert {filepath.name} to PDF"
                ) from e
            return await self._parse_pdf(pdf_path, source=filepath, deadline=deadline)

    async def _parse_pdf(
        self, parse_target: Path, *, source: Path, deadline: float | None = None
    ) -> Document:
        """Read a PDF (or image) through LiteParse's native pipeline.

        `parse_target` is what LiteParse reads - the file itself for a PDF, or the
        PDF an office document was converted to. `source` is the original upload,
        whose name and type the returned document carries. `deadline` is an event-
        loop timestamp the whole read must finish by; `None` starts a fresh one
        from the configured ceiling, and the office path passes its own so the
        OCR preflight and the parse together cannot outlast the conversion's
        remaining budget.
        """
        from liteparse.types import ParseError  # type: ignore[import-not-found]

        loop = asyncio.get_running_loop()
        if deadline is None:
            deadline = loop.time() + self.timeout_seconds

        # The OCR preflight is a synchronous read too, so it spends the deadline
        # like the parse does; the budget is what remains once it has answered.
        ocr = self.enable_ocr
        if ocr and self.auto_ocr:
            ocr = await self._needs_ocr(parse_target, deadline=deadline)
        try:
            # Reading the page tree for turned pages is synchronous work too.
            turned = await asyncio.wait_for(
                asyncio.to_thread(turned_pages, parse_target, self._options["max_pages"]),
                timeout=max(deadline - loop.time(), 0.0),
            )
            budget = max(deadline - loop.time(), 0.0)
            # The Python binding is synchronous, and a parse is CPU-bound work
            # measured in seconds -- doing it on the event loop stalls every
            # other request on this worker.
            #
            # `wait_for` bounds how long *we* wait, not how long the thread
            # runs: a cancelled `to_thread` leaves its thread working to
            # completion. It is a ceiling on the request, not on the machine,
            # which is why `max_pages` is the setting that actually bounds cost.
            result = await asyncio.wait_for(
                asyncio.to_thread(self._build(ocr=ocr, turned=turned).parse, str(parse_target)),
                timeout=budget,
            )
        except FileNotFoundError as e:
            raise RuntimeError(f"LiteParse: file not found: {source.name}") from e
        except TimeoutError as e:
            raise RuntimeError(
                f"LiteParse: parse timed out after {self.timeout_seconds}s for {source.name}"
            ) from e
        except ParseError as e:
            raise RuntimeError(f"LiteParse: parse failed for {source.name}: {e}") from e

        # `page.markdown` is populated only in markdown mode; `page.text` always
        # holds the spatial-layout rendering, so it is the fallback rather than
        # a competing choice.
        found: dict[int, list[Any]] = {}
        if self.pictures:
            for extracted in result.images:
                if extracted.bytes:
                    found.setdefault(extracted.page, []).append(extracted)
        regions = (
            await self._rendered_regions(
                parse_target, result.pages, found, deadline, {number for number, _ in turned}
            )
            if self.pictures
            else {}
        )
        read = [liteparse_page(page) for page in result.pages]
        dropped = running_items(read) if self.remove_headers_footers else [set() for _ in read]
        tagged = has_headings(result.pages)
        pages: list[DocumentPage] = []
        for page, text, drop in zip(result.pages, read, dropped, strict=True):
            on_page = found.get(page.page_num, [])
            drawn = regions.get(page.page_num, [])
            grouped = {member: image for region, image in drawn for member in region.members}
            kept = [extracted for k, extracted in enumerate(on_page) if k not in grouped]
            images = [_liteparse_image(extracted) for extracted in kept]
            _describe_by_tags(page, on_page, kept, images)
            tokens = {
                extracted.id: picture_token(image.image_id)
                for extracted, image in zip(kept, images, strict=True)
            }
            skipped = [
                SkippedPicture(
                    bbox=_liteparse_image(on_page[member]).bbox,
                    reason="grouped",
                    refers_to=image.image_id,
                )
                for member, image in grouped.items()
            ]
            placed = [(region.box, picture_token(image.image_id)) for region, image in drawn]
            labels = frozenset(i for region, _ in drawn for i in region.labels)
            if self.output_format == "markdown" and page.markdown:
                # Every picture reference leaves the page, with or without a describer:
                # a reference is a file name that means nothing to a reader. A grouped
                # picture's reference has no token, so only its alt text stays.
                shown = markdown_with_regions(page, placed, labels) if drawn else page
                kept_text = markdown_without(shown, drop)
                if tagged:
                    kept_text = markdown_with_headings(kept_text, page_headings(page))
                content, unmatched = markdown_with_tokens(
                    markdown_with_tidy_columns(
                        markdown_with_marks(markdown_with_cell_breaks(kept_text, shown), shown)
                    ),
                    on_page,
                    tokens,
                )
                content = without_underline(content)
                dialect: PageDialect = "markdown"
            else:
                unmatched = 0
                if self.pictures:
                    after, gone = text_layout(page, placed, labels) if drawn else ({}, set())
                    content = text_with_tokens(page, on_page, tokens, placed=after, gone=gone)
                else:
                    content = page.text
                content = text_without(
                    content, text, drop, skip=lambda line: not without_tokens(line).strip()
                )
                dialect = "text"
            images += [image for _, image in drawn]
            if has_indexable_text(content):
                pages.append(
                    DocumentPage(
                        page_num=page.page_num,
                        content=content,
                        dialect=dialect,
                        images=images,
                        skipped_pictures=skipped,
                        page_size=(page.width, page.height) if images or skipped else None,
                        # Without a describer nothing was extracted to match.
                        missing_pictures=unmatched if self.pictures else 0,
                    )
                )

        return Document(
            pages=pages,
            metadata=self.get_document_metadata(source),
        )

    async def _rendered_regions(
        self,
        parse_target: Path,
        pages: Sequence[Any],
        found: Mapping[int, list[Any]],
        deadline: float,
        turned: AbstractSet[int] = frozenset(),
    ) -> dict[int, list[tuple[Region, DocumentImage]]]:
        """Each page's drawn figures and picture groups, rendered: the region and its picture.

        A page with a region is screenshot once, at the finest scale its regions ask
        for within the preview's bound, and each region is cut from it
        (`_liteparse_figures`); pages wanting the same scale share one call. A
        screenshot or a cut that fails is logged by page number only and its regions
        are left out: their labels stay in the text, their pictures are their own.

        A `turned` page (by number) has none: LiteParse reads its text as shown but
        reports its drawings as stored, so a region would be cut from the wrong place.
        """
        wanted: dict[int, list[Region]] = {}
        for page in pages:
            if page.page_num in turned:
                continue
            regions = page_regions(
                page,
                found.get(page.page_num, []),
                min_area_percent=self.min_picture_area_percent,
                max_area_percent=self.max_picture_area_percent,
            )
            if regions:
                wanted[page.page_num] = regions
        by_page = {page.page_num: page for page in pages}
        by_dpi: dict[float, list[int]] = {}
        for number, regions in wanted.items():
            dpi = round(render_zoom(by_page[number], regions) * 72, 1)
            by_dpi.setdefault(dpi, []).append(number)
        loop = asyncio.get_running_loop()
        rendered: dict[int, list[tuple[Region, DocumentImage]]] = {}
        for dpi, numbers in by_dpi.items():
            try:
                shots = await asyncio.wait_for(
                    asyncio.to_thread(
                        self._screens(dpi).screenshot, str(parse_target), page_numbers=numbers
                    ),
                    timeout=max(deadline - loop.time(), 0.0),
                )
            except Exception as exc:
                logger.warning(
                    "LiteParse: screenshotting %d page(s) for drawn figures failed (%s); "
                    "they are read without them",
                    len(numbers),
                    type(exc).__name__,
                )
                continue
            for shot in shots:
                for region in wanted.get(shot.page_num, []):
                    try:
                        data = crop(shot.image_bytes, by_page[shot.page_num], region.box)
                    except Exception as exc:
                        logger.warning(
                            "LiteParse: cutting a drawn figure from page %d failed (%s); "
                            "it is skipped",
                            shot.page_num,
                            type(exc).__name__,
                        )
                        continue
                    image = DocumentImage(
                        page_num=shot.page_num,
                        image_bytes=data,
                        mime_type="image/png",
                        bbox=region.box,
                    )
                    rendered.setdefault(shot.page_num, []).append((region, image))
        return rendered

    @staticmethod
    def _screens(dpi: float) -> Any:
        """A LiteParse instance that screenshots pages at `dpi`."""
        from liteparse import LiteParse

        return LiteParse(ocr_enabled=False, dpi=dpi, quiet=True)


def _describe_by_tags(
    page: Any, on_page: Sequence[Any], kept: Sequence[Any], images: Sequence[DocumentImage]
) -> None:
    """Give the page's pictures the alt text its tagged figures carry and the links over them.

    LiteParse's tree names no picture a figure stands for, so the tree's figures are
    matched to the page's pictures by order, and only when the order is not in doubt:
    as many of each (`figure_alts`), and the pictures in one stack or one row, read
    the same way across first or down first. Four pictures in two columns may be
    tagged row by row or column by column, and the wrong guess would hand two of
    them each other's description, so a page like that gets no alt text from the
    tree. Links as `picture_links` says.
    """
    alts = figure_alts(page)
    across = sorted(range(len(on_page)), key=lambda k: (on_page[k].bbox.y, on_page[k].bbox.x))
    down = sorted(range(len(on_page)), key=lambda k: (on_page[k].bbox.x, on_page[k].bbox.y))
    alt_of = (
        {id(on_page[k]): alt for k, alt in zip(across, alts, strict=True)}
        if len(alts) == len(on_page) and across == down
        else {}
    )
    links = [
        ((rect.x, rect.y, rect.x + rect.width, rect.y + rect.height), annotation.uri)
        for annotation in page.annotations or []
        if annotation.subtype == "link" and (rect := annotation.rect) is not None and annotation.uri
    ]
    boxes = [(b.x, b.y, b.x + b.width, b.y + b.height) for b in (e.bbox for e in kept)]
    for extracted, image, link in zip(kept, images, picture_links(boxes, links), strict=True):
        image.alt_text = alt_of.get(id(extracted))
        image.link = link


def _liteparse_image(extracted: Any) -> DocumentImage:
    """A picture LiteParse extracted, as a document's own.

    The bytes are the ones LiteParse resampled, not the file's original stream. The
    box is the placement in the viewport, in the rotated page's coordinates from its
    top left, the same space as the page size reported with it.
    """
    box = extracted.bbox
    return DocumentImage(
        page_num=extracted.page,
        image_bytes=extracted.bytes,
        mime_type="image/jpeg"
        if extracted.format in ("jpg", "jpeg")
        else f"image/{extracted.format}",
        bbox=(box.x, box.y, box.x + box.width, box.y + box.height),
    )


_OOXML_FORMATS = frozenset({".docx", ".pptx", ".xlsx"})


def _endpoint(pdf: PdfParser) -> ParserEndpoint:
    """The resolved document parser connection a remote parser sends documents to."""
    assert pdf.parser_base_url is not None  # each caller refuses a missing one first
    return ParserEndpoint(
        connection_id=pdf.parser_connection_id,
        base_url=pdf.parser_base_url,
        api_key=pdf.parser_api_key or None,
        model=pdf.parser_model,
    )


class PdfParserFactory:
    """Builds the parser a collection's stored configuration asks for."""

    @staticmethod
    def create(
        parser_name: str,
        settings: RAGSettings | None = None,
        image_describer: Any = None,
        task_store: ParserTaskStore | None = None,
    ) -> BaseDocumentParser:
        if parser_name == "llamaparse":
            if not settings or not settings.pdf_parser.api_key:
                raise ValueError(
                    "LlamaParse needs the collection's vault key, and none was resolved"
                )
            return LlamaParseParser(
                api_key=settings.pdf_parser.api_key,
                tier=settings.pdf_parser.tier,
            )
        if parser_name == "liteparse":
            pdf = settings.pdf_parser if settings else PdfParser()
            return LiteParseParser(
                enable_ocr=settings.enable_ocr if settings else True,
                auto_ocr=pdf.liteparse_auto_ocr,
                ocr_server_url=pdf.liteparse_ocr_server_url,
                ocr_language=pdf.liteparse_ocr_language,
                timeout_seconds=pdf.liteparse_timeout_seconds,
                output_format=pdf.liteparse_output_format,
                remove_headers_footers=pdf.liteparse_remove_headers_footers,
                dpi=pdf.liteparse_dpi,
                max_pages=pdf.liteparse_max_pages,
                pictures=image_describer is not None,
                min_picture_area_percent=settings.min_image_area_percent if settings else 0.0,
                max_picture_area_percent=settings.max_image_area_percent if settings else 100.0,
            )
        if parser_name == "docling":
            # Imported here: `docling` builds on this module's parser base class.
            from app.services.rag.docling import DoclingOptions, DoclingParser, DoclingTarget

            pdf = settings.pdf_parser if settings else PdfParser()
            if settings is None or not pdf.parser_base_url:
                raise ValueError("Docling needs the collection's connection, and none was resolved")
            return DoclingParser(
                target=DoclingTarget(
                    connection_id=pdf.parser_connection_id,
                    base_url=pdf.parser_base_url,
                    api_key=pdf.parser_api_key or None,
                ),
                options=DoclingOptions(
                    do_ocr=settings.enable_ocr,
                    force_ocr=settings.enable_ocr and not pdf.liteparse_auto_ocr,
                    ocr_languages=tuple(pdf.docling_ocr_languages),
                    ocr_preset=pdf.docling_ocr_preset,
                    table_mode=pdf.docling_table_mode,
                    max_pages=pdf.liteparse_max_pages,
                    timeout_seconds=pdf.liteparse_timeout_seconds,
                    pictures=image_describer is not None,
                ),
                task_store=task_store,
            )
        if parser_name == "openai_vision":
            from app.services.rag.vision import DEFAULT_PROMPT, VisionOptions, VisionParser

            pdf = settings.pdf_parser if settings else PdfParser()
            if settings is None or not pdf.parser_base_url or not pdf.parser_model:
                raise ValueError("The vision parser needs its connection, and none was resolved")
            return VisionParser(
                endpoint=_endpoint(pdf),
                options=VisionOptions(
                    prompt=pdf.vision_prompt or DEFAULT_PROMPT,
                    dpi=pdf.liteparse_dpi,
                    max_pages=pdf.liteparse_max_pages,
                    timeout_seconds=pdf.liteparse_timeout_seconds,
                ),
            )
        if parser_name == "markdown_http":
            from app.services.rag.markdown_http import MarkdownHttpParser, MarkdownOptions

            pdf = settings.pdf_parser if settings else PdfParser()
            if settings is None or not pdf.parser_base_url:
                raise ValueError("The Markdown parser needs its connection, and none was resolved")
            return MarkdownHttpParser(
                endpoint=_endpoint(pdf),
                options=MarkdownOptions(
                    max_pages=pdf.liteparse_max_pages,
                    ocr=settings.enable_ocr,
                    language=pdf.liteparse_ocr_language,
                    timeout_seconds=pdf.liteparse_timeout_seconds,
                ),
            )
        if parser_name == "pymupdf":
            pdf = settings.pdf_parser if settings else PdfParser()
            return PyMuPDFParser(
                enable_ocr=settings.enable_ocr if settings else False,
                image_describer=image_describer,
                output_format=pdf.pymupdf_output_format,
                remove_headers_footers=pdf.pymupdf_remove_headers_footers,
                pictures=settings.enable_image_description if settings else True,
                min_picture_area_percent=settings.min_image_area_percent if settings else 0.0,
                max_picture_area_percent=settings.max_image_area_percent if settings else 100.0,
            )
        raise ValueError(f"Unknown parser {parser_name!r}")


class DocumentProcessor:
    """Orchestrates parsing and chunking of files into Document objects.

    Manages the document processing pipeline:
    1. Route to appropriate parser based on file extension
    2. Parse document content
    3. Chunk document pages using RecursiveCharacterTextSplitter
    Supported file types:
    - TXT, MD: TextDocumentParser (built in)
    - everything else the chosen parser claims, DOCX included:
      PdfParserFactory selects PyMuPDF, LlamaParse, LiteParse, Docling, a vision
      model or a Markdown server at runtime
    """

    def __init__(
        self,
        settings: RAGSettings,
        image_describer: BaseImageDescriber | None = None,
        parser_task_store: ParserTaskStore | None = None,
        description_cache: DescriptionCache | None = None,
        picture_store: PictureStore | None = None,
    ):
        """Initialize the document processor.

        Args:
            settings: RAG configuration settings.
            image_describer: The model that reads pictures found inside a
                document, or `None` to index them as nothing. Injected rather
                than built here: which model that is belongs to the collection
                the document is being ingested into, and its credential is
                sealed for that collection's organization - neither of which
                this class can see. See
                :class:`app.services.ingestion_config.IngestionConfigService`.
            parser_task_store: Where a parser that hands the file to a remote
                service keeps the task it started, so a retry collects it
                instead of submitting the file again. Only Docling uses it.
            description_cache: Where this document's picture descriptions are
                kept, each as soon as the model gives it, so a retry of the
                document describes only the pictures still missing; `None` to
                describe every time.
            picture_store: Where the described pictures are kept for an agent to
                open, by the id their description tag carries; `None` writes the
                tags without an id.
        """
        self.settings = settings
        self.splitter = self._create_splitter(settings)

        self.text_parser = TextDocumentParser()
        self.docx_parser = DocxDocumentParser()
        self.image_describer = image_describer
        self.description_cache = description_cache
        self.picture_store = picture_store
        self.pdf_parser = PdfParserFactory.create(
            parser_name=settings.pdf_parser.method,
            settings=settings,
            image_describer=self.image_describer,
            task_store=parser_task_store,
        )

    @staticmethod
    def _create_splitter(settings: RAGSettings) -> TextSplitter:
        """Build the splitter this collection's chunking strategy asks for."""
        if settings.chunking_strategy == "markdown":
            return MarkdownHeaderSplitter(
                chunk_size=settings.chunk_size,
                chunk_overlap=settings.chunk_overlap,
            )

        if settings.chunking_strategy == "structured":
            return StructuredSplitter(
                chunk_size=settings.chunk_size,
                chunk_overlap=settings.chunk_overlap,
            )

        if settings.chunking_strategy == "fixed":
            return RecursiveCharacterSplitter(
                chunk_size=settings.chunk_size,
                chunk_overlap=settings.chunk_overlap,
                separators=["\n"],
            )

        return RecursiveCharacterSplitter(
            chunk_size=settings.chunk_size,
            chunk_overlap=settings.chunk_overlap,
        )

    def _drop_by_size(self, document: Document) -> dict[str, PictureRecord]:
        """Remove pictures drawn below the minimum or above the maximum share of their page.

        A picture without a placement or a page size is kept: only parsers that
        report where a picture sits can be measured. The maximum applies only on a
        page with text of its own, OCR's included: there a page-sized picture is a
        background or a scan behind its text, while on a page without any it is all
        the page says (an export that is one image per page, a scan read with OCR
        off). Returns a record of each picture removed, by its id.
        """
        minimum = self.settings.min_image_area_percent
        maximum = self.settings.max_image_area_percent
        dropped: dict[str, PictureRecord] = {}
        for page in document.pages:
            if page.page_size is None:
                continue
            page_area = page.page_size[0] * page.page_size[1]
            if page_area <= 0:
                continue
            worded = has_indexable_text(without_tokens(page.content))
            kept: list[DocumentImage] = []
            for image in page.images:
                share = None if image.bbox is None else _box_area(image.bbox) / page_area * 100
                if share is not None and share < minimum:
                    dropped[image.image_id] = _picture_record(page, image, PictureFate.TOO_SMALL)
                elif share is not None and share > maximum and worded:
                    dropped[image.image_id] = _picture_record(page, image, PictureFate.TOO_LARGE)
                else:
                    kept.append(image)
            page.images = kept
        return dropped

    def _mark_pictures(self, document: Document) -> tuple[set[str], dict[str, PictureRecord]]:
        """Leave a token, a paragraph of its own, where each kept picture sits.

        Control characters leave the page text first, and so do the links of a
        markdown page whose address is not one to index (`markdown_with_safe_links`,
        for the parsers and files that write their own markdown), so the token spans
        found here stay valid through chunking, where no chunker cuts them. A picture
        drawn too small or too large loses its token. Returns every id the parser issued (a
        token text of any other id is the document's own words) and a record of
        each picture dropped by its size.
        """
        for page in document.pages:
            page.content = strip_control_characters(page.content)
            if page.dialect == "markdown":
                page.content = markdown_with_safe_links(page.content)
        issued = {image.image_id for page in document.pages for image in page.images}
        unsized = self._drop_by_size(document)
        for page in document.pages:
            tokens = {image.image_id: picture_token(image.image_id) for image in page.images}
            page.content, page.picture_spans = place_pictures(page.content, tokens, issued)
        return issued, unsized

    @property
    def _description_limit(self) -> int:
        """How much of one description reaches a chunk: as much as a chunk holds."""
        return self.settings.chunk_size

    def for_document(
        self, *, description_cache: DescriptionCache, picture_store: PictureStore
    ) -> DocumentProcessor:
        """This processor, keeping one document's descriptions and pictures.

        A sync builds one processor for a run of files; each file opens its own
        document row, and what its pictures are kept under is that row. A
        processor that describes no pictures needs neither and is returned as is.
        """
        if self.image_describer is None:
            return self
        bound = copy.copy(self)
        bound.description_cache = description_cache
        bound.picture_store = picture_store
        return bound

    async def _describe_pictures(
        self, document: Document, order: list[str], records: dict[str, PictureRecord]
    ) -> dict[str, str]:
        """Describe the pictures one after another and return the line for each, by id.

        One model call is made per distinct picture, tried up to
        :data:`DESCRIBE_ATTEMPTS` times; every place a picture is drawn gets its
        line. Each answer is kept in the cache the moment it arrives, so a document
        that fails later, or is retried, never pays for it again, and each
        described picture is stored for an agent to open. A picture whose every
        attempt failed gets no line and counts as failed; one the model had
        nothing to say about gets no line either, without counting. An `ImageModelUnusable`
        from the describer fails the document. A picture a `DeferredDescriber`
        leaves for the index gets a numbered placeholder, `[Image #3]` by its
        place in `order`, so a preview shows where it sits, and is recorded as
        pending, as is a scan the parser left unread for the same reason.
        `records` holds what is already known of a picture, and gains the rest.
        The pictures a page skipped (`DocumentPage.skipped_pictures`) are listed
        last, after the scans, each naming the picture that describes it by its
        place in that list.
        """
        describer = self.image_describer
        lines: dict[str, str] = {}
        failed = total = 0
        if describer is not None:
            digests = {
                image.image_bytes: hashlib.sha256(image.image_bytes).hexdigest()
                for page in document.pages
                for image in page.images
            }
            asked = {
                _answer_id(digests[image.image_bytes], image.alt_text)
                for page in document.pages
                for image in page.images
            }
            key = describer.cache_key
            cache = self.description_cache if key is not None and digests else None
            answers: dict[str, str | None] = {}
            if cache is not None and key is not None:
                answers.update(await cache.load(key, asked))
            stored: dict[str, str | None] = {}
            deferred: set[str] = set()
            # Pictures the parser saw named but could not extract are lost to the reader.
            failed = total = sum(page.missing_pictures for page in document.pages)
            position = {image_id: index for index, image_id in enumerate(order)}
            try:
                for page in document.pages:
                    for image in page.images:
                        sha = image.sha256 = digests[image.image_bytes]
                        question = _answer_id(sha, image.alt_text)
                        if question not in answers and question not in deferred:
                            try:
                                answer = await _describe(describer, image)
                            except DescriptionDeferred:
                                deferred.add(question)
                            else:
                                answers[question] = answer
                                if answer and answer.strip() and cache is not None and key:
                                    await cache.save(key, {question: answer}, asked)
                        if question in deferred:
                            # Numbered by its place in `document.pictures`, which a
                            # preview lists every picture in: a chunk overlap repeats
                            # the line, so its order among the lines says nothing.
                            number = position[image.image_id] + 1
                            lines[image.image_id] = f"[{PICTURE_LABELS[image.kind]} #{number}]"
                            records[image.image_id] = _picture_record(
                                page, image, PictureFate.PENDING
                            )
                            continue
                        total += 1
                        answer = answers[question]
                        if answer is None or not description_tag(
                            answer, picture_id=None, limit=self._description_limit
                        ):
                            # An empty answer is not a failure, but it says nothing.
                            failed += answer is None
                            records[image.image_id] = _picture_record(
                                page, image, PictureFate.FAILED
                            )
                            continue
                        if self.picture_store is not None and sha not in stored:
                            stored[sha] = await self.picture_store.keep(
                                sha, image.image_bytes, image.mime_type, page.page_num
                            )
                        image.description = answer
                        lines[image.image_id] = description_tag(
                            answer,
                            picture_id=stored.get(sha),
                            limit=self._description_limit,
                            link=image.link,
                        )
                        records[image.image_id] = _picture_record(
                            page, image, PictureFate.DESCRIBED
                        )
            finally:
                if cache is not None and key is not None:
                    # Drops what an earlier parse kept for a picture no longer here.
                    await cache.save(key, {}, asked)
            if self.picture_store is not None and not deferred:
                # Not for a preview, which keeps nothing and must not drop what is kept.
                await self.picture_store.retain(set(digests.values()))
        document.picture_outcome = PictureOutcome(failed=failed, total=total) if total else None
        listed = [image_id for image_id in order if image_id in records]
        numbers = {image_id: index + 1 for index, image_id in enumerate(listed)}
        document.pictures = [
            *(records[image_id] for image_id in listed),
            *(_scan_record(page) for page in document.pages if page.scan_deferred),
            *(
                _skipped_record(page, skipped, numbers)
                for page in document.pages
                for skipped in page.skipped_pictures
            ),
        ]
        return lines

    async def process_file(self, filepath: Path) -> Document:
        """Main entry point: filepath -> Document with chunks.

        Args:
            filepath: Path to the file to process.

        Returns:
            Document object with parsed pages and chunked content.

        Raises:
            ValueError: If the configured parser cannot read the file type.
        """
        suffix = filepath.suffix.lower()
        if suffix in TEXT_FORMATS:
            document = await self.text_parser.parse(filepath)
        elif suffix in self.pdf_parser.allowed:
            # Not only `.pdf`: LlamaParse is routed the spreadsheets, decks and
            # images it accepts. Asking the parser what it takes, rather than
            # naming extensions here, is what keeps this branch in step with
            # `PARSER_FORMATS` - the set the upload endpoint validated against
            # before the file ever reached a worker.
            if suffix in _OOXML_FORMATS:
                # A DOCX, PPTX or XLSX is a ZIP: a few megabytes of upload can
                # inflate to gigabytes in a parser, a child the memory watchdog
                # kills on every attempt (#2248). Unzipped under the chat's
                # bounds first and the result discarded, so over a bound is a
                # `ValueError`, the document's own failure, whichever parser
                # reads it.
                safe_unzip(filepath.read_bytes())
            document = await self.pdf_parser.parse(filepath)
        elif suffix in self.docx_parser.allowed:
            # The chosen parser does not read Word; the built-in reader does.
            document = await self.docx_parser.parse(filepath)
        else:
            raise ValueError(
                f"Unsupported file type: {suffix}. "
                f"{type(self.pdf_parser).__name__} reads {', '.join(self.pdf_parser.allowed)}"
            )
        order = [image.image_id for page in document.pages for image in page.images]
        issued, records = self._mark_pictures(document)
        pages = document.pages
        # Chunked before the pictures are described: a description joins the chunk
        # holding its token rather than moving every boundary after it, so the
        # chunks a preview shows are the chunks that are indexed.
        split = [
            self.splitter.split_page(page.content, page.dialect, page.picture_spans)
            for page in pages
        ]
        lines = await self._describe_pictures(document, order, records)

        # A chunk is its text and the descriptions of the pictures it held; one
        # that several long descriptions take past what an embedding model reads
        # is cut between them.
        bound = self.settings.chunk_size + self._description_limit + TAG_OVERHEAD
        chunked_pages: list[DocumentPageChunk] = []
        for page, chunks in zip(pages, split, strict=True):
            page.content, page.picture_spans = place_pictures(page.content, lines, issued)
            placed = [
                piece
                for chunk in chunks
                for piece in _bounded(*_with_pictures(chunk, lines, issued), lines, bound)
            ]
            for chunk_num, (text, image_count) in enumerate(
                (text, count) for text, count in placed if text.strip()
            ):
                chunked_pages.append(
                    DocumentPageChunk(
                        chunk_content=text,
                        chunk_num=chunk_num,
                        parent_doc_id=document.id,
                        # Keep the page text by reference; serializing the page
                        # also rebuilds every embedded image for every chunk.
                        page_id=page.page_id,
                        page_num=page.page_num,
                        content=page.content,
                        image_count=image_count,
                        dialect=page.dialect,
                    )
                )

        if not chunked_pages and any(page.scan_deferred for page in pages):
            # A preview of a scan: its pages wait for the model only indexing asks,
            # and what the preview shows of them is their pending records.
            document.chunked_pages = []
            return document
        if not chunked_pages:
            # A document that yields nothing is indistinguishable, once stored,
            # from one that ingested fine and simply never matches a search. The
            # overwhelmingly common cause is a scan parsed with OCR off, so the
            # message names that rather than making somebody guess.
            raise ValueError(
                f"{filepath.name} produced no indexable text. If it is a scan or an image, "
                f"turn OCR on for this collection; {type(self.pdf_parser).__name__} read it "
                f"with OCR {'on' if self.settings.enable_ocr else 'off'}."
            )

        document.chunked_pages = chunked_pages
        return document
