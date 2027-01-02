"""One engine policy for knowledge-base rows and the SQL listing form."""

from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from app.core.permissions import OrgRoleName, Perm
from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.db.models.resource_grant import Visibility
from app.services.authz import (
    Action,
    AuthorizationService,
    KnowledgeBaseTarget,
    Principal,
    PrincipalService,
)
from app.services.authz.types import Credential, Execution, Reason
from app.services.collection_access import readable_kb, writable_kb

pytestmark = pytest.mark.anyio


def _ctx(
    *,
    role: str = OrgRoleName.OWNER.value,
    app_admin: bool = False,
    key_scopes: frozenset[Perm] | None = None,
    user_id=None,
    organization_id=None,
) -> Principal:
    return Principal(
        user_id=user_id or uuid4(),
        organization_id=organization_id or uuid4(),
        active_member_role=role,
        account_is_app_admin=app_admin,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=key_scopes,
        deployment_admin_granted=False,
    )


def _kb(
    *,
    scope: KBScope,
    organization_id=None,
    owner_user_id=None,
    visibility: str = Visibility.PRIVATE.value,
) -> KnowledgeBase:
    return KnowledgeBase(
        id=uuid4(),
        name="kb",
        collection_name="kb",
        scope=scope.value,
        organization_id=organization_id,
        owner_user_id=owner_user_id,
        visibility=visibility,
        ingestion_config={},
        embedding_model="m",
        embedding_dim=1,
    )


async def test_adapters_call_the_engine_row_policy() -> None:
    db, ctx, kb = MagicMock(), _ctx(), _kb(scope=KBScope.APP)
    with patch.object(
        AuthorizationService, "allows_kb", new=AsyncMock(side_effect=[True, False])
    ) as allows:
        assert await readable_kb(db, ctx, kb) is True
        assert await writable_kb(db, ctx, kb) is False
    assert [call.kwargs["edit"] for call in allows.await_args_list] == [False, True]


async def test_app_scoped_write_stays_deployment_admin() -> None:
    engine = AuthorizationService(MagicMock())
    kb = _kb(scope=KBScope.APP)
    assert await engine.allows_kb(_ctx(app_admin=False), kb, edit=False)
    assert not await engine.allows_kb(_ctx(app_admin=False), kb, edit=True)
    assert await engine.allows_kb(_ctx(app_admin=True), kb, edit=True)


async def test_personal_owner_read_survives_membership_loss_but_write_does_not() -> None:
    owner = uuid4()
    org = uuid4()
    ctx = _ctx(user_id=owner, organization_id=org)
    kb = _kb(scope=KBScope.PERSONAL, organization_id=org, owner_user_id=owner)
    engine = AuthorizationService(MagicMock())
    with patch(
        "app.services.authz.collection_policy.personal_owner_is_member",
        new=AsyncMock(return_value=False),
    ):
        assert await engine.allows_kb(ctx, kb, edit=False)
        assert not await engine.allows_kb(ctx, kb, edit=True)


async def test_personal_key_ceiling_blocks_owner_without_collections_scope() -> None:
    owner = uuid4()
    ctx = _ctx(user_id=owner, key_scopes=frozenset({Perm.AGENTS_VIEW}))
    kb = _kb(scope=KBScope.PERSONAL, owner_user_id=owner, organization_id=None)
    engine = AuthorizationService(MagicMock())
    assert not await engine.allows_kb(ctx, kb, edit=False)
    assert not await engine.allows_kb(ctx, kb, edit=True)


async def test_principal_authorize_projects_key_ceiling_onto_kb_context() -> None:
    org, subject, kb_id = uuid4(), uuid4(), uuid4()
    kb = _kb(scope=KBScope.PERSONAL, organization_id=org, owner_user_id=subject)
    kb.id = kb_id
    principal = Principal(
        user_id=subject,
        organization_id=org,
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.API_KEY,
        impersonator_id=None,
        key_scopes=frozenset({Perm.AGENTS_VIEW}),
        deployment_admin_granted=False,
    )
    engine = AuthorizationService(MagicMock())
    view = await engine.authorize(
        principal, Action.COLLECTIONS_VIEW, KnowledgeBaseTarget(kb_id, kb)
    )
    edit = await engine.authorize(
        principal, Action.COLLECTIONS_EDIT, KnowledgeBaseTarget(kb_id, kb)
    )
    assert not view.allowed and view.reason is Reason.KB_NOT_FOUND
    assert not edit.allowed and edit.reason is Reason.KB_NOT_FOUND


async def test_listing_omits_personal_rows_when_key_lacks_collections_view() -> None:
    """SQL-visible personal IDs must match allows_kb under an API-key ceiling."""
    org, user = uuid4(), uuid4()
    ctx = _ctx(
        user_id=user,
        organization_id=org,
        role=OrgRoleName.OWNER.value,
        key_scopes=frozenset({Perm.AGENTS_VIEW}),
    )
    personal = _kb(scope=KBScope.PERSONAL, organization_id=org, owner_user_id=user)
    app = _kb(scope=KBScope.APP, organization_id=None)
    engine = AuthorizationService(MagicMock())
    assert not await engine.allows_kb(ctx, personal, edit=False)
    assert await engine.allows_kb(ctx, app, edit=False)
    assert not PrincipalService.key_allows(ctx, Perm.COLLECTIONS_VIEW)


async def test_listing_reach_matches_visible_resource_ids_none_as_see_all() -> None:
    from app.services.authz.list_reach import Empty, SeeAll, collections_view_reach

    grant_id = uuid4()
    assert await collections_view_reach(MagicMock(), _ctx()) is SeeAll
    with patch(
        "app.services.authz.list_reach.resource_grant_repo.list_shared_ids",
        new=AsyncMock(return_value=[grant_id]),
    ):
        grants = await collections_view_reach(MagicMock(), _ctx(role=OrgRoleName.MEMBER.value))
    assert list(grants) == [grant_id]
    assert await collections_view_reach(MagicMock(), _ctx(role=None)) is Empty


async def test_candidate_set_row_answers_match_listing_shape() -> None:
    """For one principal, individually allowed IDs match the listing contract shape.

    Org rows use shareable reach; personal/app use their own branches.
    A listing must not show a row `allows_kb` would refuse, or the reverse.
    """
    org, user = uuid4(), uuid4()
    ctx = _ctx(user_id=user, organization_id=org, role=OrgRoleName.MEMBER.value)
    own = _kb(
        scope=KBScope.ORG,
        organization_id=org,
        owner_user_id=user,
        visibility=Visibility.PRIVATE.value,
    )
    stranger = _kb(
        scope=KBScope.ORG,
        organization_id=org,
        owner_user_id=uuid4(),
        visibility=Visibility.PRIVATE.value,
    )
    app = _kb(scope=KBScope.APP, organization_id=None)
    personal = _kb(scope=KBScope.PERSONAL, organization_id=org, owner_user_id=user)
    foreign_personal = _kb(scope=KBScope.PERSONAL, organization_id=org, owner_user_id=uuid4())
    candidates = [own, stranger, app, personal, foreign_personal]
    engine = AuthorizationService(MagicMock())

    with patch(
        "app.repositories.resource_grant_repo.get_level", new=AsyncMock(return_value=None)
    ) as lookup:
        allowed = {kb.id for kb in candidates if await engine.allows_kb(ctx, kb, edit=False)}
    lookup.assert_awaited_once()
    assert lookup.await_args_list[0].kwargs["resource_id"] == stranger.id
    assert allowed == {own.id, app.id, personal.id}
    assert foreign_personal.id not in allowed and stranger.id not in allowed


@pytest.mark.parametrize(
    ("credential", "granted", "allowed"),
    [
        (Credential.API_KEY, False, False),
        (Credential.API_KEY, True, True),
        (Credential.NONE, False, False),
        (Credential.SESSION, False, True),
    ],
)
async def test_kb_projection_preserves_the_presented_credential(
    credential: Credential, granted: bool, allowed: bool
) -> None:
    kb = _kb(scope=KBScope.APP)
    principal = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role="viewer",
        account_is_app_admin=True,
        execution=Execution.REQUEST,
        credential=credential,
        impersonator_id=None,
        key_scopes=frozenset({Perm.COLLECTIONS_EDIT}) if credential is Credential.API_KEY else None,
        deployment_admin_granted=granted,
    )
    engine = AuthorizationService(MagicMock())
    decision = await engine.authorize(
        principal, Action.COLLECTIONS_EDIT, KnowledgeBaseTarget(kb.id, kb)
    )
    assert decision.allowed is allowed


async def test_job_principal_never_gets_admin_bypass_for_app_write() -> None:
    org, subject = uuid4(), uuid4()
    kb = _kb(scope=KBScope.APP)
    principal = Principal(
        user_id=subject,
        organization_id=org,
        active_member_role="owner",
        account_is_app_admin=True,
        execution=Execution.JOB,
        credential=Credential.NONE,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    decision = await AuthorizationService(MagicMock()).authorize(
        principal, Action.COLLECTIONS_EDIT, KnowledgeBaseTarget(kb.id, kb)
    )
    assert not decision.allowed


async def test_a_mismatched_target_is_hidden_before_a_row_check() -> None:
    kb = _kb(scope=KBScope.APP)
    engine = AuthorizationService(MagicMock())
    principal = _ctx(app_admin=True)
    for target in (KnowledgeBaseTarget(uuid4(), kb), KnowledgeBaseTarget(kb.id, None)):
        decision = await engine.authorize(principal, Action.COLLECTIONS_VIEW, target)
        assert decision.reason is Reason.KB_NOT_FOUND


async def test_an_app_admin_without_membership_can_edit_an_app_kb() -> None:
    """M10: no membership is `active_member_role is None`; live bypass still edits APP KBs."""
    kb = _kb(scope=KBScope.APP)
    principal = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role=None,
        account_is_app_admin=True,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    decision = await AuthorizationService(MagicMock()).authorize(
        principal, Action.COLLECTIONS_EDIT, KnowledgeBaseTarget(kb.id, kb)
    )
    assert decision.allowed
