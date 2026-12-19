"""Sidebar invitations use server policy, cheap completion state and account-wide expiry."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.core.exceptions import AuthorizationError, NotFoundError
from app.db.models.deployment_settings import DeploymentSettings
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.user import User
from app.services import console_experience as module
from app.services.console_experience import ConsoleExperienceService

pytestmark = pytest.mark.anyio


@pytest.fixture
def scenario(monkeypatch):
    now = datetime.now(UTC)
    actor = User(id=uuid4(), email="owner@example.com", is_active=True, is_app_admin=False)
    org = Organization(id=uuid4(), name="Preview", slug="preview", created_by_user_id=actor.id)
    member = OrganizationMember(
        user_id=actor.id, organization_id=org.id, role="member", joined_at=now
    )
    deployment = DeploymentSettings()
    monkeypatch.setattr(module.member_repo, "get_active", AsyncMock(return_value=member))
    monkeypatch.setattr(module.organization_repo, "get_by_id", AsyncMock(return_value=org))
    monkeypatch.setattr(module.deployment_settings_repo, "get", AsyncMock(return_value=deployment))
    monkeypatch.setattr(module.onboarding_repo, "has_activity", AsyncMock(return_value=False))
    monkeypatch.setattr(
        module.OnboardingService,
        "state",
        AsyncMock(side_effect=AssertionError("Heavy onboarding state is forbidden")),
    )
    return actor, org, member, deployment, ConsoleExperienceService(AsyncMock())


async def test_no_org_app_admin_keeps_deployment_setup_without_membership(scenario):
    actor, org, member, deployment, service = scenario
    actor.is_app_admin = True
    result = await service.sidebar_promotions(actor, None, "desktop-browser")
    assert [(item.kind, getattr(item, "scope", None)) for item in result.items] == [
        ("onboarding", "deployment"),
        ("desktop", None),
    ]
    assert result.organization_id is None and result.user_id == actor.id
    module.member_repo.get_active.assert_not_awaited()
    module.OnboardingService.state.assert_not_awaited()


async def test_scope_priority_rechecks_actual_role_and_shared_completion(scenario):
    actor, org, member, deployment, service = scenario
    actor.is_app_admin = True
    member.role = "owner"
    assert (await service.sidebar_promotions(actor, org.id, "native")).items[
        0
    ].scope == "deployment"
    deployment.onboarding_completed_at = datetime.now(UTC)
    assert (await service.sidebar_promotions(actor, org.id, "native")).items[
        0
    ].scope == "organization"
    org.onboarding_completed_at = datetime.now(UTC)
    assert (await service.sidebar_promotions(actor, org.id, "native")).items[0].scope == "personal"
    member.onboarding_completed_at = datetime.now(UTC)
    assert (await service.sidebar_promotions(actor, org.id, "native")).items == []


async def test_personal_snooze_expires_on_server_clock_and_shared_setup_is_not_snoozed(scenario):
    actor, org, member, deployment, service = scenario
    member.onboarding_dismissed_at = datetime.now(UTC)
    result = await service.sidebar_promotions(actor, org.id, "desktop-browser")
    assert [item.kind for item in result.items] == ["desktop"]
    assert result.refresh_at > result.server_time
    member.onboarding_dismissed_at -= timedelta(days=2)
    assert (await service.sidebar_promotions(actor, org.id, "mobile-browser")).items[
        0
    ].scope == "personal"
    member.role = "owner"
    member.onboarding_dismissed_at = datetime.now(UTC)
    assert (await service.sidebar_promotions(actor, org.id, "native")).items[
        0
    ].scope == "organization"


@pytest.mark.parametrize("layer", ["deployment", "organization", "personal"])
async def test_desktop_respects_every_policy_layer_and_device(scenario, layer):
    actor, org, member, deployment, service = scenario
    member.onboarding_completed_at = datetime.now(UTC)
    assert [
        item.kind
        for item in (await service.sidebar_promotions(actor, org.id, "desktop-browser")).items
    ] == ["desktop"]
    assert not (await service.sidebar_promotions(actor, org.id, "mobile-browser")).items
    assert not (await service.sidebar_promotions(actor, org.id, "native")).items
    if layer == "deployment":
        deployment.console_availability = {"desktop_install_prompt": False}
    elif layer == "organization":
        org.console_notices = {"desktop_install_prompt": False}
    else:
        member.console_preferences = {"desktop_install_prompt": False}
    assert not (await service.sidebar_promotions(actor, org.id, "desktop-browser")).items


async def test_global_desktop_snooze_survives_org_switch_and_expires(scenario, monkeypatch):
    actor, org, member, deployment, service = scenario
    member.onboarding_completed_at = datetime.now(UTC)

    async def save(db, *, user_id, until):
        assert user_id == actor.id
        actor.desktop_install_snoozed_until = until
        return actor

    monkeypatch.setattr(module.user_repo, "set_desktop_install_snooze", AsyncMock(side_effect=save))
    before = datetime.now(UTC)
    result = await service.dismiss_sidebar_desktop(actor, org.id, "desktop-browser")
    assert result.items == []
    assert (
        before + timedelta(days=14) <= result.refresh_at <= result.server_time + timedelta(days=14)
    )
    assert [
        item.kind
        for item in (await service.sidebar_promotions(actor, None, "desktop-browser")).items
    ] == []
    actor.desktop_install_snoozed_until = datetime.now(UTC) - timedelta(seconds=1)
    assert [
        item.kind
        for item in (await service.sidebar_promotions(actor, org.id, "desktop-browser")).items
    ] == ["desktop"]


async def test_foreign_membership_and_inactive_actor_cannot_write(scenario, monkeypatch):
    actor, org, member, deployment, service = scenario
    save = AsyncMock()
    monkeypatch.setattr(module.user_repo, "set_desktop_install_snooze", save)
    module.member_repo.get_active.return_value = None
    with pytest.raises(NotFoundError):
        await service.dismiss_sidebar_desktop(actor, uuid4(), "desktop-browser")
    save.assert_not_awaited()
    actor.is_active = False
    with pytest.raises(AuthorizationError):
        await service.sidebar_promotions(actor, None, "desktop-browser")


async def test_reminders_disabled_and_completed_deployment_no_org(scenario):
    actor, org, member, deployment, service = scenario
    actor.is_app_admin = True
    deployment.onboarding_completed_at = datetime.now(UTC)
    assert not (await service.sidebar_promotions(actor, None, "native")).items
    deployment.onboarding_completed_at = None
    deployment.onboarding_reminders_available = False
    assert not (await service.sidebar_promotions(actor, None, "native")).items


async def test_deleted_actor_during_dismissal_is_refused(scenario, monkeypatch):
    actor, org, member, deployment, service = scenario
    monkeypatch.setattr(
        module.user_repo, "set_desktop_install_snooze", AsyncMock(return_value=None)
    )
    with pytest.raises(NotFoundError):
        await service.dismiss_sidebar_desktop(actor, None, "desktop-browser")


async def test_no_org_and_no_deployment_settings_still_offers_admin_setup(scenario):
    actor, org, member, deployment, service = scenario
    module.deployment_settings_repo.get.return_value = None
    assert not (await service.sidebar_promotions(actor, None, "native")).items
    actor.is_app_admin = True
    assert (await service.sidebar_promotions(actor, None, "native")).items[0].scope == "deployment"


async def test_legacy_completion_applies_only_to_memberships_present_then(scenario):
    actor, org, member, deployment, service = scenario
    actor.onboarding_completed_at = datetime.now(UTC)
    member.joined_at = actor.onboarding_completed_at - timedelta(hours=1)
    assert not (await service.sidebar_promotions(actor, org.id, "native")).items
    member.joined_at = actor.onboarding_completed_at + timedelta(hours=1)
    assert (await service.sidebar_promotions(actor, org.id, "native")).items[0].scope == "personal"


async def test_a_member_who_already_chats_here_is_not_invited_back_to_start(scenario):
    actor, org, member, deployment, service = scenario
    assert (await service.sidebar_promotions(actor, org.id, "native")).items[0].scope == "personal"
    module.onboarding_repo.has_activity.return_value = True
    assert not (await service.sidebar_promotions(actor, org.id, "native")).items
    module.onboarding_repo.has_activity.assert_awaited_with(
        service.db, organization_id=org.id, user_id=actor.id
    )


async def test_activity_is_read_only_when_the_personal_card_would_show(scenario):
    actor, org, member, deployment, service = scenario
    module.onboarding_repo.has_activity.return_value = True
    member.onboarding_completed_at = datetime.now(UTC)
    assert not (await service.sidebar_promotions(actor, org.id, "native")).items
    member.onboarding_completed_at = None
    actor.is_app_admin = True
    member.role = "owner"
    # Activity never hides a shared stage that is still open.
    assert (await service.sidebar_promotions(actor, org.id, "native")).items[
        0
    ].scope == "deployment"
    module.onboarding_repo.has_activity.assert_not_awaited()


async def test_the_setup_card_counts_the_steps_before_the_one_last_visited(scenario):
    actor, org, member, deployment, service = scenario
    actor.is_app_admin = True
    member.role = "owner"
    # The deployment's setup is one screen: nothing to count.
    first = (await service.sidebar_promotions(actor, org.id, "native")).items[0]
    assert (first.scope, first.steps_done, first.steps_total) == ("deployment", None, None)

    deployment.onboarding_completed_at = datetime.now(UTC)
    org.onboarding_current_step = "admin.models"
    shared = (await service.sidebar_promotions(actor, org.id, "native")).items[0]
    # Workspace and identity are behind it; the models step is open, not done.
    assert (shared.scope, shared.steps_done, shared.steps_total) == ("organization", 2, 6)

    org.onboarding_completed_at = datetime.now(UTC)
    member.onboarding_current_step = "member.welcome"
    personal = (await service.sidebar_promotions(actor, org.id, "native")).items[0]
    assert (personal.scope, personal.steps_done, personal.steps_total) == ("personal", 2, 5)


def test_setup_progress_counts_nothing_it_cannot_place():
    assert module.setup_progress("organization", None) == (0, 6)
    assert module.setup_progress("personal", "member.task") == (4, 5)
    # A retired personal screen has no place in the conversation's order.
    assert module.setup_progress("personal", "member.context") is None
    assert module.setup_progress("deployment", "admin.deployment") is None
