"""What a member's agent may do with meetings: send a bot, read on it, call it back, delete it."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.background import spawn_after_commit
from app.core.config import settings
from app.core.exceptions import AuthorizationError, BadRequestError, ConflictError, NotFoundError
from app.core.permissions import AuthContext
from app.db.models.meeting import (
    ACTIVE_MEETING_STATUSES,
    Meeting,
    MeetingTranscriptLine,
)
from app.repositories import meeting_repo
from app.schemas.meeting import GoogleMeetConfig
from app.services.background_jobs import enqueue
from app.services.file_storage import delete_prefix_best_effort
from app.services.meetings.google_meet import meet_url
from app.services.meetings.teams import teams_url
from app.services.meetings.transcripts import audio_prefix
from app.services.sandbox_connection import SandboxConnectionService
from app.worker.jobs import RUN_MEETING_BOT, RunMeetingBot

GOOGLE_MEET = "google_meet"
TEAMS = "teams"


def meeting_link(url: str) -> tuple[str, str] | None:
    """The platform and canonical link of the meeting `url` is, or `None` when a bot joins no such call."""
    for platform, canonical in ((GOOGLE_MEET, meet_url), (TEAMS, teams_url)):
        link = canonical(url)
        if link is not None:
            return platform, link
    return None


def bot_job_key(meeting_id: UUID) -> str:
    """The dedupe key of the job that attends `meeting_id`."""
    return f"meeting:{meeting_id}"


def _member(ctx: AuthContext) -> UUID:
    if ctx.user_id is None:
        raise AuthorizationError(message="A meeting bot acts for a member, and this run has none")
    return ctx.user_id


class MeetingService:
    """Every meeting belongs to the member who sent the bot; nobody else reads or stops it."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def join(
        self,
        ctx: AuthContext,
        *,
        url: str,
        config: GoogleMeetConfig,
        request_key: UUID,
        agent_id: UUID | None,
        conversation_id: UUID | None,
        run_id: UUID | None,
        signed_in: bool,
        duration_minutes: int | None = None,
    ) -> Meeting:
        """Record the meeting and queue its bot, in the caller's transaction.

        Sends are serialized for the rest of that transaction, so two at once
        cannot both pass a limit or both create a meeting for one request key.
        The same request key returns the meeting it made, and the member's bot
        already in this call is returned rather than a second one sent. The stay
        is the shortest of what was asked, the agent's configuration and the
        deployment's limit. `signed_in` lets a Google Meet bot start with the
        member's saved Google sign-in, and is for a run that is the member,
        privately; a Teams bot always joins as a guest.

        Raises:
            BadRequestError: The link is not a Google Meet or Teams meeting, or there is
                no sandbox browser to send the bot from.
            ConflictError: The organization or the deployment already has its limit
                of bots in calls, or the request key belongs to another member's meeting.
        """
        user_id = _member(ctx)
        await meeting_repo.lock_admission(self.db)
        existing = await meeting_repo.get_by_request_key(self.db, request_key)
        if existing is not None:
            if existing.organization_id != ctx.organization_id or existing.user_id != user_id:
                raise ConflictError(message="This request already started another meeting")
            return existing
        if not settings.BROWSER_SANDBOX_ENABLED:
            raise BadRequestError(
                message="Meeting bots need the sandbox browser, which this deployment has not enabled"
            )
        found = meeting_link(url)
        if found is None:
            raise BadRequestError(
                message=(
                    "That is not a Google Meet or Microsoft Teams meeting link, such as "
                    "https://meet.google.com/abc-defg-hij or a Teams meeting's Join link"
                )
            )
        platform, link = found
        same_call = await meeting_repo.active_for_call(
            self.db,
            organization_id=ctx.organization_id,
            user_id=user_id,
            call=link.split("?", 1)[0],
        )
        if same_call is not None:
            return same_call
        limit = settings.MEETINGS_MAX_ACTIVE_PER_ORG
        if await meeting_repo.count_active(self.db, organization_id=ctx.organization_id) >= limit:
            raise ConflictError(
                message="This organization already has as many meeting bots in calls as it may",
                details={"limit": limit},
            )
        if await meeting_repo.count_active(self.db) >= settings.MEETINGS_MAX_ACTIVE:
            raise ConflictError(
                message="This deployment already has as many meeting bots in calls as it can run; try again later",
                details={"limit": settings.MEETINGS_MAX_ACTIVE},
            )
        try:
            connection = await SandboxConnectionService(self.db).resolve(
                ctx, None, ensure_default=False
            )
        except BadRequestError as error:
            raise BadRequestError(
                message="Meeting bots need a sandbox host; ask an administrator to set one up"
            ) from error
        if connection.kind != "docker" or not connection.row.base_url:
            raise BadRequestError(
                message="Meeting bots need a sandboxd host, and the default sandbox connection is not one"
            )
        minutes = min(
            duration_minutes or config.max_duration_minutes,
            config.max_duration_minutes,
            settings.MEETING_BOT_MAX_MINUTES,
        )
        meeting = await meeting_repo.create(
            self.db,
            organization_id=ctx.organization_id,
            user_id=user_id,
            agent_id=agent_id,
            conversation_id=conversation_id,
            run_id=run_id,
            request_key=request_key,
            sandbox_connection_id=connection.row.id,
            platform=platform,
            url=link,
            guest_name=config.guest_name,
            signed_in=signed_in and platform == GOOGLE_MEET,
            caption_language=config.caption_language,
            records_audio=config.record_audio,
            max_seconds=minutes * 60,
            lobby_timeout_seconds=config.lobby_timeout_seconds,
            now=datetime.now(UTC),
        )
        await enqueue(
            self.db,
            RUN_MEETING_BOT,
            RunMeetingBot(organization_id=ctx.organization_id, meeting_id=meeting.id),
            organization_id=ctx.organization_id,
            dedupe_key=bot_job_key(meeting.id),
        )
        return meeting

    async def get(
        self, ctx: AuthContext, meeting_id: UUID | None, *, conversation_id: UUID | None
    ) -> Meeting:
        """The member's meeting by id, or their newest one from this conversation.

        Raises:
            NotFoundError: There is no such meeting of theirs.
        """
        user_id = _member(ctx)
        if meeting_id is None:
            meeting = await meeting_repo.latest(
                self.db,
                organization_id=ctx.organization_id,
                user_id=user_id,
                conversation_id=conversation_id,
            )
        else:
            meeting = await meeting_repo.get(
                self.db, meeting_id, organization_id=ctx.organization_id
            )
        if meeting is None or meeting.user_id != user_id:
            raise NotFoundError(message="No such meeting", details={"meeting_id": meeting_id})
        return meeting

    async def leave(self, meeting: Meeting) -> Meeting:
        """Ask the bot to leave. It goes within seconds; a closed meeting is returned as it is.

        Raises:
            NotFoundError: The meeting was deleted since it was read.
        """
        if meeting.status not in ACTIVE_MEETING_STATUSES:
            return meeting
        stopped = await meeting_repo.request_stop(self.db, meeting.id, at=datetime.now(UTC))
        if stopped is None:
            raise NotFoundError(message="No such meeting", details={"meeting_id": meeting.id})
        return stopped

    async def delete(self, meeting: Meeting) -> None:
        """Delete a meeting, its whole transcript and its recorded audio for good.

        The audio's files go once the deletion commits, so a rollback never
        leaves a meeting whose minutes are gone.

        Raises:
            ConflictError: The bot is still joining, waiting or in the call. It has
                to be called back, and to have left, first.
        """
        if await meeting_repo.delete_closed(self.db, meeting.id) is None:
            raise ConflictError(
                message="The bot has not left the call yet; call it back, then delete the meeting once it has left",
                details={"meeting_id": meeting.id, "status": meeting.status},
            )
        spawn_after_commit(
            self.db,
            delete_prefix_best_effort(audio_prefix(meeting.organization_id, meeting.id)),
            name="meeting-audio-delete",
        )

    async def transcript(
        self, meeting: Meeting, *, last: int | None
    ) -> list[MeetingTranscriptLine]:
        """The lines of the version read: the live one, or a final pass that replaced it."""
        return await meeting_repo.list_lines(
            self.db, meeting.id, version=meeting.current_version, last=last
        )
