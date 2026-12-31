"""Organization, OrganizationMember and Invitation models (PostgreSQL async)."""

import enum
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import JsonValue
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func, text

from app.core.permissions import CUSTOM_ROLE, OrgRoleName, RoleGrants, parse_role_perms
from app.db.base import Base, TimestampMixin
from app.db.models.custom_role import CustomRole

# Roles live in the permission catalog, which is what actually decides what a
# role can do; re-declaring them here would let the two lists drift.
OrgRole = OrgRoleName


class MembershipSource(enum.StrEnum):
    """Who maintains a membership: an administrator, the directory sync, or the Discord sync.

    Each sync only ever rewrites or removes rows it created itself. A membership
    an administrator made - by invitation, or by changing a role a sync had set -
    is theirs, and a later sign-in or Discord turn leaves it alone (#1773, #2569).
    The two syncs are separate sources so neither removes what the other placed:
    a sign-in drops every directory row its groups no longer name, and would
    otherwise drop the Discord ones with them.
    """

    MANUAL = "manual"
    DIRECTORY = "directory"
    DISCORD = "discord"


MembershipSourceLiteral = Literal["manual", "directory", "discord"]

OnboardingStep = Literal[
    "preferences.language",
    "preferences.appearance",
    "admin.workspace",
    "admin.identity",
    "admin.profile",
    "admin.context",
    "admin.subscriptions",
    "admin.models",
    "admin.tools",
    "admin.team",
    "admin.deployment",
    "admin.organization",
    "admin.task",
    "member.welcome",
    "member.profile",
    "member.context",
    "member.subscriptions",
    "member.models",
    "member.tools",
    "member.task",
]
OrganizationOnboardingStep = Literal[
    "admin.workspace",
    "admin.identity",
    "admin.models",
    "admin.tools",
    "admin.team",
    "admin.organization",
]
# When the nightly look runs: at a fixed hour, or before the person's working hours (#2301).
ProactiveTiming = Literal["fixed", "before_work"]
"""The stored sources, as a type a schema can be written in.

Declared beside the CHECK constraints that make it true, the way
`GrantLevelLiteral` is, so a response model promising two values is typed from
the same place the database enforces them.
"""


class InvitationStatus(enum.StrEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    EXPIRED = "expired"
    REVOKED = "revoked"


class Organization(Base, TimestampMixin):
    """Organization - the primary multi-tenant unit. Every user gets a Personal org on signup."""

    __tablename__ = "organizations"

    require_mfa: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )

    onboarding_completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    onboarding_current_step: Mapped[OrganizationOnboardingStep | None] = mapped_column(String(64))
    onboarding_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    monetary_terms: Mapped[dict[str, JsonValue]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'")
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    slug: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    is_personal: Mapped[bool] = mapped_column(nullable=False, default=False, index=True)
    avatar_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Default-avatar colour slot 1..10 (`--avatar-*` ramp); null = auto from the id.
    avatar_color: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    created_by_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    # The ceiling on everything this organization's agents spend in a calendar
    # month. `None` is no ceiling. A new organization starts at the deployment's
    # `DEFAULT_ORG_MONTHLY_BUDGET_USD` ($100 unless configured otherwise), so it
    # is not one runaway agent away from a surprise bill; a deployment that would
    # rather start uncapped sets that default to nothing, and any organization
    # can be cleared back to `None` afterwards.
    #
    # Numeric to the same scale as `agent_runs.cost_usd`: the cap is compared
    # against a sum of those, and a float would drift against the total the
    # Activity page shows.
    currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    reporting_quote: Mapped[dict[str, JsonValue]] = mapped_column(
        JSONB,
        nullable=False,
        default=lambda: {"currency": "USD", "units_per_usd": "1"},
        server_default=text('\'{"currency":"USD","units_per_usd":"1"}\''),
    )
    monthly_budget_usd: Mapped[Decimal | None] = mapped_column(Numeric(38, 6), nullable=True)

    # What the platform may spend on each person in a calendar month on work it
    # does on its own initiative - noticing a repeated request, writing their
    # first messages (#2301). Per person, so one busy member cannot use up
    # everybody's. Zero switches that work off; it is inside `monthly_budget_usd`,
    # never beside it.
    proactive_limit_usd: Mapped[Decimal] = mapped_column(
        Numeric(38, 6), nullable=False, default=Decimal("1"), server_default=text("1")
    )
    # Whether that work happens at all. On for a new organization (#3959): the
    # morning briefing is counts and spends nothing, and the work that does
    # spend - suggestions from conversations - waits for a model somebody
    # chooses, the briefing telling whoever may choose it once a day.
    proactive_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    # The model it runs on - chosen, never defaulted: until there is one nothing
    # that calls a model runs, and a profile deleted later switches it off.
    proactive_model_profile_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("model_profiles.id", ondelete="SET NULL"),
        nullable=True,
    )
    # When each person's nightly look runs, in their own time zone: on these ISO
    # weekdays, at `proactive_hour`, or - `before_work` - an hour before the
    # working hours their profile states, falling back to `proactive_hour`.
    proactive_days: Mapped[list[int]] = mapped_column(
        JSONB, nullable=False, default=lambda: [1, 2, 3, 4, 5], server_default=text("'[1,2,3,4,5]'")
    )
    proactive_hour: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=5, server_default=text("5")
    )
    proactive_timing: Mapped[ProactiveTiming] = mapped_column(
        String(16), nullable=False, default="fixed", server_default=text("'fixed'")
    )
    # Whether people may point the look at their own connections (`Watch`), and
    # how often a watch may be read at most. A watch runs on its agent's model and
    # shares the nightly look's limit per person.
    proactive_watches_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    proactive_watch_min_minutes: Mapped[int] = mapped_column(
        Integer, nullable=False, default=60, server_default=text("60")
    )
    # A new member's direct message in the organization's chat apps, and the
    # words it says - null for the built-in greeting in their language.
    welcome_dm_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    welcome_dm_text: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Whether a permitted chat user may choose standing consent for gated tools.
    # New organizations allow the choice; the conversation must still opt in.
    chat_may_waive_approvals: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    # What reads the text out of a document attached to a chat here: `builtin`
    # (PyMuPDF and the format readers), `connection` (the document parser named
    # below - a Docling Serve, a vision model or a Markdown server) or `none` (the
    # file only: an agent with a workspace reads it itself). An agent may choose
    # otherwise in its spec (`attachment_reader`). Not a CHECK pairing it with the
    # connection: deleting the connection nulls the id, and the reader then refuses
    # by name rather than the delete failing.
    attachment_reader: Mapped[str] = mapped_column(
        String(16), nullable=False, default="builtin", server_default="builtin"
    )
    attachment_reader_connection_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("service_connections.id", ondelete="SET NULL"),
        nullable=True,
    )
    # How many agents may take part in one console chat: the one it started with
    # and every one brought in with `@` since.
    max_agents_per_chat: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=6, server_default="6"
    )

    # Whether a routine's creator may let it follow its agent's future access
    # without a new review (`docs/design/routine-access.md`). On by default: a
    # routine that stops for review whenever its agent gains a tool is one people
    # abandon. Choosing it per routine still takes `approvals:decide`, and an
    # organization that wants every change seen turns it off.
    routines_may_trust_agent: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )

    # Whether a member may answer the approval of a call that acts through their own
    # MCP account. Off, such a call waits for `approvals:decide` like any other.
    members_approve_own_accounts: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )

    # Off is enforced by the service that would start each model-backed run, not
    # by the client; deterministic checks and people's verdicts stay available.
    ai_assistance_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # What new judges grade on. Unset, a new judge takes a model that costs more
    # than the agent's it grades, so the grader is not the weaker of the two.
    grading_model_profile_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("model_profiles.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Whether a page's data may reach anonymous visitors of its public link or its
    # embeds (#1975). Off until an Owner or Admin allows it, and a kill switch: off
    # again hides the data at the next load and leaves each page's own consent alone.
    public_agenticos_attribution: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    rooms_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    public_live_data: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )

    # A pair from the speech-to-text catalog, both or neither, and the default an
    # agent or a channel bot inherits (#1797). Whether `/chat` dictation uses it
    # is each agent's switch; without one the browser transcribes.
    text_to_speech: Mapped[dict[str, str | bool | None] | None] = mapped_column(
        JSONB, nullable=True
    )
    speech_to_text_provider: Mapped[str | None] = mapped_column(String(32), nullable=True)
    speech_to_text_model: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # The vault key the pair above is sent with: an org-visible `api_key` whose
    # purpose is the provider, because the platform spends it for everybody.
    # Named, never looked up - with two keys for one provider, guessing which
    # one pays is a bill nobody chose. SET NULL on delete, so a deleted key
    # reads as "choose a key" rather than taking the organization with it.
    # `use_alter`, because `organization_secrets` points back at this table:
    # `create_all` and `drop_all` cannot order a cycle and add this constraint
    # after both tables exist instead.
    speech_to_text_secret_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organization_secrets.id", ondelete="SET NULL", use_alter=True),
        nullable=True,
    )
    # A self-hosted transcription server, named in place of the key when the pair's
    # provider is one reached through a `speech` service connection
    # (`openai_compatible`): the connection holds the address and, if the server
    # wants one, the key. Never set beside `speech_to_text_secret_id`. SET NULL on
    # delete, so a removed server reads as "choose a server" rather than a pair
    # sent nowhere.
    speech_to_text_service_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("service_connections.id", ondelete="SET NULL"),
        nullable=True,
    )
    # ISO-639-1, or NULL to let the engine detect it.
    speech_to_text_language: Mapped[str | None] = mapped_column(String(8), nullable=True)
    # The composer stops a recording here; the server's byte cap derives from it.
    dictation_max_seconds: Mapped[int] = mapped_column(
        Integer, nullable=False, default=300, server_default="300"
    )

    # How long this organization's data lives, per class, in days. `None` on the
    # column means it has never had an opinion and takes the deployment's
    # defaults; a class absent from the mapping means the same for that class
    # alone, and a class present with `null` means "keep for ever" deliberately -
    # which is why this is a mapping with holes rather than six columns (#1420).
    #
    # The number here is what the organization *asked for*. What actually sweeps
    # is `app/core/retention.py`'s resolution of it against the deployment's
    # defaults, its ceiling and the audit floor, and no other place resolves it.
    onboarding_reminders: Mapped[dict[str, bool | int | None] | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )

    member_setup: Mapped[dict[str, JsonValue] | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )

    mcp_field_templates: Mapped[dict[str, JsonValue] | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )

    console_role_defaults: Mapped[dict[str, JsonValue] | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )
    console_notices: Mapped[dict[str, JsonValue] | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )

    chat_cost_visibility: Mapped[str | None] = mapped_column(String(24), nullable=True)
    """Null inherits everyone; affects disclosure in chat, never the spend ledger."""

    chat_home_defaults: Mapped[dict[str, bool | None] | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )

    retention_days: Mapped[dict[str, int | None] | None] = mapped_column(JSONB, nullable=True)

    members: Mapped[list[OrganizationMember]] = relationship(
        "OrganizationMember",
        back_populates="organization",
        cascade="all, delete-orphan",
    )
    invitations: Mapped[list[Invitation]] = relationship(
        "Invitation",
        back_populates="organization",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        CheckConstraint(
            "onboarding_current_step IS NULL OR onboarding_current_step IN ('admin.workspace', 'admin.identity', 'admin.models', 'admin.tools', 'admin.team', 'admin.organization')",
            name="onboarding_step",
        ),
        CheckConstraint(
            "chat_cost_visibility IS NULL OR chat_cost_visibility IN ('everyone', 'spend_privileged', 'nobody')",
            name="ck_organization_chat_cost_visibility",
        ),
        CheckConstraint(
            "attachment_reader IN ('builtin', 'connection', 'none')",
            name="attachment_reader",
        ),
        # Zero is not a tighter cap, it is an organization whose agents can never
        # answer - and it is one keystroke away from the number somebody meant to
        # type. The same constraint guards `agent_exposures`.
        CheckConstraint(
            "monthly_budget_usd IS NULL OR monthly_budget_usd > 0",
            name="ck_organization_budget_positive",
        ),
        CheckConstraint("proactive_limit_usd >= 0", name="ck_organization_proactive_limit"),
        CheckConstraint("proactive_hour BETWEEN 0 AND 23", name="ck_organization_proactive_hour"),
        CheckConstraint(
            "proactive_watch_min_minutes >= 15", name="ck_organization_watch_min_minutes"
        ),
        CheckConstraint(
            "proactive_timing IN ('fixed', 'before_work')",
            name="ck_organization_proactive_timing",
        ),
        CheckConstraint(
            "(speech_to_text_provider IS NULL) = (speech_to_text_model IS NULL)",
            name="ck_organization_speech_pair",
        ),
        CheckConstraint(
            "dictation_max_seconds BETWEEN 10 AND 600",
            name="ck_organization_dictation_max_seconds",
        ),
        # A key belongs to the pair beside it; with no pair it would be a key
        # for nothing, carried over to whichever provider is chosen next.
        CheckConstraint(
            "speech_to_text_secret_id IS NULL OR speech_to_text_provider IS NOT NULL",
            name="ck_organization_speech_key_needs_pair",
        ),
        # A server is the pair's endpoint in place of a vendor key, never beside one.
        CheckConstraint(
            "speech_to_text_service_id IS NULL OR "
            "(speech_to_text_provider IS NOT NULL AND speech_to_text_secret_id IS NULL)",
            name="ck_organization_speech_service_needs_pair",
        ),
    )

    def __repr__(self) -> str:
        return f"<Organization(id={self.id}, slug={self.slug}, personal={self.is_personal})>"


class OrganizationMember(Base):
    """Membership of a User in an Organization with a role."""

    __tablename__ = "organization_members"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role: Mapped[str] = mapped_column(String(20), nullable=False, default=OrgRole.MEMBER.value)
    # Set exactly when `role` is `custom`. RESTRICT: a custom role cannot be
    # deleted while somebody holds it.
    custom_role_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("custom_roles.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    # Joined, so the role's permissions arrive with every membership read: an
    # edit to the role reaches the member's next request, with no second query.
    custom_role: Mapped[CustomRole | None] = relationship(CustomRole, lazy="joined")
    # SET NULL, not the default NO ACTION: who invited a member is audit context
    # that should outlive the inviter, and a NO-ACTION reference blocked deleting
    # anyone who had ever invited another member (#1110). Matches how the
    # secret/KB attribution FKs already null on the referenced user's deletion.
    invited_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    joined_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    source: Mapped[MembershipSourceLiteral] = mapped_column(
        String(16),
        nullable=False,
        default=MembershipSource.MANUAL.value,
        server_default=MembershipSource.MANUAL.value,
    )
    onboarding_goal: Mapped[Literal["meeting", "document", "compare"] | None] = mapped_column(
        String(16), nullable=True
    )
    onboarding_dismissed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    briefed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    """When the person's last morning briefing went out here; the next one covers what came after."""
    onboarding_completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    onboarding_current_step: Mapped[OnboardingStep | None] = mapped_column(
        String(64), nullable=True
    )
    onboarding_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # The first messages an empty chat with the starter agent offers this person
    # here, written in the background from what they did in this organization -
    # so on the membership, never the account, which every organization reads.
    # Null until the first look, which the agent's own starters stand in for.
    onboarding_reminders: Mapped[dict[str, bool | int | None] | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )

    console_preferences: Mapped[dict[str, JsonValue] | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )

    chat_costs_visible: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    """Personal display preference, bounded by the organization and deployment."""

    chat_home_preferences: Mapped[dict[str, bool | None] | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )

    personal_starters: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    personal_starters_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    organization: Mapped[Organization] = relationship("Organization", back_populates="members")

    __table_args__ = (
        UniqueConstraint("organization_id", "user_id", name="uq_org_member"),
        CheckConstraint(
            "onboarding_goal IS NULL OR onboarding_goal IN ('meeting', 'document', 'compare')",
            name="ck_org_member_onboarding_goal",
        ),
        CheckConstraint(
            "onboarding_current_step IS NULL OR onboarding_current_step IN ('preferences.language', 'preferences.appearance', 'admin.workspace', 'admin.identity', 'admin.profile', 'admin.context', 'admin.subscriptions', 'admin.models', 'admin.tools', 'admin.team', 'admin.deployment', 'admin.organization', 'admin.task', 'member.welcome', 'member.profile', 'member.context', 'member.subscriptions', 'member.models', 'member.tools', 'member.task')",
            name="ck_org_member_onboarding_step",
        ),
        Index("ix_org_member_org_role", "organization_id", "role"),
        CheckConstraint(
            "source IN ('manual', 'directory', 'discord')", name="ck_org_member_source"
        ),
        CheckConstraint(
            "(role = 'custom') = (custom_role_id IS NOT NULL)",
            name="ck_org_member_custom_role",
        ),
    )

    @property
    def role_perms(self) -> RoleGrants | None:
        """The custom role's permissions for :class:`~app.services.authz.types.Principal`, or None for a built-in role."""
        if self.role != CUSTOM_ROLE:
            return None
        return custom_role_grants(self.role, self.custom_role)

    def __repr__(self) -> str:
        return f"<OrganizationMember(org={self.organization_id}, user={self.user_id}, role={self.role})>"


class Invitation(Base):
    """Email invitation to join an Organization."""

    __tablename__ = "invitations"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Null makes this a *link* rather than an email invitation: one row that
    # anybody holding the token can accept, which is how a team gets onboarded
    # from a Slack message instead of twenty individual sends. Everything else
    # about it - role, expiry, revocation, the accept path - is identical, which
    # is exactly why it is the same table and not a second one.
    email: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    role: Mapped[str] = mapped_column(String(20), nullable=False, default=OrgRole.MEMBER.value)
    # Set exactly when `role` is `custom`; RESTRICT keeps a role being handed out.
    custom_role_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("custom_roles.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    custom_role: Mapped[CustomRole | None] = relationship(CustomRole, lazy="joined")
    # How many people a link admits. Null is unlimited; an email invitation
    # ignores it, because an address is its own limit of one.
    max_uses: Mapped[int | None] = mapped_column(Integer, nullable=True)
    used_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # The addresses that registered through this link and have not joined yet, so
    # its remaining capacity is `max_uses - (used_count + len(reserved_emails))`.
    # Acceptance needs a session and registration does not, so counting only
    # `used_count` let one `max_uses=1` link admit an unbounded number of
    # registrations on an `invite_only` deployment. Accepting moves an address from
    # here into the count, which conserves the capacity somebody registering spent.
    reserved_emails: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    # Optional guard on a link: only addresses at this domain may accept. A link
    # posted in a channel is a link that can be forwarded, and "anyone with the
    # URL" is a different risk from "anyone at our company".
    email_domain: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Nullable and SET NULL: the inviter is audit context that outlives them, and
    # a NOT NULL / NO-ACTION reference made an invitation authored by a user an
    # absolute bar on deleting that user (#1110). Set on every create, null only
    # once the inviter is gone.
    invited_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    token: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=InvitationStatus.PENDING.value,
        index=True,
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    accepted_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    organization: Mapped[Organization] = relationship("Organization", back_populates="invitations")

    __table_args__ = (
        Index(
            "uq_pending_invitation",
            "organization_id",
            "email",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
        # A link invitation (no email) admits `max_uses` people, and zero admits
        # nobody - a link that looks issued and refuses everyone who opens it. Null
        # stays unlimited. Only links are constrained: an email invitation is for
        # one person and carries no cap at all.
        #
        # This lived only in the migration chain until the chain was collapsed, so
        # a schema built from the models would have dropped it - which is what the
        # schema diff in `0001_baseline` was for.
        CheckConstraint(
            "email IS NOT NULL OR max_uses IS NULL OR max_uses > 0",
            name="ck_invitation_max_uses_positive",
        ),
        CheckConstraint(
            "(role = 'custom') = (custom_role_id IS NOT NULL)",
            name="ck_invitation_custom_role",
        ),
    )

    def __repr__(self) -> str:
        return f"<Invitation(org={self.organization_id}, email={self.email}, status={self.status})>"


def custom_role_grants(role: str, custom_role: CustomRole | None) -> RoleGrants | None:
    """A custom role's permissions as :class:`~app.services.authz.types.Principal` carries them.

    None for a built-in role. A `custom` role whose row did not load yields no
    grants at all, so a context built from it holds nothing.
    """
    if role != CUSTOM_ROLE:
        return None
    if custom_role is None:
        return ()
    return tuple(sorted(parse_role_perms(custom_role.permissions).items()))
