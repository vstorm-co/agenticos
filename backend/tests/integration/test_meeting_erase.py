"""Deleting a meeting, or some of it, against real rows (#2093 Q17).

What has to hold is what stays as much as what goes: each part deletes alone, a
job already running cannot write a deleted part back, summary numbers are never
handed out twice, and the decisions a summary kept in memory go with it.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError
from app.db.models.agent import Agent
from app.db.models.agent_run import AgentRun, RunStatus, RunSurface
from app.db.models.background_job import BackgroundJob
from app.db.models.meeting import (
    LIVE_VERSION,
    CalendarJoinStatus,
    FinalPassStatus,
    Meeting,
    MeetingAttachment,
    MeetingAudioSegment,
    MeetingCalendarJoin,
    MeetingCalendarSettings,
    MeetingChatMessage,
    MeetingCorrection,
    MeetingFileRemoval,
    MeetingParticipant,
    MeetingSummary,
    MeetingTaskCandidate,
    MeetingTranscriptLine,
    MeetingTranscriptVersion,
    SummaryOrigin,
    SummaryStatus,
)
from app.db.models.memory_claim import MemoryClaim
from app.db.models.organization import Organization
from app.repositories import meeting_repo, personal_data_repo
from app.schemas.meeting import MeetingErase
from app.services.meetings import MeetingService
from app.services.meetings import transcripts as transcripts_module
from app.services.meetings.records import MeetingRecordService
from app.services.meetings.service import TRANSCRIPT_ERASED_ERROR
from app.services.meetings.transcripts import audio_prefix
from app.services.retention import RetentionService
from app.worker.jobs import CLEANUP_EXTERNAL_STATE, REMOVE_MEETING_FILES
from tests.integration.test_meetings import World, join, make_world

pytestmark = [pytest.mark.anyio, pytest.mark.security]


@pytest.fixture
async def world(db: AsyncSession, monkeypatch) -> World:
    return await make_world(db, monkeypatch)


async def _run(db: AsyncSession, world: World) -> AgentRun:
    agent = Agent(
        organization_id=world.ctx.organization_id,
        name="Notes",
        created_by_user_id=world.ctx.user_id,
        slug=f"a-{uuid.uuid4().hex[:8]}",
    )
    db.add(agent)
    await db.flush()
    run = AgentRun(
        organization_id=world.ctx.organization_id,
        agent_id=agent.id,
        user_id=world.ctx.user_id,
        surface=RunSurface.API.value,
        status=RunStatus.COMPLETED,
    )
    db.add(run)
    await db.flush()
    return run


async def _claim(db: AsyncSession, world: World, *, run_id=None, derived_from=None) -> MemoryClaim:
    claim = MemoryClaim(
        organization_id=world.ctx.organization_id,
        scope_key=f"project:{uuid.uuid4()}",
        statement="We ship on Friday",
        kind="decision",
        origin="agent",
        status="current",
        source_run_id=run_id,
        derived_from=derived_from or [],
    )
    db.add(claim)
    await db.flush()
    return claim


async def ended_meeting(db: AsyncSession, world: World) -> tuple[Meeting, AgentRun]:
    """A meeting the bot left, with something of every part kept about it."""
    meeting = await join(db, world.ctx)
    run = await _run(db, world)
    at = datetime.now(UTC)
    meeting.status = "ended"
    meeting.ended_at = at
    meeting.transcript_lines = 2
    meeting.current_version = 2
    meeting.current_summary = 1
    meeting.last_summary_number = 1
    db.add_all(
        [
            MeetingTranscriptVersion(
                meeting_id=meeting.id, number=2, origin="final", status="ready"
            ),
            MeetingTranscriptLine(
                meeting_id=meeting.id,
                seq=1,
                source="captions",
                speaker="Ann",
                text="Hi",
                spoken_at=at,
            ),
            MeetingTranscriptLine(
                meeting_id=meeting.id,
                version=2,
                seq=1,
                source="stt",
                speaker="Ann",
                text="Hi",
                spoken_at=at,
            ),
            MeetingAudioSegment(
                meeting_id=meeting.id,
                seq=1,
                storage_path="meetings/a.webm",
                mime_type="audio/webm",
                started_at=at,
                duration_ms=60_000,
                bytes=10,
            ),
            MeetingChatMessage(meeting_id=meeting.id, seq=1, text="When?", said_at=at),
            MeetingParticipant(meeting_id=meeting.id, name="Ann", source="calendar"),
            MeetingAttachment(meeting_id=meeting.id, kind="note", title="Agenda", note="1."),
            MeetingSummary(
                meeting_id=meeting.id,
                number=1,
                origin="assistant",
                status="ready",
                body="Agreed.",
                run_id=run.id,
                memory_run_id=run.id,
            ),
            MeetingTaskCandidate(
                meeting_id=meeting.id,
                summary_number=1,
                title="Write notes",
                details="",
                state="proposed",
                clear=True,
            ),
        ]
    )
    for kind in ("line", "speaker", "summary", "title"):
        db.add(
            MeetingCorrection(
                meeting_id=meeting.id,
                user_id=world.ctx.user_id,
                revision=1,
                kind=kind,
                before={},
                after={},
            )
        )
    await db.flush()
    return meeting, run


async def _count(db: AsyncSession, model: type, meeting: Meeting) -> int:
    return (
        await db.scalar(
            select(func.count()).select_from(model).where(model.meeting_id == meeting.id)
        )
        or 0
    )


async def _kinds(db: AsyncSession, meeting: Meeting) -> list[str]:
    rows = await db.scalars(
        select(MeetingCorrection.kind).where(MeetingCorrection.meeting_id == meeting.id)
    )
    return sorted(rows.all())


async def _removals(db: AsyncSession) -> list[tuple[uuid.UUID, bool, str]]:
    """Each file removal queued, with whether the whole meeting went and its status."""
    jobs = await db.scalars(
        select(BackgroundJob.payload).where(BackgroundJob.kind == REMOVE_MEETING_FILES.kind)
    )
    queued = {payload["removal_id"] for payload in jobs.all()}
    rows = (await db.scalars(select(MeetingFileRemoval))).all()
    assert {str(row.id) for row in rows} == queued
    return [(row.meeting_id, row.whole, row.status) for row in rows]


async def _cleanups(db: AsyncSession) -> list[list[str]]:
    rows = await db.scalars(
        select(BackgroundJob.payload).where(BackgroundJob.kind == CLEANUP_EXTERNAL_STATE.kind)
    )
    return [payload.get("prefixes", []) for payload in rows.all()]


class TestErasingParts:
    async def test_the_audio_goes_alone_and_its_files_are_queued_for_removal(self, db, world):
        meeting, _ = await ended_meeting(db, world)

        erased = await MeetingService(db).erase(meeting, MeetingErase(audio=True))

        assert erased.audio_deleted_at is not None
        assert await _count(db, MeetingAudioSegment, meeting) == 0
        assert await _count(db, MeetingTranscriptLine, meeting) == 2
        assert await _removals(db) == [(meeting.id, False, "removing")]

    async def test_the_transcript_goes_with_the_chat_and_its_edits(self, db, world):
        meeting, _ = await ended_meeting(db, world)

        erased = await MeetingService(db).erase(meeting, MeetingErase(transcript=True))

        assert (erased.transcript_lines, erased.current_version) == (0, LIVE_VERSION)
        assert erased.transcript_erased_at is not None
        assert await _count(db, MeetingTranscriptLine, meeting) == 0
        assert await _count(db, MeetingTranscriptVersion, meeting) == 0
        assert await _count(db, MeetingChatMessage, meeting) == 0
        assert await _kinds(db, meeting) == ["summary", "title"]
        assert await _count(db, MeetingSummary, meeting) == 1
        assert await _count(db, MeetingAudioSegment, meeting) == 1

    async def test_the_summary_takes_what_it_kept_in_memory_and_nothing_else(self, db, world):
        meeting, run = await ended_meeting(db, world)
        kept = await _claim(db, world, run_id=run.id)
        shared = await _claim(db, world, derived_from=[str(kept.id)])
        unrelated = await _claim(db, world, run_id=(await _run(db, world)).id)

        erased = await MeetingService(db).erase(meeting, MeetingErase(summary=True))

        assert erased.current_summary is None and erased.summary_erased_at is not None
        assert await _count(db, MeetingSummary, meeting) == 0
        assert await _count(db, MeetingTaskCandidate, meeting) == 0
        assert await _kinds(db, meeting) == ["line", "speaker", "title"]
        claims = (await db.scalars(select(MemoryClaim.id))).all()
        assert kept.id not in claims and shared.id not in claims
        assert unrelated.id in claims

    async def test_a_summary_whose_run_retention_removed_still_takes_its_memory(self, db, world):
        meeting, run = await ended_meeting(db, world)
        kept = await _claim(db, world, run_id=run.id)
        await db.delete(run)
        await db.flush()
        await db.refresh(meeting)

        await MeetingService(db).erase(meeting, MeetingErase(summary=True))

        assert kept.id not in (await db.scalars(select(MemoryClaim.id))).all()

    async def test_the_derived_records_go_with_who_each_speaker_was_and_the_transcript_stays(
        self, db, world
    ):
        meeting, _ = await ended_meeting(db, world)

        erased = await MeetingService(db).erase(meeting, MeetingErase(records=True))

        assert erased.records_erased_at is not None
        assert await _count(db, MeetingParticipant, meeting) == 0
        assert await _count(db, MeetingAttachment, meeting) == 0
        assert await _kinds(db, meeting) == ["line", "summary"]
        assert await _count(db, MeetingTranscriptLine, meeting) == 2

    async def test_a_part_made_again_after_it_was_deleted_reads_as_kept_and_deletes_again(
        self, db, world
    ):
        meeting, _ = await ended_meeting(db, world)
        service = MeetingService(db)
        records = MeetingRecordService(db)
        meeting = await service.erase(meeting, MeetingErase(summary=True, records=True))
        gone = (await records.detail(world.ctx, meeting)).kept
        assert (gone.summary, gone.records, gone.transcript) == (False, False, True)

        await meeting_repo.add_summary(
            db,
            meeting,
            origin=SummaryOrigin.ASSISTANT,
            status=SummaryStatus.QUEUED,
            preset="general",
            transcript_version=meeting.current_version,
            created_by_user_id=world.ctx.user_id,
        )
        db.add(MeetingParticipant(meeting_id=meeting.id, name="Bob", source="manual"))
        await db.flush()
        detail = await records.detail(world.ctx, meeting)
        assert (detail.kept.summary, detail.kept.records, detail.processing) == (True, True, True)
        assert detail.summary_erased_at is not None

        meeting = await service.erase(meeting, MeetingErase(summary=True, records=True))

        assert await _count(db, MeetingSummary, meeting) == 0
        assert await _count(db, MeetingParticipant, meeting) == 0

    async def test_a_part_already_gone_is_not_deleted_again(self, db, world):
        meeting, _ = await ended_meeting(db, world)
        earlier = datetime.now(UTC) - timedelta(days=1)
        meeting.audio_deleted_at = earlier

        erased = await MeetingService(db).erase(meeting, MeetingErase(audio=True))

        assert erased.audio_deleted_at == earlier
        assert await _cleanups(db) == []

    async def test_nothing_is_erased_while_the_bot_is_in_the_call(self, db, world):
        meeting = await join(db, world.ctx)

        with pytest.raises(ConflictError):
            await MeetingService(db).erase(meeting, MeetingErase(transcript=True))

    def test_a_request_names_at_least_one_part(self):
        with pytest.raises(ValidationError):
            MeetingErase()


class TestNoResurrection:
    async def test_a_final_pass_waiting_for_the_audio_is_settled_unavailable(self, db, world):
        meeting, _ = await ended_meeting(db, world)
        meeting.final_status = FinalPassStatus.RUNNING.value

        erased = await MeetingService(db).erase(meeting, MeetingErase(audio=True))

        assert erased.final_status == FinalPassStatus.UNAVAILABLE.value

    @pytest.mark.parametrize(
        ("parts", "queued"),
        [
            (MeetingErase(audio=True), 1),
            (MeetingErase(audio=True, summary=True), 0),
            (MeetingErase(transcript=True), 0),
        ],
        ids=["audio", "audio_and_summary", "transcript"],
    )
    async def test_a_pass_the_erase_cancels_leaves_the_kept_transcript_summarized(
        self, db, world, parts, queued
    ):
        meeting, _ = await ended_meeting(db, world)
        # The summary waited for the pass.
        meeting.final_status = FinalPassStatus.QUEUED.value
        meeting.current_summary = None

        await MeetingService(db).erase(meeting, parts)

        waiting = await db.scalars(
            select(MeetingSummary).where(
                MeetingSummary.meeting_id == meeting.id, MeetingSummary.status == "queued"
            )
        )
        assert len(waiting.all()) == queued

    async def test_a_final_pass_ending_after_the_erase_writes_nothing_back(self, db, world):
        meeting, _ = await ended_meeting(db, world)
        meeting.final_status = FinalPassStatus.RUNNING.value
        await MeetingService(db).erase(meeting, MeetingErase(transcript=True))

        await transcripts_module._end(
            db, meeting.id, number=2, status=FinalPassStatus.READY, error=None, current=True
        )

        await db.refresh(meeting)
        assert (meeting.final_status, meeting.current_version) == (
            FinalPassStatus.UNAVAILABLE.value,
            LIVE_VERSION,
        )
        assert await _count(db, MeetingSummary, meeting) == 1

    async def test_a_summary_still_being_written_fails_when_its_transcript_goes(self, db, world):
        meeting, _ = await ended_meeting(db, world)
        await db.execute(
            update(MeetingSummary)
            .where(MeetingSummary.meeting_id == meeting.id)
            .values(status="running")
        )

        await MeetingService(db).erase(meeting, MeetingErase(transcript=True))

        summary = await db.scalar(
            select(MeetingSummary).where(MeetingSummary.meeting_id == meeting.id)
        )
        assert summary is not None
        assert (summary.status, summary.error) == ("failed", TRANSCRIPT_ERASED_ERROR)

    async def test_summary_numbers_keep_counting_after_the_summaries_go(self, db, world):
        meeting, _ = await ended_meeting(db, world)
        await MeetingService(db).erase(meeting, MeetingErase(summary=True))

        summary = await meeting_repo.add_summary(
            db,
            meeting,
            origin=SummaryOrigin.ASSISTANT,
            status=SummaryStatus.QUEUED,
            preset="general",
            transcript_version=None,
            created_by_user_id=None,
        )

        assert summary.number == 2


class TestDeletingEverything:
    async def test_the_meeting_its_memory_and_its_audio_go_together(self, db, world):
        meeting, run = await ended_meeting(db, world)
        kept = await _claim(db, world, run_id=run.id)

        removal = await MeetingService(db).delete(meeting)

        assert removal.meeting_id == meeting.id
        assert await db.get(Meeting, meeting.id) is None
        assert await db.get(MemoryClaim, kept.id) is None
        assert await _removals(db) == [(meeting.id, True, "removing")]

    async def test_a_meeting_never_summarized_is_deleted_without_touching_memory(self, db, world):
        meeting = await join(db, world.ctx)
        meeting.status = "ended"
        unrelated = await _claim(db, world, run_id=(await _run(db, world)).id)

        await MeetingService(db).delete(meeting)

        assert await db.get(Meeting, meeting.id) is None
        assert await db.get(MemoryClaim, unrelated.id) is not None


class TestRetention:
    async def test_a_meeting_past_its_period_goes_and_a_live_one_stays(self, db, world):
        old, _ = await ended_meeting(db, world)
        old.ended_at = datetime.now(UTC) - timedelta(days=90)
        recent, _ = await ended_meeting(db, world)
        live = await join(db, world.ctx, url="https://meet.google.com/zzz-zzzz-zzz")
        live.status = "in_call"
        live.created_at = datetime.now(UTC) - timedelta(days=90)
        organization = await db.get(Organization, world.ctx.organization_id)
        assert organization is not None
        organization.retention_days = {"meetings": 30}
        await db.flush()

        await RetentionService(db).sweep(now=datetime.now(UTC))

        remaining = set((await db.scalars(select(Meeting.id))).all())
        assert old.id not in remaining
        assert {recent.id, live.id} <= remaining
        assert await _cleanups(db) == [[audio_prefix(old.organization_id, old.id)]]

    async def test_a_sweep_with_nothing_old_removes_nothing(self, db, world):
        recent, _ = await ended_meeting(db, world)
        organization = await db.get(Organization, world.ctx.organization_id)
        assert organization is not None
        organization.retention_days = {"meetings": 30}
        await db.flush()

        await RetentionService(db).sweep(now=datetime.now(UTC))

        assert await db.get(Meeting, recent.id) is not None
        assert await _cleanups(db) == []


class TestExportSize:
    async def test_every_part_an_export_carries_counts_toward_its_size(self, db, world):
        await ended_meeting(db, world)
        assert world.ctx.user_id is not None

        size = await personal_data_repo.meeting_export_size(db, world.ctx.user_id)

        line = len("Ann") + len("Hi") + 128
        summary = len("Agreed.") + 1024
        chat = len("When?") + 128
        corrections = 4 * (len("{}") * 2 + 256)
        attachment = len("1.") + 512
        item = 512
        assert size == line + summary + chat + corrections + attachment + item + 16384

    async def test_calendar_calls_and_rules_count_without_a_meeting(self, db, world):
        assert world.ctx.user_id is not None
        attendees = [{"email": "ann@example.com", "name": "Ann"}]
        db.add_all(
            [
                MeetingCalendarSettings(
                    organization_id=world.ctx.organization_id,
                    user_id=world.ctx.user_id,
                    series_keys=["a:weekly"],
                ),
                MeetingCalendarJoin(
                    organization_id=world.ctx.organization_id,
                    user_id=world.ctx.user_id,
                    event_key="a:evt",
                    platform="google_meet",
                    url="https://meet.google.com/abc-defg-hij",
                    starts_at=datetime.now(UTC),
                    ends_at=datetime.now(UTC) + timedelta(hours=1),
                    attendees=attendees,
                    source="manual",
                    status=CalendarJoinStatus.SKIPPED.value,
                ),
            ]
        )
        await db.flush()

        size = await personal_data_repo.meeting_export_size(db, world.ctx.user_id)

        call = len('[{"name": "Ann", "email": "ann@example.com"}]') + 4096
        rule = len('["a:weekly"]') + 1024
        assert size == call + rule
