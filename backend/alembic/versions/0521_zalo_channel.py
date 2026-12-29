"""A Zalo bot can be an agent's exposure surface.

Revision ID: 0521_zalo_channel
Revises: 0520_speech_service_connections
Create Date: 2026-12-26

Downgrade deletes Zalo bindings and bots: nothing older can serve them.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0521_zalo_channel"
down_revision: str | None = "0520_speech_service_connections"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SURFACE_CHECK = "agent_exposures_ck_exposure_surface_check"
_SURFACES = (
    "'slack', 'telegram', 'mattermost', 'teams', 'discord', 'sms', 'email', 'imessage', "
    "'matrix', 'google_chat', 'whatsapp', 'feishu'"
)


def upgrade() -> None:
    op.drop_constraint(op.f(_SURFACE_CHECK), "agent_exposures", type_="check")
    op.create_check_constraint(
        op.f(_SURFACE_CHECK), "agent_exposures", f"surface IN ({_SURFACES}, 'zalo')"
    )


def downgrade() -> None:
    op.execute("DELETE FROM agent_exposures WHERE surface = 'zalo'")
    op.execute("DELETE FROM channel_bots WHERE platform = 'zalo'")
    op.drop_constraint(op.f(_SURFACE_CHECK), "agent_exposures", type_="check")
    op.create_check_constraint(op.f(_SURFACE_CHECK), "agent_exposures", f"surface IN ({_SURFACES})")
