"""The digest email's words in every console language, and the ICU subset that renders them."""

import json
import re
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from app.db.models.notification import NotificationEventType
from app.services.email.service import EmailKey
from app.services.email.templates import render_email
from app.services.housekeeping import digest_i18n
from app.services.housekeeping.digest_i18n import (
    LOCALES,
    PHRASES,
    REASONS,
    TYPES,
    format_message,
    locale_of,
    phrase,
    plural_category,
    reason,
    type_line,
    with_email_phrases,
)
from app.services.notification_delivery import NotificationDeliveryService

MESSAGES = Path(__file__).resolve().parents[2] / "frontend" / "messages"


def _console(locale: str) -> dict[str, Any]:
    return json.loads((MESSAGES / f"{locale}.json").read_text("utf-8"))


def _placeholders(pattern: str) -> set[str]:
    return set(re.findall(r"\{(\w+)\s*[,}]", pattern))


@pytest.mark.parametrize("locale", sorted(LOCALES))
def test_reasons_and_types_are_the_consoles_own_words(locale: str) -> None:
    console = _console(locale)

    assert {key: REASONS[key][locale] for key in REASONS} == console["housekeeping"]["reasons"]
    assert {key: TYPES[key][locale] for key in TYPES} == (
        console["dashboard"]["widgets"]["housekeeping"]["typeNames"]
    )


@pytest.mark.parametrize("catalog", [REASONS, TYPES, PHRASES])
def test_every_phrase_is_in_every_language_with_the_english_placeholders(
    catalog: dict[str, dict[str, str]],
) -> None:
    for key, phrases in catalog.items():
        assert set(phrases) == LOCALES, key
        for locale, pattern in phrases.items():
            assert _placeholders(pattern) == _placeholders(phrases["en"]), (key, locale)


@pytest.mark.parametrize("locale", sorted(LOCALES))
def test_every_phrase_renders(locale: str) -> None:
    values: dict[str, int | str] = {"count": 3, "org": "Acme", "amount": "$4.00", "app": "X"}
    for key in PHRASES:
        rendered = phrase(locale, key, **values)
        assert "{" not in rendered and "#" not in rendered, (key, rendered)
    for key in REASONS:
        rendered = reason(locale, key, {"days": 5, "runs": 2, "changed": 1})
        assert "{" not in rendered and "#" not in rendered, (key, rendered)


@pytest.mark.parametrize(
    ("locale", "counts"),
    [
        ("en", {0: "other", 1: "one", 2: "other"}),
        ("de", {1: "one", 21: "other"}),
        ("fr", {0: "one", 1: "one", 2: "other"}),
        ("pt", {0: "one", 1: "one", 2: "other"}),
        ("vi", {1: "other"}),
        ("zh-hans", {1: "other"}),
        ("zh-hant", {1: "other"}),
        ("pl", {1: "one", 2: "few", 5: "many", 12: "many", 22: "few", 21: "many"}),
        ("uk", {1: "one", 21: "one", 11: "many", 3: "few", 13: "many", 5: "many"}),
    ],
)
def test_plural_categories_follow_cldr(locale: str, counts: dict[int, str]) -> None:
    assert {count: plural_category(locale, count) for count in counts} == counts


@pytest.mark.parametrize(
    ("pattern", "values", "text"),
    [
        ("{n, plural, =0 {none} one {# one} other {# many}}", {"n": 0}, "none"),
        ("{n, plural, one {# day} other {# days}}", {"n": 1}, "1 day"),
        ("{n, plural, one {# day} other {# days}}", {}, "0 days"),
        ("{who} has #", {"who": "Ann"}, "Ann has #"),
        ("it''s {x}", {"x": 1}, "it's 1"),
        ("Agent'lar {count}", {"count": 2}, "Agent'lar 2"),
    ],
)
def test_the_icu_subset(pattern: str, values: dict[str, int | str], text: str) -> None:
    assert format_message(pattern, "en", values) == text


@pytest.mark.parametrize(
    "pattern", ["{n, select, a {x} other {y}}", "{n, plural, one {x} other {y}"]
)
def test_what_the_subset_does_not_read_is_refused(pattern: str) -> None:
    with pytest.raises(ValueError):
        format_message(pattern, "en", {"n": 1})


def test_polish_and_ukrainian_count_as_the_console_does() -> None:
    assert reason("pl", "not_called", {"days": 5}) == "Bez wywołania od 5 dni"
    assert phrase("uk", "intro", count=2, org="Acme").startswith("У вас 2 елементи")  # noqa: RUF001 - Ukrainian Cyrillic
    assert type_line("pl", "secret", 3) == "Klucze w vaulcie 3"


def test_an_unknown_reason_or_type_or_locale_falls_back() -> None:
    assert reason("de", "something_new", {}) == REASONS["other"]["de"]
    assert type_line("fr", "new_kind", 2) == "New kind 2"
    assert locale_of("xx") == "en"
    assert locale_of(None) == "en"
    assert locale_of("uk") == "uk"


def test_a_locale_missing_a_phrase_reads_it_in_english(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(digest_i18n.PHRASES, "by_type", {"en": "By type"})
    monkeypatch.setitem(digest_i18n.REASONS, "never_published", {"en": "Never published"})
    monkeypatch.setitem(digest_i18n.TYPES, "agent", {"en": "Agents"})

    assert phrase("pl", "by_type") == "By type"
    assert reason("pl", "never_published", {}) == "Never published"
    assert type_line("pl", "agent", 1) == "Agents 1"


# A digest as it was stored before its sentences were: counts and formatted amounts only.
_STORED_WITHOUT_SENTENCES: dict[str, Any] = {
    "wording": "housekeeping_digest",
    "org_name": "Acme",
    "count": 2,
    "saving": "12.50",
    "personal_phrase": "2 things",
    "org_phrase": "3 things",
    "reported_saving": "$12.50",
    "amounts": True,
    "items": [
        {
            "resource_type": "agent",
            "resource_id": "a1",
            "name": "Helpdesk",
            "reason": "Not called in 31 days",
            "item_saving": "$10.00",
        },
        {
            "resource_type": "routine",
            "resource_id": "r1",
            "name": "Daily digest",
            "reason": "Nobody reads the output",
            "item_saving": "",
        },
    ],
    "types": [{"label": "Agents 1", "count": 1, "url": "https://console.example/agents"}],
    "organization": True,
    "org_count": 3,
    "org_saving": "",
    "org_types": [{"label": "Agents 3", "count": 3, "org_url": "https://console.example/agents"}],
    "keeps_expiring": 1,
    "dashboard_url": "https://console.example/dashboard",
    "app_name": "AgenticOS",
}


def _mailed(context: dict[str, Any]) -> dict[str, Any]:
    notification = MagicMock(
        event_type=NotificationEventType.HOUSEKEEPING_DIGEST.value, render_context=context
    )
    key, mailed = NotificationDeliveryService(MagicMock())._render(
        notification, recipient=MagicMock(is_app_admin=False), may_decide=True
    )
    assert key is EmailKey.HOUSEKEEPING_DIGEST
    return mailed


def test_a_digest_stored_before_its_sentences_is_mailed_in_english() -> None:
    subject, html, text = render_email("housekeeping_digest", _mailed(_STORED_WITHOUT_SENTENCES))

    assert "[[" not in subject + html + text
    assert "You have 2 things to review in Acme, worth about $12.50 a month." in text
    assert "3 things to review across the organization." in text
    assert "Helpdesk: Not called in 31 days (about $10.00 a month)" in text
    assert "Daily digest: Nobody reads the output\n" in text
    assert 'lang="en"' in html


def test_an_organization_digest_stored_before_its_sentences_counts_nothing_personal() -> None:
    stored = {**_STORED_WITHOUT_SENTENCES, "wording": "housekeeping_digest_org", "count": 3}

    assert with_email_phrases(stored)["t_intro"] == phrase("en", "intro", org="Acme", count=0)


def test_a_digest_stored_with_its_sentences_is_mailed_as_written() -> None:
    stored = {**_STORED_WITHOUT_SENTENCES, "lang": "pl", "t_subject": "Porządki w Acme"}

    assert _mailed(stored) == stored
