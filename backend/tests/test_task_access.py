"""Managed tasks keep API scopes, live audience and record state as independent gates."""

from dataclasses import replace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.core.permissions import Perm
from app.db.models.task_board import TaskBoard, TaskLink
from app.repositories import virtual_table_repo
from app.services import task_access as access
from app.services.tasks import _board_description
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution

pytestmark = [pytest.mark.anyio, pytest.mark.security]


async def test_machine_publishers_and_read_scoped_keys_cannot_edit_managed_tasks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = MagicMock()
    owner = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
    )
    assert not await access.scope_allows(
        db, replace(owner, user_id=None), "organization", owner.organization_id, edit=True
    )
    key = replace(owner, key_scopes=frozenset({Perm.TABLES_VIEW}))
    assert not await access.scope_allows(db, key, "private", owner.user_id, edit=True)
    assert not await access.may_edit_board_table(db, key, "project", uuid4())
    assert not await access.may_edit_board_table(
        db, replace(owner, user_id=None), "project", uuid4()
    )
    assert await access.scope_allows(db, key, "private", owner.user_id, edit=False)
    assert not await access.scope_allows(
        db, owner, "unsupported", owner.organization_id, edit=False
    )


async def test_grant_only_editors_still_need_a_live_board_and_edit_level(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role="viewer",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
    )
    db = MagicMock()
    boards = AsyncMock(return_value=None)
    grants = AsyncMock(return_value=None)
    monkeypatch.setattr(access.task_repo, "for_scope", boards)
    monkeypatch.setattr(access.resource_grant_repo, "get_level", grants)
    assert not await access.may_edit_board_table(db, ctx, "project", uuid4())
    boards.return_value = TaskBoard(table_id=uuid4())
    assert not await access.may_edit_board_table(db, ctx, "project", uuid4())
    grants.return_value = "read"
    assert not await access.may_edit_board_table(db, ctx, "project", uuid4())
    grants.return_value = "edit"
    assert await access.may_edit_board_table(db, ctx, "project", uuid4())


async def test_orphaned_or_deleted_task_cannot_be_executed(monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
    )
    link = AsyncMock(return_value=None)
    record = AsyncMock(return_value=None)
    monkeypatch.setattr(access.task_repo, "for_trigger", link)
    monkeypatch.setattr(access.task_repo, "record", record)
    assert not await access.execution_allows(MagicMock(), ctx, uuid4())
    link.return_value = TaskLink(record_id=uuid4())
    assert not await access.execution_allows(MagicMock(), ctx, uuid4())


async def test_table_audience_partitions_allowed_and_denied_managed_tables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
    )
    mine = TaskBoard(table_id=uuid4(), scope_kind="private", scope_id=ctx.user_id)
    other = TaskBoard(table_id=uuid4(), scope_kind="private", scope_id=uuid4())
    monkeypatch.setattr(access.task_repo, "boards", AsyncMock(return_value=[mine, other]))
    assert await access.table_audience(MagicMock(), ctx) == ([mine.table_id], [other.table_id])


@pytest.mark.parametrize("missing", ["authority", "link", "record", "board"])
async def test_start_refuses_work_that_disappears_after_dispatch(
    monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    from app.db.models.agent_trigger import AgentTrigger
    from app.db.models.virtual_table import VirtualTableRecord
    from app.services.task_execution import TaskExecution

    ctx = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
    )
    monkeypatch.setattr(access, "execution_allows", AsyncMock(return_value=missing != "authority"))
    monkeypatch.setattr(
        access.task_repo,
        "for_trigger",
        AsyncMock(return_value=None if missing == "link" else TaskLink(record_id=uuid4())),
    )
    monkeypatch.setattr(
        access.task_repo,
        "record",
        AsyncMock(
            return_value=None if missing == "record" else VirtualTableRecord(table_id=uuid4())
        ),
    )
    monkeypatch.setattr(access.task_repo, "for_table", AsyncMock(return_value=None))
    monkeypatch.setattr(virtual_table_repo, "get_table", AsyncMock(return_value=None))
    db = MagicMock()
    assert not await TaskExecution(db).started(ctx, AgentTrigger(id=uuid4()))
    db.flush.assert_not_called()


@pytest.mark.parametrize("missing", ["link", "record", "board"])
async def test_unavailable_task_does_not_recreate_deleted_records(
    monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    from app.db.models.agent_trigger import AgentTrigger
    from app.db.models.virtual_table import VirtualTableRecord
    from app.services.task_execution import TaskExecution

    monkeypatch.setattr(
        access.task_repo,
        "for_trigger",
        AsyncMock(return_value=None if missing == "link" else TaskLink(record_id=uuid4())),
    )
    monkeypatch.setattr(
        access.task_repo,
        "record",
        AsyncMock(
            return_value=None if missing == "record" else VirtualTableRecord(table_id=uuid4())
        ),
    )
    monkeypatch.setattr(access.task_repo, "for_table", AsyncMock(return_value=None))
    monkeypatch.setattr(virtual_table_repo, "get_table", AsyncMock(return_value=None))
    db = MagicMock()
    await TaskExecution(db).unavailable(AgentTrigger(id=uuid4(), organization_id=uuid4()))
    db.flush.assert_not_called()


def _board(kind: str, scope_id: object) -> TaskBoard:
    return TaskBoard(scope_kind=kind, scope_id=scope_id, table_id=uuid4())


@pytest.mark.parametrize(
    ("role", "manages"), [("owner", True), ("admin", True), ("builder", False), ("member", False)]
)
async def test_only_an_all_scope_editor_changes_the_organizations_board(
    role: str, manages: bool
) -> None:
    ctx = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role=role,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
    )
    board = _board("organization", ctx.organization_id)
    assert await access.board_allows(MagicMock(), ctx, board, Perm.TABLES_EDIT)
    assert await access.board_manages(MagicMock(), ctx, board) is manages


async def test_a_board_its_caller_cannot_edit_or_a_keyless_subject_is_never_theirs_to_change() -> (
    None
):
    owner = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
    )
    board = _board("organization", owner.organization_id)
    assert not await access.board_manages(MagicMock(), replace(owner, user_id=None), board)
    assert not await access.board_manages(
        MagicMock(), replace(owner, key_scopes=frozenset({Perm.TABLES_VIEW})), board
    )
    assert not await access.board_manages(MagicMock(), owner, _board("unsupported", uuid4()))


async def test_a_private_board_is_its_persons_to_change() -> None:
    member = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role="member",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
    )
    assert await access.board_manages(MagicMock(), member, _board("private", member.user_id))
    assert not await access.board_manages(MagicMock(), member, _board("private", uuid4()))


async def test_a_group_board_is_its_leads_to_change(monkeypatch: pytest.MonkeyPatch) -> None:
    member = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role="member",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
    )
    board = _board("group", uuid4())
    membership = MagicMock(is_lead=False)
    monkeypatch.setattr(access.group_repo, "get", AsyncMock(return_value=MagicMock()))
    monkeypatch.setattr(access.group_repo, "get_member", AsyncMock(return_value=membership))
    assert await access.board_allows(MagicMock(), member, board, Perm.TABLES_EDIT)
    assert not await access.board_manages(MagicMock(), member, board)
    membership.is_lead = True
    assert await access.board_manages(MagicMock(), member, board)


async def test_a_project_board_is_its_owners_to_change(monkeypatch: pytest.MonkeyPatch) -> None:
    member = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role="member",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
    )
    board = _board("project", uuid4())
    project = MagicMock(owner_user_id=uuid4())
    monkeypatch.setattr(access.project_repo, "get", AsyncMock(return_value=project))
    monkeypatch.setattr(access, "board_allows", AsyncMock(return_value=True))
    assert not await access.board_manages(MagicMock(), member, board)
    project.owner_user_id = member.user_id
    assert await access.board_manages(MagicMock(), member, board)


async def test_only_a_task_board_answers_whether_it_may_be_changed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
    )
    lookup = AsyncMock(return_value=None)
    monkeypatch.setattr(access.task_repo, "for_table", lookup)
    assert await access.manages_table(MagicMock(), owner, uuid4()) is None
    lookup.return_value = _board("organization", owner.organization_id)
    assert await access.manages_table(MagicMock(), owner, uuid4()) is True


@pytest.mark.parametrize("present,editable", [(False, False), (True, False), (True, True)])
async def test_agent_board_management_requires_a_live_agent_and_current_edit_access(
    monkeypatch: pytest.MonkeyPatch, present: bool, editable: bool
) -> None:
    member = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role="member",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
    )
    monkeypatch.setattr(access, "board_allows", AsyncMock(return_value=True))
    monkeypatch.setattr(
        access.agent_repo, "get", AsyncMock(return_value=MagicMock() if present else None)
    )
    from app.services.authz import Decision, Reason

    grant = AsyncMock(return_value=Decision(Reason.ALLOWED if editable else Reason.NOT_ADMITTED))
    monkeypatch.setattr(access.AuthorizationService, "authorize", grant)
    assert await access.board_manages(MagicMock(), member, _board("agent", uuid4())) is (
        present and editable
    )
    assert grant.await_count == int(present)


async def test_an_agent_deleted_after_scope_admission_cannot_gain_a_task_board(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.exceptions import NotFoundError
    from app.schemas.task import BoardEnsure
    from app.services import tasks

    ctx = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
    )
    monkeypatch.setattr(tasks, "scope_allows", AsyncMock(return_value=True))
    monkeypatch.setattr(tasks.agent_repo, "get", AsyncMock(return_value=None))
    with pytest.raises(NotFoundError, match="Task scope not found"):
        await tasks.TaskService(MagicMock()).ensure_board(
            ctx, BoardEnsure(scope="agent", scope_id=uuid4())
        )


@pytest.mark.parametrize(
    ("scope", "name", "said"),
    [
        ("project", "Q1 launch", "Tasks of the Q1 launch project, shared with chat and Inbox."),
        ("private", "Ada", "Your own tasks, shared with chat and Inbox."),
        ("group", None, "The group's tasks, shared with chat and Inbox."),
        ("agent", "Nora", "Tasks for Nora, shared with chat and Inbox."),
    ],
)
def test_a_board_says_whose_tasks_it_holds(scope: str, name: str | None, said: str) -> None:
    # #3959 round 3: the description read as the mechanism, not the board.
    assert _board_description(scope, name) == said


async def test_due_tasks_of_a_table_that_is_not_a_board_are_not_found(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from datetime import UTC, datetime

    from app.core.exceptions import NotFoundError
    from app.services import tasks

    monkeypatch.setattr(tasks.task_repo, "for_table", AsyncMock(return_value=None))
    ctx = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
    )

    with pytest.raises(NotFoundError, match="Task board not found"):
        await tasks.TaskService(MagicMock()).due_before(ctx, uuid4(), datetime.now(UTC), limit=10)


async def test_a_room_board_is_its_owners_to_change(monkeypatch: pytest.MonkeyPatch) -> None:
    member = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role="member",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
    )
    board = _board("room", uuid4())
    place = MagicMock(role="member")
    current = AsyncMock(return_value=place)
    monkeypatch.setattr(access, "board_allows", AsyncMock(return_value=True))
    monkeypatch.setattr(access.conversation_member_repo, "current", current)

    assert not await access.board_manages(MagicMock(), member, board)
    place.role = "owner"
    assert await access.board_manages(MagicMock(), member, board)
    current.return_value = None
    assert not await access.board_manages(MagicMock(), member, board)
