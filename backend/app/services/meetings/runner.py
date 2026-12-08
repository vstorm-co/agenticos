"""The job that attends a meeting, and the sweep that closes one whose job died.

The job reads the meeting, re-checks that the member who sent the bot is still
an active one, resolves the sandbox host it was admitted on, and then holds no
database session while the bot is in the call: every report is its own short
transaction, so a two-hour meeting never pins a connection.
"""

import logging
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError
from app.core.permissions import AuthContext
from app.db.models.meeting import (
    ACTIVE_MEETING_STATUSES,
    Meeting,
    MeetingLeaveReason,
    MeetingStatus,
)
from app.db.session import get_worker_db_context
from app.repositories import meeting_repo
from app.services.access import member_context
from app.services.meetings import _browser
from app.services.meetings.google_meet import (
    BotOutcome,
    BotSettings,
    CaptionLine,
    GoogleMeetBot,
    MeetPage,
)
from app.services.sandbox_connection import SandboxConnectionService
from app.worker.jobs import RunMeetingBot

logger = logging.getLogger(__name__)

type SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]
type PageOpener = Callable[..., AbstractAsyncContextManager[MeetPage]]

STALE_AFTER = timedelta(minutes=5)
"""A running bot beats every few seconds, but opening a sandbox browser may take two
minutes before the first beat, and a queued job has not beaten at all."""

SANDBOX_MARGIN_SECONDS = 600
"""The browser outlives the longest stay and waiting room by this, so the bot leaves
the call itself rather than having its browser ended under it."""

REAPED_ERROR = "The meeting bot stopped responding, or never started; it is no longer in the call."

_FAILED = frozenset(
    {
        MeetingLeaveReason.LOBBY_TIMEOUT,
        MeetingLeaveReason.DENIED,
        MeetingLeaveReason.PAGE_CLOSED,
        MeetingLeaveReason.MEMBER_INACTIVE,
        MeetingLeaveReason.ERROR,
        MeetingLeaveReason.REAPED,
    }
)


async def _close(
    db: AsyncSession, meeting: Meeting, outcome: BotOutcome, *, at: datetime | None = None
) -> None:
    status = MeetingStatus.FAILED if outcome.reason in _FAILED else MeetingStatus.ENDED
    await meeting_repo.update(
        db,
        db_meeting=meeting,
        values={
            "status": status.value,
            "leave_reason": outcome.reason.value,
            "error": outcome.error[:500] if outcome.error else None,
            "ended_at": at or datetime.now(UTC),
        },
    )


@dataclass
class _Reports:
    """The bot's :class:`MeetingSink`: each report one transaction on the meeting's row."""

    organization_id: UUID
    meeting_id: UUID
    sessions: SessionFactory

    async def _set(self, values: dict[str, object]) -> None:
        async with self.sessions() as db:
            meeting = await meeting_repo.get(
                db, self.meeting_id, organization_id=self.organization_id
            )
            if meeting is not None and meeting.status in ACTIVE_MEETING_STATUSES:
                await meeting_repo.update(db, db_meeting=meeting, values=values)

    async def waiting(self) -> None:
        await self._set({"status": MeetingStatus.WAITING.value})

    async def admitted(self) -> None:
        await self._set({"status": MeetingStatus.IN_CALL.value, "joined_at": datetime.now(UTC)})

    async def captions(self, *, on: bool, language_applied: bool) -> None:
        await self._set({"captions_on": on, "caption_language_applied": language_applied})

    async def beat(self, lines: list[CaptionLine]) -> bool:
        async with self.sessions() as db:
            meeting = await meeting_repo.heartbeat(db, self.meeting_id, at=datetime.now(UTC))
            if meeting is None:
                # Closed under the bot - by the sweep, most likely - so it leaves.
                return True
            await meeting_repo.append_lines(
                db, meeting, lines=[(line.speaker, line.text, line.spoken_at) for line in lines]
            )
            return meeting.stop_requested_at is not None


@dataclass(frozen=True)
class _Admitted:
    target: _browser.SandboxTarget
    settings: BotSettings


async def _admit(db: AsyncSession, meeting: Meeting) -> _Admitted | BotOutcome:
    """What the bot needs to start, or why it must not."""
    if meeting.stop_requested_at is not None:
        return BotOutcome(MeetingLeaveReason.REQUESTED)
    actor = await member_context(
        db, organization_id=meeting.organization_id, user_id=meeting.user_id
    )
    if actor is None:
        return BotOutcome(
            MeetingLeaveReason.MEMBER_INACTIVE,
            "The member who sent the bot is no longer active in the organization.",
        )
    if meeting.sandbox_connection_id is None:
        return BotOutcome(
            MeetingLeaveReason.ERROR, "The sandbox host for this meeting was removed."
        )
    try:
        connection = await SandboxConnectionService(db).resolve(
            actor, meeting.sandbox_connection_id, ensure_default=False
        )
    except BadRequestError as error:
        return BotOutcome(MeetingLeaveReason.ERROR, error.message)
    if connection.kind != "docker" or not connection.row.base_url:
        return BotOutcome(
            MeetingLeaveReason.ERROR, "The sandbox host is no longer a sandboxd host."
        )
    return _Admitted(
        _browser.SandboxTarget(connection.row.base_url, connection.token),
        BotSettings(
            url=meeting.url,
            guest_name=meeting.guest_name,
            max_seconds=meeting.max_seconds,
            lobby_timeout_seconds=meeting.lobby_timeout_seconds,
            caption_language=meeting.caption_language,
        ),
    )


async def run_meeting(
    payload: RunMeetingBot,
    *,
    sessions: SessionFactory = get_worker_db_context,
    open_page: PageOpener = _browser.meet_page,
) -> None:
    """Attend the meeting `payload` names and record why the bot left."""
    async with sessions() as db:
        meeting = await meeting_repo.get(
            db, payload.meeting_id, organization_id=payload.organization_id
        )
        if meeting is None or meeting.status not in ACTIVE_MEETING_STATUSES:
            return
        admitted = await _admit(db, meeting)
        if isinstance(admitted, BotOutcome):
            await _close(db, meeting, admitted)
            return
        await meeting_repo.heartbeat(db, meeting.id, at=datetime.now(UTC))
    reports = _Reports(payload.organization_id, payload.meeting_id, sessions)
    lifetime = (
        admitted.settings.max_seconds
        + admitted.settings.lobby_timeout_seconds
        + SANDBOX_MARGIN_SECONDS
    )
    try:
        async with open_page(
            admitted.target,
            organization_id=payload.organization_id,
            meeting_id=payload.meeting_id,
            lifetime_seconds=lifetime,
        ) as page:
            outcome = await GoogleMeetBot(page, admitted.settings, reports).run()
    except Exception:
        # Recorded on the row for the member, with the cause kept in the log only:
        # a browser or sandbox error can carry page text or a host's address.
        logger.exception("meeting_bot_failed", extra={"meeting_id": str(payload.meeting_id)})
        outcome = BotOutcome(MeetingLeaveReason.ERROR, "The meeting bot stopped unexpectedly.")
    async with sessions() as db:
        meeting = await meeting_repo.get(
            db, payload.meeting_id, organization_id=payload.organization_id
        )
        if meeting is not None and meeting.status in ACTIVE_MEETING_STATUSES:
            await _close(db, meeting, outcome)


async def _teardown(
    organization_id: UUID, meeting_id: UUID, connection_id: UUID, db: AsyncSession
) -> None:
    actor = AuthContext(user_id=None, organization_id=organization_id, role="")
    connection = await SandboxConnectionService(db).resolve_for_teardown(actor, connection_id)
    if connection.kind != "docker" or not connection.row.base_url:
        return
    target = _browser.SandboxTarget(connection.row.base_url, connection.token)
    provider = _browser.workspace(target, organization_id=organization_id, meeting_id=meeting_id)
    async with provider:
        await _browser.destroy(provider, _browser.session_name(meeting_id))


async def reap(*, sessions: SessionFactory = get_worker_db_context) -> int:
    """Close meetings whose bot stopped beating and remove their sandbox sessions. Returns how many.

    Each row is closed in its own transaction, and a row that cannot be closed is
    logged and left for the next pass rather than stopping the ones after it.
    """
    before = datetime.now(UTC) - STALE_AFTER
    async with sessions() as db:
        stale = [
            (row.organization_id, row.id)
            for row in await meeting_repo.list_stale(db, before=before)
        ]
    closed = 0
    for organization_id, meeting_id in stale:
        try:
            closed += await _reap_one(organization_id, meeting_id, before=before, sessions=sessions)
        except Exception:
            logger.exception("meeting_reap_failed", extra={"meeting_id": str(meeting_id)})
    return closed


async def _reap_one(
    organization_id: UUID, meeting_id: UUID, *, before: datetime, sessions: SessionFactory
) -> int:
    async with sessions() as db:
        meeting = await meeting_repo.get(db, meeting_id, organization_id=organization_id)
        if (
            meeting is None
            or meeting.status not in ACTIVE_MEETING_STATUSES
            or meeting.heartbeat_at is None
            or meeting.heartbeat_at >= before
        ):
            return 0
        await _close(
            db,
            meeting,
            BotOutcome(MeetingLeaveReason.REAPED, REAPED_ERROR),
            at=meeting.heartbeat_at,
        )
        connection_id = meeting.sandbox_connection_id
    if connection_id is not None:
        try:
            async with sessions() as db:
                await _teardown(organization_id, meeting_id, connection_id, db)
        except Exception:
            # The row is closed; a session left behind still ends on its idle limit.
            logger.exception(
                "meeting_sandbox_teardown_failed", extra={"meeting_id": str(meeting_id)}
            )
    return 1
