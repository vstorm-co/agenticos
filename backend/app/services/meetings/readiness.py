"""Whether a bot sent from the console now would join, and what it would do there (#2093).

Read before a send: the conditions a send refuses on, and what a send cannot see -
whether a worker serves the meeting pool, whether speech to text is set up for a
bot that records, whether the agent answers the call's chat, and whether the bot
joins as a guest - so the member learns which of them will not happen before a
bot is queued, and what to do about it.
"""

from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.browser_sign_ins import belongs_to
from app.core.config import settings
from app.core.exceptions import BadRequestError
from app.core.permissions import AuthContext, Perm
from app.db.models.agent import Agent
from app.repositories import agent_repo, meeting_repo
from app.repositories import background_worker as worker_repo
from app.repositories import browser_sign_in as sign_in_repo
from app.schemas.meeting import GoogleMeetConfig, MeetingReadiness, ReadinessCheck
from app.services.meetings.runner import GOOGLE_SITE
from app.services.meetings.service import (
    SandboxProblem,
    agent_meeting_config,
    answers_chat,
    meeting_sandbox,
    member_of,
)
from app.services.meetings.transcripts import speech_engine
from app.worker.jobs import Pool

WORKER_SILENT_AFTER = timedelta(minutes=2)
"""A worker that has not beaten for this long serves no pool (it beats every 15 seconds)."""

type Platform = Literal["google_meet", "teams"]


class MeetingReadinessService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def check(
        self, ctx: AuthContext, *, agent_id: UUID | None, platform: Platform | None
    ) -> MeetingReadiness:
        """What a console send as the agent picked, or the AgenticOS agent, depends on now.

        Raises:
            AuthorizationError: The caller is not a person.
            NotFoundError: The agent is not one the member may run.
        """
        user_id = member_of(ctx)
        if agent_id is not None:
            from app.services.agent_registry import AgentRegistryService

            agent = await AgentRegistryService(self.db).get(ctx, agent_id, perm=Perm.AGENTS_RUN)
        else:
            agent = await agent_repo.get_shipped_starter(
                self.db, organization_id=ctx.organization_id
            )
        agent_check, config = await self._agent(agent, picked=agent_id is not None)
        checks = [
            await self._sandbox(ctx),
            await self._workers(),
            await self._capacity(ctx),
            agent_check,
            await self._speech(ctx, agent, config),
            await self._join(ctx, user_id, platform),
        ]
        return MeetingReadiness(
            ready=all(check.status != "blocked" for check in checks), checks=checks
        )

    async def _sandbox(self, ctx: AuthContext) -> ReadinessCheck:
        if not settings.BROWSER_SANDBOX_ENABLED:
            return ReadinessCheck(key="sandbox", status="blocked", code="browser_disabled")
        found = await meeting_sandbox(self.db, ctx)
        if isinstance(found, SandboxProblem):
            return ReadinessCheck(key="sandbox", status="blocked", code=found.value)
        return ReadinessCheck(key="sandbox", status="ok", code="ready")

    async def _workers(self) -> ReadinessCheck:
        """A bot waits in the queue until a live worker serves the meeting pool."""
        seen = await worker_repo.list_seen_since(
            self.db, since=datetime.now(UTC) - WORKER_SILENT_AFTER
        )
        if any(Pool.MEETING.value in worker.pools for worker in seen):
            return ReadinessCheck(key="workers", status="ok", code="running")
        return ReadinessCheck(key="workers", status="warning", code="none")

    async def _capacity(self, ctx: AuthContext) -> ReadinessCheck:
        ours = await meeting_repo.count_active(self.db, organization_id=ctx.organization_id)
        if ours >= settings.MEETINGS_MAX_ACTIVE_PER_ORG:
            return ReadinessCheck(
                key="capacity",
                status="blocked",
                code="organization_full",
                limit=settings.MEETINGS_MAX_ACTIVE_PER_ORG,
            )
        if await meeting_repo.count_active(self.db) >= settings.MEETINGS_MAX_ACTIVE:
            return ReadinessCheck(
                key="capacity",
                status="blocked",
                code="deployment_full",
                limit=settings.MEETINGS_MAX_ACTIVE,
            )
        return ReadinessCheck(key="capacity", status="ok", code="free")

    async def _agent(
        self, agent: Agent | None, *, picked: bool
    ) -> tuple[ReadinessCheck, GoogleMeetConfig]:
        """Whether the agent may send the bot and answers in the call, with its settings.

        A send refuses an agent picked that was never published; without one picked,
        the bot is sent as the AgenticOS agent, and only transcribes without it.
        """
        if picked and agent is not None and agent.current_version_id is None:
            return (
                ReadinessCheck(key="agent", status="blocked", code="not_published"),
                GoogleMeetConfig(),
            )
        try:
            config = await agent_meeting_config(self.db, agent)
        except BadRequestError:
            return (
                ReadinessCheck(key="agent", status="blocked", code="invalid_settings"),
                GoogleMeetConfig(),
            )
        if answers_chat(config, agent):
            return ReadinessCheck(key="agent", status="ok", code="answers"), config
        # Not answering is a choice when the settings say so, and a loss when they do not.
        status: Literal["ok", "warning"] = "warning" if config.answer_in_chat else "ok"
        return ReadinessCheck(key="agent", status=status, code="transcribes_only"), config

    async def _speech(
        self, ctx: AuthContext, agent: Agent | None, config: GoogleMeetConfig
    ) -> ReadinessCheck:
        """A recording bot hears a call without captions, and all of it again, by speech to text."""
        if not config.record_audio:
            return ReadinessCheck(key="speech_to_text", status="ok", code="not_recording")
        engine = await speech_engine(
            self.db,
            organization_id=ctx.organization_id,
            agent_id=agent.id if agent is not None else None,
        )
        if engine is None:
            return ReadinessCheck(key="speech_to_text", status="warning", code="none")
        return ReadinessCheck(key="speech_to_text", status="ok", code="ready")

    async def _join(
        self, ctx: AuthContext, user_id: UUID, platform: Platform | None
    ) -> ReadinessCheck:
        """From the console a bot joins as a named guest, never as their Google account."""
        if platform == "teams":
            return ReadinessCheck(key="join", status="ok", code="teams_guest")
        rows = await sign_in_repo.list_for(
            self.db, organization_id=ctx.organization_id, user_id=user_id
        )
        if any(belongs_to(row.site, GOOGLE_SITE) for row in rows):
            return ReadinessCheck(key="join", status="ok", code="guest_with_google_sign_in")
        return ReadinessCheck(key="join", status="ok", code="guest")
