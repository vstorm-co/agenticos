"""Schemas for user-configured MCP server connections."""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import (
    ConfigDict,
    Field,
    SecretStr,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.core.secret_kinds import CredentialStr
from app.db.models.mcp_connection import McpConnection
from app.schemas.base import BaseSchema, TimestampSchema
from app.schemas.mcp_app import McpAppDomain
from app.schemas.resource_grant import AudienceChoice
from app.schemas.resource_usage import AgentUsage

# Slug-style names: lowercase letters, digits, hyphens. The name doubles as
# the tool prefix in the agent (sanitized to snake_case), so keep it tight.
NAME_PATTERN = r"^[a-z0-9][a-z0-9-]{0,31}$"

PERSONAL_HEADER_PATTERN = r"^[Xx]-[A-Za-z0-9]+(?:-[A-Za-z0-9]+)+$"

MAX_ALLOWED_TOOLS = 100


class McpToolRead(BaseSchema):
    name: str
    description: str
    # The JSON Schema of the tool's arguments, when the server's was small
    # enough to keep. Absent from a list recorded before it was kept.
    input_schema: dict[str, Any] | None = None
    read_only_hint: bool | None = Field(
        default=None, description="Explicit server readOnlyHint; null means no recorded declaration"
    )
    read_only: bool = Field(
        default=False,
        description="The server marks it readOnlyHint; anything else is treated as a write",
    )


class McpPersonalField(BaseSchema):
    """Public catalog metadata. Only these application-specific headers may be mapped."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern=r"^[A-Z][A-Z0-9_]{0,47}$")
    label: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=240)
    type: Literal["text", "password"] = "password"
    sensitive: bool = True
    required: bool = True
    header: Annotated[
        str,
        StringConstraints(strip_whitespace=False, max_length=80, pattern=PERSONAL_HEADER_PATTERN),
    ]

    @field_validator("header", mode="before")
    @classmethod
    def strip_header_spaces(cls, header: object) -> object:
        # Keep legacy space padding without stripping control characters before validation.
        return header.strip(" ") if isinstance(header, str) else header

    @field_validator("header")
    @classmethod
    def reject_reserved_header(cls, header: str) -> str:
        name = header.lower()
        if name in {"x-real-ip", "x-method-override"} or name.startswith(
            (
                "x-forwarded-",
                "x-original-",
                "x-rewrite-",
                "x-http-method",
                "x-accel-",
                "x-envoy-",
                # The platform's own, such as the signed member assertion (#4267): a
                # value a member typed must never arrive under that name.
                "x-agenticos-",
            )
        ):
            raise ValueError("Routing, request-control and platform headers cannot be mapped")
        return header


class McpFieldTemplate(BaseSchema):
    """Public metadata only. Each person provides the values in their connection."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=240)
    url: str = Field(max_length=2048, pattern=r"^https://[^?#@]+$")
    personal_fields: tuple[McpPersonalField, ...] = Field(min_length=1, max_length=12)


class StoredMcpTemplate(McpFieldTemplate):
    grant: UUID


class McpFieldTemplateRead(McpFieldTemplate):
    key: str
    field_revision: str


class McpPersonalValues(BaseSchema):
    """Replace the entire set atomically, against the definition the member inspected."""

    field_revision: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    auth_fields: dict[str, SecretStr] | None = Field(default=None, max_length=12, repr=False)


class McpConnectionCreate(McpPersonalValues):
    name: str = Field(..., min_length=1, max_length=32, pattern=NAME_PATTERN)
    url: str = Field(..., min_length=1, max_length=2048)
    # Sent as "Authorization: Bearer <token>" to the MCP server.
    auth_token: str | None = Field(default=None, max_length=4096)
    # None = expose every tool the server offers.
    allowed_tools: list[str] | None = Field(default=None, max_length=MAX_ALLOWED_TOOLS)
    is_enabled: bool = True
    label: str | None = Field(
        default=None,
        max_length=64,
        description=(
            "What a person reads. `name` is the tool prefix and is constrained "
            "to what a tool name can carry, which makes it a poor label for two "
            "accounts on one service. Optional; the slug is shown when it is absent."
        ),
    )
    catalog_key: str | None = Field(
        default=None,
        max_length=255,
        description=(
            "Which server in the catalog or the registry mirror this is an "
            "account on. It is what a binding matches against when it asks to "
            "speak as the member's own account, so a connection created without "
            "one can never be substituted for the organization's."
        ),
    )


class McpConnectionUpdate(McpPersonalValues):
    name: str | None = Field(default=None, min_length=1, max_length=32, pattern=NAME_PATTERN)
    url: str | None = Field(default=None, min_length=1, max_length=2048)
    # None = leave unchanged; "" = clear the stored token.
    auth_token: str | None = Field(default=None, max_length=4096)
    allowed_tools: list[str] | None = Field(default=None, max_length=MAX_ALLOWED_TOOLS)
    # Explicit marker to reset allowed_tools back to "all tools" (since None
    # in a PATCH body is indistinguishable from "not provided").
    clear_allowed_tools: bool = False
    is_enabled: bool | None = None
    include_instructions: bool | None = Field(
        default=None,
        description=(
            "Add the server's own `initialize` instructions to the agent's. Off by "
            "default: they are the server operator's text, read as the agent's own."
        ),
    )
    mcp_app_domains: list[McpAppDomain] | None = Field(
        default=None,
        max_length=32,
        description="Approved external HTTPS origins for MCP Apps; empty denies all.",
    )
    mcp_apps: bool | None = Field(
        default=None,
        description=(
            "Show the page a tool of this server comes with (MCP Apps) under the answer "
            "in web chat, and let it call the server's tools through the console. Off "
            "by default: the page is the server operator's code."
        ),
    )
    label: str | None = Field(
        default=None,
        max_length=64,
        description=(
            'What a person reads, beside the slug the model does. `""` clears '
            "it, which is how a connection goes back to showing its name; `null` "
            "leaves it unchanged, as everywhere in a PATCH body."
        ),
    )
    is_default: bool | None = Field(
        default=None,
        description=(
            "Answer under the service's own tool prefix, where an agent bound to "
            "the member's own account reaches several of theirs on this service; "
            "the others add their label to it. Setting it clears the flag on the "
            "others (#1342, #2125)."
        ),
    )


class McpConnectionRead(TimestampSchema, BaseSchema):
    id: UUID
    name: str
    url: str
    # The token itself never leaves the backend.
    has_auth_token: bool
    allowed_tools: list[str] | None
    is_enabled: bool
    include_instructions: bool = False
    mcp_apps: bool = False
    send_identity: bool = False
    mcp_app_domains: list[str] = Field(default_factory=list)
    # "bearer" or "oauth".
    auth_type: str
    # OAuth connection that has completed the consent flow (has usable tokens).
    # False for a bearer connection or an OAuth connection still awaiting consent.
    oauth_authorized: bool
    # Whether the stored credential can be used right now, decided server-side so
    # a run and this rendered row cannot drift (#1443). False for an OAuth
    # connection awaiting consent or a bearer token the deployment can no longer
    # unseal after a key rotation; a client reads this rather than re-deriving it.
    authorized: bool
    # The OAuth scopes the account consented to, so a caller can tell whether a
    # connection carries a scope a feature needs (a trigger portal's webhook-admin
    # scope). Scope names describe breadth, not a credential, so they are safe to
    # show; null on a bearer connection or one not yet authorized.
    granted_scopes: list[str] | None = None
    last_status: str | None
    last_error: str | None
    last_checked_at: datetime | None
    # Who sees and binds an organization connection: `org`, or `private` - its
    # creator and the groups and people it was shared with (#2072). A personal
    # connection is only ever its owner's, whatever this says.
    visibility: str = "org"
    # Which catalog entry this points at, where it was connected from one. On
    # the personal read as well as the organization's, because it is what says a
    # member's Notion and the organization's are the same service - the join the
    # substitution is made on.
    catalog_key: str | None = None
    # What a person reads, where somebody set one. Null is not a gap to fill in:
    # the slug is what the connection was always shown as.
    label: str | None = None
    # Every tool the server offered when it was last reached, so a Builder can
    # list them without holding the permission the probe needs. Null means
    # nothing has asked yet, which is not the same as "offers none".
    last_tools: list[McpToolRead] | None = None
    # Whether an agent speaking as this member uses this account. Only ever true
    # for one of their connections per service.
    is_default: bool = False
    trust_read_only_hints: bool = False
    # Set while the connection is archived: kept whole, used by nothing.
    archived_at: datetime | None = None
    # The agents binding an organization connection that the reader may see
    # (#2072). Null where the listing did not ask, which is not "none".
    used_by: list[AgentUsage] | None = None

    @classmethod
    def from_model(cls, connection: McpConnection) -> McpConnectionRead:
        # Authorized once the live payload is written, which happens only after
        # a successful token exchange - this avoids decrypting it just to render
        # the list. A pending re-authorization lives in oauth_pending_payload
        # and must not flip a working connection back to "not connected".
        oauth_authorized = connection.auth_type == "oauth" and connection.oauth_payload is not None
        return cls(
            id=connection.id,
            name=connection.name,
            url=connection.url,
            has_auth_token=connection.auth_token is not None,
            allowed_tools=connection.allowed_tools,
            is_enabled=connection.is_enabled,
            include_instructions=connection.include_instructions,
            mcp_apps=connection.mcp_apps,
            send_identity=bool(connection.send_identity),
            mcp_app_domains=connection.mcp_app_domains,
            auth_type=connection.auth_type,
            oauth_authorized=oauth_authorized,
            # An expired grant reads as one to authorize again, on the list and in
            # the Builder, rather than as a server that stopped answering (#2073).
            authorized=connection.account_authorized and not connection.authorization_expired,
            granted_scopes=connection.granted_scopes,
            last_status=connection.last_status,
            last_error=connection.last_error,
            last_checked_at=connection.last_checked_at,
            catalog_key=connection.catalog_key,
            label=connection.label,
            last_tools=(
                None
                if connection.last_tools is None
                else [McpToolRead.model_validate(tool) for tool in connection.last_tools]
            ),
            is_default=connection.is_default,
            trust_read_only_hints=connection.trust_read_only_hints,
            archived_at=connection.archived_at,
            created_at=connection.created_at,
            updated_at=connection.updated_at,
        )


class McpConnectionRestored(McpConnectionRead):
    """A connection just restored, with what its one check after the restore found."""

    needs_reconnect: bool = Field(
        default=False,
        description=(
            "The check after the restore could not reach the server with its stored "
            "credential, so somebody connects it again before an agent can use it"
        ),
    )


class McpConnectionArchiveImpact(BaseSchema):
    """What archiving a connection reaches, read before somebody confirms."""

    agents: list[AgentUsage] = Field(
        description=(
            "Live agents whose draft or a served version binds it, or whose environment tests "
            "against it, that the caller may see"
        )
    )
    hidden_agents: int = Field(description="Other live agents binding it, counted, not named")
    routines: int = Field(
        description="Active routines whose webhook this connection registered; they stop firing"
    )
    watches: int = Field(description="Active watches reading this connection; they pause")
    workflows: int = Field(
        description="Published workflows with an MCP call step on it; those steps fail"
    )


class McpConnectionList(BaseSchema):
    items: list[McpConnectionRead]
    total: int


class McpConnectionUsable(BaseSchema):
    """An organization connection as a workflow editor picks it (`mcp.call`).

    A narrow projection, not `McpConnectionRead`: choosing a server and a tool
    needs the name, what it offers and whether it is on - never where it points,
    how it authenticates, what it consented to or why it last failed. Those stay
    behind `mcp:manage`.
    """

    id: UUID
    name: str
    label: str | None = None
    catalog_key: str | None = None
    is_enabled: bool
    allowed_tools: list[str] | None = None
    # Null means nothing has tested the server yet, which is not "offers none".
    last_tools: list[McpToolRead] | None = None
    last_checked_at: datetime | None = None

    @classmethod
    def from_model(cls, connection: McpConnection) -> McpConnectionUsable:
        return cls(
            id=connection.id,
            name=connection.name,
            label=connection.label,
            catalog_key=connection.catalog_key,
            is_enabled=connection.is_enabled,
            allowed_tools=connection.allowed_tools,
            last_tools=(
                None
                if connection.last_tools is None
                else [McpToolRead(**tool) for tool in connection.last_tools]
            ),
            last_checked_at=connection.last_checked_at,
        )


class McpConnectionUsableList(BaseSchema):
    items: list[McpConnectionUsable]
    total: int


class OrgMcpConnectionCreate(AudienceChoice):
    """A server the organization connects, not one person.

    Everyone who manages MCP servers sees and binds it, unless it is narrowed to
    groups or people (#2072): then they alone, and whoever created it, do.

    No OAuth field, and that is deliberate rather than unfinished: an OAuth
    grant is obtained by one human at a consent screen, and storing it as the
    organization's would attribute one member's access to everybody and revoke
    every agent's reach the day that member's account is closed. Organization
    connections take a service credential, which is a thing an organization can
    actually own.
    """

    name: str = Field(..., min_length=1, max_length=32, pattern=NAME_PATTERN)
    url: str = Field(..., min_length=1, max_length=2048)
    # Sealed for this organization before it is stored, and never read back.
    auth_token: str | None = Field(default=None, max_length=4096)
    allowed_tools: list[str] | None = Field(default=None, max_length=MAX_ALLOWED_TOOLS)
    is_enabled: bool = True
    label: str | None = Field(
        default=None,
        max_length=64,
        description=(
            "What a person reads. `name` is the tool prefix and is constrained "
            "to what a tool name can carry, which makes it a poor label for two "
            "accounts on one service. Optional; the slug is shown when it is absent."
        ),
    )
    # Which catalog entry this came from, when it did not come from a raw URL.
    catalog_key: str | None = Field(default=None, max_length=64)


class OrgMcpConnectionUpdate(BaseSchema):
    name: str | None = Field(default=None, min_length=1, max_length=32, pattern=NAME_PATTERN)
    url: str | None = Field(default=None, min_length=1, max_length=2048)
    # None = leave unchanged; "" = clear the stored token.
    auth_token: str | None = Field(default=None, max_length=4096)
    allowed_tools: list[str] | None = Field(default=None, max_length=MAX_ALLOWED_TOOLS)
    clear_allowed_tools: bool = False
    is_enabled: bool | None = None
    trust_read_only_hints: bool | None = Field(
        default=None,
        description=(
            "Let an isolated run (an eval) call a tool this server marks "
            "`readOnlyHint` live. The hint is the server's own claim; off, every "
            "tool of this connection without a test connection is held instead."
        ),
    )
    include_instructions: bool | None = Field(
        default=None,
        description=(
            "Add the server's own `initialize` instructions to the agent's. Off by "
            "default: they are the server operator's text, read as the agent's own."
        ),
    )
    mcp_app_domains: list[McpAppDomain] | None = Field(
        default=None,
        max_length=32,
        description="Approved external HTTPS origins for MCP Apps; empty denies all.",
    )
    mcp_apps: bool | None = Field(
        default=None,
        description=(
            "Show the page a tool of this server comes with (MCP Apps) under the answer "
            "in web chat, and let it call the server's tools through the console. Off "
            "by default: the page is the server operator's code."
        ),
    )
    send_identity: bool | None = Field(
        default=None,
        description="Send a signed member assertion to this HTTPS Streamable HTTP or SSE server.",
    )
    send_identity_endpoint: str | None = Field(
        default=None,
        min_length=1,
        max_length=2048,
        description=(
            "The endpoint the administrator reviewed when changing member identity "
            "sharing. Required with `send_identity`; the change is refused with a "
            "conflict when the connection's endpoint (after this patch) differs."
        ),
    )
    label: str | None = Field(
        default=None,
        max_length=64,
        description=(
            'What a person reads, beside the slug the model does. `""` clears '
            "it, which is how a connection goes back to showing its name; `null` "
            "leaves it unchanged, as everywhere in a PATCH body."
        ),
    )


class OrgMcpConnectionList(BaseSchema):
    """An organization's connections.

    Its own list rather than `McpConnectionList` because the two are different
    collections behind different permissions; the *rows* are the same shape, and
    were only ever a subclass to add `catalog_key` - which every connection has
    now that the substitution joins a member's account to the organization's on
    it (#1342).
    """

    items: list[McpConnectionRead]
    total: int


class McpToolCallRead(BaseSchema):
    """One call an agent made to an organization MCP server's tool (#2072).

    The tool by its own name, the agent and run that called it, and how it went.
    Never the arguments or the result: those belong to the conversation.
    """

    tool: str
    status: str
    started_at: datetime
    duration_ms: int | None = None
    agent_id: UUID | None = None
    agent_name: str | None = None
    run_id: UUID | None = None


class McpToolCallList(BaseSchema):
    items: list[McpToolCallRead]
    total: int


class McpConnectionTestResult(BaseSchema):
    ok: bool
    error: str | None = None
    tools: list[McpToolRead] = []


class McpSignInProbe(BaseSchema):
    """Ask whether a server added by its address lets people sign in (#2073)."""

    url: str = Field(..., min_length=1, max_length=2048)


class McpSignInProbeResult(BaseSchema):
    """What the server's OAuth discovery answered, in the two facts a form needs."""

    sign_in: bool = Field(
        description="Whether the server publishes OAuth metadata, so Connect can open its sign-in"
    )
    organization_client_available: bool = False
    registers_clients: bool = Field(
        description=(
            "Whether it registers this app itself (RFC 7591). Without it, a client id and "
            "secret created at the provider are needed."
        )
    )


class McpOAuthStart(BaseSchema):
    """Begin the OAuth flow for a server (catalog or custom)."""

    name: str = Field(..., min_length=1, max_length=32, pattern=NAME_PATTERN)
    url: str = Field(..., min_length=1, max_length=2048)
    # A client the operator registered at the provider by hand. Most MCP servers
    # register this app dynamically (RFC 7591) and these stay empty; HubSpot's
    # remote server publishes no `registration_endpoint` and hands out client
    # credentials only through an "MCP auth app" created in the account, so the
    # flow needs a way to be told them. The secret is sealed into the pending
    # payload with the rest of the flow state and never read back over the API.
    client_id: str | None = Field(default=None, min_length=1, max_length=512)
    client_secret: CredentialStr | None = Field(default=None, max_length=4096)
    label: str | None = Field(
        default=None,
        max_length=64,
        description=(
            "What a person reads, as on a connection made with a token. Required "
            "for a second account on the same service in the same scope."
        ),
    )
    catalog_key: str | None = Field(
        default=None,
        max_length=255,
        description=(
            "Which catalogued or mirrored server this authorises an account on. "
            "Carried through the flow because a connection created without it can "
            "never be substituted for the organization's."
        ),
    )

    @model_validator(mode="after")
    def _a_secret_needs_the_client_it_belongs_to(self) -> McpOAuthStart:
        """Refuse a secret with no client id, which would be silently discarded.

        `_oauth_start` registers dynamically whenever `client_id` is absent, and
        the registration's own credentials replace whatever was passed in. The
        caller would then consent against a client they never named - so this is
        refused at submission rather than half-applied.
        """
        if self.client_secret is not None and self.client_id is None:
            raise ValueError("client_secret needs the client_id it belongs to")
        return self


class OrgMcpOAuthStart(McpOAuthStart, AudienceChoice):
    """Begin the OAuth flow for a server the organization will own, for whom (#2072)."""


class GithubOAuthStart(BaseSchema):
    """Begin the GitHub OAuth App flow for a trigger portal.

    Carries the portal key, not a URL or a name: the endpoints are GitHub's fixed
    ones, the client credentials come from the organization's stored
    `github_oauth_app` secret, and the connection is named after the portal's MCP
    catalog entry - so nothing about the server is the caller's to choose.
    """

    portal_key: str = Field(..., min_length=1, max_length=64)


class PortalPollIntervalUpdate(BaseSchema):
    """How often a connected mailbox is checked, for every trigger on it.

    The values are the ones `ck_mcp_connection_poll_interval` allows; a literal so
    the refusal of anything else names the field like every other 422.
    """

    poll_interval_minutes: Literal[1, 5, 15, 30, 60]


class PortalPollIntervalRead(BaseSchema):
    """The mailbox grant and how often it is now checked, in minutes."""

    connection_id: UUID
    poll_interval_minutes: int


class McpOAuthStartResult(BaseSchema):
    # The provider consent URL the browser should be redirected to.
    authorization_url: str


class GithubAppInstall(BaseSchema):
    """The one thing connecting a GitHub App needs: which installation this is.

    No consent URL and no callback, because an App has neither. Somebody installs
    it on the repositories they chose and GitHub puts the installation id in the
    settings URL; this records it against the App already in the organization's
    vault.
    """

    installation_id: str = Field(
        min_length=1,
        max_length=32,
        pattern=r"^\d+$",
        description=(
            "The numeric installation id, from the URL of the App's installation "
            "settings page. Not a secret - it travels in every delivery."
        ),
    )


class McpOAuthCallback(BaseSchema):
    """Payload the frontend callback route forwards from the provider redirect."""

    state: str = Field(..., min_length=1, max_length=128)
    browser_nonce: str | None = Field(default=None, max_length=128)
    code: str = Field(..., min_length=1, max_length=4096)


class McpOAuthCallbackResult(BaseSchema):
    ok: bool
    connection_name: str | None = None
    # Which connection the consent completed and whose it is, so the console can
    # offer to add an organization's server to an agent on its return (#2075).
    connection_id: UUID | None = None
    scope: Literal["user", "org"] | None = None
    error: str | None = None
