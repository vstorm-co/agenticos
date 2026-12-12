"""A queued fill cell names who it is asked as (#3959).

An agent column's fill ran every cell as the member who set the column up, so
anyone who could edit a cell it read steered that member's agent with their
access. Each entry of `table_column_fills.pending` now carries the member whose
write or start queued it, and the key they wrote with: `{"record", "user", "key"}`.
Cells already queued keep running as the member their fill ran as.
"""

from alembic import op

revision: str = "0450_fill_cells_run_as_writer"
down_revision: str = "0449_record_comment_answers"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE table_column_fills SET pending = COALESCE((
            SELECT jsonb_agg(
                jsonb_build_object('record', cell, 'user', runs_as_user_id, 'key', NULL)
                ORDER BY position
            )
            FROM jsonb_array_elements_text(pending) WITH ORDINALITY AS queued(cell, position)
        ), '[]'::jsonb)
        """
    )


def downgrade() -> None:
    op.execute(
        """
        UPDATE table_column_fills SET pending = COALESCE((
            SELECT jsonb_agg(cell->'record' ORDER BY position)
            FROM jsonb_array_elements(pending) WITH ORDINALITY AS queued(cell, position)
        ), '[]'::jsonb)
        """
    )
