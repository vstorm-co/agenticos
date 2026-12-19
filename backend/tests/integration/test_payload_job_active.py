"""Whether a job naming a payload value is still outstanding, against the real queue.

The stranded-run sweep leaves a web chat run alone while the continuation its
decision queued may still move it, and ends it only once that job has finished.
"""

from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.organization import Organization
from app.db.models.user import User
from app.repositories import background_job as job_repo

pytestmark = pytest.mark.anyio

KIND = "continue-web-chat"


async def _organization(db: AsyncSession) -> UUID:
    founder = User(id=uuid4(), email=f"{uuid4().hex}@x.test", hashed_password="x")
    db.add(founder)
    await db.flush()
    org = Organization(
        id=uuid4(), name="Acme", slug=f"acme-{uuid4().hex[:8]}", created_by_user_id=founder.id
    )
    db.add(org)
    await db.flush()
    return org.id


async def _queue(db: AsyncSession, org_id: UUID, run_id: UUID) -> UUID:
    job_id = await job_repo.add(
        db,
        kind=KIND,
        pool="agent",
        payload={"run_id": str(run_id)},
        max_attempts=2,
        priority=1,
        organization_id=org_id,
    )
    assert job_id is not None
    return job_id


async def _active(db: AsyncSession, org_id: UUID, run_id: UUID) -> bool | None:
    return await job_repo.payload_job_active(
        db, kind=KIND, organization_id=org_id, payload_key="run_id", payload_value=run_id
    )


async def test_no_job_answers_none(db: AsyncSession) -> None:
    assert await _active(db, await _organization(db), uuid4()) is None


async def test_a_queued_and_then_running_job_is_active(db: AsyncSession) -> None:
    org_id, run_id = await _organization(db), uuid4()
    await _queue(db, org_id, run_id)
    assert await _active(db, org_id, run_id) is True

    claimed = await job_repo.claim(db, pool="agent", worker_id="w", lease=timedelta(minutes=5))
    assert claimed is not None
    assert await _active(db, org_id, run_id) is True


async def test_a_finished_job_is_not_active(db: AsyncSession) -> None:
    org_id, run_id = await _organization(db), uuid4()
    job_id = await _queue(db, org_id, run_id)
    claimed = await job_repo.claim(db, pool="agent", worker_id="w", lease=timedelta(minutes=5))
    assert claimed is not None
    assert await job_repo.complete(db, job_id, fence=claimed.attempts)

    assert await _active(db, org_id, run_id) is False


async def test_another_runs_or_organizations_job_does_not_count(db: AsyncSession) -> None:
    org_id, other_org, run_id = await _organization(db), await _organization(db), uuid4()
    await _queue(db, org_id, uuid4())
    await _queue(db, other_org, run_id)

    assert await _active(db, org_id, run_id) is None


async def test_a_dedupe_key_is_active_while_its_job_is_queued_or_running(db: AsyncSession) -> None:
    org_id = await _organization(db)
    key = f"fill-column:{uuid4()}"
    assert not await job_repo.active_for_dedupe_key(db, key)
    job_id = await job_repo.add(
        db,
        kind=KIND,
        pool="agent",
        payload={},
        max_attempts=2,
        priority=1,
        organization_id=org_id,
        dedupe_key=key,
    )
    assert job_id is not None
    assert await job_repo.active_for_dedupe_key(db, key)
    claimed = await job_repo.claim(db, pool="agent", worker_id="w", lease=timedelta(minutes=5))
    assert claimed is not None and await job_repo.active_for_dedupe_key(db, key)
    assert await job_repo.complete(db, job_id, fence=claimed.attempts)
    assert not await job_repo.active_for_dedupe_key(db, key)
