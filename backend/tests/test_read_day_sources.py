"""Every resource whose read days housekeeping counts has a source for them in the daily copy."""

from app.db.models.housekeeping import READ_DAY_TYPES
from app.repositories.resource_last_use import _LATEST_USES, _USES


def test_each_read_day_type_records_its_days_from_the_same_uses_as_its_last_use() -> None:
    assert set(_USES) == set(READ_DAY_TYPES)
    assert set(_USES) <= set(_LATEST_USES)
