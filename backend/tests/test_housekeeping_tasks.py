"""The nightly housekeeping jobs as the worker runs them: one plan, one pass per organization."""

from contextlib import asynccontextmanager
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.services.housekeeping import ComputeResult, RevocationResult
from app.worker.jobs import COMPUTE_HOUSEKEEPING, ComputeHousekeeping, Tick
from app.worker.tasks import housekeeping_tasks

pytestmark = pytest.mark.anyio

THROUGH = datetime(2026, 12, 2, 3, 0, tzinfo=UTC)


def _session(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    session = MagicMock()

    @asynccontextmanager
    async def context():
        yield session

    monkeypatch.setattr(housekeeping_tasks, "get_worker_db_context", context)
    return session


async def test_the_plan_queues_one_pass_per_organization_keyed_by_the_day(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _session(monkeypatch)
    first, second = uuid4(), uuid4()
    monkeypatch.setattr(
        housekeeping_tasks.organization_repo, "list_ids", AsyncMock(return_value=[first, second])
    )
    enqueue = AsyncMock(side_effect=[uuid4(), None])
    monkeypatch.setattr(housekeeping_tasks, "enqueue", enqueue)

    assert await housekeeping_tasks.plan_housekeeping(Tick(scheduled_for=THROUGH)) == 1

    calls = enqueue.await_args_list
    assert [call.args[0] for call in calls] == [session, session]
    assert all(call.args[1] is COMPUTE_HOUSEKEEPING for call in calls)
    assert calls[0].args[2] == ComputeHousekeeping(organization_id=first, as_of=THROUGH)
    assert calls[0].kwargs["dedupe_key"] == f"housekeeping:{first}:2026-12-02"
    assert calls[1].kwargs["organization_id"] == second


async def test_one_pass_computes_its_organization_in_its_own_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _session(monkeypatch)
    service = MagicMock()
    service.compute = AsyncMock(return_value=ComputeResult(opened=2, refreshed=1, closed=3))
    built = MagicMock(return_value=service)
    monkeypatch.setattr(housekeeping_tasks, "HousekeepingService", built)
    policy = MagicMock()
    policy.apply = AsyncMock(return_value=RevocationResult(warned=1, revoked=0))
    monkeypatch.setattr(
        housekeeping_tasks, "ApiKeyRevocationPolicy", MagicMock(return_value=policy)
    )
    organization_id = uuid4()

    opened = await housekeeping_tasks.compute_housekeeping(
        ComputeHousekeeping(organization_id=organization_id, as_of=THROUGH)
    )

    assert opened == 2
    built.assert_called_once_with(session)
    service.compute.assert_awaited_once_with(organization_id, now=THROUGH)
    policy.apply.assert_awaited_once_with(organization_id, now=THROUGH)
