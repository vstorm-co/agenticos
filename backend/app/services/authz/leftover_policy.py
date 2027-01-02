"""Named leftover decisions that need no database I/O.

Each rule is today's allow and deny, moved onto an Action. Org-wide `holds`
lookups that are not a resource decision stay lookups at the call site.
"""

from app.core.audit import current_impersonator
from app.core.permissions import Perm, Scope
from app.services.authz.personal_policy import in_person_for, session_as_themselves
from app.services.authz.policies import app_admin_bypass, current_scope, holds_permission
from app.services.authz.types import (
    Action,
    ArtifactOwnerTarget,
    Decision,
    DeploymentAdminTarget,
    EvalTarget,
    InvitationTarget,
    MemoryTarget,
    OrganizationTarget,
    Principal,
    Reason,
    TableViewManageTarget,
    Target,
    TelephonyTarget,
)

SYNC_ACTIONS = frozenset(
    {
        Action.MEMORY_READ_OWN,
        Action.MEMORY_WRITE_OWN,
        Action.MEMORY_READ_SHARED,
        Action.MEMORY_WRITE_SHARED,
        Action.MEMORY_INSPECT,
        Action.MEMORY_ERASE,
        Action.CHANNELS_MANAGE,
        Action.TELEPHONY_CONSENT,
        Action.TELEPHONY_READ,
        Action.MCP_MANAGE_SHARED,
        Action.EVALS_VIEW,
        Action.EVALS_SAVE_SUITE,
        Action.INVITATIONS_LIST,
        Action.INVITATIONS_REVOKE,
        Action.BUDGETS_MANAGE,
        Action.ARTIFACT_CHANGE_OWNER,
        Action.TABLE_VIEWS_MANAGE,
        Action.DEPLOYMENT_ADMIN,
        Action.PROMOTIONS_OVERRIDE,
    }
)


def _same_org(principal: Principal, organization_id: object) -> bool:
    return organization_id == principal.organization_id


def _holds(principal: Principal, perm: Perm) -> bool:
    return holds_permission(principal, perm)


def _memory_session(principal: Principal) -> bool:
    return not principal.subject_is_publisher_fallback and principal.key_scopes is None


def decide_leftover(principal: Principal, action: Action, target: Target) -> Decision | None:
    """A leftover sync decision, or `None` when `action` is not one of these."""
    if action not in SYNC_ACTIONS:
        return None
    match action:
        case Action.MEMORY_READ_OWN | Action.MEMORY_WRITE_OWN:
            if not isinstance(target, MemoryTarget) or not _same_org(
                principal, target.organization_id
            ):
                return Decision(Reason.NOT_ADMITTED)
            if principal.user_id is None or not _memory_session(principal):
                return Decision(Reason.SESSION_REQUIRED)
            if target.subject_user_id is not None and target.subject_user_id != principal.user_id:
                return Decision(Reason.NOT_ADMITTED)
            return Decision(Reason.ALLOWED)
        case Action.MEMORY_READ_SHARED:
            if not isinstance(target, MemoryTarget) or not _same_org(
                principal, target.organization_id
            ):
                return Decision(Reason.NOT_ADMITTED)
            if current_scope(principal, Perm.CONTEXT_VIEW) >= Scope.SHARED:
                return Decision(Reason.ALLOWED)
            return Decision(Reason.MISSING_PERMISSION)
        case Action.MEMORY_WRITE_SHARED:
            if not isinstance(target, MemoryTarget):
                return Decision(Reason.NOT_ADMITTED)
            if target.library == "project" or target.project_id is not None:
                return Decision(Reason.NOT_ADMITTED)
            return memory_write_shared_org(principal, target)
        case Action.MEMORY_INSPECT:
            if not isinstance(target, MemoryTarget):
                return Decision(Reason.NOT_ADMITTED)
            if app_admin_bypass(principal):
                return Decision(Reason.ALLOWED)
            return Decision(Reason.DEPLOYMENT_ADMIN)
        case Action.MEMORY_ERASE:
            if not isinstance(target, MemoryTarget) or not _same_org(
                principal, target.organization_id
            ):
                return Decision(Reason.NOT_ADMITTED)
            if principal.key_internal:
                return Decision(Reason.NOT_ADMITTED)
            own = (
                target.subject_user_id is not None
                and principal.user_id == target.subject_user_id
                and in_person_for(principal)
            )
            if own or _holds(principal, Perm.MEMBERS_MANAGE):
                return Decision(Reason.ALLOWED)
            return Decision(
                Reason.NOT_IN_PERSON
                if principal.user_id == target.subject_user_id
                else Reason.MISSING_PERMISSION
            )
        case Action.CHANNELS_MANAGE:
            if not isinstance(target, OrganizationTarget) or not _same_org(
                principal, target.organization_id
            ):
                return Decision(Reason.NOT_ADMITTED)
            if _holds(principal, Perm.CHANNELS_MANAGE):
                return Decision(Reason.ALLOWED)
            return Decision(Reason.MISSING_PERMISSION)
        case Action.TELEPHONY_CONSENT:
            if not isinstance(target, TelephonyTarget) or not _same_org(
                principal, target.organization_id
            ):
                return Decision(Reason.NOT_ADMITTED)
            if (
                principal.user_id is None
                or principal.api_key_id is not None
                or principal.routine_id is not None
                or principal.fired_as_creator is not None
                or principal.subject_is_publisher_fallback
                or current_impersonator() is not None
            ):
                return Decision(Reason.NOT_IN_PERSON)
            return Decision(Reason.ALLOWED)
        case Action.TELEPHONY_READ:
            if not isinstance(target, TelephonyTarget) or not _same_org(
                principal, target.organization_id
            ):
                return Decision(Reason.NOT_ADMITTED)
            if target.owner_user_id == principal.user_id or _holds(principal, Perm.CHANNELS_MANAGE):
                return Decision(Reason.ALLOWED)
            return Decision(Reason.NOT_ADMITTED)
        case Action.MCP_MANAGE_SHARED:
            if not isinstance(target, OrganizationTarget) or not _same_org(
                principal, target.organization_id
            ):
                return Decision(Reason.NOT_ADMITTED)
            if current_scope(principal, Perm.MCP_MANAGE) >= Scope.SHARED:
                return Decision(Reason.ALLOWED)
            return Decision(Reason.MISSING_PERMISSION)
        case Action.EVALS_VIEW:
            if not isinstance(target, (EvalTarget, OrganizationTarget)):
                return Decision(Reason.NOT_ADMITTED)
            org_id = target.organization_id
            if not _same_org(principal, org_id):
                return Decision(Reason.NOT_ADMITTED)
            if _holds(principal, Perm.RUNS_VIEW):
                return Decision(Reason.ALLOWED)
            return Decision(Reason.MISSING_PERMISSION)
        case Action.EVALS_SAVE_SUITE:
            if not isinstance(target, EvalTarget) or not _same_org(
                principal, target.organization_id
            ):
                return Decision(Reason.NOT_ADMITTED)
            if (
                principal.user_id is None
                or principal.api_key_id is not None
                or current_impersonator() is not None
            ):
                return Decision(Reason.SESSION_REQUIRED)
            if not _holds(principal, Perm.RUNS_VIEW):
                return Decision(Reason.MISSING_PERMISSION)
            return Decision(Reason.ALLOWED)
        case Action.INVITATIONS_LIST:
            if not isinstance(target, (InvitationTarget, OrganizationTarget)):
                return Decision(Reason.NOT_ADMITTED)
            if not _same_org(principal, target.organization_id):
                return Decision(Reason.NOT_ADMITTED)
            if _holds(principal, Perm.MEMBERS_MANAGE):
                return Decision(Reason.ALLOWED)
            return Decision(Reason.MISSING_PERMISSION)
        case Action.INVITATIONS_REVOKE:
            if not isinstance(target, InvitationTarget) or not _same_org(
                principal, target.organization_id
            ):
                return Decision(Reason.NOT_ADMITTED)
            invitee = (target.invitee_email or "").lower()
            requester = (target.requester_email or "").lower()
            if invitee and requester and invitee == requester:
                return Decision(Reason.ALLOWED)
            if _holds(principal, Perm.MEMBERS_MANAGE):
                return Decision(Reason.ALLOWED)
            return Decision(Reason.MISSING_PERMISSION)
        case Action.BUDGETS_MANAGE:
            if not isinstance(target, OrganizationTarget) or not _same_org(
                principal, target.organization_id
            ):
                return Decision(Reason.NOT_ADMITTED)
            if _holds(principal, Perm.BUDGETS_MANAGE):
                return Decision(Reason.ALLOWED)
            return Decision(Reason.MISSING_PERMISSION)
        case Action.ARTIFACT_CHANGE_OWNER:
            if not isinstance(target, ArtifactOwnerTarget) or not _same_org(
                principal, target.organization_id
            ):
                return Decision(Reason.NOT_ADMITTED)
            as_self = session_as_themselves(
                user_id=principal.user_id,
                api_key_id=principal.api_key_id,
                impersonator_id=current_impersonator(),
            )
            if not as_self:
                return Decision(Reason.NOT_IN_PERSON)
            if (
                principal.user_id == target.owner_user_id
                or target.artifacts_edit_scope is Scope.ALL
            ):
                return Decision(Reason.ALLOWED)
            return Decision(Reason.MISSING_PERMISSION)
        case Action.TABLE_VIEWS_MANAGE:
            if not isinstance(target, TableViewManageTarget) or not _same_org(
                principal, target.organization_id
            ):
                return Decision(Reason.NOT_ADMITTED)
            view = target.view
            if view is None:
                return Decision(Reason.NOT_ADMITTED)
            if (
                view.owner_user_id == principal.subject_id
                or current_scope(principal, Perm.TABLES_EDIT) is Scope.ALL
            ):
                return Decision(Reason.ALLOWED)
            return Decision(Reason.MISSING_PERMISSION)
        case Action.DEPLOYMENT_ADMIN:
            if not isinstance(target, DeploymentAdminTarget):
                return Decision(Reason.NOT_ADMITTED)
            if target.account_is_app_admin:
                return Decision(Reason.ALLOWED)
            return Decision(Reason.DEPLOYMENT_ADMIN)
        case Action.PROMOTIONS_OVERRIDE:
            if not isinstance(target, OrganizationTarget) or not _same_org(
                principal, target.organization_id
            ):
                return Decision(Reason.NOT_ADMITTED)
            if (
                principal.user_id is not None
                and principal.api_key_id is None
                and current_impersonator() is None
                and _holds(principal, Perm.PROMOTIONS_OVERRIDE)
            ):
                return Decision(Reason.ALLOWED)
            return Decision(Reason.NOT_IN_PERSON)
        case _:
            return None


def memory_write_shared_org(principal: Principal, target: MemoryTarget) -> Decision:
    """Organization-library write: `context:edit` at `ALL`, as today's facade."""
    if not _same_org(principal, target.organization_id):
        return Decision(Reason.NOT_ADMITTED)
    if current_scope(principal, Perm.CONTEXT_EDIT) is Scope.ALL:
        return Decision(Reason.ALLOWED)
    return Decision(Reason.MISSING_PERMISSION)
