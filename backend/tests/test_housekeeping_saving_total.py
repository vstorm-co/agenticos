"""How the summary adds up savings: the parts as the console shows them, to the cent."""

import uuid
from decimal import Decimal

from app.db.models.housekeeping import HousekeepingFinding
from app.services.housekeeping.service import _largest_saving_each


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
