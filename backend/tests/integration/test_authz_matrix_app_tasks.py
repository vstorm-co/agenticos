"""The App tasks characterization matrix, `docs/plans/authz/m0/matrices/app_tasks.yaml`, against real rows.

One test per case in the YAML, the pytest id being the case's ID. The YAML holds each
case's principal and expected answer; this module only builds the rows a case needs on
top of the shared world and asks one public entry point, and `authz_matrix.check`
compares what happened with the YAML.

A task is the row `AppTaskService.create` leaves (`AppTask`, written through the task
repository); its page is an organization-visible `Artifact` with one version, so the
routes that open the page first let every principal through. A Project here is
organization-visible, or private with no grant, or shared by a grant a case names. A
delivery case writes the run an ended workflow leaves (`WorkflowRun` and its
`WorkflowFile`, with the bytes in a temporary store) and runs `AppTaskService.collect`,
the call the delivery job makes.

P-KEY-MEMBER-NARROW is a key P-MEMBER issues with `agents:view` only: it holds no
Project or App permission at all. P-KEY-MEMBER-ARTIFACTS is the one P-MEMBER issues with
`artifacts:view` only: it opens the page but holds no Project permission.
"""

import json
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import select

from app.core.permissions import Perm
from app.db.models.app_task import AppTask, AppTaskEvent, AppTaskEventKind, AppTaskFile
from app.db.models.artifact import Artifact, ArtifactMediaType, ArtifactVersion
from app.db.models.organization import OrganizationMember
from app.db.models.project import Project
from app.db.models.resource_grant import GrantLevel, Visibility
from app.db.models.user import User
from app.db.models.workflow import Workflow, WorkflowStatus
from app.db.models.workflow_run import WorkflowRun, WorkflowRunStatus
from app.repositories import app_task as task_repo
from app.repositories import workflow_file as workflow_file_repo
from app.schemas.api_key import ApiKeyCreate
from app.schemas.app_task import AppTaskCreate, AppTaskDestination
from app.services import app_task as app_task_module
from app.services.api_key import ApiKeyService
from app.services.app_task import AppTaskService
from app.services.file_storage import LocalFileStorage
from tests.integration import authz_matrix
from tests.integration.authz_world import FILTERED_OUT, Outcome, World, outcome

pytestmark = [pytest.mark.anyio, pytest.mark.security]

PRIVATE, ORG = Visibility.PRIVATE, Visibility.ORG
FOLDER = "quotes/acme"

MATRIX = authz_matrix.load("app_tasks")
SETUPS, case = authz_matrix.registry()


@pytest.fixture(autouse=True)
def storage(tmp_path: Path) -> Iterator[LocalFileStorage]:
    local = LocalFileStorage(tmp_path)
    with (
        patch("app.services.app_task.get_file_storage", return_value=local),
        patch("app.services.file_storage.get_file_storage", return_value=local),
    ):
        yield local


async def _page(w: World) -> Artifact:
    """An organization-visible page of P-OWNER's with one version, which every task here is made through."""
    row = Artifact(
        id=uuid.uuid4(),
        organization_id=w.org_a.id,
        owner_user_id=w.user("P-OWNER").id,
        visibility=ORG.value,
        name=f"page-{uuid.uuid4().hex[:8]}",
        title="Quote",
    )
    w.db.add(row)
    await w.db.flush()
    w.db.add(
        ArtifactVersion(
            id=uuid.uuid4(),
            artifact_id=row.id,
            number=1,
            media_type=ArtifactMediaType.HTML.value,
            size_bytes=1,
            sha256=uuid.uuid4().hex * 2,
            storage_path=f"authz/{row.id}/1",
            bindings=[],
        )
    )
    await w.db.flush()
    return row


async def _project(w: World, visibility: Visibility = ORG) -> Project:
    row = Project(
        id=uuid.uuid4(),
        organization_id=w.org_a.id,
        owner_user_id=w.user("P-OWNER").id,
        name=f"Quotes {uuid.uuid4().hex[:6]}",
        instructions="",
        backend="state",
        visibility=visibility.value,
    )
    w.db.add(row)
    await w.db.flush()
    return row


async def _task(
    w: World, page: Artifact, creator: str | User, project: Project | None = None
) -> AppTask:
    """The task `creator` started, in `project`'s folder or as their own."""
    user = creator if isinstance(creator, User) else w.user(creator)
    return await task_repo.create(
        w.db,
        organization_id=w.org_a.id,
        artifact_id=page.id,
        project_id=project.id if project else None,
        folder=FOLDER if project else None,
        created_by_user_id=user.id,
        title="ACME quote",
    )


def _path(task: AppTask, tail: str = "") -> str:
    return f"/app-tasks/{task.id}{tail}"


async def _narrow_key(w: World, *scopes: Perm) -> str:
    """P-KEY-MEMBER-NARROW: P-MEMBER's key holding `agents:view` only, or just the `scopes` given."""
    created = await ApiKeyService(w.db).create(
        await w.setup_ctx("P-MEMBER"),
        ApiKeyCreate(name="narrow", scopes=list(scopes) or [Perm.AGENTS_VIEW]),
    )
    return created.key


async def _read(w: World, principal: str, task: AppTask) -> Outcome:
    ctx = await w.ctx(principal)
    return await outcome(lambda: AppTaskService(w.db).read(ctx, task.id))


async def _save(w: World, principal: str, task: AppTask) -> Outcome:
    ctx = await w.ctx(principal)
    return await outcome(
        lambda: AppTaskService(w.db).save_state(
            ctx, task.id, state={"brief": "x"}, version=task.state_version, confirmed=False
        )
    )


async def _delete(w: World, principal: str, task: AppTask) -> Outcome:
    ctx = await w.ctx(principal)
    return await outcome(lambda: AppTaskService(w.db).delete(ctx, task.id))


async def _flags(w: World, principal: str, task: AppTask) -> dict[str, bool]:
    read = await AppTaskService(w.db).read(await w.setup_ctx(principal), task.id)
    return {"can_continue": read.can_continue, "can_delete": read.can_delete}


async def _flag_left_out(
    w: World, principal: str, task: AppTask, flag: str, control: str
) -> Outcome:
    """`filtered_out` when the read succeeds with `flag` false, where `control` reads it true."""
    assert (await _flags(w, control, task))[flag], "the control may not: nothing is proved"
    ctx = await w.ctx(principal)
    read = await AppTaskService(w.db).read(ctx, task.id)
    return await outcome(lambda: _ok() if getattr(read, flag) else _out())


async def _ok() -> object:
    return object()


async def _out() -> object:
    return FILTERED_OUT


async def _listed(
    w: World,
    principal: str,
    page: Artifact,
    target: AppTask,
    control: AppTask,
) -> Outcome:
    """Whether the page's task list shows `target` to `principal`; `control` must be shown either way."""
    ctx = await w.ctx(principal)

    async def listing() -> object:
        found = await AppTaskService(w.db).list_for_app(ctx, page)
        ids = {item.id for item in found.items}
        assert control.id in ids, "the control task is not listed: nothing is proved"
        return found if target.id in ids else FILTERED_OUT

    return await outcome(listing)


@case("M-ATK-001")
async def _(w: World) -> Outcome:
    task = await _task(w, await _page(w), "P-OWNER", await _project(w))
    return await _read(w, "P-MEMBER", task)


@case("M-ATK-002")
async def _(w: World) -> Outcome:
    task = await _task(w, await _page(w), "P-OWNER", await _project(w))
    return await _read(w, "P-VIEWER", task)


@case("M-ATK-003")
async def _(w: World) -> Outcome:
    task = await _task(w, await _page(w), "P-OWNER", await _project(w, PRIVATE))
    return await _read(w, "P-MEMBER", task)


@case("M-ATK-004")
async def _(w: World) -> Outcome:
    project = await _project(w, PRIVATE)
    await w.grant("project", project.id, "P-MEMBER", GrantLevel.USE)
    return await _read(w, "P-MEMBER", await _task(w, await _page(w), "P-OWNER", project))


@case("M-ATK-005")
async def _(w: World) -> Outcome:
    task = await _task(w, await _page(w), "P-OWNER", await _project(w))
    return await _read(w, "P-OTHER-ORG-OWNER", task)


@case("M-ATK-006")
async def _(w: World) -> Outcome:
    task = await _task(w, await _page(w), "P-OWNER", await _project(w))
    return await outcome(lambda: w.call("P-NON-MEMBER", "GET", _path(task)))


@case("M-ATK-007")
async def _(w: World) -> Outcome:
    return await _read(w, "P-MEMBER", await _task(w, await _page(w), "P-MEMBER"))


@case("M-ATK-008")
async def _(w: World) -> Outcome:
    return await _read(w, "P-OWNER", await _task(w, await _page(w), "P-MEMBER"))


@case("M-ATK-009")
async def _(w: World) -> Outcome:
    return await _read(w, "P-APP-ADMIN-MEMBER", await _task(w, await _page(w), "P-MEMBER"))


@case("M-ATK-010")
async def _(w: World) -> Outcome:
    task = await _task(w, await _page(w), "P-OWNER", await _project(w))
    return await _save(w, "P-MEMBER", task)


@case("M-ATK-011")
async def _(w: World) -> Outcome:
    task = await _task(w, await _page(w), "P-OWNER", await _project(w))
    return await _save(w, "P-VIEWER", task)


@case("M-ATK-012")
async def _(w: World) -> Outcome:
    return await _save(w, "P-MEMBER", await _task(w, await _page(w), "P-OWNER"))


@case("M-ATK-013")
async def _(w: World) -> Outcome:
    task = await _task(w, await _page(w), "P-OWNER", await _project(w))
    body = {"state": {"brief": "x"}, "version": task.state_version}
    return await outcome(lambda: w.call("P-KEY-FULL", "PUT", _path(task, "/state"), json=body))


@case("M-ATK-014")
async def _(w: World) -> Outcome:
    task = await _task(w, await _page(w), "P-OWNER", await _project(w))
    token = await w.impersonate()
    body = {"state": {"brief": "x"}, "version": task.state_version}
    return await outcome(
        lambda: w.present("P-IMPERSONATED", token, "PUT", _path(task, "/state"), json=body)
    )


@case("M-ATK-015")
async def _(w: World) -> Outcome:
    task = await _task(w, await _page(w), "P-OWNER", await _project(w))
    return await outcome(lambda: w.call("P-KEY-FULL", "GET", _path(task)))


@case("M-ATK-016")
async def _(w: World) -> Outcome:
    task = await _task(w, await _page(w), "P-OWNER", await _project(w))
    return await outcome(lambda: w.call("P-KEY-READONLY", "GET", _path(task)))


@case("M-ATK-017")
async def _(w: World) -> Outcome:
    task = await _task(w, await _page(w), "P-MEMBER")
    key = await _narrow_key(w)
    return await outcome(lambda: w.present("P-KEY-MEMBER-NARROW", key, "GET", _path(task)))


@case("M-ATK-018")
async def _(w: World) -> Outcome:
    task = await _task(w, await _page(w), "P-OWNER", await _project(w))
    key = await _narrow_key(w)
    return await outcome(lambda: w.present("P-KEY-MEMBER-NARROW", key, "GET", _path(task)))


@case("M-ATK-019")
async def _(w: World) -> Outcome:
    task = await _task(w, await _page(w), "P-OWNER", await _project(w))
    token = await w.impersonate()
    return await outcome(lambda: w.present("P-IMPERSONATED", token, "GET", _path(task)))


@case("M-ATK-020")
async def _(w: World) -> Outcome:
    task = await _task(w, await _page(w), "P-MEMBER")
    token = await w.impersonate()
    return await outcome(lambda: w.present("P-IMPERSONATED", token, "GET", _path(task)))


@case("M-ATK-021")
async def _(w: World) -> Outcome:
    return await _delete(w, "P-MEMBER", await _task(w, await _page(w), "P-MEMBER"))


@case("M-ATK-022")
async def _(w: World) -> Outcome:
    return await _delete(w, "P-OWNER", await _task(w, await _page(w), "P-MEMBER"))


@case("M-ATK-023")
async def _(w: World) -> Outcome:
    task = await _task(w, await _page(w), "P-OWNER", await _project(w))
    return await _delete(w, "P-MEMBER", task)


@case("M-ATK-024")
async def _(w: World) -> Outcome:
    task = await _task(w, await _page(w), "P-MEMBER", await _project(w))
    return await _delete(w, "P-OWNER", task)


@case("M-ATK-025")
async def _(w: World) -> Outcome:
    task = await _task(w, await _page(w), "P-MEMBER", await _project(w))
    return await _delete(w, "P-MEMBER", task)


@case("M-ATK-026")
async def _(w: World) -> Outcome:
    task = await _task(w, await _page(w), "P-VIEWER", await _project(w))
    return await _delete(w, "P-VIEWER", task)


@case("M-ATK-027")
async def _(w: World) -> Outcome:
    project = await _project(w)
    await w.grant("project", project.id, "P-MEMBER", GrantLevel.EDIT)
    return await _delete(w, "P-MEMBER", await _task(w, await _page(w), "P-OWNER", project))


@case("M-ATK-028")
async def _(w: World) -> Outcome:
    task = await _task(w, await _page(w), "P-MEMBER", await _project(w))
    return await outcome(lambda: w.call("P-KEY-FULL", "DELETE", _path(task)))


@case("M-ATK-029")
async def _(w: World) -> Outcome:
    task = await _task(w, await _page(w), "P-MEMBER", await _project(w))
    token = await w.impersonate()
    return await outcome(lambda: w.present("P-IMPERSONATED", token, "DELETE", _path(task)))


async def _create(
    w: World, principal: str, project: Project | None, page: Artifact | None = None
) -> Outcome:
    ctx = await w.ctx(principal)
    destination = (
        AppTaskDestination(kind="project", project_id=project.id, folder=FOLDER)
        if project
        else AppTaskDestination(kind="personal")
    )
    page = page or await _page(w)
    return await outcome(
        lambda: AppTaskService(w.db).create(
            ctx, page, AppTaskCreate(title="ACME quote", destination=destination)
        )
    )


@case("M-ATK-030")
async def _(w: World) -> Outcome:
    return await _create(w, "P-MEMBER", await _project(w))


@case("M-ATK-031")
async def _(w: World) -> Outcome:
    return await _create(w, "P-VIEWER", await _project(w))


@case("M-ATK-032")
async def _(w: World) -> Outcome:
    return await _create(w, "P-MEMBER", await _project(w, PRIVATE))


@case("M-ATK-033")
async def _(w: World) -> Outcome:
    return await _create(w, "P-MEMBER", None)


@case("M-ATK-034")
async def _(w: World) -> Outcome:
    page = await _page(w)
    body = {"title": "ACME quote", "destination": {"kind": "personal"}}
    return await outcome(lambda: w.call("P-KEY-FULL", "POST", f"/apps/{page.id}/tasks", json=body))


@case("M-ATK-035")
async def _(w: World) -> Outcome:
    page = await _page(w)
    target = await _task(w, page, "P-OWNER")
    control = await _task(w, page, "P-MEMBER")
    return await _listed(w, "P-MEMBER", page, target, control)


@case("M-ATK-036")
async def _(w: World) -> Outcome:
    page = await _page(w)
    target = await _task(w, page, "P-MEMBER")
    control = await _task(w, page, "P-OWNER")
    return await _listed(w, "P-OWNER", page, target, control)


@case("M-ATK-037")
async def _(w: World) -> Outcome:
    page = await _page(w)
    target = await _task(w, page, "P-OWNER", await _project(w, PRIVATE))
    control = await _task(w, page, "P-OWNER", await _project(w))
    return await _listed(w, "P-MEMBER", page, target, control)


@case("M-ATK-038")
async def _(w: World) -> Outcome:
    page = await _page(w)
    target = await _task(w, page, "P-OWNER", await _project(w))
    control = await _task(w, page, "P-MEMBER")
    return await _listed(w, "P-MEMBER", page, target, control)


@case("M-ATK-039")
async def _(w: World) -> Outcome:
    task = await _task(w, await _page(w), "P-OWNER", await _project(w))
    return await _flag_left_out(w, "P-VIEWER", task, "can_continue", control="P-MEMBER")


@case("M-ATK-040")
async def _(w: World) -> Outcome:
    task = await _task(w, await _page(w), "P-MEMBER", await _project(w))
    assert (await _flags(w, "P-MEMBER", task))["can_continue"], "the creator may continue"
    response = await w.call("P-KEY-FULL", "GET", _path(task))
    assert response.is_success
    body = json.loads(response.text)
    return await outcome(lambda: _ok() if body["can_continue"] else _out())


@case("M-ATK-041")
async def _(w: World) -> Outcome:
    task = await _task(w, await _page(w), "P-OWNER", await _project(w))
    return await _flag_left_out(w, "P-MEMBER", task, "can_delete", control="P-OWNER")


@case("M-ATK-045")
async def _(w: World) -> Outcome:
    task = await _task(w, await _page(w), "P-MEMBER")
    assert (await _flags(w, "P-MEMBER", task))["can_continue"], "the creator may continue"
    response = await w.call("P-KEY-FULL", "GET", _path(task))
    assert response.is_success
    body = json.loads(response.text)
    return await outcome(lambda: _ok() if body["can_continue"] else _out())


async def _ended_run(
    w: World, task: AppTask, runner: User, *, files: Callable[[uuid.UUID], dict[str, object]]
) -> WorkflowRun:
    """A succeeded run `runner` started for `task`, its output naming one file it made."""
    workflow = Workflow(
        id=uuid.uuid4(),
        organization_id=w.org_a.id,
        owner_user_id=w.user("P-OWNER").id,
        created_by_user_id=w.user("P-OWNER").id,
        slug=f"wf-{uuid.uuid4().hex[:8]}",
        name="Quote",
        status=WorkflowStatus.DRAFT.value,
        visibility=ORG.value,
    )
    w.db.add(workflow)
    await w.db.flush()
    run_id = uuid.uuid4()
    file_id = uuid.uuid4()
    path = f"workflow-files/{w.org_a.id}/{run_id}/{file_id}"
    body = f"result {file_id}".encode()
    await app_task_module.get_file_storage().save_at(path, body)
    run = WorkflowRun(
        id=run_id,
        organization_id=w.org_a.id,
        workflow_id=workflow.id,
        draft_graph_snapshot={"nodes": [], "edges": []},
        status=WorkflowRunStatus.SUCCEEDED.value,
        triggered_by="app",
        execution_principal_user_id=runner.id,
        root_run_id=run_id,
        app_task_id=task.id,
        for_app_task=True,
        input={},
        ended_at=datetime.now(UTC),
        output=files(file_id) | {"text": "Done"},
    )
    w.db.add(run)
    await w.db.flush()
    await workflow_file_repo.create(
        w.db,
        file_id=file_id,
        organization_id=w.org_a.id,
        workflow_run_id=run_id,
        producing_node_run_id=None,
        storage_path=path,
        content_type="text/plain",
        byte_size=len(body),
        filename="quote.txt",
    )
    return run


def _output(file_id: uuid.UUID) -> dict[str, object]:
    ref = {"kind": "file", "file_id": str(file_id), "content_type": "text/plain", "byte_size": 1}
    return {"structured": {"files": [ref]}}


async def _delivery(w: World, task: AppTask, run: WorkflowRun) -> tuple[int, list[str], int]:
    """What `collect` answered, the kinds of the task's delivery events, and the files it kept."""
    delivered = await AppTaskService(w.db).collect(w.org_a.id, run.id)
    events = (
        (await w.db.execute(select(AppTaskEvent).where(AppTaskEvent.task_id == task.id)))
        .scalars()
        .all()
    )
    kept = (
        (await w.db.execute(select(AppTaskFile).where(AppTaskFile.task_id == task.id)))
        .scalars()
        .all()
    )
    kinds = [e.kind for e in events if e.kind != AppTaskEventKind.CREATED.value]
    return delivered, kinds, len(kept)


async def _collect(w: World, principal: str, runner: User, control: User | None = None) -> Outcome:
    """`allowed` when `runner`'s run delivered its file to the task, else `filtered_out`.

    With a `control`, that person's run for another task of the page is delivered first,
    and must be, so a refusal is the runner's alone.
    """
    page = await _page(w)
    if control is not None:
        other = await _task(w, page, control)
        delivered, kinds, kept = await _delivery(
            w, other, await _ended_run(w, other, control, files=_output)
        )
        assert (delivered, kinds, kept) == (1, [AppTaskEventKind.DELIVERED.value], 1), (
            "the control run was not delivered: nothing is proved"
        )
    task = await _task(w, page, runner)
    run = await _ended_run(w, task, runner, files=_output)
    w.as_user(principal)
    delivered, kinds, kept = await _delivery(w, task, run)
    if delivered:
        assert (kinds, kept) == ([AppTaskEventKind.DELIVERED.value], 1)
        return await outcome(_ok)
    assert (kinds, kept) == ([AppTaskEventKind.DELIVERY_FAILED.value], 0)
    return await outcome(_out)


async def _removed(w: World, principal: str) -> User:
    user = User(
        id=uuid.uuid4(),
        email=f"{uuid.uuid4().hex}@example.com",
        hashed_password="x",
        is_active=True,
    )
    w.db.add(user)
    await w.db.flush()
    w.db.add(OrganizationMember(organization_id=w.org_a.id, user_id=user.id, role="member"))
    await w.db.flush()
    w.users[principal] = user
    return user


@case("M-ATK-042")
async def _(w: World) -> Outcome:
    return await _collect(w, "P-MEMBER", w.user("P-MEMBER"))


@case("M-ATK-043")
async def _(w: World) -> Outcome:
    departed = await _removed(w, "P-REMOVED-MIDRUN")
    await w.remove("P-REMOVED-MIDRUN")
    return await _collect(w, "P-REMOVED-MIDRUN", departed, control=w.user("P-MEMBER"))


@case("M-ATK-044")
async def _(w: World) -> Outcome:
    return await _collect(w, "P-DEACTIVATED", w.user("P-DEACTIVATED"), control=w.user("P-MEMBER"))


@case("M-ATK-046")
async def _(w: World) -> Outcome:
    page = await _page(w)
    personal = await _task(w, page, "P-MEMBER")
    shared = await _task(w, page, "P-OWNER", await _project(w))
    session = await AppTaskService(w.db).list_for_app(await w.setup_ctx("P-MEMBER"), page)
    assert {personal.id, shared.id} <= {item.id for item in session.items}, (
        "the session lists both tasks: nothing is proved"
    )
    key = await _narrow_key(w, Perm.ARTIFACTS_VIEW)

    async def listing() -> object:
        response = await w.present("P-KEY-MEMBER-ARTIFACTS", key, "GET", f"/apps/{page.id}/tasks")
        assert response.is_success, "the key could not open the page: nothing is proved"
        ids = {uuid.UUID(item["id"]) for item in json.loads(response.text)["items"]}
        assert shared.id not in ids, "the key lists the Project task: it holds no projects:view"
        return response if personal.id in ids else FILTERED_OUT

    return await outcome(listing)


@pytest.mark.parametrize("case_id", list(MATRIX))
async def test_app_tasks_matrix(
    authz_world: World, case_id: str, record_property: Callable[[str, object], None]
) -> None:
    await authz_matrix.check(authz_world, MATRIX[case_id], SETUPS, record_property)


def test_every_setup_is_a_case_of_the_matrix() -> None:
    assert set(SETUPS) <= set(MATRIX), (
        f"setups with no case in app_tasks.yaml: {sorted(set(SETUPS) - set(MATRIX))}"
    )
