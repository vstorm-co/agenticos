"""A Google Chat app can be a channel bot and an agent's exposure surface.

Revision ID: 0401_google_chat_channel
Revises: 0412_mention_notifications
Create Date: 2026-12-04

A Google Chat bot's token is its service account's JSON key, whose sealed
envelope is longer than the 1,000 characters `channel_bots.token_encrypted`
held, so the column becomes text. `agent_exposures.surface` accepts
`google_chat`.

Downgrade deletes Google Chat bindings and bots - nothing older can serve them
- and refuses if any remaining token no longer fits the old column, rather than
truncating a sealed credential.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0401_google_chat_channel"
down_revision: str | None = "0412_mention_notifications"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SURFACE_CHECK = "agent_exposures_ck_exposure_surface_check"
_SURFACES = (
    "'slack', 'telegram', 'mattermost', 'teams', 'discord', 'sms', 'email', 'imessage', 'matrix'"
)


def upgrade() -> None:
    op.alter_column(
        "channel_bots", "token_encrypted", existing_type=sa.String(1000), type_=sa.Text()
    )
    op.drop_constraint(op.f(_SURFACE_CHECK), "agent_exposures", type_="check")
    op.create_check_constraint(
        op.f(_SURFACE_CHECK), "agent_exposures", f"surface IN ({_SURFACES}, 'google_chat')"
    )


def downgrade() -> None:
    op.execute("DELETE FROM agent_exposures WHERE surface = 'google_chat'")
    op.execute("DELETE FROM channel_bots WHERE platform = 'google_chat'")
    op.drop_constraint(op.f(_SURFACE_CHECK), "agent_exposures", type_="check")
    op.create_check_constraint(op.f(_SURFACE_CHECK), "agent_exposures", f"surface IN ({_SURFACES})")
    op.execute(
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM channel_bots WHERE char_length(token_encrypted) > 1000) "
        "THEN RAISE EXCEPTION 'Cannot downgrade: a channel bot token exceeds 1000 characters'; "
        "END IF; END $$"
    )
    op.alter_column(
        "channel_bots", "token_encrypted", existing_type=sa.Text(), type_=sa.String(1000)
    )
