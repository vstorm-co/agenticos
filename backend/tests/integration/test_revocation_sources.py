"""Recovering an account stops what event sources run as the person.

A source's credential is whoever set it up's. One the person owns is stopped; a
routine or workflow of theirs fed by a source somebody else owns is paused, and
that source left alone. Either way a delivery after the recovery runs nothing as
them. Against a real database, through the real admission.
"""

import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppException
from app.db.models.event_source import EventDispatch, EventSource, EventSubscription
from app.db.models.organization import OrganizationMember
from app.db.models.user import User
from app.db.models.workflow_exposure import WorkflowExposure
from app.schemas.agent_trigger import TriggerCreate
from app.schemas.event_source import EventSourceCreate, SourceAuth, SourceCredentials
from app.services import credential_revocation as revocation_module
from app.services.agent_trigger import AgentTriggerService
from app.services.authz.types import Credential, Execution, Principal
from app.services.credential_revocation import CredentialRevocationService
from app.services.event_sources import EventSourceService
from tests.integration.test_routine_sources import world
from tests.integration.test_workflow_exposures import (
    _ctx,
    _graph,
    _org,
    _publish,
    _user,
    _workflow,
)

pytestmark = [pytest.mark.anyio, pytest.mark.security]


def _auth() -> SourceAuth:
    return SourceAuth(method="api_key", header_name="x-api-key", signature_prefix="")


async def _source(db: AsyncSession, ctx: Principal, name: str, key: str) -> EventSource:
    created = await EventSourceService(db).create(
        ctx,
        EventSourceCreate(
            name=name,
            visibility="org",
            auth=_auth(),
            credentials=SourceCredentials(secret=SecretStr(key)),
        ),
    )
    source = await db.get(EventSource, created.id)
    assert source is not None
    return source


async def _dispatched(db: AsyncSession, trigger_id: uuid.UUID) -> int:
    return int(
        await db.scalar(
            select(func.count())
            .select_from(EventDispatch)
            .join(EventSubscription, EventSubscription.id == EventDispatch.subscription_id)
            .where(EventSubscription.trigger_id == trigger_id)
        )
        or 0
    )


async def _deliver(db: AsyncSession, source: EventSource, key: str, event: str) -> None:
    await EventSourceService(db).receive(
        source.id,
        body=b'{"issue":{"title":"Help"}}',
        headers={"x-api-key": key, "x-delivery-id": event},
    )


async def test_a_routine_on_somebody_elses_source_is_paused_and_their_source_left_alone(
    db: AsyncSession,
) -> None:
    ctx, existing, _, _ = await world(db)
    neighbour = User(email=f"{uuid.uuid4().hex}@example.com", hashed_password="x", is_active=True)
    db.add(neighbour)
    await db.flush()
    db.add(
        OrganizationMember(organization_id=ctx.organization_id, user_id=neighbour.id, role="admin")
    )
    await db.flush()
    theirs = await _source(
        db,
        Principal(
            user_id=neighbour.id,
            organization_id=ctx.organization_id,
            active_member_role="admin",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        ),
        "Shared events",
        "their-key",
    )
    routine = await AgentTriggerService(db).create(
        ctx,
        existing.agent_id,
        TriggerCreate(
            trigger_type="event", source_id=theirs.id, prompt="Process event", runs_as_creator=True
        ),
    )
    listed = await CredentialRevocationService(db).list_for(ctx.subject_id)

    revoked = await CredentialRevocationService(db).revoke_all(
        ctx.subject_id, reason="password_changed", actor_user_id=ctx.subject_id
    )
    await _deliver(db, theirs, "their-key", "after-recovery")

    assert [(i.kind, i.detail) for i in listed.items if i.kind == "source_subscription"] == [
        ("source_subscription", "Shared events")
    ]
    assert revoked.source_subscriptions == 1
    assert theirs.is_active is True
    assert await _dispatched(db, routine.id) == 0


async def test_a_source_the_person_owns_stops_admitting_anything(db: AsyncSession) -> None:
    ctx, existing, _, _ = await world(db)
    mine = await _source(db, ctx, "My events", "my-key")
    routine = await AgentTriggerService(db).create(
        ctx,
        existing.agent_id,
        TriggerCreate(
            trigger_type="event", source_id=mine.id, prompt="Process event", runs_as_creator=True
        ),
    )
    listed = await CredentialRevocationService(db).list_for(ctx.subject_id)

    revoked = await CredentialRevocationService(db).revoke_all(
        ctx.subject_id, reason="password_changed", actor_user_id=ctx.subject_id
    )
    await _deliver(db, mine, "my-key", "after-recovery")

    assert ("event_source", "My events") in [(i.kind, i.name) for i in listed.items]
    assert revoked.event_sources == 1
    assert mine.is_active is False
    assert await _dispatched(db, routine.id) == 0


async def _webhook_workflow(db: AsyncSession, source_id: uuid.UUID | None = None):
    """A person's published webhook workflow, fed by `source_id` when given."""
    user = await _user(db)
    org = await _org(db, owner=user)
    ctx = _ctx(user, org)
    workflow = await _workflow(db, org=org, owner=user)
    config = {} if source_id is None else {"source_id": str(source_id)}
    await _publish(db, ctx, workflow, _graph("trigger.webhook", config))
    exposure = (
        await db.execute(
            select(WorkflowExposure).where(WorkflowExposure.workflow_id == workflow.id)
        )
    ).scalar_one()
    return ctx, org, exposure


class TestWorkflowsThatRunAsThePerson:
    async def test_a_webhook_gets_a_secret_nobody_was_shown(self, db: AsyncSession) -> None:
        ctx, _, exposure = await _webhook_workflow(db)
        before = exposure.secret_encrypted
        listed = await CredentialRevocationService(db).list_for(ctx.subject_id)

        revoked = await CredentialRevocationService(db).revoke_all(
            ctx.subject_id, reason="requested", actor_user_id=ctx.subject_id
        )

        assert [i.kind for i in listed.items] == ["workflow_secret"]
        assert revoked.workflow_secrets == 1
        assert exposure.secret_encrypted != before
        assert exposure.is_active is True

    async def test_a_webhook_whose_secret_cannot_be_replaced_is_paused(
        self, db: AsyncSession
    ) -> None:
        ctx, org, exposure = await _webhook_workflow(db)
        membership = (
            await db.execute(
                select(OrganizationMember).where(
                    OrganizationMember.organization_id == org.id,
                    OrganizationMember.user_id == ctx.subject_id,
                )
            )
        ).scalar_one()
        await db.delete(membership)
        await db.flush()

        await CredentialRevocationService(db).revoke_all(
            ctx.subject_id, reason="requested", actor_user_id=ctx.subject_id
        )

        assert exposure.is_active is False

    async def test_a_rotation_the_workflow_refuses_pauses_it(
        self, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        ctx, _, exposure = await _webhook_workflow(db)
        refusing = MagicMock()
        refusing.return_value.rotate_secret = AsyncMock(side_effect=AppException("no"))
        monkeypatch.setattr(revocation_module, "WorkflowExposureService", refusing)

        await CredentialRevocationService(db).revoke_all(
            ctx.subject_id, reason="requested", actor_user_id=ctx.subject_id
        )

        assert exposure.is_active is False

    async def test_one_fed_by_somebody_elses_source_is_paused(self, db: AsyncSession) -> None:
        ctx, org, _ = await _webhook_workflow(db)
        neighbour = await _user(db)
        db.add(OrganizationMember(organization_id=org.id, user_id=neighbour.id, role="admin"))
        await db.flush()
        theirs = await _source(db, _ctx(neighbour, org, "admin"), "Their events", "their-key")
        workflow = await _workflow(db, org=org, owner=await db.get(User, ctx.subject_id))
        await _publish(db, ctx, workflow, _graph("trigger.webhook", {"source_id": str(theirs.id)}))
        fed = (
            await db.execute(
                select(WorkflowExposure).where(WorkflowExposure.workflow_id == workflow.id)
            )
        ).scalar_one()
        listed = await CredentialRevocationService(db).list_for(ctx.subject_id)

        await CredentialRevocationService(db).revoke_all(
            ctx.subject_id, reason="requested", actor_user_id=ctx.subject_id
        )

        assert ("source_subscription", "Their events") in [(i.kind, i.detail) for i in listed.items]
        assert fed.is_active is False
        assert theirs.is_active is True
