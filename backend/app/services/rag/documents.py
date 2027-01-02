import asyncio
import copy
import hashlib
import logging
import os
import re
import tempfile
from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import replace
from itertools import groupby
from operator import itemgetter
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from app.core.ingestion_progress import IngestionProgressReporter
from app.core.office_convert import (
    OfficeConversionError,
    OfficeConversionTimeout,
    convert_to_pdf,
    soffice_command,
)
from app.services.office_archive import safe_unzip
from app.services.office_word import (
    WordReader,
    markdown_row,
    paragraph_runs,
    paragraph_text,
    run_text,
)
from app.services.rag import (
    _figures,
    _picture_regions,
    _pymupdf_page,
    _stream_order,
    _structure,
    _text_layer,
)
from app.services.rag._blocks import PageDialect, escape_block_markup, strip_control_characters
from app.services.rag._geometry import (
    Box,
    as_box,
    box_area,
    holds_centre,
    overlaps,
    union_box,
)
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
from app.services.rag._pymupdf_page import (
    NO_LINES,
    BlockLine,
    CellIndex,
    Drawing,
    PageBlock,
    PageLines,
    PagePictures,
    Rendered,
    block_lines,
    bullet_marks,
    clipped_box,
    draws_too_many_pictures,
    engine_table,
    figure_paths,
    highlight_fills,
    open_pdf,
    outside_cells,
    page_block,
    page_marks,
    picture_groups,
    picture_links,
    picture_record,
    reading_slot,
    render_table,
    scan_record,
    sits_above,
    skipped_record,
    table_cells,
    text_flags,
    unrotated_size,
    visible_paths,
    with_alt_text,
    with_links,
    without_lines,
    without_overprint,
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
    Document,
    DocumentImage,
    DocumentMetadata,
    DocumentPage,
    DocumentPageChunk,
    PictureFailures,
    PictureFate,
    PictureOutcome,
    PictureRecord,
    SkippedPicture,
    SkipReason,
)
from app.services.rag.parser_errors import ParserEndpoint, ParserRefused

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


_MAX_PADDED_CELLS = 1_000_000
"""How many cells a Word table may have once all its rows are as wide as the widest."""


def _markdown_table(rows: list[list[str]]) -> str:
    """A Word table as a markdown table, its first row as the header, all rows one width."""
    if not rows:
        return ""
    width = max(len(row) for row in rows)
    if width * len(rows) > _MAX_PADDED_CELLS:
        # One row of a file can claim any width. The others are then left as short as they
        # are, which markdown allows, and nothing they hold is lost.
        header, *body = map(markdown_row, rows)
    else:
        header, *body = (markdown_row(row + [""] * (width - len(row))) for row in rows)
    return "\n".join([header, "|" + "---|" * width, *body])


def _hyperlink_url(link: Any) -> str | None:
    """The web address a Word hyperlink opens, or `None` when it has none that is safe."""
    try:
        return safe_url(link.url) if link.address else None
    except KeyError:  # It names a relationship the file does not have.
        return None


def _linked_text(paragraph: Any) -> str:
    """A paragraph's text with each hyperlink to a web address as `[text](url)`.

    A link to a bookmark in the document, or to an address `safe_url` refuses,
    keeps its text alone; so does one whose text would close the label early.
    """
    from docx.text.hyperlink import Hyperlink

    parts: list[str] = []
    for link, runs in groupby(paragraph_runs(paragraph), key=itemgetter(1)):
        text = "".join(run_text(run) for run, _ in runs)
        if link is not None and text.strip():
            url = _hyperlink_url(Hyperlink(link, paragraph))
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
    text = paragraph_text(paragraph).strip()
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
    markdown links. A running header or footer is left out, as it is from a PDF:
    it says the same on every page. One page: Word has no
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
        reader = WordReader(word, repeat_down=True)
        blocks = [
            _markdown_table(list(reader.rows(block)))
            if isinstance(block, Table)
            else _markdown_heading(block)
            for block in reader.blocks()
        ]
        content = "\n\n".join(block for block in (*reader.watermarks, *blocks) if block)
        return Document(
            pages=[DocumentPage(page_num=1, content=content)],
            metadata=self.get_document_metadata(filepath),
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

    def _page_lines(self, doc: PDFDocument) -> list[PageLines]:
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
                    page.get_text("dict", flags=text_flags(pymupdf.TEXTFLAGS_BLOCKS))["blocks"]
                )
                if block["type"] == 0
                for line in block["lines"]
                for box in (as_box(line["bbox"]),)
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
            return [PageLines(found, set()) for found in lines]
        dropped = running_items(pages)
        return [PageLines(found, drop) for found, drop in zip(lines, dropped, strict=True)]

    def _extract_text(
        self,
        page: PDFPage,
        page_lines: PageLines,
        pictures: Mapping[int, str] | None = None,
        regions: Mapping[int, Box] | None = None,
        tables: list[tuple[PDFTable, str]] | None = None,
        marks: _text_layer.PageMarks = _text_layer.NO_MARKS,
    ) -> tuple[str, str]:
        """The page's text in the configured output format, and the same text without markup.

        `pictures` maps a placement's number on the page to the token written where
        the page's own reading order puts it. `regions` are the rendered regions among
        them (drawn figures, picture groups), by the same number, with their boxes;
        they have no block of their own on the page. `tables` are the page's tables
        when the caller has already detected them. `marks` are the page's outline
        entries, links and highlights (`page_marks`).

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
        regions: Mapping[int, Box] | None = None,
        page_lines: PageLines = NO_LINES,
    ) -> list[PageBlock]:
        """The page's blocks; with pictures to place, image blocks come in reading order.

        The flag adds image blocks. Beside a picture it can also split a text block
        in two (the lines on either side of the picture's column); the words and
        their order stay the same.

        Each picture is then moved to where it reads on the page (`reading_slot`),
        top to bottom; one whose column holds no text keeps its place. A rendered
        region (a drawn figure, a picture group) has no block of its own, so one is
        made for it, typed as an image, and goes last when its column holds no text.
        The dropped lines (running headers and footers, figure labels) leave their
        blocks first, before a line's fragments are joined.

        Blocks are read as `rawdict`, with the flags a `blocks` read takes, so their
        numbers and lines are the same and `_text_layer` sees fonts and styles.
        """
        import pymupdf

        flags = text_flags(pymupdf.TEXTFLAGS_BLOCKS)
        if pictures:
            flags |= pymupdf.TEXT_PRESERVE_IMAGES
        raw = page.get_text("rawdict", flags=flags)["blocks"]
        drawn_lines = without_lines(without_overprint(raw), page_lines)
        kept = [page_block(block) for block in _stream_order.in_reading_order(drawn_lines)]
        if not pictures:
            return kept
        drawn = [
            PageBlock(box[0], box[1], box[2], box[3], "", number, 1)
            for number, box in (regions or {}).items()
        ]
        placed = [b for b in kept if b[6] != 0] + drawn
        for block in sorted(placed, key=lambda b: (b[1], b[0])):
            index = next((i for i, b in enumerate(kept) if b is block), len(kept))
            if index < len(kept):
                del kept[index]
            slot = reading_slot(kept, as_box(block[:4]), page.rect.height)
            kept.insert(index if slot is None else slot, block)
        return kept

    def _extract_plain(
        self,
        page: PDFPage,
        page_lines: PageLines,
        pictures: Mapping[int, str] | None = None,
        regions: Mapping[int, Box] | None = None,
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
        self, page: PDFPage, drawings: list[Drawing] | None = None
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
            visible = visible_paths(drawings)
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
        ruled = _figures.ruling_tables([engine_table(t) for t in found], figure_paths(drawings))
        tables: list[tuple[PDFTable, str]] = []
        for table in (found[k] for k in ruled):
            try:
                rendered = render_table(page, table)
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
        page_lines: PageLines,
        pictures: Mapping[int, str] | None = None,
        regions: Mapping[int, Box] | None = None,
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
        boxes = [as_box(table.bbox) for table, _ in tables]
        indexes: dict[int, CellIndex] = {}

        def cells_of(table: int) -> CellIndex:
            if table not in indexes:
                indexes[table] = CellIndex(table_cells(tables[table][0]))
            return indexes[table]

        # Text, the index of a table that sits there, or a rendered block's position.
        flow: list[str | int | Rendered] = []
        captions: dict[int, list[tuple[float, str | Rendered]]] = {}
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
                    (i for i, other in enumerate(boxes) if holds_centre(other, as_box(b[:4]))), None
                )
                if holder is None:
                    flow.append(token)
                else:
                    after.setdefault(holder, []).append(token)
                continue
            if not b[4].strip():
                continue
            box = as_box(b[:4])
            near = [
                i
                for i, other in enumerate(boxes)
                if overlaps(other, box) or holds_centre(other, box)
            ]
            touched: list[int] = []
            lines: list[BlockLine] = []
            if near:
                lines = block_lines(page, box)
                centred = next((i for i in near if holds_centre(boxes[i], box)), None)
                touched = [
                    i
                    for i in near
                    if i == centred
                    or any(
                        cells_of(i).at(x, y) is not None for _, chars in lines for x, y, _ in chars
                    )
                ]
            if not touched:
                rendered = Rendered(len(raws))
                raws.append(b.raw)
                above = next((i for i, other in enumerate(boxes) if sits_above(other, box)), None)
                if above is None:
                    flow.append(rendered)
                else:
                    captions.setdefault(above, []).append((box[1], rendered))
                continue
            flow += [i for i in touched if i not in flow]
            for top, line in outside_cells(lines, [cells_of(i) for i in touched]):
                before = next((i for i in touched if boxes[i][1] > top), None)
                if before is None:
                    trailing.setdefault(touched[-1], []).append((top, escape_block_markup(line)))
                else:
                    captions.setdefault(before, []).append((top, escape_block_markup(line)))
        flow += [index for index in range(len(tables)) if index not in flow]

        def assemble(rendered: list[str]) -> str:
            def text_of(item: str | Rendered) -> str:
                return rendered[item.index] if isinstance(item, Rendered) else item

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

    async def _ocr_page(
        self, page: Any, image_describer: BaseImageDescriber | None = None
    ) -> str | None:
        """OCR a scanned page by rendering it as an image and sending it to LLM vision.

        A page the model fails on returns `None`; a model that cannot be used
        at all raises `ImageModelUnusable`, which fails the document.

        Awaited on the caller's loop: a second loop via `run_until_complete`
        raised `RuntimeError` inside an already-running loop, so every
        scanned page OCR'd to `""` and the document indexed empty (#550).
        """
        if not image_describer:
            return None
        try:
            pix = page.get_pixmap(dpi=200)
            image_bytes = pix.tobytes("png")
        except Exception as e:
            logger.warning("Rendering page %d as an image for OCR failed: %s", page.number + 1, e)
            return None
        try:
            return await image_describer.describe(image_bytes, "image/png")
        except ImageDescriptionFailed:
            # This page only: the model is usable (an unusable one is not caught
            # and fails the document), so the page is read without OCR.
            return None

    def _find_figures(
        self,
        page: PDFPage,
        paths: Sequence[_figures.Path],
        drawings: list[Drawing],
        page_lines: PageLines,
        tables: list[tuple[PDFTable, str]] | None,
        rasters: Sequence[Box],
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
                as_box(tuple(page.rect)),
                paths,
                lines,
                [engine_table(t) for t, _ in found],
                rasters,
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
        page_lines: PageLines,
        drawings: list[Drawing],
        image_cache: _picture_regions.RawCache,
    ) -> PagePictures:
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
        if draws_too_many_pictures(page):
            logger.warning(
                "Page %d draws more than %d pictures; its pictures are skipped",
                number,
                _pymupdf_page.MAX_PLACEMENTS,
            )
        else:
            found = _picture_regions.find_placements(page)
        lines = page_lines.lines
        ink = [as_box(drawing["rect"]) for drawing in drawings]
        body = _picture_regions.body_height(lines, ink)
        rasters = [
            p
            for p in found
            if p.visible is not None
            and not _picture_regions.under_body_text(p.visible, lines, body)
        ]
        paths = figure_paths(drawings)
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
        result = PagePictures([], {}, [], set(), tables)
        group_of: dict[int, str] = {}
        joined: set[int] = set()
        for group, overlapping in picture_groups(found, figures, free):
            members = [p.visible for p in group if p.visible is not None]
            union = union_box(
                [
                    *members,
                    *(figures[k].render for k in overlapping),
                    *_figures.touching(paths, members),
                ]
            )
            if _picture_regions.under_body_text(union, prose, body):
                continue
            width, height = unrotated_size(page)
            area = box_area(union)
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

        width, height = unrotated_size(page)
        smallest = width * height * self.min_picture_area_percent / 100
        largest = width * height * self.max_picture_area_percent / 100
        for k, figure in enumerate(figures):
            # Kept out before its labels leave the text: the processor would drop a
            # picture this small or this large, and its labels with it.
            if k in joined or not smallest <= box_area(figure.render) <= largest:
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
                bbox=clipped_box(page, decision.box),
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
                    bbox=None if decision.box is None else clipped_box(page, decision.box),
                    reason=cast(SkipReason, decision.reason),
                    refers_to=shown.get(target) if target is not None else None,
                )
            )
        result.numbered[:0] = rasters_out
        return result

    @staticmethod
    def _render_region(page: PDFPage, box: Box, zoom: float, what: str) -> DocumentImage | None:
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

    async def _parse_pdf_file(
        self, filepath: Path, *, progress: IngestionProgressReporter | None = None
    ) -> Document:
        """Parse PDF with smart extraction pipeline."""
        # Imported where a PDF is parsed: every API worker and background worker loads
        # this module, and most never parse a document (#2225). The OOXML bound for
        # `.docx` is applied by `DocumentProcessor.process_file` before this runs.
        import pymupdf

        # `find_tables` otherwise prints a nudge to install a package we do not use.
        pymupdf.no_recommend_layout()
        dialect: PageDialect = "text" if self.output_format == "text" else "markdown"
        with open_pdf(filepath) as doc:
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
                drawings: list[Drawing] = (
                    page.get_drawings()
                    if page.rotation == 0 and (self._pictures or self.output_format != "text")
                    else []
                )
                found = (
                    self._page_pictures(doc, page, page_lines, drawings, image_cache)
                    if self._pictures
                    else PagePictures([], {}, [], set(), None)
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
                        text_flags(pymupdf.TEXTFLAGS_BLOCKS),
                        figures=self._pictures,
                    )
                )
                if structure is not None:
                    with_alt_text(images, structure)
                fills = (
                    highlight_fills(
                        drawings,
                        page_lines.lines,
                        [as_box(table.bbox) for table, _ in tables or []],
                    )
                    if self.output_format != "text"
                    else []
                )
                marks = page_marks(page, toc, structure, fills, bullet_marks(drawings))
                with_links(images, marks.web_links)
                tokens = {number: picture_token(image.image_id) for number, image in found.numbered}
                page_lines = PageLines(page_lines.lines, page_lines.dropped | found.labels)
                text, measured = self._extract_text(
                    page, page_lines, tokens, found.regions, tables, marks
                )

                bare = without_tokens(measured).strip()
                scan_deferred = False
                ocr_failed = False
                if self.enable_ocr and len(bare) < self.MIN_TEXT_LENGTH:
                    try:
                        ocr_text = await self._ocr_page(page, self._image_describer)
                    except DescriptionDeferred:
                        scan_deferred, ocr_text = True, ""
                    if ocr_text is None:
                        ocr_failed = True
                    elif len(ocr_text.strip()) > len(bare):
                        # The model's own markdown, unescaped; the pictures follow it.
                        text = "\n\n".join([ocr_text, *tokens.values()])
                        logger.info("OCR fallback used for page %d", page.number + 1)

                pages.append(
                    DocumentPage(
                        page_num=page.number + 1,
                        content=text,
                        images=images,
                        skipped_pictures=found.skipped,
                        page_size=unrotated_size(page),
                        rotation=page.rotation,
                        scan_deferred=scan_deferred,
                        ocr_failed=ocr_failed,
                        # Markdown mode writes markdown, and so does the describer
                        # model behind the OCR fallback; plain text mode writes none.
                        dialect=dialect,
                    )
                )
                if progress is not None:
                    await progress("reading_pages", len(pages), doc.page_count)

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

    async def parse(
        self, filepath: Path, *, progress: IngestionProgressReporter | None = None
    ) -> Document:
        if not self.is_extension_allowed(filepath):
            raise ValueError(f"Extension {filepath.suffix} not supported by PyMuPDFParser")
        return await self._parse_pdf_file(filepath, progress=progress)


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
                if tagged and (headings := page_headings(page)) is not None:
                    kept_text = markdown_with_headings(kept_text, headings)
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
        self.retry_failures: PictureFailures | None = None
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
                share = None if image.bbox is None else box_area(image.bbox) / page_area * 100
                if share is not None and share < minimum:
                    dropped[image.image_id] = picture_record(page, image, PictureFate.TOO_SMALL)
                elif share is not None and share > maximum and worded:
                    dropped[image.image_id] = picture_record(page, image, PictureFate.TOO_LARGE)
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
        self,
        document: Document,
        order: list[str],
        records: dict[str, PictureRecord],
        *,
        progress: IngestionProgressReporter | None = None,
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
            picture_count = sum(len(page.images) for page in document.pages)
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
            previously_answered = set(answers)
            stored: dict[str, str | None] = {}
            deferred: set[str] = set()
            # Pictures the parser saw named but could not extract are lost to the reader.
            failed = total = sum(page.missing_pictures for page in document.pages)
            if self.retry_failures is not None:
                # The warning counts occurrences, while the cache deduplicates
                # by picture and alt text. Never turn a cache outage or changed
                # model into another paid pass over already described pictures.
                questions = [
                    _answer_id(digests[image.image_bytes], image.alt_text)
                    for page in document.pages
                    for image in page.images
                ]
                if (
                    len(questions) + failed != self.retry_failures.total
                    or sum(q not in answers for q in questions) + failed
                    > self.retry_failures.failed
                ):
                    raise ParserRefused(
                        message="The original pictures or saved descriptions changed. The previous index was kept."
                    )
            position = {image_id: index for index, image_id in enumerate(order)}
            completed = 0
            try:
                for page in document.pages:
                    for image in page.images:
                        if progress is not None:
                            await progress("describing_pictures", completed, picture_count)
                        completed += 1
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
                            records[image.image_id] = picture_record(
                                page, image, PictureFate.PENDING
                            )
                            continue
                        total += 1
                        answer = answers[question]
                        if answer is None or not description_tag(
                            answer, picture_id=None, limit=self._description_limit
                        ):
                            # An empty answer on the first pass is not a failure.
                            # On retry it cannot count as a recovered description.
                            failed += answer is None or (
                                self.retry_failures is not None
                                and question not in previously_answered
                            )
                            records[image.image_id] = picture_record(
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
                        records[image.image_id] = picture_record(page, image, PictureFate.DESCRIBED)
                if progress is not None and picture_count:
                    await progress("describing_pictures", completed, picture_count)
            finally:
                if cache is not None and key is not None:
                    # Distinguish a deliberate empty answer from a missing one
                    # when the document needs a later picture retry.
                    empty = (
                        {
                            q: ""
                            for q, answer in answers.items()
                            if answer is not None and not answer.strip()
                        }
                        if failed and self.retry_failures is None
                        else {}
                    )
                    await cache.save(key, empty, asked)
            if self.picture_store is not None and not deferred and self.retry_failures is None:
                # Not for a preview, which keeps nothing and must not drop what is kept.
                await self.picture_store.retain(set(digests.values()))
        document.picture_outcome = PictureOutcome(failed=failed, total=total) if total else None
        listed = [image_id for image_id in order if image_id in records]
        numbers = {image_id: index + 1 for index, image_id in enumerate(listed)}
        document.pictures = [
            *(records[image_id] for image_id in listed),
            *(scan_record(page) for page in document.pages if page.scan_deferred),
            *(
                skipped_record(page, skipped, numbers)
                for page in document.pages
                for skipped in page.skipped_pictures
            ),
        ]
        return lines

    async def process_file(
        self, filepath: Path, *, progress: IngestionProgressReporter | None = None
    ) -> Document:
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
            if isinstance(self.pdf_parser, PyMuPDFParser):
                document = await self.pdf_parser.parse(filepath, progress=progress)
            else:
                document = await self.pdf_parser.parse(filepath)
        elif suffix in self.docx_parser.allowed:
            # The chosen parser does not read Word; the built-in reader does.
            document = await self.docx_parser.parse(filepath)
        else:
            raise ValueError(
                f"Unsupported file type: {suffix}. "
                f"{type(self.pdf_parser).__name__} reads {', '.join(self.pdf_parser.allowed)}"
            )
        if self.retry_failures is not None and any(page.ocr_failed for page in document.pages):
            raise ParserRefused(message="OCR failed on a page. The previous index was kept.")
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
        lines = await self._describe_pictures(document, order, records, progress=progress)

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
