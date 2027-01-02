"""A personal chat choice runs the shipped starter without publishing that choice."""

import asyncio
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.agents.spec import AgentSpec
from app.core.exceptions import AuthorizationError, BadRequestError, NotFoundError
from app.core.permissions import OrgRoleName
from app.db.models.agent import AgentVersion
from app.db.models.credential import ModelProfile
from app.db.models.organization import OrganizationMember
from app.db.models.resource_grant import Visibility
from app.db.models.skill import Skill
from app.db.models.user import User
from app.services.agent_registry import AgentRegistryService
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.eval_suite import EvalSuiteService
from app.services.model_profile import ModelProfileService
from app.services.sandbox_connection import SandboxConnectionService
from app.services.shipped_agents import ShippedAgentService
from app.services.subscription_accounts import SubscriptionAccountService
from tests.integration.test_bootstrap_starters import _owner

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def no_sandbox(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        SandboxConnectionService, "ensure_local_connection", AsyncMock(return_value=None)
    )
    monkeypatch.setattr(SandboxConnectionService, "can_provide", AsyncMock(return_value=False))


async def _profile(db: AsyncSession, ctx: Principal) -> ModelProfile:
    profile = ModelProfile(
        organization_id=ctx.organization_id,
        label="My subscription",
        provider="subscription_accounts",
        model="account-test/gpt-6.2-astra",
        runs_without_key=True,
    )
    db.add(profile)
    await db.flush()
    return profile


def _gateway(
    monkeypatch: pytest.MonkeyPatch, profile: ModelProfile, *, available: bool = True
) -> None:
    monkeypatch.setattr(
        ModelProfileService,
        "resolve",
        AsyncMock(return_value=SimpleNamespace(provider=profile.provider, model=profile.model)),
    )
    monkeypatch.setattr(
        SubscriptionAccountService,
        "models",
        AsyncMock(return_value=[profile.model] if available else []),
    )


async def test_selected_personal_model_publishes_only_canonical_baseline_once(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = await _owner(db)
    shipped = ShippedAgentService(db)
    starter = await shipped.starter(ctx)
    registry = AgentRegistryService(db)
    edited = AgentSpec.model_validate(starter.draft_spec).model_copy(
        update={"instructions": "Unpublished manual instructions must never execute"}
    )
    await registry.save_draft(ctx, starter.id, edited)
    draft = deepcopy(starter.draft_spec)
    profile = await _profile(db, ctx)
    _gateway(monkeypatch, profile)
    evaluations = AsyncMock()
    monkeypatch.setattr(EvalSuiteService, "version_published", evaluations)

    assert await registry.publish_starter_for_model(ctx, starter.id, profile.id)
    assert starter.current_version_id is not None
    first = starter.current_version_id
    version = await db.get(AgentVersion, first)
    assert version is not None
    published = AgentSpec.model_validate(version.spec)
    canonical = await shipped.canonical_starter_spec(ctx)
    assert published == canonical
    assert published.model_profile_id is None
    assert str(profile.id) not in str(version.spec)
    assert profile.model not in str(version.spec)
    assert starter.draft_spec == draft
    evaluations.assert_not_awaited()
    assert await registry.publish_starter_for_model(ctx, starter.id, profile.id)
    assert starter.current_version_id == first
    versions = await db.scalars(select(AgentVersion).where(AgentVersion.agent_id == starter.id))
    assert len(versions.all()) == 1
    assert await shipped.setup_candidate(ctx, starter.id) is starter
    with pytest.raises(BadRequestError, match="cannot be published"):
        await registry.publish(ctx, starter.id)


@pytest.mark.security
async def test_run_only_member_can_bootstrap_without_triggering_publication_evaluations(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = await _owner(db)
    starter = await ShippedAgentService(db).starter(owner)
    member = User(email=f"{uuid4()}@example.com", hashed_password="x", is_active=True)
    db.add(member)
    await db.flush()
    db.add(
        OrganizationMember(organization_id=owner.organization_id, user_id=member.id, role="member")
    )
    await db.flush()
    ctx = Principal(
        active_member_role=OrgRoleName.MEMBER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.NONE
        if Execution.REQUEST in (Execution.JOB, Execution.TRIGGER_FIRE, Execution.WORKFLOW_DISPATCH)
        else Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        user_id=member.id,
        organization_id=owner.organization_id,
    )
    profile = await _profile(db, ctx)
    _gateway(monkeypatch, profile)
    evaluations = AsyncMock()
    monkeypatch.setattr(EvalSuiteService, "version_published", evaluations)
    assert await AgentRegistryService(db).publish_starter_for_model(ctx, starter.id, profile.id)
    evaluations.assert_not_awaited()


@pytest.mark.security
async def test_a_subscription_model_unavailable_to_caller_cannot_publish(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = await _owner(db)
    starter = await ShippedAgentService(db).starter(ctx)
    profile = await _profile(db, ctx)
    _gateway(monkeypatch, profile, available=False)
    with pytest.raises(BadRequestError, match="own connected subscription"):
        await AgentRegistryService(db).publish_starter_for_model(ctx, starter.id, profile.id)
    assert starter.current_version_id is None


@pytest.mark.security
async def test_foreign_model_and_arbitrary_draft_never_gain_a_version(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = await _owner(db)
    starter = await ShippedAgentService(db).starter(ctx)
    foreign = await _owner(db)
    profile = await _profile(db, foreign)
    _gateway(monkeypatch, profile)
    registry = AgentRegistryService(db)
    with pytest.raises(BadRequestError):
        await registry.publish_starter_for_model(ctx, starter.id, profile.id)
    assert starter.current_version_id is None
    ordinary = await registry.create(ctx, AgentSpec(name="Ordinary draft"), choose_model=False)
    assert not await registry.publish_starter_for_model(ctx, ordinary.id, profile.id)
    assert ordinary.current_version_id is None


async def test_simultaneous_first_choices_share_one_model_independent_version(
    db: AsyncSession, engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = await _owner(db)
    starter = await ShippedAgentService(db).starter(ctx)
    profile = await _profile(db, ctx)
    _gateway(monkeypatch, profile)
    agent_id, profile_id = starter.id, profile.id
    await db.commit()
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def bootstrap() -> bool:
        async with factory.begin() as session:
            return await AgentRegistryService(session).publish_starter_for_model(
                ctx, agent_id, profile_id
            )

    assert await asyncio.gather(bootstrap(), bootstrap()) == [True, True]
    async with factory() as session:
        versions = await session.scalars(
            select(AgentVersion).where(AgentVersion.agent_id == agent_id)
        )
        assert len(versions.all()) == 1


@pytest.mark.security
async def test_member_model_choice_never_rewrites_baseline_when_bundled_skill_becomes_private(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = await _owner(db)
    shipped = ShippedAgentService(db)
    starter = await shipped.starter(owner)
    profile = await _profile(db, owner)
    _gateway(monkeypatch, profile)
    registry = AgentRegistryService(db)
    assert await registry.publish_starter_for_model(owner, starter.id, profile.id)
    version_id = starter.current_version_id
    version = await db.get(AgentVersion, version_id)
    assert version is not None
    original = deepcopy(version.spec)
    spec = AgentSpec.model_validate(original)
    assert spec.skill_ids
    skill = await db.get(Skill, spec.skill_ids[0])
    assert skill is not None
    skill.visibility = Visibility.PRIVATE
    await db.flush()
    member = User(email=f"{uuid4()}@example.com", hashed_password="x", is_active=True)
    db.add(member)
    await db.flush()
    db.add(
        OrganizationMember(organization_id=owner.organization_id, user_id=member.id, role="member")
    )
    await db.flush()
    ctx = Principal(
        active_member_role=OrgRoleName.MEMBER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.NONE
        if Execution.REQUEST in (Execution.JOB, Execution.TRIGGER_FIRE, Execution.WORKFLOW_DISPATCH)
        else Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        user_id=member.id,
        organization_id=owner.organization_id,
    )
    with pytest.raises(BadRequestError):
        await registry.publish_starter_for_model(ctx, starter.id, profile.id)
    assert starter.current_version_id == version_id
    assert version.spec == original


@pytest.mark.security
async def test_signed_in_session_and_live_starter_are_required(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = await _owner(db)
    profile = await _profile(db, ctx)
    _gateway(monkeypatch, profile)
    registry = AgentRegistryService(db)
    assert not await registry.publish_starter_for_model(ctx, uuid4(), profile.id)
    starter = await ShippedAgentService(db).starter(ctx)
    api_context = replace(ctx, api_key_id=uuid4())
    with pytest.raises(AuthorizationError, match="signed-in web session"):
        await registry.publish_starter_for_model(api_context, starter.id, profile.id)
    starter.status = "archived"
    await db.flush()
    assert not await registry.publish_starter_for_model(ctx, starter.id, profile.id)
    starter.status = "published"
    await db.flush()
    assert not await registry.publish_starter_for_model(ctx, starter.id, profile.id)
    assert starter.current_version_id is None


async def test_normal_published_starter_model_is_never_replaced(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = await _owner(db)
    starter = await ShippedAgentService(db).starter(ctx)
    profile = await _profile(db, ctx)
    _gateway(monkeypatch, profile)
    registry = AgentRegistryService(db)
    await registry.save_draft(
        ctx,
        starter.id,
        AgentSpec.model_validate(starter.draft_spec).model_copy(
            update={"model_profile_id": profile.id}
        ),
    )
    version = await registry.publish(ctx, starter.id)
    assert not await registry.publish_starter_for_model(ctx, starter.id, profile.id)
    assert starter.current_version_id == version.id
    assert await ShippedAgentService(db).setup_candidate(ctx, starter.id) is None


@pytest.mark.security
async def test_bootstrap_missing_published_version_is_not_a_new_draft_publication(
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.repositories import agent_repo

    ctx = await _owner(db)
    starter = await ShippedAgentService(db).starter(ctx)
    profile = await _profile(db, ctx)
    _gateway(monkeypatch, profile)
    registry = AgentRegistryService(db)
    assert await registry.publish_starter_for_model(ctx, starter.id, profile.id)
    version_id, draft = starter.current_version_id, deepcopy(starter.draft_spec)
    lookup = AsyncMock(return_value=None)
    monkeypatch.setattr(agent_repo, "get_version", lookup)
    resolve = AsyncMock()
    monkeypatch.setattr(ModelProfileService, "resolve", resolve)
    with pytest.raises(NotFoundError, match="published version is missing"):
        await registry.publish_starter_for_model(ctx, starter.id, profile.id)
    assert starter.current_version_id == version_id and starter.draft_spec == draft
    lookup.assert_awaited_once_with(db, version_id, organization_id=ctx.organization_id)
    resolve.assert_not_awaited()
