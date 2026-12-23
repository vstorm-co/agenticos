"""Pure helpers for notification inbox content gates."""

from uuid import uuid4

from app.core.permissions import OrgRoleName, Perm
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.notification_content_policy import (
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
