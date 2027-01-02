"""An agent's run waiting on an approval in a room, against real rows (#3902, stage 5).

Everybody in the room reads the agent's answer, so everybody reads what it is
waiting on and who may answer it. Who may answer is today's rule and no wider:
a platform call that always asks is approved by the person who asked the agent
alone, and any other call by an approver who is still in the room.
"""

import uuid
from collections.abc import Coroutine
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock

import pytest
from pydantic_ai.messages import ModelMessagesTypeAdapter, ModelRequest, ModelResponse, ToolCallPart
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AuthorizationError, NotFoundError
from app.core.permissions import OrgRoleName
from app.db.models.agent import Agent
from app.db.models.agent_run import AgentRun, ApprovalStatus, RunStatus, RunSurface, ToolApproval
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.conversation import Conversation, Message
from app.db.models.conversation_member import ConversationMember
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.task_board import TaskLink
from app.db.models.user import User
from app.repositories import conversation_repo
from app.repositories import task as task_repo
from app.repositories.agent_run import ApprovalFilters
from app.schemas.conversation import HistoryProvenance
from app.schemas.room import RoomCreate, RoomMessagePost
from app.schemas.room_activity import RoomTaskCreate
from app.services import approvals as approvals_module
from app.services.agent_runner import AgentRunnerService, PausedRunState
from app.services.approvals import ApprovalService
from app.services.authz.types import Credential, Execution, Principal
from app.services.parked_runs import ParkedRunService
from app.services.room import RoomService, room_input_hidden
from app.services.room_tasks import RoomTaskService
from app.services.run_export import RunExportService
from app.services.transcript import TranscriptService

pytestmark = [pytest.mark.anyio, pytest.mark.security]

_NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)


class _Org:
    def __init__(self, organization: Organization) -> None:
        self.organization = organization
        self.people: dict[str, Principal] = {}

    async def person(self, db: AsyncSession, name: str, role: OrgRoleName) -> Principal:
        user = User(
            email=f"{uuid.uuid4().hex}@example.com",
            full_name=name,
            hashed_password="x",
            is_active=True,
        )
        db.add(user)
        await db.flush()
        db.add(
            OrganizationMember(
                organization_id=self.organization.id, user_id=user.id, role=role.value
            )
        )
        await db.flush()
        ctx = Principal(
            user_id=user.id,
            organization_id=self.organization.id,
            active_member_role=role.value,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        self.people[name] = ctx
        return ctx


async def _org(db: AsyncSession) -> _Org:
    founder = User(email=f"{uuid.uuid4().hex}@example.com", hashed_password="x", is_active=True)
    db.add(founder)
    await db.flush()
    organization = Organization(
        name="Acme", slug=f"acme-{uuid.uuid4().hex[:8]}", created_by_user_id=founder.id
    )
    db.add(organization)
    await db.flush()
    return _Org(organization)


async def _parked_in(
    db: AsyncSession,
    org: _Org,
    asker: Principal,
    room_id: uuid.UUID,
    *,
    tool_id: str,
    platform_call: bool,
    always_asks: bool,
) -> AgentRun:
    """`asker`'s run in the room, parked on one call."""
    agent = Agent(
        organization_id=org.organization.id,
        slug=f"scout-{uuid.uuid4().hex[:8]}",
        name="Scout",
        draft_spec={},
    )
    db.add(agent)
    await db.flush()
    approval_id = uuid.uuid4()
    arguments = {"title": "Friday's release"}
    state = PausedRunState(
        messages=ModelMessagesTypeAdapter.dump_python(
            [
                ModelRequest.user_text_prompt("Write it up"),
                ModelResponse(parts=[ToolCallPart(tool_id, arguments, tool_call_id="call-1")]),
            ],
            mode="json",
        ),
        tool_call_ids={str(approval_id): "call-1"},
        history_provenance=HistoryProvenance(
            agent_id=agent.id, configuration_digest="a" * 64, mcp_destination_digest="b" * 64
        ),
    )
    run = AgentRun(
        organization_id=org.organization.id,
        agent_id=agent.id,
        user_id=asker.user_id,
        conversation_id=room_id,
        status=RunStatus.AWAITING_APPROVAL.value,
        surface=RunSurface.WEB.value,
        started_at=_NOW,
        paused_state=state.model_dump(mode="json"),
    )
    db.add(run)
    await db.flush()
    db.add(
        ToolApproval(
            id=approval_id,
            organization_id=org.organization.id,
            run_id=run.id,
            agent_id=agent.id,
            tool_id=tool_id,
            tool_args=arguments,
            status=ApprovalStatus.PENDING.value,
            always_asks=always_asks,
            platform_call=platform_call,
            created_at=_NOW,
        )
    )
    await db.flush()
    return run


async def _room_with(db: AsyncSession, org: _Org, *names: str) -> uuid.UUID:
    owner, *others = names
    room = await RoomService(db).create(
        org.people[owner],
        RoomCreate(
            name=f"Launch {uuid.uuid4().hex[:6]}",
            visibility="private",
            member_ids=[org.people[name].user_id for name in others],
        ),
    )
    return room.id


class TestReadingWhatARoomRunWaitsOn:
    async def test_a_member_who_may_not_decide_reads_the_call_and_who_it_waits_for(
        self, db: AsyncSession
    ) -> None:
        org = await _org(db)
        ada = await org.person(db, "Ada", OrgRoleName.MEMBER)
        grace = await org.person(db, "Grace", OrgRoleName.MEMBER)
        room_id = await _room_with(db, org, "Ada", "Grace")
        run = await _parked_in(
            db,
            org,
            ada,
            room_id,
            tool_id="agenticos_publish_agent",
            platform_call=True,
            always_asks=True,
        )
        service = AgentRunnerService(db)

        [call] = await service.parked_calls(grace, run, for_decision=True)

        assert call.tool_name == "agenticos_publish_agent"
        assert call.tool_call_id == "call-1"
        assert (call.may_decide, call.may_approve) == (False, False)
        assert call.waits_for is not None
        assert (call.waits_for.user_id, call.waits_for.name) == (ada.user_id, "Ada")

        # The person who asked answers it, and still alone may approve it.
        [own] = await service.parked_calls(ada, run, for_decision=True)
        assert (own.may_decide, own.may_approve) == (True, True)

    async def test_an_approver_in_the_room_may_reject_a_call_made_for_somebody_else(
        self, db: AsyncSession
    ) -> None:
        org = await _org(db)
        ada = await org.person(db, "Ada", OrgRoleName.MEMBER)
        linus = await org.person(db, "Linus", OrgRoleName.OPERATOR)
        room_id = await _room_with(db, org, "Ada", "Linus")
        run = await _parked_in(
            db,
            org,
            ada,
            room_id,
            tool_id="agenticos_publish_agent",
            platform_call=True,
            always_asks=True,
        )

        [call] = await AgentRunnerService(db).parked_calls(linus, run, for_decision=True)

        assert (call.may_decide, call.may_approve) == (True, False)

    async def test_a_call_any_approver_may_answer_waits_for_nobody_by_name(
        self, db: AsyncSession
    ) -> None:
        org = await _org(db)
        ada = await org.person(db, "Ada", OrgRoleName.MEMBER)
        grace = await org.person(db, "Grace", OrgRoleName.MEMBER)
        linus = await org.person(db, "Linus", OrgRoleName.OPERATOR)
        room_id = await _room_with(db, org, "Ada", "Grace", "Linus")
        run = await _parked_in(
            db, org, ada, room_id, tool_id="send_email", platform_call=False, always_asks=False
        )
        service = AgentRunnerService(db)

        [seen] = await service.parked_calls(grace, run, for_decision=True)
        assert (seen.may_decide, seen.waits_for) == (False, None)
        # The person who asked holds no `approvals:decide`, so they wait too.
        [asked] = await service.parked_calls(ada, run, for_decision=True)
        assert asked.may_decide is False
        [decided] = await service.parked_calls(linus, run, for_decision=True)
        assert (decided.may_decide, decided.may_approve) == (True, True)

    async def test_approvers_lose_room_arguments_everywhere_when_they_leave(
        self, db: AsyncSession
    ) -> None:
        org = await _org(db)
        ada = await org.person(db, "Ada", OrgRoleName.MEMBER)
        operator = await org.person(db, "Operator", OrgRoleName.OPERATOR)
        room_id = await _room_with(db, org, "Ada", "Operator")
        run = await _parked_in(
            db, org, ada, room_id, tool_id="send_email", platform_call=False, always_asks=False
        )
        approvals = ApprovalService(db)
        filters = ApprovalFilters(
            created_from=_NOW - timedelta(hours=1), created_to=_NOW + timedelta(hours=1)
        )
        [row], total = await approvals.list_approvals(operator, filters=filters)
        assert total == 1 and row.tool_args == {"title": "Friday's release"}
        exporter = RunExportService(db)
        before = await exporter.export_approvals(operator, filters=filters, oldest_first=True)
        assert before.row_count == 1 and "Friday's release" in before.content
        await RoomService(db).leave(operator, room_id)
        assert await approvals.list_approvals(operator, filters=filters) == ([], 0)
        after = await exporter.export_approvals(operator, filters=filters, oldest_first=True)
        assert after.row_count == 0 and "Friday's release" not in after.content
        assert await AgentRunnerService(db).parked_calls(operator, run, for_decision=True) == []
        with pytest.raises(NotFoundError):
            await approvals.decide(operator, row.id, approved=True)

    async def test_stopping_another_members_run_requires_current_room_membership(
        self, db: AsyncSession
    ) -> None:
        org = await _org(db)
        ada = await org.person(db, "Ada", OrgRoleName.MEMBER)
        operator = await org.person(db, "Operator", OrgRoleName.OPERATOR)
        grace = await org.person(db, "Grace", OrgRoleName.OPERATOR)
        room_id = await _room_with(db, org, "Ada", "Operator", "Grace")
        run = await _parked_in(
            db, org, ada, room_id, tool_id="send_email", platform_call=False, always_asks=False
        )
        service = AgentRunnerService(db)
        assert await service.can_stop_parked(operator, run.id)

        await RoomService(db).leave(operator, room_id)
        with pytest.raises(AuthorizationError):
            await service.cancel_parked(operator, run.id)
        assert not await service.can_stop_parked(operator, run.id)
        assert run.status == RunStatus.AWAITING_APPROVAL.value
        assert await service.can_stop_parked(ada, run.id)
        assert await service.can_stop_parked(grace, run.id)
        await service.cancel_parked(grace, run.id)
        assert run.status == RunStatus.CANCELLED.value
        assert await service.cancel_parked(grace, run.id) is None
        with pytest.raises(AuthorizationError):
            await service.cancel_parked(operator, run.id)

    async def test_nobody_outside_the_room_reads_it_without_approvals_decide(
        self, db: AsyncSession
    ) -> None:
        org = await _org(db)
        ada = await org.person(db, "Ada", OrgRoleName.MEMBER)
        outsider = await org.person(db, "Mallory", OrgRoleName.MEMBER)
        room_id = await _room_with(db, org, "Ada")
        run = await _parked_in(
            db, org, ada, room_id, tool_id="send_email", platform_call=False, always_asks=False
        )

        with pytest.raises(AuthorizationError):
            await AgentRunnerService(db).parked_calls(outsider, run, for_decision=True)

    async def test_a_chat_run_is_still_refused_to_a_member_who_may_not_decide(
        self, db: AsyncSession
    ) -> None:
        """Outside a room nothing changes: a chat's run is not read this way."""
        org = await _org(db)
        ada = await org.person(db, "Ada", OrgRoleName.MEMBER)
        grace = await org.person(db, "Grace", OrgRoleName.MEMBER)
        chat = Conversation(organization_id=org.organization.id, user_id=ada.user_id, title="Plans")
        db.add(chat)
        await db.flush()
        no_conversation = await _parked_in(
            db, org, ada, chat.id, tool_id="send_email", platform_call=False, always_asks=False
        )
        in_chat = await _parked_in(
            db, org, ada, chat.id, tool_id="send_email", platform_call=False, always_asks=False
        )
        no_conversation.conversation_id = None
        await db.flush()

        service = AgentRunnerService(db)
        for run in (in_chat, no_conversation):
            with pytest.raises(AuthorizationError):
                await service.parked_calls(grace, run, for_decision=True)


class TestTellingTheRoomWhatWasDecided:
    """A decision reaches everybody with the room open, under the decider's name."""

    @staticmethod
    def _spawned(monkeypatch: pytest.MonkeyPatch) -> list[str]:
        """Run what a decision queues for after its commit by name, ignoring the rest."""
        names: list[str] = []

        def spawn(_db: AsyncSession, coro: Coroutine[Any, Any, Any], *, name: str) -> None:
            names.append(name)
            coro.close()

        monkeypatch.setattr(approvals_module, "spawn_after_commit", spawn)
        return names

    @pytest.mark.parametrize("outcome", ["approved", "rejected", "expired", "sweep"])
    async def test_the_organization_audit_omits_room_arguments_and_decision_notes(
        self, db: AsyncSession, monkeypatch: pytest.MonkeyPatch, outcome: str
    ) -> None:
        org = await _org(db)
        ada = await org.person(db, "Ada", OrgRoleName.OPERATOR)
        room_id = await _room_with(db, org, "Ada")
        run = await _parked_in(
            db, org, ada, room_id, tool_id="send_email", platform_call=False, always_asks=False
        )
        [call] = await AgentRunnerService(db).parked_calls(ada, run, for_decision=True)
        request = await db.get(ToolApproval, call.id)
        assert request is not None
        self._spawned(monkeypatch)
        service = ApprovalService(db)
        note = "A confidential detail in a decision"
        if outcome == "sweep":
            run.was_in_room = True
            run.conversation_id = None
            await db.flush()
            monkeypatch.setattr(
                approvals_module.agent_run_repo,
                "list_stale_approvals",
                AsyncMock(return_value=[request]),
            )
            assert await service.expire_stale() == 1
        elif outcome == "expired":
            run.source_room_ids = [room_id]
            run.conversation_id = None
            await db.flush()
            await service.expire_now(call.id, organization_id=run.organization_id, note=note)
        else:
            await service.decide(ada, call.id, approved=outcome == "approved", note=note)
        entry = (
            await db.scalars(
                select(AppAdminAuditLog).where(
                    AppAdminAuditLog.organization_id == run.organization_id,
                    AppAdminAuditLog.target_id == str(call.id),
                )
            )
        ).one()
        assert entry.action == "approval." + ("expired" if outcome == "sweep" else outcome)
        assert entry.details == {"tool_id": "send_email", "run_id": str(run.id)}
        assert request.tool_args == {"title": "Friday's release"}

    async def test_the_room_hears_who_decided(
        self, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        org = await _org(db)
        ada = await org.person(db, "Ada", OrgRoleName.MEMBER)
        await org.person(db, "Grace", OrgRoleName.MEMBER)
        room_id = await _room_with(db, org, "Ada", "Grace")
        run = await _parked_in(
            db,
            org,
            ada,
            room_id,
            tool_id="agenticos_publish_agent",
            platform_call=True,
            always_asks=True,
        )
        [call] = await AgentRunnerService(db).parked_calls(ada, run, for_decision=True)
        announced = AsyncMock()
        monkeypatch.setattr(approvals_module.chat_room, "approval_decided", announced)
        spawned = self._spawned(monkeypatch)

        await ApprovalService(db).decide(ada, call.id, approved=False)

        assert "room-approval-decided" in spawned
        announced.assert_called_once()
        assert announced.call_args.args == (str(room_id),)
        assert announced.call_args.kwargs == {
            "approval_id": str(call.id),
            "run_id": str(run.id),
            "status": "rejected",
            "decided_by": {
                "user_id": str(ada.user_id),
                "name": "Ada",
                "has_avatar": False,
                "avatar_color": None,
            },
        }

    async def test_a_decider_no_longer_found_is_announced_as_nobody(
        self, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        org = await _org(db)
        ada = await org.person(db, "Ada", OrgRoleName.OPERATOR)
        room_id = await _room_with(db, org, "Ada")
        run = await _parked_in(
            db, org, ada, room_id, tool_id="send_email", platform_call=False, always_asks=False
        )
        [call] = await AgentRunnerService(db).parked_calls(ada, run, for_decision=True)
        announced = AsyncMock()
        monkeypatch.setattr(approvals_module.chat_room, "approval_decided", announced)
        monkeypatch.setattr(approvals_module.user_repo, "get_by_id", AsyncMock(return_value=None))
        self._spawned(monkeypatch)

        await ApprovalService(db).decide(ada, call.id, approved=True)

        assert announced.call_args.kwargs["decided_by"] is None

    async def test_a_chat_hears_nothing(
        self, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        org = await _org(db)
        ada = await org.person(db, "Ada", OrgRoleName.OPERATOR)
        chat = Conversation(organization_id=org.organization.id, user_id=ada.user_id, title="Plans")
        db.add(chat)
        await db.flush()
        run = await _parked_in(
            db, org, ada, chat.id, tool_id="send_email", platform_call=False, always_asks=False
        )
        [call] = await AgentRunnerService(db).parked_calls(ada, run, for_decision=True)
        announced = AsyncMock()
        monkeypatch.setattr(approvals_module.chat_room, "approval_decided", announced)
        spawned = self._spawned(monkeypatch)

        await ApprovalService(db).decide(ada, call.id, approved=True)

        assert "room-approval-decided" not in spawned
        announced.assert_not_called()


class TestTheAnswerAfterADecision:
    async def test_an_answer_asked_in_a_thread_goes_on_in_that_thread(
        self, db: AsyncSession
    ) -> None:
        """The continuation is the same run's next row: where its first half was
        written, under the message the thread hangs off, it goes on there too,
        not in the room's main line."""
        org = await _org(db)
        ada = await org.person(db, "Ada", OrgRoleName.MEMBER)
        room_id = await _room_with(db, org, "Ada")
        run = await _parked_in(
            db, org, ada, room_id, tool_id="send_email", platform_call=False, always_asks=False
        )
        root = await conversation_repo.create_message(
            db,
            conversation_id=room_id,
            role="user",
            content="Launch on Friday?",
            author_user_id=ada.user_id,
        )
        await conversation_repo.create_message(
            db,
            conversation_id=room_id,
            role="assistant",
            content="I'll write it up",
            agent_id=run.agent_id,
            run_id=run.id,
            reply_to_message_id=root.id,
        )

        written = await TranscriptService(db).record(run, prompt=None, answer="Sent.")

        assert written is not None
        continued = await conversation_repo.get_message_by_id(db, written)
        assert continued is not None
        assert continued.reply_to_message_id == root.id

    async def test_an_answer_in_the_main_line_stays_there(self, db: AsyncSession) -> None:
        org = await _org(db)
        ada = await org.person(db, "Ada", OrgRoleName.MEMBER)
        room_id = await _room_with(db, org, "Ada")
        run = await _parked_in(
            db, org, ada, room_id, tool_id="send_email", platform_call=False, always_asks=False
        )
        await conversation_repo.create_message(
            db,
            conversation_id=room_id,
            role="assistant",
            content="I'll write it up",
            agent_id=run.agent_id,
            run_id=run.id,
        )

        written = await TranscriptService(db).record(run, prompt=None, answer="Sent.")

        assert written is not None
        continued = await conversation_repo.get_message_by_id(db, written)
        assert continued is not None
        assert continued.reply_to_message_id is None


async def test_whoever_left_the_room_neither_continues_nor_reads_its_parked_run(
    db: AsyncSession,
) -> None:
    org = await _org(db)
    ada = await org.person(db, "Ada", OrgRoleName.ADMIN)
    await org.person(db, "Grace", OrgRoleName.ADMIN)
    room_id = await _room_with(db, org, "Grace", "Ada")
    run = await _parked_in(
        db, org, ada, room_id, tool_id="send_email", platform_call=False, always_asks=False
    )
    run.was_in_room = True
    await db.execute(delete(ConversationMember).where(ConversationMember.user_id == ada.user_id))
    await db.flush()

    with pytest.raises(NotFoundError):
        await ParkedRunService(
            db, runner=AgentRunnerService(db), approvals=ApprovalService(db)
        ).resume(ada, run.id)
    run.status = RunStatus.AWAITING_ANSWER.value
    await db.flush()
    assert await AgentRunnerService(db).parked_questions(ada, run) == []


async def test_agent_work_made_from_a_room_message_stays_with_the_room(db: AsyncSession) -> None:
    org = await _org(db)
    ada = await org.person(db, "Ada", OrgRoleName.ADMIN)
    outsider = await org.person(db, "Eve", OrgRoleName.OWNER)
    room_id = await _room_with(db, org, "Ada")
    said, _ = await RoomService(db).post_message(
        ada, room_id, RoomMessagePost(content="The price is 40")
    )
    await RoomTaskService(db).create(
        ada, room_id, said.id, RoomTaskCreate(title="Quote it", assignee_user_id=ada.user_id)
    )
    # The task's agent works in an ordinary chat of its owner's, on a one-off trigger.
    chat = Conversation(organization_id=org.organization.id, user_id=ada.user_id, title="Quote it")
    db.add(chat)
    await db.flush()
    run = await _parked_in(
        db, org, ada, chat.id, tool_id="send_email", platform_call=False, always_asks=False
    )
    trigger = AgentTrigger(
        organization_id=org.organization.id,
        agent_id=run.agent_id,
        created_by_user_id=ada.user_id,
        name="Quote it",
        prompt="Quote it: The price is 40",
        interval_seconds=3600,
        next_fire_at=_NOW,
        one_shot=True,
    )
    db.add(trigger)
    await db.flush()
    link = await db.scalar(select(TaskLink).where(TaskLink.room_message_id == said.id))
    assert link is not None
    link.trigger_id = trigger.id
    db.add(Message(conversation_id=chat.id, role="user", content="The price is 40", run_id=run.id))
    await db.flush()

    organization = org.organization.id
    assert await task_repo.room_of_trigger(db, trigger.id, organization) == room_id
    assert await task_repo.room_of_trigger(db, trigger.id, uuid.uuid4()) is None
    run.source_room_ids = [room_id]
    await db.flush()

    for reader, allowed in ((ada, True), (outsider, False)):
        assert await room_input_hidden(db, reader, run) is not allowed
        turns = await conversation_repo.first_user_turns(
            db, [run.id], chars=80, organization_id=organization, reader_id=reader.user_id
        )
        assert turns == ({run.id: "The price is 40"} if allowed else {})
        _, total = await ApprovalService(db).list_approvals(
            reader, filters=ApprovalFilters(run_ids=[run.id])
        )
        assert total == int(allowed)

    with pytest.raises(NotFoundError):
        await ParkedRunService(
            db, runner=AgentRunnerService(db), approvals=ApprovalService(db)
        ).resume(outsider, run.id)
