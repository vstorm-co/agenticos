"""Housekeeping thresholds: the defaults, what a stored value may override, and the bounds."""

from uuid import uuid4

import pytest
from pydantic import JsonValue, ValidationError

from app.db.models.housekeeping import (
    HousekeepingFinding,
    HousekeepingKeep,
    HousekeepingMute,
    HousekeepingPlannedAction,
    HousekeepingSnooze,
)
from app.schemas.housekeeping import (
    DEFAULT_DAYS,
    SWITCH_KEYS,
    HousekeepingSettingsUpdate,
    resolve_settings,
)


def test_an_organization_that_never_changed_anything_follows_every_default() -> None:
    resolved = resolve_settings(None)

    rules = resolved.model_dump()
    assert {key: rules[key]["days"] for key in DEFAULT_DAYS} == DEFAULT_DAYS
    assert {key: rules[key] for key in SWITCH_KEYS} == {
        key: {"enabled": True} for key in SWITCH_KEYS
    }
    assert all(rule.enabled for rule in (resolved.agent, resolved.delete_after_archived))
    assert resolved.agent.days == 60
    assert resolved.api_access_never_used.days == 30
    assert resolved.vault_key.model_dump() == {"enabled": True, "days": 30}
    assert resolved.delete_after_archived.days == 180
    assert resolved.key_auto_revoke_policy.model_dump() == {"enabled": False, "days": 90}


@pytest.mark.parametrize(
    ("stored", "expected"),
    [
        ({"key_auto_revoke_policy": {"enabled": True, "days": 30}}, (True, 30)),
        ({"key_auto_revoke_policy": {"enabled": True, "days": 365}}, (True, 365)),
        ({"key_auto_revoke_policy": {"enabled": True, "days": 29}}, (True, 90)),
        ({"key_auto_revoke_policy": {"days": 366}}, (False, 90)),
    ],
)
def test_the_key_revocation_policy_is_held_to_30_to_365_days(
    stored: dict[str, JsonValue], expected: tuple[bool, int]
) -> None:
    policy = resolve_settings(stored).key_auto_revoke_policy

    assert (policy.enabled, policy.days) == expected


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


@pytest.mark.parametrize(
    ("stored", "enabled"),
    [
        ({"routine_cadence": {"enabled": False}}, False),
        ({"routine_cadence": {"enabled": "no"}}, True),
        ({"routine_cadence": False}, True),
        ({"routine_cadence": {"enabled": False, "days": 30}}, False),
    ],
)
def test_a_pattern_is_only_switched_on_or_off(
    stored: dict[str, JsonValue], *, enabled: bool
) -> None:
    resolved = resolve_settings(stored)

    assert resolved.routine_cadence.enabled is enabled
    assert resolved.routine_unchanged.enabled is True
    assert "days" not in resolved.model_dump()["routine_cadence"]


def test_a_type_this_version_does_not_know_is_ignored() -> None:
    assert resolve_settings({"eval_suite": {"days": 45}}) == resolve_settings(None)


@pytest.mark.parametrize(
    ("body", "valid"),
    [
        ({"agent": {"days": 7}}, True),
        ({"agent": {"days": 730}}, True),
        ({"agent": {"days": 6}}, False),
        ({"agent": {"days": 731}}, False),
        ({"vault_key": {"enabled": False, "days": 7}}, True),
        ({"vault_key": {"days": 6}}, False),
        ({"delete_after_archived": {"days": 90}}, True),
        ({"delete_after_archived": {"days": 1095}}, True),
        ({"delete_after_archived": {"days": 89}}, False),
        ({"delete_after_archived": {"days": 1096}}, False),
        ({"eval_suite": {"days": 30}}, False),
        ({"agent": {"days": 30, "note": "x"}}, False),
        ({"routine_cadence": {"enabled": False}}, True),
        ({"routine_unchanged": {"enabled": True}}, True),
        ({"routine_cadence": {"days": 30}}, False),
        ({"key_auto_revoke_policy": {"enabled": True, "days": 30}}, True),
        ({"key_auto_revoke_policy": {"days": 365}}, True),
        ({"key_auto_revoke_policy": {"days": 29}}, False),
        ({"key_auto_revoke_policy": {"days": 366}}, False),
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
    mute = HousekeepingMute(user_id=uuid4(), resource_type="agent", resource_id=resource_id)
    planned = HousekeepingPlannedAction(
        resource_type="routine", resource_id=resource_id, closed_reason="kept"
    )

    assert "no_history" in repr(finding)
    assert "private words" not in repr(keep)
    assert "finding=" in repr(snooze)
    assert f"type=agent, id={resource_id}" in repr(mute)
    assert "done=False, closed=kept" in repr(planned)
