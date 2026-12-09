"""Which column types may become which, and the value each becomes."""

from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest

from app.schemas.virtual_table import CellValue, ColumnDef, ColumnTypeName, OptionDef
from app.services.virtual_tables.conversions import (
    classify,
    convert,
    convertible,
    number_key,
    option_labels,
)
from app.services.virtual_tables.types import CellProblem

# Fixed, not drawn: a parameter holding one names its test, which every xdist
# worker must collect alike.
OPEN = UUID("00000000-0000-4000-8000-000000000001")
DONE = UUID("00000000-0000-4000-8000-000000000002")
GONE = UUID("00000000-0000-4000-8000-000000000003")
OPTIONS = [
    OptionDef(id=OPEN, label="Open"),
    OptionDef(id=DONE, label="Done"),
    OptionDef(id=GONE, label="Gone", archived=True),
]


def column(type_: ColumnTypeName, **rest: Any) -> ColumnDef:
    options = rest.pop("options", OPTIONS if type_ in ("single_select", "multi_select") else [])
    return ColumnDef(id=uuid4(), label="C", type=type_, options=options, **rest)


def becomes(value: CellValue, old: ColumnTypeName, new: ColumnTypeName) -> CellValue:
    return convert(value, column(old), column(new))


def test_only_changes_a_value_survives_are_offered():
    assert convertible("text", "integer")
    assert convertible("integer", "number")
    assert convertible("single_select", "multi_select")
    assert not convertible("date", "integer")
    assert not convertible("boolean", "date")
    assert not convertible("number", "single_select")
    assert convertible("text", "email") and convertible("email", "text")
    assert convertible("integer", "rating") and convertible("rating", "number")
    assert not convertible("email", "url")
    assert not convertible("rating", "boolean")


@pytest.mark.parametrize(
    ("value", "old", "new", "expected"),
    [
        (" ada@example.com ", "text", "email", "ada@example.com"),
        ("https://a.co", "long_text", "url", "https://a.co"),
        ("+48 600 100 200", "text", "phone", "+48 600 100 200"),
        ("4", "text", "rating", 4),
        (3, "integer", "rating", 3),
        (5, "rating", "number", 5),
        (2, "rating", "text", "2"),
        ("ada@example.com", "email", "text", "ada@example.com"),
    ],
)
def test_contacts_and_ratings_convert_where_they_read_as_one(value, old, new, expected):
    assert becomes(value, old, new) == expected


@pytest.mark.parametrize(
    ("value", "old", "new"),
    [("not mail", "text", "email"), ("9", "text", "rating"), (7, "integer", "rating")],
)
def test_a_value_that_is_no_contact_or_rating_does_not_convert(value, old, new):
    with pytest.raises(CellProblem):
        becomes(value, old, new)


@pytest.mark.parametrize(
    ("value", "new", "expected"),
    [
        ("42", "integer", 42),
        (" -7 ", "integer", -7),
        ("3.5", "number", 3.5),
        ("4", "number", 4),
        ("1e3", "number", 1000.0),
        ("Yes", "boolean", True),
        ("0", "boolean", False),
        ("2026-10-01", "date", "2026-10-01"),
        ("2026-10-01T09:30:00", "datetime", "2026-10-01T09:30:00.000000+00:00"),
        ("2026-10-01T09:30:00+02:00", "datetime", "2026-10-01T07:30:00.000000+00:00"),
        ("Done", "single_select", str(DONE)),
        ("a note", "long_text", "a note"),
        ("   ", "integer", None),
    ],
)
def test_text_becomes_what_it_says(value: str, new: ColumnTypeName, expected: CellValue):
    assert becomes(value, "text", new) == expected


@pytest.mark.parametrize(
    ("value", "new"),
    [
        ("forty", "integer"),
        ("4.5", "integer"),
        ("4,5", "number"),
        ("maybe", "boolean"),
        ("01/10/2026", "date"),
        ("tomorrow", "datetime"),
        ("Unknown", "single_select"),
        # An archived option is not one a value can become.
        ("Gone", "single_select"),
    ],
)
def test_text_that_says_nothing_of_the_kind_is_refused(value: str, new: ColumnTypeName):
    with pytest.raises(CellProblem):
        becomes(value, "text", new)


def test_long_text_becomes_text_only_when_it_fits():
    assert becomes("short", "long_text", "text") == "short"
    with pytest.raises(CellProblem):
        becomes("x" * 1001, "long_text", "text")


@pytest.mark.parametrize(
    ("value", "old", "expected"),
    [
        (3.0, "number", "3"),
        (2.5, "number", "2.5"),
        (7, "integer", "7"),
        (True, "boolean", "true"),
        (False, "boolean", "false"),
        ("2026-10-01", "date", "2026-10-01"),
        (str(OPEN), "single_select", "Open"),
        ([str(OPEN), str(GONE)], "multi_select", "Open, Gone"),
    ],
)
def test_anything_becomes_text_as_it_reads(value: CellValue, old: ColumnTypeName, expected: str):
    assert becomes(value, old, "text") == expected


def test_a_choice_naming_no_option_does_not_become_text():
    with pytest.raises(CellProblem):
        becomes(str(uuid4()), "single_select", "text")
    # A multi-select holding something other than a list reads as no choices.
    assert becomes("odd", "multi_select", "text") == ""


def test_numbers_become_each_other_where_they_can():
    assert becomes(5, "integer", "number") == 5
    assert becomes(3.0, "number", "integer") == 3
    with pytest.raises(CellProblem):
        becomes(3.5, "number", "integer")


def test_a_date_becomes_its_midnight():
    assert becomes("2026-10-01", "date", "datetime") == "2026-10-01T00:00:00.000000+00:00"


def test_one_choice_becomes_several_and_back_when_it_was_one():
    assert becomes(str(OPEN), "single_select", "multi_select") == [str(OPEN)]
    assert becomes([str(DONE)], "multi_select", "single_select") == str(DONE)
    assert becomes([], "multi_select", "single_select") is None
    assert becomes("odd", "multi_select", "single_select") is None
    with pytest.raises(CellProblem):
        becomes([str(OPEN), str(DONE)], "multi_select", "single_select")


def test_no_value_stays_no_value():
    assert becomes(None, "text", "integer") is None


def test_the_choices_text_becomes_are_its_distinct_values_in_order():
    assert option_labels(["b", " a ", "", "b", None, 3, "a"]) == ["b", "a"]


def test_an_automatic_number_reads_as_its_key_and_nothing_becomes_one():
    numbered = column("autonumber", prefix="AOS")

    assert convert(431, numbered, column("text")) == "AOS-431"
    assert convert(431, column("autonumber"), column("text")) == "431"
    assert convert(431, numbered, column("integer")) == 431
    assert number_key(numbered, 5) == "AOS-5"
    assert not any(convertible(old, "autonumber") for old in ("integer", "text", "number"))


@pytest.mark.parametrize(
    ("value", "zone", "day"),
    [
        ("2026-12-09T23:30:00+00:00", "UTC", "2026-12-09"),
        # Half past eleven at night UTC is already the next day in Warsaw.
        ("2026-12-09T23:30:00+00:00", "Europe/Warsaw", "2026-12-10"),
        ("2026-12-10T03:00:00+00:00", "America/New_York", "2026-12-09"),
    ],
)
def test_a_date_and_time_becomes_its_day_where_the_change_is_made(value, zone, day):
    assert convertible("datetime", "date")
    assert convert(value, column("datetime"), column("date"), zone=ZoneInfo(zone)) == day
    assert becomes(value, "datetime", "date") == value[:10]


def test_each_value_is_kept_rewritten_or_found_not_to_convert():
    text, number = column("text"), column("integer")
    required = column("integer", nullable=False)

    assert classify("42", text, number).fate == "rewritten"
    assert classify("42", text, number).value == 42
    assert classify("forty-two", text, number).fate == "unconvertible"
    assert classify("forty-two", text, number).value is None
    assert classify(3, number, column("rating")).fate == "unchanged"
    # A whole number reads as the same number once its column takes fractions.
    assert classify(1, column("integer"), column("number")).fate == "unchanged"
    assert classify("  ", text, required).fate == "unconvertible"
    assert classify("  ", text, number).fate == "rewritten"
