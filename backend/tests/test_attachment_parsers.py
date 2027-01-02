"""The eight new chat attachment formats, each producing useful text or a clean None.

The office/OpenDocument fixtures are generated in-process by the same libraries that
read them (a fake proves nothing); the legacy `.xls` is a committed fixture, since
`xlrd` only reads; the Outlook `.msg` reader is driven through a fake OLE object,
since no Python library writes the OLE compound format. A malformed input is a caught
`None` throughout — the upload has already succeeded, so raising would lose the file
rather than the parse (#1591).
"""

import io
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from app.services import file_upload as fu
from app.services import office_archive, office_word
from app.services.file_upload import FileUploadService

if TYPE_CHECKING:
    from docx.document import Document as WordDocument
    from docx.table import Table, _Cell
    from odf.element import Element

pytestmark = pytest.mark.anyio

FIXTURES = Path(__file__).parent / "fixtures"

LIMIT = 1_000_000
"""The parse budget the readers are handed, the default `CHAT_PARSED_TEXT_MAX_CHARS`."""


def _odt(paragraphs: list[str]) -> bytes:
    from odf.opendocument import OpenDocumentText
    from odf.text import P

    document = OpenDocumentText()
    for text in paragraphs:
        document.text.addElement(P(text=text))
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _ods(sheet: str, rows: list[list[str]]) -> bytes:
    from odf.opendocument import OpenDocumentSpreadsheet
    from odf.table import Table, TableCell, TableRow
    from odf.text import P

    document = OpenDocumentSpreadsheet()
    table = Table(name=sheet)
    for row in rows:
        table_row = TableRow()
        for value in row:
            cell = TableCell()
            cell.addElement(P(text=value))
            table_row.addElement(cell)
        table.addElement(table_row)
    document.spreadsheet.addElement(table)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _odp(text: str) -> bytes:
    from odf.draw import Frame, Page, TextBox
    from odf.opendocument import OpenDocumentPresentation
    from odf.style import MasterPage, PageLayout
    from odf.text import P

    document = OpenDocumentPresentation()
    layout = PageLayout(name="pl1")
    document.automaticstyles.addElement(layout)
    document.masterstyles.addElement(MasterPage(name="m1", pagelayoutname="pl1"))
    page = Page(masterpagename="m1")
    frame = Frame()
    box = TextBox()
    box.addElement(P(text=text))
    frame.addElement(box)
    page.addElement(frame)
    document.presentation.addElement(page)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _pptx() -> bytes:
    from pptx import Presentation
    from pptx.util import Inches

    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[5])
    slide.shapes.title.text = "Quarterly"
    table = slide.shapes.add_table(2, 2, Inches(1), Inches(3), Inches(4), Inches(1)).table
    table.cell(0, 0).text = "item"
    table.cell(0, 1).text = "cost"
    slide.notes_slide.notes_text_frame.text = "Speaker note"
    buffer = io.BytesIO()
    presentation.save(buffer)
    return buffer.getvalue()


class TestOpenDocument:
    def test_an_odt_yields_its_paragraphs(self):
        text = FileUploadService._parse_odt_content(_odt(["Hello world", "Second para"]), LIMIT)

        assert text == "Hello world\nSecond para"

    def test_an_ods_yields_tab_separated_sheets(self):
        text = FileUploadService._parse_ods_content(
            _ods("Prices", [["item", "cost"], ["kawa", "1,5"]]), LIMIT
        )

        assert text == "Sheet: Prices\nitem\tcost\nkawa\t1,5"

    def test_an_odp_yields_its_slide_text(self):
        assert (
            FileUploadService._parse_odp_content(_odp("Slide text here"), LIMIT)
            == "Slide text here"
        )

    @pytest.mark.parametrize(
        "parser",
        [
            FileUploadService._parse_odt_content,
            FileUploadService._parse_ods_content,
            FileUploadService._parse_odp_content,
        ],
    )
    def test_malformed_opendocument_is_none(self, parser):
        assert parser(b"not an opendocument file at all", LIMIT) is None


class TestPresentation:
    def test_a_pptx_yields_shape_text_table_cells_and_notes(self):
        text = FileUploadService._parse_pptx_content(_pptx(), LIMIT)

        assert text is not None
        assert "Quarterly" in text  # shape text
        assert "item\tcost" in text  # table cells
        assert "Notes: Speaker note" in text  # slide notes

    def test_malformed_pptx_is_none(self):
        assert FileUploadService._parse_pptx_content(b"still not a zip", LIMIT) is None


class TestLegacyXls:
    def test_a_committed_xls_reads_like_a_workbook(self):
        data = (FIXTURES / "legacy.xls").read_bytes()

        text = FileUploadService._parse_xls_content(data, LIMIT)

        assert text is not None
        assert "Sheet: Cover" in text
        assert "item\tcount\tprice\twhen" in text
        assert "kawa\t42\t1.5\t2024-03-01" in text  # int, float and ISO date

    def test_something_that_is_not_a_workbook_is_none(self):
        assert FileUploadService._parse_xls_content(b"not a workbook", LIMIT) is None


class _Stream:
    def __init__(self, data: bytes) -> None:
        self._data = data

    def read(self) -> bytes:
        return self._data


class _Ole:
    def __init__(self, streams: dict[str, bytes], dirs: list[list[str]]) -> None:
        self._streams = streams
        self._dirs = dirs
        self.closed = False

    def exists(self, name: str) -> bool:
        return name in self._streams

    def openstream(self, name: str) -> _Stream:
        return _Stream(self._streams[name])

    def listdir(self) -> list[list[str]]:
        return self._dirs

    def close(self) -> None:
        self.closed = True


def _u16(text: str) -> bytes:
    return text.encode("utf-16-le")


def _recipient_type(value: int) -> bytes:
    """A `__properties_version1.0` stream carrying `PidTagRecipientType`.

    Eight bytes of header, then one sixteen-byte entry: the property tag
    (0x0C150003, little-endian), four reserved bytes, then the value.
    """
    return (
        b"\x00" * 8 + b"\x03\x00\x15\x0c" + b"\x00" * 4 + value.to_bytes(4, "little") + b"\x00" * 4
    )


class TestOutlookMsg:
    def test_headers_body_recipients_and_attachment_names(self):
        ole = _Ole(
            {
                "__substg1.0_0037001F": _u16("Quarterly numbers"),
                "__substg1.0_0C1A001F": _u16("Alice"),
                "__substg1.0_1000001F": _u16("The body text."),
                "__recip_version1.0_#00000000/__substg1.0_3001001F": _u16("Bob"),
                "__recip_version1.0_#00000000/__substg1.0_39FE001F": _u16("bob@example.com"),
                "__attach_version1.0_#00000000/__substg1.0_3707001F": _u16("invoice.pdf"),
            },
            [
                ["__substg1.0_0037001F"],
                ["__recip_version1.0_#00000000", "__substg1.0_3001001F"],
                ["__attach_version1.0_#00000000", "__substg1.0_3707001F"],
            ],
        )

        text = fu._msg_text(ole)

        assert text is not None
        assert "From: Alice" in text
        assert "To: Bob <bob@example.com>" in text
        assert "Subject: Quarterly numbers" in text
        assert "The body text." in text
        assert "Attachments: invoice.pdf" in text

    def test_a_copied_recipient_is_not_reported_as_addressed(self):
        """MAPI files every recipient in one kind of storage and tells them apart
        by `PidTagRecipientType` alone, so reading the storages without it said
        everyone had been written to directly - a false answer to the question a
        person attaches an email to ask (#1591 review)."""
        ole = _Ole(
            {
                "__substg1.0_0C1A001F": _u16("Alice"),
                "__recip_version1.0_#00000000/__substg1.0_39FE001F": _u16("bob@example.com"),
                "__recip_version1.0_#00000000/__properties_version1.0": _recipient_type(1),
                "__recip_version1.0_#00000001/__substg1.0_39FE001F": _u16("carol@example.com"),
                "__recip_version1.0_#00000001/__properties_version1.0": _recipient_type(2),
                "__recip_version1.0_#00000002/__substg1.0_39FE001F": _u16("dan@example.com"),
                "__recip_version1.0_#00000002/__properties_version1.0": _recipient_type(3),
            },
            [
                ["__recip_version1.0_#00000000", "__substg1.0_39FE001F"],
                ["__recip_version1.0_#00000001", "__substg1.0_39FE001F"],
                ["__recip_version1.0_#00000002", "__substg1.0_39FE001F"],
            ],
        )

        text = fu._msg_text(ole)

        assert text is not None
        assert "To: bob@example.com" in text
        assert "Cc: carol@example.com" in text
        assert "Bcc: dan@example.com" in text

    def test_a_recipient_with_no_type_is_still_a_recipient(self):
        """Dropping them would be the worse error, and `To` is what the file said
        before the property was read at all."""
        ole = _Ole(
            {"__recip_version1.0_#00000000/__substg1.0_39FE001F": _u16("bob@example.com")},
            [["__recip_version1.0_#00000000", "__substg1.0_39FE001F"]],
        )

        text = fu._msg_text(ole)

        assert text is not None
        assert "To: bob@example.com" in text
        assert "Cc:" not in text

    def test_the_html_body_is_the_fallback_stripped_of_tags(self):
        ole = _Ole({"__substg1.0_10130102": b"<html><body>Hello <b>bold</b></body></html>"}, [])

        assert fu._msg_text(ole) == "Hello bold"

    def test_mapi_nul_terminators_are_stripped(self):
        """`PtypString` streams are NUL-terminated and `str.strip()` leaves `\\x00`,
        which PostgreSQL's `Text` column rejects — failing the upload after the bytes
        were stored. Every string property drops it (#1591)."""
        ole = _Ole(
            {
                "__substg1.0_0037001F": _u16("Subject\x00"),
                "__substg1.0_1000001F": _u16("Body\x00text\x00"),
                "__recip_version1.0_#00000000/__substg1.0_3001001F": _u16("Bob\x00"),
                "__recip_version1.0_#00000000/__substg1.0_39FE001F": _u16("bob@x.com\x00"),
                "__attach_version1.0_#00000000/__substg1.0_3707001F": _u16("a.pdf\x00"),
            },
            [
                ["__substg1.0_0037001F"],
                ["__recip_version1.0_#00000000", "__substg1.0_3001001F"],
                ["__attach_version1.0_#00000000", "__substg1.0_3707001F"],
            ],
        )

        text = fu._msg_text(ole)

        assert text is not None
        assert "\x00" not in text
        assert "Subject: Subject" in text
        assert "Bodytext" in text
        assert "To: Bob <bob@x.com>" in text
        assert "Attachments: a.pdf" in text

    def test_the_html_body_nul_is_stripped(self):
        ole = _Ole({"__substg1.0_10130102": b"<p>Hi\x00 there</p>"}, [])

        result = fu._msg_text(ole)

        assert result is not None
        assert "\x00" not in result
        assert result == "Hi there"

    def test_an_ansi_property_is_read_and_stripped(self):
        ole = _Ole(
            {"__substg1.0_0037001E": "Legacy\x00".encode("cp1252")},
            [["__substg1.0_0037001E"]],
        )

        assert fu._msg_text(ole) == "Subject: Legacy"

    def test_a_non_ole_file_is_none(self):
        assert FileUploadService._parse_msg_content(b"just some plain text") is None

    def test_the_ole_stream_is_read_and_closed(self, monkeypatch):
        ole = _Ole({"__substg1.0_0037001F": _u16("Hi")}, [["__substg1.0_0037001F"]])
        import olefile

        monkeypatch.setattr(olefile, "isOleFile", lambda _stream: True)
        monkeypatch.setattr(olefile, "OleFileIO", lambda _stream: ole)

        text = FileUploadService._parse_msg_content(b"\xd0\xcf\x11\xe0anything")

        assert text is not None
        assert "Subject: Hi" in text
        assert ole.closed is True


class TestDocViaLibreOffice:
    async def test_a_doc_is_extracted_through_the_managed_converter(self, monkeypatch):
        from unittest.mock import AsyncMock

        convert = AsyncMock(return_value="Dear all, the contract is agreed.")
        monkeypatch.setattr(fu, "libreoffice_convert", convert)

        text = await FileUploadService(db=None)._parse_doc_content(b"\xd0\xcf\x11\xe0doc")

        assert text == "Dear all, the contract is agreed."
        assert convert.await_args.kwargs["suffix"] == ".doc"

    async def test_an_absent_converter_degrades_to_none(self, monkeypatch):
        from unittest.mock import AsyncMock

        monkeypatch.setattr(fu, "libreoffice_convert", AsyncMock(return_value=None))

        assert await FileUploadService(db=None)._parse_doc_content(b"doc") is None

    async def test_a_converter_error_is_caught(self, monkeypatch):
        from unittest.mock import AsyncMock

        monkeypatch.setattr(fu, "libreoffice_convert", AsyncMock(side_effect=RuntimeError("boom")))

        assert await FileUploadService(db=None)._parse_doc_content(b"doc") is None


class TestTheTextBudget:
    def test_extracted_text_is_capped_with_a_marker(self):
        capped = fu.cap_text("A" * 100, 10)

        assert capped is not None
        assert capped.startswith("A" * 10)
        assert "[truncated 10 of 100 chars]" in capped

    def test_text_within_the_cap_is_untouched(self):
        assert fu.cap_text("short", 10) == "short"
        assert fu.cap_text(None, 10) is None


class TestXmlDecoding:
    def test_a_utf16_xml_document_decodes(self):
        document = '<?xml version="1.0" encoding="UTF-16"?><root>café</root>'
        data = b"\xff\xfe" + document.encode("utf-16-le")

        text = FileUploadService._parse_text_content(data)

        assert text is not None
        assert "café" in text

    def test_a_declared_encoding_without_a_bom_is_honoured(self):
        data = "<?xml version='1.0' encoding='latin-1'?><r>é</r>".encode("latin-1")

        text = FileUploadService._parse_text_content(data)

        assert text is not None and "é" in text

    def test_a_declaration_with_spaces_around_the_equals_is_honoured(self):
        # The XML `Eq` production allows whitespace: `encoding = "..."` is legal and
        # must not drop the parse to `None` (#1591 second-pass).
        data = "<?xml version='1.0' encoding = \"windows-1250\"?><r>ł</r>".encode("cp1250")

        text = FileUploadService._parse_text_content(data)

        assert text is not None and "ł" in text

    def test_undecodable_bytes_are_none(self):
        assert FileUploadService._parse_text_content(b"\xff\xfe\xff\xfe\x00") is None


class TestZipBackedFormatsRunThroughTheGuard:
    """DOCX and XLSX are ZIP+XML like ODF/PPTX, so they must pass through
    `safe_unzip` before their parser opens them; otherwise a decompression bomb
    reaches `python-docx`/`openpyxl` unbounded (#1591, §7 finding 1)."""

    def _docx(self, text: str) -> bytes:
        from docx import Document

        document = Document()
        document.add_paragraph(text)
        buffer = io.BytesIO()
        document.save(buffer)
        return buffer.getvalue()

    def _xlsx(self, value: str) -> bytes:
        from openpyxl import Workbook

        workbook = Workbook()
        workbook.active["A1"] = value
        buffer = io.BytesIO()
        workbook.save(buffer)
        return buffer.getvalue()

    def test_a_valid_docx_still_parses(self):
        assert (
            FileUploadService._parse_docx_content(self._docx("Hello world"), LIMIT) == "Hello world"
        )

    def test_a_valid_xlsx_still_parses(self):
        text = FileUploadService._parse_spreadsheet_content(self._xlsx("hi"), LIMIT)
        assert text is not None and "hi" in text

    def test_a_docx_tripping_the_member_cap_is_refused(self, monkeypatch):
        from app.core import config as config_module

        docx = self._docx("Hello world")
        monkeypatch.setattr(config_module.settings, "CHAT_ARCHIVE_MEMBER_MAX_BYTES", 1)

        assert FileUploadService._parse_docx_content(docx, LIMIT) is None

    def test_an_xlsx_tripping_the_member_cap_is_refused(self, monkeypatch):
        from app.core import config as config_module

        xlsx = self._xlsx("hi")
        monkeypatch.setattr(config_module.settings, "CHAT_ARCHIVE_MEMBER_MAX_BYTES", 1)

        assert FileUploadService._parse_spreadsheet_content(xlsx, LIMIT) is None


class TestDocxTables:
    """A Word table is read where it stands among the paragraphs. Only the paragraphs
    used to be read, so a document's tables were gone without a word about it."""

    def _document(self) -> WordDocument:
        from docx import Document

        return Document()

    def _bytes(self, document: WordDocument) -> bytes:
        buffer = io.BytesIO()
        document.save(buffer)
        return buffer.getvalue()

    def _text(self, document: WordDocument, limit: int = LIMIT) -> str | None:
        text = FileUploadService._parse_docx_content(self._bytes(document), limit)
        assert not isinstance(text, fu._ReadText)
        return text

    def _table(self, parent: WordDocument | _Cell, rows: list[list[str]]) -> Table:
        table = parent.add_table(len(rows), len(rows[0]))
        for row, values in zip(table.rows, rows, strict=True):
            for cell, value in zip(row.cells, values, strict=True):
                cell.text = value
        return table

    def test_tables_stand_in_document_order_as_markdown(self):
        document = self._document()
        document.add_paragraph("Before")
        self._table(document, [["Item", "Price"], ["Pipe", "1,5"]])
        document.add_paragraph("Between")
        self._table(document, [["A"], ["b"]])
        self._table(document, [["C"], ["d"]])
        document.add_paragraph("After")
        document.add_paragraph("  ")
        document.add_paragraph("End")

        assert self._text(document) == (
            "Before\n\n| Item | Price |\n|---|---|\n| Pipe | 1,5 |\n\nBetween\n\n"
            "| A |\n|---|\n| b |\n\n| C |\n|---|\n| d |\n\nAfter\nEnd"
        )

    def test_a_document_of_only_a_table_is_read(self):
        document = self._document()
        self._table(document, [["Item"], ["Pipe"]])

        assert self._text(document) == "| Item |\n|---|\n| Pipe |"

    def test_a_merged_cell_is_written_once_and_keeps_the_columns(self):
        document = self._document()
        table = self._table(
            document, [["Offer", "", ""], ["Steel", "S235", "10"], ["", "S355", "20"]]
        )
        table.cell(0, 0).merge(table.cell(0, 2))
        table.cell(1, 0).merge(table.cell(2, 0))

        assert self._text(document) == (
            "| Offer |  |  |\n|---|---|---|\n| Steel | S235 | 10 |\n|  | S355 | 20 |"
        )

    def test_text_left_under_a_merged_cell_is_not_read(self):
        """Word shows only the first cell of a downward merge, whatever the rest hold."""
        document = self._document()
        table = self._table(document, [["Steel", "10"], ["", "20"]])
        table.cell(0, 0).merge(table.cell(1, 0))
        table.rows[1]._tr.tc_lst[0].p_lst[0].add_r().text = "hidden"

        assert self._text(document) == "| Steel | 10 |\n|---|---|\n|  | 20 |"

    def test_columns_a_row_skips_are_left_empty(self):
        from docx.oxml import parse_xml
        from docx.oxml.ns import nsdecls

        document = self._document()
        table = self._table(document, [["A", "B", "C"], ["", "mid", ""]])
        row = table.rows[1]._tr
        row.remove(row.tc_lst[2])
        row.remove(row.tc_lst[0])
        row.insert(
            0,
            parse_xml(
                f'<w:trPr {nsdecls("w")}><w:gridBefore w:val="1"/><w:gridAfter w:val="1"/></w:trPr>'
            ),
        )

        assert self._text(document) == "| A | B | C |\n|---|---|---|\n|  | mid |  |"

    def test_a_nested_table_is_written_inside_its_cell(self):
        document = self._document()
        table = self._table(document, [["Item", "Sizes"], ["Pipe", "Stock:"]])
        self._table(table.cell(1, 1), [["DN50", "4"], ["DN80", ""]])

        assert self._text(document) == (
            "| Item | Sizes |\n|---|---|\n| Pipe | Stock: DN50 / 4; DN80 |"
        )

    def test_a_blank_cell_of_a_nested_table_keeps_its_place(self):
        document = self._document()
        table = self._table(document, [["Items"], [""]])
        nested = self._table(
            table.cell(1, 0),
            [["Item", "Discount", "Price"], ["Beam", "", "980"], ["", "", ""], ["Total", "", "99"]],
        )
        nested.cell(3, 0).merge(nested.cell(3, 1))

        assert self._text(document) == (
            "| Items |\n|---|\n| Item / Discount / Price; Beam /  / 980; Total /  / 99 |"
        )

    def test_a_table_without_text_leaves_nothing_behind(self):
        document = self._document()
        document.add_paragraph("Before")
        self._table(document, [["", ""], ["", ""]])
        document.add_paragraph("After")

        assert self._text(document) == "Before\nAfter"

    def test_an_empty_row_is_dropped(self):
        document = self._document()
        self._table(document, [["", ""], ["Item", "Price"], ["", ""], ["Pipe", "2"]])

        assert self._text(document) == "| Item | Price |\n|---|---|\n| Pipe | 2 |"

    def test_a_cell_stays_on_its_row(self):
        document = self._document()
        self._table(document, [["A|B"], ["one\ntwo"]])

        assert self._text(document) == "| A\\|B |\n|---|\n| one two |"

    def test_a_claimed_span_does_not_decide_how_much_is_written(self):
        document = self._document()
        table = self._table(document, [["wide"]])
        table.cell(0, 0)._tc.grid_span = 50_000_000

        text = self._text(document)

        assert text is not None
        assert text.splitlines()[0].count("|") == office_word._MAX_COLUMNS + 1

    def test_a_row_of_wide_cells_is_padded_once_not_per_cell(self):
        document = self._document()
        table = self._table(document, [["x"] * 40])
        for cell in table.rows[0].cells:
            cell._tc.grid_span = office_word._MAX_COLUMNS

        text = self._text(document)

        assert text is not None
        assert text.splitlines()[0].count("|") <= office_word._MAX_COLUMNS + 40
        assert text.count("x") == 40

    @pytest.mark.parametrize("level", ["run", "paragraph", "cell", "row", "table"])
    def test_what_a_content_control_holds_stays_in_its_place(self, level: str):
        from docx.oxml import parse_xml
        from docx.oxml.ns import nsdecls

        document = self._document()
        table = self._table(document, [["Item", "Qty", "Price"], ["Pipe", "4", "99"]])
        cell = table.cell(1, 1)
        wrapped = {
            "run": cell.paragraphs[0].runs[0]._r,
            "paragraph": cell.paragraphs[0]._p,
            "cell": cell._tc,
            "row": table.rows[1]._tr,
            "table": table._tbl,
        }[level]
        for _ in range(2):
            control = parse_xml(f"<w:sdt {nsdecls('w')}><w:sdtPr/><w:sdtContent/></w:sdt>")
            wrapped.addprevious(control)
            control[1].append(wrapped)
            wrapped = control

        assert self._text(document) == "| Item | Qty | Price |\n|---|---|---|\n| Pipe | 4 | 99 |"

    def test_a_content_control_keeps_the_order_of_what_it_holds(self):
        from docx.oxml import parse_xml
        from docx.oxml.ns import nsdecls

        document = self._document()
        paragraphs = [document.add_paragraph(text)._p for text in ("one", "two")]
        control = parse_xml(f"<w:sdt {nsdecls('w')}><w:sdtContent/></w:sdt>")
        paragraphs[0].addprevious(control)
        control[0].extend(paragraphs)

        assert self._text(document) == "one\ntwo"

    @pytest.mark.parametrize("side", ["gridBefore", "gridAfter"])
    def test_claimed_skipped_columns_do_not_decide_how_much_is_written(self, side: str):
        from docx.oxml import parse_xml
        from docx.oxml.ns import nsdecls

        document = self._document()
        row = self._table(document, [["x"]]).rows[0]._tr
        row.insert(0, parse_xml(f'<w:trPr {nsdecls("w")}><w:{side} w:val="100000"/></w:trPr>'))

        text = self._text(document)

        assert text is not None
        assert text.splitlines()[0].count("|") <= office_word._MAX_COLUMNS + 2

    @pytest.mark.parametrize("value", [None, "", "2.0", "-1", "many"])
    def test_a_malformed_span_costs_no_text(self, value: str | None):
        from docx.oxml import parse_xml
        from docx.oxml.ns import nsdecls

        document = self._document()
        document.add_paragraph("Before")
        table = self._table(document, [["A", "B"], ["1", "2"]])
        val = "" if value is None else f' w:val="{value}"'
        table.cell(0, 0)._tc.get_or_add_tcPr().append(
            parse_xml(f"<w:gridSpan {nsdecls('w')}{val}/>")
        )
        table.rows[1]._tr.insert(
            0, parse_xml(f"<w:trPr {nsdecls('w')}><w:gridBefore{val}/></w:trPr>")
        )

        assert self._text(document) == "Before\n\n| A | B |\n|---|---|\n| 1 | 2 |"

    @pytest.mark.security
    @pytest.mark.parametrize("nested", [False, True])
    async def test_blank_and_nested_cells_spend_the_cell_budget(
        self, monkeypatch: pytest.MonkeyPatch, nested: bool
    ):
        """Neither brings the character budget closer, so a cell count bounds them."""
        monkeypatch.setattr(fu, "_DOCX_MAX_CELLS", 20)
        document = self._document()
        document.add_paragraph("Before")
        parent = self._table(document, [[""]]).cell(0, 0) if nested else document
        self._table(parent, [[""]] * 50)
        self._table(document, [["never read"]])
        reads = _count_docx_paragraphs(monkeypatch)

        text = await fu.DocumentText().parse_content(self._bytes(document), "docx")

        assert text == "Before\n\n" + fu.DOCX_CELLS_CUT_MARKER.format(cells=20)
        assert len(reads) < 30

    @pytest.mark.security
    @pytest.mark.parametrize("nested", [False, True])
    async def test_tables_without_rows_spend_the_cell_budget(
        self, monkeypatch: pytest.MonkeyPatch, nested: bool
    ):
        monkeypatch.setattr(fu, "_DOCX_MAX_CELLS", 20)
        document = self._document()
        document.add_paragraph("Before")
        parent = self._table(document, [[""]]).cell(0, 0) if nested else document
        for _ in range(30):
            parent.add_table(0, 1)
        document.add_paragraph("never read")

        text = await fu.DocumentText().parse_content(self._bytes(document), "docx")

        assert text == "Before\n\n" + fu.DOCX_CELLS_CUT_MARKER.format(cells=20)

    @pytest.mark.security
    async def test_nothing_after_a_nested_table_that_spent_the_budget_is_read(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        monkeypatch.setattr(fu, "_DOCX_MAX_CELLS", 4)
        document = self._document()
        table = self._table(document, [["kept", "later cell"], ["later row", ""]])
        self._table(table.cell(0, 0), [[""]] * 3)
        table.cell(0, 0).add_paragraph("later paragraph")

        text = await fu.DocumentText().parse_content(self._bytes(document), "docx")

        assert text == "| kept |\n|---|\n\n" + fu.DOCX_CELLS_CUT_MARKER.format(cells=4)

    async def test_text_past_the_limit_is_not_blamed_on_the_cell_cap(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        monkeypatch.setattr(fu, "_DOCX_MAX_CELLS", 3)
        document = self._document()
        table = self._table(document, [["aaaaaaaaaaaa"]])
        self._table(table.cell(0, 0), [["b"]] * 9)

        text = await fu.DocumentText().parse_content(self._bytes(document), "docx", max_chars=5)

        assert text == "| aaa" + fu.PARSE_CUT_MARKER.format(max_chars=5)

    def test_a_long_table_stops_at_the_limit(self, monkeypatch: pytest.MonkeyPatch):
        document = self._document()
        self._table(document, [[f"row {n:03d}"] for n in range(200)])
        reads = _count_docx_paragraphs(monkeypatch)

        text = self._text(document, 60)

        assert text is not None and len(text) > 60
        assert "row 000" in text and "row 199" not in text
        assert 0 < len(reads) < 20


class TestOdsRepetitionIsBounded:
    """A tiny ODS can declare a colossal `number-columns-repeated`; the parser must
    not allocate `[text] * repeat` unbounded (#1591, §7 finding 3)."""

    def _ods_repeated(self, repeat: int, *, value: str = "x") -> bytes:
        from odf.opendocument import OpenDocumentSpreadsheet
        from odf.table import Table, TableCell, TableRow
        from odf.text import P

        document = OpenDocumentSpreadsheet()
        table = Table(name="S")
        row = TableRow()
        cell = TableCell(numbercolumnsrepeated=str(repeat))
        cell.addElement(P(text=value))
        row.addElement(cell)
        table.addElement(row)
        document.spreadsheet.addElement(table)
        buffer = io.BytesIO()
        document.save(buffer)
        return buffer.getvalue()

    def test_a_billion_column_repeat_does_not_allocate_a_billion_cells(self):
        # Returns bounded text rather than exhausting memory; the cap is far below a
        # billion, so the extraction is capped, not the process.
        text = FileUploadService._parse_ods_content(self._ods_repeated(1_000_000_000), LIMIT)

        assert text is not None
        # ~1M cells of "x" joined by tabs, not a billion: bounded by the cell budget
        # (the "Sheet: S" header and the absent trailing tab account for the slack).
        assert len(text) <= fu._ODS_MAX_CELLS * 2 + 100

    def test_a_large_cell_value_repeated_is_bounded_by_output_size_not_cell_count(self):
        """The cell budget bounds the *list* of references, but `"\\t".join(cells)`
        materialises the value once per reference: a large value with a huge repeat is
        a multi-gigabyte string the cell budget alone does not stop. The character
        budget bounds the join (#1591, §7 finding 3)."""
        # A 10 KB value with a million repeats would be ~10 GB under the cell budget
        # alone; the character budget caps the built string near the parsed-text cap.
        text = FileUploadService._parse_ods_content(
            self._ods_repeated(1_000_000, value="v" * 10_000), 100_000
        )

        assert text is not None
        assert len(text) <= 100_000 + 10_000 + 100


class TestArchiveBombGuards:
    def _zip(self, members: dict[str, bytes]) -> bytes:
        import zipfile

        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, payload in members.items():
                archive.writestr(name, payload)
        return buffer.getvalue()

    def test_a_valid_archive_returns_a_stream(self):
        stream = fu.safe_unzip(self._zip({"a.xml": b"<x/>"}))

        assert stream.read()  # a usable, non-empty stream over the bytes

    def test_too_many_members_is_refused(self, monkeypatch):
        from app.core import config as config_module

        monkeypatch.setattr(config_module.settings, "CHAT_ARCHIVE_MAX_MEMBERS", 1)

        with pytest.raises(ValueError, match="too many members"):
            fu.safe_unzip(self._zip({"a": b"1", "b": b"2"}))

    def test_a_forged_member_count_does_not_hide_the_real_one(self, monkeypatch):
        from app.core import config as config_module

        monkeypatch.setattr(config_module.settings, "CHAT_ARCHIVE_MAX_MEMBERS", 2)
        forged = bytearray(self._zip({"a": b"1", "b": b"2", "c": b"3"}))
        end = forged.rfind(b"PK\x05\x06")
        forged[end + 10 : end + 12] = (1).to_bytes(2, "little")

        with pytest.raises(ValueError, match="too many members"):
            fu.safe_unzip(bytes(forged))

    def test_a_zip_declaring_countless_members_is_refused_before_it_is_opened(self, monkeypatch):
        from app.core import config as config_module

        monkeypatch.setattr(config_module.settings, "CHAT_ARCHIVE_MAX_MEMBERS", 2)
        data = self._zip({str(number): b"" for number in range(10)})
        monkeypatch.setattr(office_archive.zipfile, "ZipFile", lambda *_: pytest.fail("listed"))

        with pytest.raises(ValueError, match="too many members"):
            fu.safe_unzip(data)

    def test_a_marker_inside_the_end_record_does_not_hide_it(self, monkeypatch):
        """Signature bytes in the record's own count fields must not be taken for
        the record: `zipfile` reads the last 22 bytes first, and so does the guard."""
        from app.core import config as config_module

        monkeypatch.setattr(config_module.settings, "CHAT_ARCHIVE_MAX_MEMBERS", 50)
        data = bytearray(self._zip({str(number): b"" for number in range(200)}))
        end = data.rfind(b"PK\x05\x06")
        data[end + 8 : end + 12] = b"PK\x05\x06"

        assert fu.zip_has_too_many_members(bytes(data)) is True

    def test_a_record_cut_short_is_refused_and_no_record_is_left_to_zipfile(self):
        data = self._zip({"a": b"1"})
        end = data.rfind(b"PK\x05\x06")
        comment = b"x" * 5 + b"PK\x05\x06" + b"y" * 4

        assert fu.zip_has_too_many_members(data[: end + 21] + comment[:0]) is True
        assert fu.zip_has_too_many_members(b"no end record") is False
        assert fu.zip_has_too_many_members(b"") is False

    def test_a_zip64_archive_is_judged_by_its_zip64_record(self, monkeypatch):
        import zipfile

        from app.core import config as config_module

        monkeypatch.setattr(zipfile, "ZIP_FILECOUNT_LIMIT", 1)
        data = bytearray(self._zip({"a": b"1", "b": b"2", "c": b"3"}))
        monkeypatch.undo()
        # What a writer with more than 65535 members leaves in the 16-bit field.
        end = data.rfind(b"PK\x05\x06")
        data[end + 10 : end + 12] = b"\xff\xff"
        data = bytes(data)
        monkeypatch.setattr(config_module.settings, "CHAT_ARCHIVE_MAX_MEMBERS", 100)
        assert fu.zip_has_too_many_members(data) is False
        monkeypatch.setattr(config_module.settings, "CHAT_ARCHIVE_MAX_MEMBERS", 2)
        assert fu.zip_has_too_many_members(data) is True

    def test_a_zip64_marker_nothing_backs_up_is_refused(self):
        data = bytearray(self._zip({"a": b"1"}))
        end = data.rfind(b"PK\x05\x06")
        data[end + 10 : end + 12] = b"\xff\xff"

        assert fu.zip_has_too_many_members(bytes(data)) is True

    def test_a_zip64_locator_pointing_nowhere_is_refused(self, monkeypatch):
        import zipfile

        monkeypatch.setattr(zipfile, "ZIP_FILECOUNT_LIMIT", 1)
        data = bytearray(self._zip({"a": b"1", "b": b"2"}))
        monkeypatch.undo()
        end = data.rfind(b"PK\x05\x06")
        data[end + 10 : end + 12] = b"\xff\xff"
        data[end - 12 : end - 4] = (len(data) * 2).to_bytes(8, "little")

        assert fu.zip_has_too_many_members(bytes(data)) is True

    def test_a_member_over_the_cap_is_refused_by_its_real_size(self, monkeypatch):
        """The bound is measured by reading the member, not by trusting the
        forgeable central-directory size."""
        from app.core import config as config_module

        monkeypatch.setattr(config_module.settings, "CHAT_ARCHIVE_MEMBER_MAX_BYTES", 1000)

        with pytest.raises(ValueError, match="member too large"):
            fu.safe_unzip(self._zip({"big": b"\x00" * 100_000}))

    def test_the_running_total_is_capped(self, monkeypatch):
        from app.core import config as config_module

        monkeypatch.setattr(config_module.settings, "CHAT_ARCHIVE_TOTAL_MAX_BYTES", 1500)

        with pytest.raises(ValueError, match="archive too large"):
            fu.safe_unzip(self._zip({f"m{i}": b"\x00" * 1000 for i in range(5)}))


class TestOdfSpaceBombIsBounded:
    """odfpy's `extractText` expands `<text:s text:c=N>` to `" " * N` before any cap,
    so a tiny ODF can allocate gigabytes of spaces. Each run is clamped first
    (#1591, §7 finding 3, security follow-up)."""

    def _odt_with_spaces(self, count: int, tail: str = "END") -> bytes:
        from odf.opendocument import OpenDocumentText
        from odf.text import P, S

        document = OpenDocumentText()
        p = P()
        p.addElement(S(c=count))
        p.addText(tail)
        document.text.addElement(p)
        buffer = io.BytesIO()
        document.save(buffer)
        return buffer.getvalue()

    def _odp_with_spaces(self, count: int) -> bytes:
        from odf.draw import Frame, Page, TextBox
        from odf.opendocument import OpenDocumentPresentation
        from odf.style import MasterPage, PageLayout
        from odf.text import P, S

        document = OpenDocumentPresentation()
        layout = PageLayout(name="pl1")
        document.automaticstyles.addElement(layout)
        document.masterstyles.addElement(MasterPage(name="m1", pagelayoutname="pl1"))
        page = Page(masterpagename="m1")
        frame = Frame()
        box = TextBox()
        p = P()
        p.addElement(S(c=count))
        p.addText("SLIDE")
        box.addElement(p)
        frame.addElement(box)
        page.addElement(frame)
        document.presentation.addElement(page)
        buffer = io.BytesIO()
        document.save(buffer)
        return buffer.getvalue()

    def _ods_with_spaces(self, count: int) -> bytes:
        from odf.opendocument import OpenDocumentSpreadsheet
        from odf.table import Table, TableCell, TableRow
        from odf.text import P, S

        document = OpenDocumentSpreadsheet()
        table = Table(name="S")
        row = TableRow()
        cell = TableCell()
        p = P()
        p.addElement(S(c=count))
        p.addText("V")
        cell.addElement(p)
        row.addElement(cell)
        table.addElement(row)
        document.spreadsheet.addElement(table)
        buffer = io.BytesIO()
        document.save(buffer)
        return buffer.getvalue()

    def test_an_odt_space_bomb_is_bounded(self):
        text = FileUploadService._parse_odt_content(self._odt_with_spaces(10_000_000_000), LIMIT)

        assert text is not None
        assert "END" in text
        assert len(text) <= LIMIT + 100

    def test_an_odp_space_bomb_is_bounded(self):
        text = FileUploadService._parse_odp_content(self._odp_with_spaces(10_000_000_000), LIMIT)

        assert text is not None
        assert "SLIDE" in text
        assert len(text) <= LIMIT + 100

    def test_an_ods_cell_space_bomb_is_bounded(self):
        text = FileUploadService._parse_ods_content(self._ods_with_spaces(10_000_000_000), LIMIT)

        assert text is not None
        assert "V" in text
        assert len(text) <= LIMIT + 100

    def test_a_modest_space_run_is_preserved(self):
        text = FileUploadService._parse_odt_content(self._odt_with_spaces(4), LIMIT)

        assert text == "    END"

    def test_a_space_element_without_a_count_is_one_space(self):
        from odf.opendocument import OpenDocumentText
        from odf.text import P, S

        document = OpenDocumentText()
        p = P()
        p.addText("A")
        p.addElement(S())  # a bare `<text:s/>`, no `text:c` — one space
        p.addText("B")
        document.text.addElement(p)
        buffer = io.BytesIO()
        document.save(buffer)

        text = FileUploadService._parse_odt_content(buffer.getvalue(), LIMIT)

        assert text == "A B"

    def test_a_zero_count_space_run_clamps_to_nothing(self):
        text = FileUploadService._parse_odt_content(self._odt_with_spaces(0, tail="END"), LIMIT)

        assert text == "END"


class TestOdfSpaceBudgetIsSpentOnKeptText:
    """A whitespace-only paragraph is dropped from the output, so it must not spend
    the space budget: clamping the whole document up front let a blank spacer use
    it all and silently zero the spacing of the text after it, with no cut marker,
    since the result stayed under the limit."""

    @staticmethod
    def _spacer(count: int) -> Element:
        from odf.text import P, S

        p = P()
        p.addText("  ")
        p.addElement(S(c=count))
        return p

    @staticmethod
    def _spaced(*words: str) -> Element:
        from odf.text import P, S, Span

        p = P()
        span = Span()
        span.addText(words[0])
        p.addElement(span)
        for word in words[1:]:
            p.addElement(S(c=4))
            p.addText(word)
        return p

    def _odt(self, *paragraphs: Element) -> bytes:
        from odf.opendocument import OpenDocumentText

        document = OpenDocumentText()
        for p in paragraphs:
            document.text.addElement(p)
        buffer = io.BytesIO()
        document.save(buffer)
        return buffer.getvalue()

    def _odp(self, *paragraphs: Element) -> bytes:
        from odf.draw import Frame, Page, TextBox
        from odf.opendocument import OpenDocumentPresentation
        from odf.style import MasterPage, PageLayout

        document = OpenDocumentPresentation()
        document.automaticstyles.addElement(PageLayout(name="pl1"))
        document.masterstyles.addElement(MasterPage(name="m1", pagelayoutname="pl1"))
        page = Page(masterpagename="m1")
        frame = Frame()
        box = TextBox()
        for p in paragraphs:
            box.addElement(p)
        frame.addElement(box)
        page.addElement(frame)
        document.presentation.addElement(page)
        buffer = io.BytesIO()
        document.save(buffer)
        return buffer.getvalue()

    def test_an_odt_blank_spacer_leaves_the_text_spacing_intact(self):
        data = self._odt(self._spacer(1000), self._spaced("Total:", "42"))

        assert FileUploadService._parse_odt_content(data, 1000) == "Total:    42"

    def test_an_odp_blank_spacer_leaves_the_text_spacing_intact(self):
        data = self._odp(self._spacer(1000), self._spaced("Total:", "42"))

        assert FileUploadService._parse_odp_content(data, 1000) == "Total:    42"

    def test_a_blank_spacer_bomb_is_never_expanded(self):
        data = self._odt(self._spacer(10_000_000_000), self._spaced("a", "b", "c"))

        assert FileUploadService._parse_odt_content(data, 1000) == "a    b    c"

    def test_kept_text_still_shares_one_space_budget(self):
        data = self._odt(self._spaced("a", "b"), self._spaced("c", "d", "e"))

        assert FileUploadService._parse_odt_content(data, 10) == "a    b\nc    d  e"

    async def test_a_kept_space_run_past_the_limit_is_cut_with_the_marker(self):
        from odf.text import P, S

        p = P()
        p.addText("A")
        p.addElement(S(c=10_000_000_000))
        p.addText("B")

        text = await fu.DocumentText().parse_content(
            self._odt(p), "document", filename="a.odt", max_chars=50
        )

        assert text == "A" + " " * 49 + fu.PARSE_CUT_MARKER.format(max_chars=50)


class TestOdsRowRepetitionIsExpandedAndBounded:
    """A nonempty row carrying `table:number-rows-repeated` is real data repeated, so
    it must be emitted that many times — but the count is attacker-controlled, so the
    expansion is charged to the same budgets the columns answer to (#1591)."""

    def _ods_rows(self, repeat: int, *, value: str = "hi") -> bytes:
        from odf.opendocument import OpenDocumentSpreadsheet
        from odf.table import Table, TableCell, TableRow
        from odf.text import P

        document = OpenDocumentSpreadsheet()
        table = Table(name="S")
        row = TableRow(numberrowsrepeated=str(repeat))
        cell = TableCell()
        cell.addElement(P(text=value))
        row.addElement(cell)
        table.addElement(row)
        document.spreadsheet.addElement(table)
        buffer = io.BytesIO()
        document.save(buffer)
        return buffer.getvalue()

    def test_a_repeated_nonempty_row_is_emitted_each_time(self):
        text = FileUploadService._parse_ods_content(self._ods_rows(3), LIMIT)

        assert text is not None
        assert text.count("hi") == 3

    def test_a_colossal_row_repeat_is_bounded(self):
        text = FileUploadService._parse_ods_content(
            self._ods_rows(1_000_000_000, value="row"), 10_000
        )

        assert text is not None
        # Bounded near the char budget rather than a billion rows; the newline joins
        # the budget does not count add a bounded per-row slack, so ~2x is the ceiling.
        assert len(text) <= 10_000 * 2


class TestLegacyXlsIsBounded:
    """A sparse BIFF sheet can describe a 65_536x256 rectangle for one value; the sweep
    is bounded by a cell budget so it cannot occupy the file pool (#1591)."""

    class _Cell:
        def __init__(self, value: str) -> None:
            import xlrd

            self.ctype = xlrd.XL_CELL_TEXT if value else xlrd.XL_CELL_EMPTY
            self.value = value

    class _WideSheet:
        """A rectangle every cell of which is populated, to exercise the budget."""

        def __init__(self, name: str, nrows: int, ncols: int) -> None:
            self.name = name
            self.nrows = nrows
            self.ncols = ncols
            self.reads = 0

        def row_len(self, _r: int) -> int:
            return self.ncols

        def cell(self, _r: int, _c: int) -> TestLegacyXlsIsBounded._Cell:
            self.reads += 1
            return TestLegacyXlsIsBounded._Cell("x")

    class _RowsSheet:
        """A sheet defined by explicit rows, `""` standing for a blank cell."""

        def __init__(self, name: str, rows: list[list[str]]) -> None:
            self.name = name
            self._rows = rows
            self.nrows = len(rows)
            self.ncols = max((len(r) for r in rows), default=0)

        def row_len(self, r: int) -> int:
            return len(self._rows[r])

        def cell(self, r: int, c: int) -> TestLegacyXlsIsBounded._Cell:
            return TestLegacyXlsIsBounded._Cell(self._rows[r][c])

    class _Book:
        def __init__(self, sheet: object) -> None:
            self._sheet = sheet
            self.datemode = 0

        def sheets(self) -> list[object]:
            return [self._sheet]

    def test_a_sparse_rectangle_does_not_sweep_every_cell(self, monkeypatch):
        import xlrd

        sheet = self._WideSheet("Big", nrows=65_536, ncols=256)
        monkeypatch.setattr(
            xlrd, "open_workbook", lambda **_kwargs: TestLegacyXlsIsBounded._Book(sheet)
        )

        text = FileUploadService._parse_xls_content(b"\xd0\xcf\x11\xe0anything", LIMIT)

        assert text is not None
        # Bounded near the cell budget rather than the full 16.8M-cell rectangle.
        assert sheet.reads <= fu._XLS_MAX_CELLS + 256

    def test_trailing_blanks_are_trimmed_and_empty_rows_dropped(self, monkeypatch):
        import xlrd

        sheet = self._RowsSheet("Cover", [["a", "b", "", ""], ["", "", ""], ["c", ""]])
        monkeypatch.setattr(
            xlrd, "open_workbook", lambda **_kwargs: TestLegacyXlsIsBounded._Book(sheet)
        )

        text = FileUploadService._parse_xls_content(b"\xd0\xcf\x11\xe0anything", LIMIT)

        assert text == "Sheet: Cover\na\tb\nc"

    def test_a_wholly_blank_sheet_yields_no_text(self, monkeypatch):
        import xlrd

        sheet = self._RowsSheet("Empty", [["", ""], [""]])
        monkeypatch.setattr(
            xlrd, "open_workbook", lambda **_kwargs: TestLegacyXlsIsBounded._Book(sheet)
        )

        assert FileUploadService._parse_xls_content(b"\xd0\xcf\x11\xe0anything", LIMIT) is None


class TestReviewFixesFA013:
    """Regression tests for the PR #1654 (feat/1591) code-review findings."""

    def test_a_long_shared_string_is_bounded_by_output_not_cell_count(self, monkeypatch):
        """A BIFF shared string reused by many cells cannot materialise a giant join:
        the character budget stops the sweep before the cell budget does (#1654 review)."""
        import xlrd

        big = "x" * 100_000

        class _BigCellSheet:
            name = "Big"
            nrows = 1_000_000

            def __init__(self) -> None:
                self.reads = 0

            def row_len(self, _r: int) -> int:
                return 1

            def cell(self, _r: int, _c: int) -> TestLegacyXlsIsBounded._Cell:
                self.reads += 1
                return TestLegacyXlsIsBounded._Cell(big)

        sheet = _BigCellSheet()
        monkeypatch.setattr(xlrd, "open_workbook", lambda **_k: TestLegacyXlsIsBounded._Book(sheet))

        text = FileUploadService._parse_xls_content(b"\xd0\xcf\x11\xe0x", LIMIT)

        assert text is not None
        # ~CHAT_PARSED_TEXT_MAX_CHARS / 100_000 cells read, not the million-row budget.
        assert sheet.reads <= (LIMIT // 100_000) + 2

    def test_ods_covered_cells_keep_the_following_columns_aligned(self):
        from odf.opendocument import OpenDocumentSpreadsheet
        from odf.table import CoveredTableCell, Table, TableCell, TableRow
        from odf.text import P

        document = OpenDocumentSpreadsheet()
        table = Table(name="Merged")
        row = TableRow()
        lead = TableCell(numbercolumnsspanned=2)
        lead.addElement(P(text="A"))
        row.addElement(lead)
        row.addElement(CoveredTableCell())
        tail = TableCell()
        tail.addElement(P(text="C"))
        row.addElement(tail)
        table.addElement(row)
        document.spreadsheet.addElement(table)
        buffer = io.BytesIO()
        document.save(buffer)

        text = FileUploadService._parse_ods_content(buffer.getvalue(), LIMIT)

        # C stays in the third column: A, <covered placeholder>, C.
        assert text == "Sheet: Merged\nA\t\tC"

    def test_odt_headings_are_included_in_document_order(self):
        from odf.opendocument import OpenDocumentText
        from odf.text import H, P

        document = OpenDocumentText()
        document.text.addElement(H(outlinelevel=1, text="Section One"))
        document.text.addElement(P(text="First paragraph."))
        document.text.addElement(H(outlinelevel=2, text="Section Two"))
        document.text.addElement(P(text="Second paragraph."))
        buffer = io.BytesIO()
        document.save(buffer)

        text = FileUploadService._parse_odt_content(buffer.getvalue(), LIMIT)

        assert text == "Section One\nFirst paragraph.\nSection Two\nSecond paragraph."

    def test_the_msg_sender_keeps_both_name_and_address(self):
        ole = _Ole(
            {
                "__substg1.0_0C1A001F": _u16("Alice"),
                "__substg1.0_0C1F001F": _u16("alice@example.com"),
            },
            [],
        )

        assert fu._msg_text(ole) == "From: Alice <alice@example.com>"

    def test_the_msg_sender_falls_back_to_the_address_alone(self):
        ole = _Ole({"__substg1.0_0C1F001F": _u16("alice@example.com")}, [])

        assert fu._msg_text(ole) == "From: alice@example.com"

    def test_a_declared_charset_decodes_a_non_utf8_text_file(self):
        # windows-1252 bytes with no BOM and no XML declaration: only the declared
        # charset can recover them (#1654 review).
        data = "Café résumé — naïve".encode("windows-1252")

        assert FileUploadService._parse_text_content(data) is None
        assert FileUploadService._parse_text_content(data, "windows-1252") == "Café résumé — naïve"

    def test_an_unknown_declared_charset_is_a_clean_none(self):
        assert FileUploadService._parse_text_content(b"\xff\xfe\x00", "not-a-charset") is None

    def test_charset_param_is_read_from_a_parameterised_media_type(self):
        assert fu._charset_param("text/plain; charset=windows-1252") == "windows-1252"
        assert fu._charset_param('text/plain; charset="UTF-8"') == "utf-8"
        assert fu._charset_param("text/plain") is None
        assert fu._charset_param(None) is None
        assert fu._charset_param("text/plain; format=flowed") is None


def _pdf(pages: list[str]) -> bytes:
    import pymupdf

    document = pymupdf.open()
    for text in pages:
        page = document.new_page()
        if text:
            page.insert_text((72, 72), text)
    return document.tobytes()


def _docx_paragraphs(paragraphs: list[str]) -> bytes:
    from docx import Document

    document = Document()
    for text in paragraphs:
        document.add_paragraph(text)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _xlsx_rows(rows: list[str]) -> bytes:
    from openpyxl import Workbook

    workbook = Workbook()
    for value in rows:
        workbook.active.append([value])
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _odp_slides(texts: list[str]) -> bytes:
    from odf.draw import Frame, Page, TextBox
    from odf.opendocument import OpenDocumentPresentation
    from odf.style import MasterPage, PageLayout
    from odf.text import P

    document = OpenDocumentPresentation()
    document.automaticstyles.addElement(PageLayout(name="pl1"))
    document.masterstyles.addElement(MasterPage(name="m1", pagelayoutname="pl1"))
    for text in texts:
        page = Page(masterpagename="m1")
        frame = Frame()
        box = TextBox()
        box.addElement(P(text=text))
        frame.addElement(box)
        page.addElement(frame)
        document.presentation.addElement(page)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _pptx_slides(texts: list[str]) -> bytes:
    from pptx import Presentation

    presentation = Presentation()
    for text in texts:
        presentation.slides.add_slide(presentation.slide_layouts[5]).shapes.title.text = text
    buffer = io.BytesIO()
    presentation.save(buffer)
    return buffer.getvalue()


def _count_docx_paragraphs(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    from app.services import office_word

    read: list[object] = []
    text = office_word.paragraph_text

    def counted(paragraph: object) -> str:
        read.append(paragraph)
        return text(paragraph)

    monkeypatch.setattr(office_word, "paragraph_text", counted)
    return read


def _count_xlsx_rows(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    from openpyxl.worksheet._read_only import ReadOnlyWorksheet

    read: list[object] = []
    cells_by_row = ReadOnlyWorksheet._cells_by_row

    def counted(sheet: ReadOnlyWorksheet, *args: object, **kwargs: object) -> Iterator[object]:
        for row in cells_by_row(sheet, *args, **kwargs):
            read.append(row)
            yield row

    monkeypatch.setattr(ReadOnlyWorksheet, "_cells_by_row", counted)
    return read


def _count_odf_blocks(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    import odf.teletype

    read: list[object] = []
    extract = odf.teletype.extractText

    def counted(block: object) -> str:
        read.append(block)
        return extract(block)

    monkeypatch.setattr(odf.teletype, "extractText", counted)
    return read


def _count_pptx_slides(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    from pptx.slide import Slide

    read: list[object] = []
    has_notes_slide = Slide.has_notes_slide

    def counted(slide: Slide) -> bool:
        read.append(slide)
        return has_notes_slide.fget(slide)

    monkeypatch.setattr(Slide, "has_notes_slide", property(counted))
    return read


class TestTheParseStopsAtItsLimit:
    """A compressed file under the download limit can expand to far more text than
    anything keeps, so each reader stops once it has enough rather than reading to
    the end and cutting afterwards (#1990)."""

    @pytest.fixture
    def pages_read(self, monkeypatch: pytest.MonkeyPatch) -> list[int]:
        """The number of every PDF page whose text was extracted, in order."""
        import pymupdf

        read: list[int] = []
        get_text = pymupdf.Page.get_text

        def counted(page: pymupdf.Page, *args: object, **kwargs: object) -> object:
            read.append(page.number)
            return get_text(page, *args, **kwargs)

        monkeypatch.setattr(pymupdf.Page, "get_text", counted)
        return read

    async def test_a_pdf_stops_at_the_page_that_crosses_the_limit(self, pages_read):
        pages = [f"page {n:02d} " + "x" * 40 for n in range(50)]

        text = await fu.DocumentText().parse_content(_pdf(pages), "pdf", max_chars=100)

        # 48 characters a page: two pages and their separator are 98, the third crosses.
        assert pages_read == [0, 1, 2]
        assert text == "\n\n".join(pages[:3])[:100] + fu.PARSE_CUT_MARKER.format(max_chars=100)

    async def test_a_pdf_within_the_limit_is_read_whole_and_unmarked(self, pages_read):
        text = await fu.DocumentText().parse_content(
            _pdf(["first", "", "second"]), "pdf", max_chars=100
        )

        assert pages_read == [0, 1, 2]
        assert text == "first\n\nsecond"

    async def test_pdf_nul_characters_do_not_reach_parsed_content(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import pymupdf

        page_text = ["f\x00irst\n", "\x00\n", "second\x00\n"]

        def extract(page: pymupdf.Page, _format: str, **_options: object) -> str:
            return page_text[page.number]

        monkeypatch.setattr(pymupdf.Page, "get_text", extract)
        text = await fu.DocumentText().parse_content(
            _pdf(["first", "", "second"]), "pdf", max_chars=13
        )

        assert text == "first\n\nsecond"

    async def test_a_pdf_ligature_reads_as_its_letters(self) -> None:
        """A typeset `ﬂ` reads as `fl`, so the model and a search see `floor`."""
        import pymupdf

        with pymupdf.open() as doc:
            doc.new_page().insert_htmlbox(
                pymupdf.Rect(72, 72, 400, 200), "<p>Lifts on every floor.</p>"
            )
            data = doc.tobytes()

        text = await fu.DocumentText().parse_content(data, "pdf", max_chars=1_000)

        assert text == "Lifts on every floor."

    async def test_a_pdf_past_the_page_cap_says_where_it_stopped(
        self, monkeypatch: pytest.MonkeyPatch, pages_read
    ):
        monkeypatch.setattr(fu, "_PDF_MAX_PAGES", 3)

        text = await fu.DocumentText().parse_content(
            _pdf(["a", "b", "c", "d", "e"]), "pdf", max_chars=1_000
        )

        assert pages_read == [0, 1, 2]
        assert text == "a\n\nb\n\nc\n\n" + fu.PDF_PAGES_CUT_MARKER.format(read=3, total=5)

    async def test_blank_pages_spend_the_page_cap_and_say_so(
        self, monkeypatch: pytest.MonkeyPatch, pages_read
    ):
        """A page with no text never brings the character budget closer, so only the
        page cap stops a PDF of them - and the model hears that pages were left
        unread, not that the document has no text."""
        monkeypatch.setattr(fu, "_PDF_MAX_PAGES", 3)

        text = await fu.DocumentText().parse_content(
            _pdf(["", "", "", "", "late text"]), "pdf", max_chars=1_000
        )

        assert pages_read == [0, 1, 2]
        assert text == fu.PDF_PAGES_CUT_MARKER.format(read=3, total=5)

    # 7 is the text of the three pages read exactly; 10 leaves room for part of the
    # page note only.
    @pytest.mark.parametrize("max_chars", [7, 10])
    async def test_the_page_note_is_kept_outside_the_limit(
        self, monkeypatch: pytest.MonkeyPatch, max_chars: int
    ):
        """Text within the budget is not cut because the page note does not fit:
        the model is told where the page cap stopped, not that the text was cut."""
        monkeypatch.setattr(fu, "_PDF_MAX_PAGES", 3)

        text = await fu.DocumentText().parse_content(
            _pdf(["a", "b", "c", "d", "e"]), "pdf", max_chars=max_chars
        )

        assert text == "a\n\nb\n\nc\n\n" + fu.PDF_PAGES_CUT_MARKER.format(read=3, total=5)

    async def test_text_past_the_limit_is_not_blamed_on_the_page_cap(
        self, monkeypatch: pytest.MonkeyPatch, pages_read
    ):
        """The budget stopped this read at page 2, so naming page 3 would be wrong."""
        monkeypatch.setattr(fu, "_PDF_MAX_PAGES", 3)

        text = await fu.DocumentText().parse_content(
            _pdf(["aaaa", "bbbb", "cccc", "d", "e"]), "pdf", max_chars=5
        )

        assert pages_read == [0, 1]
        assert text == "aaaa\n" + fu.PARSE_CUT_MARKER.format(max_chars=5)

    async def test_the_caller_names_the_cut_marker(self):
        text = await fu.DocumentText().parse_content(
            b"a" * 50, "text", max_chars=10, cut_marker="[cut]"
        )

        assert text == "a" * 10 + "[cut]"

    @pytest.mark.parametrize(
        ("build", "file_type", "filename", "count_reads"),
        [
            (_docx_paragraphs, "docx", "a.docx", _count_docx_paragraphs),
            (_xlsx_rows, "spreadsheet", "a.xlsx", _count_xlsx_rows),
            (_odt, "document", "a.odt", _count_odf_blocks),
            (_odp_slides, "presentation", "a.odp", _count_odf_blocks),
            (_pptx_slides, "presentation", "a.pptx", _count_pptx_slides),
        ],
    )
    async def test_an_office_document_is_cut_at_the_limit(
        self,
        monkeypatch: pytest.MonkeyPatch,
        build: Callable[[list[str]], bytes],
        file_type: str,
        filename: str,
        count_reads: Callable[[pytest.MonkeyPatch], list[object]],
    ):
        items = [f"item {n:03d}" for n in range(500)]
        data = build(items)
        reads = count_reads(monkeypatch)

        text = await fu.DocumentText().parse_content(
            data, file_type, filename=filename, max_chars=60
        )

        # Nine items of nine characters cross 60; reading on past them is the
        # eager parse the budget replaced.
        assert 0 < len(reads) < 20

        assert text is not None
        assert text.endswith(fu.PARSE_CUT_MARKER.format(max_chars=60))
        assert len(text) == 60 + len(fu.PARSE_CUT_MARKER.format(max_chars=60))
        assert "item 000" in text
        assert "item 499" not in text

    async def test_the_caller_cannot_raise_the_deployment_cap(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        monkeypatch.setattr(fu.settings, "CHAT_PARSED_TEXT_MAX_CHARS", 10)

        text = await fu.DocumentText().parse_content(b"a" * 50, "text", max_chars=1_000)

        assert text == "a" * 10 + fu.PARSE_CUT_MARKER.format(max_chars=10)

    async def test_a_negative_limit_is_refused(self):
        with pytest.raises(ValueError, match="must not be negative"):
            await fu.DocumentText().parse_content(b"hello world", "text", max_chars=-3)

    @pytest.mark.security
    def test_an_xlsx_is_read_as_wide_as_its_cells_not_its_declared_dimension(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        """openpyxl pads every row to the sheet's `<dimension>`, which the file
        chooses: two cells declared as `A1:XFD20` would read 327,680 empty ones."""
        import zipfile

        monkeypatch.setattr(fu, "_XLSX_MAX_CELLS", 100)
        source = zipfile.ZipFile(io.BytesIO(_xlsx_rows(["top"] + [""] * 18 + ["bottom"])))
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as crafted:
            for item in source.infolist():
                data = source.read(item)
                if item.filename == "xl/worksheets/sheet1.xml":
                    data = data.replace(b'ref="A1:A20"', b'ref="A1:XFD20"')
                    assert b"XFD20" in data
                crafted.writestr(item, data)

        text = FileUploadService._parse_spreadsheet_content(buffer.getvalue(), LIMIT)

        assert text == "Sheet: Sheet\ntop\nbottom"

    @pytest.mark.security
    async def test_an_xlsx_stops_at_its_cell_budget(self, monkeypatch: pytest.MonkeyPatch):
        """Empty cells never spend the character budget, so a cell count bounds them."""
        monkeypatch.setattr(fu, "_XLSX_MAX_CELLS", 5)

        text = await fu.DocumentText().parse_content(
            _xlsx_rows([f"r{n}" for n in range(10)]), "spreadsheet", filename="a.xlsx"
        )

        assert text == "Sheet: Sheet\nr0\nr1\nr2\nr3\nr4\n\n" + fu.XLSX_CELLS_CUT_MARKER.format(
            cells=5
        )

    @pytest.mark.security
    async def test_rows_a_sparse_xlsx_skips_spend_its_cell_budget(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        """A skipped row reads as an empty tuple, so a workbook with one value at the
        top and one at the bottom would otherwise walk a million rows for free."""
        from openpyxl import Workbook

        monkeypatch.setattr(fu, "_XLSX_MAX_CELLS", 100)
        workbook = Workbook()
        workbook.active["A1"] = "top"
        workbook.active["A500"] = "bottom"
        buffer = io.BytesIO()
        workbook.save(buffer)

        text = await fu.DocumentText().parse_content(
            buffer.getvalue(), "spreadsheet", filename="a.xlsx"
        )

        assert text == "Sheet: Sheet\ntop\n\n" + fu.XLSX_CELLS_CUT_MARKER.format(cells=100)

    async def test_text_past_the_limit_is_not_blamed_on_the_cell_cap(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        monkeypatch.setattr(fu, "_XLSX_MAX_CELLS", 5)

        text = await fu.DocumentText().parse_content(
            _xlsx_rows(["aaaa", "bbbb", "cccc", "dddd", "eeee", "ffff"]),
            "spreadsheet",
            filename="a.xlsx",
            max_chars=10,
        )

        assert text == "Sheet: She" + fu.PARSE_CUT_MARKER.format(max_chars=10)

    def test_text_exactly_at_the_limit_is_not_cut(self):
        assert fu._join_within(["abc", "de"], "\n", 6) == "abc\nde"

    def test_the_join_stops_pulling_once_past_the_limit(self):
        pulled: list[str] = []

        def parts() -> Iterator[str]:
            for part in ["aaaa", "bbbb", "cccc"]:
                pulled.append(part)
                yield part

        assert fu._join_within(parts(), "\n", 5) == "aaaa\nbbbb"
        assert pulled == ["aaaa", "bbbb"]
