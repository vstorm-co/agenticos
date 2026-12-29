"""Using a shared agent must not disclose its stored configuration."""

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.agents.spec import CapabilityBindingSpec
from app.core.exceptions import NotFoundError
from app.core.permissions import OrgRoleName, Perm
from app.db.models.agent import Agent, AgentKind, AgentStatus, AgentVersion
from app.db.models.resource_grant import GrantLevel, Visibility
from app.repositories import agent_repo, resource_grant_repo
from app.services.agent_registry import AgentRegistryService
from app.services.authz.types import Credential, Execution, Principal

pytestmark = [pytest.mark.anyio, pytest.mark.security]


def _caller() -> Principal:
    return Principal(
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


def _agent(ctx: Principal, visibility: Visibility) -> Agent:
    return Agent(
        id=uuid4(),
        organization_id=ctx.organization_id,
        owner_user_id=uuid4(),
        name="Private instructions",
        slug="private-instructions",
        visibility=visibility,
        kind=AgentKind.AGENT,
        status=AgentStatus.PUBLISHED,
        categories=[],
        tags=[],
        avatar_url=None,
        avatar_color=None,
        draft_spec={"name": "Private instructions", "instructions": "Hidden instructions"},
    )


@pytest.mark.parametrize("visibility", [Visibility.ORG, Visibility.PRIVATE])
async def test_chat_access_does_not_authorize_configuration(
    monkeypatch: pytest.MonkeyPatch, visibility: Visibility
) -> None:
    ctx = _caller()
    agent = _agent(ctx, visibility)
    monkeypatch.setattr(agent_repo, "get", AsyncMock(return_value=agent))
    monkeypatch.setattr(
        resource_grant_repo, "get_level", AsyncMock(return_value=GrantLevel.USE_ONLY)
    )
    with pytest.raises(NotFoundError):
        await AgentRegistryService(MagicMock()).get(ctx, agent.id)


@pytest.mark.parametrize("role", list(OrgRoleName))
async def test_only_authoring_roles_read_org_configuration_by_default(
    monkeypatch: pytest.MonkeyPatch, role: OrgRoleName
) -> None:
    ctx = _caller()
    ctx = Principal(
        user_id=ctx.user_id,
        organization_id=ctx.organization_id,
        active_member_role=role,
        credential=Credential.SESSION,
        execution=Execution.REQUEST,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        account_is_app_admin=False,
    )
    agent = _agent(ctx, Visibility.ORG)
    monkeypatch.setattr(resource_grant_repo, "get_level", AsyncMock(return_value=None))
    allowed = await AgentRegistryService(MagicMock()).may_view_configuration(ctx, agent)
    assert allowed is (role in {OrgRoleName.OWNER, OrgRoleName.ADMIN, OrgRoleName.BUILDER})


@pytest.mark.parametrize(
    "level, configuration, runnable",
    [
        (GrantLevel.READ, True, False),
        (GrantLevel.USE_ONLY, False, True),
        (GrantLevel.USE, True, True),
        (GrantLevel.EDIT, True, True),
        (None, False, False),
    ],
)
async def test_agent_sharing_separates_configuration_from_chat(
    monkeypatch: pytest.MonkeyPatch, level: GrantLevel | None, configuration: bool, runnable: bool
) -> None:
    ctx = _caller()
    agent = _agent(ctx, Visibility.PRIVATE)
    monkeypatch.setattr(resource_grant_repo, "get_level", AsyncMock(return_value=level))
    registry = AgentRegistryService(MagicMock())
    assert await registry.may_view_configuration(ctx, agent) is configuration
    assert await registry.may_run(ctx, agent) is runnable


async def test_public_card_does_not_serialize_configuration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx = _caller()
    agent = _agent(ctx, Visibility.ORG)
    agent.current_version_id = uuid4()
    monkeypatch.setattr(
        "app.services.agent_registry.organization_assistant_repo.for_agent",
        AsyncMock(return_value=None),
    )
    monkeypatch.setattr(agent_repo, "get", AsyncMock(return_value=agent))
    monkeypatch.setattr(
        agent_repo,
        "published_starters",
        AsyncMock(return_value={agent.current_version_id: ["Help me"]}),
    )
    hidden = CapabilityBindingSpec.model_validate(
        {"id": "drafts", "tool_overrides": {"write_draft": {"ui_visibility": "private"}}}
    )
    monkeypatch.setattr(
        agent_repo,
        "published_bindings",
        AsyncMock(return_value={agent.current_version_id: [hidden]}),
    )
    monkeypatch.setattr(resource_grant_repo, "get_level", AsyncMock(return_value=None))
    from app.repositories import organization_assistant_repo

    monkeypatch.setattr(organization_assistant_repo, "for_agent", AsyncMock(return_value=None))
    monkeypatch.setattr(
        agent_repo,
        "get_version",
        AsyncMock(return_value=AgentVersion(id=agent.current_version_id, version=7)),
    )
    card = await AgentRegistryService(MagicMock()).card(ctx, agent.id)
    assert card.current_version == 7
    payload = card.model_dump(mode="json")
    assert payload["name"] == agent.name and payload["starters"] == ["Help me"]
    assert payload["can_run"] is True and payload["can_view_configuration"] is False
    assert payload["hides_tool_calls"] is True
    assert set(payload) == {
        "id",
        "slug",
        "name",
        "description",
        "status",
        "has_avatar",
        "avatar_color",
        "categories",
        "tags",
        "can_run",
        "can_view_configuration",
        "hides_tool_calls",
        "kind",
        "current_version_id",
        "current_version",
        "can_edit",
        "can_publish",
        "starters",
    }
    assert "Hidden instructions" not in card.model_dump_json()


async def test_unpublished_public_card_has_no_published_version(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx = _caller()
    agent = _agent(ctx, Visibility.ORG)
    agent.status = AgentStatus.DRAFT
    agent.current_version_id = None
    monkeypatch.setattr(
        "app.services.agent_registry.organization_assistant_repo.for_agent",
        AsyncMock(return_value=None),
    )
    monkeypatch.setattr(agent_repo, "get", AsyncMock(return_value=agent))
    monkeypatch.setattr(agent_repo, "published_starters", AsyncMock(return_value={}))
    monkeypatch.setattr(resource_grant_repo, "get_level", AsyncMock(return_value=None))
    from app.repositories import organization_assistant_repo

    monkeypatch.setattr(organization_assistant_repo, "for_agent", AsyncMock(return_value=None))
    version = AsyncMock()
    monkeypatch.setattr(agent_repo, "get_version", version)
    card = await AgentRegistryService(MagicMock()).card(ctx, agent.id)
    assert card.current_version_id is None and card.current_version is None
    assert card.starters == [] and card.hides_tool_calls is False
    version.assert_not_awaited()


async def test_archived_public_card_is_hidden_from_chat_only_callers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx = _caller()
    agent = _agent(ctx, Visibility.ORG)
    agent.status = AgentStatus.ARCHIVED
    monkeypatch.setattr(agent_repo, "get", AsyncMock(return_value=agent))
    monkeypatch.setattr(resource_grant_repo, "get_level", AsyncMock(return_value=None))
    from app.repositories import organization_assistant_repo

    monkeypatch.setattr(organization_assistant_repo, "for_agent", AsyncMock(return_value=None))
    with pytest.raises(NotFoundError):
        await AgentRegistryService(MagicMock()).card(ctx, agent.id)


@pytest.mark.parametrize("no_subject", [False, True])
async def test_configuration_never_crosses_tenants_or_uses_subjectless_authority(
    monkeypatch: pytest.MonkeyPatch, no_subject: bool
) -> None:
    ctx = _caller()
    agent = _agent(ctx, Visibility.ORG)
    ctx = Principal(
        user_id=None if no_subject else ctx.user_id,
        organization_id=ctx.organization_id if no_subject else uuid4(),
        active_member_role=OrgRoleName.OWNER,
        credential=Credential.SESSION,
        execution=Execution.REQUEST,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        account_is_app_admin=False,
    )
    lookup = AsyncMock(return_value=GrantLevel.EDIT)
    monkeypatch.setattr(resource_grant_repo, "get_level", lookup)
    assert not await AgentRegistryService(MagicMock()).may_view_configuration(ctx, agent)
    lookup.assert_not_awaited()


async def test_chat_key_cannot_read_configuration_even_for_admin_issuer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx = _caller()
    ctx = Principal(
        user_id=ctx.user_id,
        organization_id=ctx.organization_id,
        active_member_role=OrgRoleName.OWNER,
        api_key_id=uuid4(),
        key_scopes=frozenset({Perm.AGENTS_VIEW, Perm.AGENTS_RUN}),
        credential=Credential.API_KEY,
        execution=Execution.REQUEST,
        impersonator_id=None,
        deployment_admin_granted=False,
        account_is_app_admin=False,
    )
    agent = _agent(ctx, Visibility.ORG)
    monkeypatch.setattr(resource_grant_repo, "get_level", AsyncMock(return_value=GrantLevel.EDIT))
    registry = AgentRegistryService(MagicMock())
    assert await registry.may_run(ctx, agent)
    assert not await registry.may_view_configuration(ctx, agent)
