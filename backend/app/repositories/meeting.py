"""Meetings: their rows, transcript versions and lines, recorded audio, the people in
them, their shares, attachments, series, corrections, summaries, the action items
heard in them, the assistant's settings and their chat (#2093).

Writes flush, never commit. Readers are tenant-scoped, except :func:`list_stale`,
which belongs to the reaper, and the writers the bot's own job calls with the id
it was handed.
"""

from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID

from sqlalchemy import (
    Integer,
    and_,
    case,
    exists,
    false,
    func,
    literal,
    or_,
    select,
    text,
    tuple_,
)
from sqlalchemy import delete as sql_delete
from sqlalchemy import update as sql_update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.chat_file import ChatFile
from app.db.models.conversation import Conversation
from app.db.models.meeting import (
    ACTIVE_MEETING_STATUSES,
    LIVE_VERSION,
    AttachmentKind,
    AutoJoin,
    CalendarJoinStatus,
    CandidateState,
    ChatAnswerStatus,
    CorrectionKind,
    FileRemovalStatus,
    FinalPassStatus,
    LineSource,
    Meeting,
    MeetingAssistantSettings,
    MeetingAttachment,
    MeetingAudioSegment,
    MeetingCalendarJoin,
    MeetingCalendarSettings,
    MeetingChatMessage,
    MeetingCorrection,
    MeetingFileRemoval,
    MeetingGoogleAccount,
    MeetingParticipant,
    MeetingSeries,
    MeetingShare,
    MeetingStatus,
    MeetingSummary,
    MeetingTaskCandidate,
    MeetingTranscriptLine,
    MeetingTranscriptVersion,
    ParticipantSource,
    SummaryOrigin,
    SummaryStatus,
    TranscriptOrigin,
)
from app.db.models.organization import OrganizationMember
from app.db.models.user import User

_ACTIVE = [status.value for status in ACTIVE_MEETING_STATUSES]

RECORDING_GAP = timedelta(seconds=3)
"""Silence between two recorded minutes the recorder's own restart can leave; longer is a gap."""


async def google_account_id(db: AsyncSession, *, organization_id: UUID) -> UUID | None:
    """Check configuration without loading any credentials."""
    return await db.scalar(
        select(MeetingGoogleAccount.id).where(
            MeetingGoogleAccount.organization_id == organization_id
        )
    )


async def google_account(
    db: AsyncSession, *, organization_id: UUID, account_id: UUID
) -> MeetingGoogleAccount | None:
    return await db.scalar(
        select(MeetingGoogleAccount).where(
            MeetingGoogleAccount.organization_id == organization_id,
            MeetingGoogleAccount.id == account_id,
        )
    )


async def add_google_account(
    db: AsyncSession, *, organization_id: UUID, sealed_state: str, secret_key_version: int
) -> bool:
    """Two administrators can sign in concurrently. Only the first to confirm can connect."""
    account_id = await db.scalar(
        pg_insert(MeetingGoogleAccount)
        .values(
            organization_id=organization_id,
            sealed_state=sealed_state,
            secret_key_version=secret_key_version,
        )
        .on_conflict_do_nothing(index_elements=[MeetingGoogleAccount.organization_id])
        .returning(MeetingGoogleAccount.id)
    )
    return account_id is not None


async def disconnect_google_account(
    db: AsyncSession, *, organization_id: UUID, account_id: UUID
) -> bool:
    removed = await db.scalar(
        sql_delete(MeetingGoogleAccount)
        .where(
            MeetingGoogleAccount.organization_id == organization_id,
            MeetingGoogleAccount.id == account_id,
        )
        .returning(MeetingGoogleAccount.id)
    )
    return removed is not None


async def create(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    agent_id: UUID | None,
    conversation_id: UUID | None,
    run_id: UUID | None,
    request_key: UUID,
    sandbox_connection_id: UUID,
    platform: str,
    url: str,
    guest_name: str,
    caption_language: str | None,
    records_audio: bool,
    answers_chat: bool,
    max_seconds: int,
    lobby_timeout_seconds: int,
    now: datetime,
    project_id: UUID | None = None,
    series_id: UUID | None = None,
    shows_avatar: bool = False,
    google_account_id: UUID | None = None,
) -> Meeting:
    meeting = Meeting(
        organization_id=organization_id,
        user_id=user_id,
        agent_id=agent_id,
        conversation_id=conversation_id,
        run_id=run_id,
        request_key=request_key,
        sandbox_connection_id=sandbox_connection_id,
        platform=platform,
        url=url,
        guest_name=guest_name,
        google_account_id=google_account_id,
        caption_language=caption_language,
        caption_language_applied=False,
        records_audio=records_audio,
        answers_chat=answers_chat,
        shows_avatar=shows_avatar,
        audio_segments=0,
        audio_bytes=0,
        audio_gap_ms=0,
        current_version=LIVE_VERSION,
        revision=0,
        project_id=project_id,
        series_id=series_id,
        max_seconds=max_seconds,
        lobby_timeout_seconds=lobby_timeout_seconds,
        status=MeetingStatus.JOINING.value,
        captions_on=False,
        transcript_lines=0,
        heartbeat_at=now,
    )
    db.add(meeting)
    await db.flush()
    db.add(
        MeetingTranscriptVersion(
            meeting_id=meeting.id,
            number=LIVE_VERSION,
            origin=TranscriptOrigin.LIVE.value,
            status="building",
            lines=0,
        )
    )
    await db.flush()
    await db.refresh(meeting)
    return meeting


async def lock_admission(db: AsyncSession) -> None:
    """Serialize sending bots until the caller's transaction ends.

    One lock for the whole deployment: a send is rare, and its checks - the request
    key, the same call, the organization's and the deployment's limits - all read
    rows another send may be about to write.
    """
    await db.execute(select(func.pg_advisory_xact_lock(func.hashtextextended("meetings:join", 0))))


async def get(db: AsyncSession, meeting_id: UUID, *, organization_id: UUID) -> Meeting | None:
    result = await db.execute(
        select(Meeting).where(Meeting.id == meeting_id, Meeting.organization_id == organization_id)
    )
    return result.scalar_one_or_none()


async def get_by_request_key(db: AsyncSession, request_key: UUID) -> Meeting | None:
    result = await db.execute(select(Meeting).where(Meeting.request_key == request_key))
    return result.scalar_one_or_none()


async def active_for_call(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID, call: str
) -> Meeting | None:
    """The member's bot already in (or on its way into) this call, if any.

    `call` is a canonical meeting link without its query: a link that differs
    only there - another `authuser` - is the same call.
    """
    result = await db.execute(
        select(Meeting)
        .where(
            Meeting.organization_id == organization_id,
            Meeting.user_id == user_id,
            func.split_part(Meeting.url, "?", 1) == call,
            Meeting.status.in_(_ACTIVE),
        )
        .order_by(Meeting.created_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def latest(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID, conversation_id: UUID | None
) -> Meeting | None:
    """The member's newest meeting, from this conversation when one is named."""
    query = select(Meeting).where(
        Meeting.organization_id == organization_id, Meeting.user_id == user_id
    )
    if conversation_id is not None:
        query = query.where(Meeting.conversation_id == conversation_id)
    result = await db.execute(query.order_by(Meeting.created_at.desc()).limit(1))
    return result.scalar_one_or_none()


async def count_active(db: AsyncSession, *, organization_id: UUID | None = None) -> int:
    """Bots in (or on their way into) calls: the organization's, or the deployment's with none."""
    query = select(func.count()).select_from(Meeting).where(Meeting.status.in_(_ACTIVE))
    if organization_id is not None:
        query = query.where(Meeting.organization_id == organization_id)
    result = await db.execute(query)
    return int(result.scalar_one())


async def update_active(
    db: AsyncSession, meeting_id: UUID, *, organization_id: UUID, values: dict[str, object]
) -> Meeting | None:
    """Write `values` only while the bot is still active; `None` once the row has closed.

    One conditional statement, so a report the bot sends just as the sweep closes its
    row cannot reopen it.
    """
    result = await db.execute(
        sql_update(Meeting)
        .where(
            Meeting.id == meeting_id,
            Meeting.organization_id == organization_id,
            Meeting.status.in_(_ACTIVE),
        )
        .values(**values)
        .returning(Meeting)
        .execution_options(synchronize_session=False, populate_existing=True)
    )
    return result.scalar_one_or_none()


async def request_stop(db: AsyncSession, meeting_id: UUID, *, at: datetime) -> Meeting | None:
    """Ask the job holding the call to leave, and return the row as it now is.

    The first request's time is kept, and a meeting that closed meanwhile is
    returned unchanged; `None` when it was deleted meanwhile.
    """
    asking = and_(Meeting.status.in_(_ACTIVE), Meeting.stop_requested_at.is_(None))
    result = await db.execute(
        sql_update(Meeting)
        .where(Meeting.id == meeting_id)
        .values(stop_requested_at=case((asking, at), else_=Meeting.stop_requested_at))
        .returning(Meeting)
        .execution_options(populate_existing=True)
    )
    await db.flush()
    return result.scalar_one_or_none()


async def heartbeat(db: AsyncSession, meeting_id: UUID, *, at: datetime) -> Meeting | None:
    """Stamp the bot's heartbeat on an active row; `None` once the row is closed."""
    result = await db.execute(
        sql_update(Meeting)
        .where(Meeting.id == meeting_id, Meeting.status.in_(_ACTIVE))
        .values(heartbeat_at=at)
        .returning(Meeting)
    )
    return result.scalar_one_or_none()


async def close_stale(
    db: AsyncSession, meeting_id: UUID, *, before: datetime, values: dict[str, object]
) -> Meeting | None:
    """Close the row only if it is still active and silent since before `before`. Reaper only.

    One conditional statement, so a bot that beat after the reaper listed it keeps
    its row: `None` then, and the reaper leaves its sandbox alone.
    """
    result = await db.execute(
        sql_update(Meeting)
        .where(
            Meeting.id == meeting_id,
            Meeting.status.in_(_ACTIVE),
            Meeting.heartbeat_at < before,
        )
        .values(**values)
        .returning(Meeting)
        .execution_options(synchronize_session=False, populate_existing=True)
    )
    return result.scalar_one_or_none()


async def append_lines(
    db: AsyncSession,
    meeting: Meeting,
    *,
    lines: Sequence[tuple[str, str, datetime]],
    source: LineSource = LineSource.CAPTIONS,
) -> None:
    """Add `(speaker, text, spoken_at)` lines to the live transcript after its last one, in order.

    The caller holds the row from :func:`heartbeat` or :func:`lock`, so two writers
    to one meeting - the bot and a live transcription - never take the same `seq`.
    """
    if not lines:
        return
    first = meeting.transcript_lines
    db.add_all(
        MeetingTranscriptLine(
            meeting_id=meeting.id,
            version=LIVE_VERSION,
            seq=first + offset,
            source=source.value,
            speaker=speaker,
            text=text,
            spoken_at=at,
        )
        for offset, (speaker, text, at) in enumerate(lines)
    )
    meeting.transcript_lines = first + len(lines)
    # The live version counts its lines as they come, a minute transcribed late included.
    await db.execute(
        sql_update(MeetingTranscriptVersion)
        .where(
            MeetingTranscriptVersion.meeting_id == meeting.id,
            MeetingTranscriptVersion.number == LIVE_VERSION,
        )
        .values(lines=MeetingTranscriptVersion.lines + len(lines))
        .execution_options(synchronize_session=False)
    )
    if source is LineSource.CAPTIONS:
        meeting.last_caption_at = lines[-1][2]
        await _note_speakers(db, meeting.id, {speaker for speaker, _, _ in lines if speaker})
    await db.flush()


async def _note_speakers(db: AsyncSession, meeting_id: UUID, speakers: set[str]) -> None:
    """Make each speaker the captions named a participant, once."""
    if not speakers:
        return
    await db.execute(
        pg_insert(MeetingParticipant)
        .values(
            [
                {
                    "meeting_id": meeting_id,
                    "name": speaker,
                    "speaker": speaker,
                    "source": ParticipantSource.CAPTIONS.value,
                }
                for speaker in sorted(speakers)
            ]
        )
        .on_conflict_do_nothing(
            index_elements=["meeting_id", "speaker"], index_where=text("speaker IS NOT NULL")
        )
    )


async def lock(db: AsyncSession, meeting_id: UUID) -> Meeting | None:
    """The meeting's row, locked until the caller's transaction ends; `None` once deleted."""
    result = await db.execute(
        select(Meeting)
        .where(Meeting.id == meeting_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return result.scalar_one_or_none()


async def list_lines(
    db: AsyncSession,
    meeting_id: UUID,
    *,
    version: int = LIVE_VERSION,
    last: int | None = None,
    after: int | None = None,
) -> list[MeetingTranscriptLine]:
    """One version's lines in the order they were said; only the final `last` when given,
    and only those added after line `after` when that is given.

    A minute the captions missed is heard after the captions that followed it, so its
    lines carry later sequence numbers than the speech they came before: `after` follows
    the order lines were added in, not the order they were said in.
    """
    query = select(MeetingTranscriptLine).where(
        MeetingTranscriptLine.meeting_id == meeting_id,
        MeetingTranscriptLine.version == version,
    )
    if after is not None:
        query = query.where(MeetingTranscriptLine.seq > after)
    said = (MeetingTranscriptLine.spoken_at, MeetingTranscriptLine.seq)
    if last is None:
        result = await db.execute(query.order_by(*said))
        return list(result.scalars().all())
    result = await db.execute(query.order_by(*(column.desc() for column in said)).limit(last))
    return list(reversed(result.scalars().all()))


async def captioned_between(
    db: AsyncSession, meeting_id: UUID, *, start: datetime, end: datetime
) -> bool:
    """Whether the call's captions wrote any live line from `start` until `end`."""
    found = await db.scalar(
        select(MeetingTranscriptLine.id)
        .where(
            MeetingTranscriptLine.meeting_id == meeting_id,
            MeetingTranscriptLine.version == LIVE_VERSION,
            MeetingTranscriptLine.source == LineSource.CAPTIONS.value,
            MeetingTranscriptLine.spoken_at >= start,
            MeetingTranscriptLine.spoken_at < end,
        )
        .limit(1)
    )
    return found is not None


async def delete_closed(db: AsyncSession, meeting_id: UUID) -> Meeting | None:
    """Delete a meeting whose bot has left, and its transcript with it; `None` while the bot is not gone.

    One statement, so a bot still writing into its row is never deleted under it.
    """
    result = await db.execute(
        sql_delete(Meeting)
        .where(Meeting.id == meeting_id, Meeting.status.not_in(_ACTIVE))
        .returning(Meeting)
    )
    await db.flush()
    return result.scalar_one_or_none()


async def list_stale(db: AsyncSession, *, before: datetime, limit: int = 100) -> list[Meeting]:
    """Active rows whose job stopped beating before `before`, oldest first. Reaper only."""
    result = await db.execute(
        select(Meeting)
        .where(Meeting.status.in_(_ACTIVE), Meeting.heartbeat_at < before)
        .order_by(Meeting.heartbeat_at)
        .limit(limit)
    )
    return list(result.scalars().all())


async def add_segment(
    db: AsyncSession,
    meeting: Meeting,
    *,
    storage_path: str,
    mime_type: str,
    started_at: datetime,
    duration_ms: int,
    size: int,
    live: bool,
) -> MeetingAudioSegment:
    """Record one stored minute of audio after the meeting's last one.

    Time between the last minute's end and this one's start that is longer than
    `RECORDING_GAP` is added to the meeting's gap: nothing said in it was recorded.
    """
    previous = await get_segment(db, meeting.id, meeting.audio_segments - 1)
    if previous is not None:
        ended = previous.started_at + timedelta(milliseconds=previous.duration_ms)
        missed = started_at - ended
        if missed > RECORDING_GAP:
            meeting.audio_gap_ms += int(missed.total_seconds() * 1000)
    segment = MeetingAudioSegment(
        meeting_id=meeting.id,
        seq=meeting.audio_segments,
        storage_path=storage_path,
        mime_type=mime_type,
        started_at=started_at,
        duration_ms=duration_ms,
        bytes=size,
        live_transcribed=live,
    )
    db.add(segment)
    meeting.audio_segments += 1
    meeting.audio_bytes += size
    await db.flush()
    return segment


async def get_segment(db: AsyncSession, meeting_id: UUID, seq: int) -> MeetingAudioSegment | None:
    result = await db.execute(
        select(MeetingAudioSegment).where(
            MeetingAudioSegment.meeting_id == meeting_id, MeetingAudioSegment.seq == seq
        )
    )
    return result.scalar_one_or_none()


async def settle_live_segment(db: AsyncSession, meeting_id: UUID, seq: int) -> None:
    """Mark a minute's live transcription ended, whether it wrote a line or not."""
    await db.execute(
        sql_update(MeetingAudioSegment)
        .where(MeetingAudioSegment.meeting_id == meeting_id, MeetingAudioSegment.seq == seq)
        .values(live_settled=True)
    )


async def live_segments_unsettled(db: AsyncSession, meeting_id: UUID) -> bool:
    """Whether a minute sent for live transcription is still being heard."""
    return bool(
        await db.scalar(
            select(
                exists().where(
                    MeetingAudioSegment.meeting_id == meeting_id,
                    MeetingAudioSegment.live_transcribed.is_(True),
                    MeetingAudioSegment.live_settled.is_(False),
                )
            )
        )
    )


async def list_segments(db: AsyncSession, meeting_id: UUID) -> list[MeetingAudioSegment]:
    result = await db.execute(
        select(MeetingAudioSegment)
        .where(MeetingAudioSegment.meeting_id == meeting_id)
        .order_by(MeetingAudioSegment.seq)
    )
    return list(result.scalars().all())


async def get_version(
    db: AsyncSession, meeting_id: UUID, number: int
) -> MeetingTranscriptVersion | None:
    result = await db.execute(
        select(MeetingTranscriptVersion).where(
            MeetingTranscriptVersion.meeting_id == meeting_id,
            MeetingTranscriptVersion.number == number,
        )
    )
    return result.scalar_one_or_none()


async def add_version(
    db: AsyncSession,
    meeting: Meeting,
    *,
    origin: TranscriptOrigin,
    provider: str | None,
    model: str | None,
) -> MeetingTranscriptVersion:
    """Open the next numbered version, building; the caller holds the meeting's row."""
    result = await db.execute(
        select(func.coalesce(func.max(MeetingTranscriptVersion.number), 0)).where(
            MeetingTranscriptVersion.meeting_id == meeting.id
        )
    )
    version = MeetingTranscriptVersion(
        meeting_id=meeting.id,
        number=int(result.scalar_one()) + 1,
        origin=origin.value,
        status="building",
        provider=provider,
        model=model,
        lines=0,
    )
    db.add(version)
    await db.flush()
    return version


async def add_version_lines(
    db: AsyncSession,
    version: MeetingTranscriptVersion,
    *,
    lines: Sequence[tuple[str, str, datetime]],
    source: LineSource,
) -> None:
    """Add lines to a version that is not the live one, after its last."""
    db.add_all(
        MeetingTranscriptLine(
            meeting_id=version.meeting_id,
            version=version.number,
            seq=version.lines + offset,
            source=source.value,
            speaker=speaker,
            text=text,
            spoken_at=at,
        )
        for offset, (speaker, text, at) in enumerate(lines)
    )
    version.lines += len(lines)
    await db.flush()


async def set_chat_run(db: AsyncSession, message_id: UUID, run_id: UUID) -> None:
    """Record the run answering a chat message, as the run opens."""
    await db.execute(
        sql_update(MeetingChatMessage)
        .where(MeetingChatMessage.id == message_id)
        .values(run_id=run_id)
    )


async def set_summary_run(db: AsyncSession, summary_id: UUID, run_id: UUID) -> None:
    """Record the run writing a summary - and the decisions it keeps - as the run opens."""
    await db.execute(
        sql_update(MeetingSummary)
        .where(MeetingSummary.id == summary_id)
        .values(run_id=run_id, memory_run_id=run_id)
    )


async def lines_read(db: AsyncSession, meetings: Sequence[Meeting]) -> dict[UUID, int]:
    """Meeting id -> how many lines the transcript version it reads holds."""
    result = await db.execute(
        select(MeetingTranscriptVersion.meeting_id, MeetingTranscriptVersion.lines).where(
            tuple_(MeetingTranscriptVersion.meeting_id, MeetingTranscriptVersion.number).in_(
                [(meeting.id, meeting.current_version) for meeting in meetings]
            )
        )
    )
    return dict(result.tuples().all())


async def close_live_version(db: AsyncSession, meeting: Meeting) -> None:
    """Mark the live version ready; it has counted its lines as they came."""
    await db.execute(
        sql_update(MeetingTranscriptVersion)
        .where(
            MeetingTranscriptVersion.meeting_id == meeting.id,
            MeetingTranscriptVersion.number == LIVE_VERSION,
        )
        .values(status="ready")
        .execution_options(synchronize_session=False)
    )
    await db.flush()


async def list_audio_expired(db: AsyncSession, *, before: datetime, limit: int) -> list[Meeting]:
    """Meetings whose audio expired before `before` and is not deleted yet. Expiry sweep only."""
    result = await db.execute(
        select(Meeting)
        .where(Meeting.audio_expires_at < before, Meeting.audio_deleted_at.is_(None))
        .order_by(Meeting.audio_expires_at)
        .limit(limit)
    )
    return list(result.scalars().all())


async def delete_segments(db: AsyncSession, meeting_id: UUID) -> None:
    await db.execute(
        sql_delete(MeetingAudioSegment).where(MeetingAudioSegment.meeting_id == meeting_id)
    )
    await db.flush()


_TRANSCRIPT_CORRECTIONS = (CorrectionKind.LINE, CorrectionKind.SPEAKER, CorrectionKind.VERSION)
_SUMMARY_CORRECTIONS = (CorrectionKind.SUMMARY, CorrectionKind.SUMMARY_VERSION)
# Who a speaker is names a person, so it goes with the records too: their name and
# e-mail are not kept in the history once the people of the meeting are deleted.
_RECORD_CORRECTIONS = (CorrectionKind.TITLE, CorrectionKind.PROJECT, CorrectionKind.SPEAKER)


async def _delete_corrections(
    db: AsyncSession, meeting_id: UUID, kinds: Sequence[CorrectionKind]
) -> None:
    await db.execute(
        sql_delete(MeetingCorrection).where(
            MeetingCorrection.meeting_id == meeting_id,
            MeetingCorrection.kind.in_([kind.value for kind in kinds]),
        )
    )


async def erase_transcript(db: AsyncSession, meeting_id: UUID) -> None:
    """Every version of what was said, the call's chat and the edits made to either."""
    await db.execute(
        sql_delete(MeetingTranscriptLine).where(MeetingTranscriptLine.meeting_id == meeting_id)
    )
    await db.execute(
        sql_delete(MeetingTranscriptVersion).where(
            MeetingTranscriptVersion.meeting_id == meeting_id
        )
    )
    await db.execute(
        sql_delete(MeetingChatMessage).where(MeetingChatMessage.meeting_id == meeting_id)
    )
    await _delete_corrections(db, meeting_id, _TRANSCRIPT_CORRECTIONS)
    await db.flush()


async def fail_pending_summaries(db: AsyncSession, meeting_id: UUID, *, error: str) -> None:
    """Fail the summaries still queued or being written; their job then leaves them alone."""
    await db.execute(
        sql_update(MeetingSummary)
        .where(
            MeetingSummary.meeting_id == meeting_id,
            MeetingSummary.status.in_([SummaryStatus.QUEUED.value, SummaryStatus.RUNNING.value]),
        )
        .values(status=SummaryStatus.FAILED.value, error=error)
    )
    await db.flush()


async def erase_summaries(db: AsyncSession, meeting_id: UUID) -> list[UUID]:
    """Every summary, its action items and the edits made to them; the runs that wrote them.

    The runs are returned for what they left elsewhere, such as decisions kept in memory.
    A task already written to a task board is its own record and stays there.
    """
    run_ids = await summary_runs(db, meeting_id)
    await db.execute(
        sql_delete(MeetingTaskCandidate).where(MeetingTaskCandidate.meeting_id == meeting_id)
    )
    await db.execute(sql_delete(MeetingSummary).where(MeetingSummary.meeting_id == meeting_id))
    await _delete_corrections(db, meeting_id, _SUMMARY_CORRECTIONS)
    await db.flush()
    return run_ids


async def erase_records(db: AsyncSession, meeting_id: UUID) -> None:
    """Who was there and which speaker each was, what was attached, and title or project edits."""
    await db.execute(
        sql_delete(MeetingParticipant).where(MeetingParticipant.meeting_id == meeting_id)
    )
    await db.execute(
        sql_delete(MeetingAttachment).where(MeetingAttachment.meeting_id == meeting_id)
    )
    await _delete_corrections(db, meeting_id, _RECORD_CORRECTIONS)
    await db.flush()


async def summary_runs(db: AsyncSession, meeting_id: UUID) -> list[UUID]:
    """The runs that wrote the meeting's summaries, read before the meeting is deleted.

    Kept apart from the run rows, so a run retention removed still names the
    decisions it remembered.
    """
    runs = await db.scalars(
        select(MeetingSummary.memory_run_id).where(
            MeetingSummary.meeting_id == meeting_id, MeetingSummary.memory_run_id.is_not(None)
        )
    )
    return [run_id for run_id in runs.all() if run_id is not None]


async def ids_of_user(db: AsyncSession, user_id: UUID) -> list[tuple[UUID, UUID]]:
    """`(organization_id, meeting_id)` of every meeting the person sent a bot to."""
    result = await db.execute(
        select(Meeting.organization_id, Meeting.id).where(Meeting.user_id == user_id)
    )
    return [(row.organization_id, row.id) for row in result.all()]


async def latest_final_version(db: AsyncSession, meeting_id: UUID) -> int | None:
    """The number of the meeting's newest final-pass version, if a pass got as far as making one."""
    return await db.scalar(
        select(func.max(MeetingTranscriptVersion.number)).where(
            MeetingTranscriptVersion.meeting_id == meeting_id,
            MeetingTranscriptVersion.origin == TranscriptOrigin.FINAL.value,
        )
    )


async def abandon_final_versions(db: AsyncSession, meeting_id: UUID, *, error: str) -> None:
    """Mark the final-pass versions still being written as failed; the lines they hold stay."""
    await db.execute(
        sql_update(MeetingTranscriptVersion)
        .where(
            MeetingTranscriptVersion.meeting_id == meeting_id,
            MeetingTranscriptVersion.origin == TranscriptOrigin.FINAL.value,
            MeetingTranscriptVersion.status == "building",
        )
        .values(status="failed", error=error)
    )
    await db.flush()


async def end_final_pass(
    db: AsyncSession,
    meeting_id: UUID,
    *,
    number: int,
    status: FinalPassStatus,
    error: str | None,
    current: bool,
) -> None:
    """Record how a final pass ended, on the meeting and its version; nothing once the meeting is gone.

    `current` makes the version the one read.
    """
    await db.execute(
        sql_update(MeetingTranscriptVersion)
        .where(
            MeetingTranscriptVersion.meeting_id == meeting_id,
            MeetingTranscriptVersion.number == number,
        )
        .values(status="ready" if status is FinalPassStatus.READY else "failed", error=error)
    )
    values: dict[str, object] = {"final_status": status.value, "final_error": error}
    if current:
        values["current_version"] = number
    await db.execute(sql_update(Meeting).where(Meeting.id == meeting_id).values(**values))
    await db.flush()


async def conversation_project(db: AsyncSession, conversation_id: UUID) -> UUID | None:
    """The project the conversation is held in, if any."""
    return await db.scalar(
        select(Conversation.project_id).where(Conversation.id == conversation_id)
    )


async def earlier_for_call(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID, call: str
) -> Meeting | None:
    """The member's newest meeting at this call link, in any state, that is in no series
    and was never taken out of one."""
    result = await db.execute(
        select(Meeting)
        .where(
            Meeting.organization_id == organization_id,
            Meeting.user_id == user_id,
            func.split_part(Meeting.url, "?", 1) == call,
            Meeting.series_id.is_(None),
            Meeting.series_left.is_(False),
        )
        .order_by(Meeting.created_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def series_by_key(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID, key: str
) -> MeetingSeries | None:
    """The member's series by its key in this organization; another's stays apart."""
    result = await db.execute(
        select(MeetingSeries).where(
            MeetingSeries.organization_id == organization_id,
            MeetingSeries.user_id == user_id,
            MeetingSeries.key == key,
        )
    )
    return result.scalar_one_or_none()


async def get_series(
    db: AsyncSession, series_id: UUID, *, organization_id: UUID
) -> MeetingSeries | None:
    result = await db.execute(
        select(MeetingSeries).where(
            MeetingSeries.id == series_id, MeetingSeries.organization_id == organization_id
        )
    )
    return result.scalar_one_or_none()


async def remember_series_project(
    db: AsyncSession, series_id: UUID, project_id: UUID | None
) -> None:
    """Make `project_id` the project the series' later meetings go to."""
    await db.execute(
        sql_update(MeetingSeries).where(MeetingSeries.id == series_id).values(project_id=project_id)
    )
    await db.flush()


async def add_series(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID, platform: str, call: str, key: str
) -> MeetingSeries:
    series = MeetingSeries(
        organization_id=organization_id, user_id=user_id, platform=platform, call=call, key=key
    )
    db.add(series)
    await db.flush()
    return series


async def list_visible(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    project_ids: Sequence[UUID],
    owned_only: bool,
    project_id: UUID | None,
    series_id: UUID | None,
    skip: int,
    limit: int,
) -> tuple[list[Meeting], int]:
    """Meetings the member may read, newest first: their own, shared with them, or in a project they see."""
    shared = exists().where(MeetingShare.meeting_id == Meeting.id, MeetingShare.user_id == user_id)
    readable = (
        Meeting.user_id == user_id
        if owned_only
        else or_(
            Meeting.user_id == user_id,
            shared,
            Meeting.project_id.in_(project_ids) if project_ids else false(),
        )
    )
    where = [Meeting.organization_id == organization_id, readable]
    if project_id is not None:
        where.append(Meeting.project_id == project_id)
    if series_id is not None:
        where.append(Meeting.series_id == series_id)
    items = await db.execute(
        select(Meeting)
        .where(*where)
        .order_by(Meeting.created_at.desc(), Meeting.id.desc())
        .offset(skip)
        .limit(limit)
    )
    total = await db.scalar(select(func.count(Meeting.id)).where(*where))
    return list(items.scalars().all()), total or 0


async def is_shared_with(db: AsyncSession, meeting_id: UUID, user_id: UUID) -> bool:
    found = await db.scalar(
        select(MeetingShare.meeting_id).where(
            MeetingShare.meeting_id == meeting_id, MeetingShare.user_id == user_id
        )
    )
    return found is not None


async def list_versions(db: AsyncSession, meeting_id: UUID) -> list[MeetingTranscriptVersion]:
    result = await db.execute(
        select(MeetingTranscriptVersion)
        .where(MeetingTranscriptVersion.meeting_id == meeting_id)
        .order_by(MeetingTranscriptVersion.number)
    )
    return list(result.scalars().all())


async def copy_version(
    db: AsyncSession, meeting: Meeting, source: MeetingTranscriptVersion, *, user_id: UUID
) -> MeetingTranscriptVersion:
    """A new ready edit version holding `source`'s lines; the caller holds the meeting's row."""
    version = await add_version(
        db, meeting, origin=TranscriptOrigin.EDIT, provider=None, model=None
    )
    version.based_on = source.number
    version.created_by_user_id = user_id
    version.status = "ready"
    columns = ("id", "meeting_id", "version", "seq", "source", "speaker", "text", "spoken_at")
    copied = select(
        func.gen_random_uuid(),
        MeetingTranscriptLine.meeting_id,
        literal(version.number, Integer),
        MeetingTranscriptLine.seq,
        MeetingTranscriptLine.source,
        MeetingTranscriptLine.speaker,
        MeetingTranscriptLine.text,
        MeetingTranscriptLine.spoken_at,
    ).where(
        MeetingTranscriptLine.meeting_id == meeting.id,
        MeetingTranscriptLine.version == source.number,
    )
    result = await db.execute(pg_insert(MeetingTranscriptLine).from_select(columns, copied))
    # `execute` is typed to return `Result`; an INSERT returns `CursorResult`, which has `rowcount`.
    version.lines = result.rowcount  # ty: ignore[missing-attribute]
    await db.flush()
    return version


async def get_line(
    db: AsyncSession, meeting_id: UUID, *, version: int, seq: int
) -> MeetingTranscriptLine | None:
    result = await db.execute(
        select(MeetingTranscriptLine).where(
            MeetingTranscriptLine.meeting_id == meeting_id,
            MeetingTranscriptLine.version == version,
            MeetingTranscriptLine.seq == seq,
        )
    )
    return result.scalar_one_or_none()


async def current_version_of(db: AsyncSession, meeting: Meeting) -> MeetingTranscriptVersion:
    """The version the meeting reads, which always exists."""
    result = await db.execute(
        select(MeetingTranscriptVersion).where(
            MeetingTranscriptVersion.meeting_id == meeting.id,
            MeetingTranscriptVersion.number == meeting.current_version,
        )
    )
    return result.scalar_one()


async def line_of(
    db: AsyncSession, meeting_id: UUID, *, version: int, seq: int
) -> MeetingTranscriptLine:
    """A line known to exist, such as one just copied."""
    result = await db.execute(
        select(MeetingTranscriptLine).where(
            MeetingTranscriptLine.meeting_id == meeting_id,
            MeetingTranscriptLine.version == version,
            MeetingTranscriptLine.seq == seq,
        )
    )
    return result.scalar_one()


async def add_correction(
    db: AsyncSession,
    meeting: Meeting,
    *,
    user_id: UUID,
    kind: CorrectionKind,
    target: str | None,
    before: Mapping[str, object] | None,
    after: Mapping[str, object] | None,
) -> MeetingCorrection:
    """Bump the meeting's revision and record what changed; the caller holds the meeting's row."""
    meeting.revision += 1
    correction = MeetingCorrection(
        meeting_id=meeting.id,
        user_id=user_id,
        revision=meeting.revision,
        kind=kind.value,
        target=target,
        before=None if before is None else dict(before),
        after=None if after is None else dict(after),
    )
    db.add(correction)
    await db.flush()
    return correction


async def list_corrections(
    db: AsyncSession, meeting_id: UUID, *, limit: int
) -> list[MeetingCorrection]:
    """The newest corrections first."""
    result = await db.execute(
        select(MeetingCorrection)
        .where(MeetingCorrection.meeting_id == meeting_id)
        .order_by(MeetingCorrection.revision.desc())
        .limit(limit)
    )
    return list(result.scalars().all())


async def list_participants(db: AsyncSession, meeting_id: UUID) -> list[MeetingParticipant]:
    result = await db.execute(
        select(MeetingParticipant)
        .where(MeetingParticipant.meeting_id == meeting_id)
        .order_by(MeetingParticipant.created_at, MeetingParticipant.name)
    )
    return list(result.scalars().all())


async def get_participant(
    db: AsyncSession, meeting_id: UUID, participant_id: UUID
) -> MeetingParticipant | None:
    result = await db.execute(
        select(MeetingParticipant).where(
            MeetingParticipant.meeting_id == meeting_id, MeetingParticipant.id == participant_id
        )
    )
    return result.scalar_one_or_none()


async def participant_for_speaker(
    db: AsyncSession, meeting_id: UUID, speaker: str
) -> MeetingParticipant | None:
    result = await db.execute(
        select(MeetingParticipant).where(
            MeetingParticipant.meeting_id == meeting_id, MeetingParticipant.speaker == speaker
        )
    )
    return result.scalar_one_or_none()


async def add_invitees(
    db: AsyncSession, meeting_id: UUID, people: Sequence[tuple[str, str, UUID | None]]
) -> None:
    """Add the calendar's invitees, as (name, e-mail, member), with one flush."""
    db.add_all(
        MeetingParticipant(
            meeting_id=meeting_id,
            name=name,
            speaker=None,
            email=email,
            user_id=user_id,
            source=ParticipantSource.CALENDAR.value,
        )
        for name, email, user_id in people
    )
    await db.flush()


async def add_participant(
    db: AsyncSession,
    meeting_id: UUID,
    *,
    name: str,
    speaker: str | None,
    email: str | None,
    user_id: UUID | None,
    source: ParticipantSource,
) -> MeetingParticipant:
    participant = MeetingParticipant(
        meeting_id=meeting_id,
        name=name,
        speaker=speaker,
        email=email,
        user_id=user_id,
        source=source.value,
    )
    db.add(participant)
    await db.flush()
    return participant


async def delete_participant(db: AsyncSession, participant: MeetingParticipant) -> None:
    await db.delete(participant)
    await db.flush()


async def speaker_names(db: AsyncSession, meeting_id: UUID) -> dict[str, str]:
    """Each speaker label's corrected name, where a person renamed it."""
    result = await db.execute(
        select(MeetingParticipant.speaker, MeetingParticipant.name).where(
            MeetingParticipant.meeting_id == meeting_id,
            MeetingParticipant.speaker.is_not(None),
            MeetingParticipant.name != MeetingParticipant.speaker,
        )
    )
    return {row.speaker: row.name for row in result.all()}


async def member_by_email(db: AsyncSession, *, organization_id: UUID, email: str) -> UUID | None:
    """The active member of the organization whose account has this e-mail, compared case-blind."""
    return await db.scalar(
        select(User.id)
        .join(OrganizationMember, OrganizationMember.user_id == User.id)
        .where(
            OrganizationMember.organization_id == organization_id,
            func.lower(User.email) == email.lower(),
            User.is_active.is_(True),
        )
    )


async def members_by_email(
    db: AsyncSession, *, organization_id: UUID, emails: Sequence[str]
) -> dict[str, UUID]:
    """Lower-cased e-mail -> the active member of the organization whose account has it."""
    result = await db.execute(
        select(func.lower(User.email), User.id)
        .join(OrganizationMember, OrganizationMember.user_id == User.id)
        .where(
            OrganizationMember.organization_id == organization_id,
            func.lower(User.email).in_([email.lower() for email in emails]),
            User.is_active.is_(True),
        )
    )
    return dict(result.tuples().all())


async def is_member(db: AsyncSession, *, organization_id: UUID, user_id: UUID) -> bool:
    found = await db.scalar(
        select(OrganizationMember.id)
        .join(User, User.id == OrganizationMember.user_id)
        .where(
            OrganizationMember.organization_id == organization_id,
            OrganizationMember.user_id == user_id,
            User.is_active.is_(True),
        )
    )
    return found is not None


async def list_shares(db: AsyncSession, meeting_id: UUID) -> list[tuple[MeetingShare, User]]:
    result = await db.execute(
        select(MeetingShare, User)
        .join(User, User.id == MeetingShare.user_id)
        .where(MeetingShare.meeting_id == meeting_id)
        .order_by(MeetingShare.created_at)
    )
    return [(row[0], row[1]) for row in result.all()]


async def add_share(db: AsyncSession, meeting_id: UUID, *, user_id: UUID, shared_by: UUID) -> None:
    """Share the meeting with the member; sharing it twice changes nothing."""
    await db.execute(
        pg_insert(MeetingShare)
        .values(meeting_id=meeting_id, user_id=user_id, shared_by_user_id=shared_by)
        .on_conflict_do_nothing(index_elements=["meeting_id", "user_id"])
    )
    await db.flush()


async def delete_share(db: AsyncSession, meeting_id: UUID, user_id: UUID) -> bool:
    result = await db.execute(
        sql_delete(MeetingShare)
        .where(MeetingShare.meeting_id == meeting_id, MeetingShare.user_id == user_id)
        .returning(MeetingShare.user_id)
    )
    await db.flush()
    return result.scalar_one_or_none() is not None


async def share_proposal(db: AsyncSession, meeting: Meeting) -> list[tuple[User, list[str]]]:
    """Active members recognized among the participants by e-mail and not yet shared with,
    each with the participant names they were recognized under."""
    already = exists().where(
        MeetingShare.meeting_id == meeting.id, MeetingShare.user_id == MeetingParticipant.user_id
    )
    result = await db.execute(
        select(User, func.array_agg(MeetingParticipant.name))
        .join(MeetingParticipant, MeetingParticipant.user_id == User.id)
        .join(OrganizationMember, OrganizationMember.user_id == User.id)
        .where(
            MeetingParticipant.meeting_id == meeting.id,
            MeetingParticipant.user_id != meeting.user_id,
            OrganizationMember.organization_id == meeting.organization_id,
            User.is_active.is_(True),
            ~already,
        )
        .group_by(User.id)
        .order_by(User.email)
    )
    return [(row[0], sorted(row[1])) for row in result.all()]


async def list_attachments(db: AsyncSession, meeting_id: UUID) -> list[MeetingAttachment]:
    result = await db.execute(
        select(MeetingAttachment)
        .where(MeetingAttachment.meeting_id == meeting_id)
        .order_by(MeetingAttachment.created_at)
    )
    return list(result.scalars().all())


async def add_attachment(
    db: AsyncSession,
    meeting_id: UUID,
    *,
    kind: AttachmentKind,
    title: str,
    note: str | None,
    chat_file_id: UUID | None,
    linked_meeting_id: UUID | None,
    added_by: UUID,
) -> MeetingAttachment:
    attachment = MeetingAttachment(
        meeting_id=meeting_id,
        kind=kind.value,
        title=title,
        note=note,
        chat_file_id=chat_file_id,
        linked_meeting_id=linked_meeting_id,
        added_by_user_id=added_by,
    )
    db.add(attachment)
    await db.flush()
    return attachment


async def delete_attachment(db: AsyncSession, meeting_id: UUID, attachment_id: UUID) -> bool:
    result = await db.execute(
        sql_delete(MeetingAttachment)
        .where(MeetingAttachment.meeting_id == meeting_id, MeetingAttachment.id == attachment_id)
        .returning(MeetingAttachment.id)
    )
    await db.flush()
    return result.scalar_one_or_none() is not None


async def own_chat_file(
    db: AsyncSession, file_id: UUID, *, organization_id: UUID, user_id: UUID
) -> ChatFile | None:
    """The member's own upload in this organization."""
    result = await db.execute(
        select(ChatFile).where(
            ChatFile.id == file_id,
            ChatFile.user_id == user_id,
            ChatFile.organization_id == organization_id,
        )
    )
    return result.scalar_one_or_none()


async def has_lines(db: AsyncSession, meeting_id: UUID, *, version: int) -> bool:
    return bool(
        await db.scalar(
            select(
                exists().where(
                    MeetingTranscriptLine.meeting_id == meeting_id,
                    MeetingTranscriptLine.version == version,
                )
            )
        )
    )


async def kept_parts(db: AsyncSession, meeting_id: UUID) -> tuple[bool, bool, bool]:
    """Whether the meeting holds a transcript or chat, a summary, and records of people or files."""
    of = (
        (MeetingTranscriptLine, MeetingTranscriptLine.meeting_id),
        (MeetingChatMessage, MeetingChatMessage.meeting_id),
        (MeetingSummary, MeetingSummary.meeting_id),
        (MeetingParticipant, MeetingParticipant.meeting_id),
        (MeetingAttachment, MeetingAttachment.meeting_id),
    )
    row = (
        await db.execute(select(*(exists().where(column == meeting_id) for _, column in of)))
    ).one()
    lines, chat, summary, people, files = (bool(value) for value in row)
    return lines or chat, summary, people or files


async def summary_in_progress(db: AsyncSession, meeting_id: UUID) -> bool:
    """Whether a summary of the meeting is queued or being written."""
    return bool(
        await db.scalar(
            select(
                exists().where(
                    MeetingSummary.meeting_id == meeting_id,
                    MeetingSummary.status.in_(
                        [SummaryStatus.QUEUED.value, SummaryStatus.RUNNING.value]
                    ),
                )
            )
        )
    )


async def add_summary(
    db: AsyncSession,
    meeting: Meeting,
    *,
    origin: SummaryOrigin,
    status: SummaryStatus,
    transcript_version: int | None,
    created_by_user_id: UUID | None,
    based_on: MeetingSummary | None = None,
) -> MeetingSummary:
    """The meeting's next summary; the caller holds the meeting's row, so numbers never collide."""
    meeting.last_summary_number += 1
    number = meeting.last_summary_number
    summary = MeetingSummary(
        meeting_id=meeting.id,
        number=number,
        origin=origin.value,
        status=status.value,
        transcript_version=transcript_version,
        created_by_user_id=created_by_user_id,
        body="" if based_on is None else based_on.body,
        decisions=[] if based_on is None else list(based_on.decisions),
        decision_lines=[] if based_on is None else list(based_on.decision_lines),
        based_on=None if based_on is None else based_on.number,
    )
    db.add(summary)
    await db.flush()
    return summary


async def get_summary(db: AsyncSession, meeting_id: UUID, number: int) -> MeetingSummary | None:
    result = await db.execute(
        select(MeetingSummary).where(
            MeetingSummary.meeting_id == meeting_id, MeetingSummary.number == number
        )
    )
    return result.scalar_one_or_none()


async def list_summaries(db: AsyncSession, meeting_id: UUID) -> list[MeetingSummary]:
    result = await db.execute(
        select(MeetingSummary)
        .where(MeetingSummary.meeting_id == meeting_id)
        .order_by(MeetingSummary.number)
    )
    return list(result.scalars().all())


async def add_candidates(
    db: AsyncSession, candidates: Sequence[MeetingTaskCandidate]
) -> list[MeetingTaskCandidate]:
    db.add_all(candidates)
    await db.flush()
    return list(candidates)


async def list_candidates(
    db: AsyncSession, meeting_id: UUID, *, summary_number: int
) -> list[MeetingTaskCandidate]:
    result = await db.execute(
        select(MeetingTaskCandidate)
        .where(
            MeetingTaskCandidate.meeting_id == meeting_id,
            MeetingTaskCandidate.summary_number == summary_number,
        )
        .order_by(MeetingTaskCandidate.created_at, MeetingTaskCandidate.id)
    )
    return list(result.scalars().all())


async def get_candidates(
    db: AsyncSession, meeting_id: UUID, candidate_ids: Sequence[UUID]
) -> list[MeetingTaskCandidate]:
    """The meeting's candidates among these ids, in the order they were heard."""
    result = await db.execute(
        select(MeetingTaskCandidate)
        .where(
            MeetingTaskCandidate.meeting_id == meeting_id,
            MeetingTaskCandidate.id.in_(candidate_ids),
        )
        .order_by(MeetingTaskCandidate.created_at, MeetingTaskCandidate.id)
    )
    return list(result.scalars().all())


async def open_candidates(
    db: AsyncSession, meeting_id: UUID, *, summary_number: int
) -> list[MeetingTaskCandidate]:
    """The action items of a summary nobody dismissed: what a series' next meeting follows up."""
    result = await db.execute(
        select(MeetingTaskCandidate)
        .where(
            MeetingTaskCandidate.meeting_id == meeting_id,
            MeetingTaskCandidate.summary_number == summary_number,
            MeetingTaskCandidate.state != CandidateState.DISMISSED.value,
        )
        .order_by(MeetingTaskCandidate.created_at, MeetingTaskCandidate.id)
    )
    return list(result.scalars().all())


async def items_on_board(db: AsyncSession, meeting_id: UUID) -> list[MeetingTaskCandidate]:
    """The meeting's action items written to a task board whose task still exists, once per task.

    The first item that added a task stands for it: a later summary's item that is the
    same action was linked to that task, not added again.
    """
    result = await db.execute(
        select(MeetingTaskCandidate)
        .where(
            MeetingTaskCandidate.meeting_id == meeting_id,
            MeetingTaskCandidate.state == CandidateState.ADDED.value,
            MeetingTaskCandidate.task_id.is_not(None),
        )
        .order_by(MeetingTaskCandidate.created_at, MeetingTaskCandidate.id)
    )
    first: dict[UUID | None, MeetingTaskCandidate] = {}
    for item in result.scalars().all():
        first.setdefault(item.task_id, item)
    return list(first.values())


async def previous_in_series(db: AsyncSession, meeting: Meeting) -> Meeting | None:
    """The series' latest earlier meeting that has a summary, which this one follows up."""
    if meeting.series_id is None:
        return None
    query = select(Meeting).where(
        Meeting.series_id == meeting.series_id,
        Meeting.organization_id == meeting.organization_id,
        Meeting.current_summary.is_not(None),
        Meeting.created_at < meeting.created_at,
    )
    result = await db.execute(query.order_by(Meeting.created_at.desc(), Meeting.id.desc()).limit(1))
    return result.scalar_one_or_none()


type SettingsScope = Literal["meeting_id", "series_id", "project_id"]
"""The column of `meeting_assistant_settings` a scope's row is keyed by."""


async def get_settings(
    db: AsyncSession, scope: SettingsScope, scope_id: UUID
) -> MeetingAssistantSettings | None:
    result = await db.execute(
        select(MeetingAssistantSettings).where(getattr(MeetingAssistantSettings, scope) == scope_id)
    )
    return result.scalar_one_or_none()


async def put_settings(
    db: AsyncSession,
    scope: SettingsScope,
    scope_id: UUID,
    *,
    organization_id: UUID,
    instructions: str | None,
    updated_by_user_id: UUID,
) -> MeetingAssistantSettings:
    """Replace one scope's instructions; none clears them."""
    fields = {"instructions": instructions, "updated_by_user_id": updated_by_user_id}
    statement = (
        pg_insert(MeetingAssistantSettings)
        .values(organization_id=organization_id, **{scope: scope_id}, **fields)
        .on_conflict_do_update(
            index_elements=[scope],
            index_where=text(f"{scope} IS NOT NULL"),
            set_={**fields, "updated_at": func.now()},
        )
        .returning(MeetingAssistantSettings.id)
    )
    settings_id = (await db.execute(statement)).scalar_one()
    result = await db.execute(
        select(MeetingAssistantSettings)
        .where(MeetingAssistantSettings.id == settings_id)
        .execution_options(populate_existing=True)
    )
    return result.scalar_one()


async def add_chat(
    db: AsyncSession, meeting_id: UUID, messages: Sequence[tuple[str | None, str]], *, at: datetime
) -> list[MeetingChatMessage]:
    """Append (sender, text) messages to the meeting's chat, numbered after the last one."""
    if not messages:
        return []
    last: int = (
        await db.execute(
            select(func.coalesce(func.max(MeetingChatMessage.seq), -1)).where(
                MeetingChatMessage.meeting_id == meeting_id
            )
        )
    ).scalar_one()
    rows = [
        MeetingChatMessage(
            meeting_id=meeting_id, seq=last + 1 + index, sender=sender, text=said, said_at=at
        )
        for index, (sender, said) in enumerate(messages)
    ]
    db.add_all(rows)
    await db.flush()
    return rows


async def count_questions(db: AsyncSession, meeting_id: UUID) -> int:
    """Questions asked of the bot in this meeting that its agent took on."""
    return (
        await db.scalar(
            select(func.count()).where(
                MeetingChatMessage.meeting_id == meeting_id,
                MeetingChatMessage.answer_status.is_not(None),
                MeetingChatMessage.answer_status != ChatAnswerStatus.SKIPPED.value,
            )
        )
        or 0
    )


async def has_open_questions(db: AsyncSession, meeting_id: UUID) -> bool:
    """Whether a question asked in the chat is still with the agent."""
    found = await db.scalar(
        select(MeetingChatMessage.id)
        .where(
            MeetingChatMessage.meeting_id == meeting_id,
            MeetingChatMessage.answer_status.in_(
                [ChatAnswerStatus.QUEUED.value, ChatAnswerStatus.RUNNING.value]
            ),
        )
        .limit(1)
    )
    return found is not None


async def due_replies(db: AsyncSession, meeting_id: UUID) -> list[MeetingChatMessage]:
    """Replies ready for the bot to write in the chat, oldest question first.

    A reply waits while an earlier question is still with the agent, so answers are
    written in the order they were asked even when a later one is ready first.
    """
    earliest_open = (
        select(func.min(MeetingChatMessage.seq))
        .where(
            MeetingChatMessage.meeting_id == meeting_id,
            MeetingChatMessage.answer_status.in_(
                [ChatAnswerStatus.QUEUED.value, ChatAnswerStatus.RUNNING.value]
            ),
        )
        .scalar_subquery()
    )
    result = await db.execute(
        select(MeetingChatMessage)
        .where(
            MeetingChatMessage.meeting_id == meeting_id,
            or_(earliest_open.is_(None), MeetingChatMessage.seq < earliest_open),
            MeetingChatMessage.answer_status.in_(
                [ChatAnswerStatus.ANSWERED.value, ChatAnswerStatus.FAILED.value]
            ),
            MeetingChatMessage.reply.is_not(None),
            MeetingChatMessage.replied_at.is_(None),
        )
        .order_by(MeetingChatMessage.seq)
    )
    return list(result.scalars().all())


async def mark_replied(
    db: AsyncSession, meeting_id: UUID, message_id: UUID, *, said: str | None, at: datetime
) -> None:
    """Record the reply written in the chat as the call read it, cut and on one line, so
    the summary and later chats quote what people saw; one never written keeps its text."""
    values: dict[str, object] = {"replied_at": at, "reply_sent": said is not None}
    if said is not None:
        values["reply"] = said
    await db.execute(
        sql_update(MeetingChatMessage)
        .where(
            MeetingChatMessage.id == message_id,
            MeetingChatMessage.meeting_id == meeting_id,
            MeetingChatMessage.replied_at.is_(None),
        )
        .values(values)
    )


async def get_chat_message(
    db: AsyncSession, meeting_id: UUID, message_id: UUID
) -> MeetingChatMessage | None:
    """One message of the meeting's chat, locked for its answer."""
    result = await db.execute(
        select(MeetingChatMessage)
        .where(MeetingChatMessage.id == message_id, MeetingChatMessage.meeting_id == meeting_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return result.scalar_one_or_none()


async def list_chat(
    db: AsyncSession,
    meeting_id: UUID,
    *,
    last: int | None = None,
    before: int | None = None,
    after: int | None = None,
) -> list[MeetingChatMessage]:
    """The meeting's chat in order; only the final `last` messages when given, and only
    those written before message `before`, or after message `after`, when that is given."""
    query = select(MeetingChatMessage).where(MeetingChatMessage.meeting_id == meeting_id)
    if before is not None:
        query = query.where(MeetingChatMessage.seq < before)
    if after is not None:
        query = query.where(MeetingChatMessage.seq > after)
    if last is None:
        result = await db.execute(query.order_by(MeetingChatMessage.seq))
        return list(result.scalars().all())
    result = await db.execute(query.order_by(MeetingChatMessage.seq.desc()).limit(last))
    return list(reversed(result.scalars().all()))


async def calendar_settings(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID
) -> MeetingCalendarSettings | None:
    result = await db.execute(
        select(MeetingCalendarSettings).where(
            MeetingCalendarSettings.organization_id == organization_id,
            MeetingCalendarSettings.user_id == user_id,
        )
    )
    return result.scalar_one_or_none()


async def ensure_calendar_settings(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID
) -> MeetingCalendarSettings:
    """The member's calendar settings, made with auto-join off the first time, and locked
    so two changes made at once apply one after the other."""
    await db.execute(
        pg_insert(MeetingCalendarSettings)
        .values(
            organization_id=organization_id,
            user_id=user_id,
            auto_join=AutoJoin.OFF.value,
            series_keys=[],
        )
        .on_conflict_do_nothing(constraint="uq_meeting_calendar_settings_user")
    )
    result = await db.execute(
        select(MeetingCalendarSettings)
        .where(
            MeetingCalendarSettings.organization_id == organization_id,
            MeetingCalendarSettings.user_id == user_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return result.scalar_one()


async def calendars_to_sync(
    db: AsyncSession, *, before: datetime, limit: int
) -> list[MeetingCalendarSettings]:
    """Members whose calendars were last read before `before` and matter: a rule, or a bot due.

    Least recently read first, so a slow pass never starves the members after it.
    """
    due = exists().where(
        MeetingCalendarJoin.organization_id == MeetingCalendarSettings.organization_id,
        MeetingCalendarJoin.user_id == MeetingCalendarSettings.user_id,
        MeetingCalendarJoin.status == CalendarJoinStatus.SCHEDULED.value,
    )
    result = await db.execute(
        select(MeetingCalendarSettings)
        .where(
            or_(
                MeetingCalendarSettings.synced_at.is_(None),
                MeetingCalendarSettings.synced_at < before,
            ),
            or_(MeetingCalendarSettings.auto_join != AutoJoin.OFF.value, due),
        )
        .order_by(MeetingCalendarSettings.synced_at.asc().nulls_first())
        .limit(limit)
    )
    return list(result.scalars().all())


async def calendar_joins(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    event_keys: Sequence[str] | None = None,
    ending_after: datetime | None = None,
    locked: bool = False,
) -> list[MeetingCalendarJoin]:
    """The member's calendar joins: for these occurrences, or those ending after a moment.

    `locked` holds them, read afresh, until the transaction ends, so a skip or a send
    made meanwhile is either seen or waits, and is never written over.
    """
    query = select(MeetingCalendarJoin).where(
        MeetingCalendarJoin.organization_id == organization_id,
        MeetingCalendarJoin.user_id == user_id,
    )
    if event_keys is not None:
        query = query.where(MeetingCalendarJoin.event_key.in_(event_keys))
    if ending_after is not None:
        query = query.where(MeetingCalendarJoin.ends_at > ending_after)
    query = query.order_by(MeetingCalendarJoin.starts_at, MeetingCalendarJoin.id)
    if locked:
        query = query.with_for_update().execution_options(populate_existing=True)
    result = await db.execute(query)
    return list(result.scalars().all())


async def add_calendar_join(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    event_key: str,
    series_key: str | None,
    title: str | None,
    platform: str,
    url: str,
    starts_at: datetime,
    ends_at: datetime,
    attendees: list[dict[str, str]],
    source: str,
    status: CalendarJoinStatus,
) -> MeetingCalendarJoin:
    join = MeetingCalendarJoin(
        organization_id=organization_id,
        user_id=user_id,
        event_key=event_key,
        series_key=series_key,
        title=title,
        platform=platform,
        url=url,
        starts_at=starts_at,
        ends_at=ends_at,
        attendees=attendees,
        source=source,
        status=status.value,
    )
    db.add(join)
    await db.flush()
    return join


async def claim_calendar_join(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    event_key: str,
    series_key: str | None,
    title: str | None,
    platform: str,
    url: str,
    starts_at: datetime,
    ends_at: datetime,
    attendees: list[dict[str, str]],
    source: str,
    status: CalendarJoinStatus,
) -> MeetingCalendarJoin:
    """The member's join for one occurrence, made unless another transaction made it
    first, and locked either way."""
    await db.execute(
        pg_insert(MeetingCalendarJoin)
        .values(
            organization_id=organization_id,
            user_id=user_id,
            event_key=event_key,
            series_key=series_key,
            title=title,
            platform=platform,
            url=url,
            starts_at=starts_at,
            ends_at=ends_at,
            attendees=attendees,
            source=source,
            status=status.value,
        )
        .on_conflict_do_nothing(constraint="uq_meeting_calendar_joins_event")
    )
    result = await db.execute(
        select(MeetingCalendarJoin)
        .where(
            MeetingCalendarJoin.organization_id == organization_id,
            MeetingCalendarJoin.user_id == user_id,
            MeetingCalendarJoin.event_key == event_key,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return result.scalar_one()


async def due_calendar_joins(
    db: AsyncSession, *, starting_by: datetime
) -> list[MeetingCalendarJoin]:
    """Scheduled joins whose call starts by `starting_by`, soonest first."""
    result = await db.execute(
        select(MeetingCalendarJoin)
        .where(
            MeetingCalendarJoin.status == CalendarJoinStatus.SCHEDULED.value,
            MeetingCalendarJoin.starts_at <= starting_by,
        )
        .order_by(MeetingCalendarJoin.starts_at)
    )
    return list(result.scalars().all())


async def lock_calendar_join_for_event(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID, event_key: str
) -> MeetingCalendarJoin | None:
    """The member's join for one occurrence, locked and read afresh, as the sweep reads it."""
    result = await db.execute(
        select(MeetingCalendarJoin)
        .where(
            MeetingCalendarJoin.organization_id == organization_id,
            MeetingCalendarJoin.user_id == user_id,
            MeetingCalendarJoin.event_key == event_key,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return result.scalar_one_or_none()


async def get_calendar_join(
    db: AsyncSession, join_id: UUID, *, organization_id: UUID
) -> MeetingCalendarJoin | None:
    """One calendar join, locked so two sweeps never send its bot twice."""
    result = await db.execute(
        select(MeetingCalendarJoin)
        .where(
            MeetingCalendarJoin.id == join_id,
            MeetingCalendarJoin.organization_id == organization_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return result.scalar_one_or_none()


async def add_file_removal(
    db: AsyncSession, meeting: Meeting, *, whole: bool
) -> MeetingFileRemoval:
    """Record that the meeting's audio files are to be removed, for its owner to follow."""
    removal = MeetingFileRemoval(
        organization_id=meeting.organization_id,
        user_id=meeting.user_id,
        meeting_id=meeting.id,
        whole=whole,
        meeting_created_at=meeting.created_at,
        status=FileRemovalStatus.REMOVING,
    )
    db.add(removal)
    await db.flush()
    return removal


async def get_file_removal(
    db: AsyncSession, removal_id: UUID, *, organization_id: UUID, lock: bool = False
) -> MeetingFileRemoval | None:
    """One removal in the organization, locked for a change when asked."""
    query = select(MeetingFileRemoval).where(
        MeetingFileRemoval.id == removal_id,
        MeetingFileRemoval.organization_id == organization_id,
    )
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    return (await db.execute(query)).scalar_one_or_none()


async def latest_file_removal(
    db: AsyncSession, meeting_id: UUID, *, user_id: UUID, finished_after: datetime
) -> MeetingFileRemoval | None:
    """The member's newest removal of this meeting's files, unless it finished before then."""
    result = await db.execute(
        select(MeetingFileRemoval)
        .where(
            MeetingFileRemoval.meeting_id == meeting_id,
            MeetingFileRemoval.user_id == user_id,
            or_(
                MeetingFileRemoval.finished_at.is_(None),
                MeetingFileRemoval.finished_at >= finished_after,
            ),
        )
        .order_by(MeetingFileRemoval.created_at.desc(), MeetingFileRemoval.id)
        .limit(1)
    )
    return result.scalar_one_or_none()


async def unfinished_file_removals(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID
) -> Sequence[MeetingFileRemoval]:
    """The member's removals that have not finished, newest first."""
    result = await db.execute(
        select(MeetingFileRemoval)
        .where(
            MeetingFileRemoval.organization_id == organization_id,
            MeetingFileRemoval.user_id == user_id,
            MeetingFileRemoval.status != FileRemovalStatus.DONE,
        )
        .order_by(MeetingFileRemoval.created_at.desc(), MeetingFileRemoval.id)
    )
    return result.scalars().all()


async def delete_finished_file_removals(db: AsyncSession, *, before: datetime) -> None:
    """Forget the removals that finished before `before`."""
    await db.execute(
        sql_delete(MeetingFileRemoval).where(
            MeetingFileRemoval.status == FileRemovalStatus.DONE,
            MeetingFileRemoval.finished_at < before,
        )
    )
