"""Meetings: a bot's attendance at a call, its transcript versions and its recorded audio (#2093).

`meetings` holds one capture per row: the call's URL, the member who asked, the
agent run that asked, where the bot is and why it left. `meeting_transcript_lines`
holds each transcript version's lines in order: version 1 is what the call's live
captions showed, later ones are passes over the recorded audio
(`meeting_transcript_versions`). `meeting_audio_segments` names the recorded
minutes kept in file storage until the audio expires. A member's corrections go
to `meeting_corrections`; `meeting_participants` are the people in a call (a
member only by e-mail), `meeting_shares` the members a meeting is shared with,
`meeting_attachments` its context, and `meeting_series` the meetings one member
sent a bot to at the same link. The meeting assistant's summaries go to
`meeting_summaries`, with what delivering each did, the action items it heard to
`meeting_task_candidates`, and how it works for a meeting, a series or a project
to `meeting_assistant_settings`; `agents.kind` gains `summarizer`, the assistant's
kind. What was written in a call's chat goes to `meeting_chat_messages`, with
the agent's replies to the questions asked of the bot. A member's auto-join rule
for the calls on their calendars goes to `meeting_calendar_settings`, and each
calendar occurrence a bot is due for to `meeting_calendar_joins`.
`meeting_file_removals` tracks removing a deleted meeting's audio files, which
happens after the delete commits. All tables are new, so nothing is backfilled;
downgrade drops them with every transcript in them and turns meeting assistants
into ordinary agents. It does not delete audio files from storage, which their
expiry sweep no longer finds.

Meeting bots get a `meeting` pool of background jobs, so a bot holding its slot
for a whole call never takes one an agent run needs. Downgrade deletes the jobs in
it, whose handler the worker before this revision does not have.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0432_meetings"
down_revision: str | None = "0431_node_attempt_stand_in"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID = postgresql.UUID(as_uuid=True)
_POOL_CHECK = "background_jobs_pool_check"


_KINDS = (
    "kind IN ('agent', 'judge', 'drafter', 'generator', 'classifier', 'improver', 'extractor', "
    "'coverage', 'summarizer')"
)
_KINDS_BEFORE = (
    "kind IN ('agent', 'judge', 'drafter', 'generator', 'classifier', 'improver', 'extractor', "
    "'coverage')"
)


def _pools(values: str) -> None:
    op.drop_constraint(op.f(_POOL_CHECK), "background_jobs", type_="check")
    op.create_check_constraint(op.f(_POOL_CHECK), "background_jobs", f"pool IN ({values})")


def upgrade() -> None:
    _pools("'agent', 'eval', 'ingest', 'meeting', 'system', 'workflow'")
    op.create_table(
        "meeting_series",
        sa.Column("id", _UUID, nullable=False),
        sa.Column("organization_id", _UUID, nullable=False),
        sa.Column("user_id", _UUID, nullable=False),
        sa.Column("platform", sa.String(length=16), nullable=False),
        sa.Column("key", sa.String(length=2060), nullable=False),
        sa.Column("call", sa.String(length=2048), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=True),
        sa.Column("project_id", _UUID, nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("meeting_series_organization_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("meeting_series_user_id_fkey"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("meeting_series_project_id_fkey"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("meeting_series_pkey")),
        sa.UniqueConstraint("organization_id", "user_id", "key", name="uq_meeting_series_key"),
    )
    op.create_table(
        "meetings",
        sa.Column("id", _UUID, nullable=False),
        sa.Column("organization_id", _UUID, nullable=False),
        sa.Column("user_id", _UUID, nullable=False),
        sa.Column("agent_id", _UUID, nullable=True),
        sa.Column("conversation_id", _UUID, nullable=True),
        sa.Column("run_id", _UUID, nullable=True),
        sa.Column("request_key", _UUID, nullable=False),
        sa.Column("sandbox_connection_id", _UUID, nullable=True),
        sa.Column("platform", sa.String(length=16), nullable=False),
        sa.Column("url", sa.String(length=2048), nullable=False),
        sa.Column("guest_name", sa.String(length=100), nullable=False),
        sa.Column("signed_in", sa.Boolean(), nullable=False),
        sa.Column("caption_language", sa.String(length=64), nullable=True),
        sa.Column("caption_language_applied", sa.Boolean(), nullable=False),
        sa.Column("max_seconds", sa.Integer(), nullable=False),
        sa.Column("lobby_timeout_seconds", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("captions_on", sa.Boolean(), nullable=False),
        sa.Column("chat_notice_sent", sa.Boolean(), nullable=True),
        sa.Column("joined_as_account", sa.Boolean(), nullable=True),
        sa.Column("transcript_lines", sa.Integer(), nullable=False),
        sa.Column("leave_reason", sa.String(length=32), nullable=True),
        sa.Column("error", sa.String(length=500), nullable=True),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_caption_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("stop_requested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("records_audio", sa.Boolean(), nullable=False),
        sa.Column("answers_chat", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("shows_avatar", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("final_status", sa.String(length=16), nullable=True),
        sa.Column("final_error", sa.String(length=500), nullable=True),
        sa.Column("audio_segments", sa.Integer(), nullable=False),
        sa.Column("audio_bytes", sa.Integer(), nullable=False),
        sa.Column("audio_gap_ms", sa.Integer(), nullable=False),
        sa.Column("audio_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("audio_deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("current_version", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=True),
        sa.Column("project_id", _UUID, nullable=True),
        sa.Column("series_id", _UUID, nullable=True),
        sa.Column("series_left", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("current_summary", sa.Integer(), nullable=True),
        sa.Column("last_summary_number", sa.Integer(), nullable=False),
        sa.Column("transcript_erased_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("summary_erased_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("records_erased_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "current_summary IS NULL OR current_summary >= 1",
            name=op.f("meetings_ck_meetings_current_summary_check"),
        ),
        sa.CheckConstraint(
            "platform IN ('google_meet', 'teams')", name=op.f("meetings_ck_meetings_platform_check")
        ),
        sa.CheckConstraint(
            "final_status IS NULL OR final_status IN ('queued', 'running', 'ready', 'failed', "
            "'unavailable', 'off')",
            name=op.f("meetings_ck_meetings_final_status_check"),
        ),
        sa.CheckConstraint(
            "current_version >= 1", name=op.f("meetings_ck_meetings_current_version_check")
        ),
        sa.CheckConstraint("revision >= 0", name=op.f("meetings_ck_meetings_revision_check")),
        sa.CheckConstraint(
            "status IN ('joining', 'waiting', 'in_call', 'ended', 'failed')",
            name=op.f("meetings_ck_meetings_status_check"),
        ),
        sa.CheckConstraint(
            "leave_reason IS NULL OR leave_reason IN ('requested', 'duration', 'lobby_timeout', "
            "'denied', 'removed', 'call_ended', 'alone', 'silent', 'page_closed', 'member_inactive', "
            "'error', 'reaped', 'no_chat_notice')",
            name=op.f("meetings_ck_meetings_leave_reason_check"),
        ),
        sa.CheckConstraint("max_seconds > 0", name=op.f("meetings_ck_meetings_max_seconds_check")),
        sa.CheckConstraint(
            "transcript_lines >= 0", name=op.f("meetings_ck_meetings_transcript_lines_check")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("meetings_organization_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("meetings_user_id_fkey"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["agent_id"], ["agents.id"], name=op.f("meetings_agent_id_fkey"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["conversations.id"],
            name=op.f("meetings_conversation_id_fkey"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["agent_runs.id"], name=op.f("meetings_run_id_fkey"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["sandbox_connection_id"],
            ["sandbox_connections.id"],
            name=op.f("meetings_sandbox_connection_id_fkey"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("meetings_project_id_fkey"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["series_id"],
            ["meeting_series.id"],
            name=op.f("meetings_series_id_fkey"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("meetings_pkey")),
        sa.UniqueConstraint("request_key", name=op.f("meetings_request_key_key")),
    )
    for column in (
        "user_id",
        "agent_id",
        "conversation_id",
        "run_id",
        "sandbox_connection_id",
        "project_id",
        "series_id",
    ):
        op.create_index(op.f(f"meetings_{column}_idx"), "meetings", [column])
    op.create_index("ix_meetings_org_created", "meetings", ["organization_id", "created_at"])
    op.create_index(
        "ix_meetings_active",
        "meetings",
        ["heartbeat_at"],
        postgresql_where=sa.text("status IN ('joining', 'waiting', 'in_call')"),
    )
    op.create_index(
        "ix_meetings_audio_expiry",
        "meetings",
        ["audio_expires_at"],
        postgresql_where=sa.text("audio_expires_at IS NOT NULL"),
    )

    op.create_table(
        "meeting_transcript_lines",
        sa.Column("id", _UUID, nullable=False),
        sa.Column("meeting_id", _UUID, nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("speaker", sa.String(length=200), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("spoken_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["meeting_id"],
            ["meetings.id"],
            name=op.f("meeting_transcript_lines_meeting_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "source IN ('captions', 'stt')",
            name=op.f("meeting_transcript_lines_ck_meeting_transcript_lines_source_check"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("meeting_transcript_lines_pkey")),
        sa.UniqueConstraint("meeting_id", "version", "seq", name="uq_meeting_transcript_lines_seq"),
    )

    op.create_table(
        "meeting_transcript_versions",
        sa.Column("id", _UUID, nullable=False),
        sa.Column("meeting_id", _UUID, nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("origin", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("provider", sa.String(length=64), nullable=True),
        sa.Column("model", sa.String(length=255), nullable=True),
        sa.Column("lines", sa.Integer(), nullable=False),
        sa.Column("error", sa.String(length=500), nullable=True),
        sa.Column("based_on", sa.Integer(), nullable=True),
        sa.Column("created_by_user_id", _UUID, nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name=op.f("meeting_transcript_versions_created_by_user_id_fkey"),
            ondelete="SET NULL",
        ),
        sa.CheckConstraint(
            "origin IN ('live', 'final', 'edit')",
            name=op.f("meeting_transcript_versions_ck_transcript_versions_origin_check"),
        ),
        sa.CheckConstraint(
            "status IN ('building', 'ready', 'failed')",
            name=op.f("meeting_transcript_versions_ck_transcript_versions_status_check"),
        ),
        sa.ForeignKeyConstraint(
            ["meeting_id"],
            ["meetings.id"],
            name=op.f("meeting_transcript_versions_meeting_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("meeting_transcript_versions_pkey")),
        sa.UniqueConstraint("meeting_id", "number", name="uq_meeting_transcript_versions_number"),
    )

    op.create_table(
        "meeting_audio_segments",
        sa.Column("id", _UUID, nullable=False),
        sa.Column("meeting_id", _UUID, nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("storage_path", sa.String(length=512), nullable=False),
        sa.Column("mime_type", sa.String(length=64), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("bytes", sa.Integer(), nullable=False),
        sa.Column("live_transcribed", sa.Boolean(), nullable=False),
        sa.Column("live_settled", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(
            ["meeting_id"],
            ["meetings.id"],
            name=op.f("meeting_audio_segments_meeting_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("meeting_audio_segments_pkey")),
        sa.UniqueConstraint("meeting_id", "seq", name="uq_meeting_audio_segments_seq"),
    )
    _people_and_context()


def _people_and_context() -> None:
    op.create_table(
        "meeting_participants",
        sa.Column("id", _UUID, nullable=False),
        sa.Column("meeting_id", _UUID, nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("speaker", sa.String(length=200), nullable=True),
        sa.Column("email", sa.String(length=320), nullable=True),
        sa.Column("user_id", _UUID, nullable=True),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "source IN ('captions', 'calendar', 'attendance', 'manual')",
            name=op.f("meeting_participants_ck_meeting_participants_source_check"),
        ),
        sa.CheckConstraint(
            "user_id IS NULL OR email IS NOT NULL",
            name=op.f("meeting_participants_ck_meeting_participants_member_by_email_check"),
        ),
        sa.ForeignKeyConstraint(
            ["meeting_id"],
            ["meetings.id"],
            name=op.f("meeting_participants_meeting_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("meeting_participants_user_id_fkey"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("meeting_participants_pkey")),
    )
    op.create_index(op.f("meeting_participants_user_id_idx"), "meeting_participants", ["user_id"])
    op.create_index(
        "uq_meeting_participants_speaker",
        "meeting_participants",
        ["meeting_id", "speaker"],
        unique=True,
        postgresql_where=sa.text("speaker IS NOT NULL"),
    )

    op.create_table(
        "meeting_shares",
        sa.Column("meeting_id", _UUID, nullable=False),
        sa.Column("user_id", _UUID, nullable=False),
        sa.Column("shared_by_user_id", _UUID, nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["meeting_id"],
            ["meetings.id"],
            name=op.f("meeting_shares_meeting_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("meeting_shares_user_id_fkey"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["shared_by_user_id"],
            ["users.id"],
            name=op.f("meeting_shares_shared_by_user_id_fkey"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("meeting_id", "user_id", name=op.f("meeting_shares_pkey")),
    )
    op.create_index(op.f("meeting_shares_user_id_idx"), "meeting_shares", ["user_id"])

    op.create_table(
        "meeting_attachments",
        sa.Column("id", _UUID, nullable=False),
        sa.Column("meeting_id", _UUID, nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("chat_file_id", _UUID, nullable=True),
        sa.Column("linked_meeting_id", _UUID, nullable=True),
        sa.Column("added_by_user_id", _UUID, nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(kind = 'note' AND note IS NOT NULL AND chat_file_id IS NULL "
            "AND linked_meeting_id IS NULL) OR "
            "(kind = 'file' AND note IS NULL AND chat_file_id IS NOT NULL "
            "AND linked_meeting_id IS NULL) OR "
            "(kind = 'meeting' AND note IS NULL AND chat_file_id IS NULL "
            "AND linked_meeting_id IS NOT NULL)",
            name=op.f("meeting_attachments_ck_meeting_attachments_kind_check"),
        ),
        sa.CheckConstraint(
            "linked_meeting_id IS NULL OR linked_meeting_id <> meeting_id",
            name=op.f("meeting_attachments_ck_meeting_attachments_not_itself_check"),
        ),
        sa.ForeignKeyConstraint(
            ["meeting_id"],
            ["meetings.id"],
            name=op.f("meeting_attachments_meeting_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["chat_file_id"],
            ["chat_files.id"],
            name=op.f("meeting_attachments_chat_file_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["linked_meeting_id"],
            ["meetings.id"],
            name=op.f("meeting_attachments_linked_meeting_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["added_by_user_id"],
            ["users.id"],
            name=op.f("meeting_attachments_added_by_user_id_fkey"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("meeting_attachments_pkey")),
    )
    op.create_index(
        op.f("meeting_attachments_meeting_id_idx"), "meeting_attachments", ["meeting_id"]
    )

    op.create_table(
        "meeting_corrections",
        sa.Column("id", _UUID, nullable=False),
        sa.Column("meeting_id", _UUID, nullable=False),
        sa.Column("user_id", _UUID, nullable=True),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("target", sa.String(length=200), nullable=True),
        sa.Column("before", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("after", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "kind IN ('line', 'speaker', 'title', 'project', 'version', 'summary', "
            "'summary_version', 'series')",
            name=op.f("meeting_corrections_ck_meeting_corrections_kind_check"),
        ),
        sa.ForeignKeyConstraint(
            ["meeting_id"],
            ["meetings.id"],
            name=op.f("meeting_corrections_meeting_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("meeting_corrections_user_id_fkey"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("meeting_corrections_pkey")),
    )
    op.create_index(
        "ix_meeting_corrections_meeting_revision", "meeting_corrections", ["meeting_id", "revision"]
    )
    _assistant()


def _fk(table: str, column: str, target: str, ondelete: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        [column], [target], name=op.f(f"{table}_{column}_fkey"), ondelete=ondelete
    )


def _timestamps() -> list[sa.Column[object]]:
    return [
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
    ]


_PRESETS = "'general', 'project', 'sales'"


def _assistant() -> None:
    op.drop_constraint("ck_agent_kind", "agents", type_="check")
    op.create_check_constraint("ck_agent_kind", "agents", _KINDS)
    op.create_table(
        "meeting_summaries",
        sa.Column("id", _UUID, nullable=False),
        sa.Column("meeting_id", _UUID, nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("origin", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("preset", sa.String(length=16), nullable=True),
        sa.Column("transcript_version", sa.Integer(), nullable=True),
        sa.Column("based_on", sa.Integer(), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column(
            "decisions",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "decision_lines",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("proposed_project_id", _UUID, nullable=True),
        sa.Column("run_id", _UUID, nullable=True),
        sa.Column("memory_run_id", _UUID, nullable=True),
        sa.Column("held", sa.String(length=32), nullable=True),
        sa.Column(
            "deliveries",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_by_user_id", _UUID, nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            "number >= 1", name=op.f("meeting_summaries_ck_meeting_summaries_number_check")
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'ready', 'failed')",
            name=op.f("meeting_summaries_ck_meeting_summaries_status_check"),
        ),
        sa.CheckConstraint(
            "origin IN ('assistant', 'edit')",
            name=op.f("meeting_summaries_ck_meeting_summaries_origin_check"),
        ),
        sa.CheckConstraint(
            "held IS NULL OR held IN ('transcript_incomplete', 'changed')",
            name=op.f("meeting_summaries_ck_meeting_summaries_held_check"),
        ),
        sa.CheckConstraint(
            f"preset IS NULL OR preset IN ({_PRESETS})",
            name=op.f("meeting_summaries_ck_meeting_summaries_preset_check"),
        ),
        _fk("meeting_summaries", "meeting_id", "meetings.id", "CASCADE"),
        _fk("meeting_summaries", "proposed_project_id", "projects.id", "SET NULL"),
        _fk("meeting_summaries", "run_id", "agent_runs.id", "SET NULL"),
        _fk("meeting_summaries", "created_by_user_id", "users.id", "SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("meeting_summaries_pkey")),
        sa.UniqueConstraint("meeting_id", "number", name="uq_meeting_summaries_number"),
    )

    op.create_table(
        "meeting_task_candidates",
        sa.Column("id", _UUID, nullable=False),
        sa.Column("meeting_id", _UUID, nullable=False),
        sa.Column("summary_number", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("details", sa.Text(), nullable=False),
        sa.Column("assignee_name", sa.String(length=200), nullable=True),
        sa.Column("assignee_user_id", _UUID, nullable=True),
        sa.Column("due_on", sa.Date(), nullable=True),
        sa.Column("line_seq", sa.Integer(), nullable=True),
        sa.Column("clear", sa.Boolean(), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("task_id", _UUID, nullable=True),
        sa.Column("task_table_id", _UUID, nullable=True),
        sa.Column("decided_by_user_id", _UUID, nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            "state IN ('proposed', 'added', 'dismissed')",
            name=op.f("meeting_task_candidates_ck_meeting_task_candidates_state_check"),
        ),
        _fk("meeting_task_candidates", "meeting_id", "meetings.id", "CASCADE"),
        _fk("meeting_task_candidates", "assignee_user_id", "users.id", "SET NULL"),
        _fk("meeting_task_candidates", "task_id", "virtual_table_records.id", "SET NULL"),
        _fk("meeting_task_candidates", "decided_by_user_id", "users.id", "SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("meeting_task_candidates_pkey")),
    )
    op.create_index(
        "ix_meeting_task_candidates_meeting",
        "meeting_task_candidates",
        ["meeting_id", "summary_number"],
    )

    op.create_table(
        "meeting_assistant_settings",
        sa.Column("id", _UUID, nullable=False),
        sa.Column("organization_id", _UUID, nullable=False),
        sa.Column("meeting_id", _UUID, nullable=True),
        sa.Column("series_id", _UUID, nullable=True),
        sa.Column("project_id", _UUID, nullable=True),
        sa.Column("preset", sa.String(length=16), nullable=True),
        sa.Column("instructions", sa.Text(), nullable=True),
        sa.Column("auto_add_tasks", sa.Boolean(), nullable=True),
        sa.Column("post_to_conversation", sa.Boolean(), nullable=True),
        sa.Column("notify", sa.Boolean(), nullable=True),
        sa.Column("remember_decisions", sa.Boolean(), nullable=True),
        sa.Column("updated_by_user_id", _UUID, nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            "num_nonnulls(meeting_id, series_id, project_id) = 1",
            name=op.f("meeting_assistant_settings_ck_meeting_assistant_settings_one_scope_check"),
        ),
        sa.CheckConstraint(
            f"preset IS NULL OR preset IN ({_PRESETS})",
            name=op.f("meeting_assistant_settings_ck_meeting_assistant_settings_preset_check"),
        ),
        _fk("meeting_assistant_settings", "organization_id", "organizations.id", "CASCADE"),
        _fk("meeting_assistant_settings", "meeting_id", "meetings.id", "CASCADE"),
        _fk("meeting_assistant_settings", "series_id", "meeting_series.id", "CASCADE"),
        _fk("meeting_assistant_settings", "project_id", "projects.id", "CASCADE"),
        _fk("meeting_assistant_settings", "updated_by_user_id", "users.id", "SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("meeting_assistant_settings_pkey")),
    )
    for column in ("meeting_id", "series_id", "project_id"):
        op.create_index(
            f"uq_meeting_assistant_settings_{column.removesuffix('_id')}",
            "meeting_assistant_settings",
            [column],
            unique=True,
            postgresql_where=sa.text(f"{column} IS NOT NULL"),
        )
    _chat()
    _calendar()


def _chat() -> None:
    op.create_table(
        "meeting_chat_messages",
        sa.Column("id", _UUID, nullable=False),
        sa.Column("meeting_id", _UUID, nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("sender", sa.String(length=200), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("said_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("answer_status", sa.String(length=16), nullable=True),
        sa.Column("reply", sa.Text(), nullable=True),
        sa.Column("run_id", _UUID, nullable=True),
        sa.Column("error", sa.String(length=500), nullable=True),
        sa.Column("replied_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reply_sent", sa.Boolean(), nullable=True),
        sa.CheckConstraint(
            "answer_status IS NULL OR answer_status IN "
            "('queued', 'running', 'answered', 'failed', 'skipped')",
            name=op.f("meeting_chat_messages_ck_meeting_chat_messages_answer_status_check"),
        ),
        _fk("meeting_chat_messages", "meeting_id", "meetings.id", "CASCADE"),
        _fk("meeting_chat_messages", "run_id", "agent_runs.id", "SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("meeting_chat_messages_pkey")),
        sa.UniqueConstraint("meeting_id", "seq", name="uq_meeting_chat_messages_seq"),
    )


def _calendar() -> None:
    op.create_table(
        "meeting_calendar_settings",
        sa.Column("id", _UUID, nullable=False),
        sa.Column("organization_id", _UUID, nullable=False),
        sa.Column("user_id", _UUID, nullable=False),
        sa.Column("auto_join", sa.String(length=16), nullable=False),
        sa.Column("agent_id", _UUID, nullable=True),
        sa.Column("series_keys", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sync_error", sa.String(length=500), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            "auto_join IN ('off', 'all', 'not_one_on_one', 'selected')",
            name=op.f("meeting_calendar_settings_ck_meeting_calendar_settings_auto_join_check"),
        ),
        _fk("meeting_calendar_settings", "organization_id", "organizations.id", "CASCADE"),
        _fk("meeting_calendar_settings", "user_id", "users.id", "CASCADE"),
        _fk("meeting_calendar_settings", "agent_id", "agents.id", "SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("meeting_calendar_settings_pkey")),
        sa.UniqueConstraint("organization_id", "user_id", name="uq_meeting_calendar_settings_user"),
    )
    op.create_table(
        "meeting_calendar_joins",
        sa.Column("id", _UUID, nullable=False),
        sa.Column("organization_id", _UUID, nullable=False),
        sa.Column("user_id", _UUID, nullable=False),
        sa.Column("event_key", sa.String(length=600), nullable=False),
        sa.Column("series_key", sa.String(length=600), nullable=True),
        sa.Column("title", sa.String(length=200), nullable=True),
        sa.Column("platform", sa.String(length=16), nullable=False),
        sa.Column("url", sa.String(length=2048), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attendees", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("meeting_id", _UUID, nullable=True),
        sa.Column("error", sa.String(length=500), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            "status IN ('scheduled', 'sent', 'skipped', 'cancelled', 'failed')",
            name=op.f("meeting_calendar_joins_ck_meeting_calendar_joins_status_check"),
        ),
        _fk("meeting_calendar_joins", "organization_id", "organizations.id", "CASCADE"),
        _fk("meeting_calendar_joins", "user_id", "users.id", "CASCADE"),
        _fk("meeting_calendar_joins", "meeting_id", "meetings.id", "SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("meeting_calendar_joins_pkey")),
        sa.UniqueConstraint(
            "organization_id", "user_id", "event_key", name="uq_meeting_calendar_joins_event"
        ),
    )
    op.create_index(
        "ix_meeting_calendar_joins_due",
        "meeting_calendar_joins",
        ["starts_at"],
        postgresql_where=sa.text("status = 'scheduled'"),
    )
    op.create_table(
        "meeting_file_removals",
        sa.Column("id", _UUID, nullable=False),
        sa.Column("organization_id", _UUID, nullable=False),
        sa.Column("user_id", _UUID, nullable=False),
        sa.Column("meeting_id", _UUID, nullable=False),
        sa.Column("whole", sa.Boolean(), nullable=False),
        sa.Column("meeting_created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("error", sa.String(length=500), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            "status IN ('removing', 'done', 'failed')",
            name=op.f("meeting_file_removals_ck_meeting_file_removals_status_check"),
        ),
        _fk("meeting_file_removals", "organization_id", "organizations.id", "CASCADE"),
        _fk("meeting_file_removals", "user_id", "users.id", "CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("meeting_file_removals_pkey")),
    )
    op.create_index("ix_meeting_file_removals_user", "meeting_file_removals", ["user_id", "status"])


def downgrade() -> None:
    for table in (
        "meeting_file_removals",
        "meeting_calendar_joins",
        "meeting_calendar_settings",
        "meeting_chat_messages",
        "meeting_assistant_settings",
        "meeting_task_candidates",
        "meeting_summaries",
        "meeting_corrections",
        "meeting_attachments",
        "meeting_shares",
        "meeting_participants",
    ):
        op.drop_table(table)
    op.drop_table("meeting_audio_segments")
    op.drop_table("meeting_transcript_versions")
    op.drop_table("meeting_transcript_lines")
    op.drop_table("meetings")
    op.drop_table("meeting_series")
    op.drop_constraint("ck_agent_kind", "agents", type_="check")
    op.execute("UPDATE agents SET kind = 'agent', system_key = NULL WHERE kind = 'summarizer'")
    op.create_check_constraint("ck_agent_kind", "agents", _KINDS_BEFORE)
    # Meeting work queued in another pool - a transcription, a summary, a question, a
    # sweep's tick - is a kind an older worker does not know, so it goes too.
    op.execute(
        "DELETE FROM background_jobs WHERE pool = 'meeting' OR kind IN ("
        "'transcribe-meeting-audio', 'transcribe-meeting', 'summarize-meeting', "
        "'answer-meeting-question', 'reap-meetings', 'purge-meeting-audio', "
        "'meeting-calendars', 'meeting-calendar-bots')"
    )
    _pools("'agent', 'eval', 'ingest', 'system', 'workflow'")
