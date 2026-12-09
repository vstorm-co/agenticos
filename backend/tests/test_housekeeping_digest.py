"""The weekly digest's pure parts: who is due when, and the English the email speaks."""

import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import JsonValue

from app.db.models.housekeeping import HousekeepingFinding
from app.repositories import housekeeping_repo
from app.services.housekeeping import digest
from app.services.housekeeping.digest import (
    REASON_TEXT,
    TYPE_LABELS,
    TYPE_PATHS,
    due_week,
    reason_text,
)

MONDAY = datetime(2026, 12, 7, 8, 0, tzinfo=UTC)


def _finding(
    reason: str, params: dict[str, JsonValue], resource_type: str = "agent"
) -> HousekeepingFinding:
    return HousekeepingFinding(
        resource_type=resource_type,
        resource_id=uuid4(),
        reason_key=reason,
        params=params,
        estimated_monthly_usd=Decimal("1"),
    )


def test_every_reason_the_console_words_has_english_for_the_email() -> None:
    catalog = json.loads(
        (Path(__file__).parents[2] / "frontend" / "messages" / "en.json").read_text("utf-8")
    )

    assert set(REASON_TEXT) == set(catalog["housekeeping"]["reasons"])


def test_every_resource_type_has_a_label_and_a_review_link() -> None:
    assert set(TYPE_LABELS) == set(housekeeping_repo.RESOURCE_MODELS)
    assert set(TYPE_PATHS) == set(housekeeping_repo.RESOURCE_MODELS)


@pytest.mark.parametrize(
    ("reason", "params", "text"),
    [
        ("paused_long", {"days": 1}, "Paused 1 day"),
        ("not_searched", {"days": 45}, "Not searched in 45 days"),
        ("same_answer", {"runs": 6}, "Same answer 6 times"),
        ("schedule_unchanged", {"runs": 1, "changed": 0}, "Ran 1 time, 0 after a change"),
        ("expensive_model", {"runs": 1}, "Costly model, 1 run in 30 days"),
        ("no_run", {"days": True}, "No run in 0 days"),
        ("archived_long", {}, "Archived 0 days"),
        ("model_never_used", {}, "Never used"),
        ("unused", {"days": 90}, "Unused for 90 days"),
        ("unreferenced", {}, "Nothing uses it"),
        ("something_new", {"days": 3}, "To review"),
    ],
)
def test_a_reason_reads_as_the_console_words_it(
    reason: str, params: dict[str, JsonValue], text: str
) -> None:
    assert reason_text(_finding(reason, params)) == text


def test_every_reason_renders_from_its_stored_params() -> None:
    for key, phrase in REASON_TEXT.items():
        assert phrase({"days": 2, "runs": 2, "changed": 1}), key


@pytest.mark.parametrize(
    ("zone", "at", "week"),
    [
        (None, MONDAY, "2026-W50"),
        ("", MONDAY, "2026-W50"),
        ("Europe/Warsaw", MONDAY.replace(hour=6, minute=59), None),
        ("Europe/Warsaw", MONDAY.replace(hour=7), "2026-W50"),
        ("Asia/Tokyo", datetime(2026, 12, 6, 23, 0, tzinfo=UTC), "2026-W50"),
        ("Pacific/Honolulu", MONDAY, None),
        ("No/Such_Zone", MONDAY, "2026-W50"),
        ("../etc/passwd", MONDAY, "2026-W50"),
        (None, MONDAY.replace(day=8), None),
    ],
)
def test_a_member_is_due_from_eight_on_their_own_monday(
    zone: str | None, at: datetime, week: str | None
) -> None:
    assert due_week(at, zone) == week


def test_a_type_without_a_tab_is_counted_under_its_own_name_and_links_the_dashboard() -> None:
    [counted] = digest._types([_finding("other", {}, resource_type="new_kind")])

    assert (counted.label, counted.count, counted.path) == ("New kind", 1, "/dashboard")


def test_unused_keys_link_their_own_review_lists() -> None:
    counted = digest._types(
        [
            _finding("never_used", {}, resource_type="api_key"),
            _finding("unreferenced", {}, resource_type="secret"),
        ]
    )

    assert [(kind.label, kind.path) for kind in counted] == [
        ("API keys", "/settings/api-keys?show=review"),
        ("Vault keys", "/vault?show=review"),
    ]
