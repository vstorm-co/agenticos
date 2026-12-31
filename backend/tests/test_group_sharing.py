"""Every kind a department can be given, loaded and named the same way (#2072)."""

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.group_sharing import GroupSharingService, _name

pytestmark = pytest.mark.anyio

MODULE = "app.services.group_sharing"
ORG = uuid.uuid4()
CTX = Principal(
    user_id=uuid.uuid4(),
    organization_id=ORG,
    active_member_role="owner",
    account_is_app_admin=False,
    execution=Execution.REQUEST,
    credential=Credential.SESSION,
    impersonator_id=None,
    key_scopes=None,
    deployment_admin_granted=False,
)


@pytest.mark.parametrize(
    ("kind", "repo", "function"),
    [
        ("agent", "agent_repo", "get_many"),
        ("skill", "skill_repo", "get_many"),
        ("context", "context_repo", "get_many"),
        ("artifact", "artifact_repo", "get_many"),
        ("mcp_connection", "mcp_connection_repo", "get_org_scoped_by_ids"),
    ],
)
async def test_each_kind_is_loaded_inside_the_organization(
    kind: str, repo: str, function: str
) -> None:
    row_id = uuid.uuid4()
    row = MagicMock()
    with patch(f"{MODULE}.{repo}.{function}", AsyncMock(return_value={row_id: row})) as load:
        found = await GroupSharingService(MagicMock())._load(CTX, kind, [row_id])

    assert found == {row_id: row}
    assert load.await_args is not None
    assert ORG in load.await_args.kwargs.values()


async def test_a_knowledge_base_from_another_organization_is_not_found() -> None:
    ours, theirs = uuid.uuid4(), uuid.uuid4()
    rows = {ours: MagicMock(organization_id=ORG), theirs: MagicMock(organization_id=uuid.uuid4())}
    with patch(f"{MODULE}.knowledge_base_repo.get_by_ids", AsyncMock(return_value=rows)):
        found = await GroupSharingService(MagicMock())._load(CTX, "collection", [ours, theirs])

    assert list(found) == [ours]


async def test_a_caller_with_no_person_behind_it_is_offered_nothing() -> None:
    nobody = Principal(
        user_id=None,
        organization_id=ORG,
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    assert await GroupSharingService(MagicMock())._candidates(nobody) == {}


def test_a_row_is_named_by_its_title_label_or_name_and_else_its_id() -> None:
    row_id = uuid.uuid4()
    assert _name(SimpleNamespace(id=row_id, title="Close checklist")) == "Close checklist"
    assert _name(SimpleNamespace(id=row_id, label="", name="ledger")) == "ledger"
    assert _name(SimpleNamespace(id=row_id)) == str(row_id)


def test_a_notice_names_an_app_by_title_and_anything_nameless_by_its_id() -> None:
    from app.services.sharing import _shown_name

    row_id = uuid.uuid4()
    assert _shown_name(SimpleNamespace(id=row_id, title="Close checklist", name="close")) == (
        "Close checklist"
    )
    assert _shown_name(SimpleNamespace(id=row_id, name="ledger")) == "ledger"
    assert _shown_name(SimpleNamespace(id=row_id)) == str(row_id)


async def test_discovery_only_names_a_members_own_departments() -> None:
    from app.services.access import AGENT
    from app.services.resource_usage import groups_sharing

    resource, mine, other = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    db = MagicMock()
    with (
        patch(
            "app.services.resource_usage.resource_grant_repo.group_grants_for_resources",
            AsyncMock(return_value=[(resource, mine), (resource, other)]),
        ),
        patch(
            "app.services.resource_usage.group_repo.member_group_ids",
            AsyncMock(return_value={mine}),
        ) as memberships,
        patch(
            "app.services.resource_usage.group_repo.get_names",
            AsyncMock(return_value={mine: "Support"}),
        ) as names,
    ):
        result = await groups_sharing(
            db, CTX, resource_type=AGENT, resource_ids=[resource], member_only=True
        )
        assert result == {resource: ["Support"]}
        memberships.assert_awaited_once_with(db, organization_id=ORG, user_id=CTX.user_id)
        names.assert_awaited_once_with(db, organization_id=ORG, group_ids=[mine])
        guest = Principal(
            user_id=None,
            organization_id=ORG,
            active_member_role="owner",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        assert await groups_sharing(
            db, guest, resource_type=AGENT, resource_ids=[resource], member_only=True
        ) == {resource: []}
        memberships.assert_awaited_once()


async def test_discovery_does_not_inherit_the_publishers_departments() -> None:
    from app.services.access import AGENT
    from app.services.resource_usage import groups_sharing

    resource = uuid.uuid4()
    ctx = Principal(
        user_id=uuid.uuid4(),
        organization_id=ORG,
        active_member_role="owner",
        subject_is_publisher_fallback=True,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    with (
        patch(
            "app.services.resource_usage.resource_grant_repo.group_grants_for_resources",
            AsyncMock(return_value=[(resource, uuid.uuid4())]),
        ),
        patch("app.services.resource_usage.group_repo.member_group_ids") as memberships,
        patch("app.services.resource_usage.group_repo.get_names") as names,
    ):
        result = await groups_sharing(
            MagicMock(), ctx, resource_type=AGENT, resource_ids=[resource], member_only=True
        )
    assert result == {resource: []}
    memberships.assert_not_called()
    names.assert_not_called()
