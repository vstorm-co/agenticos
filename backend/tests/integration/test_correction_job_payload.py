"""A lesson from a person's edit against a real database: their text goes when the job ends (#3959)."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.background_job import BackgroundJob
from app.repositories import background_job as jobs
from app.worker.jobs import LEARN_FROM_CORRECTION

pytestmark = pytest.mark.anyio


def _lesson(org: object, *, status: str) -> BackgroundJob:
    return BackgroundJob(
        kind=LEARN_FROM_CORRECTION.kind,
        organization_id=org,
        pool="agent",
        status=status,
        attempts=1,
        max_attempts=1,
        lease_until=datetime.now(UTC) - timedelta(seconds=1),
        payload={
            "organization_id": str(org),
            "user_id": str(uuid4()),
            "conversation_id": str(uuid4()),
            "tool_call_id": "call-1",
            "version": 0,
            "field": 0,
            "text": "Hi Anna, the contract is attached.",
        },
    )


@pytest.mark.parametrize("ending", ["complete", "fail", "bury", "cancel", "rescue"])
async def test_a_finished_lesson_blanks_the_edited_text_and_keeps_where_it_was(
    db: AsyncSession, ending: str
) -> None:
    org = uuid4()
    row = _lesson(org, status="queued" if ending == "cancel" else "running")
    db.add(row)
    await db.flush()
    match ending:
        case "complete":
            assert await jobs.complete(db, row.id, fence=1)
        case "fail":
            await jobs.fail(db, row.id, fence=1, error="failed", retry_in=timedelta())
        case "bury":
            assert await jobs.bury(db, row.id, fence=1, error="invalid")
        case "cancel":
            assert await jobs.cancel_queued(db, row.id)
        case _:
            rescued = await jobs.rescue_expired(db, retry_in=timedelta())
            assert any(job.id == row.id for job in rescued)
    await db.refresh(row)

    assert row.status in {"succeeded", "dead", "cancelled"}
    assert row.payload["text"] == ""
    assert row.payload["tool_call_id"] == "call-1"


async def test_a_lesson_that_will_try_again_keeps_the_text(db: AsyncSession) -> None:
    row = _lesson(uuid4(), status="running")
    row.max_attempts = 3
    db.add(row)
    await db.flush()
    await jobs.fail(db, row.id, fence=1, error="failed", retry_in=timedelta(seconds=30))
    await db.refresh(row)
    assert row.payload["text"] == "Hi Anna, the contract is attached."
