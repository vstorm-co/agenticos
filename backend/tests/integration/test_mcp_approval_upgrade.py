"""The operator's step that moves stored MCP bindings to ask before writes, on real rows.

What publishing makes of the change - a new version, the draft keeping its other edits,
environments that follow or stay pinned - is only true against Postgres.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.spec import AgentSpec, OrgMcpServerRef, PersonalMcpServerRef
from app.core.exceptions import BadRequestError
from app.core.permissions import OrgRoleName
from app.db.models.agent import Agent, AgentStatus, AgentVersion
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.credential import ModelProfile
from app.db.models.mcp_connection import McpConnection
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.resource_grant import Visibility
from app.db.models.user import User
from app.repositories import agent_environment_repo
from app.services.agent_registry import AgentRegistryService
from app.services.authz.types import Credential, Execution, Principal
from app.services.mcp_approval_upgrade import ARCHIVED, NOTE, McpApprovalUpgradeService
from tests.integration._keys import provider_key

pytestmark = [pytest.mark.anyio, pytest.mark.security]

WRITE = {"name": "create_issue", "description": ""}
READ = {"name": "search", "description": "", "read_only": True}


@dataclass
class World:
    organization: Organization
    owner: Principal
    model: ModelProfile
    writes: McpConnection
    reads: McpConnection


async def _user(db: AsyncSession) -> User:
    user = User(id=uuid.uuid4(), email=f"{uuid.uuid4().hex}@example.com", hashed_password="x")
    db.add(user)
    await db.flush()
    return user


async def _member(db: AsyncSession, world: World, role: OrgRoleName) -> Principal:
    user = await _user(db)
    db.add(
        OrganizationMember(organization_id=world.organization.id, user_id=user.id, role=role.value)
    )
    await db.flush()
    return Principal(
        user_id=user.id,
        organization_id=world.organization.id,
        active_member_role=role.value,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


async def _connection(
    db: AsyncSession, world_org: Organization, user: uuid.UUID, tools
) -> McpConnection:
    connection = McpConnection(
        id=uuid.uuid4(),
        created_by_user_id=user,
        organization_id=world_org.id,
        scope="org",
        name=f"server-{uuid.uuid4().hex[:6]}",
        url="https://mcp.example.com/mcp",
        is_enabled=True,
        auth_type="bearer",
        last_tools=tools,
    )
    db.add(connection)
    await db.flush()
    return connection


@pytest.fixture
async def world(db: AsyncSession) -> World:
    owner = await _user(db)
    organization = Organization(
        id=uuid.uuid4(),
        name="Upgrade",
        slug=f"upgrade-{uuid.uuid4().hex[:8]}",
        created_by_user_id=owner.id,
    )
    db.add(organization)
    await db.flush()
    db.add(
        OrganizationMember(
            organization_id=organization.id, user_id=owner.id, role=OrgRoleName.OWNER.value
        )
    )
    model = ModelProfile(
        id=uuid.uuid4(),
        organization_id=organization.id,
        label="Default",
        provider="openai",
        model="gpt-4.1",
        secret_id=await provider_key(db, organization.id),
    )
    db.add(model)
    await db.flush()
    return World(
        organization=organization,
        owner=Principal(
            user_id=owner.id,
            organization_id=organization.id,
            active_member_role=OrgRoleName.OWNER.value,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        ),
        model=model,
        writes=await _connection(db, organization, owner.id, [READ, WRITE]),
        reads=await _connection(db, organization, owner.id, [READ]),
    )


async def _agent(
    db: AsyncSession,
    world: World,
    bindings,
    *,
    publish: bool = True,
    ctx: Principal | None = None,
) -> Agent:
    ctx = ctx or world.owner
    registry = AgentRegistryService(db)
    agent = await registry.create(
        ctx,
        AgentSpec(
            name=f"Agent {uuid.uuid4().hex[:6]}",
            model_profile_id=world.model.id,
            mcp_servers=bindings,
        ),
    )
    if publish:
        await registry.publish(ctx, agent.id)
    await db.refresh(agent)
    return agent


def _freely(world: World, **fields) -> OrgMcpServerRef:
    return OrgMcpServerRef(connection_id=world.writes.id, **{"approval": "none", **fields})


async def _published(db: AsyncSession, agent: Agent) -> AgentVersion:
    await db.refresh(agent)
    version = await db.get(AgentVersion, agent.current_version_id)
    assert version is not None
    return version


async def _run(db: AsyncSession, world: World, **options):
    return await McpApprovalUpgradeService(db).run(
        world.organization.id, **{"dry_run": False, **options}
    )


async def test_a_published_agent_gets_a_version_that_asks_and_its_draft_keeps_its_edits(
    db: AsyncSession, world: World
) -> None:
    agent = await _agent(db, world, [_freely(world)])
    draft = AgentSpec.model_validate(agent.draft_spec)
    await AgentRegistryService(db).save_draft(
        world.owner, agent.id, draft.model_copy(update={"description": "Unfinished edit"})
    )
    before = await _published(db, agent)

    report = await _run(db, world)

    version = await _published(db, agent)
    assert version.version == before.version + 1 and version.note == NOTE
    assert version.spec["mcp_servers"][0]["approval"] == "writes"
    await db.refresh(agent)
    assert agent.draft_spec["mcp_servers"][0]["approval"] == "writes"
    assert agent.draft_spec["description"] == "Unfinished edit"
    assert report.counts()["versions"] == 1 and report.changes[0].version == version.version


async def test_a_draft_only_agent_changes_its_draft(db: AsyncSession, world: World) -> None:
    personal = PersonalMcpServerRef(account="personal", catalog_key="github", approval="none")
    agent = await _agent(db, world, [_freely(world), personal], publish=False)

    report = await _run(db, world)

    await db.refresh(agent)
    assert [b["approval"] for b in agent.draft_spec["mcp_servers"]] == ["writes", "writes"]
    assert agent.current_version_id is None
    assert report.counts() == {
        "agents": 1,
        "versions": 0,
        "drafts": 1,
        "bindings": 2,
        "private_agents": 0,
        "routines": 0,
        "skipped": 0,
    }


async def test_a_binding_with_no_write_tools_is_left_alone(db: AsyncSession, world: World) -> None:
    reads = OrgMcpServerRef(connection_id=world.reads.id, approval="none")
    agent = await _agent(db, world, [reads, _freely(world, allowed_tools=["search"])])
    before = await _published(db, agent)

    report = await _run(db, world)

    assert report.changes == []
    assert (await _published(db, agent)).id == before.id


async def test_a_dry_run_writes_nothing(db: AsyncSession, world: World) -> None:
    agent = await _agent(db, world, [_freely(world)])
    before = await _published(db, agent)

    report = await _run(db, world, dry_run=True)

    assert [change.bindings for change in report.changes] == [[str(world.writes.id)]]
    assert report.changes[0].version is None
    assert (await _published(db, agent)).id == before.id
    audit = await db.scalars(
        select(AppAdminAuditLog).where(AppAdminAuditLog.organization_id == world.organization.id)
    )
    assert [row.action for row in audit if row.action.startswith("mcp.")] == []


async def test_a_skipped_agent_and_one_published_since_are_left_alone(
    db: AsyncSession, world: World
) -> None:
    skipped = await _agent(db, world, [_freely(world)])
    recent = await _agent(db, world, [_freely(world)])
    old = await _agent(db, world, [_freely(world)])
    old_version = await _published(db, old)
    old_version.created_at = datetime.now(UTC) - timedelta(days=30)
    old.updated_at = datetime.now(UTC) - timedelta(days=30)
    await db.flush()

    report = await _run(
        db,
        world,
        skip_agents=frozenset({skipped.id}),
        published_before=datetime.now(UTC) - timedelta(days=1),
    )

    assert [change.agent_id for change in report.changes] == [old.id]
    assert (await _published(db, recent)).spec["mcp_servers"][0]["approval"] == "none"


async def test_another_members_private_agent_is_changed(db: AsyncSession, world: World) -> None:
    member = await _member(db, world, OrgRoleName.MEMBER)
    agent = await _agent(db, world, [_freely(world)], publish=False, ctx=member)
    agent.visibility = Visibility.PRIVATE
    await db.flush()

    report = await _run(db, world)

    await db.refresh(agent)
    assert agent.draft_spec["mcp_servers"][0]["approval"] == "writes"
    assert report.changes[0].private and report.counts()["private_agents"] == 1


async def test_without_an_owner_an_agent_is_changed_as_its_own_owner(
    db: AsyncSession, world: World
) -> None:
    admin = await _member(db, world, OrgRoleName.ADMIN)
    agent = await _agent(db, world, [_freely(world)], publish=False, ctx=admin)
    agent.visibility = Visibility.PRIVATE
    orphan = await _agent(db, world, [_freely(world)], publish=False)
    orphan.owner_user_id = None
    await db.execute(
        OrganizationMember.__table__.delete().where(
            OrganizationMember.organization_id == world.organization.id,
            OrganizationMember.role == OrgRoleName.OWNER.value,
        )
    )
    await db.flush()

    report = await _run(db, world)

    await db.refresh(agent)
    assert agent.draft_spec["mcp_servers"][0]["approval"] == "writes"
    by_id = {change.agent_id: change for change in report.changes}
    assert by_id[agent.id].skipped is None
    assert not by_id[agent.id].private, "changed as its own owner, not another member's"
    assert by_id[orphan.id].skipped == "no member of the organization may change it"


async def test_a_confirmed_run_changes_only_the_agents_its_preview_named(
    db: AsyncSession, world: World
) -> None:
    previewed = await _agent(db, world, [_freely(world)], publish=False)
    preview = await _run(db, world, dry_run=True)
    arrived = await _agent(db, world, [_freely(world)], publish=False)

    report = await _run(db, world, confirmed={previewed.id: preview.changes[0]})

    assert [change.agent_id for change in report.changes] == [previewed.id]
    await db.refresh(arrived)
    assert arrived.draft_spec["mcp_servers"][0]["approval"] == "none"


async def test_a_confirmed_run_skips_an_agent_with_an_edited_draft(
    db: AsyncSession, world: World
) -> None:
    agent = await _agent(db, world, [_freely(world)], publish=False)
    preview = await _run(db, world, dry_run=True)
    spec = AgentSpec.model_validate(agent.draft_spec)
    await AgentRegistryService(db).save_draft(
        world.owner, agent.id, spec.model_copy(update={"instructions": "Finish this edit"})
    )

    report = await _run(db, world, confirmed={agent.id: preview.changes[0]})

    assert (
        report.changes[0].skipped == "it changed after preview; run the command again to review it"
    )
    await db.refresh(agent)
    assert agent.draft_spec["mcp_servers"][0]["approval"] == "none"


async def test_an_invalid_stored_draft_is_reported_without_stopping_the_org(
    db: AsyncSession, world: World
) -> None:
    malformed = await _agent(db, world, [_freely(world)], publish=False)
    other = await _agent(db, world, [_freely(world)], publish=False)
    malformed.draft_spec = {**malformed.draft_spec, "mcp_servers": "invalid"}
    await db.flush()

    report = await _run(db, world)

    assert {change.agent_id: change.skipped for change in report.changes} == {
        malformed.id: "invalid stored spec",
        other.id: None,
    }
    await db.refresh(other)
    assert other.draft_spec["mcp_servers"][0]["approval"] == "writes"


async def test_one_server_bound_twice_moves_only_the_binding_that_qualifies(
    db: AsyncSession, world: World
) -> None:
    reads_only = _freely(world, allowed_tools=["search"])
    agent = await _agent(db, world, [reads_only, _freely(world)], publish=False)

    report = await _run(db, world)

    await db.refresh(agent)
    assert [b["approval"] for b in agent.draft_spec["mcp_servers"]] == ["none", "writes"]
    assert report.changes[0].bindings == [str(world.writes.id)]


async def test_an_agent_whose_owner_left_and_no_owner_remains_is_skipped(
    db: AsyncSession, world: World
) -> None:
    member = await _member(db, world, OrgRoleName.MEMBER)
    agent = await _agent(db, world, [_freely(world)], publish=False, ctx=member)
    await db.execute(
        OrganizationMember.__table__.delete().where(
            OrganizationMember.organization_id == world.organization.id
        )
    )
    await db.flush()

    report = await _run(db, world)

    assert report.changes[0].agent_id == agent.id
    assert report.changes[0].skipped == "no member of the organization may change it"


async def test_routines_that_run_the_new_version_and_pinned_environments_are_named(
    db: AsyncSession, world: World
) -> None:
    agent = await _agent(db, world, [_freely(world)])
    version = await _published(db, agent)
    staging = await agent_environment_repo.create(
        db,
        organization_id=world.organization.id,
        agent_id=agent.id,
        name="staging",
        version_id=version.id,
    )
    routines = [
        ("Morning digest", {}),
        ("Paused", {"is_active": False}),
        ("Pinned version", {"pinned_version_id": version.id}),
        ("On staging", {"environment_id": staging.id}),
        ("Reviewed", {"approved_sources": {"reviewed": True}}),
    ]
    for name, fields in routines:
        db.add(
            AgentTrigger(
                organization_id=world.organization.id,
                agent_id=agent.id,
                created_by_user_id=world.owner.user_id,
                prompt="Summarize",
                interval_seconds=3600,
                next_fire_at=datetime.now(UTC),
                name=name,
                **{"is_active": True, **fields},
            )
        )
    await db.flush()

    report = await _run(db, world, dry_run=True)

    assert report.changes[0].routines == ["Morning digest"]
    assert report.changes[0].reviews == ["Reviewed"]
    assert report.changes[0].pinned == ["staging"]


async def test_bindings_that_move_only_in_the_draft_are_reported_and_moved(
    db: AsyncSession, world: World
) -> None:
    other = await _connection(db, world.organization, world.owner.user_id, None)
    agent = await _agent(db, world, [_freely(world)])
    draft = AgentSpec.model_validate(agent.draft_spec)
    extra = OrgMcpServerRef(connection_id=other.id, approval="none")
    await AgentRegistryService(db).save_draft(
        world.owner, agent.id, draft.model_copy(update={"mcp_servers": [*draft.mcp_servers, extra]})
    )
    await db.refresh(agent)

    report = await _run(db, world)

    assert report.changes[0].bindings == sorted([str(world.writes.id), str(other.id)])
    assert report.counts()["bindings"] == 2
    assert [b["approval"] for b in (await _published(db, agent)).spec["mcp_servers"]] == ["writes"]
    await db.refresh(agent)
    assert [b["approval"] for b in agent.draft_spec["mcp_servers"]] == ["writes", "writes"]


async def test_an_archived_agent_is_named_and_left_alone(db: AsyncSession, world: World) -> None:
    agent = await _agent(db, world, [_freely(world)])
    named_to_skip = await _agent(db, world, [_freely(world)])
    reads_only = await _agent(
        db, world, [OrgMcpServerRef(connection_id=world.reads.id, approval="none")]
    )
    for archived in (agent, named_to_skip, reads_only):
        archived.status = AgentStatus.ARCHIVED.value
    await db.flush()

    report = await _run(db, world, skip_agents=frozenset({named_to_skip.id}))

    assert [change.agent_id for change in report.changes] == [agent.id]
    assert report.changes[0].skipped == ARCHIVED
    await db.refresh(agent)
    assert agent.status == AgentStatus.ARCHIVED.value
    assert agent.draft_spec["mcp_servers"][0]["approval"] == "none"


@pytest.mark.parametrize("meanwhile", ["edited", "moved", "archived", "malformed"])
async def test_an_agent_changed_while_the_run_was_planning_is_read_again_under_its_lock(
    db: AsyncSession, world: World, monkeypatch: pytest.MonkeyPatch, meanwhile: str
) -> None:
    agent = await _agent(db, world, [_freely(world)], publish=False)
    acting = McpApprovalUpgradeService._acting

    async def edit_meanwhile(self, target, **kwargs):
        draft = AgentSpec.model_validate(target.draft_spec)
        if meanwhile == "edited":
            draft = draft.model_copy(update={"description": "Edited meanwhile"})
        if meanwhile == "moved":
            moved = draft.mcp_servers[0].model_copy(update={"approval": "writes"})
            draft = draft.model_copy(update={"mcp_servers": [moved]})
        await AgentRegistryService(db).save_draft(world.owner, target.id, draft)
        if meanwhile == "archived":
            target.status = AgentStatus.ARCHIVED.value
        if meanwhile == "malformed":
            target.draft_spec = {**target.draft_spec, "mcp_servers": "invalid"}
        await db.flush()
        return await acting(self, target, **kwargs)

    monkeypatch.setattr(McpApprovalUpgradeService, "_acting", edit_meanwhile)

    report = await _run(db, world)

    await db.refresh(agent)
    change = report.changes[0]
    if meanwhile == "edited":
        assert change.skipped is None
        assert agent.draft_spec["description"] == "Edited meanwhile"
        assert agent.draft_spec["mcp_servers"][0]["approval"] == "writes"
    elif meanwhile == "moved":
        assert change.skipped == "it changed meanwhile and has nothing left to move"
    elif meanwhile == "malformed":
        assert change.skipped == "invalid stored spec"
        assert agent.draft_spec["mcp_servers"] == "invalid"
    else:
        assert change.skipped == ARCHIVED


async def test_a_spec_publish_refuses_is_skipped_and_the_rest_still_move(
    db: AsyncSession, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    refused = await _agent(db, world, [_freely(world)])
    moved = await _agent(db, world, [_freely(world)])
    validate = AgentRegistryService.validate_spec

    async def refuse(self, ctx, spec, *, agent_id=None, **kwargs):
        if agent_id == refused.id:
            raise BadRequestError(message="The model profile is gone")
        return await validate(self, ctx, spec, agent_id=agent_id, **kwargs)

    monkeypatch.setattr(AgentRegistryService, "validate_spec", refuse)

    report = await _run(db, world)

    by_id = {change.agent_id: change for change in report.changes}
    assert by_id[refused.id].skipped == "The model profile is gone"
    assert (await _published(db, refused)).spec["mcp_servers"][0]["approval"] == "none"
    assert (await _published(db, moved)).spec["mcp_servers"][0]["approval"] == "writes"


async def test_the_audit_entry_counts_and_names_nothing(db: AsyncSession, world: World) -> None:
    await _agent(db, world, [_freely(world)])
    await _agent(db, world, [_freely(world)])

    await _run(db, world)

    rows = list(
        await db.scalars(
            select(AppAdminAuditLog).where(
                AppAdminAuditLog.action == "mcp.bindings_ask_before_writes",
                AppAdminAuditLog.organization_id == world.organization.id,
            )
        )
    )
    assert len(rows) == 1 and rows[0].actor_user_id is None
    assert rows[0].details == {
        "agents": 2,
        "versions": 2,
        "drafts": 0,
        "bindings": 2,
        "private_agents": 0,
        "routines": 0,
        "skipped": 0,
        "reason": "operator command",
    }
    assert str(world.writes.id) not in str(rows[0].details)


async def test_two_agents_on_one_server_read_its_tools_once(
    db: AsyncSession, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import mcp_approval_upgrade

    await _agent(db, world, [_freely(world)], publish=False)
    await _agent(db, world, [_freely(world)], publish=False)
    gone = OrgMcpServerRef(connection_id=uuid.uuid4(), approval="none")
    await _agent(db, world, [gone], publish=False)
    real = mcp_approval_upgrade.mcp_connection_repo.get_org_scoped_by_id
    lookup = AsyncMock(side_effect=real)
    monkeypatch.setattr(mcp_approval_upgrade.mcp_connection_repo, "get_org_scoped_by_id", lookup)

    report = await _run(db, world, dry_run=True)

    assert len(report.changes) == 3
    assert lookup.await_count == 2
