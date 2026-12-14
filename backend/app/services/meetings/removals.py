"""Removing a meeting's audio files, after the request that deleted them (#2093).

A delete takes the rows in its own transaction and queues the files' removal,
which runs once it commits and can fail. `MeetingFileRemoval` keeps how that
went where the member sees it: still removing, done, or failed and why.
`MeetingFileRemovalService.retry` tries a failed one again.
"""

import logging
from collections.abc import Callable, Sequence
from contextlib import AbstractAsyncContextManager
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, NotFoundError
from app.core.permissions import AuthContext
from app.db.models.meeting import FileRemovalStatus, Meeting, MeetingFileRemoval
from app.db.session import get_worker_db_context
from app.repositories import meeting_repo
from app.services.background_jobs import enqueue
from app.services.file_storage import BaseFileStorage, get_file_storage
from app.services.meetings.transcripts import audio_prefix
from app.worker.jobs import REMOVE_MEETING_FILES, RemoveMeetingFiles

logger = logging.getLogger(__name__)

type SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]
type StorageFactory = Callable[[], BaseFileStorage]

# How long a finished removal is kept, for a page that was following it.
FINISHED_KEPT = timedelta(days=1)
STORAGE_ERROR = "The file storage refused to remove the files"
LOST_ERROR = "The removal stopped before it finished"


async def queue_file_removal(
    db: AsyncSession, meeting: Meeting, *, whole: bool
) -> MeetingFileRemoval:
    """Remove the meeting's audio files once this transaction commits, and record how it goes."""
    removal = await meeting_repo.add_file_removal(db, meeting, whole=whole)
    await _enqueue(db, removal)
    return removal


async def _enqueue(db: AsyncSession, removal: MeetingFileRemoval) -> None:
    await enqueue(
        db,
        REMOVE_MEETING_FILES,
        RemoveMeetingFiles(organization_id=removal.organization_id, removal_id=removal.id),
        organization_id=removal.organization_id,
    )


async def remove_files(
    payload: RemoveMeetingFiles,
    *,
    sessions: SessionFactory = get_worker_db_context,
    storage: StorageFactory = get_file_storage,
) -> None:
    """The job: remove the files, then mark the removal done.

    A refusal is recorded on the removal and raised, so the queue tries again;
    the last attempt's failure is settled by `settle_lost_removal`.
    """
    async with sessions() as db:
        removal = await meeting_repo.get_file_removal(
            db, payload.removal_id, organization_id=payload.organization_id
        )
        if removal is None or removal.status != FileRemovalStatus.REMOVING:
            return
        prefix = audio_prefix(removal.organization_id, removal.meeting_id)
    try:
        await storage().delete_prefix(prefix)
    except Exception:
        logger.warning(
            "meeting_files_not_removed",
            extra={"removal_id": str(payload.removal_id)},
            exc_info=True,
        )
        await _settle(payload, sessions, status=FileRemovalStatus.REMOVING, error=STORAGE_ERROR)
        raise
    await _settle(payload, sessions, status=FileRemovalStatus.DONE, error=None)


async def settle_lost_removal(
    payload: RemoveMeetingFiles, reason: str, *, sessions: SessionFactory = get_worker_db_context
) -> None:
    """A removal whose job ended for good: it failed, with the last refusal or this reason."""
    logger.warning(
        "meeting_file_removal_lost", extra={"removal_id": str(payload.removal_id), "why": reason}
    )
    await _settle(payload, sessions, status=FileRemovalStatus.FAILED, error=None)


async def _settle(
    payload: RemoveMeetingFiles,
    sessions: SessionFactory,
    *,
    status: FileRemovalStatus,
    error: str | None,
) -> None:
    """Record how an attempt went on a removal still under way; one already settled stays."""
    async with sessions() as db:
        removal = await meeting_repo.get_file_removal(
            db, payload.removal_id, organization_id=payload.organization_id, lock=True
        )
        if removal is None or removal.status != FileRemovalStatus.REMOVING:
            return
        removal.status = status
        if status == FileRemovalStatus.DONE:
            removal.error = None
            removal.finished_at = datetime.now(UTC)
        elif status == FileRemovalStatus.FAILED:
            removal.error = removal.error or LOST_ERROR
        else:
            removal.error = error


async def forget_finished_removals(*, sessions: SessionFactory = get_worker_db_context) -> None:
    """Delete the removals that finished more than a day ago."""
    async with sessions() as db:
        await meeting_repo.delete_finished_file_removals(
            db, before=datetime.now(UTC) - FINISHED_KEPT
        )


class MeetingFileRemovalService:
    """A member's own file removals: which have not finished, and trying a failed one again."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def unfinished(self, ctx: AuthContext) -> Sequence[MeetingFileRemoval]:
        """The member's removals still under way or failed, newest first."""
        if ctx.user_id is None:
            return []
        return await meeting_repo.unfinished_file_removals(
            self.db, organization_id=ctx.organization_id, user_id=ctx.user_id
        )

    async def get(self, ctx: AuthContext, removal_id: UUID) -> MeetingFileRemoval:
        """One of the member's removals.

        Raises:
            NotFoundError: There is no such removal of theirs.
        """
        return await self._own(ctx, removal_id, lock=False)

    async def retry(self, ctx: AuthContext, removal_id: UUID) -> MeetingFileRemoval:
        """Try a failed removal again.

        Raises:
            NotFoundError: There is no such removal of theirs.
            ConflictError: It has not failed: it is still under way or done.
        """
        removal = await self._own(ctx, removal_id, lock=True)
        if removal.status != FileRemovalStatus.FAILED:
            raise ConflictError(
                message="Only a removal that failed can be tried again",
                details={"removal_id": str(removal_id), "status": removal.status},
            )
        removal.status = FileRemovalStatus.REMOVING
        removal.error = None
        await _enqueue(self.db, removal)
        await self.db.flush()
        return removal

    async def _own(self, ctx: AuthContext, removal_id: UUID, *, lock: bool) -> MeetingFileRemoval:
        removal = await meeting_repo.get_file_removal(
            self.db, removal_id, organization_id=ctx.organization_id, lock=lock
        )
        if removal is None or removal.user_id != ctx.user_id:
            raise NotFoundError(
                message="No such file removal", details={"removal_id": str(removal_id)}
            )
        return removal
