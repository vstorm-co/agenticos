"""Line breaks in LiteParse's table cells: `<br>` only where a cell's lines break.

The PDFs are made here; PyMuPDF only authors them, LiteParse reads them.
"""

from pathlib import Path

import pymupdf
import pytest
from liteparse.types import AnnotationRect, LayoutBlock, LayoutCell, ParsedPage, TextItem

from app.services.rag._liteparse_tables import (
    markdown_with_cell_breaks,
    markdown_with_tidy_columns,
)
from app.services.rag.documents import LiteParseParser

pytestmark = pytest.mark.anyio

_COLUMNS = (72, 200, 330, 460)


def _ruled_table(path: Path, rows: list[list[list[str]]], *, ruled: bool = True) -> Path:
    """A one-page PDF with a table whose cells hold the given lines."""
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((72, 80), "Onboarding", fontsize=16)
        top = 100
        for row in rows:
            height = 8 + 13 * max(len(cell) for cell in row)
            for column, cell in enumerate(row):
                left, right = _COLUMNS[column], _COLUMNS[column + 1]
                if ruled:
                    page.draw_rect((left, top, right, top + height), color=(0, 0, 0), width=0.5)
                for line, text in enumerate(cell):
                    page.insert_text((left + 4, top + 13 + 13 * line), text, fontsize=10)
            top += height
        pdf.save(path)
    return path


async def _markdown(path: Path, *, output_format: str = "markdown") -> str:
    document = await LiteParseParser(enable_ocr=False, output_format=output_format).parse(path)
    return "\n\n".join(page.content for page in document.pages)


async def test_a_cell_written_on_several_lines_keeps_them_as_breaks(tmp_path: Path) -> None:
    path = _ruled_table(
        tmp_path / "steps.pdf",
        [
            [["Step"], ["Action"], ["Result"]],
            [["1"], ["Open the console"], ["The console opens"]],
            [["2"], ["SELECT name, city", "FROM members", "ORDER BY name;"], ["Members by name"]],
        ],
    )

    markdown = await _markdown(path)

    assert (
        "| 2 | SELECT name, city<br>FROM members<br>ORDER BY name; | Members by name |" in markdown
    )
    assert "| 1 | Open the console | The console opens |" in markdown


async def test_a_cell_with_a_pipe_or_backslash_is_found_and_stays_escaped(tmp_path: Path) -> None:
    path = _ruled_table(
        tmp_path / "escaped.pdf",
        [
            [["Key"], ["Value"], ["Note"]],
            [["a | b", "second"], ["back\\slash", "next"], ["x"]],
        ],
    )

    markdown = await _markdown(path)

    assert "| a \\| b<br>second | back\\\\slash<br>next | x |" in markdown


async def test_plain_text_output_has_no_breaks(tmp_path: Path) -> None:
    path = _ruled_table(
        tmp_path / "steps.pdf",
        [[["Step"], ["Action"], ["Result"]], [["2"], ["SELECT name", "FROM members"], ["Done"]]],
    )

    text = await _markdown(path, output_format="text")

    assert "<br>" not in text
    assert "FROM members" in text


def _cell(text: str, box: tuple[float, float, float, float] | None) -> LayoutCell:
    rect = None if box is None else AnnotationRect(x=box[0], y=box[1], width=box[2], height=box[3])
    return LayoutCell(text=text, bbox=rect)


def _item(
    text: str, x: float, y: float, *, height: float = 10.0, rotation: float = 0.0
) -> TextItem:
    return TextItem(text=text, x=x, y=y, width=8.0 * len(text), height=height, rotation=rotation)


def _page(
    markdown: str,
    rows: list[list[LayoutCell]],
    items: list[TextItem],
    *,
    header: list[LayoutCell] | None = None,
    blocks: list[LayoutBlock] | None = None,
) -> ParsedPage:
    table = LayoutBlock(kind="table", header=header, rows=rows)
    return ParsedPage(
        page_num=1,
        width=600,
        height=800,
        text="",
        markdown=markdown,
        text_items=items,
        blocks=[LayoutBlock(kind="paragraph", text="Intro"), table] if blocks is None else blocks,
    )


_TWO_LINES = [_item("Park Road,", 10, 10), _item("North End", 10, 24)]


def test_a_cell_is_broken_where_its_items_change_line() -> None:
    page = _page(
        "Intro\n\n| Park Road, North End |",
        [[_cell("Park Road, North End", (0, 0, 200, 40))]],
        _TWO_LINES,
    )

    assert markdown_with_cell_breaks(page.markdown, page) == "Intro\n\n| Park Road,<br>North End |"


def test_a_header_row_is_broken_like_any_other() -> None:
    page = _page(
        "| Park Road, North End |\n|---|\n| x |",
        [[_cell("x", None)]],
        _TWO_LINES,
        header=[_cell("Park Road, North End", (0, 0, 200, 40))],
    )

    assert (
        markdown_with_cell_breaks(page.markdown, page)
        == "| Park Road,<br>North End |\n|---|\n| x |"
    )


def test_items_on_one_line_are_joined_by_their_own_text_not_a_break() -> None:
    items = [_item("Park", 10, 10), _item("Road,", 60, 11), _item("North End", 10, 24)]
    page = _page(
        "| Park Road, North End |", [[_cell("Park Road, North End", (0, 0, 200, 40))]], items
    )

    assert markdown_with_cell_breaks(page.markdown, page) == "| Park Road,<br>North End |"


@pytest.mark.parametrize(
    ("cell", "items"),
    [
        pytest.param(_cell("Park Road, North End", None), _TWO_LINES, id="padding-cell"),
        pytest.param(
            _cell("Park Road, North End", (0, 0, 200, 15)), _TWO_LINES, id="one-line-in-box"
        ),
        pytest.param(
            _cell("Park Road, North End", (0, 0, 200, 40)),
            [_item("Park Road,", 10, 10), _item("North End", 10, 24, rotation=90.0)],
            id="rotated-item",
        ),
        pytest.param(
            _cell("Heading Date", (0, 0, 200, 40)),
            [_item("Heading over the table", 10, 10), _item("Date", 10, 24)],
            id="items-hold-other-text",
        ),
        pytest.param(
            _cell("A Wide text", (0, 0, 200, 40)),
            [_item("Wide text", 10, 10), _item("A", 10, 24)],
            id="items-out-of-order",
        ),
    ],
)
def test_a_cell_whose_lines_are_not_its_text_is_left_alone(
    cell: LayoutCell, items: list[TextItem]
) -> None:
    markdown = f"| {cell.text} |"
    page = _page(markdown, [[cell]], items)

    assert markdown_with_cell_breaks(page.markdown, page) == markdown


def test_a_row_written_differently_is_left_as_liteparse_wrote_it() -> None:
    page = _page(
        "|Park Road, North End|", [[_cell("Park Road, North End", (0, 0, 200, 40))]], _TWO_LINES
    )

    assert markdown_with_cell_breaks(page.markdown, page) == "|Park Road, North End|"


def test_identical_rows_in_two_tables_are_each_broken_in_place() -> None:
    first = LayoutBlock(kind="table", rows=[[_cell("Park Road, North End", (0, 0, 200, 40))]])
    second = LayoutBlock(kind="table", rows=[[_cell("Park Road, North End", (0, 100, 200, 40))]])
    items = [*_TWO_LINES, _item("Park Road, North", 10, 110), _item("End", 10, 124)]
    page = _page(
        "| Park Road, North End |\n\ntext\n\n| Park Road, North End |",
        [],
        items,
        blocks=[first, second],
    )

    assert markdown_with_cell_breaks(page.markdown, page) == (
        "| Park Road,<br>North End |\n\ntext\n\n| Park Road, North<br>End |"
    )


def test_a_page_without_layout_blocks_is_unchanged() -> None:
    page = _page("| Park Road, North End |", [], _TWO_LINES)
    page.blocks = None

    assert markdown_with_cell_breaks(page.markdown, page) == "| Park Road, North End |"


class TestTidyColumns:
    """`markdown_with_tidy_columns`: a borderless table's split columns joined back."""

    def test_a_header_set_apart_from_its_values_joins_them_and_empty_columns_go(self) -> None:
        written = "\n".join(
            [
                "Members by region",
                "",
                "| Region |  | Boats |  | Members | Fee |  |",
                "|---|---|---|---|---|---|---|",
                "| North |  | 12 | 140 |  | €<br>210 |  |",
                "| South |  | 9 | 96 |  | €<br>180 |  |",
                "",
                "After the table.",
            ]
        )

        assert markdown_with_tidy_columns(written).split("\n") == [
            "Members by region",
            "",
            "| Region | Boats | Members | Fee |",
            "|---|---|---|---|",
            "| North | 12 | 140 | €<br>210 |",
            "| South | 9 | 96 | €<br>180 |",
            "",
            "After the table.",
        ]

    def test_a_sparse_table_whose_header_names_every_column_is_kept(self) -> None:
        written = "\n".join(
            [
                "| Name | Mon | Tue | Wed | Thu |",
                "|---|---|---|---|---|",
                "| Anna | yes |  | yes |  |",
                "| Ben |  | yes |  | yes |",
            ]
        )

        assert markdown_with_tidy_columns(written) == written

    def test_a_sparse_column_with_no_header_stays_apart_from_one_with_values(self) -> None:
        # No row fills both, but Debit holds a value: these are two columns, and
        # joining them would put Bob's 20 under Debit.
        table = "| Name | Debit | |\n|---|---|---|\n| Alice | 10 | |\n| Bob | | 20 |"

        assert markdown_with_tidy_columns(table) == table

    def test_an_escaped_pipe_stays_inside_its_cell(self) -> None:
        written = "\n".join(
            [
                "| Operator |  | Means |",
                "|---|---|---|",
                "| a \\| b |  | or |",
            ]
        )

        assert markdown_with_tidy_columns(written).split("\n") == [
            "| Operator | Means |",
            "|---|---|",
            "| a \\| b | or |",
        ]

    def test_a_row_written_without_its_closing_pipe_keeps_its_last_cell(self) -> None:
        written = "| Region |  | Boats\n|---|---|---\n| North |  | 12"

        assert markdown_with_tidy_columns(written).split("\n") == [
            "| Region | Boats |",
            "|---|---|",
            "| North | 12 |",
        ]

    def test_a_table_with_rows_of_other_lengths_is_left_as_written(self) -> None:
        written = "| A |  | B |\n|---|---|---|\n| 1 | 2 |"

        assert markdown_with_tidy_columns(written) == written


def test_a_table_in_a_code_block_is_left_as_written() -> None:
    example = "| Name | Debit | |\n|---|---|---|\n| Alice | 10 | |"
    markdown = f"```markdown\n{example}\n```\n\n{example}"

    assert markdown_with_tidy_columns(markdown) == (
        f"```markdown\n{example}\n```\n\n| Name | Debit |\n|---|---|\n| Alice | 10 |"
    )
