"""Markdown documents in Apps, including portable visual snapshots and DOCX conversion."""

import re
import zlib
from collections.abc import Iterator, Sequence
from html import escape
from io import BytesIO
from itertools import groupby
from operator import itemgetter
from typing import TYPE_CHECKING
from xml.etree.ElementTree import Element, ParseError
from zipfile import BadZipFile, ZipFile

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException
from markdown_it import MarkdownIt
from markdown_it.renderer import RendererHTML
from markdown_it.token import Token
from markdown_it.utils import EnvType, OptionsDict
from pydantic import ValidationError

from app.core.config import settings
from app.core.exceptions import BadRequestError
from app.schemas.artifact_documents import DocumentMarkdown
from app.schemas.artifact_workspace import AppFileBlock
from app.schemas.visual import VisualPreview
from app.services.office_archive import safe_unzip

if TYPE_CHECKING:
    from docx.text.paragraph import Paragraph

MAX_UPLOAD = 10 * 1024 * 1024
_MAX_BODY = 5 * 1024 * 1024
_MAX_CELLS = 5000
_MAX_TOKENS = 25000
_WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_ESCAPE = re.compile(r"([\\`*_[\]{}<>()#+.!|>&~-])")
_INVALID_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")


def _file_block(token: Token) -> AppFileBlock | None:
    if token.info.strip() != "agenticos-file":
        return None
    try:
        return AppFileBlock.model_validate_json(token.content)
    except ValidationError:
        return None


def _visual(token: Token) -> VisualPreview | None:
    if token.info.strip() != "agenticos-visual":
        return None
    try:
        return VisualPreview.model_validate_json(token.content)
    except ValidationError:
        # Broken or unfinished fences remain readable and editable as ordinary code.
        return None


class DocumentRenderer(RendererHTML):
    """Render a snapshot only inside the page's isolated, script-only child frame."""

    def fence(self, tokens: Sequence[Token], idx: int, options: OptionsDict, env: EnvType) -> str:
        # visual uses the page-serving service itself, so import it only at render time.
        from app.services.visual import visual_document

        file = _file_block(tokens[idx])
        if file:
            return (
                f'<figure data-app-file="{file.src}" data-name="{escape(file.name)}" '
                f'data-mime="{escape(file.mime)}" data-size="{file.size}" '
                f'data-display="{file.display}" data-width="{file.width}">{escape(file.name)}</figure>\n'
            )
        visual = _visual(tokens[idx])
        if visual is None:
            return super().fence(tokens, idx, options, env)
        body = visual_document(visual.kind, visual.content, title=visual.title)
        return (
            '<iframe sandbox="allow-scripts" referrerpolicy="no-referrer" loading="lazy" '
            'style="width:100%;height:24rem;border:0;border-radius:12px" '
            f'title="{escape(visual.title)}" srcdoc="{escape(body)}"></iframe>\n'
        )


def _invalid() -> BadRequestError:
    return BadRequestError(message="This DOCX file is invalid or too complex.", details={})


def _runs(element: Element) -> Iterator[tuple[str, str]]:
    separators = {_WORD + "br": "\n", _WORD + "tab": " "}
    for run in element.iter(_WORD + "r"):
        text = "".join(
            (child.text or "") if child.tag == _WORD + "t" else separators.get(child.tag, "")
            for child in run
        )
        if not text:
            continue
        marker = ""
        for name, delimiter in (("i", "*"), ("b", "**")):
            flag = run.find(f"{_WORD}rPr/{_WORD}{name}")
            if flag is not None and flag.get(_WORD + "val") not in {"0", "false", "off"}:
                marker += delimiter
        yield marker, text


def _inline(marker: str, text: str) -> str:
    if not text.strip():
        return text
    # Keep whitespace outside the delimiters. Uploaded text must not become
    # a character reference or an executable Visual fence.
    result = marker + _ESCAPE.sub(r"\\\1", text.strip()) + marker
    return text[: len(text) - len(text.lstrip())] + result + text[len(text.rstrip()) :]


def _paragraph(element: Element) -> str:
    # Word can split a single word into runs. Adjacent Markdown delimiters
    # would leave literal asterisks in the middle of the word.
    groups = groupby(_runs(element), key=itemgetter(0))
    result = "".join(
        _inline(marker, "".join(text for _, text in group)) for marker, group in groups
    ).strip()
    if not result:
        return ""
    style = element.find(f"{_WORD}pPr/{_WORD}pStyle")
    name = style.get(_WORD + "val", "") if style is not None else ""
    if name == "Title":
        return "# " + result
    if match := re.fullmatch(r"Heading([1-6])", name):
        return "#" * int(match[1]) + " " + result
    if name.startswith("ListNumber"):
        return "1. " + result
    if name.startswith("ListBullet") or element.find(f"{_WORD}pPr/{_WORD}numPr") is not None:
        return "- " + result
    if name == "Quote":
        return "> " + result
    return result.replace("\n", "  \n")


def _table(element: Element) -> str:
    # Word's merge spans are untrusted numbers. Read physical cells without expansion.
    rows = []
    for row in element.findall(_WORD + "tr"):
        cells = [
            " ".join(_paragraph(p) for p in cell.findall(_WORD + "p")).replace("\n", " ")
            for cell in row.findall(_WORD + "tc")
        ]
        rows.append(cells)
    width = max((len(row) for row in rows), default=0)
    if not width or width * len(rows) > _MAX_CELLS:
        raise _invalid()
    rows.insert(1, ["---"] * width)
    return "\n".join("| " + " | ".join(row + [""] * (width - len(row))) + " |" for row in rows)


def import_docx(data: bytes) -> DocumentMarkdown:
    """Read only the body XML. Never follow relationships or embed uploaded HTML."""
    if len(data) > MAX_UPLOAD:
        raise _invalid()
    try:
        with ZipFile(safe_unzip(data)) as archive, archive.open("word/document.xml") as source:
            body_xml = source.read(_MAX_BODY + 1)
        if len(body_xml) > _MAX_BODY:
            raise _invalid()
        root: Element = ElementTree.fromstring(body_xml, forbid_dtd=True)
    except (
        BadZipFile,
        DefusedXmlException,
        KeyError,
        ParseError,
        RuntimeError,
        ValueError,
        zlib.error,
    ):
        raise _invalid() from None
    body = root.find(_WORD + "body")
    if body is None:
        raise _invalid()
    parts = []
    for child in body:
        if child.tag == _WORD + "p":
            parts.append(_paragraph(child))
        elif child.tag == _WORD + "tbl":
            parts.append(_table(child))
    content = "\n\n".join(filter(None, parts))
    if not content or len(content.encode()) > settings.ARTIFACT_MAX_BYTES:
        raise _invalid()
    return DocumentMarkdown(content=content)


def _write_text(paragraph: Paragraph, tokens: Sequence[Token]) -> None:
    bold = italic = False
    for token in tokens:
        if token.type.startswith("strong_"):
            bold = token.nesting == 1
        elif token.type.startswith("em_"):
            italic = token.nesting == 1
        elif token.type in {"hardbreak", "softbreak"}:
            paragraph.add_run("\n" if token.type == "hardbreak" else " ")
        elif token.type in {"text", "code_inline", "image"} and token.content:
            run = paragraph.add_run(token.content)
            run.bold = bold
            run.italic = italic
            if token.type == "code_inline":
                run.font.name = "Courier New"


def export_docx(content: str) -> bytes:
    """Create editable Word runs and cells. No script, external image or embedded file."""
    from docx import Document

    if len(content.encode()) > settings.ARTIFACT_MAX_BYTES or _INVALID_XML.search(content):
        raise BadRequestError(message="This document cannot be exported to Word.", details={})
    tokens = MarkdownIt("commonmark", {"html": False}).enable("table").parse(content)
    if sum(1 + len(t.children or []) for t in tokens) > _MAX_TOKENS:
        raise BadRequestError(message="Too many elements for Word export.", details={})

    document = Document()
    lists: list[str] = []
    paragraph = None
    quote = False
    cells: list[Paragraph] = []
    for idx, token in enumerate(tokens):
        if token.type == "table_open":
            headings = next(i for i in range(idx, len(tokens)) if tokens[i].type == "thead_close")
            end = next(i for i in range(headings, len(tokens)) if tokens[i].type == "table_close")
            columns = sum(t.type == "th_open" for t in tokens[idx:headings])
            rows = sum(t.type == "tr_open" for t in tokens[idx:end])
            if columns * rows > _MAX_CELLS:
                raise BadRequestError(message="Too many table cells for Word export.", details={})
            table = document.add_table(rows=rows, cols=columns)
            table.style = "Table Grid"
            cells = [cell.paragraphs[0] for row in table.rows for cell in row.cells][::-1]
        elif token.type in {"td_open", "th_open"}:
            paragraph = cells.pop()
        elif token.type == "heading_open":
            paragraph = document.add_heading(level=int(token.tag[1:]))
        elif token.type == "blockquote_open":
            quote = True
        elif token.type == "blockquote_close":
            quote = False
        elif token.type in {"bullet_list_open", "ordered_list_open"}:
            lists.append("List Bullet" if token.type == "bullet_list_open" else "List Number")
        elif token.type in {"bullet_list_close", "ordered_list_close"}:
            lists.pop()
        elif token.type == "paragraph_open":
            paragraph = document.add_paragraph(
                style=lists[-1] if lists else "Quote" if quote else None
            )
        elif token.type == "inline" and paragraph is not None:
            _write_text(paragraph, token.children or [])
        elif token.type in {"fence", "code_block"}:
            visual = _visual(token)
            if file := _file_block(token):
                document.add_paragraph(file.name, style="Caption")
            elif visual:
                document.add_paragraph(visual.title, style="Caption")
            else:
                document.add_paragraph().add_run(
                    token.content.rstrip("\n")
                ).font.name = "Courier New"
    stream = BytesIO()
    document.save(stream)
    return stream.getvalue()
