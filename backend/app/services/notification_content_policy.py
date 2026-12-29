"""Notification inbox content-gate decisions owned by the authorization catalog.

`ContentGate` maps event types to how read-time recheck narrows a stored row
(Decision 7). Pure permission branches live here; collection, artifact, workflow,
conversation and announcement visibility stay in `NotificationCenterService` with
database lookups.
"""

from dataclasses import dataclass
from uuid import UUID

from app.core.permissions import AuthContext, Perm
from app.services.authz.principals import PrincipalService

# Owner and admin roles both carry `org:settings` in `ROLE_PERMS`; security-event
# visibility and the deleted-collection ingestion fallback use it so API key scopes
# and custom roles participate (F-207).
_ORG_ADMIN_NOTIFICATION_PERM = Perm.ORG_SETTINGS


@dataclass(frozen=True)
class DegradePresentation:
    """How an `approval_requested` row is served when the reader cannot decide."""

    strip_context_url: bool
    summary_override: str | None


def degrade_presentation(
    *,
    holds_approvals_decide: bool,
    answers_own_call: bool,
    agent_name: str,
) -> DegradePresentation:
    """Always visible; withhold the decide link unless the reader may answer."""
    if holds_approvals_decide or answers_own_call:
        return DegradePresentation(strip_context_url=False, summary_override=None)
    return DegradePresentation(
        strip_context_url=True,
        summary_override=f"{agent_name}'s run is held, waiting on an approval",
    )


def org_admin_or_app_admin_visible(
    *,
    is_app_admin: bool,
    organization_id: UUID | None,
    holds_org_admin_notification_perm: bool,
) -> bool:
    """`ContentGate.ORG_ADMIN_OR_APP_ADMIN` (e.g. `security_event`)."""
    if organization_id is None:
        return is_app_admin
    return is_app_admin or holds_org_admin_notification_perm


def org_escalation_visible(ctx: AuthContext) -> bool:
    """Deleted-collection ingestion fallback and other org-admin escalation checks."""
    return PrincipalService.app_admin_bypass_for(ctx) or PrincipalService.holds(
        ctx, _ORG_ADMIN_NOTIFICATION_PERM
    )


def app_admin_visible(ctx: AuthContext) -> bool:
    return PrincipalService.app_admin_bypass_for(ctx)


def runs_view_visible(ctx: AuthContext) -> bool:
    return PrincipalService.holds(ctx, Perm.RUNS_VIEW)


def channels_manage_visible(ctx: AuthContext) -> bool:
    return PrincipalService.holds(ctx, Perm.CHANNELS_MANAGE)


def members_manage_visible(ctx: AuthContext) -> bool:
    return PrincipalService.holds(ctx, Perm.MEMBERS_MANAGE)


def approvals_decide_visible(ctx: AuthContext) -> bool:
    return PrincipalService.holds(ctx, Perm.APPROVALS_DECIDE)


def degrade_presentation_for(
    ctx: AuthContext,
    *,
    answers_own_call: bool,
    agent_name: str,
) -> DegradePresentation:
    return degrade_presentation(
        holds_approvals_decide=PrincipalService.holds(ctx, Perm.APPROVALS_DECIDE),
        answers_own_call=answers_own_call,
        agent_name=agent_name,
    )


def org_admin_or_app_admin_visible_for(ctx: AuthContext, *, organization_id: UUID | None) -> bool:
    from app.services.authz import (
        Action,
        AuthorizationService,
        NotificationContentTarget,
        PrincipalService,
    )

    principal = PrincipalService.context_facts(ctx)
    decision = AuthorizationService().decide(
        principal,
        Action.NOTIFICATION_ORG_ADMIN_CONTENT,
        NotificationContentTarget(organization_id=organization_id),
    )
    return decision.allowed
