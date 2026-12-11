"""The daily last-use copy as the worker runs it: one session, one pass, a count back."""

from contextlib import asynccontextmanager
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.services.usage import Aggregation
from app.worker.jobs import PLAN_HOUSEKEEPING, Tick
from app.worker.tasks import usage_tasks

pytestmark = pytest.mark.anyio


async def test_one_pass_runs_in_its_own_session_and_reports_what_it_wrote(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = MagicMock()

    @asynccontextmanager
    async def context():
        yield session

    service = MagicMock()
    service.aggregate = AsyncMock(
        return_value=Aggregation(
            through=datetime(2026, 12, 1, tzinfo=UTC), written={"agent": 2, "skill": 1}, pruned=3
        )
    )
    built = MagicMock(return_value=service)
    enqueue = AsyncMock()
    monkeypatch.setattr(usage_tasks, "get_worker_db_context", context)
    monkeypatch.setattr(usage_tasks, "UsageService", built)
    monkeypatch.setattr(usage_tasks, "enqueue", enqueue)

    assert await usage_tasks.aggregate_resource_last_uses() == 3
    built.assert_called_once_with(session)
    service.aggregate.assert_awaited_once_with()
    enqueue.assert_awaited_once_with(
        session, PLAN_HOUSEKEEPING, Tick(scheduled_for=datetime(2026, 12, 1, tzinfo=UTC))
    )


async def test_a_failed_pass_queues_no_housekeeping(monkeypatch: pytest.MonkeyPatch) -> None:
    @asynccontextmanager
    async def context():
        yield MagicMock()

    service = MagicMock()
    service.aggregate = AsyncMock(side_effect=RuntimeError("database went away"))
    enqueue = AsyncMock()
    monkeypatch.setattr(usage_tasks, "get_worker_db_context", context)
    monkeypatch.setattr(usage_tasks, "UsageService", MagicMock(return_value=service))
    monkeypatch.setattr(usage_tasks, "enqueue", enqueue)

    with pytest.raises(RuntimeError):
        await usage_tasks.aggregate_resource_last_uses()
    enqueue.assert_not_awaited()
