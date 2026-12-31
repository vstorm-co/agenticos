"""List reach sentinels and predicates for engine-owned `filter_query`.

Reach helpers may return `SeeAll` when visibility/grant predicates are skipped
(Scope.ALL). List predicates translate that sentinel into a tenant clause (F5)
before `filter_query` ANDs SQL onto the product `Select`.
"""

from collections.abc import Awaitable, Callable, Sequence
from enum import Enum, auto
from typing import Any, Final
from uuid import UUID

from sqlalchemy import ColumnElement, and_, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import Perm, Scope
from app.db.models.agent import Agent
from app.db.models.artifact import Artifact
from app.db.models.context import ContextFile
from app.db.models.dataset import Dataset
from app.db.models.event_source import EventSource
from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.db.models.mcp_connection import McpConnection
from app.db.models.organization_secret import OrganizationSecret
from app.db.models.project import Project
from app.db.models.resource_grant import GrantLevel
from app.db.models.skill import Skill
from app.db.models.virtual_table import VirtualTable
from app.db.models.workflow import Workflow
from app.repositories import resource_grant_repo
from app.repositories._visibility import reached_by_scope, visible_to_caller
from app.services.access import (
    _PERM_MIN_GRANT,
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
)
from app.services.authz.policies import app_admin_bypass, current_scope, key_allows
from app.services.authz.types import (
    Action,
    AgentTarget,
    ArtifactTarget,
    ContextTarget,
    DatasetTarget,
    EventSourceTarget,
    KnowledgeBaseTarget,
    McpConnectionTarget,
    Principal,
    ProjectTarget,
    SecretTarget,
    SkillTarget,
    TableTarget,
    Target,
    WorkflowTarget,
)


class _Reach(Enum):
    """Distinct outcomes when no grant-ID sequence is needed."""

    SEE_ALL = auto()
    EMPTY = auto()


SeeAll: Final = _Reach.SEE_ALL
Empty: Final = _Reach.EMPTY

type ListReach = ColumnElement[bool] | _Reach

type ListReachPredicate = Callable[[AsyncSession, Principal], Awaitable[ListReach]]


def _org_collections_view_clause(
    principal: Principal, *, shared_ids: Sequence[UUID]
) -> ColumnElement[bool]:
    """Org-row reach for collections:view; non-org rows are left to product filters."""
    org_reach = and_(
        KnowledgeBase.scope == KBScope.ORG.value,
        KnowledgeBase.organization_id == principal.organization_id,
        visible_to_caller(
            KnowledgeBase.owner_user_id,
            KnowledgeBase.visibility,
            KnowledgeBase.id,
            user_id=principal.subject_id,
            scope=current_scope(principal, Perm.COLLECTIONS_VIEW),
            shared_ids=shared_ids,
        ),
    )
    return or_(KnowledgeBase.scope != KBScope.ORG.value, org_reach)


async def collections_view_reach(db: AsyncSession, principal: Principal) -> _Reach | Sequence[UUID]:
    """Extra org KB ids and scope encoding for collections:view (`visible_resource_ids` twin)."""
    perm = Perm.COLLECTIONS_VIEW
    # Scope.ALL first so live app-admin bypass SeeAlls without a membership row.
    if current_scope(principal, perm) is Scope.ALL:
        return SeeAll
    if principal.user_id is None:
        return Empty
    if principal.active_member_role is None and not app_admin_bypass(principal):
        return Empty
    if not key_allows(principal.key_scopes, perm):
        return Empty
    return await resource_grant_repo.list_shared_ids(
        db,
        organization_id=principal.organization_id,
        subject_user_id=principal.subject_id,
        resource_type=COLLECTION.key,
        minimum_level=GrantLevel.READ,
    )


async def collections_view_list_predicate(db: AsyncSession, principal: Principal) -> ListReach:
    reach = await collections_view_reach(db, principal)
    if reach is SeeAll:
        return or_(
            KnowledgeBase.scope != KBScope.ORG.value,
            KnowledgeBase.organization_id == principal.organization_id,
        )
    if reach is Empty:
        # No org reach (non-member or key without collections:view); APP/personal
        # still pass the product select — only org rows are authz-filtered out.
        return KnowledgeBase.scope != KBScope.ORG.value
    return _org_collections_view_clause(principal, shared_ids=reach)


def _shareable_org_clause(
    principal: Principal,
    model: Any,
    *,
    perm: Perm,
    shared_ids: Sequence[UUID],
) -> ColumnElement[bool]:
    """Org-scoped owner / visibility / grant reach for shareable resource rows."""
    parts: list[ColumnElement[bool]] = [
        visible_to_caller(
            model.owner_user_id,
            model.visibility,
            model.id,
            user_id=principal.subject_id,
            scope=current_scope(principal, perm),
            shared_ids=shared_ids,
        ),
    ]
    if hasattr(model, "organization_id"):
        parts.insert(0, model.organization_id == principal.organization_id)
    return and_(*parts)


async def shareable_list_reach(
    db: AsyncSession,
    principal: Principal,
    *,
    resource_type_key: str,
    perm: Perm,
) -> _Reach | Sequence[UUID]:
    """Grant-id reach twin of :func:`app.services.access.visible_resource_ids` for principals."""
    # Scope.ALL first so live app-admin bypass SeeAlls without a membership row.
    if current_scope(principal, perm) is Scope.ALL:
        return SeeAll
    if principal.user_id is None:
        return Empty
    if principal.active_member_role is None and not app_admin_bypass(principal):
        return Empty
    if not key_allows(principal.key_scopes, perm):
        return Empty
    required = _PERM_MIN_GRANT.get(perm, GrantLevel.READ)
    return await resource_grant_repo.list_shared_ids(
        db,
        organization_id=principal.organization_id,
        subject_user_id=principal.subject_id,
        resource_type=resource_type_key,
        minimum_level=required,
        **(
            {"excluded_levels": frozenset({GrantLevel.READ})}
            if resource_type_key == AGENT.key and perm is Perm.AGENTS_RUN
            else {}
        ),
    )


async def shareable_list_predicate(
    db: AsyncSession,
    principal: Principal,
    *,
    model: Any,
    resource_type_key: str,
    perm: Perm,
) -> ListReach:
    reach = await shareable_list_reach(
        db, principal, resource_type_key=resource_type_key, perm=perm
    )
    if reach is SeeAll:
        if hasattr(model, "organization_id"):
            return model.organization_id == principal.organization_id
        return SeeAll
    if reach is Empty:
        return Empty
    return _shareable_org_clause(principal, model, perm=perm, shared_ids=reach)


async def agents_view_list_predicate(db: AsyncSession, principal: Principal) -> ListReach:
    return await shareable_list_predicate(
        db,
        principal,
        model=Agent,
        resource_type_key=AGENT.key,
        perm=Perm.AGENTS_VIEW,
    )


async def workflows_view_list_predicate(db: AsyncSession, principal: Principal) -> ListReach:
    return await shareable_list_predicate(
        db,
        principal,
        model=Workflow,
        resource_type_key=WORKFLOW.key,
        perm=Perm.WORKFLOWS_VIEW,
    )


async def skills_view_list_predicate(db: AsyncSession, principal: Principal) -> ListReach:
    return await shareable_list_predicate(
        db,
        principal,
        model=Skill,
        resource_type_key=SKILL.key,
        perm=Perm.SKILLS_VIEW,
    )


async def agents_run_list_predicate(db: AsyncSession, principal: Principal) -> ListReach:
    return await shareable_list_predicate(
        db,
        principal,
        model=Agent,
        resource_type_key=AGENT.key,
        perm=Perm.AGENTS_RUN,
    )


async def artifacts_view_list_predicate(db: AsyncSession, principal: Principal) -> ListReach:
    return await shareable_list_predicate(
        db,
        principal,
        model=Artifact,
        resource_type_key=ARTIFACT.key,
        perm=Perm.ARTIFACTS_VIEW,
    )


async def secrets_view_list_predicate(db: AsyncSession, principal: Principal) -> ListReach:
    return await shareable_list_predicate(
        db,
        principal,
        model=OrganizationSecret,
        resource_type_key=SECRET.key,
        perm=Perm.SECRETS_VIEW,
    )


async def datasets_view_list_predicate(db: AsyncSession, principal: Principal) -> ListReach:
    return await shareable_list_predicate(
        db,
        principal,
        model=Dataset,
        resource_type_key=DATASET.key,
        perm=Perm.DATASETS_VIEW,
    )


async def projects_view_list_predicate(db: AsyncSession, principal: Principal) -> ListReach:
    return await shareable_list_predicate(
        db,
        principal,
        model=Project,
        resource_type_key=PROJECT.key,
        perm=Perm.PROJECTS_VIEW,
    )


async def context_view_list_predicate(db: AsyncSession, principal: Principal) -> ListReach:
    return await shareable_list_predicate(
        db,
        principal,
        model=ContextFile,
        resource_type_key=CONTEXT.key,
        perm=Perm.CONTEXT_VIEW,
    )


async def event_sources_view_list_predicate(db: AsyncSession, principal: Principal) -> ListReach:
    perm = Perm.EVENT_SOURCES_VIEW
    reach = await shareable_list_reach(db, principal, resource_type_key=EVENT_SOURCE.key, perm=perm)
    tenant = EventSource.organization_id == principal.organization_id
    if reach is Empty:
        return Empty
    if reach is SeeAll:
        return tenant
    if current_scope(principal, perm) is not Scope.OWN:
        return _shareable_org_clause(principal, EventSource, perm=perm, shared_ids=reach)
    # OWN narrows the default visibility rule without a second grant lookup.
    return and_(
        tenant,
        reached_by_scope(
            EventSource.owner_user_id,
            EventSource.visibility,
            EventSource.id,
            scope=Scope.OWN,
            user_id=principal.subject_id,
            granted_ids=reach,
        ),
    )


async def tables_view_list_predicate(db: AsyncSession, principal: Principal) -> ListReach:
    """Shareable table reach, folded with today's task-board audience."""
    from app.services.task_access import table_audience

    shareable = await shareable_list_predicate(
        db,
        principal,
        model=VirtualTable,
        resource_type_key=TABLE.key,
        perm=Perm.TABLES_VIEW,
    )
    managed, excluded = await table_audience(db, principal)
    if shareable is Empty:
        reach: ListReach = VirtualTable.id.in_(managed) if managed else Empty
    elif shareable is SeeAll:
        reach = VirtualTable.organization_id == principal.organization_id
    else:
        reach = shareable
    if managed and isinstance(reach, ColumnElement):
        reach = or_(reach, VirtualTable.id.in_(managed))
    if excluded:
        if reach is Empty:
            return Empty
        reach = and_(reach, VirtualTable.id.not_in(excluded))
    return reach


async def mcp_manage_list_predicate(db: AsyncSession, principal: Principal) -> ListReach:
    return await shareable_list_predicate(
        db,
        principal,
        model=McpConnection,
        resource_type_key=MCP_CONNECTION.key,
        perm=Perm.MCP_MANAGE,
    )


async def conversations_list_list_predicate(db: AsyncSession, principal: Principal) -> ListReach:
    from app.services.authz.conversation_policy import (
        conversations_list_list_predicate as conversation_reach,
    )

    return await conversation_reach(db, principal)


async def conversations_search_list_predicate(db: AsyncSession, principal: Principal) -> ListReach:
    from app.services.authz.conversation_policy import (
        conversations_search_list_predicate as conversation_reach,
    )

    return await conversation_reach(db, principal)


async def conversations_unread_list_predicate(db: AsyncSession, principal: Principal) -> ListReach:
    from app.services.authz.conversation_policy import (
        conversations_unread_list_predicate as conversation_reach,
    )

    return await conversation_reach(db, principal)


async def conversations_continue_list_predicate(
    db: AsyncSession, principal: Principal
) -> ListReach:
    from app.services.authz.conversation_policy import (
        conversations_continue_list_predicate as conversation_reach,
    )

    return await conversation_reach(db, principal)


async def workspaces_view_list_predicate(db: AsyncSession, principal: Principal) -> ListReach:
    """Today's workspace listing reach: operator widen, else the caller's own."""
    from sqlalchemy import and_, false, or_, select

    from app.db.models.agent_workspace import AgentWorkspace
    from app.db.models.coding_account import CodingAccount
    from app.db.models.conversation import Conversation, Message
    from app.services.authz.principals import PrincipalService

    del db
    user_id = principal.user_id
    organization_id = principal.organization_id
    operator = PrincipalService.holds(principal, Perm.CONNECTIONS_MANAGE)
    personal_owner = select(CodingAccount.id).where(
        CodingAccount.organization_id == organization_id,
        CodingAccount.user_id == user_id,
    )
    coding = or_(
        AgentWorkspace.coding_account_id.is_(None),
        AgentWorkspace.coding_account_id.in_(personal_owner) if user_id is not None else false(),
    )
    tenant = and_(
        AgentWorkspace.organization_id == organization_id,
        AgentWorkspace.project_id.is_(None),
        coding,
    )
    if operator:
        mine = (
            select(Conversation.id).where(Conversation.user_id == user_id)
            if user_id is not None
            else None
        )
        return and_(
            tenant,
            or_(
                AgentWorkspace.scope != "conversation",
                AgentWorkspace.conversation_id.in_(mine) if mine is not None else false(),
            ),
        )
    if user_id is None:
        return Empty
    mine = select(Conversation.id).where(Conversation.user_id == user_id)
    my_agents = (
        select(Message.agent_id)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(Conversation.user_id == user_id, Message.agent_id.is_not(None))
    )
    return and_(
        tenant,
        or_(
            AgentWorkspace.owner_ref == str(user_id),
            AgentWorkspace.conversation_id.in_(mine),
            and_(AgentWorkspace.scope == "agent", AgentWorkspace.agent_id.in_(my_agents)),
        ),
    )


async def conversations_view_list_predicate(db: AsyncSession, principal: Principal) -> ListReach:
    from app.services.authz.conversation_policy import (
        conversations_view_list_predicate as conversation_reach,
    )

    return await conversation_reach(db, principal)


ACTION_FOR_PERM: dict[tuple[str, Perm], Action] = {
    (COLLECTION.key, Perm.COLLECTIONS_VIEW): Action.COLLECTIONS_VIEW,
    (COLLECTION.key, Perm.COLLECTIONS_EDIT): Action.COLLECTIONS_EDIT,
    (AGENT.key, Perm.AGENTS_VIEW): Action.AGENTS_VIEW,
    (AGENT.key, Perm.AGENTS_CONFIGURATION): Action.AGENTS_CONFIGURATION,
    (AGENT.key, Perm.AGENTS_EDIT): Action.AGENTS_EDIT,
    (AGENT.key, Perm.AGENTS_PUBLISH): Action.AGENTS_PUBLISH,
    (AGENT.key, Perm.AGENTS_RUN): Action.AGENTS_RUN,
    (WORKFLOW.key, Perm.WORKFLOWS_VIEW): Action.WORKFLOWS_VIEW,
    (WORKFLOW.key, Perm.WORKFLOWS_EDIT): Action.WORKFLOWS_EDIT,
    (WORKFLOW.key, Perm.WORKFLOWS_RUN): Action.WORKFLOWS_RUN,
    (SKILL.key, Perm.SKILLS_VIEW): Action.SKILLS_VIEW,
    (SKILL.key, Perm.SKILLS_EDIT): Action.SKILLS_EDIT,
    (ARTIFACT.key, Perm.ARTIFACTS_VIEW): Action.ARTIFACTS_VIEW,
    (ARTIFACT.key, Perm.ARTIFACTS_EDIT): Action.ARTIFACTS_EDIT,
    (SECRET.key, Perm.SECRETS_VIEW): Action.SECRETS_VIEW,
    (SECRET.key, Perm.SECRETS_EDIT): Action.SECRETS_EDIT,
    (DATASET.key, Perm.DATASETS_VIEW): Action.DATASETS_VIEW,
    (DATASET.key, Perm.DATASETS_EDIT): Action.DATASETS_EDIT,
    (DATASET.key, Perm.DATASETS_RUN): Action.DATASETS_RUN,
    (PROJECT.key, Perm.PROJECTS_VIEW): Action.PROJECTS_VIEW,
    (PROJECT.key, Perm.PROJECTS_EDIT): Action.PROJECTS_EDIT,
    (PROJECT.key, Perm.PROJECTS_USE): Action.PROJECTS_USE,
    (CONTEXT.key, Perm.CONTEXT_VIEW): Action.CONTEXT_VIEW,
    (CONTEXT.key, Perm.CONTEXT_EDIT): Action.CONTEXT_EDIT,
    (EVENT_SOURCE.key, Perm.EVENT_SOURCES_VIEW): Action.EVENT_SOURCES_VIEW,
    (EVENT_SOURCE.key, Perm.EVENT_SOURCES_EDIT): Action.EVENT_SOURCES_EDIT,
    (EVENT_SOURCE.key, Perm.EVENT_SOURCES_USE): Action.EVENT_SOURCES_USE,
    (TABLE.key, Perm.TABLES_VIEW): Action.TABLES_VIEW,
    (TABLE.key, Perm.TABLES_EDIT): Action.TABLES_EDIT,
    (MCP_CONNECTION.key, Perm.MCP_MANAGE): Action.MCP_MANAGE,
}

_PERM_FOR_ACTION: dict[Action, tuple[str, Perm]] = {
    action: key for key, action in ACTION_FOR_PERM.items()
}


def action_for(resource_type_key: str, perm: Perm) -> Action | None:
    return ACTION_FOR_PERM.get((resource_type_key, perm))


def perm_for_action(action: Action) -> tuple[str, Perm] | None:
    return _PERM_FOR_ACTION.get(action)


def shareable_target(resource_type_key: str, row: Any) -> Target:
    """Typed engine target for a shareable row (dynamic resource_type callers)."""
    match resource_type_key:
        case COLLECTION.key:
            return KnowledgeBaseTarget(knowledge_base_id=row.id, row=row)
        case AGENT.key:
            return AgentTarget(agent_id=row.id, row=row)
        case WORKFLOW.key:
            return WorkflowTarget(workflow_id=row.id, row=row)
        case SKILL.key:
            return SkillTarget(skill_id=row.id, row=row)
        case ARTIFACT.key:
            return ArtifactTarget(artifact_id=row.id, row=row)
        case SECRET.key:
            return SecretTarget(secret_id=row.id, row=row)
        case DATASET.key:
            return DatasetTarget(dataset_id=row.id, row=row)
        case PROJECT.key:
            return ProjectTarget(project_id=row.id, row=row)
        case CONTEXT.key:
            return ContextTarget(context_id=row.id, row=row)
        case EVENT_SOURCE.key:
            return EventSourceTarget(event_source_id=row.id, row=row)
        case TABLE.key:
            return TableTarget(table_id=row.id, row=row)
        case MCP_CONNECTION.key:
            return McpConnectionTarget(connection_id=row.id, row=row)
        case _:
            raise ValueError(f"No Target for resource type {resource_type_key!r}")


def action_and_target(resource_type_key: str, row: Any, perm: Perm) -> tuple[Action, Target]:
    """Map `(resource_type_key, row, perm)` to an engine `(Action, Target)` pair."""
    action = action_for(resource_type_key, perm)
    if action is None:
        raise ValueError(f"No Action for ({resource_type_key!r}, {perm!s})")
    return action, shareable_target(resource_type_key, row)


LISTABLE: dict[Action, ListReachPredicate] = {
    Action.COLLECTIONS_VIEW: collections_view_list_predicate,
    Action.AGENTS_VIEW: agents_view_list_predicate,
    Action.AGENTS_RUN: agents_run_list_predicate,
    Action.WORKFLOWS_VIEW: workflows_view_list_predicate,
    Action.SKILLS_VIEW: skills_view_list_predicate,
    Action.ARTIFACTS_VIEW: artifacts_view_list_predicate,
    Action.SECRETS_VIEW: secrets_view_list_predicate,
    Action.DATASETS_VIEW: datasets_view_list_predicate,
    Action.PROJECTS_VIEW: projects_view_list_predicate,
    Action.CONTEXT_VIEW: context_view_list_predicate,
    Action.EVENT_SOURCES_VIEW: event_sources_view_list_predicate,
    Action.TABLES_VIEW: tables_view_list_predicate,
    Action.CONVERSATIONS_VIEW: conversations_view_list_predicate,
    Action.CONVERSATIONS_LIST: conversations_list_list_predicate,
    Action.CONVERSATIONS_SEARCH: conversations_search_list_predicate,
    Action.CONVERSATIONS_UNREAD: conversations_unread_list_predicate,
    Action.CONVERSATIONS_CONTINUE: conversations_continue_list_predicate,
    Action.MCP_MANAGE: mcp_manage_list_predicate,
    Action.WORKSPACES_LIST: workspaces_view_list_predicate,
}
