"""A meeting's recorded audio, and the transcript versions made from it (#2093).

A bot that records keeps each minute in file storage under
:func:`audio_prefix` and names it in `meeting_audio_segments`. A minute recorded
while the call showed no captions - Teams to an anonymous guest, captions a
tenant turned off - is transcribed at once into the live transcript
(:func:`transcribe_live`). Once the bot has left, the whole recording is
transcribed once more into a new version (:func:`final_pass`). That version
becomes the one read only where the live one holds no captions at all: speech to
text here hears a minute at a time and names a speaker only where the captions
named one alone in that minute, so where captions named who spoke the live
transcript stays the one read and the pass waits beside it for a person to
choose. The audio is deleted when it expires (:func:`purge_expired_audio`), or
with its meeting. Once the transcript settles - at once when there is no pass to
wait for, otherwise when the pass ends however it ends - the meeting assistant is
queued for its summary.

No session is held across more than one minute's transcription.
"""

import logging
import time
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from uuid import UUID, uuid4

import anyio
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import AppException, ConflictError
from app.db.models.meeting import (
    ACTIVE_MEETING_STATUSES,
    FinalPassStatus,
    LineSource,
    Meeting,
    MeetingAudioSegment,
    MeetingTranscriptVersion,
    TranscriptOrigin,
)
from app.db.session import get_worker_db_context
from app.repositories import agent_repo, meeting_repo, organization_repo
from app.services import transcription_usage
from app.services.background_jobs import enqueue
from app.services.file_storage import BaseFileStorage, get_file_storage
from app.services.meetings._audio import AudioClip
from app.services.meetings.summaries import queue_summary
from app.services.speech_to_text_settings import (
    ResolvedSpeechToText,
    SpeechToTextSettingsService,
    resolve,
)
from app.services.transcription import (
    RECORDING_EXTENSIONS,
    Recording,
    TranscriptionService,
    recording_type,
)
from app.services.transcription_usage import TranscriptionCall
from app.worker.jobs import (
    TRANSCRIBE_MEETING,
    TRANSCRIBE_MEETING_AUDIO,
    TranscribeMeeting,
    TranscribeMeetingAudio,
)

logger = logging.getLogger(__name__)

type SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]
type StorageFactory = Callable[[], BaseFileStorage]

PURGE_BATCH = 200
"""Meetings whose audio one sweep deletes; the rest wait for the next."""

NO_ENGINE_ERROR = (
    "Nobody has chosen a speech-to-text provider for this agent or the organization, "
    "so the recording could not be transcribed."
)
UNREADABLE_ERROR = "A recorded minute could not be read back from file storage."
CANCELLED_ERROR = "The transcription was stopped by its worker before it finished."
LOST_ERROR = "The transcription's job ended before it finished."
EMPTY_ERROR = (
    "The recording was transcribed to nothing, though the live transcript holds what was "
    "said; the live transcript stays the one read."
)

_ACTIVE = frozenset(status.value for status in ACTIVE_MEETING_STATUSES)

SPEAKER_GAP = timedelta(seconds=15)
"""The longest stretch of a minute without a caption line that still lets its captions name
who spoke the whole of it."""


def organization_audio_prefix(organization_id: UUID) -> str:
    """Every meeting's audio of one organization, for its teardown."""
    return f"meetings/{organization_id}/"


def audio_prefix(organization_id: UUID, meeting_id: UUID) -> str:
    """Where a meeting's recorded minutes are kept; everything under it goes with the audio."""
    return f"{organization_audio_prefix(organization_id)}{meeting_id}/audio/"


async def audio_prefixes_of_user(db: AsyncSession, user_id: UUID) -> list[str]:
    """Where the audio of every meeting a person sent a bot to is kept, read before their account goes."""
    return [
        audio_prefix(org, meeting) for org, meeting in await meeting_repo.ids_of_user(db, user_id)
    ]


def final_job_key(meeting_id: UUID) -> str:
    return f"meeting-final:{meeting_id}"


async def after_call(db: AsyncSession, meeting: Meeting) -> None:
    """Close the live transcript of a meeting whose bot just left, and queue its final pass.

    Called in the transaction that closed the row. The audio's expiry starts now
    whether or not a minute was kept, so one the bot hands over after its row
    closed is deleted with the rest.
    """
    await meeting_repo.close_live_version(db, meeting)
    if not meeting.records_audio:
        status = FinalPassStatus.OFF
    elif meeting.audio_segments == 0:
        status = FinalPassStatus.UNAVAILABLE
    else:
        status = FinalPassStatus.QUEUED
        await enqueue(
            db,
            TRANSCRIBE_MEETING,
            _queue_final_pass(meeting),
            organization_id=meeting.organization_id,
            dedupe_key=final_job_key(meeting.id),
        )
    meeting.final_status = status.value
    if meeting.records_audio:
        meeting.audio_expires_at = datetime.now(UTC) + timedelta(
            days=settings.MEETING_AUDIO_RETENTION_DAYS
        )
    await db.flush()
    if status is not FinalPassStatus.QUEUED:
        await queue_summary(db, meeting, created_by=None)


_RETRIED = frozenset({FinalPassStatus.FAILED.value, FinalPassStatus.UNAVAILABLE.value})
"""The pass statuses a recording is transcribed again from."""


def _queue_final_pass(meeting: Meeting) -> TranscribeMeeting:
    return TranscribeMeeting(organization_id=meeting.organization_id, meeting_id=meeting.id)


async def transcribe_again(db: AsyncSession, meeting: Meeting) -> None:
    """Queue the recording's transcription again, after it failed or could not run.

    The caller holds the meeting's row. The new pass writes a version of its own;
    the summary already written stays, and its owner asks for another of it.

    Raises:
        ConflictError: Nothing to run it on: no recording, deleted or past its
            retention, or a pass that did not fail.
    """
    expired = meeting.audio_expires_at is not None and meeting.audio_expires_at <= datetime.now(UTC)
    if (
        meeting.final_status not in _RETRIED
        or meeting.audio_segments == 0
        or meeting.audio_deleted_at is not None
        or expired
    ):
        raise ConflictError(
            message="This meeting has no recording left to transcribe again",
            details={"meeting_id": meeting.id, "final_status": meeting.final_status},
        )
    meeting.final_status = FinalPassStatus.QUEUED.value
    meeting.final_error = None
    await enqueue(
        db,
        TRANSCRIBE_MEETING,
        _queue_final_pass(meeting),
        organization_id=meeting.organization_id,
        dedupe_key=final_job_key(meeting.id),
    )
    await db.flush()


async def store_clips(
    organization_id: UUID,
    meeting_id: UUID,
    clips: list[AudioClip],
    *,
    captioned: bool,
    sessions: SessionFactory,
    storage: StorageFactory = get_file_storage,
) -> None:
    """Keep each recorded minute, and transcribe it at once when the call showed no captions.

    The bytes are written before the row that names them, so a row never names
    a file that is not there; a file whose meeting was deleted, stopped keeping
    audio or closed meanwhile is removed again. A bot hands over its last minutes
    before its row closes, so one arriving later is from a bot the sweep already
    closed, and its final pass has chosen the minutes it reads.
    """
    files = storage()
    for clip in clips:
        base = recording_type(clip.mime_type)
        path = f"{audio_prefix(organization_id, meeting_id)}{uuid4().hex}.{RECORDING_EXTENSIONS.get(base, 'webm')}"
        await files.save_at(path, clip.content)
        async with sessions() as db:
            meeting = await meeting_repo.lock(db, meeting_id)
            kept = (
                meeting is not None
                and meeting.records_audio
                and meeting.audio_deleted_at is None
                and meeting.status in _ACTIVE
            )
            if meeting is not None and kept:
                segment = await meeting_repo.add_segment(
                    db,
                    meeting,
                    storage_path=path,
                    mime_type=base,
                    started_at=clip.started_at,
                    duration_ms=clip.duration_ms,
                    size=len(clip.content),
                    live=not captioned,
                )
                if not captioned:
                    await enqueue(
                        db,
                        TRANSCRIBE_MEETING_AUDIO,
                        TranscribeMeetingAudio(
                            organization_id=organization_id, meeting_id=meeting_id, seq=segment.seq
                        ),
                        organization_id=organization_id,
                    )
        if not kept:
            await files.delete(path)


async def speech_engine(
    db: AsyncSession, *, organization_id: UUID, agent_id: UUID | None
) -> ResolvedSpeechToText | None:
    """The speech to text the agent dictates with, or the organization's without one."""
    if agent_id is not None:
        agent = await agent_repo.get(db, agent_id, organization_id=organization_id)
        if agent is not None:
            return await SpeechToTextSettingsService(db).for_agent(agent)
    organization = await organization_repo.get_by_id(db, organization_id)
    return resolve(organization=organization, agent=None) if organization is not None else None


async def _engine(db: AsyncSession, meeting: Meeting) -> ResolvedSpeechToText | None:
    """The speech to text the meeting's agent dictates with, or the organization's once it is gone."""
    return await speech_engine(
        db, organization_id=meeting.organization_id, agent_id=meeting.agent_id
    )


@dataclass(frozen=True)
class _Minute:
    """A recorded segment as a transcription reads it, outside any session."""

    storage_path: str
    mime_type: str
    started_at: datetime
    duration_ms: int


async def _transcribe(
    db: AsyncSession,
    meeting: Meeting,
    minute: _Minute,
    content: bytes,
    engine: ResolvedSpeechToText,
) -> str:
    """What was said in one minute, recorded against the member who sent the bot.

    An empty minute - nobody spoke - is `""`, not a failure.

    Raises:
        AppException: The provider refused or failed it; its usage row is written first.
    """
    call = TranscriptionCall(
        organization_id=meeting.organization_id,
        surface="meeting",
        provider=engine.provider,
        model=engine.model,
        requested_by_user_id=meeting.user_id,
        agent_id=meeting.agent_id,
        secret_id=engine.secret_id,
    )
    seconds = minute.duration_ms / 1000
    started = time.monotonic()
    try:
        result = await TranscriptionService(db).transcribe(
            Recording(
                content=content,
                filename=f"meeting.{RECORDING_EXTENSIONS.get(minute.mime_type, 'webm')}",
                mime_type=minute.mime_type,
            ),
            organization_id=meeting.organization_id,
            provider=engine.provider,
            model=engine.model,
            secret_id=engine.secret_id,
            shared_key=engine.shared_key,
            language=engine.language,
        )
    except AppException as exc:
        await transcription_usage.record(
            db,
            call,
            input_bytes=len(content),
            audio_seconds=seconds,
            duration_ms=int((time.monotonic() - started) * 1000),
            failure=exc,
        )
        if (exc.details or {}).get("reason") == "empty":
            return ""
        raise
    await transcription_usage.record(
        db,
        call,
        input_bytes=len(content),
        audio_seconds=result.audio_seconds if result.audio_seconds is not None else seconds,
        duration_ms=int((time.monotonic() - started) * 1000),
    )
    return result.text


async def transcribe_live(
    payload: TranscribeMeetingAudio,
    *,
    sessions: SessionFactory = get_worker_db_context,
    storage: StorageFactory = get_file_storage,
) -> None:
    """Transcribe one minute the call showed no captions for into the live transcript.

    A minute that fails is logged and left for the final pass; the bot goes on. Nothing
    is written once the owner deleted the audio or the transcript, or once the minute
    was settled, checked again under the meeting's lock, since any of them can happen
    while the minute is being transcribed.
    However it ends, the minute is then settled, in the same transaction.
    """
    async with sessions() as db:
        await _hear_live(db, payload, storage)
        await _settle_live(db, payload)


async def settle_lost_live_minute(
    payload: TranscribeMeetingAudio,
    reason: str,
    *,
    sessions: SessionFactory = get_worker_db_context,
) -> None:
    """Settle a minute whose live transcription job ended for good without settling it."""
    del reason
    async with sessions() as db:
        await _settle_live(db, payload)


async def _hear_live(
    db: AsyncSession, payload: TranscribeMeetingAudio, storage: StorageFactory
) -> None:
    meeting = await meeting_repo.get(
        db, payload.meeting_id, organization_id=payload.organization_id
    )
    if meeting is None or _erased(meeting):
        return
    segment = await meeting_repo.get_segment(db, meeting.id, payload.seq)
    engine = await _engine(db, meeting)
    if segment is not None and await _partly_captioned(db, segment):
        # The captions wrote part of it: its text, a single line for the whole minute,
        # would repeat what they wrote. The pass after the call hears it in full.
        logger.info("meeting_live_minute_partly_captioned", extra={"meeting_id": str(meeting.id)})
        return
    if segment is None or segment.live_settled or engine is None:
        if engine is None:
            logger.info(
                "meeting_live_transcription_unconfigured", extra={"meeting_id": str(meeting.id)}
            )
        return
    minute = _Minute(
        segment.storage_path, segment.mime_type, segment.started_at, segment.duration_ms
    )
    content = await storage().load(minute.storage_path)
    try:
        text = await _transcribe(db, meeting, minute, content, engine)
    except AppException:
        logger.warning("meeting_live_transcription_failed", extra={"meeting_id": str(meeting.id)})
        return
    locked = await meeting_repo.lock(db, meeting.id)
    # A minute settled meanwhile - given up on when its job died - may already have let
    # the summary be written: a line heard now would change what it read.
    await db.refresh(segment)
    if text and locked is not None and not _erased(locked) and not segment.live_settled:
        await meeting_repo.append_lines(
            db, locked, lines=[("", text, minute.started_at)], source=LineSource.SPEECH_TO_TEXT
        )


async def _partly_captioned(db: AsyncSession, segment: MeetingAudioSegment) -> bool:
    end = segment.started_at + timedelta(milliseconds=segment.duration_ms)
    return await meeting_repo.captioned_between(
        db, segment.meeting_id, start=segment.started_at, end=end
    )


async def _settle_live(db: AsyncSession, payload: TranscribeMeetingAudio) -> None:
    """Mark the minute heard, and summarize the meeting if it was the last one waited for."""
    meeting = await meeting_repo.lock(db, payload.meeting_id)
    if meeting is None or meeting.organization_id != payload.organization_id:
        return
    await meeting_repo.settle_live_segment(db, meeting.id, payload.seq)
    await summarize_once_heard(db, meeting)


async def summarize_once_heard(db: AsyncSession, meeting: Meeting) -> None:
    """Queue the automatic summary once the final pass settled and every live minute was heard.

    The caller holds the meeting's row: the pass ending and the last live minute
    settling each check under that lock, so exactly one of them queues it.
    """
    if (
        meeting.final_status in (None, FinalPassStatus.QUEUED.value, FinalPassStatus.RUNNING.value)
        or meeting.last_summary_number
        or await meeting_repo.live_segments_unsettled(db, meeting.id)
    ):
        return
    await queue_summary(db, meeting, created_by=None)


def _erased(meeting: Meeting) -> bool:
    """Whether the owner deleted what a live minute would be read from or written to."""
    return meeting.audio_deleted_at is not None or meeting.transcript_erased_at is not None


def _pass_open(meeting: Meeting, version: MeetingTranscriptVersion) -> bool:
    """Whether the final pass writing `version` still runs over a recording that is kept."""
    return (
        meeting.final_status == FinalPassStatus.RUNNING.value
        and meeting.audio_deleted_at is None
        and version.status == "building"
    )


def speaker_in(minute: _Minute, captions: list[tuple[datetime, str]]) -> str:
    """The one speaker the captions named throughout `minute`, or `""` when unsure.

    The minute's text is one line, so it is given a name only when the captions named
    one speaker and nobody else, and showed no gap longer than `SPEAKER_GAP` in it: a
    stretch with no captions could be anyone, and naming it would put another person's
    words, and commitments, in that speaker's mouth.
    """
    end = minute.started_at + timedelta(milliseconds=minute.duration_ms)
    within = sorted((at, speaker) for at, speaker in captions if minute.started_at <= at < end)
    named = {speaker for _, speaker in within}
    marks = [minute.started_at, *(at for at, _ in within), end]
    covered = all(later - earlier <= SPEAKER_GAP for earlier, later in pairwise(marks))
    return named.pop() if len(named) == 1 and "" not in named and covered else ""


async def _fail(db: AsyncSession, meeting_id: UUID, number: int, error: str) -> None:
    await _end(db, meeting_id, number=number, status=FinalPassStatus.FAILED, error=error[:500])


async def _end(
    db: AsyncSession,
    meeting_id: UUID,
    *,
    number: int,
    status: FinalPassStatus,
    error: str | None,
    current: bool = False,
) -> None:
    """End a final pass, and summarize the transcript it settled.

    Nothing once the meeting is gone, or once its owner deleted the audio or the
    transcript while the pass ran: the deletion settled it, and a pass ending after
    it must not put back the version, the status or a summary of what was deleted.
    """
    meeting = await meeting_repo.lock(db, meeting_id)
    if meeting is None or meeting.final_status not in (
        FinalPassStatus.QUEUED.value,
        FinalPassStatus.RUNNING.value,
    ):
        return
    await meeting_repo.end_final_pass(
        db, meeting_id, number=number, status=status, error=error, current=current
    )
    await db.refresh(meeting)
    await summarize_once_heard(db, meeting)


AUDIO_DELETED_ERROR = "The recording was deleted before it was transcribed."


async def stop_final_pass(db: AsyncSession, meeting: Meeting) -> bool:
    """End a final pass whose recording was just deleted; whether one was queued or running.

    The caller holds the meeting's row. The version it was writing keeps the lines
    already heard and reads as failed; the summary that waited for it is not queued
    here, as the caller may be deleting the transcript too.
    """
    if meeting.final_status not in (FinalPassStatus.QUEUED.value, FinalPassStatus.RUNNING.value):
        return False
    await meeting_repo.abandon_final_versions(db, meeting.id, error=AUDIO_DELETED_ERROR)
    meeting.final_status = FinalPassStatus.UNAVAILABLE.value
    meeting.final_error = None
    return True


async def settle_lost_final_pass(
    payload: TranscribeMeeting, reason: str, *, sessions: SessionFactory = get_worker_db_context
) -> None:
    """Fail a final pass whose job ended for good without the pass ending it."""
    del reason
    async with sessions() as db:
        meeting = await meeting_repo.lock(db, payload.meeting_id)
        if meeting is None or meeting.final_status not in (
            FinalPassStatus.QUEUED.value,
            FinalPassStatus.RUNNING.value,
        ):
            return
        version = await meeting_repo.latest_final_version(db, meeting.id)
        if version is None:
            meeting.final_status = FinalPassStatus.FAILED.value
            meeting.final_error = LOST_ERROR
            await summarize_once_heard(db, meeting)
            return
        await _end(db, meeting.id, number=version, status=FinalPassStatus.FAILED, error=LOST_ERROR)


async def final_pass(
    payload: TranscribeMeeting,
    *,
    sessions: SessionFactory = get_worker_db_context,
    storage: StorageFactory = get_file_storage,
) -> None:
    """Transcribe the whole recording into a new version, a minute and a transaction at a time."""
    async with sessions() as db:
        meeting = await meeting_repo.lock(db, payload.meeting_id)
        if (
            meeting is None
            or meeting.organization_id != payload.organization_id
            or meeting.final_status != FinalPassStatus.QUEUED.value
        ):
            return
        engine = await _engine(db, meeting)
        segments = await meeting_repo.list_segments(db, meeting.id)
        if engine is None or not segments or meeting.audio_deleted_at is not None:
            meeting.final_status = FinalPassStatus.UNAVAILABLE.value
            meeting.final_error = NO_ENGINE_ERROR if engine is None and segments else None
            # The summary waited for this pass; it is written from the captions instead.
            await summarize_once_heard(db, meeting)
            return
        version = await meeting_repo.add_version(
            db, meeting, origin=TranscriptOrigin.FINAL, provider=engine.provider, model=engine.model
        )
        meeting.final_status = FinalPassStatus.RUNNING.value
        number = version.number
        minutes = [
            _Minute(s.storage_path, s.mime_type, s.started_at, s.duration_ms) for s in segments
        ]
        captions = [
            (line.spoken_at, line.speaker)
            for line in await meeting_repo.list_lines(db, meeting.id)
            if line.source == LineSource.CAPTIONS.value
        ]
    try:
        await _transcribe_minutes(payload, number, minutes, captions, engine, sessions, storage)
    except anyio.get_cancelled_exc_class():
        with anyio.CancelScope(shield=True):
            async with sessions() as db:
                await _fail(db, payload.meeting_id, number, CANCELLED_ERROR)
        raise


async def _transcribe_minutes(
    payload: TranscribeMeeting,
    number: int,
    minutes: list[_Minute],
    captions: list[tuple[datetime, str]],
    engine: ResolvedSpeechToText,
    sessions: SessionFactory,
    storage: StorageFactory,
) -> None:
    files = storage()
    for minute in minutes:
        async with sessions() as db:
            meeting = await meeting_repo.get(
                db, payload.meeting_id, organization_id=payload.organization_id
            )
            version = await meeting_repo.get_version(db, payload.meeting_id, number)
            if meeting is None or version is None or not _pass_open(meeting, version):
                return
            try:
                content = await files.load(minute.storage_path)
            except Exception:
                logger.warning(
                    "meeting_audio_unreadable", extra={"meeting_id": str(meeting.id)}, exc_info=True
                )
                await _fail(db, meeting.id, number, UNREADABLE_ERROR)
                return
            try:
                text = await _transcribe(db, meeting, minute, content, engine)
            except AppException as exc:
                await _fail(db, meeting.id, number, exc.message)
                return
            # Deleted while the minute was heard - the meeting, its recording, or its
            # transcript with this version: the lines must not come back.
            locked = await meeting_repo.lock(db, meeting.id)
            version = await meeting_repo.get_version(db, meeting.id, number)
            if locked is None or version is None or not _pass_open(locked, version):
                return
            if text:
                await meeting_repo.add_version_lines(
                    db,
                    version,
                    lines=[(speaker_in(minute, captions), text, minute.started_at)],
                    source=LineSource.SPEECH_TO_TEXT,
                )
    async with sessions() as db:
        heard = await meeting_repo.get_version(db, payload.meeting_id, number)
        meeting = await meeting_repo.get(
            db, payload.meeting_id, organization_id=payload.organization_id
        )
        # Nothing heard where the live transcript holds speech is a pass that went wrong,
        # not a silent call: it is not made the one read, and can be run again.
        live_lines = 0 if meeting is None else meeting.transcript_lines
        if heard is not None and heard.lines == 0 and live_lines > 0:
            await _fail(db, payload.meeting_id, number, EMPTY_ERROR)
            return
        await _end(
            db,
            payload.meeting_id,
            number=number,
            status=FinalPassStatus.READY,
            error=None,
            current=not captions,
        )


async def purge_expired_audio(
    *,
    sessions: SessionFactory = get_worker_db_context,
    storage: StorageFactory = get_file_storage,
) -> int:
    """Delete the audio of meetings whose retention passed. Returns for how many meetings.

    Each meeting's files go before its rows, so a failure leaves rows naming
    files that may be gone, which the next sweep deletes again, never files no
    row names. One that fails is logged and left for the next sweep.
    """
    now = datetime.now(UTC)
    async with sessions() as db:
        expired = [
            (row.organization_id, row.id)
            for row in await meeting_repo.list_audio_expired(db, before=now, limit=PURGE_BATCH)
        ]
    files = storage()
    purged = 0
    for organization_id, meeting_id in expired:
        try:
            await files.delete_prefix(audio_prefix(organization_id, meeting_id))
            async with sessions() as db:
                meeting = await meeting_repo.lock(db, meeting_id)
                if meeting is None:
                    continue
                await meeting_repo.delete_segments(db, meeting_id)
                meeting.audio_deleted_at = now
                if await stop_final_pass(db, meeting):
                    await summarize_once_heard(db, meeting)
            purged += 1
        except Exception:
            logger.warning(
                "meeting_audio_purge_failed", extra={"meeting_id": str(meeting_id)}, exc_info=True
            )
    return purged
