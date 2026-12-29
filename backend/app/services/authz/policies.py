"""Named engine helpers shared by AuthorizationService and permission lookups.

`app_admin_bypass` is the single rule for whether an account admin gets every
permission at this check. Call sites must not re-derive it from `is_app_admin`
alone when they have principal facts.
"""

from app.core.permissions import (
    OrgRoleName,
    Perm,
    RoleGrants,
    Scope,
    role_has,
    role_perms_of,
)
from app.services.authz.types import Credential, Execution, Principal

# Scopes a person may hold but may never put on a key they issue (R-068 family).
_NOT_GRANTABLE_ON_KEY = frozenset({Perm.API_KEYS_CREATE, Perm.API_KEYS_VIEW, Perm.API_KEYS_REVOKE})


def app_admin_bypass(principal: Principal) -> bool:
    """Whether the app-admin bypass applies for this principal at this check.

    Live request or socket, with a session or a key that carries `deployment:admin`.
    Deferred work never gets it.
    """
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


def effective_permissions(
    *,
    role: str,
    role_perms: RoleGrants | None = None,
    key_scopes: frozenset[Perm] | None,
    bypass: bool,
) -> dict[Perm, Scope]:
    """Role (or full catalog under bypass), then key-scope ceiling."""
    held = dict.fromkeys(Perm, Scope.ALL) if bypass else role_perms_of(role, role_perms)
    if key_scopes is not None:
        return {perm: scope for perm, scope in held.items() if perm in key_scopes}
    return held


def current_scope(principal: Principal, perm: Perm) -> Scope:
    """How far `perm` reaches for this principal, including bypass and key ceiling."""
    if principal.key_scopes is not None and perm not in principal.key_scopes:
        return Scope.NONE
    if app_admin_bypass(principal):
        return Scope.ALL
    return role_perms_of(principal.active_member_role or "", principal.role_perms).get(
        perm, Scope.NONE
    )


def holds_permission(principal: Principal, perm: Perm) -> bool:
    return current_scope(principal, perm) is not Scope.NONE


def key_allows(key_scopes: frozenset[Perm] | None, perm: Perm) -> bool:
    """Whether the credential was issued for `perm` at all (sessions always)."""
    return key_scopes is None or perm in key_scopes


def grantable_for_issuance(
    *,
    role: str,
    role_perms: RoleGrants | None = None,
    account_is_app_admin: bool = False,
) -> frozenset[Perm]:
    """Scopes a caller may put on a new key or OAuth grant.

    Uses the **member role only** — never the app-admin bypass (F-901). An app
    admin who is a Viewer cannot issue `runs:view` they do not hold as a member.
    """
    del account_is_app_admin  # explicit: bypass must not widen issuance
    held = role_perms_of(role, role_perms)
    return frozenset(perm for perm in held if perm not in _NOT_GRANTABLE_ON_KEY)


def can_create_run_artifact(member: Principal | None) -> bool:
    """Can this current membership publish a new page through an Apps-enabled agent?

    Built-in roles have always been able to publish through an authorized run,
    including an Operator who cannot save a chat visual directly. Custom roles
    opt in through the create permission. A missing membership grants neither.
    """
    if member is None or member.active_member_role is None:
        return False
    return member.active_member_role in OrgRoleName or role_has(
        member.active_member_role, Perm.ARTIFACTS_CREATE, member.role_perms
    )
