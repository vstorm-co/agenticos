"""Safety refusals count all bindings but name only configurations the caller may read."""

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import InUseError
from app.core.permissions import OrgRoleName
from app.db.models.agent import Agent, AgentStatus
from app.db.models.credential import ModelProfile
from app.db.models.resource_grant import Visibility
from app.db.models.skill import Skill
from app.db.models.skill_check import SkillCheck, SkillCheckAgent
from app.db.models.skill_version import SkillVersion
from app.repositories import (
    agent_environment_repo,
    agent_repo,
    credential_repo,
    resource_grant_repo,
    skill_check_repo,
    skill_version_repo,
)
from app.services import model_profile
from app.services.authz.types import Credential, Execution, Principal
from app.services.model_profile import ModelProfileService
from app.services.skill_check import SkillCheckService

pytestmark = [pytest.mark.anyio, pytest.mark.security]


@pytest.fixture
def references(monkeypatch: pytest.MonkeyPatch) -> tuple[Principal, Agent, Agent]:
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
    agents = [
        Agent(
            id=uuid4(),
            organization_id=ctx.organization_id,
            owner_user_id=owner,
            name=name,
            slug=name,
            status=AgentStatus.PUBLISHED,
            visibility=Visibility.ORG,
        )
        for owner, name in [(ctx.user_id, "own-agent"), (uuid4(), "hidden-binding")]
    ]
    monkeypatch.setattr(resource_grant_repo, "list_shared_ids", AsyncMock(return_value=[]))
    return (ctx, agents[0], agents[1])


@pytest.mark.parametrize("configuration", [False, True])
async def test_model_delete_refusal_preserves_total_without_disclosing_hidden_binding(
    monkeypatch: pytest.MonkeyPatch, references: tuple[Principal, Agent, Agent], configuration: bool
) -> None:
    ctx, own, hidden = references
    if configuration:
        hidden.owner_user_id = ctx.user_id
    profile = ModelProfile(id=uuid4(), organization_id=ctx.organization_id, label="Shared model")
    monkeypatch.setattr(model_profile, "hold_subject", AsyncMock())
    monkeypatch.setattr(credential_repo, "get_profile", AsyncMock(return_value=profile))
    monkeypatch.setattr(agent_repo, "naming_model_profile", AsyncMock(return_value=[own, hidden]))
    with pytest.raises(InUseError) as caught:
        await ModelProfileService(MagicMock(spec=AsyncSession)).delete_profile(ctx, profile.id)
    assert "used by 2 agents" in caught.value.message
    assert "own-agent" in caught.value.message
    assert ("hidden-binding" in caught.value.message) is configuration
    assert caught.value.details is not None
    assert caught.value.details["hidden_agents"] == (0 if configuration else 1)
    assert len(caught.value.details["agents"]) == (2 if configuration else 1)


@pytest.mark.parametrize("configuration", [False, True])
async def test_skill_line_drift_refusal_hides_private_agent_relations(
    monkeypatch: pytest.MonkeyPatch, references: tuple[Principal, Agent, Agent], configuration: bool
) -> None:
    ctx, own, hidden = references
    if configuration:
        hidden.owner_user_id = ctx.user_id
    base = SkillVersion(id=uuid4(), number=1)
    skill = Skill(
        id=uuid4(),
        organization_id=ctx.organization_id,
        name="Shared guidance",
        latest_version_id=base.id,
    )
    check = SkillCheck(id=uuid4(), base_version_id=base.id, agent_id=None, fork_id=None)
    rows = [SkillCheckAgent(agent_id=agent.id, agent_version=1) for agent in [own, hidden]]
    monkeypatch.setattr(skill_version_repo, "get_version", AsyncMock(return_value=base))
    monkeypatch.setattr(skill_check_repo, "list_agents", AsyncMock(return_value=rows))
    monkeypatch.setattr(agent_environment_repo, "served_mentioning", AsyncMock(return_value=[]))
    monkeypatch.setattr(agent_repo, "drafts_mentioning", AsyncMock(return_value=[]))
    monkeypatch.setattr(
        agent_repo, "get_many", AsyncMock(return_value={agent.id: agent for agent in [own, hidden]})
    )
    refusal = await SkillCheckService(MagicMock(spec=AsyncSession))._drift(ctx, skill, check)
    assert refusal is not None
    assert refusal.details is not None
    assert refusal.details["agents"] == ([own.name, hidden.name] if configuration else [own.name])
    assert refusal.details["hidden"] == (0 if configuration else 1)
