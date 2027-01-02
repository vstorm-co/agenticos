"""Reporting objectionable messages, blocking members, and consent to AI processing.

A member reports a message they can read: an agent's answer, or a teammate's message in
a chat they share. The holders of `members:manage` are told, and dismiss the report or
remove the message. A report can also block the message's author for the reporter, which
hides what that person writes from them; the console reads the block list and folds the
messages away. Blocking is never silent: it travels with a report, so the people who look
after the organization's members hear about it.

The phone app also asks each person once, before they chat, to agree that their
messages go to the AI providers the organization's models run on. The answer is kept on
the account, and what this module lists is what the question names.
"""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.model_resolver import PROVIDERS
from app.core.audit import record_audit
from app.core.exceptions import (
    AuthorizationError,
    BadRequestError,
    ConflictError,
    NotFoundError,
    RateLimitError,
)
from app.core.permissions import ROLE_PERMS, AuthContext, Perm
from app.db.models.agent import Agent
from app.db.models.agent_run import RunStatus
from app.db.models.content_report import REPORT_EXCERPT_LENGTH, ContentReport, ReportStatus
from app.db.models.conversation import Message
from app.repositories import (
    agent_run_repo,
    content_report_repo,
    conversation_repo,
    credential_repo,
    member_repo,
    user_repo,
)
from app.schemas.content_report import (
    AiProcessingRead,
    AiProvider,
    ContentReportCreate,
    ContentReportFiled,
    ContentReportRead,
    MemberBlockRead,
)
from app.schemas.conversation import ChatPerson, ConversationAgent
from app.services import rate_limit
from app.services.authz import PrincipalService
from app.services.conversation import ConversationService
from app.services.notifications import NotificationService

MEMBERS_MANAGE_ROLES: tuple[str, ...] = tuple(
    role for role, perms in ROLE_PERMS.items() if perms.get(Perm.MEMBERS_MANAGE) is not None
)
"""The roles that look after members: who decides a report, and is told of it."""

_LIVE_RUN = frozenset({RunStatus.RUNNING, RunStatus.AWAITING_APPROVAL, RunStatus.AWAITING_ANSWER})


def _excerpt(content: str) -> str:
    text = " ".join(content.split())
    if len(text) <= REPORT_EXCERPT_LENGTH:
        return text
    return text[: REPORT_EXCERPT_LENGTH - 1].rstrip() + "…"


def _writer(message: Message, owner_id: UUID | None) -> UUID | None:
    """The member who wrote a person's turn; none for an agent's answer or a chat account's."""
    if message.role != "user":
        return None
    if message.author_user_id is not None:
        return message.author_user_id
    # No recorded author and no chat account: the conversation's owner typed it,
    # before authors were kept.
    return owner_id if message.channel_identity_id is None else None


class ContentReportService:
    """Reports and blocks within the caller's organization."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    @staticmethod
    def _require_moderator(ctx: AuthContext) -> None:
        if not PrincipalService.holds(ctx, Perm.MEMBERS_MANAGE):
            raise AuthorizationError(
                message="Only someone who manages members can decide reports.",
                details={"permission": Perm.MEMBERS_MANAGE.value},
            )

    @staticmethod
    def _person(ctx: AuthContext) -> UUID:
        """The signed-in member acting, never an agent or a visitor standing in for one."""
        if ctx.user_id is None or ctx.subject_is_publisher_fallback or ctx.key_internal:
            raise AuthorizationError(
                message="Only a signed-in member can do this.",
                details={"reason": "member_required"},
            )
        return ctx.user_id

    async def _message(
        self, ctx: AuthContext, user_id: UUID, conversation_id: UUID, message_id: UUID
    ) -> tuple[Message, UUID | None]:
        """The message, and who owns its conversation, when the caller may read it."""
        conversation = await ConversationService(self.db).get_conversation(
            conversation_id,
            organization_id=ctx.organization_id,
            user_id=user_id,
            include_favourite=False,
            ctx=ctx,
        )
        message = await conversation_repo.get_message_by_id(self.db, message_id)
        if message is None or message.conversation_id != conversation_id:
            raise NotFoundError(
                message="Message not found in this conversation",
                details={"message_id": str(message_id), "conversation_id": str(conversation_id)},
            )
        return message, conversation.user_id

    async def report_message(
        self,
        ctx: AuthContext,
        conversation_id: UUID,
        message_id: UUID,
        data: ContentReportCreate,
    ) -> ContentReportFiled:
        """File a report of a message the caller can read, and block its author if asked.

        An agent's answer is reported whole: the excerpt is drawn from every
        segment its run wrote, which the console shows as one answer.

        Raises:
            NotFoundError: The conversation is not the caller's to read, or the message
                is not in it.
            BadRequestError: The message is the caller's own, is not a person's or an
                agent's turn, or a block was asked for a message with no member behind it.
            RateLimitError: The caller filed too many reports in the last hour.
        """
        user_id = self._person(ctx)
        message, owner_id = await self._message(ctx, user_id, conversation_id, message_id)
        if message.role not in ("user", "assistant"):
            raise BadRequestError(
                message="Only a person's or an agent's message can be reported.",
                details={"message_role": message.role},
            )
        writer = _writer(message, owner_id)
        if writer == user_id:
            raise BadRequestError(
                message="You cannot report your own message.",
                details={"message_id": str(message_id)},
            )
        if data.block_author and writer is None:
            raise BadRequestError(
                message="Only a member's message can block its author.",
                details={"message_id": str(message_id)},
            )
        await self._admit(ctx, user_id)

        report = await content_report_repo.create_report(
            self.db,
            organization_id=ctx.organization_id,
            reporter_user_id=user_id,
            message_id=message.id,
            conversation_id=conversation_id,
            reported_user_id=writer,
            agent_id=message.agent_id if message.role == "assistant" else None,
            message_role=message.role,
            excerpt=_excerpt(
                " ".join(
                    row.content for row in await conversation_repo.answer_segments(self.db, message)
                )
            ),
            reason=data.reason,
            note=data.note.strip() or None if data.note else None,
            blocked_author=data.block_author,
        )
        if data.block_author and writer is not None:
            await content_report_repo.block(
                self.db,
                organization_id=ctx.organization_id,
                blocker_user_id=user_id,
                blocked_user_id=writer,
            )
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="content.reported",
            target_type="message",
            target_id=str(message.id),
            details={
                "report_id": str(report.id),
                "reason": report.reason,
                "conversation_id": str(conversation_id),
                "blocked_author": report.blocked_author,
            },
        )
        await self._notify(ctx, user_id, report)
        return ContentReportFiled(id=report.id, blocked_author=report.blocked_author)

    async def _admit(self, ctx: AuthContext, user_id: UUID) -> None:
        """One report against the member's hourly allowance: each one interrupts moderators."""
        decision = await rate_limit.consume_with_local_floor(
            surface="content_report",
            caller=f"org:{ctx.organization_id}:user:{user_id}",
            limit=rate_limit.artifact_share_request_limit(),
        )
        if not decision.allowed:
            raise RateLimitError(
                message="Too many reports in the last hour. Wait and try again.",
                details={"retry_after_seconds": decision.retry_after_seconds},
            )

    async def _notify(self, ctx: AuthContext, user_id: UUID, report: ContentReport) -> None:
        recipients = [
            recipient
            for recipient in await member_repo.list_member_ids_by_role(
                self.db, organization_id=ctx.organization_id, roles=list(MEMBERS_MANAGE_ROLES)
            )
            # The member a report is about is not told of it.
            if recipient not in (report.reported_user_id, user_id)
        ]
        reporter = await user_repo.get_by_id(self.db, user_id)
        assert reporter is not None  # the caller is signed in
        await NotificationService(self.db).content_reported(
            organization_id=ctx.organization_id,
            report_id=report.id,
            reason=report.reason,
            agent_answer=report.message_role == "assistant",
            blocked_author=report.blocked_author,
            reporter_name=reporter.full_name or reporter.email,
            recipients=recipients,
        )

    async def list_reports(
        self, ctx: AuthContext, status: ReportStatus, skip: int, limit: int
    ) -> tuple[list[ContentReportRead], int]:
        self._require_moderator(ctx)
        reports, total = await content_report_repo.list_reports(
            self.db, organization_id=ctx.organization_id, status=status, skip=skip, limit=limit
        )
        return await self._reads(reports), total

    async def _reads(self, reports: list[ContentReport]) -> list[ContentReportRead]:
        people = await content_report_repo.users(
            self.db,
            {r.reporter_user_id for r in reports}
            | {r.reported_user_id for r in reports if r.reported_user_id is not None},
        )
        agents = await content_report_repo.agents(
            self.db, {r.agent_id for r in reports if r.agent_id is not None}
        )
        reads = []
        for r in reports:
            reported = people.get(r.reported_user_id) if r.reported_user_id is not None else None
            agent = agents.get(r.agent_id) if r.agent_id is not None else None
            reads.append(
                ContentReportRead.model_validate(
                    {
                        **{field: getattr(r, field) for field in _OWN_FIELDS},
                        "reporter": ChatPerson.of(people[r.reporter_user_id]),
                        "reported_user": ChatPerson.of(reported) if reported else None,
                        "agent": _face(agent) if agent else None,
                    }
                )
            )
        return reads

    async def _open(self, ctx: AuthContext, report_id: UUID) -> tuple[ContentReport, UUID]:
        self._require_moderator(ctx)
        user_id = self._person(ctx)
        report = await content_report_repo.lock_report(
            self.db, report_id, organization_id=ctx.organization_id
        )
        if report is None:
            raise NotFoundError(message="Report not found", details={"report_id": str(report_id)})
        if report.status != ReportStatus.OPEN:
            raise ConflictError(
                message="This report has already been decided.",
                details={"report_id": str(report_id), "status": report.status},
            )
        return report, user_id

    async def dismiss(self, ctx: AuthContext, report_id: UUID) -> ContentReportRead:
        """Close the report and leave the message as it is."""
        report, user_id = await self._open(ctx, report_id)
        report = await content_report_repo.settle(
            self.db, report, status=ReportStatus.DISMISSED, resolved_by_user_id=user_id
        )
        await NotificationService(self.db).requests_settled(ctx.organization_id)
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="content.report_dismissed",
            target_type="content_report",
            target_id=str(report.id),
        )
        return (await self._reads([report]))[0]

    async def remove_content(self, ctx: AuthContext, report_id: UUID) -> ContentReportRead:
        """Delete the reported message for everyone, and close every open report of it.

        An agent's answer goes whole, every segment of its run, as it was reported.

        Raises:
            ConflictError: The run that is writing the message has not ended yet.
        """
        report, user_id = await self._open(ctx, report_id)
        message_id = report.message_id
        message = (
            None
            if message_id is None
            else await conversation_repo.get_message_by_id(self.db, message_id)
        )
        if message is not None:
            await self._refuse_live_run(ctx, message)
            for segment in await conversation_repo.answer_segments(self.db, message):
                await content_report_repo.settle_open_for_message(
                    self.db,
                    organization_id=ctx.organization_id,
                    message_id=segment.id,
                    status=ReportStatus.CONTENT_REMOVED,
                    resolved_by_user_id=user_id,
                )
                await conversation_repo.remove_message_from_history(self.db, segment)
        await self.db.refresh(report)
        if report.status == ReportStatus.OPEN:
            # The message was already gone: removing it is what happened to it.
            report = await content_report_repo.settle(
                self.db,
                report,
                status=ReportStatus.CONTENT_REMOVED,
                resolved_by_user_id=user_id,
            )
        await NotificationService(self.db).requests_settled(ctx.organization_id)
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="content.removed",
            target_type="content_report",
            target_id=str(report.id),
            details={
                "message_id": str(message_id) if message_id else None,
                "conversation_id": str(report.conversation_id) if report.conversation_id else None,
            },
        )
        return (await self._reads([report]))[0]

    async def _refuse_live_run(self, ctx: AuthContext, message: Message) -> None:
        if message.run_id is None:
            return
        run = await agent_run_repo.get_run(
            self.db, message.run_id, organization_id=ctx.organization_id
        )
        if run is not None and run.status in _LIVE_RUN:
            raise ConflictError(
                message="The run writing this message has not ended. Stop it, then remove it.",
                details={"run_id": str(run.id), "run_status": run.status},
            )

    async def list_blocks(self, ctx: AuthContext) -> list[MemberBlockRead]:
        blocks = await content_report_repo.list_blocks(
            self.db, organization_id=ctx.organization_id, blocker_user_id=self._person(ctx)
        )
        people = await content_report_repo.users(
            self.db, {block.blocked_user_id for block in blocks}
        )
        return [
            MemberBlockRead(
                **ChatPerson.of(people[block.blocked_user_id]).model_dump(),
                email=people[block.blocked_user_id].email,
                blocked_at=block.created_at,
            )
            for block in blocks
        ]

    async def unblock(self, ctx: AuthContext, user_id: UUID) -> None:
        lifted = await content_report_repo.unblock(
            self.db,
            organization_id=ctx.organization_id,
            blocker_user_id=self._person(ctx),
            blocked_user_id=user_id,
        )
        if not lifted:
            raise NotFoundError(
                message="You have not blocked this member.", details={"user_id": str(user_id)}
            )

    async def ai_processing(self, ctx: AuthContext) -> AiProcessingRead:
        """The providers the organization's models run on, and whether this person agreed."""
        user = await user_repo.get_by_id(self.db, self._person(ctx))
        assert user is not None  # the caller is signed in
        models: dict[str, list[str]] = {}
        for profile in await credential_repo.list_profiles(
            self.db, organization_id=ctx.organization_id
        ):
            spec = PROVIDERS.get(profile.provider)
            name = spec.name if spec is not None else profile.provider
            if profile.model not in models.setdefault(name, []):
                models[name].append(profile.model)
        return AiProcessingRead(
            consented_at=user.ai_processing_consented_at,
            providers=[
                AiProvider(name=name, models=sorted(m)) for name, m in sorted(models.items())
            ],
        )

    async def consent_to_ai_processing(self, ctx: AuthContext) -> AiProcessingRead:
        """Record that this person agreed; only they can, in a session, never through a key."""
        if ctx.api_key_id is not None:
            raise AuthorizationError(
                message="Only the person, signed in, can agree to this.",
                details={"reason": "session_required"},
            )
        user = await user_repo.get_by_id(self.db, self._person(ctx))
        assert user is not None  # the caller is signed in
        if user.ai_processing_consented_at is None:
            await user_repo.update(
                self.db,
                db_user=user,
                update_data={"ai_processing_consented_at": datetime.now(UTC)},
            )
        return await self.ai_processing(ctx)


_OWN_FIELDS = ContentReportRead.model_fields.keys() - {"reporter", "reported_user", "agent"}


def _face(agent: Agent) -> ConversationAgent:
    return ConversationAgent(
        id=agent.id,
        slug=agent.slug,
        name=agent.name,
        has_avatar=agent.has_avatar,
        avatar_color=agent.avatar_color,
    )
