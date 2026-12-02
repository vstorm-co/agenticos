"""A sync schedule of `0` minutes is manual, and a negative one is refused before any write."""

from collections.abc import Callable

import pytest
from pydantic import BaseModel, ValidationError

from app.schemas.sync_source import SyncSourceCreate, SyncSourceUpdate


def _create(minutes: int) -> BaseModel:
    return SyncSourceCreate(name="Docs", connector_type="git", config={}, schedule_minutes=minutes)


def _update(minutes: int) -> BaseModel:
    return SyncSourceUpdate(schedule_minutes=minutes)


@pytest.mark.parametrize("build", [_create, _update])
def test_zero_minutes_is_manual_and_a_schedule_is_kept(build: Callable[[int], BaseModel]) -> None:
    assert build(0).model_dump()["schedule_minutes"] is None
    assert build(30).model_dump()["schedule_minutes"] == 30


@pytest.mark.parametrize("build", [_create, _update])
def test_a_negative_schedule_is_refused_naming_the_field(build: Callable[[int], BaseModel]) -> None:
    with pytest.raises(ValidationError) as refused:
        build(-1)

    assert [error["loc"] for error in refused.value.errors()] == [("schedule_minutes",)]
