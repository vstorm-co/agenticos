"""PyMuPDF output: tables where they sit on the page, and the plain-text mode.

PDFs are generated here with PyMuPDF itself, so every case names the geometry it
depends on.
"""

import logging
import re
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pymupdf
import pytest

from app.services.rag._pymupdf_page import NO_LINES, CellIndex
from app.services.rag.config import PdfParser, RAGSettings
from app.services.rag.documents import PdfParserFactory, PyMuPDFParser
from app.services.rag.image_describer import BaseImageDescriber
from app.services.rag.models import Document

pytestmark = pytest.mark.anyio

COLUMNS = (80.0, 80.0)


def _grid(
    page: pymupdf.Page,
    x0: float,
    y0: float,
    columns: Sequence[float],
    rows: Sequence[Sequence[str]],
    *,
    row_height: float = 24.0,
    open_edges: frozenset[tuple[int, int]] = frozenset(),
) -> None:
    """Draw a ruled table; `open_edges` lacks the rule left of column N in row R (a merge)."""
    xs = [x0]
    for width in columns:
        xs.append(xs[-1] + width)
    for index in range(len(rows) + 1):
        page.draw_line((x0, y0 + index * row_height), (xs[-1], y0 + index * row_height))
    for row in range(len(rows)):
        for edge, x in enumerate(xs):
            if (row, edge) not in open_edges:
                page.draw_line((x, y0 + row * row_height), (x, y0 + (row + 1) * row_height))
        for column, text in enumerate(rows[row]):
            if text:
                page.insert_text((xs[column] + 5, y0 + row * row_height + 16), text, fontsize=10)


def _save(tmp_path: Path, build) -> Path:
    path = tmp_path / "page.pdf"
    with pymupdf.open() as doc:
        build(doc.new_page())
        doc.save(path)
    return path


def _report_with_table(page: pymupdf.Page) -> None:
    page.insert_text((50, 60), "Quarterly report", fontsize=14)
    _grid(page, 50, 100, COLUMNS, [["Name", "Qty"], ["Alpha", "5"]])
    page.insert_text((50, 200), "Closing words", fontsize=10)


# What `PyMuPDFParser()` returned for `_report_with_table` before the output format
# existed: the table's text as loose blocks, the (always empty) pandas table dropped.
PLAIN_TEXT_OUTPUT = "Quarterly report\n\nName\nQty\n\nAlpha\n5\n\nClosing words"


async def _parse(path: Path, **kwargs) -> Document:
    return await PyMuPDFParser(**kwargs).parse(path)


async def test_a_ruled_table_comes_out_as_a_table_where_it_sat(tmp_path: Path) -> None:
    document = await _parse(_save(tmp_path, _report_with_table))

    assert document.pages[0].content == (
        "Quarterly report\n\n| Name | Qty |\n| --- | --- |\n| Alpha | 5 |\n\nClosing words"
    )
    assert document.pages[0].dialect == "markdown"


async def test_no_text_is_in_the_page_twice(tmp_path: Path) -> None:
    content = (await _parse(_save(tmp_path, _report_with_table))).pages[0].content

    assert content.count("Alpha") == 1
    assert content.count("Name") == 1


async def test_plain_text_mode_is_the_output_it_always_was(tmp_path: Path) -> None:
    document = await _parse(_save(tmp_path, _report_with_table), output_format="text")

    assert document.pages[0].content == PLAIN_TEXT_OUTPUT
    assert document.pages[0].dialect == "text"


async def test_plain_text_mode_never_looks_for_tables(tmp_path: Path) -> None:
    with patch.object(pymupdf.Page, "find_tables", side_effect=AssertionError("looked")):
        document = await _parse(_save(tmp_path, _report_with_table), output_format="text")

    assert document.pages[0].content == PLAIN_TEXT_OUTPUT


async def test_plain_text_mode_does_not_escape_block_markup(tmp_path: Path) -> None:
    def build(page: pymupdf.Page) -> None:
        page.insert_text((50, 60), "# not a heading", fontsize=10)

    document = await _parse(_save(tmp_path, build), output_format="text")

    assert document.pages[0].content == "# not a heading"


async def test_markdown_mode_escapes_a_line_that_would_read_as_a_heading(tmp_path: Path) -> None:
    def build(page: pymupdf.Page) -> None:
        page.insert_text((50, 60), "# 3 steps", fontsize=10)
        page.insert_text((50, 120), "1. first thing", fontsize=10)

    content = (await _parse(_save(tmp_path, build))).pages[0].content

    assert content == "\\# 3 steps\n\n1\\. first thing"


async def test_the_header_is_the_first_row_not_the_caption_above_the_box(
    tmp_path: Path,
) -> None:
    def build(page: pymupdf.Page) -> None:
        page.insert_text((50, 70), "Table 7: sports", fontsize=12)
        _grid(page, 50, 80, COLUMNS, [["Sport", "Team"], ["Rowing", "Blue"]])

    content = (await _parse(_save(tmp_path, build))).pages[0].content

    assert content == ("Table 7: sports\n\n| Sport | Team |\n| --- | --- |\n| Rowing | Blue |")


async def test_a_caption_overlapping_the_box_goes_before_it(tmp_path: Path) -> None:
    """The table is drawn first, so the caption's block follows it in the content stream."""

    def build(page: pymupdf.Page) -> None:
        _grid(page, 50, 100, COLUMNS, [["Sport", "Team"], ["Rowing", "Blue"]])
        page.insert_text((50, 99), "Table 7 gypsy", fontsize=12)

    content = (await _parse(_save(tmp_path, build))).pages[0].content

    assert content.startswith("Table 7 gypsy\n\n| Sport | Team |")
    assert content.count("Rowing") == 1


async def test_a_value_wider_than_its_cell_keeps_each_character_in_its_own_cell(
    tmp_path: Path,
) -> None:
    def build(page: pymupdf.Page) -> None:
        _grid(page, 50, 80, (60.0, 60.0, 100.0), [["Name", "Qty", "Note"], ["", "5", "ok"]])
        page.insert_text((53, 119), "Overflowing_value", fontsize=10)

    content = (await _parse(_save(tmp_path, build))).pages[0].content

    row = content.splitlines()[2]
    first, second, third = (cell.strip() for cell in row.strip("|").split("|"))
    assert first.startswith("Overflowing")
    assert third == "ok"
    assert "".join((first, second.replace("5", ""))).replace(" ", "") == "Overflowing_value"


async def test_text_touching_a_cell_border_belongs_to_the_cell_its_centre_is_in(
    tmp_path: Path,
) -> None:
    def build(page: pymupdf.Page) -> None:
        _grid(page, 50, 80, (60.0, 60.0, 100.0), [["A", "B", "C"], ["", "", ""]])
        page.insert_text((108.5, 119), "edge", fontsize=10)

    content = (await _parse(_save(tmp_path, build))).pages[0].content

    assert content.splitlines()[2] == "|  | edge |  |"


async def test_lines_of_one_baseline_join_with_a_space_and_stacked_lines_with_br(
    tmp_path: Path,
) -> None:
    def build(page: pymupdf.Page) -> None:
        _grid(page, 50, 80, COLUMNS, [["Name", "Notes"], ["", ""]], row_height=40.0)
        page.insert_text((55, 135), "Alpha", fontsize=10)
        page.insert_text((55, 147), "Beta", fontsize=10)
        page.insert_text((135, 135), "left", fontsize=10)
        page.insert_text((160, 135), "right", fontsize=10)

    content = (await _parse(_save(tmp_path, build))).pages[0].content

    assert content.splitlines()[2] == "| Alpha<br>Beta | left right |"


async def test_a_merged_cell_is_empty_and_the_row_keeps_its_width(tmp_path: Path) -> None:
    def build(page: pymupdf.Page) -> None:
        _grid(
            page,
            50,
            80,
            (60.0, 60.0, 60.0),
            [["Name", "Qty", "Note"], ["Merged", "", "x"]],
            open_edges=frozenset({(1, 2)}),
        )

    content = (await _parse(_save(tmp_path, build))).pages[0].content

    for line in content.splitlines():
        assert line.count("|") == 4


async def test_a_pipe_in_a_cell_is_escaped(tmp_path: Path) -> None:
    def build(page: pymupdf.Page) -> None:
        _grid(page, 50, 80, COLUMNS, [["Expr", "Qty"], ["a|b", "5"]])

    content = (await _parse(_save(tmp_path, build))).pages[0].content

    assert "| a\\|b | 5 |" in content


async def test_text_that_starts_like_markup_inside_a_cell_stays_in_the_cell(
    tmp_path: Path,
) -> None:
    def build(page: pymupdf.Page) -> None:
        _grid(page, 50, 80, COLUMNS, [["Expr", "Qty"], ["# 3", "5"]])

    content = (await _parse(_save(tmp_path, build))).pages[0].content

    assert content.splitlines()[-1].startswith("| # 3 |")


async def test_a_table_that_fails_to_render_keeps_its_text_and_is_logged(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = _save(tmp_path, _report_with_table)

    with (
        patch("app.services.rag.documents.render_table", side_effect=ValueError("Alpha")),
        caplog.at_level(logging.WARNING, logger="app.services.rag.documents"),
    ):
        document = await _parse(path)

    assert document.pages[0].content == PLAIN_TEXT_OUTPUT
    assert "page 1" in caplog.text
    for secret in ("Alpha", "Quarterly", "Closing"):
        assert secret not in caplog.text


async def test_find_tables_failing_leaves_the_page_without_tables(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = _save(tmp_path, _report_with_table)

    with (
        patch.object(pymupdf.Page, "find_tables", side_effect=RuntimeError("Alpha broke")),
        caplog.at_level(logging.WARNING, logger="app.services.rag.documents"),
    ):
        document = await _parse(path)

    assert document.pages[0].content == PLAIN_TEXT_OUTPUT
    assert "page 1" in caplog.text
    assert "Alpha" not in caplog.text


async def test_a_table_covering_no_text_block_goes_after_the_text(tmp_path: Path) -> None:
    def build(page: pymupdf.Page) -> None:
        page.insert_text((50, 60), "Intro", fontsize=10)

    table = SimpleNamespace(bbox=(50.0, 300.0, 210.0, 348.0))
    with patch.object(
        PyMuPDFParser, "_detect_tables", return_value=[(table, "| a | b |\n| --- | --- |")]
    ):
        content = (await _parse(_save(tmp_path, build))).pages[0].content

    assert content == "Intro\n\n| a | b |\n| --- | --- |"


async def test_a_grid_with_no_text_in_it_leaves_no_table_behind(tmp_path: Path) -> None:
    def build(page: pymupdf.Page) -> None:
        page.insert_text((50, 60), "Intro", fontsize=10)
        _grid(page, 50, 100, COLUMNS, [["", ""], ["", ""]])

    assert (await _parse(_save(tmp_path, build))).pages[0].content == "Intro"


async def test_two_tables_each_go_where_they_sat(tmp_path: Path) -> None:
    def build(page: pymupdf.Page) -> None:
        page.insert_text((50, 60), "First", fontsize=10)
        _grid(page, 50, 80, COLUMNS, [["A", "B"], ["1", "2"]])
        page.insert_text((50, 180), "Between", fontsize=10)
        _grid(page, 50, 200, COLUMNS, [["C", "D"], ["3", "4"]])

    content = (await _parse(_save(tmp_path, build))).pages[0].content

    assert content.index("First") < content.index("| A | B |")
    assert content.index("| A | B |") < content.index("Between")
    assert content.index("Between") < content.index("| C | D |")


async def test_a_repeated_footer_is_still_dropped_after_its_first_page(tmp_path: Path) -> None:
    path = tmp_path / "three.pdf"
    with pymupdf.open() as doc:
        for index in range(3):
            page = doc.new_page()
            page.insert_text((50, 300), f"Body {index}", fontsize=10)
            page.insert_text((50, 800), "Confidential footer", fontsize=10)
        doc.save(path)

    document = await _parse(path)

    assert [page.content for page in document.pages] == [
        "Body 0\n\nConfidential footer",
        "Body 1",
        "Body 2",
    ]


class FixedDescriber(BaseImageDescriber):
    async def describe(self, image_bytes: bytes, mime_type: str = "image/png") -> str:
        return "# A heading the model wrote\n- and a list"


async def test_ocr_text_is_the_describers_markdown_and_is_not_escaped(tmp_path: Path) -> None:
    path = tmp_path / "scan.pdf"
    with pymupdf.open() as doc:
        doc.new_page()
        doc.save(path)

    document = await _parse(path, enable_ocr=True, image_describer=FixedDescriber())

    assert document.pages[0].content == "# A heading the model wrote\n- and a list"
    assert document.pages[0].dialect == "markdown"


async def test_a_scan_in_plain_text_mode_keeps_the_text_dialect(tmp_path: Path) -> None:
    path = tmp_path / "scan.pdf"
    with pymupdf.open() as doc:
        doc.new_page()
        doc.save(path)

    document = await _parse(
        path, enable_ocr=True, image_describer=FixedDescriber(), output_format="text"
    )

    assert document.pages[0].dialect == "text"


class TestTheFactory:
    def test_the_collections_format_reaches_the_parser(self) -> None:
        settings = RAGSettings(pdf_parser=PdfParser(method="pymupdf", pymupdf_output_format="text"))

        parser = PdfParserFactory.create("pymupdf", settings)

        assert isinstance(parser, PyMuPDFParser)
        assert parser.output_format == "text"

    def test_markdown_is_the_default_with_no_settings(self) -> None:
        parser = PdfParserFactory.create("pymupdf")

        assert isinstance(parser, PyMuPDFParser)
        assert parser.output_format == "markdown"


async def test_prose_grouped_into_a_block_with_cell_text_is_kept_around_the_table(
    tmp_path: Path,
) -> None:
    """PyMuPDF reads these four lines as one block whose centre is inside the table."""

    def build(page: pymupdf.Page) -> None:
        page.insert_text((50, 60), "Intro", fontsize=10)
        _grid(page, 50, 100, COLUMNS, [["", ""], ["", ""]], row_height=12.0)
        page.insert_text((55, 96), "Above note\nName\nAlpha\n# See below", fontsize=10)

    content = (await _parse(_save(tmp_path, build))).pages[0].content

    assert content == (
        "Intro\n\nAbove note\n\n| Name |  |\n| --- | --- |\n| Alpha |  |\n\n\\# See below"
    )


async def test_a_caption_grouped_with_cell_text_leaves_the_cells_to_the_table(
    tmp_path: Path,
) -> None:
    """Here the block's centre is above the table, so it is read as the table's caption."""

    def build(page: pymupdf.Page) -> None:
        _grid(page, 50, 100, COLUMNS, [["", ""], ["", ""]], row_height=12.0)
        page.insert_text(
            (55, 50.5),
            "Caption one\nCaption two\nCaption three\nCaption four\nName\nAlpha",
            fontsize=10,
        )

    content = (await _parse(_save(tmp_path, build))).pages[0].content

    assert content == (
        "Caption one\n\nCaption two\n\nCaption three\n\nCaption four\n\n"
        "| Name |  |\n| --- | --- |\n| Alpha |  |"
    )


def test_every_cell_of_a_large_table_is_found_by_its_centre() -> None:
    rows, columns = 400, 6
    cells: list[list[tuple[float, float, float, float] | None]] = [
        [(c * 50.0, r * 10.0, c * 50.0 + 50, r * 10.0 + 10) for c in range(columns)]
        for r in range(rows)
    ]
    cells[3][2] = None
    index = CellIndex(cells)

    found = {
        (r, c): index.at(c * 50.0 + 25, r * 10.0 + 5) for r in range(rows) for c in range(columns)
    }

    assert all(found[key] == key for key in found if key != (3, 2))
    assert found[(3, 2)] is None
    assert index.at(10.0, -5.0) is None
    assert index.at(10.0, rows * 10.0 + 5) is None
    assert index.at(columns * 50.0 + 5, 5.0) is None


def test_a_row_taller_than_the_next_is_still_searched() -> None:
    index = CellIndex([[(0.0, 0.0, 50.0, 30.0), None], [None, (50.0, 10.0, 100.0, 20.0)]])

    assert index.at(25.0, 25.0) == (0, 0)
    assert index.at(75.0, 15.0) == (1, 1)


BLACK = (0.0, 0.0, 0.0)
GREY = (0.8, 0.8, 0.8)


def _word_table(page: pymupdf.Page, *, one_path: bool) -> None:
    """Six columns drawn as a word processor writes them.

    Borders are 0.48 pt filled rectangles, not stroked lines. Every shaded header
    cell is filled twice in the same grey: once edge to edge, once inset by the
    cell margin. `one_path` fills all the borders with a single path.
    """
    xs = [72.0]
    for width in (110.0, 60.0, 60.0, 60.0, 60.0, 60.0):
        xs.append(xs[-1] + width)
    height, border, margin = 18.0, 0.48, 3.4
    rows = [
        ["Team", "Played", "Won", "Drawn", "Lost", "Points"],
        ["Group A:"],
        ["Harbour FC", "10", "7", "2", "1", "23"],
        ["Valley United", "10", "6", "1", "3", "19"],
    ]
    merged = {1}
    borders: list[pymupdf.Rect] = []
    for row, cells in enumerate(rows):
        top = 80.0 + row * height
        if row == 0:
            for column in range(6):
                for inset in (0.0, margin):
                    page.draw_rect(
                        pymupdf.Rect(xs[column] + inset, top, xs[column + 1] - inset, top + height),
                        color=None,
                        fill=GREY,
                        width=0,
                    )
        borders.append(pymupdf.Rect(xs[0], top, xs[-1], top + border))
        for edge in [0, 6] if row in merged else range(7):
            borders.append(pymupdf.Rect(xs[edge], top, xs[edge] + border, top + height))
        for column, text in enumerate(cells):
            page.insert_text((xs[column] + margin + 1, top + 12), text, fontsize=9)
    bottom = 80.0 + len(rows) * height
    borders.append(pymupdf.Rect(xs[0], bottom, xs[-1], bottom + border))
    if one_path:
        shape = page.new_shape()
        for rect in borders:
            shape.draw_rect(rect)
        shape.finish(color=None, fill=BLACK, width=0)
        shape.commit()
    else:
        for rect in borders:
            page.draw_rect(rect, color=None, fill=BLACK, width=0)


WORD_TABLE = (
    "| Team | Played | Won | Drawn | Lost | Points |\n"
    "| --- | --- | --- | --- | --- | --- |\n"
    "| Group A: |  |  |  |  |  |\n"
    "| Harbour FC | 10 | 7 | 2 | 1 | 23 |\n"
    "| Valley United | 10 | 6 | 1 | 3 | 19 |"
)


@pytest.mark.parametrize("one_path", [False, True], ids=["border-per-path", "borders-in-one-path"])
async def test_a_cell_shaded_twice_does_not_split_the_columns(
    tmp_path: Path, one_path: bool
) -> None:
    def build(page: pymupdf.Page) -> None:
        _word_table(page, one_path=one_path)

    assert (await _parse(_save(tmp_path, build))).pages[0].content == WORD_TABLE


XS = (72.0, 172.0, 272.0, 372.0)
HEAD = ("Name", "Qty", "Price")
BODY = (("Apple", "3", "1.20"), ("Pear", "5", "0.90"))


def _rule(page: pymupdf.Page, start: tuple[float, float], end: tuple[float, float]) -> None:
    page.draw_line(start, end, color=BLACK, width=0.5)


def _shaded_cells(
    page: pymupdf.Page, x0: float, y0: float, widths: Sequence[float], rows: Sequence[Sequence[str]]
) -> None:
    """Cells shaded with white gaps between them and no rules at all."""
    xs = [x0]
    for width in widths:
        xs.append(xs[-1] + width)
    for row, cells in enumerate(rows):
        for column, text in enumerate(cells):
            page.draw_rect(
                pymupdf.Rect(
                    xs[column] + 1, y0 + row * 20 + 1, xs[column + 1] - 1, y0 + (row + 1) * 20 - 1
                ),
                color=None,
                fill=GREY,
                width=0,
            )
            page.insert_text((xs[column] + 4, y0 + row * 20 + 14), text, fontsize=10)


def _shaded_header_over_ruled_body(page: pymupdf.Page, *, verticals_from_header: bool) -> None:
    page.insert_text((72, 80), "Intro", fontsize=10)
    for column in range(3):
        page.draw_rect(
            pymupdf.Rect(XS[column], 100, XS[column + 1], 120), color=None, fill=GREY, width=0
        )
        page.insert_text((XS[column] + 4, 114), HEAD[column], fontsize=10)
    for index in range(1, 4):
        _rule(page, (XS[0], 100 + index * 20), (XS[-1], 100 + index * 20))
    for x in XS:
        _rule(page, (x, 100 if verticals_from_header else 120), (x, 160))
    for row, cells in enumerate(BODY):
        for column, text in enumerate(cells):
            page.insert_text((XS[column] + 4, 134 + row * 20), text, fontsize=10)


SHADED_HEADER_TABLE = (
    "| Name | Qty | Price |\n| --- | --- | --- |\n| Apple | 3 | 1.20 |\n| Pear | 5 | 0.90 |"
)
SHADED_CELLS_ROWS = (HEAD, *BODY, ("Plum", "1", "2.00"))
SHADED_CELLS_TABLE = (
    "| Name | Qty | Price |\n| --- | --- | --- |\n| Apple | 3 | 1.20 |\n"
    "| Pear | 5 | 0.90 |\n| Plum | 1 | 2.00 |"
)


async def test_a_table_of_shaded_cells_with_no_rules_is_still_one_table(tmp_path: Path) -> None:
    def build(page: pymupdf.Page) -> None:
        page.insert_text((72, 80), "Intro", fontsize=10)
        _shaded_cells(page, 72, 100, (100, 100, 100), SHADED_CELLS_ROWS)

    content = (await _parse(_save(tmp_path, build))).pages[0].content

    assert content == "Intro\n\n" + SHADED_CELLS_TABLE


@pytest.mark.parametrize("verticals_from_header", [False, True])
async def test_a_shaded_header_over_a_ruled_body_stays_the_header(
    tmp_path: Path, verticals_from_header: bool
) -> None:
    def build(page: pymupdf.Page) -> None:
        _shaded_header_over_ruled_body(page, verticals_from_header=verticals_from_header)

    content = (await _parse(_save(tmp_path, build))).pages[0].content

    assert content.splitlines()[-4] == "| Name | Qty | Price |"
    assert content.count("Name") == 1


async def test_a_shaded_table_beside_a_ruled_one_gives_both_once(tmp_path: Path) -> None:
    def build(page: pymupdf.Page) -> None:
        _shaded_cells(page, 72, 100, (100, 100, 100), SHADED_CELLS_ROWS)
        _grid(page, 420, 100, (50.0, 50.0, 50.0), [["Name", "Qty", "Price"], ["Fig", "2", "3"]])

    content = (await _parse(_save(tmp_path, build))).pages[0].content

    assert (
        content
        == SHADED_CELLS_TABLE + "\n\n| Name | Qty | Price |\n| --- | --- | --- |\n| Fig | 2 | 3 |"
    )


async def test_a_rotated_page_gives_the_output_it_always_gave(tmp_path: Path) -> None:
    def build(page: pymupdf.Page) -> None:
        _report_with_table(page)
        page.set_rotation(90)

    content = (await _parse(_save(tmp_path, build))).pages[0].content

    assert content == PLAIN_TEXT_OUTPUT


async def test_a_rotated_page_is_searched_with_the_engines_own_paths(tmp_path: Path) -> None:
    def build(page: pymupdf.Page) -> None:
        _word_table(page, one_path=False)
        page.set_rotation(90)

    path = _save(tmp_path, build)
    original = pymupdf.Page.find_tables
    calls: list[dict[str, object]] = []

    def spy(self: pymupdf.Page, **kwargs: object) -> object:
        calls.append(kwargs)
        return original(self, **kwargs)

    with patch.object(pymupdf.Page, "find_tables", spy):
        await _parse(path)

    assert calls == [{}]


async def test_a_page_with_nothing_painted_twice_is_searched_as_it_always_was(
    tmp_path: Path,
) -> None:
    path = _save(tmp_path, _report_with_table)
    original = pymupdf.Page.find_tables
    calls: list[dict[str, object]] = []

    def spy(self: pymupdf.Page, **kwargs: object) -> object:
        calls.append(kwargs)
        return original(self, **kwargs)

    with patch.object(pymupdf.Page, "find_tables", spy):
        await _parse(path)

    assert calls == [{}]


def _courier_row(page: pymupdf.Page, y: float, cells: Sequence[tuple[float, str]]) -> None:
    """One text run for a whole row: each value starts at its x, padded in with spaces."""
    text = ""
    for x, value in cells:
        text = text.ljust(round((x - 74) / 6)) + value
    page.insert_text((74, y), text, fontname="cour", fontsize=10)


SIDE_ROWS = (
    ("Day", "Hours", "Ticket", "Price EUR"),
    ("Monday", "9-17", "Adult", "12.00 EUR"),
    ("Sunday", "closed", "Child", "8.00 EUR"),
)


def _side_by_side(
    page: pymupdf.Page, left: tuple[float, Sequence[float]], right: tuple[float, Sequence[float]]
) -> None:
    """Two ruled tables on one band; MuPDF reads each row as one block across both."""
    _grid(page, left[0], 100, left[1], [["", ""]] * 3)
    _grid(page, right[0], 100, right[1], [["", ""]] * 3)
    xs = [
        left[0] + 4,
        left[0] + left[1][0] + 4,
        right[0] + 4,
        right[0] + right[1][0] + 4,
    ]
    for index, row in enumerate(SIDE_ROWS):
        _courier_row(page, 114 + index * 20, list(zip(xs, row, strict=True)))


def _left_table_holds_the_rows_centre(page: pymupdf.Page) -> None:
    _side_by_side(page, (72, (90, 90)), (270, (60, 60)))


def _gap_holds_the_rows_centre(page: pymupdf.Page) -> None:
    _side_by_side(page, (72, (60, 60)), (210, (60, 60)))


SIDE_LEFT = "| Day | Hours |\n| --- | --- |\n| Monday | 9-17 |\n| Sunday | closed |"
SIDE_RIGHT = "| Ticket | Price EUR |\n| --- | --- |\n| Adult | 12.00 EUR |\n| Child | 8.00 EUR |"


def _centre_of_row_blocks(path: Path) -> list[float]:
    with pymupdf.open(path) as doc:
        return [(block[0] + block[2]) / 2 for block in doc[0].get_text("blocks")]


@pytest.mark.parametrize(
    ("build", "left_edge", "right_edge"),
    [
        (_left_table_holds_the_rows_centre, 72.0, 252.0),
        (_gap_holds_the_rows_centre, 192.0, 210.0),
    ],
    ids=["centre-in-left-table", "centre-in-the-gap"],
)
async def test_a_row_across_two_tables_is_written_by_the_tables_once(
    tmp_path: Path, build, left_edge: float, right_edge: float
) -> None:
    path = _save(tmp_path, build)
    assert all(left_edge < centre < right_edge for centre in _centre_of_row_blocks(path))

    content = (await _parse(path)).pages[0].content

    assert content == SIDE_LEFT + "\n\n" + SIDE_RIGHT


def _stacked(page: pymupdf.Page) -> None:
    _grid(page, 50, 99, (78, 80), [["", ""]] * 2, row_height=12.5)
    _grid(page, 50, 136.5, (78, 80), [["", ""]] * 2, row_height=12.5)
    page.insert_text(
        (50, 96),
        "Note above\nName         Qty\nAlpha        5\nHeading between\n"
        "Colour       Size\nBeta         7",
        fontname="cour",
        fontsize=10,
    )


async def test_one_block_through_two_stacked_tables_keeps_its_text_in_place(
    tmp_path: Path,
) -> None:
    content = (await _parse(_save(tmp_path, _stacked))).pages[0].content

    assert content == (
        "Note above\n\n| Name | Qty |\n| --- | --- |\n| Alpha | 5 |\n\n"
        "Heading between\n\n| Colour | Size |\n| --- | --- |\n| Beta | 7 |"
    )


def _two_line_caption_overlapping_the_top(page: pymupdf.Page) -> None:
    _grid(page, 50, 100, COLUMNS, [["Sport", "Team"], ["Rowing", "Blue"]])
    page.insert_text((50, 88), "Table 7: sports clubs in the\nregion, by members", fontsize=10)


def _paragraph_tight_under_the_table(page: pymupdf.Page) -> None:
    _grid(page, 72, 100, COLUMNS, [["", ""], ["", ""]], row_height=20.0)
    for row, cells in enumerate((("A", "B"), ("1", "2"))):
        for column, text in enumerate(cells):
            page.insert_text((76 + column * 80, 114 + row * 20), text, fontsize=10)
    page.insert_textbox(
        pymupdf.Rect(72, 138.5, 300, 200),
        "First line of a paragraph that\nwraps on to a second line\n1. and a third",
        fontsize=10,
    )


async def test_a_two_line_caption_touching_the_table_stays_one_paragraph(tmp_path: Path) -> None:
    content = (
        (await _parse(_save(tmp_path, _two_line_caption_overlapping_the_top))).pages[0].content
    )

    assert content == (
        "Table 7: sports clubs in the\nregion, by members\n\n"
        "| Sport | Team |\n| --- | --- |\n| Rowing | Blue |"
    )


async def test_a_paragraph_tight_under_the_table_stays_one_paragraph(tmp_path: Path) -> None:
    content = (await _parse(_save(tmp_path, _paragraph_tight_under_the_table))).pages[0].content

    assert content == (
        "| A | B |\n| --- | --- |\n| 1 | 2 |\n\n"
        "First line of a paragraph that\nwraps on to a second line\n1\\. and a third"
    )


def _page_characters(page: pymupdf.Page) -> Counter[str]:
    return Counter(
        char["c"]
        for block in page.get_text("rawdict")["blocks"]
        if block["type"] == 0
        for line in block["lines"]
        for span in line["spans"]
        for char in span["chars"]
        if not char["c"].isspace() and char["c"] not in "|\\"
    )


def _output_characters(markdown: str) -> Counter[str]:
    body = "\n".join(
        line for line in markdown.splitlines() if not re.fullmatch(r"\|( --- \|)+", line)
    )
    return Counter(
        char for char in body.replace("<br>", "") if not char.isspace() and char not in "|\\"
    )


def _overflowing_value(page: pymupdf.Page) -> None:
    _grid(page, 50, 80, (60.0, 60.0, 100.0), [["Name", "Qty", "Note"], ["", "5", "ok"]])
    page.insert_text((53, 119), "Overflowing_value", fontsize=10)


def _prose_in_a_block_with_cells(page: pymupdf.Page) -> None:
    page.insert_text((50, 60), "Intro", fontsize=10)
    _grid(page, 50, 100, COLUMNS, [["", ""], ["", ""]], row_height=12.0)
    page.insert_text((55, 96), "Above note\nName\nAlpha\n# See below", fontsize=10)


def _two_tables(page: pymupdf.Page) -> None:
    page.insert_text((50, 60), "First", fontsize=10)
    _grid(page, 50, 80, COLUMNS, [["A", "B"], ["1", "2"]])
    page.insert_text((50, 180), "Between", fontsize=10)
    _grid(page, 50, 200, COLUMNS, [["C", "D"], ["3", "4"]])


EVERY_CHARACTER_ONCE = {
    "report": _report_with_table,
    "word": lambda page: _word_table(page, one_path=False),
    "word one path": lambda page: _word_table(page, one_path=True),
    "shaded cells": lambda page: _shaded_cells(page, 72, 100, (100, 100, 100), SHADED_CELLS_ROWS),
    "pipe": lambda page: _grid(page, 50, 80, COLUMNS, [["Expr", "Qty"], ["a|b", "5"]]),
    "overflow": _overflowing_value,
    "prose in block": _prose_in_a_block_with_cells,
    "two tables": _two_tables,
    "shaded header": lambda page: _shaded_header_over_ruled_body(page, verticals_from_header=False),
    "left centre": _left_table_holds_the_rows_centre,
    "gap centre": _gap_holds_the_rows_centre,
    "stacked": _stacked,
    "caption": _two_line_caption_overlapping_the_top,
    "paragraph": _paragraph_tight_under_the_table,
}


@pytest.mark.parametrize("name", list(EVERY_CHARACTER_ONCE))
def test_every_character_of_the_page_is_in_the_output_once(name: str) -> None:
    with pymupdf.open() as doc:
        page = doc.new_page()
        EVERY_CHARACTER_ONCE[name](page)

        markdown = PyMuPDFParser()._markdown_page(page, NO_LINES)[0]

        assert _output_characters(markdown) == _page_characters(page)
