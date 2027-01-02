"""What of a Word document the chat and the knowledge base read besides its plain paragraphs.

python-docx steps over text that stands in an element of its own - a header, a text
box, a tracked insertion - so each used to be missing without a word about it.
"""

import io
import time
import zipfile
from pathlib import Path
from typing import Any

import docx
import pytest
from docx.enum.section import WD_HEADER_FOOTER
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls

from app.services import file_upload as fu
from app.services import office_word
from app.services.file_upload import FileUploadService
from app.services.rag import documents as rag_documents
from app.services.rag.documents import DocxDocumentParser

pytestmark = pytest.mark.anyio

NAMESPACES = (
    f"{nsdecls('w')} "
    'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
    'xmlns:v="urn:schemas-microsoft-com:vml" '
    'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"'
)


def _bytes(document: Any) -> bytes:
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _chat(document: Any, limit: int = 100_000) -> str | None:
    return FileUploadService._parse_docx_content(_bytes(document), limit)


async def _indexed(document: Any, tmp_path: Path) -> str:
    path = tmp_path / "a.docx"
    path.write_bytes(_bytes(document))
    return (await DocxDocumentParser().parse(path)).pages[0].content


def _add(container: Any, xml: str) -> None:
    """Append raw paragraphs or tables to a body, cell, header or footer."""
    element = getattr(container, "_body", container)._element
    for child in list(parse_xml(f"<w:body {NAMESPACES}>{xml}</w:body>")):
        section = element.find(docx.oxml.ns.qn("w:sectPr"))
        if section is None:
            element.append(child)
        else:
            section.addprevious(child)


def _run(text: str) -> str:
    return f"<w:r><w:t>{text}</w:t></w:r>"


def _box(*paragraphs: str) -> str:
    """A text box as Word writes it: once as a shape, once more for older programs."""
    content = "".join(f"<w:p>{_run(text)}</w:p>" for text in paragraphs)
    content = f"<w:txbxContent>{content}</w:txbxContent>"
    return (
        "<w:r><mc:AlternateContent>"
        f'<mc:Choice Requires="wps"><w:drawing><wps:txbx>{content}</wps:txbx></w:drawing></mc:Choice>'
        f"<mc:Fallback><w:pict><v:shape><v:textbox>{content}</v:textbox></v:shape></w:pict></mc:Fallback>"
        "</mc:AlternateContent></w:r>"
    )


def _table(parent: Any, rows: list[list[str]]) -> Any:
    table = parent.add_table(len(rows), len(rows[0]))
    for row, values in zip(table.rows, rows, strict=True):
        for cell, value in zip(row.cells, values, strict=True):
            cell.text = value
    return table


class TestHeadersAndFooters:
    def test_they_stand_before_and_after_the_body(self):
        document = docx.Document()
        section = document.sections[0]
        section.header.paragraphs[0].text = "Offer 1042"
        section.footer.paragraphs[0].text = "IBAN BG00TEST"
        document.add_paragraph("Body")

        assert _chat(document) == "Offer 1042\n\nBody\n\nIBAN BG00TEST"

    def test_a_document_of_only_a_header_is_read(self):
        document = docx.Document()
        document.sections[0].header.paragraphs[0].text = "Letterhead"

        assert _chat(document) == "Letterhead"

    def test_a_letterhead_table_is_a_table(self):
        document = docx.Document()
        header = document.sections[0].header
        table = header.add_table(1, 2, docx.shared.Inches(5))
        table.cell(0, 0).text, table.cell(0, 1).text = "Company", "Tel. 02"
        document.add_paragraph("Body")

        assert _chat(document) == "| Company | Tel. 02 |\n|---|---|\n\nBody"

    def test_the_same_text_in_another_section_is_written_once(self):
        document = docx.Document()
        document.sections[0].header.paragraphs[0].text = "Same"
        document.add_section().header.is_linked_to_previous = True
        for text in ("Same", "Other"):
            header = document.add_section().header
            header.is_linked_to_previous = False
            header.paragraphs[0].text = text

        assert _chat(document) == "Same\nOther"

    @pytest.mark.parametrize("on", [True, False])
    def test_first_and_even_pages_count_only_while_the_option_is_on(self, on: bool):
        document = docx.Document()
        section = document.sections[0]
        section.different_first_page_header_footer = True
        document.settings.odd_and_even_pages_header_footer = True
        section.header.paragraphs[0].text = "every"
        section.first_page_header.paragraphs[0].text = "first"
        section.even_page_header.paragraphs[0].text = "even"
        section.different_first_page_header_footer = on
        document.settings.odd_and_even_pages_header_footer = on

        text = _chat(document)

        assert text is not None
        assert set(text.splitlines()) == ({"every", "first", "even"} if on else {"every"})

    def test_a_section_shows_its_own_first_page_or_the_one_it_inherits(self):
        document = docx.Document()
        sections = [document.sections[0]]
        sections[0].first_page_header.paragraphs[0].text = "not shown"
        sections[0].different_first_page_header_footer = False
        # The old state of a tracked change is not the section's state.
        sections[0]._sectPr.append(
            parse_xml(
                f"<w:sectPrChange {nsdecls('w')}><w:sectPr><w:titlePg/></w:sectPr></w:sectPrChange>"
            )
        )
        own = document.add_section()
        own.different_first_page_header_footer = True
        own.first_page_header.is_linked_to_previous = False
        own.first_page_header.paragraphs[0].text = "own"
        for change in list(own._sectPr.iter(docx.oxml.ns.qn("w:sectPrChange"))):
            own._sectPr.remove(change)
        assert _chat(document) == "own"

        own.first_page_header.is_linked_to_previous = True
        assert _chat(document) == "not shown"

    @pytest.mark.security
    def test_one_header_under_many_ids_is_read_once(self, monkeypatch: pytest.MonkeyPatch):
        document = docx.Document()
        section = document.sections[0]
        section.header.paragraphs[0].text = "Letterhead"
        for number in range(20):
            name = f"rIdCopy{number}"
            document.part.rels.add_relationship(RELATIONSHIP_TYPE.HEADER, section.header.part, name)
            document.add_section()._sectPr.add_headerReference(WD_HEADER_FOOTER.PRIMARY, name)
        reads: list[object] = []
        original = office_word.show_final_text

        def count(root: Any) -> set[Any]:
            reads.append(root)
            return original(root)

        monkeypatch.setattr(office_word, "show_final_text", count)

        assert _chat(document) == "Letterhead"
        assert len(reads) == 2, "the body and the one header"

    @pytest.mark.parametrize("part", ["word/header1.xml", "word/settings.xml"])
    def test_a_malformed_part_does_not_cost_the_body(self, part: str):
        document = docx.Document()
        document.sections[0].header.paragraphs[0].text = "Letterhead"
        document.add_paragraph("Body")
        source = zipfile.ZipFile(io.BytesIO(_bytes(document)))
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            for name in source.namelist():
                data = source.read(name)
                if name == part:
                    data = f"<w:p {nsdecls('w')}><w:r/></w:p>".encode()
                archive.writestr(name, data)

        text = FileUploadService._parse_docx_content(buffer.getvalue(), 1000)

        assert text == ("Body" if "header" in part else "Letterhead\n\nBody")

    def test_a_reference_to_no_header_costs_nothing_else(self):
        document = docx.Document()
        document.add_paragraph("Body")
        reference = parse_xml(
            f'<w:headerReference {nsdecls("w", "r")} w:type="default" r:id="rId999"/>'
        )
        document.sections[0]._sectPr.insert(0, reference)

        assert _chat(document) == "Body"

    @pytest.mark.security
    async def test_header_tables_spend_the_cell_budget(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setattr(fu, "_DOCX_MAX_CELLS", 3)
        document = docx.Document()
        header = document.sections[0].header
        table = header.add_table(3, 1, docx.shared.Inches(5))
        table.cell(0, 0).text = "Company"
        document.add_paragraph("never read")

        text = await fu.DocumentText().parse_content(_bytes(document), "docx")

        assert text == "| Company |\n|---|\n\n" + fu.DOCX_CELLS_CUT_MARKER.format(cells=3)

    async def test_the_knowledge_base_leaves_them_out(self, tmp_path: Path):
        document = docx.Document()
        document.sections[0].header.paragraphs[0].text = "Letterhead"
        document.add_paragraph("Body")

        assert await _indexed(document, tmp_path) == "Body"


class TestTextBoxes:
    async def test_a_box_follows_the_paragraph_it_is_anchored_to(self, tmp_path: Path):
        document = docx.Document()
        _add(
            document,
            f"<w:p>{_run('Anchor')}{_box('one', 'two')}{_box('three')}</w:p><w:p>{_run('Next')}</w:p>",
        )

        assert _chat(document) == "Anchor\none\ntwo\nthree\nNext"
        assert await _indexed(document, tmp_path) == "Anchor\n\none\n\ntwo\n\nthree\n\nNext"

    def test_a_box_only_an_older_program_wrote_is_read(self):
        document = docx.Document()
        box = f"<w:txbxContent><w:p>{_run('old box')}</w:p></w:txbxContent>"
        _add(document, f"<w:p><w:r><w:pict><v:textbox>{box}</v:textbox></w:pict></w:r></w:p>")

        assert _chat(document) == "old box"

    def test_a_box_in_a_cell_or_a_header_stays_there(self):
        document = docx.Document()
        _add(document.sections[0].header, f"<w:p>{_box('in header')}</w:p>")
        table = _table(document, [["A", "B"]])
        _add(table.cell(0, 0), f"<w:p>{_box('in cell')}</w:p>")

        assert _chat(document) == "in header\n\n| A in cell | B |\n|---|---|"

    def test_nested_boxes_keep_their_order(self):
        def nest(name: str, inner: str = "") -> str:
            return (
                f"<w:r><w:txbxContent><w:p>{_run(name)}{inner}</w:p>"
                f"<w:p>{_run(name + ' end')}</w:p></w:txbxContent></w:r>"
            )

        document = docx.Document()
        _add(document, f"<w:p>{_run('Anchor')}{nest('a', nest('b', nest('c')))}{nest('d')}</w:p>")

        assert _chat(document) == "Anchor\na\nb\nc\nc end\nb end\na end\nd\nd end"

    async def test_a_character_with_a_plain_version_is_read(self, tmp_path: Path):
        """Word writes an emoji as a symbol, with the character itself as the fallback."""
        document = docx.Document()
        _add(
            document,
            f"<w:p>{_run('Status ')}<w:r><mc:AlternateContent>"
            '<mc:Choice Requires="wps"><w:sym/></mc:Choice>'
            "<mc:Fallback><w:t>\u2705</w:t></mc:Fallback></mc:AlternateContent></w:r></w:p>",
        )

        assert _chat(document) == "Status \u2705"
        assert await _indexed(document, tmp_path) == "Status \u2705"

    def test_a_box_outside_any_paragraph_does_not_cost_the_document(self):
        document = docx.Document()
        document.add_paragraph("Body")
        _add(document, f"<w:txbxContent><w:p>{_run('stray')}</w:p></w:txbxContent>")

        assert _chat(document) == "Body"


class TestTrackedChangesAndWrappers:
    def test_tracked_changes_are_read_as_accepted(self):
        document = docx.Document()
        _add(
            document,
            f"<w:p>{_run('Price ')}<w:del><w:r><w:delText>900</w:delText></w:r></w:del>"
            f"<w:ins>{_run('980')}<w:del>{_run(' gone')}</w:del></w:ins>"
            f"<w:moveFrom>{_run(' moved')}{_box('moved box')}</w:moveFrom></w:p>"
            f"<w:p><w:moveTo>{_run('moved')}</w:moveTo></w:p>",
        )

        assert _chat(document) == "Price 980\nmoved"

    def test_a_deleted_row_is_gone_and_an_inserted_one_is_kept(self):
        document = docx.Document()
        table = _table(document, [["Item"], ["old"], ["new"]])
        for row, mark in ((1, "del"), (2, "ins")):
            xml = f"<w:trPr {nsdecls('w')}><w:{mark}/><w:{mark}/></w:trPr>"
            table.rows[row]._tr.insert(0, parse_xml(xml))

        assert _chat(document) == "| Item |\n|---|\n| new |"

    @pytest.mark.parametrize("text_deleted", [True, False])
    async def test_a_group_whose_first_row_was_deleted_does_not_join_the_one_above(
        self, text_deleted: bool, tmp_path: Path
    ):
        document = docx.Document()
        rows = [["Pumps", "p1"], ["", "p2"], ["Valves", "v1"], ["", "v2"], ["", "v3"]]
        table = _table(document, rows)
        table.cell(0, 0).merge(table.cell(1, 0))
        table.cell(2, 0).merge(table.cell(4, 0))
        row = table.rows[2]._tr
        row.insert(0, parse_xml(f"<w:trPr {nsdecls('w')}><w:del/></w:trPr>"))
        if text_deleted:
            for run in list(row.iter(docx.oxml.ns.qn("w:r"))):
                mark = parse_xml(f"<w:del {nsdecls('w')}/>")
                run.addprevious(mark)
                mark.append(run)

        group = "" if text_deleted else "Valves"
        head = "| Pumps | p1 |\n|---|---|\n"
        assert _chat(document) == f"{head}|  | p2 |\n| {group} | v2 |\n|  | v3 |"
        assert await _indexed(document, tmp_path) == (
            f"{head}| Pumps | p2 |\n| {group} | v2 |\n| {group} | v3 |"
        )

    @pytest.mark.parametrize("name", ["Group", "Group " * 50])
    async def test_a_group_begun_in_a_deleted_row_names_the_rows_below(
        self, name: str, tmp_path: Path
    ):
        def row(cell: str, text: str, mark: str = "") -> str:
            return (
                f"<w:tr>{mark}<w:tc><w:tcPr>{cell}</w:tcPr><w:p><w:r><w:t>"
                f"{name if 'restart' in cell else ''}</w:t></w:r></w:p></w:tc>"
                f"<w:tc><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:tc></w:tr>"
            )

        rows = (
            row('<w:vMerge w:val="restart"/>', "gone", "<w:trPr><w:del/></w:trPr>")
            + row("<w:vMerge/>", "")
            + row("<w:vMerge/>", "x")
        )
        document = docx.Document()
        document.element.body.insert(0, parse_xml(f"<w:tbl {NAMESPACES}>{rows}</w:tbl>"))

        assert _chat(document).count(name.strip()) == 1
        assert name.strip() in await _indexed(document, tmp_path)

    @pytest.mark.security
    async def test_a_table_as_wide_as_one_of_its_rows_claims_is_not_padded(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ):
        monkeypatch.setattr(rag_documents, "_MAX_PADDED_CELLS", 5)
        cell = "<w:tc><w:p><w:r><w:t>x</w:t></w:r></w:p></w:tc>"
        document = docx.Document()
        table = f"<w:tbl {NAMESPACES}><w:tr>{cell * 3}</w:tr><w:tr>{cell}</w:tr></w:tbl>"
        document.element.body.insert(0, parse_xml(table))

        text = await _indexed(document, tmp_path)
        assert text.splitlines() == ["| x | x | x |", "|---|---|---|", "| x |"]

    @pytest.mark.security
    def test_markers_between_deleted_marks_are_stepped_over_once(self):
        paragraph = "<w:p><w:pPr><w:rPr><w:del/></w:rPr></w:pPr><w:r><w:t>a</w:t></w:r></w:p>"
        body = parse_xml(
            f"<w:body {NAMESPACES}>{(paragraph + '<w:proofErr/>') * 50}<w:p/></w:body>"
        )

        office_word.show_final_text(body)

        assert len(body) == 1

    async def test_paragraphs_joined_by_a_deleted_mark_are_one(self, tmp_path: Path):
        mark = "<w:pPr><w:rPr><w:del/></w:rPr></w:pPr>"
        document = docx.Document()
        _add(
            document,
            f"<w:p>{mark}{_run('The price ')}</w:p><w:p>{mark}{_run('is not ')}</w:p>"
            f"<w:p><w:pPr/>{_run('negotiable.')}</w:p>"
            f"<w:p>{mark}{_run('Before a table')}</w:p>",
        )
        _table(document, [["A"]])
        _add(document, f"<w:p>{mark}{_run('One ')}</w:p><w:p>{_run('more')}</w:p>")
        _add(document, f"<w:p>{mark}{_run('Last')}</w:p>")

        assert _chat(document) == (
            "The price is not negotiable.\nBefore a table\n\n| A |\n|---|\n\nOne more\nLast"
        )
        assert (await _indexed(document, tmp_path)).startswith("The price is not negotiable.\n\n")

    @pytest.mark.parametrize("tag", ["smartTag", "customXml", "fldSimple", "bdo", "dir"])
    async def test_text_inside_a_wrapper_is_read(self, tag: str, tmp_path: Path):
        document = docx.Document()
        _add(document, f"<w:p>{_run('No ')}<w:{tag}>{_run('1042')}</w:{tag}></w:p>")

        assert _chat(document) == "No 1042"
        assert await _indexed(document, tmp_path) == "No 1042"

    async def test_a_link_to_nowhere_keeps_its_text(self, tmp_path: Path):
        document = docx.Document()
        link = f'<w:hyperlink {nsdecls("r")} r:id="rId999">{_run("here")}</w:hyperlink>'
        _add(document, f"<w:p><w:ins>{_run('See ')}{link}</w:ins></w:p>")

        assert await _indexed(document, tmp_path) == "See here"


class TestKnowledgeBaseTables:
    async def test_a_cell_merged_down_names_every_row_and_one_merged_across_is_written_once(
        self, tmp_path: Path
    ):
        """A chunk may hold only some rows of a table, and each has to say its group."""
        document = docx.Document()
        table = _table(
            document,
            [["Offer", "", ""], ["Steel", "S235", "10"], ["", "S355", "20"], ["Bolts", "M20", ""]],
        )
        table.cell(0, 0).merge(table.cell(0, 2))
        table.cell(1, 0).merge(table.cell(2, 0))

        assert await _indexed(document, tmp_path) == (
            "| Offer |  |  |\n|---|---|---|\n| Steel | S235 | 10 |\n| Steel | S355 | 20 |\n"
            "| Bolts | M20 |  |"
        )

    async def test_a_row_with_only_the_name_of_its_group_is_kept(self, tmp_path: Path):
        document = docx.Document()
        table = _table(document, [["Offer", "Size"], ["Steel", "S235"], ["", ""], ["", ""]])
        table.cell(1, 0).merge(table.cell(2, 0))

        assert await _indexed(document, tmp_path) == (
            "| Offer | Size |\n|---|---|\n| Steel | S235 |\n| Steel |  |"
        )

    async def test_a_nested_table_and_a_cell_in_a_control_are_read(self, tmp_path: Path):
        document = docx.Document()
        table = _table(document, [["Item", "Sizes"], ["Pipe", "Stock:"]])
        _table(table.cell(1, 1), [["DN50", "4"], ["DN80", ""]])
        cell = table.cell(1, 0)._tc
        control = parse_xml(f"<w:sdt {nsdecls('w')}><w:sdtContent/></w:sdt>")
        cell.addprevious(control)
        control[0].append(cell)

        assert await _indexed(document, tmp_path) == (
            "| Item | Sizes |\n|---|---|\n| Pipe | Stock: DN50 / 4; DN80 |"
        )

    async def test_rows_are_one_width_and_a_table_without_text_is_dropped(self, tmp_path: Path):
        document = docx.Document()
        _table(document, [["", ""]])
        table = _table(document, [["A", "B"], ["one", "two"]])
        header = table.rows[0]._tr
        header.remove(header.tc_lst[1])

        assert await _indexed(document, tmp_path) == "| A |  |\n|---|---|\n| one | two |"

    @pytest.mark.security
    async def test_long_text_and_a_claimed_span_are_not_copied(self, tmp_path: Path):
        document = docx.Document()
        long = "x" * (office_word._REPEATED_MAX_CHARS + 1)
        table = _table(document, [[long, "a"], ["", "b"]])
        table.cell(0, 0).merge(table.cell(1, 0))
        table.cell(1, 1)._tc.grid_span = 50_000_000

        text = await _indexed(document, tmp_path)

        assert text.count(long) == 1
        assert text.splitlines()[2].count("|") == office_word._MAX_COLUMNS + 1


def test_the_text_of_a_paragraph_is_what_python_docx_reads() -> None:
    document = docx.Document()
    _add(
        document,
        "<w:p><w:pPr><w:jc w:val='left'/></w:pPr><w:r><w:rPr><w:b/></w:rPr><w:t>a</w:t><w:tab/>"
        "<w:ptab/><w:noBreakHyphen/><w:cr/><w:br/><w:br w:type='page'/><w:t/><w:t>b</w:t>"
        "<w:lastRenderedPageBreak/></w:r><w:bookmarkStart/><w:hyperlink><w:r><w:t>c</w:t></w:r>"
        "<w:r><w:t>d</w:t></w:r></w:hyperlink><w:r><w:t>e</w:t></w:r></w:p>",
    )
    [paragraph] = document.paragraphs
    assert office_word.paragraph_text(paragraph) == paragraph.text == "a\t\t-\n\nbcde"


@pytest.mark.security
async def test_mixed_content_is_read_in_time_that_grows_with_its_length(tmp_path: Path) -> None:
    """python-docx compares every line break and every text of a run with each other."""
    document = docx.Document()
    count = 60_000
    written = (
        f"<w:p><w:r>{'<w:br/><w:t>a</w:t>' * count}</w:r></w:p>"
        f"<w:p>{'<w:r><w:t>a</w:t></w:r><w:hyperlink/>' * count}</w:p>"
        f"{'<w:p/><w:tbl/>' * count}"
    )
    document.element.replace(
        document.element.body, parse_xml(f"<w:body {NAMESPACES}>{written}</w:body>")
    )
    started = time.process_time()
    text = await _indexed(document, tmp_path)
    assert text.count("a") == 2 * count
    assert time.process_time() - started < 15
