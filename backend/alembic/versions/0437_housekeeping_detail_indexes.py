"""Index what the Housekeeping detail panel reads per resource.

The panel draws 90 days of one resource's activity and its History. Four reads had
no index narrowing them to the resource:

- an agent's runs: only `agent_id` alone, so a busy agent's whole history was read
  to keep 90 days of it;
- a watch's runs: nothing on `routine_origin_id`, so every watch read scanned the
  organization's runs for the window;
- one MCP connection's tool calls: only `mcp_connection_id` alone;
- one resource's audit entries: nothing on `target_type` / `target_id`, in a log
  retention never sweeps.

The two partial indexes cover only the rows that can match: a run with a routine
origin, and a tool call an MCP connection served.

**Not `CONCURRENTLY`**, for the reasons `0252_index_rag_parent_doc_id` gives:
`alembic/env.py` runs every pending revision in one transaction, which a concurrent
build cannot run inside. A plain build takes a `SHARE` lock, so writes to that table
wait until the upgrade commits; on `agent_runs` that holds new runs, and on
`app_admin_audit_logs` every audited write. A deployment that cannot pause them
builds the indexes online first, with the statements in `CONCURRENT_STATEMENTS`.
Each index is read from the catalog before it is built: a valid one is kept without
taking the lock, an invalid one a failed concurrent build left is rebuilt, and one a
concurrent build is still making stops the upgrade, so the build can finish.

Revision ID: 0437_housekeeping_detail_indexes
Revises: 0436_housekeeping_mutes
Create Date: 2026-12-11
"""

from collections.abc import Sequence
from typing import NamedTuple

from sqlalchemy import text
from sqlalchemy.engine import Connection

from alembic import op

revision: str = "0437_housekeeping_detail_indexes"
down_revision: str | Sequence[str] | None = "0436_housekeeping_mutes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


class _Index(NamedTuple):
    name: str
    table: str
    definition: str


INDEXES = (
    _Index("ix_agent_runs_agent_started", "agent_runs", "(agent_id, started_at)"),
    _Index(
        "ix_agent_runs_routine_origin_started",
        "agent_runs",
        "(routine_origin_id, started_at) WHERE routine_origin_id IS NOT NULL",
    ),
    _Index(
        "ix_tool_calls_connection_started",
        "tool_calls",
        "(mcp_connection_id, started_at) WHERE mcp_connection_id IS NOT NULL",
    ),
    _Index(
        "ix_app_admin_audit_logs_target",
        "app_admin_audit_logs",
        "(organization_id, target_type, target_id, created_at)",
    ),
)

CONCURRENT_STATEMENTS = tuple(
    f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {index.name} ON {index.table} {index.definition};"
    for index in INDEXES
)
"""What an operator runs before upgrading, so the upgrade builds nothing."""


def _index_valid(conn: Connection, index: str) -> bool | None:
    """Whether the index by this name is valid; None when there is none."""
    return conn.execute(
        text(
            "SELECT i.indisvalid FROM pg_index i "
            "JOIN pg_class c ON c.oid = i.indexrelid "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = 'public' AND c.relname = :index"
        ),
        {"index": index},
    ).scalar()


def _index_build_running(conn: Connection, table: str) -> bool:
    """Whether another session is building an index on `table` right now.

    `pg_stat_progress_create_index` hides the table of another role's build, but
    not its pid; that build holds a lock on the table for its whole run, and
    `pg_locks` shows every session's locks.
    """
    return bool(
        conn.execute(
            text(
                "SELECT EXISTS (SELECT 1 FROM pg_stat_progress_create_index p "
                "JOIN pg_locks l ON l.pid = p.pid "
                "WHERE p.pid <> pg_backend_pid() AND l.locktype = 'relation' "
                "AND l.relation = CAST(:table AS regclass))"
            ),
            {"table": table},
        ).scalar()
    )


def upgrade() -> None:
    conn = op.get_bind()
    for index in INDEXES:
        valid = _index_valid(conn, index.name)
        if valid:
            continue
        if valid is False:
            if _index_build_running(conn, index.table):
                raise RuntimeError(
                    f"An index on {index.table} is being built concurrently. Let it finish, "
                    "then run the upgrade again."
                )
            op.execute(f"DROP INDEX {index.name}")
        op.execute(f"CREATE INDEX {index.name} ON {index.table} {index.definition}")


def downgrade() -> None:
    for index in reversed(INDEXES):
        op.execute(f"DROP INDEX IF EXISTS {index.name}")
