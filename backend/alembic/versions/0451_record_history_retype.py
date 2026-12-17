"""A record's history names the rows a column's type change rewrote (#3959).

Changing a column's type rewrites every value that reads differently, and the
history kept those rewrites as ordinary updates: a single-select converted to
text recorded the option's id before and its label after. Restoring a revision
from before the change replayed the id into the text column, which accepts any
string, and replaced the label with an internal identifier. Rows written by a
type change are now `retype`, and a restore that would reach back across one
is refused. Rows written before this revision stay `update`: which of them a
type change wrote is not recorded anywhere to backfill from.
"""

from alembic import op

revision: str = "0451_record_history_retype"
down_revision: str = "0450_fill_cells_run_as_writer"
branch_labels: None = None
depends_on: None = None

TABLE = "virtual_table_record_history"
CHECK = "virtual_table_record_history_operation_check"


def upgrade() -> None:
    op.drop_constraint(op.f(CHECK), TABLE, type_="check")
    op.create_check_constraint(
        op.f(CHECK), TABLE, "operation IN ('create', 'update', 'delete', 'retype')"
    )


def downgrade() -> None:
    op.execute(f"UPDATE {TABLE} SET operation = 'update' WHERE operation = 'retype'")
    op.drop_constraint(op.f(CHECK), TABLE, type_="check")
    op.create_check_constraint(op.f(CHECK), TABLE, "operation IN ('create', 'update', 'delete')")
