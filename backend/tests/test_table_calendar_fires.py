"""When a routine shows on a calendar's *Agent runs* layer (#3900)."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from app.services.virtual_tables.calendar import _fires, _Range

START = datetime(2026, 12, 1, 9, tzinfo=UTC)
WINDOW = _Range(start=START, end=START + timedelta(days=10))


def _trigger(**fields: object) -> SimpleNamespace:
    return SimpleNamespace(
        **{
            "next_fire_at": START,
            "one_shot": False,
            "ends_at": None,
            "schedule_kind": "interval",
            "interval_seconds": 86400,
            "cron_expression": None,
            "time_zone": "UTC",
        }
        | fields
    )


def test_a_daily_routine_fires_each_day_of_the_window() -> None:
    assert len(_fires(_trigger(), WINDOW)) == 10


def test_no_fire_is_shown_from_the_routines_end_on() -> None:
    """Codex on #3959: the fire that crosses `ends_at` was shown before the check."""
    ends = START + timedelta(days=2, hours=1)
    assert _fires(_trigger(ends_at=ends), WINDOW) == [
        START,
        START + timedelta(days=1),
        START + timedelta(days=2),
    ]
    assert _fires(_trigger(ends_at=START), WINDOW) == []


def test_a_one_shot_fires_once() -> None:
    assert _fires(_trigger(one_shot=True), WINDOW) == [START]
