"""A Feishu / Lark app can be a channel bot and an agent's exposure surface.

Revision ID: 0498_feishu_channel
Revises: 0497_interactions_model_api
Create Date: 2026-12-21

A Feishu bot is one self-built app in one edition: `feishu_region` says whether it
is registered with Feishu (`cn`, open.feishu.cn) or Lark (`intl`, open.larksuite.com)
and `feishu_app_id` is the app. The app, edition and tenant key are required for a Feishu bot and refused on any
other platform. `agent_exposures.surface` accepts `feishu`.

Downgrade refuses while a Feishu bot or binding exists. Nothing older can serve them,
and deleting a customer's channel behind their back is not a downgrade's to decide:
delete the bots and bindings first.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0498_feishu_channel"
down_revision: str | None = "0497_interactions_model_api"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SURFACE_CHECK = "agent_exposures_ck_exposure_surface_check"
_CONFIG_CHECK = "channel_bots_ck_channel_bot_feishu_config_check"
_SURFACES = (
    "'slack', 'telegram', 'mattermost', 'teams', 'discord', 'sms', 'email', 'imessage', "
    "'matrix', 'google_chat', 'whatsapp'"
)


def _ownership() -> tuple[
    sa.Column, sa.Column, sa.Column, sa.Column, sa.Column, sa.ForeignKeyConstraint
]:
    return (
        sa.Column("prompt_id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("bot_id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(
            ["prompt_id", "organization_id", "bot_id"],
            ["channel_prompts.id", "channel_prompts.organization_id", "channel_prompts.bot_id"],
            ondelete="CASCADE",
        ),
    )


def upgrade() -> None:
    op.add_column("channel_bots", sa.Column("feishu_tenant_key", sa.String(64), nullable=True))
    op.create_unique_constraint(
        "uq_prompt_owner", "channel_prompts", ["id", "organization_id", "bot_id"]
    )
    op.create_table(
        "feishu_card_receipts",
        *_ownership(),
        sa.Column("authorization_generation", sa.UUID(), nullable=False),
        sa.Column("platform_chat_id", sa.Text(), nullable=False),
        sa.Column("message_id", sa.String(64), nullable=False),
        sa.PrimaryKeyConstraint("prompt_id"),
        sa.ForeignKeyConstraint(
            ["bot_id", "organization_id"],
            ["channel_bots.id", "channel_bots.organization_id"],
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("bot_id", "message_id", name="uq_feishu_card_message"),
    )
    op.create_table(
        "feishu_card_events",
        *_ownership(),
        sa.Column("event_id", sa.String(128), nullable=False),
        sa.Column("consumed", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.PrimaryKeyConstraint("bot_id", "event_id"),
    )
    op.create_index("ix_feishu_events_prompt", "feishu_card_events", ["prompt_id"])
    op.add_column("channel_bots", sa.Column("feishu_region", sa.String(length=8), nullable=True))
    op.add_column("channel_bots", sa.Column("feishu_app_id", sa.String(length=64), nullable=True))
    op.create_check_constraint(
        op.f(_CONFIG_CHECK),
        "channel_bots",
        "(platform = 'feishu' AND feishu_region IS NOT NULL "
        "AND feishu_region IN ('cn', 'intl') AND feishu_app_id IS NOT NULL AND feishu_tenant_key IS NOT NULL) "
        "OR (platform <> 'feishu' AND feishu_region IS NULL AND feishu_app_id IS NULL AND feishu_tenant_key IS NULL)",
    )
    op.drop_constraint(op.f(_SURFACE_CHECK), "agent_exposures", type_="check")
    op.create_check_constraint(
        op.f(_SURFACE_CHECK), "agent_exposures", f"surface IN ({_SURFACES}, 'feishu')"
    )


def downgrade() -> None:
    op.execute(
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM channel_bots WHERE platform = 'feishu') "
        "OR EXISTS (SELECT 1 FROM agent_exposures WHERE surface = 'feishu') "
        "THEN RAISE EXCEPTION 'Cannot downgrade: delete the Feishu bots and their agent "
        "bindings first'; END IF; END $$"
    )
    op.drop_constraint(op.f(_SURFACE_CHECK), "agent_exposures", type_="check")
    op.create_check_constraint(op.f(_SURFACE_CHECK), "agent_exposures", f"surface IN ({_SURFACES})")
    op.drop_constraint(op.f(_CONFIG_CHECK), "channel_bots", type_="check")
    op.drop_table("feishu_card_events")
    op.drop_table("feishu_card_receipts")
    op.drop_constraint("uq_prompt_owner", "channel_prompts", type_="unique")
    op.drop_column("channel_bots", "feishu_tenant_key")
    op.drop_column("channel_bots", "feishu_app_id")
    op.drop_column("channel_bots", "feishu_region")
