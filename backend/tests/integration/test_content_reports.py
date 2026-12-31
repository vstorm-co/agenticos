"""Reporting messages, blocking members and consent to AI processing, on real rows.

A member reports what they can read; the people who manage members are told and
dismiss the report or remove the message. A report can block the author, which the
same people hear about. The phone app asks once, before the first message, whether a
person agrees that their messages go to the organization's AI providers.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.spec import AgentSpec
from app.core.config import settings
from app.core.exceptions import (
    AuthorizationError,
    BadRequestError,
    ConflictError,
    NotFoundError,
    RateLimitError,
)
from app.core.permissions import OrgRoleName
from app.db.models.agent_run import AgentRun, RunSurface
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.channel_identity import ChannelIdentity
from app.db.models.content_report import ContentReport, MemberBlock, ReportStatus
from app.db.models.conversation import Conversation, Message
from app.db.models.conversation_share import ConversationShare
from app.db.models.credential import ModelProfile
from app.db.models.notification import Notification
from app.db.models.user import User
from app.schemas.content_report import ContentReportCreate
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.content_reports import ContentReportService
from tests.integration.test_platform_flows import (
    Tenant,
    _join,
    _keyed_model_profile,
    _published_agent,
    _tenant,
)

pytestmark = pytest.mark.anyio


@dataclass
class World:
    """An organization: its owner, an admin, two members, and a chat shared between them."""

    db: AsyncSession
    tenant: Tenant
    admin: Principal
    writer: Principal
    reader: Principal
    conversation: Conversation

    @property
    def service(self) -> ContentReportService:
        return ContentReportService(self.db)

    @property
    def org_id(self) -> uuid.UUID:
        return self.tenant.organization.id

    async def turn(self, role: str, content: str, **columns: object) -> Message:
        message = Message(
            conversation_id=self.conversation.id, role=role, content=content, **columns
        )
        self.db.add(message)
        await self.db.flush()
        await self.db.refresh(message)
        return message

    async def report(
        self, message: Message, who: Principal | None = None, **fields: object
    ) -> ContentReport:
        filed = await self.service.report_message(
            who or self.reader,
            self.conversation.id,
            message.id,
            ContentReportCreate.model_validate({"reason": "offensive", **fields}),
        )
        report = await self.db.get(ContentReport, filed.id)
        assert report is not None
        return report

    async def told(self) -> list[Notification]:
        rows = await self.db.execute(
            select(Notification).where(
                Notification.event_type == "content_reported",
                Notification.organization_id == self.org_id,
            )
        )
        return list(rows.scalars())

    async def audits(self, action: str) -> list[AppAdminAuditLog]:
        rows = await self.db.execute(
            select(AppAdminAuditLog).where(
                AppAdminAuditLog.organization_id == self.org_id, AppAdminAuditLog.action == action
            )
        )
        return list(rows.scalars())


async def _world(db: AsyncSession) -> World:
    tenant = await _tenant(db, name="Acme")
    writer = await _join(db, tenant, OrgRoleName.MEMBER)
    reader = await _join(db, tenant, OrgRoleName.MEMBER)
    conversation = Conversation(
        id=uuid.uuid4(), user_id=writer.user_id, organization_id=tenant.organization.id
    )
    db.add(conversation)
    await db.flush()
    db.add(
        ConversationShare(
            conversation_id=conversation.id,
            shared_by=writer.user_id,
            shared_with=reader.user_id,
            permission="edit",
        )
    )
    await db.flush()
    return World(
        db=db,
        tenant=tenant,
        admin=await _join(db, tenant, OrgRoleName.ADMIN),
        writer=writer,
        reader=reader,
        conversation=conversation,
    )


class TestReporting:
    async def test_an_agents_answer_is_reported_and_the_moderators_are_told(
        self, db: AsyncSession
    ) -> None:
        world = await _world(db)
        answer = await world.turn("assistant", "  A very   rude answer.  ")

        report = await world.report(answer, note="  Not okay.  ")

        assert (report.reason, report.status, report.message_role) == (
            "offensive",
            "open",
            "assistant",
        )
        assert report.excerpt == "A very rude answer."
        assert report.note == "Not okay."
        assert report.reported_user_id is None and report.blocked_author is False
        assert report.conversation_id == world.conversation.id
        told = await world.told()
        assert {n.recipient_user_id for n in told} == {world.admin.user_id, world.tenant.user.id}
        assert told[0].summary.endswith("reported an agent's answer as offensive.")
        assert "rude" not in told[0].summary
        assert told[0].context_url is not None and "tab=reports" in told[0].context_url
        [audit] = await world.audits("content.reported")
        assert audit.target_id == str(answer.id)

    async def test_a_teammates_message_is_reported_and_its_author_blocked(
        self, db: AsyncSession
    ) -> None:
        world = await _world(db)
        message = await world.turn("user", "Rude words", author_user_id=world.writer.user_id)

        report = await world.report(message, block_author=True, reason="harassment", note="  ")

        assert report.reported_user_id == world.writer.user_id
        assert report.blocked_author is True and report.note is None
        blocks = await world.service.list_blocks(world.reader)
        [block] = blocks
        assert (block.user_id, block.has_avatar) == (world.writer.user_id, False)
        # A writer who never set a name is named by their address.
        assert block.name == block.email
        [notice] = [n for n in await world.told() if n.recipient_user_id == world.admin.user_id]
        assert notice.summary.endswith("and blocked its author.")

        # Blocking again changes nothing.
        await world.report(message, block_author=True)
        assert len(await world.service.list_blocks(world.reader)) == 1

    async def test_the_member_reported_is_not_told_even_when_they_manage_members(
        self, db: AsyncSession
    ) -> None:
        world = await _world(db)
        message = await world.turn("user", "Rude", author_user_id=world.admin.user_id)

        await world.report(message)

        assert {n.recipient_user_id for n in await world.told()} == {world.tenant.user.id}

    async def test_a_long_message_is_kept_as_an_excerpt(self, db: AsyncSession) -> None:
        world = await _world(db)
        answer = await world.turn("assistant", "word " * 400)

        report = await world.report(answer)

        assert len(report.excerpt) == 500 and report.excerpt.endswith("…")

    async def test_a_turn_with_no_author_is_the_owners(self, db: AsyncSession) -> None:
        world = await _world(db)
        legacy = await world.turn("user", "Old words")

        report = await world.report(legacy, block_author=True)

        assert report.reported_user_id == world.writer.user_id
        with pytest.raises(BadRequestError, match="your own"):
            await world.report(legacy, who=world.writer)

    async def test_a_chat_accounts_turn_can_be_reported_but_blocks_nobody(
        self, db: AsyncSession
    ) -> None:
        world = await _world(db)
        identity = ChannelIdentity(
            id=uuid.uuid4(), platform="telegram", platform_user_id=uuid.uuid4().hex
        )
        db.add(identity)
        await db.flush()
        message = await world.turn("user", "Spam", channel_identity_id=identity.id)

        report = await world.report(message, reason="spam")

        assert report.reported_user_id is None
        with pytest.raises(BadRequestError, match="member's message"):
            await world.report(message, block_author=True)

    async def test_an_agents_answer_blocks_nobody(self, db: AsyncSession) -> None:
        world = await _world(db)
        answer = await world.turn("assistant", "Hi")

        with pytest.raises(BadRequestError, match="member's message"):
            await world.report(answer, block_author=True)
        assert await world.told() == []

    async def test_a_routines_answer_is_reported_by_whoever_may_read_its_log(
        self, db: AsyncSession
    ) -> None:
        world = await _world(db)
        await _keyed_model_profile(db, world.tenant)
        agent = await _published_agent(db, world.tenant, spec=AgentSpec(name="Monitor"))
        log = Conversation(
            id=uuid.uuid4(),
            user_id=world.tenant.user.id,
            organization_id=world.org_id,
            origin="routine",
        )
        db.add(log)
        await db.flush()
        db.add(
            AgentTrigger(
                organization_id=world.org_id,
                agent_id=agent.id,
                created_by_user_id=world.tenant.user.id,
                prompt="Check",
                interval_seconds=300,
                next_fire_at=datetime.now(UTC),
                conversation_id=log.id,
            )
        )
        answer = Message(conversation_id=log.id, role="assistant", content="Hi", agent_id=agent.id)
        db.add(answer)
        await db.flush()

        filed = await world.service.report_message(
            world.admin, log.id, answer.id, ContentReportCreate(reason="spam")
        )

        report = await db.get(ContentReport, filed.id)
        assert report is not None and report.message_id == answer.id

    async def test_ones_own_message_cannot_be_reported(self, db: AsyncSession) -> None:
        world = await _world(db)
        mine = await world.turn("user", "Mine", author_user_id=world.reader.user_id)

        with pytest.raises(BadRequestError, match="your own"):
            await world.report(mine)

    async def test_a_system_turn_cannot_be_reported(self, db: AsyncSession) -> None:
        world = await _world(db)
        system = await world.turn("system", "Context")

        with pytest.raises(BadRequestError, match="person's or an agent's"):
            await world.report(system)

    @pytest.mark.security
    async def test_a_chat_the_caller_cannot_read_is_not_found(self, db: AsyncSession) -> None:
        world = await _world(db)
        answer = await world.turn("assistant", "Hi")
        stranger = await _join(db, world.tenant, OrgRoleName.MEMBER)

        with pytest.raises(NotFoundError):
            await world.report(answer, who=stranger)

    @pytest.mark.security
    async def test_a_message_from_another_chat_is_not_found(self, db: AsyncSession) -> None:
        world = await _world(db)
        elsewhere = Conversation(
            id=uuid.uuid4(), user_id=world.reader.user_id, organization_id=world.org_id
        )
        db.add(elsewhere)
        await db.flush()
        foreign = Message(conversation_id=elsewhere.id, role="assistant", content="Hi")
        db.add(foreign)
        await db.flush()

        with pytest.raises(NotFoundError, match="not found in this conversation"):
            await world.report(foreign)

    @pytest.mark.security
    @pytest.mark.parametrize(
        "standing",
        [
            {"user_id": None},
            {"subject_is_publisher_fallback": True},
            {"key_internal": True},
        ],
    )
    async def test_only_a_signed_in_member_reports(
        self, db: AsyncSession, standing: dict[str, object]
    ) -> None:
        world = await _world(db)
        answer = await world.turn("assistant", "Hi")
        who = Principal(
            **{
                "user_id": world.reader.user_id,
                "organization_id": world.org_id,
                "active_member_role": "member",
                "account_is_app_admin": False,
                "execution": Execution.REQUEST,
                "credential": Credential.SESSION,
                "impersonator_id": None,
                "key_scopes": None,
                "deployment_admin_granted": False,
                **standing,
            }
        )

        with pytest.raises(AuthorizationError):
            await world.report(answer, who=who)

    @pytest.mark.security
    async def test_past_the_hourly_allowance_a_report_is_refused(
        self, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(settings, "RATE_LIMIT_ARTIFACT_SHARE_REQUESTS_PER_HOUR", 1)
        world = await _world(db)
        answer = await world.turn("assistant", "Hi")
        await world.report(answer)

        with pytest.raises(RateLimitError):
            await world.report(answer)
        assert len(await world.told()) == 2  # the first report's two notices, nothing more


class TestDeciding:
    @pytest.mark.security
    async def test_a_member_cannot_list_or_decide_reports(self, db: AsyncSession) -> None:
        world = await _world(db)
        report = await world.report(await world.turn("assistant", "Hi"))

        with pytest.raises(AuthorizationError):
            await world.service.list_reports(world.reader, ReportStatus.OPEN, 0, 10)
        with pytest.raises(AuthorizationError):
            await world.service.dismiss(world.reader, report.id)
        with pytest.raises(AuthorizationError):
            await world.service.remove_content(world.reader, report.id)

    async def test_a_moderator_lists_open_reports_with_names(self, db: AsyncSession) -> None:
        world = await _world(db)
        user = await db.get(User, world.writer.user_id)
        assert user is not None
        user.full_name = "Wanda Writer"
        await db.flush()
        await world.report(await world.turn("assistant", "Hi"))
        await world.report(await world.turn("user", "Rude", author_user_id=world.writer.user_id))

        items, total = await world.service.list_reports(world.admin, ReportStatus.OPEN, 0, 10)

        assert total == 2
        by_role = {item.message_role: item for item in items}
        member, agent = by_role["user"], by_role["assistant"]
        assert member.reported_user is not None
        assert (member.reported_user.user_id, member.reported_user.name) == (
            world.writer.user_id,
            "Wanda Writer",
        )
        assert agent.reported_user is None and agent.message_role == "assistant"
        assert member.reporter.user_id == world.reader.user_id

    async def test_an_agents_answer_is_listed_with_its_agents_name(self, db: AsyncSession) -> None:
        world = await _world(db)
        await _keyed_model_profile(db, world.tenant)
        agent = await _published_agent(db, world.tenant, spec=AgentSpec(name="Support"))
        await world.report(await world.turn("assistant", "Hi", agent_id=agent.id))

        [item], _ = await world.service.list_reports(world.admin, ReportStatus.OPEN, 0, 10)

        assert item.agent is not None
        assert (item.agent.id, item.agent.slug, item.agent.name) == (
            agent.id,
            agent.slug,
            agent.name,
        )

    async def test_dismissing_leaves_the_message_and_is_decided_once(
        self, db: AsyncSession
    ) -> None:
        world = await _world(db)
        answer = await world.turn("assistant", "Hi")
        report = await world.report(answer)

        read = await world.service.dismiss(world.admin, report.id)

        assert read.status == "dismissed" and read.resolved_by_user_id == world.admin.user_id
        assert await db.get(Message, answer.id) is not None
        assert len(await world.audits("content.report_dismissed")) == 1
        with pytest.raises(ConflictError):
            await world.service.dismiss(world.admin, report.id)
        listed, total = await world.service.list_reports(world.admin, ReportStatus.DISMISSED, 0, 10)
        assert total == 1 and listed[0].id == report.id

    async def test_removing_deletes_the_message_and_settles_every_report_of_it(
        self, db: AsyncSession
    ) -> None:
        world = await _world(db)
        message = await world.turn("user", "Rude", author_user_id=world.writer.user_id)
        first = await world.report(message)
        second = await world.report(message, reason="harassment")

        read = await world.service.remove_content(world.admin, first.id)

        assert read.status == "content_removed" and read.message_id is None
        assert read.excerpt == "Rude"
        assert await db.get(Message, message.id) is None
        await db.refresh(second)
        assert second.status == "content_removed" and second.message_id is None
        [audit] = await world.audits("content.removed")
        assert audit.details is not None and audit.details["message_id"] == str(message.id)

    async def test_removing_drops_the_model_history_that_still_holds_the_message(
        self, db: AsyncSession
    ) -> None:
        world = await _world(db)
        answer = await world.turn("assistant", "Rude")
        world.conversation.summary_messages = {"messages": []}
        world.conversation.summary_ordinal = answer.ordinal
        await db.flush()
        revision = world.conversation.guardrail_revision
        report = await world.report(answer)

        await world.service.remove_content(world.admin, report.id)

        await db.refresh(
            world.conversation, ["summary_messages", "summary_ordinal", "guardrail_revision"]
        )
        assert world.conversation.summary_messages is None
        assert world.conversation.summary_ordinal is None
        assert world.conversation.guardrail_revision == revision + 1

    async def test_an_answer_written_in_segments_is_reported_and_removed_whole(
        self, db: AsyncSession
    ) -> None:
        world = await _world(db)
        await _keyed_model_profile(db, world.tenant)
        agent = await _published_agent(db, world.tenant, spec=AgentSpec(name="Support"))
        run = AgentRun(
            organization_id=world.org_id,
            agent_id=agent.id,
            agent_version_id=agent.current_version_id,
            status="completed",
            surface=RunSurface.WEB.value,
            started_at=datetime.now(UTC),
        )
        db.add(run)
        await db.flush()
        first = await world.turn("assistant", "Rude", run_id=run.id, agent_id=agent.id)
        last = await world.turn("assistant", "Done.", run_id=run.id, agent_id=agent.id)
        report = await world.report(last)
        assert report.excerpt == "Rude Done."

        await world.service.remove_content(world.admin, report.id)

        assert await db.get(Message, first.id) is None
        assert await db.get(Message, last.id) is None

    async def test_removing_a_message_already_gone_settles_the_report(
        self, db: AsyncSession
    ) -> None:
        world = await _world(db)
        answer = await world.turn("assistant", "Hi")
        report = await world.report(answer)
        await db.delete(answer)
        await db.flush()
        await db.refresh(report)

        read = await world.service.remove_content(world.admin, report.id)

        assert read.status == "content_removed"
        [audit] = await world.audits("content.removed")
        assert audit.details == {"message_id": None, "conversation_id": str(world.conversation.id)}

    async def test_removing_after_the_chat_is_deleted_names_no_conversation(
        self, db: AsyncSession
    ) -> None:
        world = await _world(db)
        report = await world.report(await world.turn("assistant", "Hi"))
        await db.delete(world.conversation)
        await db.flush()
        await db.refresh(report)

        await world.service.remove_content(world.admin, report.id)

        [audit] = await world.audits("content.removed")
        assert audit.details == {"message_id": None, "conversation_id": None}

    @pytest.mark.parametrize("status", ["running", "awaiting_approval", "awaiting_answer"])
    async def test_a_message_a_run_is_still_writing_is_not_removed(
        self, db: AsyncSession, status: str
    ) -> None:
        world = await _world(db)
        writing = cast(Message, SimpleNamespace(run_id=uuid.uuid4()))
        run = SimpleNamespace(id=writing.run_id, status=status)

        with (
            patch(
                "app.services.content_reports.agent_run_repo.get_run",
                AsyncMock(return_value=run),
            ),
            pytest.raises(ConflictError, match="has not ended"),
        ):
            await world.service._refuse_live_run(world.admin, writing)

    @pytest.mark.parametrize("run", [None, SimpleNamespace(id=uuid.uuid4(), status="completed")])
    async def test_a_run_that_ended_or_is_gone_does_not_hold_the_message(
        self, db: AsyncSession, run: object
    ) -> None:
        world = await _world(db)
        written = cast(Message, SimpleNamespace(run_id=uuid.uuid4()))

        with patch(
            "app.services.content_reports.agent_run_repo.get_run", AsyncMock(return_value=run)
        ):
            await world.service._refuse_live_run(world.admin, written)

    @pytest.mark.security
    async def test_another_organizations_report_is_not_found(self, db: AsyncSession) -> None:
        world = await _world(db)
        report = await world.report(await world.turn("assistant", "Hi"))
        other = await _tenant(db, name="Globex")

        with pytest.raises(NotFoundError):
            await world.service.dismiss(other.ctx, report.id)
        assert await world.service.list_reports(other.ctx, ReportStatus.OPEN, 0, 10) == ([], 0)


class TestBlocks:
    async def test_unblocking_shows_the_member_again(self, db: AsyncSession) -> None:
        world = await _world(db)
        message = await world.turn("user", "Rude", author_user_id=world.writer.user_id)
        await world.report(message, block_author=True)

        await world.service.unblock(world.reader, world.writer.user_id)

        assert await world.service.list_blocks(world.reader) == []
        with pytest.raises(NotFoundError):
            await world.service.unblock(world.reader, world.writer.user_id)

    @pytest.mark.security
    async def test_a_block_belongs_to_one_organization_and_one_person(
        self, db: AsyncSession
    ) -> None:
        world = await _world(db)
        message = await world.turn("user", "Rude", author_user_id=world.writer.user_id)
        await world.report(message, block_author=True)
        other = await _tenant(db, name="Globex")
        elsewhere = Principal(
            user_id=world.reader.user_id,
            organization_id=other.organization.id,
            active_member_role="member",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )

        assert await world.service.list_blocks(elsewhere) == []
        assert await world.service.list_blocks(world.admin) == []
        with pytest.raises(NotFoundError):
            await world.service.unblock(elsewhere, world.writer.user_id)

    async def test_deleting_an_account_removes_its_blocks(self, db: AsyncSession) -> None:
        world = await _world(db)
        message = await world.turn("user", "Rude", author_user_id=world.writer.user_id)
        await world.report(message, block_author=True)

        # The message first: in one of the orders Postgres may clear a deleted account's chat,
        # it checks this transaction's report against a message that is already gone.
        await db.delete(message)
        await db.flush()
        await db.delete(await db.get(User, world.writer.user_id))
        await db.flush()

        assert (await db.execute(select(MemberBlock))).scalars().all() == []


class TestAiProcessing:
    async def test_it_names_the_providers_and_models_once_each(self, db: AsyncSession) -> None:
        world = await _world(db)
        for provider, model in [
            ("openrouter", "anthropic/claude-sonnet-4.5"),
            ("openrouter", "anthropic/claude-sonnet-4.5"),
            ("openrouter", "anthropic/claude-haiku-4.5"),
            ("someday", "x-1"),
        ]:
            db.add(
                ModelProfile(
                    id=uuid.uuid4(),
                    organization_id=world.org_id,
                    label=f"{provider} {uuid.uuid4().hex[:4]}",
                    provider=provider,
                    model=model,
                )
            )
        await db.flush()

        read = await world.service.ai_processing(world.reader)

        assert read.consented_at is None
        assert [(p.name, p.models) for p in read.providers] == [
            ("OpenRouter", ["anthropic/claude-haiku-4.5", "anthropic/claude-sonnet-4.5"]),
            ("someday", ["x-1"]),
        ]

    async def test_agreeing_keeps_the_first_date(self, db: AsyncSession) -> None:
        world = await _world(db)

        first = await world.service.consent_to_ai_processing(world.reader)
        again = await world.service.consent_to_ai_processing(world.reader)

        assert first.consented_at is not None and again.consented_at == first.consented_at

    @pytest.mark.security
    async def test_a_key_cannot_agree_for_the_person(self, db: AsyncSession) -> None:
        world = await _world(db)
        keyed = Principal(
            user_id=world.reader.user_id,
            organization_id=world.org_id,
            active_member_role="member",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            api_key_id=uuid.uuid4(),
            credential=Credential.API_KEY,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )

        with pytest.raises(AuthorizationError):
            await world.service.consent_to_ai_processing(keyed)
        assert (await world.service.ai_processing(world.reader)).consented_at is None
