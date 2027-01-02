"""The App task routes, through the app (#3712).

`tests/integration/test_app_tasks.py` proves what the service decides on real rows.
What is left is each handler: it resolves the App through the App service where the
path names one, delegates with the path, query and body, and answers in the shape
the console reads.
"""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient, Response

from app.api import deps
from app.core.config import settings
from app.core.permissions import OrgRoleName
from app.main import app
from app.schemas.app_task import AppTaskFileRead, AppTaskList, AppTaskRead
from app.services.app_task import AppTaskService
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution

pytestmark = pytest.mark.anyio

_CTX = Principal(
    user_id=uuid.uuid4(),
    organization_id=uuid.uuid4(),
    active_member_role=OrgRoleName.MEMBER,
    account_is_app_admin=False,
    execution=Execution.REQUEST,
    credential=Credential.SESSION,
    impersonator_id=None,
    key_scopes=None,
    deployment_admin_granted=False,
)
_NOW = datetime(2026, 12, 2, tzinfo=UTC)


def _task() -> AppTaskRead:
    return AppTaskRead(
        id=uuid.uuid4(),
        artifact_id=uuid.uuid4(),
        app_title="Quotes",
        project_id=None,
        folder=None,
        title="ACME",
        status="draft",
        revision=1,
        created_by_user_id=_CTX.user_id,
        created_by_name="Olga",
        workflow_ids=[],
        workflow_names=[],
        run_count=0,
        deliverable_count=0,
        created_at=_NOW,
        last_activity_at=_NOW,
        state={},
        state_version=0,
        scratch_expired_at=None,
        can_continue=True,
        can_delete=True,
        inputs=[],
        deliverables=[],
        runs=[],
        events=[],
    )


def _file() -> AppTaskFileRead:
    return AppTaskFileRead(
        id=uuid.uuid4(),
        role="input",
        field="source",
        revision=1,
        superseded_in=None,
        filename="spec.pdf",
        content_type="application/pdf",
        byte_size=8,
        workflow_run_id=None,
        created_at=_NOW,
        created_by_user_id=_CTX.user_id,
        available=True,
        presented=None,
    )


@pytest.fixture
async def services() -> AsyncIterator[tuple[MagicMock, MagicMock]]:
    tasks, apps = MagicMock(), MagicMock()
    apps.get = AsyncMock(return_value=SimpleNamespace(id=uuid.uuid4()))
    app.dependency_overrides[deps.get_auth_context] = lambda: _CTX
    app.dependency_overrides[deps.get_app_task_service] = lambda: tasks
    app.dependency_overrides[deps.get_artifact_service] = lambda: apps
    yield tasks, apps
    app.dependency_overrides.clear()


async def _call(method: str, path: str, **kwargs: Any) -> Response:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.request(method, f"{settings.API_V1_STR}{path}", **kwargs)


async def test_a_task_is_created_and_listed_under_the_app_it_opened(
    services: tuple[MagicMock, MagicMock],
):
    tasks, apps = services
    artifact_id = uuid.uuid4()
    apps.automatic_task = AsyncMock(return_value=_task())
    request = {
        "request_id": str(uuid.uuid4()),
        "workflow_id": str(uuid.uuid4()),
        "destination": {"project_id": str(uuid.uuid4()), "root": "Mailings"},
    }
    assert (await _call("POST", f"/apps/{artifact_id}/tasks", json=request)).status_code == 201
    apps.automatic_task.assert_awaited_once()
    tasks.create = AsyncMock(return_value=_task())
    tasks.list_for_app = AsyncMock(return_value=AppTaskList(items=[], total=0))

    created = await _call(
        "POST",
        f"/apps/{artifact_id}/tasks",
        json={"title": "ACME", "destination": {"kind": "personal"}},
    )
    listed = await _call("GET", f"/apps/{artifact_id}/tasks")
    searched = await _call(
        "GET", f"/apps/{artifact_id}/tasks", params={"q": "acme", "skip": "20", "limit": "10"}
    )
    too_many = await _call("GET", f"/apps/{artifact_id}/tasks", params={"limit": "101"})

    assert created.status_code == 201 and created.json()["title"] == "ACME"
    assert listed.json() == {"items": [], "total": 0}
    assert tasks.list_for_app.await_args_list[0].kwargs == {"q": None, "skip": 0, "limit": 50}
    assert searched.status_code == 200
    assert tasks.list_for_app.await_args.kwargs == {"q": "acme", "skip": 20, "limit": 10}
    assert too_many.status_code == 422
    apps.get.assert_awaited_with(_CTX, artifact_id)
    assert tasks.create.await_args.args[2].destination.kind == "personal"


async def test_a_destination_that_names_no_place_is_refused_at_the_edge(
    services: tuple[MagicMock, MagicMock],
):
    tasks, _apps = services
    tasks.create = AsyncMock()
    for destination in (
        {"kind": "project"},
        {"kind": "project", "project_id": str(uuid.uuid4()), "folder": "  "},
        {"kind": "personal", "folder": "quotes"},
    ):
        response = await _call(
            "POST",
            f"/apps/{uuid.uuid4()}/tasks",
            json={"title": "ACME", "destination": destination},
        )
        assert response.status_code == 422
    tasks.create.assert_not_awaited()


async def test_one_tasks_routes_delegate_with_the_path_and_body(
    services: tuple[MagicMock, MagicMock],
):
    tasks, _apps = services
    task_id, file_id, project_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    tasks.read = AsyncMock(return_value=_task())
    tasks.save_state = AsyncMock(return_value=_task())
    tasks.delete = AsyncMock()
    tasks.add_upload = AsyncMock(return_value=_file())
    tasks.add_project_file = AsyncMock(return_value=_file())
    tasks.remove_input = AsyncMock()
    tasks.delete_deliverable = AsyncMock()
    tasks.redeliver = AsyncMock(return_value=_task())
    run_id = uuid.uuid4()

    assert (await _call("GET", f"/app-tasks/{task_id}")).status_code == 200
    redelivered = await _call("POST", f"/app-tasks/{task_id}/runs/{run_id}/deliver")
    assert redelivered.status_code == 200
    tasks.redeliver.assert_awaited_once_with(_CTX, task_id, run_id)
    corrected = await _call(
        "POST", f"/app-tasks/{task_id}/runs/{run_id}/deliver", json={"group_name": "Product A"}
    )
    assert corrected.status_code == 200
    tasks.redeliver.assert_awaited_with(_CTX, task_id, run_id, group_name="Product A")
    saved = await _call(
        "PUT",
        f"/app-tasks/{task_id}/state",
        json={"state": {"margin": 12}, "version": 3, "confirmed": True},
    )
    uploaded = await _call(
        "POST",
        f"/app-tasks/{task_id}/inputs",
        files={"file": ("spec.pdf", b"%PDF-1.7", "application/pdf")},
        data={"field": "source"},
    )
    chosen = await _call(
        "POST",
        f"/app-tasks/{task_id}/inputs/from-project",
        json={"field": "source", "project_id": str(project_id), "path": "specs/plan.md"},
    )
    removed = await _call("DELETE", f"/app-tasks/{task_id}/inputs/{file_id}")
    dropped = await _call("DELETE", f"/app-tasks/{task_id}/deliverables/{file_id}")
    deleted = await _call("DELETE", f"/app-tasks/{task_id}")

    assert saved.status_code == 200
    tasks.save_state.assert_awaited_once_with(
        _CTX, task_id, state={"margin": 12}, version=3, confirmed=True
    )
    assert uploaded.status_code == 201 and uploaded.json()["filename"] == "spec.pdf"
    tasks.add_upload.assert_awaited_once_with(
        _CTX, task_id, field="source", filename="spec.pdf", data=b"%PDF-1.7"
    )
    assert chosen.status_code == 201
    tasks.add_project_file.assert_awaited_once_with(
        _CTX, task_id, field="source", project_id=project_id, path="specs/plan.md"
    )
    assert [removed.status_code, dropped.status_code, deleted.status_code] == [204, 204, 204]
    tasks.remove_input.assert_awaited_once_with(_CTX, task_id, file_id)
    tasks.delete_deliverable.assert_awaited_once_with(_CTX, task_id, file_id)
    tasks.delete.assert_awaited_once_with(_CTX, task_id)


async def test_an_input_for_no_field_name_is_refused_at_the_edge(
    services: tuple[MagicMock, MagicMock],
):
    tasks, _apps = services
    tasks.add_upload = AsyncMock()
    response = await _call(
        "POST",
        f"/app-tasks/{uuid.uuid4()}/inputs",
        files={"file": ("a.pdf", b"%PDF", "application/pdf")},
        data={"field": "Not A Field"},
    )
    assert response.status_code == 422
    tasks.add_upload.assert_not_awaited()


async def test_the_files_a_task_keeps_are_listed_and_served_like_workspace_files(
    services: tuple[MagicMock, MagicMock],
):
    tasks, _apps = services
    kept = _file()
    tasks.listing = AsyncMock(return_value=[kept])
    tasks.file_bytes = AsyncMock(return_value=b"%PDF-1.7")
    task_id = uuid.uuid4()

    listing = await _call("GET", f"/app-tasks/{task_id}/files")
    raw = await _call(
        "GET",
        f"/app-tasks/{task_id}/files/raw",
        params={"path": f"{kept.id}/spec.pdf", "download": "true"},
    )

    body = listing.json()
    assert body["scope"] == "task" and body["total"] == 1 and body["bytes_total"] == 8
    assert body["items"][0]["path"] == f"{kept.id}/spec.pdf"
    assert raw.status_code == 200 and raw.content == b"%PDF-1.7"
    assert raw.headers["content-disposition"].startswith("attachment")
    tasks.file_bytes.assert_awaited_once_with(_CTX, task_id, path=f"{kept.id}/spec.pdf")


async def test_a_projects_workflow_runs_are_its_tasks_filtered(
    services: tuple[MagicMock, MagicMock],
):
    tasks, _apps = services
    tasks.list_for_project = AsyncMock(return_value=AppTaskList(items=[], total=0))
    project_id, workflow_id = uuid.uuid4(), uuid.uuid4()

    response = await _call(
        "GET",
        f"/projects/{project_id}/tasks",
        params=[
            ("status", "running"),
            ("status", "failed"),
            ("workflow_id", str(workflow_id)),
            ("since", "2026-12-01T00:00:00Z"),
            ("limit", "10"),
        ],
    )

    assert response.status_code == 200
    kwargs = tasks.list_for_project.await_args.kwargs
    assert kwargs["statuses"] == ["running", "failed"]
    assert kwargs["workflow_id"] == workflow_id
    assert kwargs["since"] == datetime(2026, 12, 1, tzinfo=UTC)
    assert kwargs["until"] is None and kwargs["limit"] == 10


def test_the_route_dependency_builds_the_service_on_the_requests_session():
    db = MagicMock()
    service = deps.get_app_task_service(db)
    assert isinstance(service, AppTaskService) and service.db is db
