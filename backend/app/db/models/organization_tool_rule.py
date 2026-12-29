"""An organization's rules about single tools, and the standing consents to them.

A rule asks a person about a tool's calls or refuses them. What it means is
:class:`app.agents.tool_rules.ToolRule`; a row keeps one with the parts a query
needs in columns. The checks below tie those columns to the source, so a rule that
could match nothing, or anything, is not storable.

A rule that asks would stop a routine or a workflow on every run, so a person may
consent once to one tool in one routine or in one published version of a workflow.
A consent belongs to the rule rather than to whoever gave it: it stays when that
person leaves, and it goes with the rule, the routine or the workflow.
"""

import uuid
from typing import Any

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class OrganizationToolRule(Base, TimestampMixin):
    """Ask about, or deny, calls to one tool or to every tool of one source."""

    __tablename__ = "organization_tool_rules"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    decision: Mapped[str] = mapped_column(String(8), nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    tool: Mapped[str | None] = mapped_column(String(255), nullable=True)
    """The tool's stable name at its source. NULL is every tool there."""

    capability_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Not a foreign key: deleting a connection must not take its rule away, and the
    # rule keeps covering other connections to the server through `servers`.
    connection_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    servers: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )
    """Where the MCP server was when the rule was written, then each address it left since.
    A catalog service with no address of its own has only those that shared connections left.

    Each is a :class:`app.agents.tool_rules.RuleServer`. The rule keeps covering them, or
    moving a connection away would lift it, and whoever may move one need not be allowed
    to write rules.
    """

    catalog_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    server_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    """What the server was called when the rule was written, for a list and the audit log."""

    conditions: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    every_time: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    """No standing consent holds for this rule: a routine and a workflow ask on each call."""

    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    __table_args__ = (
        CheckConstraint("decision IN ('ask', 'deny')", name="ck_tool_rule_decision"),
        CheckConstraint(
            "(source = 'capability' AND capability_id IS NOT NULL"
            " AND connection_id IS NULL AND catalog_key IS NULL)"
            " OR (source = 'mcp' AND capability_id IS NULL"
            " AND (connection_id IS NULL) <> (catalog_key IS NULL))"
            " OR (source = 'platform' AND capability_id IS NULL"
            " AND connection_id IS NULL AND catalog_key IS NULL)",
            name="ck_tool_rule_source",
        ),
        CheckConstraint(
            "(connection_id IS NULL OR servers <> '[]'::jsonb)"
            " AND (source = 'mcp' OR servers = '[]'::jsonb)",
            name="ck_tool_rule_servers",
        ),
        CheckConstraint(
            "tool IS NOT NULL OR conditions = '[]'::jsonb", name="ck_tool_rule_conditions"
        ),
        CheckConstraint("decision = 'ask' OR NOT every_time", name="ck_tool_rule_every_time"),
    )

    def __repr__(self) -> str:
        return (
            f"<OrganizationToolRule(id={self.id}, org={self.organization_id}, "
            f"decision={self.decision}, source={self.source}, tool={self.tool})>"
        )


class ToolRuleConsent(Base, TimestampMixin):
    """One tool a rule asks about, let run in one routine or one workflow version."""

    __tablename__ = "tool_rule_consents"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    rule_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organization_tool_rules.id", ondelete="CASCADE"),
        nullable=False,
    )
    routine_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("agent_triggers.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    intent_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    """What the routine did when somebody consented - see `routine_intent`.

    A routine that does something else now has no consent, whoever changed it.
    """

    workflow_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workflow_versions.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    tool: Mapped[str] = mapped_column(String(255), nullable=False)
    """Always one tool, also under a rule about a whole source, so a new tool asks."""

    # Not a foreign key, like the rule's own. Set for an MCP tool alone: a rule covers
    # every connection to a server, a consent only the account it was given for.
    connection_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    server: Mapped[dict[str, str] | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    """The `ServerAddress` that connection had. A connection may be pointed at another
    server, which nobody consented to."""

    consented_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    __table_args__ = (
        CheckConstraint(
            "(routine_id IS NULL) <> (workflow_version_id IS NULL)",
            name="ck_tool_rule_consent_target",
        ),
        CheckConstraint(
            "(routine_id IS NULL) = (intent_hash IS NULL)", name="ck_tool_rule_consent_intent"
        ),
        CheckConstraint(
            "(connection_id IS NULL) = (server IS NULL)", name="ck_tool_rule_consent_server"
        ),
        UniqueConstraint(
            "rule_id",
            "routine_id",
            "workflow_version_id",
            "connection_id",
            "tool",
            name="uq_tool_rule_consent",
            postgresql_nulls_not_distinct=True,
        ),
    )

    def __repr__(self) -> str:
        return (
            f"<ToolRuleConsent(id={self.id}, rule={self.rule_id}, routine={self.routine_id}, "
            f"workflow_version={self.workflow_version_id}, tool={self.tool})>"
        )
