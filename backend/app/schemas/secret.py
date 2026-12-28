"""Schemas for organization secrets.

No schema here can carry a value outward. `SecretRead` exposes a name, a kind
and four characters, and there is deliberately no endpoint that returns a
plaintext - reading one is the runtime's privilege, not a client's.
"""

from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import AfterValidator, Field, SecretStr, model_validator

from app.core.secret_kinds import (
    MAX_SECRET_ENDPOINTS,
    SecretKind,
    SecretKindInfo,
    TypedSecret,
    stored_endpoint,
)
from app.schemas.base import BaseSchema, TimestampSchema
from app.schemas.resource_grant import VisibilityLiteral

StoredEndpoint = Annotated[str, Field(max_length=2048), AfterValidator(stored_endpoint)]

_ENDPOINTS_HELP = (
    "Base URLs a member may point this key at - a gateway, a self-hosted model server, "
    "a sandbox service. A provider's own API needs none. A request goes out with the key "
    "only under one of these, path prefix included, and they change only with the value."
)


class SecretCreate(BaseSchema):
    name: str = Field(
        min_length=1, max_length=128, description="How this secret is picked in the Builder"
    )
    description: str | None = Field(
        default=None, max_length=1000, description="What it is for, shown next to the picker"
    )
    value: TypedSecret = Field(
        description=(
            "The secret itself, discriminated by `kind`; sealed before storage. A ChatGPT "
            "sign-in is stored through POST /secrets/openai-codex instead."
        )
    )
    purpose: str = Field(
        default="custom",
        max_length=32,
        description=(
            "What the key is for - see GET /secrets/purposes. This is what lets the "
            "model picker offer the providers you hold keys for, and a capability ask "
            "for the right key rather than for 'an API key'."
        ),
    )
    visibility: VisibilityLiteral = Field(
        default="org",
        description=(
            "private: yours alone; team: named members you share it with; "
            "org: everybody in this organization"
        ),
    )
    endpoints: list[StoredEndpoint] = Field(
        default_factory=list, max_length=MAX_SECRET_ENDPOINTS, description=_ENDPOINTS_HELP
    )


class SecretReferenceRead(BaseSchema):
    """An accessible credential identity, without values, hints or usage."""

    id: UUID
    name: str
    kind: SecretKind
    purpose: str


class SecretReferenceList(BaseSchema):
    items: list[SecretReferenceRead]
    total: int


class SecretUpdate(BaseSchema):
    """Rename, re-describe or rotate. Every field is optional; the kind is fixed."""

    name: str | None = Field(default=None, min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=1000)
    value: TypedSecret | None = Field(
        default=None, description="A replacement value of the same kind"
    )
    endpoints: list[StoredEndpoint] | None = Field(
        default=None,
        max_length=MAX_SECRET_ENDPOINTS,
        description=(
            f"{_ENDPOINTS_HELP} Sent only with `value`; omitted, a new value keeps the "
            "endpoints the key had."
        ),
    )


# Long enough for the address ChatGPT redirects to, code and state included;
# short enough that a paste of something else entirely is refused as such.
_MAX_CALLBACK_URL = 4096


class OpenAICodexSignIn(BaseSchema):
    """Where to send a person to sign in with ChatGPT."""

    authorization_url: str = Field(
        description=(
            "Open this in a browser. After signing in, ChatGPT redirects to an address on "
            "localhost that may not load - copy it from the address bar and send it back as "
            "`callback_url`."
        )
    )


class OpenAICodexDeviceSignIn(BaseSchema):
    """A ChatGPT device code: no address to paste back."""

    state: str = Field(description="Send back as `device_state` once the code is approved")
    user_code: str = Field(description="The code to enter on `verification_url`")
    verification_url: str
    interval_seconds: int = Field(description="Poll no more often than this")


class OpenAICodexDevicePoll(BaseSchema):
    """Whether ChatGPT approved the device code yet."""

    authorized: bool


class _OneCodexProof(BaseSchema):
    """Exactly one way to prove the sign-in finished: a pasted address or a device code."""

    callback_url: str | None = Field(
        default=None,
        min_length=1,
        max_length=_MAX_CALLBACK_URL,
        description="The whole address the sign-in ended on, with its `code` and `state`",
    )
    device_state: str | None = Field(
        default=None,
        min_length=1,
        max_length=128,
        description="The `state` of an approved device sign-in",
    )

    @model_validator(mode="after")
    def _exactly_one(self) -> Self:
        if (self.callback_url is None) == (self.device_state is None):
            raise ValueError("Send either callback_url or device_state")
        return self


class OpenAICodexSecretCreate(_OneCodexProof):
    """Finish a ChatGPT sign-in and store it as a new secret."""

    name: str = Field(min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=1000)
    visibility: VisibilityLiteral = Field(default="private")


class OpenAICodexSecretReconnect(_OneCodexProof):
    """Finish a ChatGPT sign-in and put it in place of an existing one."""


class SecretPurposeRead(BaseSchema):
    """One thing a secret can be for, as the vault offers it."""

    id: str
    label: str
    category: Literal["model_provider", "search", "observability", "connector", "other"]
    kind: SecretKind
    help_url: str | None = None
    description: str = ""
    icon: str = Field(
        default="",
        description=(
            "The brand mark to draw, as the console's own glyph table names them. "
            "Empty falls back to a monogram - the honest floor for a service whose "
            "brand has no mark, and for a model provider, whose id already is one"
        ),
    )


class SecretPurposeList(BaseSchema):
    items: list[SecretPurposeRead]
    total: int


type SecretUserKind = Literal[
    "agent",
    "agent_environment",
    "routine",
    "workflow",
    "knowledge_base",
    "sync_source",
    "model_profile",
    "mcp_connection",
    "channel_bot",
    "service_connection",
    "sandbox_connection",
    "external_agent",
    "organization",
    "watch",
    "conversation_task",
]


class SecretUsage(BaseSchema):
    """One place a stored key is used. Named so the answer is readable.

    Something in one member's own space - their watch, a task in their chat, their
    personal knowledge base or MCP connection - comes with its kind alone, and so
    does anything the caller's own access does not reach.
    """

    kind: SecretUserKind
    id: UUID | None = Field(
        default=None, description="Null for something hidden or in a member's own space"
    )
    name: str | None = Field(
        default=None, description="Null for something hidden or in a member's own space"
    )
    parent_id: UUID | None = Field(
        default=None,
        description=(
            "The resource it belongs to, whose access decides who sees it: a sync source's "
            "knowledge base, an environment's or a routine's agent"
        ),
    )


class SecretRead(BaseSchema, TimestampSchema):
    id: UUID
    name: str
    description: str | None = None
    kind: SecretKind
    hint: str = Field(description="Four characters of the secret - never the secret itself")
    purpose: str = Field(
        default="custom",
        description="What the key is for - a provider id, a service id, or 'custom'",
    )
    visibility: VisibilityLiteral = Field(
        default="org",
        description="private: the owner's own; team: named members; org: everybody here",
    )
    owner_user_id: UUID | None = None
    owner_email: str | None = Field(
        default=None, description="Whose key it is, when it belongs to one person"
    )
    endpoints: list[str] = Field(default_factory=list, description=_ENDPOINTS_HELP)
    created_by_user_id: UUID | None = Field(
        default=None,
        description=(
            "Who stored it, by id - the stable seed the listing draws their fallback "
            "avatar from, so the same person wears one colour here and in member lists. "
            "Outlives the account: still set once they have left, when the email is null."
        ),
    )
    created_by_email: str | None = Field(
        default=None,
        description=(
            "Who stored it. Null when that account has since left the organization - "
            "the key outlives the person, which is itself worth seeing."
        ),
    )
    created_by_avatar_url: str | None = Field(
        default=None, description="The author's avatar, for a listing that shows a face"
    )
    shared_with: int = Field(
        default=0,
        description=(
            "How many people hold an explicit grant on this key. Meaningful next to "
            "visibility, not instead of it: an org-wide key reaches everyone regardless."
        ),
    )
    used_by: list[SecretUsage] = Field(
        default_factory=list,
        description=(
            "What breaks if this is deleted. An empty list is the useful case: a key "
            "nothing binds is one nobody can account for."
        ),
    )


class SecretUpdateRead(SecretRead):
    """A saved secret, plus what the request knows of the authorization a rotation replaced."""

    previous_authorization: Literal["revoking", "kept"] | None = Field(
        default=None,
        description=(
            "Set when a Dropbox credential's refresh token changed: `revoking` - a job "
            "asks Dropbox to revoke the earlier authorization once this change is saved, "
            "and the organization's admins are told if Dropbox never confirms; `kept` - "
            "another credential here holds it"
        ),
    )


_NONCE_PATTERN = r"^[A-Za-z0-9_-]+$"


class DropboxRedirectUri(BaseSchema):
    """The address Dropbox sends the browser back to, to register on the app."""

    redirect_uri: str = Field(
        description="Add exactly this under OAuth 2 -> Redirect URIs in the Dropbox App Console"
    )
    accepted_by_dropbox: bool = Field(
        description="False when Dropbox will refuse it: it takes http only for localhost"
    )


class DropboxAuthorizeCreate(BaseSchema):
    """Start authorizing a new Dropbox credential."""

    browser_nonce: str = Field(
        min_length=43,
        max_length=128,
        pattern=_NONCE_PATTERN,
        description="Held by the browser in a cookie; the callback must present it again",
    )
    app_key: str = Field(pattern=r"^[A-Za-z0-9]{1,64}$")
    app_secret: SecretStr = Field(min_length=8, max_length=256)
    name: str = Field(min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=1000)
    visibility: VisibilityLiteral = Field(default="private")


class DropboxAuthorizeReconnect(BaseSchema):
    """Start authorizing an existing Dropbox credential again."""

    browser_nonce: str = Field(min_length=43, max_length=128, pattern=_NONCE_PATTERN)


class DropboxAuthorizationStart(BaseSchema):
    """Where to send the person to approve the app at Dropbox."""

    authorization_url: str


class DropboxAuthorizationCallback(BaseSchema):
    """What Dropbox redirected the browser back with, and the nonce that started it."""

    state: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")
    code: str = Field(min_length=1, max_length=512)
    browser_nonce: str = Field(min_length=43, max_length=128, pattern=_NONCE_PATTERN)


_HOLD_PATTERN = r"^[A-Za-z0-9_-]{43}$"


class DropboxAuthorizationResult(BaseSchema):
    """What a finished authorization left."""

    credential: SecretRead | None = Field(
        default=None, description="The renewed credential; null for a new one, which is on hold"
    )
    hold: str | None = Field(
        default=None,
        description=(
            "Set for a new credential: the reference to its grant on hold, which the "
            "console keeps in an HttpOnly cookie and presents again to save or discard it"
        ),
    )
    previous_authorization: Literal["revoking", "kept"] | None = Field(
        default=None,
        description=(
            "`revoking`: a job asks Dropbox to revoke the earlier authorization once the "
            "renewal is saved, and the organization's admins are told if Dropbox never "
            "confirms. `kept`: another credential here holds it"
        ),
    )


class DropboxHeldRead(BaseSchema):
    """What was typed before authorizing, to fill the form in again. Nothing secret."""

    name: str
    description: str | None
    visibility: VisibilityLiteral
    app_key: str
    hold_id: str = Field(
        description="Names this hold; send it back with the save so the form cannot store another"
    )
    expires_at: datetime


class DropboxHeldReference(BaseSchema):
    """The browser's reference to a held authorization."""

    hold: str = Field(pattern=_HOLD_PATTERN)


class DropboxHeldSelection(DropboxHeldReference):
    """The reference and the authorization displayed by the dialog."""

    hold_id: str = Field(pattern=r"^[A-Za-z0-9_-]{16,64}$")


class DropboxHeldSave(DropboxHeldSelection):
    """Store the grant on hold as a new credential, named and shared as chosen now."""

    name: str = Field(min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=1000)
    visibility: VisibilityLiteral = Field(default="private")


class SecretSummary(SecretRead):
    """Safe vault metadata with this caller's effective actions.

    Owner and creator IDs, emails and the creator's avatar are null when
    the caller lacks members:view.
    """

    can_edit: bool = Field(
        default=False,
        description="Whether this caller may edit metadata, delete or share this secret",
    )
    can_rotate: bool = Field(
        default=False, description="Whether this caller may replace the secret's credential"
    )


class SecretList(BaseSchema):
    items: list[SecretSummary]
    total: int


class SecretKindList(BaseSchema):
    """The kinds a secret can be, with the schema each form is generated from."""

    items: list[SecretKindInfo]
    total: int


class ChatGPTPlanSignIn(BaseSchema):
    """Open official consent, then paste its 127.0.0.1:1455 loopback callback."""

    authorization_url: str


class ChatGPTPlanCreate(BaseSchema):
    """Store an owner-bound official application grant after consent."""

    name: str = Field(min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=1000)
    visibility: Literal["private"] = "private"
    callback_url: str = Field(min_length=1, max_length=_MAX_CALLBACK_URL)


class ChatGPTPlanReconnect(BaseSchema):
    callback_url: str = Field(min_length=1, max_length=_MAX_CALLBACK_URL)


class ChatGPTPlanComplete(BaseSchema):
    """A stored grant may retain registration without consent to spend plan tokens."""

    connection: SecretRead
    plan_usage_granted: bool
