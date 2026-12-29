"""Mention pickers separate configuration bindings from independently runnable identities."""

from unittest.mock import AsyncMock, call, patch
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.spec import AgentSpec
from app.core.exceptions import NotFoundError
from app.core.permissions import OrgRoleName, Perm
from app.db.models.agent import Agent
from app.schemas.mention import Mentionable, MentionRef
from app.services.agent_registry import AgentRegistryService
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.mentions import MentionService

pytestmark = [pytest.mark.anyio, pytest.mark.security]


def _actor() -> Principal:
    return Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role=OrgRoleName.MEMBER.value,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


def _agent(ctx: Principal, name: str) -> Agent:
    return Agent(
        id=uuid4(),
        organization_id=ctx.organization_id,
        owner_user_id=ctx.user_id,
        name=name,
        slug=name.lower(),
        description=f"Public description of {name}",
        avatar_url="avatars/public-avatar.webp",
        avatar_color=3,
    )


async def test_configuration_mentions_refuse_before_loading_bindings(
    mock_db_session: AsyncSession,
) -> None:
    ctx, agent_id = _actor(), uuid4()
    with (
        patch.object(
            AgentRegistryService,
            "get",
            new=AsyncMock(side_effect=NotFoundError(message="Agent not found")),
        ),
        patch.object(MentionService, "_spec", new=AsyncMock()) as spec,
        patch.object(MentionService, "_offered", new=AsyncMock()) as offered,
        pytest.raises(NotFoundError, match="Agent not found"),
    ):
        await MentionService(mock_db_session).configuration_available(ctx, agent_id)
    spec.assert_not_awaited()
    offered.assert_not_awaited()


@pytest.mark.parametrize("draft", [False, True])
async def test_configuration_mentions_preserve_the_selected_spec_after_authorization(
    mock_db_session: AsyncSession, draft: bool
) -> None:
    ctx = _actor()
    agent = _agent(ctx, "Assistant")
    spec = AgentSpec(name="Selected draft" if draft else "Published version")
    item = Mentionable(kind="skill", id=str(uuid4()), name="Private bound skill")
    with (
        patch.object(AgentRegistryService, "get", new=AsyncMock(return_value=agent)) as authorize,
        patch.object(
            AgentRegistryService, "get_draft_spec", new=AsyncMock(return_value=(agent, spec))
        ) as draft_spec,
        patch.object(
            AgentRegistryService,
            "get_runnable_spec",
            new=AsyncMock(return_value=(agent, spec, None)),
        ) as published_spec,
        patch.object(MentionService, "_offered", new=AsyncMock(return_value=[item])) as offered,
    ):
        result = await MentionService(mock_db_session).configuration_available(
            ctx, agent.id, draft=draft
        )
    assert result == [item]
    authorize.assert_awaited_once_with(ctx, agent.id)
    offered.assert_awaited_once_with(ctx, spec)
    if draft:
        draft_spec.assert_awaited_once_with(ctx, agent.id)
        published_spec.assert_not_awaited()
    else:
        published_spec.assert_awaited_once_with(ctx, agent.id)
        draft_spec.assert_not_awaited()


async def test_chat_mentions_refuse_a_non_runnable_agent_before_loading_its_spec(
    mock_db_session: AsyncSession,
) -> None:
    ctx, agent_id = _actor(), uuid4()
    with (
        patch.object(
            AgentRegistryService,
            "get",
            new=AsyncMock(side_effect=NotFoundError(message="Agent not found")),
        ) as authorize,
        patch.object(MentionService, "_spec", new=AsyncMock()) as spec,
        patch.object(
            AgentRegistryService, "may_view_configuration", new=AsyncMock()
        ) as configuration,
        pytest.raises(NotFoundError, match="Agent not found"),
    ):
        await MentionService(mock_db_session).chat_available(ctx, agent_id)
    authorize.assert_awaited_once_with(ctx, agent_id, perm=Perm.AGENTS_RUN)
    spec.assert_not_awaited()
    configuration.assert_not_awaited()


async def test_configuration_readers_keep_the_full_authorized_chat_mention_catalog(
    mock_db_session: AsyncSession,
) -> None:
    ctx = _actor()
    agent = _agent(ctx, "Assistant")
    spec = AgentSpec(name=agent.name)
    catalog = [
        Mentionable(kind="skill", id=str(uuid4()), name="Bound private skill"),
        Mentionable(kind="agent", id="inline:Specialist", name="Inline specialist"),
    ]
    with (
        patch.object(AgentRegistryService, "get", new=AsyncMock(return_value=agent)) as authorize,
        patch.object(
            AgentRegistryService,
            "get_runnable_spec",
            new=AsyncMock(return_value=(agent, spec, None)),
        ),
        patch.object(MentionService, "_offered", new=AsyncMock(return_value=catalog)),
        patch.object(
            AgentRegistryService, "may_view_configuration", new=AsyncMock(return_value=True)
        ),
    ):
        result = await MentionService(mock_db_session).chat_available(ctx, agent.id)
    assert result == catalog
    authorize.assert_awaited_once_with(ctx, agent.id, perm=Perm.AGENTS_RUN)


async def test_chat_only_mentions_hide_bindings_and_rebuild_independently_runnable_public_agents(
    mock_db_session: AsyncSession,
) -> None:
    ctx = _actor()
    agent, delegate = _agent(ctx, "Assistant"), _agent(ctx, "Reviewer")
    hidden_id = uuid4()
    spec = AgentSpec(name=agent.name)
    conversation = Mentionable(kind="conversation", id=str(uuid4()), name="Authorized topic")
    catalog = [
        conversation,
        Mentionable(kind="mcp", id="private", name="Private connection", host="private.example"),
        Mentionable(kind="skill", id=str(uuid4()), name="Private skill"),
        Mentionable(kind="context", id=str(uuid4()), name="Private context"),
        Mentionable(kind="collection", id=str(uuid4()), name="Private collection"),
        Mentionable(kind="capability", id="private", name="Private capability"),
        Mentionable(kind="agent", id="inline:Private", name="Inline binding"),
        Mentionable(kind="agent", id=str(hidden_id), name="Hidden delegate"),
        Mentionable(
            kind="agent",
            id=str(delegate.id),
            name="Private binding label",
            detail="Private binding detail",
        ),
    ]
    with (
        patch.object(
            AgentRegistryService,
            "get",
            new=AsyncMock(side_effect=[agent, NotFoundError(message="Agent not found"), delegate]),
        ) as authorize,
        patch.object(
            AgentRegistryService,
            "get_runnable_spec",
            new=AsyncMock(return_value=(agent, spec, None)),
        ),
        patch.object(MentionService, "_offered", new=AsyncMock(return_value=catalog)),
        patch.object(
            AgentRegistryService, "may_view_configuration", new=AsyncMock(return_value=False)
        ),
    ):
        result = await MentionService(mock_db_session).chat_available(ctx, agent.id)
    assert result == [
        conversation,
        Mentionable(
            kind="agent",
            id=str(delegate.id),
            name=delegate.name,
            detail=delegate.description,
            slug=delegate.slug,
            has_avatar=delegate.has_avatar,
            avatar_color=delegate.avatar_color,
        ),
    ]
    assert "Private" not in " ".join(item.model_dump_json() for item in result)
    assert authorize.await_args_list == [
        call(ctx, agent.id, perm=Perm.AGENTS_RUN),
        call(ctx, hidden_id, perm=Perm.AGENTS_RUN),
        call(ctx, delegate.id, perm=Perm.AGENTS_RUN),
    ]


@pytest.mark.parametrize("configuration_access", [False, True])
@pytest.mark.parametrize("include_conversation", [False, True])
async def test_submitted_mentions_respect_chat_configuration_access(
    mock_db_session: AsyncSession, configuration_access: bool, include_conversation: bool
) -> None:
    ctx = _actor()
    agent = _agent(ctx, "Assistant")
    spec = AgentSpec(name=agent.name, capabilities=[{"id": "web_research"}])
    conversation = Mentionable(kind="conversation", id=str(uuid4()), name="Authorized topic")
    private = [
        Mentionable(kind="capability", id="web_research", name="Private research binding"),
        Mentionable(kind="mcp", id="personal:notion", name="Private personal binding"),
        Mentionable(kind="mcp", id="platform", name="Private platform binding"),
    ]
    public = [conversation] if include_conversation else []
    catalog = [*public, *private]
    with (
        patch.object(AgentRegistryService, "get", new=AsyncMock(return_value=agent)),
        patch.object(
            AgentRegistryService,
            "get_runnable_spec",
            new=AsyncMock(return_value=(agent, spec, None)),
        ),
        patch.object(MentionService, "_offered", new=AsyncMock(return_value=catalog)),
        patch.object(
            AgentRegistryService,
            "may_view_configuration",
            new=AsyncMock(return_value=configuration_access),
        ),
    ):
        resolved = await MentionService(mock_db_session).resolve(
            ctx, agent.id, [MentionRef(kind=item.kind, id=item.id) for item in catalog]
        )
    assert resolved.mentions == (catalog if configuration_access else public)
    if not configuration_access and not include_conversation:
        assert resolved.note is None
    else:
        assert resolved.note is not None
        assert ("Private" in resolved.note) is configuration_access


async def test_draft_mentions_keep_authorized_builder_bindings(
    mock_db_session: AsyncSession,
) -> None:
    ctx = _actor()
    agent = _agent(ctx, "Assistant")
    spec = AgentSpec(name=agent.name, capabilities=[{"id": "web_research"}])
    item = Mentionable(kind="capability", id="web_research", name="Draft research")
    with (
        patch.object(
            AgentRegistryService, "get_draft_spec", new=AsyncMock(return_value=(agent, spec))
        ),
        patch.object(MentionService, "_offered", new=AsyncMock(return_value=[item])),
        patch.object(AgentRegistryService, "get", new=AsyncMock()) as chat_lookup,
    ):
        resolved = await MentionService(mock_db_session).resolve(
            ctx, agent.id, [MentionRef(kind=item.kind, id=item.id)], draft=True
        )
    assert resolved.mentions == [item]
    chat_lookup.assert_not_awaited()
