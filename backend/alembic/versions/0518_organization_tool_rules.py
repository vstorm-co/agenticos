"""Rules an organization sets for single tools, over all of its agents.

A row asks a person about a tool's calls or refuses them, optionally only for some
arguments. The checks tie the columns that name a tool to its source, and keep
conditions off a rule about every tool of a source, because arguments belong to one
tool.

`connection_id` is not a foreign key on purpose. A rule outlives the connection it
was written about: `servers`, the addresses its server had, keeps it on every other
connection to them, and a cascade or a `SET NULL` would quietly lift a restriction when
somebody deletes a connection to make it again.

`tool_rule_consents` lets one tool a rule asks about run by itself in one routine, or
in one published version of a workflow. A routine's consent keeps the hash of what the
routine did when somebody agreed, so changing the routine ends it. The person who
agreed is `SET NULL`: the consent is the rule's exception and outlives them.

No data moves: an organization has no rules until somebody writes one.

Revision ID: 0518_organization_tool_rules
Revises: 0517_mcp_identity
Create Date: 2026-12-28
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0518_organization_tool_rules"
down_revision: str = "0517_mcp_identity"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    op.create_table(
        "organization_tool_rules",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("decision", sa.String(length=8), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("tool", sa.String(length=255), nullable=True),
        sa.Column("capability_id", sa.String(length=64), nullable=True),
        sa.Column("connection_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "servers",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column("catalog_key", sa.String(length=64), nullable=True),
        sa.Column("server_name", sa.String(length=200), nullable=True),
        sa.Column("conditions", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("every_time", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("created_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "decision IN ('ask', 'deny')",
            name=op.f("organization_tool_rules_ck_tool_rule_decision_check"),
        ),
        sa.CheckConstraint(
            "(source = 'capability' AND capability_id IS NOT NULL"
            " AND connection_id IS NULL AND catalog_key IS NULL)"
            " OR (source = 'mcp' AND capability_id IS NULL"
            " AND (connection_id IS NULL) <> (catalog_key IS NULL))"
            " OR (source = 'platform' AND capability_id IS NULL"
            " AND connection_id IS NULL AND catalog_key IS NULL)",
            name=op.f("organization_tool_rules_ck_tool_rule_source_check"),
        ),
        sa.CheckConstraint(
            "(connection_id IS NULL OR servers <> '[]'::jsonb)"
            " AND (source = 'mcp' OR servers = '[]'::jsonb)",
            name=op.f("organization_tool_rules_ck_tool_rule_servers_check"),
        ),
        sa.CheckConstraint(
            "tool IS NOT NULL OR conditions = '[]'::jsonb",
            name=op.f("organization_tool_rules_ck_tool_rule_conditions_check"),
        ),
        sa.CheckConstraint(
            "decision = 'ask' OR NOT every_time",
            name=op.f("organization_tool_rules_ck_tool_rule_every_time_check"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("organization_tool_rules_organization_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name=op.f("organization_tool_rules_created_by_user_id_fkey"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("organization_tool_rules_pkey")),
    )
    op.create_index(
        op.f("organization_tool_rules_organization_id_idx"),
        "organization_tool_rules",
        ["organization_id"],
    )
    op.create_table(
        "tool_rule_consents",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("rule_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("routine_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("intent_hash", sa.String(length=64), nullable=True),
        sa.Column("workflow_version_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("tool", sa.String(length=255), nullable=False),
        sa.Column("connection_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("consented_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(routine_id IS NULL) <> (workflow_version_id IS NULL)",
            name=op.f("tool_rule_consents_ck_tool_rule_consent_target_check"),
        ),
        sa.CheckConstraint(
            "(routine_id IS NULL) = (intent_hash IS NULL)",
            name=op.f("tool_rule_consents_ck_tool_rule_consent_intent_check"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("tool_rule_consents_organization_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["rule_id"],
            ["organization_tool_rules.id"],
            name=op.f("tool_rule_consents_rule_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["routine_id"],
            ["agent_triggers.id"],
            name=op.f("tool_rule_consents_routine_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workflow_version_id"],
            ["workflow_versions.id"],
            name=op.f("tool_rule_consents_workflow_version_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["consented_by_user_id"],
            ["users.id"],
            name=op.f("tool_rule_consents_consented_by_user_id_fkey"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("tool_rule_consents_pkey")),
        sa.UniqueConstraint(
            "rule_id",
            "routine_id",
            "workflow_version_id",
            "connection_id",
            "tool",
            name="uq_tool_rule_consent",
            postgresql_nulls_not_distinct=True,
        ),
    )
    for column in ("organization_id", "routine_id", "workflow_version_id"):
        op.create_index(op.f(f"tool_rule_consents_{column}_idx"), "tool_rule_consents", [column])


def downgrade() -> None:
    op.drop_table("tool_rule_consents")
    op.drop_index(
        op.f("organization_tool_rules_organization_id_idx"), table_name="organization_tool_rules"
    )
    op.drop_table("organization_tool_rules")
