"""PDF and DOCX, read and rendered for the file steps - the untyped libraries behind one door.

PDF rendering uses `pymupdf`; a Word document is read by the reader the chat uses,
after a streamed pass over its XML has refused what is too long or malformed. Both
return plain Python values. A document either opens or raises one of the
errors below, never the parser's own exception, whose text is the library's and
not an explanation a reader of a run can act on.
"""

import io
import zipfile
from contextlib import suppress
from dataclasses import dataclass
from typing import Any
from xml.parsers import expat

import pymupdf

from app.services.file_upload import safe_unzip
from app.services.office_word import WordReader


class DocumentCorrupt(ValueError):
    """The bytes do not open as the document they claim to be."""


class DocumentEncrypted(ValueError):
    """The document opens only with a password."""


class DocumentTooLarge(ValueError):
    """The document unpacks to more than a document may: a small file can hold a
    huge compressed part, and the parser would expand all of it in memory."""


class DocumentTextTooLong(ValueError):
    """The parser reached the step's text budget before reading the remaining pages."""


MAX_PDF_PAGES = 2_000
MAX_DOCX_CELLS = 100_000
"""How many table cells of a Word document are read: blank ones never reach the text's limit."""
MAX_DOCX_ELEMENTS = 2_000_000
"""How many XML elements all parts of a Word document may have: each is an object in memory."""


@dataclass(frozen=True)
class PdfText:
    pages: tuple[str, ...]
    # One-based numbers of the pages with no text layer and an image on them:
    # a scan, which only OCR could read.
    scanned_pages: tuple[int, ...]


def _open_pdf(data: bytes) -> pymupdf.Document:
    try:
        document = pymupdf.open(stream=data, filetype="pdf")
    except (RuntimeError, ValueError) as exc:
        raise DocumentCorrupt("The PDF could not be opened") from exc
    if document.needs_pass:
        document.close()
        raise DocumentEncrypted("The PDF is protected by a password")
    return document


def pdf_text(data: bytes, *, max_chars: int = 200_000) -> PdfText:
    document = _open_pdf(data)
    try:
        if int(document.page_count) > MAX_PDF_PAGES:
            raise DocumentTooLarge(f"The PDF has more than {MAX_PDF_PAGES} pages")
        pages: list[str] = []
        chars = 0
        scanned: list[int] = []
        # Ligatures expanded, so a typeset `ﬂoor` reads as `floor`.
        flags = pymupdf.TEXTFLAGS_TEXT & ~pymupdf.TEXT_PRESERVE_LIGATURES
        for number in range(1, int(document.page_count) + 1):
            page = document[number - 1]
            text = str(page.get_text("text", flags=flags)).strip()
            chars += len(text) + (2 if pages else 0)
            if chars > max_chars:
                raise DocumentTextTooLong("The text exceeds the step's character limit")
            pages.append(text)
            if not text.strip() and page.get_image_info():
                scanned.append(number)
        return PdfText(pages=tuple(pages), scanned_pages=tuple(scanned))
    finally:
        document.close()


def pdf_page_sizes(data: bytes) -> tuple[tuple[float, float], ...]:
    """Every page's width and height in points - known before anything is drawn."""
    document = _open_pdf(data)
    try:
        if int(document.page_count) > MAX_PDF_PAGES:
            raise DocumentTooLarge(f"The PDF has more than {MAX_PDF_PAGES} pages")
        sizes: list[tuple[float, float]] = []
        for number in range(int(document.page_count)):
            rect = document[number].rect
            sizes.append((float(rect.width), float(rect.height)))
        return tuple(sizes)
    finally:
        document.close()


def pdf_page_png(data: bytes, *, page_number: int, dpi: int) -> tuple[bytes, int, int]:
    """One page (one-based) rendered as PNG, with the picture's width and height."""
    document = _open_pdf(data)
    try:
        pixmap = document[page_number - 1].get_pixmap(dpi=dpi)
        return bytes(pixmap.tobytes("png")), int(pixmap.width), int(pixmap.height)
    finally:
        document.close()


def docx_text(data: bytes, *, max_chars: int = 200_000) -> str:
    """What a Word document shows: its text, tables as markdown tables, headers and notes.

    The body is streamed first, so a malformed one, a DTD, deep nesting, too many table
    cells or paragraphs already past `max_chars` are refused before a tree of it is built.
    So is a document whose parts, the headers and notes among them, have too many elements.
    Comments are left out: a workflow can send its text on, and what a reviewer wrote in
    the margin is not part of the document.
    """
    try:
        validated = safe_unzip(data)
    except zipfile.BadZipFile as exc:
        raise DocumentCorrupt("The Word document could not be opened") from exc
    except ValueError as exc:
        raise DocumentTooLarge("The Word document unpacks to more than a document may") from exc
    paragraphs = _paragraphs(validated, max_chars)
    _refuse_too_many_elements(validated)
    # Imported where a document is read: the module loads with every worker (#2225).
    from docx import Document

    try:
        document: Any = Document(validated)
    except Exception:
        # A template, a document with macros or one that names a picture it does not have:
        # python-docx refuses the package, and the body has just been read without it.
        return paragraphs
    output = io.StringIO()
    try:
        reader = WordReader(document, max_cells=MAX_DOCX_CELLS, blank_lines=True)
        for position, line in enumerate(reader.lines()):
            output.write(f"\n{line}" if position else line)
            if output.tell() > max_chars:
                break
    except Exception as exc:
        # python-docx and lxml have no common error for a part that is missing or wrong.
        raise DocumentCorrupt("The Word document could not be opened") from exc
    if output.tell() > max_chars:
        raise DocumentTextTooLong("The Word text exceeds the step's character limit")
    if reader.capped:
        raise _too_many_cells()
    return output.getvalue()


def _too_many_cells() -> DocumentTooLarge:
    return DocumentTooLarge(f"The Word document has more than {MAX_DOCX_CELLS} table cells")


def _refuse_too_many_elements(validated: io.BytesIO) -> None:
    """Count the elements of every part, whatever its name says it is.

    The package decides which parts are XML, not their names. One that is not, such as a
    picture, stops being counted where it stops being XML, and so does the tree of a
    broken one.
    """
    count = 0

    def start(_name: str, _attributes: dict[str, str]) -> None:
        nonlocal count
        count += 1
        if count > MAX_DOCX_ELEMENTS:
            raise DocumentTooLarge(
                f"The Word document has more than {MAX_DOCX_ELEMENTS} XML elements"
            )

    with zipfile.ZipFile(validated) as archive:
        for name in archive.namelist():
            parser = expat.ParserCreate()
            parser.StartElementHandler = start
            with archive.open(name) as member, suppress(expat.ExpatError):
                while chunk := member.read(64 * 1024):
                    parser.Parse(chunk, False)


def _paragraphs(validated: io.BytesIO, max_chars: int) -> str:
    """Stream body paragraphs without constructing an OOXML DOM or an unbounded string.

    One whose mark was deleted with Track Changes is run on into the next, as the reader
    does, or a text that fits would be refused for line ends it does not have. So would one
    with such a paragraph and nothing in it before a table or the end: the reader drops it.
    """
    word = "http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    deleted_mark = [word + "p", word + "pPr", word + "rPr"]
    # What costs `WordReader` a cell: a table and a row do too, though they have none.
    cells = {word + name: 0 for name in ("tbl", "tr", "tc")}
    path: list[str] = []
    joined = False
    paragraph_depth: int | None = None
    text_depth: int | None = None
    # A paragraph costs a line end once it is known to stay, unless it is the first.
    owes_line_end = False
    kept_paragraph = False
    seen_body = False
    count = 0
    output = io.StringIO()

    def append(text: str) -> None:
        nonlocal count
        if count + len(text) > max_chars:
            raise DocumentTextTooLong("The Word text exceeds the step's character limit")
        output.write(text)
        count += len(text)

    def keep_paragraph() -> None:
        nonlocal owes_line_end, kept_paragraph
        if owes_line_end:
            owes_line_end = False
            append("\n")
        kept_paragraph = True

    def start(name: str, attributes: dict[str, str]) -> None:
        nonlocal paragraph_depth, text_depth, owes_line_end, seen_body, joined
        path.append(name)
        if len(path) > 128:
            raise DocumentTooLarge("The Word XML is nested too deeply")
        if len(path) == 1 and name != word + "document":
            raise DocumentCorrupt("The Word document has no main document element")
        if path == [word + "document", word + "body"]:
            seen_body = True
        if name in cells:
            cells[name] += 1
            if cells[name] > MAX_DOCX_CELLS:
                raise _too_many_cells()
        if name in (word + "tbl", word + "sectPr") and len(path) == 3:
            # A paragraph with a deleted mark is run on into a paragraph, not into these.
            joined = owes_line_end = False
        if name in (word + "del", word + "moveFrom") and path[2:-1] == deleted_mark:
            joined = True
        if name == word + "p" and path[:-1] == [word + "document", word + "body"]:
            if not joined:
                owes_line_end = kept_paragraph
            joined = False
            paragraph_depth = len(path)
        if paragraph_depth is None:
            return
        if path[paragraph_depth:] in ([word + "r"], [word + "hyperlink", word + "r"]):
            keep_paragraph()
        run_path = path[paragraph_depth:-1]
        if run_path not in ([word + "r"], [word + "hyperlink", word + "r"]):
            return
        if name == word + "t":
            text_depth = len(path)
        elif name in {word + "tab", word + "ptab"}:
            append("\t")
        elif name == word + "noBreakHyphen":
            append("-")
        elif name == word + "cr" or (
            name == word + "br" and attributes.get(word + "type", "textWrapping") == "textWrapping"
        ):
            append("\n")

    def end(_name: str) -> None:
        nonlocal paragraph_depth, text_depth
        if text_depth == len(path):
            text_depth = None
        if paragraph_depth == len(path):
            paragraph_depth = None
            if not joined:
                keep_paragraph()
        if joined and len(path) == 2:
            keep_paragraph()  # The last block of the body stays, even with nothing in it.
        path.pop()

    def characters(text: str) -> None:
        if text_depth is not None:
            append(text)

    def doctype(_name: str, _system: str | None, _public: str | None, _internal: int) -> None:
        raise DocumentCorrupt("Word XML must not declare a DTD")

    parser = expat.ParserCreate(namespace_separator="}")
    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = characters
    parser.StartDoctypeDeclHandler = doctype
    try:
        with zipfile.ZipFile(validated) as archive:
            archive.getinfo("[Content_Types].xml")
            archive.getinfo("_rels/.rels")
            with archive.open("word/document.xml") as member:
                while chunk := member.read(64 * 1024):
                    parser.Parse(chunk, False)
                parser.Parse(b"", True)
    except (zipfile.BadZipFile, KeyError, expat.ExpatError) as exc:
        raise DocumentCorrupt("The Word document could not be opened") from exc
    if not seen_body:
        raise DocumentCorrupt("The Word document has no body")
    return output.getvalue()
