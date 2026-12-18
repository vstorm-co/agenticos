"""Inputs and outcomes of authorization policies owned by the engine."""

from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

from app.core.permissions import Perm, RoleGrants, Scope
from app.db.models.knowledge_base import KnowledgeBase


class Execution(StrEnum):
    REQUEST = "request"
    JOB = "job"
    TRIGGER_FIRE = "trigger_fire"
    WORKFLOW_DISPATCH = "workflow_dispatch"
    SOCKET = "socket"
    CHANNEL = "channel"


class Credential(StrEnum):
    SESSION = "session"
    API_KEY = "api_key"
    NONE = "none"


@dataclass(frozen=True, slots=True)
class Principal:
    """Facts about a named subject at this check, not their effective permissions."""

    subject_id: UUID
    organization_id: UUID
    active_member_role: str | None
    account_is_app_admin: bool
    execution: Execution
    credential: Credential
    impersonator_id: UUID | None
    key_scopes: frozenset[Perm] | None
    deployment_admin_granted: bool
    custom_role_id: UUID | None = None
    role_perms: RoleGrants | None = None


class Action(StrEnum):
    ORG_ACT = "org:act"
    REQUEST_GAP_CLASSIFICATION = "knowledge_gaps:request_classification"
    CLASSIFY_GAPS = "knowledge_gaps:classify"
    COLLECTIONS_VIEW = "collections:view"
    COLLECTIONS_EDIT = "collections:edit"
    APPROVALS_APPROVE = "approvals:approve"
    APPROVALS_REJECT = "approvals:reject"
    MEMBER_CHANGE_ROLE = "member:change_role"
    MEMBER_REMOVE = "member:remove"
    MEMBER_LEAVE = "member:leave"
    MEMBER_TRANSFER = "member:transfer_ownership"
    MEMBER_INVITE = "member:invite"
    API_KEY_ISSUE = "api_key:create"
    API_KEY_SCOPE_CATALOG = "api_key:scope_catalog"
    NOTIFICATION_ORG_ADMIN_CONTENT = "notifications:org_admin_content"
    ARTIFACT_CONFIRM_DATA = "artifacts:confirm_data"


@dataclass(frozen=True, slots=True)
class KnowledgeBaseTarget:
    knowledge_base_id: UUID
    row: KnowledgeBase | None


@dataclass(frozen=True, slots=True)
class OrganizationTarget:
    organization_id: UUID


@dataclass(frozen=True, slots=True)
class ParkedCallTarget:
    """Facts about a parked tool call needed to decide approve vs reject."""

    organization_id: UUID
    acts_for_user_id: UUID | None
    tool_id: str
    always_asks: bool
    platform_call: bool
    content_hidden: bool = False
    subject_is_publisher_fallback: bool = False


@dataclass(frozen=True, slots=True)
class MembershipTarget:
    """Facts for invite / role change / remove / leave / transfer."""

    organization_id: UUID
    target_role: str | None = None
    new_role: str | None = None
    offered_role: str | None = None
    owner_count: int = 0
    member_count: int = 0
    target_perms: RoleGrants | None = None
    offered_perms: RoleGrants | None = None


@dataclass(frozen=True, slots=True)
class ApiKeyIssuanceTarget:
    """Requested scopes for catalog or create (F-901: role-only grantable)."""

    organization_id: UUID
    requested_scopes: frozenset[Perm] = frozenset()


@dataclass(frozen=True, slots=True)
class NotificationContentTarget:
    """Org-scoped vs deployment-wide content that needs org-admin or app-admin."""

    organization_id: UUID | None


@dataclass(frozen=True, slots=True)
class ArtifactConsentTarget:
    """Page data-sharing confirm / edit_data grant (owner or artifacts:edit ALL, as themselves)."""

    organization_id: UUID
    owner_user_id: UUID | None
    artifacts_edit_scope: Scope


Target = (
    KnowledgeBaseTarget
    | OrganizationTarget
    | ParkedCallTarget
    | MembershipTarget
    | ApiKeyIssuanceTarget
    | NotificationContentTarget
    | ArtifactConsentTarget
)


class Reason(StrEnum):
    ALLOWED = "allowed"
    NOT_ADMITTED = "not_admitted"
    NO_ACTIVE_MEMBER = "no_active_member"
    RUNS_VIEW = "runs_view"
    SESSION_REQUIRED = "session_required"
    KB_NOT_FOUND = "kb_not_found"
    PERSON_ONLY = "person_only"
    DEPLOYMENT_ADMIN = "deployment_admin"
    CONTENT_HIDDEN = "content_hidden"
    MISSING_PERMISSION = "missing_permission"
    ROLE_CEILING = "role_ceiling"
    TARGET_IS_OWNER = "target_is_owner"
    LAST_OWNER = "last_owner"
    MUST_TRANSFER = "must_transfer"
    SCOPE_NOT_HELD = "scope_not_held"
    IMPERSONATION = "impersonation"
    NOT_IN_PERSON = "not_in_person"


@dataclass(frozen=True, slots=True)
class Decision:
    reason: Reason

    @property
    def allowed(self) -> bool:
        return self.reason is Reason.ALLOWED
