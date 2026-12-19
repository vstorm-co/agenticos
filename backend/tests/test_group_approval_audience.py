"""Groups resolve current eligible approvers; alert audiences never grant authority."""

from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.agents.spec import AlertSpec
from app.core.permissions import Perm, Scope
from app.services.notifications import NotificationService
from app.services.workflow_execution import approval_audience

pytestmark = [pytest.mark.anyio, pytest.mark.security]


def _member(user_id, role, role_perms=None):
    return SimpleNamespace(user_id=user_id, role=role, role_perms=role_perms)


async def test_groups_are_scoped_and_only_current_deciders_are_eligible(monkeypatch):
    org, group, admin, viewer, approver, reader = (
        uuid4(),
        uuid4(),
        uuid4(),
        uuid4(),
        uuid4(),
        uuid4(),
    )
    members = AsyncMock(
        return_value=[
            _member(admin, "admin"),
            _member(viewer, "viewer"),
            _member(admin, "owner"),
            # A custom role is eligible by what it holds, not by its name.
            _member(approver, "custom", ((Perm.APPROVALS_DECIDE, Scope.ALL),)),
            _member(reader, "custom", ((Perm.AGENTS_VIEW, Scope.ALL),)),
        ]
    )
    monkeypatch.setattr(approval_audience.group_repo, "audience_members", members)
    assert await approval_audience.group_approvers(
        AsyncMock(), organization_id=org, group_ids=[group]
    ) == {admin, approver}
    assert members.await_args.kwargs == {"organization_id": org, "group_ids": [group]}
    names = AsyncMock(return_value={group: "Finance"})
    monkeypatch.setattr(approval_audience.group_repo, "get_names", names)
    absent = uuid4()
    assert await approval_audience.check_groups(
        AsyncMock(), organization_id=org, group_ids=(group, absent)
    ) == [("approver_groups.1", "This group is not in the organization")]
    assert (
        await approval_audience.check_groups(AsyncMock(), organization_id=org, group_ids=(group,))
        == []
    )


async def test_alert_groups_deduplicate_with_named_people_and_do_not_filter_by_approval_permission(
    monkeypatch,
):
    from app.services import notifications

    org, group, viewer = uuid4(), uuid4(), uuid4()
    monkeypatch.setattr(
        notifications.group_repo,
        "audience_members",
        AsyncMock(return_value=[_member(viewer, "viewer")]),
    )
    scoped = AsyncMock(return_value=[viewer])
    monkeypatch.setattr(notifications.member_repo, "list_member_ids_for", scoped)
    alert = AlertSpec(to=["chosen"], user_ids=[viewer], group_ids=[group])
    assert await NotificationService(AsyncMock())._audience_ids(
        alert, organization_id=org, owner_user_id=None, initiator_user_id=None
    ) == {viewer}
    assert scoped.await_args.kwargs["organization_id"] == org
    assert set(scoped.await_args.kwargs["user_ids"]) == {viewer}
    assert AlertSpec(to=["chosen"], group_ids=[group]).group_ids == [group]
    with pytest.raises(ValidationError):
        AlertSpec(to=["admins"], group_ids=[group])
