"""Sandbox preview rows, asked of a real database (#3184).

The proxy trusts the row: one open preview per workspace, a closed one stays
closed, and a deleted conversation takes its previews with it. A mock cannot say
whether the partial unique index or the cascade holds, so these ask Postgres.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError

from app.agents.spec import AgentSpec
from app.db.models.agent import Agent
from app.db.models.agent_workspace import AgentWorkspace
from app.db.models.conversation import Conversation
from app.db.models.organization import Organization
from app.db.models.resource_grant import Visibility
from app.db.models.sandbox_preview import SandboxPreview
from app.db.models.user import User
from app.repositories import sandbox_preview as preview_repo

pytestmark = pytest.mark.anyio


async def _world(db) -> tuple[Organization, User, Conversation, AgentWorkspace]:
    user = User(
        id=uuid.uuid4(),
        email=f"{uuid.uuid4().hex}@example.com",
        hashed_password="x",
        is_active=True,
    )
    db.add(user)
    await db.flush()
    organization = Organization(
        id=uuid.uuid4(),
        name="Acme",
        slug=f"acme-{uuid.uuid4().hex[:8]}",
        created_by_user_id=user.id,
    )
    db.add(organization)
    await db.flush()
    agent = Agent(
        id=uuid.uuid4(),
        organization_id=organization.id,
        owner_user_id=user.id,
        name="Builder",
        slug=f"builder-{uuid.uuid4().hex[:8]}",
        draft_spec=AgentSpec(name="Builder").model_dump(mode="json"),
        visibility=Visibility.PRIVATE.value,
    )
    conversation = Conversation(
        id=uuid.uuid4(), user_id=user.id, organization_id=organization.id, title="App"
    )
    db.add_all([agent, conversation])
    await db.flush()
    workspace = AgentWorkspace(
        id=uuid.uuid4(),
        organization_id=organization.id,
        agent_id=agent.id,
        conversation_id=conversation.id,
        scope="conversation",
        scope_key=f"dc-{uuid.uuid4().hex[:16]}",
        backend="service",
        files={},
        bytes_total=0,
        version=0,
    )
    db.add(workspace)
    await db.flush()
    return organization, user, conversation, workspace


async def _open(db, organization, user, conversation, workspace, **changes) -> SandboxPreview:
    values = {
        "organization_id": organization.id,
        "conversation_id": conversation.id,
        "agent_workspace_id": workspace.id,
        "created_by_id": user.id,
        "remote_id": f"r-{uuid.uuid4().hex[:8]}",
        "port": 5173,
        "path": "/",
        "title": "Todo app",
        "state": "ready",
        "reason": None,
        "expires_at": datetime.now(UTC) + timedelta(hours=1),
    }
    values.update(changes)
    return await preview_repo.create(db, **values)


class TestPreviewRows:
    async def test_a_preview_is_found_only_in_its_organization_and_conversation(self, db) -> None:
        organization, user, conversation, workspace = await _world(db)
        row = await _open(db, organization, user, conversation, workspace)

        assert await preview_repo.get(db, row.id, organization_id=organization.id) is row
        found = await preview_repo.get(
            db, row.id, organization_id=organization.id, conversation_id=conversation.id
        )
        assert found is row
        assert await preview_repo.get(db, row.id, organization_id=uuid.uuid4()) is None
        assert (
            await preview_repo.get(
                db, row.id, organization_id=organization.id, conversation_id=uuid.uuid4()
            )
            is None
        )

    async def test_a_workspace_has_one_open_preview_and_keeps_its_closed_ones(self, db) -> None:
        organization, user, conversation, workspace = await _world(db)
        first = await _open(db, organization, user, conversation, workspace)

        assert list(await preview_repo.open_for_workspace(db, workspace.id)) == [first]
        await preview_repo.set_state(
            db, first, state="closed", reason="Closed.", closed_at=datetime.now(UTC)
        )
        second = await _open(db, organization, user, conversation, workspace, port=3000)

        assert list(await preview_repo.open_for_workspace(db, workspace.id)) == [second]
        listed = await preview_repo.list_for_conversation(
            db, organization_id=organization.id, conversation_id=conversation.id, limit=50
        )
        assert {row.id for row in listed} == {first.id, second.id}
        shortened = await preview_repo.list_for_conversation(
            db, organization_id=organization.id, conversation_id=conversation.id, limit=1
        )
        assert len(shortened) == 1

    @pytest.mark.parametrize(
        "constraint",
        ["fk_sandbox_preview_conversation_tenant", "fk_sandbox_preview_workspace_tenant"],
    )
    async def test_a_row_cannot_name_another_organizations_conversation_or_workspace(
        self, db, constraint: str
    ) -> None:
        organization, user, conversation, workspace = await _world(db)
        other, _, other_conversation, other_workspace = await _world(db)
        if constraint == "fk_sandbox_preview_conversation_tenant":
            changes = {"conversation_id": other_conversation.id}
        else:
            changes = {"agent_workspace_id": other_workspace.id}
        with pytest.raises(IntegrityError, match=constraint):
            await _open(db, organization, user, conversation, workspace, **changes)

    async def test_a_second_open_preview_is_refused(self, db) -> None:
        organization, user, conversation, workspace = await _world(db)
        await _open(db, organization, user, conversation, workspace)
        with pytest.raises(IntegrityError, match="uq_sandbox_preview_open_workspace"):
            await _open(db, organization, user, conversation, workspace)

    async def test_a_state_change_without_a_close_leaves_it_open(self, db) -> None:
        organization, user, conversation, workspace = await _world(db)
        row = await _open(db, organization, user, conversation, workspace, state="starting")
        await preview_repo.set_state(db, row, state="error", reason="Port refused.")
        assert row.state == "error" and row.reason == "Port refused." and row.closed_at is None

    @pytest.mark.parametrize(("field", "value"), [("state", "asleep"), ("port", 0)])
    async def test_the_table_refuses_a_state_or_port_it_does_not_know(
        self, db, field: str, value: object
    ) -> None:
        organization, user, conversation, workspace = await _world(db)
        with pytest.raises(IntegrityError):
            await _open(db, organization, user, conversation, workspace, **{field: value})

    async def test_deleting_the_conversation_deletes_its_previews(self, db) -> None:
        organization, user, conversation, workspace = await _world(db)
        row = await _open(db, organization, user, conversation, workspace)
        preview_id = row.id
        db.expunge(row)

        await db.execute(delete(Conversation).where(Conversation.id == conversation.id))
        assert await preview_repo.get(db, preview_id, organization_id=organization.id) is None
