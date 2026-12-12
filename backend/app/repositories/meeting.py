"""Meeting rows, their transcript versions and lines, and their recorded audio (#2093).

Writes flush, never commit. Readers are tenant-scoped, except :func:`list_stale`,
which belongs to the reaper, and the writers the bot's own job calls with the id
it was handed.
"""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import and_, case, func, select
from sqlalchemy import delete as sql_delete
from sqlalchemy import update as sql_update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.meeting import (
    ACTIVE_MEETING_STATUSES,
    LIVE_VERSION,
    FinalPassStatus,
    LineSource,
    Meeting,
    MeetingAudioSegment,
    MeetingStatus,
    MeetingTranscriptLine,
    MeetingTranscriptVersion,
    TranscriptOrigin,
)

_ACTIVE = [status.value for status in ACTIVE_MEETING_STATUSES]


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
    signed_in: bool,
    caption_language: str | None,
    records_audio: bool,
    max_seconds: int,
    lobby_timeout_seconds: int,
    now: datetime,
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
        signed_in=signed_in,
        caption_language=caption_language,
        caption_language_applied=False,
        records_audio=records_audio,
        audio_segments=0,
        audio_bytes=0,
        current_version=LIVE_VERSION,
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
    if source is LineSource.CAPTIONS:
        meeting.last_caption_at = lines[-1][2]
    await db.flush()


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
    db: AsyncSession, meeting_id: UUID, *, version: int = LIVE_VERSION, last: int | None = None
) -> list[MeetingTranscriptLine]:
    """One version's lines in order; only the final `last` of them when given."""
    query = select(MeetingTranscriptLine).where(
        MeetingTranscriptLine.meeting_id == meeting_id,
        MeetingTranscriptLine.version == version,
    )
    if last is None:
        result = await db.execute(query.order_by(MeetingTranscriptLine.seq))
        return list(result.scalars().all())
    result = await db.execute(query.order_by(MeetingTranscriptLine.seq.desc()).limit(last))
    return list(reversed(result.scalars().all()))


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
    """Record one stored minute of audio after the meeting's last one."""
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


async def close_live_version(db: AsyncSession, meeting: Meeting) -> None:
    """Mark the live version ready with the line count it ended on."""
    await db.execute(
        sql_update(MeetingTranscriptVersion)
        .where(
            MeetingTranscriptVersion.meeting_id == meeting.id,
            MeetingTranscriptVersion.number == LIVE_VERSION,
        )
        .values(status="ready", lines=meeting.transcript_lines)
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


async def ids_of_user(db: AsyncSession, user_id: UUID) -> list[tuple[UUID, UUID]]:
    """`(organization_id, meeting_id)` of every meeting the person sent a bot to."""
    result = await db.execute(
        select(Meeting.organization_id, Meeting.id).where(Meeting.user_id == user_id)
    )
    return [(row.organization_id, row.id) for row in result.all()]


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
