"""A meeting bot's recorded audio against real rows: kept, transcribed, versioned, deleted (#2093).

The minutes a bot hands over land in file storage and `meeting_audio_segments`;
a minute the call showed no captions for is transcribed into the live transcript
at once, the whole recording once more after the call into a new version, and
the audio is deleted when it expires. Storage and the speech-to-text provider
are fakes; what is under test is what lands in the database, and the usage row
every transcription leaves.
"""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import anyio
import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import BadRequestError, ConflictError, ExternalServiceError
from app.db.models.background_job import BackgroundJob
from app.db.models.meeting import (
    Meeting,
    MeetingAudioSegment,
    MeetingLeaveReason,
    MeetingSummary,
    MeetingTranscriptLine,
    MeetingTranscriptVersion,
)
from app.db.models.ml_service_call import MLServiceCall
from app.db.models.organization import Organization
from app.repositories import meeting_repo, personal_data_repo
from app.schemas.meeting import GoogleMeetConfig, MeetingErase
from app.services.meetings import (
    MeetingService,
    final_pass,
    purge_expired_audio,
    reap,
    run_meeting,
    runner,
    transcribe_live,
    transcripts,
)
from app.services.meetings._audio import AudioClip
from app.services.meetings._bot import BotOutcome, CaptionLine
from app.services.meetings.records import MeetingRecordService
from app.services.speech_to_text_settings import ResolvedSpeechToText
from app.services.transcription import TranscriptionResult, TranscriptionService
from app.worker.jobs import RunMeetingBot, TranscribeMeeting, TranscribeMeetingAudio
from tests.integration.test_meetings import (
    LINK,
    ScriptedBot,
    World,
    committed,
    make_world,
    opener,
    reread,
    sessions,
)

pytestmark = [pytest.mark.anyio, pytest.mark.security]

AT = datetime(2026, 12, 12, 10, 0, tzinfo=UTC)
OTHER_LINK = "https://meet.google.com/xyz-abcd-efg"


@dataclass
class FakeStorage:
    files: dict[str, bytes] = field(default_factory=dict)
    unreadable: set[str] = field(default_factory=set)
    refuse_prefix: bool = False

    def __call__(self) -> FakeStorage:
        return self

    async def save_at(self, storage_path: str, data: bytes) -> None:
        self.files[storage_path] = data

    async def load(self, storage_path: str) -> bytes:
        if storage_path in self.unreadable:
            raise FileNotFoundError(storage_path)
        return self.files[storage_path]

    async def delete(self, storage_path: str) -> None:
        self.files.pop(storage_path, None)

    async def delete_prefix(self, prefix: str) -> int:
        if self.refuse_prefix:
            raise OSError("bucket unreachable")
        gone = [path for path in self.files if path.startswith(prefix)]
        for path in gone:
            del self.files[path]
        return len(gone)


@dataclass
class FakeEngine:
    """The provider: what each recording is heard as, by its bytes, or how it fails."""

    heard: dict[bytes, str | Exception] = field(default_factory=dict)
    sent: list[tuple[bytes, str, str | None]] = field(default_factory=list)
    on_call: object = None

    async def transcribe(self, recording, *, organization_id, provider, model, **kwargs):
        self.sent.append((recording.content, recording.filename, kwargs.get("language")))
        if callable(self.on_call):
            await self.on_call()
        answer = self.heard.get(recording.content, "")
        if isinstance(answer, Exception):
            raise answer
        if not answer:
            raise BadRequestError(message="No speech", details={"reason": "empty"})
        return TranscriptionResult(text=answer, audio_seconds=None)


@pytest.fixture
async def world(db: AsyncSession, monkeypatch) -> World:
    return await make_world(db, monkeypatch)


@pytest.fixture
def storage(monkeypatch) -> FakeStorage:
    files = FakeStorage()
    monkeypatch.setattr(transcripts, "get_file_storage", files)
    return files


@pytest.fixture
def stt(monkeypatch) -> FakeEngine:
    fake = FakeEngine()

    async def transcribe(self, recording, **kwargs):
        return await fake.transcribe(recording, **kwargs)

    monkeypatch.setattr(TranscriptionService, "transcribe", transcribe)
    return fake


async def speech_to_text(db: AsyncSession, world: World, *, on: bool = True) -> None:
    await db.execute(
        update(Organization)
        .where(Organization.id == world.ctx.organization_id)
        .values(
            speech_to_text_provider="openai" if on else None,
            speech_to_text_model="whisper-1" if on else None,
            speech_to_text_language="pl" if on else None,
        )
    )
    await db.commit()


def clip(content: bytes, minute: int = 0) -> AudioClip:
    return AudioClip(
        content=content,
        mime_type="audio/webm;codecs=opus",
        started_at=AT + timedelta(minutes=minute),
        duration_ms=60_000,
    )


async def store(db, world, meeting, clips, *, captioned=True, storage=None):
    await transcripts.store_clips(
        world.ctx.organization_id,
        meeting.id,
        clips,
        captioned=captioned,
        sessions=sessions(db),
        storage=storage,
    )


async def segments(db: AsyncSession, meeting: Meeting) -> list[MeetingAudioSegment]:
    return list(
        (
            await db.scalars(
                select(MeetingAudioSegment)
                .where(MeetingAudioSegment.meeting_id == meeting.id)
                .order_by(MeetingAudioSegment.seq)
            )
        ).all()
    )


async def jobs(db: AsyncSession, kind: str) -> list[BackgroundJob]:
    return list((await db.scalars(select(BackgroundJob).where(BackgroundJob.kind == kind))).all())


async def lines(db: AsyncSession, meeting: Meeting, version: int) -> list[MeetingTranscriptLine]:
    return await meeting_repo.list_lines(db, meeting.id, version=version)


async def usage(db: AsyncSession) -> list[MLServiceCall]:
    return list(
        (await db.scalars(select(MLServiceCall).where(MLServiceCall.surface == "meeting"))).all()
    )


class TestKeepingMinutes:
    async def test_a_captioned_minute_is_stored_and_named_without_a_live_transcription(
        self, db, world, storage
    ):
        meeting = await committed(db, world)

        await store(db, world, meeting, [clip(b"one"), clip(b"two", 1)], storage=storage)

        meeting = await reread(db, meeting)
        assert meeting.audio_segments == 2 and meeting.audio_bytes == 6
        first, second = await segments(db, meeting)
        assert (first.seq, second.seq) == (0, 1)
        prefix = f"meetings/{world.ctx.organization_id}/{meeting.id}/audio/"
        assert first.storage_path.startswith(prefix) and first.storage_path.endswith(".webm")
        assert storage.files[first.storage_path] == b"one"
        assert first.mime_type == "audio/webm" and first.duration_ms == 60_000
        assert not first.live_transcribed
        assert await jobs(db, "transcribe-meeting-audio") == []

    async def test_a_minute_the_call_showed_no_captions_for_is_queued_for_transcription(
        self, db, world, storage
    ):
        meeting = await committed(db, world)

        await store(db, world, meeting, [clip(b"one")], captioned=False, storage=storage)

        [segment] = await segments(db, await reread(db, meeting))
        assert segment.live_transcribed
        [job] = await jobs(db, "transcribe-meeting-audio")
        assert TranscribeMeetingAudio.model_validate(job.payload).seq == 0

    @pytest.mark.parametrize("why", ["deleted", "not_recording", "audio_deleted", "closed"])
    async def test_a_minute_nobody_keeps_any_more_is_removed_again(self, db, world, storage, why):
        meeting = await committed(db, world)
        if why == "deleted":
            await db.delete(meeting)
        else:
            values = {
                "not_recording": {"records_audio": False},
                "audio_deleted": {"audio_deleted_at": datetime.now(UTC)},
                # Closed by the sweep while its bot still held a minute.
                "closed": {"status": "failed", "final_status": "queued"},
            }[why]
            await db.execute(update(Meeting).where(Meeting.id == meeting.id).values(**values))
        await db.commit()

        await store(db, world, meeting, [clip(b"one")], storage=storage)

        assert storage.files == {}
        assert await db.scalar(select(MeetingAudioSegment.id).limit(1)) is None


    async def test_time_between_minutes_nothing_recorded_is_counted_as_a_gap(
        self, db, world, storage
    ):
        meeting = await committed(db, world)
        webm = "audio/webm;codecs=opus"
        # The second ends 2 s short of the first's restart; the third starts 42 s after it.
        second = AudioClip(b"two", webm, AT + timedelta(minutes=1), 58_000)
        third = AudioClip(b"three", webm, AT + timedelta(minutes=2, seconds=40), 60_000)

        await store(db, world, meeting, [clip(b"one"), second, third], storage=storage)

        meeting = await reread(db, meeting)
        assert meeting.audio_gap_ms == 42_000


class TestAfterTheCall:
    async def test_a_recorded_visit_queues_its_final_pass_and_starts_the_audios_expiry(
        self, db, world, storage, monkeypatch
    ):
        meeting = await committed(db, world)
        bot = ScriptedBot(
            BotOutcome(MeetingLeaveReason.CALL_ENDED), lines=[CaptionLine("Ann", "Hello", AT)]
        )

        async def hand_over() -> None:
            await bot.sink.recorded([clip(b"one")], captioned=True)

        bot.before_beat = hand_over
        monkeypatch.setattr(runner, "GoogleMeetBot", bot)
        opened: list[dict[str, object]] = []

        await run_meeting(
            RunMeetingBot(organization_id=world.ctx.organization_id, meeting_id=meeting.id),
            sessions=sessions(db),
            open_page=opener(opened),
        )

        meeting = await reread(db, meeting)
        assert bot.settings.audio_days == settings.MEETING_AUDIO_RETENTION_DAYS
        assert opened[0]["record_audio"] is True
        assert meeting.final_status == "queued"
        assert meeting.audio_expires_at is not None
        assert meeting.audio_expires_at - meeting.ended_at == pytest.approx(
            timedelta(days=settings.MEETING_AUDIO_RETENTION_DAYS), abs=timedelta(seconds=5)
        )
        [job] = await jobs(db, "transcribe-meeting")
        assert job.dedupe_key == f"meeting-final:{meeting.id}"
        live = await meeting_repo.get_version(db, meeting.id, 1)
        assert live is not None and (live.origin, live.status, live.lines) == ("live", "ready", 1)

    async def test_a_visit_that_recorded_nothing_has_no_final_pass(self, db, world, monkeypatch):
        meeting = await committed(db, world)
        monkeypatch.setattr(
            runner, "GoogleMeetBot", ScriptedBot(BotOutcome(MeetingLeaveReason.CALL_ENDED))
        )

        await run_meeting(
            RunMeetingBot(organization_id=world.ctx.organization_id, meeting_id=meeting.id),
            sessions=sessions(db),
            open_page=opener([]),
        )

        meeting = await reread(db, meeting)
        assert meeting.final_status == "unavailable"
        assert meeting.audio_expires_at is not None
        assert await jobs(db, "transcribe-meeting") == []

    async def test_a_bot_told_not_to_record_neither_records_nor_passes(
        self, db, world, monkeypatch
    ):
        meeting = await committed(db, world, config=GoogleMeetConfig(record_audio=False))
        bot = ScriptedBot(BotOutcome(MeetingLeaveReason.CALL_ENDED))
        monkeypatch.setattr(runner, "GoogleMeetBot", bot)
        opened: list[dict[str, object]] = []

        await run_meeting(
            RunMeetingBot(organization_id=world.ctx.organization_id, meeting_id=meeting.id),
            sessions=sessions(db),
            open_page=opener(opened),
        )

        meeting = await reread(db, meeting)
        assert bot.settings.audio_days is None and opened[0]["record_audio"] is False
        assert meeting.final_status == "off" and meeting.audio_expires_at is None

    async def test_a_meeting_the_sweep_closes_is_closed_for_its_transcripts_too(self, db, world):
        meeting = await committed(db, world)
        await db.execute(
            update(Meeting)
            .where(Meeting.id == meeting.id)
            .values(heartbeat_at=datetime.now(UTC) - timedelta(minutes=10))
        )
        await db.execute(
            BackgroundJob.__table__.delete().where(
                BackgroundJob.dedupe_key == f"meeting:{meeting.id}"
            )
        )
        await db.commit()
        await db.execute(
            update(Meeting).where(Meeting.id == meeting.id).values(sandbox_connection_id=None)
        )
        await db.commit()

        assert await reap(sessions=sessions(db)) == 1

        meeting = await reread(db, meeting)
        assert meeting.final_status == "unavailable"
        live = await meeting_repo.get_version(db, meeting.id, 1)
        assert live is not None and live.status == "ready"

    async def test_a_row_the_sweep_closed_first_is_not_closed_again(self, db, world):
        meeting = await committed(db, world)
        await db.execute(update(Meeting).where(Meeting.id == meeting.id).values(status="ended"))
        await db.commit()

        async with sessions(db)() as session:
            await runner._close(session, meeting, BotOutcome(MeetingLeaveReason.CALL_ENDED))

        meeting = await reread(db, meeting)
        assert meeting.final_status is None and meeting.leave_reason is None


class TestLiveTranscription:
    async def _minute(self, db, world, storage, content=b"one") -> Meeting:
        meeting = await committed(db, world)
        await store(db, world, meeting, [clip(content)], captioned=False, storage=storage)
        return meeting

    def _payload(self, world, meeting, seq=0) -> TranscribeMeetingAudio:
        return TranscribeMeetingAudio(
            organization_id=world.ctx.organization_id, meeting_id=meeting.id, seq=seq
        )

    async def test_a_minute_is_heard_into_the_live_transcript_naming_nobody(
        self, db, world, storage, stt
    ):
        await speech_to_text(db, world)
        meeting = await self._minute(db, world, storage)
        stt.heard[b"one"] = "We ship on Friday."

        await transcribe_live(self._payload(world, meeting), sessions=sessions(db), storage=storage)

        [line] = await lines(db, meeting, 1)
        assert (line.speaker, line.text, line.source, line.spoken_at) == (
            "",
            "We ship on Friday.",
            "stt",
            AT,
        )
        meeting = await reread(db, meeting)
        assert meeting.transcript_lines == 1 and meeting.last_caption_at is None
        assert stt.sent == [(b"one", "meeting.webm", "pl")]
        [row] = await usage(db)
        assert row.status == "succeeded" and row.requested_by_user_id == world.ctx.user_id
        assert row.units == 60 and row.provider == "openai"

    async def test_a_minute_heard_after_the_captions_that_followed_it_reads_before_them(
        self, db, world, storage, stt
    ):
        await speech_to_text(db, world)
        meeting = await self._minute(db, world, storage)
        await meeting_repo.append_lines(
            db, meeting, lines=[("Ann", "Make it Monday instead.", AT + timedelta(minutes=1))]
        )
        await db.commit()
        stt.heard[b"one"] = "We ship on Friday."

        await transcribe_live(self._payload(world, meeting), sessions=sessions(db), storage=storage)

        said = await lines(db, meeting, 1)
        assert [line.text for line in said] == ["We ship on Friday.", "Make it Monday instead."]
        assert said[0].seq > said[1].seq
        last = await meeting_repo.list_lines(db, meeting.id, version=1, last=1)
        assert [line.text for line in last] == ["Make it Monday instead."]

    async def test_a_minute_the_captions_wrote_part_of_is_left_to_the_pass_after_the_call(
        self, db, world, storage, stt, caplog
    ):
        await speech_to_text(db, world)
        meeting = await self._minute(db, world, storage)
        await meeting_repo.append_lines(
            db, meeting, lines=[("Ann", "We ship", AT + timedelta(seconds=10))]
        )
        await db.commit()
        stt.heard[b"one"] = "We ship on Friday, and Jan said the budget is fine."

        await transcribe_live(self._payload(world, meeting), sessions=sessions(db), storage=storage)

        # Its text would repeat the captions' line, under no speaker.
        assert stt.sent == []
        assert [line.text for line in await lines(db, meeting, 1)] == ["We ship"]
        assert "meeting_live_minute_partly_captioned" in caplog.text

    async def test_a_silent_minute_adds_no_line(self, db, world, storage, stt):
        await speech_to_text(db, world)
        meeting = await self._minute(db, world, storage)

        await transcribe_live(self._payload(world, meeting), sessions=sessions(db), storage=storage)

        assert await lines(db, meeting, 1) == []
        [row] = await usage(db)
        assert row.status == "failed"

    async def test_a_minute_the_provider_refuses_is_left_for_the_final_pass(
        self, db, world, storage, stt, caplog
    ):
        await speech_to_text(db, world)
        meeting = await self._minute(db, world, storage)
        stt.heard[b"one"] = ExternalServiceError(
            message="refused", details={"reason": "provider_error"}
        )

        await transcribe_live(self._payload(world, meeting), sessions=sessions(db), storage=storage)

        assert await lines(db, meeting, 1) == []
        assert "meeting_live_transcription_failed" in caplog.text
        [row] = await usage(db)
        assert row.status == "failed"

    async def test_with_no_speech_to_text_chosen_nothing_is_sent(
        self, db, world, storage, stt, caplog
    ):
        meeting = await self._minute(db, world, storage)

        await transcribe_live(self._payload(world, meeting), sessions=sessions(db), storage=storage)

        assert stt.sent == [] and await lines(db, meeting, 1) == []
        assert "meeting_live_transcription_unconfigured" in caplog.text

    @pytest.mark.parametrize(
        "why", ["no_meeting", "audio_deleted", "transcript_erased", "no_segment"]
    )
    async def test_a_minute_that_is_no_longer_there_is_skipped(self, db, world, storage, stt, why):
        await speech_to_text(db, world)
        meeting = await self._minute(db, world, storage)
        payload = self._payload(world, meeting, seq=5 if why == "no_segment" else 0)
        if why == "no_meeting":
            payload = TranscribeMeetingAudio(
                organization_id=uuid.uuid4(), meeting_id=meeting.id, seq=0
            )
        elif why != "no_segment":
            column = "transcript_erased_at" if why == "transcript_erased" else "audio_deleted_at"
            await db.execute(
                update(Meeting).where(Meeting.id == meeting.id).values({column: datetime.now(UTC)})
            )
            await db.commit()

        await transcribe_live(payload, sessions=sessions(db), storage=storage)

        assert stt.sent == []

    @pytest.mark.parametrize("when", ["before", "while_heard"])
    async def test_a_minute_settled_already_adds_no_line(self, db, world, storage, stt, when):
        await speech_to_text(db, world)
        meeting = await self._minute(db, world, storage)
        stt.heard[b"one"] = "We ship on Friday."

        async def settle_it() -> None:
            async with sessions(db)() as session:
                await meeting_repo.settle_live_segment(session, meeting.id, 0)
                await session.commit()

        if when == "before":
            await settle_it()
        else:
            stt.on_call = settle_it

        await transcribe_live(self._payload(world, meeting), sessions=sessions(db), storage=storage)

        assert len(stt.sent) == (0 if when == "before" else 1)
        assert await lines(db, meeting, 1) == []

    async def test_a_transcript_erased_while_a_minute_is_heard_gets_no_line(
        self, db, world, storage, stt
    ):
        await speech_to_text(db, world)
        meeting = await self._minute(db, world, storage)
        stt.heard[b"one"] = "We ship on Friday."

        async def erase_it() -> None:
            async with sessions(db)() as session:
                locked = await meeting_repo.lock(session, meeting.id)
                assert locked is not None
                locked.status = "ended"
                await MeetingService(session).erase(locked, MeetingErase(transcript=True))

        stt.on_call = erase_it

        await transcribe_live(self._payload(world, meeting), sessions=sessions(db), storage=storage)

        assert len(stt.sent) == 1
        assert await lines(db, meeting, 1) == []

    async def test_the_meetings_own_agent_chooses_the_engine_while_it_exists(
        self, db, world, monkeypatch
    ):
        agent = object()
        chosen = ResolvedSpeechToText(
            provider="groq",
            model="whisper-large-v3",
            secret_id=None,
            language=None,
            pair_source="agent",
            language_source=None,
        )
        looked_up: list[uuid.UUID] = []

        kept = uuid.uuid4()

        async def get(session, agent_id, *, organization_id):
            looked_up.append(agent_id)
            return agent if agent_id == kept else None

        async def for_agent(self, found):
            assert found is agent
            return chosen

        monkeypatch.setattr(transcripts.agent_repo, "get", get)
        monkeypatch.setattr(transcripts.SpeechToTextSettingsService, "for_agent", for_agent)
        org = world.ctx.organization_id

        assert await transcripts._engine(db, Meeting(agent_id=kept, organization_id=org)) is chosen
        # Once the agent is gone, the organization's engine - here none.
        gone = Meeting(agent_id=uuid.uuid4(), organization_id=org)
        assert await transcripts._engine(db, gone) is None
        assert len(looked_up) == 2


class TestFinalPass:
    async def _recorded(
        self, db, world, storage, *, minutes: list[bytes], captions: list[CaptionLine]
    ) -> Meeting:
        meeting = await committed(db, world)
        async with sessions(db)() as session:
            row = await meeting_repo.lock(session, meeting.id)
            assert row is not None
            await meeting_repo.append_lines(
                session, row, lines=[(c.speaker, c.text, c.spoken_at) for c in captions]
            )
        await store(
            db,
            world,
            meeting,
            [clip(content, minute) for minute, content in enumerate(minutes)],
            storage=storage,
        )
        await db.execute(
            update(Meeting).where(Meeting.id == meeting.id).values(final_status="queued")
        )
        await db.commit()
        return meeting

    def _payload(self, world, meeting) -> TranscribeMeeting:
        return TranscribeMeeting(organization_id=world.ctx.organization_id, meeting_id=meeting.id)

    async def test_a_pass_beside_captions_names_a_lone_speaker_and_stays_beside_them(
        self, db, world, storage, stt
    ):
        await speech_to_text(db, world)
        # Ann's captions run through the first minute; the second has Ann and Bob.
        captions = [
            *(CaptionLine("Ann", "Hello", AT + timedelta(seconds=s)) for s in (5, 18, 30)),
            CaptionLine("Ann", "Agenda", AT + timedelta(seconds=45)),
            CaptionLine("Ann", "So", AT + timedelta(minutes=1, seconds=5)),
            CaptionLine("Bob", "Yes", AT + timedelta(minutes=1, seconds=20)),
        ]
        meeting = await self._recorded(
            db, world, storage, minutes=[b"one", b"two", b"three"], captions=captions
        )
        stt.heard.update({b"one": "Hello, the agenda.", b"two": "So, yes."})

        await final_pass(self._payload(world, meeting), sessions=sessions(db), storage=storage)

        meeting = await reread(db, meeting)
        assert meeting.final_status == "ready" and meeting.final_error is None
        assert meeting.current_version == 1
        version = await meeting_repo.get_version(db, meeting.id, 2)
        assert version is not None
        assert (version.origin, version.status, version.provider, version.model) == (
            "final",
            "ready",
            "openai",
            "whisper-1",
        )
        assert [(line.speaker, line.text, line.source) for line in await lines(db, meeting, 2)] == [
            ("Ann", "Hello, the agenda.", "stt"),
            ("", "So, yes.", "stt"),
        ]
        assert version.lines == 2
        assert len(await usage(db)) == 3
        assert [
            line.text for line, _ in await MeetingService(db).transcript(meeting, last=None)
        ] == ["Hello", "Hello", "Hello", "Agenda", "So", "Yes"]

    @pytest.mark.parametrize(
        ("said_at", "named"),
        [
            ((2,), ""),
            ((2, 16, 30, 44, 58), "Ann"),
            ((10, 24, 50), ""),
        ],
    )
    async def test_a_minute_is_named_only_when_its_captions_ran_through_it(
        self, db, world, storage, stt, said_at, named
    ):
        await speech_to_text(db, world)
        captions = [CaptionLine("Ann", "Hi", AT + timedelta(seconds=s)) for s in said_at]
        meeting = await self._recorded(db, world, storage, minutes=[b"one"], captions=captions)
        stt.heard[b"one"] = "Hi, and then Jan took over."

        await final_pass(self._payload(world, meeting), sessions=sessions(db), storage=storage)

        [line] = await lines(db, meeting, 2)
        assert line.speaker == named

    async def test_a_pass_that_heard_nothing_beside_live_speech_fails_and_leaves_it_read(
        self, db, world, storage, stt
    ):
        await speech_to_text(db, world)
        captions = [CaptionLine("Ann", "We ship on Friday.", AT + timedelta(seconds=5))]
        meeting = await self._recorded(db, world, storage, minutes=[b"one"], captions=captions)

        await final_pass(self._payload(world, meeting), sessions=sessions(db), storage=storage)

        meeting = await reread(db, meeting)
        assert (meeting.final_status, meeting.final_error) == ("failed", transcripts.EMPTY_ERROR)
        assert meeting.current_version == 1
        version = await meeting_repo.get_version(db, meeting.id, 2)
        assert version is not None and version.status == "failed"

    async def test_a_silent_call_heard_as_silent_is_ready(self, db, world, storage, stt):
        await speech_to_text(db, world)
        meeting = await self._recorded(db, world, storage, minutes=[b"one"], captions=[])

        await final_pass(self._payload(world, meeting), sessions=sessions(db), storage=storage)

        meeting = await reread(db, meeting)
        assert (meeting.final_status, meeting.current_version) == ("ready", 2)

    async def test_a_persons_export_and_its_size_hold_only_the_version_read(
        self, db, world, storage, stt
    ):
        await speech_to_text(db, world)
        captions = [CaptionLine("Ann", "Hello", AT + timedelta(seconds=5))]
        meeting = await self._recorded(db, world, storage, minutes=[b"one"], captions=captions)
        stt.heard[b"one"] = "Hello there, everyone."
        await final_pass(self._payload(world, meeting), sessions=sessions(db), storage=storage)
        user_id = world.ctx.user_id
        assert user_id is not None

        exported = await personal_data_repo.meeting_lines_of(db, [meeting.id])
        size = await personal_data_repo.meeting_export_size(db, user_id)

        assert [line.text for line in exported] == ["Hello"]
        # The pass queued a summary of what it settled; it counts before it is written.
        assert size == len("Ann") + len("Hello") + 128 + 16384 + 1024
        assert await transcripts.audio_prefixes_of_user(db, user_id) == [
            transcripts.audio_prefix(world.ctx.organization_id, meeting.id)
        ]

    async def test_a_pass_over_a_call_without_captions_becomes_the_transcript_read(
        self, db, world, storage, stt
    ):
        await speech_to_text(db, world)
        meeting = await self._recorded(db, world, storage, minutes=[b"one"], captions=[])
        stt.heard[b"one"] = "Only audio."

        await final_pass(self._payload(world, meeting), sessions=sessions(db), storage=storage)

        meeting = await reread(db, meeting)
        assert meeting.current_version == 2
        [(line, _)] = await MeetingService(db).transcript(meeting, last=None)
        assert line.text == "Only audio."

    async def test_a_minute_the_provider_fails_stops_the_pass_and_keeps_the_live_transcript(
        self, db, world, storage, stt
    ):
        await speech_to_text(db, world)
        meeting = await self._recorded(db, world, storage, minutes=[b"one", b"two"], captions=[])
        stt.heard.update(
            {
                b"one": "First.",
                b"two": ExternalServiceError(
                    message="The transcription provider did not answer in time.",
                    details={"reason": "timeout"},
                ),
            }
        )

        await final_pass(self._payload(world, meeting), sessions=sessions(db), storage=storage)

        meeting = await reread(db, meeting)
        assert meeting.final_status == "failed" and meeting.current_version == 1
        assert meeting.final_error == "The transcription provider did not answer in time."
        version = await meeting_repo.get_version(db, meeting.id, 2)
        assert version is not None and version.status == "failed"
        assert version.error == meeting.final_error

    async def test_a_failed_pass_is_run_again_into_a_version_of_its_own(
        self, db, world, storage, stt
    ):
        await speech_to_text(db, world)
        meeting = await self._recorded(db, world, storage, minutes=[b"one"], captions=[])
        stt.heard[b"one"] = ExternalServiceError(message="Down", details={})
        await final_pass(self._payload(world, meeting), sessions=sessions(db), storage=storage)
        await reread(db, meeting)

        await MeetingRecordService(db).transcribe_again(world.ctx, meeting.id)
        await db.commit()
        stt.heard[b"one"] = "First."
        await final_pass(self._payload(world, meeting), sessions=sessions(db), storage=storage)

        meeting = await reread(db, meeting)
        assert (meeting.final_status, meeting.final_error) == ("ready", None)
        assert [line.text for line in await lines(db, meeting, 3)] == ["First."]
        assert len(await jobs(db, "transcribe-meeting")) == 1

    @pytest.mark.parametrize("why", ["ready", "deleted", "expired", "nothing_recorded"])
    async def test_no_pass_runs_again_without_a_recording_or_a_failure(
        self, db, world, storage, why
    ):
        meeting = await self._recorded(db, world, storage, minutes=[b"one"], captions=[])
        values: dict[str, object] = {"final_status": "failed"}
        if why == "ready":
            values["final_status"] = "ready"
        elif why == "deleted":
            values["audio_deleted_at"] = AT
        elif why == "expired":
            values["audio_expires_at"] = datetime.now(UTC) - timedelta(minutes=1)
        else:
            values["audio_segments"] = 0
        await db.execute(update(Meeting).where(Meeting.id == meeting.id).values(**values))

        with pytest.raises(ConflictError):
            await MeetingRecordService(db).transcribe_again(world.ctx, meeting.id)

    async def test_a_minute_storage_cannot_read_back_stops_the_pass(self, db, world, storage, stt):
        await speech_to_text(db, world)
        meeting = await self._recorded(db, world, storage, minutes=[b"one"], captions=[])
        [segment] = await segments(db, meeting)
        storage.unreadable.add(segment.storage_path)

        await final_pass(self._payload(world, meeting), sessions=sessions(db), storage=storage)

        meeting = await reread(db, meeting)
        assert meeting.final_status == "failed"
        assert meeting.final_error == transcripts.UNREADABLE_ERROR
        assert stt.sent == []

    async def test_with_no_speech_to_text_chosen_the_pass_is_unavailable_and_says_why(
        self, db, world, storage, stt
    ):
        meeting = await self._recorded(db, world, storage, minutes=[b"one"], captions=[])

        await final_pass(self._payload(world, meeting), sessions=sessions(db), storage=storage)

        meeting = await reread(db, meeting)
        assert meeting.final_status == "unavailable"
        assert meeting.final_error == transcripts.NO_ENGINE_ERROR
        assert await meeting_repo.get_version(db, meeting.id, 2) is None

    async def test_with_no_speech_to_text_the_captions_are_summarized_instead(
        self, db, world, storage, stt
    ):
        captions = [CaptionLine("Ann", "We ship on Friday", AT)]
        meeting = await self._recorded(db, world, storage, minutes=[b"one"], captions=captions)

        await final_pass(self._payload(world, meeting), sessions=sessions(db), storage=storage)

        [summary] = (
            await db.scalars(select(MeetingSummary).where(MeetingSummary.meeting_id == meeting.id))
        ).all()
        assert (summary.status, summary.transcript_version) == ("queued", 1)

    async def test_a_summary_erased_while_the_pass_ran_is_not_written_again(
        self, db, world, storage, stt
    ):
        await speech_to_text(db, world)
        meeting = await self._recorded(db, world, storage, minutes=[b"one"], captions=[])
        stt.heard[b"one"] = "Only audio."
        await db.execute(
            update(Meeting).where(Meeting.id == meeting.id).values(summary_erased_at=AT)
        )
        await db.commit()

        await final_pass(self._payload(world, meeting), sessions=sessions(db), storage=storage)

        assert (await reread(db, meeting)).current_version == 2
        assert (
            await db.scalars(select(MeetingSummary).where(MeetingSummary.meeting_id == meeting.id))
        ).all() == []

    async def _summaries(self, db, meeting) -> list[MeetingSummary]:
        found = await db.scalars(
            select(MeetingSummary).where(MeetingSummary.meeting_id == meeting.id)
        )
        return list(found.all())

    async def _with_a_gap(self, db, world, storage, stt) -> Meeting:
        """A captioned call with one minute the captions missed, sent for live transcription."""
        await speech_to_text(db, world)
        captions = [CaptionLine("Ann", "Hello", AT)]
        meeting = await self._recorded(db, world, storage, minutes=[b"one"], captions=captions)
        await store(db, world, meeting, [clip(b"gap", 1)], captioned=False, storage=storage)
        stt.heard.update({b"one": "Hello.", b"gap": "And the budget."})
        return meeting

    async def test_the_summary_waits_for_a_live_minute_still_being_heard(
        self, db, world, storage, stt
    ):
        meeting = await self._with_a_gap(db, world, storage, stt)
        await final_pass(self._payload(world, meeting), sessions=sessions(db), storage=storage)
        assert await self._summaries(db, meeting) == []

        live = TranscribeMeetingAudio(
            organization_id=world.ctx.organization_id, meeting_id=meeting.id, seq=1
        )
        await transcribe_live(live, sessions=sessions(db), storage=storage)

        [summary] = await self._summaries(db, meeting)
        assert summary.status == "queued"
        assert [line.text for line in await lines(db, meeting, 1)] == ["Hello", "And the budget."]

    async def test_a_live_minute_whose_job_was_lost_stops_holding_the_summary(
        self, db, world, storage, stt
    ):
        meeting = await self._with_a_gap(db, world, storage, stt)
        await final_pass(self._payload(world, meeting), sessions=sessions(db), storage=storage)

        live = TranscribeMeetingAudio(
            organization_id=world.ctx.organization_id, meeting_id=meeting.id, seq=1
        )
        await transcripts.settle_lost_live_minute(live, "worker died", sessions=sessions(db))

        [summary] = await self._summaries(db, meeting)
        assert summary.status == "queued"

    async def test_a_pass_that_is_not_queued_does_nothing(self, db, world, storage, stt):
        await speech_to_text(db, world)
        meeting = await self._recorded(db, world, storage, minutes=[b"one"], captions=[])
        await db.execute(
            update(Meeting).where(Meeting.id == meeting.id).values(final_status="ready")
        )
        await db.commit()

        await final_pass(self._payload(world, meeting), sessions=sessions(db), storage=storage)

        assert stt.sent == []
        assert await meeting_repo.get_version(db, meeting.id, 2) is None

    async def test_a_meeting_deleted_during_its_pass_stops_it(self, db, world, storage, stt):
        await speech_to_text(db, world)
        meeting = await self._recorded(db, world, storage, minutes=[b"one", b"two"], captions=[])
        stt.heard.update({b"one": "First.", b"two": "Second."})

        async def delete_it() -> None:
            async with sessions(db)() as session:
                await session.execute(Meeting.__table__.delete().where(Meeting.id == meeting.id))

        stt.on_call = delete_it

        await final_pass(self._payload(world, meeting), sessions=sessions(db), storage=storage)

        assert len(stt.sent) == 1
        assert await db.scalar(select(MeetingTranscriptVersion.id).limit(1)) is None

    async def test_a_transcript_erased_during_its_pass_is_not_written_back(
        self, db, world, storage, stt
    ):
        await speech_to_text(db, world)
        meeting = await self._recorded(db, world, storage, minutes=[b"one", b"two"], captions=[])
        stt.heard.update({b"one": "First.", b"two": "Second."})

        async def erase_it() -> None:
            async with sessions(db)() as session:
                locked = await meeting_repo.lock(session, meeting.id)
                assert locked is not None
                locked.status = "ended"
                await MeetingService(session).erase(locked, MeetingErase(transcript=True))

        stt.on_call = erase_it

        await final_pass(self._payload(world, meeting), sessions=sessions(db), storage=storage)

        meeting = await reread(db, meeting)
        assert (meeting.final_status, meeting.final_error) == ("unavailable", None)
        assert meeting.current_version == 1
        assert await db.scalar(select(MeetingTranscriptVersion.id).limit(1)) is None

    async def test_a_recording_deleted_while_a_minute_is_heard_writes_nothing_more(
        self, db, world, storage, stt
    ):
        await speech_to_text(db, world)
        meeting = await self._recorded(db, world, storage, minutes=[b"one", b"two"], captions=[])
        stt.heard.update({b"one": "First.", b"two": "Second."})

        async def erase_it() -> None:
            async with sessions(db)() as session:
                locked = await meeting_repo.lock(session, meeting.id)
                assert locked is not None
                locked.status = "ended"
                await MeetingService(session).erase(locked, MeetingErase(audio=True))

        stt.on_call = erase_it

        await final_pass(self._payload(world, meeting), sessions=sessions(db), storage=storage)

        meeting = await reread(db, meeting)
        assert (meeting.final_status, meeting.current_version) == ("unavailable", 1)
        assert len(stt.sent) == 1 and await lines(db, meeting, 2) == []
        version = await meeting_repo.get_version(db, meeting.id, 2)
        assert version is not None
        assert (version.status, version.error) == ("failed", transcripts.AUDIO_DELETED_ERROR)

    async def test_a_meeting_deleted_between_two_minutes_stops_the_pass(
        self, db, world, storage, stt, monkeypatch
    ):
        await speech_to_text(db, world)
        meeting = await self._recorded(db, world, storage, minutes=[b"one", b"two"], captions=[])
        stt.heard.update({b"one": "First.", b"two": "Second."})
        real = meeting_repo.get
        reads: list[uuid.UUID] = []

        async def deleted_before_the_second(session, meeting_id, *, organization_id):
            reads.append(meeting_id)
            if len(reads) == 2:
                await session.execute(Meeting.__table__.delete().where(Meeting.id == meeting_id))
            return await real(session, meeting_id, organization_id=organization_id)

        monkeypatch.setattr(transcripts.meeting_repo, "get", deleted_before_the_second)

        await final_pass(self._payload(world, meeting), sessions=sessions(db), storage=storage)

        assert len(stt.sent) == 1

    async def test_a_pass_stopped_by_its_worker_says_so(self, db, world, storage, stt):
        await speech_to_text(db, world)
        meeting = await self._recorded(db, world, storage, minutes=[b"one"], captions=[])

        async def cancelled() -> None:
            raise anyio.get_cancelled_exc_class()()

        stt.on_call = cancelled

        with pytest.raises(anyio.get_cancelled_exc_class()):
            await final_pass(self._payload(world, meeting), sessions=sessions(db), storage=storage)

        meeting = await reread(db, meeting)
        assert meeting.final_status == "failed"
        assert meeting.final_error == transcripts.CANCELLED_ERROR


class TestExpiry:
    async def _kept(self, db, world, storage, *, expires: datetime, url: str = LINK) -> Meeting:
        meeting = await committed(db, world, url=url)
        await store(db, world, meeting, [clip(b"one")], storage=storage)
        await db.execute(
            update(Meeting).where(Meeting.id == meeting.id).values(audio_expires_at=expires)
        )
        await db.commit()
        return meeting

    async def test_expired_audio_is_deleted_with_its_rows_and_the_rest_kept(
        self, db, world, storage
    ):
        expired = await self._kept(
            db, world, storage, expires=datetime.now(UTC) - timedelta(minutes=1)
        )
        kept = await self._kept(
            db, world, storage, expires=datetime.now(UTC) + timedelta(days=1), url=OTHER_LINK
        )

        assert await purge_expired_audio(sessions=sessions(db), storage=storage) == 1

        expired, kept = await reread(db, expired), await reread(db, kept)
        assert expired.audio_deleted_at is not None and kept.audio_deleted_at is None
        assert await segments(db, expired) == [] and len(await segments(db, kept)) == 1
        assert [path for path in storage.files if str(expired.id) in path] == []
        assert len([path for path in storage.files if str(kept.id) in path]) == 1
        # Deleted once: the next sweep finds nothing.
        assert await purge_expired_audio(sessions=sessions(db), storage=storage) == 0

    async def test_a_pass_waiting_on_expired_audio_ends_and_the_summary_is_queued(
        self, db, world, storage
    ):
        meeting = await self._kept(
            db, world, storage, expires=datetime.now(UTC) - timedelta(minutes=1)
        )
        async with sessions(db)() as session:
            row = await meeting_repo.lock(session, meeting.id)
            assert row is not None
            await meeting_repo.append_lines(session, row, lines=[("Ann", "Hello", AT)])
            row.status = "ended"
            row.final_status = "queued"

        assert await purge_expired_audio(sessions=sessions(db), storage=storage) == 1

        meeting = await reread(db, meeting)
        assert (meeting.final_status, meeting.last_summary_number) == ("unavailable", 1)

    async def test_storage_that_fails_leaves_the_audio_for_the_next_sweep(
        self, db, world, storage, caplog
    ):
        meeting = await self._kept(
            db, world, storage, expires=datetime.now(UTC) - timedelta(minutes=1)
        )
        storage.refuse_prefix = True

        assert await purge_expired_audio(sessions=sessions(db), storage=storage) == 0

        assert (await reread(db, meeting)).audio_deleted_at is None
        assert "meeting_audio_purge_failed" in caplog.text

    async def test_a_meeting_deleted_before_its_sweep_lands_is_skipped(
        self, db, world, storage, monkeypatch
    ):
        await self._kept(db, world, storage, expires=datetime.now(UTC) - timedelta(minutes=1))
        real = meeting_repo.lock

        async def deleted_first(session, meeting_id):
            await session.execute(Meeting.__table__.delete().where(Meeting.id == meeting_id))
            return await real(session, meeting_id)

        monkeypatch.setattr(transcripts.meeting_repo, "lock", deleted_first)

        assert await purge_expired_audio(sessions=sessions(db), storage=storage) == 0
