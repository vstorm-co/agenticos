"""A row stamped by the database just past the window the API computed must not fail the stats.

The window comes from the API host's clock and `created_at` from the database's, so
a request made just after midnight UTC - or on a database ahead of the API host - can
fall on a day the window does not list.
"""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core.permissions import AuthContext
from app.repositories import workflow_run as workflow_run_repo
from app.repositories.workflow_approval import OutcomeDay
from app.repositories.workflow_run import WorkflowRunDay
from app.services import workflow_stats
from app.services.workflow_stats import WorkflowStatsService, _approval_days, _days

FIRST = date(2026, 10, 21)
AFTER = date(2026, 10, 28)


def test_an_approval_after_the_window_is_left_out_not_a_failure():
    days = _approval_days(
        FIRST,
        7,
        [OutcomeDay(AFTER, "approved", False, 1), OutcomeDay(FIRST, "rejected", False, 2)],
    )

    assert len(days) == 7
    assert days[0].rejected == 2
    assert sum(day.approved_unchanged for day in days) == 0


def test_a_run_after_the_window_is_left_out_not_a_failure():
    rows = [
        SimpleNamespace(day=AFTER, status="succeeded", runs=1, cost=0.5),
        SimpleNamespace(day=FIRST, status="failed", runs=3, cost=0.25),
    ]

    days = _days(FIRST, 7, rows)

    assert len(days) == 7
    assert (days[0].failed, days[0].cost_usd) == (3, 0.25)
    assert sum(day.succeeded for day in days) == 0


@pytest.mark.anyio
async def test_run_days_puts_the_busiest_workflow_first_with_every_day(monkeypatch):
    now = datetime.now(UTC)
    quiet, busy = uuid.uuid4(), uuid.uuid4()

    def row(workflow_id, name, status, runs):
        return WorkflowRunDay(
            workflow_id, name, None, now.date(), status, runs, Decimal("0.5"), now
        )

    monkeypatch.setattr(workflow_stats, "visible_resource_ids", AsyncMock(return_value=None))
    monkeypatch.setattr(
        workflow_run_repo,
        "run_days_by_workflow",
        AsyncMock(
            return_value=[
                row(quiet, "Quiet", "succeeded", 1),
                row(busy, "Busy", "succeeded", 4),
                row(busy, "Busy", "failed", 1),
                row(busy, "Busy", "cancelled", 2),
            ]
        ),
    )
    ctx = AuthContext(user_id=uuid.uuid4(), organization_id=uuid.uuid4(), role="owner")

    found = await WorkflowStatsService(AsyncMock()).run_days(ctx, days=3)

    assert [(item.name, item.runs, item.succeeded, item.failed) for item in found.items] == [
        ("Busy", 7, 4, 1),
        ("Quiet", 1, 1, 0),
    ]
    assert [day.other for day in found.items[0].by_day] == [0, 0, 2]
