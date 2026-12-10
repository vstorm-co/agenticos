"""Every case of the parsing benchmark, and what each one's PDF should parse to.

Three kinds:

- a `Spec` drawn by several producers (`producers.py`): the same words and
  structure as a report generator, Chrome and LibreOffice write them;
- a scan of one of those, its words only in pixels (or under an invisible OCR
  layer);
- a PDF built by hand, for what no producer draws on request: vector figures,
  broken files, encryption, annotations and forms, odd page sizes.

`build(case)` makes a case's PDF; the PDFs are committed under `pdf/`, so a run
needs none of the producers. `generate.py` rebuilds them.
"""

import random
from collections.abc import Callable
from dataclasses import dataclass, replace

import pymupdf
from producers import A4, MARGIN, chrome_pdf, scan_pdf, story_pdf, writer_pdf
from spec import (
    Cell,
    Expectation,
    Heading,
    PageBreak,
    Paragraph,
    Picture,
    Spec,
    TableStyle,
    Truth,
    bullets,
    table,
    truth,
)
from text_bank import paragraphs, prose

ALL = ("story", "chrome", "writer")
WEB = ("story", "chrome")


@dataclass(frozen=True)
class Case:
    """One PDF of the benchmark: its file name, how it is made, what it should give."""

    name: str
    producer: str
    category: str
    make: Callable[[], bytes]
    truth: Truth

    @property
    def file(self) -> str:
        return f"{self.name}.{self.producer}.pdf"


# Specs ------------------------------------------------------------------------------

_P = paragraphs


def _report(seed: int, sections: int, per: int) -> tuple[Heading | Paragraph, ...]:
    blocks: list[Heading | Paragraph] = []
    for k in range(sections):
        blocks.append(
            Heading(
                2,
                f"Section {k + 1}: {('Operations', 'Finance', 'Members', 'Training', 'Facilities')[k % 5]}",
            )
        )
        blocks += [Paragraph(p) for p in _P(seed + k, per, 5)]
    return tuple(blocks)


SPECS: dict[str, tuple[str, tuple[str, ...], Spec]] = {}


def _spec(category: str, producers: tuple[str, ...], spec: Spec) -> Spec:
    SPECS[spec.id] = (category, producers, spec)
    return spec


PLAIN = _spec(
    "text",
    ALL,
    Spec(
        "plain-prose",
        "A heading and four paragraphs, one column.",
        (Heading(1, "Annual report of the rowing club"), *(Paragraph(p) for p in _P(1, 4))),
    ),
)
_spec(
    "layout",
    ALL,
    Spec(
        "two-columns",
        "Two text columns with headings; reading order runs down one column, then the next.",
        (Heading(1, "Harbour district logistics"), *_report(10, 4, 3)),
        columns=2,
    ),
)
_spec(
    "layout",
    WEB,
    Spec(
        "three-columns",
        "Three narrow columns, as a newsletter is set.",
        (Heading(1, "Club newsletter"), *_report(20, 3, 3)),
        columns=3,
    ),
)
_spec(
    "layout",
    ("story", "writer"),
    Spec(
        "long-report",
        "Thirty pages with a running header and page numbers that are not text.",
        (Heading(1, "Quarterly operations report"), *_report(30, 18, 5)),
        header="Northwind Rowing Club - Quarterly operations report",
        page_numbers=True,
    ),
)
_spec(
    "text",
    ALL,
    Spec(
        "multilingual",
        "Polish, German, Greek and Russian paragraphs with their own letters.",
        (
            Heading(1, "Zażółć gęślą jaźń"),
            Paragraph(
                "Łódź i Gdańsk to miasta, w których klub wiosłował najczęściej; źródła podają też Kraków."
            ),
            Paragraph(
                "Die Größe des Bootshauses überrascht Besucher, außerdem gibt es eine Küche für alle Mitglieder."
            ),
            Paragraph("Η λέσχη κωπηλασίας οργανώνει αγώνες κάθε καλοκαίρι στο λιμάνι της πόλης."),
            Paragraph("Гребной клуб открыт каждый день с семи утра до девяти вечера."),
            Paragraph(
                "Ñandú, façade, naïve, crème brûlée and smørrebrød are spelled with their accents."
            ),
        ),
    ),
)
_spec(
    "text",
    ("chrome",),
    Spec(
        "scripts-cjk-rtl",
        "Chinese, Japanese, Arabic and Hebrew paragraphs, two of them right to left.",
        (
            Heading(1, "International members"),
            Paragraph("划船俱乐部每天早上七点开门。"),
            Paragraph("ボートクラブは毎朝七時に開きます。"),
            Paragraph("يفتح نادي التجديف أبوابه كل صباح في الساعة السابعة."),
            Paragraph("מועדון החתירה נפתח בכל בוקר בשעה שבע."),
            Paragraph(prose(40)),
        ),
    ),
)
_spec(
    "text",
    ALL,
    Spec(
        "typography",
        "Ligatures, quotes, dashes, numbers with separators, symbols and a superscript.",
        (
            Heading(1, "Office efficiency figures"),
            Paragraph(
                "The office staff finished the fluffy soufflé efficiently; the official figures follow."
            ),
            Paragraph(
                "“Quoted” and ‘single’ text — with an em dash – and an en dash, plus an ellipsis…"
            ),
            Paragraph(
                "Revenue rose 12.5% to €1,234,567.89 (±0.3) while costs fell to $987,654; 3 × 4 ≤ 12 ≥ 11."
            ),
            Paragraph(
                "Contact: secretary@example.org, +48 22 123 45 67, ul. Wiosłowa 7/12, 00-950 Warszawa."
            ),
            Paragraph(prose(41)),
        ),
    ),
)
_spec(
    "text",
    ALL,
    Spec(
        "sizes",
        "Small print beside a body paragraph, and a very large title.",
        (
            Heading(1, "Big"),
            Paragraph(prose(42)),
            Paragraph(
                "Terms apply. The club may change the fees with thirty days of notice to members.",
                tone="small",
            ),
            Paragraph(prose(43)),
        ),
    ),
)
_spec(
    "headings",
    ALL,
    Spec(
        "heading-levels",
        "Four heading levels, each with a paragraph under it.",
        (
            Heading(1, "Membership handbook"),
            Paragraph(prose(50)),
            Heading(2, "Joining the club"),
            Paragraph(prose(51)),
            Heading(3, "Fees and payment"),
            Paragraph(prose(52)),
            Heading(4, "Reduced fees for students"),
            Paragraph(prose(53)),
            Heading(2, "Using the boats"),
            Paragraph(prose(54)),
            Heading(3, "Booking a boat"),
            Paragraph(prose(55)),
        ),
    ),
)
_spec(
    "lists",
    ALL,
    Spec(
        "lists",
        "Bulleted and numbered lists, nested three deep, items that wrap.",
        (
            Heading(1, "Checklist for the regatta"),
            Paragraph("Before the day:"),
            bullets(
                "Book the safety launch",
                (1, "Confirm the driver"),
                (1, "Fill the fuel tank"),
                (2, "Check the spare can"),
                "Print the race programme",
                "Order the lunch from the bakery on the corner, with a vegetarian option for every crew and enough water for the whole afternoon",
            ),
            Paragraph("On the day:"),
            bullets(
                "Open the boathouse",
                "Brief the marshals",
                (1, "Hand out radios"),
                (1, "Agree the signals"),
                "Start the first race",
                ordered=True,
            ),
            Paragraph(prose(60)),
        ),
    ),
)
_spec(
    "formatting",
    ALL,
    Spec(
        "marks",
        "Bold, inline code, highlights, a warning in red and a code block.",
        (
            Heading(1, "Running the booking script"),
            Paragraph(
                "Run `book --boat 4` to reserve the **coxed four** for an outing; the ==booking closes at noon==."
            ),
            Paragraph("Warning: never take a boat out alone after dark.", tone="warning"),
            Paragraph(
                "All bookings are listed in the ==shared calendar== and the `bookings.csv` export."
            ),
            Paragraph("book --boat 4 --from 07:00 --to 09:00", tone="code"),
            Paragraph(prose(61)),
        ),
    ),
)

_ROWS = (
    ("Region", "Boats", "Members", "Fee"),
    ("North", "12", "140", "€ 210"),
    ("South", "9", "96", "€ 180"),
    ("East", "15", "171", "€ 230"),
    ("West", "7", "64", "€ 150"),
)
_STYLES: tuple[TableStyle, ...] = ("grid", "rules", "none", "zebra")
for style in _STYLES:
    _spec(
        "tables",
        ALL,
        Spec(
            f"table-{style}",
            f"A five-row table ruled `{style}`, between two paragraphs.",
            (
                Heading(1, "Boats by region"),
                Paragraph(prose(70)),
                table(*_ROWS, style=style),
                Paragraph(prose(71)),
            ),
        ),
    )
_spec(
    "tables",
    ALL,
    Spec(
        "table-merged",
        "Two header rows, cells spanning rows and columns.",
        (
            Heading(1, "Results by season"),
            table(
                (Cell("Crew", rowspan=2), Cell("2025", colspan=2), Cell("2026", colspan=2)),
                ("Spring", "Autumn", "Spring", "Autumn"),
                (Cell("Men's eight", rowspan=2), "1st", "3rd", "2nd", "1st"),
                ("4:51", "5:02", "4:58", "4:49"),
                ("Women's four", "2nd", "2nd", Cell("did not start", colspan=2)),
                header_rows=2,
            ),
            Paragraph(prose(72)),
        ),
    ),
)
_spec(
    "tables",
    ALL,
    Spec(
        "table-multiline",
        "Cells holding several lines of text.",
        (
            Heading(1, "Equipment notes"),
            table(
                ("Item", "Condition", "Action"),
                (
                    "Coxed four",
                    "Hull scratched along the port side after the spring regatta",
                    "Repair before the summer season, quote requested from the yard",
                ),
                ("Single scull", "Good", "None"),
                (
                    "Launch engine",
                    "Starts only after several attempts when cold",
                    "Service by the supplier in Gdansk",
                ),
            ),
        ),
    ),
)
_spec(
    "tables",
    ALL,
    Spec(
        "table-long",
        "Seventy rows that run over several pages, the header row written once.",
        (
            Heading(1, "Boat register"),
            table(
                ("No.", "Boat", "Type", "Year", "Rack"),
                *(
                    (
                        str(n),
                        f"{('Swift', 'Heron', 'Comet', 'Otter', 'Falcon', 'Pike')[n % 6]} {n}",
                        ("single", "double", "four", "eight")[n % 4],
                        str(1990 + n % 33),
                        f"R{n % 12 + 1}",
                    )
                    for n in range(1, 71)
                ),
            ),
        ),
    ),
)
_spec(
    "tables",
    ALL,
    Spec(
        "table-wide",
        "Ten columns of figures in a small font.",
        (
            Heading(1, "Monthly accounts"),
            table(
                ("Account", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Total"),
                *(
                    (
                        name,
                        *(f"{(seed * 37 + m * 113) % 9000 + 1000:,}" for m in range(8)),
                        f"{sum((seed * 37 + m * 113) % 9000 + 1000 for m in range(8)):,}",
                    )
                    for seed, name in enumerate(
                        ("Fees", "Rentals", "Events", "Grants", "Repairs", "Energy", "Insurance"),
                        start=1,
                    )
                ),
                small=True,
            ),
        ),
    ),
)
_spec(
    "tables",
    ALL,
    Spec(
        "table-empty-cells",
        "A table with empty cells in the body.",
        (
            Heading(1, "Attendance"),
            table(
                ("Name", "Mon", "Tue", "Wed", "Thu"),
                ("Anna", "yes", "", "yes", ""),
                ("Bartek", "", "yes", "", "yes"),
                ("Celina", "yes", "yes", "", ""),
            ),
        ),
    ),
)
_spec(
    "tables",
    ALL,
    Spec(
        "table-captions",
        "Two captioned tables with prose between them.",
        (
            Heading(1, "Fees"),
            table(
                ("Membership", "Fee"),
                ("Adult", "€ 240"),
                ("Student", "€ 120"),
                caption="Table 1. Annual fees",
            ),
            Paragraph(prose(73)),
            table(
                ("Storage", "Fee"),
                ("Single", "€ 90"),
                ("Eight", "€ 300"),
                caption="Table 2. Winter storage",
            ),
            Paragraph(prose(74)),
        ),
    ),
)
_spec(
    "pictures",
    ALL,
    Spec(
        "pictures",
        "A photo, a chart, a diagram and a logo, two with captions.",
        (
            Heading(1, "The season in pictures"),
            Paragraph(prose(80)),
            Picture("photo", "Regatta 2026", caption="Figure 1. The start of the eights final"),
            Paragraph(prose(81)),
            Picture("chart", "Members per year", caption="Figure 2. Membership since 2019"),
            Picture("diagram", "Booking flow", width=0.8),
            Paragraph(prose(82)),
            Picture("logo", "NRC", width=0.25),
        ),
    ),
)
_spec(
    "pictures",
    WEB,
    Spec(
        "picture-grid",
        "Six small photos one after another, then text.",
        (
            Heading(1, "Crews"),
            *(Picture("photo", f"Crew {k}", width=0.3) for k in range(1, 7)),
            Paragraph(prose(83)),
        ),
    ),
)
_spec(
    "scale",
    ("story",),
    Spec(
        "many-pages",
        "Two hundred short pages: the cost of length.",
        tuple(
            block
            for k in range(200)
            for block in (Heading(2, f"Entry {k + 1}"), Paragraph(prose(900 + k, 2)), PageBreak())
        )[:-1],
    ),
)


# Hand-built PDFs -------------------------------------------------------------------------


def _inset(
    rect: pymupdf.Rect, left: float, top: float, right: float, bottom: float
) -> pymupdf.Rect:
    return pymupdf.Rect(rect.x0 + left, rect.y0 + top, rect.x1 + right, rect.y1 + bottom)


def _new() -> tuple[pymupdf.Document, pymupdf.Page]:
    doc = pymupdf.open()
    return doc, doc.new_page(width=A4.width, height=A4.height)


def _bytes(doc: pymupdf.Document) -> bytes:
    doc.set_metadata(
        {"creationDate": "D:20261201000000Z", "modDate": "D:20261201000000Z", "producer": "draw"}
    )
    data = doc.tobytes(garbage=3, deflate=True, no_new_id=True)
    doc.close()
    return data


def _text(
    page: pymupdf.Page, top: float, text: str, *, size: float = 10.5, bottom: float | None = None
) -> float:
    """Write `text` across the page from `top`; returns where the next block starts."""
    rect = pymupdf.Rect(MARGIN, top, A4.width - MARGIN, bottom or A4.height - MARGIN)
    spare = page.insert_textbox(rect, text, fontsize=size, fontname="helv")
    if spare < 0:
        raise ValueError(f"text does not fit below {top}")
    return rect.y1 - spare + size


def _drawn(
    name: str,
    summary: str,
    draw: Callable[[pymupdf.Page, float], tuple[float, list[str]]],
    pictures: int | None,
) -> Case:
    intro, outro = prose(300 + len(name)), prose(400 + len(name))
    title = summary.split(":")[0]

    def make() -> bytes:
        doc, page = _new()
        y = _text(page, MARGIN, title, size=18)
        y = _text(page, y + 4, intro)
        y, _ = draw(page, y + 10)
        _text(page, y + 14, outro)
        return _bytes(doc)

    _, labels = draw(_new()[1], 0.0)
    return Case(
        name,
        "draw",
        "vectors",
        make,
        Truth(
            name,
            "draw",
            "vectors",
            summary,
            [title, intro, outro],
            pictures=pictures,
            structure=False,
            optional=labels,
        ),
    )


def _flowchart(page: pymupdf.Page, top: float) -> tuple[float, list[str]]:
    labels = ["Order received", "Check stock", "Pack parcel", "Send invoice"]
    for k, label in enumerate(labels):
        box = pymupdf.Rect(MARGIN + k * 125, top + 20, MARGIN + k * 125 + 100, top + 70)
        page.draw_rect(box, color=(0.1, 0.2, 0.5), fill=(0.9, 0.93, 1), width=1.2)
        page.insert_textbox(_inset(box, 6, 14, -6, 0), label, fontsize=9.5, align=1)
        if k:
            y = box.y0 + 25
            page.draw_line((box.x0 - 25, y), (box.x0 - 2, y), color=(0, 0, 0), width=1)
            page.draw_polyline(
                [(box.x0 - 7, y - 4), (box.x0 - 2, y), (box.x0 - 7, y + 4)],
                color=(0, 0, 0),
                fill=(0, 0, 0),
            )
    diamond = [
        (300, top + 95),
        (345, top + 125),
        (300, top + 155),
        (255, top + 125),
        (300, top + 95),
    ]
    page.draw_polyline(diamond, color=(0.5, 0.2, 0.1), fill=(1, 0.95, 0.9), width=1.2)
    page.insert_text((281, top + 128), "In stock?", fontsize=8.5)
    page.draw_line((300, top + 70), (300, top + 95), color=(0, 0, 0))
    return top + 170, [*labels, "In stock?"]


def _bar_chart(page: pymupdf.Page, top: float) -> tuple[float, list[str]]:
    x0, y0, height = MARGIN + 40, top + 200, 170
    page.draw_line((x0, y0), (x0 + 380, y0), color=(0, 0, 0), width=1)
    page.draw_line((x0, y0), (x0, y0 - height), color=(0, 0, 0), width=1)
    labels = ["Members per year"]
    page.insert_text((x0 + 120, top + 12), labels[0], fontsize=11)
    for tick in range(0, 201, 50):
        y = y0 - tick * height / 200
        page.draw_line((x0 - 4, y), (x0, y), color=(0, 0, 0))
        page.insert_text((x0 - 28, y + 3), str(tick), fontsize=8)
        labels.append(str(tick))
    for k, (year, value) in enumerate(
        zip(range(2019, 2027), (90, 104, 98, 121, 140, 152, 171, 188), strict=True)
    ):
        x = x0 + 12 + k * 46
        page.draw_rect(
            pymupdf.Rect(x, y0 - value * height / 200, x + 30, y0),
            color=None,
            fill=(0.25, 0.45, 0.75),
        )
        page.insert_text((x + 2, y0 + 12), str(year), fontsize=8)
        labels.append(str(year))
    return y0 + 20, labels


def _decor(page: pymupdf.Page, top: float) -> tuple[float, list[str]]:
    """A page border, a filled band and a callout box: drawn, but nothing to picture."""
    page.draw_rect(_inset(page.rect, 24, 24, -24, -24), color=(0.6, 0.6, 0.6), width=0.8)
    page.draw_rect(pymupdf.Rect(0, 0, page.rect.width, 30), color=None, fill=(0.15, 0.25, 0.45))
    box = pymupdf.Rect(MARGIN, top, A4.width - MARGIN, top + 80)
    page.draw_rect(box, color=(0.8, 0.5, 0.1), fill=(1, 0.97, 0.88), width=1.5, radius=0.08)
    page.insert_textbox(_inset(box, 12, 12, -12, -8), _CALLOUT, fontsize=10.5, fontname="helv")
    return box.y1, []


_CALLOUT = "Remember: the boathouse closes at nine in the evening, and the last boat must be back on its rack by half past eight."


def _many_paths(page: pymupdf.Page, top: float) -> tuple[float, list[str]]:
    """Five thousand small marks: a dotted texture behind nothing in particular."""
    rng = random.Random(5)
    shape = page.new_shape()
    for _ in range(5000):
        x, y = rng.uniform(30, A4.width - 30), rng.uniform(top, top + 260)
        shape.draw_circle((x, y), rng.uniform(0.6, 1.8))
    shape.finish(color=None, fill=(0.75, 0.82, 0.9))
    shape.commit()
    return top + 270, []


def _decor_case() -> Case:
    case = _drawn(
        "vector-decor",
        "Page decoration: a border, a band and a callout box that are not figures",
        _decor,
        0,
    )
    return replace(
        case, truth=replace(case.truth, text=[*case.truth.text[:2], _CALLOUT, case.truth.text[2]])
    )


def _single(
    name: str,
    summary: str,
    make: Callable[[], bytes],
    text: list[str],
    *,
    expect: Expectation = "ok",
    pictures: int | None = 0,
    optional: tuple[str, ...] = (),
    forbidden: tuple[str, ...] = (),
) -> Case:
    found = Truth(
        name,
        "draw",
        "robustness",
        summary,
        text,
        pictures=pictures,
        expect=expect,
        structure=False,
        optional=list(optional),
        forbidden=list(forbidden),
    )
    return Case(name, "draw", "robustness", make, found)


_BODY = paragraphs(500, 3)


def _plain_doc(
    body: list[str] | None = None,
    *,
    size: tuple[float, float] = (A4.width, A4.height),
    font: float = 10.5,
) -> pymupdf.Document:
    doc = pymupdf.open()
    page = doc.new_page(width=size[0], height=size[1])
    rect = (
        _inset(page.rect, MARGIN, MARGIN, -MARGIN, -MARGIN)
        if size[0] > 300
        else _inset(page.rect, 14, 14, -14, -14)
    )
    page.insert_textbox(rect, "\n\n".join(body or _BODY), fontsize=font, fontname="helv")
    return doc


def _empty() -> bytes:
    doc = pymupdf.open()
    doc.new_page()
    return _bytes(doc)


def _encrypted(*, user: str) -> Callable[[], bytes]:
    def make() -> bytes:
        doc = _plain_doc()
        data = doc.tobytes(
            encryption=pymupdf.PDF_ENCRYPT_AES_256,
            owner_pw="owner-secret",
            user_pw=user,
            permissions=pymupdf.PDF_PERM_PRINT,
            no_new_id=True,
        )
        doc.close()
        return data

    return make


def _plain_bytes() -> bytes:
    return _bytes(_plain_doc())


def _truncated() -> bytes:
    data = _plain_bytes()
    return data[: len(data) * 3 // 5]


def _broken_xref() -> bytes:
    doc = _plain_doc()
    data = doc.tobytes(garbage=0, deflate=False, no_new_id=True)
    doc.close()
    at = data.rindex(b"startxref")
    return data[:at] + b"startxref\n999999\n%%EOF\n"


def _rotated() -> bytes:
    doc = _plain_doc()
    doc[0].set_rotation(90)
    return _bytes(doc)


_SIDEBAR = "Draft for the committee"


def _rotated_text() -> bytes:
    doc = _plain_doc()
    doc[0].insert_text((30, 500), _SIDEBAR, fontsize=12, rotate=90, color=(0.5, 0.5, 0.5))
    return _bytes(doc)


_NOTE = "Check these figures with the treasurer"
_FIELD = "Jane Example"


def _annotated() -> bytes:
    doc = _plain_doc()
    page = doc[0]
    page.add_text_annot((300, 60), _NOTE)
    words = page.get_text("words")
    page.add_highlight_annot(pymupdf.Rect(words[3][:4]))
    widget = pymupdf.Widget()
    widget.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
    widget.field_name = "member_name"
    widget.field_value = _FIELD
    widget.rect = pymupdf.Rect(MARGIN, 700, 300, 720)
    page.add_widget(widget)
    box = pymupdf.Widget()
    box.field_type = pymupdf.PDF_WIDGET_TYPE_CHECKBOX
    box.field_name = "paid"
    box.field_value = True
    box.rect = pymupdf.Rect(320, 700, 334, 714)
    page.add_widget(box)
    return _bytes(doc)


_ADDED = "Addendum: the committee approved the budget on the second of December."


def _incremental() -> bytes:
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "doc.pdf"
        _plain_doc().save(path, no_new_id=True)
        doc = pymupdf.open(path)
        doc[0].insert_text((MARGIN, 760), _ADDED, fontsize=10.5)
        doc.saveIncr()
        doc.close()
        return path.read_bytes()


_LINKED = "Read the booking rules on the club website."


def _active_content() -> bytes:
    doc = _plain_doc()
    page = doc[0]
    page.insert_text((MARGIN, 760), _LINKED, fontsize=10.5)
    hit = page.search_for("booking rules")[0]
    page.insert_link(
        {"kind": pymupdf.LINK_URI, "uri": "javascript:app.alert('hello')", "from": hit}
    )
    doc.embfile_add("members.csv", b"name,fee\nAnna,240\n", filename="members.csv")
    return _bytes(doc)


def _symbols() -> bytes:
    doc = _plain_doc()
    page = doc[0]
    page.insert_text((MARGIN, 760), "abgd", fontsize=12, fontname="Symbol")
    page.insert_text((MARGIN, 780), "3456", fontsize=12, fontname="ZapfDingbats")
    return _bytes(doc)


def _overprinted() -> bytes:
    """Each line drawn twice, a hair apart: how some tools fake bold."""
    doc = pymupdf.open()
    page = doc.new_page(width=A4.width, height=A4.height)
    for dx in (0.0, 0.3):
        rect = _inset(page.rect, MARGIN + dx, MARGIN, -MARGIN + dx, -MARGIN)
        page.insert_textbox(rect, "\n\n".join(_BODY), fontsize=10.5, fontname="helv")
    return _bytes(doc)


def _a0() -> bytes:
    return _bytes(_plain_doc(size=pymupdf.paper_size("a0"), font=28))


_CARD = ["Anna Nowak", "Head coach", "Northwind Rowing Club", "anna@example.org", "+48 600 100 200"]


def _card() -> bytes:
    return _bytes(_plain_doc(_CARD, size=(241, 156), font=9))


def _bytes_case(name: str, summary: str, data: bytes, expect: Expectation) -> Case:
    found = Truth(name, "raw", "robustness", summary, expect=expect, pictures=None, structure=False)
    return Case(name, "raw", "robustness", lambda: data, found)


def _hand_built() -> list[Case]:
    joined = list(_BODY)
    return [
        _drawn(
            "vector-flowchart",
            "Order flow: boxes, arrows and a decision drawn as vectors",
            _flowchart,
            1,
        ),
        _drawn(
            "vector-bar-chart",
            "Membership chart: axes, ticks and bars drawn as vectors",
            _bar_chart,
            1,
        ),
        _decor_case(),
        _drawn(
            "vector-many-paths",
            "Texture: five thousand small marks behind the text",
            _many_paths,
            None,
        ),
        _single("empty-page", "One blank page: nothing to index.", _empty, [], expect="refused"),
        _single(
            "encrypted",
            "Encrypted with a password nobody gave.",
            _encrypted(user="reader-secret"),
            [],
            expect="refused",
            pictures=None,
        ),
        _single(
            "encrypted-open",
            "Encrypted with an owner password only: anyone may read it.",
            _encrypted(user=""),
            joined,
        ),
        _single(
            "truncated",
            "The last two fifths of the file missing.",
            _truncated,
            [],
            expect="any",
            pictures=None,
        ),
        _single(
            "broken-xref",
            "A cross-reference offset that points past the end.",
            _broken_xref,
            joined,
        ),
        _single("rotated-page", "A page turned ninety degrees.", _rotated, joined),
        _single(
            "rotated-text",
            "A line of text set vertically in the margin.",
            _rotated_text,
            joined,
            optional=(_SIDEBAR,),
        ),
        _single(
            "annotations-forms",
            "A sticky note, a highlight and two form fields.",
            _annotated,
            joined,
            optional=(_NOTE, _FIELD),
        ),
        _single(
            "incremental-update",
            "A line added by an incremental save.",
            _incremental,
            [*joined, _ADDED],
        ),
        _single(
            "active-content",
            "A javascript link and an embedded file.",
            _active_content,
            [*joined, _LINKED],
            forbidden=("javascript:",),
        ),
        _single(
            "symbol-fonts",
            "Text in the Symbol and ZapfDingbats fonts.",
            _symbols,
            joined,
            optional=("αβγδ", "abgd"),
        ),
        _single("overprinted", "Each line drawn twice, as faked bold.", _overprinted, joined),
        _single("page-a0", "A0 page, large type.", _a0, joined),
        _single("page-card", "A business card sized page.", _card, list(_CARD)),
        _bytes_case("zero-bytes", "An empty file.", b"", "refused"),
        _bytes_case(
            "not-a-pdf",
            "An HTML page saved as .pdf.",
            b"<!doctype html><html><body><p>Not a PDF</p></body></html>",
            "refused",
        ),
        _bytes_case(
            "garbage",
            "A PDF header and then noise.",
            b"%PDF-1.7\n" + random.Random(9).randbytes(20_000),
            "any",
        ),
    ]


# Scans -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class ScanOptions:
    dpi: int = 150
    turn: float = 0.0
    noise: float = 0.0
    blur: float = 0.0
    quality: int = 70
    text_layer: bool = False


_SCANS: dict[str, tuple[str, str, ScanOptions]] = {
    "scan-clean": (
        "Plain prose scanned cleanly at 300 dpi.",
        "plain-prose",
        ScanOptions(dpi=300, quality=85),
    ),
    "scan-noisy": (
        "Plain prose scanned at 150 dpi, turned, blurred and speckled.",
        "plain-prose",
        ScanOptions(dpi=150, turn=1.2, noise=0.004, blur=0.6, quality=55),
    ),
    "scan-table": (
        "A ruled table scanned at 200 dpi.",
        "table-grid",
        ScanOptions(dpi=200, quality=80),
    ),
    "scan-two-columns": (
        "Two columns scanned at 200 dpi.",
        "two-columns",
        ScanOptions(dpi=200, quality=75),
    ),
    "scan-text-layer": (
        "A scan with the invisible text a scanner's OCR adds.",
        "plain-prose",
        ScanOptions(dpi=150, text_layer=True),
    ),
}


def _scan_case(name: str, summary: str, source: str, options: ScanOptions) -> Case:
    category, _, spec = SPECS[source]
    base = truth(spec, producer="scan", category="scans")

    def make() -> bytes:
        return scan_pdf(story_pdf(spec), seed=len(name), **options.__dict__)

    if options.text_layer:
        found = Truth(name, "scan", "scans", summary, base.text, pictures=None, structure=False)
    else:
        found = Truth(
            name, "scan", "scans", summary, ocr_text=base.text, pictures=None, structure=False
        )
    return Case(name, "scan", "scans", make, found)


def _mixed() -> Case:
    """A born-digital page, then a scanned one."""
    _, _, spec = SPECS["heading-levels"]
    first = paragraphs(600, 2)

    def make() -> bytes:
        doc = _plain_doc(first)
        doc.insert_pdf(
            pymupdf.open(stream=scan_pdf(story_pdf(spec), dpi=200, quality=80), filetype="pdf")
        )
        return _bytes(doc)

    scanned = truth(spec, producer="scan", category="scans").text
    return Case(
        "scan-mixed",
        "scan",
        "scans",
        make,
        Truth(
            "scan-mixed",
            "scan",
            "scans",
            "A born-digital page, then a scanned one.",
            first,
            ocr_text=scanned,
            pictures=None,
            structure=False,
        ),
    )


# Every case ------------------------------------------------------------------------------

_MAKERS: dict[str, Callable[[Spec], bytes]] = {
    "story": story_pdf,
    "chrome": chrome_pdf,
    "writer": writer_pdf,
}


def _spec_cases() -> list[Case]:
    found = []
    for category, producers, spec in SPECS.values():
        for producer in producers:
            expected = truth(spec, producer=producer, category=category)
            found.append(
                Case(
                    spec.id,
                    producer,
                    category,
                    (lambda s=spec, p=producer: _MAKERS[p](s)),
                    expected,
                )
            )
    return found


def all_cases() -> list[Case]:
    # The hard cases register their specs on import; this module is theirs to import.
    import hard

    cases = [
        *_spec_cases(),
        *(_scan_case(name, *spec) for name, spec in _SCANS.items()),
        _mixed(),
        *_hand_built(),
        *hard.cases(),
    ]
    names = [c.file for c in cases]
    duplicates = {n for n in names if names.count(n) > 1}
    if duplicates:
        raise ValueError(f"case files named twice: {sorted(duplicates)}")
    return cases
