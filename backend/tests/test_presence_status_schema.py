"""The bounds on a status set by hand (#3902).

Focus is a block of the working day, so it ends within 24 hours; Away is a
short absence, at most 30 days - a longer one is an away period (#3899). Both
must end, in the future, at a moment with a time zone.
"""

from datetime import UTC, datetime, timedelta, timezone
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.schemas.presence import STATUS_LASTS_AT_MOST, StatusUpdate, ViewingFrame


def _from_now(delta: timedelta) -> datetime:
    return datetime.now(timezone(timedelta(hours=1))) + delta


@pytest.mark.parametrize(
    ("state", "lasts"),
    [("focus", timedelta(hours=23, minutes=59)), ("away", timedelta(days=29, hours=23))],
)
def test_a_status_within_its_bound_is_accepted(state: str, lasts: timedelta) -> None:
    update = StatusUpdate.model_validate({"state": state, "until": _from_now(lasts)})

    assert update.state == state
    assert update.text is None


@pytest.mark.parametrize("state", ["focus", "away"])
def test_a_status_past_its_bound_is_refused_on_until(state: str) -> None:
    too_long = STATUS_LASTS_AT_MOST[state] + timedelta(minutes=1)

    with pytest.raises(ValidationError) as refused:
        StatusUpdate.model_validate({"state": state, "until": _from_now(too_long)})

    assert [error["loc"] for error in refused.value.errors()] == [("until",)]


@pytest.mark.parametrize(
    "until",
    [
        pytest.param(_from_now(-timedelta(minutes=1)), id="already-ended"),
        pytest.param(
            datetime.now(UTC).replace(tzinfo=None) + timedelta(hours=1), id="no-time-zone"
        ),
    ],
)
def test_an_end_that_has_passed_or_names_no_time_zone_is_refused(until: datetime) -> None:
    with pytest.raises(ValidationError) as refused:
        StatusUpdate.model_validate({"state": "focus", "until": until})

    assert [error["loc"] for error in refused.value.errors()] == [("until",)]


def test_a_status_without_an_end_is_refused() -> None:
    with pytest.raises(ValidationError) as refused:
        StatusUpdate.model_validate({"state": "away"})

    assert [error["loc"] for error in refused.value.errors()] == [("until",)]


def test_only_focus_and_away_can_be_set_by_hand() -> None:
    with pytest.raises(ValidationError) as refused:
        StatusUpdate.model_validate({"state": "available", "until": _from_now(timedelta(hours=1))})

    assert [error["loc"] for error in refused.value.errors()] == [("state",)]


def test_the_line_of_text_is_one_line_long_and_blank_means_none() -> None:
    until = _from_now(timedelta(hours=1))

    with pytest.raises(ValidationError):
        StatusUpdate.model_validate({"state": "focus", "until": until, "text": "x" * 101})
    assert (
        StatusUpdate.model_validate({"state": "focus", "until": until, "text": "   "}).text is None
    )
    assert (
        StatusUpdate.model_validate({"state": "focus", "until": until, "text": " Back at 3 "}).text
        == "Back at 3"
    )


@pytest.mark.parametrize(
    "frame",
    [
        {"type": "viewing", "record_id": str(uuid4())},
        {"type": "viewing", "table_id": str(uuid4()), "column_id": str(uuid4())},
    ],
    ids=["a-record-without-its-table", "a-cell-without-its-record"],
)
def test_a_place_in_a_table_names_what_it_is_inside(frame: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        ViewingFrame.model_validate(frame)


def test_a_tab_on_a_cell_names_its_table_and_record() -> None:
    table, record, column = uuid4(), uuid4(), uuid4()
    frame = ViewingFrame.model_validate(
        {
            "type": "viewing",
            "table_id": str(table),
            "record_id": str(record),
            "column_id": str(column),
        }
    )
    assert (frame.table_id, frame.record_id, frame.column_id) == (table, record, column)
