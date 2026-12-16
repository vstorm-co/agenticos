"""How the summary adds up savings: the parts as the console shows them, to the cent."""

import uuid
from decimal import Decimal

from app.core.currency import ReportingQuote
from app.db.models.housekeeping import HousekeepingFinding
from app.services.housekeeping.service import _largest_saving_each, _reported_saving_each

EUR = ReportingQuote(currency="EUR", units_per_usd=Decimal("0.92"))


def _finding(resource_id: uuid.UUID, amount: str | None) -> HousekeepingFinding:
    return HousekeepingFinding(
        resource_id=resource_id,
        estimated_monthly_usd=None if amount is None else Decimal(amount),
    )


def test_the_total_is_the_sum_of_the_amounts_shown_rounded_to_the_cent() -> None:
    first, second, third = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()

    total = _largest_saving_each(
        [
            _finding(first, "10.104"),
            _finding(second, "10.104"),
            _finding(third, "10.104"),
            _finding(third, "1.5"),
        ]
    )

    assert total == Decimal("30.30")


def test_only_the_largest_saving_of_each_resource_counts() -> None:
    resource = uuid.uuid4()

    assert _largest_saving_each(
        [_finding(resource, "2.345"), _finding(resource, "4.996")]
    ) == Decimal("5.00")


def test_no_named_amount_leaves_no_total() -> None:
    assert _largest_saving_each([_finding(uuid.uuid4(), None)]) is None


def test_a_half_cent_rounds_to_the_even_cent_as_the_console_prints_it() -> None:
    assert _largest_saving_each(
        [_finding(uuid.uuid4(), "0.125"), _finding(uuid.uuid4(), "0.135")]
    ) == Decimal("0.26")


def test_a_total_in_another_currency_adds_each_part_converted_and_rounded() -> None:
    findings = [_finding(uuid.uuid4(), "10.104") for _ in range(3)]

    assert _reported_saving_each(findings, EUR) == Decimal("27.90")


def test_a_reported_total_needs_an_amount_a_quote_and_a_rate() -> None:
    priced = [_finding(uuid.uuid4(), "1")]

    assert _reported_saving_each([_finding(uuid.uuid4(), None)], EUR) is None
    assert _reported_saving_each(priced, None) is None
    assert _reported_saving_each(priced, ReportingQuote(currency="EUR", units_per_usd=None)) is None
