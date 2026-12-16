"""The weekly digest's pure parts: who is due when, and how it words each line."""

from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import JsonValue

from app.core.currency import ReportingQuote
from app.db.models.housekeeping import HousekeepingFinding
from app.repositories import housekeeping_repo
from app.services.currency import CurrencyService
from app.services.housekeeping import digest
from app.services.housekeeping.digest import TYPE_PATHS, due_week, landing, type_path
from app.services.housekeeping.digest_i18n import REASONS, TYPES, reason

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


def test_every_resource_type_has_a_label_and_a_review_link() -> None:
    assert set(TYPES) == set(housekeeping_repo.RESOURCE_MODELS)
    assert set(TYPE_PATHS) | {"model_profile"} == set(housekeeping_repo.RESOURCE_MODELS)


def test_models_link_the_organizations_ai_and_services_tab() -> None:
    org = uuid4()
    top = [_finding("never_used", {}, resource_type="model_profile")]

    assert type_path("model_profile", org) == f"/orgs/{org}/members?tab=assistant"
    assert landing("viewer", top, org) == f"/orgs/{org}/members?tab=assistant"
    assert type_path("model_profile", None) == "/orgs"


def test_whoever_may_read_runs_opens_the_housekeeping_page_and_anyone_else_their_list() -> None:
    org = uuid4()
    top = [_finding("archived_long", {"days": 200})]

    assert landing("admin", top, org) == "/housekeeping"
    assert landing("member", top, org) == TYPE_PATHS["agent"]
    assert landing("member", [], org) == "/housekeeping"


@pytest.mark.parametrize(
    ("reason_key", "params", "text"),
    [
        ("paused_long", {"days": 1}, "Paused 1 day"),
        ("not_searched", {"days": 45}, "Not searched in 45 days"),
        ("same_answer", {"runs": 6}, "Same answer 6 times"),
        ("schedule_unchanged", {"runs": 1, "changed": 0}, "Ran 1 time, 0 after a change"),
        ("expensive_model", {"runs": 1}, "Costly model, 1 run in 30 days"),
        ("no_run", {"days": True}, "No run in 0 days"),
        ("archived_long", {}, "Archived 0 days"),
        ("model_never_used", {}, "Never used"),
        ("never_used", {"days": 40}, "Never used in 40 days"),
        ("unused", {"days": 90}, "Unused for 90 days"),
        ("unreferenced", {}, "Nothing uses it"),
        ("something_new", {"days": 3}, "To review"),
    ],
)
def test_a_reason_reads_as_the_console_words_it(
    reason_key: str, params: dict[str, JsonValue], text: str
) -> None:
    assert reason("en", reason_key, params) == text


def test_every_reason_renders_from_its_stored_params() -> None:
    for key in REASONS:
        assert reason("en", key, {"days": 2, "runs": 2, "changed": 1}), key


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
    [counted] = digest._types([_finding("other", {}, resource_type="new_kind")], "en", uuid4())

    assert (counted.label, counted.count, counted.path) == ("New kind 1", 1, "/dashboard")


def test_unused_keys_link_their_own_review_lists() -> None:
    counted = digest._types(
        [
            _finding("never_used", {}, resource_type="api_key"),
            _finding("unreferenced", {}, resource_type="secret"),
        ],
        "en",
        uuid4(),
    )

    assert [(kind.label, kind.path) for kind in counted] == [
        ("API keys 1", "/settings/api-keys?show=review"),
        ("Vault keys 1", "/vault?show=review"),
    ]


def test_type_lines_read_in_the_readers_language() -> None:
    counted = digest._types([_finding("not_called", {}), _finding("not_called", {})], "pl", uuid4())

    assert [kind.label for kind in counted] == ["Agenci 2"]


def test_the_digest_total_adds_each_resource_rounded_to_the_cent() -> None:
    findings = [_finding("never_used", {}) for _ in range(3)]
    for finding in findings:
        finding.estimated_monthly_usd = Decimal("10.104")

    assert digest._total(findings) == Decimal("30.30")


def test_the_digest_total_in_another_currency_adds_each_part_converted_and_rounded() -> None:
    findings = [_finding("never_used", {}) for _ in range(3)]
    for finding in findings:
        finding.estimated_monthly_usd = Decimal("10.104")
    quote = ReportingQuote(currency="EUR", units_per_usd=Decimal("0.92"))

    assert digest._reported(findings, quote) == Decimal("27.90")
    assert CurrencyService.amount(quote, Decimal("10.104")) == "EUR 9.30"
    assert CurrencyService.amount(quote, digest._total(findings)) == "EUR 27.88"


def test_a_digest_whose_amounts_round_to_nothing_names_no_total() -> None:
    finding = _finding("never_used", {})
    finding.estimated_monthly_usd = Decimal("0.004")

    assert digest._total([finding]) is None
