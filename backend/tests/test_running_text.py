"""Running headers and footers: the shared rule, and taking them out of LiteParse's pages.

PyMuPDF's side is pinned in `test_pymupdf_running_text.py`. The PDFs here are
made with PyMuPDF and read by LiteParse.
"""

import re
from pathlib import Path

import pymupdf
import pytest
from liteparse.types import LayoutBlock, ParsedPage
from liteparse.types import TextItem as LiteItem

from app.services.rag._running_text import (
    PageText,
    TextItem,
    liteparse_page,
    markdown_without,
    running_items,
    text_without,
)
from app.services.rag.config import PdfParser, RAGSettings
from app.services.rag.documents import LiteParseParser, PdfParserFactory

pytestmark = pytest.mark.anyio

_HEIGHT = 800.0


def _page(*rows: tuple[str, float], label: str | None = None, upright: bool = True) -> PageText:
    """A page with one item per `(text, top)`."""
    items = [TextItem(text, 72.0, top, top + 10.0) for text, top in rows]
    return PageText(_HEIGHT, items, label, upright)


def _dropped_text(pages: list[PageText]) -> list[list[str]]:
    dropped = running_items(pages)
    return [
        [page.items[i].text for i in sorted(drop)]
        for page, drop in zip(pages, dropped, strict=True)
    ]


def test_a_running_header_is_kept_on_its_first_page_and_dropped_after() -> None:
    pages = [_page(("Hotel North", 40), (f"Body {n}", 300)) for n in range(4)]

    assert _dropped_text(pages) == [[], ["Hotel North"], ["Hotel North"], ["Hotel North"]]


def test_a_footer_differing_only_in_the_page_number_runs() -> None:
    pages = [
        _page((f"Body {n}", 300), (f"Spring Forum 2026 - page {n + 3}", 770)) for n in range(3)
    ]

    assert _dropped_text(pages)[1:] == [
        ["Spring Forum 2026 - page 4"],
        ["Spring Forum 2026 - page 5"],
    ]


def test_a_bare_page_number_is_dropped_from_every_page() -> None:
    pages = [_page((f"Body {n}", 300), (f"{n + 1}", 770)) for n in range(3)]

    assert _dropped_text(pages) == [["1"], ["2"], ["3"]]


def test_a_number_the_page_label_declares_runs_and_one_it_does_not_stays() -> None:
    labelled = [
        _page((f"Body {n}", 300), (f"Report - {n + 10}", 770), label=str(n + 10)) for n in range(3)
    ]
    mislabelled = [
        _page((f"Body {n}", 300), (f"Report - {n + 10}", 770), label=str(n + 1)) for n in range(3)
    ]

    assert _dropped_text(labelled)[1:] == [["Report - 11"], ["Report - 12"]]
    assert _dropped_text(mislabelled) == [[], [], []]


@pytest.mark.parametrize(
    "lines",
    [
        pytest.param(
            ["Day 1 - 13 May", "Day 2 - 14 May", "Day 3 - 15 May"], id="two-numbers-change"
        ),
        pytest.param(
            ["doors open 08:30", "doors open 09:00", "doors open 09:30"], id="not-the-page"
        ),
    ],
)
def test_lines_differing_in_more_than_the_page_number_stay(lines: list[str]) -> None:
    pages = [_page((line, 40), (f"Body {n}", 300)) for n, line in enumerate(lines)]

    assert _dropped_text(pages) == [[], [], []]


def test_a_page_number_line_out_of_step_on_one_page_stays_there() -> None:
    footers = ["Note - 1", "Note - 2", "Note - 9", "Note - 4"]
    pages = [_page((f"Body {n}", 300), (footer, 770)) for n, footer in enumerate(footers)]

    assert _dropped_text(pages) == [[], ["Note - 2"], [], ["Note - 4"]]


def test_a_line_repeated_under_the_pages_own_text_stays() -> None:
    """The conference programme from #3751: "Hall B" repeats, but under each page's own day."""
    pages = [
        _page(("Spring Forum", 20), (f"Day {n + 1} - {day}", 40), ("Hall B", 60), ("Talk", 300))
        for n, day in enumerate(["Monday", "Tuesday", "Wednesday"])
    ]

    assert _dropped_text(pages) == [[], ["Spring Forum"], ["Spring Forum"]]


def test_a_two_line_footer_is_peeled_from_the_edge_inward() -> None:
    pages = [
        _page((f"Body {n}", 300), ("Acme GmbH", 740), (f"Page {n + 1}", 760)) for n in range(3)
    ]

    assert _dropped_text(pages)[1:] == [["Acme GmbH", "Page 2"], ["Acme GmbH", "Page 3"]]


def test_items_on_one_row_are_one_line() -> None:
    pages = [
        PageText(
            _HEIGHT,
            [
                TextItem("ACME Corp", 72.0, 40.0, 50.0),
                TextItem(f"Page {n + 1} of 3", 400.0, 41.0, 51.0),
                TextItem(f"Body {n}", 72.0, 300.0, 310.0),
            ],
        )
        for n in range(3)
    ]

    assert _dropped_text(pages)[1:] == [["ACME Corp", "Page 2 of 3"], ["ACME Corp", "Page 3 of 3"]]


def test_alternating_headers_run_on_their_own_odd_or_even_pages() -> None:
    pages = [
        _page(("Book title" if n % 2 == 0 else "Chapter name", 40), (f"Body {n}", 300))
        for n in range(5)
    ]

    assert _dropped_text(pages) == [[], [], ["Book title"], ["Chapter name"], ["Book title"]]


def test_a_line_on_too_few_pages_does_not_run() -> None:
    pages = [
        _page(("Only here", 40) if n == 0 else ("Other", 40 + n), (f"Body {n}", 300))
        for n in range(4)
    ]
    pages[1] = _page(("Only here", 40), ("Body 1", 300))

    assert _dropped_text(pages) == [[], [], [], []]


def test_short_documents_turned_pages_and_middle_text_are_left_alone() -> None:
    two = [_page(("Header", 40), ("Body", 300)) for _ in range(2)]
    turned = [_page(("Header", 40), ("Body", 300), upright=n != 1) for n in range(3)]
    middle = [_page(("Same middle", 400)) for _ in range(3)]

    assert _dropped_text(two) == [[], []]
    assert _dropped_text(turned) == [[], [], ["Header"]]
    assert _dropped_text(middle) == [[], [], []]


def _lite_page(
    markdown: str, items: list[tuple[str, float]], blocks: list[LayoutBlock]
) -> ParsedPage:
    return ParsedPage(
        page_num=1,
        width=600.0,
        height=_HEIGHT,
        text="",
        markdown=markdown,
        text_items=[
            LiteItem(text=text, x=72.0, y=top, width=100.0, height=10.0) for text, top in items
        ],
        blocks=blocks,
    )


def _block(kind: str, *indices: int) -> LayoutBlock:
    return LayoutBlock(kind=kind, text_item_indices=list(indices))


def test_markdown_loses_whole_furniture_blocks_and_steps_over_pictures_and_rules() -> None:
    page = _lite_page(
        "![](img_p1_1.png)\n\n# ACME Corp\n\n---\n\nBody text\n\nPage 2",
        [("ACME Corp", 40), ("Body text", 300), ("Page 2", 770)],
        [
            _block("figure"),
            _block("heading", 0),
            _block("rule"),
            _block("paragraph", 1),
            _block("paragraph", 2),
        ],
    )

    assert markdown_without(page, {0, 2}) == "![](img_p1_1.png)\n\n---\n\nBody text"


def test_markdown_trims_furniture_at_the_edge_of_a_block_it_shares_with_the_body() -> None:
    page = _lite_page(
        "ACME Corp Page 2 Body first line\n\nBody last line Acme GmbH",
        [
            ("ACME Corp", 40),
            ("Page 2", 40),
            ("Body first line", 60),
            ("Body last line", 740),
            ("Acme GmbH", 760),
        ],
        [_block("paragraph", 0, 1, 2), _block("paragraph", 3, 4)],
    )

    assert markdown_without(page, {0, 1, 4}) == "Body first line\n\nBody last line"


@pytest.mark.parametrize(
    ("markdown", "blocks"),
    [
        pytest.param(
            "ACME Corp\n\nBody", [_block("paragraph", 0)], id="blocks-and-paragraphs-differ"
        ),
        pytest.param(
            "Something else\n\nBody",
            [_block("paragraph", 0), _block("paragraph", 1)],
            id="text-differs",
        ),
        pytest.param("**ACME** Corp Body", [_block("paragraph", 0, 1)], id="markup-in-the-way"),
        pytest.param(
            "Intro\n\nACME Corp\n\nBody",
            [_block("paragraph"), _block("paragraph", 0), _block("paragraph", 1)],
            id="itemless-block-first",
        ),
    ],
)
def test_markdown_that_cannot_be_matched_keeps_its_text(
    markdown: str, blocks: list[LayoutBlock]
) -> None:
    page = _lite_page(markdown, [("ACME Corp", 40), ("Body", 300)], blocks)

    assert markdown_without(page, {0}) == markdown


def test_markdown_with_nothing_dropped_is_unchanged() -> None:
    page = _lite_page(
        "ACME Corp\n\nBody",
        [("ACME Corp", 40), ("Body", 300)],
        [_block("paragraph", 0), _block("paragraph", 1)],
    )

    assert markdown_without(page, set()) == "ACME Corp\n\nBody"


_TOKEN = re.compile(r"<!-- token -->")


def test_a_text_page_loses_its_furniture_rows_and_keeps_tokens_and_body() -> None:
    page = _page(("ACME Corp", 40), ("Body", 300), ("Acme GmbH", 740), ("Page 2", 760))
    text = "<!-- token -->\n  ACME   Corp\n\nBody\n\nAcme GmbH\nPage 2\n"

    result = text_without(
        text, page, {0, 2, 3}, skip=lambda line: bool(_TOKEN.fullmatch(line.strip()))
    )

    assert result == "<!-- token -->\n\nBody"


def test_a_text_page_stops_at_the_first_line_that_is_not_furniture() -> None:
    page = _page(("ACME Corp", 40), ("Body", 300))

    assert text_without("Body\nACME Corp", page, {0}, skip=lambda _line: False) == "Body\nACME Corp"
    assert text_without("Body", page, set(), skip=lambda _line: False) == "Body"


def test_a_liteparse_page_is_upright_unless_turned_or_past_its_bottom() -> None:
    upright = _lite_page("", [("Body", 300)], [])
    past = _lite_page("", [("Body", 900)], [])
    turned = _lite_page("", [("Body", 300)], [])
    turned.text_items[0].rotation = 90.0

    assert liteparse_page(upright).upright
    assert not liteparse_page(past).upright
    assert not liteparse_page(turned).upright


def _programme(path: Path) -> Path:
    """The programme from #3751: a running header, each day's lines, a numbered footer."""
    with pymupdf.open() as doc:
        for index, day in enumerate(["Monday", "Tuesday", "Wednesday"]):
            page = doc.new_page()
            page.insert_text((72, 50), "Spring Forum 2026", fontsize=12)
            page.insert_text((72, 75), f"Day {index + 1} - {day}", fontsize=16)
            page.insert_text((72, 95), "Hall B, doors open 08:30", fontsize=10)
            page.insert_text((72, 300), f"Talk {index + 1}", fontsize=10)
            page.insert_text((72, 810), f"Spring Forum 2026 - page {index + 1}", fontsize=9)
        doc.save(path)
    return path


@pytest.mark.parametrize("output_format", ["markdown", "text"])
async def test_liteparse_keeps_the_body_and_drops_repeats_after_the_first_page(
    tmp_path: Path, output_format: str
) -> None:
    parser = LiteParseParser(enable_ocr=False, output_format=output_format)

    document = await parser.parse(_programme(tmp_path / "programme.pdf"))

    first, second = document.pages[0].content, document.pages[1].content
    assert "Spring Forum 2026 - page 1" in first
    assert "Spring Forum" not in second
    assert "Hall B, doors open 08:30" in second
    assert "Day 2 - Tuesday" in second


async def test_liteparse_switched_off_keeps_every_line(tmp_path: Path) -> None:
    parser = LiteParseParser(enable_ocr=False, remove_headers_footers=False)

    document = await parser.parse(_programme(tmp_path / "programme.pdf"))

    assert "Spring Forum 2026 - page 2" in document.pages[1].content
    assert "Hall B, doors open 08:30" in document.pages[1].content


def test_the_factory_hands_the_liteparse_setting_to_the_parser() -> None:
    off = RAGSettings(
        pdf_parser=PdfParser(method="liteparse", liteparse_remove_headers_footers=False)
    )
    on = RAGSettings(pdf_parser=PdfParser(method="liteparse"))

    parsers = [PdfParserFactory.create("liteparse", settings) for settings in (off, on)]

    assert [
        isinstance(parser, LiteParseParser) and parser.remove_headers_footers for parser in parsers
    ] == [
        False,
        True,
    ]


def test_a_margin_row_as_long_as_a_paragraph_is_not_a_header() -> None:
    long = "Repeated " * 30
    pages = [_page((long, 40), (f"Body {n}", 300)) for n in range(3)]

    assert _dropped_text(pages) == [[], [], []]


def test_a_page_of_nothing_but_furniture_loses_it_all_once() -> None:
    page = _lite_page(
        "ACME Corp\n\nPage 2",
        [("ACME Corp", 40), ("Page 2", 770)],
        [_block("paragraph", 0), _block("paragraph", 1)],
    )

    assert markdown_without(page, {0, 1}) == ""


def test_a_text_page_of_furniture_and_tokens_keeps_its_tokens() -> None:
    page = _page(("ACME Corp", 40), ("Acme GmbH", 740))

    result = text_without(
        "<!-- token -->\nACME Corp\n\nAcme GmbH", page, {0, 1}, skip=lambda line: "token" in line
    )

    assert result == "<!-- token -->"


def test_a_text_page_shorter_than_its_furniture_rows_ends_cleanly() -> None:
    page = _page(("ACME Corp", 40), ("Tagline", 55))

    assert text_without("ACME Corp", page, {0, 1}, skip=lambda _line: False) == ""
