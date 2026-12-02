"""Agent registry - configured agents and their published versions.

Two tables, because an agent has two lifetimes. The `agents` row is the thing
people talk about: it has a name, an owner, a sharing state, and it persists
across every edit. An `agent_versions` row is one frozen spec: what actually
ran, at a point in time, attributable and reproducible.

Editing writes a draft on the agent; publishing snapshots it into a version and
points the agent at it. Runs record the *version*, not the agent - so "why did
it answer that last Tuesday" stays answerable after the agent has been rewritten
three times.
"""

import enum
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY as PG_ARRAY
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin
from app.db.models.resource_grant import Visibility


class AgentStatus(enum.StrEnum):
    """Whether an agent is runnable.

    `DRAFT` has never been published and cannot be run - there is no frozen
    spec to run. `PUBLISHED` has a current version. `ARCHIVED` keeps its
    history and its runs but is hidden and refuses new runs, which is what
    people actually want when they say "delete": stop it, keep the trail.
    """

    DRAFT = "draft"
    PUBLISHED = "published"
    ARCHIVED = "archived"


class AgentKind(enum.StrEnum):
    """What an agent is for.

    `AGENT` is one people use: chat, the API, channels, embeds, schedules,
    delegation. `JUDGE` grades answers for evals; only the platform runs it, and
    it is listed apart. An organization may hold many judges - the default one
    the platform seeds, and one per dataset that wants its own. `DRAFTER` writes
    the passage a knowledge gap is missing, `GENERATOR` drafts dataset cases,
    and `CLASSIFIER` reads answers for the ones in which the agent did not know;
    only the platform runs any of them. `IMPROVER` is the authoring assistant,
    which reads an agent's evidence and proposes changes. `EXTRACTOR` lists the
    facts a case's reference answer holds, for its keys check. `COVERAGE` says
    which of a dataset's keys none of an agent's sources holds.
    """

    AGENT = "agent"
    JUDGE = "judge"
    DRAFTER = "drafter"
    GENERATOR = "generator"
    CLASSIFIER = "classifier"
    IMPROVER = "improver"
    EXTRACTOR = "extractor"
    COVERAGE = "coverage"


class Agent(Base, TimestampMixin):
    """A configured agent, owned by an organization."""

    __tablename__ = "agents"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Owner and visibility make this a shareable resource; see app.services.access.
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    visibility: Mapped[str] = mapped_column(
        String(16), nullable=False, default=Visibility.PRIVATE.value
    )

    # Stable, human-readable handle: used in URLs and as the @mention name on
    # chat platforms. Unique per organization so a mention is unambiguous.
    slug: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    # A storage path, never a URL the browser dereferences - the file is served
    # by this API so that reading it goes through the same access check the
    # agent does. Deliberately not part of the spec: the spec is what runs and
    # what gets exported to git, and a picture changes neither.
    avatar_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Default-avatar colour slot 1..10 (`--avatar-*` ramp); null = auto from the id.
    # A column, not spec, for the same reason avatar_url is: a colour changes
    # neither what runs nor what exports to git.
    avatar_color: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)

    # Hashes of the defaults last delivered to this installed platform agent.
    # Model, budget and deployment credentials deliberately never belong here.
    shipped_template: Mapped[dict[str, str] | None] = mapped_column(JSONB, nullable=True)

    # Editable discovery metadata, org-local and off the spec for the same reason
    # the avatar is: categories and tags change neither what runs nor what exports
    # to git. Stored as scalar arrays so a discovery filter is an array-overlap
    # (`&&`) answered by a GIN index, not a join table nobody asked for. Never
    # null - an existing row and a cleared facet are both the empty array.
    categories: Mapped[list[str]] = mapped_column(
        PG_ARRAY(String(32)), nullable=False, server_default="{}"
    )
    tags: Mapped[list[str]] = mapped_column(
        PG_ARRAY(String(32)), nullable=False, server_default="{}"
    )

    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=AgentStatus.DRAFT.value, index=True
    )
    # When it was last archived, cleared on restore; housekeeping counts from it.
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # The spec being edited. Always present; equals the published version's spec
    # right after a publish, and diverges as soon as someone edits.
    draft_spec: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")

    # What runs. Null until first publish.
    current_version_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        # No FK: agent_versions references agents, and a mutual constraint makes
        # both inserts and deletes require deferred constraints for no benefit.
        nullable=True,
    )

    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    # The key, not the slug, identifies a seeded agent: the slug derives from a
    # name people may change, and a person's own agent may already hold it.
    system_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    kind: Mapped[str] = mapped_column(
        String(16), nullable=False, default=AgentKind.AGENT.value, server_default="agent"
    )

    # Set on the agent a workflow's `agent.run` step configures in place: the
    # workflow owns it, so it is kept out of the catalog, reached through the
    # workflow's access, and gone with the workflow. Both or neither.
    workflow_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("workflows.id", ondelete="CASCADE"),
        nullable=True,
    )
    workflow_node_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    a2a_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    """Whether other systems may reach this agent over the A2A protocol (#2092).

    Off until somebody who may publish it turns it on: the agent card is served
    without a session, so turning it on is what makes its name and description
    discoverable. A caller still needs an organization key or OAuth grant
    allowed to run it - every task is an ordinary run.
    """

    # Declared here as well as in the migration: a schema built from the models
    # - which is what the integration tests and some dev setups do - would
    # otherwise accept values the production database rejects, and the tests
    # asserting those constraints would pass against a schema that lacks them.
    __table_args__ = (
        UniqueConstraint("organization_id", "slug", name="uq_agent_org_slug"),
        CheckConstraint("status IN ('draft', 'published', 'archived')", name="ck_agent_status"),
        CheckConstraint("visibility IN ('private', 'team', 'org')", name="ck_agent_visibility"),
        CheckConstraint(
            "kind IN ('agent', 'judge', 'drafter', 'generator', 'classifier', 'improver', "
            "'extractor', 'coverage')",
            name="ck_agent_kind",
        ),
        # GIN so the discovery filter's `categories && ARRAY[...]` overlap is an
        # index scan. Declared here as well as in the migration for the reason the
        # comment above says: a schema built from the models must carry them too.
        Index("ix_agents_categories", "categories", postgresql_using="gin"),
        Index("ix_agents_tags", "tags", postgresql_using="gin"),
        Index(
            "uq_agents_org_system_key",
            "organization_id",
            "system_key",
            unique=True,
            postgresql_where=text("system_key IS NOT NULL"),
        ),
        CheckConstraint(
            "(workflow_id IS NULL) = (workflow_node_id IS NULL)", name="ck_agent_workflow_node"
        ),
        # One agent per step: the step finds its own agent by this pair.
        Index(
            "uq_agents_workflow_node",
            "workflow_id",
            "workflow_node_id",
            unique=True,
            postgresql_where="workflow_id IS NOT NULL",
        ),
    )

    @property
    def has_avatar(self) -> bool:
        """What the API reports instead of the storage path. See `AgentRead`."""
        return self.avatar_url is not None

    def __repr__(self) -> str:
        return f"<Agent(org={self.organization_id}, slug={self.slug}, status={self.status})>"


class AgentVersion(Base, TimestampMixin):
    """One published spec, frozen.

    Immutable by convention: nothing updates a version after insert. Rolling
    back means publishing a new version whose spec is copied from an old one,
    which keeps history linear and honest - the timeline shows that a rollback
    happened rather than pretending the bad version never existed.
    """

    __tablename__ = "agent_versions"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    agent_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("agents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    spec: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    # Why this version exists - a commit message for agents.
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    published_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    __table_args__ = (UniqueConstraint("agent_id", "version", name="uq_agent_version_number"),)

    def __repr__(self) -> str:
        return f"<AgentVersion(agent={self.agent_id}, v{self.version})>"
