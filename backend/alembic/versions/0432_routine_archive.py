"""Archive routines and watches, and record when each stopped running.

A routine had one off-state, `is_active = false`, which the console calls
"Paused". Pausing is temporary - the provider hook stays registered - so the only
way to say "no longer needed" was to delete the routine and its history.
`archived_at` is the second state: an archived row is always inactive (the check
below), hidden from the default listings, and its provider hook is taken down.
`restored_at` is when it last came back; its month's budget counts from there.

`paused_at` answers "paused since when", which housekeeping's "paused 30 days"
suggestion needs. A dozen writers turn a routine off, several of them bulk
`UPDATE`s, so a row trigger keeps it rather than each writer
(`app/db/routine_pause.py` creates the same for a schema built from the models).
Rows already inactive get the migration time: when they stopped is not recorded
anywhere, and the deploy date is the baseline housekeeping counts from.

Revision ID: 0432_routine_archive
Revises: 0431_node_attempt_stand_in
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0432_routine_archive"
down_revision: str | None = "0431_node_attempt_stand_in"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLES = (
    ("agent_triggers", "ck_trigger_archived_inactive"),
    ("watches", "ck_watch_archived_inactive"),
)

_FUNCTION = """
CREATE OR REPLACE FUNCTION agenticos_track_paused_at() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.is_active THEN
        NEW.paused_at := NULL;
    ELSIF TG_OP = 'INSERT' OR OLD.is_active
        OR (OLD.archived_at IS NOT NULL AND NEW.archived_at IS NULL) THEN
        NEW.paused_at := now();
    END IF;
    RETURN NEW;
END
$$
"""


def upgrade() -> None:
    op.execute(_FUNCTION)
    for table, check in _TABLES:
        for column in ("paused_at", "archived_at", "restored_at"):
            op.add_column(table, sa.Column(column, sa.DateTime(timezone=True), nullable=True))
        op.create_check_constraint(check, table, "archived_at IS NULL OR is_active = false")
        op.execute(
            f"CREATE TRIGGER {table}_paused_at BEFORE INSERT OR UPDATE OF is_active, archived_at "
            f"ON {table} FOR EACH ROW EXECUTE FUNCTION agenticos_track_paused_at()"
        )
    # After every ALTER: an UPDATE queues the deferred foreign-key checks on
    # `agent_triggers`, and Postgres refuses to alter a table with pending events.
    for table, _ in _TABLES:
        op.execute(f"UPDATE {table} SET paused_at = now() WHERE NOT is_active")


def downgrade() -> None:
    for table, check in _TABLES:
        op.execute(f"DROP TRIGGER IF EXISTS {table}_paused_at ON {table}")
        op.drop_constraint(check, table, type_="check")
        for column in ("restored_at", "archived_at", "paused_at"):
            op.drop_column(table, column)
    op.execute("DROP FUNCTION IF EXISTS agenticos_track_paused_at()")
