"""An App task: one person's piece of work done through an App, kept across runs (#3712).

A page's action starts a workflow run, and a run is a technical operation: it may be
one of several (an analysis, a clarification, the processing, a retry) that together
are what the person asked for. The task is that whole: its inputs, the answers saved
on the page, the runs started for it and the files it delivered.

Where it lives is chosen when it is created and never inferred: a Project and a
folder in it, where the originals and the deliverables are written as ordinary
Project files, or the person's own, where they are kept by the task itself. A
Project's tasks are its members' to read; a personal task is its creator's alone.
"""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin
from app.db.models.agent_run import RunStatus
from app.db.models.workflow_run import WorkflowRunStatus


class AppTaskStatus(StrEnum):
    """Where a task stands, as its latest run says; `draft` before any run."""

    DRAFT = "draft"
    WAITING_FOR_ANSWERS = "waiting_for_answers"
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


# A task's status as its latest run's says; a status not named here is one still running.
TASK_STATUS_OF_RUN: dict[str, AppTaskStatus] = {
    WorkflowRunStatus.QUEUED.value: AppTaskStatus.QUEUED,
    WorkflowRunStatus.RUNNING.value: AppTaskStatus.RUNNING,
    WorkflowRunStatus.WAITING_RETRY.value: AppTaskStatus.RUNNING,
    WorkflowRunStatus.WAITING_APPROVAL.value: AppTaskStatus.WAITING_FOR_ANSWERS,
    WorkflowRunStatus.WAITING_FOR_USER.value: AppTaskStatus.WAITING_FOR_ANSWERS,
    WorkflowRunStatus.NEEDS_ATTENTION.value: AppTaskStatus.WAITING_FOR_ANSWERS,
    WorkflowRunStatus.SUCCEEDED.value: AppTaskStatus.COMPLETED,
    WorkflowRunStatus.FAILED.value: AppTaskStatus.FAILED,
    WorkflowRunStatus.BUDGET_EXCEEDED.value: AppTaskStatus.FAILED,
    WorkflowRunStatus.CANCELLED.value: AppTaskStatus.CANCELLED,
}

TASK_STATUS_OF_AGENT_RUN: dict[str, AppTaskStatus] = {
    RunStatus.RUNNING.value: AppTaskStatus.RUNNING,
    RunStatus.AWAITING_ANSWER.value: AppTaskStatus.WAITING_FOR_ANSWERS,
    RunStatus.AWAITING_APPROVAL.value: AppTaskStatus.WAITING_FOR_ANSWERS,
    RunStatus.COMPLETED.value: AppTaskStatus.COMPLETED,
    RunStatus.CANCELLED.value: AppTaskStatus.CANCELLED,
}
"""A task's status as its agent run's says (#3898); any other ended run failed the task."""


class AppTaskFileRole(StrEnum):
    INPUT = "input"
    DELIVERABLE = "deliverable"


class AppTaskEventKind(StrEnum):
    """Task history entries and internal submission receipts."""

    CREATED = "created"
    ANSWERS_SAVED = "answers_saved"
    FILE_ADDED = "file_added"
    FILE_REMOVED = "file_removed"
    REVISED = "revised"
    SUBMITTED = "submitted"
    SUBMISSION_RECEIPT = "submission_receipt"
    DELIVERED = "delivered"
    DELIVERY_FAILED = "delivery_failed"
    SCRATCH_EXPIRED = "scratch_expired"


class AppTask(Base, TimestampMixin):
    """One task: where its files go, its saved answers and its current revision."""

    __tablename__ = "app_tasks"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    artifact_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("artifacts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Null is a personal task: chosen explicitly, never because no Project was given.
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    filing: Mapped[dict[str, str | bool | None] | None] = mapped_column(JSONB, nullable=True)
    """The rule confirmed at task creation, and whether folder is reserved for this submission."""
    folder: Mapped[str | None] = mapped_column(String(500), nullable=True)
    """The Project folder originals and deliverables are written to."""
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("conversations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    """The conversation the App's agent actions continue for this task (#3898): one per
    task, opened by its first agent run; null until then, or once the conversation is gone."""
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=AppTaskStatus.DRAFT.value
    )
    """The status its latest run last reported - kept after that run's history expires."""
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    """Bumped when an input changes after a run was started on the current one."""
    state: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    """What the page saved: its answers and form, durable application data."""
    state_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_activity_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    scratch_expired_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    """When the private input copies of an idle task were cleaned up."""

    __table_args__ = (
        CheckConstraint(
            "status IN ('draft', 'waiting_for_answers', 'queued', 'running', "
            "'completed', 'failed', 'cancelled')",
            name="ck_app_task_status",
        ),
        CheckConstraint(
            "(project_id IS NULL) = (folder IS NULL)", name="ck_app_task_project_folder"
        ),
        CheckConstraint("revision >= 1", name="ck_app_task_revision"),
    )


class AppTaskFile(Base, TimestampMixin):
    """An input of a task, or a file it delivered.

    An input's bytes are the task's own copy (`storage_path`), taken when it was
    added, so a run always reads exactly what was chosen even if the Project file
    changes later; `project_path` names its original, when it is a Project file. A
    deliverable of a Project task is a Project file and nothing else; one of a
    personal task is the task's own. A copy removed - an idle task's cleanup, a
    deleted deliverable - leaves `storage_path` null and the row as the record.
    """

    __tablename__ = "app_task_files"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    task_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("app_tasks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    field: Mapped[str | None] = mapped_column(String(64), nullable=True)
    """The input field it was given for."""
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    """The first revision it belongs to."""
    superseded_in: Mapped[int | None] = mapped_column(Integer, nullable=True)
    """The revision it was replaced or removed in; it still belongs to the ones before."""
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(255), nullable=False)
    byte_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    storage_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    project_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    workflow_run_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("workflow_runs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    """The run that delivered it; kept as a link while the run's history is."""
    origin_run_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    """Groups deliverables from the same run even after its history is removed."""
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    __table_args__ = (
        CheckConstraint("role IN ('input', 'deliverable')", name="ck_app_task_file_role"),
        CheckConstraint("byte_size >= 0", name="ck_app_task_file_byte_size"),
        CheckConstraint(
            "role = 'deliverable' OR field IS NOT NULL", name="ck_app_task_file_input_field"
        ),
    )


class AppTaskEvent(Base, TimestampMixin):
    """One thing someone did to a task, for its history: never an input value."""

    __tablename__ = "app_task_events"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    task_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("app_tasks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    workflow_run_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("workflow_runs.id", ondelete="SET NULL"),
        nullable=True,
    )
    idempotency_key: Mapped[str | None] = mapped_column(String(100), nullable=True)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)

    __table_args__ = (
        Index(
            "uq_app_task_event_submission",
            "task_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
    )


__all__ = [
    "AppTask",
    "AppTaskEvent",
    "AppTaskEventKind",
    "AppTaskFile",
    "AppTaskFileRole",
    "AppTaskStatus",
]
