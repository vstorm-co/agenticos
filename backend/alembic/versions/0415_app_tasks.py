"""App tasks: one piece of work done through an App, its files and its history (#3712).

`app_tasks` holds where a task's files go (a Project folder, or nowhere but the
task for a personal one), the answers its page saved and its current revision.
`app_task_files` holds its inputs - the task's own copy of each, by revision - and
the files it delivered. `app_task_events` records who did what to it, with a
partial unique index that makes a submission idempotent.

`workflow_runs.project_id` and `workflow_runs.app_task_id` name the Project and the
task a run was submitted for, and `workflow_runs.for_app_task` marks a run done for a
task, read as the task is. Existing runs have none of them: no backfill, since no
earlier run was submitted for a Project or a task.

Downgrade drops both columns and the three tables, with the files they name; the
stored bytes under `app-tasks/` are left for the operator to remove.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0415_app_tasks"
down_revision: str | None = "0414_merge_native_channels"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _timestamps() -> list[sa.Column[object]]:
    return [
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
    ]


def upgrade() -> None:
    op.create_table(
        "app_tasks",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("artifact_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("folder", sa.String(length=500), nullable=True),
        sa.Column("created_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("state", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("state_version", sa.Integer(), nullable=False),
        sa.Column(
            "last_activity_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("scratch_expired_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            "status IN ('draft', 'waiting_for_answers', 'queued', 'running', "
            "'completed', 'failed', 'cancelled')",
            name=op.f("app_tasks_ck_app_task_status_check"),
        ),
        sa.CheckConstraint(
            "(project_id IS NULL) = (folder IS NULL)",
            name=op.f("app_tasks_ck_app_task_project_folder_check"),
        ),
        sa.CheckConstraint("revision >= 1", name=op.f("app_tasks_ck_app_task_revision_check")),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("app_tasks_organization_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["artifact_id"],
            ["artifacts.id"],
            name=op.f("app_tasks_artifact_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("app_tasks_project_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name=op.f("app_tasks_created_by_user_id_fkey"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("app_tasks_pkey")),
    )
    for column in ("organization_id", "artifact_id", "project_id", "created_by_user_id"):
        op.create_index(op.f(f"app_tasks_{column}_idx"), "app_tasks", [column])

    op.create_table(
        "app_task_files",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("task_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("field", sa.String(length=64), nullable=True),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("superseded_in", sa.Integer(), nullable=True),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("content_type", sa.String(length=255), nullable=False),
        sa.Column("byte_size", sa.BigInteger(), nullable=False),
        sa.Column("storage_path", sa.String(length=1024), nullable=True),
        sa.Column("project_path", sa.String(length=1024), nullable=True),
        sa.Column("workflow_run_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("origin_run_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            "role IN ('input', 'deliverable')",
            name=op.f("app_task_files_ck_app_task_file_role_check"),
        ),
        sa.CheckConstraint(
            "byte_size >= 0", name=op.f("app_task_files_ck_app_task_file_byte_size_check")
        ),
        sa.CheckConstraint(
            "role = 'deliverable' OR field IS NOT NULL",
            name=op.f("app_task_files_ck_app_task_file_input_field_check"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("app_task_files_organization_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["task_id"],
            ["app_tasks.id"],
            name=op.f("app_task_files_task_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workflow_run_id"],
            ["workflow_runs.id"],
            name=op.f("app_task_files_workflow_run_id_fkey"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name=op.f("app_task_files_created_by_user_id_fkey"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("app_task_files_pkey")),
    )
    for column in ("organization_id", "task_id", "workflow_run_id"):
        op.create_index(op.f(f"app_task_files_{column}_idx"), "app_task_files", [column])

    op.create_table(
        "app_task_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("task_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("actor_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("workflow_run_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("idempotency_key", sa.String(length=100), nullable=True),
        sa.Column("details", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("app_task_events_organization_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["task_id"],
            ["app_tasks.id"],
            name=op.f("app_task_events_task_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"],
            ["users.id"],
            name=op.f("app_task_events_actor_user_id_fkey"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["workflow_run_id"],
            ["workflow_runs.id"],
            name=op.f("app_task_events_workflow_run_id_fkey"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("app_task_events_pkey")),
    )
    for column in ("organization_id", "task_id"):
        op.create_index(op.f(f"app_task_events_{column}_idx"), "app_task_events", [column])
    op.create_index(
        "uq_app_task_event_submission",
        "app_task_events",
        ["task_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )

    op.add_column(
        "workflow_runs", sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=True)
    )
    op.add_column(
        "workflow_runs", sa.Column("app_task_id", postgresql.UUID(as_uuid=True), nullable=True)
    )
    op.add_column(
        "workflow_runs",
        sa.Column("for_app_task", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.create_foreign_key(
        op.f("workflow_runs_project_id_fkey"),
        "workflow_runs",
        "projects",
        ["project_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        op.f("workflow_runs_app_task_id_fkey"),
        "workflow_runs",
        "app_tasks",
        ["app_task_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(op.f("workflow_runs_project_id_idx"), "workflow_runs", ["project_id"])
    op.create_index(op.f("workflow_runs_app_task_id_idx"), "workflow_runs", ["app_task_id"])


def downgrade() -> None:
    op.drop_index(op.f("workflow_runs_app_task_id_idx"), table_name="workflow_runs")
    op.drop_index(op.f("workflow_runs_project_id_idx"), table_name="workflow_runs")
    op.drop_constraint(op.f("workflow_runs_app_task_id_fkey"), "workflow_runs", type_="foreignkey")
    op.drop_constraint(op.f("workflow_runs_project_id_fkey"), "workflow_runs", type_="foreignkey")
    op.drop_column("workflow_runs", "for_app_task")
    op.drop_column("workflow_runs", "app_task_id")
    op.drop_column("workflow_runs", "project_id")
    op.drop_table("app_task_events")
    op.drop_table("app_task_files")
    op.drop_table("app_tasks")
