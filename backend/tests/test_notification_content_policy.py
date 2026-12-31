"""Pure helpers for notification inbox content gates."""

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.core.permissions import OrgRoleName, Perm
from app.db.models.agent_run import ApprovalStatus
from app.db.models.notification import Notification, NotificationEventType
from app.repositories import agent_run_repo
from app.services.authz import Principal
from app.services.authz.notification_content_policy import (
    DegradePresentation,
    app_admin_visible,
    channels_manage_visible,
    degrade_presentation,
    degrade_presentation_for,
    members_manage_visible,
    org_admin_or_app_admin_visible,
    org_admin_or_app_admin_visible_for,
    org_escalation_visible,
    runs_view_visible,
)
from app.services.authz.types import Credential, Execution
from app.services.notification_center import (
    APPROVABLE_BY,
    APPROVABLE_CALLS,
    NotificationCenterService,
)

pytestmark = pytest.mark.security

_ORG = uuid4()
_USER = uuid4()


def _ctx(
    *,
    role: str = OrgRoleName.MEMBER.value,
    app_admin: bool = False,
    key_scopes: frozenset[Perm] | None = None,
    api_key_id=None,
) -> Principal:
    return Principal(
        user_id=_USER,
        organization_id=_ORG,
        active_member_role=role,
        account_is_app_admin=app_admin,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=key_scopes,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
        api_key_id=api_key_id,
    )


class TestDegradePresentation:
    def test_full_when_holds_approvals_decide(self):
        assert degrade_presentation(
            holds_approvals_decide=True,
            answers_own_call=False,
            agent_name="Bot",
        ) == DegradePresentation(strip_context_url=False, summary_override=None)

    def test_full_when_answers_own_call(self):
        assert degrade_presentation(
            holds_approvals_decide=False,
            answers_own_call=True,
            agent_name="Bot",
        ) == DegradePresentation(strip_context_url=False, summary_override=None)

    def test_degraded_otherwise(self):
        out = degrade_presentation(
            holds_approvals_decide=False,
            answers_own_call=False,
            agent_name="Arch",
        )
        assert out.strip_context_url
        assert out.summary_override == "Arch's run is held, waiting on an approval"

    def test_ctx_adapter_uses_approvals_decide(self):
        owner = _ctx(role=OrgRoleName.OWNER.value)
        assert degrade_presentation_for(
            owner, answers_own_call=False, agent_name="X"
        ) == DegradePresentation(strip_context_url=False, summary_override=None)
        member = _ctx(role=OrgRoleName.MEMBER.value)
        assert degrade_presentation_for(
            member, answers_own_call=False, agent_name="X"
        ).strip_context_url


class TestOrgAdminOrAppAdmin:
    def test_deployment_wide_needs_app_admin(self):
        assert not org_admin_or_app_admin_visible(
            is_app_admin=False,
            organization_id=None,
            holds_org_admin_notification_perm=True,
        )
        assert org_admin_or_app_admin_visible(
            is_app_admin=True,
            organization_id=None,
            holds_org_admin_notification_perm=False,
        )

    def test_org_scoped_owner_session(self):
        ctx = _ctx(role=OrgRoleName.OWNER.value)
        assert org_admin_or_app_admin_visible_for(ctx, organization_id=_ORG)

    def test_org_scoped_owner_key_without_org_settings_hidden(self):
        ctx = _ctx(
            role=OrgRoleName.OWNER.value,
            api_key_id=uuid4(),
            key_scopes=frozenset({Perm.AGENTS_VIEW}),
        )
        assert not org_admin_or_app_admin_visible_for(ctx, organization_id=_ORG)

    def test_org_scoped_owner_key_with_org_settings_in_scope(self):
        ctx = _ctx(
            role=OrgRoleName.OWNER.value,
            api_key_id=uuid4(),
            key_scopes=frozenset({Perm.ORG_SETTINGS}),
        )
        assert org_admin_or_app_admin_visible_for(ctx, organization_id=_ORG)

    def test_member_without_perm_hidden(self):
        ctx = _ctx(role=OrgRoleName.MEMBER.value)
        assert not org_admin_or_app_admin_visible_for(ctx, organization_id=_ORG)


class TestOrgEscalation:
    def test_matches_org_admin_gate_for_org_member(self):
        admin = _ctx(role=OrgRoleName.ADMIN.value)
        assert org_escalation_visible(admin)
        member = _ctx(role=OrgRoleName.MEMBER.value)
        assert not org_escalation_visible(member)


class TestSimplePermGates:
    def test_app_admin(self):
        assert app_admin_visible(_ctx(app_admin=True))
        assert not app_admin_visible(_ctx())

    def test_runs_view(self):
        assert runs_view_visible(_ctx(role=OrgRoleName.OPERATOR.value))
        assert not runs_view_visible(
            _ctx(
                role=OrgRoleName.OPERATOR.value,
                api_key_id=uuid4(),
                key_scopes=frozenset({Perm.AGENTS_VIEW}),
            )
        )

    def test_channels_manage(self):
        assert channels_manage_visible(_ctx(role=OrgRoleName.ADMIN.value))
        assert not channels_manage_visible(_ctx(role=OrgRoleName.MEMBER.value))

    def test_members_manage(self):
        assert members_manage_visible(_ctx(role=OrgRoleName.OWNER.value))
        assert not members_manage_visible(_ctx(role=OrgRoleName.BUILDER.value))


@pytest.mark.anyio
@pytest.mark.security
@pytest.mark.parametrize("role,lookups", [("owner", 0), ("member", 1)])
async def test_an_approval_decider_needs_no_own_call_lookups(
    monkeypatch: pytest.MonkeyPatch, role: str, lookups: int
) -> None:
    ctx = _ctx(role=role)
    approval = MagicMock(
        status=ApprovalStatus.PENDING.value, run_id=uuid4(), always_asks=True, platform_call=True
    )
    get_approval = AsyncMock(return_value=approval)
    get_run = AsyncMock(return_value=MagicMock(user_id=ctx.user_id))
    monkeypatch.setattr(agent_run_repo, "get_approval", get_approval)
    monkeypatch.setattr(agent_run_repo, "get_run", get_run)
    notice = Notification(
        organization_id=ctx.organization_id,
        event_type=NotificationEventType.APPROVAL_REQUESTED.value,
        render_context={APPROVABLE_BY: str(ctx.user_id), APPROVABLE_CALLS: [str(uuid4())]},
    )
    gate = await NotificationCenterService(MagicMock()).gate_for(ctx, notice)
    assert gate.visible and not gate.strip_context_url
    assert get_approval.await_count == get_run.await_count == lookups
