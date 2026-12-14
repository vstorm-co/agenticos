"""How each producer draws a `Spec` as a PDF.

- `story`: PyMuPDF's own HTML engine. An untagged PDF, the way a report generator
  writes one. Runs anywhere PyMuPDF does.
- `chrome`: Google Chrome's print to PDF of the same HTML. Tagged, with the
  rounded boxes and filled rings a web page is drawn with.
- `writer`: the spec as a Word file, exported by LibreOffice Writer. Tagged, with
  Word's list numbering and table ruling.
- `scan`: another producer's pages as a scanner hands them over - pixels only,
  turned a little, with noise - optionally with the invisible text layer a
  scanner's OCR adds.

`chrome` and `writer` need the applications (on a Mac at the paths below, or
named by `CHROME` and `SOFFICE`); the PDFs they write are committed, so only
regenerating a case needs them.
"""

import html as html_lib
import io
import os
import random
import shutil
import subprocess
import tempfile
import unicodedata
from pathlib import Path
from typing import Literal

import pymupdf
from docx import Document as new_docx
from docx.document import Document as Docx
from docx.enum.section import WD_ORIENT
from docx.enum.text import WD_COLOR_INDEX
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls
from docx.oxml.table import CT_Tc
from docx.shared import Cm, Pt, RGBColor
from docx.text.paragraph import Paragraph as DocxParagraph
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from spec import (
    Heading,
    ListBlock,
    PageBreak,
    Paragraph,
    Picture,
    Spec,
    Table,
    anchors,
    spans,
    width,
)

CHROME = os.environ.get("CHROME", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
SOFFICE = os.environ.get("SOFFICE", "/Applications/LibreOffice.app/Contents/MacOS/soffice")

A4 = pymupdf.paper_rect("a4")
MARGIN = 56.0
WARNING = "#c00000"
HIGHLIGHT = "#fff176"
CHIP = "#eeeeee"
SHADE = "#e8e8e8"

_TAGGED = '"UseTaggedPDF":{"type":"boolean","value":"true"}'
_NO_BOOKMARKS = '"ExportBookmarks":{"type":"boolean","value":"false"}'
_FIXED_DATE = "D:20261201000000Z"


# Pictures ------------------------------------------------------------------------


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    return ImageFont.load_default(size=size)


def picture_png(picture: Picture, seed: int) -> bytes:
    """A deterministic raster for `picture`: its label is drawn in the pixels."""
    rng = random.Random(seed)
    if picture.kind == "logo":
        image = Image.new("RGB", (240, 120), "white")
        d = ImageDraw.Draw(image)
        d.ellipse((10, 10, 110, 110), fill="#2e5aac")
        d.text((122, 40), picture.label, fill="#2e5aac", font=_font(34))
    elif picture.kind == "chart":
        image = Image.new("RGB", (800, 500), "white")
        d = ImageDraw.Draw(image)
        d.text((30, 20), picture.label, fill="black", font=_font(32))
        d.line((70, 440, 770, 440), fill="black", width=3)
        d.line((70, 80, 70, 440), fill="black", width=3)
        for k in range(6):
            height = rng.randint(60, 330)
            d.rectangle((100 + k * 110, 440 - height, 170 + k * 110, 440), fill="#4f81bd")
    elif picture.kind == "diagram":
        image = Image.new("RGB", (800, 400), "white")
        d = ImageDraw.Draw(image)
        for k, name in enumerate(("Input", "Process", "Output")):
            x = 40 + k * 260
            d.rectangle((x, 150, x + 200, 250), outline="black", width=4)
            d.text((x + 30, 185), name, fill="black", font=_font(30))
            if k < 2:
                d.line((x + 200, 200, x + 260, 200), fill="black", width=4)
        d.text((40, 40), picture.label, fill="black", font=_font(32))
    else:
        image = Image.new("RGB", (800, 520), "white")
        d = ImageDraw.Draw(image)
        for y in range(520):
            shade = 120 + y * 100 // 520
            d.line((0, y, 800, y), fill=(shade // 2, shade, 200))
        for _ in range(8):
            x, y, r = rng.randint(0, 800), rng.randint(200, 520), rng.randint(30, 90)
            d.ellipse((x - r, y - r, x + r, y + r), fill=(40, rng.randint(90, 160), 60))
        d.text((30, 30), picture.label, fill="white", font=_font(34))
    out = io.BytesIO()
    image.save(out, "PNG", optimize=True)
    return out.getvalue()


# HTML: story and chrome ----------------------------------------------------------


def _inline(text: str, engine: str) -> str:
    out = []
    for kind, part in spans(text):
        escaped = html_lib.escape(part)
        if kind == "bold":
            out.append(f"<b>{escaped}</b>")
        elif kind == "code":
            radius = "border-radius:3px;padding:0 3px;" if engine == "chrome" else ""
            out.append(
                f'<code style="background-color:{CHIP};{radius}font-family:monospace">'
                f"{escaped}</code>"
            )
        elif kind == "mark":
            out.append(f'<mark style="background-color:{HIGHLIGHT}">{escaped}</mark>')
        elif kind in ("sup", "sub"):
            out.append(f"<{kind}>{escaped}</{kind}>")
        else:
            out.append(escaped)
    return "".join(out)


def _html_list(block: ListBlock, engine: str) -> str:
    """Nested lists the HTML way: a deeper list opens inside the item above it."""
    tag = "ol" if block.ordered else "ul"
    out: list[str] = []
    depth = -1
    for item in block.items:
        if item.depth > depth:
            out.extend(f"<{tag}>" for _ in range(item.depth - depth))
        else:
            out.append("</li>")
            out.extend(f"</{tag}></li>" for _ in range(depth - item.depth))
        out.append(f"<li>{_inline(item.text, engine)}")
        depth = item.depth
    out.append("</li>")
    out.extend(f"</{tag}></li>" for _ in range(depth))
    out.append(f"</{tag}>")
    return "".join(out)


def _html_table(t: Table, engine: str) -> str:
    border = "1px solid #000"
    size = "font-size:8pt;" if t.small else ""
    out = [f'<table style="border-collapse:collapse;{size}">']
    if t.caption:
        out.append(f"<caption>{_inline(t.caption, engine)}</caption>")
    for r, row in enumerate(t.rows):
        out.append("<tr>")
        for cell in row:
            tag = "th" if r < t.header_rows else "td"
            style = "padding:3px 6px;text-align:left;vertical-align:top;"
            if t.style in ("grid", "zebra"):
                style += f"border:{border};"
            elif t.style == "rules":
                style += f"border-bottom:{border};"
            if t.style == "zebra" and r >= t.header_rows and (r - t.header_rows) % 2:
                style += f"background-color:{SHADE};"
            spans_attr = ""
            if cell.rowspan > 1:
                spans_attr += f' rowspan="{cell.rowspan}"'
            if cell.colspan > 1:
                spans_attr += f' colspan="{cell.colspan}"'
            out.append(f'<{tag}{spans_attr} style="{style}">{_inline(cell.text, engine)}</{tag}>')
        out.append("</tr>")
    out.append("</table>")
    return "".join(out)


def html(spec: Spec, engine: Literal["story", "chrome"], column_width: float) -> str:
    """The spec as HTML, pictures named `picture-<n>.png` beside it.

    With several columns, a level-1 heading and a table span them all, as a report
    sets them: Chrome does not span a table with `column-span`, so the blocks between
    two spanning ones are a multi-column box of their own.
    """
    parts: list[str] = []
    wide: set[int] = set()
    picture = 0
    for block in spec.blocks:
        if isinstance(block, Heading | Table) and (isinstance(block, Table) or block.level == 1):
            wide.add(len(parts))
        if isinstance(block, Heading):
            parts.append(f"<h{block.level}>{_inline(block.text, engine)}</h{block.level}>")
        elif isinstance(block, Paragraph):
            style = ""
            if block.tone == "warning":
                style = f' style="color:{WARNING}"'
            elif block.tone == "small":
                style = ' style="font-size:7pt"'
            elif block.tone == "highlight":
                style = f' style="background-color:{HIGHLIGHT}"'
            elif block.tone == "code":
                parts.append(
                    f'<pre style="background-color:{CHIP};padding:6px">'
                    f"{html_lib.escape(block.text)}</pre>"
                )
                continue
            parts.append(f"<p{style}>{_inline(block.text, engine)}</p>")
        elif isinstance(block, ListBlock):
            parts.append(_html_list(block, engine))
        elif isinstance(block, Table):
            parts.append(_html_table(block, engine))
        elif isinstance(block, Picture):
            picture += 1
            px = round(column_width * block.width)
            parts.append(f'<p><img src="picture-{picture}.png" style="width:{px}px"/></p>')
            if block.caption:
                parts.append(f"<p><i>{_inline(block.caption, engine)}</i></p>")
        elif isinstance(block, PageBreak):
            parts.append('<p style="page-break-before:always"></p>')
    if engine == "story":
        return "\n".join(parts)
    body = "\n".join(parts)
    if spec.columns > 1:
        flow = f'<div style="column-count:{spec.columns};column-gap:18pt">'
        runs: list[str] = []
        run: list[str] = []
        for k, part in enumerate(parts):
            if k in wide:
                if run:
                    runs.append(flow + "".join(run) + "</div>")
                    run = []
                runs.append(part)
            else:
                run.append(part)
        if run:
            runs.append(flow + "".join(run) + "</div>")
        body = "\n".join(runs)
    header = ""
    if spec.header:
        header = (
            '<div style="position:fixed;top:-12mm;left:0;font-size:8pt;color:#555">'
            f"{html_lib.escape(spec.header)}</div>"
        )
    return (
        f'<!doctype html><html lang="{spec.language}"><head><meta charset="utf-8">'
        f"<style>@page{{size:A4{' landscape' if spec.landscape else ''};margin:20mm}}"
        "body{font-family:Helvetica,Arial,sans-serif;"
        f"font-size:10.5pt}}{spec.css}</style></head>"
        f"<body>{header}{body}</body></html>"
    )


def _assets(spec: Spec, directory: Path) -> None:
    pictures = [b for b in spec.blocks if isinstance(b, Picture)]
    for k, p in enumerate(pictures, start=1):
        (directory / f"picture-{k}.png").write_bytes(picture_png(p, seed=k))


def page_rect(spec: Spec) -> pymupdf.Rect:
    return pymupdf.Rect(0, 0, A4.height, A4.width) if spec.landscape else A4


def _columns(spec: Spec) -> list[pymupdf.Rect]:
    gap = 18.0
    page = page_rect(spec)
    inner = page.width - 2 * MARGIN
    each = (inner - gap * (spec.columns - 1)) / spec.columns
    return [
        pymupdf.Rect(
            MARGIN + k * (each + gap),
            MARGIN + 14,
            MARGIN + k * (each + gap) + each,
            page.height - MARGIN,
        )
        for k in range(spec.columns)
    ]


def finish(pdf: bytes, *, header: str | None, page_numbers: bool) -> bytes:
    """Draw the running header and page numbers, and fix the dates so a rebuild is stable."""
    doc = pymupdf.open(stream=pdf, filetype="pdf")
    for page in doc:
        if header:
            page.insert_text((MARGIN, MARGIN - 16), header, fontsize=8, color=(0.35, 0.35, 0.35))
        if page_numbers:
            page.insert_text(
                (page.rect.width / 2 - 8, page.rect.height - MARGIN / 2),
                f"{page.number + 1}",
                fontsize=9,
            )
    doc.set_metadata({"creationDate": _FIXED_DATE, "modDate": _FIXED_DATE, "producer": "story"})
    out = doc.tobytes(garbage=3, deflate=True, no_new_id=True)
    doc.close()
    return out


def story_pdf(spec: Spec) -> bytes:
    rects = _columns(spec)
    with tempfile.TemporaryDirectory() as tmp:
        _assets(spec, Path(tmp))
        story = pymupdf.Story(
            html=html(spec, "story", rects[0].width),
            archive=pymupdf.Archive(tmp),
            user_css="body{font-family:sans-serif;font-size:10.5pt}",
        )
        buffer = io.BytesIO()
        writer = pymupdf.DocumentWriter(buffer)
        more = True
        while more:
            device = writer.begin_page(page_rect(spec))
            for rect in rects:
                more, _ = story.place(rect)
                story.draw(device)
                if not more:
                    break
            writer.end_page()
        writer.close()
    return finish(buffer.getvalue(), header=spec.header, page_numbers=spec.page_numbers)


def _run(command: list[str]) -> None:
    # The command is Chrome or soffice on a file this module just wrote.
    subprocess.run(command, check=True, capture_output=True, timeout=180)  # noqa: S603


def chrome_pdf(spec: Spec) -> bytes:
    column = (page_rect(spec).width - 2 * 56.7 - 18 * (spec.columns - 1)) / spec.columns
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _assets(spec, root)
        page = root / "page.html"
        page.write_text(html(spec, "chrome", column), encoding="utf-8")
        target = root / "page.pdf"
        _run(
            [
                CHROME,
                "--headless",
                "--disable-gpu",
                "--no-pdf-header-footer",
                f"--user-data-dir={root / 'profile'}",
                f"--print-to-pdf={target}",
                page.as_uri(),
            ]
        )
        return target.read_bytes()


# Word: writer ---------------------------------------------------------------------


def _runs(paragraph: DocxParagraph, text: str, *, colour: str | None = None) -> None:
    for kind, part in spans(text):
        run = paragraph.add_run(part)
        if colour:
            run.font.color.rgb = RGBColor.from_string(colour.lstrip("#"))
        if kind == "bold":
            run.bold = True
        elif kind == "code":
            run.font.name = "Courier New"
            shade = CHIP.lstrip("#")
            run._r.get_or_add_rPr().append(
                parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:color="auto" w:fill="{shade}"/>')
            )
        elif kind == "mark":
            run.font.highlight_color = WD_COLOR_INDEX.YELLOW
        elif kind == "sup":
            run.font.superscript = True
        elif kind == "sub":
            run.font.subscript = True


def _borders(cell: CT_Tc, sides: tuple[str, ...]) -> None:
    edges = "".join(f'<w:{side} w:val="single" w:sz="6" w:color="000000"/>' for side in sides)
    cell.get_or_add_tcPr().append(parse_xml(f"<w:tcBorders {nsdecls('w')}>{edges}</w:tcBorders>"))


def _docx_table(doc: Docx, t: Table) -> None:
    if t.caption:
        _runs(doc.add_paragraph(style="Caption"), t.caption)
    table = doc.add_table(rows=len(t.rows), cols=width(t))
    if t.style in ("grid", "zebra"):
        table.style = "Table Grid"
    for r, c, cell in anchors(t):
        target = table.cell(r, c)
        if cell.rowspan > 1 or cell.colspan > 1:
            target = target.merge(table.cell(r + cell.rowspan - 1, c + cell.colspan - 1))
        target.text = ""
        paragraph = target.paragraphs[0]
        _runs(paragraph, cell.text)
        for run in paragraph.runs:
            if r < t.header_rows:
                run.bold = True
            if t.small:
                run.font.size = Pt(7)
        if t.style == "rules":
            _borders(target._tc, ("bottom",))
        if t.style == "zebra" and r >= t.header_rows and (r - t.header_rows) % 2:
            target._tc.get_or_add_tcPr().append(
                parse_xml(
                    f'<w:shd {nsdecls("w")} w:val="clear" w:color="auto" '
                    f'w:fill="{SHADE.lstrip("#")}"/>'
                )
            )


def docx_bytes(spec: Spec) -> bytes:
    doc = new_docx()
    section = doc.sections[0]
    section.page_width, section.page_height = Cm(21), Cm(29.7)
    if spec.landscape:
        section.orientation = WD_ORIENT.LANDSCAPE
        section.page_width, section.page_height = Cm(29.7), Cm(21)
    if spec.columns > 1:
        section._sectPr.append(
            parse_xml(f'<w:cols {nsdecls("w")} w:num="{spec.columns}" w:space="360"/>')
        )
    if spec.header:
        section.header.paragraphs[0].text = spec.header
    if spec.page_numbers:
        section.footer.paragraphs[0]._p.append(
            parse_xml(
                f'<w:fldSimple {nsdecls("w")} w:instr="PAGE"><w:r><w:t>1</w:t></w:r></w:fldSimple>'
            )
        )
    picture = 0
    for block in spec.blocks:
        if isinstance(block, Heading):
            heading = doc.add_heading("", block.level)
            _runs(heading, block.text)
        elif isinstance(block, Paragraph):
            paragraph = doc.add_paragraph()
            if block.tone == "code":
                run = paragraph.add_run(block.text)
                run.font.name = "Courier New"
                continue
            _runs(paragraph, block.text, colour=WARNING if block.tone == "warning" else None)
            for run in paragraph.runs:
                if block.tone == "small":
                    run.font.size = Pt(7)
                if block.tone == "highlight":
                    run.font.highlight_color = WD_COLOR_INDEX.YELLOW
        elif isinstance(block, ListBlock):
            base = "List Number" if block.ordered else "List Bullet"
            for item in block.items:
                style = base if item.depth == 0 else f"{base} {min(item.depth + 1, 3)}"
                _runs(doc.add_paragraph(style=style), item.text)
        elif isinstance(block, Table):
            _docx_table(doc, block)
            doc.add_paragraph()
        elif isinstance(block, Picture):
            picture += 1
            column = 16.0 / spec.columns
            doc.add_picture(
                io.BytesIO(picture_png(block, seed=picture)), width=Cm(column * block.width)
            )
            if block.caption:
                _runs(doc.add_paragraph(style="Caption"), block.caption)
        elif isinstance(block, PageBreak):
            doc.add_page_break()
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def writer_pdf(spec: Spec) -> bytes:
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / f"{spec.id}.docx"
        source.write_bytes(docx_bytes(spec))
        _run(
            [
                SOFFICE,
                f"-env:UserInstallation=file://{tmp}/profile",
                "--headless",
                "--convert-to",
                f"pdf:writer_pdf_Export:{{{_TAGGED},{_NO_BOOKMARKS}}}",
                "--outdir",
                tmp,
                str(source),
            ]
        )
        return (Path(tmp) / f"{spec.id}.pdf").read_bytes()


# Scans -------------------------------------------------------------------------------


def scan_pdf(
    source: bytes,
    *,
    dpi: int = 150,
    turn: float = 0.0,
    noise: float = 0.0,
    blur: float = 0.0,
    quality: int = 70,
    text_layer: bool = False,
    seed: int = 1,
) -> bytes:
    """`source`'s pages as a scanner hands them over: grey pixels, turned and noisy.

    `text_layer` adds the source's words as invisible text where they are drawn, as
    a scanner's OCR does; it is only placed right on a page that was not turned.
    """
    rng = random.Random(seed)
    original = pymupdf.open(stream=source, filetype="pdf")
    scanned = pymupdf.open()
    for page in original:
        pixmap = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
        image = Image.frombytes("L", (pixmap.width, pixmap.height), pixmap.samples)
        if turn:
            image = image.rotate(turn, resample=Image.Resampling.BICUBIC, fillcolor=255)
        if blur:
            image = image.filter(ImageFilter.GaussianBlur(blur))
        if noise:
            pixels = image.load()
            assert pixels is not None
            for _ in range(int(image.width * image.height * noise)):
                x, y = rng.randrange(image.width), rng.randrange(image.height)
                pixels[x, y] = rng.choice((0, 90, 180, 255))
        out = io.BytesIO()
        image.save(out, "JPEG", quality=quality)
        target = scanned.new_page(width=page.rect.width, height=page.rect.height)
        target.insert_image(target.rect, stream=out.getvalue())
        if text_layer:
            # As a scanner's OCR writes it: each word sized to the box it covers, so
            # the gaps between words stay gaps, and no ligature a plain font lacks.
            for x0, y0, x1, y1, word, *_ in page.get_text("words"):
                word = unicodedata.normalize("NFKC", word)
                fit = (x1 - x0) / max(
                    pymupdf.get_text_length(word, fontname="helv", fontsize=1), 0.01
                )
                size = min((y1 - y0) * 0.9, fit)
                target.insert_text((x0, y1 - (y1 - y0) * 0.2), word, fontsize=size, render_mode=3)
    original.close()
    scanned.set_metadata({"creationDate": _FIXED_DATE, "modDate": _FIXED_DATE, "producer": "scan"})
    data = scanned.tobytes(garbage=3, deflate=True, no_new_id=True)
    scanned.close()
    return data


def available(producer: str) -> bool:
    """Whether this machine can run `producer`."""
    if producer == "chrome":
        return Path(CHROME).exists() or shutil.which(CHROME) is not None
    if producer == "writer":
        return Path(SOFFICE).exists() or shutil.which(SOFFICE) is not None
    return True
