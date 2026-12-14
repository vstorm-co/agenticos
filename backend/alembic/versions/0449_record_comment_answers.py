"""An agent's answer in a record thread waits for its asker (#3959).

`record_comment_answers` keeps, per run request, whether the person who asked an
agent in a record's comments posted its answer or dismissed it. Answers no
longer post themselves; nothing existing is backfilled, since every earlier
answer was already posted. `background_jobs_comment_ask_idx` finds a record's
asks among the agent runs.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0449_record_comment_answers"
down_revision: str = "0448_memory_claim_confirmed_at"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    op.create_table(
        "record_comment_answers",
        sa.Column("request_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("record_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("comment_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("decision", sa.String(length=16), nullable=False),
        sa.Column(
            "decided_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "decision IN ('posted', 'dismissed')",
            name=op.f("record_comment_answers_decision_check"),
        ),
        sa.ForeignKeyConstraint(
            ["comment_id"],
            ["record_comments.id"],
            name=op.f("record_comment_answers_comment_id_fkey"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("record_comment_answers_organization_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["record_id"],
            ["virtual_table_records.id"],
            name=op.f("record_comment_answers_record_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("request_id", name=op.f("record_comment_answers_pkey")),
    )
    op.create_index(
        "record_comment_answers_record_idx", "record_comment_answers", ["record_id"], unique=False
    )
    op.create_index(
        "background_jobs_comment_ask_idx",
        "background_jobs",
        [sa.text("(payload #>> '{reply,record_id}')")],
        unique=False,
        postgresql_where=sa.text("kind = 'run-agent'"),
    )


def downgrade() -> None:
    op.drop_index("background_jobs_comment_ask_idx", table_name="background_jobs")
    op.drop_index("record_comment_answers_record_idx", table_name="record_comment_answers")
    op.drop_table("record_comment_answers")
