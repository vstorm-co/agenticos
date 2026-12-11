"""Policy decisions shared by the direct classification request and its worker."""

from typing import assert_never

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import ROLE_PERMS, AuthContext, Perm, Scope
from app.services.authz.principals import PrincipalService
from app.services.authz.types import (
    Action,
    Credential,
    Decision,
    Execution,
    KnowledgeBaseTarget,
    Principal,
    Reason,
)
from app.services.collection_access import writable_kb


def _admin_bypass(principal: Principal) -> bool:
    return (
        principal.account_is_app_admin
        and principal.execution is Execution.REQUEST
        and (
            principal.credential is Credential.SESSION
            or (principal.credential is Credential.API_KEY and principal.deployment_admin_granted)
        )
    )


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

    async def authorize(
        self, principal: Principal, action: Action, target: KnowledgeBaseTarget
    ) -> Decision:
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
                    or not await writable_kb(self.db, self.classification_context(principal), kb)
                ):
                    return Decision(Reason.KB_NOT_FOUND)
            case _:
                assert_never(action)
        return Decision(Reason.ALLOWED)
