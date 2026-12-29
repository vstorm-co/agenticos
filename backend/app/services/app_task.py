"""App tasks: the work a person does through an App, kept as one thing across its runs (#3712).

A page's action starts a workflow run as the person who confirmed it. A task gathers
what those runs share: where the files go, the inputs (the task's own copy of each, by
revision), the answers the page saved, the runs started for it and the files they
delivered. It is created with an explicit destination - a folder of a Project, or the
person's own - and nothing about it is inferred later.

Who may do what:

- A Project task is read by whoever may view the Project, and continued (answers,
  inputs, runs) by whoever may use it, each as themselves. A personal task is its
  creator's alone. Sharing the App or its workflow grants nothing here.
- A run keeps the identity it was started with. Continuing a task as another member
  starts their own run, with their own access and credentials; the task records
  who did what, never an input's value.
- Delivered files are written by the run's own principal: into the Project folder for
  a Project task, or kept by the task for a personal one. A principal who may no
  longer write there delivers nothing, and the history says so.

Storage: a task keeps its own copies of its inputs, the snapshot each result was made
from, for as long as it exists; an operator may set `APP_TASK_SCRATCH_DAYS` to remove
those of a task nobody touched for that long. Its answers,
history and deliverables stay until the task is deleted, and a Project's own files
are the Project's - deleting a task never removes them.
"""

import hashlib
import json
import logging
import posixpath
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4, uuid5

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.background import spawn_after_commit
from app.core.config import settings
from app.core.exceptions import (
    AuthorizationError,
    BadRequestError,
    ConflictError,
    NotFoundError,
)
from app.core.permissions import Perm
from app.db.models.app_task import (
    TASK_STATUS_OF_RUN,
    AppTask,
    AppTaskEvent,
    AppTaskEventKind,
    AppTaskFile,
    AppTaskFileRole,
    AppTaskStatus,
)
from app.db.models.artifact import Artifact, ArtifactVersion
from app.db.models.project import Project
from app.db.models.workflow_file import WorkflowFile
from app.db.models.workflow_run import WorkflowRun, WorkflowRunStatus
from app.db.session import get_worker_db_context
from app.repositories import app_task as task_repo
from app.repositories import member_repo, user_repo
from app.repositories import project as project_repo
from app.repositories import workflow_file as workflow_file_repo
from app.repositories import workflow_run as workflow_run_repo
from app.schemas.app_task import (
    MAX_STATE_BYTES,
    AppTaskCreate,
    AppTaskEventRead,
    AppTaskFileRead,
    AppTaskFiling,
    AppTaskList,
    AppTaskRead,
    AppTaskRunRead,
    AppTaskSummary,
    AutomaticAppTaskCreate,
    valid_folder_name,
)
from app.schemas.artifact import ArtifactActionRunStarted
from app.schemas.presented_file import PresentedFile, PresentedFileOrigin
from app.services import artifact_actions
from app.services.access import PROJECT
from app.services.artifact_consent import as_themselves
from app.services.authz import (
    AuthorizationService,
    Principal,
    PrincipalService,
    ProjectTarget,
    action_for,
)
from app.services.file_storage import delete_files_best_effort, get_file_storage
from app.services.project import ProjectService, project_path
from app.services.workflow_execution.staged_files import StagedFile, checked_input, input_name
from app.workflows.contracts.fields import FILE_FIELD_TYPES
from app.workflows.contracts.io import FileRef, file_refs

logger = logging.getLogger(__name__)


async def _authorized(
    db: AsyncSession,
    ctx: Principal,
    project: Project,
    perm: Perm,
    **_: object,
) -> bool:
    action = action_for(PROJECT.key, perm)
    if action is None:
        raise RuntimeError(f"unmapped project permission: {perm}")
    decision = await AuthorizationService(db).authorize(
        ctx,
        action,
        ProjectTarget(project_id=project.id, row=project),
    )
    return decision.allowed


INPUTS_FOLDER = "inputs"
RESULTS_FOLDER = "results"

NOT_FOUND = "Task not found"
NO_LONGER_KEPT = (
    "This input's copy was removed after the task stayed idle; add the file again to continue."
)
RESULT_FILES_EXPIRED = "The run's files are no longer kept; start the run again"


def task_status_of(run_status: str) -> AppTaskStatus:
    """A task's status, as its latest run's status says."""
    return TASK_STATUS_OF_RUN.get(run_status, AppTaskStatus.RUNNING)


def _storage_path(task: AppTask, file_id: UUID) -> str:
    return f"app-tasks/{task.organization_id}/{task.id}/{file_id}"


def _deliverable_id(task: AppTask, run: WorkflowRun, ref: FileRef) -> UUID:
    # A retry must reuse the same row and personal storage key for this output.
    return uuid5(task.id, f"{run.id}:{ref.file_id}")


def _delivery_of(
    event: AppTaskEvent | None,
) -> tuple[Literal["delivered", "failed"] | None, str | None]:
    """How saving a run's results stands, and why it failed if it did."""
    if event is None:
        return None, None
    if event.kind == AppTaskEventKind.DELIVERED.value:
        return "delivered", None
    reason = event.details.get("reason")
    return "failed", reason if isinstance(reason, str) else None


def _digest(workflow_id: UUID, revision: int, run_input: dict[str, Any]) -> str:
    canonical = json.dumps(
        {"workflow": str(workflow_id), "revision": revision, "input": run_input},
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def _invalid(field: str, message: str) -> BadRequestError:
    return BadRequestError(message=message, details={"field": field})


def filing_folder(rule: AppTaskFiling, output: object, occupied: set[str], now: datetime) -> str:
    """Select a folder under the configured root while the caller owns the Project lock."""
    folder = project_path(rule.root)
    if rule.group_by is not None:
        value = output.get(rule.group_by) if isinstance(output, dict) else None
        if not isinstance(value, str) or not valid_folder_name(value):
            raise BadRequestError(
                message=f"Workflow output {rule.group_by} must be a single safe folder name"
            )
        folder = project_path(posixpath.join(folder, value))
    if folder not in occupied:
        return folder
    if rule.collision == "fail":
        raise BadRequestError(message="The Project folder is already in use")
    timestamp = now.astimezone(UTC).strftime("%Y-%m-%d_%H-%M-%S")
    candidate = posixpath.join(folder, timestamp)
    index = 1
    while candidate in occupied:
        index += 1
        candidate = posixpath.join(folder, f"{timestamp}_{index}")
    return candidate


class AppTaskService:
    """App tasks: who may read and continue them, their files, runs and results."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.projects = ProjectService(db)

    # Access -------------------------------------------------------------------

    async def _task(
        self, ctx: Principal, task_id: UUID, *, act: bool, lock: bool = False
    ) -> tuple[AppTask, Project | None]:
        """The task and its Project, when `ctx` may read it - or, with `act`, continue it.

        Continuing or deleting locks the row for the rest of the transaction,
        so a deletion can account for every file a concurrent revision added.

        Raises:
            NotFoundError: No such task, or one `ctx` may not read - told alike.
            AuthorizationError: `ctx` may read it but not continue it, or is not a member
                acting as themselves.
        """
        task = await task_repo.get(
            self.db, task_id, organization_id=ctx.organization_id, for_update=act or lock
        )
        missing = NotFoundError(message=NOT_FOUND, details={"task_id": str(task_id)})
        if task is None:
            raise missing
        if act:
            await self._acting_member(ctx)
        if task.project_id is None:
            if ctx.user_id is None or task.created_by_user_id != ctx.user_id:
                raise missing
            # A key needs a named scope for personal App data (F-961), same idea
            # as personal_key_needs for settings - creator alone is not enough.
            if not PrincipalService.key_allows(ctx, Perm.ARTIFACTS_VIEW):
                raise missing
            return task, None
        try:
            project = await self.projects.get(
                ctx, task.project_id, perm=Perm.PROJECTS_USE if act else Perm.PROJECTS_VIEW
            )
        except NotFoundError as exc:
            raise missing from exc
        return task, project

    async def require_continuation(self, ctx: Principal, task_id: UUID) -> None:
        """Authorize and lock the task before retrying one of its workflow runs."""
        await self._task(ctx, task_id, act=True)

    async def _acting_member(self, ctx: Principal) -> None:
        if (
            not as_themselves(ctx)
            or ctx.user_id is None
            or await member_repo.get_active(
                self.db, organization_id=ctx.organization_id, user_id=ctx.user_id
            )
            is None
        ):
            raise AuthorizationError(
                message="Only a member acting as themselves can continue an App task"
            )

    async def _may(
        self, ctx: Principal, task: AppTask, project: Project | None, perm: Perm
    ) -> bool:
        if project is None:
            return as_themselves(ctx) and task.created_by_user_id == ctx.user_id
        return as_themselves(ctx) and await _authorized(self.db, ctx, project, perm)

    async def _may_delete(self, ctx: Principal, task: AppTask, project: Project | None) -> bool:
        return as_themselves(ctx) and (
            task.created_by_user_id == ctx.user_id
            or (project is not None and await self._may(ctx, task, project, Perm.PROJECTS_EDIT))
        )

    async def _event(
        self,
        ctx: Principal | None,
        task: AppTask,
        kind: AppTaskEventKind,
        *,
        run_id: UUID | None = None,
        key: str | None = None,
        actor_user_id: UUID | None = None,
        **details: Any,
    ) -> AppTaskEvent:
        return await task_repo.add_event(
            self.db,
            organization_id=task.organization_id,
            task_id=task.id,
            actor_user_id=ctx.user_id if ctx is not None else actor_user_id,
            kind=kind.value,
            revision=task.revision,
            workflow_run_id=run_id,
            idempotency_key=key,
            details=details,
        )

    # Tasks --------------------------------------------------------------------

    async def automatic(
        self, ctx: Principal, artifact: Artifact, data: AutomaticAppTaskCreate, workflow: str
    ) -> AppTaskRead:
        """Reserve one task per confirmation and stage files until the workflow has run."""
        await self._acting_member(ctx)
        rule = AppTaskFiling(workflow_id=data.workflow_id, **data.destination.model_dump())
        project = await self.projects.get(ctx, rule.project_id, perm=Perm.PROJECTS_USE)
        await project_repo.get(
            self.db, project.id, organization_id=ctx.organization_id, for_update=True
        )
        identity = uuid5(artifact.id, f"{ctx.subject_id}:{data.request_id}")
        previous = await task_repo.get(self.db, identity, organization_id=ctx.organization_id)
        if previous is not None:
            if (
                previous.filing is None
                or AppTaskFiling.model_validate(previous.filing).model_copy(
                    update={"reserved": False}
                )
                != rule
            ):
                raise ConflictError(message="This request already has a different destination")
            return await self.read(ctx, identity)
        task = await task_repo.create(
            self.db,
            task_id=identity,
            organization_id=ctx.organization_id,
            artifact_id=artifact.id,
            project_id=project.id,
            folder=project_path(rule.root),
            filing=rule.model_dump(mode="json"),
            created_by_user_id=ctx.user_id,
            title=workflow[:200],
        )
        await self._event(ctx, task, AppTaskEventKind.CREATED, folder=task.folder)
        return await self.read(ctx, task.id)

    async def create(
        self, ctx: Principal, artifact: Artifact, data: AppTaskCreate
    ) -> AppTaskRead:
        """Start a task in `artifact`, for its Project folder or as the caller's own.

        The caller has opened `artifact`. A Project destination needs the right to use
        the Project; the folder is checked like any Project path.

        Raises:
            AuthorizationError: Not a member acting as themselves, or may not use the Project.
            NotFoundError: The Project is not the caller's to see.
            BadRequestError: The folder leaves the Project.
        """
        await self._acting_member(ctx)
        project_id: UUID | None = None
        folder: str | None = None
        if data.destination.kind == "project" and data.destination.project_id is not None:
            project = await self.projects.get(
                ctx, data.destination.project_id, perm=Perm.PROJECTS_USE
            )
            project_id = project.id
            folder = project_path(data.destination.folder or "")
        task = await task_repo.create(
            self.db,
            organization_id=ctx.organization_id,
            artifact_id=artifact.id,
            project_id=project_id,
            folder=folder,
            created_by_user_id=ctx.user_id,
            title=" ".join(data.title.split())[:200],
        )
        await self._event(ctx, task, AppTaskEventKind.CREATED, folder=folder)
        return await self.read(ctx, task.id)

    async def list_for_app(
        self,
        ctx: Principal,
        artifact: Artifact,
        *,
        q: str | None = None,
        skip: int = 0,
        limit: int = 50,
    ) -> AppTaskList:
        """The App's tasks the caller may read: their personal ones and their Projects'.

        Most recently active first, a page at a time, narrowed to titles containing `q`.
        """
        candidates = await task_repo.project_ids_of_app(self.db, artifact.id)
        allowed = await self._viewable_projects(ctx, candidates)
        return await self._list(
            ctx, project_ids=allowed, artifact_id=artifact.id, q=q, skip=skip, limit=limit
        )

    async def list_for_project(
        self,
        ctx: Principal,
        project_id: UUID,
        *,
        statuses: Sequence[str] = (),
        workflow_id: UUID | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        skip: int = 0,
        limit: int = 50,
    ) -> AppTaskList:
        """A Project's tasks - its Workflow runs, grouped - for whoever may view the Project.

        Raises:
            NotFoundError: The Project is not the caller's to see.
        """
        project = await self.projects.get(ctx, project_id)
        return await self._list(
            ctx,
            project_ids=[project.id],
            project_id=project.id,
            statuses=statuses,
            workflow_id=workflow_id,
            since=since,
            until=until,
            skip=skip,
            limit=limit,
        )

    async def _viewable_projects(self, ctx: Principal, project_ids: Sequence[UUID]) -> list[UUID]:
        allowed: list[UUID] = []
        for project_id in project_ids:
            try:
                await self.projects.get(ctx, project_id)
            except NotFoundError:
                continue
            allowed.append(project_id)
        return allowed

    async def _list(
        self, ctx: Principal, *, project_ids: Sequence[UUID], **filters: Any
    ) -> AppTaskList:
        if ctx.user_id is None:
            return AppTaskList(items=[], total=0)
        rows, total = await task_repo.list_visible(
            self.db,
            organization_id=ctx.organization_id,
            user_id=ctx.user_id,
            project_ids=project_ids,
            include_personal=PrincipalService.key_allows(ctx, Perm.ARTIFACTS_VIEW),
            **filters,
        )
        counts = await task_repo.counts(self.db, [row.id for row in rows])
        names = await self._names([row.created_by_user_id for row in rows])
        titles = await self._app_titles(ctx, [row.artifact_id for row in rows])
        agent_statuses = await task_repo.agent_statuses(self.db, [row.id for row in rows])
        items = []
        for row in rows:
            runs = await task_repo.runs(self.db, row.id, organization_id=ctx.organization_id)
            row = await self._synced(row, runs, agent_status=agent_statuses.get(row.id))
            items.append(await self._summary(row, titles, names, counts.get(row.id, (0, 0)), runs))
        return AppTaskList(items=items, total=total)

    async def read(self, ctx: Principal, task_id: UUID) -> AppTaskRead:
        """A task in full, for whoever may read it.

        Raises:
            NotFoundError: No such task, or not the caller's to read.
        """
        task, project = await self._task(ctx, task_id, act=False)
        runs = await task_repo.runs(self.db, task.id, organization_id=ctx.organization_id)
        events = await task_repo.events(self.db, task.id)
        task = await self._synced(task, runs, agent_status=await self._agent_status(task))
        files = await task_repo.files(self.db, task.id)
        names = await self._names(
            [task.created_by_user_id]
            + [event.actor_user_id for event in events]
            + [run.execution_principal_user_id for run in runs]
        )
        titles = await self._app_titles(ctx, [task.artifact_id])
        counts = (
            sum(1 for event in events if event.kind == AppTaskEventKind.SUBMITTED.value),
            sum(1 for row in files if row.role == AppTaskFileRole.DELIVERABLE.value),
        )
        summary = await self._summary(task, titles, names, counts, runs)
        revisions = {
            event.workflow_run_id: event.revision
            for event in events
            if event.kind == AppTaskEventKind.SUBMITTED.value and event.workflow_run_id is not None
        }
        workflow_names = await task_repo.workflow_names(
            self.db, [run.workflow_id for run in runs], organization_id=ctx.organization_id
        )
        # Events are oldest first, so the last delivery event of a run is how it stands.
        last_delivery = {
            event.workflow_run_id: event
            for event in events
            if event.kind
            in {AppTaskEventKind.DELIVERED.value, AppTaskEventKind.DELIVERY_FAILED.value}
        }
        deliveries = {run.id: _delivery_of(last_delivery.get(run.id)) for run in runs}
        return AppTaskRead(
            **summary.model_dump(),
            state=task.state,
            state_version=task.state_version,
            scratch_expired_at=task.scratch_expired_at,
            can_continue=await self._may(ctx, task, project, Perm.PROJECTS_USE),
            can_delete=await self._may_delete(ctx, task, project),
            inputs=[
                self._file_read(task, row)
                for row in files
                if row.role == AppTaskFileRole.INPUT.value
            ],
            deliverables=[
                self._file_read(task, row)
                for row in files
                if row.role == AppTaskFileRole.DELIVERABLE.value
            ],
            runs=[
                AppTaskRunRead(
                    id=run.id,
                    workflow_id=run.workflow_id,
                    workflow_name=workflow_names.get(run.workflow_id),
                    status=run.status,
                    revision=revisions.get(run.id),
                    started_by_user_id=run.execution_principal_user_id,
                    started_by_name=names.get(run.execution_principal_user_id),
                    retry_of_run_id=run.retry_of_run_id,
                    created_at=run.created_at,
                    ended_at=run.ended_at,
                    error_message=artifact_actions.short_error((run.error or {}).get("message")),
                    delivery=deliveries[run.id][0],
                    delivery_error=deliveries[run.id][1],
                )
                for run in runs
            ],
            events=[
                AppTaskEventRead(
                    id=event.id,
                    kind=event.kind,
                    revision=event.revision,
                    actor_user_id=event.actor_user_id,
                    actor_name=names.get(event.actor_user_id),
                    workflow_run_id=event.workflow_run_id,
                    details=event.details,
                    created_at=event.created_at,
                )
                for event in events
            ],
        )

    async def _agent_status(self, task: AppTask) -> str | None:
        return (await task_repo.agent_statuses(self.db, [task.id])).get(task.id)

    async def _synced(
        self,
        task: AppTask,
        runs: Sequence[WorkflowRun],
        *,
        agent_status: str | None,
    ) -> AppTask:
        """The task with the status its latest run now has; kept once that run expires.

        When its latest submission was an agent's (#3898), `agent_status` is the status
        that run has now, however it was answered or resumed since.
        """
        if agent_status is not None:
            status = agent_status
        elif runs:
            status = task_status_of(runs[-1].status).value
        else:
            return task
        if status != task.status:
            task.status = status
            await self.db.flush()
        return task

    async def _summary(
        self,
        task: AppTask,
        titles: dict[UUID, str],
        names: dict[UUID | None, str],
        counts: tuple[int, int],
        runs: Sequence[WorkflowRun],
    ) -> AppTaskSummary:
        workflow_ids = list(dict.fromkeys(run.workflow_id for run in runs))
        workflow_names = await task_repo.workflow_names(
            self.db, workflow_ids, organization_id=task.organization_id
        )
        return AppTaskSummary(
            id=task.id,
            artifact_id=task.artifact_id,
            app_title=titles.get(task.artifact_id, ""),
            automatic=task.filing is not None,
            pending_group=AppTaskFiling.model_validate(task.filing).group_by
            if task.filing and not task.filing["reserved"]
            else None,
            project_id=task.project_id,
            folder=task.folder,
            title=task.title,
            status=task.status,
            revision=task.revision,
            created_by_user_id=task.created_by_user_id,
            created_by_name=names.get(task.created_by_user_id),
            workflow_ids=workflow_ids,
            workflow_names=[workflow_names[w] for w in workflow_ids if w in workflow_names],
            conversation_id=task.conversation_id,
            run_count=counts[0],
            deliverable_count=counts[1],
            created_at=task.created_at,
            last_activity_at=task.last_activity_at,
        )

    def _file_read(self, task: AppTask, row: AppTaskFile) -> AppTaskFileRead:
        presented: PresentedFile | None = None
        if row.project_path is not None and task.project_id is not None:
            presented = PresentedFile(
                origin=PresentedFileOrigin(kind="project", project_id=task.project_id),
                path=row.project_path,
                name=posixpath.basename(row.project_path) or row.filename,
                size=row.byte_size,
            )
        elif row.storage_path is not None:
            presented = PresentedFile(
                origin=PresentedFileOrigin(kind="task", task_id=task.id),
                path=f"{row.id}/{row.filename}",
                name=row.filename,
                size=row.byte_size,
            )
        return AppTaskFileRead(
            id=row.id,
            role=AppTaskFileRole(row.role).value,
            field=row.field,
            revision=row.revision,
            superseded_in=row.superseded_in,
            filename=row.filename,
            content_type=row.content_type,
            byte_size=row.byte_size,
            workflow_run_id=row.workflow_run_id,
            created_at=row.created_at,
            created_by_user_id=row.created_by_user_id,
            # A Project's result is the Project's file, kept by the Project rather than by
            # the task; the card that opens it says when it has since gone.
            available=row.storage_path is not None
            or (row.role == AppTaskFileRole.DELIVERABLE.value and row.project_path is not None),
            presented=presented,
        )

    async def _names(self, user_ids: Sequence[UUID | None]) -> dict[UUID | None, str]:
        wanted = list({user_id for user_id in user_ids if user_id is not None})
        users = await user_repo.get_by_ids(self.db, wanted) if wanted else []
        return {user.id: user.full_name or user.email for user in users}

    async def _app_titles(self, ctx: Principal, artifact_ids: Sequence[UUID]) -> dict[UUID, str]:
        return await task_repo.app_titles(
            self.db, artifact_ids, organization_id=ctx.organization_id
        )

    async def save_state(
        self,
        ctx: Principal,
        task_id: UUID,
        *,
        state: dict[str, Any],
        version: int,
        confirmed: bool,
    ) -> AppTaskRead:
        """Save the page's answers, replacing what was saved; confirmed ones go in the history.

        Raises:
            ConflictError: Someone saved a newer version since the page read `version`.
            BadRequestError: The answers are over :data:`MAX_STATE_BYTES` as JSON.
        """
        task, _project = await self._task(ctx, task_id, act=True)
        if version != task.state_version:
            raise ConflictError(
                message="Someone saved newer answers for this task; reload it to see them",
                details={"state_version": task.state_version},
            )
        size = len(json.dumps(state, separators=(",", ":"), default=str).encode())
        if size > MAX_STATE_BYTES:
            raise BadRequestError(
                message=f"A task's saved answers may be up to {MAX_STATE_BYTES // 1024} KiB",
                details={"size": size},
            )
        task = await task_repo.touch(
            self.db,
            task,
            now=datetime.now(UTC),
            state=state,
            state_version=task.state_version + 1,
        )
        if confirmed:
            # The keys, never the values: an answer may be anything the person typed.
            await self._event(ctx, task, AppTaskEventKind.ANSWERS_SAVED, keys=sorted(state)[:50])
        return await self.read(ctx, task.id)

    async def delete(self, ctx: Principal, task_id: UUID) -> None:
        """Delete a task with its history and its own files; a Project's files stay.

        Its creator may, and for a Project task whoever may edit the Project.

        Raises:
            NotFoundError: No such task, or not the caller's to read.
            AuthorizationError: The caller may read it but not delete it.
        """
        task, project = await self._task(ctx, task_id, act=False, lock=True)
        await self._acting_member(ctx)
        if not await self._may_delete(ctx, task, project):
            raise AuthorizationError(message="Only its creator or a Project editor may delete it")
        paths = await task_repo.storage_paths(self.db, [task.id])
        await self.db.delete(task)
        await self.db.flush()
        spawn_after_commit(self.db, delete_files_best_effort(paths), name="app-task-files")

    # Inputs -------------------------------------------------------------------

    async def add_upload(
        self, ctx: Principal, task_id: UUID, *, field: str, filename: str | None, data: bytes
    ) -> AppTaskFileRead:
        """Add an uploaded file as an input for `field`.

        A Project task also writes it, under its own name, to `<folder>/inputs` - the
        original kept where the task's work is. The task keeps its own copy, which is
        what runs read.

        Raises:
            BadRequestError: An unsupported, mislabelled or over-large file.
        """
        task, project = await self._task(ctx, task_id, act=True)
        name = input_name(filename)
        content_type = checked_input(name, data)
        original = None
        if project is not None and task.folder is not None and task.filing is None:
            original = await self.projects.add_file_beside(
                ctx,
                project.id,
                folder=posixpath.join(task.folder, INPUTS_FOLDER),
                name=name,
                data=data,
            )
        return await self._add_input(
            ctx,
            task,
            field=field,
            name=name,
            content_type=content_type,
            data=data,
            original=original,
        )

    async def add_project_file(
        self, ctx: Principal, task_id: UUID, *, field: str, project_id: UUID, path: str
    ) -> AppTaskFileRead:
        """Add an existing Project file the caller may read as an input for `field`.

        The task keeps a copy of it as it is now: a later change to the Project file
        is a change to the Project, not to this revision's inputs.

        Raises:
            NotFoundError: The Project or the file is not the caller's to read.
            BadRequestError: An unsupported or over-large file.
        """
        task, project = await self._task(ctx, task_id, act=True)
        data = await self.projects.file_bytes(ctx, project_id, path=path)
        name = input_name(posixpath.basename(path))
        content_type = checked_input(name, data)
        same = project is not None and project.id == project_id and task.filing is None
        return await self._add_input(
            ctx,
            task,
            field=field,
            name=name,
            content_type=content_type,
            data=data,
            original=project_path(path) if same else None,
        )

    async def _add_input(
        self,
        ctx: Principal,
        task: AppTask,
        *,
        field: str,
        name: str,
        content_type: str,
        data: bytes,
        original: str | None,
    ) -> AppTaskFileRead:
        task = await self._revised(ctx, task)
        file_id = uuid4()
        path = _storage_path(task, file_id)
        await get_file_storage().save_at(path, data)
        try:
            row = await task_repo.add_file(
                self.db,
                id=file_id,
                organization_id=task.organization_id,
                task_id=task.id,
                role=AppTaskFileRole.INPUT.value,
                field=field,
                revision=task.revision,
                filename=name,
                content_type=content_type,
                byte_size=len(data),
                storage_path=path,
                project_path=original,
                created_by_user_id=ctx.user_id,
            )
            await self._event(
                ctx, task, AppTaskEventKind.FILE_ADDED, field=field, filename=name, size=len(data)
            )
        except BaseException:
            await delete_files_best_effort([path])
            raise
        await task_repo.touch(self.db, task, now=datetime.now(UTC), scratch_expired_at=None)
        return self._file_read(task, row)

    async def remove_input(self, ctx: Principal, task_id: UUID, file_id: UUID) -> None:
        """Take an input out of the current revision.

        One that a run already used stays, as an input of the revision that run read;
        one no run used yet is deleted. The Project's copy, if any, is the Project's.

        Raises:
            NotFoundError: The task has no such current input.
        """
        task, _project = await self._task(ctx, task_id, act=True)
        row = await task_repo.get_file(self.db, file_id, task_id=task.id)
        if row is None or row.role != AppTaskFileRole.INPUT.value or row.superseded_in is not None:
            raise NotFoundError(message="No such input", details={"file_id": str(file_id)})
        task = await self._revised(ctx, task)
        if row.revision == task.revision:
            gone = [row.storage_path] if row.storage_path is not None else []
            await task_repo.delete_file(self.db, row)
            spawn_after_commit(self.db, delete_files_best_effort(gone), name="app-task-files")
        else:
            row.superseded_in = task.revision
            await self.db.flush()
        await self._event(
            ctx, task, AppTaskEventKind.FILE_REMOVED, field=row.field, filename=row.filename
        )
        await task_repo.touch(self.db, task, now=datetime.now(UTC))

    async def _revised(self, ctx: Principal, task: AppTask) -> AppTask:
        """The task, on a new revision when a run was already started on its current one."""
        if task.revision not in await task_repo.submitted_revisions(self.db, task.id):
            return task
        if task.filing is not None:
            raise ConflictError(
                message="This submission is closed. Start another submission to add files."
            )
        task = await task_repo.touch(
            self.db, task, now=datetime.now(UTC), revision=task.revision + 1
        )
        await self._event(ctx, task, AppTaskEventKind.REVISED)
        return task

    # Runs ---------------------------------------------------------------------

    async def for_agent_action(
        self, ctx: Principal, task_id: UUID, artifact: Artifact
    ) -> AppTask:
        """The task an App's agent action runs for, when the caller may continue it (#3898).

        Raises:
            NotFoundError: No such task in this App, or not the caller's to read.
            AuthorizationError: The caller may read the task but not continue it.
        """
        task, _project = await self._task(ctx, task_id, act=True)
        if task.artifact_id != artifact.id:
            raise NotFoundError(message=NOT_FOUND, details={"task_id": str(task_id)})
        return task

    async def submit(
        self,
        ctx: Principal,
        artifact: Artifact,
        version: ArtifactVersion,
        workflow_id: UUID,
        run_input: dict[str, Any],
        *,
        task_id: UUID,
        idempotency_key: str | None,
    ) -> ArtifactActionRunStarted:
        """Start the page's action for a task, as the caller, with the task's inputs.

        A `file` field names one of the task's current inputs for it by id, a `files`
        field a list of them; each run gets its own copy. The run is the caller's - their
        access, budget and credentials - recorded against the task and its Project.

        Not started twice: the same `idempotency_key`, or the same input to the same
        workflow on the same revision while that caller's run is still under way,
        answers the run already started. A run again after one ended is a retry.

        Raises:
            NotFoundError: No such task in this App, or not the caller's to read.
            AuthorizationError: The caller may read the task but not continue it.
            BadRequestError: A file field names something that is not one of the task's
                current inputs for it, or one whose copy was removed.
            ConflictError: The submitted key names a run that is no longer kept.
            As `artifact_actions.start_action` otherwise.
        """
        task, _project = await self._task(ctx, task_id, act=True)
        if task.artifact_id != artifact.id:
            raise NotFoundError(message=NOT_FOUND, details={"task_id": str(task_id)})
        if (
            task.filing is not None
            and AppTaskFiling.model_validate(task.filing).workflow_id != workflow_id
        ):
            raise BadRequestError(message="This task is for a different workflow")
        if idempotency_key is not None:
            earlier = await task_repo.submission(self.db, task.id, idempotency_key)
            if earlier is not None:
                return await self._started(ctx, earlier.workflow_run_id)
        digest = _digest(workflow_id, task.revision, run_input)
        retry = False
        for event in await task_repo.events(self.db, task.id):
            if event.kind != AppTaskEventKind.SUBMITTED.value or event.workflow_run_id is None:
                continue
            same_work = (
                event.details.get("workflow_id") == str(workflow_id)
                and event.revision == task.revision
                and event.actor_user_id == ctx.user_id
            )
            run = await workflow_run_repo.get_run(
                self.db, event.workflow_run_id, organization_id=ctx.organization_id
            )
            if (
                event.details.get("input_digest") == digest
                and run is not None
                and run.execution_principal_user_id == ctx.user_id
                and (task.filing is not None or not WorkflowRunStatus(run.status).is_terminal)
            ):
                if idempotency_key is not None:
                    await self._event(
                        ctx,
                        task,
                        AppTaskEventKind.SUBMISSION_RECEIPT,
                        run_id=run.id,
                        key=idempotency_key,
                    )
                return ArtifactActionRunStarted(run_id=run.id, status=run.status)
            retry = retry or same_work
        if task.filing is not None and task.revision in await task_repo.submitted_revisions(
            self.db, task.id
        ):
            raise ConflictError(
                message="This submission has already run. Start a new submission for another run."
            )
        payload, staged = await self._staged(ctx, task, workflow_id, run_input)
        started = await artifact_actions.start_action(
            self.db,
            ctx,
            artifact,
            version,
            workflow_id,
            payload,
            project_id=task.project_id,
            app_task_id=task.id,
            staged_files=staged,
        )
        await self._event(
            ctx,
            task,
            AppTaskEventKind.SUBMITTED,
            run_id=started.run_id,
            key=idempotency_key,
            workflow_id=str(workflow_id),
            input_digest=digest,
            retry=retry,
            files=[item.filename for item in staged],
        )
        await task_repo.touch(
            self.db, task, now=datetime.now(UTC), status=task_status_of(started.status).value
        )
        return started

    async def _started(self, ctx: Principal, run_id: UUID | None) -> ArtifactActionRunStarted:
        run = (
            await workflow_run_repo.get_run(self.db, run_id, organization_id=ctx.organization_id)
            if run_id is not None
            else None
        )
        if run is None or run.execution_principal_user_id != ctx.user_id:
            raise ConflictError(
                message="The workflow run for this submission is no longer available"
            )
        return ArtifactActionRunStarted(run_id=run.id, status=run.status)

    async def _staged(
        self, ctx: Principal, task: AppTask, workflow_id: UUID, run_input: dict[str, Any]
    ) -> tuple[dict[str, Any], list[StagedFile]]:
        """`run_input` with each file field's task inputs replaced by run file references."""
        fields = await artifact_actions.action_fields(self.db, ctx, workflow_id)
        inputs = {str(row.id): row for row in await task_repo.active_inputs(self.db, task.id)}
        payload = dict(run_input)
        staged: list[StagedFile] = []
        for field in fields:
            if field.type not in FILE_FIELD_TYPES or payload.get(field.name) is None:
                continue
            value = payload[field.name]
            ids = [value] if field.type == "file" else value
            if not isinstance(ids, list) or not all(isinstance(item, str) for item in ids):
                raise _invalid(field.name, "A file field names the task's input files by id")
            refs = []
            for file_id in ids:
                row = inputs.get(file_id)
                if row is None or row.field != field.name:
                    raise _invalid(field.name, "This file is not one of the task's inputs for it")
                if row.storage_path is None:
                    raise _invalid(field.name, NO_LONGER_KEPT)
                item = StagedFile(
                    file_id=uuid4(),
                    source_path=row.storage_path,
                    content_type=row.content_type,
                    byte_size=row.byte_size,
                    filename=row.filename,
                )
                staged.append(item)
                refs.append(item.ref())
            payload[field.name] = refs[0] if field.type == "file" else refs
        return payload, staged

    async def collect(
        self, organization_id: UUID, run_id: UUID, *, pause_after_reservation: bool = False
    ) -> int | None:
        """Deliver an ended run's output files to its task, as the run's own principal.

        A Project task's go into `<folder>/results` under their own names, never over
        an existing file; a personal task keeps its own copy. Called once per run, by the
        job its ending queues; a run already delivered for, or one that did not succeed,
        only updates the task's status. Return the number of delivered files, or
        None when the worker must commit its reservation before writing files.
        """
        run = await workflow_run_repo.get_run(self.db, run_id, organization_id=organization_id)
        # A task deleted meanwhile has let go of its runs (`app_task_id` is set null).
        if (
            run is None
            or run.app_task_id is None
            or (
                task := await task_repo.get(
                    self.db, run.app_task_id, organization_id=organization_id, for_update=True
                )
            )
            is None
        ):
            return 0
        runs = await task_repo.runs(self.db, task.id, organization_id=organization_id)
        await self._synced(task, runs, agent_status=await self._agent_status(task))
        if run.status != WorkflowRunStatus.SUCCEEDED.value or any(
            event.workflow_run_id == run.id
            and event.kind
            in {AppTaskEventKind.DELIVERED.value, AppTaskEventKind.DELIVERY_FAILED.value}
            for event in await task_repo.events(self.db, task.id)
        ):
            return 0
        refs = list({ref.file_id: ref for ref in file_refs(run.output)}.values())
        if not refs and task.filing is None:
            # Recorded all the same: the page stops waiting for files once it reads this.
            await self._event(
                None,
                task,
                AppTaskEventKind.DELIVERED,
                run_id=run.id,
                actor_user_id=run.execution_principal_user_id,
                count=0,
            )
            return 0
        member = (
            await PrincipalService(self.db).for_member(
                organization_id=organization_id, user_id=run.execution_principal_user_id
            )
            if run.execution_principal_user_id is not None
            else None
        )
        principal = member
        if principal is None:
            await self._event(
                None,
                task,
                AppTaskEventKind.DELIVERY_FAILED,
                run_id=run.id,
                reason="The person who started this run is no longer a member",
            )
            return 0
        if pause_after_reservation and task.filing and not task.filing["reserved"]:
            try:
                await self._reserve_folder(principal, task, run)
            except (NotFoundError, AuthorizationError, BadRequestError) as exc:
                await self._event(
                    None,
                    task,
                    AppTaskEventKind.DELIVERY_FAILED,
                    run_id=run.id,
                    actor_user_id=principal.user_id,
                    reason=exc.message[:300],
                    delivered=0,
                )
                return 0
            return None
        return await self._deliver_run(principal, task, run, refs)

    async def redeliver(
        self, ctx: Principal, task_id: UUID, run_id: UUID, *, group_name: str | None = None
    ) -> AppTaskRead:
        """Save a run's results again, as the caller, after their delivery failed.

        For whoever may continue the task: the run need not run again, and the person
        who started it may since have lost access or left. A file already saved before
        the failure is found rather than copied again. The run's own files must still
        be kept - the workflow's run retention may have removed them.

        Raises:
            NotFoundError: No such task or run of it, or not the caller's to read.
            AuthorizationError: The caller may read the task but not continue it.
            ConflictError: The run's results were delivered, or are not ready.
            BadRequestError: The run's files are no longer kept.
        """
        pending = await task_repo.get(self.db, task_id, organization_id=ctx.organization_id)
        if pending and pending.filing and not pending.filing["reserved"]:
            # An external workspace write survives a request rollback. Keep its folder
            # in an independent transaction before writing, as the worker does.
            async with get_worker_db_context() as db:
                reservation = AppTaskService(db)
                task, run, _ = await reservation._retry_sources(ctx, task_id, run_id, group_name)
                await reservation._reserve_folder(ctx, task, run, group_name)
            self.db.expire(pending)
            group_name = None
        task, run, refs = await self._retry_sources(ctx, task_id, run_id, group_name)
        await self._deliver_run(ctx, task, run, refs)
        return await self.read(ctx, task.id)

    async def _retry_sources(
        self, ctx: Principal, task_id: UUID, run_id: UUID, group_name: str | None
    ) -> tuple[AppTask, WorkflowRun, list[FileRef]]:
        """Lock and recheck the caller, delivery status and retained results in this transaction."""
        task, _project = await self._task(ctx, task_id, act=True)
        run = await workflow_run_repo.get_run(self.db, run_id, organization_id=ctx.organization_id)
        if run is None or run.app_task_id != task.id:
            raise NotFoundError(message="No such run of this task", details={"run_id": str(run_id)})
        last = await task_repo.delivery_of(self.db, run.id)
        if (
            run.status != WorkflowRunStatus.SUCCEEDED.value
            or last is None
            or last.kind != AppTaskEventKind.DELIVERY_FAILED.value
        ):
            raise ConflictError(
                message="Only a run whose results could not be saved is saved again",
                details={"run_id": str(run.id)},
            )
        refs = list({ref.file_id: ref for ref in file_refs(run.output)}.values())
        kept = {row.id for row in await task_repo.deliverables_of_run(self.db, run.id)}
        for ref in refs:
            if _deliverable_id(task, run, ref) in kept:
                continue
            if await self._delivery_source(run, ref) is None:
                raise BadRequestError(message=RESULT_FILES_EXPIRED, details={"run_id": str(run.id)})
        if group_name is not None and (
            not task.filing
            or task.filing["reserved"]
            or not task.filing["group_by"]
            or not valid_folder_name(group_name)
        ):
            raise BadRequestError(
                message="Only an unresolved grouping field can be corrected with a safe folder name"
            )
        return task, run, refs

    async def _delivery_source(self, run: WorkflowRun, ref: FileRef) -> WorkflowFile | None:
        return await workflow_file_repo.get_for_run(
            self.db,
            ref.file_id,
            organization_id=run.organization_id,
            workflow_run_id=run.id,
        )

    @staticmethod
    def _missing_result(task: AppTask) -> None:
        if task.filing is not None:
            raise BadRequestError(message=RESULT_FILES_EXPIRED)

    async def _reserve_folder(
        self, principal: Principal, task: AppTask, run: WorkflowRun, group_name: str | None = None
    ) -> AppTaskFiling:
        rule = AppTaskFiling.model_validate(task.filing)
        if task.project_id != rule.project_id or task.folder is None:
            raise BadRequestError(message="The submission has no matching Project")
        await self.projects.get(principal, rule.project_id, perm=Perm.PROJECTS_USE)
        if not rule.reserved:
            await project_repo.get(
                self.db, rule.project_id, organization_id=task.organization_id, for_update=True
            )
            _, _, listing = await self.projects.files(principal, rule.project_id)
            if listing.truncated or listing.unreadable_reason:
                raise BadRequestError(
                    message="Could not read the complete Project file list. Retry delivery later."
                )
            occupied = await task_repo.reserved_folders(
                self.db, project_id=rule.project_id, organization_id=task.organization_id
            )
            for entry in listing.entries:
                name = str(entry.get("path", "")).strip("/")
                while name:
                    occupied.add(name)
                    name = posixpath.dirname(name)
            output = {rule.group_by: group_name} if group_name is not None else run.output
            reserved = filing_folder(rule, output, occupied, datetime.now(UTC))
            task.folder = reserved
            task.title = reserved[-200:]
            task.filing = rule.model_copy(update={"reserved": True}).model_dump(mode="json")
            await self.db.flush()
        return rule

    async def _file_originals(
        self, principal: Principal, task: AppTask, run: WorkflowRun
    ) -> None:
        rule = await self._reserve_folder(principal, task, run)
        assert task.folder is not None
        parent = (
            task.folder if rule.layout == "flat" else posixpath.join(task.folder, INPUTS_FOLDER)
        )
        for source in await task_repo.active_inputs(self.db, task.id):
            if source.project_path is not None:
                continue
            if source.storage_path is None:
                raise BadRequestError(message=NO_LONGER_KEPT)
            source.project_path = await self.projects.add_file_beside(
                principal,
                rule.project_id,
                folder=parent,
                name=source.filename,
                data=await get_file_storage().load(source.storage_path),
                reuse_identical=True,
            )

    async def _deliver_run(
        self,
        principal: Principal,
        task: AppTask,
        run: WorkflowRun,
        refs: Sequence[FileRef],
    ) -> int:
        """Deliver `refs` as `principal` and record how it ended; answers how many were."""
        delivered = 0
        kept = {row.id for row in await task_repo.deliverables_of_run(self.db, run.id)}
        storage = get_file_storage()
        try:
            if task.filing is not None:
                await self._file_originals(principal, task, run)
            for index, ref in enumerate(refs, start=1):
                file_id = _deliverable_id(task, run, ref)
                if file_id in kept:
                    continue
                source = await self._delivery_source(run, ref)
                if source is None:
                    self._missing_result(task)
                    continue
                data = await storage.load(source.storage_path)
                name = input_name(source.filename or f"result-{index}")
                await self._deliver(principal, task, run, file_id, name, source.content_type, data)
                delivered += 1
        except (NotFoundError, AuthorizationError, BadRequestError, FileNotFoundError) as exc:
            message = getattr(exc, "message", None) or "A delivered file could not be saved"
            await self._event(
                None,
                task,
                AppTaskEventKind.DELIVERY_FAILED,
                run_id=run.id,
                actor_user_id=principal.user_id,
                reason=str(message)[:300],
                delivered=len(kept) + delivered,
            )
            return delivered
        await self._event(
            None,
            task,
            AppTaskEventKind.DELIVERED,
            run_id=run.id,
            actor_user_id=principal.user_id,
            count=len(kept) + delivered,
        )
        await task_repo.touch(self.db, task, now=datetime.now(UTC))
        return delivered

    async def settle_lost_delivery(self, organization_id: UUID, run_id: UUID) -> bool:
        """Record that delivering `run_id`'s files stopped for good, if nothing else has.

        For a collect job the queue has given up on - its attempts failed, timed out or
        were killed - so the task's history and the page waiting on the run stop expecting
        files. A run whose delivery already ended, or that no task holds, is left alone.
        Answers whether it recorded anything.
        """
        run = await workflow_run_repo.get_run(self.db, run_id, organization_id=organization_id)
        if run is None or run.app_task_id is None:
            return False
        task = await task_repo.get(
            self.db, run.app_task_id, organization_id=organization_id, for_update=True
        )
        if task is None or await task_repo.delivery_of(self.db, run.id) is not None:
            return False
        await self._event(
            None,
            task,
            AppTaskEventKind.DELIVERY_FAILED,
            run_id=run.id,
            actor_user_id=run.execution_principal_user_id,
            reason="The results could not be delivered; start the run again to retry",
        )
        return True

    async def _deliver(
        self,
        principal: Principal,
        task: AppTask,
        run: WorkflowRun,
        file_id: UUID,
        name: str,
        content_type: str,
        data: bytes,
    ) -> None:
        project_file: str | None = None
        stored: str | None = None
        if task.project_id is not None and task.folder is not None:
            project_file = await self.projects.add_file_beside(
                principal,
                task.project_id,
                folder=task.folder
                if task.filing and task.filing["layout"] == "flat"
                else posixpath.join(task.folder, RESULTS_FOLDER),
                name=name,
                data=data,
                reuse_identical=True,
            )
        else:
            stored = _storage_path(task, file_id)
            await get_file_storage().save_at(stored, data)
        await task_repo.add_file(
            self.db,
            id=file_id,
            organization_id=task.organization_id,
            task_id=task.id,
            role=AppTaskFileRole.DELIVERABLE.value,
            field=None,
            revision=task.revision,
            filename=posixpath.basename(project_file) if project_file else name,
            content_type=content_type,
            byte_size=len(data),
            storage_path=stored,
            project_path=project_file,
            workflow_run_id=run.id,
            origin_run_id=run.id,
            created_by_user_id=principal.user_id,
        )

    # Personal files -----------------------------------------------------------

    async def file_bytes(self, ctx: Principal, task_id: UUID, *, path: str) -> bytes:
        """A file the task keeps itself, named `<file id>/<name>`, for whoever may read it.

        Raises:
            NotFoundError: No such file kept by the task, or the task is not the caller's.
        """
        task, _project = await self._task(ctx, task_id, act=False)
        row = await self._kept(task, path)
        if row.storage_path is None:
            raise NotFoundError(message="No such file", details={"path": path})
        try:
            return await get_file_storage().load(row.storage_path)
        except FileNotFoundError as exc:
            raise NotFoundError(message="No such file", details={"path": path}) from exc

    async def listing(self, ctx: Principal, task_id: UUID) -> list[AppTaskFileRead]:
        """The files the task keeps itself, as a file browser lists them."""
        task, _project = await self._task(ctx, task_id, act=False)
        return [
            self._file_read(task, row)
            for row in await task_repo.files(self.db, task.id)
            if row.storage_path is not None
        ]

    async def _kept(self, task: AppTask, path: str) -> AppTaskFile:
        """The kept file `path` names: `<file id>/<its name>`, or `<file id>/<other name>`
        for the file of that name beside it - how a delivered page's relative
        stylesheet resolves, as it would in a Project folder."""
        head, _, rest = path.strip("/").partition("/")
        missing = NotFoundError(message="No such file", details={"path": path})
        try:
            file_id = UUID(head)
        except ValueError as exc:
            raise missing from exc
        row = await task_repo.get_file(self.db, file_id, task_id=task.id)
        if row is None:
            raise missing
        if rest in ("", row.filename):
            return row
        beside = await task_repo.sibling(self.db, row, name=rest)
        if beside is None:
            raise missing
        return beside

    async def delete_deliverable(self, ctx: Principal, task_id: UUID, file_id: UUID) -> None:
        """Delete a file a personal task keeps; its entry stays, saying it was delivered.

        A Project task's deliverables are Project files, deleted from Files.

        Raises:
            NotFoundError: No such deliverable kept by the task.
        """
        task, _project = await self._task(ctx, task_id, act=True)
        row = await task_repo.get_file(self.db, file_id, task_id=task.id)
        if row is None or row.role != AppTaskFileRole.DELIVERABLE.value or row.storage_path is None:
            raise NotFoundError(message="No such file", details={"file_id": str(file_id)})
        path = row.storage_path
        row.storage_path = None
        await self.db.flush()
        await self._event(ctx, task, AppTaskEventKind.FILE_REMOVED, filename=row.filename)
        spawn_after_commit(self.db, delete_files_best_effort([path]), name="app-task-files")

    # Cleanup ------------------------------------------------------------------

    async def expire_scratch(self, *, now: datetime, limit: int = 200) -> list[str]:
        """Remove the input copies of tasks idle for `APP_TASK_SCRATCH_DAYS`; none at 0.

        Answers the storage paths to delete once this commits. The task, its answers,
        history and deliverables stay; its inputs read as no longer kept.
        """
        if not settings.APP_TASK_SCRATCH_DAYS:
            return []
        before = now - timedelta(days=settings.APP_TASK_SCRATCH_DAYS)
        paths: list[str] = []
        for task in await task_repo.idle_with_scratch(self.db, before=before, limit=limit):
            inputs = [
                row
                for row in await task_repo.files(self.db, task.id)
                if row.role == AppTaskFileRole.INPUT.value and row.storage_path is not None
            ]
            paths.extend(row.storage_path for row in inputs if row.storage_path is not None)
            await task_repo.forget_storage(self.db, [row.id for row in inputs])
            task.scratch_expired_at = now
            await self.db.flush()
            if inputs:
                await self._event(None, task, AppTaskEventKind.SCRATCH_EXPIRED, count=len(inputs))
        return paths
