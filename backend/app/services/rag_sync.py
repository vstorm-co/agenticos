"""RAG sync service."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, NotFoundError
from app.db.models.sync_log import SyncLog
from app.repositories import knowledge_base as knowledge_base_repo
from app.repositories import sync_log_repo
from app.repositories.sync_log import SyncLogScope
from app.schemas.rag import RAGSyncLogItem, RAGSyncLogList
from app.services.background_jobs import enqueue
from app.worker.jobs import SYNC_COLLECTION, SYNC_SOURCE, SyncCollection

# How long a sync log may stay `running` and still be a live run. A backstop for
# a log nothing settled: `settle_lost_source_sync` closes the log of a job that
# ends for good. `started_at` is when the run was queued, not when a worker
# claimed it, so on top of every attempt at its timeout an hour is left for
# the queue, the retry backoff and a lost lease.
SYNC_RUN_CEILING = max(
    task.timeout * task.max_attempts for task in (SYNC_SOURCE, SYNC_COLLECTION)
) + timedelta(hours=1)


def sync_run_live(status: str, started_at: datetime) -> bool:
    """Whether a sync log is a run still under way, so worth reading again."""
    return status == "running" and started_at >= datetime.now(UTC) - SYNC_RUN_CEILING


def as_log_item(log: SyncLog) -> RAGSyncLogItem:
    """One sync log as the API reports it.

    Built field by field rather than with `model_validate`, which raised on
    every row: the schema's `id` is a string and the column is a `UUID`, so
    `GET /rag/sync/logs` answered 500 for any organization that had ever
    synced anything.
    """
    return RAGSyncLogItem(
        id=str(log.id),
        source=log.source,
        collection_name=log.collection_name,
        status=log.status,
        mode=log.mode,
        total_files=log.total_files,
        ingested=log.ingested,
        updated=log.updated,
        skipped=log.skipped,
        failed=log.failed,
        removed=log.removed,
        error_message=log.error_message,
        started_at=log.started_at.isoformat(),
        completed_at=log.completed_at.isoformat() if log.completed_at else None,
        live=sync_run_live(log.status, log.started_at),
    )


class RAGSyncService:
    """Service for RAG sync operation management."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def list_sync_logs(
        self,
        *,
        scope: SyncLogScope,
        limit: int = 20,
    ) -> RAGSyncLogList:
        """Return up to `limit` sync log entries ordered newest-first.

        `scope` is required and has no default: the caller has already decided
        which runs it may report on (`CollectionAccessService
        .readable_sync_log_scope`), and "all of them" must not be reachable by
        omission. The caller also chooses `limit` - no server-side cap beyond
        `limit` is applied.
        """
        logs = await sync_log_repo.get_all(self.db, scope=scope, limit=limit)
        return RAGSyncLogList(items=[as_log_item(log) for log in logs], total=len(logs))

    async def get_sync_log(self, sync_id: str) -> SyncLog:
        """Get a sync log by ID.

        Raises:
            NotFoundError: If sync log does not exist.
        """
        log = await sync_log_repo.get_by_id(self.db, UUID(sync_id))
        if not log:
            raise NotFoundError(
                message="Sync log not found",
                details={"sync_id": sync_id},
            )
        return log

    async def create_sync_log(
        self,
        *,
        source: str,
        collection_name: str,
        mode: str,
        knowledge_base_id: UUID | None = None,
        organization_id: UUID | None = None,
    ) -> SyncLog:
        """Create a new sync log entry with a proven target, when known."""
        target = (
            None
            if knowledge_base_id is None
            else await knowledge_base_repo.get_by_id(self.db, knowledge_base_id)
        )
        return await sync_log_repo.create(
            self.db,
            organization_id=organization_id
            if organization_id is not None
            else (None if target is None else target.organization_id),
            knowledge_base_id=knowledge_base_id,
            source=source,
            collection_name=collection_name,
            mode=mode,
        )

    async def start_local_sync(
        self,
        *,
        collection_name: str,
        mode: str,
        path: str,
        knowledge_base_id: UUID | None = None,
        organization_id: UUID | None = None,
    ) -> SyncLog:
        """Persist a sync log and dispatch the local-sync task on the configured backend.

        `knowledge_base_id` is the base the route resolved and authorized for this
        collection; the flow reads its tenant so the synced rows are stamped and
        scoped to it rather than written untagged into an org-backed table (#1684).
        """
        sync_log = await self.create_sync_log(
            source="local",
            collection_name=collection_name,
            mode=mode,
            knowledge_base_id=knowledge_base_id,
            organization_id=organization_id,
        )
        # The job reads this sync log by id on its own session, and commits with it
        # (#417).
        await enqueue(
            self.db,
            SYNC_COLLECTION,
            SyncCollection(
                sync_log_id=sync_log.id,
                source="local",
                collection_name=collection_name,
                mode=mode,
                path=path,
                knowledge_base_id=knowledge_base_id,
            ),
        )
        return sync_log

    async def complete_sync(
        self,
        sync_id: str,
        *,
        status: str,
        total_files: int = 0,
        ingested: int = 0,
        updated: int = 0,
        skipped: int = 0,
        failed: int = 0,
        removed: int = 0,
        error_message: str | None = None,
        expected_status: str = "running",
    ) -> SyncLog | None:
        """Mark a sync operation as completed (done or error).

        Only out of `expected_status`, `running` unless the caller says otherwise,
        and `None` when the log has another status: a run cancelled meanwhile
        keeps `cancelled`. A cancelled run records its counts with
        `status="cancelled", expected_status="cancelled"`.

        Returns the updated row rather than `None`, so a caller in
        `rag_tasks.py` that needs `started_at` or `triggered_by_user_id` for
        the whole-attempt notification write (#1598) reads them off what this
        already computed, instead of a second fetch. `RAGSyncService` itself
        stays what it always was - it writes no notification of its own; the
        design doc's own rule is that hooking this service (and
        `SyncSourceService`) as an independent producer double-fires, since
        both are called for the same outcome at some call sites.
        """
        log = await self.get_sync_log(sync_id)
        return await sync_log_repo.update_status(
            self.db,
            log.id,
            status=status,
            total_files=total_files,
            ingested=ingested,
            updated=updated,
            skipped=skipped,
            failed=failed,
            removed=removed,
            error_message=error_message,
            completed_at=datetime.now(UTC),
            expected_status=expected_status,
        )

    async def cancel_sync(self, sync_id: str) -> SyncLog:
        """Cancel a running sync operation.

        Raises:
            NotFoundError: If sync log does not exist.
            BadRequestError: If sync is not in 'running' state.
        """
        log = await self.get_sync_log(sync_id)
        if log.status != "running":
            raise BadRequestError(
                message="Sync is not in running state",
                details={"sync_id": sync_id, "current_status": log.status},
            )
        cancelled = await sync_log_repo.update_status(
            self.db,
            log.id,
            status="cancelled",
            completed_at=datetime.now(UTC),
            # A run that finished between the check above and here keeps its outcome.
            expected_status="running",
        )
        if cancelled is None:
            raise BadRequestError(
                message="Sync is not in running state",
                details={"sync_id": sync_id},
            )
        return cancelled
