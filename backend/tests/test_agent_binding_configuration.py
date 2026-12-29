"""Resource usage must not reveal a chat-only agent's configuration."""

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import OrgRoleName
from app.db.models.agent import Agent, AgentStatus
from app.db.models.resource_grant import Visibility
from app.db.models.skill import Skill
from app.repositories import (
    agent_environment_repo,
    agent_repo,
    resource_grant_repo,
    skill_check_repo,
    skill_repo,
    skill_usage_repo,
    skill_version_repo,
)
from app.services import proposal_reach, resource_usage
from app.services.authz.types import Credential, Execution, Principal
from app.services.skill_agents import SkillAgentService

pytestmark = [pytest.mark.anyio, pytest.mark.security]


@pytest.fixture
def binding_rows(monkeypatch: pytest.MonkeyPatch) -> tuple[Principal, Agent, Skill]:
    ctx = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role=OrgRoleName.MEMBER,
        credential=Credential.SESSION,
        execution=Execution.REQUEST,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        account_is_app_admin=False,
    )
    skill = Skill(
        id=uuid4(),
        organization_id=ctx.organization_id,
        owner_user_id=ctx.user_id,
        name="shared-guidance",
        description="Shared instructions",
        visibility=Visibility.ORG,
        version=1,
        latest_version_id=uuid4(),
    )
    agent = Agent(
        id=uuid4(),
        organization_id=ctx.organization_id,
        owner_user_id=uuid4(),
        name="Shared chat",
        slug="shared-chat",
        status=AgentStatus.PUBLISHED,
        visibility=Visibility.ORG,
        draft_spec={
            "name": "Shared chat",
            "capabilities": [
                {
                    "id": "subagents",
                    "config": {
                        "inline": [
                            {
                                "name": "private-specialist",
                                "description": "Internal specialist",
                                "instructions": "Private instructions",
                                "skill_ids": [str(skill.id)],
                            }
                        ]
                    },
                }
            ],
        },
    )
    for repository, name, value in [
        (skill_repo, "get", skill),
        (agent_repo, "drafts_mentioning", [agent]),
        (agent_repo, "get_many", {agent.id: agent}),
        (agent_repo, "list_live", [agent]),
        (agent_environment_repo, "served", []),
        (agent_environment_repo, "served_mentioning", []),
        (resource_grant_repo, "list_shared_ids", []),
        (skill_version_repo, "get_by_numbers", {}),
        (skill_version_repo, "count_versions", {}),
        (skill_version_repo, "get_versions", {}),
        (skill_check_repo, "checked_versions", []),
        (skill_usage_repo, "answered_versions", []),
    ]:
        monkeypatch.setattr(repository, name, AsyncMock(return_value=value))
    return (ctx, agent, skill)


@pytest.mark.parametrize("configuration", [False, True])
async def test_skill_agent_details_require_configuration_not_discovery(
    binding_rows: tuple[Principal, Agent, Skill], configuration: bool
) -> None:
    ctx, agent, skill = binding_rows
    if configuration:
        agent.owner_user_id = ctx.user_id
    result = await SkillAgentService(MagicMock(spec=AsyncSession)).agents(ctx, skill.id)
    if configuration:
        assert len(result.items) == 1
        assert result.items[0].via_specialist == "private-specialist"
        assert result.items[0].binding.version.id == skill.latest_version_id
        assert result.hidden == 0
    else:
        assert result.items == []
        assert result.hidden == 1
        assert "private-specialist" not in result.model_dump_json()


@pytest.mark.parametrize("configuration", [False, True])
async def test_skill_sections_hide_draft_bindings_without_configuration(
    binding_rows: tuple[Principal, Agent, Skill], configuration: bool
) -> None:
    ctx, agent, skill = binding_rows
    if configuration:
        agent.owner_user_id = ctx.user_id
    result = await resource_usage.skill_bindings(
        MagicMock(spec=AsyncSession), ctx, skill_ids=[skill.id]
    )
    assert result.drafting == ({agent.id: frozenset({skill.id})} if configuration else {})
    assert set(result.agents) == ({agent.id} if configuration else set())


@pytest.mark.parametrize("configuration", [False, True])
@pytest.mark.parametrize("source", ["draft", "mcp"])
async def test_resource_cards_hide_binding_relationships_without_configuration(
    binding_rows: tuple[Principal, Agent, Skill],
    configuration: bool,
    source: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx, agent, skill = binding_rows
    if configuration:
        agent.owner_user_id = ctx.user_id
    db = MagicMock(spec=AsyncSession)
    if source == "mcp":
        monkeypatch.setattr(
            agent_repo, "binding_mcp_connections", AsyncMock(return_value={skill.id: [agent]})
        )
        result = await resource_usage.agents_using_mcp(db, ctx, [skill.id])
    else:
        result = await resource_usage.agents_drafting_skills(db, ctx, skill_ids=[skill.id])
    assert [item.id for item in result[skill.id]] == ([agent.id] if configuration else [])


@pytest.mark.parametrize("configuration", [False, True])
@pytest.mark.parametrize("action", ["delete", "archive_fork"])
async def test_in_use_refusals_keep_counts_without_disclosing_bindings(
    binding_rows: tuple[Principal, Agent, Skill],
    configuration: bool,
    action: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.exceptions import InUseError
    from app.db.models.skill_version import SkillFork
    from app.services.skill_versions import SkillVersionService
    from app.services.skills import SkillService

    ctx, agent, skill = binding_rows
    if configuration:
        agent.owner_user_id = ctx.user_id
    fork = SkillFork(
        id=uuid4(),
        skill_id=skill.id,
        organization_id=ctx.organization_id,
        name="private-branch",
        base_version_id=uuid4(),
        archived_at=None,
    )
    agent.draft_spec = {
        "name": agent.name,
        "skill_ids": [str(skill.id)],
        "skill_bindings": [{"skill_id": str(skill.id), "fork_id": str(fork.id)}],
    }
    monkeypatch.setattr(skill_version_repo, "get_fork", AsyncMock(return_value=fork))
    monkeypatch.setattr(skill_repo, "lock", AsyncMock())
    monkeypatch.setattr(skill_repo, "lock_for_delete", AsyncMock())
    db = MagicMock(spec=AsyncSession)
    with pytest.raises(InUseError) as refusal:
        if action == "delete":
            await SkillService(db).delete(ctx, skill.id)
        else:
            await SkillVersionService(db).archive_fork(ctx, skill.id, fork.id)
    assert refusal.value.details is not None
    assert refusal.value.details["hidden"] == (0 if configuration else 1)
    assert refusal.value.details["agents"] == (
        [{"id": agent.id, "name": agent.name}] if configuration else []
    )
    if not configuration:
        assert agent.name not in refusal.value.message


async def test_return_to_main_hides_refused_agents_without_configuration(
    binding_rows: tuple[Principal, Agent, Skill], monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.db.models.skill_version import SkillFork
    from app.schemas.skill_version import ReturnToMain
    from app.services.skill_catch_up import SkillCatchUpService

    ctx, agent, skill = binding_rows
    fork = SkillFork(
        id=uuid4(),
        skill_id=skill.id,
        organization_id=ctx.organization_id,
        name="private-branch",
        base_version_id=uuid4(),
        archived_at=None,
    )
    agent.draft_spec = {
        "name": agent.name,
        "skill_ids": [str(skill.id)],
        "skill_bindings": [{"skill_id": str(skill.id), "fork_id": str(fork.id)}],
    }
    monkeypatch.setattr(skill_repo, "lock", AsyncMock())
    monkeypatch.setattr(skill_version_repo, "hold_forks", AsyncMock(return_value={fork.id: fork}))
    monkeypatch.setattr(agent_repo, "get", AsyncMock(return_value=agent))
    monkeypatch.setattr(resource_grant_repo, "get_level", AsyncMock(return_value=None))
    result = await SkillCatchUpService(MagicMock(spec=AsyncSession)).return_to_main(
        ctx, skill.id, fork.id, ReturnToMain()
    )
    assert result.agents == []
    assert result.hidden == 1 and result.remaining == 1 and (not result.archived)


@pytest.mark.parametrize("configuration", [False, True])
async def test_usage_version_details_require_configuration(
    binding_rows: tuple[Principal, Agent, Skill],
    configuration: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services.skills import SkillService

    original, agent, skill = binding_rows
    ctx = Principal(
        user_id=original.user_id,
        organization_id=original.organization_id,
        active_member_role=OrgRoleName.OPERATOR,
        credential=Credential.SESSION,
        execution=Execution.REQUEST,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        account_is_app_admin=False,
    )
    if configuration:
        agent.owner_user_id = ctx.user_id
    monkeypatch.setattr(
        skill_usage_repo,
        "usage_by_agent",
        AsyncMock(return_value=[skill_usage_repo.AgentUsage(agent.id, 2, 0, 0, None)]),
    )
    versions = AsyncMock(return_value=[])
    monkeypatch.setattr(skill_usage_repo, "usage_by_version", versions)
    monkeypatch.setattr(skill_usage_repo, "usage_by_day", AsyncMock(return_value=[]))
    result = await SkillService(MagicMock(spec=AsyncSession)).usage(ctx, skill.id, days=30)
    assert [item.agent_id for item in result.agents] == ([agent.id] if configuration else [])
    assert result.hidden_agents == (0 if configuration else 1)
    assert result.hidden_loads == (0 if configuration else 2)
    assert versions.call_args.kwargs["agent_ids"] == ([agent.id] if configuration else [])


@pytest.mark.parametrize("configuration", [False, True])
async def test_behind_main_hides_private_pinned_versions(
    binding_rows: tuple[Principal, Agent, Skill],
    configuration: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.db.models.agent import AgentVersion
    from app.db.models.agent_environment import AgentEnvironment
    from app.db.models.skill_version import SkillVersion
    from app.services.skill_catch_up import SkillCatchUpService

    ctx, agent, skill = binding_rows
    if configuration:
        agent.owner_user_id = ctx.user_id
    skill.version = 2
    spec = {
        "name": agent.name,
        "skill_ids": [str(skill.id)],
        "skill_bindings": [{"skill_id": str(skill.id), "version": 1}],
    }
    environment = AgentEnvironment(agent_id=agent.id, is_default=True)
    version = AgentVersion(id=uuid4(), agent_id=agent.id, version=1, spec=spec)
    pinned = SkillVersion(id=uuid4(), skill_id=skill.id, number=1)
    monkeypatch.setattr(
        agent_environment_repo, "served", AsyncMock(return_value=[(environment, version)])
    )
    monkeypatch.setattr(skill_repo, "get_many", AsyncMock(return_value={skill.id: skill}))
    monkeypatch.setattr(
        skill_version_repo, "main_digests", AsyncMock(return_value=[(1, "old"), (2, "new")])
    )
    monkeypatch.setattr(skill_version_repo, "get_by_numbers", AsyncMock(return_value={1: pinned}))
    result = await SkillCatchUpService(MagicMock(spec=AsyncSession)).behind_main(ctx)
    assert [item.agent.id for item in result.items if item.agent] == (
        [agent.id] if configuration else []
    )
    assert result.hidden == (0 if configuration else 1)


@pytest.mark.parametrize("configuration", [False, True])
async def test_proposal_reach_hides_current_agent_relationships(
    binding_rows: tuple[Principal, Agent, Skill], configuration: bool
) -> None:
    ctx, agent, _skill = binding_rows
    if configuration:
        agent.owner_user_id = ctx.user_id
    shown, hidden = await proposal_reach.reached(
        MagicMock(spec=AsyncSession),
        ctx,
        [proposal_reach.Reach(agent=agent, environments=[], runs_now=[], at_promotion=[])],
    )
    assert [item.id for item in shown] == ([agent.id] if configuration else [])
    assert hidden == (0 if configuration else 1)
