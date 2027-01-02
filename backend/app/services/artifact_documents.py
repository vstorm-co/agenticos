"""Markdown documents in Apps, including portable visual snapshots and DOCX conversion."""

import re
import zlib
from collections.abc import Sequence
from html import escape
from io import BytesIO
from typing import TYPE_CHECKING, Any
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
from app.services.office_archive import has_too_many_xml_elements, safe_unzip

if TYPE_CHECKING:
    from docx.document import Document as WordDocument
    from docx.text.paragraph import Paragraph

MAX_UPLOAD = 10 * 1024 * 1024
_MAX_BODY = 5 * 1024 * 1024
_MAX_CELLS = 5000
_MAX_IMPORT_CELLS = 100_000
_MAX_ELEMENTS = 500_000
"""How many XML elements all parts of an imported file may have: each is an object in memory."""
_MAX_TOKENS = 25000
_WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_WEB_LINK = re.compile(r"(?i)https?://|mailto:")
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


def _open_word(archive: BytesIO, body_xml: bytes) -> Any:
    """Open a Word document, or only its body where python-docx refuses the package.

    It refuses a template, a document with macros and one that names a picture it does
    not have. The body then stands in an empty document, without lists, notes or headers.
    """
    from docx import Document
    from docx.opc.constants import RELATIONSHIP_TYPE
    from docx.oxml import parse_xml
    from docx.oxml.ns import qn

    try:
        document: Any = Document(archive)
    except Exception:
        # python-docx has no common error for a package it cannot open.
        document = Document()
        relationships = document.part.rels
        for name in [
            name
            for name, found in relationships.items()
            if found.reltype != RELATIONSHIP_TYPE.STYLES
        ]:
            del relationships[name]
        body = parse_xml(body_xml).find(qn("w:body"))
        document.element.replace(document.element.body, body)
    return document


def import_docx(data: bytes) -> DocumentMarkdown:
    """Everything a Word document shows, as Markdown. Never embeds uploaded HTML."""
    # Imported where a document is read: every API worker loads this module (#2225).
    from app.services.office_word_markdown import MarkdownReader

    if len(data) > MAX_UPLOAD:
        raise _invalid()
    try:
        archive = safe_unzip(data)
        if has_too_many_xml_elements(archive, _MAX_ELEMENTS):
            raise _invalid()
        with ZipFile(archive) as parts, parts.open("word/document.xml") as source:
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
    if root.find(_WORD + "body") is None:
        raise _invalid()
    size = 0
    blocks: list[str] = []
    try:
        reader = MarkdownReader(
            _open_word(archive, body_xml),
            max_cells=_MAX_IMPORT_CELLS,
            max_table_cells=_MAX_CELLS,
            max_link_chars=settings.ARTIFACT_MAX_BYTES,
        )
        for block in filter(None, reader.lines()):
            blocks.append(block)
            size += len(block.encode()) + 2
            if size > settings.ARTIFACT_MAX_BYTES + 2:
                break
    except Exception:
        # python-docx and lxml have no common error for a part that is missing or wrong.
        raise _invalid() from None
    if not blocks or reader.capped or size > settings.ARTIFACT_MAX_BYTES + 2:
        raise _invalid()
    return DocumentMarkdown(content="\n\n".join(blocks))


class _WordWriter:
    """Writes the text and the lists of one exported document."""

    def __init__(self, document: WordDocument) -> None:
        self._document = document
        self._links: dict[str, str] = {}
        self._definitions: dict[str, int] = {}
        self._last_list: Any = None

    def start_list(self, style: str, start: int) -> int:
        """A list of its own that counts from `start`, as the page shows it.

        Every paragraph of a numbered style is otherwise an item of one list, which goes
        on counting through the whole document.
        """
        from docx.oxml.ns import qn
        from docx.oxml.numbering import CT_Num

        numbering = self._document.part.numbering_part.element
        if self._last_list is None:
            self._last_list = max(numbering.num_lst, key=lambda listed: listed.numId)
        if style not in self._definitions:
            named = self._document.styles[style].element.find(
                f"{qn('w:pPr')}/{qn('w:numPr')}/{qn('w:numId')}"
            )
            definition = numbering.num_having_numId(named.val).abstractNumId.val
            self._definitions[style] = definition
        # Numbered here: python-docx would go through all the others for each new list.
        number = CT_Num.new(self._last_list.numId + 1, self._definitions[style])
        number.add_lvlOverride(ilvl=0).add_startOverride(start)
        self._last_list.addnext(number)
        self._last_list = number
        return int(number.numId)

    def _link(self, paragraph: Paragraph, address: str) -> Any:
        """A link in `paragraph` for the runs of its text, which are put into it."""
        from docx.opc.constants import RELATIONSHIP_TYPE
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn

        if address not in self._links:
            # Named here: python-docx would go through all the others for each new link.
            name = self._links[address] = f"rIdLink{len(self._links) + 1}"
            self._document.part.rels.add_relationship(
                RELATIONSHIP_TYPE.HYPERLINK, address, name, is_external=True
            )
        link = OxmlElement("w:hyperlink")
        link.set(qn("r:id"), self._links[address])
        paragraph._p.append(link)
        return link

    def write(self, paragraph: Paragraph, tokens: Sequence[Token]) -> None:
        from docx.shared import RGBColor

        bold = italic = False
        link: Any = None
        for token in tokens:
            text = ""
            if token.type.startswith("strong_"):
                bold = token.nesting == 1
            elif token.type.startswith("em_"):
                italic = token.nesting == 1
            elif token.type == "link_open":
                address = str(token.attrGet("href") or "")
                link = self._link(paragraph, address) if _WEB_LINK.match(address) else None
            elif token.type == "link_close":
                link = None
            elif token.type in {"hardbreak", "softbreak"}:
                text = "\n" if token.type == "hardbreak" else " "
            else:
                # A character reference can name one that XML cannot hold.
                text = _INVALID_XML.sub("", token.content)
            if not text:
                continue
            run = paragraph.add_run(text)
            run.bold = bold
            run.italic = italic
            if token.type == "code_inline":
                run.font.name = "Courier New"
            if link is not None:
                run.font.underline = True
                run.font.color.rgb = RGBColor(0x05, 0x63, 0xC1)
                link.append(run._r)


def export_docx(content: str) -> bytes:
    """Create editable Word runs and cells. No script, external image or embedded file."""
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    if len(content.encode()) > settings.ARTIFACT_MAX_BYTES or _INVALID_XML.search(content):
        raise BadRequestError(message="This document cannot be exported to Word.", details={})
    tokens = MarkdownIt("commonmark", {"html": False}).enable("table").parse(content)
    if sum(1 + len(t.children or []) for t in tokens) > _MAX_TOKENS:
        raise BadRequestError(message="Too many elements for Word export.", details={})

    document = Document()
    writer = _WordWriter(document)
    # The style of each open list and, for a numbered one, which list it is.
    lists: list[tuple[str, int | None]] = []
    # Whether each open item still has its number to give to its first paragraph.
    numbers_due: list[bool] = []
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
            align = str(token.attrGet("style") or "").removeprefix("text-align:")
            if align in {"center", "right"}:
                paragraph.alignment = WD_ALIGN_PARAGRAPH[align.upper()]
        elif token.type == "heading_open":
            paragraph = document.add_heading(level=int(token.tag[1:]))
        elif token.type == "blockquote_open":
            quote = True
        elif token.type == "blockquote_close":
            quote = False
        elif token.type in {"bullet_list_open", "ordered_list_open"}:
            # Word has three styles for lists within lists.
            depth = f" {min(len(lists) + 1, 3)}" if lists else ""
            if token.type == "bullet_list_open":
                lists.append((f"List Bullet{depth}", None))
            else:
                style = f"List Number{depth}"
                first = token.attrGet("start")
                lists.append((style, writer.start_list(style, 1 if first is None else int(first))))
        elif token.type in {"bullet_list_close", "ordered_list_close"}:
            lists.pop()
        elif token.type == "list_item_open":
            numbers_due.append(True)
        elif token.type == "list_item_close":
            numbers_due.pop()
        elif token.type == "paragraph_open":
            if numbers_due and numbers_due[-1]:
                numbers_due[-1] = False
                style, number = lists[-1]
                paragraph = document.add_paragraph(style=style)
                if number is not None:
                    listed = paragraph._p.get_or_add_pPr().get_or_add_numPr()
                    listed.get_or_add_ilvl().val = 0
                    listed.get_or_add_numId().val = number
            elif lists:
                # More text of the same item, which has no number of its own.
                depth = f" {min(len(lists), 3)}" if len(lists) > 1 else ""
                paragraph = document.add_paragraph(style=f"List Continue{depth}")
            else:
                paragraph = document.add_paragraph(style="Quote" if quote else None)
        elif token.type == "inline" and paragraph is not None:
            writer.write(paragraph, token.children or [])
        elif token.type in {"fence", "code_block"}:
            visual = _visual(token)
            if file := _file_block(token):
                document.add_paragraph(_INVALID_XML.sub("", file.name), style="Caption")
            elif visual:
                document.add_paragraph(_INVALID_XML.sub("", visual.title), style="Caption")
            else:
                document.add_paragraph().add_run(
                    token.content.rstrip("\n")
                ).font.name = "Courier New"
    stream = BytesIO()
    document.save(stream)
    return stream.getvalue()
