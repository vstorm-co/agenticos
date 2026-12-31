"""File upload service."""

import codecs
import io
import logging
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Any
from uuid import UUID
from xml.dom import Node

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.blocking import run_blocking
from app.core.config import settings
from app.core.exceptions import BadRequestError, NotFoundError
from app.db.models.chat_file import ChatFile
from app.repositories import chat_file as chat_file_repo
from app.repositories import conversation as conversation_repo
from app.repositories import member_repo
from app.services.attachment_reading import (
    READER_DEPENDENT,
    AttachmentReader,
    AttachmentReadingService,
)
from app.services.authz.types import Principal
from app.services.conversation import ConversationService
from app.services.file_limits import check_single_upload
from app.services.file_storage import (
    ALLOWED_MIME_TYPES,
    ARCHIVE_FILE_TYPE,
    canonical_mime,
    classify_file,
    expected_container,
    get_file_storage,
    has_format_conflict,
    is_accepted_extension,
    normalize_media_type,
    resolve_format,
    sniff_container,
    sniff_image_header,
)

# The web-safe raster images: no ZIP/OLE/TIFF container, but each has a cheap
# magic-number signature the byte phase can still check (#1654 review).
_WEB_SAFE_IMAGE_MIMES = frozenset({"image/jpeg", "image/png", "image/gif", "image/webp"})
from app.services.office_archive import safe_unzip
from app.services.office_archive import zip_has_too_many_members as zip_has_too_many_members
from app.services.office_convert import libreoffice_convert
from app.services.workspace_archive import manifest, scan_archive

logger = logging.getLogger(__name__)

PREVIEW_LINES = 3
"""How many lines of a file the upload response carries back.

Enough for a composer card to show what was attached — the first rows of a CSV,
the opening of a pasted stack trace — and no more. This is a label, not a
reader: the file itself is one click away in the preview panel.
"""

PREVIEW_CHARS = 240
"""A second bound, for a file whose three lines are one long line each."""


_ODS_MAX_CELLS = 1_000_000
"""How many cells one OpenDocument spreadsheet may expand to across all sheets.

A cell may carry `table:number-columns-repeated`, and the value is attacker-chosen:
a 1.5 KB `.ods` can declare a billion repeats and make `[text] * repeat` allocate an
unbounded list — a post-decompression bomb `safe_unzip` cannot see, because the
expansion is semantic rather than ZIP inflation (#1591, §7 finding 3). Each repeat is
clamped to what is left of this budget, and extraction stops once it is spent; the
bound is far above any real sheet, so trailing empty runs (which are popped anyway)
and genuine data are untouched. `table:number-rows-repeated` is the same trick one
axis over, and is clamped against the same budget.
"""

_XLS_MAX_CELLS = 1_000_000
"""The same rectangular bound as `_ODS_MAX_CELLS`, for the legacy `.xls` sweep.

A sparse BIFF workbook can place one cell at the bottom-right legacy coordinate, so
`sheet.nrows`x`sheet.ncols` describes a 65_536x256 rectangle for a single value.
`ragged_rows=True` stops xlrd padding that rectangle in memory when the workbook is
opened, and this budget bounds the read loop so a handful of such sheets cannot
occupy the bounded file pool before the central text cap runs (#1591).
"""

_XLSX_MAX_CELLS = 1_000_000
"""How many cells of one `.xlsx` workbook are read, whatever text they hold.

openpyxl's `read_only` reader pads every row to the sheet's declared width, and a
row of empty cells never brings the character budget closer: a 1.5 KB workbook that
declares `A1:XFD1048576`, or that places one empty `XFD` cell on each row, would hold
a file-pool thread for minutes while yielding nothing (#1990).
"""

_PDF_MAX_PAGES = 2_000
"""How many pages of one PDF are read, whatever text they hold.

The character budget stops a reader once it has enough text, and a page with no
text never brings it closer: a PDF of image-only or empty pages would otherwise be
walked to its last page for nothing (#1990).
"""

_DOCX_MAX_COLUMNS = 63
"""How wide a Word table row may be padded for merged cells: the most columns Word allows.

A span is a number the file states, so the empty cells written for it are bounded
for the row as a whole rather than taken on trust.
"""

_DOCX_MAX_CELLS = 100_000
"""How many table cells of one Word document are read, whatever text they hold.

A blank row never brings the character budget closer, and a table inside a cell is
read whole before its text is counted, so a small file could hold a file-pool thread
for minutes. Lower than `_XLSX_MAX_CELLS` because python-docx takes far longer over
a cell, and still thousands of full rows.
"""

PARSE_CUT_MARKER = "\n…[cut at {max_chars} chars; the rest of the document is left out]"
"""What ends extracted text that reached the parse budget.

It names no total, unlike `cap_text`: most readers stop at the budget rather than
reading to the end, so the length of the whole text is not known (#1990). It says
the rest is left out rather than unread because plain text, `.msg` and `.doc` are
still read whole before the cut.
"""

PDF_PAGES_CUT_MARKER = "…[stopped at page {read} of {total}; the rest of the document was not read]"
"""What ends a PDF cut at `_PDF_MAX_PAGES` while its text was still within budget.

It stands alone when the pages read held no text, so a model is told the rest was
skipped rather than that the document has nothing in it.
"""

XLSX_CELLS_CUT_MARKER = "…[stopped after {cells} cells; the rest of the workbook was not read]"
"""What ends an `.xlsx` cut at `_XLSX_MAX_CELLS` while its text was still within budget."""

DOCX_CELLS_CUT_MARKER = (
    "…[stopped after {cells} table cells; the rest of the document was not read]"
)
"""What ends a `.docx` cut at `_DOCX_MAX_CELLS` while its text was still within budget."""


def make_preview(parsed_content: str | None) -> str | None:
    """The head of a file's extracted text, for a client to render beside its name.

    Derived here rather than in the browser because the browser cannot derive it:
    a PDF or a DOCX is bytes until this service has parsed it, and the client only
    ever holds an id and a filename once the upload has answered. Returning it
    with the upload is also the only version that survives a redraw, where a
    client-side excerpt would be a second source of truth about the same file.

    `None` for anything with no text — an image, or a parse that failed — so a
    card renders its thumbnail or its name alone rather than an empty quote.
    """
    if not parsed_content:
        return None
    head = "\n".join(parsed_content.splitlines()[:PREVIEW_LINES])[:PREVIEW_CHARS].strip()
    return head or None


def cap_text(text: str | None, max_chars: int) -> str | None:
    """Bound text pasted into a prompt with an explicit truncation marker.

    The per-file cap on what a no-workspace agent is pasted. The parsed text it
    reads is already bounded by the parse budget, so this text is known whole, and
    the marker names both counts so the model knows the rest exists (#1591, §5 #6).
    """
    if text is None or len(text) <= max_chars:
        return text
    return text[:max_chars] + f"\n…[truncated {max_chars} of {len(text)} chars]"


def _join_within(parts: Iterable[str], separator: str, max_chars: int) -> str:
    """Join `parts` lazily, and stop pulling them once the text is past `max_chars`.

    `parts` is a generator over the document, so stopping here is what stops the
    reader: nothing after the part that crossed the limit is extracted. The result
    is longer than `max_chars` exactly when something was cut, which is what
    `parse_content` then marks.
    """
    taken: list[str] = []
    length = -len(separator)
    for part in parts:
        taken.append(part)
        length += len(separator) + len(part)
        if length > max_chars:
            break
    return separator.join(taken)


def _unwrap_content_controls(document: Any) -> None:
    """Put what each content control in a Word document holds in the control's place.

    A form field, a date picker or a repeating section wraps its text, cell, row or
    table in a `w:sdt`, which python-docx steps over. A cell left out that way moves
    the ones after it under the wrong heading.
    """
    from docx.oxml.ns import qn

    for control in list(document.element.body.iter(qn("w:sdt"))):
        for content in control.findall(qn("w:sdtContent")):
            for child in list(content):
                control.addprevious(child)
        control.getparent().remove(control)


def _docx_number(element: Any, path: tuple[str, str], default: int) -> int:
    """The number a Word table property states, or `default` where it states none.

    Read from the XML because python-docx raises on a value it cannot parse, and one
    malformed span would then cost the whole document rather than one table's columns.
    """
    from docx.oxml.ns import qn

    found = element.find("/".join(qn(tag) for tag in path))
    value = "" if found is None else found.get(qn("w:val"), "")
    return int(value) if re.fullmatch(r"[0-9]{1,9}", value) else default


def _docx_continues_merge(tc: Any) -> bool:
    """Whether a Word cell is the lower part of one merged downwards.

    Word shows only the first cell of such a merge. Text left in the others is not
    on the page, so it is not read either.
    """
    from docx.oxml.ns import qn

    merge = tc.find(f"{qn('w:tcPr')}/{qn('w:vMerge')}")
    return merge is not None and merge.get(qn("w:val"), "continue") == "continue"


class _DocxReader:
    """A Word document's body as lines of text, its tables as markdown tables."""

    def __init__(self, document: Any) -> None:
        self._document = document
        self._cells_left = _DOCX_MAX_CELLS

    @property
    def capped(self) -> bool:
        """Whether `_DOCX_MAX_CELLS` stopped the read."""
        return self._cells_left < 0

    def lines(self) -> Iterator[str]:
        """The body in document order, with a blank line around each table."""
        from docx.table import Table

        after_table: bool | None = None
        for block in self._document.iter_inner_content():
            is_table = isinstance(block, Table)
            lines = self._table_lines(block) if is_table else iter((block.text,))
            for position, line in enumerate(lines):
                if not line.strip():
                    continue
                if position == 0 and after_table is not None and (is_table or after_table):
                    yield ""
                yield line
                after_table = is_table
            if self.capped:
                return

    def _table_lines(self, table: Any) -> Iterator[str]:
        """A table as the lines of a markdown table, its first row as the header.

        The shape the knowledge base's `DocxDocumentParser` gives a table, except that
        a merged cell is written once, in its first position, with the others it spans
        left empty: the columns still line up and no text is repeated. A line is built
        only when it is asked for, so a long table stops at the character budget.
        """
        headed = False
        for texts in self._rows(table):
            yield "| " + " | ".join(text.replace("|", "\\|") for text in texts) + " |"
            if not headed:
                yield "|" + "---|" * len(texts)
                headed = True

    def _rows(self, table: Any) -> Iterator[list[str]]:
        """The rows of a table that hold any text, one text for each column.

        Cells are taken as the file stores them: `row.cells` repeats a merged cell in
        every position it spans and builds a list as long as the span the file claims.
        A table costs one cell of the budget and a row at least one, since a file can
        hold tables of no rows and rows of no cells. A row in which the budget runs out
        ends at the cell that spent it.
        """
        from docx.table import _Cell

        self._cells_left -= 1
        for row in table.rows:
            cells = row._tr.tc_lst
            self._cells_left -= max(len(cells), 1)
            if self.capped:
                return
            before = _docx_number(row._tr, ("w:trPr", "w:gridBefore"), 0)
            after = _docx_number(row._tr, ("w:trPr", "w:gridAfter"), 0)
            texts = [""] * min(before, _DOCX_MAX_COLUMNS)
            for tc in cells:
                texts.append("" if _docx_continues_merge(tc) else self._cell_text(_Cell(tc, table)))
                if self.capped:
                    break
                span = _docx_number(tc, ("w:tcPr", "w:gridSpan"), 1)
                texts += [""] * min(span - 1, _DOCX_MAX_COLUMNS - len(texts))
            texts += [""] * min(after, _DOCX_MAX_COLUMNS - len(texts))
            if any(texts):
                yield texts

    def _cell_text(self, cell: Any) -> str:
        """Everything one table cell holds: its paragraphs, and any table inside it.

        A markdown cell cannot hold a table, so a nested one is written inline, its
        cells joined with " / " and its rows with "; ". A blank cell keeps its place
        between the others, or the values after it would read under the wrong heading.
        Line breaks and runs of spaces go paragraph by paragraph rather than over the
        whole cell, which would go through a deeply nested text again at every level.
        """
        from docx.table import Table

        parts: list[str] = []
        for block in cell.iter_inner_content():
            if isinstance(block, Table):
                rows: list[str] = []
                for texts in self._rows(block):
                    while not texts[-1]:
                        texts.pop()
                    rows.append(" / ".join(texts))
                parts.append("; ".join(rows))
                if self.capped:
                    break
            else:
                parts.append(" ".join(block.text.split()))
        return " ".join(filter(None, parts))


def _decode_declared(data: bytes) -> str | None:
    """Decode bytes UTF-8 could not, by their BOM or `<?xml encoding=…?>` declaration.

    UTF-32 is tested before UTF-16 because the UTF-32-LE BOM begins with the
    UTF-16-LE one. Anything with neither a BOM nor a recognisable declaration is
    `None` — a caught, non-fatal failure like every other parser here.
    """
    for bom, encoding in (
        (codecs.BOM_UTF32_LE, "utf-32"),
        (codecs.BOM_UTF32_BE, "utf-32"),
        (codecs.BOM_UTF16_LE, "utf-16"),
        (codecs.BOM_UTF16_BE, "utf-16"),
    ):
        if data.startswith(bom):
            try:
                return data.decode(encoding)
            except UnicodeDecodeError:
                return None
    # `\s*` around the `=`: the XML declaration's `Eq` production allows whitespace
    # (`encoding = "windows-1250"`), so a strict `encoding=` missed a legal header and
    # dropped the whole parse to `None`.
    match = re.search(rb"encoding\s*=\s*[\"']([A-Za-z0-9_.\-]+)[\"']", data[:200])
    if match:
        try:
            return data.decode(match.group(1).decode("ascii"))
        except LookupError, UnicodeDecodeError:
            return None
    return None


def _charset_param(content_type: str | None) -> str | None:
    """The `charset` of a media type, lower-cased, or None.

    A `text/plain; charset=windows-1252` upload names an encoding the text parser
    must try: `validate_upload` accepts the parameterised type, but `canonical_mime`
    strips the parameter for persistence, so it is read from the caller's declared
    type before that happens and threaded into decoding (#1654 review).
    """
    if not content_type or ";" not in content_type:
        return None
    for part in content_type.split(";")[1:]:
        key, _, value = part.strip().partition("=")
        if key.strip().lower() == "charset":
            return value.strip().strip('"').lower() or None
    return None


def _clamp_odf_space_runs(node: Any, budget: int) -> int:
    """Clamp every `<text:s text:c=N>` under `node` so a walk cannot allocate a bomb.

    odfpy's own `extractText` expands `<text:s>` to `" " * int(text:c)` before any
    character cap is applied, so a sub-kilobyte ODF declaring `text:c="10000000000"`
    allocates gigabytes of spaces inside the extraction — a post-decompression bomb
    `safe_unzip` cannot see, because the XML member itself is tiny (#1591, §7 finding
    3). The count is attacker-controlled, so each run is clamped in place to what is
    left of `budget` before extraction. Returns what is left of `budget`.
    """
    from odf.text import S

    remaining = budget
    for element in node.getElementsByType(S):
        count = int(element.getAttribute("c") or 1)
        clamped = max(0, min(count, remaining))
        element.setAttribute("c", str(clamped))
        remaining -= clamped
    return remaining


def _odf_blocks(document: Any, qnames: set[tuple[str, str]]) -> Iterator[Any]:
    """Every element whose qname is in `qnames`, in document order.

    A pre-order walk of the body that does not descend into a collected block, so
    the paragraphs and headings interleave in reading order and nothing is
    extracted twice. `getElementsByType` per type would lose that interleaving,
    which is exactly the structure a heading carries (#1654 review).
    """

    def walk(node: Any) -> Iterator[Any]:
        for child in getattr(node, "childNodes", ()):
            if getattr(child, "qname", None) in qnames:
                yield child
            else:
                yield from walk(child)

    return walk(document.body)


def _has_visible_text(node: Any) -> bool:
    """Whether `extractText(node)` would hold anything but whitespace.

    Only text nodes carry visible characters; `<text:s>`, `<text:tab>` and
    `<text:line-break>` expand to whitespace, so a block is judged without
    expanding a single space run.
    """
    for child in getattr(node, "childNodes", ()):
        if child.nodeType == Node.TEXT_NODE:
            if child.data.strip():
                return True
        elif _has_visible_text(child):
            return True
    return False


def _odf_kept_text(blocks: Iterable[Any], max_chars: int) -> Iterator[str]:
    """The text of every block with visible text, its space runs paid from one budget.

    Each kept block's `<text:s>` runs are clamped to what is left of `max_chars`
    just before it is extracted (#1591). A whitespace-only block is skipped unread
    and spends nothing: clamping the whole document up front let a blank spacer
    paragraph, dropped from the output anyway, use up the budget and silently zero
    the spacing of the text after it. A generator, so a caller that has enough
    text stops the extraction (#1990).
    """
    from odf.teletype import extractText

    remaining = max_chars
    for block in blocks:
        if _has_visible_text(block):
            remaining = _clamp_odf_space_runs(block, remaining)
            yield extractText(block)


@dataclass(frozen=True)
class _ReadText:
    """A document's text, and the note on what a reader's own cap left unread.

    `_PDF_MAX_PAGES`, `_XLSX_MAX_CELLS` and `_DOCX_MAX_CELLS` stop a read that the
    character budget never would. The note is apart because it is not document text:
    `parse_content` spends the character budget on `text` alone and adds `unread`
    after any cut, so a text that fits the budget is never reported as cut
    because of the note (#1990).
    """

    text: str
    unread: str


@dataclass(frozen=True)
class TiffConversion:
    """The PNGs a TIFF contributes to a turn, and what was left out."""

    images: list[bytes]
    """One PNG per shown page, metadata stripped, each within the per-page cap."""

    total: int | None
    """The page count when it is *safely* known — the sequence was exhausted without
    hitting the page cap. `None` when the bounded walk stopped early, so the count
    was never established without traversing the whole attacker-controlled IFD chain."""

    omitted: bool
    """Whether any page was left out — the page cap was reached, or a page could not
    be decoded or reduced below the per-page byte cap."""


def tiff_pages_to_png(
    data: bytes, *, max_pages: int, max_bytes: int, max_pixels: int, max_total_bytes: int
) -> TiffConversion:
    """Convert a TIFF's pages to PNG for the model, bomb-guarded and metadata-free.

    TIFF is not accepted by the vision APIs, so it is converted to PNG at the point
    it is shown. Multi-page scans contribute more than page one, up to `max_pages`.

    The guards do not trust attacker-controlled counts and do not mutate any
    process-global Pillow state (the file pool is shared): each frame's declared
    `size` is checked against `max_pixels` *before* it is decoded, the sequence is
    stopped one frame past the cap rather than reading a total that walks the whole
    IFD chain, and any decode error is a caught failure (#1591, §7 finding 5).
    """
    from PIL import Image, ImageSequence

    images: list[bytes] = []
    omitted = False
    total: int | None = None
    # What the *turn* has left. `max_pages` and `max_bytes` bound one page and one
    # file - ten pages of five megabytes is fifty from a single attachment, and
    # nothing bounded several attachments together, so one turn could hold
    # hundreds of megabytes of PNG before the provider request was even encoded
    # (#1591 review).
    remaining = max_total_bytes
    try:
        img_ctx = Image.open(io.BytesIO(data))
    except Exception as exc:  # Not a TIFF, or a header too broken to open at all.
        logger.warning("TIFF conversion failed: %s", exc)
        return TiffConversion(images=[], total=None, omitted=False)
    with img_ctx as img:
        frames = ImageSequence.Iterator(img)
        seen = 0
        while True:
            try:
                frame = next(frames)
            except StopIteration:
                # Exhausted without breaking, so every frame was counted and the
                # total is safe to state — no extra IFD walk needed.
                total = seen
                break
            except Exception as exc:
                # A broken IFD partway down the chain: keep the pages already
                # converted rather than discarding a usable page one, and mark the
                # rest omitted (#1591, third-pass finding 4).
                logger.warning("TIFF frame walk stopped early: %s", exc)
                omitted = True
                break
            # Capped on frames *examined*, not on images produced: a frame
            # rejected for its pixel count or output size does not grow `images`,
            # so gating on that count alone let a long chain of oversized/malformed
            # frames walk the whole attacker-controlled IFD chain despite the page
            # cap (#1591, §7 finding 2). The cap is checked *after* the pull so
            # this one frame past `max_pages` proves more pages exist, rather than
            # claiming omission at the exact limit — a one-page TIFF with a cap of
            # one is exhausted here, not truncated (#1591, §7 finding 5).
            if seen >= max_pages:
                omitted = True
                break
            seen += 1
            try:
                png = _frame_to_png(frame, max_bytes=max_bytes, max_pixels=max_pixels)
            except Exception as exc:  # One unreadable frame does not sink the others.
                logger.warning("TIFF frame decode failed: %s", exc)
                omitted = True
                continue
            if png is None:
                omitted = True
                continue
            if len(png) > remaining:
                # Stopping here rather than discarding afterwards is the point:
                # the next frame is never decoded, so the bytes this bounds are
                # never held.
                omitted = True
                break
            remaining -= len(png)
            images.append(png)
    return TiffConversion(images=images, total=total, omitted=omitted)


def _frame_to_png(frame: Any, *, max_bytes: int, max_pixels: int) -> bytes | None:
    """One TIFF frame as PNG bytes, or `None` if it is a bomb or cannot be shrunk."""
    width, height = frame.size
    if width * height > max_pixels:
        return None
    image = frame.convert("RGB")
    for divisor in (1, 2, 4, 8):
        candidate = image if divisor == 1 else image.reduce(divisor)
        buffer = io.BytesIO()
        candidate.save(buffer, format="PNG")
        if buffer.tell() <= max_bytes:
            return buffer.getvalue()
    return None


class DocumentText:
    """Text out of a file's bytes, with no session and no upload behind it.

    `FileUploadService` is what an attachment goes through, and it inherits this;
    `extract_text` is the same parsing for bytes that arrived some other way - a
    document `web_fetch` downloaded - so there is one reader per format rather than
    one per way a file can reach a model.
    """

    async def parse_content(
        self,
        data: bytes,
        file_type: str,
        mime_type: str = "",
        filename: str = "",
        charset: str | None = None,
        *,
        max_chars: int | None = None,
        cut_marker: str | None = None,
    ) -> str | None:
        """Parse file content into text, dispatched by the canonical format.

        Returns extracted text or `None` when parsing fails or the type carries no
        text (an image). The text is bounded by `max_chars`, and never by more than
        `CHAT_PARSED_TEXT_MAX_CHARS`; past it, the text is cut and ends with
        `cut_marker`, or `PARSE_CUT_MARKER` when none is given. A PDF that
        `_PDF_MAX_PAGES` stopped within the budget ends with `PDF_PAGES_CUT_MARKER`
        instead, an `.xlsx` that `_XLSX_MAX_CELLS` stopped with
        `XLSX_CELLS_CUT_MARKER`, and a `.docx` that `_DOCX_MAX_CELLS` stopped with
        `DOCX_CELLS_CUT_MARKER`, after the budgeted text rather than inside it.

        The bound is a budget the readers spend, not a cut applied afterwards. A
        PDF is loaded a page at a time and stops at the page that crosses it, and an
        `.xlsx` streams its rows and stops at the row, so for those two the cost of
        a parse follows what is kept (#1990). DOCX, PPTX, ODT and ODP stop
        extracting at the paragraph, table row or slide, but their libraries decompress and
        parse the whole archive first, which `safe_unzip`'s size limits bound
        instead. Plain text, `.msg` and `.doc` are read whole: their text is no
        larger than the bytes that hold it.

        Raises:
            ValueError: `max_chars` is negative.

        Every in-process branch is blocking CPU work — pymupdf over the pages,
        openpyxl over every cell, odfpy/python-pptx over a decompressed archive — with
        no suspension point, so it runs on the dedicated file pool rather than the
        request loop (#1108). DOC is the exception: it is an `await` on a managed
        `soffice` subprocess (`office_convert.py`), already off the loop and bounded
        by its own semaphore.
        """
        limit = settings.CHAT_PARSED_TEXT_MAX_CHARS
        if max_chars is not None:
            if max_chars < 0:
                raise ValueError(f"max_chars must not be negative, got {max_chars}")
            limit = min(limit, max_chars)
        fmt = resolve_format(mime_type, filename)
        parsed = await self._parse_by_format(data, file_type, fmt, limit, charset)
        text: str | None
        if isinstance(parsed, _ReadText):
            text, unread = parsed.text, parsed.unread
        else:
            text, unread = parsed, ""
        if text is not None and len(text) > limit:
            text = text[:limit] + (cut_marker or PARSE_CUT_MARKER.format(max_chars=limit))
        if not unread:
            return text
        return f"{text}\n\n{unread}" if text else unread

    async def _parse_by_format(
        self, data: bytes, file_type: str, fmt: str, max_chars: int, charset: str | None = None
    ) -> str | _ReadText | None:
        if file_type == "text":
            return await run_blocking(self._parse_text_content, data, charset)
        if file_type == "pdf":
            return await run_blocking(self._parse_pdf_content, data, max_chars)
        if file_type == "docx":
            return await run_blocking(self._parse_docx_content, data, max_chars)
        if file_type == "spreadsheet":
            if fmt == "xls":
                return await run_blocking(self._parse_xls_content, data, max_chars)
            if fmt == "ods":
                return await run_blocking(self._parse_ods_content, data, max_chars)
            return await run_blocking(self._parse_spreadsheet_content, data, max_chars)
        if file_type == "document":
            if fmt == "doc":
                return await self._parse_doc_content(data)
            return await run_blocking(self._parse_odt_content, data, max_chars)
        if file_type == "presentation":
            if fmt == "odp":
                return await run_blocking(self._parse_odp_content, data, max_chars)
            return await run_blocking(self._parse_pptx_content, data, max_chars)
        if file_type == "email":
            return await run_blocking(self._parse_msg_content, data)
        return None

    @staticmethod
    def _parse_text_content(data: bytes, charset: str | None = None) -> str | None:
        """Extract text from text-based files.

        UTF-8 first, then a BOM/`encoding=`-declaration fallback: a UTF-16 or UTF-32
        XML document (common for exported XML) would fail an unconditional UTF-8
        decode, so its declared encoding is honoured rather than assumed (#1591,
        §7 #9). Last, the media type's own `charset` when the caller declared one: a
        `text/plain; charset=windows-1252` file has neither a BOM nor an XML
        declaration, so without this it decoded to nothing at all (#1654 review).
        """
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            declared = _decode_declared(data)
            if declared is not None:
                return declared
            if charset:
                try:
                    return data.decode(charset)
                except LookupError, UnicodeDecodeError:
                    return None
            return None

    @staticmethod
    def _parse_pdf_pymupdf(data: bytes, max_chars: int) -> _ReadText | None:
        """Extract text from PDF using PyMuPDF, page by page within `max_chars`.

        A compressed PDF under the download limit can inflate to far more text than
        anything keeps, so the pages are read only until the text is past the budget,
        and never beyond `_PDF_MAX_PAGES` (#1990).
        """
        try:
            import pymupdf

            doc: Any = pymupdf.open(stream=data, filetype="pdf")  # type: ignore[no-untyped-call]
            try:
                total = doc.page_count
                read = min(total, _PDF_MAX_PAGES)
                # PostgreSQL text columns cannot store NULs from PDF extraction.
                # Ligatures expanded, so a typeset `ﬂoor` reads as `floor`.
                flags = pymupdf.TEXTFLAGS_TEXT & ~pymupdf.TEXT_PRESERVE_LIGATURES
                pages = (
                    doc[index].get_text("text", flags=flags).replace("\x00", "").strip()
                    for index in range(read)
                )
                text = _join_within((page for page in pages if page), "\n\n", max_chars)
            finally:
                doc.close()
            # Text past the budget stopped the read before the page cap could.
            unread = ""
            if read < total and len(text) <= max_chars:
                unread = PDF_PAGES_CUT_MARKER.format(read=read, total=total)
            return _ReadText(text, unread) if text or unread else None
        except Exception as e:
            logger.warning("PyMuPDF PDF parsing failed: %s", e)
            return None

    def _parse_pdf_content(self, data: bytes, max_chars: int) -> _ReadText | None:
        """Read a PDF attached to a chat message.

        PyMuPDF, and only PyMuPDF. A chat attachment belongs to no collection,
        so there is no stored configuration to read a parser choice from, and
        the two alternatives were worse than nothing here: LlamaParse bills per
        page and needs a key, LiteParse needs a heavier local toolchain, and
        both were wrapped in `except Exception: return self._parse_pdf_pymupdf()`
        - which meant this file had been silently using PyMuPDF all along. The
        LiteParse branch could not have worked at all: it called a `parse_async`
        method the binding does not define.
        """
        return self._parse_pdf_pymupdf(data, max_chars)

    @staticmethod
    def _parse_docx_content(data: bytes, max_chars: int) -> str | _ReadText | None:
        """Extract the body of a DOCX: its paragraphs and tables, in document order."""
        try:
            from docx import Document as DOCXDocument

            # Through `safe_unzip` like the other ZIP-backed formats: a DOCX is a
            # ZIP of XML, so a small upload can decompress to a huge amount of
            # memory. `python-docx` opening the raw bytes would skip the member,
            # total-size and member-count guards the ODF/PPTX parsers already apply
            # (#1591, §7 finding 1).
            doc: Any = DOCXDocument(safe_unzip(data))
            _unwrap_content_controls(doc)
            reader = _DocxReader(doc)
            text = _join_within(reader.lines(), "\n", max_chars)
            # One row can reach both, and the cut marker already says the rest is left out.
            if reader.capped and len(text) <= max_chars:
                return _ReadText(text, DOCX_CELLS_CUT_MARKER.format(cells=_DOCX_MAX_CELLS))
            return text
        except Exception as e:
            logger.warning("DOCX parsing failed: %s", e)
            return None

    @staticmethod
    def _parse_spreadsheet_content(data: bytes, max_chars: int) -> str | _ReadText | None:
        """Extract a workbook as tab-separated rows, one block per sheet.

        Every sheet, named. A workbook's second sheet is where the data usually
        is - the first is a cover or an index - and a reader that took only the
        active one would answer questions about a file it had half read.

        Tabs rather than commas: a cell holding "1,5" is a number in half of
        Europe, and comma-separating those rows produces a table with a column
        that appears and disappears down the page. `read_only` because a workbook
        is opened here to be read once and thrown away, and it is what keeps a
        large one from being materialised in full.

        Trailing empty cells and empty rows are dropped. A sheet whose used range
        is wider than its data - which is most of them, after a column has been
        cleared - otherwise contributes rows of tabs, and those cost tokens to say
        nothing.

        The rows are pulled one at a time and stop once the text is past
        `max_chars`: `read_only` streams them, so the rest are never read (#1990).
        The declared dimensions are dropped first and every cell read is charged
        to `_XLSX_MAX_CELLS`, because empty cells never spend the character budget;
        a row costs at least one, since a sparse sheet yields an empty tuple for
        every row it skips.
        """
        try:
            from openpyxl import load_workbook

            # Through `safe_unzip`, the same guard the ODF/PPTX parsers use: an XLSX
            # is a ZIP of XML and `read_only=True` bounds the cells materialised, not
            # the decompression of shared strings or workbook metadata, so a small
            # upload could still expand without limit (#1591, §7 finding 1).
            workbook: Any = load_workbook(safe_unzip(data), read_only=True, data_only=True)

            capped = False

            def lines() -> Iterator[str]:
                # One line per row, a sheet's name before its first row and a blank
                # line between sheets: joined with "\n", the same blocks as one
                # "\n\n"-joined string per sheet, without building a sheet whole.
                nonlocal capped
                first = True
                cells_left = _XLSX_MAX_CELLS
                for sheet in workbook.worksheets:
                    # A sheet's `<dimension>` is attacker-chosen, and openpyxl pads
                    # each row to it; without it, a row is as wide as its last cell.
                    sheet.reset_dimensions()
                    named = False
                    for row in sheet.iter_rows(values_only=True):
                        cells_left -= max(len(row), 1)
                        if cells_left < 0:
                            capped = True
                            return
                        cells = ["" if value is None else str(value) for value in row]
                        while cells and cells[-1] == "":
                            cells.pop()
                        if not cells:
                            continue
                        if not named:
                            if not first:
                                yield ""
                            yield f"Sheet: {sheet.title}"
                            named = True
                            first = False
                        yield "\t".join(cells)

            try:
                text = _join_within(lines(), "\n", max_chars)
            finally:
                # `read_only` keeps file handles open until it is closed, and this
                # runs inside a request.
                workbook.close()
            # Text past the budget stopped the read before the cell cap could.
            if capped and len(text) <= max_chars:
                return _ReadText(text, XLSX_CELLS_CUT_MARKER.format(cells=_XLSX_MAX_CELLS))
            return text or None
        except Exception as e:
            logger.warning("Spreadsheet parsing failed: %s", e)
            return None

    @staticmethod
    def _parse_xls_content(data: bytes, max_chars: int) -> str | None:
        """Extract a legacy `.xls` workbook, mirroring the openpyxl output shape.

        `xlrd` reads the old BIFF format openpyxl cannot. Dates arrive as serial
        numbers and are rendered back to ISO; a password-protected or otherwise
        unreadable workbook raises and becomes a caught `None` (#1591, §5 #10).
        """
        try:
            import xlrd

            # `ragged_rows=True` so a sparse sheet whose used range is 65_536x256 for
            # one value is not padded to that full rectangle in memory on open, and a
            # cell budget so the read loop cannot sweep it either (#1591).
            book: Any = xlrd.open_workbook(
                file_contents=data, formatting_info=False, ragged_rows=True
            )
            blocks: list[str] = []
            budget = _XLS_MAX_CELLS
            # A character budget beside the cell count, charged per cell *before* the
            # `"\t".join` below. A BIFF shared string can be reused by up to a million
            # LABELSST cells at a few bytes each, so the cell count alone does not stop
            # a single ~32 KB string from materialising a multi-GB join long before
            # the cut in `parse_content` runs - the same bound the ODS parser already
            # carries (#1654 review).
            char_budget = max_chars
            for sheet in book.sheets():
                rows: list[str] = []
                for r in range(sheet.nrows):
                    cells: list[str] = []
                    for c in range(sheet.row_len(r)):
                        text = _xls_cell(book, sheet.cell(r, c))
                        cells.append(text)
                        budget -= 1
                        char_budget -= len(text)
                        if budget <= 0 or char_budget <= 0:
                            break
                    while cells and cells[-1] == "":
                        cells.pop()
                    if cells:
                        rows.append("\t".join(cells))
                    if budget <= 0 or char_budget <= 0:
                        break
                if rows:
                    blocks.append(f"Sheet: {sheet.name}\n" + "\n".join(rows))
                if budget <= 0 or char_budget <= 0:
                    break
            return "\n\n".join(blocks) or None
        except Exception as e:
            logger.warning("XLS parsing failed: %s", e)
            return None

    @staticmethod
    def _parse_ods_content(data: bytes, max_chars: int) -> str | None:
        """Extract an OpenDocument spreadsheet as tab-separated sheets."""
        try:
            from odf.namespaces import TABLENS
            from odf.opendocument import load
            from odf.table import Table, TableRow
            from odf.teletype import extractText

            covered_q = (TABLENS, "covered-table-cell")
            document: Any = load(safe_unzip(data))
            # `extractText` below expands `<text:s>` before any cap, so the space
            # runs are clamped in the DOM first (#1591, §7 finding 3).
            _clamp_odf_space_runs(document, max_chars)
            blocks: list[str] = []
            budget = _ODS_MAX_CELLS
            char_budget = max_chars
            for table in document.getElementsByType(Table):
                name = table.getAttribute("name") or "Sheet"
                rows: list[str] = []
                for row in table.getElementsByType(TableRow):
                    cells: list[str] = []
                    # Walk the row's own children in order, not `getElementsByType`:
                    # a merged range represents its non-leading positions with
                    # `table:covered-table-cell`, a distinct element that the type
                    # filter skipped - so a value after a merge shifted a column left
                    # and corrupted the layout handed to the model. A covered cell is
                    # an empty placeholder; every other child is an ordinary cell
                    # (odfpy admits nothing else into a row), each honouring its
                    # repeat count and the budgets (#1654 review).
                    for cell in row.childNodes:
                        text = "" if cell.qname == covered_q else extractText(cell)
                        # Clamped to *both* budgets: the repeat count is
                        # attacker-controlled, so an unclamped `[text] * repeat`
                        # allocates an unbounded list (the cell budget), and the later
                        # `"\t".join(cells)` then materialises the value once per
                        # reference - a single 10 KB cell repeated a million times is a
                        # ~10 GB string built before the final cut is reached, which the
                        # cell budget alone does not stop (the character budget)
                        # (#1591, §7 finding 3).
                        repeat = max(
                            1, min(int(cell.getAttribute("numbercolumnsrepeated") or 1), budget)
                        )
                        if text:
                            repeat = min(repeat, max(1, char_budget // len(text)))
                        cells.extend([text] * repeat)
                        budget -= repeat
                        char_budget -= repeat * len(text)
                        if budget <= 0 or char_budget <= 0:
                            break
                    while cells and cells[-1] == "":
                        cells.pop()
                    if cells:
                        line = "\t".join(cells)
                        rows.append(line)
                        # A nonempty row may repeat via `table:number-rows-repeated`;
                        # emitting the DOM row once would silently drop the copies and
                        # hand the model wrong counts. Each extra copy is charged to
                        # both budgets so an attacker-chosen count cannot outrun the
                        # bound the columns already answer to (#1591). Trailing empty
                        # rows carry huge repeats too, but their cells pop to nothing
                        # above, so only real data expands here.
                        row_repeat = max(1, int(row.getAttribute("numberrowsrepeated") or 1))
                        for _ in range(row_repeat - 1):
                            if budget <= 0 or char_budget <= 0:
                                break
                            rows.append(line)
                            budget -= len(cells)
                            char_budget -= len(line)
                    if budget <= 0 or char_budget <= 0:
                        break
                if rows:
                    blocks.append(f"Sheet: {name}\n" + "\n".join(rows))
                if budget <= 0 or char_budget <= 0:
                    break
            return "\n\n".join(blocks) or None
        except Exception as e:
            logger.warning("ODS parsing failed: %s", e)
            return None

    @staticmethod
    def _parse_odt_content(data: bytes, max_chars: int) -> str | None:
        """Extract the paragraphs and headings of an OpenDocument text document."""
        try:
            from odf.namespaces import TEXTNS
            from odf.opendocument import load

            document: Any = load(safe_unzip(data))
            # Headings are `text:h`, not `text:p`; collecting only paragraphs dropped
            # every title and section heading and the structure they carry (#1654
            # review).
            blocks = _odf_blocks(document, {(TEXTNS, "p"), (TEXTNS, "h")})
            return _join_within(_odf_kept_text(blocks, max_chars), "\n", max_chars) or None
        except Exception as e:
            logger.warning("ODT parsing failed: %s", e)
            return None

    @staticmethod
    def _parse_odp_content(data: bytes, max_chars: int) -> str | None:
        """Extract the text frames of an OpenDocument presentation."""
        try:
            from odf.opendocument import load
            from odf.text import P

            document: Any = load(safe_unzip(data))
            lines = _odf_kept_text(document.getElementsByType(P), max_chars)
            return _join_within(lines, "\n", max_chars) or None
        except Exception as e:
            logger.warning("ODP parsing failed: %s", e)
            return None

    @staticmethod
    def _parse_pptx_content(data: bytes, max_chars: int) -> str | None:
        """Extract a PPTX: shape text, table cells and slide notes, per slide.

        The slides are read one at a time and stop once the text is past
        `max_chars` (#1990).
        """
        try:
            from pptx import Presentation

            presentation: Any = Presentation(safe_unzip(data))

            def slides() -> Iterator[str]:
                for index, slide in enumerate(presentation.slides, start=1):
                    lines: list[str] = []
                    for shape in slide.shapes:
                        if shape.has_text_frame and shape.text_frame.text.strip():
                            lines.append(shape.text_frame.text)
                        if shape.has_table:
                            for row in shape.table.rows:
                                lines.append("\t".join(cell.text for cell in row.cells))
                    if slide.has_notes_slide:
                        notes = slide.notes_slide.notes_text_frame.text
                        if notes.strip():
                            lines.append(f"Notes: {notes}")
                    if lines:
                        yield f"Slide {index}\n" + "\n".join(lines)

            return _join_within(slides(), "\n\n", max_chars) or None
        except Exception as e:
            logger.warning("PPTX parsing failed: %s", e)
            return None

    @staticmethod
    def _parse_msg_content(data: bytes) -> str | None:
        """Extract an Outlook `.msg` (OLE) with olefile, reading the MAPI streams.

        BSD-licensed `olefile` rather than GPL `extract-msg`: the headers and the
        plain body are read straight from the MAPI property streams, falling back to
        the tag-stripped HTML body. Embedded attachments are *listed by name*, never
        recursed — a `.msg` can nest `.msg`s, a zip-bomb-shaped risk this declines
        (#1591, §5 #1/#10).
        """
        try:
            import olefile

            if not olefile.isOleFile(io.BytesIO(data)):
                return None
            ole: Any = olefile.OleFileIO(io.BytesIO(data))
            try:
                return _msg_text(ole)
            finally:
                ole.close()
        except Exception as e:
            logger.warning("MSG parsing failed: %s", e)
            return None

    async def _parse_doc_content(self, data: bytes) -> str | None:
        """Extract a legacy `.doc` by converting it through managed LibreOffice.

        The one format with no viable pure-Python reader. Absent `soffice` (a
        non-Docker dev box) this returns `None` and the model is told the text could
        not be extracted — the same graceful degradation RAG documents.
        """
        try:
            return await libreoffice_convert(
                data, suffix=".doc", timeout=settings.CHAT_CONVERT_TIMEOUT_SECONDS
            )
        except Exception as e:
            logger.warning("DOC parsing failed: %s", e)
            return None


async def extract_text(
    data: bytes,
    mime_type: str,
    filename: str,
    *,
    max_chars: int | None = None,
    cut_marker: str | None = None,
) -> str | None:
    """The text of a document that did not arrive as an upload, or `None`.

    Dispatched exactly as an attachment is - `classify_file` over the declared
    type and the name - so a PDF read from a URL reaches the model as the same
    text it would have had attached. `max_chars` is how much of it the caller
    keeps; the parse stops there rather than reading the rest, and ends text cut
    there with `cut_marker` (#1990).
    """
    return await DocumentText().parse_content(
        data,
        classify_file(mime_type, filename),
        mime_type,
        filename,
        max_chars=max_chars,
        cut_marker=cut_marker,
    )


class FileUploadService(DocumentText):
    """Service for file upload validation, parsing, and persistence."""

    ALLOWED_MIME_TYPES = ALLOWED_MIME_TYPES

    def __init__(self, db: AsyncSession):
        self.db = db

    @staticmethod
    def validate_upload(
        content_type: str | None, size: int, filename: str = ""
    ) -> tuple[bool, str | None]:
        """Validate a chat attachment's type and size before it is stored.

        The metadata phase, callable before the bytes exist (the channel preflight
        runs it pre-download). Acceptance is `(normalised MIME ∈ allowlist) OR
        (extension ∈ allowed set)`, because browsers send `application/octet-stream`
        for `.msg`, `.odt`, `.xls` and often `.doc`. A *specific* declared MIME that
        contradicts the extension is refused; the byte phase (`validate_bytes`) then
        checks the content once it has arrived.

        The size ceiling is `CHAT_MAX_UPLOAD_SIZE_MB`, its own setting rather than
        the knowledge base's, because an attachment to an agent with no workspace is
        pasted whole into the prompt while a document is chunked — the two surfaces
        fail differently at the same size (#498).

        Returns:
            Tuple of (is_valid, error_message).
        """
        normalized = normalize_media_type(content_type)
        accepted = normalized in ALLOWED_MIME_TYPES or is_accepted_extension(filename)
        if not accepted:
            return False, f"File type '{content_type}' is not supported."
        if has_format_conflict(content_type, filename):
            return False, "The file's declared type does not match its extension."
        limit_mb = settings.CHAT_MAX_UPLOAD_SIZE_MB
        if size > limit_mb * 1024 * 1024:
            return False, f"File too large. Maximum size is {limit_mb}MB."
        return True, None

    @staticmethod
    def validate_bytes(
        data: bytes, content_type: str | None, filename: str = ""
    ) -> tuple[bool, str | None]:
        """Validate a chat attachment against its own first bytes, once they exist.

        The byte phase: for a format whose container is knowable cheaply — TIFF, the
        OLE-backed legacy formats, the ZIP-backed OOXML/OpenDocument ones — the magic
        bytes must match the resolved format. This catches a forged signature and a
        MIME/extension conflict that only the content reveals, on a file that already
        cleared `validate_upload`. PDF and the text family have no cheap signature and
        are not sniffed; the web-safe images do have one and are checked below, so a
        corrupt or mislabelled image is refused at upload rather than stored under an
        image MIME and failing the whole chat turn at the vision provider (#1654).
        """
        container = expected_container(content_type, filename)
        if container is not None:
            if sniff_container(data) != container:
                return (
                    False,
                    "This file could not be accepted — its contents do not match its "
                    "type or extension.",
                )
            return True, None
        resolved = canonical_mime(content_type, filename)
        if resolved in _WEB_SAFE_IMAGE_MIMES and sniff_image_header(data) != resolved:
            return (
                False,
                "This file could not be accepted — its contents do not match its "
                "type or extension.",
            )
        return True, None

    @staticmethod
    def classify_file(mime_type: str, filename: str) -> str:
        """Classify file type based on MIME type and extension."""
        return classify_file(mime_type, filename)

    async def upload(
        self,
        *,
        user_id: Any,
        file_data: bytes,
        filename: str,
        content_type: str | None,
        organization_id: UUID | None = None,
        reader: AttachmentReader | None = None,
    ) -> ChatFile:
        """Validate, parse, persist, and record a chat file upload.

        A document - a PDF, an office file, a spreadsheet, an email - is read by
        `reader`, or by the reader `organization_id` chose when none is given: the
        built-in reader at once, a document parser connection in the background, or
        nothing (see `attachment_reading`). Everything else reads the same with any
        reader and is read here.

        Raises:
            BadRequestError: If the file's type/size or its content is invalid,
                or it is an archive that could not be unpacked safely.
        """
        is_valid, error = self.validate_upload(content_type, len(file_data), filename)
        if not is_valid:
            raise BadRequestError(message=error or "Invalid file")
        await check_single_upload(self.db, len(file_data))
        is_valid, error = self.validate_bytes(file_data, content_type, filename)
        if not is_valid:
            raise BadRequestError(message=error or "Invalid file")

        # The *resolved* MIME is stored, not the caller-declared header: an
        # `application/octet-stream` `.tiff` becomes `image/tiff`, so the download
        # route and the inline-conversion path read one trustworthy field (#1591).
        resolved_mime = canonical_mime(content_type, filename)
        file_type = self.classify_file(resolved_mime, filename)
        if file_type == ARCHIVE_FILE_TYPE:
            # Read whole now, on the file pool, so an archive that could never be
            # unpacked - a `../` member, a link, a bomb - is refused here with a
            # 400 rather than stored and found out on the turn it was sent with
            # (#2479). What it holds becomes its text: the reference a model gets
            # opens on the top of the tree.
            members = await run_blocking(
                scan_archive, file_data, resolve_format(resolved_mime, filename)
            )
            # Capped as any parse is: member names count towards no other bound.
            parsed_content: str | None = cap_text(
                manifest(members), settings.CHAT_PARSED_TEXT_MAX_CHARS
            )
        elif file_type in READER_DEPENDENT:
            parsed_content = None
        else:
            # Read the declared charset before `canonical_mime` discards it, so a
            # non-UTF-8 text file the caller labelled still decodes (#1654 review).
            parsed_content = await self.parse_content(
                file_data, file_type, resolved_mime, filename, _charset_param(content_type)
            )

        storage = get_file_storage()
        storage_path = await storage.save(str(user_id), filename, file_data)

        chat_file = await self.create_chat_file(
            user_id=user_id,
            filename=filename,
            mime_type=resolved_mime,
            size=len(file_data),
            storage_path=storage_path,
            file_type=file_type,
            parsed_content=parsed_content,
            organization_id=organization_id,
        )
        if file_type not in READER_DEPENDENT:
            return chat_file
        reading = AttachmentReadingService(self.db)
        chosen = reader or await reading.organization_reader(organization_id)
        return await reading.begin(
            chat_file, chosen, organization_id=organization_id, data=file_data
        )

    async def discard(self, chat_file: ChatFile) -> None:
        """Delete a stored file and the row recording it - the inverse of `upload`.

        For a caller whose turn was refused after the bytes were already stored.
        The bytes go first: a row deleted while the file survives leaves nothing
        pointing at it.
        """
        await get_file_storage().delete(chat_file.storage_path)
        await chat_file_repo.delete(self.db, db_file=chat_file)

    async def get_readable_file(
        self, file_id: Any, *, user_id: UUID, key_organization_id: UUID | None = None
    ) -> ChatFile:
        """A file this person may open: their own upload, or one attached to a chat they read.

        An attachment is part of the conversation it was sent in, so whoever may
        read the conversation - a teammate in a project chat, somebody it was
        shared with - opens it too; the transcript would otherwise show cards
        that answer every click with a 404. A file not attached to anything yet
        is still its uploader's alone.

        Asked in the conversation's own organization rather than an active one:
        an `<img>` sends no organization header, and the reader's membership
        there is what their access to its chats is decided by anyway. An API key
        is the exception, `key_organization_id`: it was issued in one organization
        and opens nothing of its issuer's other ones (Codex on #3991).

        Raises:
            NotFoundError: If there is no such file, or it is not theirs to open.
        """
        chat_file = await chat_file_repo.get_by_id(self.db, file_id)
        if chat_file is None:
            raise NotFoundError(message="File not found")
        if key_organization_id is not None and chat_file.organization_id != key_organization_id:
            raise NotFoundError(message="File not found")
        if str(chat_file.user_id) == str(user_id):
            return chat_file
        message = (
            await conversation_repo.get_message_by_id(self.db, chat_file.message_id)
            if chat_file.message_id is not None
            else None
        )
        conversation = (
            await conversation_repo.get_conversation_by_id(self.db, message.conversation_id)
            if message is not None
            else None
        )
        if conversation is None or conversation.organization_id is None:
            raise NotFoundError(message="File not found")
        # Still a member of that organization: a conversation share can outlive
        # the person's membership, and the file must not.
        if (
            await member_repo.get(
                self.db, organization_id=conversation.organization_id, user_id=user_id
            )
            is None
        ):
            raise NotFoundError(message="File not found")
        # The conversation's own refusal, which names nothing about the file.
        await ConversationService(self.db).get_conversation(
            conversation.id,
            organization_id=conversation.organization_id,
            user_id=user_id,
            include_favourite=False,
        )
        return chat_file

    async def upload_for(
        self,
        ctx: Principal,
        *,
        user_id: UUID,
        file_data: bytes,
        filename: str,
        content_type: str | None,
        agent_id: UUID | None,
        draft: bool = False,
    ) -> ChatFile:
        """`upload` in `ctx`'s organization, read the way `agent_id` reads attachments:
        its draft's way with `draft`, for the Builder's test panel."""
        reader = await AttachmentReadingService(self.db).reader_for(ctx, agent_id, draft=draft)
        return await self.upload(
            user_id=user_id,
            file_data=file_data,
            filename=filename,
            content_type=content_type,
            organization_id=ctx.organization_id,
            reader=reader,
        )

    async def create_chat_file(
        self,
        *,
        user_id: Any,
        filename: str,
        mime_type: str,
        size: int,
        storage_path: str,
        file_type: str,
        parsed_content: str | None = None,
        organization_id: UUID | None = None,
    ) -> ChatFile:
        """Create a chat file record in the database."""
        return await chat_file_repo.create(
            self.db,
            user_id=user_id,
            filename=filename,
            mime_type=mime_type,
            size=size,
            storage_path=storage_path,
            file_type=file_type,
            parsed_content=parsed_content,
            organization_id=organization_id,
        )


def _xls_cell(book: Any, cell: Any) -> str:
    """One `.xls` cell as text, mirroring the openpyxl output for consistency."""
    import xlrd

    if cell.ctype == xlrd.XL_CELL_EMPTY or cell.ctype == xlrd.XL_CELL_BLANK:
        return ""
    if cell.ctype == xlrd.XL_CELL_BOOLEAN:
        return "TRUE" if cell.value else "FALSE"
    if cell.ctype == xlrd.XL_CELL_DATE:
        stamp = xlrd.xldate.xldate_as_datetime(cell.value, book.datemode)
        if (stamp.hour, stamp.minute, stamp.second) == (0, 0, 0):
            return stamp.date().isoformat()
        return stamp.isoformat()
    if cell.ctype == xlrd.XL_CELL_NUMBER:
        number = cell.value
        return str(int(number)) if number == int(number) else str(number)
    return str(cell.value)


def _msg_decode(raw: bytes, encoding: str) -> str:
    """Decode a MAPI string stream, dropping the NUL that PostgreSQL rejects.

    `PtypString` streams are NUL-terminated, and `str.strip()` does not remove
    `\\x00`, so a real subject, body, recipient or attachment name would carry the
    terminator into the `Text` column — which PostgreSQL refuses, failing the upload
    after its bytes were already stored. Stripped at every property read, the same
    way `_sanitize_filename` drops it from a name (#1591).
    """
    return raw.decode(encoding, errors="replace").replace("\x00", "").strip()


def _msg_stream(ole: Any, prop: str) -> str | None:
    """A MAPI string property, preferring the Unicode (`001F`) over the ANSI (`001E`)."""
    for suffix, encoding in (("001F", "utf-16-le"), ("001E", "cp1252")):
        name = f"__substg1.0_{prop}{suffix}"
        if ole.exists(name):
            return _msg_decode(ole.openstream(name).read(), encoding)
    return None


_TAG_RE = re.compile(r"<[^>]+>")


def _msg_html_body(ole: Any) -> str | None:
    """The HTML body stream, stripped of tags — the fallback when there is no plain body."""
    name = "__substg1.0_10130102"
    if not ole.exists(name):
        return None
    raw = ole.openstream(name).read()
    # A NUL survives `text.split()` (it is not whitespace) and would reach the `Text`
    # column PostgreSQL refuses, so it is dropped before the tags are stripped (#1591).
    html = raw.decode("utf-8", errors="replace").replace("\x00", " ")
    text = _TAG_RE.sub(" ", html)
    return " ".join(text.split()) or None


#: `PidTagRecipientType` (0x0C15), by the header each value belongs under.
#:
#: MAPI files every recipient of a message in one `__recip_version1.0_*` storage
#: and tells them apart by this property alone. Reading the storages without it
#: labelled the whole list `To`, so a message that copied somebody arrived at the
#: model saying they had been addressed directly - a false answer to "who was
#: this actually sent to", which is a question a person asks of an attached email
#: (#1591 review). 0 is the originator, which is the `From` line already.
_MSG_RECIPIENT_TYPES = {1: "To", 2: "Cc", 3: "Bcc"}


def _msg_recipients(ole: Any) -> dict[str, list[str]]:
    """The recipients as `Name <addr>`, grouped by To, Cc and Bcc."""
    storages = sorted(
        {entry[0] for entry in ole.listdir() if entry[0].startswith("__recip_version1.0_")}
    )
    grouped: dict[str, list[str]] = {"To": [], "Cc": [], "Bcc": []}
    for storage in storages:
        display = _msg_sub(ole, storage, "3001")
        email = _msg_sub(ole, storage, "39FE") or _msg_sub(ole, storage, "3003")
        if display and email:
            person = f"{display} <{email}>"
        elif display or email:
            person = display or email or ""
        else:
            continue
        # An unreadable or absent type reads as `To`: the recipient is real and
        # dropping them would be the worse error, and `To` is what the file would
        # have said before this property was consulted at all.
        grouped[_MSG_RECIPIENT_TYPES.get(_msg_recipient_type(ole, storage) or 1, "To")].append(
            person
        )
    return grouped


def _msg_recipient_type(ole: Any, storage: str) -> int | None:
    """`PidTagRecipientType` for one recipient storage, or None if unreadable.

    A fixed-width property, so it lives in the storage's `__properties_version1.0`
    stream rather than a `__substg1.0_*` one: sixteen-byte entries after an
    eight-byte header, each beginning with the little-endian property tag and
    carrying its value eight bytes in.
    """
    name = f"{storage}/__properties_version1.0"
    if not ole.exists(name):
        return None
    try:
        blob = ole.openstream(name).read()
    except Exception:  # A truncated or unreadable stream is not a failed parse.
        return None
    for offset in range(8, len(blob) - 15, 16):
        if blob[offset : offset + 4] == b"\x03\x00\x15\x0c":
            return int.from_bytes(blob[offset + 8 : offset + 12], "little")
    return None


def _msg_sub(ole: Any, storage: str, prop: str) -> str | None:
    for suffix, encoding in (("001F", "utf-16-le"), ("001E", "cp1252")):
        name = f"{storage}/__substg1.0_{prop}{suffix}"
        if ole.exists(name):
            return _msg_decode(ole.openstream(name).read(), encoding)
    return None


def _msg_attachments(ole: Any) -> list[str]:
    """The names of embedded attachments — listed, never recursed."""
    storages = sorted(
        {entry[0] for entry in ole.listdir() if entry[0].startswith("__attach_version1.0_")}
    )
    names: list[str] = []
    for storage in storages:
        name = _msg_sub(ole, storage, "3707") or _msg_sub(ole, storage, "3704")
        if name:
            names.append(name)
    return names


def _msg_text(ole: Any) -> str | None:
    """Assemble the readable text of an Outlook message from its MAPI streams."""
    subject = _msg_stream(ole, "0037")
    # Both the display name (PidTagSenderName) and the address
    # (PidTagSenderEmailAddress): an `or` kept only the name and discarded the
    # address, so "who sent this" lost the answer the stream held. Rendered
    # `Name <addr>` like the recipient path (#1654 review).
    sender_name = _msg_stream(ole, "0C1A")
    sender_email = _msg_stream(ole, "0C1F")
    sender = (
        f"{sender_name} <{sender_email}>"
        if sender_name and sender_email
        else (sender_name or sender_email)
    )
    body = _msg_stream(ole, "1000") or _msg_html_body(ole)
    recipients = _msg_recipients(ole)
    attachments = _msg_attachments(ole)

    parts: list[str] = []
    if sender:
        parts.append(f"From: {sender}")
    for header, people in recipients.items():
        if people:
            parts.append(f"{header}: {', '.join(people)}")
    if subject:
        parts.append(f"Subject: {subject}")
    header = "\n".join(parts)
    sections = [section for section in (header, body) if section]
    if attachments:
        sections.append(f"Attachments: {', '.join(attachments)}")
    return "\n\n".join(sections) or None
