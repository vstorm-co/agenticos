"""The job that attends a meeting, and the sweep that closes one whose job died.

The job reads the meeting, re-checks that the member who sent the bot is still
an active one, resolves the sandbox host it was admitted on, and then holds no
database session while the bot is in the call: every report is its own short
transaction, so a two-hour meeting never pins a connection.
"""

import time
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit
from uuid import UUID

import anyio
from pydantic import JsonValue
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import BadRequestError
from app.core.permissions import AuthContext
from app.db.models.meeting import (
    ACTIVE_MEETING_STATUSES,
    Meeting,
    MeetingLeaveReason,
    MeetingStatus,
)
from app.db.session import get_worker_db_context
from app.repositories import agent_repo, meeting_repo
from app.repositories import background_job as background_job_repo
from app.services import browser_sign_in
from app.services.access import member_context
from app.services.meetings import _browser, _camera, chat, transcripts
from app.services.meetings._audio import AudioClip
from app.services.meetings._bot import (
    BotOutcome,
    BotSettings,
    CaptionLine,
    ChatMessage,
    ChatTurn,
    MeetingBot,
    Reply,
)
from app.services.meetings.google_meet import GoogleMeetBot
from app.services.meetings.service import TEAMS, bot_job_key
from app.services.meetings.teams import TeamsBot
from app.services.sandbox_connection import LOCAL_SERVICE_URLS, SandboxConnectionService
from app.worker.jobs import RunMeetingBot

type SessionFactory = transcripts.SessionFactory
type PageOpener = Callable[..., AbstractAsyncContextManager[_browser.OpenedPage]]
type Cookies = list[dict[str, JsonValue]]
type SignInLoader = Callable[[UUID, UUID], Awaitable[Cookies]]

STALE_AFTER = timedelta(minutes=5)
"""A running bot beats every few seconds, but opening a sandbox browser may take two
minutes before the first beat."""

QUEUED_UP_TO = timedelta(minutes=15)
"""How long the sweep leaves a meeting whose job is still queued - workers busy or
restarting - before it gives up on the bot ever starting."""

MEMBER_CHECK_SECONDS = 60.0
"""How often a bot in a call re-checks that the member who sent it is still an active one."""

LIFETIME_MARGIN_SECONDS = 60
"""The bot leaves this long before the sandbox host would end its browser."""

SANDBOX_MARGIN_SECONDS = 600
"""The browser outlives the longest stay and waiting room by this, so the bot leaves
the call itself rather than having its browser ended under it."""

REAPED_ERROR = "The meeting bot stopped responding, or never started; it is no longer in the call."
CANCELLED_ERROR = "The meeting bot was stopped by its worker before it left the call."
MEMBER_GONE_ERROR = "The member who sent the bot is no longer active in the organization."

_FAILED = frozenset(
    {
        MeetingLeaveReason.LOBBY_TIMEOUT,
        MeetingLeaveReason.DENIED,
        MeetingLeaveReason.PAGE_CLOSED,
        MeetingLeaveReason.MEMBER_INACTIVE,
        MeetingLeaveReason.ERROR,
        MeetingLeaveReason.REAPED,
        MeetingLeaveReason.NO_CHAT_NOTICE,
    }
)


async def _close(db: AsyncSession, meeting: Meeting, outcome: BotOutcome) -> None:
    """Record why the bot left, unless the row closed meanwhile - by the sweep, most likely."""
    status = MeetingStatus.FAILED if outcome.reason in _FAILED else MeetingStatus.ENDED
    closed = await meeting_repo.update_active(
        db,
        meeting.id,
        organization_id=meeting.organization_id,
        values={
            "status": status.value,
            "leave_reason": outcome.reason.value,
            "error": outcome.error[:500] if outcome.error else None,
            "ended_at": datetime.now(UTC),
        },
    )
    if closed is not None:
        await transcripts.after_call(db, closed)


@dataclass
class _Reports:
    """The bot's :class:`MeetingSink`: each report one transaction on the meeting's row.

    A heartbeat also re-checks, once a minute, that the member who sent the bot is
    still an active one; when they are not, the bot is told to leave and
    :attr:`member_gone` says why.
    """

    organization_id: UUID
    meeting_id: UUID
    sessions: SessionFactory
    clock: Callable[[], float] = time.monotonic
    member_gone: bool = False
    _checked: float = field(default_factory=time.monotonic)

    async def _set(self, values: dict[str, object]) -> None:
        async with self.sessions() as db:
            await meeting_repo.update_active(
                db, self.meeting_id, organization_id=self.organization_id, values=values
            )

    async def waiting(self) -> None:
        await self._set({"status": MeetingStatus.WAITING.value})

    async def admitted(self, *, as_account: bool) -> None:
        await self._set(
            {
                "status": MeetingStatus.IN_CALL.value,
                "joined_at": datetime.now(UTC),
                "joined_as_account": as_account,
            }
        )

    async def captions(self, *, on: bool, language_applied: bool) -> None:
        await self._set({"captions_on": on, "caption_language_applied": language_applied})

    async def noticed(self, *, sent: bool) -> None:
        await self._set({"chat_notice_sent": sent})

    async def recorded(self, clips: list[AudioClip], *, captioned: bool) -> None:
        await transcripts.store_clips(
            self.organization_id,
            self.meeting_id,
            clips,
            captioned=captioned,
            sessions=self.sessions,
        )

    async def beat(self, lines: list[CaptionLine]) -> bool:
        async with self.sessions() as db:
            meeting = await meeting_repo.heartbeat(db, self.meeting_id, at=datetime.now(UTC))
            if meeting is None:
                # Closed under the bot - by the sweep, most likely - so it leaves.
                return True
            await meeting_repo.append_lines(
                db, meeting, lines=[(line.speaker, line.text, line.spoken_at) for line in lines]
            )
            now = self.clock()
            if now - self._checked >= MEMBER_CHECK_SECONDS:
                self._checked = now
                actor = await member_context(
                    db, organization_id=meeting.organization_id, user_id=meeting.user_id
                )
                if actor is None:
                    self.member_gone = True
                    return True
            return meeting.stop_requested_at is not None

    async def chat(self, messages: list[ChatMessage]) -> ChatTurn:
        async with self.sessions() as db:
            meeting = await meeting_repo.get(
                db, self.meeting_id, organization_id=self.organization_id
            )
            if meeting is None or meeting.status != MeetingStatus.IN_CALL.value:
                return ChatTurn([], waiting=False)
            await chat.take_chat(
                db,
                meeting,
                [(message.sender, message.text) for message in messages],
                at=datetime.now(UTC),
            )
            replies = [
                Reply(row.id, row.reply or chat.FAILED_REPLY)
                for row in await meeting_repo.due_replies(db, meeting.id)
            ]
            return ChatTurn(replies, waiting=await meeting_repo.has_open_questions(db, meeting.id))

    async def replied(self, reply: Reply, *, said: str | None) -> None:
        async with self.sessions() as db:
            await meeting_repo.mark_replied(
                db, self.meeting_id, reply.id, said=said, at=datetime.now(UTC)
            )


def _bot_for(platform: str) -> type[MeetingBot]:
    return TeamsBot if platform == TEAMS else GoogleMeetBot


@dataclass(frozen=True)
class _Admitted:
    target: _browser.SandboxTarget
    bot: type[MeetingBot]
    settings: BotSettings
    signed_in_as: UUID | None
    """The member whose saved Google sign-in the bot starts with, if it may use one."""
    camera: str | None = None
    """The script that shows the agent's animated avatar as the bot's camera, if it shows one."""


GOOGLE_SITE = "google.com"
"""Meet's own session is issued by accounts.google.com from the account's cookies there, so
the bot takes every Google cookie a kept sign-in holds, not only Meet's."""


async def google_sign_in(organization_id: UUID, user_id: UUID) -> Cookies:
    """The member's saved Google cookies, from sign-ins they kept in the web browser."""
    sign_ins = await browser_sign_in.load_for(organization_id, user_id, site=GOOGLE_SITE)
    return [cookie for sign_in in sign_ins for cookie in sign_in.cookies]


async def _admit(db: AsyncSession, meeting: Meeting) -> _Admitted | BotOutcome:
    """What the bot needs to start, or why it must not."""
    if meeting.stop_requested_at is not None:
        return BotOutcome(MeetingLeaveReason.REQUESTED)
    actor = await member_context(
        db, organization_id=meeting.organization_id, user_id=meeting.user_id
    )
    if actor is None:
        return BotOutcome(MeetingLeaveReason.MEMBER_INACTIVE, MEMBER_GONE_ERROR)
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
    camera = await _camera_for(db, meeting)
    return _Admitted(
        _browser.SandboxTarget(connection.row.base_url, connection.token),
        _bot_for(meeting.platform),
        BotSettings(
            url=meeting.url,
            guest_name=meeting.guest_name,
            max_seconds=meeting.max_seconds,
            lobby_timeout_seconds=meeting.lobby_timeout_seconds,
            caption_language=meeting.caption_language,
            audio_days=settings.MEETING_AUDIO_RETENTION_DAYS if meeting.records_audio else None,
            answers_chat=meeting.answers_chat,
            avatar=camera is not None,
        ),
        meeting.user_id if meeting.signed_in and _holds_sign_ins(connection.row.base_url) else None,
        camera,
    )


async def _camera_for(db: AsyncSession, meeting: Meeting) -> str | None:
    """The camera script showing the sending agent's blob, as it looks now; none without the agent."""
    agent = (
        await agent_repo.get(db, meeting.agent_id, organization_id=meeting.organization_id)
        if meeting.shows_avatar and meeting.agent_id is not None
        else None
    )
    if agent is None:
        return None
    return _camera.camera_js(_camera.avatar_for(agent.slug, agent.avatar_color), agent.name)


def _holds_sign_ins(base_url: str) -> bool:
    """Whether the member's Google cookies may go to the sandbox host at `base_url`.

    An organization's administrators choose its sandbox hosts, and a kept sign-in is
    the member's own session, so it goes only to a host the operator runs: this
    deployment's own sandbox, or one in `BROWSER_CDP_ALLOWED_HOSTS`, the browsers the
    web browser itself carries kept sign-ins into. Checked on the connection as it is
    when the bot starts, not as it was when the bot was sent. Elsewhere the bot joins
    as a guest.
    """
    if base_url.rstrip("/") in LOCAL_SERVICE_URLS:
        return True
    host = urlsplit(base_url).hostname
    allowed = {entry.strip().lower() for entry in settings.BROWSER_CDP_ALLOWED_HOSTS}
    return host is not None and host.lower() in allowed


async def run_meeting(
    payload: RunMeetingBot,
    *,
    sessions: SessionFactory = get_worker_db_context,
    open_page: PageOpener = _browser.meet_page,
    sign_in: SignInLoader = google_sign_in,
) -> None:
    """Attend the meeting `payload` names and record why the bot left.

    A Google Meet meeting sent from a run that is the member, privately, starts
    with their saved Google sign-in when they kept one; any other joins as a guest.

    The row is claimed with a heartbeat before the browser opens, so a sweep that
    closed it first is seen here and nothing is opened. A job cancelled under the
    bot - its worker stopping, or its time limit - still closes the row.
    """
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
        if await meeting_repo.heartbeat(db, meeting.id, at=datetime.now(UTC)) is None:
            return
    reports = _Reports(payload.organization_id, payload.meeting_id, sessions)
    lifetime = (
        admitted.settings.max_seconds
        + admitted.settings.lobby_timeout_seconds
        + SANDBOX_MARGIN_SECONDS
    )
    try:
        cookies = (
            await sign_in(payload.organization_id, admitted.signed_in_as)
            if admitted.signed_in_as is not None
            else []
        )
        async with open_page(
            admitted.target,
            organization_id=payload.organization_id,
            meeting_id=payload.meeting_id,
            lifetime_seconds=lifetime,
            origin=f"https://{urlsplit(admitted.settings.url).netloc}",
            cookies=cookies,
            record_audio=admitted.settings.audio_days is not None,
            camera=admitted.camera,
        ) as opened:
            settings, cut_short = _within(
                replace(admitted.settings, signed_in=bool(cookies)), opened.lifetime_seconds
            )
            outcome = await admitted.bot(opened.page, settings, reports).run()
        if reports.member_gone:
            outcome = BotOutcome(MeetingLeaveReason.MEMBER_INACTIVE, MEMBER_GONE_ERROR)
        elif cut_short and outcome.reason is MeetingLeaveReason.DURATION:
            outcome = BotOutcome(
                MeetingLeaveReason.DURATION,
                f"The sandbox host ends a browser after {opened.lifetime_seconds // 60} minutes, "
                "so the bot left then; an administrator can raise SANDBOXD_INTERACTIVE_MAX_LIFETIME.",
            )
    except anyio.get_cancelled_exc_class():
        with anyio.CancelScope(shield=True):
            await _finish(payload, sessions, BotOutcome(MeetingLeaveReason.ERROR, CANCELLED_ERROR))
        raise
    except Exception as error:
        # Recorded on the row for the member, with the cause kept in the log only:
        # a browser or sandbox error can carry page text or a host's address.
        _browser.log_failure("meeting_bot_failed", payload.meeting_id, error)
        outcome = BotOutcome(MeetingLeaveReason.ERROR, "The meeting bot stopped unexpectedly.")
    await _finish(payload, sessions, outcome)


def _within(settings: BotSettings, lifetime_seconds: int) -> tuple[BotSettings, bool]:
    """The stay shortened to end before the browser does, and whether it had to be."""
    room = lifetime_seconds - LIFETIME_MARGIN_SECONDS
    if settings.max_seconds <= room:
        return settings, False
    return replace(settings, max_seconds=max(room, 0)), True


async def _finish(payload: RunMeetingBot, sessions: SessionFactory, outcome: BotOutcome) -> None:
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
        except Exception as error:
            _browser.log_failure("meeting_reap_failed", meeting_id, error)
    return closed


async def _reap_one(
    organization_id: UUID, meeting_id: UUID, *, before: datetime, sessions: SessionFactory
) -> int:
    async with sessions() as db:
        meeting = await meeting_repo.get(db, meeting_id, organization_id=organization_id)
        if meeting is None or meeting.heartbeat_at is None:
            return 0
        if meeting.created_at > datetime.now(UTC) - QUEUED_UP_TO and (
            await background_job_repo.queued_with_key(db, bot_job_key(meeting_id))
        ):
            # Not silent: its job has not been picked up yet.
            return 0
        outcome = BotOutcome(MeetingLeaveReason.REAPED, REAPED_ERROR)
        closed = await meeting_repo.close_stale(
            db,
            meeting_id,
            before=before,
            values={
                "status": MeetingStatus.FAILED.value,
                "leave_reason": outcome.reason.value,
                "error": outcome.error,
                "ended_at": meeting.heartbeat_at,
            },
        )
        if closed is None:
            # It beat, or closed, since it was listed; its bot still owns the sandbox.
            return 0
        await transcripts.after_call(db, closed)
        connection_id = closed.sandbox_connection_id
    if connection_id is not None:
        try:
            async with sessions() as db:
                await _teardown(organization_id, meeting_id, connection_id, db)
        except Exception as error:
            # The row is closed; a session left behind still ends on its idle limit.
            _browser.log_failure("meeting_sandbox_teardown_failed", meeting_id, error)
    return 1
