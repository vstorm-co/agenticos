"""Let an agent's archive record the planned tasks it cancelled.

Archiving an agent cancels its planned tasks, and the agent's page lists them
beside the routines and watches it turned off, so `agent_archive_stops.kind`
admits `task`. Downgrading deletes those records first: the narrower check
would refuse them.

Revision ID: 0412_archive_stop_task
Revises: 0411_mcp_connection_archive
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0412_archive_stop_task"
down_revision: str | None = "0411_mcp_connection_archive"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_BEFORE = ("routine", "watch", "eval_suite", "exposure", "embed")


_CHECK = "agent_archive_stops_ck_agent_archive_stop_kind_check"


def _check(kinds: Sequence[str]) -> None:
    op.drop_constraint(op.f(_CHECK), "agent_archive_stops", type_="check")
    op.create_check_constraint(
        op.f(_CHECK),
        "agent_archive_stops",
        "kind IN (" + ", ".join(f"'{kind}'" for kind in kinds) + ")",
    )


def upgrade() -> None:
    _check((*_BEFORE, "task"))


def downgrade() -> None:
    op.execute("DELETE FROM agent_archive_stops WHERE kind = 'task'")
    _check(_BEFORE)
