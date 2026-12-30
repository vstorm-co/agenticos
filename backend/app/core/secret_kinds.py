"""The shapes a stored secret can have, and how each one is sealed.

A secret is not always a string. An AWS key pair is an id, a secret and a
region; an Azure OpenAI deployment is a key plus an endpoint and an API version;
a Vertex credential is a service account document. Forcing all of them into one
"API key" field produces a form somebody can fill in correctly and still end up
with a credential that fails at the first run - which is why a secret has a
*kind*, and why the kind decides which fields exist.

The kinds are the shapes that actually exist, and no more:

`none`
    Not a secret at all - the marker for an endpoint that needs no credential,
    which is the normal case for a self-hosted model server. It exists so the
    resolver can switch on a total set instead of treating "no credential" as a
    missing value, and it is the answer to "what do you store for Ollama on
    localhost"; an empty string is not, and the vault refuses one.
`api_key`
    One opaque token. All but three of the model providers want exactly this,
    and so does every third-party API a custom capability might call.
`azure_openai`
    Azure routes by deployment endpoint and pins an API version, so both travel
    with the key or the credential is unusable.
`aws_credentials`
    An access key id, a secret access key and a region - plus an optional
    session token for STS. The id is not secret and the secret is; a single
    field cannot express that.
`gcp_service_account`
    The service account JSON. Validated on the way in, because the failure mode
    of a malformed one is an authentication error hours later with nothing
    pointing back at the paste that caused it.
`github_oauth_app`
    A GitHub OAuth App's `client_id` and `client_secret`. The id is public and
    the secret is not - a single field cannot express that, the same reason
    `aws_credentials` is a pair.
`google_oauth_app`
    A Google OAuth client's `client_id` and `client_secret`, for connecting a
    mailbox a trigger reads. The same two fields as GitHub's and a separate kind
    on purpose: a kind names what a credential is *for*.
`smtp_account`
    SMTP host, port, encryption, sender and credentials sealed together. A workflow
    references only its id; an editor cannot redirect its password to another host.
`http_credential`
    A token a workflow's HTTP step sends, and the origins it may be sent to -
    for the same reason `git_token` carries its host: the URL is the step's
    editor's to type, and the credential is not theirs to aim.
`entra_app`
    A Microsoft Entra app registration - tenant, client id and client secret -
    that a SharePoint or OneDrive sync source reads a site with. Three fields,
    because a client secret is useless without the tenant and the app it
    belongs to.
`dropbox_app`
    A Dropbox app's key and secret and the refresh token one Dropbox account
    granted it, that a Dropbox sync source reads folders with. The refresh token
    is useless without the app it was issued to, so the three are sealed together.
`microsoft_oauth_app`
    The same three fields for an app registration a person signs in through, to
    connect an Outlook mailbox a trigger reads. A separate kind from `entra_app`
    for the reason Google's client is separate from GitHub's: one is spent with
    the app's own permissions, the other with the delegated ones of whoever
    consents.
`openai_codex`
    A ChatGPT sign-in for the Codex backend: an access token, the refresh token
    that renews it and the ChatGPT account both belong to. Not typed by anybody -
    the sign-in flow in `app/services/openai_codex.py` writes it, and the
    runtime writes it again each time the tokens rotate, because a refresh token
    is spent by the refresh that replaces it.
`member_assertion_key`
    The key a model profile signs each request's member assertion with, and the
    gateway of the organization's own verifies it with. One opaque value, like
    `api_key`, but a kind of its own because HS256 needs at least 32 bytes of key
    (RFC 7518, section 3.2) and an eight-character API key would sign tokens
    anyone could forge.

Two unions, deliberately. :data:`StorableSecret` is what a person can save;
:data:`SecretValue` adds `none`, which the runtime can hold but nobody can
store. That difference is what keeps "a secret with no value" out of the API
schema.
"""

import json
from dataclasses import replace
from enum import StrEnum
from typing import Annotated, Any, Literal
from urllib.parse import quote, unquote, urlsplit

import httpx
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    PlainSerializer,
    SecretStr,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_validator,
)

from app.core.exceptions import BadRequestError
from app.core.vault import SealedSecret, VaultScope, seal, unseal


class SecretKind(StrEnum):
    """Which shape a stored secret has. Part of the API contract and of specs."""

    NONE = "none"
    API_KEY = "api_key"
    WEBHOOK_CREDENTIALS = "webhook_credentials"
    AZURE_OPENAI = "azure_openai"
    AWS_CREDENTIALS = "aws_credentials"
    GCP_SERVICE_ACCOUNT = "gcp_service_account"
    GITHUB_OAUTH_APP = "github_oauth_app"
    GITHUB_APP = "github_app"
    GOOGLE_OAUTH_APP = "google_oauth_app"
    SLACK_OAUTH_APP = "slack_oauth_app"
    MCP_OAUTH_CLIENT = "mcp_oauth_client"
    GIT_TOKEN = "git_token"
    ENTRA_APP = "entra_app"
    DROPBOX_APP = "dropbox_app"
    HTTP_CREDENTIAL = "http_credential"
    SMTP_ACCOUNT = "smtp_account"
    MICROSOFT_OAUTH_APP = "microsoft_oauth_app"
    OPENAI_CODEX = "openai_codex"
    OPENAI_CHATGPT = "openai_chatgpt"
    MEMBER_ASSERTION_KEY = "member_assertion_key"


def _reveal(value: SecretStr) -> str:
    return value.get_secret_value()


# A secret field that masks itself in every repr - the way a plaintext key
# usually escapes is a dataclass or a Pydantic model being logged whole - but
# serialises to its real value in JSON, which is the one place it has to: on the
# way into the vault. `model_dump()` still yields the SecretStr, so the accident
# of dumping a model into a log line stays harmless.
SealedStr = Annotated[SecretStr, PlainSerializer(_reveal, when_used="json")]

MIN_CREDENTIAL_LENGTH = 8
"""The shortest value a credential field accepts.

:attr:`_SecretBase.hint` shows the last four characters of a credential to
everyone who may list secrets and writes them into the audit trail, so a value
shorter than this would be published whole by its own hint. The floor also
catches a truncated paste while the form is still open, rather than at the
first run.
"""


def _long_enough_to_hint(value: SecretStr) -> SecretStr:
    if len(value) < MIN_CREDENTIAL_LENGTH:
        raise ValueError(
            f"Must be at least {MIN_CREDENTIAL_LENGTH} characters - is the paste complete?"
        )
    return value


# A sealed field that authenticates: long enough that the four-character hint
# cannot give it away. `minLength` is declared on the schema the forms are
# generated from, and the validator carries the message a form can show.
CredentialStr = Annotated[
    SealedStr,
    AfterValidator(_long_enough_to_hint),
    Field(json_schema_extra={"minLength": MIN_CREDENTIAL_LENGTH}),
]


class _SecretBase(BaseModel):
    """Common configuration for every secret payload."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    @property
    def hint(self) -> str:
        """Four characters an operator can recognise this credential by.

        SMTP accounts deliberately return an empty hint, including for short passwords.
        Other authentication fields are a
        :data:`CredentialStr`, at least :data:`MIN_CREDENTIAL_LENGTH` long.
        Taken from the field that identifies the credential rather than from the
        one that authenticates it where the two differ - an AWS access key id is
        public, and showing four characters of it is strictly better than
        showing four of the secret access key.
        """
        raise NotImplementedError


class NoSecret(_SecretBase):
    """No credential at all - a model server reached over the network unauthenticated."""

    kind: Literal[SecretKind.NONE] = SecretKind.NONE

    @property
    def hint(self) -> str:
        return ""


class ApiKeySecret(_SecretBase):
    """One opaque token."""

    kind: Literal[SecretKind.API_KEY] = SecretKind.API_KEY
    api_key: CredentialStr = Field(title="API key", description="The token, sealed before storage")

    @property
    def hint(self) -> str:
        return self.api_key.get_secret_value()[-4:]


class WebhookCredentialsSecret(_SecretBase):
    """Basic authentication checked on inbound webhooks, never an outbound token."""

    kind: Literal[SecretKind.WEBHOOK_CREDENTIALS] = SecretKind.WEBHOOK_CREDENTIALS
    username: SealedStr = Field(min_length=1, max_length=255, title="Username")
    password: SealedStr = Field(min_length=1, title="Password")

    @field_validator("username")
    @classmethod
    def valid_username(cls, value: SecretStr) -> SecretStr:
        if ":" in value.get_secret_value():
            raise ValueError("Basic authentication usernames cannot contain ':'")
        return value

    @property
    def hint(self) -> str:
        return ""


class AzureOpenAISecret(_SecretBase):
    """An Azure OpenAI deployment: key, endpoint and pinned API version."""

    kind: Literal[SecretKind.AZURE_OPENAI] = SecretKind.AZURE_OPENAI
    api_key: CredentialStr = Field(title="API key")
    azure_endpoint: str = Field(
        min_length=1,
        title="Endpoint",
        description="e.g. https://my-resource.openai.azure.com",
    )
    api_version: str = Field(min_length=1, title="API version", description="e.g. 2024-10-21")

    @property
    def hint(self) -> str:
        return self.api_key.get_secret_value()[-4:]


class AwsCredentialsSecret(_SecretBase):
    """An AWS key pair and the region its models are served from."""

    kind: Literal[SecretKind.AWS_CREDENTIALS] = SecretKind.AWS_CREDENTIALS
    aws_access_key_id: str = Field(min_length=1, title="Access key ID")
    aws_secret_access_key: CredentialStr = Field(title="Secret access key")
    region_name: str = Field(min_length=1, title="Region", description="e.g. us-east-1")
    aws_session_token: CredentialStr | None = Field(
        default=None,
        title="Session token",
        description="Only for temporary STS credentials",
    )

    @property
    def hint(self) -> str:
        # The access key id, not the secret: it is not confidential, and it is
        # what an operator sees in the AWS console next to the same key.
        return self.aws_access_key_id[-4:]


# What a service account document must carry to be usable as one.
_SERVICE_ACCOUNT_FIELDS = ("client_email", "private_key", "project_id")


class GcpServiceAccountSecret(_SecretBase):
    """A Google Cloud service account, as downloaded from the console."""

    kind: Literal[SecretKind.GCP_SERVICE_ACCOUNT] = SecretKind.GCP_SERVICE_ACCOUNT
    service_account_json: SealedStr = Field(
        title="Service account JSON", description="The whole downloaded JSON document"
    )
    location: str | None = Field(
        default=None,
        title="Region",
        description="Vertex region, e.g. europe-west4; omit for the provider default",
    )

    @field_validator("service_account_json")
    @classmethod
    def _is_a_service_account_document(cls, value: SecretStr) -> SecretStr:
        """Refuse anything that is not a service account key, while a form is open.

        A truncated paste or the wrong kind of Google credential is otherwise
        indistinguishable from a working one until a run fails, by which point
        nothing points at the paste.
        """
        try:
            document = json.loads(value.get_secret_value())
        except json.JSONDecodeError as exc:
            raise ValueError("Service account credentials must be the downloaded JSON") from exc
        if not isinstance(document, dict) or document.get("type") != "service_account":
            raise ValueError(
                "This is not a service account key - its 'type' is not service_account"
            )
        missing = [field for field in _SERVICE_ACCOUNT_FIELDS if not document.get(field)]
        if missing:
            raise ValueError(f"Service account key is missing: {', '.join(missing)}")
        return value

    @property
    def document(self) -> dict[str, Any]:
        """The parsed service account, for building a Google credential."""
        parsed: dict[str, Any] = json.loads(self.service_account_json.get_secret_value())
        return parsed

    @property
    def project(self) -> str:
        """The project the service account belongs to, taken from the document.

        Not a separate field: two places to state the project is one place for
        them to disagree, and the document is the one the provider authenticates
        against.
        """
        project: str = self.document["project_id"]
        return project

    @property
    def hint(self) -> str:
        email: str = self.document["client_email"]
        return email[-4:]


class GitTokenSecret(_SecretBase):
    """An access token for git over HTTPS, and the one host it may be sent to.

    A kind of its own rather than an `api_key`, because a Git source sends its
    token to a URL the source's editor types. With any API key eligible, a member
    who could edit a source could pick the organization's model key, point the
    source at a server of their own and read the key out of the basic-auth header
    (#987). Here the host is part of what the vault holds - set by whoever added
    the token, sealed with it - and the connector refuses to send the token
    anywhere else.
    """

    kind: Literal[SecretKind.GIT_TOKEN] = SecretKind.GIT_TOKEN
    token: CredentialStr = Field(
        title="Access token",
        description="A token that can read the repository, e.g. a fine-grained GitHub token",
    )
    host: str = Field(
        min_length=1,
        max_length=253,
        pattern=r"^([A-Za-z0-9.-]+|\[[0-9A-Fa-f:.]+\])(:[0-9]{1,5})?$",
        title="Host",
        description="Where the token may be sent, e.g. github.com or gitlab.example.com:8443",
    )

    @property
    def hint(self) -> str:
        return self.token.get_secret_value()[-4:]

    def allows(self, hostname: str, port: int | None) -> bool:
        """Whether a repository at this host and port may be sent the token.

        `hostname` as `urlsplit` answers it: lower-cased, and an IPv6 literal
        without its brackets - which the stored host keeps, as a URL writes it.
        An internationalized name arrives IDNA-encoded (`xn--...`), the only
        spelling `host` can store: `GitConfig` encodes the URL's host before
        anything reads it.
        """
        host = f"[{hostname}]" if ":" in hostname else hostname
        expected = host if port in (None, 443) else f"{host}:{port}"
        return self.host.lower().removesuffix(":443") == expected.lower()


MAX_SECRET_ENDPOINTS = 20
"""How many base URLs one key may be stored with."""

NOT_STORED_FOR_ADDRESS = (
    "A key is sent only to the addresses stored with it. To send it here, replace its "
    "value in the vault and add this address, or choose a key stored for it."
)

NOT_STORED_FOR_ADDRESS_REASON = "not_stored_for_address"
"""`details.reason` on that refusal, so a form can tell it from a malformed address.

Both are field problems on the same input; only this one is fixed in the vault.
"""

_PATH_SAFE = "!$&'()*+,;=:@-._~"

_DEFAULT_PORTS = {"http": 80, "https": 443, "ws": 80, "wss": 443, "socks5": 1080}
"""The schemes a key can be sent over to a typed address: HTTP, a browser's
WebSocket, and a proxy's SOCKS."""


def stored_endpoint(url: str) -> str:
    """The base URL a key may be sent under, in the one spelling comparisons use.

    Scheme and host lower-cased, an internationalized host IDNA-encoded, a trailing
    dot and a default port dropped, empty path segments collapsed and each segment
    percent-encoded one way. Query and fragment say nothing about where a request
    goes, so they are dropped.

    Raises:
        ValueError: For anything but an http(s), ws(s) or socks5 URL with a host,
            for credentials in it, and for a path segment a server could read as
            leaving the prefix: `.`, `..`, or one hiding a slash behind
            percent-encoding.
    """
    return _spelled(*_endpoint_parts(url))


def endpoint_origin(endpoint: str) -> str:
    """The scheme, host and port of a stored endpoint, for an audit entry."""
    scheme, host, port, _ = _endpoint_parts(endpoint)
    return _spelled(scheme, host, port, ())


def may_send(endpoints: list[str], url: str) -> bool:
    """Whether a key stored with `endpoints` may be sent to a request under `url`.

    The scheme, host and port must match one stored endpoint, and the path must
    continue its path whole segments at a time: `/v1/acc` covers `/v1/acc/chat`
    and not `/v1/accX`, because one gateway host can keep each tenant under its
    own prefix. Nothing is sent to a URL that does not parse.
    """
    try:
        scheme, host, port, segments = _endpoint_parts(url)
    except ValueError:
        return False
    for endpoint in endpoints:
        try:
            stored = _endpoint_parts(endpoint)
        except ValueError:
            continue
        if stored[:3] == (scheme, host, port) and segments[: len(stored[3])] == stored[3]:
            return True
    return False


def _endpoint_parts(url: str) -> tuple[str, str, int | None, tuple[str, ...]]:
    try:
        parts = urlsplit(url.strip())
        port = parts.port
    except ValueError:
        raise ValueError("Use a valid http(s) URL") from None
    scheme = parts.scheme.lower()
    if scheme not in _DEFAULT_PORTS or not parts.hostname:
        raise ValueError("Use an http(s), ws(s) or socks5 URL with a host")
    if parts.username is not None or parts.password is not None:
        raise ValueError("Leave credentials out of the URL")
    host = parts.hostname.rstrip(".")
    if ":" not in host:
        host = _ascii_host(host)
    if port == _DEFAULT_PORTS[scheme]:
        port = None
    segments: list[str] = []
    for raw in parts.path.split("/"):
        if not raw:
            continue
        decoded = unquote(raw)
        if decoded in (".", "..") or "/" in decoded or "\\" in decoded:
            raise ValueError("Use a URL path without '.', '..' or encoded slashes")
        segments.append(quote(decoded, safe=_PATH_SAFE))
    return scheme, host, port, tuple(segments)


def _ascii_host(host: str) -> str:
    try:
        legacy = host.encode("idna").decode("ascii").lower()
        if host.isascii():
            return legacy
        wire = httpx.URL(f"http://{host}/").raw_host.decode("ascii")
    except UnicodeError, httpx.InvalidURL:
        raise ValueError("Use a valid host name") from None
    # Python's codec is IDNA 2003 and the HTTP clients encode with IDNA 2008, which
    # spell some names differently: such a host would be checked as one and reached as another.
    if wire != legacy:
        raise ValueError("Write this host name in its ASCII (xn--) form")
    return wire


def _spelled(scheme: str, host: str, port: int | None, segments: tuple[str, ...]) -> str:
    authority = f"[{host}]" if ":" in host else host
    if port is not None:
        authority = f"{authority}:{port}"
    return f"{scheme}://{authority}" + "".join(f"/{segment}" for segment in segments)


def normalized_mcp_server(url: str) -> str:
    """A server identity, including its path, without credentials or redirect fragments."""
    try:
        parts = urlsplit(url.strip())
        port = parts.port
    except ValueError:
        raise ValueError("Use a valid HTTP(S) MCP server URL") from None
    if (
        parts.scheme not in {"https", "http"}
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
        or parts.query
        or parts.fragment
    ):
        raise ValueError("Use an HTTP(S) MCP server URL without credentials, query or fragment")
    host = parts.hostname.lower()
    if ":" in host:
        host = f"[{host}]"
    if port is not None and port != (443 if parts.scheme == "https" else 80):
        host = f"{host}:{port}"
    return f"{parts.scheme}://{host}{parts.path.rstrip('/')}"


class McpOAuthClientSecret(_SecretBase):
    """The organization's pre-registered app for exactly one MCP endpoint."""

    kind: Literal[SecretKind.MCP_OAUTH_CLIENT] = SecretKind.MCP_OAUTH_CLIENT
    server_url: str = Field(min_length=1, max_length=2048, title="MCP server URL")
    client_id: str = Field(min_length=1, max_length=2048, title="Client ID")
    client_secret: SealedStr | None = Field(default=None, title="Client secret")

    @field_validator("server_url")
    @classmethod
    def server_identity(cls, value: str) -> str:
        return normalized_mcp_server(value)

    @property
    def hint(self) -> str:
        return self.client_id[-4:]


class SmtpAccountSecret(_SecretBase):
    """SMTP credentials sealed with their destination and sender identity."""

    kind: Literal[SecretKind.SMTP_ACCOUNT] = SecretKind.SMTP_ACCOUNT
    host: str = Field(
        min_length=1,
        max_length=253,
        pattern=r"^[a-zA-Z0-9][a-zA-Z0-9.-]*$",
        title="SMTP server",
        description="Hostname or IPv4 address, without a scheme or port.",
    )
    port: int = Field(default=587, ge=1, le=65535, title="Port")
    tls_mode: Literal["starttls", "implicit"] = Field(
        default="starttls",
        title="Encryption",
        description="STARTTLS usually uses port 587; implicit TLS usually uses 465. Certificates are always verified.",
    )
    username: str = Field(min_length=1, max_length=255, title="Username")
    password: SealedStr = Field(
        min_length=1,
        max_length=4096,
        title="Password",
        description="Mailbox password or app password. Stored encrypted; never returned.",
    )
    from_email: EmailStr = Field(title="Sender email")
    from_name: str = Field(default="", max_length=255, pattern=r"^[^\r\n]*$", title="Sender name")

    @property
    def hint(self) -> str:
        return ""


class HttpCredentialSecret(_SecretBase):
    """A token a workflow's HTTP step may send, and the only origins it may go to.

    A kind of its own, like `git_token`, because an `http.request` node sends its
    credential to a URL the node's editor types - and a URL may be bound from a
    run's input. With any API key eligible, anyone who could edit a workflow could
    point the step at a server of their own and read the organization's model key
    out of the header. Here the origins are part of what the vault holds, set by
    whoever added the token and sealed with it, and the step refuses to send it
    anywhere else - checked on the URL it is about to dial, after binding.
    """

    kind: Literal[SecretKind.HTTP_CREDENTIAL] = SecretKind.HTTP_CREDENTIAL
    token: CredentialStr = Field(
        title="Token", description="What is sent: a bearer token, an API key or a password"
    )
    username: str | None = Field(
        default=None,
        max_length=255,
        title="Username",
        description="Only for basic authentication, where the token is the password",
    )
    origins: tuple[str, ...] = Field(
        min_length=1,
        max_length=10,
        title="Allowed origins",
        description="Where it may be sent, e.g. https://api.example.com or https://crm.example.com:8443",
    )

    @field_validator("origins")
    @classmethod
    def _origins_are_origins(cls, origins: tuple[str, ...]) -> tuple[str, ...]:
        normalized: list[str] = []
        for given in origins:
            origin = _origin_of(given)
            if origin is None:
                raise ValueError(
                    f"{given!r} is not an origin - write a scheme and a host, "
                    "e.g. https://api.example.com, with no path"
                )
            normalized.append(origin)
        return tuple(normalized)

    @property
    def hint(self) -> str:
        return self.token.get_secret_value()[-4:]

    def allows(self, url: str) -> bool:
        """Whether a request to `url` may carry this credential."""
        origin = _origin_of(url, strip_path=True)
        return origin is not None and origin in self.origins


def _origin_of(url: str, *, strip_path: bool = False) -> str | None:
    """`scheme://host[:port]` of `url`, lower-cased with a default port dropped.

    `None` for anything that is not an `http`/`https` URL with a host. With
    `strip_path`, a path and query are ignored; without it they make the value
    something other than an origin, which is what the caller compares against.
    """
    parts = urlsplit(url.strip())
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        return None
    if not strip_path and (parts.path not in ("", "/") or parts.query or parts.fragment):
        return None
    if parts.username is not None or parts.password is not None:
        return None
    try:
        port = parts.port
    except ValueError:
        return None
    scheme = parts.scheme.lower()
    host = f"[{parts.hostname}]" if ":" in parts.hostname else parts.hostname.lower()
    default = 443 if scheme == "https" else 80
    return f"{scheme}://{host}" if port in (None, default) else f"{scheme}://{host}:{port}"


class EntraAppSecret(_SecretBase):
    """A Microsoft Entra app registration a SharePoint or OneDrive source signs in as.

    The client credentials flow: the app proves itself with its secret and gets
    a Microsoft Graph token carrying the *application* permissions an
    administrator consented to. Those decide the source's reach, not anything a
    source's editor types: `Files.Read.All` reads every drive in the tenant,
    `Sites.Selected` only the sites the app was granted
    (`docs/howto/configure-sync-sources.md#sharepoint-and-onedrive-setup`).

    `tenant_id` goes into the sign-in URL's path, so it is held to what a tenant
    id or a tenant's domain can be spelled with.
    """

    kind: Literal[SecretKind.ENTRA_APP] = SecretKind.ENTRA_APP
    tenant_id: str = Field(
        min_length=1,
        max_length=253,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9.-]*$",
        title="Tenant ID",
        description="The directory (tenant) id, or the tenant's domain, e.g. contoso.onmicrosoft.com",
    )
    client_id: str = Field(
        pattern=r"^[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}$",
        title="Client ID",
        description="The app registration's application (client) id",
    )
    client_secret: CredentialStr = Field(
        title="Client secret", description="The secret's value, not its id"
    )

    @property
    def hint(self) -> str:
        # The client id, not the secret: it is public, and it is what names the
        # app registration in the Entra admin center.
        return self.client_id[-4:]


class DropboxAppSecret(_SecretBase):
    """A Dropbox app and the refresh token one Dropbox account granted it.

    What a Dropbox sync source reads with. The authorization asks for offline
    access, so Dropbox returns a refresh token that stays valid until it is
    revoked; the access token is minted per sync and never stored. The app's
    access type (App folder or Full Dropbox, fixed when the app is created)
    decides the reach, not anything a source's editor types
    (`docs/howto/configure-sync-sources.md#dropbox-setup`). A team member's
    credential on a Full Dropbox app also reads the team space when a source asks
    for it; nothing about the team is stored here, since the team root is read per
    sync and changes when the member's team does.
    """

    kind: Literal[SecretKind.DROPBOX_APP] = SecretKind.DROPBOX_APP
    app_key: str = Field(
        pattern=r"^[A-Za-z0-9]{1,64}$",
        title="App key",
        description="The app key from the app's Settings tab in the Dropbox App Console",
    )
    app_secret: CredentialStr = Field(
        title="App secret", description="The app secret from the same tab"
    )
    refresh_token: CredentialStr = Field(
        title="Refresh token",
        description="A long-lived Dropbox refresh token for this app (not a short-lived access token)",
    )
    account_id: str | None = Field(
        default=None,
        pattern=r"^dbid:[A-Za-z0-9_-]{1,128}$",
        title="Dropbox account",
        description="Filled in by Authorize with Dropbox; leave empty when pasting",
    )

    @field_validator("refresh_token")
    @classmethod
    def _not_an_access_token(cls, value: SecretStr) -> SecretStr:
        if value.get_secret_value().startswith("sl."):
            raise ValueError(
                "This is an access token, which expires within hours. Paste the refresh "
                "token the authorization returned."
            )
        return value

    @property
    def hint(self) -> str:
        # The app key, not a token: it is public and names the app in the App Console.
        return self.app_key[-4:]


class OpenAICodexSecret(_SecretBase):
    """A ChatGPT subscription's sign-in, as the Codex backend accepts it.

    Three fields because the backend wants all three on every request: the
    bearer, the `chatgpt-account-id` header it is checked against, and the
    refresh token that replaces both when the bearer expires. The refresh token
    is single-use, so this value changes under its own id - see
    `app/services/openai_codex.py`, which is what writes it back.
    """

    kind: Literal[SecretKind.OPENAI_CODEX] = SecretKind.OPENAI_CODEX
    access_token: CredentialStr = Field(title="Access token")
    refresh_token: CredentialStr = Field(title="Refresh token")
    account_id: str = Field(
        min_length=1,
        max_length=255,
        title="ChatGPT account ID",
        description="The account the tokens were issued for",
    )

    @property
    def hint(self) -> str:
        # The account, not a token: it identifies the subscription and does not
        # authenticate anything on its own.
        return self.account_id[-4:]


class OpenAIChatGPTSecret(_SecretBase):
    """An application-specific public Responses API grant; never a Codex token."""

    kind: Literal[SecretKind.OPENAI_CHATGPT] = SecretKind.OPENAI_CHATGPT
    client_id: str = Field(min_length=1, max_length=512)
    access_token: CredentialStr
    refresh_token: CredentialStr
    id_token: SealedStr | None = None
    scope: str = Field(max_length=4096)

    @property
    def hint(self) -> str:
        return self.client_id[-4:]


MIN_SIGNING_KEY_LENGTH = 32
"""The shortest member assertion key, in characters - at least as many bytes.

HS256 needs a key as long as its hash, 256 bits (RFC 7518, section 3.2).
"""


def _long_enough_to_sign(value: SecretStr) -> SecretStr:
    if len(value) < MIN_SIGNING_KEY_LENGTH:
        raise ValueError(
            f"Must be at least {MIN_SIGNING_KEY_LENGTH} characters - generate one with "
            "`openssl rand -base64 48`"
        )
    return value


class MemberAssertionKeySecret(_SecretBase):
    """The key that signs a model profile's member assertions, shared with its gateway.

    Stored with the endpoints it may be used for, like an API key: a token signed
    with it vouches for a member for as long as it lives, so it is sent only to
    the gateway the key's holder named.
    """

    kind: Literal[SecretKind.MEMBER_ASSERTION_KEY] = SecretKind.MEMBER_ASSERTION_KEY
    signing_key: Annotated[
        SealedStr,
        AfterValidator(_long_enough_to_sign),
        Field(max_length=512, json_schema_extra={"minLength": MIN_SIGNING_KEY_LENGTH}),
    ] = Field(
        title="Signing key",
        description="The HS256 key the gateway verifies assertions with, at least 32 characters",
    )

    @property
    def hint(self) -> str:
        return self.signing_key.get_secret_value()[-4:]


class GithubOAuthAppSecret(_SecretBase):
    """A GitHub OAuth App's credentials: a public client id and a secret."""

    kind: Literal[SecretKind.GITHUB_OAUTH_APP] = SecretKind.GITHUB_OAUTH_APP
    client_id: str = Field(
        min_length=1,
        max_length=255,
        title="Client ID",
        description="The OAuth App's client id, e.g. Iv1.0123456789abcdef",
    )
    client_secret: CredentialStr = Field(title="Client secret")

    @property
    def hint(self) -> str:
        # The client id, not the secret: it is public, and it is what names the
        # app in the GitHub settings the same key sits next to.
        return self.client_id[-4:]


class GithubAppSecret(_SecretBase):
    """A GitHub App's identity: its id, its private key and its webhook secret.

    A different kind from `github_oauth_app` and not a variant of it, because the
    two authorise differently rather than differently-shaped. An OAuth App holds
    a token scoped to the *person* who consented - `repo` and `admin:repo_hook`,
    read-write on every repository that account can administer, and no expiry at
    all. An App is *installed* on chosen repositories with chosen permissions,
    and its access is a token minted from this private key that lives an hour
    (#1072).

    All three fields are credentials. The app id is public in the sense that it
    appears in the App's settings page, but it is useless without the key and
    there is nothing gained by treating it as a hint - so the hint is the last
    four of the app id, which is what names the App on that page.
    """

    kind: Literal[SecretKind.GITHUB_APP] = SecretKind.GITHUB_APP
    app_id: str = Field(
        min_length=1,
        max_length=32,
        title="App ID",
        description="The numeric App ID from the App's settings page",
    )
    private_key: CredentialStr = Field(
        title="Private key",
        description="The PEM the App's settings page generated. Signs the JWT that mints installation tokens",
        # The one multi-line secret in this file, and it has to say so. The vault
        # form is generated from this schema, and a `CredentialStr` alone renders
        # as `<input type="password">` - where a browser strips the line breaks
        # out of the value, collapsing the PEM's header, body and footer into a
        # key `jwt.encode` cannot use. The failure then surfaces an hour later as
        # an installation token that will not mint (#1072).
        json_schema_extra={"x-textarea": True},
    )
    webhook_secret: CredentialStr = Field(
        title="Webhook secret",
        description="The secret configured on the App. One App, one webhook URL, one secret for every installation",
    )

    @property
    def hint(self) -> str:
        return self.app_id[-4:]


class GoogleOAuthAppSecret(_SecretBase):
    """A Google OAuth client's credentials: a public client id and a secret.

    The same two fields as a GitHub OAuth App and deliberately a different kind:
    the kind names what a credential is *for*, not what shape it is, so filing a
    mailbox client under GitHub's - which takes the same fields - would group by
    the shape and put the wrong app in the wrong consent flow. Same reasoning as
    #937's split of a Drive service account from Vertex AI's.

    Each organization registers its own client in its own Google project. It is not
    the deployment's `GOOGLE_CLIENT_ID`, which is sign-in and a different thing
    entirely; and a credential at rest goes through the vault, which is the whole
    rule.
    """

    kind: Literal[SecretKind.GOOGLE_OAUTH_APP] = SecretKind.GOOGLE_OAUTH_APP
    client_id: str = Field(
        min_length=1,
        max_length=255,
        title="Client ID",
        description="The OAuth client's id, e.g. 1234-abc.apps.googleusercontent.com",
    )
    client_secret: CredentialStr = Field(title="Client secret")

    @property
    def hint(self) -> str:
        # The client id, not the secret: it is public, and it is what names the
        # client in the Google console the same key sits next to.
        return self.client_id[-4:]


class SlackOAuthAppSecret(_SecretBase):
    """An internal Slack app's client for native Web API account consent."""

    kind: Literal[SecretKind.SLACK_OAUTH_APP] = SecretKind.SLACK_OAUTH_APP
    client_id: str = Field(min_length=1, max_length=255, title="Client ID")
    client_secret: CredentialStr = Field(title="Client secret")

    @property
    def hint(self) -> str:
        return self.client_id[-4:]


class MicrosoftOAuthAppSecret(_SecretBase):
    """A Microsoft app registration a person signs in through: tenant, client id, secret.

    The fields of `entra_app` and deliberately not that kind. An `entra_app` is
    spent through the client credentials flow, with application permissions an
    administrator granted for the whole tenant; this one through a sign-in, with
    the delegated `Mail.Read` and `Mail.ReadWrite` of whoever connects - so it reaches
    their mailbox and the shared ones they can already open, nothing more. Filing both under one kind
    would put a tenant-wide credential in a consent flow, or the reverse.
    """

    kind: Literal[SecretKind.MICROSOFT_OAUTH_APP] = SecretKind.MICROSOFT_OAUTH_APP
    tenant_id: str = Field(
        min_length=1,
        max_length=253,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9.-]*$",
        title="Tenant ID",
        description=(
            "The directory (tenant) id or domain - or organizations, for an app "
            "registered as multitenant"
        ),
    )
    client_id: str = Field(
        pattern=r"^[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}$",
        title="Client ID",
        description="The app registration's application (client) id",
    )
    client_secret: CredentialStr = Field(
        title="Client secret", description="The secret's value, not its id"
    )

    @property
    def hint(self) -> str:
        return self.client_id[-4:]


StorableSecret = Annotated[
    ApiKeySecret
    | AzureOpenAISecret
    | AwsCredentialsSecret
    | GcpServiceAccountSecret
    | GithubOAuthAppSecret
    | GithubAppSecret
    | GoogleOAuthAppSecret
    | SlackOAuthAppSecret
    | McpOAuthClientSecret
    | GitTokenSecret
    | EntraAppSecret
    | DropboxAppSecret
    | SmtpAccountSecret
    | WebhookCredentialsSecret
    | HttpCredentialSecret
    | MicrosoftOAuthAppSecret
    | OpenAICodexSecret
    | OpenAIChatGPTSecret
    | MemberAssertionKeySecret,
    Field(discriminator="kind"),
]
"""Every shape a person can actually save."""

TypedSecret = Annotated[
    ApiKeySecret
    | AzureOpenAISecret
    | AwsCredentialsSecret
    | GcpServiceAccountSecret
    | GithubOAuthAppSecret
    | GithubAppSecret
    | GoogleOAuthAppSecret
    | MicrosoftOAuthAppSecret
    | SlackOAuthAppSecret
    | McpOAuthClientSecret
    | GitTokenSecret
    | EntraAppSecret
    | DropboxAppSecret
    | SmtpAccountSecret
    | WebhookCredentialsSecret
    | HttpCredentialSecret
    | MicrosoftOAuthAppSecret
    | MemberAssertionKeySecret,
    Field(discriminator="kind"),
]
"""What a person may type into the vault: :data:`StorableSecret` but a ChatGPT sign-in.

A sign-in is written only by finishing the sign-in flow, which binds it to whoever
started it. Posted as a value, it would be any pair of tokens - a Codex CLI's own
grant among them, whose single-use refresh token then signs the CLI and the platform
out of each other.
"""

SecretValue = Annotated[
    NoSecret
    | ApiKeySecret
    | AzureOpenAISecret
    | AwsCredentialsSecret
    | GcpServiceAccountSecret
    | GithubOAuthAppSecret
    | GithubAppSecret
    | GoogleOAuthAppSecret
    | SlackOAuthAppSecret
    | McpOAuthClientSecret
    | GitTokenSecret
    | EntraAppSecret
    | DropboxAppSecret
    | SmtpAccountSecret
    | WebhookCredentialsSecret
    | HttpCredentialSecret
    | MicrosoftOAuthAppSecret
    | OpenAICodexSecret
    | OpenAIChatGPTSecret
    | MemberAssertionKeySecret,
    Field(discriminator="kind"),
]
"""What the runtime holds - :data:`StorableSecret` plus "there is no credential"."""

STORABLE_KINDS: frozenset[SecretKind] = frozenset(SecretKind) - {SecretKind.NONE}

_STORABLE_ADAPTER: TypeAdapter[StorableSecret] = TypeAdapter(StorableSecret)


def seal_secret(
    value: StorableSecret, *, scope: VaultScope, key_version: int | None = None
) -> SealedSecret:
    """Seal a typed secret into one envelope.

    The whole payload is sealed as a single JSON document rather than field by
    field, so a credential cannot be half-rotated and the non-secret fields
    (region, endpoint, API version) cannot be edited without the key that
    belongs with them.
    """
    sealed = seal(value.model_dump_json(), scope=scope, key_version=key_version)
    # The vault's hint is the last four characters of what it sealed, which for
    # a JSON document is punctuation. Each kind knows which of its fields
    # identifies it.
    return replace(sealed, hint=value.hint)


def unseal_secret(
    ciphertext: str, *, kind: SecretKind, scope: VaultScope, key_version: int = 1
) -> StorableSecret:
    """Open an envelope and check it holds the kind the row claims.

    Raises:
        BadRequestError: If the envelope cannot be opened, holds something that
            is not a secret payload, or holds a different kind than the column
            says - which would mean a row was edited underneath the schema.
    """
    try:
        value = _STORABLE_ADAPTER.validate_json(
            unseal(ciphertext, scope=scope, key_version=key_version)
        )
    except ValidationError:
        # A `ValidationError` message embeds the offending input - here the
        # decrypted credential - so it must reach neither a log line nor a span.
        # `from None`, not `from exc`: chaining would keep the plaintext in the
        # traceback (#21).
        raise BadRequestError(
            message="Stored secret is not a usable payload",
            details={"recorded": kind.value},
        ) from None
    if value.kind is not kind:
        raise BadRequestError(
            message="Stored secret does not match its recorded kind",
            details={"recorded": kind.value, "sealed": value.kind.value},
        )
    return value


def unseal_kind[Kind: _SecretBase](
    ciphertext: str, *, model: type[Kind], scope: VaultScope, key_version: int = 1
) -> Kind:
    """Open an envelope as one specific kind - for a caller that only takes that kind.

    `unseal_secret` answers with the union of every kind, which a caller holding a
    row it already filtered by kind would otherwise have to narrow again. The same
    refusal, and the same care that the plaintext reaches no message.

    Raises:
        BadRequestError: The envelope cannot be opened or does not hold that kind.
    """
    try:
        return model.model_validate_json(unseal(ciphertext, scope=scope, key_version=key_version))
    except ValidationError:
        raise BadRequestError(
            message="Stored secret is not a usable payload", details={"recorded": model.__name__}
        ) from None


class SecretKindInfo(BaseModel):
    """One kind as the Builder and the Settings forms render it.

    Served from the API so the frontend generates its forms from the same schema
    the backend validates against, rather than from a second list that drifts.
    """

    model_config = ConfigDict(frozen=True)

    kind: SecretKind
    name: str
    description: str
    json_schema: dict[str, Any]


_KIND_MODELS: dict[SecretKind, type[BaseModel]] = {
    SecretKind.API_KEY: ApiKeySecret,
    SecretKind.WEBHOOK_CREDENTIALS: WebhookCredentialsSecret,
    SecretKind.AZURE_OPENAI: AzureOpenAISecret,
    SecretKind.AWS_CREDENTIALS: AwsCredentialsSecret,
    SecretKind.GCP_SERVICE_ACCOUNT: GcpServiceAccountSecret,
    SecretKind.GITHUB_OAUTH_APP: GithubOAuthAppSecret,
    SecretKind.GITHUB_APP: GithubAppSecret,
    SecretKind.GOOGLE_OAUTH_APP: GoogleOAuthAppSecret,
    SecretKind.SLACK_OAUTH_APP: SlackOAuthAppSecret,
    SecretKind.MCP_OAUTH_CLIENT: McpOAuthClientSecret,
    SecretKind.GIT_TOKEN: GitTokenSecret,
    SecretKind.ENTRA_APP: EntraAppSecret,
    SecretKind.DROPBOX_APP: DropboxAppSecret,
    SecretKind.HTTP_CREDENTIAL: HttpCredentialSecret,
    SecretKind.SMTP_ACCOUNT: SmtpAccountSecret,
    SecretKind.MICROSOFT_OAUTH_APP: MicrosoftOAuthAppSecret,
    SecretKind.OPENAI_CODEX: OpenAICodexSecret,
    SecretKind.OPENAI_CHATGPT: OpenAIChatGPTSecret,
    SecretKind.MEMBER_ASSERTION_KEY: MemberAssertionKeySecret,
}

_KIND_LABELS: dict[SecretKind, tuple[str, str]] = {
    SecretKind.WEBHOOK_CREDENTIALS: (
        "Webhook credentials",
        "A username and password for verifying incoming webhooks only.",
    ),
    SecretKind.MCP_OAUTH_CLIENT: (
        "MCP OAuth client",
        "A pre-registered OAuth application for one MCP server. Store it organization-visible so each member only signs in.",
    ),
    SecretKind.OPENAI_CHATGPT: (
        "ChatGPT plan usage (official)",
        "An application-specific ChatGPT grant for the public Responses API. Requires an eligible deployment; independent of Codex sign-in.",
    ),
    SecretKind.SMTP_ACCOUNT: (
        "SMTP account",
        "Send workflow emails through your own mail server. Server, sender and credentials are stored together.",
    ),
    SecretKind.API_KEY: ("API key", "A single token, sent as-is to the service."),
    SecretKind.AZURE_OPENAI: (
        "Azure OpenAI",
        "A key together with the deployment endpoint and the API version it is pinned to.",
    ),
    SecretKind.AWS_CREDENTIALS: (
        "AWS credentials",
        "An access key id, its secret access key and a region - for Bedrock and other AWS APIs.",
    ),
    SecretKind.GCP_SERVICE_ACCOUNT: (
        "Google service account",
        "The service account JSON downloaded from the Google Cloud console.",
    ),
    SecretKind.GITHUB_OAUTH_APP: (
        "GitHub OAuth App",
        "A GitHub OAuth App's client id and secret, used to connect a GitHub "
        "account for repository webhooks.",
    ),
    SecretKind.GITHUB_APP: (
        "GitHub App",
        "A GitHub App's id, private key and webhook secret. Installed on chosen "
        "repositories with scoped permissions, and delivering without a "
        "per-repository hook.",
    ),
    SecretKind.SLACK_OAUTH_APP: (
        "Slack OAuth app",
        "An internal Slack app's client id and secret for connecting workspace accounts.",
    ),
    SecretKind.GOOGLE_OAUTH_APP: (
        "Google OAuth client",
        "A Google OAuth client's id and secret, used to connect a mailbox an agent is run by.",
    ),
    SecretKind.GIT_TOKEN: (
        "Git access token",
        "A token that reads repositories over HTTPS, and the one host it may be sent to.",
    ),
    SecretKind.ENTRA_APP: (
        "Microsoft Entra app",
        "An app registration's tenant, client id and client secret - for reading "
        "SharePoint sites and OneDrive folders through Microsoft Graph.",
    ),
    SecretKind.DROPBOX_APP: (
        "Dropbox app",
        "A Dropbox app's key and secret and the refresh token one account granted it - "
        "for reading Dropbox folders into a knowledge base.",
    ),
    SecretKind.HTTP_CREDENTIAL: (
        "HTTP credential",
        "A token a workflow's HTTP step sends, and the origins it may be sent to.",
    ),
    SecretKind.MICROSOFT_OAUTH_APP: (
        "Microsoft OAuth app",
        "An app registration's tenant, client id and client secret, used to connect "
        "an Outlook mailbox a trigger reads.",
    ),
    SecretKind.OPENAI_CODEX: (
        "ChatGPT sign-in",
        "A ChatGPT subscription's sign-in, for running models on the Codex backend. "
        "Stored by signing in with ChatGPT rather than typed.",
    ),
    SecretKind.MEMBER_ASSERTION_KEY: (
        "Member assertion key",
        "The key a model profile signs, on each request, which member a run is for - "
        "shared with the model gateway that verifies it.",
    ),
}


def describe_kind(kind: SecretKind) -> str:
    """A kind's own label, for a refusal that names what to add.

    "Add an org-visible Google OAuth client secret in Vault" is actionable where
    "add a google_oauth_app" asks the reader to translate an identifier.
    """
    return _KIND_LABELS[kind][0]


def describe_kinds() -> list[SecretKindInfo]:
    """Every storable kind with the schema its form is generated from."""
    return [
        SecretKindInfo(
            kind=kind,
            name=_KIND_LABELS[kind][0],
            description=_KIND_LABELS[kind][1],
            json_schema=model.model_json_schema(),
        )
        for kind, model in _KIND_MODELS.items()
    ]


class SecretCondition(BaseModel):
    """When a declared secret is actually required, as data rather than code.

    A predicate would be shorter to write and impossible to ship: the Builder
    has to ask for a key at exactly the moments the server will demand one, and
    a lambda cannot cross the wire. So the rule is a value - "this config field
    equals one of these" - evaluated by the same definition on both sides.

    It is deliberately the simplest thing that covers the real case: a capability
    offering several providers where only some authenticate. Anything more
    expressive would be a rules engine nobody can read at a glance.
    """

    model_config = ConfigDict(frozen=True)

    field: str = Field(description="Which config field decides")
    equals: tuple[str, ...] = Field(description="Values of that field that need a secret")

    def is_met(self, config: BaseModel | None) -> bool:
        """Whether this configuration needs the secret."""
        if config is None:
            return False
        return str(getattr(config, self.field, None)) in self.equals


class PurposesByValue(BaseModel):
    """Which services a key may be for, by the value of one config field.

    `required_when` doubles as the purpose where the gating field's values *are*
    service ids - web search's `tavily`. A field whose values are not, and that
    decides the key on every value, needs the translation written down: the coding
    agent's `claude_code` runs on an Anthropic key and its `codex` on an OpenAI key
    or a ChatGPT sign-in. Data for the same reason a condition is: the Builder's
    picker narrows on exactly what publish will accept (#2485).
    """

    model_config = ConfigDict(frozen=True)

    field: str = Field(description="Which config field decides")
    purposes: dict[str, tuple[str, ...]] = Field(
        description=(
            "For each value of that field, the purposes a key for it may have. "
            "`custom` is always accepted besides these; a value missing here "
            "narrows nothing."
        )
    )
    open_when_set: dict[str, str] = Field(
        default_factory=dict,
        description=(
            "For a value of that field, another config field which, once set, "
            "points the key at an endpoint the platform cannot name - Claude "
            "Code's `base_url` - so any key fits."
        ),
    )


class SentTo(BaseModel):
    """A config field holding an address the capability sends its key to.

    Typed by whoever edits the spec, so the key goes there only when it is stored
    for it - publish and the build both ask `SecretRequirement.addresses`.
    """

    model_config = ConfigDict(frozen=True)

    field: str = Field(description="The config field holding the address")
    when: SecretCondition | None = Field(
        default=None, description="The configurations that send the key there; null means all"
    )


class SecretRequirement(BaseModel):
    """A secret a capability needs, as it declares it in `register(...)`.

    A capability names a *kind*, never an instance: the code says "I need an API
    key", the configuration says which one, and neither the model nor the person
    writing the spec can turn that into a different shape of credential.
    """

    model_config = ConfigDict(frozen=True)

    kind: SecretKind
    description: str = Field(description="What the secret is for, shown next to the picker")
    purpose: str | None = Field(
        default=None,
        description=(
            "Which service in the deployment's catalog this key is for - a "
            "`services.json` id such as `llamaparse`. It is what narrows the picker from "
            "every key of the right *kind* to the ones that would actually work, and "
            "what a key created from the picker is stored under. Null where the "
            "capability offers several services and `required_when` already names "
            "the chosen one, which is the case web search covers."
        ),
    )
    required_when: SecretCondition | None = Field(
        default=None,
        description=(
            "When this is set, the secret is needed only for the configurations it "
            "names; null means always. Web search takes a key for Tavily and none "
            "for DuckDuckGo, and both the Builder and publish validation read this."
        ),
    )
    optional_when: SecretCondition | None = Field(
        default=None,
        description=(
            "Configurations that may use a secret without needing one, so the Builder "
            "offers the picker with a 'none' choice. A browser's proxy may sign in "
            "with a username and password or be reached without one."
        ),
    )
    purposes_by: PurposesByValue | None = Field(
        default=None,
        description=(
            "Which services the key may be for, by a config field whose values are "
            "not service ids themselves. Read before `required_when` and `purpose`."
        ),
    )
    also_accepts: tuple[SecretKind, ...] = Field(
        default=(),
        description=(
            "Further kinds that satisfy the requirement besides `kind`. The coding "
            "agent takes an API key or a ChatGPT sign-in, and the Builder offers both."
        ),
    )
    sent_to: tuple[SentTo, ...] = Field(
        default=(),
        description=(
            "Config fields naming an address the key is sent to - a gateway, a hosted "
            "browser, a proxy. The key goes there only when it is stored for it."
        ),
    )

    def addresses(self, config: BaseModel | None) -> list[str]:
        """The addresses this configuration sends the key to, as typed."""
        if config is None:
            return []
        return [
            str(address)
            for target in self.sent_to
            if (target.when is None or target.when.is_met(config))
            and (address := getattr(config, target.field, None))
        ]

    def accepts(self, kind: str) -> bool:
        """Whether a secret of `kind` satisfies this requirement."""
        return kind == self.kind.value or kind in {also.value for also in self.also_accepts}

    def purposes_for(self, config: BaseModel | None) -> tuple[str, ...] | None:
        """Which services a key for this configuration may be for, or `None`.

        The Builder's `purposesOf` reads the same three sources in the same order.
        A field mapped to purposes says so outright, unless the endpoint field
        named for its value is set, when nothing narrows. Otherwise a capability
        offering several services gates its key on the choice, so the conditional
        field *is* the service; and one with a single service names it. `custom`
        fits any of them, which is the caller's to allow.
        """
        if self.purposes_by is not None and config is not None:
            value = str(getattr(config, self.purposes_by.field, None))
            endpoint = self.purposes_by.open_when_set.get(value)
            if endpoint is not None and getattr(config, endpoint, None):
                return None
            mapped = self.purposes_by.purposes.get(value)
            if mapped is not None:
                return mapped
        if self.required_when is not None and config is not None:
            chosen = getattr(config, self.required_when.field, None)
            if isinstance(chosen, str) and chosen:
                return (chosen,)
        return None if self.purpose is None else (self.purpose,)

    @model_validator(mode="after")
    def _a_requirement_is_for_a_real_secret(self) -> SecretRequirement:
        if self.kind is SecretKind.NONE:
            raise ValueError("A capability cannot require the 'none' kind - that is no secret")
        return self
