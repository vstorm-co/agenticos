"""Policy decisions for migrated actions: gap classification and knowledge-base access."""

from collections.abc import Sequence
from dataclasses import replace
from typing import assert_never
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import ROLE_PERMS, AuthContext, Perm, Scope
from app.db.models.knowledge_base import KnowledgeBase
from app.services.authz.principals import PrincipalService
from app.services.authz.types import (
    Action,
    Credential,
    Decision,
    Execution,
    KnowledgeBaseTarget,
    OrganizationTarget,
    Principal,
    Reason,
    Target,
)
from app.services.collection_policy import allows_kb as policy_allows_kb
from app.services.collection_policy import listing_view_reach as policy_listing_view_reach
from app.services.collection_policy import personal_owner_is_member

__all__ = ["AuthorizationService", "personal_owner_is_member"]


def _admin_bypass(principal: Principal) -> bool:
    return (
        principal.account_is_app_admin
        and principal.execution in (Execution.REQUEST, Execution.SOCKET)
        and (
            principal.credential is Credential.SESSION
            or (
                principal.execution is Execution.REQUEST
                and principal.credential is Credential.API_KEY
                and principal.deployment_admin_granted
            )
        )
    )


def _authorize_org_act(principal: Principal, target: OrganizationTarget) -> Decision:
    if target.organization_id != principal.organization_id:
        return Decision(Reason.NOT_ADMITTED)
    if principal.active_member_role is not None:
        return Decision(Reason.ALLOWED)
    if principal.account_is_app_admin and principal.execution in (
        Execution.REQUEST,
        Execution.SOCKET,
    ):
        return Decision(Reason.ALLOWED)
    return Decision(Reason.NOT_ADMITTED)


def _scope(principal: Principal, perm: Perm) -> Scope:
    if principal.key_scopes is not None and perm not in principal.key_scopes:
        return Scope.NONE
    if _admin_bypass(principal):
        return Scope.ALL
    return ROLE_PERMS.get(principal.active_member_role or "", {}).get(perm, Scope.NONE)


class AuthorizationService:
    def __init__(self, db: AsyncSession) -> None:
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
            app_admin=_admin_bypass(principal),
        )

    @staticmethod
    def project_context(principal: Principal) -> AuthContext:
        """Facts → AuthContext for migrated origins; `is_app_admin` follows `_admin_bypass`."""
        return PrincipalService._context(
            user_id=principal.subject_id,
            organization_id=principal.organization_id,
            role=principal.active_member_role or "",
            app_admin=_admin_bypass(principal),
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
            app_admin=_admin_bypass(principal),
        )
        # key_scopes alone ceilings the credential; KB policy does not read api_key_id.
        return replace(ctx, key_scopes=principal.key_scopes)

    async def allows_kb(self, ctx: AuthContext, kb: KnowledgeBase, *, edit: bool) -> bool:
        return await policy_allows_kb(self.db, ctx, kb, edit=edit)

    async def listing_view_reach(self, ctx: AuthContext) -> tuple[bool, Sequence[UUID]]:
        return await policy_listing_view_reach(self.db, ctx)

    async def authorize(self, principal: Principal, action: Action, target: Target) -> Decision:
        match action:
            case Action.ORG_ACT:
                if not isinstance(target, OrganizationTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return _authorize_org_act(principal, target)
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
            case _:
                assert_never(action)

        if principal.active_member_role is None:
            return Decision(Reason.NO_ACTIVE_MEMBER)
        if _scope(principal, Perm.RUNS_VIEW) is not Scope.ALL:
            return Decision(Reason.RUNS_VIEW)
        # A direct check is submitted from a session. No key delegation or
        # impersonation is recorded in its payload, so neither may start one.
        if (
            principal.credential is Credential.API_KEY
            or principal.impersonator_id is not None
            or principal.key_scopes is not None
        ):
            return Decision(Reason.SESSION_REQUIRED)
        match action:
            case Action.REQUEST_GAP_CLASSIFICATION:
                if (
                    principal.execution is not Execution.REQUEST
                    or principal.credential is not Credential.SESSION
                ):
                    return Decision(Reason.SESSION_REQUIRED)
            case Action.CLASSIFY_GAPS:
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
            case _:
                assert_never(action)
        return Decision(Reason.ALLOWED)
