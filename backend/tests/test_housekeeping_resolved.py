"""What each change that may settle a suggestion says it changed, for History."""

import uuid
from unittest.mock import MagicMock

import pytest
from pydantic import JsonValue

from app.schemas.housekeeping import HousekeepingChange
from app.services.agent_trigger import _housekeeping_change as routine_change
from app.services.housekeeping import HousekeepingService
from app.services.sync_source import _housekeeping_change as source_change

pytestmark = pytest.mark.anyio

DAILY: dict[str, JsonValue] = {
    "schedule_kind": "interval",
    "interval_seconds": 86400,
    "cron_expression": None,
    "time_zone": None,
}
WEEKLY: dict[str, JsonValue] = DAILY | {"interval_seconds": 7 * 86400}


async def test_a_change_that_moves_no_served_version_says_only_what_was_done() -> None:
    agent = MagicMock(current_version_id=uuid.uuid4())

    change = await HousekeepingService(MagicMock()).served_change(
        agent, served_before=agent.current_version_id, what="deployed"
    )

    assert change == HousekeepingChange(what="deployed")


@pytest.mark.parametrize(
    ("updates", "change"),
    [
        ({"is_active": False, "schedule_minutes": 1440}, None),
        (
            {"schedule_minutes": 1440},
            HousekeepingChange(what="sync_schedule", before=60, after=1440),
        ),
        ({"schedule_minutes": None}, HousekeepingChange(what="sync_schedule", before=60)),
        ({"schedule_minutes": 60, "is_active": True}, HousekeepingChange(what="resumed")),
        ({"name": "Docs"}, HousekeepingChange(what="sync_source")),
    ],
)
def test_a_source_edit_names_what_it_changed(
    updates: dict[str, object], change: HousekeepingChange | None
) -> None:
    assert source_change(updates, previous_schedule=60) == change


@pytest.mark.parametrize(
    ("changes", "after", "change"),
    [
        ({"is_active": False}, WEEKLY, None),
        (
            {"interval_seconds": 7 * 86400},
            WEEKLY,
            HousekeepingChange(what="schedule", before=DAILY, after=WEEKLY),
        ),
        ({"is_active": True}, DAILY, HousekeepingChange(what="resumed")),
        ({"prompt": "Summarise"}, DAILY, HousekeepingChange(what="routine")),
    ],
)
def test_a_routine_edit_names_what_it_changed(
    changes: dict[str, object], after: dict[str, JsonValue], change: HousekeepingChange | None
) -> None:
    assert routine_change(changes, before=DAILY, after=after) == change
