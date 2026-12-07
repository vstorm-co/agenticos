"""A source's newest run on its base's list, and the backstop for a log nothing settled.

`settle_lost_source_sync` closes the log of a job that ends for good, so a
`running` log is normally a live run. `sync_run_live` is the backstop for one
nothing settled: a `running` log older than any run could last, counted from
when it was queued, is not reported as running.
"""

import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.db.models.sync_log import SyncLog
from app.db.models.sync_source import SyncSource
from app.repositories import sync_log as sync_log_repo
from app.repositories.sync_log import NewestRun
from app.services.rag_sync import SYNC_RUN_CEILING, sync_run_live
from app.services.sync_source import SyncSourceService
from app.worker.jobs import SYNC_COLLECTION, SYNC_SOURCE

pytestmark = pytest.mark.anyio


def _now() -> datetime:
    """Read per test: a shard imports this module minutes before its tests run."""
    return datetime.now(UTC)


def _source(last: str | None = "done") -> SyncSource:
    return SyncSource(
        id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        name="drive",
        connector_type="gdrive",
        collection_name="docs",
        config={},
        sync_mode="new_only",
        is_active=True,
        last_sync_status=last,
    )


async def _listing(
    monkeypatch: pytest.MonkeyPatch, sources: list[SyncSource], newest: dict
) -> list[tuple[str | None, str | None]]:
    read = AsyncMock(return_value=newest)
    monkeypatch.setattr(sync_log_repo, "newest_by_source", read)
    listing = await SyncSourceService(MagicMock()).as_kb_list(sources, scope=MagicMock())
    read.assert_awaited_once()
    assert read.await_args.kwargs["sync_source_ids"] == [s.id for s in sources]
    return [(item.last_run_status, item.last_run_error) for item in listing.items]


class TestTheNewestRunOnTheList:
    async def test_a_run_in_progress_is_reported_over_the_last_result(self, monkeypatch) -> None:
        source = _source("done")
        newest = {source.id: NewestRun("running", _now(), None)}

        assert await _listing(monkeypatch, [source], newest) == [("running", None)]

    async def test_a_finished_newest_run_is_reported_with_its_reason(self, monkeypatch) -> None:
        """A run refused before it started writes only its log, not `last_error`."""
        done, failed = _source(), _source()
        newest = {
            done.id: NewestRun("done", _now(), None),
            failed.id: NewestRun("error", _now() - SYNC_RUN_CEILING * 2, "Another sync is running"),
        }

        assert await _listing(monkeypatch, [done, failed], newest) == [
            ("done", None),
            ("error", "Another sync is running"),
        ]

    async def test_a_source_with_no_run_reports_none(self, monkeypatch) -> None:
        assert await _listing(monkeypatch, [_source()], {}) == [(None, None)]

    async def test_a_running_log_nothing_settled_is_no_run(self, monkeypatch) -> None:
        young, dead = _source(), _source()
        newest = {
            young.id: NewestRun("running", _now() - SYNC_RUN_CEILING + timedelta(minutes=5), None),
            dead.id: NewestRun("running", _now() - SYNC_RUN_CEILING - timedelta(minutes=5), None),
        }

        assert await _listing(monkeypatch, [young, dead], newest) == [
            ("running", None),
            (None, None),
        ]

    async def test_an_empty_list_reads_nothing(self) -> None:
        assert (
            await sync_log_repo.newest_by_source(MagicMock(), scope=MagicMock(), sync_source_ids=[])
            == {}
        )


class TestTheBackstop:
    def test_the_ceiling_outlasts_every_attempt_of_either_sync_job_with_margin(self) -> None:
        """Counted from the queueing, so a live run's backoff and lease expiry need room."""
        for task in (SYNC_SOURCE, SYNC_COLLECTION):
            assert task.timeout * task.max_attempts + timedelta(hours=1) <= SYNC_RUN_CEILING

    def test_only_a_running_log_within_the_ceiling_is_live(self) -> None:
        assert sync_run_live("running", _now() - timedelta(hours=1))
        assert not sync_run_live("running", _now() - SYNC_RUN_CEILING - timedelta(minutes=1))
        assert not sync_run_live("done", _now())

    async def test_the_history_says_which_run_is_live(self, monkeypatch) -> None:
        def log(status: str, started_at: datetime) -> SyncLog:
            return SyncLog(
                id=uuid.uuid4(),
                source="gdrive",
                collection_name="docs",
                status=status,
                mode="full",
                total_files=0,
                ingested=0,
                updated=0,
                skipped=0,
                failed=0,
                removed=0,
                started_at=started_at,
            )

        logs = [
            log("running", _now()),
            log("running", _now() - SYNC_RUN_CEILING * 2),
            log("done", _now()),
        ]
        monkeypatch.setattr(sync_log_repo, "get_all", AsyncMock(return_value=logs))
        monkeypatch.setattr(sync_log_repo, "count_all", AsyncMock(return_value=3))

        history = await SyncSourceService(MagicMock()).list_logs(uuid.uuid4(), scope=MagicMock())

        assert [item.live for item in history.items] == [True, False, False]
