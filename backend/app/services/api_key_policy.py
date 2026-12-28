"""API-key issuance and management rules owned by the authorization engine.

Issuance never uses the app-admin bypass (F-901): grantable scopes come from
the member role alone. Keys never carry `api_keys:create` / `api_keys:view` / `api_keys:revoke`.
"""

from uuid import UUID

from app.core.permissions import Perm, RoleGrants
from app.services.authz.policies import grantable_for_issuance


def grantable_scopes(
    *, role: str, role_perms: RoleGrants | None = None, key_scopes: frozenset[Perm] | None = None
) -> frozenset[Perm]:
    """Scopes the issuer may put on a new key or OAuth grant."""
    held = grantable_for_issuance(role=role, role_perms=role_perms)
    if key_scopes is not None:
        held &= key_scopes
    return held


def may_issue_scopes(
    *,
    role: str,
    role_perms: RoleGrants | None = None,
    requested: frozenset[Perm],
    impersonator_id: UUID | None,
    key_scopes: frozenset[Perm] | None = None,
) -> bool:
    """Whether every requested scope is grantable and personal MCP is not under impersonation."""
    if not requested <= grantable_scopes(role=role, role_perms=role_perms, key_scopes=key_scopes):
        return False
    return not (Perm.MCP_PERSONAL_USE in requested and impersonator_id is not None)


def refused_scopes(
    *,
    role: str,
    role_perms: RoleGrants | None = None,
    requested: frozenset[Perm],
    key_scopes: frozenset[Perm] | None = None,
) -> list[str]:
    held = grantable_scopes(role=role, role_perms=role_perms, key_scopes=key_scopes)
    return sorted(perm.value for perm in requested if perm not in held)


def may_list_all_org_keys(*, holds_api_keys_view: bool) -> bool:
    """Whether the caller sees every org key (else only their own).

    Pass the effective hold from `PrincipalService.holds(ctx, API_KEYS_VIEW)` so key scopes apply.
    """
    return holds_api_keys_view


def may_revoke_key(
    *,
    holds_api_keys_revoke: bool,
    caller_user_id: UUID,
    key_user_id: UUID,
) -> bool:
    """Whether the caller may revoke this key (own key or manage)."""
    return key_user_id == caller_user_id or holds_api_keys_revoke
