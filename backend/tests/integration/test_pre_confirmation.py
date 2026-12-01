"""What an account set up before its address was confirmed, and its owner's say over it.

Somebody registers another person's address with a password, then builds: an
agent with a routine, a webhook workflow, a workflow started by a table, a watch,
their own MCP connection and one for an organization. When the mailbox owner
confirms the address away from that password, everything that runs on its own
is paused and listed for them; they turn each back on or delete it. Against a
real database.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.core.config import settings
from app.core.exceptions import BadRequestError, NotFoundError
from app.core.security import create_access_token, get_password_hash
from app.db.models.agent import Agent
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.mcp_connection import McpConnection
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.user import User
from app.db.models.virtual_table_trigger import VirtualTableTrigger
from app.db.models.watch import Watch
from app.db.models.workflow_exposure import WorkflowExposure
from app.main import app
from app.repositories import mcp_connection_repo, user_repo, watch_repo
from app.schemas.virtual_table import ColumnInput, TableCreate
from app.services.pre_confirmation import PreConfirmationService
from app.services.routine_sources import RoutineSourcesRequired
from app.services.user import UserService
from app.services.virtual_tables.facade import VirtualTableService
from tests.integration.test_credential_revocation import _agent, _event
from tests.integration.test_table_triggers import _on_new_record
from tests.integration.test_workflow_exposures import _ctx, _graph, _org, _publish, _workflow

pytestmark = [pytest.mark.anyio, pytest.mark.security]

_PASSWORD = "set-by-somebody-else"


@dataclass
class _Built:
    user: User
    org: Organization
    agent: Agent
    routine: AgentTrigger
    exposure: WorkflowExposure
    table_trigger: VirtualTableTrigger
    watch: Watch
    personal_mcp: McpConnection
    org_mcp: McpConnection


async def _built_before_confirmation(db: AsyncSession) -> _Built:
    user = await user_repo.create(
        db,
        email=f"{uuid.uuid4().hex}@acme.com",
        hashed_password=get_password_hash(_PASSWORD),
    )
    org = await _org(db, owner=user)
    ctx = _ctx(user, org)
    agent = await _agent(db, org)
    agent.created_by_user_id = user.id
    routine = _event(agent, user)
    db.add(routine)
    webhook = await _workflow(db, org=org, owner=user)
    await _publish(db, ctx, webhook, _graph("trigger.webhook", {}))
    exposure = (
        await db.execute(select(WorkflowExposure).where(WorkflowExposure.workflow_id == webhook.id))
    ).scalar_one()
    table = await VirtualTableService(db).create_table(
        ctx, TableCreate(name="Leads", columns=[ColumnInput(label="Email", type="text")])
    )
    on_record = await _workflow(db, org=org, owner=user)
    await _publish(db, ctx, on_record, _on_new_record(table))
    table_trigger = (
        await db.execute(
            select(VirtualTableTrigger).where(VirtualTableTrigger.workflow_id == on_record.id)
        )
    ).scalar_one()
    personal_mcp = await mcp_connection_repo.create(
        db,
        user_id=user.id,
        name="private-crm",
        url="https://mcp.example.com",
        auth_token=None,
        secret_key_version=1,
        allowed_tools=None,
    )
    org_mcp = await mcp_connection_repo.create_org_scoped(
        db,
        organization_id=org.id,
        created_by_user_id=user.id,
        name="shared-crm",
        url="https://mcp.example.com",
        sealed_token=None,
        secret_key_version=1,
        allowed_tools=None,
        catalog_key=None,
    )
    watch = await watch_repo.create(
        db,
        organization_id=org.id,
        user_id=user.id,
        connection_id=personal_mcp.id,
        preset_key=None,
        title="Reviews",
        instructions="Pull requests waiting on my review.",
        urgent=False,
        interval_minutes=60,
        next_run_at=datetime.now(UTC),
    )
    await db.flush()
    return _Built(
        user=user,
        org=org,
        agent=agent,
        routine=routine,
        exposure=exposure,
        table_trigger=table_trigger,
        watch=watch,
        personal_mcp=personal_mcp,
        org_mcp=org_mcp,
    )


async def _confirmed_by_the_mailbox_owner(db: AsyncSession, built: _Built) -> None:
    assert await UserService(db).prove_address(
        built.user, email=built.user.email, method="sign_in_link", keeps_access=False
    )


async def _refreshed(db: AsyncSession, built: _Built) -> None:
    for row in (
        built.routine,
        built.exposure,
        built.table_trigger,
        built.watch,
        built.personal_mcp,
        built.org_mcp,
    ):
        await db.refresh(row)


def _listed(items, kind: str) -> list:
    return [item for item in items if item.kind == kind]


class TestTheFirstConfirmation:
    async def test_pauses_everything_that_runs_on_its_own(self, db: AsyncSession):
        built = await _built_before_confirmation(db)

        await _confirmed_by_the_mailbox_owner(db, built)

        await _refreshed(db, built)
        assert built.routine.is_active is False
        assert built.exposure.is_active is False
        assert built.table_trigger.is_active is False
        assert built.watch.is_active is False
        assert built.personal_mcp.is_enabled is False
        assert built.org_mcp.is_enabled is True

    async def test_lists_it_all_for_the_owner(self, db: AsyncSession):
        built = await _built_before_confirmation(db)

        await _confirmed_by_the_mailbox_owner(db, built)
        review = await PreConfirmationService(db).list_for(built.user.id)

        assert review.confirmed_at is not None
        listed = {(item.kind, item.id): item for item in review.items}
        assert set(listed) == {
            ("routine", built.routine.id),
            ("workflow_trigger", built.exposure.id),
            ("table_trigger", built.table_trigger.id),
            ("watch", built.watch.id),
            ("mcp_connection", built.personal_mcp.id),
            ("mcp_connection", built.org_mcp.id),
            ("agent", built.agent.id),
            ("organization", built.org.id),
        }
        assert listed[("routine", built.routine.id)].actions == ["delete", "resume"]
        assert listed[("routine", built.routine.id)].parent_id == built.agent.id
        assert listed[("routine", built.routine.id)].organization_name == built.org.name
        assert listed[("workflow_trigger", built.exposure.id)].actions == ["resume"]
        assert listed[("table_trigger", built.table_trigger.id)].actions == ["resume"]
        assert listed[("watch", built.watch.id)].actions == ["delete", "resume"]
        assert listed[("mcp_connection", built.personal_mcp.id)].actions == ["delete", "resume"]
        assert listed[("mcp_connection", built.personal_mcp.id)].organization_id is None
        assert listed[("mcp_connection", built.org_mcp.id)].actions == []
        assert listed[("agent", built.agent.id)].actions == ["delete"]
        assert listed[("organization", built.org.id)].actions == []

    async def test_a_proof_from_the_password_holder_holds_nothing(self, db: AsyncSession):
        built = await _built_before_confirmation(db)

        await UserService(db).prove_address(
            built.user, email=built.user.email, method="sign_in_link", keeps_access=True
        )

        await _refreshed(db, built)
        assert built.routine.is_active is True
        assert (await PreConfirmationService(db).list_for(built.user.id)).items == []

    async def test_an_administrator_confirming_holds_nothing(self, db: AsyncSession):
        built = await _built_before_confirmation(db)
        admin = await user_repo.create(
            db, email=f"{uuid.uuid4().hex}@acme.com", hashed_password=None, is_app_admin=True
        )

        await UserService(db).admin_set_address_confirmed(
            built.user.id, confirmed=True, acting_admin_id=admin.id
        )

        await _refreshed(db, built)
        assert built.watch.is_active is True
        assert (await PreConfirmationService(db).list_for(built.user.id)).items == []


class TestTheOwnersReview:
    async def test_turning_each_back_on(self, db: AsyncSession):
        built = await _built_before_confirmation(db)
        await _confirmed_by_the_mailbox_owner(db, built)
        review = PreConfirmationService(db)

        # Each goes through the owning service's own rules: a routine wants its
        # sources reviewed, a watch an agent to run it, before they run again.
        # A refused request rolls its transaction back; a savepoint does that here.
        with pytest.raises(RoutineSourcesRequired):
            async with db.begin_nested():
                await review.act(
                    built.user.id, kind="routine", item_id=built.routine.id, action="resume"
                )
        with pytest.raises(BadRequestError):
            async with db.begin_nested():
                await review.act(
                    built.user.id, kind="watch", item_id=built.watch.id, action="resume"
                )
        for kind, item_id in (
            ("workflow_trigger", built.exposure.id),
            ("table_trigger", built.table_trigger.id),
            ("mcp_connection", built.personal_mcp.id),
        ):
            await review.act(built.user.id, kind=kind, item_id=item_id, action="resume")

        await _refreshed(db, built)
        assert built.routine.is_active is False
        assert built.exposure.is_active is True
        assert built.table_trigger.is_active is True
        assert built.watch.is_active is False
        assert built.personal_mcp.is_enabled is True
        listed = (await review.list_for(built.user.id)).items
        assert sorted(item.kind for item in listed if "resume" in item.actions) == [
            "routine",
            "watch",
        ]

    async def test_deleting_each(self, db: AsyncSession):
        built = await _built_before_confirmation(db)
        await _confirmed_by_the_mailbox_owner(db, built)
        review = PreConfirmationService(db)

        for kind, item_id in (
            ("routine", built.routine.id),
            ("watch", built.watch.id),
            ("mcp_connection", built.personal_mcp.id),
            ("agent", built.agent.id),
        ):
            await review.act(built.user.id, kind=kind, item_id=item_id, action="delete")

        assert await db.get(AgentTrigger, built.routine.id) is None
        assert await db.get(Watch, built.watch.id) is None
        assert await db.get(McpConnection, built.personal_mcp.id) is None
        assert await db.get(Agent, built.agent.id) is None

    async def test_an_action_an_item_does_not_offer_is_refused(self, db: AsyncSession):
        built = await _built_before_confirmation(db)
        await _confirmed_by_the_mailbox_owner(db, built)

        with pytest.raises(BadRequestError):
            await PreConfirmationService(db).act(
                built.user.id, kind="organization", item_id=built.org.id, action="delete"
            )

    async def test_what_was_set_up_after_the_confirmation_is_not_listed(self, db: AsyncSession):
        built = await _built_before_confirmation(db)
        await _confirmed_by_the_mailbox_owner(db, built)
        later = await watch_repo.create(
            db,
            organization_id=built.org.id,
            user_id=built.user.id,
            connection_id=built.personal_mcp.id,
            preset_key=None,
            title="Later",
            instructions="Something set up by the owner.",
            urgent=False,
            interval_minutes=60,
            next_run_at=datetime.now(UTC),
        )
        later.created_at = datetime.now(UTC) + timedelta(seconds=1)
        await db.flush()

        listed = (await PreConfirmationService(db).list_for(built.user.id)).items

        assert later.id not in {item.id for item in listed}
        with pytest.raises(NotFoundError):
            await PreConfirmationService(db).act(
                built.user.id, kind="watch", item_id=later.id, action="delete"
            )

    async def test_an_organization_they_left_drops_off_the_list(self, db: AsyncSession):
        built = await _built_before_confirmation(db)
        await _confirmed_by_the_mailbox_owner(db, built)
        await db.execute(
            delete(OrganizationMember).where(
                OrganizationMember.organization_id == built.org.id,
                OrganizationMember.user_id == built.user.id,
            )
        )
        await db.flush()

        listed = (await PreConfirmationService(db).list_for(built.user.id)).items

        assert [(item.kind, item.id) for item in listed] == [
            ("mcp_connection", built.personal_mcp.id)
        ]
        with pytest.raises(NotFoundError):
            await PreConfirmationService(db).act(
                built.user.id, kind="routine", item_id=built.routine.id, action="resume"
            )
        await db.refresh(built.routine)
        assert built.routine.is_active is False

    async def test_another_account_cannot_act_on_their_items(self, db: AsyncSession):
        theirs = await _built_before_confirmation(db)
        other = await _built_before_confirmation(db)
        await _confirmed_by_the_mailbox_owner(db, theirs)
        await _confirmed_by_the_mailbox_owner(db, other)
        review = PreConfirmationService(db)

        for kind, item_id, action in (
            ("routine", theirs.routine.id, "delete"),
            ("workflow_trigger", theirs.exposure.id, "resume"),
            ("table_trigger", theirs.table_trigger.id, "resume"),
            ("watch", theirs.watch.id, "delete"),
            ("mcp_connection", theirs.personal_mcp.id, "delete"),
            ("agent", theirs.agent.id, "delete"),
        ):
            with pytest.raises(NotFoundError):
                await review.act(other.user.id, kind=kind, item_id=item_id, action=action)

        await _refreshed(db, theirs)
        assert theirs.routine.is_active is False
        assert theirs.exposure.is_active is False
        assert theirs.table_trigger.is_active is False
        assert theirs.personal_mcp.is_enabled is False
        assert len((await review.list_for(theirs.user.id)).items) == 8

    async def test_something_already_running_again_offers_only_deletion(self, db: AsyncSession):
        built = await _built_before_confirmation(db)
        await _confirmed_by_the_mailbox_owner(db, built)
        built.routine.is_active = True
        built.watch.is_active = True
        await db.flush()

        listed = {
            item.id: item
            for item in (await PreConfirmationService(db).list_for(built.user.id)).items
        }

        assert listed[built.routine.id].actions == ["delete"]
        assert listed[built.watch.id].actions == ["delete"]

    async def test_an_agent_they_can_no_longer_see_drops_off_with_its_routine(
        self, db: AsyncSession
    ):
        built = await _built_before_confirmation(db)
        await _confirmed_by_the_mailbox_owner(db, built)
        membership = (
            await db.execute(
                select(OrganizationMember).where(
                    OrganizationMember.organization_id == built.org.id,
                    OrganizationMember.user_id == built.user.id,
                )
            )
        ).scalar_one()
        membership.role = "viewer"
        built.agent.visibility = "private"
        built.agent.owner_user_id = None
        await db.flush()

        kinds = {
            item.kind for item in (await PreConfirmationService(db).list_for(built.user.id)).items
        }

        assert "agent" not in kinds
        assert "routine" not in kinds
        assert "organization" in kinds

    async def test_closing_the_review_leaves_what_is_paused_paused(self, db: AsyncSession):
        built = await _built_before_confirmation(db)
        await _confirmed_by_the_mailbox_owner(db, built)
        review = PreConfirmationService(db)

        await review.dismiss(built.user.id)
        await review.dismiss(built.user.id)

        assert (await review.list_for(built.user.id)).items == []
        await db.refresh(built.routine)
        assert built.routine.is_active is False
        with pytest.raises(NotFoundError):
            await review.act(
                built.user.id, kind="routine", item_id=built.routine.id, action="resume"
            )


class TestTheRoutes:
    async def test_list_act_and_close(self, db: AsyncSession):
        built = await _built_before_confirmation(db)
        await _confirmed_by_the_mailbox_owner(db, built)
        app.dependency_overrides[deps.get_db_session] = lambda: db
        app.dependency_overrides[deps.get_redis] = lambda: MagicMock()
        headers = {"Authorization": f"Bearer {create_access_token(subject=str(built.user.id))}"}
        base = f"{settings.API_V1_STR}/users/me/pre-confirmation"
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as api:
                listed = await api.get(base, headers=headers)
                resumed = await api.post(
                    f"{base}/mcp_connection/{built.personal_mcp.id}/resume", headers=headers
                )
                unknown = await api.post(f"{base}/watch/{uuid.uuid4()}/delete", headers=headers)
                closed = await api.post(f"{base}/dismiss", headers=headers)
                after = await api.get(base, headers=headers)
        finally:
            app.dependency_overrides.clear()

        assert listed.status_code == 200
        assert len(listed.json()["items"]) == 8
        assert resumed.status_code == 204
        assert unknown.status_code == 404
        assert closed.status_code == 204
        assert after.json() == {"confirmed_at": None, "items": []}


async def test_an_account_with_nothing_to_review_lists_nothing(db: AsyncSession):
    user = await user_repo.create(db, email=f"{uuid.uuid4().hex}@acme.com", hashed_password=None)
    review = PreConfirmationService(db)

    assert (await review.list_for(user.id)).items == []
    with pytest.raises(NotFoundError):
        await review.act(user.id, kind="agent", item_id=uuid.uuid4(), action="delete")
