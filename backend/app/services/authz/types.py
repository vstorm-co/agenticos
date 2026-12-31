"""Inputs and outcomes of authorization policies owned by the engine."""

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal
from uuid import UUID

from app.core.exceptions import AuthorizationError
from app.core.permissions import Perm, RoleGrants, Scope
from app.db.models.agent import Agent
from app.db.models.agent_workspace import AgentWorkspace
from app.db.models.artifact import Artifact
from app.db.models.context import ContextFile
from app.db.models.conversation import Conversation
from app.db.models.dataset import Dataset
from app.db.models.event_source import EventSource
from app.db.models.knowledge_base import KnowledgeBase
from app.db.models.mcp_connection import McpConnection
from app.db.models.organization_secret import OrganizationSecret
from app.db.models.project import Project
from app.db.models.skill import Skill
from app.db.models.table_view import TableView
from app.db.models.task_board import TaskBoard
from app.db.models.virtual_table import VirtualTable
from app.db.models.workflow import Workflow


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
    """Facts about who is acting at this check, not their effective permissions.

    `user_id` is optional: anonymous visitors, agents acting as themselves, and
    system cleanup have no person. Operations that require a person read
    :attr:`subject_id`, which fails closed.
    """

    user_id: UUID | None
    organization_id: UUID
    active_member_role: str | None
    account_is_app_admin: bool
    execution: Execution
    credential: Credential
    impersonator_id: UUID | None
    key_scopes: frozenset[Perm] | None
    deployment_admin_granted: bool
    custom_role_id: UUID | None = None
    """Custom role id when `active_member_role` is `custom`."""
    role_perms: RoleGrants | None = None
    """A custom role's permissions, when `active_member_role` is `custom`."""
    principal_agent_id: UUID | None = None
    """The agent this principal *is*, when a run acts as the agent and as no member."""
    agent_grants: frozenset[tuple[str, UUID, str]] = frozenset()
    """`(resource type key, resource id, grant level)` reach for an agent principal."""
    api_key_id: UUID | None = None
    """Presented key, so a rebuilt principal stays an API-key credential."""
    key_internal: bool = False
    """Whether the presented key is a run credential rather than a personal key."""
    channel_identity_id: UUID | None = None
    """The chat account that asked, when the asker is not a person."""
    subject_is_publisher_fallback: bool = False
    """`user_id` is a stand-in for an unidentified asker, or absent for an agent run."""
    fired_as_creator: Literal["schedule", "event"] | None = None
    """Set when a trigger fires acting as its creator, and which kind fired."""
    source_run_id: UUID | None = None
    """Internal credential bound to one run; never supplied by the model."""
    source_conversation_id: UUID | None = None
    """A private chat carried by a platform-issued run credential."""
    routine_id: UUID | None = None
    """Trusted origin set by the trigger worker, never accepted from a public API."""
    routine_source_policy_id: UUID | None = None
    routine_dispatch_id: UUID | None = None
    routine_activation_id: UUID | None = None
    routine_kind: Literal["trigger", "watch"] = "trigger"

    @classmethod
    def anonymous(cls, organization_id: UUID) -> Principal:
        """A principal for a visitor nobody can name.

        No subject, no role, request/session, no admin or key.
        """
        return cls(
            user_id=None,
            organization_id=organization_id,
            active_member_role=None,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )

    @property
    def subject_id(self) -> UUID:
        """The person this principal is, for work that cannot be done by nobody."""
        if self.user_id is None:
            raise AuthorizationError(
                message="This needs a signed-in subject, and this request has none",
                details={"org_id": str(self.organization_id)},
            )
        return self.user_id

    @property
    def is_anonymous(self) -> bool:
        """Whether there is a person behind this principal."""
        return self.user_id is None

    @property
    def acts_as_agent(self) -> bool:
        """Whether this run is the agent itself rather than a member or a visitor."""
        return self.principal_agent_id is not None

    @property
    def runs_for_member(self) -> bool:
        """Whether `user_id` is a member whose own current authority this run carries."""
        return self.user_id is not None and (
            not self.subject_is_publisher_fallback or self.routine_id is not None
        )


class Action(StrEnum):
    ORG_ACT = "org:act"
    REQUEST_GAP_CLASSIFICATION = "knowledge_gaps:request_classification"
    CLASSIFY_GAPS = "knowledge_gaps:classify"
    COLLECTIONS_VIEW = "collections:view"
    COLLECTIONS_EDIT = "collections:edit"
    AGENTS_VIEW = "agents:view"
    AGENTS_CONFIGURATION = "agents:configuration"
    AGENTS_EDIT = "agents:edit"
    AGENTS_PUBLISH = "agents:publish"
    AGENTS_RUN = "agents:run"
    WORKFLOWS_VIEW = "workflows:view"
    WORKFLOWS_EDIT = "workflows:edit"
    WORKFLOWS_RUN = "workflows:run"
    SKILLS_VIEW = "skills:view"
    SKILLS_EDIT = "skills:edit"
    ARTIFACTS_VIEW = "artifacts:view"
    ARTIFACTS_EDIT = "artifacts:edit"
    SECRETS_VIEW = "secrets:view"
    SECRETS_EDIT = "secrets:edit"
    DATASETS_VIEW = "datasets:view"
    DATASETS_EDIT = "datasets:edit"
    DATASETS_RUN = "datasets:run"
    PROJECTS_VIEW = "projects:view"
    PROJECTS_EDIT = "projects:edit"
    PROJECTS_USE = "projects:use"
    CONTEXT_VIEW = "context:view"
    CONTEXT_EDIT = "context:edit"
    EVENT_SOURCES_VIEW = "event_sources:view"
    EVENT_SOURCES_EDIT = "event_sources:edit"
    EVENT_SOURCES_USE = "event_sources:use"
    TABLES_VIEW = "tables:view"
    TABLES_EDIT = "tables:edit"
    MCP_MANAGE = "mcp:manage"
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
    ROLES_MANAGE = "roles:manage"
    ROLES_DEFINE = "roles:define"
    ROLES_ASSIGN = "roles:assign"
    CONVERSATIONS_VIEW = "conversations:view"
    CONVERSATIONS_EDIT = "conversations:edit"
    CONVERSATIONS_LIST = "conversations:list"
    CONVERSATIONS_SEARCH = "conversations:search"
    CONVERSATIONS_UNREAD = "conversations:unread"
    CONVERSATIONS_CONTINUE = "conversations:continue"
    TABLES_MANAGE = "tables:manage"
    TABLE_VIEWS_MANAGE = "table_views:manage"
    MEMORY_READ_OWN = "memory:read_own"
    MEMORY_WRITE_OWN = "memory:write_own"
    MEMORY_READ_SHARED = "memory:read_shared"
    MEMORY_WRITE_SHARED = "memory:write_shared"
    MEMORY_INSPECT = "memory:inspect"
    MEMORY_ERASE = "memory:erase"
    CHANNELS_MANAGE = "channels:manage"
    TELEPHONY_CONSENT = "telephony:consent"
    TELEPHONY_READ = "telephony:read"
    MCP_MANAGE_SHARED = "mcp:manage_shared"
    EVALS_VIEW = "evals:view"
    EVALS_RUN = "evals:run"
    EVALS_SAVE_SUITE = "evals:save_suite"
    INVITATIONS_LIST = "invitations:list"
    INVITATIONS_REVOKE = "invitations:revoke"
    BUDGETS_MANAGE = "budgets:manage"
    ARTIFACT_CHANGE_OWNER = "artifacts:change_owner"
    WORKSPACES_VIEW = "workspaces:view"
    WORKSPACES_LIST = "workspaces:list"
    DEPLOYMENT_ADMIN = "deployment:admin"
    PROMOTIONS_OVERRIDE = "promotions:override"


@dataclass(frozen=True, slots=True)
class KnowledgeBaseTarget:
    knowledge_base_id: UUID
    row: KnowledgeBase | None


@dataclass(frozen=True, slots=True)
class AgentTarget:
    agent_id: UUID
    row: Agent | None


@dataclass(frozen=True, slots=True)
class WorkflowTarget:
    workflow_id: UUID
    row: Workflow | None


@dataclass(frozen=True, slots=True)
class SkillTarget:
    skill_id: UUID
    row: Skill | None


@dataclass(frozen=True, slots=True)
class ArtifactTarget:
    artifact_id: UUID
    row: Artifact | None


@dataclass(frozen=True, slots=True)
class SecretTarget:
    secret_id: UUID
    row: OrganizationSecret | None


@dataclass(frozen=True, slots=True)
class DatasetTarget:
    dataset_id: UUID
    row: Dataset | None


@dataclass(frozen=True, slots=True)
class ProjectTarget:
    project_id: UUID
    row: Project | None


@dataclass(frozen=True, slots=True)
class ContextTarget:
    context_id: UUID
    row: ContextFile | None


@dataclass(frozen=True, slots=True)
class EventSourceTarget:
    event_source_id: UUID
    row: EventSource | None


@dataclass(frozen=True, slots=True)
class TableTarget:
    table_id: UUID
    row: VirtualTable | None


@dataclass(frozen=True, slots=True)
class McpConnectionTarget:
    connection_id: UUID
    row: McpConnection | None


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
    person_may_answer: bool = False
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


@dataclass(frozen=True, slots=True)
class CustomRoleManageTarget:
    """Facts for defining, changing or deleting a custom role.

    `held` is the re-read membership's permissions, without app-admin bypass.
    `impersonating` is today's `current_impersonator()` check, not a principal field.
    """

    organization_id: UUID
    held: dict[Perm, Scope] | None
    impersonating: bool


@dataclass(frozen=True, slots=True)
class CustomRoleDefinitionTarget:
    """Facts for the permissions a custom role may hold.

    `held` is the requester's membership permissions. `requested` is the set
    being written; `existing` is the role as it stands, when a change or delete
    must also stay below the requester.
    """

    organization_id: UUID
    held: dict[Perm, Scope]
    requested: dict[Perm, Scope] | None = None
    existing: dict[Perm, Scope] | None = None


@dataclass(frozen=True, slots=True)
class CustomRoleAssignTarget:
    """Facts for handing out a built-in or custom role.

    `custom_role_id` is set when the choice is a custom role. `perms` is what
    that choice holds. The assigner's ceiling is the membership, without
    app-admin bypass.
    """

    organization_id: UUID
    custom_role_id: UUID | None
    perms: dict[Perm, Scope]


@dataclass(frozen=True, slots=True)
class ConversationTarget:
    """Facts for opening or changing one conversation.

    `reader_id` is the person being asked about, which is not always
    `principal.user_id`: a batch asks each reader as themselves with no
    request context. `ctx` is that request context when the caller has one;
    a project chat with none builds a live membership, and a trigger log
    with none stays closed. `turn` is the write that adds a message; other
    writes leave it false.
    """

    conversation_id: UUID
    row: Conversation | None
    reader_id: UUID
    ctx: Principal | None = None
    turn: bool = False


@dataclass(frozen=True, slots=True)
class MemoryTarget:
    """Facts for a personal or shared memory decision."""

    organization_id: UUID
    subject_user_id: UUID | None = None
    library: Literal["personal", "organization", "project", "group"] | None = None
    project_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class ArtifactOwnerTarget:
    """Facts for handing a page to someone else."""

    organization_id: UUID
    owner_user_id: UUID | None
    artifacts_edit_scope: Scope


@dataclass(frozen=True, slots=True)
class TableManageTarget:
    """Facts for renaming or reshaping a task board."""

    organization_id: UUID
    board: TaskBoard | None


@dataclass(frozen=True, slots=True)
class TableViewManageTarget:
    """Facts for changing or deleting a table view."""

    organization_id: UUID
    view: TableView | None


@dataclass(frozen=True, slots=True)
class InvitationTarget:
    """Facts for listing or revoking an invitation."""

    organization_id: UUID
    invitee_email: str | None = None
    requester_email: str | None = None


@dataclass(frozen=True, slots=True)
class TelephonyTarget:
    """Facts for a phone consent or call read."""

    organization_id: UUID
    owner_user_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class EvalTarget:
    """Facts for viewing or running evals on an agent and dataset."""

    organization_id: UUID
    agent_id: UUID | None = None
    dataset_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class WorkspaceTarget:
    """Facts for reading one agent workspace."""

    organization_id: UUID
    workspace_id: UUID
    row: AgentWorkspace | None = None
    conversation_id: UUID | None = None
    project_id: UUID | None = None
    coding_account_id: UUID | None = None
    recovery: bool = False


@dataclass(frozen=True, slots=True)
class DeploymentAdminTarget:
    """Installation admin, independent of organization membership."""

    account_is_app_admin: bool


Target = (
    KnowledgeBaseTarget
    | AgentTarget
    | WorkflowTarget
    | SkillTarget
    | ArtifactTarget
    | SecretTarget
    | DatasetTarget
    | ProjectTarget
    | ContextTarget
    | EventSourceTarget
    | TableTarget
    | McpConnectionTarget
    | OrganizationTarget
    | ParkedCallTarget
    | MembershipTarget
    | ApiKeyIssuanceTarget
    | NotificationContentTarget
    | ArtifactConsentTarget
    | CustomRoleManageTarget
    | CustomRoleDefinitionTarget
    | CustomRoleAssignTarget
    | ConversationTarget
    | MemoryTarget
    | ArtifactOwnerTarget
    | TableManageTarget
    | TableViewManageTarget
    | InvitationTarget
    | TelephonyTarget
    | EvalTarget
    | WorkspaceTarget
    | DeploymentAdminTarget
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
    NOT_IN_CUSTOM_ROLES = "not_in_custom_roles"


@dataclass(frozen=True, slots=True)
class Decision:
    reason: Reason

    @property
    def allowed(self) -> bool:
        return self.reason is Reason.ALLOWED
