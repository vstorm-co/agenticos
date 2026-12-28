"""MCP server connections - a person's own, and an organization's.

Each row is one remote MCP server, and `scope` says who it belongs to.
A `"user"` row is somebody's own (Settings → Your connections) and only
their assistant uses it. An `"org"` row belongs to the organization and
is what an agent spec may bind, because a published agent's reach cannot
depend on whose session happens to run it.

`auth_token` must be recoverable to send as a Bearer header on every
request, so hashing is not an option, but a DB dump alone must not leak
it. Both scopes seal it through :mod:`app.core.vault`; what differs is
who the envelope is bound to - the organization for an `"org"` row, the
owning member for a `"user"` one, which has no organization to bind to
and whose owner may belong to several. `secret_key_version` records
which vault master key sealed this row's secrets; one version governs
every envelope in the row.

`allowed_tools` is NULL when the user exposes every tool the server
offers; otherwise it's the list of unprefixed tool names they picked.

`auth_type` is `"bearer"` (a static token in `auth_token`),
`"fields"` (a member's sealed headers and mapping revision in `auth_token`) or
`"oauth"` (the OAuth 2.1 authorization-code flow, RFC 9728 / 8414 /
7591 + PKCE). For OAuth connections the discovered endpoints, registered
client credentials and access/refresh tokens live vault-sealed in
`oauth_payload` (a JSON blob). An authorization redirect that is still
in flight is staged separately in `oauth_pending_payload` (keyed by the
CSRF token in `oauth_state`) and only replaces `oauth_payload` once
the callback brings back real tokens.
"""

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship, synonym

from app.core.vault import is_key_version_available
from app.db.base import Base, TimestampMixin
from app.db.models.resource_grant import Visibility

if TYPE_CHECKING:
    from app.db.models.user import User


AUTHORIZATION_EXPIRED = "Authorization expired - reconnect this server"
"""What the OAuth sweep records on a grant it could not renew.

Read back by :attr:`McpConnection.authorization_expired`, so the one sentence is
both the reason a person reads and the mark that the account needs authorizing
again - a renewal that later succeeds, a fresh consent or a passing check
overwrites it.
"""


class McpConnection(Base, TimestampMixin):
    """One MCP server connection, owned by a member or by an organization."""

    __tablename__ = "mcp_connections"
    __table_args__ = (
        CheckConstraint(
            "NOT send_identity OR (scope = 'org' AND purpose = 'mcp')",
            name="ck_mcp_connections_send_identity_scope",
        ),
        Index(
            "uq_connected_accounts_user_email",
            "user_id",
            "catalog_key",
            "account_source_organization_id",
            "account_email",
            unique=True,
            postgresql_nulls_not_distinct=True,
            postgresql_where=text(
                "purpose = 'account' AND scope = 'user' AND account_email IS NOT NULL"
            ),
        ),
        Index(
            "uq_connected_accounts_org_email",
            "organization_id",
            "catalog_key",
            "account_email",
            unique=True,
            postgresql_where=text(
                "purpose = 'account' AND scope = 'org' AND account_email IS NOT NULL"
            ),
        ),
        Index(
            "mcp_connections_health_queue_idx",
            "health_checked_at",
            "id",
            postgresql_where=text("scope = 'org' AND purpose = 'mcp' AND is_enabled IS true"),
        ),
        UniqueConstraint("user_id", "name", name="uq_mcp_connections_user_name"),
        # Names identify a server to whoever is configuring an agent and become
        # its tool prefix, so they have to be unambiguous inside an
        # organization. Partial, because a member's own "github" is a different
        # namespace and is not a collision with the organization's.
        Index(
            "uq_mcp_connections_org_name",
            "organization_id",
            "name",
            unique=True,
            postgresql_where=text("scope = 'org' AND purpose = 'mcp'"),
        ),
        # One organization holds one grant per portal, and re-consenting replaces
        # it rather than adding a second: two Gmail grants would be two mailboxes
        # polled under one portal with nothing to say which a trigger meant.
        Index(
            "uq_mcp_connections_org_portal",
            "organization_id",
            "portal_key",
            unique=True,
            postgresql_where=text("purpose = 'portal'"),
        ),
        # One default per person per catalog entry, and only for a personal row:
        # an organization's connection is bound by id and has nothing to
        # nominate. A member holding two Notion accounts says with it which one
        # keeps the plain `notion` prefix (#1342, #2125).
        Index(
            "uq_mcp_connections_user_default",
            "user_id",
            "catalog_key",
            unique=True,
            postgresql_where=text("scope = 'user' AND is_default AND catalog_key IS NOT NULL"),
        ),
        CheckConstraint("scope IN ('user', 'org')", name="ck_mcp_connection_scope"),
        CheckConstraint(
            "visibility IN ('private', 'team', 'org')", name="ck_mcp_connection_visibility"
        ),
        CheckConstraint(
            "purpose IN ('mcp', 'portal', 'account')", name="ck_mcp_connection_purpose"
        ),
        CheckConstraint(
            "poll_interval_minutes IN (1, 5, 15, 30, 60)",
            name="ck_mcp_connection_poll_interval",
        ),
        # A portal grant names its portal and nothing else does: the column is what
        # the poller and the trigger card look a connection up by.
        CheckConstraint(
            "(purpose = 'portal') = (portal_key IS NOT NULL)",
            name="ck_mcp_connection_portal_key",
        ),
        CheckConstraint(
            "scope <> 'org' OR organization_id IS NOT NULL",
            name="ck_mcp_connection_org_scope_has_org",
        ),
        # The pair below is what keeps the personal routes off an organization
        # row. They authorize on `user_id` alone, so an organization row that
        # carried one would be editable and deletable by whoever created it,
        # with no `connections:manage` anywhere in the request.
        CheckConstraint(
            "scope <> 'user' OR user_id IS NOT NULL",
            name="ck_mcp_connection_user_scope_has_user",
        ),
        CheckConstraint(
            "scope <> 'org' OR user_id IS NULL",
            name="ck_mcp_connection_org_scope_has_no_user",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # The owner of a personal connection, and NULL for an organization one -
    # which is not an omission but the ownership itself. Cascading is right for
    # a personal token: it dies with the account it belonged to.
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    # Who added an organization connection. An organization connection must
    # outlive the person who set it up, so this nulls where `user_id` cascades.
    # It authorizes one thing: a connection narrowed to groups stays visible to
    # whoever narrowed it, as any other shared resource does to its owner.
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    # The name sharing reads an owner by, so an organization connection is shared
    # with groups the way skills and knowledge are (#2072).
    owner_user_id: Mapped[uuid.UUID | None] = synonym("created_by_user_id")
    # Who in the organization sees and binds an organization connection: `org`,
    # everyone who manages MCP servers, or `private` - its creator and the groups
    # and people it is shared with. Meaningless on a personal row, which only its
    # owner ever reaches.
    visibility: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=Visibility.ORG.value,
        server_default=Visibility.ORG.value,
    )
    # A connection belongs either to one member (scope="user") or to the whole
    # organization (scope="org"). Personal connections keep a developer's own
    # tokens out of everyone else's agents; org connections are what an agent
    # spec can bind to, because a published agent cannot depend on whose
    # session happens to be running it.
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    scope: Mapped[str] = mapped_column(String(8), nullable=False, default="user", index=True)
    # Which catalog entry this came from, when it was not added by raw URL.
    catalog_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # What a person reads. `name` is the tool prefix and is constrained to what a
    # tool name can carry, which makes it a poor label: two Notion accounts are
    # `notion` and `notion-2`, and neither says which workspace it reaches.
    # Optional, not unique, and never a replacement - the slug stays on screen
    # beside it, because a run's tool calls are recorded under the prefix.
    account_source_organization_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True
    )
    account_email: Mapped[str | None] = mapped_column(String(254), nullable=True)

    label: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Every tool the server offered the last time anything probed it - the
    # catalogue `allowed_tools` is chosen from. Recorded so the Builder can list
    # them without holding `connections:manage`, which gates the probe because it
    # dials out to a third party. Null until the connection is next checked.
    last_tools: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB, nullable=True)
    # Which of this member's accounts on one service answers under the service's
    # own tool prefix (`notion`) where a binding reaches all of theirs; the others
    # add their label to it (#2125). False on every row until somebody chooses:
    # without one, the account connected first takes the plain prefix.
    is_default: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )
    # What this row *is*. `mcp` is a remote MCP server an agent gets tools from -
    # every row before triggers existed. `portal` is a third-party grant a trigger
    # portal spends: an OAuth payload, its scopes and, for a polled portal, the
    # position the poller has read to.
    #
    # One table rather than two, deliberately. Everything a portal grant needs is
    # already here and correct - the sealed payload, `granted_scopes`, the
    # refresh-under-lock with its expiry skew, the pending-consent staging, the
    # status columns - and a second table would be a second copy of the part of
    # this product that is hardest to get right. So MCP becomes a *consumer* of
    # this table rather than its owner, which is what the triggers plan called
    # Phase 0. The price is one column and one filter: every MCP-facing read asks
    # for `purpose = 'mcp'`, because a Gmail grant is not a server anybody should
    # be offered to bind an agent to (#1068).
    #
    # `account` is a connected account (#2191): an OAuth grant a virtual
    # terminal's mount signs in as - a person's Google account, or one the
    # organization connected. Its provider is `catalog_key` (`google`), its
    # label the account's address, and a person may hold several.
    purpose: Mapped[str] = mapped_column(String(16), nullable=False, default="mcp", index=True)
    # Which portal a `purpose = 'portal'` row holds the grant for. Null on an MCP row.
    portal_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # The provider's own id for the account this grant is on, where the provider
    # names one and a *delivery* has to be routed back to it. A GitHub App's
    # installation id is the case that needs it: one App has one webhook URL, so
    # the delivery cannot name a trigger and the installation in its payload is
    # the only thing that says whose it is - which means the lookup has to be a
    # query, not a field inside the encrypted grant (#1072). Indexed and
    # deliberately not unique: two organizations could in principle install two
    # different Apps that GitHub numbered the same, and the signature is what
    # settles which grant the delivery belongs to.
    portal_account_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    # Where a polled portal's reader has got to - Gmail's `historyId`, and whatever
    # the next polled portal needs. JSONB rather than a column per provider: the
    # shape is the adapter's business and nothing else reads inside it.
    poll_cursor: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    # When the poller last asked. Read by the claim so one tick's work is spread
    # rather than every connection being polled by whichever worker gets there.
    polled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # How many minutes pass between reads of a polled mailbox. On the grant and not
    # on a trigger: one read of the mailbox serves every trigger and workflow on it,
    # so an interval per trigger would be overruled by a faster neighbour. The allowed
    # values are the CHECK constraint's and `PortalPollIntervalUpdate`'s; the default
    # is the poller's own tick.
    poll_interval_minutes: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )

    name: Mapped[str] = mapped_column(String(64), nullable=False)
    url: Mapped[str] = mapped_column(String(2048), nullable=False)
    auth_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Re-consent can switch provider accounts under the same connection id.
    authorization_generation: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
        nullable=False,
    )
    # Which vault master key sealed this row's secrets - the bearer token and
    # both OAuth payloads. One version per row, so a rotation moves them
    # together and a payload can never be readable while the token beside it is
    # not.
    secret_key_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    allowed_tools: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    # The OAuth scopes actually consented to, when the account was authorized for
    # more than tool-reading. NULL on every existing connection and read only by
    # the trigger-portal webhook path, which registers a hook and so needs a
    # scope the plain tool connection never asked for; the tool path never looks
    # at it, so an ordinary MCP connect is untouched.
    granted_scopes: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Archived is a state apart from `is_enabled`: restoring returns the
    # connection to whichever of on or off it was in when it was put away.
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # `readOnlyHint` is the server's own claim. An isolated run lets a tool it
    # marks run live only on a connection somebody chose to believe it of.
    trust_read_only_hints: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )
    # Whether the server's own `initialize` instructions join the agent's. Off by
    # default: it is text the server's operator wrote, read with the authority of
    # the agent's own instructions, so someone who manages the connection opts in.
    include_instructions: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # Whether a tool's MCP Apps page (SEP-1865) is shown in web chat, and may
    # call this server's tools back through the console. Off by default: the page
    # is the server operator's code, run in the reader's browser, so someone who
    # manages the connection opts in.
    mcp_apps: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )

    send_identity: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )

    mcp_app_domains: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )

    auth_type: Mapped[str] = mapped_column(String(16), nullable=False, default="bearer")
    # CSRF token for an in-flight OAuth authorization redirect; NULL once done.
    oauth_state: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    # Fernet-encrypted JSON: endpoints, client creds, tokens. Written only by a
    # completed flow, so a connection that has this is usable right now.
    oauth_payload: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Same shape, for a consent redirect that is still in flight (endpoints,
    # client creds, PKCE verifier, no tokens). Kept apart from oauth_payload so
    # re-authorizing never destroys credentials that still work.
    oauth_pending_payload: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Result of the most recent connectivity check ("ok" / "error").
    last_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    health_checked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("'1970-01-01 00:00:00+00'::timestamptz"),
    )
    """Health queue clock, independent of OAuth renewal or mailbox polling.

    Epoch means never checked. A non-null clock keeps oldest-first admission
    indexable without mixing authorization activity into probe fairness.
    """
    # When the current outage began: set by the first check or run that found
    # the server not answering, cleared by the first that found it answering
    # again (#2100). Its own column rather than read off `last_status`, which
    # also holds "needs authorization" - an outage is the server, not the grant -
    # and the moment it is set is what makes one outage one notification.
    unreachable_since: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    user: Mapped[User | None] = relationship("User", lazy="joined", foreign_keys=[user_id])

    def __repr__(self) -> str:
        return (
            f"<McpConnection(name={self.name} scope={self.scope} "
            f"url={self.url} enabled={self.is_enabled})>"
        )

    @property
    def usable(self) -> bool:
        """Whether runs, checks and sweeps may use this connection: enabled and not archived."""
        return self.is_enabled and self.archived_at is None

    @property
    def authorization_expired(self) -> bool:
        """Whether the OAuth sweep found this grant past renewal (#2073).

        A grant the provider revoked, or whose refresh token outlived itself,
        still has its payload written, so `account_authorized` cannot see it; the
        sweep's mark is how a person learns before an agent fails on it.
        """
        return (
            self.auth_type == "oauth"
            and self.last_status == "error"
            and self.last_error == AUTHORIZATION_EXPIRED
        )

    @property
    def account_authorized(self) -> bool:
        """Whether this connection's stored credential can be used right now.

        The side-effect-free half of `resolve_auth_headers`, and the single place
        the answer is decided so a run and the rendered list cannot drift (#1443):
        an OAuth or bearer credential is usable once its payload/token is written
        and the master key that sealed it is still configured - the half
        `resolve_auth_headers` finds missing after a `SECRET_KEY` rotation. It
        decrypts and refreshes nothing, so two failures it cannot see are left to
        the run that actually unseals: a ciphertext tampered with under a still
        configured key, and an OAuth grant the provider has revoked or expired past
        its refresh - the sweep marks the latter `last_status="error"` beforehand.
        """
        if self.auth_type in {"oauth", "application", "imap", "odoo"}:
            return self.oauth_payload is not None and is_key_version_available(
                self.secret_key_version
            )
        if self.auth_token is None:
            return self.auth_type != "fields"
        return is_key_version_available(self.secret_key_version)
