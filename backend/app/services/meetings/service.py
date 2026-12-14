"""What a member's agent may do with meetings: send a bot, read on it, call it back, delete it."""

import enum
from datetime import UTC, datetime
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import AuthorizationError, BadRequestError, ConflictError, NotFoundError
from app.core.permissions import AuthContext, Perm
from app.db.models.agent import Agent
from app.db.models.meeting import (
    ACTIVE_MEETING_STATUSES,
    LIVE_VERSION,
    Meeting,
    MeetingFileRemoval,
    MeetingSeries,
    MeetingTranscriptLine,
)
from app.repositories import agent_repo, meeting_repo, project_repo
from app.repositories import memory_claim as memory_claim_repo
from app.schemas.meeting import GoogleMeetConfig, JoinAs, MeetingErase
from app.services.access import PROJECT, resolve_access
from app.services.background_jobs import enqueue
from app.services.meetings.google_meet import meet_url
from app.services.meetings.removals import queue_file_removal
from app.services.meetings.summaries import queue_summary
from app.services.meetings.teams import teams_url
from app.services.meetings.transcripts import stop_final_pass
from app.services.sandbox_connection import ResolvedConnection, SandboxConnectionService
from app.worker.jobs import RUN_MEETING_BOT, RunMeetingBot

DEFAULT_GUEST_NAME = "AgenticOS"
"""The name a bot sent without an agent joins with, when its configuration names none."""

GOOGLE_MEET = "google_meet"
TEAMS = "teams"
TRANSCRIPT_ERASED_ERROR = "The transcript was deleted before this summary was written"


# The most a meeting's stored link holds; a canonical link can be longer than the one sent.
LINK_MAX = 2048


def meeting_link(url: str) -> tuple[str, str] | None:
    """The platform and canonical link of the meeting `url` is, or `None` when a bot joins no
    such call or its canonical link is longer than a meeting keeps."""
    for platform, canonical in ((GOOGLE_MEET, meet_url), (TEAMS, teams_url)):
        link = canonical(url)
        if link is not None:
            return (platform, link) if len(link) <= LINK_MAX else None
    return None


def bot_job_key(meeting_id: UUID) -> str:
    """The dedupe key of the job that attends `meeting_id`."""
    return f"meeting:{meeting_id}"


def _still_in_call(meeting: Meeting) -> ConflictError:
    return ConflictError(
        message="The bot has not left the call yet; call it back, then delete once it has left",
        details={"meeting_id": meeting.id, "status": meeting.status},
    )


def member_of(ctx: AuthContext) -> UUID:
    """The member a meeting is sent for and read by.

    Raises:
        AuthorizationError: The caller is not a person.
    """
    if ctx.user_id is None:
        raise AuthorizationError(message="A meeting bot acts for a member, and this run has none")
    return ctx.user_id


def require_published(agent: Agent) -> None:
    """Refuse an agent picked to send a bot that has no published version to answer with.

    Raises:
        BadRequestError: It was never published.
    """
    if agent.current_version_id is None:
        raise BadRequestError(
            message=f"Publish {agent.name} before it sends a bot to a call",
            details={"agent_id": agent.id},
        )


async def default_meeting_agent(db: AsyncSession, ctx: AuthContext) -> Agent | None:
    """Check run access to the starter, or to transcription alone if none is installed."""
    starter = await agent_repo.get_shipped_starter(db, organization_id=ctx.organization_id)
    if starter is not None:
        from app.services.agent_registry import AgentRegistryService

        return await AgentRegistryService(db).get(ctx, starter.id, perm=Perm.AGENTS_RUN)
    # A bot without an agent still occupies a worker and can use paid transcription.
    if not ctx.has(Perm.AGENTS_RUN):
        raise AuthorizationError(message="Sending a meeting bot requires permission to run agents")
    return None


async def agent_meeting_config(db: AsyncSession, agent: Agent | None) -> GoogleMeetConfig:
    """How the agent's published version sends a bot, or the defaults without one.

    Raises:
        BadRequestError: The published version's meeting settings no longer validate.
    """
    from app.agents.spec import AgentSpec

    if agent is None or agent.current_version_id is None:
        return GoogleMeetConfig()
    version = await agent_repo.get_version(
        db, agent.current_version_id, organization_id=agent.organization_id
    )
    capabilities = [] if version is None else AgentSpec.model_validate(version.spec).capabilities
    binding = next((binding for binding in capabilities if binding.id == "google_meet"), None)
    try:
        return GoogleMeetConfig.model_validate(binding.config if binding else {})
    except ValidationError as error:
        raise BadRequestError(
            message=f"The meeting settings {agent.name} was published with are not valid; "
            "publish it again with valid ones",
            details={"agent_id": agent.id, "errors": error.errors(include_url=False)},
        ) from error


class SandboxProblem(enum.StrEnum):
    NO_HOST = "no_host"
    NOT_SANDBOXD = "not_sandboxd"


SANDBOX_MESSAGES = {
    SandboxProblem.NO_HOST: "Meeting bots need a sandbox host; ask an administrator to set one up",
    SandboxProblem.NOT_SANDBOXD: (
        "Meeting bots need a sandboxd host, and the default sandbox connection is not one"
    ),
}


async def meeting_sandbox(
    db: AsyncSession, ctx: AuthContext
) -> ResolvedConnection | SandboxProblem:
    """The organization's default sandbox connection a bot runs on, or why there is none."""
    try:
        connection = await SandboxConnectionService(db).resolve(ctx, None, ensure_default=False)
    except BadRequestError:
        return SandboxProblem.NO_HOST
    if connection.kind != "docker" or not connection.row.base_url:
        return SandboxProblem.NOT_SANDBOXD
    return connection


def answers_chat(config: GoogleMeetConfig, agent: Agent | None) -> bool:
    """Whether the bot answers questions in the call's chat.

    Only a published agent answers, and only while a meeting may ask anything:
    otherwise the bot invites no questions it would leave unanswered.
    """
    return (
        config.answer_in_chat
        and agent is not None
        and agent.current_version_id is not None
        and settings.MEETING_CHAT_QUESTIONS_MAX > 0
    )


def _call(link: str) -> str:
    """The call a link joins, whatever its query says."""
    return link.split("?", 1)[0]


def _check_identity(meeting: Meeting, requested: JoinAs | None) -> None:
    if requested is None:
        return
    if meeting.signed_in or (requested == "organization") != (
        meeting.google_account_id is not None
    ):
        raise ConflictError(message="This bot was already sent with a different identity")


class MeetingService:
    """Every meeting belongs to the member who sent the bot; nobody else reads or stops it."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def send(
        self,
        ctx: AuthContext,
        *,
        url: str,
        agent_id: UUID | None,
        request_key: UUID,
        project_id: UUID | None = None,
        instructions: str | None = None,
        join_as: JoinAs | None = None,
    ) -> Meeting:
        """Send a bot from the console, as the agent the member picked or the organization's AgenticOS agent.

        The bot is configured as the agent's published version would send it, and
        uses the configured Meet account unless the sender chooses a guest. A project
        picked is where the meeting goes; without one, the series' remembered project.
        Instructions apply only when creating a meeting. Returning an existing
        meeting preserves any edits its owner has made since the first send.

        Raises:
            AuthorizationError: No agent is installed and the member cannot run agents.
            NotFoundError: The agent is not one the member may run, or the project not
                one they may work in.
            BadRequestError, ConflictError: As `join` refuses.
        """
        if project_id is not None:
            project = await project_repo.get(
                self.db, project_id, organization_id=ctx.organization_id
            )
            if project is None or not await resolve_access(
                self.db, ctx, project, Perm.PROJECTS_USE, resource_type=PROJECT
            ):
                raise NotFoundError(
                    message="No such project you may put meetings in",
                    details={"project_id": str(project_id)},
                )
        if agent_id is not None:
            from app.services.agent_registry import AgentRegistryService

            agent = await AgentRegistryService(self.db).get(ctx, agent_id, perm=Perm.AGENTS_RUN)
            require_published(agent)
        else:
            agent = await default_meeting_agent(self.db, ctx)
        return await self.join(
            ctx,
            url=url,
            config=await agent_meeting_config(self.db, agent),
            request_key=request_key,
            agent_id=agent.id if agent is not None else None,
            conversation_id=None,
            run_id=None,
            join_as=join_as,
            project_id=project_id,
            initial_instructions=instructions,
        )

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
        duration_minutes: int | None = None,
        calendar_series: str | None = None,
        project_id: UUID | None = None,
        initial_instructions: str | None = None,
        join_as: JoinAs | None = None,
    ) -> Meeting:
        """Record the meeting and queue its bot, in the caller's transaction.

        Sends are serialized for the rest of that transaction, so two at once
        cannot both pass a limit or both create a meeting for one request key.
        The same request key returns the meeting it made, and the member's bot
        already in this call is returned rather than a second one sent. The stay
        is the shortest of what was asked, the agent's configuration and the
        deployment's limit. Google Meet defaults to the organization's dedicated
        account when available. Guest sends and Teams always start with an empty browser.
        `calendar_series` names the recurring event this call belongs to.

        Raises:
            BadRequestError: The link is not a Google Meet or Teams meeting, or there is
                no sandbox browser to send the bot from.
            ConflictError: The organization or the deployment already has its limit
                of bots in calls, or the request key belongs to another member's meeting.
        """
        user_id = member_of(ctx)
        await meeting_repo.lock_admission(self.db)
        existing = await meeting_repo.get_by_request_key(self.db, request_key)
        if existing is not None:
            if existing.organization_id != ctx.organization_id or existing.user_id != user_id:
                raise ConflictError(message="This request already started another meeting")
            # The key stands for one send: the same call and agent repeated get the meeting
            # it made, and anything else under it is a different request, not a retry.
            found = meeting_link(url)
            same_call = found is not None and _call(found[1]) == _call(existing.url)
            if not same_call or agent_id != existing.agent_id:
                raise ConflictError(
                    message="This request already sent a bot to another call or agent; "
                    "send it again as a new request"
                )
            _check_identity(existing, join_as)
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
        call = _call(link)
        same_call = await meeting_repo.active_for_call(
            self.db, organization_id=ctx.organization_id, user_id=user_id, call=call
        )
        if same_call is not None:
            _check_identity(same_call, join_as)
            return same_call
        account_id = None
        if platform == GOOGLE_MEET and join_as != "guest":
            account_id = await meeting_repo.google_account_id(
                self.db, organization_id=ctx.organization_id
            )
        if join_as == "organization" and account_id is None:
            raise BadRequestError(
                message="This call has no organization Google Meet account. Choose Guest or connect an account."
            )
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
        connection = await meeting_sandbox(self.db, ctx)
        if isinstance(connection, SandboxProblem):
            raise BadRequestError(message=SANDBOX_MESSAGES[connection])
        minutes = min(
            duration_minutes or config.max_duration_minutes,
            config.max_duration_minutes,
            settings.MEETING_BOT_MAX_MINUTES,
        )
        series = await self._series(
            ctx, user_id=user_id, platform=platform, call=call, calendar_series=calendar_series
        )
        # A project the caller picked, and checked, wins over the one the meeting would go to.
        project_id = project_id or await self._project(
            ctx,
            conversation_id=conversation_id,
            remembered=series.project_id if series is not None else None,
        )
        agent = (
            await agent_repo.get(self.db, agent_id, organization_id=ctx.organization_id)
            if agent_id is not None
            else None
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
            # Named after its agent unless the configuration names it otherwise.
            guest_name=(
                config.guest_name or (agent.name if agent is not None else DEFAULT_GUEST_NAME)
            )[:100],
            google_account_id=account_id,
            caption_language=config.caption_language,
            records_audio=config.record_audio,
            answers_chat=answers_chat(config, agent),
            shows_avatar=config.show_avatar and agent is not None,
            max_seconds=minutes * 60,
            lobby_timeout_seconds=config.lobby_timeout_seconds,
            now=datetime.now(UTC),
            project_id=project_id,
            series_id=series.id if series is not None else None,
        )
        if instructions := (initial_instructions or "").strip():
            await meeting_repo.put_settings(
                self.db,
                "meeting_id",
                meeting.id,
                organization_id=ctx.organization_id,
                instructions=instructions,
                updated_by_user_id=user_id,
            )
        await enqueue(
            self.db,
            RUN_MEETING_BOT,
            RunMeetingBot(organization_id=ctx.organization_id, meeting_id=meeting.id),
            organization_id=ctx.organization_id,
            dedupe_key=bot_job_key(meeting.id),
        )
        return meeting

    async def _series(
        self,
        ctx: AuthContext,
        *,
        user_id: UUID,
        platform: str,
        call: str,
        calendar_series: str | None,
    ) -> MeetingSeries | None:
        """The member's series for this call.

        A calendar's recurring event is one from its first meeting, by its own id, so
        a room it shares with other events never joins them and a changed link never
        splits it. Any other call link is made one the second time they use it.
        """
        key = f"calendar:{calendar_series}" if calendar_series else f"call:{call}"
        series = await meeting_repo.series_by_key(
            self.db, organization_id=ctx.organization_id, user_id=user_id, key=key
        )
        if series is not None:
            return series
        if calendar_series:
            return await meeting_repo.add_series(
                self.db,
                organization_id=ctx.organization_id,
                user_id=user_id,
                platform=platform,
                call=call,
                key=key,
            )
        earlier = await meeting_repo.earlier_for_call(
            self.db, organization_id=ctx.organization_id, user_id=user_id, call=call
        )
        if earlier is None:
            return None
        series = await meeting_repo.add_series(
            self.db,
            organization_id=ctx.organization_id,
            user_id=user_id,
            platform=platform,
            call=call,
            key=key,
        )
        earlier.series_id = series.id
        return series

    async def _project(
        self, ctx: AuthContext, *, conversation_id: UUID | None, remembered: UUID | None
    ) -> UUID | None:
        """The project a meeting goes to: its conversation's, else the one its series remembers.

        Only one the member may still work in, so a meeting is never put where they cannot.
        """
        for candidate in (
            await meeting_repo.conversation_project(self.db, conversation_id)
            if conversation_id is not None
            else None,
            remembered,
        ):
            if candidate is None:
                continue
            project = await project_repo.get(
                self.db, candidate, organization_id=ctx.organization_id
            )
            if project is not None and await resolve_access(
                self.db, ctx, project, Perm.PROJECTS_USE, resource_type=PROJECT
            ):
                return candidate
        return None

    async def get(
        self, ctx: AuthContext, meeting_id: UUID | None, *, conversation_id: UUID | None
    ) -> Meeting:
        """The member's meeting by id, or their newest one from this conversation.

        Raises:
            NotFoundError: There is no such meeting of theirs.
        """
        user_id = member_of(ctx)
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

    async def delete(self, meeting: Meeting) -> MeetingFileRemoval:
        """Delete a meeting and everything kept about it for good (#2093 Q17, Delete everything).

        Its rows go with it, and so do the decisions its summaries kept in memory.
        The audio's files are removed by a job queued in this transaction, so a
        rollback never leaves a meeting whose minutes are gone; the removal it
        returns says whether the files went. Tasks already added to a task board stay.

        Raises:
            ConflictError: The bot is still joining, waiting or in the call. It has
                to be called back, and to have left, first.
        """
        runs = await meeting_repo.summary_runs(self.db, meeting.id)
        deleted = await meeting_repo.delete_closed(self.db, meeting.id)
        if deleted is None:
            raise _still_in_call(meeting)
        await memory_claim_repo.delete_from_runs(
            self.db, organization_id=meeting.organization_id, run_ids=runs
        )
        return await queue_file_removal(self.db, deleted, whole=True)

    async def erase(self, meeting: Meeting, parts: MeetingErase) -> Meeting:
        """Delete the chosen parts of a meeting for good, and keep the rest (#2093 Q17).

        The caller holds the meeting's row. Each part is marked as deleted, so the
        final pass or a summary already running cannot write it back, and a new
        summary keeps counting from the last number given out.

        Raises:
            ConflictError: The bot is still joining, waiting or in the call.
        """
        if meeting.status in ACTIVE_MEETING_STATUSES:
            raise _still_in_call(meeting)
        now = datetime.now(UTC)
        if parts.audio and meeting.audio_deleted_at is None:
            await meeting_repo.delete_segments(self.db, meeting.id)
            await queue_file_removal(self.db, meeting, whole=False)
            meeting.audio_deleted_at = now
        if parts.transcript:
            await meeting_repo.erase_transcript(self.db, meeting.id)
            await meeting_repo.fail_pending_summaries(
                self.db, meeting.id, error=TRANSCRIPT_ERASED_ERROR
            )
            meeting.transcript_lines = 0
            meeting.current_version = LIVE_VERSION
            meeting.transcript_erased_at = now
        pass_cancelled = (parts.audio or parts.transcript) and await stop_final_pass(
            self.db, meeting
        )
        if parts.summary:
            runs = await meeting_repo.erase_summaries(self.db, meeting.id)
            await memory_claim_repo.delete_from_runs(
                self.db, organization_id=meeting.organization_id, run_ids=runs
            )
            meeting.current_summary = None
            meeting.summary_erased_at = now
        if parts.records:
            await meeting_repo.erase_records(self.db, meeting.id)
            meeting.records_erased_at = now
        if (
            pass_cancelled
            and meeting.current_summary is None
            and not await meeting_repo.summary_in_progress(self.db, meeting.id)
        ):
            # The summary waited for the pass, which no longer comes: the transcript
            # kept is summarized now, unless it or the summary went with this erasure.
            await queue_summary(self.db, meeting, created_by=None)
        meeting.revision += 1
        await self.db.flush()
        return meeting

    async def transcript(
        self, meeting: Meeting, *, last: int | None
    ) -> list[tuple[MeetingTranscriptLine, str]]:
        """The lines of the version read, each with its speaker's name as the member corrected it."""
        lines = await meeting_repo.list_lines(
            self.db, meeting.id, version=meeting.current_version, last=last
        )
        names = await meeting_repo.speaker_names(self.db, meeting.id)
        return [(line, names.get(line.speaker, line.speaker)) for line in lines]
