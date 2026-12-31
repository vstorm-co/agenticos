"""What a Word document draws rather than writes: numbers, notes, ticks, charts, equations.

None of it is text python-docx knows, so each used to be missing without a word about it.
"""

import io
from copy import deepcopy
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

import docx
import pytest
from docx.opc.packuri import PackURI
from docx.opc.part import Part
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn

from app.services import file_upload, office_word_drawn, office_word_notes
from app.services.file_upload import FileUploadService
from app.services.office_word_math import equation_text
from app.services.office_word_numbering import _formatted
from app.services.rag.documents import DocxDocumentParser
from app.workflows.nodes import _documents

pytestmark = pytest.mark.anyio

NAMESPACES = (
    f"{nsdecls('w', 'a', 'c', 'dgm', 'm', 'pic', 'r', 'wp')} "
    'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
    'xmlns:adec="http://schemas.microsoft.com/office/drawing/2017/decorative" '
    'xmlns:v="urn:schemas-microsoft-com:vml"'
)
RELATIONSHIPS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"


def _bytes(document: Any) -> bytes:
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _chat(document: Any) -> str:
    text = FileUploadService._parse_docx_content(_bytes(document), 1_000_000)
    assert isinstance(text, str)
    return text


def _workflow(document: Any) -> str:
    return _documents.docx_text(_bytes(document))


async def _indexed(document: Any, tmp_path: Path) -> str:
    path = tmp_path / "a.docx"
    path.write_bytes(_bytes(document))
    return (await DocxDocumentParser().parse(path)).pages[0].content


def _new(*paragraphs: str) -> Any:
    """A document of raw paragraphs, each given as what stands inside `w:p`."""
    document = docx.Document()
    for paragraph in paragraphs:
        _add(document.element.body, f"<w:p>{paragraph}</w:p>")
    return document


def _add(element: Any, xml: str) -> None:
    section = element.find(qn("w:sectPr"))
    for child in list(parse_xml(f"<w:body {NAMESPACES}>{xml}</w:body>")):
        if section is None:
            element.append(child)
        else:
            section.addprevious(child)


def _run(text: str) -> str:
    return f"<w:r><w:t xml:space='preserve'>{text}</w:t></w:r>"


def _relate(owner: Any, name: str, xml: str | bytes) -> str:
    """Add a part to the package and return the id `owner` refers to it by."""
    blob = xml if isinstance(xml, bytes) else xml.encode()
    part = Part(PackURI(f"/word/{name}.xml"), "application/xml", blob, owner.package)
    return owner.relate_to(part, RELATIONSHIPS + name.rstrip("0123456789"))


def _notes(document: Any, kind: str, notes: dict[int, str]) -> None:
    items = "".join(
        f'<w:{kind[:-1]} w:id="{number}">{body}</w:{kind[:-1]}>' for number, body in notes.items()
    )
    _relate(document.part, kind, f"<w:{kind} {NAMESPACES}>{items}</w:{kind}>")


def _lists(document: Any, xml: str) -> None:
    """Replace the lists of a document with raw ones."""
    root = document.part.numbering_part.element
    for child in list(root):
        root.remove(child)
    for child in list(parse_xml(f"<w:numbering {NAMESPACES}>{xml}</w:numbering>")):
        root.append(child)


def _level(
    number: int, pattern: str, style: str = "decimal", more: str = "", start: int = 1
) -> str:
    return (
        f'<w:lvl w:ilvl="{number}"><w:start w:val="{start}"/><w:numFmt w:val="{style}"/>{more}'
        f'<w:lvlText w:val="{pattern}"/></w:lvl>'
    )


def _list(name: int, *levels: str) -> str:
    return f'<w:abstractNum w:abstractNumId="{name}">{"".join(levels)}</w:abstractNum>'


def _num(name: int, abstract: int, overrides: str = "") -> str:
    return f'<w:num w:numId="{name}"><w:abstractNumId w:val="{abstract}"/>{overrides}</w:num>'


def _item(text: str, number: int | None = 1, level: int | None = 0, style: str = "") -> str:
    style = f'<w:pStyle w:val="{style}"/>' if style else ""
    own = "" if level is None else f'<w:ilvl w:val="{level}"/>'
    own += "" if number is None else f'<w:numId w:val="{number}"/>'
    own = f"<w:numPr>{own}</w:numPr>" if own else ""
    return f"<w:pPr>{style}{own}</w:pPr>{_run(text)}"


CLAUSES = _list(0, _level(0, "%1."), _level(1, "%1.%2."), _level(2, "%3)", "lowerLetter"))


class TestNumbers:
    async def test_a_clause_has_its_number_in_every_reader(self, tmp_path: Path):
        document = _new(
            _item("Parties"),
            _item("Price"),
            _item("Payment", level=1),
            _item("Penalty", level=1),
            _item("late", level=2),
            _item("Term"),
            _item("One year", level=1),
        )
        _lists(document, CLAUSES + _num(1, 0))
        expected = [
            "1. Parties",
            "2. Price",
            "2.1. Payment",
            "2.2. Penalty",
            "a) late",
            "3. Term",
            "3.1. One year",
        ]

        assert _chat(document).splitlines() == expected
        assert _workflow(document).splitlines() == expected
        assert (await _indexed(document, tmp_path)).split("\n\n") == expected

    def test_a_list_goes_on_after_other_text_and_starts_again_when_told_to(self):
        document = _new(
            _item("a"), _run("between"), _item("b"), _item("c", 2), _item("d", 2), _item("e", 3)
        )
        again = '<w:lvlOverride w:ilvl="0"><w:startOverride w:val="1"/></w:lvlOverride>'
        _lists(document, CLAUSES + _num(1, 0) + _num(2, 0, again) + _num(3, 0))

        assert _chat(document).splitlines() == ["1. a", "between", "2. b", "1. c", "2. d", "3. e"]

    def test_a_level_is_started_again_when_the_list_first_uses_it(self):
        items = ((1, 0), (1, 1), (2, 1), (2, 0), (2, 1))
        document = _new(*(_item("x", number, level) for number, level in items))
        again = '<w:lvlOverride w:ilvl="0"><w:startOverride w:val="1"/></w:lvlOverride>'
        _lists(document, CLAUSES + _num(1, 0) + _num(2, 0, again))

        assert _chat(document).split()[::2] == ["1.", "1.1.", "1.2.", "1.", "1.1."]

    def test_a_bullet_can_be_a_word(self):
        document = _new(_item("a"), _item("b", 2))
        _lists(
            document,
            _list(0, _level(0, "Note:", "bullet"))
            + _list(1, _level(0, "o", "bullet"))
            + _num(1, 0)
            + _num(2, 1),
        )

        assert _chat(document) == "Note: a\n- b"

    def test_a_list_can_redefine_a_level(self):
        document = _new(_item("a", 2))
        own = f'<w:lvlOverride w:ilvl="0">{_level(0, "Art. %1", start=7)}</w:lvlOverride>'
        _lists(document, CLAUSES + _num(2, 0, own))

        assert _chat(document) == "Art. 7 a"

    def test_a_heading_takes_its_number_from_its_style(self):
        document = _new(
            _item("One", None, None, "Heading1"),
            _item("Two", None, None, "Heading2"),
            _item("Child", None, None, "Child"),
            _item("None", 0, None, "Heading1"),
            _item("Three", None, None, "Heading1"),
        )
        numbered = '<w:numPr><w:numId w:val="1"/></w:numPr>'
        styles = document.styles.element
        for name in ("Heading1", "Heading2"):
            style = next(s for s in styles if s.get(qn("w:styleId")) == name)
            style.get_or_add_pPr().append(parse_xml(f"<w:x {NAMESPACES}>{numbered}</w:x>")[0])
        styles.append(
            parse_xml(
                f'<w:style {NAMESPACES} w:type="paragraph" w:styleId="Child">'
                '<w:name w:val="Child"/><w:basedOn w:val="Heading2"/></w:style>'
            )
        )
        levels = (
            _level(number, pattern, more=f'<w:pStyle w:val="Heading{number + 1}"/>')
            for number, pattern in enumerate(("%1", "%1.%2"))
        )
        _lists(document, _list(0, *levels) + _num(1, 0))

        assert _chat(document).splitlines() == ["1 One", "1.1 Two", "1.2 Child", "None", "2 Three"]

    def test_a_list_can_take_its_levels_from_a_list_style(self):
        document = _new(_item("a"))
        document.styles.element.append(
            parse_xml(
                f'<w:style {NAMESPACES} w:type="numbering" w:styleId="Clauses"><w:pPr><w:numPr>'
                '<w:numId w:val="2"/></w:numPr></w:pPr></w:style>'
            )
        )
        link = (
            '<w:abstractNum w:abstractNumId="5"><w:numStyleLink w:val="Clauses"/></w:abstractNum>'
        )
        _lists(document, link + CLAUSES + _num(1, 5) + _num(2, 0))

        assert _chat(document) == "1. a"

    def test_a_list_with_the_levels_of_a_style_counts_for_itself(self):
        document = _new(*(_item("x", number) for number in (2, 2, 1, 2)))
        document.styles.element.append(
            parse_xml(
                f'<w:style {NAMESPACES} w:type="numbering" w:styleId="Clauses"><w:pPr><w:numPr>'
                '<w:numId w:val="2"/></w:numPr></w:pPr></w:style>'
            )
        )
        link = (
            '<w:abstractNum w:abstractNumId="5"><w:numStyleLink w:val="Clauses"/></w:abstractNum>'
        )
        _lists(document, link + CLAUSES + _num(1, 5) + _num(2, 0))

        assert _chat(document).splitlines() == ["1. x", "2. x", "1. x", "3. x"]

    @pytest.mark.parametrize(("restart", "expected"), [("", "a)"), (0, "b)"), (1, "a)"), (2, "a)")])
    def test_a_deeper_level_starts_again_as_its_list_says(self, restart: object, expected: str):
        more = "" if restart == "" else f'<w:lvlRestart w:val="{restart}"/>'
        document = _new(_item("x", level=2), _item("y"), _item("z", level=2))
        _lists(
            document, _list(0, _level(0, "%1."), _level(2, "%3)", "lowerLetter", more)) + _num(1, 0)
        )

        assert _chat(document).splitlines()[-1] == f"{expected} z"

    @pytest.mark.parametrize(
        ("levels", "expected"),
        [
            ((0, 2, 1, 2, 1, 0), ["1", "1.1.1", "1.2", "1.2.1", "1.3", "2"]),
            ((1, 1, 0, 1), ["1.1", "1.2", "2", "2.1"]),
        ],
    )
    def test_a_level_passed_over_counts_as_begun(self, levels: tuple[int], expected: list[str]):
        # The numbers Word 16 gives these lists.
        document = _new(*(_item("x", level=level) for level in levels))
        patterns = enumerate(("%1", "%1.%2", "%1.%2.%3"))
        _lists(document, _list(0, *(_level(*pattern) for pattern in patterns)) + _num(1, 0))

        assert [line.split()[0] for line in _chat(document).splitlines()] == expected

    def test_a_level_starts_again_from_the_number_of_the_list_that_reset_it(self):
        items = ((1, 0), (1, 1), (2, 1), (2, 1), (1, 1), (1, 0), (2, 1))
        document = _new(*(_item("x", number, level) for number, level in items))
        five = '<w:lvlOverride w:ilvl="1"><w:startOverride w:val="5"/></w:lvlOverride>'
        levels = _level(0, "%1"), _level(1, "%1.%2")
        _lists(document, _list(0, *levels) + _num(1, 0) + _num(2, 0, five))

        assert _chat(document).split()[::2] == ["1", "1.1", "1.5", "1.6", "1.7", "2", "2.1"]

    def test_legal_numbering_writes_every_number_in_digits(self):
        document = _new(_item("a"), _item("b", level=1))
        levels = _level(0, "%1", "upperRoman"), _level(1, "%1.%2", more="<w:isLgl/>")
        _lists(document, _list(0, *levels) + _num(1, 0))

        assert _chat(document).splitlines() == ["I a", "1.1 b"]

    def test_legal_numbering_keeps_a_leading_zero(self):
        document = _new(_item("a"), _item("b", level=1))
        levels = (
            _level(0, "Article %1.", "upperRoman"),
            _level(1, "Section %1.%2", "decimalZero", "<w:isLgl/>"),
        )
        _lists(document, _list(0, *levels) + _num(1, 0))

        assert _chat(document).splitlines() == ["Article I. a", "Section 1.01 b"]

    def test_a_numbered_column_with_no_text_shows_its_numbers(self):
        document = docx.Document()
        table = document.add_table(2, 2)
        for row, name in zip(table.rows, ("beam", "sheet"), strict=True):
            row.cells[0].paragraphs[0].style = "List Number"
            row.cells[1].text = name

        assert _chat(document).splitlines() == ["| 1. | beam |", "|---|---|", "| 2. | sheet |"]

    def test_a_deleted_row_is_not_counted(self):
        document = docx.Document()
        table = document.add_table(3, 1)
        for row, name in zip(table.rows, "abc", strict=True):
            row.cells[0].paragraphs[0].style = "List Number"
            row.cells[0].paragraphs[0].add_run(name)
        table.rows[1]._tr.get_or_add_trPr().append(parse_xml(f"<w:del {NAMESPACES}/>"))

        assert _chat(document).splitlines() == ["| 1. a |", "|---|", "| 2. c |"]

    @pytest.mark.parametrize(
        "between",
        ['<w:moveFromRangeEnd w:id="1"/>', '<w:bookmarkEnd w:id="1"/><w:proofErr/>', ""],
    )
    def test_a_deleted_item_leaves_no_number(self, between: str):
        document = docx.Document()
        gone = _item("gone").replace("</w:pPr>", "<w:rPr><w:del/></w:rPr></w:pPr><w:del>")
        _add(
            document.element.body,
            f"<w:p>{_item('one')}</w:p><w:p>{gone}</w:del></w:p>{between}<w:p>{_item('two')}</w:p>",
        )
        _lists(document, CLAUSES + _num(1, 0))

        assert _chat(document).splitlines() == ["1. one", "2. two"]

    def test_a_deleted_item_before_a_table_or_last_in_a_cell_leaves_no_number(self):
        mark = "<w:rPr><w:del/></w:rPr></w:pPr>"
        gone = f"<w:p>{_item('').split('<w:r>')[0].replace('</w:pPr>', mark)}</w:p>"
        plain = f"<w:p><w:pPr>{mark}</w:p>"
        document = docx.Document()
        cell = f"<w:tc><w:p>{_item('one')}</w:p>{gone}</w:tc><w:tc>{plain}</w:tc>"
        cell += "<w:tc><w:p><w:r><w:t>kept</w:t></w:r></w:p></w:tc>"
        kept = f"<w:p><w:pPr>{mark}{_run('whole')}</w:p>"
        _add(
            document.element.body,
            f"{gone}{kept}<w:tbl><w:tr>{cell}</w:tr></w:tbl><w:p>{_item('two')}</w:p>",
        )
        _lists(document, CLAUSES + _num(1, 0))

        assert _chat(document) == "whole\n\n| 1. one |  | kept |\n|---|---|---|\n\n2. two"

    def test_an_empty_deleted_item_before_a_table_leaves_no_number(self):
        gone = _item("").split("<w:r>")[0].replace("</w:pPr>", "<w:rPr><w:del/></w:rPr></w:pPr>")
        cell = f"<w:tc><w:p>{_run('x')}</w:p></w:tc>"
        document = docx.Document()
        _add(
            document.element.body,
            f"<w:p>{gone}</w:p><w:tbl><w:tr>{cell}</w:tr></w:tbl><w:p>{_item('one')}</w:p>",
        )
        _lists(document, CLAUSES + _num(1, 0))

        assert _chat(document) == "| x |\n|---|\n\n1. one"

    @pytest.mark.parametrize(("vanish", "expected"), [("", "1. a"), ("<w:vanish/>", "a")])
    def test_the_default_style_can_number_every_paragraph(self, vanish: str, expected: str):
        document = _new(_run("a"))
        _lists(document, CLAUSES + _num(1, 0))
        style = document.styles["Normal"].element
        for child in style.findall(qn("w:pPr")) + style.findall(qn("w:rPr")):
            style.remove(child)
        for xml in (
            f'<w:pPr {NAMESPACES}><w:numPr><w:numId w:val="1"/></w:numPr></w:pPr>',
            f"<w:rPr {NAMESPACES}>{vanish}</w:rPr>",
        ):
            style.append(parse_xml(xml))

        assert _chat(document) == expected

    def test_what_the_reader_writes_is_not_counted_in_a_list(self):
        """The default style numbers every paragraph, but only those the document has."""
        document = _with_chart(
            _series("Sofia", "", f"<c:val>{_cache('numCache', [5])}</c:val>"), title="Sales"
        )
        cited = '<w:r><w:footnoteReference w:id="2"/></w:r>'
        _add(document.element.body, f"<w:p>{_run('b')}{cited}</w:p><w:p/><w:p>{_run('d')}</w:p>")
        _notes(document, "footnotes", {2: f"<w:p>{_item('Net')}</w:p>"})
        _lists(document, CLAUSES + _num(1, 0))
        style = document.styles["Normal"].element
        for child in style.findall(qn("w:pPr")):
            style.remove(child)
        style.append(
            parse_xml(f'<w:pPr {NAMESPACES}><w:numPr><w:numId w:val="1"/></w:numPr></w:pPr>')
        )

        lines = _chat(document).splitlines()
        assert "[Chart: Sales]" in lines and "|  | 5 |" in lines
        assert [line for line in lines if line[:1].isdigit()] == ["1. ", "2. b[^1]", "3. ", "4. d"]

    def test_a_document_that_defines_no_lists(self):
        document = _new(_item("a"))
        part = document.part
        for name, relationship in list(part.rels.items()):
            if relationship.reltype == RELATIONSHIPS + "numbering":
                del part.rels[name]

        assert _chat(document) == "a"

    def test_a_number_under_a_merged_cell_is_not_counted(self):
        document = docx.Document()
        table = document.add_table(3, 2)
        for row, name in zip(table.rows, "xyz", strict=True):
            row.cells[0].paragraphs[0].style = "List Number"
            row.cells[1].text = name
        for row, merge in zip(table.rows, ("restart", "continue"), strict=False):
            row.cells[0]._tc.get_or_add_tcPr().append(
                parse_xml(f'<w:vMerge {NAMESPACES} w:val="{merge}"/>')
            )

        assert _chat(document).splitlines()[2:] == ["|  | y |", "| 2. | z |"]

    def test_the_lists_of_a_text_box_count_apart(self):
        inner = f"<w:p>{_item('box')}</w:p>" * 2
        box = f"<w:r><w:pict><v:textbox><w:txbxContent>{inner}</w:txbxContent></v:textbox></w:pict></w:r>"
        document = _new(_item("one"), _item("two") + box, _item("three"))
        _lists(document, CLAUSES + _num(1, 0))

        assert _chat(document).splitlines() == ["1. one", "2. two", "1. box", "2. box", "3. three"]

    @pytest.mark.parametrize("by_style", [True, False])
    def test_a_hidden_item_takes_no_number(self, by_style: bool):
        vanish = "<w:rPr><w:vanish/></w:rPr>"
        hidden = _item("hidden", style="Hidden" if by_style else "")
        if not by_style:
            hidden = hidden.replace("</w:pPr>", f"{vanish}</w:pPr>").replace(
                "<w:r>", f"<w:r>{vanish}"
            )
        shown = _item("shown", style="Hidden").replace(
            "<w:r>", '<w:r><w:rPr><w:vanish w:val="0"/></w:rPr>'
        )
        document = _new(_item("one"), hidden, shown, _item("three"))
        document.styles.element.append(
            parse_xml(
                f'<w:style {NAMESPACES} w:type="paragraph" w:styleId="Hidden">{vanish}</w:style>'
            )
        )
        _lists(document, CLAUSES + _num(1, 0))

        assert _chat(document).splitlines() == ["1. one", "hidden", "2. shown", "3. three"]

    def test_an_empty_paragraph_that_ends_a_section_takes_no_number(self):
        ends = _item("").split("<w:r>")[0].replace("</w:pPr>", "<w:sectPr/></w:pPr>")
        document = _new(_item("one"), ends, _item("two"))
        _lists(document, CLAUSES + _num(1, 0))

        assert _chat(document).splitlines() == ["1. one", "2. two"]

    @pytest.mark.parametrize("fault", ["type", "twice"])
    def test_styles_that_cannot_be_read_cost_only_the_numbers_they_give(self, fault: str):
        document = _new(_item("one"))
        _lists(document, CLAUSES + _num(1, 0))
        styles = document.part._styles_part
        if fault == "type":
            styles._content_type = "application/xml"
        else:
            document.part.rels.add_relationship(RELATIONSHIPS + "styles", styles, "rIdAgain")

        assert _chat(document) == "1. one"

    def test_a_bullet_is_a_dash_and_a_header_is_numbered_too(self):
        document = docx.Document()
        document.add_paragraph("point", style="List Bullet")
        document.sections[0].header.paragraphs[0].style = "List Bullet"
        document.sections[0].header.paragraphs[0].add_run("top")

        assert _chat(document) == "- top\n\n- point"

    @pytest.mark.security
    def test_numbering_a_file_states_wrongly_costs_only_the_number(self):
        document = _new(
            _item("gone", 9),
            _item("deep", level=9),
            _item("bare", 3, 0),
            _item("long", 4),
            _item("loop", None, None, "A"),
        )
        for name, other in ("AB", "BA"):
            document.styles.element.append(
                parse_xml(
                    f'<w:style {NAMESPACES} w:type="paragraph" w:styleId="{name}">'
                    f'<w:basedOn w:val="{other}"/></w:style>'
                )
            )
        document.styles.element.append(parse_xml(f"<w:style {NAMESPACES}/>"))
        bad = (
            '<w:lvl w:ilvl="x"/>'
            + _level(12, "%1")
            + '<w:lvl w:ilvl="0"><w:start w:val="-"/></w:lvl>'
        )
        override = '<w:lvlOverride w:ilvl="99"><w:startOverride w:val="1"/></w:lvlOverride>'
        _lists(
            document,
            CLAUSES
            + _list(1, bad)
            + _list(2, _level(0, "y" * 5000))
            + _num(1, 0)
            + _num(3, 1, override)
            + _num(4, 2)
            + _num(5, 77),
        )

        assert _chat(document).splitlines() == ["gone", "deep", "bare", f"{'y' * 60} long", "loop"]

    @pytest.mark.parametrize(
        ("number", "style", "expected"),
        [
            (5, "none", ""),
            (5, "decimalZero", "05"),
            (1994, "lowerRoman", "mcmxciv"),
            (4, "upperRoman", "IV"),
            (5000, "upperRoman", "5000"),
            (28, "lowerLetter", "bb"),
            (3, "upperLetter", "C"),
            (0, "upperLetter", "0"),
            (999_999_999, "lowerLetter", "999999999"),
            (7, "russianLower", "ж"),
            (2, "russianUpper", "Б"),
            (26, "russianLower", "ы"),
            (5, "bullet", ""),
            (6, "chicago", "6"),
        ],
    )
    def test_each_style_of_number(self, number: int, style: str, expected: str):
        assert _formatted(number, style) == expected


class TestNotes:
    async def test_a_note_follows_the_paragraph_that_cites_it(self, tmp_path: Path):
        document = _new(
            _run("Price")
            + '<w:r><w:footnoteReference w:id="2"/></w:r>'
            + _run(" net")
            + '<w:r><w:endnoteReference w:id="1"/></w:r><w:r><w:footnoteReference w:id="3"/></w:r>',
            _run("Next"),
        )
        _notes(
            document,
            "footnotes",
            {
                0: "<w:p/>",
                2: f"<w:p>{_run('Without')}</w:p><w:p>{_run('VAT')}</w:p>",
                3: f"<w:p>{_run('EUR')}</w:p>",
            },
        )
        _notes(document, "endnotes", {1: f"<w:p>{_run('Last')}</w:p>"})
        expected = ["Price[^1] net[^i][^2]", "[^1]: Without VAT", "[^2]: EUR", "[^i]: Last", "Next"]

        assert _chat(document).splitlines() == expected
        assert _workflow(document).splitlines() == expected
        assert (await _indexed(document, tmp_path)).split("\n\n") == expected

    def test_a_note_cited_in_a_table_follows_the_table(self):
        document = docx.Document()
        cell = document.add_table(1, 1).cell(0, 0)
        _add(cell._tc, f"<w:p>{_run('980')}<w:r><w:footnoteReference w:id='1'/></w:r></w:p>")
        document.add_paragraph("After")
        _notes(document, "footnotes", {1: f"<w:p>{_run('per ton')}</w:p>"})

        assert _chat(document) == "| 980[^1] |\n|---|\n\n[^1]: per ton\nAfter"

    @pytest.mark.security
    def test_a_note_is_written_once_however_often_it_is_cited(self):
        reference = '<w:r><w:footnoteReference w:id="1"/></w:r>'
        document = _new(reference * 3, '<w:r><w:footnoteReference w:id="8"/></w:r>')
        _notes(document, "footnotes", {1: f"<w:p>{_run('note')}</w:p>"})

        assert _chat(document) == "[^1][^1][^1]\n[^1]: note\n[^2]"

    def test_a_mark_of_its_own_takes_no_number(self):
        own = '<w:r><w:footnoteReference w:customMarkFollows="1" w:id="{}"/>{}</w:r>'
        document = _new(
            '<w:r><w:footnoteReference w:id="1"/></w:r>'
            + own.format(2, "<w:t>**</w:t>")
            + own.format(3, "")
            + '<w:r><w:footnoteReference w:id="4"/></w:r>'
        )
        _notes(document, "footnotes", {n: f"<w:p>{_run(f'n{n}')}</w:p>" for n in range(1, 5)})

        assert _chat(document) == "[^1][^**][^*][^2]\n[^1]: n1\n[^**]: n2\n[^*]: n3\n[^2]: n4"

    def test_a_mark_of_its_own_is_only_what_follows_the_reference(self):
        mark = '<w:footnoteReference w:customMarkFollows="1" w:id="{}"/><w:t>{}</w:t>'
        document = _new(f"<w:r><w:t>Price</w:t>{mark.format(1, '*')}{mark.format(2, '**')}</w:r>")
        _notes(document, "footnotes", {n: f"<w:p>{_run(f'n{n}')}</w:p>" for n in (1, 2)})

        assert _chat(document) == "Price[^*][^**]\n[^*]: n1\n[^**]: n2"

    def test_a_mark_too_long_for_one_is_text(self):
        words = "a whole sentence"
        document = _new(
            f'<w:r><w:footnoteReference w:customMarkFollows="1" w:id="1"/><w:t>{words}</w:t></w:r>'
        )
        _notes(document, "footnotes", {1: f"<w:p>{_run('n')}</w:p>"})

        assert _chat(document) == f"[^*]{words}\n[^*]: n"

    def test_a_note_of_a_deleted_row_is_gone(self):
        rows = "".join(
            f"<w:tr>{mark}<w:tc><w:p>{_run(f'c{n}')}"
            f'<w:r><w:footnoteReference w:id="{n}"/></w:r></w:p></w:tc></w:tr>'
            for n, mark in ((1, "<w:trPr><w:del/></w:trPr>"), (2, ""))
        )
        document = docx.Document()
        _add(document.element.body, f"<w:tbl>{rows}</w:tbl>")
        _notes(document, "footnotes", {n: f"<w:p>{_run(f'n{n}')}</w:p>" for n in (1, 2)})

        text = _chat(document)
        assert "| c2[^1] |" in text
        assert "[^1]: n2" in text
        assert "n1" not in text

    def test_the_lists_in_notes_are_numbered(self):
        document = _new('<w:r><w:footnoteReference w:id="1"/></w:r>')
        _notes(document, "footnotes", {1: f"<w:p>{_item('i')}</w:p><w:p>{_item('j')}</w:p>"})
        _lists(document, CLAUSES + _num(1, 0))

        assert _chat(document) == "[^1]\n[^1]: 1. i 2. j"

    def test_malformed_notes_do_not_cost_the_body(self):
        document = _new(_run("Body") + '<w:r><w:footnoteReference w:id="1"/></w:r>')
        _relate(document.part, "footnotes", b"<broken")

        assert _chat(document) == "Body[^1]"

    async def test_only_the_chat_reads_comments(self, tmp_path: Path):
        document = docx.Document()
        paragraph = document.add_paragraph("980 EUR")
        document.add_comment(paragraph.runs, text="can go lower", author="Ivan")
        document.add_comment(paragraph.runs, text="ask", author="")
        document.add_comment(paragraph.runs, text="", author="Empty")

        text = _chat(document)
        assert "[Comment by Ivan: can go lower]" in text
        assert "[Comment: ask]" in text
        assert "Empty" not in text
        assert _workflow(document) == "980 EUR"
        fetched = await file_upload.extract_text(_bytes(document), "", "a.docx")
        assert fetched == "980 EUR"
        assert await _indexed(document, tmp_path) == "980 EUR"


def _checkbox(state: str) -> str:
    return (
        f'<w:r><w:fldChar w:fldCharType="begin"><w:ffData><w:checkBox>{state}</w:checkBox>'
        "</w:ffData></w:fldChar></w:r>"
    )


class TestForms:
    @pytest.mark.parametrize(
        ("state", "expected"),
        [
            ("<w:checked/>", "☒"),
            ('<w:default w:val="1"/>', "☒"),
            ('<w:default w:val="1"/><w:checked w:val="0"/>', "☐"),
            ("", "☐"),
        ],
    )
    def test_an_older_check_box_shows_its_state(self, state: str, expected: str):
        assert _chat(_new(_checkbox(state) + _run(" yes"))) == f"{expected} yes"

    @pytest.mark.parametrize(
        ("choice", "expected"),
        [
            ('<w:result w:val="1"/>', "Ruse"),
            ('<w:default w:val="1"/>', "Ruse"),
            ("", "Sofia"),
            ('<w:result w:val="7"/>', ""),
        ],
    )
    def test_an_older_list_shows_the_entry_picked(self, choice: str, expected: str):
        entries = '<w:listEntry w:val="Sofia"/><w:listEntry w:val="Ruse"/>'
        field = f"<w:ffData><w:ddList>{choice}{entries}</w:ddList></w:ffData>"
        field = f'<w:r><w:fldChar w:fldCharType="begin">{field}</w:fldChar></w:r>'

        assert _chat(_new(_run("In ") + field)).strip() == f"In {expected}".strip()

    @pytest.mark.parametrize(("result", "expected"), [("Ruse", "In Ruse."), ("", "In Ruse.")])
    def test_a_list_that_stores_what_it_shows_is_not_said_twice(self, result: str, expected: str):
        entries = '<w:listEntry w:val="Sofia"/><w:listEntry w:val="Ruse"/>'
        data = f'<w:ffData><w:ddList><w:result w:val="1"/>{entries}</w:ddList></w:ffData>'
        mark = '<w:r><w:fldChar w:fldCharType="{}">{}</w:fldChar></w:r>'
        field = mark.format("begin", data) + mark.format("separate", "")
        field += (_run(result) if result else "") + mark.format("end", "")

        assert _chat(_new(_run("In ") + field + _run("."))) == expected

    def test_a_list_that_stores_what_it_shows_in_its_own_run_is_not_said_twice(self):
        entries = '<w:listEntry w:val="Sofia"/><w:listEntry w:val="Ruse"/>'
        data = f'<w:ffData><w:ddList><w:result w:val="1"/>{entries}</w:ddList></w:ffData>'
        mark = '<w:fldChar w:fldCharType="{}">{}</w:fldChar>'
        begin, separate, end = (
            mark.format(*part) for part in (("begin", data), ("separate", ""), ("end", ""))
        )

        for result in ("<w:t>Ruse</w:t>", ""):
            assert _chat(_new(f"<w:r>{begin}{separate}{result}{end}</w:r>")) == "Ruse"

    def test_a_field_with_no_run_of_its_own_and_words_before_its_result(self):
        entry = '<w:ddList><w:listEntry w:val="Ruse"/></w:ddList>'
        begin = f'<w:fldChar w:fldCharType="begin"><w:ffData>{entry}</w:ffData></w:fldChar>'
        end = '<w:r><w:fldChar w:fldCharType="end"/></w:r>'

        assert _chat(_new(begin)) == "Ruse"
        assert _chat(_new(f"<w:r>{begin}</w:r>{_run(' or')}{end}")) == "Ruse or"

    def test_a_symbol_outside_every_paragraph_is_passed_over(self):
        document = _new(_run("a"))
        _add(document.element.body, '<w:sym w:font="Arial" w:char="2264"/>')

        assert _chat(document) == "a"

    def test_a_text_field_is_not_said_twice(self):
        field = "<w:ffData><w:textInput/></w:ffData>"
        field = f'<w:r><w:fldChar w:fldCharType="begin">{field}</w:fldChar></w:r>'

        assert _chat(_new(field + _run("typed"))) == "typed"

    @pytest.mark.parametrize(
        ("font", "code", "expected"),
        [
            ("Wingdings", "F0FE", "☑"),
            ("Wingdings", "00A8", "☐"),
            ("Wingdings 2", "F052", "☑"),
            ("Symbol", "F0B1", "±"),
            ("Symbol", "F001", ""),
            ("Arial", "2264", "≤"),
            ("Webdings", "F041", ""),
            ("Arial", "bad!", ""),
        ],
    )
    def test_a_symbol_is_the_character_it_shows(self, font: str, code: str, expected: str):
        symbol = f'<w:r><w:sym w:font="{font}" w:char="{code}"/></w:r>'

        assert _chat(_new(_run("a") + symbol + _run("b"))) == f"a{expected}b"


def _picture(description: str = "", more: str = "") -> str:
    return (
        f'<w:drawing><wp:inline><wp:docPr id="1" name="x" {description}>{more}</wp:docPr>'
        "<a:graphic><a:graphicData><pic:pic><pic:blipFill><a:blip/></pic:blipFill></pic:pic>"
        "</a:graphicData></a:graphic></wp:inline></w:drawing>"
    )


class TestPictures:
    async def test_a_picture_is_marked_where_it_stands(self, tmp_path: Path):
        document = _new(
            _run("See ") + f"<w:r>{_picture('descr="a crane"')}</w:r>" + _run(" here"),
            f"<w:r>{_picture()}</w:r>",
        )

        assert _chat(document) == "See [Image: a crane] here\n[Image]"
        # A chunk of nothing but a mark would be searched and cited.
        assert await _indexed(document, tmp_path) == "See [Image: a crane] here"

    def test_a_picture_written_for_two_versions_is_named_once(self):
        old = '<w:pict><v:shape alt="old"><v:imagedata/></v:shape></w:pict>'
        both = (
            f'<w:r><mc:AlternateContent><mc:Choice Requires="x">{_picture("descr='new'")}</mc:Choice>'
            f"<mc:Fallback>{old}</mc:Fallback></mc:AlternateContent></w:r>"
        )

        assert _chat(_new(both, f"<w:r>{old}</w:r>")) == "[Image: new]\n[Image: old]"

    def test_a_shape_a_line_and_a_decoration_are_not_pictures(self):
        decorative = "<a:extLst><a:ext><adec:decorative val='1'/></a:ext></a:extLst>"
        document = _new(
            f"<w:r>{_picture(more=decorative)}</w:r>"
            "<w:r><w:pict><v:rect/></w:pict></w:r><w:r><w:drawing/></w:r>" + _run("text")
        )

        assert _chat(document) == "text"

    async def test_a_drawing_that_is_no_picture_keeps_its_description(self, tmp_path: Path):
        newer = 'xmlns:cx="http://schemas.microsoft.com/office/drawing/2014/chartex"'
        drawing = '<w:r><w:drawing><wp:docPr id="1" name="x" {}/>{}</w:drawing></w:r>'
        both = "<w:r><mc:AlternateContent><mc:Choice>{}</mc:Choice><mc:Fallback>{}</mc:Fallback></mc:AlternateContent></w:r>"
        chart = (
            drawing.format("", f"<cx:chart {newer}/>").removeprefix("<w:r>").removesuffix("</w:r>")
        )
        document = _new(
            drawing.format('descr="Plan of hall 3"', ""),
            drawing.format('descr="Bridge"', f"<cx:chart {newer}/>"),
            both.format(chart, _picture()),
        )
        expected = ["[Image: Plan of hall 3]", "[Chart: Bridge]", "[Chart]"]

        assert _chat(document).splitlines() == expected
        assert (await _indexed(document, tmp_path)).split("\n\n") == expected

    def test_pictures_of_a_group_keep_their_descriptions(self):
        group = 'xmlns:wpg="http://schemas.microsoft.com/office/word/2010/wordprocessingGroup"'
        pictures = "".join(
            f'<pic:pic {nsdecls("pic")}><pic:cNvPr id="1" name="x" descr="{name}"/></pic:pic>'
            for name in ("Beam", "Plate")
        )
        drawing = f"<w:drawing><wpg:wgp {group}>{pictures}</wpg:wgp></w:drawing>"

        assert _chat(_new(f"<w:r>{drawing}</w:r>")) == "[Image: Beam; Plate]"

    def test_a_version_inside_a_version_does_not_cost_the_document(self):
        inner = "<mc:AlternateContent><mc:Fallback><w:t>z</w:t></mc:Fallback></mc:AlternateContent>"
        box = f"<w:pict><v:textbox><w:txbxContent><w:p>{_run('box')}</w:p></w:txbxContent></v:textbox></w:pict>"
        nested = f"<w:r><mc:AlternateContent><mc:Choice>{box}</mc:Choice>{inner}</mc:AlternateContent></w:r>"

        assert _chat(_new(_run("hello") + nested)) == "hello\nbox"

    def test_a_phonetic_guide_keeps_the_words_it_is_written_over(self):
        guide = f"<w:rt>{_run('rt')}</w:rt><w:rubyBase>{_run('BASE')}</w:rubyBase>"

        assert (
            _chat(_new(_run("A") + f"<w:r><w:ruby>{guide}</w:ruby></w:r>" + _run("Z"))) == "ABASEZ"
        )

    def test_a_long_description_is_cut(self):
        assert len(_chat(_new(f"<w:r>{_picture(f'descr="{"x" * 5000}"')}</w:r>"))) < 520

    def test_a_watermark_of_a_footer_opens_the_text_too(self):
        document = _new(_run("body"))
        paragraph = document.sections[0].footer.paragraphs[0]._p
        _add(
            paragraph, '<w:r><w:pict><v:shape><v:textpath string="DRAFT"/></v:shape></w:pict></w:r>'
        )

        assert _chat(document).split("\n\n") == ["[Watermark: DRAFT]", "body"]

    async def test_a_watermark_opens_the_text_and_a_logo_is_passed_over(self, tmp_path: Path):
        document = _new(_run("Body"))
        mark = '<w:r><w:pict><v:shape><v:textpath string="DRAFT"/></v:shape></w:pict></w:r>'
        _add(
            document.sections[0].header._element,
            f"<w:p>{mark}<w:r>{_picture()}</w:r>{_run('Top')}</w:p>",
        )

        assert _chat(document) == "[Watermark: DRAFT]\n\nTop\n\nBody"
        assert _workflow(document).startswith("[Watermark: DRAFT]\n\n")
        assert await _indexed(document, tmp_path) == "[Watermark: DRAFT]\n\nBody"

    def test_word_art_in_the_body_is_text(self):
        art = '<w:r><w:pict><v:shape><v:textpath string="Sale"/></v:shape></w:pict></w:r>'

        assert _chat(_new(art)) == "Sale"


def _cache(kind: str, values: list[object], style: str = "General") -> str:
    points = "".join(
        f'<c:pt idx="{position}"><c:v>{value}</c:v></c:pt>' for position, value in enumerate(values)
    )
    return f"<c:{kind}><c:formatCode>{style}</c:formatCode>{points}</c:{kind}>"


def _series(name: str, categories: str, values: str) -> str:
    label = f"<c:tx><c:strRef><c:strCache><c:pt idx='0'><c:v>{name}</c:v></c:pt></c:strCache></c:strRef></c:tx>"
    return f"<c:ser>{label if name else ''}{categories}{values}</c:ser>"


def _with_chart(*series: str, title: str = "Sales", times: int = 1) -> Any:
    document = docx.Document()
    heading = f"<c:title><a:p><a:r><a:t>{title}</a:t></a:r></a:p></c:title>" if title else ""
    name = _relate(
        document.part,
        "chart1",
        f"<c:chartSpace {NAMESPACES}><c:chart>{heading}{''.join(series)}</c:chart></c:chartSpace>",
    )
    drawing = f'<w:r><w:drawing><c:chart r:id="{name}"/></w:drawing></w:r>'
    _add(document.element.body, f"<w:p>{drawing}</w:p>" * times)
    return document


class TestCharts:
    async def test_a_chart_is_a_table_of_its_figures(self, tmp_path: Path):
        categories = f"<c:cat>{_cache('strCache', ['2025', '2026'])}</c:cat>"
        document = _with_chart(
            _series("Steel", categories, f"<c:val>{_cache('numCache', [0.1 + 0.2, 7])}</c:val>"),
            _series("Iron", categories, f"<c:val>{_cache('numCache', [0.125], '0.0%')}</c:val>"),
        )
        expected = (
            "[Chart: Sales]\n\n|  | Steel | Iron |\n|---|---|---|\n"
            "| 2025 | 0.3 | 12.5% |\n| 2026 | 7 |  |"
        )

        assert _chat(document) == expected
        assert _workflow(document).strip() == expected
        assert await _indexed(document, tmp_path) == expected

    def test_dates_and_levels_of_categories(self):
        dates = f"<c:cat>{_cache('numCache', [46022], 'dd.mm.yyyy')}</c:cat>"
        values = f"<c:val>{_cache('numCache', ['n/a'])}</c:val>"
        assert "| 2025-12-31 | n/a |" in _chat(_with_chart(_series("", dates, values)))

        levels = "".join(
            f"<c:lvl>{points}</c:lvl>"
            for points in (
                "".join(f"<c:pt idx='{n}'><c:v>Q{n % 2 + 1}</c:v></c:pt>" for n in range(4)),
                "<c:pt idx='1'><c:v>2025</c:v></c:pt><c:pt idx='x'><c:v>no</c:v></c:pt><c:pt idx='2'><c:v>2026</c:v></c:pt>",
            )
        )
        nested = f"<c:cat><c:multiLvlStrCache>{levels}</c:multiLvlStrCache></c:cat>"
        text = _chat(_with_chart(_series("", nested, values)))
        assert [line.split(" | ")[0] for line in text.splitlines()[4:]] == [
            "| Q1",
            "| 2025 / Q2",
            "| 2026 / Q1",
            "| 2026 / Q2",
        ]

    def test_a_scatter_chart_keeps_the_pairs_of_each_series(self):
        document = _with_chart(
            *(
                _series(
                    name,
                    f"<c:xVal>{_cache('numCache', [x])}</c:xVal>",
                    f"<c:yVal>{_cache('numCache', [y])}</c:yVal>",
                )
                for name, x, y in (("A", 1, 2), ("B", 3, 4))
            ),
            title="",
        )

        assert (
            _chat(document)
            == "[Chart]\n\n|  | x | y |\n|---|---|---|\n| A | 1 | 2 |\n| B | 3 | 4 |"
        )

    def test_two_charts_of_one_paragraph_keep_their_order(self):
        document = docx.Document()
        drawings = ""
        for number, value in ((1, 10), (2, 77)):
            series = _series("EUR", "", f"<c:val>{_cache('numCache', [value])}</c:val>")
            heading = f"<c:title><a:p><a:r><a:t>Y{number}</a:t></a:r></a:p></c:title>"
            name = _relate(
                document.part,
                f"chart{number}",
                f"<c:chartSpace {NAMESPACES}><c:chart>{heading}{series}</c:chart></c:chartSpace>",
            )
            drawings += f'<w:r><w:drawing><c:chart r:id="{name}"/></w:drawing></w:r>'
        _add(document.element.body, f"<w:p>{drawings}</w:p>")

        lines = [line for line in _chat(document).splitlines() if line]
        assert lines[0::4] == ["[Chart: Y1]", "[Chart: Y2]"]
        assert lines[3::4] == ["|  | 10 |", "|  | 77 |"]

    @pytest.mark.parametrize(
        ("kind", "value", "style", "expected"),
        [
            ("strCache", "2.10", "General", "2.10"),
            ("strCache", "007", "General", "007"),
            ("numCache", "0.125", "0.0%", "12.5%"),
            ("numCache", "12.5", '0.0"%"', "12.5%"),
            ("numCache", "12.5", "0.0\\%", "12.5%"),
            ("numCache", "1.5", "[h]:mm", "36:00:00"),
        ],
    )
    def test_a_value_is_written_as_the_chart_shows_it(
        self, kind: str, value: str, style: str, expected: str
    ):
        categories = f"<c:cat>{_cache(kind, [value], escape(style))}</c:cat>"
        chart = _with_chart(_series("", categories, f"<c:val>{_cache('numCache', [1])}</c:val>"))

        assert f"| {expected} | 1 |" in _chat(chart)

    def test_dates_counted_from_1904(self):
        dates = f"<c:cat>{_cache('numCache', [42369], 'yyyy-mm-dd')}</c:cat>"
        values = f"<c:val>{_cache('numCache', [5])}</c:val>"
        document = docx.Document()
        name = _relate(
            document.part,
            "chart1",
            f'<c:chartSpace {NAMESPACES}><c:date1904 val="1"/>'
            f"<c:chart>{_series('', dates, values)}</c:chart></c:chartSpace>",
        )
        drawing = f'<w:p><w:r><w:drawing><c:chart r:id="{name}"/></w:drawing></w:r></w:p>'
        _add(document.element.body, drawing)

        assert "| 2020-01-01 | 5 |" in _chat(document)

    @pytest.mark.security
    def test_series_inside_series_are_read_once(self):
        nested = _series("in", "", f"<c:val>{_cache('numCache', [7])}</c:val>")
        outer = _series(
            "out", f"<c:cat>{nested}</c:cat>", f"<c:val>{_cache('numCache', [5])}</c:val>"
        )

        assert _chat(_with_chart(outer)).splitlines()[2:] == ["|  | out |", "|---|---|", "|  | 5 |"]

    def test_a_chart_of_a_deleted_row_leaves_the_figures_to_the_one_that_is_shown(self):
        document = _with_chart(_series("", "", f"<c:val>{_cache('numCache', [77])}</c:val>"))
        paragraph = document.element.body[0]
        row = parse_xml(
            f"<w:tbl {NAMESPACES}><w:tr><w:trPr><w:del/></w:trPr><w:tc/></w:tr></w:tbl>"
        )
        row[0][1].append(deepcopy(paragraph))
        paragraph.addprevious(row)

        assert "|  | 77 |" in _chat(document)

    @pytest.mark.parametrize("place", ["header", "footnote"])
    def test_a_deleted_row_outside_the_body_leaves_the_figures_too(self, place: str):
        chart = (
            f"<c:chartSpace {NAMESPACES}><c:chart>"
            f"{_series('', '', f'<c:val>{_cache("numCache", [77])}</c:val>')}"
            "</c:chart></c:chartSpace>"
        )
        drawing = '<w:p><w:r><w:drawing><c:chart r:id="{}"/></w:drawing></w:r></w:p>'
        rows = (
            f"<w:tbl><w:tr><w:trPr><w:del/></w:trPr><w:tc>{drawing}</w:tc></w:tr></w:tbl>{drawing}"
        )
        if place == "header":
            document = docx.Document()
            header = document.sections[0].header
            _add(header._element, rows.replace("{}", _relate(header.part, "chart1", chart)))
        else:
            document = _new('<w:r><w:footnoteReference w:id="1"/></w:r>')
            _notes(document, "footnotes", {1: rows.replace("{}", "rId1")})
            notes = next(
                relationship.target_part
                for relationship in document.part.rels.values()
                if relationship.reltype.endswith("/footnotes")
            )
            assert _relate(notes, "chart1", chart) == "rId1"

        assert "77" in _chat(document)

    @pytest.mark.security
    def test_notes_that_nothing_cites_are_not_read(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setattr(office_word_notes.Notes, "_stored", lambda *_: pytest.fail("read"))

        assert _chat(_new(_run("Body"))) == "Body"

    def test_a_note_the_file_does_not_hold_leaves_its_mark(self):
        assert _chat(_new('<w:r><w:footnoteReference w:id="1"/></w:r>')) == "[^1]"

    def test_a_bubble_chart_keeps_its_sizes(self):
        points = "".join(
            f"<c:{kind}>{_cache('numCache', [value])}</c:{kind}>"
            for kind, value in (("xVal", 1), ("yVal", 2), ("bubbleSize", 777))
        )

        assert "| Series 1 | 1 | 2 | 777 |" in _chat(_with_chart(_series("", "", points)))

    def test_a_title_of_two_lines_or_of_a_cell_is_read(self):
        two = "Revenue</a:t></a:r><a:br/><a:r><a:t>Bulgaria</a:t></a:r></a:p><a:p><a:r><a:t>2026"
        assert _chat(_with_chart(title=two)) == "[Chart: Revenue Bulgaria 2026]"

        document = docx.Document()
        title = (
            f"<c:title><c:tx><c:strRef>{_cache('strCache', ['Orders'])}</c:strRef></c:tx></c:title>"
        )
        name = _relate(
            document.part,
            "chart1",
            f"<c:chartSpace {NAMESPACES}><c:chart>{title}</c:chart></c:chartSpace>",
        )
        _add(
            document.element.body,
            f'<w:p><w:r><w:drawing><c:chart r:id="{name}"/></w:drawing></w:r></w:p>',
        )
        assert _chat(document) == "[Chart: Orders]"

    @pytest.mark.security
    def test_what_a_chart_states_at_length_is_not_repeated_at_length(self):
        series = (
            _series(
                "n" * 100_000,
                f"<c:xVal>{_cache('numCache', [x] * 200)}</c:xVal>",
                f"<c:yVal>{_cache('numCache', [1] * 200, '[' * 100_000)}</c:yVal>",
            )
            for x in range(2)
        )

        assert len(_chat(_with_chart(*series))) < 200_000
        assert _chat(
            _with_chart(_series("", "", f"<c:val>{_cache('numCache', [1] * 7000)}</c:val>"))
        ) == ("[Chart: Sales]")

    @pytest.mark.security
    def test_a_format_too_long_to_be_one_is_not_kept_in_memory(self):
        office_word_drawn._format_kind.cache_clear()
        values = f"<c:val>{_cache('numCache', [5], '0' * 256)}</c:val>"

        assert "|  | 5 |" in _chat(_with_chart(_series("", "", values)))
        assert office_word_drawn._format_kind.cache_info().currsize == 0

    @pytest.mark.security
    @pytest.mark.parametrize("apart", [True, False])
    def test_a_chart_of_very_many_points_is_only_named(self, apart: bool):
        series = (
            _series(
                "",
                f"<c:xVal>{_cache('numCache', [number if apart else 0])}</c:xVal>",
                f"<c:val>{_cache('numCache', [1] * 1100)}</c:val>",
            )
            for number in range(2)
        )

        assert _chat(_with_chart(*series)) == "[Chart: Sales]"

    @pytest.mark.security
    def test_a_chart_of_very_many_series_is_not_read_series_by_series(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        def read(*_args: object, **_options: object) -> dict[int, str]:
            raise AssertionError("a series was read")

        monkeypatch.setattr(office_word_drawn, "_points", read)

        assert _chat(_with_chart("<c:ser/>" * 2001)) == "[Chart: Sales]"

    @pytest.mark.security
    def test_the_charts_of_a_document_share_one_allowance(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setattr(office_word_drawn, "_MAX_DOCUMENT_CHART_CELLS", 10)
        document = docx.Document()
        # Four cells, then eight, which are too many by then, then four again.
        for number, points in enumerate(([7], [8, 8, 8], [9])):
            series = _series("S", "", f"<c:val>{_cache('numCache', points)}</c:val>")
            name = _relate(
                document.part,
                f"chart{number}",
                f"<c:chartSpace {NAMESPACES}><c:chart>{series}</c:chart></c:chartSpace>",
            )
            drawing = f'<w:r><w:drawing><c:chart r:id="{name}"/></w:drawing></w:r>'
            _add(document.element.body, f"<w:p>{drawing}</w:p>")

        text = _chat(document)

        assert text.count("[Chart]") == 3
        assert ["| 7 |" in text, "| 8 |" in text, "| 9 |" in text] == [True, False, True]

    @pytest.mark.security
    def test_a_chart_drawn_many_times_is_written_once(self):
        values = f"<c:val>{_cache('numCache', [5])}</c:val>"
        document = _with_chart(_series("S", "", values), times=3)

        assert _chat(document).count("| 5 |") == 1

    def test_points_that_state_no_position_are_passed_over(self):
        values = "<c:val><c:pt idx='x'><c:v>1</c:v></c:pt><c:pt idx='1'/></c:val>"

        assert _chat(_with_chart(_series("S", "", values))) == "[Chart: Sales]"

    def test_a_malformed_chart_is_only_named(self):
        document = docx.Document()
        name = _relate(document.part, "chart1", b"<broken")
        _add(
            document.element.body,
            f'<w:p><w:r><w:drawing><c:chart r:id="{name}"/></w:drawing></w:r></w:p>',
        )

        assert _chat(document) == "[Chart]"

    def test_a_diagram_is_the_text_of_its_shapes(self):
        document = docx.Document()
        shapes = "".join(
            f"<dgm:pt><dgm:t><a:p><a:r><a:t>{text}</a:t></a:r></a:p></dgm:t></dgm:pt>"
            for text in ("Offer", "Order")
        )
        name = _relate(
            document.part,
            "diagramData1",
            f"<dgm:dataModel {NAMESPACES}><dgm:ptLst>{shapes}<dgm:pt/></dgm:ptLst></dgm:dataModel>",
        )
        drawing = f'<w:p><w:r><w:drawing><dgm:relIds r:dm="{name}"/></w:drawing></w:r></w:p>'
        _add(document.element.body, drawing * 2)

        assert _chat(document) == "[Diagram: Offer; Order]\n[Diagram]"


def _t(text: str) -> str:
    return f"<m:r><m:t>{text}</m:t></m:r>"


def _part(tag: str, *arguments: str, settings: str = "") -> str:
    """An equation part; each argument is given as `name=content`."""
    inner = "".join(
        f"<m:{name}>{content}</m:{name}>"
        for name, _, content in (argument.partition("=") for argument in arguments)
    )
    return f"<m:{tag}>{f'<m:{tag}Pr>{settings}</m:{tag}Pr>' if settings else ''}{inner}</m:{tag}>"


class TestEquations:
    def test_an_equation_stays_apart_from_the_words_around_it(self):
        half = f"<m:oMath>{_part('f', f'num={_t(1)}', f'den={_t(2)}')}</m:oMath>"
        text = _chat(_new(_run("Take 2") + half + half + _run("3 cups of ") + half + _run(".")))

        assert text.split() == ["Take", "2", "1/2", "1/2", "3", "cups", "of", "1/2."]

    def test_an_equation_in_a_link_stays_apart_from_the_words_around_the_link(self):
        half = f"<m:oMath>{_part('f', f'num={_t(1)}', f'den={_t(2)}')}</m:oMath>"

        text = _chat(_new(f"{_run('Take 2')}<w:hyperlink>{half}</w:hyperlink>"))
        assert text == "Take 2 1/2"

    def test_an_equation_alone_before_a_table_survives_its_deleted_mark(self):
        mark = "<w:pPr><w:rPr><w:del/></w:rPr></w:pPr>"
        cell = f"<w:tc><w:p>{_run('cell')}</w:p></w:tc>"
        document = docx.Document()
        _add(
            document.element.body,
            f"<w:p>{mark}<m:oMath>{_t('E=mc')}</m:oMath></w:p><w:tbl><w:tr>{cell}</w:tr></w:tbl>",
        )

        assert _chat(document).startswith("E=mc")

    @pytest.mark.parametrize(
        ("xml", "expected"),
        [
            (_part("f", f"num={_t('a+b')}", f"den={_t('c')}"), "(a+b)/c"),
            (_part("f", f"num={_t('1.5')}", f"den={_t('2,5')}"), "1.5/2,5"),
            (_part("sSup", f"e={_t('x')}", f"sup={_t('2')}"), "x^2"),
            (_part("sSub", f"e={_t('x')}", f"sub={_t('i+1')}"), "x_(i+1)"),
            (_part("sSubSup", f"e={_t('x')}", f"sub={_t('i')}", f"sup={_t('2')}"), "x_i^2"),
            (_part("sPre", f"sub={_t('1')}", f"sup={_t('2')}", f"e={_t('H')}"), "_1^2 H"),
            (_part("sSup", f"e={_part('d', f'e={_t("a+b")}')}", f"sup={_t('2')}"), "(a+b)^2"),
            (_part("rad", "deg=", f"e={_t('x+1')}"), "√(x+1)"),
            (_part("rad", f"deg={_t('3')}", f"e={_t('x')}"), "√[3](x)"),
            (
                _part(
                    "nary",
                    f"sub={_t('i=1')}",
                    f"sup={_t('n')}",
                    f"e={_t('i')}",
                    settings='<m:chr m:val="∑"/>',
                ),
                "∑_(i=1)^n i",
            ),
            (_part("nary", "sub=", "sup=", f"e={_t('x')}"), "∫ x"),
            (
                _part(
                    "d",
                    f"e={_t('a')}",
                    f"e={_t('b')}",
                    settings='<m:begChr m:val="["/><m:sepChr m:val=";"/><m:endChr m:val=""/>',
                ),
                "[a;b",
            ),
            (_part("func", f"fName={_t('sin')}", f"e={_t('x')}"), "sin(x)"),
            (_part("func", f"fName={_t('sin')}", f"e={_t('(a)+(b)')}"), "sin((a)+(b))"),
            (_t("2") + _part("f", f"num={_t('1')}", f"den={_t('2')}"), "2 1/2"),
            (_part("sSup", f"e={_t('10')}", f"sup={_t('2')}") + _t("5"), "10^2 5"),
            (_part("sSup", f"e={_t('x')}", f"sup={_t('2y')}"), "x^(2y)"),
            (_t("a") + _t("b"), "ab"),
            (_part("f", f"num={_t('1')}", f"den={_t('xy')}"), "1/(xy)"),
            (
                _part(
                    "f",
                    "num="
                    + _part(
                        "d",
                        f"e={_t('a+b')}",
                        settings='<m:begChr m:val=""/><m:endChr m:val=""/>',
                    ),
                    f"den={_t('c')}",
                ),
                "(a+b)/c",
            ),
            (
                _t("3") + _part("sPre", f"sub={_t('0')}", f"sup={_t('1')}", f"e={_t('n')}"),
                "3 _0^1 n",
            ),
            (_part("eqArr", f"e={_t('x&amp;=1#(1)')}", f"e={_t('y&amp;=2')}"), "x=1 (1); y=2"),
            (f"{_t('a=10')}<m:r><w:br/></m:r>{_t('20=b')}", "a=10; 20=b"),
            (
                _part("f", f"num={_t('n')}", f"den={_t('k')}", settings='<m:type m:val="noBar"/>'),
                "n over k",
            ),
            (_part("limLow", f"e={_t('lim')}", f"lim={_t('x→0')}"), "lim_(x→0)"),
            (_part("limUpp", f"e={_t('max')}", f"lim={_t('n')}"), "max^(n)"),
            (
                _part("m", *(f"mr=<m:e>{_t(a)}</m:e><m:e>{_t(b)}</m:e>" for a, b in ("ab", "cd"))),
                "[a, b; c, d]",
            ),
            (_part("eqArr", f"e={_t('x=1')}", f"e={_t('y=2')}"), "x=1; y=2"),
            (_part("acc", f"e={_t('v')}", settings='<m:chr m:val="̂"/>'), "v"),
        ],
    )
    def test_each_part_is_written_as_it_is_typed(self, xml: str, expected: str):
        equation = parse_xml(f"<m:oMath {NAMESPACES}>{xml}<!-- a comment --></m:oMath>")

        assert equation_text(equation) == expected

    async def test_an_equation_stands_in_its_sentence(self, tmp_path: Path):
        fraction = _part("f", f"num={_t('m')}", f"den={_t('V')}")
        document = _new(
            _run("Density ") + f"<m:oMath>{_t('D=')}{fraction}</m:oMath>" + _run(" of steel"),
            f"<m:oMathPara><m:oMath>{_t('E=1')}</m:oMath></m:oMathPara>",
        )
        expected = ["Density D=m/V of steel", "E=1"]

        assert _chat(document).splitlines() == expected
        assert _workflow(document).splitlines() == expected
        assert (await _indexed(document, tmp_path)).split("\n\n") == expected
