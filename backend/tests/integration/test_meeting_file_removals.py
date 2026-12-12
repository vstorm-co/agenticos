"""Removing a deleted meeting's audio files, and telling its owner how it went (#2093)."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, NotFoundError
from app.core.permissions import AuthContext
from app.db.models.background_job import BackgroundJob
from app.db.models.meeting import Meeting, MeetingFileRemoval, MeetingShare
from app.schemas.meeting import MeetingErase
from app.services.meetings.records import MeetingRecordService
from app.services.meetings.removals import (
    LOST_ERROR,
    STORAGE_ERROR,
    MeetingFileRemovalService,
    forget_finished_removals,
    remove_files,
    settle_lost_removal,
)
from app.services.meetings.service import MeetingService
from app.services.meetings.transcripts import audio_prefix
from app.worker.jobs import REMOVE_MEETING_FILES, RemoveMeetingFiles
from tests.integration.test_meeting_audio import FakeStorage
from tests.integration.test_meetings import join, make_world, second_member, sessions

pytestmark = [pytest.mark.anyio, pytest.mark.security]


@pytest.fixture
async def world(db, monkeypatch):
    return await make_world(db, monkeypatch)


async def deleted(db: AsyncSession, ctx: AuthContext) -> tuple[Meeting, MeetingFileRemoval]:
    meeting = await join(db, ctx)
    meeting.status = "ended"
    await db.flush()
    removal = await MeetingService(db).delete(meeting)
    # The job reads in sessions of its own, which see only what was committed.
    await db.commit()
    return meeting, removal


def payload(removal: MeetingFileRemoval) -> RemoveMeetingFiles:
    return RemoveMeetingFiles(organization_id=removal.organization_id, removal_id=removal.id)


async def reread(db: AsyncSession, removal: MeetingFileRemoval) -> MeetingFileRemoval:
    await db.refresh(removal)
    return removal


async def queued(db: AsyncSession) -> list[str]:
    jobs = await db.scalars(
        select(BackgroundJob.payload).where(BackgroundJob.kind == REMOVE_MEETING_FILES.kind)
    )
    return [str(job["removal_id"]) for job in jobs.all()]


class TestTheJob:
    async def test_the_files_go_and_only_then_the_removal_is_done(self, db, world):
        meeting, removal = await deleted(db, world.ctx)
        prefix = audio_prefix(meeting.organization_id, meeting.id)
        storage = FakeStorage(files={f"{prefix}/1.webm": b"a", "elsewhere/2.webm": b"b"})
        assert removal.status == "removing"

        await remove_files(payload(removal), sessions=sessions(db), storage=storage)

        removal = await reread(db, removal)
        assert (removal.status, removal.error) == ("done", None)
        assert removal.finished_at is not None
        assert list(storage.files) == ["elsewhere/2.webm"]

    async def test_a_refusal_is_recorded_and_raised_for_another_attempt(self, db, world):
        _, removal = await deleted(db, world.ctx)
        storage = FakeStorage(refuse_prefix=True)

        with pytest.raises(OSError, match="bucket unreachable"):
            await remove_files(payload(removal), sessions=sessions(db), storage=storage)

        removal = await reread(db, removal)
        assert (removal.status, removal.error, removal.finished_at) == (
            "removing",
            STORAGE_ERROR,
            None,
        )

    async def test_the_last_attempt_lost_is_a_failure_that_keeps_the_refusal(self, db, world):
        _, refused = await deleted(db, world.ctx)
        _, lost = await deleted(db, world.ctx)
        refused.error = STORAGE_ERROR
        await db.commit()

        await settle_lost_removal(payload(refused), "died", sessions=sessions(db))
        await settle_lost_removal(payload(lost), "timed out", sessions=sessions(db))

        assert (await reread(db, refused)).error == STORAGE_ERROR
        lost = await reread(db, lost)
        assert (lost.status, lost.error) == ("failed", LOST_ERROR)

    async def test_a_removal_already_settled_is_left_as_it_is(self, db, world):
        _, removal = await deleted(db, world.ctx)
        removal.status = "failed"
        removal.error = LOST_ERROR
        await db.commit()
        storage = FakeStorage(refuse_prefix=True)

        await remove_files(payload(removal), sessions=sessions(db), storage=storage)
        await settle_lost_removal(payload(removal), "again", sessions=sessions(db))

        assert (await reread(db, removal)).status == "failed"

    async def test_a_finished_removal_is_forgotten_after_a_day(self, db, world):
        _, old = await deleted(db, world.ctx)
        _, recent = await deleted(db, world.ctx)
        _, failed = await deleted(db, world.ctx)
        now = datetime.now(UTC)
        old.status, old.finished_at = "done", now - timedelta(days=2)
        recent.status, recent.finished_at = "done", now - timedelta(hours=1)
        failed.status = "failed"
        await db.commit()
        old_id = old.id

        await forget_finished_removals(sessions=sessions(db))

        db.expunge_all()
        remaining = set((await db.scalars(select(MeetingFileRemoval.id))).all())
        assert remaining == {recent.id, failed.id}
        assert old_id not in remaining


class TestTheOwner:
    async def test_they_see_what_has_not_finished_newest_first(self, db, world):
        _, first = await deleted(db, world.ctx)
        _, done = await deleted(db, world.ctx)
        _, failed = await deleted(db, world.ctx)
        first.created_at = datetime.now(UTC) - timedelta(minutes=5)
        done.status = "done"
        failed.status = "failed"
        other = await second_member(db, world.ctx)
        await deleted(db, other)
        await db.flush()

        service = MeetingFileRemovalService(db)

        assert [row.id for row in await service.unfinished(world.ctx)] == [failed.id, first.id]
        nobody = AuthContext(user_id=None, organization_id=world.ctx.organization_id, role="")
        assert await service.unfinished(nobody) == []

    async def test_a_failed_removal_is_tried_again_and_only_a_failed_one(self, db, world):
        _, removal = await deleted(db, world.ctx)
        service = MeetingFileRemovalService(db)

        with pytest.raises(ConflictError):
            await service.retry(world.ctx, removal.id)
        removal.status, removal.error = "failed", LOST_ERROR
        await db.flush()

        again = await service.retry(world.ctx, removal.id)

        assert (again.status, again.error) == ("removing", None)
        assert await queued(db) == [str(removal.id), str(removal.id)]

    async def test_another_member_never_reads_or_retries_it(self, db, world):
        _, removal = await deleted(db, world.ctx)
        other = await second_member(db, world.ctx)
        service = MeetingFileRemovalService(db)

        assert (await service.get(world.ctx, removal.id)).id == removal.id
        with pytest.raises(NotFoundError):
            await service.get(other, removal.id)
        with pytest.raises(NotFoundError):
            await service.retry(other, removal.id)


class TestTheMeetingPage:
    async def test_the_owner_follows_an_erased_recording_s_files_and_a_reader_does_not(
        self, db, world
    ):
        meeting = await join(db, world.ctx)
        meeting.status = "ended"
        meeting.audio_segments = 1
        await db.flush()
        reader = await second_member(db, world.ctx)
        db.add(MeetingShare(meeting_id=meeting.id, user_id=reader.user_id))
        await MeetingService(db).erase(meeting, MeetingErase(audio=True))
        records = MeetingRecordService(db)

        mine = await records.detail(world.ctx, meeting)
        theirs = await records.detail(reader, meeting)

        assert mine.file_removal is not None
        assert (mine.file_removal.whole, mine.file_removal.status) == (False, "removing")
        assert theirs.file_removal is None

    async def test_a_removal_finished_more_than_a_day_ago_is_no_longer_shown(self, db, world):
        meeting = await join(db, world.ctx)
        meeting.status = "ended"
        await db.flush()
        await MeetingService(db).erase(meeting, MeetingErase(audio=True))
        removal = (await db.scalars(select(MeetingFileRemoval))).one()
        removal.status, removal.finished_at = "done", datetime.now(UTC) - timedelta(days=2)
        await db.flush()

        assert (await MeetingRecordService(db).detail(world.ctx, meeting)).file_removal is None
