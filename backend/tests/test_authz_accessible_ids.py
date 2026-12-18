"""M7 F4 / M8: engine `accessible_ids` isolation from the retired list helpers."""

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.permissions import AuthContext, OrgRoleName
from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.db.models.resource_grant import Visibility
from app.services.authz import (
    Action,
    AuthorizationService,
    KnowledgeBaseTarget,
    Principal,
    PrincipalService,
)
from app.services.authz.types import Credential, Execution

pytestmark = pytest.mark.anyio

_UNSET = object()


def _principal(
    *,
    role: str = OrgRoleName.OWNER.value,
    active_member_role: str | object | None = _UNSET,
    subject_id=None,
    organization_id=None,
) -> Principal:
    org = organization_id or uuid.uuid4()
    subject = subject_id or uuid.uuid4()
    member_role = role if active_member_role is _UNSET else active_member_role
    return Principal(
        subject_id=subject,
        organization_id=org,
        active_member_role=member_role,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


def _kb(
    *,
    organization_id,
    owner_user_id,
    scope: KBScope = KBScope.ORG,
    visibility: Visibility = Visibility.PRIVATE,
) -> KnowledgeBase:
    return KnowledgeBase(
        id=uuid.uuid4(),
        name="kb",
        collection_name="kb",
        scope=scope.value,
        organization_id=organization_id,
        owner_user_id=owner_user_id,
        visibility=visibility.value,
        ingestion_config={},
        embedding_model="m",
        embedding_dim=1,
    )


def _ctx(
    role: str,
    *,
    org_id=None,
    user_id=None,
) -> AuthContext:
    return AuthContext(
        user_id=user_id or uuid.uuid4(),
        organization_id=org_id or uuid.uuid4(),
        role=role,
    )


def _resource(org_id, owner_user_id=None, visibility=Visibility.PRIVATE):
    resource = MagicMock()
    resource.id = uuid.uuid4()
    resource.organization_id = org_id
    resource.owner_user_id = owner_user_id
    resource.visibility = visibility.value if isinstance(visibility, Visibility) else visibility
    return resource


def _grant_lookup(return_value):
    return patch(
        "app.services.authz.list_reach.resource_grant_repo.list_shared_ids",
        new=AsyncMock(return_value=return_value),
    )


async def test_engine_accessible_ids_scope_all_admits_org_rows_without_grant_query() -> None:
    principal = _principal(role=OrgRoleName.OWNER.value)
    rows = [_resource(principal.organization_id, owner_user_id=uuid.uuid4()) for _ in range(3)]
    engine = AuthorizationService(MagicMock())

    with _grant_lookup([]) as lookup:
        result = await engine.accessible_ids(principal, Action.COLLECTIONS_VIEW, rows)

    assert result == {row.id for row in rows}
    lookup.assert_not_awaited()


async def test_engine_accessible_ids_narrow_scope_without_grants() -> None:
    principal = _principal(role=OrgRoleName.MEMBER.value)
    mine = _resource(principal.organization_id, owner_user_id=principal.subject_id)
    org_wide = _resource(
        principal.organization_id, owner_user_id=uuid.uuid4(), visibility=Visibility.ORG
    )
    private_other = _resource(principal.organization_id, owner_user_id=uuid.uuid4())
    engine = AuthorizationService(MagicMock())

    with _grant_lookup([]):
        result = await engine.accessible_ids(
            principal,
            Action.COLLECTIONS_VIEW,
            [mine, org_wide, private_other],
        )

    assert result == {mine.id, org_wide.id}


async def test_engine_accessible_ids_own_scope_edit_without_grants() -> None:
    principal = _principal(role=OrgRoleName.MEMBER.value)
    mine = _resource(principal.organization_id, owner_user_id=principal.subject_id)
    theirs = _resource(principal.organization_id, owner_user_id=uuid.uuid4())
    engine = AuthorizationService(MagicMock())

    with _grant_lookup([]):
        result = await engine.accessible_ids(
            principal,
            Action.COLLECTIONS_EDIT,
            [mine, theirs],
        )

    assert result == {mine.id}


async def test_engine_accessible_ids_grant_widens_beyond_scope() -> None:
    principal = _principal(role=OrgRoleName.VIEWER.value)
    granted = _resource(principal.organization_id, owner_user_id=uuid.uuid4())
    ungranted = _resource(principal.organization_id, owner_user_id=uuid.uuid4())
    engine = AuthorizationService(MagicMock())

    with _grant_lookup([granted.id]):
        result = await engine.accessible_ids(
            principal,
            Action.COLLECTIONS_VIEW,
            [granted, ungranted],
        )

    assert result == {granted.id}


async def test_engine_accessible_ids_excludes_foreign_org_rows() -> None:
    principal = _principal(role=OrgRoleName.OWNER.value)
    foreign = _resource(uuid.uuid4(), owner_user_id=principal.subject_id)
    engine = AuthorizationService(MagicMock())

    with _grant_lookup([foreign.id]):
        result = await engine.accessible_ids(principal, Action.COLLECTIONS_VIEW, [foreign])

    assert result == set()


async def test_engine_accessible_ids_empty_input_skips_grant_lookup() -> None:
    principal = _principal(role=OrgRoleName.MEMBER.value)
    engine = AuthorizationService(MagicMock())

    with _grant_lookup([]) as lookup:
        result = await engine.accessible_ids(principal, Action.COLLECTIONS_VIEW, [])

    assert result == set()
    lookup.assert_not_awaited()


@pytest.mark.parametrize(
    "role",
    [
        OrgRoleName.OWNER.value,
        OrgRoleName.MEMBER.value,
        OrgRoleName.VIEWER.value,
    ],
)
async def test_engine_accessible_ids_matches_context_facts_principal(role: str) -> None:
    org_id = uuid.uuid4()
    user_id = uuid.uuid4()
    ctx = _ctx(role, org_id=org_id, user_id=user_id)
    principal = PrincipalService.context_facts(ctx)
    granted_id = uuid.uuid4()
    mine = _resource(org_id, owner_user_id=user_id)
    org_wide = _resource(org_id, owner_user_id=uuid.uuid4(), visibility=Visibility.ORG)
    private = _resource(org_id, owner_user_id=uuid.uuid4())
    granted_row = _resource(org_id, owner_user_id=uuid.uuid4())
    granted_row.id = granted_id
    foreign = _resource(uuid.uuid4(), owner_user_id=user_id)
    rows = [mine, org_wide, private, granted_row, foreign]
    engine = AuthorizationService(MagicMock())

    with _grant_lookup([granted_id]):
        result = await engine.accessible_ids(principal, Action.COLLECTIONS_VIEW, rows)

    # Owner SeeAll admits every same-org row; member/viewer SHARED admit mine + org + grants.
    if role == OrgRoleName.OWNER.value:
        expected = {mine.id, org_wide.id, private.id, granted_id}
    else:
        expected = {mine.id, org_wide.id, granted_id}
    assert result == expected


async def test_accessible_ids_excludes_others_personal_kb_even_with_scope_all() -> None:
    """Batch COLLECTIONS_VIEW must match allows_kb: personal stays owner-only."""
    principal = _principal(role=OrgRoleName.OWNER.value)
    org = principal.organization_id
    mine = _kb(organization_id=org, owner_user_id=principal.subject_id, scope=KBScope.PERSONAL)
    theirs = _kb(organization_id=org, owner_user_id=uuid.uuid4(), scope=KBScope.PERSONAL)
    org_row = _kb(organization_id=org, owner_user_id=uuid.uuid4(), scope=KBScope.ORG)
    engine = AuthorizationService(MagicMock())

    with (
        _grant_lookup([]) as lookup,
        patch(
            "app.services.collection_policy.personal_owner_is_member",
            new=AsyncMock(return_value=True),
        ),
        patch("app.repositories.resource_grant_repo.get_level", new=AsyncMock(return_value=None)),
    ):
        batch = await engine.accessible_ids(
            principal, Action.COLLECTIONS_VIEW, [mine, theirs, org_row]
        )
        mine_row = await engine.authorize(
            principal, Action.COLLECTIONS_VIEW, KnowledgeBaseTarget(mine.id, mine)
        )
        theirs_row = await engine.authorize(
            principal, Action.COLLECTIONS_VIEW, KnowledgeBaseTarget(theirs.id, theirs)
        )

    lookup.assert_not_awaited()
    assert batch == {mine.id, org_row.id}
    assert theirs.id not in batch
    assert mine_row.allowed and not theirs_row.allowed
