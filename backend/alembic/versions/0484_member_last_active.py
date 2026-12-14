"""Record when each member was last active in an organization.

Housekeeping suggests reviewing a member who stopped acting here. The time is
stamped going forward by console requests, keys the member issued and their linked
chat account; this revision backfills it from the evidence already stored:

- the member's latest session use, excluding impersonated sessions. A session
  names no organization, so it counts towards every one the person belongs to,
  which errs towards "active" and never flags anybody wrongly;
- the latest use of a key they issued in that organization, excluding the keys the
  platform mints for runs and the in-app assistant;
- the latest message their linked chat account sent to a bot of that organization.

The greatest of those, never before the member joined. With no evidence at all the
baseline is the upgrade itself, so such a member is judged only once the
threshold has passed from now.

Revision ID: 0484_member_last_active
Revises: 0482_housekeeping_detail_indexes
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0484_member_last_active"
down_revision: str | Sequence[str] | None = "0482_housekeeping_detail_indexes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_BACKFILL = """
UPDATE organization_members AS m
SET last_active_at = CASE
    WHEN evidence.seen IS NULL THEN now()
    ELSE GREATEST(evidence.seen, m.joined_at)
END
FROM (
    SELECT
        om.id,
        GREATEST(
            (
                SELECT max(s.last_used_at)
                FROM sessions AS s
                WHERE s.user_id = om.user_id AND s.impersonator_user_id IS NULL
            ),
            (
                SELECT max(k.last_used_at)
                FROM api_keys AS k
                WHERE k.user_id = om.user_id
                  AND k.organization_id = om.organization_id
                  AND NOT k.internal
            ),
            (
                SELECT max(cs.last_message_at)
                FROM channel_sessions AS cs
                JOIN channel_identities AS ci ON ci.id = cs.identity_id
                JOIN channel_bots AS b ON b.id = cs.bot_id
                WHERE ci.user_id = om.user_id AND b.organization_id = om.organization_id
            )
        ) AS seen
    FROM organization_members AS om
) AS evidence
WHERE evidence.id = m.id
"""


def upgrade() -> None:
    op.add_column(
        "organization_members",
        sa.Column("last_active_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.execute(_BACKFILL)


def downgrade() -> None:
    op.drop_column("organization_members", "last_active_at")
