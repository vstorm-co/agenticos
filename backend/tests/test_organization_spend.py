"""Tests for the organization's monthly spend and the refusal that reads it.

One module owns "what has this organization spent this month" so the number a
budget enforces cannot drift from the number a dashboard shows - and the
refusal made before a document upload is the same `BudgetExceeded` a stopped
run raises, for the same reason.
"""

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.agents.capabilities.budget import BudgetExceeded, BudgetScope
from app.services.spend import (
    assert_organization_within_budget,
    month_start,
    organization_monthly_spend,
    routine_budget_since,
)

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def direct_workflow_fees():
    with patch(
        "app.services.spend.workflow_run_repo.node_spend_since",
        new=AsyncMock(return_value=Decimal("0")),
    ):
        yield


def _org(monthly_budget_usd: Decimal | None) -> MagicMock:
    return MagicMock(monthly_budget_usd=monthly_budget_usd)


class TestMonthlySpend:
    async def test_the_month_is_runs_plus_ingestion(self):
        """The cap is a cap on the bill, and ingestion is the half of the bill
        no run carries."""
        organization_id = uuid.uuid4()

        with (
            patch(
                "app.services.spend.agent_run_repo.sum_cost_since",
                new=AsyncMock(return_value=Decimal("10")),
            ) as runs,
            patch(
                "app.services.spend.ingestion_spend_repo.sum_cost_since",
                new=AsyncMock(return_value=Decimal("2.5")),
            ) as ingestion,
            # Spend a retention sweep already removed the runs for. Nothing has
            # been purged in these tests, so it contributes nothing (#1420).
            patch(
                "app.services.spend.retention_repo.sum_purged_cost_since",
                new=AsyncMock(return_value=Decimal("0")),
            ),
        ):
            total = await organization_monthly_spend(MagicMock(), organization_id)

        assert total == Decimal("12.5")
        for lookup in (runs, ingestion):
            assert lookup.call_args.kwargs["organization_id"] == organization_id
            assert lookup.call_args.kwargs["since"] == month_start()


class TestTheRefusal:
    @staticmethod
    def _repos(organization, spent: Decimal):
        return (
            patch(
                "app.services.spend.organization_repo.get_by_id",
                new=AsyncMock(return_value=organization),
            ),
            patch(
                "app.services.spend.agent_run_repo.sum_cost_since",
                new=AsyncMock(return_value=spent),
            ),
            patch(
                "app.services.spend.ingestion_spend_repo.sum_cost_since",
                new=AsyncMock(return_value=Decimal(0)),
            ),
            # Spend a retention sweep already removed the runs for. Nothing has
            # been purged in these tests, so it contributes nothing (#1420).
            patch(
                "app.services.spend.retention_repo.sum_purged_cost_since",
                new=AsyncMock(return_value=Decimal("0")),
            ),
        )

    async def test_a_spent_cap_refuses_with_both_numbers(self):
        """The refusal names the ceiling and what was spent against it, exactly
        as a stopped run would - one message wherever a budget binds."""
        org, runs, ingestion, purged = self._repos(_org(Decimal("40")), Decimal("40"))
        with org, runs, ingestion, purged, pytest.raises(BudgetExceeded) as exc:
            await assert_organization_within_budget(MagicMock(), uuid.uuid4())

        assert exc.value.scope is BudgetScope.ORGANIZATION
        assert (exc.value.limit_usd, exc.value.spent_usd) == (Decimal("40"), Decimal("40"))

    async def test_the_default_cap_a_new_org_starts_with_is_enforced(self):
        """A fresh org's $100 default is a real ceiling, not a displayed
        suggestion: the same guard refuses it once the month reaches it (#785)."""
        org, runs, ingestion, purged = self._repos(_org(Decimal("100")), Decimal("100"))
        with org, runs, ingestion, purged, pytest.raises(BudgetExceeded) as exc:
            await assert_organization_within_budget(MagicMock(), uuid.uuid4())

        assert exc.value.limit_usd == Decimal("100")

    async def test_an_organization_under_its_cap_passes(self):
        org, runs, ingestion, purged = self._repos(_org(Decimal("40")), Decimal("39.99"))
        with org, runs, ingestion, purged:
            await assert_organization_within_budget(MagicMock(), uuid.uuid4())

    async def test_no_cap_means_no_check_and_no_spend_query(self):
        """An organization that never opened the setting costs nothing here."""
        with (
            patch(
                "app.services.spend.organization_repo.get_by_id",
                new=AsyncMock(return_value=_org(None)),
            ),
            patch("app.services.spend.agent_run_repo.sum_cost_since") as runs,
        ):
            await assert_organization_within_budget(MagicMock(), uuid.uuid4())

        runs.assert_not_called()

    async def test_an_organization_that_is_gone_is_nothing_to_refuse(self):
        """A worker can hold a document whose tenant was deleted while it sat
        in the queue; that is a row nobody is billed for, not a crash."""
        with (
            patch(
                "app.services.spend.organization_repo.get_by_id",
                new=AsyncMock(return_value=None),
            ),
            patch("app.services.spend.agent_run_repo.sum_cost_since") as runs,
        ):
            await assert_organization_within_budget(MagicMock(), uuid.uuid4())

        runs.assert_not_called()


async def test_organization_total_keeps_ingestion_fractional_precision_beside_large_receipts():
    from app.services.spend import organization_spend_since

    large = Decimal("90071992547409931234567890123456.000001")
    with (
        patch(
            "app.services.spend.agent_run_repo.sum_cost_since", new=AsyncMock(return_value=large)
        ),
        patch(
            "app.services.spend.ingestion_spend_repo.sum_cost_since",
            new=AsyncMock(return_value=Decimal("0.000000000001")),
        ),
        patch(
            "app.services.spend.retention_repo.sum_purged_cost_since",
            new=AsyncMock(return_value=Decimal("0.000001")),
        ),
        patch(
            "app.services.spend.workflow_run_repo.node_spend_since",
            new=AsyncMock(return_value=Decimal("0.000002")),
        ),
    ):
        total = await organization_spend_since(MagicMock(), uuid.uuid4(), month_start())
    assert total == Decimal("90071992547409931234567890123456.000004000001")


def test_a_routine_restored_this_month_counts_its_spend_from_the_restore():
    start = datetime(2026, 12, 1, tzinfo=UTC)
    end = datetime(2027, 1, 1, tzinfo=UTC)
    restored = datetime(2026, 12, 9, tzinfo=UTC)

    assert routine_budget_since(start, None) == start
    assert routine_budget_since(start, restored) == restored
    assert routine_budget_since(start, restored, period_end=end) == restored
    # Restored before this month, or after the month a run is booked to: the month stands.
    assert routine_budget_since(start, datetime(2026, 11, 20, tzinfo=UTC)) == start
    assert routine_budget_since(start, datetime(2027, 1, 3, tzinfo=UTC), period_end=end) == start
