"""Start readiness is personal, tenant-scoped and independent of tour/demo state."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy.dialects import postgresql

from app.agents.spec import AgentSpec
from app.core.exceptions import AuthorizationError, BadRequestError, NotFoundError
from app.core.permissions import CUSTOM_ROLE, OrgRoleName, Perm, Scope
from app.db.models.agent import Agent
from app.db.models.agent_run import AgentRun
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.resource_grant import GrantLevel
from app.db.models.user import User
from app.repositories import (
    agent_repo,
    deployment_settings_repo,
    member_repo,
    onboarding_repo,
    organization_assistant_repo,
    organization_repo,
    resource_grant_repo,
    user_repo,
)
from app.schemas.agent import AgentRead
from app.schemas.onboarding import OnboardingUpdate
from app.services.agent_registry import AgentRegistryService
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.model_profile import ModelProfileService
from app.services.onboarding import OnboardingService
from app.services.shipped_agents import ShippedAgentService

pytestmark = pytest.mark.anyio


StartFixture = tuple[Principal, OrganizationMember, AsyncMock, OnboardingService]


@pytest.fixture
def start(monkeypatch: pytest.MonkeyPatch) -> StartFixture:
    ctx = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role=OrgRoleName.OWNER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
    )
    member = OrganizationMember(
        user_id=ctx.subject_id,
        organization_id=ctx.organization_id,
        role="owner",
        joined_at=datetime.now(UTC) - timedelta(days=1),
    )
    org = Organization(
        id=ctx.organization_id,
        name="Northwind",
        slug="northwind",
        created_by_user_id=ctx.subject_id,
    )
    db = AsyncMock()
    monkeypatch.setattr(deployment_settings_repo, "get", AsyncMock(return_value=None))
    monkeypatch.setattr(member_repo, "get_active", AsyncMock(return_value=member))
    monkeypatch.setattr(member_repo, "get", AsyncMock(return_value=member))
    monkeypatch.setattr(organization_repo, "get_by_id", AsyncMock(return_value=org))
    monkeypatch.setattr(organization_repo, "get_by_id_for_update", AsyncMock(return_value=org))
    monkeypatch.setattr(member_repo, "first_owner_id", AsyncMock(return_value=ctx.subject_id))
    monkeypatch.setattr(
        user_repo, "get_by_id", AsyncMock(return_value=User(email="owner@example.com"))
    )
    monkeypatch.setattr(onboarding_repo, "latest_result", AsyncMock(return_value=None))
    monkeypatch.setattr(onboarding_repo, "has_activity", AsyncMock(return_value=False))
    monkeypatch.setattr(AgentRegistryService, "list_agents", AsyncMock(return_value=([], 0)))
    monkeypatch.setattr(agent_repo, "get_shipped_starter", AsyncMock(return_value=None))
    monkeypatch.setattr(agent_repo, "get_by_slug", AsyncMock(return_value=None))
    monkeypatch.setattr(ShippedAgentService, "setup_candidate", AsyncMock(return_value=None))
    return ctx, member, db, OnboardingService(db)


async def test_demo_goal_and_dismissal_do_not_claim_a_result(start: StartFixture) -> None:
    ctx, member, db, service = start
    result = await service.update(ctx, OnboardingUpdate(goal="document", dismissed=True))
    assert result.goal == "document" and result.dismissed and not result.has_result
    assert not result.completed
    assert result.snoozed_until == member.onboarding_dismissed_at + timedelta(days=1)
    assert member.onboarding_dismissed_at.tzinfo is UTC
    db.flush.assert_awaited()
    await service.update(ctx, OnboardingUpdate(dismissed=False))
    assert member.onboarding_goal == "document" and member.onboarding_dismissed_at is None
    await service.update(ctx, OnboardingUpdate(goal=None))
    assert member.onboarding_goal is None


async def test_empty_patch_preserves_both_preferences(start: StartFixture) -> None:
    ctx, member, _, service = start
    member.onboarding_goal = "meeting"
    member.onboarding_dismissed_at = datetime.now(UTC)
    result = await service.update(ctx, OnboardingUpdate())
    assert result.goal == "meeting" and result.dismissed
    result = await service.update(ctx, OnboardingUpdate(goal=None, dismissed=None))
    assert result.goal is None and result.dismissed


async def test_success_comes_only_from_a_completed_run_and_returns_its_location(
    start: StartFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx, _, _, service = start
    run = AgentRun(conversation_id=uuid4(), ended_at=datetime.now(UTC))
    monkeypatch.setattr(onboarding_repo, "latest_result", AsyncMock(return_value=run))
    result = await service.state(ctx)
    assert result.has_result and result.latest_conversation_id == run.conversation_id
    assert not result.completed
    assert result.latest_completed_at == run.ended_at
    assert result.support_email == "owner@example.com"


async def test_runnable_grants_are_used_and_all_pages_are_read(
    start: StartFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx, _, _, service = start
    allowed = AgentRead(
        id=uuid4(),
        name="Shared",
        slug="shared",
        status="published",
        visibility="org",
        can_run=True,
        categories=[],
        tags=[],
        created_at=datetime.now(UTC),
    )
    denied = allowed.model_copy(update={"id": uuid4(), "can_run": False})
    draft = allowed.model_copy(update={"id": uuid4(), "status": "draft"})
    monkeypatch.setattr(
        AgentRegistryService,
        "list_agents",
        AsyncMock(side_effect=[([denied, draft], 3), ([allowed], 3)]),
    )
    result = await service.state(ctx)
    assert [item.id for item in result.agents] == [allowed.id]
    assert AgentRegistryService.list_agents.await_args_list[1].kwargs["skip"] == 2


async def test_empty_page_cannot_loop_forever(
    start: StartFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx, _, _, service = start
    monkeypatch.setattr(AgentRegistryService, "list_agents", AsyncMock(return_value=([], 100)))
    assert not (await service.state(ctx)).agents


async def test_no_owner_does_not_invent_a_contact(
    start: StartFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx, _, _, service = start
    monkeypatch.setattr(member_repo, "first_owner_id", AsyncMock(return_value=None))
    assert (await service.state(ctx)).support_email is None


@pytest.mark.parametrize("target", ["member", "organization", "locked_member"])
async def test_missing_membership_or_organization_refuses_the_request(
    start: StartFixture, monkeypatch: pytest.MonkeyPatch, target: str
) -> None:
    ctx, _, _, service = start
    if target == "member":
        monkeypatch.setattr(member_repo, "get_active", AsyncMock(return_value=None))
    elif target == "organization":
        monkeypatch.setattr(organization_repo, "get_by_id", AsyncMock(return_value=None))
    else:
        monkeypatch.setattr(member_repo, "get", AsyncMock(return_value=None))
    with pytest.raises(NotFoundError):
        await service.update(ctx, OnboardingUpdate(goal="meeting"))


async def test_anonymous_context_cannot_save_personal_progress(start: StartFixture) -> None:
    ctx, _, _, service = start
    with pytest.raises(AuthorizationError):
        await service.state(Principal.anonymous(organization_id=ctx.organization_id))


async def test_member_cannot_prepare_a_shared_agent(start: StartFixture) -> None:
    ctx, _, _, service = start
    member = Principal(
        user_id=ctx.subject_id,
        organization_id=ctx.organization_id,
        active_member_role=OrgRoleName.MEMBER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
    )
    with pytest.raises(AuthorizationError):
        await service.prepare(member, uuid4())
    state = await service.state(member)
    assert not state.can_prepare and not state.can_configure_model


async def test_preparation_refuses_a_foreign_or_personal_model(
    start: StartFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx, _, _, service = start
    monkeypatch.setattr(ModelProfileService, "list_profiles", AsyncMock(return_value=[]))
    with pytest.raises(BadRequestError):
        await service.prepare(ctx, uuid4())


def _agenticos(**fields: object) -> Agent:
    """The organization's AgenticOS agent as the shipped starter service returns it."""
    values: dict[str, object] = {
        "id": uuid4(),
        "name": "AgenticOS",
        "status": "draft",
        "current_version_id": None,
        "draft_spec": AgentSpec(name="AgenticOS").model_dump(mode="json"),
    }
    values.update(fields)
    return Agent(**values)


@pytest.fixture
def shared_model(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    profile = SimpleNamespace(id=uuid4())
    monkeypatch.setattr(ModelProfileService, "list_profiles", AsyncMock(return_value=[profile]))
    monkeypatch.setattr(
        "app.services.onboarding.choosable_for_others", lambda _profile, _profiles: True
    )
    monkeypatch.setattr(AgentRegistryService, "save_draft", AsyncMock())
    monkeypatch.setattr(AgentRegistryService, "publish", AsyncMock())
    return profile


@pytest.mark.security
@pytest.mark.parametrize(
    ("case", "allowed"),
    [
        ("installed", True),
        ("legacy", True),
        ("granted", True),
        ("other", False),
        ("missing", False),
        ("no-edit", False),
        ("no-publish", False),
        ("install", True),
    ],
)
async def test_preparation_and_its_button_use_the_same_starter_authority(
    start: StartFixture,
    shared_model: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
    allowed: bool,
) -> None:
    owner, _, _, service = start
    permissions = {Perm.AGENTS_EDIT: Scope.OWN, Perm.AGENTS_PUBLISH: Scope.OWN}
    if case in ("install", "no-edit"):
        permissions[Perm.AGENTS_CREATE] = Scope.ALL
    if case == "no-edit":
        del permissions[Perm.AGENTS_EDIT]
    if case == "no-publish":
        del permissions[Perm.AGENTS_PUBLISH]
    ctx = Principal(
        user_id=owner.subject_id,
        organization_id=owner.organization_id,
        active_member_role=CUSTOM_ROLE,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=uuid4(),
        role_perms=tuple(permissions.items()),
    )
    agent = _agenticos(
        organization_id=ctx.organization_id,
        kind="agent",
        visibility="org",
        owner_user_id=uuid4() if case in ("other", "granted") else ctx.subject_id,
    )
    if case not in ("install", "missing"):
        lookup = "get_by_slug" if case == "legacy" else "get_shipped_starter"
        monkeypatch.setattr(agent_repo, lookup, AsyncMock(return_value=agent))
    monkeypatch.setattr(organization_assistant_repo, "for_agent", AsyncMock(return_value=None))
    monkeypatch.setattr(
        resource_grant_repo,
        "get_level",
        AsyncMock(return_value=GrantLevel.EDIT if case == "granted" else None),
    )
    install = AsyncMock(return_value=SimpleNamespace(agent_id=agent.id))
    monkeypatch.setattr(AgentRegistryService, "install_template", install)
    monkeypatch.setattr(AgentRegistryService, "get", AsyncMock(return_value=agent))
    refresh = AsyncMock(return_value=agent)
    monkeypatch.setattr(ShippedAgentService, "refresh", refresh)

    assert (await service.state(ctx)).can_prepare is allowed
    install.assert_not_awaited()
    refresh.assert_not_awaited()
    if allowed:
        prepared = await service.prepare(ctx, shared_model.id)
        assert prepared.id == agent.id
        assert install.await_count == int(case == "install")
        AgentRegistryService.save_draft.assert_awaited_once()
        AgentRegistryService.publish.assert_awaited_once()
    else:
        with pytest.raises(AuthorizationError, match="cannot prepare"):
            await service.prepare(ctx, shared_model.id)
        install.assert_not_awaited()
        refresh.assert_not_awaited()
        AgentRegistryService.save_draft.assert_not_awaited()
        AgentRegistryService.publish.assert_not_awaited()


async def test_preparation_publishes_agenticos_on_the_chosen_model(
    start: StartFixture, monkeypatch: pytest.MonkeyPatch, shared_model: SimpleNamespace
) -> None:
    ctx, _, _, service = start
    agent = _agenticos()
    monkeypatch.setattr(
        ShippedAgentService, "install_or_refresh_starter", AsyncMock(return_value=agent)
    )
    result = await service.prepare(ctx, shared_model.id)
    assert (result.id, result.name) == (agent.id, "AgenticOS")
    saved = AgentRegistryService.save_draft.await_args.args
    assert saved[:2] == (ctx, agent.id) and saved[2].model_profile_id == shared_model.id
    AgentRegistryService.publish.assert_awaited_once_with(ctx, agent.id, note="Prepare first task")


async def test_preparation_keeps_a_model_somebody_chose_in_the_draft(
    start: StartFixture, monkeypatch: pytest.MonkeyPatch, shared_model: SimpleNamespace
) -> None:
    ctx, _, _, service = start
    chosen = AgentSpec(name="AgenticOS", model_profile_id=uuid4())
    agent = _agenticos(draft_spec=chosen.model_dump(mode="json"))
    monkeypatch.setattr(
        ShippedAgentService, "install_or_refresh_starter", AsyncMock(return_value=agent)
    )
    await service.prepare(ctx, shared_model.id)
    AgentRegistryService.save_draft.assert_not_awaited()
    AgentRegistryService.publish.assert_awaited_once_with(ctx, agent.id, note="Prepare first task")


async def test_a_published_agenticos_is_returned_as_it_is(
    start: StartFixture, monkeypatch: pytest.MonkeyPatch, shared_model: SimpleNamespace
) -> None:
    ctx, _, _, service = start
    agent = _agenticos(status="published", current_version_id=uuid4())
    monkeypatch.setattr(
        ShippedAgentService, "install_or_refresh_starter", AsyncMock(return_value=agent)
    )
    assert (await service.prepare(ctx, shared_model.id)).id == agent.id
    AgentRegistryService.save_draft.assert_not_awaited()
    AgentRegistryService.publish.assert_not_awaited()


async def test_an_archived_agenticos_is_not_brought_back_by_a_first_task(
    start: StartFixture, monkeypatch: pytest.MonkeyPatch, shared_model: SimpleNamespace
) -> None:
    ctx, _, _, service = start
    agent = _agenticos(status="archived", organization_id=ctx.organization_id)
    monkeypatch.setattr(agent_repo, "get_shipped_starter", AsyncMock(return_value=agent))
    assert not (await service.state(ctx)).can_prepare
    monkeypatch.setattr(
        ShippedAgentService, "install_or_refresh_starter", AsyncMock(return_value=agent)
    )
    with pytest.raises(BadRequestError, match="archived"):
        await service.prepare(ctx, shared_model.id)
    AgentRegistryService.publish.assert_not_awaited()


async def test_a_refused_publication_reaches_the_caller(
    start: StartFixture, monkeypatch: pytest.MonkeyPatch, shared_model: SimpleNamespace
) -> None:
    ctx, _, _, service = start
    monkeypatch.setattr(
        ShippedAgentService, "install_or_refresh_starter", AsyncMock(return_value=_agenticos())
    )
    monkeypatch.setattr(
        AgentRegistryService,
        "publish",
        AsyncMock(side_effect=BadRequestError(message="The sandbox is not reachable", details={})),
    )
    with pytest.raises(BadRequestError, match="sandbox"):
        await service.prepare(ctx, shared_model.id)


async def test_agenticos_leads_the_runnable_agents(
    start: StartFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx, _, _, service = start
    other = AgentRead(
        id=uuid4(),
        name="AI Architect",
        slug="ai-architect",
        status="published",
        visibility="org",
        can_run=True,
        categories=[],
        tags=[],
        created_at=datetime.now(UTC),
    )
    agenticos = other.model_copy(
        update={"id": uuid4(), "name": "AgenticOS", "slug": "agenticos", "is_starter": True}
    )
    monkeypatch.setattr(
        AgentRegistryService, "list_agents", AsyncMock(return_value=([other, agenticos], 2))
    )
    assert [agent.name for agent in (await service.state(ctx)).agents] == [
        "AgenticOS",
        "AI Architect",
    ]


async def test_an_answerable_agent_leads_a_starter_that_needs_a_model(
    start: StartFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx, _, _, service = start
    other = AgentRead(
        id=uuid4(),
        name="Support desk",
        slug="support-desk",
        status="published",
        visibility="org",
        can_run=True,
        categories=[],
        tags=[],
        created_at=datetime.now(UTC),
    )
    agenticos = other.model_copy(
        update={
            "id": uuid4(),
            "name": "AgenticOS",
            "slug": "agenticos",
            "is_starter": True,
            "setup_required": True,
        }
    )
    monkeypatch.setattr(
        AgentRegistryService, "list_agents", AsyncMock(return_value=([agenticos, other], 2))
    )
    assert [agent.name for agent in (await service.state(ctx)).agents] == [
        "Support desk",
        "AgenticOS",
    ]


async def test_preparation_rechecks_the_organization_under_lock(
    start: StartFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx, _, _, service = start
    profile = SimpleNamespace(id=uuid4())
    monkeypatch.setattr(ModelProfileService, "list_profiles", AsyncMock(return_value=[profile]))
    monkeypatch.setattr(
        "app.services.onboarding.choosable_for_others", lambda _profile, _profiles: True
    )
    monkeypatch.setattr(organization_repo, "get_by_id", AsyncMock(return_value=None))
    with pytest.raises(NotFoundError):
        await service.prepare(ctx, profile.id)


async def test_result_query_is_scoped_to_real_personal_web_chats() -> None:
    db = AsyncMock()
    response = MagicMock()
    response.scalar_one_or_none.return_value = None
    db.execute.return_value = response
    org, user = uuid4(), uuid4()
    assert await onboarding_repo.latest_result(db, organization_id=org, user_id=user) is None
    compiled = db.execute.await_args.args[0].compile(dialect=postgresql.dialect())
    values = list(compiled.params.values())
    assert org in values and user in values and "web" in values and "completed" in values
    assert "initiated_by_publisher_fallback IS false" in str(compiled)
    assert "conversations.user_id" in str(compiled)


def test_progress_cannot_inject_a_fake_success_or_unbounded_goal() -> None:
    for data in [{"has_result": True}, {"goal": "invented"}, {"dismissed": "maybe"}]:
        with pytest.raises(ValidationError):
            OnboardingUpdate.model_validate(data)


async def test_member_preview_never_impersonates_or_discloses_private_agent_names(
    start: StartFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx, member, _, service = start
    target_id = uuid4()
    target = OrganizationMember(
        user_id=target_id, organization_id=ctx.organization_id, role="member"
    )
    monkeypatch.setattr(member_repo, "get_active", AsyncMock(side_effect=[member, target]))
    monkeypatch.setattr(
        user_repo,
        "get_by_id",
        AsyncMock(return_value=User(id=target_id, is_active=True, is_app_admin=False)),
    )
    common = AgentRead(
        id=uuid4(),
        name="Common",
        slug="common",
        status="published",
        visibility="org",
        can_run=True,
        categories=[],
        tags=[],
        created_at=datetime.now(UTC),
    )
    private = common.model_copy(update={"id": uuid4(), "name": "Private target agent"})
    monkeypatch.setattr(
        AgentRegistryService,
        "list_agents",
        AsyncMock(side_effect=[([common], 1), ([common, private], 2)]),
    )
    result = await service.preview_member(ctx, target_id)
    assert result.model_dump() == {"has_common_agent": True}
    calls = AgentRegistryService.list_agents.await_args_list
    assert calls[1].args[0].user_id == target_id
    assert calls[1].args[0].active_member_role == "member"
    member_repo.get_active.assert_any_await(
        service.db, organization_id=ctx.organization_id, user_id=target_id
    )


async def test_preview_rejects_non_managers_and_foreign_or_removed_members(
    start: StartFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx, member, _, service = start
    caller = Principal(
        user_id=ctx.subject_id,
        organization_id=ctx.organization_id,
        active_member_role="member",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
    )
    with pytest.raises(AuthorizationError):
        await service.preview_member(caller, uuid4())
    monkeypatch.setattr(member_repo, "get_active", AsyncMock(side_effect=[member, None]))
    with pytest.raises(NotFoundError):
        await service.preview_member(ctx, uuid4())
    monkeypatch.setattr(member_repo, "get_active", AsyncMock(return_value=member))
    for target in (None, User(id=member.user_id, is_active=False)):
        monkeypatch.setattr(user_repo, "get_by_id", AsyncMock(return_value=target))
        with pytest.raises(NotFoundError):
            await service.preview_member(ctx, member.user_id)


async def test_existing_chat_activity_suppresses_a_new_start_without_claiming_success(
    start: StartFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx, _, _, service = start
    activity = AsyncMock(return_value=True)
    monkeypatch.setattr(onboarding_repo, "has_activity", activity)
    result = await service.state(ctx)
    assert result.has_activity and not result.has_result
    assert result.latest_conversation_id is None
    activity.assert_awaited_once_with(
        service.db, organization_id=ctx.organization_id, user_id=ctx.subject_id
    )


@pytest.mark.security
@pytest.mark.parametrize("present", [False, True])
async def test_activity_query_is_personal_and_tenant_scoped(present: bool) -> None:
    db = AsyncMock()
    db.scalar.return_value = present
    org, user = uuid4(), uuid4()
    assert await onboarding_repo.has_activity(db, organization_id=org, user_id=user) is present
    compiled = db.scalar.await_args.args[0].compile(dialect=postgresql.dialect())
    assert org in compiled.params.values() and user in compiled.params.values()
    assert "user" in compiled.params.values()
    assert "messages.conversation_id = conversations.id" in str(compiled)
    assert "conversations.organization_id" in str(compiled)


async def test_legacy_onboarding_completion_is_respected_without_claiming_a_run(
    start: StartFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx, _, _, service = start
    person = User(email="owner@example.com", onboarding_completed_at=datetime.now(UTC))
    monkeypatch.setattr(user_repo, "get_by_id", AsyncMock(return_value=person))
    result = await service.state(ctx)
    assert (
        result.dismissed and result.completed and not result.has_result and not result.has_activity
    )


@pytest.mark.parametrize(
    "elapsed,hidden",
    [
        (timedelta(hours=23, minutes=59), True),
        (timedelta(days=1), False),
        (timedelta(days=2), False),
    ],
)
async def test_closing_the_offer_only_snoozes_it_for_one_day(
    start: StartFixture, elapsed: timedelta, hidden: bool
) -> None:
    ctx, member, _, service = start
    member.onboarding_dismissed_at = datetime.now(UTC) - elapsed
    result = await service.state(ctx)
    assert result.dismissed is hidden
    assert (result.snoozed_until is not None) is hidden
    assert not result.completed and not result.has_result


async def test_finishing_without_optional_settings_is_permanent_and_idempotent(
    start: StartFixture,
) -> None:
    ctx, member, _, service = start
    member.onboarding_dismissed_at = datetime.now(UTC) - timedelta(days=3)
    result = await service.update(ctx, OnboardingUpdate(completed=True))
    assert result.completed and result.dismissed and not result.has_result
    assert not result.agents and result.goal is None
    assert result.snoozed_until is None and member.onboarding_dismissed_at is None
    timestamp = member.onboarding_completed_at
    assert timestamp is not None
    await service.update(ctx, OnboardingUpdate(completed=True))
    assert member.onboarding_completed_at == timestamp
    result = await service.update(ctx, OnboardingUpdate(dismissed=False))
    assert result.completed and result.dismissed and result.snoozed_until is None


def test_an_update_cannot_reset_completion() -> None:
    with pytest.raises(ValidationError):
        OnboardingUpdate(completed=False)


async def test_joining_another_organization_does_not_inherit_legacy_completion(
    start: StartFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx, member, _, service = start
    member.joined_at = datetime.now(UTC)
    person = User(
        email="owner@example.com", onboarding_completed_at=member.joined_at - timedelta(days=1)
    )
    monkeypatch.setattr(user_repo, "get_by_id", AsyncMock(return_value=person))
    result = await service.state(ctx)
    assert not result.completed and not result.dismissed
    assert not result.has_result


async def test_member_can_open_trusted_setup_chat_without_becoming_ready_to_run(
    start: StartFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx, _, _, service = start
    member = Principal(
        user_id=ctx.subject_id,
        organization_id=ctx.organization_id,
        active_member_role=OrgRoleName.MEMBER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
    )
    starter = Agent(id=uuid4(), name="AgenticOS", organization_id=ctx.organization_id)
    candidate = AsyncMock(return_value=starter)
    monkeypatch.setattr(ShippedAgentService, "setup_candidate", candidate)
    state = await service.state(member)
    assert state.setup_agent is not None and state.setup_agent.id == starter.id
    assert not state.agents and not state.can_prepare and not state.can_configure_model
    assert not state.has_result
    candidate.assert_awaited_once_with(member, None)


@pytest.mark.parametrize("error", [AuthorizationError, NotFoundError])
async def test_start_never_offers_an_inaccessible_setup_agent(
    start: StartFixture,
    monkeypatch: pytest.MonkeyPatch,
    error: type[AuthorizationError] | type[NotFoundError],
) -> None:
    ctx, _, _, service = start
    monkeypatch.setattr(
        ShippedAgentService, "setup_candidate", AsyncMock(side_effect=error(message="Unavailable"))
    )
    assert (await service.state(ctx)).setup_agent is None


@pytest.mark.parametrize("days", (1, 3, 7))
async def test_snooze_uses_the_membership_frequency_without_claiming_completion(
    start: StartFixture, days: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx, member, _, service = start
    member.onboarding_dismissed_at = datetime.now(UTC)
    member.onboarding_reminders = {"snooze_days": days}
    if days == 7:
        from app.db.models.deployment_settings import DeploymentSettings

        monkeypatch.setattr(
            deployment_settings_repo,
            "get",
            AsyncMock(return_value=DeploymentSettings(onboarding_reminders_available=False)),
        )
        org = await organization_repo.get_by_id(service.db, ctx.organization_id)
        assert org is not None
        org.onboarding_reminders = {"snooze_days": 3}
    result = await service.state(ctx)
    assert result.snoozed_until == member.onboarding_dismissed_at + timedelta(days=days)
    assert result.dismissed and not result.completed


async def test_reports_the_explicit_current_step_without_claiming_completion(
    start: StartFixture,
) -> None:
    ctx, member, _, service = start
    result = await service.update(ctx, OnboardingUpdate(current_step="member.models"))
    assert result.current_step == "member.models"
    assert result.updated_at is member.onboarding_updated_at
    assert result.updated_at is not None and result.updated_at.tzinfo is UTC
    assert not result.completed and result.completed_at is None
    assert not result.has_result
    previous = result.updated_at
    unchanged = await service.update(ctx, OnboardingUpdate(current_step="member.models"))
    assert unchanged.updated_at == previous
    cleared = await service.update(ctx, OnboardingUpdate(current_step=None))
    assert cleared.current_step is None and not cleared.completed


async def test_completion_clears_the_step_and_delayed_progress_cannot_reopen_it(
    start: StartFixture,
) -> None:
    ctx, member, _, service = start
    await service.update(ctx, OnboardingUpdate(current_step="admin.tools"))
    completed = await service.update(ctx, OnboardingUpdate(completed=True))
    assert completed.completed_at is member.onboarding_completed_at
    assert completed.updated_at == completed.completed_at
    assert completed.current_step is None
    delayed = await service.update(ctx, OnboardingUpdate(current_step="admin.models"))
    assert delayed.completed and delayed.current_step is None
    assert delayed.updated_at == completed.updated_at


@pytest.mark.parametrize("step", ["member.unknown", "admin.passwords", "", "member.models/private"])
def test_refuses_unrecognized_progress_steps(step: str) -> None:
    with pytest.raises(ValidationError):
        OnboardingUpdate.model_validate({"current_step": step})


async def test_legacy_completion_hides_stale_steps_without_claiming_new_memberships_complete(
    start: StartFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx, member, _, service = start
    member.onboarding_current_step = "member.profile"
    legacy = member.joined_at + timedelta(hours=1)
    monkeypatch.setattr(
        user_repo,
        "get_by_id",
        AsyncMock(return_value=User(email="legacy@example.com", onboarding_completed_at=legacy)),
    )
    result = await service.state(ctx)
    assert result.completed_at == legacy and result.current_step is None
    member.joined_at = legacy + timedelta(hours=1)
    result = await service.state(ctx)
    assert result.completed_at is None and result.current_step == "member.profile"


@pytest.mark.parametrize("can_run", [True, False])
async def test_member_setup_handoff_still_checks_the_members_agent_access(
    start: StartFixture, monkeypatch: pytest.MonkeyPatch, can_run: bool
) -> None:
    ctx, _, db, service = start
    org = await organization_repo.get_by_id(db, ctx.organization_id)
    assert org is not None
    agent_id = uuid4()
    org.member_setup = {
        "hide_models": True,
        "hide_first_task": True,
        "start_agent_id": str(agent_id),
    }
    candidate = AgentRead(
        id=agent_id,
        name="Welcome agent",
        slug="welcome",
        status="published",
        visibility="org",
        can_run=can_run,
        categories=[],
        tags=[],
        created_at=datetime.now(UTC),
    )
    monkeypatch.setattr(
        AgentRegistryService, "list_agents", AsyncMock(return_value=([candidate], 1))
    )

    result = await service.state(ctx)

    assert result.hide_member_models and result.hide_member_first_task
    assert result.member_start_agent_id == (agent_id if can_run else None)


@pytest.mark.parametrize(
    ("role", "template", "hide_models", "provider", "expected"),
    [
        ("member", "general/agenticos", True, "openai", True),
        ("member", "general/agenticos", True, "subscription_accounts", False),
        ("member", "general/agenticos", False, "openai", False),
        ("member", "example/other", True, "openai", False),
        ("owner", "general/agenticos", True, "openai", False),
    ],
)
async def test_member_starter_gets_only_an_available_organization_chat_model(
    start: StartFixture,
    monkeypatch: pytest.MonkeyPatch,
    role: str,
    template: str,
    hide_models: bool,
    provider: str,
    expected: bool,
) -> None:
    from app.db.models.credential import ModelProfile
    from app.repositories import credential_repo

    ctx, _, db, service = start
    org = await organization_repo.get_by_id(db, ctx.organization_id)
    assert org is not None
    profile = ModelProfile(
        id=uuid4(),
        organization_id=org.id,
        provider=provider,
        model="gpt-4.1",
        secret_id=uuid4(),
        fallback_profile_ids=[],
    )
    org.member_setup = {"hide_models": hide_models, "default_model_profile_id": str(profile.id)}
    monkeypatch.setattr(credential_repo, "list_profiles", AsyncMock(return_value=[profile]))
    member = Principal(
        user_id=ctx.user_id,
        organization_id=ctx.organization_id,
        active_member_role=OrgRoleName(role),
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
    )
    agent = Agent(shipped_template={"key": template})

    assert await service.member_chat_model(member, agent) == (profile.id if expected else None)


@pytest.mark.parametrize("management", [None, Perm.CONNECTIONS_MANAGE, Perm.MODELS_MANAGE])
async def test_member_can_enter_the_model_independent_starter_with_an_approved_default(
    start: StartFixture, monkeypatch: pytest.MonkeyPatch, management: Perm | None
) -> None:
    from app.db.models.credential import ModelProfile
    from app.repositories import credential_repo

    ctx, _, db, service = start
    org = await organization_repo.get_by_id(db, ctx.organization_id)
    assert org is not None
    profile = ModelProfile(
        id=uuid4(),
        organization_id=org.id,
        provider="openai",
        model="gpt-4.1",
        secret_id=uuid4(),
        fallback_profile_ids=[],
    )
    org.member_setup = {"hide_models": True, "default_model_profile_id": str(profile.id)}
    starter = Agent(id=uuid4(), name="AgenticOS", shipped_template={"key": "general/agenticos"})
    monkeypatch.setattr(ShippedAgentService, "setup_candidate", AsyncMock(return_value=starter))
    monkeypatch.setattr(credential_repo, "list_profiles", AsyncMock(return_value=[profile]))
    member = Principal(
        user_id=ctx.user_id,
        organization_id=ctx.organization_id,
        active_member_role=OrgRoleName.MEMBER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
    )

    if management is not None:
        member = Principal(
            user_id=ctx.user_id,
            organization_id=ctx.organization_id,
            active_member_role=CUSTOM_ROLE,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            custom_role_id=uuid4(),
            role_perms=((Perm.AGENTS_EDIT, Scope.OWN), (management, Scope.ALL)),
        )

    state = await service.state(member)
    configures = management == Perm.MODELS_MANAGE
    assert state.can_configure_model is configures
    assert ShippedAgentService.may_connect_model(member, starter) is configures
    assert state.member_starter_ready is not configures
    assert state.setup_agent is not None and state.setup_agent.id == starter.id
    assert await service.member_chat_model(member, starter) == (None if configures else profile.id)
