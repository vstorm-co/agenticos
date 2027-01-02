"""Policy decisions for migrated actions: gaps, KB, approvals, membership, keys, consent."""

from collections.abc import Iterable
from typing import Any, assert_never
from uuid import UUID

from sqlalchemy import false
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import Select

from app.core.permissions import Perm, Scope
from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.db.models.organization import OrgRole
from app.db.models.skill import Skill
from app.services.access import (
    AGENT,
    ARTIFACT,
    COLLECTION,
    CONTEXT,
    DATASET,
    EVENT_SOURCE,
    MCP_CONNECTION,
    PROJECT,
    SECRET,
    SKILL,
    TABLE,
    WORKFLOW,
    ResourceType,
    _scope_allows,
    platform_skill_write_allowed,
)
from app.services.authz.api_key_policy import may_issue_scopes
from app.services.authz.approval_policy import answers_as_person, may_approve_call, may_decide_call
from app.services.authz.collection_policy import allows_kb as policy_allows_kb
from app.services.authz.collection_policy import personal_owner_is_member
from app.services.authz.conversation_policy import may_read_conversation, may_write_conversation
from app.services.authz.custom_role_policy import (
    may_assign_custom_role,
    may_define_custom_role,
    may_manage_custom_roles,
)
from app.services.authz.leftover_policy import decide_leftover
from app.services.authz.list_reach import (
    LISTABLE,
    Empty,
    SeeAll,
    perm_for_action,
    shareable_list_reach,
)
from app.services.authz.memory_policy import may_write_shared_memory
from app.services.authz.policies import app_admin_bypass, current_scope
from app.services.authz.policies import current_scope as _scope
from app.services.authz.policies import holds_permission as _holds
from app.services.authz.shareable import agent_allows, allows_shareable
from app.services.authz.types import (
    Action,
    AgentTarget,
    ApiKeyIssuanceTarget,
    ArtifactConsentTarget,
    ArtifactTarget,
    ContextTarget,
    ConversationTarget,
    Credential,
    CustomRoleAssignTarget,
    CustomRoleDefinitionTarget,
    CustomRoleManageTarget,
    DatasetTarget,
    Decision,
    EvalTarget,
    EventSourceTarget,
    Execution,
    KnowledgeBaseTarget,
    McpConnectionTarget,
    MembershipTarget,
    MemoryTarget,
    NotificationContentTarget,
    OrganizationTarget,
    ParkedCallTarget,
    Principal,
    ProjectTarget,
    Reason,
    SecretTarget,
    SkillTarget,
    TableManageTarget,
    TableTarget,
    Target,
    WorkflowTarget,
    WorkspaceTarget,
)

_SHAREABLE_TYPES: dict[str, ResourceType] = {
    COLLECTION.key: COLLECTION,
    AGENT.key: AGENT,
    SKILL.key: SKILL,
    CONTEXT.key: CONTEXT,
    TABLE.key: TABLE,
    WORKFLOW.key: WORKFLOW,
    SECRET.key: SECRET,
    ARTIFACT.key: ARTIFACT,
    DATASET.key: DATASET,
    EVENT_SOURCE.key: EVENT_SOURCE,
    PROJECT.key: PROJECT,
    MCP_CONNECTION.key: MCP_CONNECTION,
}
from app.services.authz.membership_policy import (
    may_assign_role,
    may_invite,
    may_leave,
    may_manage_members,
    may_manage_roles,
    may_remove_member,
    may_transfer_ownership,
    outranks_role,
)
from app.services.authz.notification_content_policy import org_admin_or_app_admin_visible
from app.services.authz.personal_policy import may_confirm_page_data, session_as_themselves

__all__ = ["AuthorizationService", "app_admin_bypass", "personal_owner_is_member"]


def _admin_bypass(principal: Principal) -> bool:
    """Compatibility alias; prefer :func:`app_admin_bypass`."""
    return app_admin_bypass(principal)


def _admitted(principal: Principal) -> bool:
    """Active org member, app-admin bypass, or an agent acting as itself."""
    return (
        principal.active_member_role is not None
        or app_admin_bypass(principal)
        or principal.principal_agent_id is not None
    )


def _shareable_row_admission(principal: Principal, row: Any) -> Decision | None:
    """`NOT_ADMITTED` when the principal fails tenant/admission; else proceed."""
    org_id = getattr(row, "organization_id", None)
    if org_id is not None and org_id != principal.organization_id:
        return Decision(Reason.NOT_ADMITTED)
    if not _admitted(principal):
        return Decision(Reason.NOT_ADMITTED)
    return None


def _kb_row_admission(principal: Principal, kb: KnowledgeBase) -> Decision | None:
    """Admission for org-scoped KB rows; APP/personal defer to `policy_allows_kb`."""
    if kb.scope != KBScope.ORG.value:
        return None
    if kb.organization_id is not None and kb.organization_id != principal.organization_id:
        return Decision(Reason.NOT_ADMITTED)
    if not _admitted(principal):
        return Decision(Reason.NOT_ADMITTED)
    return None


def _authorize_org_act(principal: Principal, target: OrganizationTarget) -> Decision:
    if target.organization_id != principal.organization_id:
        return Decision(Reason.NOT_ADMITTED)
    if _admitted(principal):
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
        person_may_answer=target.person_may_answer,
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
        person_may_answer=target.person_may_answer,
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
        person_may_answer=target.person_may_answer,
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
    # Same gate as route `require(api_keys:create)`: role, app-admin bypass, and
    # key-scope ceiling (`_holds`). Catalog and empty create both need this.
    if not _holds(principal, Perm.API_KEYS_CREATE):
        return Decision(Reason.MISSING_PERMISSION)
    # Catalog (empty scopes): admission only. Grantable listing stays role-only (F-901).
    if not target.requested_scopes:
        return Decision(Reason.ALLOWED)
    # Create: role grantable scopes ∩ key ceiling — never app-admin bypass (F-901).
    if principal.active_member_role is None:
        return Decision(Reason.NO_ACTIVE_MEMBER)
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
    holds = target.organization_id == principal.organization_id and _holds(
        principal, Perm.ORG_SETTINGS
    )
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

    async def _authorize_shareable(
        self,
        principal: Principal,
        target_row: Any,
        *,
        id_attr: str,
        expected_id: UUID,
        perm: Perm,
        resource_type: ResourceType,
    ) -> Decision:
        row = target_row
        if row is None or getattr(row, id_attr) != expected_id:
            return Decision(Reason.NOT_ADMITTED)
        refused = _shareable_row_admission(principal, row)
        if refused is not None:
            return refused
        assert self.db is not None
        if not await allows_shareable(self.db, principal, row, perm, resource_type=resource_type):
            return Decision(Reason.NOT_ADMITTED)
        return Decision(Reason.ALLOWED)

    async def allows_kb(self, principal: Principal, kb: KnowledgeBase, *, edit: bool) -> bool:
        assert self.db is not None
        return await policy_allows_kb(self.db, principal, kb, edit=edit)

    async def filter_query(self, principal: Principal, action: Action, query: Select) -> Select:
        """AND the listable action's reach predicate onto a product `Select`.

        After F5, Scope.ALL / owner paths usually yield a tenant `ColumnElement`
        from the list predicate (not the `SeeAll` sentinel). `SeeAll` here still
        means leave the `Select` unchanged when a predicate returns it (rare).
        """
        assert self.db is not None
        predicate = LISTABLE.get(action)
        if predicate is None:
            raise ValueError(f"Action {action!s} is not listable")
        reach = await predicate(self.db, principal)
        if reach is Empty:
            return query.where(false())
        if reach is SeeAll:
            return query
        return query.where(reach)

    async def accessible_ids(
        self,
        principal: Principal,
        action: Action,
        resources: Iterable[Any],
    ) -> set[UUID]:
        """Which of `resources` the principal may exercise `action` on (batch twin of row checks)."""
        assert self.db is not None
        if action is Action.CONVERSATIONS_VIEW:
            from app.services.authz.conversation_policy import accessible_conversation_ids

            return await accessible_conversation_ids(self.db, principal, resources)
        if action is Action.WORKSPACES_VIEW:
            from app.services.authz.types import WorkspaceTarget

            reached: set[UUID] = set()
            for resource in resources:
                decision = await self.authorize(
                    principal,
                    Action.WORKSPACES_VIEW,
                    WorkspaceTarget(
                        organization_id=principal.organization_id,
                        workspace_id=resource.id,
                        row=resource,
                    ),
                )
                if decision.allowed:
                    reached.add(resource.id)
            return reached
        mapped = perm_for_action(action)
        if mapped is None:
            raise ValueError(f"Action {action!s} has no shareable batch mapping")
        resource_type_key, perm = mapped
        resources = list(resources)
        if not resources:
            return set()
        if principal.user_id is None:
            resource_type = _SHAREABLE_TYPES.get(resource_type_key)
            if resource_type is None or not principal.acts_as_agent:
                return set()
            return {
                resource.id
                for resource in resources
                if agent_allows(principal, resource, perm, resource_type)
            }

        scope = current_scope(principal, perm)
        reach = await shareable_list_reach(
            self.db,
            principal,
            resource_type_key=resource_type_key,
            perm=perm,
        )
        granted = set() if reach is SeeAll else set(reach) if reach is not Empty else set()
        allowed = {
            resource.id
            for resource in resources
            if resource.organization_id == principal.organization_id
            and (_scope_allows(scope, resource, principal.subject_id) or resource.id in granted)
        }
        if resource_type_key == SKILL.key and perm is Perm.SKILLS_EDIT:
            allowed.difference_update(
                resource.id
                for resource in resources
                if isinstance(resource, Skill)
                and not platform_skill_write_allowed(principal, resource.name)
            )
        if resource_type_key == TABLE.key:
            from app.repositories import task as task_repo
            from app.services.task_access import board_allows

            boards = await task_repo.for_tables(
                self.db,
                [resource.id for resource in resources],
                principal.organization_id,
            )
            for resource in resources:
                if resource.organization_id != principal.organization_id:
                    continue
                board = boards.get(resource.id)
                if board is None:
                    continue
                if await board_allows(self.db, principal, board, perm):
                    allowed.add(resource.id)
                else:
                    allowed.discard(resource.id)
        if resource_type_key == COLLECTION.key:
            # Shareable batch alone treats Scope.ALL as every same-org row; KB
            # personal/APP rules are non-monotonic and live in allows_kb.
            edit = perm is Perm.COLLECTIONS_EDIT
            for resource in resources:
                if resource.id not in allowed or not isinstance(resource, KnowledgeBase):
                    continue
                if not await self.allows_kb(principal, resource, edit=edit):
                    allowed.discard(resource.id)
        return allowed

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
            case Action.ROLES_MANAGE:
                if not isinstance(target, CustomRoleManageTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return may_manage_custom_roles(principal, target)
            case Action.ROLES_DEFINE:
                if not isinstance(target, CustomRoleDefinitionTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return may_define_custom_role(principal, target)
            case Action.ROLES_ASSIGN:
                if not isinstance(target, CustomRoleAssignTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return may_assign_custom_role(principal, target)
            case (
                Action.CONVERSATIONS_VIEW
                | Action.CONVERSATIONS_EDIT
                | Action.CONVERSATIONS_LIST
                | Action.CONVERSATIONS_SEARCH
                | Action.CONVERSATIONS_UNREAD
                | Action.CONVERSATIONS_CONTINUE
                | Action.WORKSPACES_VIEW
                | Action.WORKSPACES_LIST
                | Action.TABLES_MANAGE
                | Action.EVALS_RUN
                | Action.COLLECTIONS_VIEW
                | Action.COLLECTIONS_EDIT
                | Action.AGENTS_VIEW
                | Action.AGENTS_CONFIGURATION
                | Action.AGENTS_EDIT
                | Action.AGENTS_PUBLISH
                | Action.AGENTS_RUN
                | Action.WORKFLOWS_VIEW
                | Action.WORKFLOWS_EDIT
                | Action.WORKFLOWS_RUN
                | Action.SKILLS_VIEW
                | Action.SKILLS_EDIT
                | Action.ARTIFACTS_VIEW
                | Action.ARTIFACTS_EDIT
                | Action.SECRETS_VIEW
                | Action.SECRETS_EDIT
                | Action.DATASETS_VIEW
                | Action.DATASETS_EDIT
                | Action.DATASETS_RUN
                | Action.PROJECTS_VIEW
                | Action.PROJECTS_EDIT
                | Action.PROJECTS_USE
                | Action.CONTEXT_VIEW
                | Action.CONTEXT_EDIT
                | Action.EVENT_SOURCES_VIEW
                | Action.EVENT_SOURCES_EDIT
                | Action.EVENT_SOURCES_USE
                | Action.TABLES_VIEW
                | Action.TABLES_EDIT
                | Action.MCP_MANAGE
                | Action.REQUEST_GAP_CLASSIFICATION
                | Action.CLASSIFY_GAPS
            ):
                return Decision(Reason.NOT_ADMITTED)
            case (
                Action.MEMORY_READ_OWN
                | Action.MEMORY_WRITE_OWN
                | Action.MEMORY_READ_SHARED
                | Action.MEMORY_WRITE_SHARED
                | Action.MEMORY_INSPECT
                | Action.MEMORY_ERASE
                | Action.CHANNELS_MANAGE
                | Action.TELEPHONY_CONSENT
                | Action.TELEPHONY_READ
                | Action.MCP_MANAGE_SHARED
                | Action.EVALS_VIEW
                | Action.EVALS_SAVE_SUITE
                | Action.INVITATIONS_LIST
                | Action.INVITATIONS_REVOKE
                | Action.BUDGETS_MANAGE
                | Action.ARTIFACT_CHANGE_OWNER
                | Action.TABLE_VIEWS_MANAGE
                | Action.DEPLOYMENT_ADMIN
                | Action.PROMOTIONS_OVERRIDE
            ):
                leftover = decide_leftover(principal, action, target)
                if leftover is None:
                    return Decision(Reason.NOT_ADMITTED)
                return leftover
            case _:
                assert_never(action)

    async def authorize(self, principal: Principal, action: Action, target: Target) -> Decision:
        match action:
            case Action.CONVERSATIONS_VIEW:
                if not isinstance(target, ConversationTarget):
                    return Decision(Reason.NOT_ADMITTED)
                assert self.db is not None
                return await may_read_conversation(self.db, principal, target)
            case Action.CONVERSATIONS_EDIT:
                if not isinstance(target, ConversationTarget):
                    return Decision(Reason.NOT_ADMITTED)
                assert self.db is not None
                return await may_write_conversation(self.db, principal, target)
            case Action.WORKSPACES_VIEW:
                if not isinstance(target, WorkspaceTarget):
                    return Decision(Reason.NOT_ADMITTED)
                assert self.db is not None
                from app.services.authz.workspace_policy import may_read_workspace

                return await may_read_workspace(self.db, principal, target)
            case Action.TABLES_MANAGE:
                if not isinstance(target, TableManageTarget):
                    return Decision(Reason.NOT_ADMITTED)
                if target.organization_id != principal.organization_id or target.board is None:
                    return Decision(Reason.NOT_ADMITTED)
                assert self.db is not None
                from app.services.task_access import board_manages

                if await board_manages(self.db, principal, target.board):
                    return Decision(Reason.ALLOWED)
                return Decision(Reason.NOT_ADMITTED)
            case Action.MEMORY_WRITE_SHARED:
                if not isinstance(target, MemoryTarget):
                    return Decision(Reason.NOT_ADMITTED)
                assert self.db is not None
                return await may_write_shared_memory(self.db, principal, target)
            case Action.EVALS_RUN:
                if not isinstance(target, EvalTarget):
                    return Decision(Reason.NOT_ADMITTED)
                if target.organization_id != principal.organization_id:
                    return Decision(Reason.NOT_ADMITTED)
                viewed = self.decide(
                    principal,
                    Action.EVALS_VIEW,
                    EvalTarget(organization_id=target.organization_id),
                )
                if not viewed.allowed:
                    return viewed
                assert self.db is not None
                if target.agent_id is not None:
                    from app.repositories import agent_repo

                    agent = await agent_repo.get(
                        self.db, target.agent_id, organization_id=target.organization_id
                    )
                    ran = await self.authorize(
                        principal,
                        Action.AGENTS_RUN,
                        AgentTarget(agent_id=target.agent_id, row=agent),
                    )
                    if not ran.allowed:
                        return ran
                if target.dataset_id is not None:
                    from app.repositories import dataset_repo

                    dataset = await dataset_repo.get(
                        self.db, target.dataset_id, organization_id=target.organization_id
                    )
                    ran = await self.authorize(
                        principal,
                        Action.DATASETS_RUN,
                        DatasetTarget(dataset_id=target.dataset_id, row=dataset),
                    )
                    if not ran.allowed:
                        return ran
                return Decision(Reason.ALLOWED)
            case Action.COLLECTIONS_VIEW | Action.COLLECTIONS_EDIT:
                if not isinstance(target, KnowledgeBaseTarget):
                    return Decision(Reason.NOT_ADMITTED)
                kb = target.row
                if kb is None or kb.id != target.knowledge_base_id:
                    return Decision(Reason.KB_NOT_FOUND)
                refused = _kb_row_admission(principal, kb)
                if refused is not None:
                    return refused
                if not await self.allows_kb(principal, kb, edit=action is Action.COLLECTIONS_EDIT):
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
                    or not await self.allows_kb(principal, kb, edit=True)
                ):
                    return Decision(Reason.KB_NOT_FOUND)
                return Decision(Reason.ALLOWED)
            case Action.AGENTS_VIEW:
                if not isinstance(target, AgentTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return await self._authorize_shareable(
                    principal,
                    target.row,
                    id_attr="id",
                    expected_id=target.agent_id,
                    perm=Perm.AGENTS_VIEW,
                    resource_type=AGENT,
                )
            case Action.AGENTS_CONFIGURATION:
                if not isinstance(target, AgentTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return await self._authorize_shareable(
                    principal,
                    target.row,
                    id_attr="id",
                    expected_id=target.agent_id,
                    perm=Perm.AGENTS_CONFIGURATION,
                    resource_type=AGENT,
                )
            case Action.AGENTS_EDIT:
                if not isinstance(target, AgentTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return await self._authorize_shareable(
                    principal,
                    target.row,
                    id_attr="id",
                    expected_id=target.agent_id,
                    perm=Perm.AGENTS_EDIT,
                    resource_type=AGENT,
                )
            case Action.AGENTS_PUBLISH:
                if not isinstance(target, AgentTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return await self._authorize_shareable(
                    principal,
                    target.row,
                    id_attr="id",
                    expected_id=target.agent_id,
                    perm=Perm.AGENTS_PUBLISH,
                    resource_type=AGENT,
                )
            case Action.AGENTS_RUN:
                if not isinstance(target, AgentTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return await self._authorize_shareable(
                    principal,
                    target.row,
                    id_attr="id",
                    expected_id=target.agent_id,
                    perm=Perm.AGENTS_RUN,
                    resource_type=AGENT,
                )
            case Action.WORKFLOWS_VIEW:
                if not isinstance(target, WorkflowTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return await self._authorize_shareable(
                    principal,
                    target.row,
                    id_attr="id",
                    expected_id=target.workflow_id,
                    perm=Perm.WORKFLOWS_VIEW,
                    resource_type=WORKFLOW,
                )
            case Action.WORKFLOWS_EDIT:
                if not isinstance(target, WorkflowTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return await self._authorize_shareable(
                    principal,
                    target.row,
                    id_attr="id",
                    expected_id=target.workflow_id,
                    perm=Perm.WORKFLOWS_EDIT,
                    resource_type=WORKFLOW,
                )
            case Action.WORKFLOWS_RUN:
                if not isinstance(target, WorkflowTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return await self._authorize_shareable(
                    principal,
                    target.row,
                    id_attr="id",
                    expected_id=target.workflow_id,
                    perm=Perm.WORKFLOWS_RUN,
                    resource_type=WORKFLOW,
                )
            case Action.SKILLS_VIEW:
                if not isinstance(target, SkillTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return await self._authorize_shareable(
                    principal,
                    target.row,
                    id_attr="id",
                    expected_id=target.skill_id,
                    perm=Perm.SKILLS_VIEW,
                    resource_type=SKILL,
                )
            case Action.SKILLS_EDIT:
                if not isinstance(target, SkillTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return await self._authorize_shareable(
                    principal,
                    target.row,
                    id_attr="id",
                    expected_id=target.skill_id,
                    perm=Perm.SKILLS_EDIT,
                    resource_type=SKILL,
                )
            case Action.ARTIFACTS_VIEW:
                if not isinstance(target, ArtifactTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return await self._authorize_shareable(
                    principal,
                    target.row,
                    id_attr="id",
                    expected_id=target.artifact_id,
                    perm=Perm.ARTIFACTS_VIEW,
                    resource_type=ARTIFACT,
                )
            case Action.SECRETS_VIEW:
                if not isinstance(target, SecretTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return await self._authorize_shareable(
                    principal,
                    target.row,
                    id_attr="id",
                    expected_id=target.secret_id,
                    perm=Perm.SECRETS_VIEW,
                    resource_type=SECRET,
                )
            case Action.DATASETS_VIEW:
                if not isinstance(target, DatasetTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return await self._authorize_shareable(
                    principal,
                    target.row,
                    id_attr="id",
                    expected_id=target.dataset_id,
                    perm=Perm.DATASETS_VIEW,
                    resource_type=DATASET,
                )
            case Action.PROJECTS_VIEW:
                if not isinstance(target, ProjectTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return await self._authorize_shareable(
                    principal,
                    target.row,
                    id_attr="id",
                    expected_id=target.project_id,
                    perm=Perm.PROJECTS_VIEW,
                    resource_type=PROJECT,
                )
            case Action.CONTEXT_VIEW:
                if not isinstance(target, ContextTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return await self._authorize_shareable(
                    principal,
                    target.row,
                    id_attr="id",
                    expected_id=target.context_id,
                    perm=Perm.CONTEXT_VIEW,
                    resource_type=CONTEXT,
                )
            case Action.EVENT_SOURCES_VIEW:
                if not isinstance(target, EventSourceTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return await self._authorize_shareable(
                    principal,
                    target.row,
                    id_attr="id",
                    expected_id=target.event_source_id,
                    perm=Perm.EVENT_SOURCES_VIEW,
                    resource_type=EVENT_SOURCE,
                )
            case Action.TABLES_VIEW:
                if not isinstance(target, TableTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return await self._authorize_shareable(
                    principal,
                    target.row,
                    id_attr="id",
                    expected_id=target.table_id,
                    perm=Perm.TABLES_VIEW,
                    resource_type=TABLE,
                )
            case Action.ARTIFACTS_EDIT:
                if not isinstance(target, ArtifactTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return await self._authorize_shareable(
                    principal,
                    target.row,
                    id_attr="id",
                    expected_id=target.artifact_id,
                    perm=Perm.ARTIFACTS_EDIT,
                    resource_type=ARTIFACT,
                )
            case Action.SECRETS_EDIT:
                if not isinstance(target, SecretTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return await self._authorize_shareable(
                    principal,
                    target.row,
                    id_attr="id",
                    expected_id=target.secret_id,
                    perm=Perm.SECRETS_EDIT,
                    resource_type=SECRET,
                )
            case Action.DATASETS_EDIT:
                if not isinstance(target, DatasetTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return await self._authorize_shareable(
                    principal,
                    target.row,
                    id_attr="id",
                    expected_id=target.dataset_id,
                    perm=Perm.DATASETS_EDIT,
                    resource_type=DATASET,
                )
            case Action.DATASETS_RUN:
                if not isinstance(target, DatasetTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return await self._authorize_shareable(
                    principal,
                    target.row,
                    id_attr="id",
                    expected_id=target.dataset_id,
                    perm=Perm.DATASETS_RUN,
                    resource_type=DATASET,
                )
            case Action.PROJECTS_EDIT:
                if not isinstance(target, ProjectTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return await self._authorize_shareable(
                    principal,
                    target.row,
                    id_attr="id",
                    expected_id=target.project_id,
                    perm=Perm.PROJECTS_EDIT,
                    resource_type=PROJECT,
                )
            case Action.PROJECTS_USE:
                if not isinstance(target, ProjectTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return await self._authorize_shareable(
                    principal,
                    target.row,
                    id_attr="id",
                    expected_id=target.project_id,
                    perm=Perm.PROJECTS_USE,
                    resource_type=PROJECT,
                )
            case Action.CONTEXT_EDIT:
                if not isinstance(target, ContextTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return await self._authorize_shareable(
                    principal,
                    target.row,
                    id_attr="id",
                    expected_id=target.context_id,
                    perm=Perm.CONTEXT_EDIT,
                    resource_type=CONTEXT,
                )
            case Action.EVENT_SOURCES_EDIT:
                if not isinstance(target, EventSourceTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return await self._authorize_shareable(
                    principal,
                    target.row,
                    id_attr="id",
                    expected_id=target.event_source_id,
                    perm=Perm.EVENT_SOURCES_EDIT,
                    resource_type=EVENT_SOURCE,
                )
            case Action.EVENT_SOURCES_USE:
                if not isinstance(target, EventSourceTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return await self._authorize_shareable(
                    principal,
                    target.row,
                    id_attr="id",
                    expected_id=target.event_source_id,
                    perm=Perm.EVENT_SOURCES_USE,
                    resource_type=EVENT_SOURCE,
                )
            case Action.TABLES_EDIT:
                if not isinstance(target, TableTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return await self._authorize_shareable(
                    principal,
                    target.row,
                    id_attr="id",
                    expected_id=target.table_id,
                    perm=Perm.TABLES_EDIT,
                    resource_type=TABLE,
                )
            case Action.MCP_MANAGE:
                if not isinstance(target, McpConnectionTarget):
                    return Decision(Reason.NOT_ADMITTED)
                return await self._authorize_shareable(
                    principal,
                    target.row,
                    id_attr="id",
                    expected_id=target.connection_id,
                    perm=Perm.MCP_MANAGE,
                    resource_type=MCP_CONNECTION,
                )
            case _:
                return self.decide(principal, action, target)
