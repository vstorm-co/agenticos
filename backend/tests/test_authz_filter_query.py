"""M7 F0-F3: engine `filter_query`, list reach sentinels, and listing parity."""

from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.core.permissions import AuthContext, OrgRoleName, Perm
from app.db.models.agent import Agent
from app.db.models.artifact import Artifact
from app.db.models.dataset import Dataset
from app.db.models.knowledge_base import KnowledgeBase
from app.db.models.organization_secret import OrganizationSecret
from app.db.models.skill import Skill
from app.db.models.workflow import Workflow
from app.repositories import knowledge_base_repo
from app.services.authz import (
    Action,
    AuthorizationService,
    Empty,
    Principal,
    PrincipalService,
    SeeAll,
)
from app.services.authz.types import Credential, Execution
from app.services.collection_policy import listing_view_reach as policy_listing_view_reach

pytestmark = pytest.mark.anyio


def _ctx(
    *,
    role: str = OrgRoleName.OWNER.value,
    app_admin: bool = False,
    key_scopes: frozenset[Perm] | None = None,
    user_id=None,
    organization_id=None,
) -> AuthContext:
    return AuthContext(
        user_id=user_id or uuid4(),
        organization_id=organization_id or uuid4(),
        role=role,
        is_app_admin=app_admin,
        key_scopes=key_scopes,
    )


_UNSET = object()


def _principal(
    *,
    role: str = OrgRoleName.OWNER.value,
    active_member_role: str | object | None = _UNSET,
    key_scopes: frozenset[Perm] | None = None,
    subject_id=None,
    organization_id=None,
    app_admin: bool = False,
    execution: Execution = Execution.REQUEST,
) -> Principal:
    org = organization_id or uuid4()
    subject = subject_id or uuid4()
    member_role = role if active_member_role is _UNSET else active_member_role
    return Principal(
        subject_id=subject,
        organization_id=org,
        active_member_role=member_role,
        account_is_app_admin=app_admin,
        execution=execution,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=key_scopes,
        deployment_admin_granted=False,
    )


def _whereclause_sql(statement) -> str:
    clause = statement.whereclause
    if clause is None:
        return ""
    return str(clause.compile(compile_kwargs={"literal_binds": True}))


def _sql_excludes_org_scope(sql: str) -> bool:
    lowered = sql.lower()
    return "scope" in lowered and "org" in lowered and ("!=" in lowered or "<>" in lowered)


def _sql_is_false(sql: str) -> bool:
    lowered = sql.lower()
    return "false" in lowered or "0 = 1" in lowered or "1 = 0" in lowered


def _sql_has_shareable_visibility_clause(sql: str) -> bool:
    lowered = sql.lower()
    return "owner_user_id" in lowered and "visibility" in lowered and "organization_id" in lowered


def _sql_has_org_tenant_filter(sql: str) -> bool:
    return "organization_id" in sql.lower()


def _sql_has_kb_scope_aware_tenant(sql: str) -> bool:
    """ORG rows require matching org; non-ORG scopes still pass (F5 collections tenant)."""
    lowered = sql.lower()
    return (
        _sql_has_org_tenant_filter(sql)
        and "scope" in lowered
        and "org" in lowered
        and ("!=" in lowered or "<>" in lowered)
    )


def _sql_references_org_id(sql: str, org_id: UUID) -> bool:
    normalized = sql.replace("-", "").lower()
    return str(org_id).replace("-", "").lower() in normalized


async def test_filter_query_rejects_unregistered_action() -> None:
    engine = AuthorizationService(MagicMock())
    principal = _principal()
    query = select(KnowledgeBase)
    with pytest.raises(ValueError, match="not listable"):
        await engine.filter_query(principal, Action.ORG_ACT, query)


async def test_filter_query_agents_view_is_registered_listable() -> None:
    """`AGENTS_VIEW` is on `LISTABLE`; owner reach ANDs org tenant (F5)."""
    engine = AuthorizationService(MagicMock())
    org_id = uuid4()
    principal = _principal(role=OrgRoleName.OWNER.value, organization_id=org_id)
    base = select(Agent)
    filtered = await engine.filter_query(principal, Action.AGENTS_VIEW, base)
    sql = _whereclause_sql(filtered)
    assert _sql_has_org_tenant_filter(sql)
    assert _sql_references_org_id(sql, org_id)
    assert not _sql_is_false(sql)


async def test_filter_query_empty_ands_false() -> None:
    engine = AuthorizationService(MagicMock())
    principal = _principal()
    base = select(KnowledgeBase)
    with patch(
        "app.services.authz.engine.LISTABLE",
        {
            Action.COLLECTIONS_VIEW: AsyncMock(return_value=Empty),
        },
    ):
        filtered = await engine.filter_query(principal, Action.COLLECTIONS_VIEW, base)
    assert _whereclause_sql(base) == ""
    assert _sql_is_false(_whereclause_sql(filtered))


async def test_filter_query_collections_view_see_all_reach_ands_scope_aware_tenant() -> None:
    """Internal `SeeAll` reach becomes scope-aware tenant on the list predicate (F5)."""
    engine = AuthorizationService(MagicMock())
    org_id = uuid4()
    principal = _principal(organization_id=org_id)
    base = select(KnowledgeBase).where(KnowledgeBase.name == "kb")
    with patch(
        "app.services.authz.list_reach.collections_view_reach",
        new=AsyncMock(return_value=SeeAll),
    ):
        filtered = await engine.filter_query(principal, Action.COLLECTIONS_VIEW, base)
    assert base.whereclause is not None
    sql = _whereclause_sql(filtered)
    assert _sql_has_kb_scope_aware_tenant(sql)
    assert _sql_references_org_id(sql, org_id)
    assert not _sql_is_false(sql)
    assert "name" in sql.lower()


async def test_collections_view_scope_all_principal_yields_scope_aware_tenant() -> None:
    """Owner role holds collections:view at ALL; F5 ANDs scope-aware org tenant."""
    engine = AuthorizationService(MagicMock())
    org_id = uuid4()
    principal = _principal(role=OrgRoleName.OWNER.value, organization_id=org_id)
    base = select(KnowledgeBase)
    filtered = await engine.filter_query(principal, Action.COLLECTIONS_VIEW, base)
    sql = _whereclause_sql(filtered)
    assert _sql_has_kb_scope_aware_tenant(sql)
    assert _sql_references_org_id(sql, org_id)
    assert not _sql_is_false(sql)


async def test_agents_view_scope_all_principal_yields_org_tenant() -> None:
    """Owner role holds agents:view at ALL; F5 ANDs `organization_id` tenant."""
    engine = AuthorizationService(MagicMock())
    org_id = uuid4()
    principal = _principal(role=OrgRoleName.OWNER.value, organization_id=org_id)
    base = select(Agent)
    filtered = await engine.filter_query(principal, Action.AGENTS_VIEW, base)
    assert _whereclause_sql(base) == ""
    sql = _whereclause_sql(filtered)
    assert _sql_has_org_tenant_filter(sql)
    assert _sql_references_org_id(sql, org_id)
    assert filtered is not base


async def test_agents_view_no_membership_yields_false() -> None:
    engine = AuthorizationService(MagicMock())
    principal = _principal(active_member_role=None)
    base = select(Agent)
    filtered = await engine.filter_query(principal, Action.AGENTS_VIEW, base)
    assert _whereclause_sql(base) == ""
    assert _sql_is_false(_whereclause_sql(filtered))


async def test_agents_view_app_admin_without_membership_gets_org_tenant() -> None:
    """Live app-admin bypass must SeeAll on list reach even with no membership row."""
    org_id = uuid4()
    engine = AuthorizationService(MagicMock())
    principal = _principal(active_member_role=None, app_admin=True, organization_id=org_id)
    base = select(Agent)
    filtered = await engine.filter_query(principal, Action.AGENTS_VIEW, base)
    sql = _whereclause_sql(filtered)
    assert not _sql_is_false(sql)
    assert _sql_has_org_tenant_filter(sql)
    assert _sql_references_org_id(sql, org_id)
    see_all, grants = await engine.collections_view_list_reach(principal)
    assert see_all and list(grants) == []


async def test_agents_view_deferred_app_admin_without_membership_stays_empty() -> None:
    engine = AuthorizationService(MagicMock())
    principal = _principal(
        active_member_role=None,
        app_admin=True,
        execution=Execution.JOB,
    )
    filtered = await engine.filter_query(principal, Action.AGENTS_VIEW, select(Agent))
    assert _sql_is_false(_whereclause_sql(filtered))


async def test_agents_view_member_with_grants_ands_visible_to_caller_clause() -> None:
    org_id = uuid4()
    user_id = uuid4()
    grant_id = uuid4()
    engine = AuthorizationService(MagicMock())
    principal = _principal(
        role=OrgRoleName.MEMBER.value,
        organization_id=org_id,
        subject_id=user_id,
    )
    base = select(Agent).where(Agent.organization_id == org_id)
    with patch(
        "app.services.authz.list_reach.shareable_list_reach",
        new=AsyncMock(return_value=[grant_id]),
    ):
        filtered = await engine.filter_query(principal, Action.AGENTS_VIEW, base)
    sql = _whereclause_sql(filtered)
    assert _sql_has_shareable_visibility_clause(sql)
    assert not _sql_is_false(sql)


@pytest.mark.parametrize(
    ("action", "model"),
    [
        (Action.WORKFLOWS_VIEW, Workflow),
        (Action.SKILLS_VIEW, Skill),
        (Action.ARTIFACTS_VIEW, Artifact),
        (Action.SECRETS_VIEW, OrganizationSecret),
        (Action.DATASETS_VIEW, Dataset),
    ],
)
async def test_shareable_view_actions_smoke_select_filter_query(
    action: Action, model: type
) -> None:
    engine = AuthorizationService(MagicMock())
    org_id = uuid4()
    principal = _principal(role=OrgRoleName.OWNER.value, organization_id=org_id)
    base = select(model)
    filtered = await engine.filter_query(principal, action, base)
    sql = _whereclause_sql(filtered)
    assert _sql_has_org_tenant_filter(sql)
    assert _sql_references_org_id(sql, org_id)
    assert not _sql_is_false(sql)


@pytest.mark.parametrize(
    "action",
    [
        Action.ARTIFACTS_VIEW,
        Action.SECRETS_VIEW,
        Action.DATASETS_VIEW,
    ],
)
async def test_filter_query_f3_view_actions_registered_listable(action: Action) -> None:
    """F3 listable actions resolve without `not listable`; owner gets org tenant (F5)."""
    engine = AuthorizationService(MagicMock())
    org_id = uuid4()
    principal = _principal(role=OrgRoleName.OWNER.value, organization_id=org_id)
    filtered = await engine.filter_query(principal, action, select(Artifact))
    sql = _whereclause_sql(filtered)
    assert _sql_has_org_tenant_filter(sql)
    assert _sql_references_org_id(sql, org_id)


async def test_filter_query_datasets_view_empty_ands_false() -> None:
    engine = AuthorizationService(MagicMock())
    principal = _principal()
    base = select(Dataset)
    with patch(
        "app.services.authz.engine.LISTABLE",
        {
            Action.DATASETS_VIEW: AsyncMock(return_value=Empty),
        },
    ):
        filtered = await engine.filter_query(principal, Action.DATASETS_VIEW, base)
    assert _whereclause_sql(base) == ""
    assert _sql_is_false(_whereclause_sql(filtered))


async def test_filter_query_datasets_view_see_all_reach_ands_org_tenant() -> None:
    engine = AuthorizationService(MagicMock())
    org_id = uuid4()
    principal = _principal(organization_id=org_id)
    base = select(Dataset).where(Dataset.name == "eval")
    with patch(
        "app.services.authz.list_reach.shareable_list_reach",
        new=AsyncMock(return_value=SeeAll),
    ):
        filtered = await engine.filter_query(principal, Action.DATASETS_VIEW, base)
    assert base.whereclause is not None
    sql = _whereclause_sql(filtered)
    assert _sql_has_org_tenant_filter(sql)
    assert _sql_references_org_id(sql, org_id)
    assert "eval" in sql.lower() or "name" in sql.lower()


async def test_collections_view_no_membership_still_allows_app_scope() -> None:
    """Empty reach becomes non-org rows only; APP/personal product rows stay listable."""
    engine = AuthorizationService(MagicMock())
    principal = _principal(active_member_role=None)
    base = select(KnowledgeBase)
    filtered = await engine.filter_query(principal, Action.COLLECTIONS_VIEW, base)
    sql = _whereclause_sql(filtered)
    assert _sql_excludes_org_scope(sql)
    assert not _sql_is_false(sql)


async def test_accessible_select_plus_filter_query_characterization() -> None:
    """Product select + COLLECTIONS_VIEW: owner adds scope-aware tenant; member/no-role unchanged pattern."""
    org_id = uuid4()
    user_id = uuid4()
    engine = AuthorizationService(MagicMock())

    base = knowledge_base_repo.accessible_select(
        user_id=user_id,
        organization_id=org_id,
        include_personal=True,
        shared_with_me=False,
    )
    base_sql = _whereclause_sql(base)
    owner = await engine.filter_query(
        _principal(role=OrgRoleName.OWNER.value, organization_id=org_id, subject_id=user_id),
        Action.COLLECTIONS_VIEW,
        base,
    )
    owner_sql = _whereclause_sql(owner)
    assert _sql_has_kb_scope_aware_tenant(owner_sql)
    assert not _sql_is_false(owner_sql)
    assert "personal" in owner_sql.lower() or "app" in owner_sql.lower()
    assert base_sql in owner_sql or (
        "scope = 'personal'" in owner_sql.lower() and "scope = 'app'" in owner_sql.lower()
    )

    grant_id = uuid4()
    member_principal = _principal(
        role=OrgRoleName.MEMBER.value,
        organization_id=org_id,
        subject_id=user_id,
    )
    with patch(
        "app.services.authz.list_reach.collections_view_reach",
        new=AsyncMock(return_value=[grant_id]),
    ):
        member = await engine.filter_query(member_principal, Action.COLLECTIONS_VIEW, base)
    member_sql = _whereclause_sql(member)
    assert not _sql_is_false(member_sql)
    assert _sql_excludes_org_scope(member_sql) or "visibility" in member_sql.lower()

    anon = await engine.filter_query(
        _principal(
            active_member_role=None,
            organization_id=org_id,
            subject_id=user_id,
        ),
        Action.COLLECTIONS_VIEW,
        base,
    )
    anon_sql = _whereclause_sql(anon)
    assert _sql_excludes_org_scope(anon_sql)
    assert not _sql_is_false(anon_sql)


async def test_collections_view_list_reach_maps_sentinels_to_legacy_tuple() -> None:
    engine = AuthorizationService(MagicMock())
    principal = _principal()
    grant_id = uuid4()
    with patch(
        "app.services.authz.engine.collections_view_reach",
        new=AsyncMock(side_effect=[SeeAll, Empty, [grant_id]]),
    ):
        assert await engine.collections_view_list_reach(principal) == (True, [])
        assert await engine.collections_view_list_reach(principal) == (False, [])
        see_all, grants = await engine.collections_view_list_reach(principal)
    assert not see_all and list(grants) == [grant_id]


async def test_engine_listing_view_reach_matches_collections_view_list_reach() -> None:
    ctx = _ctx(role=OrgRoleName.MEMBER.value)
    engine = AuthorizationService(MagicMock())
    grant_id = uuid4()
    with patch.object(
        AuthorizationService,
        "collections_view_list_reach",
        new=AsyncMock(side_effect=[(True, []), (False, [grant_id])]),
    ) as reach:
        assert await engine.listing_view_reach(ctx) == (True, [])
        assert await engine.listing_view_reach(ctx) == (False, [grant_id])
    assert reach.await_count == 2
    principal = reach.await_args_list[0].args[0]
    assert principal.subject_id == ctx.user_id


async def test_listing_view_reach_see_all_matches_policy_and_engine() -> None:
    """`SeeAll` / grant-id reach maps to the same `(see_all, ids)` tuple on both paths."""
    ctx = _ctx()
    db = MagicMock()
    grant_id = uuid4()
    principal = PrincipalService.context_facts(ctx)
    engine = AuthorizationService(db)
    cases: list[tuple[object, tuple[bool, list[UUID]]]] = [
        (SeeAll, (True, [])),
        (Empty, (False, [])),
        ([grant_id], (False, [grant_id])),
    ]
    for reach_value, expected in cases:
        with patch(
            "app.services.collection_policy.collections_view_reach",
            new=AsyncMock(return_value=reach_value),
        ):
            assert await policy_listing_view_reach(db, ctx) == expected
        with patch(
            "app.services.authz.engine.collections_view_reach",
            new=AsyncMock(return_value=reach_value),
        ):
            assert await engine.collections_view_list_reach(principal) == expected
