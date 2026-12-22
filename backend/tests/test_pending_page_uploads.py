"""Public staging is bounded by page, distinct from a publisher's member files."""

from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.agent_embed import AgentEmbed
from app.repositories import chat_file_repo
from app.worker import jobs
from app.worker.handlers import production
from app.worker.schedules import SCHEDULES
from app.worker.tasks import teardown_tasks

pytestmark = pytest.mark.anyio


async def test_count_requires_an_active_page_under_lock() -> None:
    db = MagicMock(spec=AsyncSession)
    page = AgentEmbed(id=uuid4(), organization_id=uuid4(), owner_user_id=uuid4())
    db.scalar.return_value = None
    assert await chat_file_repo.pending_page_uploads(db, page) is None
    db.execute.assert_not_awaited()
    db.scalar.return_value = page.id
    db.execute.return_value = MagicMock()
    db.execute.return_value.one.return_value = (1, 12)
    assert await chat_file_repo.pending_page_uploads(db, page) == (1, 12)
    assert "FOR UPDATE" in str(db.scalar.await_args.args[0])


@pytest.mark.parametrize("paths", [[], ["a", "b"]])
async def test_sweep_claims_old_files_and_queues_durable_cleanup(paths: list[str]) -> None:
    db = MagicMock(spec=AsyncSession)
    db.scalars.return_value = iter(paths)

    @asynccontextmanager
    async def context():
        yield db

    start = datetime.now(UTC)
    with (
        patch("app.db.session.get_worker_db_context", context),
        patch.object(teardown_tasks, "queue_external_state_cleanup", new=AsyncMock()) as queued,
        patch.object(
            chat_file_repo, "expire_page_uploads", wraps=chat_file_repo.expire_page_uploads
        ) as claim,
    ):
        result = await teardown_tasks.sweep_page_uploads()
    assert result == {"removed": len(paths)}
    assert claim.await_args is not None
    assert start <= claim.await_args.kwargs["cutoff"] + timedelta(days=1) <= datetime.now(UTC)
    if paths:
        queued.assert_awaited_once_with(db, [], [], required_paths=paths)
    else:
        queued.assert_not_awaited()
    [tick] = [s for s in SCHEDULES if s.task is jobs.SWEEP_PAGE_UPLOADS]
    assert tick.every == timedelta(hours=1)
    assert jobs.SWEEP_PAGE_UPLOADS.kind in production()
