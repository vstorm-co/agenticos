"""App tasks as the API reads and writes them (#3712)."""

from datetime import datetime
from typing import Any, Literal, Self
from uuid import UUID

from pydantic import Field, model_validator

from app.schemas.base import BaseSchema
from app.schemas.presented_file import PresentedFile

MAX_STATE_BYTES = 64 * 1024
"""The most a page may save as a task's answers, as JSON."""


class ProjectFiling(BaseSchema):
    """Where the authenticated console files one confirmed workflow submission."""

    project_id: UUID
    root: str = Field(min_length=1, max_length=280)
    group_by: str | None = Field(default=None, pattern=r"^[a-zA-Z_][a-zA-Z0-9_]{0,63}$")
    collision: Literal["timestamp", "fail"] = "timestamp"
    layout: Literal["flat", "separate"] = "flat"

    @model_validator(mode="after")
    def safe_root(self) -> Self:
        if any(not valid_folder_name(part) for part in self.root.split("/")):
            raise ValueError("Choose a relative Project folder without hidden or empty components")
        return self


def valid_folder_name(value: str) -> bool:
    return (
        0 < len(value) <= 144
        and len(value.encode("utf-8")) <= 255
        and value == value.strip()
        and not value.startswith(".")
        and not value.endswith(".")
        and all(char.isprintable() and char not in '/\\:*?"<>|' for char in value)
    )


class ProjectFilingUpdate(BaseSchema):
    workflow_id: UUID
    destination: ProjectFiling | None


class AutomaticAppTaskCreate(BaseSchema):
    workflow_id: UUID
    request_id: UUID
    destination: ProjectFiling


class AppTaskFiling(ProjectFiling):
    workflow_id: UUID
    reserved: bool = False


class AppTaskRedelivery(BaseSchema):
    """Correct a missing or invalid output name before the first folder reservation."""

    group_name: str = Field(min_length=1, max_length=144)


class AppTaskDestination(BaseSchema):
    """Where a task's files go: a folder of a Project, or the person's own task.

    A personal task is chosen, never assumed: a request that names no Project must
    say `personal`.
    """

    kind: Literal["project", "personal"]
    project_id: UUID | None = None
    folder: str | None = Field(
        default=None,
        max_length=500,
        description="The Project folder for originals and deliverables, such as `quotes/acme`",
    )

    @model_validator(mode="after")
    def _names_its_place(self) -> Self:
        if self.kind == "project" and (self.project_id is None or not (self.folder or "").strip()):
            raise ValueError("A Project task names its Project and a folder in it")
        if self.kind == "personal" and (self.project_id is not None or self.folder is not None):
            raise ValueError("A personal task names no Project and no folder")
        return self


class AppTaskCreate(BaseSchema):
    title: str = Field(min_length=1, max_length=200)
    destination: AppTaskDestination


class AppTaskStateSave(BaseSchema):
    """What the page saves: its answers and form, replacing what was saved before."""

    state: dict[str, Any]
    version: int = Field(
        ge=0, description="The `state_version` the page last read; a newer one is a conflict"
    )
    confirmed: bool = Field(
        default=False,
        description="The person confirmed these answers: recorded in the task's history",
    )


class AppTaskProjectFile(BaseSchema):
    """An existing Project file chosen as an input."""

    field: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    project_id: UUID
    path: str = Field(min_length=1, max_length=1024)


class AppTaskFileRead(BaseSchema):
    """An input of a task or a file it delivered - never its bytes, never a storage key."""

    id: UUID
    role: Literal["input", "deliverable"]
    field: str | None
    revision: int
    superseded_in: int | None
    filename: str
    content_type: str
    byte_size: int
    workflow_run_id: UUID | None
    created_at: datetime
    created_by_user_id: UUID | None
    available: bool = Field(
        description="False once an idle task's private copy was cleaned up, or a "
        "deliverable was deleted"
    )
    presented: PresentedFile | None = Field(
        description="Where to open and download it: a Project file, or the task's own"
    )


class AppTaskEventRead(BaseSchema):
    id: UUID
    kind: str
    revision: int
    actor_user_id: UUID | None
    actor_name: str | None
    workflow_run_id: UUID | None
    details: dict[str, Any]
    created_at: datetime


class AppTaskRunRead(BaseSchema):
    """One run of the task, while its history is kept."""

    id: UUID
    workflow_id: UUID
    workflow_name: str | None
    status: str
    revision: int | None
    started_by_user_id: UUID | None
    started_by_name: str | None
    retry_of_run_id: UUID | None
    created_at: datetime
    ended_at: datetime | None
    error_message: str | None
    delivery: Literal["delivered", "failed"] | None = Field(
        description="How saving the run's results ended; null until it has, or for no task run"
    )
    delivery_error: str | None = Field(description="Why saving the results failed, if it did")


class AppTaskSummary(BaseSchema):
    """A task as a list shows it."""

    id: UUID
    artifact_id: UUID
    app_title: str
    automatic: bool = False
    pending_group: str | None = None
    project_id: UUID | None
    folder: str | None
    title: str
    status: str
    revision: int
    created_by_user_id: UUID | None
    created_by_name: str | None
    workflow_ids: list[UUID]
    workflow_names: list[str]
    conversation_id: UUID | None = Field(
        default=None,
        description="The conversation the App's agent actions continue for this task, once one ran",
    )
    run_count: int
    deliverable_count: int
    created_at: datetime
    last_activity_at: datetime


class AppTaskRead(AppTaskSummary):
    """A task in full: its answers, files, runs and history."""

    state: dict[str, Any]
    state_version: int
    scratch_expired_at: datetime | None
    can_continue: bool = Field(
        description="The reader may save answers, add inputs and submit runs as themselves"
    )
    can_delete: bool
    inputs: list[AppTaskFileRead]
    deliverables: list[AppTaskFileRead]
    runs: list[AppTaskRunRead]
    events: list[AppTaskEventRead]


class AppTaskList(BaseSchema):
    items: list[AppTaskSummary]
    total: int


class AppTaskDeliverable(BaseSchema):
    """A delivered file as the page may name it: never where it is kept."""

    id: UUID
    name: str
    content_type: str
    size: int
