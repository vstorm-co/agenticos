"""A planned action whose resource is gone keeps what the policy recorded about it."""

from datetime import UTC, datetime
from uuid import uuid4

from app.schemas.housekeeping import HousekeepingPlannedActionRead
from app.services.housekeeping.service import _described


def test_a_planned_action_on_a_resource_gone_since_is_left_as_it_was() -> None:
    now = datetime.now(UTC)
    item = HousekeepingPlannedActionRead(
        id=uuid4(),
        resource_type="routine",
        resource_id=uuid4(),
        warned_at=now,
        due_at=now,
        done_at=None,
        source_ids=[],
    )

    assert _described(item, None) is item
    assert item.resource_name == ""
