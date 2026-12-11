"""The hard cases: what real PDFs do to a parser that no tidy export does.

Each one is a habit of some producer seen in the wild:

- the content stream draws the page in an order of its own: bottom line first,
  words shuffled, every character placed on its own;
- the words carry what a reader never sees: soft hyphens, zero-width spaces,
  letter spacing, hyphenation at the end of a justified line, sub- and superscripts;
- the page carries more than its text: a diagonal watermark, a photo behind the
  words, white text on a dark band, a second invisible copy of the text from an
  OCR run over a born-digital file, two thousand map labels, text outside the
  crop box that a reader never sees;
- the layout is not a document's: slides, an invoice's fields, a landscape table,
  a table across two columns, a report printed in Courier with spaces for ruling;
- the file is odd: twenty nested form XObjects, a stream whose `/Length` lies,
  blank pages in the middle, a page turned upside down.
"""

import io
import random
import unicodedata
from collections.abc import Callable

import pymupdf
from cases import (
    WEB,
    Case,
    _bytes,
    _inset,
    _plain_doc,
    _spec,
)
from producers import A4, MARGIN, picture_png
from spec import (
    Cell,
    Heading,
    PageBreak,
    Paragraph,
    Picture,
    Spec,
    Truth,
    bullets,
    table,
)
from text_bank import paragraphs, prose

ALL = ("story", "chrome", "writer")

# Specs ---------------------------------------------------------------------------------

_spec(
    "hard",
    WEB,
    Spec(
        "letter-spaced",
        "Headings set in spaced capitals, as a designer's report sets them.",
        (
            Heading(1, "Quarterly report"),
            Paragraph(prose(1001)),
            Heading(2, "Fleet overview"),
            Paragraph(prose(1002)),
        ),
        css="h1,h2{letter-spacing:0.4em;text-transform:uppercase}",
    ),
)
_LONG = (
    "The internationalisation of the club's responsibilities required extraordinarily "
    "comprehensive recommendations from the representatives of every neighbouring "
    "organisation, and the administration's correspondence about the reconstruction of "
    "the boathouse grew uncharacteristically voluminous."
)
_spec(
    "hard",
    WEB,
    Spec(
        "hyphenated",
        "Justified narrow columns that break long words with a hyphen at the line's end.",
        (
            Heading(1, "Correspondence"),
            *(Paragraph(_LONG) for _ in range(3)),
            Paragraph(prose(1003)),
        ),
        columns=3,
        css="p{text-align:justify;hyphens:auto}",
    ),
)
_spec(
    "hard",
    ALL,
    Spec(
        "invisible-characters",
        "Zero-width spaces, joiners, a byte order mark and soft hyphens inside words.",
        (
            Heading(1, "Ac\u200bcount set\u00adtings"),
            Paragraph(
                "Your pass\u200bword must be changed every ninety days, and the "
                "\ufeffinvoice num\u2060ber is printed on every state\u00adment."
            ),
            Paragraph(
                "Re\u200bset the boat\u00adhouse alarm with the code from the secre\u200btary."
            ),
            Paragraph(prose(1004)),
        ),
    ),
)
_spec(
    "hard",
    ALL,
    Spec(
        "sub-superscripts",
        "Chemistry, exponents, ordinals and note references set raised and lowered.",
        (
            Heading(1, "Water quality"),
            Paragraph(
                "The river carries H,,2,,O with dissolved CO,,2,, and traces of NO,,3,,; "
                "the agency's limit is 10^^3^^ cells per litre."
            ),
            Paragraph("Energy follows E = mc^^2^^, as every 21^^st^^ century textbook says.^^1^^"),
            Paragraph(prose(1005)),
        ),
    ),
)
_spec(
    "hard",
    ALL,
    Spec(
        "landscape-table",
        "A landscape page holding a twelve-column table.",
        (
            Heading(1, "Crew attendance by month"),
            table(
                (
                    "Crew",
                    "Jan",
                    "Feb",
                    "Mar",
                    "Apr",
                    "May",
                    "Jun",
                    "Jul",
                    "Aug",
                    "Sep",
                    "Oct",
                    "Nov",
                ),
                *(
                    (name, *(str((seed * 7 + m * 3) % 20 + 1) for m in range(11)))
                    for seed, name in enumerate(
                        ("Eight A", "Eight B", "Four", "Double", "Juniors", "Masters"), start=1
                    )
                ),
            ),
            Paragraph(prose(1006)),
        ),
        landscape=True,
    ),
)
_spec(
    "hard",
    WEB,
    Spec(
        "columns-with-table",
        "Two columns of text with a table across both in the middle.",
        (
            Heading(1, "Harbour report"),
            *(Paragraph(p) for p in paragraphs(1007, 3)),
            table(
                ("Berth", "Length", "Owner", "Paid"),
                ("A1", "12 m", "Club", "yes"),
                ("A2", "9 m", "Private", "no"),
                ("B4", "15 m", "City", "yes"),
            ),
            *(Paragraph(p) for p in paragraphs(1008, 3)),
        ),
        columns=2,
    ),
)
_SLIDE_CSS = (
    "@page{size:338.7mm 190.5mm;margin:18mm 22mm}body{font-size:20pt}"
    "h1{font-size:34pt;color:#2e5aac}"
)
_spec(
    "hard",
    ("chrome",),
    Spec(
        "slides",
        "A 16:9 deck: a title slide, two slides of bullets, one with a chart.",
        (
            Heading(1, "Season review 2026"),
            Paragraph("Northwind Rowing Club - annual general meeting"),
            PageBreak(),
            Heading(1, "What went well"),
            bullets("Membership up 12%", "New pontoon installed", "Two regatta wins"),
            PageBreak(),
            Heading(1, "What we change next year"),
            bullets("Earlier booking for juniors", (1, "Opens in March"), "A second safety launch"),
            Picture("chart", "Members per year", width=0.45),
        ),
        css=_SLIDE_CSS,
    ),
)
_spec(
    "hard",
    ALL,
    Spec(
        "invoice",
        "An invoice: fields as an unruled grid, line items ruled under the header only.",
        (
            Heading(1, "Invoice INV-2026-0114"),
            table(
                ("Issued", "2026-11-30"),
                ("Due", "2026-12-30"),
                ("Customer", "Harbour Bakery Ltd"),
                ("VAT number", "PL5260001246"),
                header_rows=0,
                style="none",
            ),
            table(
                ("Item", "Qty", "Unit price", "Amount"),
                ("Boat storage, winter season", "2", "€ 450.00", "€ 900.00"),
                ("Launch hire, half day", "1", "€ 120.00", "€ 120.00"),
                ("Cleaning fee", "1", "€ 35.50", "€ 35.50"),
                (Cell("Total due", colspan=3), "€ 1,055.50"),
                style="rules",
            ),
            Paragraph("Please pay by bank transfer to IBAN PL61 1090 1014 0000 0712 1981 2874."),
        ),
    ),
)
_spec(
    "hard",
    WEB,
    Spec(
        "white-on-dark",
        "Headings set in white on dark bands.",
        (
            Heading(1, "Safety briefing"),
            Paragraph(prose(1009)),
            Heading(2, "Cold water"),
            Paragraph(prose(1010)),
        ),
        css="h1,h2{background:#1d2b4a;color:#ffffff;padding:8pt}",
    ),
)


# Hand-built ----------------------------------------------------------------------------


def _layout_lines(text: str, size: float = 10.5, width: float | None = None) -> list[str]:
    """`text` broken into lines that fit the text column, by Helvetica's widths."""
    limit = width or A4.width - 2 * MARGIN
    lines, current = [], ""
    for word in text.split():
        trial = f"{current} {word}".strip()
        if pymupdf.get_text_length(trial, fontname="helv", fontsize=size) > limit and current:
            lines.append(current)
            current = word
        else:
            current = trial
    return [*lines, current] if current else lines


def _hard(
    name: str,
    summary: str,
    make: Callable[[], bytes],
    text: list[str],
    *,
    optional: tuple[str, ...] = (),
    forbidden: tuple[str, ...] = (),
    pictures: int | None = 0,
) -> Case:
    found = Truth(
        name,
        "draw",
        "hard",
        summary,
        text,
        pictures=pictures,
        structure=False,
        optional=list(optional),
        forbidden=list(forbidden),
    )
    return Case(name, "draw", "hard", make, found)


_BODY = paragraphs(1100, 3)


def _reversed_stream() -> bytes:
    """Every line drawn bottom first: the content stream's order is not the page's."""
    doc = pymupdf.open()
    page = doc.new_page()
    placed: list[tuple[float, str]] = []
    y = MARGIN + 12
    for paragraph in _BODY:
        for line in _layout_lines(paragraph):
            placed.append((y, line))
            y += 14
        y += 10
    for y, line in reversed(placed):
        page.insert_text((MARGIN, y), line, fontsize=10.5)
    return _bytes(doc)


def _words_shuffled() -> bytes:
    """Each word its own object, drawn in random order, as design tools export text."""
    doc = pymupdf.open()
    page = doc.new_page()
    placed: list[tuple[float, float, str]] = []
    y = MARGIN + 12
    space = pymupdf.get_text_length(" ", fontname="helv", fontsize=10.5)
    for paragraph in _BODY:
        for line in _layout_lines(paragraph):
            x = MARGIN
            for word in line.split():
                placed.append((x, y, word))
                x += pymupdf.get_text_length(word, fontname="helv", fontsize=10.5) + space
            y += 14
        y += 10
    random.Random(11).shuffle(placed)
    for x, y, word in placed:
        page.insert_text((x, y), word, fontsize=10.5)
    return _bytes(doc)


def _char_by_char() -> bytes:
    """Each character placed on its own, the way some report engines position glyphs."""
    doc = pymupdf.open()
    page = doc.new_page()
    y = MARGIN + 12
    for paragraph in _BODY:
        for line in _layout_lines(paragraph):
            x = MARGIN
            for char in line:
                if char != " ":
                    page.insert_text((x, y), char, fontsize=10.5)
                x += pymupdf.get_text_length(char, fontname="helv", fontsize=10.5)
            y += 14
        y += 10
    return _bytes(doc)


_WATERMARK = "CONFIDENTIAL"
_STAMP = "Draft v3"


def _watermarked() -> bytes:
    """Two pages of text under a diagonal watermark and a stamp, on every page."""
    doc = pymupdf.open()
    halves = [paragraphs(1110, 3), paragraphs(1111, 3)]
    for half in halves:
        page = doc.new_page()
        page.insert_textbox(
            _inset(page.rect, MARGIN, MARGIN, -MARGIN, -MARGIN), "\n\n".join(half), fontsize=10.5
        )
        centre = pymupdf.Point(page.rect.width / 2, page.rect.height / 2)
        page.insert_text(
            centre - (190, -20),
            _WATERMARK,
            fontsize=64,
            color=(0.85, 0.85, 0.85),
            morph=(centre, pymupdf.Matrix(-45)),
            fill_opacity=0.5,
        )
        page.insert_text((page.rect.width - 120, 40), _STAMP, fontsize=12, color=(0.8, 0.1, 0.1))
    return _bytes(doc)


def _text_on_photo() -> bytes:
    """A flyer: a photo across the whole page, the text printed over it."""
    doc = pymupdf.open()
    page = doc.new_page()
    photo = picture_png(Picture("photo", ""), seed=21)
    page.insert_image(page.rect, stream=photo, keep_proportion=False)
    page.insert_textbox(
        _inset(page.rect, MARGIN, MARGIN, -MARGIN, -MARGIN),
        "Open day at the boathouse\n\n" + "\n\n".join(_BODY[:2]),
        fontsize=12,
        color=(0.05, 0.05, 0.1),
    )
    return _bytes(doc)


_TRIM = "Printer's note: trim the bleed along this edge."


def _crop_box() -> bytes:
    """Text inside the crop box, and a printer's note outside it that no reader sees."""
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_textbox(
        pymupdf.Rect(MARGIN, MARGIN, A4.width - MARGIN, 600), "\n\n".join(_BODY), fontsize=10.5
    )
    page.insert_text((MARGIN, A4.height - 20), _TRIM, fontsize=9)
    page.set_cropbox(pymupdf.Rect(0, 0, A4.width, A4.height - 100))
    return _bytes(doc)


def _nested_xobjects() -> bytes:
    """The page's text twenty form XObjects deep, as imposition tools nest pages."""
    inner = _plain_doc()
    for _ in range(20):
        outer = pymupdf.open()
        page = outer.new_page(width=A4.width, height=A4.height)
        page.show_pdf_page(page.rect, inner, 0)
        inner.close()
        inner = outer
    return _bytes(inner)


def _lying_length() -> bytes:
    """A content stream whose `/Length` says less than the stream holds."""
    lines = "".join(
        f"BT /F1 11 Tf 56 {760 - 16 * k} Td ({line}) Tj ET\n"
        for k, line in enumerate(_layout_lines(_BODY[0], size=11))
    ).encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >> >> >>"
        ),
        b"<< /Length " + str(len(lines) // 3).encode() + b" >>\nstream\n" + lines + b"endstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f"{number} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    out.writelines(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
    out.write(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return out.getvalue()


def _blank_pages_between() -> bytes:
    doc = pymupdf.open()
    for body in (_BODY[0], "", "", _BODY[1], ""):
        page = doc.new_page()
        if body:
            page.insert_textbox(
                _inset(page.rect, MARGIN, MARGIN, -MARGIN, -MARGIN), body, fontsize=10.5
            )
    return _bytes(doc)


def _upside_down() -> bytes:
    doc = _plain_doc()
    doc[0].set_rotation(180)
    return _bytes(doc)


def _ocr_over_digital() -> bytes:
    """A born-digital page someone ran OCR over: an invisible copy of every word on top."""
    doc = _plain_doc()
    page = doc[0]
    for x0, y0, x1, y1, word, *_ in page.get_text("words"):
        word = unicodedata.normalize("NFKC", word)
        fit = (x1 - x0) / max(pymupdf.get_text_length(word, fontname="helv", fontsize=1), 0.01)
        page.insert_text(
            (x0 + 0.4, y1 - (y1 - y0) * 0.2 + 0.3),
            word,
            fontsize=min((y1 - y0) * 0.9, fit),
            render_mode=3,
        )
    return _bytes(doc)


_MAP_TITLE = "Moorings and landmarks of the estuary"
_MAP_LABELS = [
    f"{('Buoy', 'Pier', 'Wreck', 'Light', 'Rock', 'Bank')[k % 6]} {k}" for k in range(2000)
]


def _map_labels() -> bytes:
    """Two thousand tiny labels over the page, under a title and a paragraph.

    Each sits in a cell of its own, a little off its centre, so no two touch, as
    a map keeps its labels apart; they are drawn in no order.
    """
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((MARGIN, MARGIN), _MAP_TITLE, fontsize=16)
    page.insert_textbox(
        pymupdf.Rect(MARGIN, MARGIN + 14, A4.width - MARGIN, MARGIN + 80), _BODY[0], fontsize=10.5
    )
    rng = random.Random(3)
    columns, top, width, height = 30, 175.0, 18.5, 7.6
    cells = [(k % columns, k // columns) for k in range(len(_MAP_LABELS))]
    rng.shuffle(cells)
    for label, (column, row) in zip(_MAP_LABELS, cells, strict=True):
        x = 20 + column * width + rng.uniform(0, 2)
        y = top + row * height + rng.uniform(0, 2)
        page.insert_text((x, y), label, fontsize=3)
    return _bytes(doc)


_LEDGER = [
    ("Account", "Budget", "Actual", "Variance"),
    ("Boat repairs", "12,000", "13,450", "-1,450"),
    ("Energy", "8,500", "7,980", "520"),
    ("Insurance", "4,200", "4,200", "0"),
    ("Events", "6,000", "6,730", "-730"),
]


def _monospace_report() -> bytes:
    """A ledger printed in Courier, its columns made of spaces, as old systems print."""
    doc = pymupdf.open()
    page = doc.new_page()
    y = MARGIN + 12
    page.insert_text((MARGIN, y), "MONTHLY LEDGER - NOVEMBER 2026", fontsize=10, fontname="cour")
    for row in _LEDGER:
        y += 14
        line = f"{row[0]:<16}{row[1]:>10}{row[2]:>10}{row[3]:>10}"
        page.insert_text((MARGIN, y), line, fontsize=10, fontname="cour")
    return _bytes(doc)


def cases() -> list[Case]:
    body = list(_BODY)
    ledger = ["MONTHLY LEDGER - NOVEMBER 2026", *(" ".join(row) for row in _LEDGER)]
    return [
        _hard("reversed-stream", "Lines drawn bottom first.", _reversed_stream, body),
        _hard(
            "words-shuffled",
            "Every word its own object, drawn in random order.",
            _words_shuffled,
            body,
        ),
        _hard("char-by-char", "Every character placed on its own.", _char_by_char, body),
        _hard(
            "watermark",
            "A diagonal watermark and a stamp on every page.",
            _watermarked,
            [*paragraphs(1110, 3), *paragraphs(1111, 3)],
            optional=(_WATERMARK, _WATERMARK, _STAMP, _STAMP),
        ),
        _hard(
            "text-on-photo",
            "Text printed over a photo that fills the page.",
            _text_on_photo,
            ["Open day at the boathouse", *body[:2]],
            pictures=None,
        ),
        _hard(
            "crop-box",
            "A printer's note outside the crop box.",
            _crop_box,
            body,
            forbidden=("Printer's note",),
        ),
        _hard(
            "nested-xobjects",
            "The text twenty form XObjects deep.",
            _nested_xobjects,
            list(paragraphs(500, 3)),
        ),
        _hard(
            "lying-length",
            "A content stream longer than its /Length says.",
            _lying_length,
            [_BODY[0]],
        ),
        _hard(
            "blank-pages-between",
            "Blank pages between and after the text.",
            _blank_pages_between,
            body[:2],
        ),
        _hard("upside-down", "A page turned upside down.", _upside_down, list(paragraphs(500, 3))),
        _hard(
            "ocr-over-digital",
            "An invisible OCR copy of every word over the born-digital text.",
            _ocr_over_digital,
            list(paragraphs(500, 3)),
        ),
        _hard(
            "map-labels",
            "Two thousand tiny labels under a title and a paragraph.",
            _map_labels,
            [_MAP_TITLE, _BODY[0]],
            optional=tuple(_MAP_LABELS),
        ),
        _hard(
            "monospace-report",
            "A ledger in Courier, its columns made of spaces.",
            _monospace_report,
            ledger,
        ),
    ]
