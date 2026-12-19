"""The queued Dropbox grant against a real database: rolled back with its request, blanked when it ends."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError
from app.core.secret_kinds import DropboxAppSecret, seal_secret
from app.core.vault import VaultScope
from app.db.models.background_job import BackgroundJob
from app.repositories import background_job as jobs
from app.services.background_jobs import BackgroundJobService
from app.services.organization_secret import OrganizationSecretService
from app.worker.jobs import RETIRE_DROPBOX_GRANT

pytestmark = [pytest.mark.anyio, pytest.mark.security]


def _sealed(org: object) -> str:
    return seal_secret(
        DropboxAppSecret(
            app_key="key",
            app_secret=SecretStr("app-secret-1"),
            refresh_token=SecretStr("refresh-token-1"),
        ),
        scope=VaultScope.organization(org),  # type: ignore[arg-type]
    ).ciphertext


async def _rows(db: AsyncSession, org: object) -> list[BackgroundJob]:
    result = await db.execute(select(BackgroundJob).where(BackgroundJob.organization_id == org))
    return list(result.scalars())


async def test_a_rolled_back_request_leaves_no_job_and_a_committed_one_leaves_one(
    db: AsyncSession,
) -> None:
    org = uuid4()
    service = OrganizationSecretService(db)
    sealed = _sealed(org)

    async def queue() -> None:
        await service.queue_dropbox_retirement(
            organization_id=org,
            sealed=sealed,
            key_version=1,
            reason="replaced",
            name="Dropbox",
            secret_id=uuid4(),
        )

    nested = await db.begin_nested()
    await queue()
    await nested.rollback()
    assert await _rows(db, org) == []

    await queue()
    [row] = await _rows(db, org)
    assert row.kind == RETIRE_DROPBOX_GRANT.kind
    assert row.payload["sealed"] == sealed


@pytest.mark.parametrize(
    "ending", ["complete", "fail", "bury", "release", "cancel", "cancel_payload", "rescue"]
)
async def test_a_finished_retirement_blanks_the_sealed_grant_and_keeps_the_rest(
    db: AsyncSession, ending: str
) -> None:
    org, secret_id = uuid4(), uuid4()
    row = BackgroundJob(
        kind=RETIRE_DROPBOX_GRANT.kind,
        organization_id=org,
        pool="system",
        status="queued" if ending in {"cancel", "cancel_payload"} else "running",
        attempts=1,
        max_attempts=1,
        lease_until=datetime.now(UTC) - timedelta(seconds=1),
        payload={
            "organization_id": str(org),
            "sealed": "ciphertext",
            "key_version": 1,
            "reason": "replaced",
            "name": "Dropbox",
            "secret_id": str(secret_id),
        },
    )
    db.add(row)
    await db.flush()
    match ending:
        case "complete":
            assert await jobs.complete(db, row.id, fence=1)
        case "fail":
            await jobs.fail(db, row.id, fence=1, error="failed", retry_in=timedelta())
        case "bury":
            assert await jobs.bury(db, row.id, fence=1, error="invalid")
        case "release":
            assert await jobs.release(db, row.id, fence=1) == "dead"
        case "cancel":
            assert await jobs.cancel_queued(db, row.id)
        case "cancel_payload":
            assert (
                await jobs.cancel_queued_for_payload(
                    db,
                    kind=row.kind,
                    organization_id=org,
                    payload_key="secret_id",
                    payload_value=secret_id,
                )
                == 1
            )
        case _:
            rescued = await jobs.rescue_expired(db, retry_in=timedelta())
            assert any(job.id == row.id for job in rescued)
    await db.refresh(row)

    assert row.status in {"succeeded", "dead", "cancelled"}
    assert row.payload["sealed"] == ""
    assert row.payload["name"] == "Dropbox"
    assert row.payload["secret_id"] == str(secret_id)


async def test_a_retrying_attempt_keeps_the_sealed_grant(db: AsyncSession) -> None:
    row = BackgroundJob(
        kind=RETIRE_DROPBOX_GRANT.kind,
        pool="system",
        status="running",
        attempts=1,
        max_attempts=3,
        payload={"sealed": "ciphertext"},
    )
    db.add(row)
    await db.flush()
    await jobs.fail(db, row.id, fence=1, error="failed", retry_in=timedelta(seconds=30))
    await db.refresh(row)

    assert row.status == "queued"
    assert row.payload["sealed"] == "ciphertext"


async def test_a_dead_retirement_cannot_be_retried_from_the_panel(db: AsyncSession) -> None:
    row = BackgroundJob(
        kind=RETIRE_DROPBOX_GRANT.kind,
        pool="system",
        status="dead",
        attempts=5,
        max_attempts=5,
        payload={"sealed": ""},
    )
    db.add(row)
    await db.flush()

    with pytest.raises(BadRequestError) as refused:
        await BackgroundJobService(db).retry(row.id, actor_user_id=uuid4())

    assert refused.value.message == RETIRE_DROPBOX_GRANT.retry_refusal
