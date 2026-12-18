"""Policy decisions for migrated actions: gaps, KB, approvals, membership, keys, consent."""

from collections.abc import Iterable, Sequence
from dataclasses import replace
from typing import Any, assert_never
from uuid import UUID

from sqlalchemy import false
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import Select

from app.core.permissions import AuthContext, Perm, Scope, assignable_roles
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
from app.services.api_key_policy import may_issue_scopes
from app.services.approval_policy import answers_as_person, may_approve_call, may_decide_call
from app.services.authz.list_reach import (
    LISTABLE,
    Empty,
    SeeAll,
    collections_view_reach,
    perm_for_action,
    shareable_list_reach,
)
from app.services.authz.policies import app_admin_bypass, current_scope
from app.services.authz.policies import current_scope as _scope
from app.services.authz.policies import holds_permission as _holds
from app.services.authz.principals import PrincipalService
from app.services.authz.shareable import allows_shareable
from app.services.authz.types import (
    Action,
    AgentTarget,
    ApiKeyIssuanceTarget,
    ArtifactConsentTarget,
    ArtifactTarget,
    ContextTarget,
    Credential,
    DatasetTarget,
    Decision,
    EventSourceTarget,
    Execution,
    KnowledgeBaseTarget,
    McpConnectionTarget,
    MembershipTarget,
    NotificationContentTarget,
    OrganizationTarget,
    ParkedCallTarget,
    Principal,
    ProjectTarget,
    Reason,
    SecretTarget,
    SkillTarget,
    TableTarget,
    Target,
    WorkflowTarget,
)
from app.services.collection_policy import allows_kb as policy_allows_kb
from app.services.collection_policy import personal_owner_is_member
from app.services.membership_policy import (
    may_assign_role,
    may_invite,
    may_leave,
    may_manage_members,
    may_manage_roles,
    may_remove_member,
    may_transfer_ownership,
)
from app.services.notification_content_policy import org_admin_or_app_admin_visible
from app.services.personal_policy import may_confirm_page_data, session_as_themselves

__all__ = ["AuthorizationService", "app_admin_bypass", "personal_owner_is_member"]


def _admin_bypass(principal: Principal) -> bool:
    """Compatibility alias; prefer :func:`app_admin_bypass`."""
    return app_admin_bypass(principal)


def _admitted(principal: Principal) -> bool:
    """Active org member or app-admin bypass (parity with `org:act` row policy)."""
    return principal.active_member_role is not None or app_admin_bypass(principal)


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
        ceiling = assignable_roles(OrgRole.OWNER.value)
        if target.target_role in ceiling and target.new_role in ceiling:
            return Decision(Reason.ALLOWED)
        return Decision(Reason.ROLE_CEILING)
    if not may_manage_roles(requester_role=principal.active_member_role):
        return Decision(Reason.MISSING_PERMISSION)
    role = principal.active_member_role
    assert role is not None
    if not may_assign_role(
        requester_role=role, target_role=target.target_role, new_role=target.new_role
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
            requester_role=role, target_role=target.target_role, owner_count=target.owner_count
        ):
            if target.owner_count <= 1:
                return Decision(Reason.LAST_OWNER)
            return Decision(Reason.TARGET_IS_OWNER)
        return Decision(Reason.ALLOWED)
    if app_admin_bypass(principal):
        if target.target_role in assignable_roles(OrgRole.OWNER.value):
            return Decision(Reason.ALLOWED)
        return Decision(Reason.ROLE_CEILING)
    if not may_manage_members(requester_role=principal.active_member_role):
        return Decision(Reason.MISSING_PERMISSION)
    role = principal.active_member_role
    assert role is not None
    if not may_remove_member(
        requester_role=role, target_role=target.target_role, owner_count=target.owner_count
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
        if target.offered_role in assignable_roles(OrgRole.OWNER.value):
            return Decision(Reason.ALLOWED)
        return Decision(Reason.ROLE_CEILING)
    if not may_invite(
        requester_role=principal.active_member_role, offered_role=target.offered_role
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
            account_is_app_admin=principal.account_is_app_admin,
            deployment_admin_granted=principal.deployment_admin_granted,
            execution=principal.execution,
        )

    @staticmethod
    def kb_context(principal: Principal) -> AuthContext:
        """Project facts into AuthContext for KB / shareable row checks that still use grants.

        Live app-admin bypass without a membership row keeps the subject (and
        account facts) so `allows_shareable` / `allows_kb` can apply Scope.ALL.
        Non-bypass non-members stay anonymous.
        """
        if principal.active_member_role is None and not app_admin_bypass(principal):
            return AuthContext.anonymous(principal.organization_id)
        ctx = PrincipalService._context(
            user_id=principal.subject_id,
            organization_id=principal.organization_id,
            role=principal.active_member_role or "",
            account_is_app_admin=principal.account_is_app_admin,
            deployment_admin_granted=principal.deployment_admin_granted,
            execution=principal.execution,
        )
        # key_scopes alone ceilings the credential; KB policy does not read api_key_id.
        return replace(ctx, key_scopes=principal.key_scopes)

    shareable_context = kb_context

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
        ctx = self.shareable_context(principal)
        if not await allows_shareable(self.db, ctx, row, perm, resource_type=resource_type):
            return Decision(Reason.NOT_ADMITTED)
        return Decision(Reason.ALLOWED)

    async def allows_kb(self, ctx: AuthContext, kb: KnowledgeBase, *, edit: bool) -> bool:
        assert self.db is not None
        return await policy_allows_kb(self.db, ctx, kb, edit=edit)

    async def collections_view_list_reach(
        self, principal: Principal
    ) -> tuple[bool, Sequence[UUID]]:
        """`see_all_org` and grant ids for collections:view (Principal-native)."""
        assert self.db is not None
        reach = await collections_view_reach(self.db, principal)
        if reach is SeeAll:
            return True, []
        if reach is Empty:
            return False, []
        return False, list(reach)

    async def listing_view_reach(self, ctx: AuthContext) -> tuple[bool, Sequence[UUID]]:
        assert self.db is not None
        if ctx.is_anonymous:
            return False, []
        principal = PrincipalService.context_facts(ctx)
        return await self.collections_view_list_reach(principal)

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
        mapped = perm_for_action(action)
        if mapped is None:
            raise ValueError(f"Action {action!s} has no shareable batch mapping")
        resource_type_key, perm = mapped
        resources = list(resources)
        if not resources:
            return set()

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
            ctx = self.shareable_context(principal)
            allowed.difference_update(
                resource.id
                for resource in resources
                if isinstance(resource, Skill)
                and not platform_skill_write_allowed(ctx, resource.name)
            )
        if resource_type_key == TABLE.key:
            from app.services.task_access import table_access

            ctx = self.shareable_context(principal)
            for resource in resources:
                if resource.organization_id == principal.organization_id:
                    managed = await table_access(self.db, ctx, resource.id, perm)
                    if managed is True:
                        allowed.add(resource.id)
                    elif managed is False:
                        allowed.discard(resource.id)
        if resource_type_key == COLLECTION.key:
            # Shareable batch alone treats Scope.ALL as every same-org row; KB
            # personal/APP rules are non-monotonic and live in allows_kb.
            ctx = self.kb_context(principal)
            edit = perm is Perm.COLLECTIONS_EDIT
            for resource in resources:
                if resource.id not in allowed or not isinstance(resource, KnowledgeBase):
                    continue
                if not await self.allows_kb(ctx, resource, edit=edit):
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
            case (
                Action.COLLECTIONS_VIEW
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
                refused = _kb_row_admission(principal, kb)
                if refused is not None:
                    return refused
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
