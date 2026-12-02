"""Housekeeping thresholds: the defaults, what a stored value may override, and the bounds."""

from uuid import uuid4

import pytest
from pydantic import JsonValue, ValidationError

from app.db.models.housekeeping import HousekeepingFinding, HousekeepingKeep, HousekeepingSnooze
from app.schemas.housekeeping import (
    DEFAULT_DAYS,
    HousekeepingSettingsUpdate,
    resolve_settings,
)


def test_an_organization_that_never_changed_anything_follows_every_default() -> None:
    resolved = resolve_settings(None)

    assert {key: rule["days"] for key, rule in resolved.model_dump().items()} == {
        key: DEFAULT_DAYS[key] for key in DEFAULT_DAYS
    }
    assert all(rule.enabled for rule in (resolved.agent, resolved.delete_after_archived))
    assert resolved.agent.days == 60
    assert resolved.api_access_never_used.days == 30
    assert resolved.delete_after_archived.days == 180


def test_a_stored_override_applies_and_a_missing_type_keeps_its_default() -> None:
    resolved = resolve_settings({"agent": {"enabled": False, "days": 90}})

    assert (resolved.agent.enabled, resolved.agent.days) == (False, 90)
    assert (resolved.skill.enabled, resolved.skill.days) == (True, 60)


@pytest.mark.parametrize(
    "stored",
    [
        {"agent": {"days": 6}},
        {"agent": {"days": 731}},
        {"agent": {"days": True}},
        {"agent": {"days": "90"}},
        {"agent": {"enabled": "no"}},
        {"agent": 90},
        {"delete_after_archived": {"days": 60}},
    ],
)
def test_a_stored_value_this_version_cannot_honour_falls_back_to_the_default(
    stored: dict[str, JsonValue],
) -> None:
    resolved = resolve_settings(stored)

    assert resolved.agent == resolve_settings(None).agent
    assert resolved.delete_after_archived == resolve_settings(None).delete_after_archived


def test_a_type_this_version_does_not_know_is_ignored() -> None:
    assert resolve_settings({"eval_suite": {"days": 45}}) == resolve_settings(None)


@pytest.mark.parametrize(
    ("body", "valid"),
    [
        ({"agent": {"days": 7}}, True),
        ({"agent": {"days": 730}}, True),
        ({"agent": {"days": 6}}, False),
        ({"agent": {"days": 731}}, False),
        ({"delete_after_archived": {"days": 90}}, True),
        ({"delete_after_archived": {"days": 1095}}, True),
        ({"delete_after_archived": {"days": 89}}, False),
        ({"delete_after_archived": {"days": 1096}}, False),
        ({"eval_suite": {"days": 30}}, False),
        ({"agent": {"days": 30, "note": "x"}}, False),
    ],
)
def test_an_update_is_held_to_each_types_bounds(body: dict[str, object], valid: bool) -> None:
    if valid:
        HousekeepingSettingsUpdate.model_validate(body)
        return
    with pytest.raises(ValidationError):
        HousekeepingSettingsUpdate.model_validate(body)


def test_rows_describe_themselves_without_a_keeps_note() -> None:
    resource_id = uuid4()
    finding = HousekeepingFinding(resource_type="agent", resource_id=resource_id, rule="no_history")
    keep = HousekeepingKeep(
        resource_type="agent", resource_id=resource_id, reason="other", note="private words"
    )
    snooze = HousekeepingSnooze(user_id=uuid4(), finding_id=uuid4())

    assert "no_history" in repr(finding)
    assert "private words" not in repr(keep)
    assert "finding=" in repr(snooze)
