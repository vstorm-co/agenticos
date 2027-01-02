"""A Word document imported into an App keeps what its pages show and how it is structured."""

import io
import zipfile
from collections.abc import Callable
from typing import Any

import pytest
from docx import Document
from docx.enum.text import WD_BREAK
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.opc.packuri import PackURI
from docx.opc.part import Part
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from PIL import Image

from app.core.config import settings
from app.core.exceptions import BadRequestError
from app.services import artifact_documents
from app.services.artifact_documents import import_docx
from app.services.office_word_markdown import MarkdownReader


def _saved(document: Any) -> bytes:
    stream = io.BytesIO()
    document.save(stream)
    return stream.getvalue()


def _read(document: Any) -> str:
    return import_docx(_saved(document)).content


def _list(document: Any, pattern: str, style: str = "decimal", *, levels: int = 1) -> int:
    """Define a list and return its number."""
    numbering = document.part.numbering_part.element
    name = 900 + len(numbering)
    written = "".join(
        f'<w:lvl w:ilvl="{level}"><w:start w:val="1"/><w:numFmt w:val="{style}"/>'
        f'<w:lvlText w:val="{pattern.replace("%1", f"%{level + 1}")}"/></w:lvl>'
        for level in range(levels)
    )
    numbering.insert(
        0,
        parse_xml(
            f'<w:abstractNum {nsdecls("w")} w:abstractNumId="{name}">{written}</w:abstractNum>'
        ),
    )
    return int(numbering.add_num(name).numId)


def _item(document: Any, text: str, number: int, level: int = 0) -> None:
    listed = document.add_paragraph(text)._p.get_or_add_pPr().get_or_add_numPr()
    listed.get_or_add_ilvl().val = level
    listed.get_or_add_numId().val = number


def _linked(paragraph: Any, address: str, text: str, **attributes: str) -> None:
    link = OxmlElement("w:hyperlink")
    name = paragraph.part.relate_to(address, RELATIONSHIP_TYPE.HYPERLINK, is_external=True)
    link.set(qn("r:id"), name)
    for key, value in attributes.items():
        link.set(qn(f"w:{key}"), value)
    link.append(paragraph.add_run(text)._r)
    paragraph._p.append(link)


def test_a_clause_keeps_the_number_word_draws() -> None:
    document = Document()
    clause = _list(document, "Art. %1.")
    _item(document, "Subject", clause)
    _item(document, "Price", clause)
    document.add_heading(
        "Terms", 2
    )._p.get_or_add_pPr().get_or_add_numPr().get_or_add_numId().val = _list(document, "%1.")
    assert _read(document) == "Art\\. 1\\. Subject\n\nArt\\. 2\\. Price\n\n## 1\\. Terms"


def test_lists_keep_their_numbers_and_depth() -> None:
    document = Document()
    steps, others = (_list(document, "%1.", levels=2) for _ in range(2))
    bullets = _list(document, "•", "bullet", levels=2)
    _item(document, "one", steps)
    _item(document, "one of one", steps, 1)
    _item(document, "two of one", steps, 1)
    _item(document, "two", steps)
    _item(document, "another list", others)
    _item(document, "its second", others)
    document.add_paragraph("between")
    _item(document, "three", steps)
    _item(document, "point", bullets)
    _item(document, "deeper", bullets, 1)
    content = _read(document)
    assert content.split("\n\n") == [
        "1. one",
        "   1. one of one",
        "   2. two of one",
        "2. two",
        "1) another list",
        "2) its second",
        "between",
        "3. three",
        "- point",
        "  - deeper",
    ]


def test_a_number_with_a_leading_zero_stays_as_word_shows_it() -> None:
    document = Document()
    clause = _list(document, "%1.", "decimalZero")
    _item(document, "Subject", clause)
    _item(document, "Price", clause)
    assert _read(document) == "01\\. Subject\n\n02\\. Price"


def test_the_word_styles_for_deeper_lists_are_read_as_depth() -> None:
    document = Document()
    for style in ("List Bullet", "List Bullet 2", "List Bullet 3"):
        document.add_paragraph(style, style=style)
    document.add_paragraph(style="List Bullet")  # An item without text is nothing to edit.
    assert _read(document) == "- List Bullet\n\n  - List Bullet 2\n\n    - List Bullet 3"


def test_a_line_break_stays_inside_its_item_and_outside_a_heading() -> None:
    document = Document()
    document.add_paragraph("one\n\n  more", style="List Number")
    document.add_heading("two\nlines", 1)
    assert _read(document) == "1. one  \n   more\n\n# two lines"


def test_a_page_break_is_not_a_line() -> None:
    document = Document()
    paragraph = document.add_paragraph("before")
    paragraph.add_run().add_break(WD_BREAK.PAGE)
    paragraph.add_run("after")
    assert _read(document) == "beforeafter"


def test_styles_are_told_by_name_through_the_ones_they_are_based_on() -> None:
    document = Document()
    document.styles["Heading 1"].element.set(qn("w:styleId"), "1")
    document.add_paragraph("Translated id", style=document.styles["Heading 1"])
    own = document.styles.add_style("Clause", 1)
    own.base_style = document.styles["Heading 2"]
    document.add_paragraph("Own style", style=own)
    document.add_paragraph("Own style again", style=own)
    document.add_paragraph("Deep", style="Heading 9")
    document.add_paragraph("Said", style="Intense Quote")
    looped = document.styles.add_style("Loop", 1)
    looped.base_style = looped
    document.add_paragraph("Loop", style=looped)
    assert _read(document).split("\n\n") == [
        "# Translated id",
        "## Own style",
        "## Own style again",
        "###### Deep",
        "> Said",
        "Loop",
    ]


def test_merged_cells_do_not_move_a_value_under_another_heading() -> None:
    document = Document()
    table = document.add_table(rows=2, cols=3)
    for cell, text in zip(table.rows[0].cells, ("A", "B|C", "D"), strict=True):
        cell.text = text
    table.cell(1, 0).merge(table.cell(1, 1)).text = "Total"
    table.cell(1, 2).paragraphs[0].add_run("500").bold = True
    document.add_table(rows=1, cols=2)  # Blank, so there is nothing to show.
    assert _read(document) == "| A | B\\|C | D |\n| --- | --- | --- |\n| Total |  | **500** |"


def test_everything_around_and_inside_the_text_is_read() -> None:
    document = Document()
    document.sections[0].header.paragraphs[0].text = "Contract 77"
    document.sections[0].footer.paragraphs[0].text = "IBAN"
    document.element.body.insert(
        0,
        parse_xml(
            f"<w:sdt {nsdecls('w')}><w:sdtContent><w:p><w:r><w:t>Field</w:t></w:r></w:p>"
            "</w:sdtContent></w:sdt>"
        ),
    )
    outer = document.add_table(rows=1, cols=1)
    inner = outer.cell(0, 0).add_table(rows=1, cols=2)
    inner.cell(0, 0).text, inner.cell(0, 1).text = "in", "side"
    picture = io.BytesIO()
    Image.new("RGB", (1, 1)).save(picture, "PNG")
    document.add_picture(picture)
    assert _read(document).split("\n\n") == [
        "Contract 77",
        "Field",
        "| in / side |\n| --- |",
        "\\[Image\\]",
        "IBAN",
    ]


@pytest.mark.security
def test_a_watermark_is_escaped_as_text() -> None:
    document = Document()
    document.sections[0].header.paragraphs[0]._p.append(
        parse_xml(
            f'<w:r {nsdecls("w")} xmlns:v="urn:schemas-microsoft-com:vml"><w:pict><v:shape>'
            '<v:textpath string="*DRAFT*"/></v:shape></w:pict></w:r>'
        )
    )
    document.add_paragraph("text")
    assert _read(document) == "\\[Watermark: \\*DRAFT\\*\\]\n\ntext"


def _with_note(note: str) -> bytes:
    """A document whose first paragraph cites a footnote with this content."""
    document = Document()
    document.add_paragraph("Price")._p.append(
        parse_xml(f'<w:r {nsdecls("w")}><w:footnoteReference w:id="2"/></w:r>')
    )
    _linked(document.add_paragraph(), "https://example.com/body", "body")
    blob = (
        f'<w:footnotes {nsdecls("w", "r")}><w:footnote w:id="2">{note}</w:footnote></w:footnotes>'
    ).encode()
    part = Part(
        PackURI("/word/footnotes.xml"),
        "application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml",
        blob,
        document.part.package,
    )
    document.part.relate_to(part, RELATIONSHIP_TYPE.FOOTNOTES)
    return _saved(document)


@pytest.mark.security
def test_a_note_is_escaped_once_and_takes_no_link_of_the_body() -> None:
    body = Document(io.BytesIO(_with_note("")))
    link = next(body.element.iter(qn("w:hyperlink"))).get(qn("r:id"))
    note = (
        '<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="5"/></w:numPr></w:pPr>'
        f'<w:r><w:t>over *20* </w:t></w:r><w:hyperlink r:id="{link}"><w:r><w:t>tons</w:t></w:r>'
        "</w:hyperlink></w:p>"
    )
    content = import_docx(_with_note(note)).content
    assert content.split("\n\n") == [
        "Price\\[^1\\]",
        "\\[^1\\]: 1\\. over \\*20\\* tons",
        "[body](https://example.com/body)",
    ]


@pytest.mark.security
@pytest.mark.parametrize(
    ("address", "expected"),
    [
        ("https://example.com/a_(b)|c", "[text](https://example.com/a%5F%28b%29%7Cc)"),
        ("mailto:sales@example.com", "[text](mailto:sales@example.com)"),
        (
            "https://example.com/&copy;/?a=1&b=2",
            "[text](https://example.com/&amp;copy;/?a=1&amp;b=2)",
        ),
        ("javascript:alert(1)", "text"),
        ("file://server/share", "text"),
        ("https://example.com/ x](y", "text"),
    ],
)
def test_only_web_and_mail_links_are_kept(address: str, expected: str) -> None:
    document = Document()
    _linked(document.add_paragraph(), address, "text")
    assert _read(document) == expected


def test_a_link_keeps_its_place_on_the_page_and_its_emphasis() -> None:
    document = Document()
    paragraph = document.add_paragraph("See")
    _linked(paragraph, "https://example.com", " terms ", anchor="part")
    paragraph._p[-1][0].get_or_add_rPr().get_or_add_b()
    link = OxmlElement("w:hyperlink")  # To a bookmark of the document itself.
    link.append(paragraph.add_run("(below)")._r)
    paragraph._p.append(link)
    assert _read(document) == "See[ **terms** ](https://example.com#part)\\(below\\)"


def test_an_address_is_written_once_around_all_runs_of_its_link() -> None:
    document = Document()
    paragraph = document.add_paragraph()
    _linked(paragraph, "https://example.com", "see ")
    for text, bold in (("the", True), (" terms", False)):
        run = paragraph.add_run(text)
        run.bold = bold
        paragraph._p[-2].append(run._r)
    assert _read(document) == "[see **the** terms](https://example.com)"


@pytest.mark.security
def test_an_address_used_many_times_is_refused_before_it_is_written(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document = Document()
    paragraph = document.add_paragraph()
    for _ in range(3):
        _linked(paragraph, "https://example.com/" + "a" * 80, "x")
        paragraph._p.append(OxmlElement("w:hyperlink"))  # One without text writes no address.
        paragraph.add_run(" ")
    reader = MarkdownReader(document, max_cells=1, max_table_cells=1, max_link_chars=300)
    assert len(list(reader.lines())) == 1
    reader = MarkdownReader(document, max_cells=1, max_table_cells=1, max_link_chars=299)
    with pytest.raises(ValueError, match="too long"):
        next(reader.lines())
    monkeypatch.setattr(settings, "ARTIFACT_MAX_BYTES", 299)
    with pytest.raises(BadRequestError):
        _read(document)


@pytest.mark.parametrize(
    ("before", "bold", "after", "expected"),
    [
        ("", "Price:", "100", "Price:100"),
        ("", "Price:", " 100", "**Price:** 100"),
        ("no", "(x)", "", "no\\(x\\)"),
        ("no ", "(x)", "", "no **\\(x\\)**"),
        ("no", "ne", "!", "no**ne**\\!"),
        ("a", " ", "b", "a b"),
    ],
)
def test_emphasis_markdown_would_not_read_is_left_out(
    before: str, bold: str, after: str, expected: str
) -> None:
    document = Document()
    paragraph = document.add_paragraph(before)
    paragraph.add_run(bold).bold = True
    paragraph.add_run(after)
    assert _read(document) == expected


def test_a_second_line_of_equals_signs_is_not_a_heading() -> None:
    document = Document()
    document.add_paragraph("text\n===")
    assert _read(document) == "text  \n\\=\\=\\="


def _repacked(data: bytes, change: Callable[[str, bytes], bytes | None]) -> bytes:
    """The archive with each part as `change` gives it back, or without it."""
    stream = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as old, zipfile.ZipFile(stream, "w") as new:
        for name in old.namelist():
            if (content := change(name, old.read(name))) is not None:
                new.writestr(name, content)
    return stream.getvalue()


def test_a_file_python_docx_refuses_is_still_read_without_its_lists() -> None:
    document = Document()
    document.add_heading("Terms", 1)
    _item(document, "point", 5)
    document.add_paragraph("end")
    template = _repacked(
        _saved(document),
        lambda _name, content: content.replace(b"document.main+xml", b"template.main+xml"),
    )
    with pytest.raises(ValueError, match="not a Word file"):
        Document(io.BytesIO(template))
    assert import_docx(template).content == "# Terms\n\n- point\n\nend"


@pytest.mark.security
def test_a_broken_part_refuses_the_file(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_arguments: object, **_options: object) -> None:
        raise KeyError("rId1")

    document = Document()
    document.add_paragraph("text")
    monkeypatch.setattr("app.services.office_word.Notes.write", broken)
    with pytest.raises(BadRequestError):
        _read(document)


@pytest.mark.security
def test_a_table_inside_a_cell_has_the_limit_of_any_table(monkeypatch: pytest.MonkeyPatch) -> None:
    document = Document()
    inner = document.add_table(rows=1, cols=1).cell(0, 0).add_table(rows=2, cols=2)
    for cell in inner._cells:
        cell.text = "a"
    monkeypatch.setattr(artifact_documents, "_MAX_CELLS", 4)
    assert _read(document) == "| a / a; a / a |\n| --- |"
    monkeypatch.setattr(artifact_documents, "_MAX_CELLS", 3)
    with pytest.raises(BadRequestError):
        _read(document)


@pytest.mark.security
def test_an_import_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    document = Document()
    document.add_table(rows=3, cols=2).cell(0, 0).text = "a"
    document.tables[0].cell(2, 1).text = "b"
    data = _saved(document)
    for target, name, limit in (
        (artifact_documents, "_MAX_ELEMENTS", 20),
        (artifact_documents, "_MAX_IMPORT_CELLS", 5),
        (artifact_documents, "_MAX_CELLS", 3),
        (settings, "ARTIFACT_MAX_BYTES", 20),
    ):
        with monkeypatch.context() as patched:
            patched.setattr(target, name, limit)
            with pytest.raises(BadRequestError):
                import_docx(data)
    content = import_docx(data).content
    monkeypatch.setattr(settings, "ARTIFACT_MAX_BYTES", len(content))
    assert import_docx(data).content == content
