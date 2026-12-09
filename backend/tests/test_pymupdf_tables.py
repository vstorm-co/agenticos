"""PyMuPDF output: tables where they sit on the page, and the plain-text mode.

PDFs are generated here with PyMuPDF itself, so every case names the geometry it
depends on.
"""

import logging
from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pymupdf
import pytest

from app.services.rag.config import PdfParser, RAGSettings
from app.services.rag.documents import PdfParserFactory, PyMuPDFParser, _CellIndex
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
        patch("app.services.rag.documents._render_table", side_effect=ValueError("Alpha")),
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


async def test_a_repeated_footer_is_still_dropped(tmp_path: Path) -> None:
    path = tmp_path / "three.pdf"
    with pymupdf.open() as doc:
        for index in range(3):
            page = doc.new_page()
            page.insert_text((50, 300), f"Body {index}", fontsize=10)
            page.insert_text((50, 800), "Confidential footer", fontsize=10)
        doc.save(path)

    document = await _parse(path)

    assert [page.content for page in document.pages] == ["Body 0", "Body 1", "Body 2"]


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
    index = _CellIndex(cells)

    found = {
        (r, c): index.at(c * 50.0 + 25, r * 10.0 + 5) for r in range(rows) for c in range(columns)
    }

    assert all(found[key] == key for key in found if key != (3, 2))
    assert found[(3, 2)] is None
    assert index.at(10.0, -5.0) is None
    assert index.at(10.0, rows * 10.0 + 5) is None
    assert index.at(columns * 50.0 + 5, 5.0) is None


def test_a_row_taller_than_the_next_is_still_searched() -> None:
    index = _CellIndex([[(0.0, 0.0, 50.0, 30.0), None], [None, (50.0, 10.0, 100.0, 20.0)]])

    assert index.at(25.0, 25.0) == (0, 0)
    assert index.at(75.0, 15.0) == (1, 1)
