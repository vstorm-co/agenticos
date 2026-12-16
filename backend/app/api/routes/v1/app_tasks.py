"""App task routes (#3712): one person's work through an App, its inputs, answers and results.

An App's tasks are listed and created under the App, which the caller must be able
to open; one task's routes delegate to `AppTaskService`, which decides against the
task's Project (or its creator, for a personal task) - never against the App alone.
"""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, File, Form, Query, Response, UploadFile, status

from app.api.deps import AppTaskSvc, ArtifactSvc, Auth
from app.api.public_api import PUBLIC
from app.api.routes.v1._workspace_bytes import file_response
from app.core.config import settings
from app.schemas.app_task import (
    AppTaskCreate,
    AppTaskFileRead,
    AppTaskList,
    AppTaskProjectFile,
    AppTaskRead,
    AppTaskRedelivery,
    AppTaskStateSave,
    AutomaticAppTaskCreate,
)
from app.schemas.workspace import WorkspaceFileRead, WorkspaceListing

router = APIRouter(dependencies=[PUBLIC])


@router.post(
    "/apps/{artifact_id}/tasks", response_model=AppTaskRead, status_code=status.HTTP_201_CREATED
)
async def create_app_task(
    artifact_id: UUID,
    data: AppTaskCreate | AutomaticAppTaskCreate,
    apps: ArtifactSvc,
    service: AppTaskSvc,
    ctx: Auth,
) -> Any:
    """Start a task in an App: in a folder of a Project the caller may use, or as their own.

    A configured workflow may also start one task per confirmed request ID.
    A personal task is never assumed - `destination.kind` says `personal`.
    """
    if isinstance(data, AutomaticAppTaskCreate):
        return await apps.automatic_task(ctx, artifact_id, data)
    return await service.create(ctx, await apps.get(ctx, artifact_id), data)


@router.get("/apps/{artifact_id}/tasks", response_model=AppTaskList)
async def list_app_tasks(
    artifact_id: UUID,
    apps: ArtifactSvc,
    service: AppTaskSvc,
    ctx: Auth,
    q: str | None = Query(None, max_length=200, description="Only titles containing this"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
) -> Any:
    """The App's tasks the caller may read: their own personal ones, and their Projects'.

    Most recently active first. `total` counts every match, so a picker can say how many
    more there are than it shows.
    """
    return await service.list_for_app(
        ctx, await apps.get(ctx, artifact_id), q=q, skip=skip, limit=limit
    )


@router.get("/app-tasks/{task_id}", response_model=AppTaskRead)
async def get_app_task(task_id: UUID, service: AppTaskSvc, ctx: Auth) -> Any:
    """A task in full: saved answers, inputs by revision, runs, deliverables and history."""
    return await service.read(ctx, task_id)


@router.put(
    "/app-tasks/{task_id}/state",
    response_model=AppTaskRead,
    responses={409: {"description": "Someone saved newer answers since `version`"}},
)
async def save_app_task_state(
    task_id: UUID, data: AppTaskStateSave, service: AppTaskSvc, ctx: Auth
) -> Any:
    """Save the page's answers for the task, replacing what was saved before."""
    return await service.save_state(
        ctx, task_id, state=data.state, version=data.version, confirmed=data.confirmed
    )


@router.delete("/app-tasks/{task_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def delete_app_task(task_id: UUID, service: AppTaskSvc, ctx: Auth) -> None:
    """Delete the task, its history and the files it keeps itself. Project files stay."""
    await service.delete(ctx, task_id)


@router.post(
    "/app-tasks/{task_id}/inputs",
    response_model=AppTaskFileRead,
    status_code=status.HTTP_201_CREATED,
)
async def upload_app_task_input(
    task_id: UUID,
    service: AppTaskSvc,
    ctx: Auth,
    file: UploadFile = File(...),
    field: str = Form(pattern=r"^[a-z][a-z0-9_]{0,63}$", description="The input field it is for"),
) -> Any:
    """Add an uploaded file as an input. A Project task also keeps it in `<folder>/inputs`."""
    data = await file.read(settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024 + 1)
    return await service.add_upload(ctx, task_id, field=field, filename=file.filename, data=data)


@router.post(
    "/app-tasks/{task_id}/inputs/from-project",
    response_model=AppTaskFileRead,
    status_code=status.HTTP_201_CREATED,
)
async def choose_app_task_input(
    task_id: UUID, data: AppTaskProjectFile, service: AppTaskSvc, ctx: Auth
) -> Any:
    """Add an existing Project file the caller may read as an input, as it is now."""
    return await service.add_project_file(
        ctx, task_id, field=data.field, project_id=data.project_id, path=data.path
    )


@router.delete(
    "/app-tasks/{task_id}/inputs/{file_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
)
async def remove_app_task_input(
    task_id: UUID, file_id: UUID, service: AppTaskSvc, ctx: Auth
) -> None:
    """Take an input out of the current revision; one a run already read stays with it."""
    await service.remove_input(ctx, task_id, file_id)


@router.delete(
    "/app-tasks/{task_id}/deliverables/{file_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
)
async def delete_app_task_deliverable(
    task_id: UUID, file_id: UUID, service: AppTaskSvc, ctx: Auth
) -> None:
    """Delete a file a personal task delivered. Its entry stays in the task's history."""
    await service.delete_deliverable(ctx, task_id, file_id)


@router.post("/app-tasks/{task_id}/runs/{run_id}/deliver", response_model=AppTaskRead)
async def redeliver_app_task_run(
    task_id: UUID,
    run_id: UUID,
    service: AppTaskSvc,
    ctx: Auth,
    data: AppTaskRedelivery | None = None,
) -> Any:
    """Save a run's results again, as the caller, after saving them failed.

    For whoever may continue the task. The run does not run again; a file saved
    before the failure is not copied twice. Refused once the run's own files are
    gone (409 when there is nothing to save again, 400 when the files are gone).
    """
    if data is not None:
        return await service.redeliver(ctx, task_id, run_id, group_name=data.group_name)
    return await service.redeliver(ctx, task_id, run_id)


@router.get("/app-tasks/{task_id}/files", response_model=WorkspaceListing)
async def list_app_task_files(task_id: UUID, service: AppTaskSvc, ctx: Auth) -> Any:
    """The files the task keeps itself, as Files lists a folder: `<file id>/<name>` each."""
    rows = await service.listing(ctx, task_id)
    items = [
        WorkspaceFileRead(
            path=f"{row.id}/{row.filename}",
            size=row.byte_size,
            is_dir=False,
            modified_at=row.created_at,
        )
        for row in rows
    ]
    return WorkspaceListing(
        scope="task",
        backend="state",
        owner_label="This task",
        items=items,
        total=len(items),
        bytes_total=sum(row.byte_size for row in rows),
    )


@router.get("/app-tasks/{task_id}/files/raw", response_model=None)
async def read_app_task_file(
    task_id: UUID,
    service: AppTaskSvc,
    ctx: Auth,
    path: str = Query(description="`<file id>/<name>`, as the listing gives it"),
    download: bool = Query(False, description="Force a download rather than a preview"),
) -> Response:
    """One file the task keeps itself, as bytes."""
    return file_response(
        await service.file_bytes(ctx, task_id, path=path), path=path, download=download
    )
