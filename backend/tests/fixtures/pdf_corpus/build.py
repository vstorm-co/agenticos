"""Build the PDF regression corpus: write each case's source, export it with a real tool.

The PDFs in `pdf/` are what `tests/test_pdf_corpus.py` parses. They are exported
by the tools office PDFs come from, not drawn by PyMuPDF: LibreOffice (Writer and
Draw), Google Chrome's print to PDF, and Apple Pages. Each case's source is
written to `sources/` first and committed beside its PDF, so a case can be
opened, changed and exported again, by these tools or by another one.

Run from `backend/` on a Mac with the three tools installed::

    uv run python tests/fixtures/pdf_corpus/build.py            # every case
    uv run python tests/fixtures/pdf_corpus/build.py recipe-card

Exporting again changes the PDFs' bytes (dates, ids) even when nothing else
changed: commit them only with a change to a case, and run the corpus test after.
The `docs-*` cases print our own published pages, so they change
when the site does.
"""

import argparse
import io
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape

from docx import Document as new_docx
from docx.document import Document as Docx
from docx.enum.text import WD_COLOR_INDEX
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.opc.packuri import PackURI
from docx.opc.part import Part
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Pt, RGBColor
from docx.table import Table
from docx.text.paragraph import Paragraph
from PIL import Image, ImageDraw, ImageFont

CORPUS = Path(__file__).parent
SOURCES = CORPUS / "sources"
PDFS = CORPUS / "pdf"

SOFFICE = "/Applications/LibreOffice.app/Contents/MacOS/soffice"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
DOCS_SITE = "https://vstorm-co.github.io/agenticos"

# Tagged, as Word and current LibreOffice write it for accessibility; bookmarks are
# off unless a case asks for them, so headings can come from the structure tree only.
_TAGGED = '"UseTaggedPDF":{"type":"boolean","value":"true"}'
_NO_BOOKMARKS = '"ExportBookmarks":{"type":"boolean","value":"false"}'
_FONT = "/System/Library/Fonts/Supplemental/Arial.ttf"
TIMETABLE_ALT = "Shuttle timetable for the Fountain stop"
_MONO = "/System/Library/Fonts/Supplemental/Courier New.ttf"


@dataclass(frozen=True)
class Case:
    name: str
    """The PDF's name without `.pdf`."""
    source: str
    """The source's file name in `sources/`."""
    write: Callable[[Path], None]
    exporter: str
    """`writer`, `draw`, `chrome` or `pages`."""
    bookmarks: bool = False


# Sources -------------------------------------------------------------------------


def _png(size: tuple[int, int], draw: Callable[[ImageDraw.ImageDraw], None]) -> bytes:
    image = Image.new("RGB", size, "white")
    draw(ImageDraw.Draw(image))
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def _font(size: int, path: str = _FONT) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


def _timetable_png() -> bytes:
    """A printed shuttle timetable: the times exist in this picture alone."""

    def draw(d: ImageDraw.ImageDraw) -> None:
        d.rectangle((10, 10, 590, 330), outline="black", width=4)
        d.text((40, 30), "Shuttle timetable", fill="black", font=_font(40))
        d.text((40, 100), "Stop: Fountain", fill="black", font=_font(34))
        for row, time in enumerate(("07:15", "08:45", "10:30")):
            d.text((60, 160 + row * 52), time, fill="black", font=_font(38))

    return _png((600, 340), draw)


def _photo_png(label: str, colour: str) -> bytes:
    def draw(d: ImageDraw.ImageDraw) -> None:
        d.rectangle((0, 0, 799, 499), fill=colour)
        d.ellipse((250, 120, 550, 420), fill="white")
        d.text((40, 30), label, fill="black", font=_font(48))

    return _png((800, 500), draw)


def _chart_png() -> bytes:
    """Monthly visitors as bars, 900 px square; only its top third is shown in the guide."""

    def draw(d: ImageDraw.ImageDraw) -> None:
        d.text((40, 20), "Visitors per month", fill="black", font=_font(44))
        months = ("Jan", "Feb", "Mar", "Apr", "May", "Jun")
        heights = (220, 260, 420, 610, 700, 540)
        for k, (month, height) in enumerate(zip(months, heights, strict=True)):
            x = 80 + k * 135
            d.rectangle((x, 820 - height, x + 90, 820), fill="#3b6fb6")
            d.text((x + 10, 840), month, fill="black", font=_font(32))

    return _png((900, 900), draw)


def _scan_png() -> bytes:
    """A page with no text layer: a letter, as a scanner would hand it over."""

    def draw(d: ImageDraw.ImageDraw) -> None:
        lines = (
            "Invoice 114",
            "Northwind Rowing Club",
            "Boat storage, winter season",
            "Total due: 4 350 EUR",
        )
        for row, text in enumerate(lines):
            d.text((120, 160 + row * 90), text, fill="black", font=_font(56))

    return _png((1240, 1754), draw)


def _heading(doc: Docx, text: str, level: int) -> Paragraph:
    return doc.add_heading(text, level)


def _sym(paragraph: Paragraph, char: str) -> None:
    """A character typed with Insert > Symbol: Word stores the Symbol font's glyph code."""
    paragraph._p.append(
        parse_xml(f'<w:r {nsdecls("w")}><w:sym w:font="Symbol" w:char="{char}"/></w:r>')
    )


def _text(paragraph: Paragraph, text: str) -> None:
    paragraph.add_run(text)


def _borderless(table: Table) -> None:
    borders = "".join(
        f'<w:{side} w:val="nil"/>'
        for side in ("top", "left", "bottom", "right", "insideH", "insideV")
    )
    table._tbl.tblPr.append(parse_xml(f"<w:tblBorders {nsdecls('w')}>{borders}</w:tblBorders>"))


def _fill(table: Table, rows: list[list[str]], bold_header: bool = True) -> None:
    for r, values in enumerate(rows):
        cells = table.rows[r].cells
        for c, value in enumerate(values):
            run = cells[c].paragraphs[0].add_run(value)
            run.bold = bold_header and r == 0


def _fixtures_table(doc: Docx, ruled: bool) -> None:
    rows = [
        ["Date", "Opponent", "Ground"],
        ["Week 1:", "", ""],
        ["20 Apr", "Hill Rovers", "Riverside Stadium North Stand"],
        ["23 Apr", "Lake United", "Old Mill Park"],
        ["Week 2:", "", ""],
        ["27 Apr", "Harbour Town", "Riverside Stadium North Stand"],
        ["30 Apr", "Forest Athletic", "Kingsway Ground"],
    ]
    table = doc.add_table(rows=len(rows), cols=3)
    if ruled:
        table.style = "Table Grid"
    else:
        _borderless(table)
    _fill(table, rows)
    for group in (1, 4):
        merged = table.rows[group].cells[0].merge(table.rows[group].cells[2])
        merged.paragraphs[0].runs[0].bold = True
    # Narrow enough that the ground's name wraps onto a second line.
    for row in table.rows:
        for cell, width in zip(row.cells, (Cm(3), Cm(4), Cm(3.2)), strict=False):
            cell.width = width


def write_sports(ruled: bool) -> Callable[[Path], None]:
    def write(path: Path) -> None:
        doc = new_docx()
        _heading(doc, "Northwind Rowing Club - Spring fixtures", 1)
        doc.add_paragraph("All home games start at 14:00 unless the club says otherwise.")
        _heading(doc, "Fixtures", 2)
        _fixtures_table(doc, ruled)
        doc.add_paragraph("Tickets are sold at the gate only.")
        doc.save(str(path))

    return write


def write_lab_protocol(path: Path) -> None:
    doc = new_docx()
    _heading(doc, "Amylase activity assay", 1)
    doc.add_paragraph("Keep every reagent on ice until it is used.")
    step = doc.add_paragraph("Step 3. Add 50 ")
    _sym(step, "F06D")
    _text(step, "L of buffer and 2 ")
    _sym(step, "F06D")
    _text(step, "L of ")
    _sym(step, "F061")
    _text(step, "-amylase.")
    temp = doc.add_paragraph("Step 4. Incubate for 10 min at 37 ")
    _sym(temp, "F0B0")
    _text(temp, "C; the resistance must stay under 5 k")
    _sym(temp, "F057")
    _text(temp, ".")
    doc.save(str(path))


def write_brochure(path: Path) -> None:
    doc = new_docx()
    _heading(doc, "Lakeside weekend", 1)
    doc.add_paragraph("Everything you need for two days by the lake.")
    _heading(doc, "Getting there", 2)
    doc.add_paragraph("The shuttle leaves from the main square.")
    doc.add_picture(io.BytesIO(_timetable_png()), width=Cm(9))
    # The alternative text Word's "Edit Alt Text" writes, which a tagged PDF keeps.
    doc.inline_shapes[-1]._inline.docPr.set("descr", TIMETABLE_ALT)
    _heading(doc, "Where to eat", 2)
    doc.add_paragraph("The boathouse café serves lunch from noon.")
    doc.save(str(path))


def _footer_with_page(doc: Docx, text: str) -> None:
    paragraph = doc.sections[0].footer.paragraphs[0]
    paragraph.add_run(text)
    paragraph._p.append(
        parse_xml(
            f'<w:fldSimple {nsdecls("w")} w:instr="PAGE"><w:r><w:t>1</w:t></w:r></w:fldSimple>'
        )
    )


_DAYS = (
    ("Day 1 - Monday, 13 May", "Day 1 - 13 May"),
    ("Day 1 - Monday, 13 May", "Day 1 - 13 May"),
    ("Day 2 - Tuesday, 14 May", "Day 2 - 14 May"),
    ("Day 2 - Tuesday, 14 May", "Day 2 - 14 May"),
    ("Day 3 - Wednesday, 15 May", "Day 3 - 15 May"),
)
_TALKS = (
    ("Opening keynote: rivers as infrastructure", "Ada Brook"),
    ("Measuring flood risk with open data", "Tomas Weir"),
    ("Panel: who pays for a dam", "Lena Ford, Ivo Marsh"),
    ("Workshop: mapping a catchment", "Mira Stone"),
    ("Closing talk: the next ten years", "Paul Reed"),
)


def write_programme(short_days: bool) -> Callable[[Path], None]:
    def write(path: Path) -> None:
        doc = new_docx()
        _footer_with_page(doc, "Spring Forum 2026 - page ")
        for page, ((day, short), (talk, speaker)) in enumerate(zip(_DAYS, _TALKS, strict=True)):
            if page:
                doc.add_page_break()
            doc.add_paragraph().add_run(short if short_days else day).bold = True
            doc.add_paragraph("Hall B, doors open 08:30")
            _heading(doc, "Morning sessions", 2)
            doc.add_paragraph(f"09:00 {talk}")
            doc.add_paragraph(f"Speaker: {speaker}")
            doc.add_paragraph("10:30 Coffee break in the foyer")
        doc.save(str(path))

    return write


_NUMBERING = """
<w:abstractNum {ns} w:abstractNumId="90">
  <w:multiLevelType w:val="hybridMultilevel"/>
  <w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="bullet"/><w:lvlText w:val=""/>
    <w:lvlJc w:val="left"/><w:pPr><w:ind w:left="720" w:hanging="360"/></w:pPr>
    <w:rPr><w:rFonts w:ascii="Symbol" w:hAnsi="Symbol" w:hint="default"/></w:rPr></w:lvl>
  <w:lvl w:ilvl="1"><w:start w:val="1"/><w:numFmt w:val="bullet"/><w:lvlText w:val="o"/>
    <w:lvlJc w:val="left"/><w:pPr><w:ind w:left="1440" w:hanging="360"/></w:pPr>
    <w:rPr><w:rFonts w:ascii="Courier New" w:hAnsi="Courier New" w:cs="Courier New"
      w:hint="default"/></w:rPr></w:lvl>
  <w:lvl w:ilvl="2"><w:start w:val="1"/><w:numFmt w:val="bullet"/><w:lvlText w:val=""/>
    <w:lvlJc w:val="left"/><w:pPr><w:ind w:left="2160" w:hanging="360"/></w:pPr>
    <w:rPr><w:rFonts w:ascii="Wingdings" w:hAnsi="Wingdings" w:hint="default"/></w:rPr></w:lvl>
</w:abstractNum>
"""


def _word_bullets(doc: Docx) -> int:
    """Word's default bullet list (Symbol dot, Courier `o`, Wingdings square); its num id."""
    numbering = doc.part.numbering_part.element
    first_num = numbering.find(qn("w:num"))
    abstract = parse_xml(_NUMBERING.format(ns=nsdecls("w")))
    if first_num is None:
        numbering.append(abstract)
    else:
        first_num.addprevious(abstract)
    numbering.append(
        parse_xml(f'<w:num {nsdecls("w")} w:numId="90"><w:abstractNumId w:val="90"/></w:num>')
    )
    return 90


def _bullet(doc: Docx, text: str, level: int, num: int) -> Paragraph:
    paragraph = doc.add_paragraph(text, style="List Paragraph")
    paragraph._p.get_or_add_pPr().append(
        parse_xml(
            f'<w:numPr {nsdecls("w")}><w:ilvl w:val="{level}"/><w:numId w:val="{num}"/></w:numPr>'
        )
    )
    return paragraph


def _hyperlink(paragraph: Paragraph, text: str, url: str) -> None:
    rid = paragraph.part.relate_to(url, RELATIONSHIP_TYPE.HYPERLINK, is_external=True)
    paragraph._p.append(
        parse_xml(
            f'<w:hyperlink {nsdecls("w", "r")} r:id="{rid}"><w:r><w:rPr>'
            f'<w:color w:val="0563C1"/><w:u w:val="single"/></w:rPr>'
            f"<w:t>{escape(text)}</w:t></w:r></w:hyperlink>"
        )
    )


_FOOTNOTES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:footnotes {ns}>
  <w:footnote w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:footnote>
  <w:footnote w:type="continuationSeparator" w:id="0"><w:p><w:r><w:continuationSeparator/></w:r></w:p></w:footnote>
  <w:footnote w:id="1"><w:p><w:pPr><w:pStyle w:val="FootnoteText"/></w:pPr>
    <w:r><w:rPr><w:vertAlign w:val="superscript"/></w:rPr><w:footnoteRef/></w:r>
    <w:r><w:t xml:space="preserve"> {text}</w:t></w:r></w:p></w:footnote>
</w:footnotes>
"""


def _footnote(doc: Docx, paragraph: Paragraph, text: str) -> None:
    """One footnote: python-docx writes no footnotes part, so this adds the part Word would."""
    xml = _FOOTNOTES.format(ns=nsdecls("w"), text=escape(text)).encode()
    part = Part(
        PackURI("/word/footnotes.xml"),
        "application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml",
        xml,
        doc.part.package,
    )
    doc.part.relate_to(part, RELATIONSHIP_TYPE.FOOTNOTES)
    paragraph._p.append(
        parse_xml(
            f'<w:r {nsdecls("w")}><w:rPr><w:vertAlign w:val="superscript"/></w:rPr>'
            f'<w:footnoteReference w:id="1"/></w:r>'
        )
    )


def write_packing_list(path: Path) -> None:
    doc = new_docx()
    _heading(doc, "Packing list", 1)
    doc.add_paragraph("Pack the night before; the coach leaves at 06:00.")
    num = _word_bullets(doc)
    _bullet(doc, "Clothing", 0, num)
    _bullet(doc, "Rain jacket", 1, num)
    _bullet(doc, "Two pairs of wool socks", 1, num)
    _bullet(doc, "Documents", 0, num)
    _bullet(doc, "Passport", 1, num)
    _bullet(doc, "Copy of the booking", 2, num)
    _bullet(doc, "Water bottle", 0, num)
    note = doc.add_paragraph("Times change in winter, so ")
    _hyperlink(note, "see the timetable", "https://example.org/timetable")
    _text(note, " before you leave.")
    _footnote(doc, note, "The winter timetable starts on 1 November.")
    doc.save(str(path))


_QUERY = ("SELECT name, city", "FROM members", "WHERE active = 1", "ORDER BY name;")


def write_onboarding(ruled: bool) -> Callable[[Path], None]:
    def write(path: Path) -> None:
        doc = new_docx()
        _heading(doc, "Your first day with the members database", 1)
        table = doc.add_table(rows=4, cols=3)
        if ruled:
            table.style = "Table Grid"
        else:
            _borderless(table)
        _fill(
            table,
            [
                ["Step", "Action", "Result"],
                ["1", "Open the reporting console.", "The console shows the members schema."],
                ["2", "", "Every active member, sorted by name."],
                ["3", "Save the query as a report.", "The report appears under My reports."],
            ],
        )
        cell = table.rows[2].cells[1].paragraphs[0]
        for k, line in enumerate(_QUERY):
            run = cell.add_run(line)
            run.font.name = "Courier New"
            run.font.size = Pt(9)
            if k < len(_QUERY) - 1:
                run.add_break()
        doc.add_paragraph("Ask your mentor when a step does not give its result.")
        doc.save(str(path))

    return write


def write_recipe_card(path: Path) -> None:
    doc = new_docx()
    _heading(doc, "Peanut noodle salad", 1)
    warning = doc.add_paragraph().add_run("Contains peanuts")
    warning.bold = True
    warning.font.color.rgb = RGBColor(0xFF, 0x00, 0x00)
    doc.add_paragraph("Serves four. Ready in 25 minutes.")
    _heading(doc, "Method", 2)
    doc.add_paragraph("Cook the noodles and rinse them in cold water.")
    step = doc.add_paragraph("Whisk the dressing. ")
    hot = step.add_run("Do not leave the pan on the heat unattended.")
    hot.font.color.rgb = RGBColor(0xC0, 0x00, 0x00)
    note = doc.add_paragraph("Store leftovers ")
    note.add_run("for one day at most").font.highlight_color = WD_COLOR_INDEX.YELLOW
    _text(note, " in the fridge.")
    blue = doc.add_paragraph().add_run("Serving suggestion: lime wedges.")
    blue.font.color.rgb = RGBColor(0x2F, 0x54, 0x96)
    doc.save(str(path))


def _html(title: str, body: str, style: str = "") -> str:
    return (
        "<!DOCTYPE html>\n<html lang='en'><head><meta charset='utf-8'>"
        f"<title>{escape(title)}</title><style>"
        "body{font-family:Helvetica,Arial,sans-serif;font-size:12pt;margin:0}"
        f"{style}</style></head><body>\n{body}\n</body></html>\n"
    )


def write_side_by_side(path: Path) -> None:
    def table(title: str, rows: list[tuple[str, str]]) -> str:
        cells = "".join(f"<tr><td>{a}</td><td>{b}</td></tr>" for a, b in rows)
        return (
            f"<div class='t'><h3>{title}</h3><table>"
            f"<tr><th>Date</th><th>Opponent</th></tr>{cells}</table></div>"
        )

    body = (
        "<h1>Northwind Rowing Club</h1><p>This season's games at a glance.</p>"
        "<div class='pair'>"
        + table("Home games", [("20 Apr", "Hill Rovers"), ("4 May", "Lake United")])
        + table("Away games", [("27 Apr", "Harbour Town"), ("11 May", "Forest Athletic")])
        + "</div><p>Season tickets cover home games only.</p>"
    )
    style = (
        ".pair{display:flex;gap:40px}.t{flex:1}table{border-collapse:collapse;width:100%}"
        "th,td{border:1px solid #444;padding:4px 8px;text-align:left}"
    )
    path.write_text(_html("Games", body, style), encoding="utf-8")


def write_museum_guide(path: Path) -> None:
    folder = path.parent / "museum-guide"
    folder.mkdir(exist_ok=True)
    pictures = [
        ("Main hall", "#e8d8b0"),
        ("Sculpture garden", "#b8d8b0"),
        ("Map room", "#b0c8e0"),
    ]
    for label, colour in pictures:
        (folder / f"{label.lower().replace(' ', '-')}.png").write_bytes(_photo_png(label, colour))
    (folder / "visitors.png").write_bytes(_chart_png())
    pages = [
        (
            "Welcome",
            "The museum is open every day except Monday, from 10:00 to 18:00.",
            "main-hall",
        ),
        (
            "The garden",
            "Twelve sculptures stand along the path behind the east wing.",
            "sculpture-garden",
        ),
        ("Maps and charts", "The map room holds charts of the coast since 1650.", "map-room"),
        ("Visitor numbers", "Spring is the busiest season.", "visitors"),
        ("Tickets", "Adults 12 EUR, students 6 EUR, children under 12 free.", None),
        ("Getting here", "Tram 4 stops at Museum Square, two minutes from the entrance.", None),
    ]
    sections = []
    for title, text, picture in pages:
        figure = ""
        if picture == "visitors":
            # Placed so only its top third is on the page: the PDF keeps the whole image.
            figure = (
                "<div class='clip'><a href='https://example.org/full/visitors.png'>"
                "<img src='museum-guide/visitors.png' width='450' height='450' "
                "alt='Visitors per month, January to June'></a></div>"
            )
        elif picture is not None:
            figure = (
                f"<a href='https://example.org/full/{picture}.png'>"
                f"<img src='museum-guide/{picture}.png' width='400' "
                f"alt='{picture.replace('-', ' ').capitalize()}'></a>"
            )
        sections.append(f"<section><h2>{title}</h2><p>{text}</p>{figure}</section>")
    style = (
        "section{break-after:page;padding:40px}.clip{height:150px;overflow:hidden}"
        "section:last-child{break-after:auto}"
    )
    body = "<h1>Harbour Museum visitor guide</h1>" + "".join(sections)
    path.write_text(_html("Harbour Museum visitor guide", body, style), encoding="utf-8")


def write_course_handout(path: Path) -> None:
    lines = [
        ("SELECT m.name, COUNT(*) AS visits", False),
        ("FROM members m", False),
        ("JOIN visits v ON v.member_id = m.id", True),
        ("WHERE v.day >= DATE '2026-01-01'", True),
        ("GROUP BY m.name;", False),
    ]
    code = "\n".join(
        f"<span class='hl'>{escape(text)}</span>" if marked else escape(text)
        for text, marked in lines
    )
    body = (
        "<h1>Databases 101 - week 3</h1>"
        "<p>The two highlighted lines are the ones this week is about.</p>"
        f"<pre>{code}</pre>"
        "<p class='warn'>Never run this against the production database.</p>"
    )
    style = (
        "pre{font-family:'Courier New',monospace;font-size:11pt}"
        ".hl{background:#fff200}.warn{color:#d00000;font-weight:bold}body{padding:40px}"
    )
    path.write_text(_html("Databases 101", body, style), encoding="utf-8")


def write_scan(path: Path) -> None:
    (path.parent / "scan.png").write_bytes(_scan_png())
    style = "@page{size:A4;margin:0}img{width:210mm;height:297mm;display:block}"
    path.write_text(_html("Scan", "<img src='scan.png'>", style), encoding="utf-8")


_ODG = """<?xml version="1.0" encoding="UTF-8"?>
<office:document xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
  xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0"
  xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"
  xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"
  xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0"
  xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0"
  office:version="1.3" office:mimetype="application/vnd.oasis.opendocument.graphics">
 <office:styles>
  <draw:marker draw:name="Arrow" svg:viewBox="0 0 20 30" svg:d="M10 0l-10 30h20z"/>
 </office:styles>
 <office:automatic-styles>
  <style:page-layout style:name="pm1">
   <style:page-layout-properties fo:page-width="21cm" fo:page-height="29.7cm"
     fo:margin-top="1cm" fo:margin-bottom="1cm" fo:margin-left="1cm" fo:margin-right="1cm"/>
  </style:page-layout>
  <style:style style:name="room" style:family="graphic">
   <style:graphic-properties draw:stroke="solid" svg:stroke-width="0.05cm"
     svg:stroke-color="#000000" draw:fill="solid" draw:fill-color="#f4f4f4"
     draw:textarea-vertical-align="middle"/>
  </style:style>
  <style:style style:name="arrow" style:family="graphic">
   <style:graphic-properties draw:stroke="solid" svg:stroke-width="0.08cm"
     svg:stroke-color="#c00000" draw:marker-end="Arrow" draw:marker-end-width="0.5cm"/>
  </style:style>
  <style:style style:name="plain" style:family="graphic">
   <style:graphic-properties draw:stroke="none" draw:fill="none"/>
  </style:style>
 </office:automatic-styles>
 <office:master-styles>
  <style:master-page style:name="Default" style:page-layout-name="pm1"/>
 </office:master-styles>
 <office:body><office:drawing>
  <draw:page draw:name="Level 2" draw:master-page-name="Default">
   <draw:frame draw:style-name="plain" svg:x="2cm" svg:y="2cm" svg:width="17cm"
     svg:height="1.5cm"><draw:text-box><text:p>Office floor plan, level 2</text:p>
     </draw:text-box></draw:frame>
   <draw:rect draw:style-name="room" svg:x="2cm" svg:y="5cm" svg:width="6cm"
     svg:height="5cm"><text:p>Kitchen</text:p></draw:rect>
   <draw:rect draw:style-name="room" svg:x="8cm" svg:y="5cm" svg:width="5cm"
     svg:height="5cm"><text:p>Room 204</text:p></draw:rect>
   <draw:rect draw:style-name="room" svg:x="13cm" svg:y="5cm" svg:width="5cm"
     svg:height="5cm"><text:p>Room 205</text:p></draw:rect>
   <draw:line draw:style-name="arrow" svg:x1="15.5cm" svg:y1="10cm" svg:x2="15.5cm"
     svg:y2="13.5cm"/>
   <draw:frame draw:style-name="plain" svg:x="13cm" svg:y="13.8cm" svg:width="5cm"
     svg:height="1.2cm"><draw:text-box><text:p>Fire exit</text:p></draw:text-box></draw:frame>
  </draw:page>
 </office:drawing></office:body>
</office:document>
"""


def write_floor_plan(path: Path) -> None:
    path.write_text(_ODG, encoding="utf-8")


CASES: tuple[Case, ...] = (
    Case("sports-ruled", "sports-ruled.docx", write_sports(ruled=True), "writer"),
    Case("sports-borderless", "sports-borderless.docx", write_sports(ruled=False), "writer"),
    Case("sports-side-by-side", "sports-side-by-side.html", write_side_by_side, "chrome"),
    Case("lab-protocol", "lab-protocol.docx", write_lab_protocol, "writer"),
    Case("brochure", "brochure.docx", write_brochure, "writer"),
    Case("brochure-pages", "brochure.docx", write_brochure, "pages"),
    Case("museum-guide", "museum-guide.html", write_museum_guide, "chrome"),
    Case("floor-plan", "floor-plan.fodg", write_floor_plan, "draw"),
    Case("programme", "programme.docx", write_programme(short_days=False), "writer"),
    Case(
        "programme-bookmarked",
        "programme.docx",
        write_programme(short_days=False),
        "writer",
        bookmarks=True,
    ),
    Case("programme-short-days", "programme-short-days.docx", write_programme(True), "writer"),
    Case("packing-list", "packing-list.docx", write_packing_list, "writer"),
    Case("packing-list-pages", "packing-list.docx", write_packing_list, "pages"),
    Case("onboarding-ruled", "onboarding-ruled.docx", write_onboarding(ruled=True), "writer"),
    Case(
        "onboarding-borderless",
        "onboarding-borderless.docx",
        write_onboarding(ruled=False),
        "writer",
    ),
    Case("recipe-card", "recipe-card.docx", write_recipe_card, "writer"),
    Case("recipe-card-pages", "recipe-card.docx", write_recipe_card, "pages"),
    Case("course-handout", "course-handout.html", write_course_handout, "chrome"),
    Case("scan", "scan.html", write_scan, "chrome"),
)

# Our own published pages, printed as a reader would print them: two pages of the
# documentation and the one that says what the product is. (The landing page
# prints as 27 pages and 8 MB of photographs, too large to keep here.)
WEB_PAGES = {
    "docs-rollout": f"{DOCS_SITE}/rollout/",
    "docs-context": f"{DOCS_SITE}/context/",
    "docs-about": f"{DOCS_SITE}/about/",
}


# Exporters -----------------------------------------------------------------------


def _run(command: list[str]) -> None:
    subprocess.run(command, check=True, capture_output=True, timeout=180)


def _writer_or_draw(source: Path, target: Path, *, draw: bool, bookmarks: bool) -> None:
    options = [_TAGGED] if bookmarks else [_TAGGED, _NO_BOOKMARKS]
    export = "draw_pdf_Export" if draw else "writer_pdf_Export"
    with tempfile.TemporaryDirectory() as tmp:
        _run(
            [
                SOFFICE,
                f"-env:UserInstallation=file://{tmp}/profile",
                "--headless",
                "--convert-to",
                f"pdf:{export}:{{{','.join(options)}}}",
                "--outdir",
                tmp,
                str(source),
            ]
        )
        shutil.move(Path(tmp) / f"{source.stem}.pdf", target)


def _chrome(url: str, target: Path) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        _run(
            [
                CHROME,
                "--headless",
                "--disable-gpu",
                "--no-pdf-header-footer",
                f"--user-data-dir={tmp}",
                f"--print-to-pdf={target}",
                url,
            ]
        )


def _pages(source: Path, target: Path) -> None:
    script = (
        'tell application "Pages"\n'
        f'  set d to open POSIX file "{source}"\n'
        f'  export d to POSIX file "{target}" as PDF\n'
        "  close d saving no\n"
        "end tell\n"
    )
    # The first call after Pages starts can fail while it opens; the second one works.
    try:
        _run(["/usr/bin/osascript", "-e", script])
    except subprocess.CalledProcessError:
        _run(["/usr/bin/osascript", "-e", script])


def build(case: Case) -> Path:
    source = SOURCES / case.source
    case.write(source)
    target = PDFS / f"{case.name}.pdf"
    if case.exporter in ("writer", "draw"):
        _writer_or_draw(source, target, draw=case.exporter == "draw", bookmarks=case.bookmarks)
    elif case.exporter == "chrome":
        _chrome(source.resolve().as_uri(), target)
    else:
        _pages(source.resolve(), target.resolve())
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("names", nargs="*", help="cases to build; every case when none")
    names = set(parser.parse_args().names)
    SOURCES.mkdir(exist_ok=True)
    PDFS.mkdir(exist_ok=True)
    for case in CASES:
        if not names or case.name in names:
            sys.stdout.write(f"{build(case).relative_to(CORPUS)}\n")
    for name, url in WEB_PAGES.items():
        if not names or name in names:
            target = PDFS / f"{name}.pdf"
            _chrome(url, target)
            sys.stdout.write(f"{target.relative_to(CORPUS)}\n")


if __name__ == "__main__":
    main()
