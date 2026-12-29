"""When a routine shows on a calendar's *Agent runs* layer (#3900)."""

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.core.permissions import Perm
from app.services.virtual_tables.calendar import CalendarOperations, _fires, _Range
from app.services.authz.types import Principal, Execution, Credential

pytestmark = pytest.mark.anyio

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


def _at(trigger: SimpleNamespace, window: _Range) -> list[datetime]:
    return _fires(trigger, window)[0]


def test_a_daily_routine_fires_each_day_of_the_window() -> None:
    assert len(_at(_trigger(), WINDOW)) == 10


def test_a_one_off_routine_due_before_the_window_shows_no_fire_in_it() -> None:
    assert _at(_trigger(one_shot=True, next_fire_at=START - timedelta(hours=1)), WINDOW) == []


def test_no_fire_is_shown_from_the_routines_end_on() -> None:
    """Codex on #3959: the fire that crosses `ends_at` was shown before the check."""
    ends = START + timedelta(days=2, hours=1)
    assert _at(_trigger(ends_at=ends), WINDOW) == [
        START,
        START + timedelta(days=1),
        START + timedelta(days=2),
    ]
    assert _at(_trigger(ends_at=START), WINDOW) == []


def test_a_routine_past_its_limit_says_fires_were_left_out() -> None:
    """Codex on #3959: an hourly routine over a week showed 62 of 168 fires as all."""
    from app.services.virtual_tables.calendar import MAX_FIRES_PER_ROUTINE

    hourly = _trigger(interval_seconds=3600)
    fires, more = _fires(hourly, _Range(start=START, end=START + timedelta(days=7)))
    assert len(fires) == MAX_FIRES_PER_ROUTINE and more
    # Exactly at the limit, or ended there, nothing was left out.
    fires, more = _fires(
        hourly, _Range(start=START, end=START + timedelta(hours=MAX_FIRES_PER_ROUTINE))
    )
    assert len(fires) == MAX_FIRES_PER_ROUTINE and not more
    assert _fires(_trigger(), WINDOW)[1] is False


def test_a_one_shot_fires_once() -> None:
    assert _at(_trigger(one_shot=True), WINDOW) == [START]


def test_a_window_ahead_starts_at_its_own_first_fire_without_walking_there(monkeypatch) -> None:
    """Codex on #3959: an every-minute routine walked 43,200 fires to reach a month ahead."""
    from app.core import cron

    later = _Range(start=START + timedelta(days=30, minutes=30), end=START + timedelta(days=31))
    walked = MagicMock(wraps=cron.schedule_next)
    monkeypatch.setattr(cron, "schedule_next", walked)

    every_minute = _at(
        _trigger(schedule_kind="cron", cron_expression="* * * * *", interval_seconds=None), later
    )
    assert every_minute[0] == later.start
    assert walked.call_count <= len(every_minute) + 1
    week_ahead = _Range(start=START + timedelta(days=30, hours=1), end=START + timedelta(days=33))
    assert _at(_trigger(), week_ahead) == [START + timedelta(days=day) for day in (31, 32)]
    assert _at(_trigger(), _Range(start=START + timedelta(days=3), end=WINDOW.end)) == [
        START + timedelta(days=day) for day in range(3, 10)
    ]


async def test_a_key_without_agents_view_reads_no_agent_runs_layer() -> None:
    """Codex on #3959: `tables:view` alone must not reveal agents through a calendar."""
    ctx = Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role="owner",
        key_scopes=frozenset({Perm.TABLES_VIEW}),
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        deployment_admin_granted=False,
    )
    operations = CalendarOperations.__new__(CalendarOperations)
    operations.db = MagicMock(side_effect=AssertionError("no query"))

    layer = await operations._runs_layer(ctx, WINDOW)

    assert (layer.kind, layer.available, layer.items) == ("agent_runs", False, [])


def test_what_is_on_screen_replaces_the_saved_filters_and_search() -> None:
    from app.schemas.table_view import TableViewConfig
    from app.services.virtual_tables.calendar import working
    from app.services.virtual_tables.exceptions import InvalidQueryError

    column = uuid.uuid4()
    saved = TableViewConfig.model_validate(
        {"filters": [{"column_id": str(column), "op": "is_null", "value": True}], "search": "acme"}
    )
    on_screen = f'[{{"column_id": "{column}", "op": "contains", "value": "x"}}]'

    assert working(saved, None, None) == saved
    narrowed = working(saved, on_screen, "")
    assert ([item.op for item in narrowed.filters], narrowed.search) == (["contains"], None)
    assert working(saved, "[]", "beta").filters == []
    with pytest.raises(InvalidQueryError, match="Not a list of record filters"):
        working(saved, '{"column_id": 1}', None)
