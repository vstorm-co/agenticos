"""Handing a routine or an eval suite to another member, against a real database.

Both run as their owner with nobody watching, so the new owner must be able to do what a
run takes, and a routine stops reaching anything of its previous creator's.
"""

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AuthorizationError, BadRequestError
from app.core.permissions import AuthContext
from app.db.models.agent import Agent
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.conversation import Conversation
from app.db.models.eval_suite import EvalSuite
from app.db.models.notification import Notification
from app.repositories import eval_suite_repo
from app.schemas.dataset import DatasetCaseCreate, DatasetCreate
from app.services.agent_trigger import AgentTriggerService
from app.services.dataset import DatasetService
from app.services.eval_suite import EvalSuiteService
from tests.integration.test_housekeeping import Tenant

pytestmark = pytest.mark.anyio


@pytest.fixture
async def tenant(db: AsyncSession) -> Tenant:
    return await Tenant(db).setup()


async def _audit(db: AsyncSession, target_id: uuid.UUID) -> AppAdminAuditLog:
    return (
        await db.execute(
            select(AppAdminAuditLog).where(
                AppAdminAuditLog.action == "resource.owner_changed",
                AppAdminAuditLog.target_id == str(target_id),
            )
        )
    ).scalar_one()


async def _hand_routine(
    db: AsyncSession, caller: AuthContext, trigger: AgentTrigger, to: AuthContext
) -> None:
    assert to.user_id is not None
    await AgentTriggerService(db).transfer_owner(
        caller, trigger.agent_id, trigger.id, to_user_id=to.user_id
    )


class TestRoutine:
    async def test_one_acting_as_its_creator_stops_and_reaches_nothing_of_theirs(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        creator = await tenant.person("builder")
        taker = await tenant.person("builder")
        agent = await tenant.agent()
        trigger = await tenant.routine(
            agent,
            creator=creator,
            is_active=True,
            runs_as_creator=True,
            local_target={"folder": "/Users/someone/notes", "mode": "read"},
        )

        await _hand_routine(db, tenant.owner, trigger, taker)

        await db.refresh(trigger)
        assert trigger.created_by_user_id == taker.user_id
        assert trigger.runs_as_creator is False
        assert trigger.local_target is None
        assert trigger.is_active is False
        assert trigger.setup_required is True
        entry = await _audit(db, trigger.id)
        assert entry.target_type == "routine"
        assert entry.details is not None
        assert entry.details["acted_as_creator"] is True
        assert entry.details["paused"] is True
        assert entry.details["from"] == str(creator.user_id)
        told = (
            await db.execute(
                select(Notification.recipient_user_id, Notification.render_context).where(
                    Notification.render_context["resource_id"].astext == str(trigger.id)
                )
            )
        ).all()
        assert {row.recipient_user_id for row in told} == {creator.user_id, taker.user_id}
        given = next(row.render_context for row in told if row.recipient_user_id == taker.user_id)
        assert given["paused"] == "true"

    async def test_a_reviewed_routine_waits_for_its_new_creators_review(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        """The stored review names who consented; it cannot run as anybody else."""
        creator = await tenant.person("builder")
        taker = await tenant.person("builder")
        agent = await tenant.agent()
        trigger = await tenant.routine(
            agent,
            creator=creator,
            is_active=True,
            approved_sources={"mode": "fixed", "consented_by": str(creator.user_id)},
        )

        await _hand_routine(db, creator, trigger, taker)

        await db.refresh(trigger)
        assert trigger.created_by_user_id == taker.user_id
        assert trigger.is_active is False
        assert trigger.setup_required is True
        assert trigger.approved_sources == {"pending_review": True, "unavailable_sources": []}
        entry = await _audit(db, trigger.id)
        assert entry.details is not None
        assert entry.details["acted_as_creator"] is False
        assert entry.details["paused"] is True

    async def test_a_paused_routine_stays_paused_and_says_nothing_was_paused(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        creator = await tenant.person("builder")
        taker = await tenant.person("builder")
        agent = await tenant.agent()
        trigger = await tenant.routine(agent, creator=creator, is_active=False)

        await _hand_routine(db, creator, trigger, taker)

        await db.refresh(trigger)
        assert trigger.is_active is False
        assert trigger.setup_required is True
        entry = await _audit(db, trigger.id)
        assert entry.details is not None
        assert entry.details["paused"] is False

    async def test_a_tool_the_previous_creator_let_run_freely_asks_the_new_one_again(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        creator = await tenant.person("builder")
        taker = await tenant.person("builder")
        agent = await tenant.agent()
        trigger = await tenant.routine(
            agent,
            creator=creator,
            is_active=True,
            approved_sources={
                "mode": "fixed",
                "tools": [
                    {"capability_id": "sandbox", "tool_id": "execute", "setting": "allow"},
                    {"capability_id": "sandbox", "tool_id": "read_file", "setting": "off"},
                ],
            },
        )

        await _hand_routine(db, creator, trigger, taker)

        await db.refresh(trigger)
        assert trigger.is_active is False
        assert trigger.setup_required is True
        assert trigger.approved_sources is not None
        assert trigger.approved_sources["tools"] == [
            {"capability_id": "sandbox", "tool_id": "read_file", "setting": "off"}
        ]
        entry = await _audit(db, trigger.id)
        assert entry.details is not None
        assert entry.details["acted_as_creator"] is False
        assert entry.details["paused"] is True

    async def test_one_answering_in_its_creators_chat_answers_the_new_creator_instead(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        creator = await tenant.person("builder")
        taker = await tenant.person("builder")
        chat = Conversation(organization_id=tenant.org.id, user_id=creator.user_id, title="Mine")
        db.add(chat)
        await db.flush()
        trigger = await tenant.routine(
            await tenant.agent(),
            creator=creator,
            runs_as_creator=True,
            answer_to="conversation",
            chat_mode="per_run",
            delivery_conversation_id=chat.id,
            approved_sources={"pending_review": True, "unavailable_sources": []},
        )

        await _hand_routine(db, creator, trigger, taker)

        await db.refresh(trigger)
        assert trigger.answer_to == "primary"
        assert trigger.delivery_conversation_id is None
        assert trigger.is_active is False
        entry = await _audit(db, trigger.id)
        assert entry.details is not None
        assert entry.details["paused"] is False


@pytest.mark.security
class TestRoutineRefusals:
    async def test_an_editor_of_the_agent_who_is_not_its_creator_is_refused(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        creator = await tenant.person("builder")
        editor = await tenant.person("builder")
        agent = await tenant.agent()
        trigger = await tenant.routine(agent, creator=creator)

        with pytest.raises(AuthorizationError):
            await _hand_routine(db, editor, trigger, editor)
        await db.refresh(trigger)
        assert trigger.created_by_user_id == creator.user_id

    async def test_a_recipient_who_cannot_run_the_agent_is_refused(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        agent = await tenant.agent()
        agent.visibility = "private"
        trigger = await tenant.routine(agent)

        with pytest.raises(BadRequestError) as refused:
            await _hand_routine(db, tenant.owner, trigger, member)

        assert "run" in refused.value.message
        await db.refresh(trigger)
        assert trigger.created_by_user_id == tenant.owner.user_id

    async def test_a_recipient_whose_role_runs_nothing_is_refused(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        viewer = await tenant.person("viewer")
        trigger = await tenant.routine(await tenant.agent())

        with pytest.raises(BadRequestError):
            await _hand_routine(db, tenant.owner, trigger, viewer)


async def _suite(
    db: AsyncSession, tenant: Tenant, agent: Agent, *, private: bool = False
) -> EvalSuite:
    datasets = DatasetService(db)
    dataset = await datasets.create(
        tenant.owner,
        DatasetCreate(
            name=f"refunds-{uuid.uuid4().hex[:6]}", visibility="private" if private else "org"
        ),
    )
    await datasets.add_case(
        tenant.owner, dataset.id, DatasetCaseCreate(input="Q", reference_answer="A")
    )
    return await eval_suite_repo.create(
        db,
        organization_id=tenant.org.id,
        suite=EvalSuite(
            agent_id=agent.id,
            dataset_id=dataset.id,
            owner_user_id=tenant.owner.user_id,
            name=f"nightly-{uuid.uuid4().hex[:6]}",
            is_active=True,
        ),
    )


async def _hand_suite(
    db: AsyncSession, caller: AuthContext, suite: EvalSuite, to: AuthContext
) -> None:
    assert to.user_id is not None
    await EvalSuiteService(db).transfer_owner(
        caller, suite.agent_id, suite.id, to_user_id=to.user_id
    )


class TestEvalSuite:
    async def test_an_admin_hands_a_suite_to_someone_who_can_run_it(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        taker = await tenant.person("builder")
        suite = await _suite(db, tenant, await tenant.agent(published=True))

        await _hand_suite(db, tenant.owner, suite, taker)

        await db.refresh(suite)
        assert suite.owner_user_id == taker.user_id
        assert suite.is_active is True
        entry = await _audit(db, suite.id)
        assert entry.target_type == "eval_suite"


@pytest.mark.security
class TestEvalSuiteRefusals:
    async def test_someone_who_can_edit_the_agent_but_does_not_own_the_suite_is_refused(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        editor = await tenant.person("builder")
        suite = await _suite(db, tenant, await tenant.agent(published=True))

        with pytest.raises(AuthorizationError):
            await _hand_suite(db, editor, suite, editor)

    async def test_a_recipient_who_cannot_edit_the_agent_is_refused(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        suite = await _suite(db, tenant, await tenant.agent(published=True))

        with pytest.raises(BadRequestError) as refused:
            await _hand_suite(db, tenant.owner, suite, member)

        assert "agent" in refused.value.message
        await db.refresh(suite)
        assert suite.owner_user_id == tenant.owner.user_id

    async def test_a_recipient_who_cannot_run_the_dataset_is_refused(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        agent = await tenant.agent(owner=member, published=True)
        suite = await _suite(db, tenant, agent, private=True)

        with pytest.raises(BadRequestError) as refused:
            await _hand_suite(db, tenant.owner, suite, member)

        assert "dataset" in refused.value.message

    async def test_a_recipient_who_cannot_see_runs_is_refused(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        """Its next scheduled run would fail as theirs and pause the suite."""
        member = await tenant.person("member")
        agent = await tenant.agent(owner=member, published=True)
        suite = await _suite(db, tenant, agent)

        with pytest.raises(BadRequestError) as refused:
            await _hand_suite(db, tenant.owner, suite, member)

        assert refused.value.message == "The new owner can't see the runs this suite makes."
        await db.refresh(suite)
        assert suite.owner_user_id == tenant.owner.user_id
