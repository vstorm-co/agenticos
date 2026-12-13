"""Reading a CSV file for a background import: its cells as values, its bytes as rows."""

import csv
import uuid
from collections.abc import Iterator
from zoneinfo import ZoneInfo

import pytest

from app.schemas.virtual_table import ColumnDef, OptionDef
from app.services.virtual_tables.imports import _lines, _rows, csv_cell
from app.services.virtual_tables.types import CellProblem

OPEN = uuid.uuid4()
SHIPPED = uuid.uuid4()
GONE = uuid.uuid4()


def _column(type_: str, **rest: object) -> ColumnDef:
    return ColumnDef.model_validate(
        {"id": str(uuid.uuid4()), "label": "Field", "type": type_, "nullable": True, **rest}
    )


def _select(type_: str = "single_select") -> ColumnDef:
    return _column(
        type_,
        options=[
            OptionDef(id=OPEN, label="Open"),
            OptionDef(id=SHIPPED, label="Shipped"),
            OptionDef(id=GONE, label="Gone", archived=True),
        ],
    )


@pytest.mark.parametrize(
    ("type_", "raw", "value"),
    [
        ("text", "  kept as typed ", "  kept as typed "),
        ("text", "'=SUM(A1)", "=SUM(A1)"),
        ("text", "   ", None),
        ("number", "1,5", 1.5),
        ("number", "42", 42),
        ("number", "1e300", 1e300),
        ("integer", " 7 ", 7),
        ("rating", "5", 5),
        ("boolean", "Yes", True),
        ("boolean", "0", False),
        ("datetime", "2026-12-12 09:30", "2026-12-12T09:30:00+00:00"),
        ("datetime", "2026-12-12T09:30:00+02:00", "2026-12-12T07:30:00+00:00"),
        ("date", " 2026-12-12 ", "2026-12-12"),
        ("email", " ada@example.com ", "ada@example.com"),
    ],
)
def test_a_cell_reads_as_the_value_its_column_stores(type_: str, raw: str, value: object):
    assert csv_cell(_column(type_), raw) == value


@pytest.mark.parametrize(
    ("type_", "raw", "problem"),
    [
        ("number", "twelve", "Expected a number"),
        ("number", "inf", "Expected a number"),
        ("integer", "1.5", "Expected a whole number"),
        ("rating", "6", "Expected a rating from 1 to 5"),
        ("boolean", "maybe", "Expected yes or no"),
        ("datetime", "yesterday", "Expected an ISO 8601 timestamp"),
        ("formula", "1", "The column is worked out, not written"),
        ("link", "a; b", "Expected ids separated by ;"),
    ],
)
def test_a_cell_that_cannot_be_its_columns_value_says_why(type_: str, raw: str, problem: str):
    with pytest.raises(CellProblem, match=problem):
        csv_cell(_column(type_), raw)


def test_a_timestamp_without_an_offset_is_read_in_the_importers_zone_as_the_browser_reads_it():
    warsaw = ZoneInfo("Europe/Warsaw")
    column = _column("datetime")

    assert csv_cell(column, "2026-12-12T09:30", zone=warsaw) == "2026-12-12T08:30:00+00:00"
    assert csv_cell(column, "2026-07-01 09:30", zone=warsaw) == "2026-07-01T07:30:00+00:00"
    # `Date.parse` reads a date alone as midnight UTC, wherever the browser is.
    assert csv_cell(column, "2026-12-12", zone=warsaw) == "2026-12-12T00:00:00+00:00"
    # An offset the file states wins over the zone.
    assert csv_cell(column, "2026-12-12T09:30Z", zone=warsaw) == "2026-12-12T09:30:00+00:00"


def test_an_exact_label_wins_over_the_options_order_and_a_case_blind_tie_is_refused():
    """#3959 review: with `US` and `us` both live, `us` chose whichever came first."""
    upper, lower = uuid.uuid4(), uuid.uuid4()
    for options in (
        [OptionDef(id=upper, label="US"), OptionDef(id=lower, label="us")],
        [OptionDef(id=lower, label="us"), OptionDef(id=upper, label="US")],
    ):
        column = _column("single_select", options=options)
        assert csv_cell(column, "us") == str(lower)
        assert csv_cell(column, "US") == str(upper)
        assert csv_cell(column, str(upper)) == str(upper)
        with pytest.raises(CellProblem, match="several"):
            csv_cell(column, "Us")
    # A label that reads like another option's id is still that option's id.
    tricky = _column(
        "single_select",
        options=[OptionDef(id=upper, label=str(lower)), OptionDef(id=lower, label="Other")],
    )
    assert csv_cell(tricky, str(lower)) == str(lower)


def test_a_choice_is_named_by_label_in_any_case_or_by_id_but_never_archived():
    assert csv_cell(_select(), "open") == str(OPEN)
    assert csv_cell(_select(), str(SHIPPED)) == str(SHIPPED)
    assert csv_cell(_select("multi_select"), "Shipped; OPEN;") == [str(SHIPPED), str(OPEN)]
    with pytest.raises(CellProblem, match="not one of the column's options"):
        csv_cell(_select(), "Gone")


def test_several_records_are_ids_separated_by_semicolons():
    first, second = uuid.uuid4(), uuid.uuid4()

    assert csv_cell(_column("link"), f"{first}; {second}") == [str(first), str(second)]


def test_rows_end_where_their_bytes_do_and_a_quoted_line_break_stays_in_its_cell():
    window = b'name,note\r\nAda,"two\nlines"\nBob,x\n'

    rows, problem = _rows(window, delimiter=",", at_end=True)

    assert [row for row, _ in rows] == [["name", "note"], ["Ada", "two\nlines"], ["Bob", "x"]]
    assert [end for _, end in rows] == [11, 27, 33]
    assert problem is None


def test_a_window_cut_inside_a_row_holds_only_the_rows_before_it():
    window = b'a;b\n1;"open\n2;3'

    rows, _ = _rows(window, delimiter=";", at_end=False)

    assert [row for row, _ in rows] == [["a", "b"]]


def test_the_last_row_needs_no_line_end_at_the_end_of_the_file():
    rows, _ = _rows(b"a\tb\n1\t2", delimiter="\t", at_end=True)

    assert rows[-1] == (["1", "2"], 7)


def test_rows_stop_at_a_line_that_is_not_utf8():
    rows, problem = _rows(b"a\n\xff\xfe\nb\n", delimiter=",", at_end=True)

    assert rows == [(["a"], 2)]
    assert problem == "is not UTF-8 text"


def test_a_lone_carriage_return_ends_a_row_as_in_the_browser():
    rows, _ = _rows(b'a,b\r1,"x\ry"\r2,3\r', delimiter=",", at_end=True)

    assert [row for row, _ in rows] == [["a", "b"], ["1", "x\ry"], ["2", "3"]]
    assert [end for _, end in rows] == [4, 12, 16]


def test_a_carriage_return_on_the_window_edge_waits_for_its_line_feed():
    rows, _ = _rows(b"a\r\nb\r", delimiter=",", at_end=False)

    assert rows == [(["a"], 3)]


def test_a_cell_longer_than_csvs_default_limit_is_read():
    payload = "x" * 150_000

    rows, problem = _rows(f"title,payload\nAda,{payload}\n".encode(), delimiter=",", at_end=True)

    assert [row for row, _ in rows] == [["title", "payload"], ["Ada", payload]]
    assert problem is None


def test_lines_keep_their_ends_and_hand_back_what_follows_the_last():
    assert _lines(b"a\r\nb\rc\nd") == ([b"a\r\n", b"b\r", b"c\n"], b"d")
    assert _lines(b"") == ([], b"")


def test_a_long_row_cut_by_the_window_edge_is_split_in_one_pass():
    # Codex on #3959: matching whole lines rescanned an unterminated one from every
    # byte, which took seconds for tens of kilobytes.
    window = b"title,payload\nAda," + b"x" * 4 * 1024 * 1024

    lines, rest = _lines(window)

    assert lines == [b"title,payload\n"]
    assert len(rest) == 4 * 1024 * 1024 + 4
    rows, problem = _rows(window, delimiter=",", at_end=False)
    assert ([row for row, _ in rows], problem) == ([["title", "payload"]], None)


@pytest.fixture
def narrow_csv() -> Iterator[None]:
    kept = csv.field_size_limit(8)
    yield
    csv.field_size_limit(kept)


@pytest.mark.usefixtures("narrow_csv")
def test_rows_stop_at_one_the_csv_parser_refuses_and_say_why():
    rows, problem = _rows(b"a,b\n1,far too long\n2,3\n", delimiter=",", at_end=True)

    assert rows == [(["a", "b"], 4)]
    assert problem is not None
    assert problem.startswith("is not CSV: field larger than field limit")


@pytest.mark.anyio
async def test_the_worker_hands_an_import_and_the_sweep_to_the_importer(monkeypatch):
    from unittest.mock import AsyncMock

    from app.worker.jobs import ImportTableFile
    from app.worker.tasks import table_import_tasks

    imported, swept = AsyncMock(), AsyncMock()
    monkeypatch.setattr(table_import_tasks, "import_file", imported)
    monkeypatch.setattr(table_import_tasks, "sweep_imports", swept)
    payload = ImportTableFile(organization_id=uuid.uuid4(), import_id=uuid.uuid4())

    await table_import_tasks.import_table_file(payload)
    await table_import_tasks.sweep_table_imports()

    imported.assert_awaited_once_with(payload)
    swept.assert_awaited_once_with()
