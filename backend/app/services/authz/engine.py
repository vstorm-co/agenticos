"""Policy decisions for migrated actions: gaps, KB, approvals, membership, keys, consent."""

from collections.abc import Sequence
from dataclasses import replace
from typing import assert_never
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import AuthContext, Perm, Scope
from app.db.models.knowledge_base import KnowledgeBase
from app.db.models.organization import OrgRole
from app.services.api_key_policy import may_issue_scopes
from app.services.approval_policy import answers_as_person, may_approve_call, may_decide_call
from app.services.authz.policies import app_admin_bypass
from app.services.authz.policies import current_scope as _scope
from app.services.authz.policies import holds_permission as _holds
from app.services.authz.principals import PrincipalService
from app.services.authz.types import (
    Action,
    ApiKeyIssuanceTarget,
    ArtifactConsentTarget,
    Credential,
    Decision,
    Execution,
    KnowledgeBaseTarget,
    MembershipTarget,
    NotificationContentTarget,
    OrganizationTarget,
    ParkedCallTarget,
    Principal,
    Reason,
    Target,
)
from app.services.collection_policy import allows_kb as policy_allows_kb
from app.services.collection_policy import listing_view_reach as policy_listing_view_reach
from app.services.collection_policy import personal_owner_is_member
from app.services.membership_policy import (
    may_assign_role,
    may_invite,
    may_leave,
    may_manage_members,
    may_manage_roles,
    may_remove_member,
    may_transfer_ownership,
    outranks_role,
)
from app.services.notification_content_policy import org_admin_or_app_admin_visible
from app.services.personal_policy import may_confirm_page_data, session_as_themselves

__all__ = ["AuthorizationService", "app_admin_bypass", "personal_owner_is_member"]


def _admin_bypass(principal: Principal) -> bool:
    """Compatibility alias; prefer :func:`app_admin_bypass`."""
    return app_admin_bypass(principal)


def _authorize_org_act(principal: Principal, target: OrganizationTarget) -> Decision:
    if target.organization_id != principal.organization_id:
        return Decision(Reason.NOT_ADMITTED)
    if principal.active_member_role is not None:
        return Decision(Reason.ALLOWED)
    if app_admin_bypass(principal):
        return Decision(Reason.ALLOWED)
    return Decision(Reason.NOT_ADMITTED)


def _answers_parked_person(principal: Principal, target: ParkedCallTarget) -> bool:
    return answers_as_person(
        user_id=principal.subject_id,
        person_id=target.acts_for_user_id,
        credential_is_key=principal.credential is Credential.API_KEY,
        subject_is_publisher_fallback=target.subject_is_publisher_fallback,
        impersonator_id=principal.impersonator_id,
    )


def _authorize_parked_reject(principal: Principal, target: ParkedCallTarget) -> Decision:
    if target.organization_id != principal.organization_id:
        return Decision(Reason.NOT_ADMITTED)
    if may_decide_call(
        holds_approvals_decide=_holds(principal, Perm.APPROVALS_DECIDE),
        always_asks=target.always_asks,
        platform_call=target.platform_call,
        answers_as_person=_answers_parked_person(principal, target),
    ):
        return Decision(Reason.ALLOWED)
    return Decision(Reason.NOT_ADMITTED)


def _authorize_parked_approve(principal: Principal, target: ParkedCallTarget) -> Decision:
    if target.organization_id != principal.organization_id:
        return Decision(Reason.NOT_ADMITTED)
    if not may_decide_call(
        holds_approvals_decide=_holds(principal, Perm.APPROVALS_DECIDE),
        always_asks=target.always_asks,
        platform_call=target.platform_call,
        answers_as_person=_answers_parked_person(principal, target),
    ):
        return Decision(Reason.NOT_ADMITTED)
    if target.always_asks and target.content_hidden:
        return Decision(Reason.CONTENT_HIDDEN)
    if target.tool_id == "agenticos_change_deployment" and not app_admin_bypass(principal):
        return Decision(Reason.DEPLOYMENT_ADMIN)
    if may_approve_call(
        holds_approvals_decide=_holds(principal, Perm.APPROVALS_DECIDE),
        is_app_admin=app_admin_bypass(principal),
        tool_id=target.tool_id,
        always_asks=target.always_asks,
        platform_call=target.platform_call,
        answers_as_person=_answers_parked_person(principal, target),
        content_hidden=target.content_hidden,
    ):
        return Decision(Reason.ALLOWED)
    return Decision(Reason.PERSON_ONLY)


def _authorize_member_change_role(principal: Principal, target: MembershipTarget) -> Decision:
    if target.organization_id != principal.organization_id:
        return Decision(Reason.NOT_ADMITTED)
    if target.target_role is None or target.new_role is None:
        return Decision(Reason.NOT_ADMITTED)
    if target.target_role == OrgRole.OWNER.value:
        return Decision(Reason.TARGET_IS_OWNER)
    if app_admin_bypass(principal):
        if may_assign_role(
            requester_role=OrgRole.OWNER.value,
            target_role=target.target_role,
            new_role=target.new_role,
            target_perms=target.target_perms,
            offered_perms=target.offered_perms,
        ):
            return Decision(Reason.ALLOWED)
        return Decision(Reason.ROLE_CEILING)
    if not may_manage_roles(requester_role=principal.active_member_role):
        return Decision(Reason.MISSING_PERMISSION)
    role = principal.active_member_role
    assert role is not None
    if not may_assign_role(
        requester_role=role,
        target_role=target.target_role,
        new_role=target.new_role,
        target_perms=target.target_perms,
        offered_perms=target.offered_perms,
    ):
        return Decision(Reason.ROLE_CEILING)
    return Decision(Reason.ALLOWED)


def _authorize_member_remove(principal: Principal, target: MembershipTarget) -> Decision:
    if target.organization_id != principal.organization_id:
        return Decision(Reason.NOT_ADMITTED)
    if target.target_role is None:
        return Decision(Reason.NOT_ADMITTED)
    # Owner removals always use membership rules. Bypass must not replace the
    # owner-only path — an Owner who is also an app admin may still remove a
    # co-owner when owner_count > 1.
    if target.target_role == OrgRole.OWNER.value:
        if not may_manage_members(requester_role=principal.active_member_role):
            return Decision(
                Reason.TARGET_IS_OWNER if app_admin_bypass(principal) else Reason.MISSING_PERMISSION
            )
        role = principal.active_member_role
        assert role is not None
        if not may_remove_member(
            requester_role=role,
            target_role=target.target_role,
            owner_count=target.owner_count,
            target_perms=target.target_perms,
        ):
            if target.owner_count <= 1:
                return Decision(Reason.LAST_OWNER)
            return Decision(Reason.TARGET_IS_OWNER)
        return Decision(Reason.ALLOWED)
    if app_admin_bypass(principal):
        if outranks_role(OrgRole.OWNER.value, target.target_role, target.target_perms):
            return Decision(Reason.ALLOWED)
        return Decision(Reason.ROLE_CEILING)
    if not may_manage_members(requester_role=principal.active_member_role):
        return Decision(Reason.MISSING_PERMISSION)
    role = principal.active_member_role
    assert role is not None
    if not may_remove_member(
        requester_role=role,
        target_role=target.target_role,
        owner_count=target.owner_count,
        target_perms=target.target_perms,
    ):
        return Decision(Reason.ROLE_CEILING)
    return Decision(Reason.ALLOWED)


def _authorize_member_leave(principal: Principal, target: MembershipTarget) -> Decision:
    if target.organization_id != principal.organization_id:
        return Decision(Reason.NOT_ADMITTED)
    if principal.active_member_role is None:
        return Decision(Reason.NO_ACTIVE_MEMBER)
    if not may_leave(role=principal.active_member_role, member_count=target.member_count):
        return Decision(Reason.MUST_TRANSFER)
    return Decision(Reason.ALLOWED)


def _authorize_member_transfer(principal: Principal, target: MembershipTarget) -> Decision:
    if target.organization_id != principal.organization_id:
        return Decision(Reason.NOT_ADMITTED)
    # Owner-only: app-admin bypass must not transfer (avoids dual-owner when the
    # caller is not the incumbent owner membership being demoted).
    if not may_transfer_ownership(requester_role=principal.active_member_role):
        return Decision(Reason.MISSING_PERMISSION)
    return Decision(Reason.ALLOWED)


def _authorize_member_invite(principal: Principal, target: MembershipTarget) -> Decision:
    if target.organization_id != principal.organization_id:
        return Decision(Reason.NOT_ADMITTED)
    if target.offered_role is None:
        return Decision(Reason.NOT_ADMITTED)
    if app_admin_bypass(principal):
        if target.offered_role == OrgRole.OWNER.value:
            return Decision(Reason.ROLE_CEILING)
        if outranks_role(OrgRole.OWNER.value, target.offered_role, target.offered_perms):
            return Decision(Reason.ALLOWED)
        return Decision(Reason.ROLE_CEILING)
    if not may_invite(
        requester_role=principal.active_member_role,
        offered_role=target.offered_role,
        offered_perms=target.offered_perms,
    ):
        if not may_manage_members(requester_role=principal.active_member_role):
            return Decision(Reason.MISSING_PERMISSION)
        return Decision(Reason.ROLE_CEILING)
    return Decision(Reason.ALLOWED)


def _authorize_api_key_issue(principal: Principal, target: ApiKeyIssuanceTarget) -> Decision:
    if target.organization_id != principal.organization_id:
        return Decision(Reason.NOT_ADMITTED)
    if principal.active_member_role is None:
        return Decision(Reason.NO_ACTIVE_MEMBER)
    # Same gate as route `require(api_keys:create)`: role, app-admin bypass, and
    # key-scope ceiling (`_holds`). Catalog and create both need this.
    if not _holds(principal, Perm.API_KEYS_CREATE):
        return Decision(Reason.MISSING_PERMISSION)
    # Catalog (empty scopes): admission only. Grantable listing stays role-only (F-901).
    if not target.requested_scopes:
        return Decision(Reason.ALLOWED)
    # Create: role grantable scopes ∩ key ceiling — never app-admin bypass (F-901).
    if not may_issue_scopes(
        role=principal.active_member_role,
        role_perms=principal.role_perms,
        requested=target.requested_scopes,
        impersonator_id=principal.impersonator_id,
        key_scopes=principal.key_scopes,
    ):
        if (
            principal.impersonator_id is not None
            and Perm.MCP_PERSONAL_USE in target.requested_scopes
        ):
            return Decision(Reason.IMPERSONATION)
        return Decision(Reason.SCOPE_NOT_HELD)
    return Decision(Reason.ALLOWED)


def _authorize_notification_org_admin(
    principal: Principal, target: NotificationContentTarget
) -> Decision:
    holds = _holds(principal, Perm.ORG_SETTINGS)
    if org_admin_or_app_admin_visible(
        is_app_admin=app_admin_bypass(principal),
        organization_id=target.organization_id,
        holds_org_admin_notification_perm=holds,
    ):
        return Decision(Reason.ALLOWED)
    return Decision(Reason.NOT_ADMITTED)


def _authorize_artifact_confirm(principal: Principal, target: ArtifactConsentTarget) -> Decision:
    if target.organization_id != principal.organization_id:
        return Decision(Reason.NOT_ADMITTED)
    # Sessions present no key; any non-None api_key_id refuses (keys cannot consent).
    as_self = session_as_themselves(
        user_id=principal.subject_id,
        api_key_id=(None if principal.credential is Credential.SESSION else principal.subject_id),
        impersonator_id=principal.impersonator_id,
    )
    if not may_confirm_page_data(
        as_themselves=as_self,
        user_id=principal.subject_id,
        owner_user_id=target.owner_user_id,
        artifacts_edit_scope=target.artifacts_edit_scope,
    ):
        return Decision(Reason.NOT_IN_PERSON if not as_self else Reason.MISSING_PERMISSION)
    return Decision(Reason.ALLOWED)


class AuthorizationService:
    def __init__(self, db: AsyncSession | None = None) -> None:
        self.db = db

    @staticmethod
    def classification_context(principal: Principal) -> AuthContext:
        """Bridge to the legacy KB and classifier services, only for this direct flow.

        A key, an impersonator or a run's stored scope ceiling must never be projected
        onto an unrestricted member context.
        """
        assert principal.active_member_role is not None
        assert principal.credential is not Credential.API_KEY
        assert principal.impersonator_id is None and principal.key_scopes is None
        return PrincipalService._context(
            user_id=principal.subject_id,
            organization_id=principal.organization_id,
            role=principal.active_member_role,
            role_perms=principal.role_perms,
            custom_role_id=principal.custom_role_id,
            account_is_app_admin=principal.account_is_app_admin,
            deployment_admin_granted=principal.deployment_admin_granted,
            execution=principal.execution,
        )

    @staticmethod
    def project_context(principal: Principal) -> AuthContext:
        """Facts → AuthContext for migrated origins (account/execution facts, not bypass)."""
        return PrincipalService._context(
            user_id=principal.subject_id,
            organization_id=principal.organization_id,
            role=principal.active_member_role or "",
            role_perms=principal.role_perms,
            custom_role_id=principal.custom_role_id,
            account_is_app_admin=principal.account_is_app_admin,
            deployment_admin_granted=principal.deployment_admin_granted,
            execution=principal.execution,
        )

    @staticmethod
    def kb_context(principal: Principal) -> AuthContext:
        """Project facts into AuthContext for KB row checks that still use grants."""
        if principal.active_member_role is None:
            return AuthContext.anonymous(principal.organization_id)
        ctx = PrincipalService._context(
            user_id=principal.subject_id,
            organization_id=principal.organization_id,
            role=principal.active_member_role,
            role_perms=principal.role_perms,
            custom_role_id=principal.custom_role_id,
            account_is_app_admin=principal.account_is_app_admin,
            deployment_admin_granted=principal.deployment_admin_granted,
            execution=principal.execution,
        )
        # key_scopes alone ceilings the credential; KB policy does not read api_key_id.
        return replace(ctx, key_scopes=principal.key_scopes)

    async def allows_kb(self, ctx: AuthContext, kb: KnowledgeBase, *, edit: bool) -> bool:
        assert self.db is not None
        return await policy_allows_kb(self.db, ctx, kb, edit=edit)

    async def listing_view_reach(self, ctx: AuthContext) -> tuple[bool, Sequence[UUID]]:
        assert self.db is not None
        return await policy_listing_view_reach(self.db, ctx)

    def decide(self, principal: Principal, action: Action, target: Target) -> Decision:
        """Synchronous authorize for policies that need no DB I/O."""
        match action:
            case Action.ORG_ACT:
                if not isinstance(target, OrganizationTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return _authorize_org_act(principal, target)
            case Action.APPROVALS_APPROVE:
                if not isinstance(target, ParkedCallTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return _authorize_parked_approve(principal, target)
            case Action.APPROVALS_REJECT:
                if not isinstance(target, ParkedCallTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return _authorize_parked_reject(principal, target)
            case Action.MEMBER_CHANGE_ROLE:
                if not isinstance(target, MembershipTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return _authorize_member_change_role(principal, target)
            case Action.MEMBER_REMOVE:
                if not isinstance(target, MembershipTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return _authorize_member_remove(principal, target)
            case Action.MEMBER_LEAVE:
                if not isinstance(target, MembershipTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return _authorize_member_leave(principal, target)
            case Action.MEMBER_TRANSFER:
                if not isinstance(target, MembershipTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return _authorize_member_transfer(principal, target)
            case Action.MEMBER_INVITE:
                if not isinstance(target, MembershipTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return _authorize_member_invite(principal, target)
            case Action.API_KEY_ISSUE | Action.API_KEY_SCOPE_CATALOG:
                if not isinstance(target, ApiKeyIssuanceTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return _authorize_api_key_issue(principal, target)
            case Action.NOTIFICATION_ORG_ADMIN_CONTENT:
                if not isinstance(target, NotificationContentTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return _authorize_notification_org_admin(principal, target)
            case Action.ARTIFACT_CONFIRM_DATA:
                if not isinstance(target, ArtifactConsentTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return _authorize_artifact_confirm(principal, target)
            case (
                Action.COLLECTIONS_VIEW
                | Action.COLLECTIONS_EDIT
                | Action.REQUEST_GAP_CLASSIFICATION
                | Action.CLASSIFY_GAPS
            ):
                return Decision(Reason.NOT_ADMITTED)
            case _:
                assert_never(action)

    async def authorize(self, principal: Principal, action: Action, target: Target) -> Decision:
        match action:
            case Action.COLLECTIONS_VIEW | Action.COLLECTIONS_EDIT:
                if not isinstance(target, KnowledgeBaseTarget):
                    return Decision(Reason.NOT_ADMITTED)
                kb = target.row
                if kb is None or kb.id != target.knowledge_base_id:
                    return Decision(Reason.KB_NOT_FOUND)
                ctx = self.kb_context(principal)
                if not await self.allows_kb(ctx, kb, edit=action is Action.COLLECTIONS_EDIT):
                    return Decision(Reason.KB_NOT_FOUND)
                return Decision(Reason.ALLOWED)
            case Action.REQUEST_GAP_CLASSIFICATION | Action.CLASSIFY_GAPS:
                if not isinstance(target, KnowledgeBaseTarget):
                    return Decision(Reason.NOT_ADMITTED)
                if principal.active_member_role is None:
                    return Decision(Reason.NO_ACTIVE_MEMBER)
                if _scope(principal, Perm.RUNS_VIEW) is not Scope.ALL:
                    return Decision(Reason.RUNS_VIEW)
                if (
                    principal.credential is Credential.API_KEY
                    or principal.impersonator_id is not None
                    or principal.key_scopes is not None
                ):
                    return Decision(Reason.SESSION_REQUIRED)
                if action is Action.REQUEST_GAP_CLASSIFICATION:
                    if (
                        principal.execution is not Execution.REQUEST
                        or principal.credential is not Credential.SESSION
                    ):
                        return Decision(Reason.SESSION_REQUIRED)
                    return Decision(Reason.ALLOWED)
                kb = target.row
                if (
                    kb is None
                    or kb.id != target.knowledge_base_id
                    or kb.organization_id != principal.organization_id
                    or not await self.allows_kb(
                        self.classification_context(principal), kb, edit=True
                    )
                ):
                    return Decision(Reason.KB_NOT_FOUND)
                return Decision(Reason.ALLOWED)
            case _:
                return self.decide(principal, action, target)
