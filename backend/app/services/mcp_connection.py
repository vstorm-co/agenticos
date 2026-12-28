"""Business logic for MCP server connections, personal and organization-wide.

A connection is a row pointing at a remote MCP server (streamable HTTP or SSE,
inferred from the URL). Two kinds share this service because they share almost
everything - URL validation, the probe, toolset building - and differ in exactly
two places, both of which are the point:

*Who owns it.* A personal connection (Settings → Your connections) is scoped to
one member and reached only by their own assistant. An organization connection
is scoped to the organization, gated on `connections:manage`, and is the only
kind an agent spec may bind - a published agent that answered differently
depending on whose session ran it could not be reviewed or reasoned about.

*Who its credential is sealed for.* Both go through :mod:`app.core.vault`; what
differs is the scope the envelope is bound to. An organization token is bound to
the organization, so a ciphertext lifted into another tenant's row fails to
unwrap. A personal one is bound to the *member* - not to an organization,
because a personal connection has none and its owner may belong to several, so
binding it to whichever was active when they added it would make the token
unreadable the moment they switched. Neither is encrypted with a deployment-wide
key any more; that gave a ciphertext no owner at all.

The service also owns SSRF validation of submitted URLs (same policy as
webhooks, except for the MCP allowlist - `MCP_ALLOWED_HOSTS` plus
`OUTBOUND_PRIVATE_ALLOWLIST`: a host it admits may answer a private address, is
still resolved with every answer checked, and the OAuth flow of such a
connection may reach the listed hosts), the
connectivity test that discovers a server's tools, and building per-turn agent
toolsets - either from the user's own enabled connections (the general
assistant) or from the organization-scoped ones a published agent's spec names.
"""

import asyncio
import base64
import hashlib
import json
import logging
import re
import secrets
from collections import Counter
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Literal
from uuid import UUID, uuid4

from mcp.shared.auth import OAuthToken
from pydantic import SecretStr, TypeAdapter
from pydantic_ai.toolsets import CombinedToolset
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value

from app.agents import mcp_oauth
from app.agents.connect_on_use import OwnAccountGap, ServiceOutcome
from app.agents.mcp import (
    AuthorityChecked,
    LeftOutOnClash,
    McpServerSpec,
    McpSourceIdentity,
    McpToolInfo,
    ToolOrigins,
    UsableChecked,
    fitted_tool_name,
    platform_spec,
    prefix_collisions,
    probe_error_message,
    probe_mcp_server,
    probe_toolsets,
    tool_prefix,
    validate_mcp_url,
)
from app.agents.mcp_apps import binding_key
from app.agents.mcp_oauth import McpOAuthPayload, OAuthError
from app.agents.spec import (
    McpServerRef,
    OrgMcpServerRef,
    PersonalMcpServerRef,
    PlatformMcpServerRef,
)
from app.core.audit import hold_housekeeping_then_audit, record_audit
from app.core.background import spawn_after_commit
from app.core.config import settings
from app.core.exceptions import (
    AlreadyExistsError,
    AuthorizationError,
    BadRequestError,
    ConflictError,
    ExternalServiceError,
    NotFoundError,
)
from app.core.field_errors import refused_field
from app.core.mail_credential import ImapCredential
from app.core.odoo_credential import OdooCredential
from app.core.permissions import AuthContext, Perm, Scope
from app.core.sanitize import UrlRefusedError
from app.core.secret_kinds import (
    GithubAppSecret,
    MicrosoftOAuthAppSecret,
    SecretKind,
    endpoint_origin,
)
from app.core.vault import (
    SealedSecret,
    VaultScope,
    VaultScopeKind,
    current_key_version,
    seal,
    unseal,
)
from app.db.locks import LockScope, hold_name
from app.db.models.mcp_connection import AUTHORIZATION_EXPIRED, McpConnection
from app.db.models.resource_grant import Visibility
from app.db.session import get_db_context, get_worker_db_context
from app.db.updates import writable
from app.repositories import (
    agent_trigger_repo,
    conversation_repo,
    mcp_connection_repo,
    mcp_registry_server_repo,
    organization_repo,
    organization_secret_repo,
    resource_grant_repo,
    watch_repo,
)
from app.repositories import workflow as workflow_repo
from app.schemas.mcp_connection import (
    McpConnectionArchiveImpact,
    McpConnectionCreate,
    McpConnectionUpdate,
    McpFieldTemplate,
    McpFieldTemplateRead,
    McpPersonalValues,
    McpSignInProbeResult,
    McpToolCallRead,
    OrgMcpConnectionCreate,
    OrgMcpConnectionUpdate,
    StoredMcpTemplate,
)
from app.schemas.resource_grant import AudienceChoice
from app.schemas.resource_usage import AgentUsage
from app.services import mcp_policy, portal_catalog, portals
from app.services.access import MCP_CONNECTION, accessible_ids, resolve_access
from app.services.authz import PrincipalService
from app.services.impersonation import refuse_binding_while_impersonating
from app.services.integrations import IntegrationSetup, slack_oauth
from app.services.mcp_catalog import (
    CatalogEntry,
    binding_name,
    get_entry,
    member_entry,
    template_entry,
    template_owner,
)
from app.services.mcp_identity import McpIdentityDispatch, McpIdentitySubject, supported_endpoint
from app.services.notifications import NotificationService
from app.services.organization_secret import OrganizationSecretService
from app.services.portals import github_app, github_oauth, google_oauth, microsoft_oauth
from app.services.portals.exceptions import PortalWriteNotGranted
from app.services.portals.github_app import GitHubAppPortalAdapter
from app.services.resource_usage import agents_binding_mcp, agents_using_mcp
from app.services.sharing import SharingService

if TYPE_CHECKING:
    from app.services.platform_mcp._projects import ProjectMcpContext

logger = logging.getLogger(__name__)

RECENT_CALLS = 50
"""How many of a server's latest tool calls its audit list shows."""


_GOOGLE_APIS = "https://www.googleapis.com"
"""Where a connected Google account's token is spent, for the grant's `url`."""


def _oauth_redirect_uri() -> str:
    """Where the provider sends the user back - a Next route that forwards the
    code + state to our (state-authenticated) callback endpoint."""
    return f"{settings.FRONTEND_URL.rstrip('/')}/api/me/mcp-connections/oauth/callback"


def _now_epoch() -> float:
    return datetime.now(UTC).timestamp()


def _refuse_token_left_behind(connection: McpConnection, update_data: dict[str, Any]) -> None:
    """A stored token does not follow its connection to another host.

    It was typed for one server, and a move by somebody who never saw it would
    hand it to whatever answers at the new one. So a move to another host names
    the token again, or clears it with an empty one; a new path on the same host
    keeps it.

    Raises:
        BadRequestError: On `auth_token`, for a move to another host that does
            not send it.
    """
    if (
        connection.auth_token is not None
        and "auth_token" not in update_data
        and endpoint_origin(update_data["url"]) != endpoint_origin(connection.url)
    ):
        raise refused_field(
            "auth_token",
            "Enter the token again: moving this connection to another host sends it there",
        )


async def _checked_url(url: str) -> str:
    """SSRF-check a submitted URL, refusing it as a 400 rather than a crash.

    `validate_mcp_url` raises `SSRFBlockedError`, which subclasses `ValueError`
    and which no handler in `app/api/exception_handlers.py` maps - so pasting a
    `localhost` server URL into the connection dialog answered 500 "An
    unexpected error occurred" with `details: null`, and left a traceback in the
    log, for a guard doing exactly what it is there for. The operator who could
    have fixed it in five seconds was told the platform had broken (#861).

    `details` names the field rather than repeating the address, and the reason
    is the validator's own message, which names a host and never a URL - a URL
    carries a key in its query string (#840).

    Which is why this catches `UrlRefusedError` and not `ValueError`. Only the
    narrower type is a refusal *written here* and so safe to quote; a bare
    `ValueError` escaping the validator is the standard library talking about
    the caller's own text - `Port could not be cast to integer value as
    'client_secret=...'` - and quoting that would put a query-string secret in
    the response body. Nothing below the validator can raise one today, so there
    is no second branch to answer with a controlled sentence: if that changes,
    it is a bug and the generic 500 is the honest answer, since the traceback
    goes to the log and the body stays empty. `tests/test_ssrf.py` fails on a
    refusal that is not a `UrlRefusedError`.

    Every caller passes a connection's own address - the four that save it,
    `probe_sign_in` and `_oauth_start` - so the MCP allowlist
    (`MCP_ALLOWED_HOSTS` plus `OUTBOUND_PRIVATE_ALLOWLIST`) is honoured for all of
    them. A listed host is still resolved, and only one that does not resolve yet
    is accepted unseen. The OAuth discovery after the last two reaches a listed
    host exactly when the connection's own host is one (`mcp_oauth.discover`).

    Raises:
        BadRequestError: If the URL is malformed or points inside the
            deployment's network.
    """
    try:
        return await validate_mcp_url(url, honour_allowlist=True)
    except UrlRefusedError as exc:
        # Ours to quote, in the log as much as in the body - see the docstring.
        logger.warning("MCP server URL refused: %s", exc)
        raise refused_field("url", f"This MCP server URL cannot be used: {exc}") from exc


def _revealed(value: SecretStr | None) -> str | None:
    """A stored credential as the provider wants it on the wire."""
    return None if value is None else value.get_secret_value()


def _refuse_a_client_this_server_will_not_authenticate(server: mcp_oauth.DiscoveredServer) -> None:
    """Refuse a pre-registered confidential client this flow cannot authenticate.

    Dynamic registration tells the server how the client will authenticate.
    For a client registered by hand with a secret, `exchange_code` and
    `refresh_tokens` put `client_secret` in the form body. A client configured
    for `client_secret_basic` would pass consent and then fail every token
    request. Checking here lets the operator correct the client before consent.

    Silence is taken as consent: RFC 8414 makes
    `token_endpoint_auth_methods_supported` optional and defaults it to
    `client_secret_basic`, but servers that omit it in practice accept the body
    form, and refusing all of them would refuse the case this exists for.
    """
    methods = server.metadata.token_endpoint_auth_methods_supported
    if methods is not None and "client_secret_post" not in methods:
        raise OAuthError(
            "This server does not accept a client secret in the token request body "
            f"(it allows {', '.join(sorted(methods))}), and that is the only way this "
            "flow sends one. Register the client for client_secret_post, or connect it "
            "without a secret."
        )


def _apply_token(payload: McpOAuthPayload, token: OAuthToken) -> McpOAuthPayload:
    """Fold a fresh token grant/refresh into the stored payload."""
    return payload.model_copy(
        update={
            "access_token": SecretStr(token.access_token),
            # A refresh response may omit refresh_token - keep the existing one.
            "refresh_token": (
                SecretStr(token.refresh_token) if token.refresh_token else payload.refresh_token
            ),
            "expires_at": (
                _now_epoch() + token.expires_in if token.expires_in is not None else None
            ),
            "scope": token.scope or payload.scope,
            "code_verifier": None,
        }
    )


async def _complete_mcp_flow(
    payload: McpOAuthPayload, code: str
) -> tuple[McpOAuthPayload, list[str] | None]:
    """Exchange a code through the discovery flow and fold the tokens in.

    The PKCE `code_verifier` is what makes this an MCP-discovery payload; its
    absence is a pending flow that can no longer be completed (a rotated master
    key left the verifier unreadable), which the user restarts rather than 500s on.
    """
    if not payload.code_verifier:
        raise OAuthError("This authorization session is no longer valid - start again.")
    token = await mcp_oauth.exchange_code(
        token_endpoint=payload.token_endpoint,
        client_id=payload.client_id,
        client_secret=_revealed(payload.client_secret),
        code=code,
        code_verifier=payload.code_verifier,
        redirect_uri=payload.redirect_uri,
        resource=payload.resource,
        server_url=payload.server_url,
    )
    payload = _apply_token(payload, token)
    return payload, (payload.scope.split() if payload.scope else None)


def _same_account(kept: dict[str, Any] | None, fresh: dict[str, Any] | None) -> bool:
    """Whether a kept poll cursor was read from the account a fresh snapshot names.

    Unknown counts as different - an older cursor naming no account, or a
    snapshot the provider could not answer: starting from now costs minutes of
    mail, keeping another account's position costs the grant.
    """
    if kept is None or fresh is None:
        return False
    account = kept.get("account")
    return isinstance(account, str) and bool(account) and account == fresh.get("account")


async def _initial_poll_cursor(*, portal_key: str, access_token: str) -> dict[str, Any] | None:
    """Where a freshly consented polled grant starts reading, or None.

    The adapter's own no-cursor poll is the snapshot - "the mailbox as of now,
    nothing to emit" - taken at consent so mail arriving before the first
    heartbeat lands *after* the boundary instead of inside it. Best-effort: a
    provider that cannot answer leaves the cursor to the first poll, whose only
    cost is the pre-heartbeat window this exists to close.
    """
    adapter = portals.get_adapter(portal_key)
    if adapter is None:
        return None
    try:
        read = await adapter.poll(access_token=access_token, cursor=None)
    except portals.PortalError:
        logger.warning("portal_initial_cursor_failed", extra={"portal_key": portal_key})
        return None
    return read.cursor


async def _complete_google_flow(
    payload: McpOAuthPayload, code: str
) -> tuple[McpOAuthPayload, list[str] | None]:
    """Exchange a code through Google's OAuth flow and fold the token in.

    Unlike GitHub's, a Google access token *expires* - an hour - so the refresh
    token and the expiry are both carried, and the shared `_refresh_under_lock`
    spends them when a poll finds the token stale. That is the whole reason a
    portal grant lives in this table rather than a new one.

    The granted scopes come from Google's space-separated `scope` response, which
    is what the account actually consented to: consent is per scope and a person
    can withhold one, so the poller has to know what it got before it reads a
    mailbox it may not have been given.
    """
    try:
        token = await google_oauth.exchange_code(
            client_id=payload.client_id,
            client_secret=_revealed(payload.client_secret) or "",
            code=code,
            redirect_uri=payload.redirect_uri,
        )
    except google_oauth.GoogleOAuthError as exc:
        raise OAuthError(str(exc)) from exc
    payload = payload.model_copy(
        update={
            "access_token": SecretStr(token.access_token),
            # Kept where Google sent one. Without `access_type=offline` it does not,
            # and a grant with no refresh token stops working in an hour with
            # nothing to say why - which is why the consent URL asks for it. A
            # re-consent that omits one falls back to the live payload's, in the
            # callback, where that payload is in hand.
            "refresh_token": SecretStr(token.refresh_token) if token.refresh_token else None,
            "expires_at": (
                None if token.expires_in is None else _now_epoch() + float(token.expires_in)
            ),
            "code_verifier": None,
        }
    )
    return payload, (token.granted_scopes or None)


async def _complete_microsoft_flow(
    payload: McpOAuthPayload, code: str
) -> tuple[McpOAuthPayload, list[str] | None]:
    """Exchange a code through Microsoft's OAuth flow and fold the token in.

    Google's shape: an access token that expires in about an hour, a refresh token
    `offline_access` asked for, and the scopes the account actually consented to.
    The tenant's token endpoint was fixed when the flow started, from the app
    registration in the vault, and travels in the pending payload, with the PKCE
    verifier the consent URL was built from.
    """
    if not payload.code_verifier:
        raise OAuthError("This authorization session is no longer valid - start again.")
    try:
        token = await microsoft_oauth.exchange_code(
            token_endpoint=payload.token_endpoint,
            client_id=payload.client_id,
            client_secret=_revealed(payload.client_secret) or "",
            code=code,
            redirect_uri=payload.redirect_uri,
            scopes=(payload.scope or "").split(),
            code_verifier=payload.code_verifier,
        )
    except microsoft_oauth.MicrosoftOAuthError as exc:
        raise OAuthError(str(exc)) from exc
    payload = payload.model_copy(
        update={
            "access_token": SecretStr(token.access_token),
            "refresh_token": SecretStr(token.refresh_token) if token.refresh_token else None,
            "expires_at": (
                None if token.expires_in is None else _now_epoch() + float(token.expires_in)
            ),
            "code_verifier": None,
        }
    )
    return payload, (token.granted_scopes or None)


async def _complete_github_flow(
    payload: McpOAuthPayload, code: str
) -> tuple[McpOAuthPayload, list[str] | None]:
    """Exchange a code through GitHub's OAuth App flow and fold the token in.

    A classic OAuth App token neither refreshes nor expires, so both fields are
    cleared rather than carried; the granted scopes come from GitHub's own
    comma-separated `scope`, which is what the account actually consented to. The
    provider-specific failure is re-raised as :class:`OAuthError` so the shared
    callback route reports it the same way as a discovery-flow failure.
    """
    try:
        token = await github_oauth.exchange_code(
            client_id=payload.client_id,
            client_secret=_revealed(payload.client_secret) or "",
            code=code,
            redirect_uri=payload.redirect_uri,
        )
    except github_oauth.GithubOAuthError as exc:
        raise OAuthError(str(exc)) from exc
    payload = payload.model_copy(
        update={
            "access_token": SecretStr(token.access_token),
            "refresh_token": None,
            "expires_at": None,
            "code_verifier": None,
        }
    )
    return payload, (token.granted_scopes or None)


def connection_scope(connection: McpConnection) -> VaultScope:
    """Whose envelope this connection's secrets are sealed under.

    Raises:
        BadRequestError: If the row has no owner for its scope. Both cases are
            forbidden by a check constraint and impossible through the API, so
            the only way to reach either is corrupted data - which must fail
            rather than quietly fall through to the other scope and report
            "wrong master key" about a row that was never sealed with it.
    """
    if connection.scope == "org":
        if connection.organization_id is None:
            raise BadRequestError(message="Organization-scoped connection has no organization")
        return VaultScope.organization(connection.organization_id)
    if connection.user_id is None:
        raise BadRequestError(message="Personal connection has no owner")
    return VaultScope.user(connection.user_id)


def _seal_for(connection: McpConnection, plaintext: str) -> SealedSecret:
    return seal(
        plaintext, scope=connection_scope(connection), key_version=connection.secret_key_version
    )


def _decode_payload(connection: McpConnection, encrypted: str | None) -> McpOAuthPayload | None:
    """Open a stored OAuth payload, or None if it can't be read.

    An unreadable payload means the master key was rotated (or the row was
    tampered with). That's a dead connection the user has to re-authorize, not
    a reason to fail the chat turn.
    """
    if not encrypted:
        return None
    try:
        return McpOAuthPayload.model_validate_json(
            unseal(
                encrypted,
                scope=connection_scope(connection),
                key_version=connection.secret_key_version,
            )
        )
    except Exception:
        logger.warning("Cannot decrypt OAuth payload for MCP connection %r", connection.name)
        return None


async def _same_direct_oauth_account(previous: McpOAuthPayload, fresh: McpOAuthPayload) -> bool:
    """Confirm both grants authenticate the same provider subject under the same app."""
    if (
        previous.bridge_url
        or fresh.bridge_url
        or previous.provider != fresh.provider
        or previous.client_id != fresh.client_id
        or previous.token_endpoint != fresh.token_endpoint
    ):
        return False
    old_token, new_token = _revealed(previous.access_token), _revealed(fresh.access_token)
    if not old_token or not new_token:
        return False
    if fresh.provider == "google":
        account_subject = google_oauth.account_subject
    elif fresh.provider == "microsoft":
        account_subject = microsoft_oauth.account_subject
    else:
        return False
    old_subject = await account_subject(old_token)
    return old_subject is not None and old_subject == await account_subject(new_token)


# Where a polled portal's grant is spent. `mcp_connections.url` is not nullable
# and a portal row has no MCP server to name, so it carries the API the token is
# actually used against - which is the honest answer to "what does this connection
# point at". A portal added here needs a row; one absent from it cannot be polled,
# and `oauth_start_for_polled_portal` would raise a `KeyError` before writing
# anything, which is the loud failure a silent empty string would not be.
_POLLED_PORTAL_URL = {
    "google": "https://gmail.googleapis.com",
    "google_calendar": "https://www.googleapis.com/calendar",
    "google_drive": "https://www.googleapis.com/drive",
    "microsoft": "https://graph.microsoft.com",
    "microsoft_files": "https://graph.microsoft.com",
    "outlook_calendar": "https://graph.microsoft.com",
}

_GITHUB_APP_GRANT_URL = "https://api.github.com"
"""What a GitHub App grant records as its address.

The column is not nullable and every other grant points at the server it talks
to, so this points at the one an installation token is spent against. Nothing
resolves a connection by it - the App grant is found by its portal key and its
installation id - and inventing a per-installation URL would imply a lookup that
does not exist.
"""

# How many grants one tick takes. How stale a grant's `polled_at` must be before a
# tick claims it again is the grant's own `poll_interval_minutes`. The batch bounds
# a tick's cost on a deployment with many connected mailboxes - the rest are
# claimed by the next tick, oldest first, so nothing starves.
_POLL_BATCH = 50


GRANT_REVOKED = (
    "The account no longer grants access - reconnect it, then turn its triggers back on."
)
"""What a polled grant's card says once the provider has refused it for good."""


@dataclass(frozen=True)
class RevokedGrant:
    """A polled grant the provider no longer honours: it needs a new consent."""


def grant_needs_consent(connection: McpConnection) -> bool:
    """True when nothing but a new consent can make this grant usable again.

    No readable payload, no access token, or one that has expired with no refresh
    token left to renew it - which is also what a refresh refused as
    `invalid_grant` leaves behind, since that token is dropped.
    """
    payload = _decode_payload(connection, connection.oauth_payload)
    if payload is None or not payload.access_token:
        return True
    return not _token_is_fresh(payload) and payload.refresh_token is None


def _token_is_fresh(payload: McpOAuthPayload) -> bool:
    """True when the stored access token is good for at least the skew window."""
    return (
        payload.expires_at is None
        or _now_epoch() < payload.expires_at - mcp_oauth.TOKEN_EXPIRY_SKEW_SECS
    )


def _same_refresh_target(expected: McpConnection, live: McpConnection) -> bool:
    """Never send a newly rotated credential through a stale binding."""
    return (
        connection_scope(expected) == connection_scope(live)
        and expected.url == live.url
        and expected.auth_type == live.auth_type
        and expected.is_enabled == live.is_enabled
        and expected.archived_at == live.archived_at
        and expected.purpose == live.purpose
        and expected.authorization_generation == live.authorization_generation
        and set(expected.granted_scopes or []) == set(live.granted_scopes or [])
    )


async def _refresh_under_lock(
    connection: McpConnection, *, rejected: str | None = None
) -> str | None:
    """Finish provider rotation and its commit even if the requesting run stops."""
    task = asyncio.create_task(
        _refresh_transaction(connection, rejected=rejected), name="mcp-oauth-refresh"
    )
    try:
        await asyncio.wait({task})
        return task.result()
    except asyncio.CancelledError:
        while not task.done():
            try:
                await asyncio.wait({task})
            except asyncio.CancelledError:
                continue
        if not task.cancelled() and task.exception() is not None:
            logger.error(
                "mcp_refresh_settlement_failed",
                extra={"error_type": type(task.exception()).__name__},
            )
        raise


async def _refresh_transaction(
    connection: McpConnection, *, rejected: str | None = None
) -> str | None:
    # A separate NullPool connection cannot be starved by requesting runs holding
    # all API-pool connections while they wait for their credential's commit.
    try:
        async with get_worker_db_context() as db:
            locked = await mcp_connection_repo.get_for_token_refresh(db, connection.id)
            if locked is None or not _same_refresh_target(connection, locked):
                return None
            token = await _rotate_token(db, locked, rejected=rejected)
    except Exception as exc:
        logger.error(
            "mcp_refresh_persistence_uncertain",
            extra={"connection_id": str(connection.id), "error_type": type(exc).__name__},
        )
        raise
    # The independent transaction already committed. Synchronize the caller's
    # view without scheduling an UPDATE that could overwrite a later rotation.
    set_committed_value(connection, "oauth_payload", locked.oauth_payload)
    return token


async def _rotate_token(
    db: AsyncSession, locked: McpConnection, *, rejected: str | None = None
) -> str | None:
    """Refresh under the independently owned transaction's row lock."""
    payload = _decode_payload(locked, locked.oauth_payload)
    if payload is None or not payload.access_token:
        return None
    if (locked.purpose == "account" or payload.organization_oauth_client) and (
        payload.account_source_organization_id is None
        or not await McpConnectionService(db)._account_source_current(
            locked, payload, payload.account_source_organization_id
        )
    ):
        return None
    held = _revealed(payload.access_token)
    if _token_is_fresh(payload) and held != rejected:
        return held  # another turn refreshed while we waited
    if not payload.refresh_token:
        return None
    try:
        if payload.bridge_url:
            from app.services.integrations import bridge

            grant = await bridge.token(payload)
            token = grant.token()
            payload = payload.model_copy(update={"bridge_receipt": grant.receipt})
        elif payload.provider == "slack":
            refreshed = await slack_oauth.refresh_user_token(
                client_id=payload.client_id,
                client_secret=_revealed(payload.client_secret) or "",
                refresh_token=payload.refresh_token,
            )
            token = OAuthToken(
                access_token=refreshed.access_token.get_secret_value(),
                refresh_token=_revealed(refreshed.refresh_token),
                expires_in=refreshed.expires_in,
                scope=refreshed.scope,
            )
        else:
            token = await mcp_oauth.refresh_tokens(
                token_endpoint=payload.token_endpoint,
                client_id=payload.client_id,
                client_secret=_revealed(payload.client_secret),
                refresh_token=payload.refresh_token.get_secret_value(),
                # Microsoft's v2.0 endpoint refuses RFC 8707's `resource`; the scopes
                # already say which API the token is for.
                resource=None
                if payload.provider in {microsoft_oauth.PROVIDER, "slack"}
                else payload.resource,
                scope=payload.scope,
                server_url=payload.server_url,
            )
    except mcp_oauth.OAuthGrantRevoked:
        # Dead for good, so it is dropped rather than spent again every minute:
        # with no refresh token the row reads as needing a new consent, which is
        # what it needs (`grant_needs_consent`).
        logger.warning("OAuth grant revoked for %r", locked.name)
        await mcp_connection_repo.update(
            db,
            db_connection=locked,
            update_data={
                "oauth_payload": _seal_for(
                    locked, payload.model_copy(update={"refresh_token": None}).model_dump_json()
                ).ciphertext
            },
        )
        return None
    except OAuthError as exc:
        logger.warning("OAuth token refresh failed for %r: %s", locked.name, exc)
        return None
    payload = _apply_token(payload, token)
    await mcp_connection_repo.update(
        db,
        db_connection=locked,
        update_data={"oauth_payload": _seal_for(locked, payload.model_dump_json()).ciphertext},
    )
    return _revealed(payload.access_token)


async def _oauth_access_token(connection: McpConnection) -> str | None:
    """A currently-valid access token for an OAuth connection, refreshing and
    persisting if needed. None when the connection isn't authorized yet, its
    token expired with no refresh path, or the payload can't be decrypted."""
    payload = _decode_payload(connection, connection.oauth_payload)
    if payload is None or not payload.access_token:
        return None  # not authorized yet, or an unreadable payload
    if payload.organization_oauth_client:
        async with get_worker_db_context() as db:
            if payload.account_source_organization_id is None or not await McpConnectionService(
                db
            )._account_source_current(connection, payload, payload.account_source_organization_id):
                return None
    if _token_is_fresh(payload):
        return _revealed(payload.access_token)
    if not payload.refresh_token:
        return None  # expired, no refresh token → user must re-authorize
    return await _refresh_under_lock(connection)


async def sweep_oauth_connections(db: AsyncSession) -> dict[str, int]:
    """Renew OAuth tokens that are about to expire, and mark the ones that cannot be.

    The lazy refresh in :func:`_oauth_access_token` is the load-bearing one and
    stays: it renews exactly when a token is needed, which no schedule can beat.
    What it cannot do is tell anybody *before* the fact. A refresh token that a
    provider has revoked - because the grant was withdrawn, or it sat unused
    past its own lifetime - is discovered by an agent, mid-run, in front of
    whoever asked the question.

    This is the sweep that finds it first. It touches only connections whose
    token is near expiry, so a fleet of healthy ones costs one query; and it
    writes `last_status` either way, so the UI can say "needs authorization"
    without waiting for somebody's run to fail.

    Returns a count per outcome, for the flow to log.
    """
    connections = await mcp_connection_repo.list_oauth_connections(db)
    counts = {"checked": 0, "refreshed": 0, "needs_authorization": 0, "skipped": 0}

    outcomes: list[tuple[McpConnection, bool]] = []
    for connection in connections:
        if not await mcp_policy.connection_allowed(db, connection):
            counts["skipped"] += 1
            continue
        payload = _decode_payload(connection, connection.oauth_payload)
        if payload is None or not payload.access_token:
            # Never authorized, or a payload this deployment cannot decrypt.
            # Neither is something a refresh can fix, and neither is news.
            counts["skipped"] += 1
            continue

        counts["checked"] += 1
        if _token_is_fresh(payload):
            counts["skipped"] += 1
            continue

        token = await _refresh_under_lock(connection) if payload.refresh_token else None
        healthy = token is not None
        outcomes.append((connection, healthy))

    for connection, healthy in sorted(outcomes, key=lambda item: item[0].id):
        await mcp_connection_repo.update(
            db,
            db_connection=connection,
            update_data={
                "last_status": "ok" if healthy else "error",
                "last_error": None if healthy else AUTHORIZATION_EXPIRED,
                "last_checked_at": datetime.now(UTC),
            },
        )
        counts["refreshed" if healthy else "needs_authorization"] += 1

    return counts


async def _reach(url: str, headers: dict[str, str]) -> tuple[list[McpToolInfo], str | None]:
    """The server's tools, or the sentence saying why it did not answer."""
    try:
        return await probe_mcp_server(url, headers), None
    except Exception as exc:
        return [], probe_error_message(exc)


async def _record_check(
    db: AsyncSession, connection: McpConnection, tools: list[McpToolInfo], error: str | None
) -> McpConnection:
    """Write one check's outcome where the console reads it."""
    checked_at = datetime.now(UTC)
    return await mcp_connection_repo.update(
        db,
        db_connection=connection,
        update_data={
            "last_status": "error" if error else "ok",
            "last_error": error,
            "last_checked_at": checked_at,
            "health_checked_at": checked_at,
            # Only on a probe that answered. A failed one says nothing about
            # what the server offers, and blanking the list would leave an
            # agent author with nothing to choose from because the server
            # was briefly unreachable.
            **({"last_tools": [asdict(tool) for tool in tools]} if error is None else {}),
        },
    )


async def record_reachability(
    db: AsyncSession, connection: McpConnection, *, reachable: bool
) -> None:
    """Open or close an organization server's outage, and say so once each way (#2100).

    Called by every check that reached the point of dialling the server - the
    console's test, the scheduled check, a run's probe before its turn. Most
    calls change nothing: the server is up and was, or down and was. The
    repository decides who opened or closed it, so concurrent checks agree on
    one notification. A member's own connection is nobody else's to be told
    about and is left alone.
    """
    if connection.scope != "org" or connection.organization_id is None:
        return
    if reachable == (connection.unreachable_since is None):
        return
    notifications = NotificationService(db)
    if reachable:
        since = await mcp_connection_repo.close_outage(db, connection=connection)
        if since is not None:
            await notifications.mcp_server_recovered(
                connection, organization_id=connection.organization_id, since=since
            )
        return
    now = datetime.now(UTC)
    if await mcp_connection_repo.open_outage(db, connection=connection, at=now):
        await notifications.mcp_server_down(
            connection, organization_id=connection.organization_id, since=now
        )


HEALTH_CHECK_EVERY = timedelta(minutes=15)
"""How often the scheduled sweep dials every enabled organization server."""
_HEALTH_CHECK_BATCH = 64
_HEALTH_CHECK_CONCURRENCY = 8


async def check_organization_servers(db: AsyncSession) -> dict[str, int]:
    """Probe an oldest-first batch with bounded network concurrency.

    Resolve credentials before writing rows. Session writes remain sequential;
    unusable credentials advance the check time without declaring an outage.
    """
    counts = {"answered": 0, "unreachable": 0, "skipped": 0}
    targets: list[tuple[McpConnection, dict[str, str]]] = []
    skipped: list[McpConnection] = []
    for connection in await mcp_connection_repo.list_org_servers_to_check(
        db, limit=_HEALTH_CHECK_BATCH
    ):
        headers = (
            await resolve_auth_headers(connection)
            if await mcp_policy.connection_allowed(db, connection)
            else None
        )
        if headers is None:
            counts["skipped"] += 1
            skipped.append(connection)
            continue
        targets.append((connection, headers))
    outcomes: list[tuple[list[McpToolInfo], str | None]] = []
    for offset in range(0, len(targets), _HEALTH_CHECK_CONCURRENCY):
        batch = targets[offset : offset + _HEALTH_CHECK_CONCURRENCY]
        outcomes.extend(await asyncio.gather(*(_reach(c.url, headers) for c, headers in batch)))
    writes = sorted(
        [(c, outcome) for (c, _), outcome in zip(targets, outcomes, strict=True)]
        + [(c, None) for c in skipped],
        key=lambda item: item[0].id,
    )
    for connection, outcome in writes:
        if outcome is None:
            await mcp_connection_repo.update(
                db,
                db_connection=connection,
                update_data={
                    "last_checked_at": datetime.now(UTC),
                    "health_checked_at": datetime.now(UTC),
                },
            )
            continue
        tools, error = outcome
        connection = await _record_check(db, connection, tools, error)
        await record_reachability(db, connection, reachable=error is None)
        counts["answered" if error is None else "unreachable"] += 1
    return counts


async def _record_run_reachability(observed: list[tuple[UUID, bool]]) -> None:
    """Record what a run's probes found, each server in its own short transaction.

    Off the run's own transaction on purpose: an outage write locks the
    server's row, and a run holding locks on several servers, in its own
    binding order, could deadlock with another run holding them in another.
    """
    for connection_id, reachable in observed:
        async with get_db_context() as db:
            connection = await mcp_connection_repo.get_by_id(db, connection_id)
            if connection is not None:
                await record_reachability(db, connection, reachable=reachable)


def _personal_credentials(entry: CatalogEntry | None, url: str, data: McpPersonalValues) -> str:
    """Only a reviewed, exact destination can receive personal fields."""
    if (
        not entry
        or not entry.personal_fields
        or entry.url != url
        or entry.field_revision != data.field_revision
    ):
        raise refused_field(
            "auth_fields", "Reload the server definition and authorize its fields again"
        )
    values = data.auth_fields or {}
    if set(values).difference(field.name for field in entry.personal_fields):
        raise refused_field("auth_fields", "Supply only the fields listed for this server")
    headers: dict[str, str] = {}
    for item in entry.personal_fields:
        value = _revealed(values.get(item.name))
        if not value and not item.required:
            continue
        if (
            not value
            or len(value) > 4096
            or not value.isascii()
            or not value.isprintable()
            or value != value.strip()
        ):
            raise refused_field(
                "auth_fields", "Check the required fields and use valid HTTP header values"
            )
        headers[item.header] = value
    return json.dumps([entry.field_revision, headers])


_HEADER_PAYLOAD = TypeAdapter(tuple[str, dict[str, str]])


async def resolve_auth_headers(connection: McpConnection) -> dict[str, str] | None:
    """Auth headers to reach *connection*, or None if it can't be used right now
    (OAuth not authorized / expired, or an undecryptable bearer token)."""
    if connection.auth_type == "oauth":
        token = await _oauth_access_token(connection)
        return {"Authorization": f"Bearer {token}"} if token else None
    if connection.auth_token is None:
        return None if connection.auth_type == "fields" else {}
    if not connection.account_authorized:
        # The master key that sealed it is gone; `unseal` would fail below anyway,
        # and `account_authorized` is the same answer the rendered list reads (#1443).
        return None
    try:
        token = unseal(
            connection.auth_token,
            scope=connection_scope(connection),
            key_version=connection.secret_key_version,
        )
    except Exception:
        logger.warning("Cannot decrypt auth token for MCP connection %r", connection.name)
        return None
    if connection.auth_type == "fields":
        key = connection.catalog_key or ""
        if connection.scope != "user" or not connection.user_id:
            return None
        if template_owner(key):
            async with get_db_context() as db:
                entry = await member_entry(db, key, connection.user_id)
        else:
            entry = get_entry(key)
        if not entry or entry.url != connection.url:
            return None
        revision, headers = _HEADER_PAYLOAD.validate_json(token)
        if revision != entry.field_revision:
            return None
        return headers
    return {"Authorization": f"Bearer {token}"}


@dataclass(frozen=True)
class AccountGrant:
    """A connected account's credentials for one run, secrets masked in any repr."""

    email: str
    client_id: str
    client_secret: SecretStr
    refresh_token: SecretStr
    scopes: frozenset[str]


def account_client_identity(account: McpConnection) -> tuple[UUID, UUID, UUID] | None:
    payload = _decode_payload(account, account.oauth_payload or account.oauth_pending_payload)
    if (
        payload is None
        or payload.account_source_organization_id is None
        or payload.account_source_secret_id is None
        or payload.account_source_generation is None
    ):
        return None
    return (
        payload.account_source_organization_id,
        payload.account_source_secret_id,
        payload.account_source_generation,
    )


def account_source_organization(account: McpConnection) -> UUID | None:
    if account.account_source_organization_id is not None:
        return account.account_source_organization_id
    payload = _decode_payload(account, account.oauth_payload or account.oauth_pending_payload)
    return None if payload is None else payload.account_source_organization_id


def refuse_archived_connection(connection: McpConnection) -> None:
    """Refuse to change or use an archived connection; it is restored first.

    Raises:
        BadRequestError: If the connection is archived.
    """
    if connection.archived_at is not None:
        raise BadRequestError(
            message="This connection is archived. Restore it first.",
            details={"connection_id": connection.id},
        )


def can_manage_shared_mcp(ctx: AuthContext) -> bool:
    """Templates and portal grants affect the organization, beyond a single owned row."""
    return PrincipalService.scope_for(ctx, Perm.MCP_MANAGE) >= Scope.SHARED


def _require_shared_mcp(ctx: AuthContext) -> None:
    if not can_manage_shared_mcp(ctx):
        raise AuthorizationError(
            message="Managing server templates or portal grants requires organization-wide MCP access",
            details={"permission": Perm.MCP_MANAGE.value, "minimum_scope": Scope.SHARED.value},
        )


class McpConnectionService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    def integration_setup(self, provider: str, *, write: bool = False) -> IntegrationSetup:
        from app.services.integrations import setup_for

        if provider not in {"google", "microsoft", "slack"}:
            raise BadRequestError(message="Unknown integration provider")
        return setup_for(provider, write=write)

    async def integration_setup_for(
        self, ctx: AuthContext, provider: str, *, write: bool = False
    ) -> IntegrationSetup:
        """Report the organization's OAuth prerequisite without opening or listing secrets.

        Ready means one organization-visible OAuth client is stored, not that
        the provider has approved the app or that consent will succeed.
        """
        setup = self.integration_setup(provider, write=write)
        clients = await organization_secret_repo.list_org_visible_by_kind(
            self.db, organization_id=ctx.organization_id, kind=setup.secret_kind
        )
        setup.oauth_client_status = (
            "missing" if not clients else "ready" if len(clients) == 1 else "ambiguous"
        )
        from app.services.integrations import bridge

        setup.bridge_status = await bridge.status(provider)
        return setup

    @staticmethod
    def account_credentials_source(account: McpConnection) -> Literal["own", "agenticos"]:
        payload = _decode_payload(account, account.oauth_payload or account.oauth_pending_payload)
        return "agenticos" if payload is not None and payload.bridge_url else "own"

    async def list_for_user(
        self, *, user_id: UUID, include_archived: bool = False
    ) -> tuple[list[McpConnection], int]:
        """One member's own connections, archived ones only when asked for."""
        rows, _ = await mcp_connection_repo.list_for_user(self.db, user_id=user_id)
        kept = [row for row in rows if include_archived or row.archived_at is None]
        return kept, len(kept)

    async def create(
        self, *, user_id: UUID, data: McpConnectionCreate, organization_id: UUID | None = None
    ) -> McpConnection:
        """Add one of the member's own connections, and put it on their account's trail."""
        await mcp_policy.require_server(
            self.db, organization_id, key=data.catalog_key, url=data.url
        )
        connection = await self._create_personal(user_id=user_id, data=data)
        await record_audit(
            self.db,
            actor_user_id=user_id,
            action="mcp_connection.created",
            target_type="mcp_connection",
            target_id=str(connection.id),
            details={"name": connection.name},
        )
        return connection

    async def _create_personal(self, *, user_id: UUID, data: McpConnectionCreate) -> McpConnection:
        """Store one member's own account on a server.

        Raises:
            BadRequestError: If `catalog_key` names neither a curated entry nor a
                mirrored registry row. The key is what a binding matches on to
                speak as this account, so a wrong one is a connection that
                silently never substitutes rather than an obvious mistake.
            AlreadyExistsError: If this member already has a connection by that
                name.
            AuthorizationError: When the request runs under an impersonation and a
                non-empty `auth_token` is supplied. The token is the administrator's
                own, sealed under the target's vault scope, and it would speak as
                the administrator's account, outlive the hour the impersonation is
                bounded to, and stand recorded against the target (#1492); refused,
                not audited.
        """
        key = data.catalog_key or ""
        entry = await member_entry(self.db, key, user_id) if template_owner(key) else get_entry(key)
        if data.catalog_key is not None and (
            not entry if template_owner(key) else not await self._known_catalog_key(key)
        ):
            raise BadRequestError(
                message=f"Unknown catalog server: {data.catalog_key}",
                details={"catalog_key": data.catalog_key},
            )
        url = await _checked_url(data.url)
        existing = await mcp_connection_repo.get_by_name(self.db, user_id=user_id, name=data.name)
        if existing is not None:
            refuse_archived_connection(existing)
            raise AlreadyExistsError(
                message="MCP connection with this name already exists",
                details={"name": data.name},
            )
        if data.catalog_key is not None:
            _refuse_an_unnamed_second_account(
                await mcp_connection_repo.list_user_scoped_by_catalog_key(
                    self.db, user_id=user_id, catalog_key=data.catalog_key
                ),
                name=data.name,
                label=data.label,
            )
        fields = bool(entry and entry.personal_fields)
        token = data.auth_token.strip() if data.auth_token else None
        if fields or data.auth_fields is not None or data.field_revision is not None:
            if token:
                raise refused_field("auth_token", "Use the personal fields for this server")
            token = _personal_credentials(entry, url, data)
        if token:
            refuse_binding_while_impersonating("Adding an integration token")
        sealed = seal(token, scope=VaultScope.user(user_id)) if token else None
        try:
            created = await mcp_connection_repo.create(
                self.db,
                user_id=user_id,
                name=data.name,
                url=url,
                auth_type="fields" if fields else "bearer",
                auth_token=sealed.ciphertext if sealed else None,
                secret_key_version=sealed.key_version if sealed else current_key_version(),
                allowed_tools=data.allowed_tools,
                is_enabled=data.is_enabled,
                label=_stored_label(data.label),
                catalog_key=data.catalog_key,
            )
        except IntegrityError as exc:
            raise AlreadyExistsError(
                message="MCP connection with this name already exists",
                details={"name": data.name},
            ) from exc
        return created

    async def update(
        self,
        *,
        user_id: UUID,
        connection_id: UUID,
        data: McpConnectionUpdate,
        organization_id: UUID | None = None,
    ) -> McpConnection:
        """Change one member's own connection.

        Raises:
            AlreadyExistsError: If the new name is taken by another of this
                member's connections.
            AuthorizationError: When the request runs under an impersonation and a
                non-empty `auth_token` replacement is supplied - the same refusal
                as `create`, for the same reason (#1492). Clearing the token is
                left alone; it stores no credential.
        """
        # Locked from the read: the token below is sealed at the row's recorded
        # key version, and a rotation committing between an unlocked read and
        # this write would tag the new envelope with a version it was not
        # sealed under.
        db_connection = await self._get_owned(
            user_id=user_id, connection_id=connection_id, for_update=True
        )
        refuse_archived_connection(db_connection)
        if data.url or data.is_enabled or data.auth_token or data.auth_fields is not None:
            await mcp_policy.require_server(
                self.db,
                organization_id,
                key=db_connection.catalog_key,
                url=data.url or db_connection.url,
            )
        update_data: dict[str, Any] = writable(
            data,
            over=McpConnection,
            exclude={"clear_allowed_tools", "auth_fields", "field_revision"},
        )
        if db_connection.auth_type == "fields" and data.auth_token:
            raise refused_field("auth_token", "Use the personal fields for this server")
        if data.auth_fields is not None or data.field_revision is not None:
            if db_connection.auth_type != "fields" or data.auth_token is not None:
                raise refused_field("auth_fields", "This connection cannot use those fields")
            entry = await member_entry(self.db, db_connection.catalog_key or "", user_id)
            update_data["auth_token"] = _personal_credentials(
                entry, data.url or db_connection.url, data
            )
        elif db_connection.auth_type == "fields" and data.url and data.url != db_connection.url:
            raise refused_field("url", "Authorize this server again to change its address")
        edited_fields = set(update_data)
        if data.clear_allowed_tools:
            edited_fields.add("allowed_tools")

        if "url" in update_data:
            update_data["url"] = await _checked_url(update_data["url"])
            _refuse_token_left_behind(db_connection, update_data)

        if "name" in update_data and update_data["name"] != db_connection.name:
            collision = await mcp_connection_repo.get_by_name(
                self.db, user_id=user_id, name=update_data["name"]
            )
            if collision is not None and collision.id != db_connection.id:
                raise AlreadyExistsError(
                    message="MCP connection with this name already exists",
                    details={"name": update_data["name"]},
                )

        if "auth_token" in update_data:
            token = (update_data["auth_token"] or "").strip()
            # "" clears the stored token; a non-empty value replaces it, sealed at
            # the row's version - one version column covers every envelope in the
            # row, so bumping it would orphan the OAuth siblings (#552).
            if token:
                refuse_binding_while_impersonating("Adding an integration token")
            sealed = _seal_for(db_connection, token) if token else None
            update_data["auth_token"] = sealed.ciphertext if sealed else None

        if data.clear_allowed_tools:
            update_data["allowed_tools"] = None

        # URL or credentials changed → the previous check result is stale.
        if "url" in update_data or "auth_token" in update_data:
            update_data.setdefault("last_status", None)
            update_data.setdefault("last_error", None)
            update_data.setdefault("last_checked_at", None)

        # OAuth tokens are bound to the resource they were issued for - never
        # carry them over to a different host. The user re-authorizes instead.
        moved = "url" in update_data and update_data["url"] != db_connection.url
        if moved or "auth_token" in update_data:
            update_data["authorization_generation"] = uuid4()
            update_data.setdefault("last_tools", None)

        # A different server offers different tools, and the Builder reads this
        # cache without probing - so leaving it presented the previous host's
        # tools as the new one's, and an allowlist saved from that list hides
        # every tool the replacement actually has. Cleared on a move only: a
        # failed probe against the same host says nothing about what it offers,
        # which is why `test` leaves the list alone on error.
        if moved:
            update_data.setdefault("last_tools", None)
        if moved and db_connection.auth_type == "oauth":
            update_data["oauth_payload"] = None
            update_data["oauth_pending_payload"] = None
            update_data["oauth_state"] = None

        if "label" in update_data:
            update_data["label"] = _stored_label(update_data["label"])

        if update_data.get("is_default"):
            if db_connection.catalog_key is None:
                # Nothing to nominate it against: the key is what says this
                # account and the organization's are the same service, so a
                # default on a connection made from a bare URL would never be
                # read (#1342).
                raise refused_field(
                    "is_default",
                    "This connection was made from a URL rather than from the catalog, "
                    "so nothing says which service it is. Reconnect it from the catalog "
                    "to speak as it.",
                )
            # Serialized per member and service before the clear, because the
            # clear is what makes room for the set. Two nominations racing on
            # one service each locked only their own row, each found no sibling
            # still marked, and both wrote `is_default` - so one hit
            # `uq_mcp_connections_user_default` and answered 500. The lock is
            # held for the rest of the transaction, which is exactly as long as
            # the index cares about.
            await hold_name(
                self.db, LockScope.MCP_DEFAULT_ACCOUNT, f"{user_id}:{db_connection.catalog_key}"
            )
            # Cleared on the siblings first, so the partial unique index is
            # never asked to hold two at once. One statement rather than a read
            # and a loop: the index is the constraint, and this is what keeps
            # the write inside it.
            await mcp_connection_repo.clear_default_for_catalog_key(
                self.db,
                user_id=user_id,
                catalog_key=db_connection.catalog_key,
                except_id=db_connection.id,
            )

        if not update_data:
            return db_connection
        connection = await mcp_connection_repo.update(
            self.db, db_connection=db_connection, update_data=update_data
        )
        # Repointing or re-keying a member's own credential is a security event too.
        # Field names only: the token is sealed and must not reach the log.
        await record_audit(
            self.db,
            actor_user_id=user_id,
            organization_id=connection.organization_id,
            action="mcp_connection.updated",
            target_type="mcp_connection",
            target_id=str(connection.id),
            details={"fields": sorted(edited_fields)},
        )
        return connection

    async def delete(self, *, user_id: UUID, connection_id: UUID) -> None:
        db_connection = await self._get_owned(user_id=user_id, connection_id=connection_id)
        await mcp_connection_repo.delete(self.db, db_connection=db_connection)
        await record_audit(
            self.db,
            actor_user_id=user_id,
            action="mcp_connection.deleted",
            target_type="mcp_connection",
            target_id=str(connection_id),
            details={"name": db_connection.name},
        )

    async def test(
        self, *, user_id: UUID, connection_id: UUID, organization_id: UUID | None = None
    ) -> tuple[McpConnection, list[McpToolInfo], str | None]:
        """Probe the server, persist the result, and return discovered tools."""
        db_connection = await self._get_owned(user_id=user_id, connection_id=connection_id)
        refuse_archived_connection(db_connection)
        return await self._probe(db_connection, organization_id=organization_id)

    async def _probe(
        self,
        db_connection: McpConnection,
        *,
        auth_headers: dict[str, str] | None = None,
        organization_id: UUID | None = None,
    ) -> tuple[McpConnection, list[McpToolInfo], str | None]:
        """Talk to the server, record what happened, and report its tools."""
        await mcp_policy.require_connection(self.db, db_connection, organization_id)
        headers = (
            auth_headers if auth_headers is not None else await resolve_auth_headers(db_connection)
        )
        if headers is None:
            # A grant to renew, not a server that stopped answering: no outage
            # is opened or closed by it.
            error = "This plugin needs to be authorized before it can connect."
            return await _record_check(self.db, db_connection, [], error), [], error
        tools, error = await _reach(db_connection.url, headers)
        db_connection = await _record_check(self.db, db_connection, tools, error)
        await record_reachability(self.db, db_connection, reachable=error is None)
        return db_connection, tools, error

    async def probe_sign_in(self, url: str, ctx: AuthContext | None = None) -> McpSignInProbeResult:
        """Whether a server added by its address lets people sign in with OAuth (#2073).

        The discovery `oauth_start` runs before it registers anything - RFC 9728
        protected-resource metadata, then RFC 8414 - so the form can offer sign-in
        for a server nobody curated, rather than asking for a token it does not
        use. The address is checked as any connection's is.
        """
        await mcp_policy.require_server(
            self.db, ctx.organization_id if ctx else None, key=None, url=url
        )
        checked = await _checked_url(url)
        try:
            server = await mcp_oauth.discover(checked)
        except OAuthError:
            return McpSignInProbeResult(sign_in=False, registers_clients=False)
        from app.core.secret_kinds import normalized_mcp_server
        from app.repositories import organization_secret_repo

        try:
            identity = normalized_mcp_server(checked)
        except ValueError:
            identity = None
        shared = (
            None
            if ctx is None or server.registration_endpoint is not None or identity is None
            else await organization_secret_repo.mcp_oauth_client(
                self.db, organization_id=ctx.organization_id, server_url=identity
            )
        )
        return McpSignInProbeResult(
            sign_in=True,
            registers_clients=server.registration_endpoint is not None,
            organization_client_available=shared is not None,
        )

    async def _refuse_an_unnamed_second_org_account(
        self, ctx: AuthContext, *, catalog_key: str, name: str, label: str | None
    ) -> None:
        """`_refuse_an_unnamed_second_account`, for the organization's own accounts."""
        first = await mcp_connection_repo.get_org_scoped_by_catalog_key(
            self.db, organization_id=ctx.organization_id, catalog_key=catalog_key
        )
        _refuse_an_unnamed_second_account([first] if first else [], name=name, label=label)

    async def _may_manage_connection(self, ctx: AuthContext, connection: McpConnection) -> bool:
        return await resolve_access(
            self.db, ctx, connection, Perm.MCP_MANAGE, resource_type=MCP_CONNECTION
        )

    async def manageable_connection_ids(
        self, ctx: AuthContext, rows: Sequence[McpConnection]
    ) -> set[UUID]:
        """Organization servers or accounts the caller can manage, including grants."""
        return await accessible_ids(
            self.db, ctx, rows, Perm.MCP_MANAGE, resource_type=MCP_CONNECTION
        )

    async def _check_reauthorization(
        self, ctx: AuthContext, existing: McpConnection | None
    ) -> None:
        if existing is not None and not await self._may_manage_connection(ctx, existing):
            raise NotFoundError(message="MCP connection not found")

    async def oauth_start_for_org(
        self,
        ctx: AuthContext,
        *,
        name: str,
        url: str,
        catalog_key: str | None = None,
        label: str | None = None,
        client_id: str | None = None,
        client_secret: SecretStr | None = None,
        audience: AudienceChoice | None = None,
    ) -> str:
        """Begin the OAuth flow for a server the *organization* will own.

        `audience` narrows a new connection to groups or people (#2072), from the
        moment its row is staged; re-authorizing an existing one leaves who sees
        it alone.

        The grant is still one person's - somebody clicks consent, and the
        tokens that come back are theirs at the provider. What differs is who
        holds the connection afterwards: the organization, so every agent can
        reach it, which is what a shared service account is for.

        The cost is real and belongs in this docstring rather than in a refusal:
        when that person's access at the provider is revoked, the organization's
        connection stops working, and the fix is for somebody to authorize it
        again. An organization that wants this should consent with an account it
        controls, not with a member's personal one.

        Raises:
            AuthorizationError: When the request runs under an impersonation. The
                grant that comes back is the administrator's own, and the org
                connection would record it as the member's - the org half of the
                refusal #1438 made for personal connections (#1490).
        """
        refuse_binding_while_impersonating("Connecting an integration")
        entry = get_entry(catalog_key or "")
        if (entry and entry.personal_fields) or template_owner(catalog_key or ""):
            raise refused_field("catalog_key", "Each member must connect their own account")
        chosen = audience or AudienceChoice()
        existing = await mcp_connection_repo.get_org_scoped_by_name(
            self.db, organization_id=ctx.organization_id, name=name
        )
        await self._check_reauthorization(ctx, existing)
        # Only a new row: authorizing an existing account again is not a second one.
        if existing is None and catalog_key is not None:
            await self._refuse_an_unnamed_second_org_account(
                ctx, catalog_key=catalog_key, name=name, label=label
            )

        async def create(**kwargs: Any) -> McpConnection:
            connection = await mcp_connection_repo.create_org_scoped(
                self.db,
                organization_id=ctx.organization_id,
                created_by_user_id=ctx.subject_id,
                allowed_tools=None,
                catalog_key=catalog_key,
                sealed_token=None,
                visibility=chosen.visibility.value,
                label=_stored_label(label),
                **kwargs,
            )
            if chosen.group_ids or chosen.user_ids:
                await SharingService(self.db).restrict_to(
                    ctx,
                    connection,
                    resource_type=MCP_CONNECTION,
                    group_ids=chosen.group_ids,
                    user_ids=chosen.user_ids,
                )
            return connection

        return await self._oauth_start(
            catalog_key=catalog_key,
            name=name,
            url=url,
            client_id=client_id,
            client_secret=client_secret,
            existing=existing,
            vault_scope=VaultScope.organization(ctx.organization_id),
            create=create,
            ctx=ctx,
        )

    async def oauth_start(
        self,
        *,
        user_id: UUID,
        ctx: AuthContext | None = None,
        name: str,
        url: str,
        catalog_key: str | None = None,
        label: str | None = None,
        client_id: str | None = None,
        client_secret: SecretStr | None = None,
    ) -> str:
        """Begin the OAuth authorization-code flow for a server this person owns.

        `catalog_key` is stored on the row it creates, and that is the whole
        reason it is a parameter: a personal connection without one can never be
        substituted for the organization's, so an OAuth account authorised here
        would be invisible to every binding that asked to speak as its owner.

        Raises:
            AuthorizationError: When the request runs under an impersonation. The
                grant that comes back is the administrator's own, and it would be
                stored as the target's personal connection (#1438); refused, not
                audited.
        """
        refuse_binding_while_impersonating("Connecting an integration")
        if catalog_key is not None and not await self._known_catalog_key(catalog_key):
            raise BadRequestError(
                message=f"Unknown catalog server: {catalog_key}",
                details={"catalog_key": catalog_key},
            )
        entry = get_entry(catalog_key or "")
        if (entry and entry.personal_fields) or template_owner(catalog_key or ""):
            raise refused_field("catalog_key", "Connect with your personal fields")
        if ctx is not None and ctx.user_id != user_id:
            raise AuthorizationError(
                message="Connect using your own active organization", details={}
            )
        existing = await mcp_connection_repo.get_by_name(self.db, user_id=user_id, name=name)
        # Only a new row: authorizing an existing account again is not a second one.
        if existing is None and catalog_key is not None:
            _refuse_an_unnamed_second_account(
                await mcp_connection_repo.list_user_scoped_by_catalog_key(
                    self.db, user_id=user_id, catalog_key=catalog_key
                ),
                name=name,
                label=label,
            )
        return await self._oauth_start(
            catalog_key=catalog_key,
            name=name,
            url=url,
            client_id=client_id,
            client_secret=client_secret,
            existing=existing,
            vault_scope=VaultScope.user(user_id),
            ctx=ctx,
            create=lambda **kwargs: mcp_connection_repo.create(
                self.db,
                user_id=user_id,
                auth_token=None,
                allowed_tools=None,
                catalog_key=catalog_key,
                label=_stored_label(label),
                **kwargs,
            ),
        )

    async def _oauth_start(
        self,
        *,
        catalog_key: str | None,
        name: str,
        url: str,
        existing: McpConnection | None,
        vault_scope: VaultScope,
        create: Callable[..., Awaitable[McpConnection]],
        ctx: AuthContext | None = None,
        client_id: str | None = None,
        client_secret: SecretStr | None = None,
    ) -> str:
        """The flow both scopes share: discover, register, stage, and hand back a URL.

        Discovers the authorization server, dynamically registers this app,
        stores the flow state (endpoints, client creds, PKCE verifier) in
        `oauth_pending_payload`, and returns the provider consent URL.
        Starting again with the same name re-authorizes the existing OAuth
        connection: the live tokens in `oauth_payload` are left untouched
        until the callback succeeds, so abandoning the consent screen leaves a
        working connection working. The pending flow stops being redeemable
        after `mcp_oauth.FLOW_TTL_SECS`.

        What the two scopes differ in is only where the row lives and whose
        envelope seals it - so those are arguments, and the flow is written
        once. Two copies of an OAuth handshake is two places for a PKCE verifier
        to be dropped.
        """
        if settings.MCP_SERVER_POLICY_FILE is not None:
            await mcp_policy.require_server(
                self.db,
                ctx.organization_id if ctx else None,
                key=existing.catalog_key if existing is not None else catalog_key,
                url=url,
            )
        url = await _checked_url(url)
        server = await mcp_oauth.discover(url)  # raises OAuthError if unsupported
        redirect_uri = _oauth_redirect_uri()
        shared_client = None
        explicit_client = client_id is not None
        if client_id is None and server.registration_endpoint is None:
            shared_client = (
                await OrganizationSecretService(self.db).mcp_oauth_client_identity(ctx, url)
                if ctx is not None
                else None
            )
            if shared_client is None:
                raise OAuthError(
                    "This server needs a registered OAuth application. Ask an administrator to add an organization-visible MCP OAuth client for this server in Vault, or enter your own registered client under More options."
                )
            credentials, _, _ = shared_client
            client_id = credentials.client_id
            client_secret = credentials.client_secret
        elif client_id is None:
            registered_id, registered_secret = await mcp_oauth.register_client(server, redirect_uri)
            client_id = registered_id
            client_secret = SecretStr(registered_secret) if registered_secret else None
        if client_secret is not None and (explicit_client or shared_client is not None):
            _refuse_a_client_this_server_will_not_authenticate(server)
        pkce = mcp_oauth.new_pkce()
        state = secrets.token_urlsafe(32)
        payload = McpOAuthPayload(
            mcp_organization_id=ctx.organization_id if ctx is not None else None,
            mcp_initiator_id=ctx.subject_id
            if ctx is not None and vault_scope.kind is VaultScopeKind.ORGANIZATION
            else None,
            organization_oauth_client=shared_client is not None,
            account_source_organization_id=ctx.organization_id
            if ctx is not None and shared_client is not None
            else None,
            account_source_secret_id=shared_client[1] if shared_client is not None else None,
            account_source_generation=shared_client[2] if shared_client is not None else None,
            server_url=url,
            started_at=_now_epoch(),
            authorization_endpoint=server.authorization_endpoint,
            token_endpoint=server.token_endpoint,
            registration_endpoint=server.registration_endpoint,
            client_id=client_id,
            client_secret=client_secret,
            scope=server.scope,
            resource=server.resource,
            redirect_uri=redirect_uri,
            code_verifier=pkce.code_verifier,
        )
        await self._stage_pending_oauth(
            name=name,
            url=url,
            existing=existing,
            vault_scope=vault_scope,
            create=create,
            payload=payload,
            state=state,
        )
        return mcp_oauth.authorization_url(
            server,
            client_id=client_id,
            redirect_uri=redirect_uri,
            state=state,
            code_challenge=pkce.code_challenge,
        )

    async def _stage_pending_oauth(
        self,
        *,
        name: str,
        url: str,
        existing: McpConnection | None,
        vault_scope: VaultScope,
        create: Callable[..., Awaitable[McpConnection]],
        payload: McpOAuthPayload,
        state: str,
        upgrade: bool = False,
        label: str | None = None,
    ) -> None:
        """Write a staged consent flow onto an existing row or a fresh one.

        Shared by the discovery-based MCP start and the GitHub-provider start: both
        seal a pending :class:`McpOAuthPayload` under `oauth_pending_payload`, keyed
        by `oauth_state`, and leave any live tokens in `oauth_payload` untouched
        until the callback lands. Abandoning the consent screen therefore leaves a
        working connection working, and re-authorizing never overwrites a URL or a
        token that still works - both move over in :meth:`oauth_callback`.

        `upgrade` lets the GitHub portal flow stage onto an existing *bearer* row:
        an organization that connected the GitHub catalog entry before the OAuth
        flow existed holds one, agents may already be bound to it, and refusing it
        would wedge the portal on Re-authorize until somebody deletes that row.
        The bearer token keeps working until the consent lands; the callback then
        promotes the row to OAuth. The discovery flow never passes it - there a
        name collision with a bearer row is a genuine conflict.
        """
        if existing is not None:
            refuse_archived_connection(existing)
            if existing.auth_type != "oauth" and not upgrade:
                raise AlreadyExistsError(
                    message="A connection with this name already exists",
                    details={"name": name},
                )
            # A missing wrapping key cannot preserve a usable live grant. Repair
            # that account under the current key without breaking healthy grants.
            unusable_account = existing.purpose == "account" and not existing.account_authorized
            pending = (
                seal(payload.model_dump_json(), scope=vault_scope)
                if unusable_account
                else _seal_for(existing, payload.model_dump_json())
            )
            await mcp_connection_repo.update(
                self.db,
                db_connection=existing,
                update_data={
                    "is_enabled": True,
                    "oauth_state": state,
                    "oauth_pending_payload": pending.ciphertext,
                    **(
                        {"oauth_payload": None}
                        if unusable_account and existing.oauth_payload is not None
                        else {}
                    ),
                    **({"label": label or None} if label is not None else {}),
                    "secret_key_version": pending.key_version,
                    **(
                        {"account_source_organization_id": payload.account_source_organization_id}
                        if existing.purpose == "account"
                        else {}
                    ),
                },
            )
        else:
            sealed = seal(payload.model_dump_json(), scope=vault_scope)
            await create(
                name=name,
                url=url,
                secret_key_version=sealed.key_version,
                is_enabled=True,
                auth_type="oauth",
                oauth_state=state,
                oauth_pending_payload=sealed.ciphertext,
                **(
                    {"account_source_organization_id": payload.account_source_organization_id}
                    if payload.organization_oauth_client
                    else {}
                ),
            )

    async def oauth_start_for_org_github(self, ctx: AuthContext, *, portal_key: str) -> str:
        """Begin the GitHub OAuth App flow for a trigger portal, using the org's creds.

        Unlike :meth:`oauth_start_for_org`, which discovers an authorization server
        and dynamically registers a client, GitHub OAuth Apps do neither: the
        endpoints are fixed and the client is one the organization registered by hand
        and stored in the vault (`github_oauth_app`). This reads those credentials,
        builds GitHub's consent URL for the portal's scopes, and stages the pending
        flow on the organization's connection.

        The connection is named and keyed after the portal's MCP catalog entry
        (`catalog_key`), so the trigger portal and the agent's MCP tools resolve to
        one connected account: the frontend joins a portal to its connection by that
        key. Re-running it re-authorizes the existing connection, keeping the live
        token until the new consent lands.

        Raises:
            BadRequestError: If `portal_key` names no portal, or one that does not
                connect through GitHub (no `mcp_catalog_key`).
            NotFoundError: If the organization has stored no `github_oauth_app`
                secret - a 4xx the connect UI shows, never a 500.
            AuthorizationError: When the request runs under an impersonation - the
                administrator's own grant would be bound as the member's (#1490).
        """
        refuse_binding_while_impersonating("Connecting an integration")
        _require_shared_mcp(ctx)
        portal = portal_catalog.get_portal(portal_key)
        if portal is None or portal.mcp_catalog_key is None:
            raise BadRequestError(
                message="This portal does not connect through GitHub",
                details={"portal_key": portal_key},
            )
        entry = get_entry(portal.mcp_catalog_key)
        if entry is None:
            raise BadRequestError(
                message="This portal's connection catalog entry is missing",
                details={"portal_key": portal_key, "catalog_key": portal.mcp_catalog_key},
            )
        await mcp_policy.require_server(self.db, ctx.organization_id, key=entry.key, url=entry.url)
        creds = await OrganizationSecretService(self.db).oauth_app(
            ctx, kind=SecretKind.GITHUB_OAUTH_APP
        )
        redirect_uri = _oauth_redirect_uri()
        state = secrets.token_urlsafe(32)
        scopes = [*portal.read_scopes, *portal.webhook_admin_scopes]
        catalog_key = portal.mcp_catalog_key
        payload = McpOAuthPayload(
            server_url=entry.url,
            started_at=_now_epoch(),
            mcp_initiator_id=ctx.subject_id,
            authorization_endpoint=github_oauth.AUTHORIZE_ENDPOINT,
            token_endpoint=github_oauth.TOKEN_ENDPOINT,
            client_id=creds.client_id,
            client_secret=creds.client_secret,
            scope=" ".join(scopes),
            # GitHub uses no RFC 8707 resource indicator; the field is required, so
            # it carries the server the connection points at, like every payload.
            resource=entry.url,
            redirect_uri=redirect_uri,
            provider=github_oauth.PROVIDER,
        )
        # The organization's existing row for this catalog entry, whatever it is
        # named - the catalog key is how the frontend joins portal to connection,
        # so staging anywhere else would leave the portal reading a different row
        # than the one just authorized. A pre-OAuth bearer connection to the same
        # entry is upgraded in place rather than refused or duplicated: agents may
        # already be bound to it. Only a row that genuinely is this catalog entry
        # may be upgraded - a coincidentally like-named bearer row keeps the
        # refusal, since flipping it would hijack an unrelated connection.
        existing = await mcp_connection_repo.get_org_scoped_by_catalog_key(
            self.db, organization_id=ctx.organization_id, catalog_key=catalog_key
        ) or await mcp_connection_repo.get_org_scoped_by_name(
            self.db, organization_id=ctx.organization_id, name=catalog_key
        )
        await self._check_reauthorization(ctx, existing)
        await self._stage_pending_oauth(
            name=catalog_key,
            url=entry.url,
            existing=existing,
            upgrade=existing is not None and existing.catalog_key == catalog_key,
            vault_scope=VaultScope.organization(ctx.organization_id),
            create=lambda **kwargs: mcp_connection_repo.create_org_scoped(
                self.db,
                organization_id=ctx.organization_id,
                created_by_user_id=ctx.subject_id,
                allowed_tools=None,
                catalog_key=catalog_key,
                sealed_token=None,
                **kwargs,
            ),
            payload=payload,
            state=state,
        )
        return github_oauth.authorization_url(
            client_id=creds.client_id,
            redirect_uri=redirect_uri,
            scopes=scopes,
            state=state,
        )

    async def portal_poll_candidates(self, *, portal_keys: list[str]) -> list[UUID]:
        """Discover a bounded oldest-first deployment batch without row locks."""
        return await mcp_connection_repo.portal_poll_candidates(
            self.db,
            portal_keys=portal_keys,
            now=datetime.now(UTC),
            limit=_POLL_BATCH,
        )

    async def claim_grant_to_poll(
        self, *, connection_id: UUID, portal_keys: list[str]
    ) -> McpConnection | None:
        """Claim one mailbox for this transaction, then recheck its eligibility."""
        return await mcp_connection_repo.claim_portal_grant_to_poll(
            self.db,
            connection_id=connection_id,
            portal_keys=portal_keys,
            now=datetime.now(UTC),
        )

    async def record_native_poll_status(self, account: McpConnection, *, failed: bool) -> None:
        """Publish a sanitized account heartbeat while preserving each source cursor."""
        await mcp_connection_repo.update(
            self.db,
            db_connection=account,
            update_data={
                "last_status": "error" if failed else "ok",
                "last_error": (
                    account.last_error
                    if account.authorization_expired
                    else "Native polling failed; check the account, permissions and selected sources"
                )
                if failed
                else None,
                "last_checked_at": datetime.now(UTC),
            },
        )

    async def record_poll_processing_failure(self, connection_id: UUID) -> None:
        """Advance a malformed mailbox after its partial work has rolled back."""
        grant = await mcp_connection_repo.get_by_id(self.db, connection_id)
        if grant is not None:
            await self._record_poll_failure(grant, "The mailbox response could not be processed")

    async def poll_grant(
        self,
        grant: McpConnection,
        *,
        places: Mapping[str, datetime] = portals.NOWHERE,
        html_places: Collection[str] = (),
    ) -> portals.PolledEvents | RevokedGrant | None:
        """Read one connected account, or say why it cannot be read.

        `None` for every transient case - no adapter, a token endpoint or provider
        that is down - because a poll is a heartbeat's work: the tick moves on to
        the next mailbox and this one is tried again in a minute. The grant's own
        status records what happened, so a mailbox that has stopped working says so
        on the card rather than only in a log.

        `RevokedGrant` when retrying cannot help: the refresh token was refused as
        `invalid_grant`, or the provider refused a token this side still held to be
        good. The caller turns the triggers reading this account off, and the
        grant itself is marked `error` and left enabled: re-consenting repairs it,
        and disabling it would take it out of the claim and out of the card's reach
        at the same time.

        `places` and `html_places` are passed through to the adapter - see
        `PortalAdapter.poll`.
        """
        adapter = portals.get_adapter(grant.portal_key or "")
        if adapter is None:
            await self._record_poll_failure(grant, "No mailbox reader is available")
            return None
        token = await _oauth_access_token(grant)
        if token is None:
            if grant_needs_consent(grant):
                return await self._revoked(grant)
            await self._record_poll_failure(grant, "The connected account could not be renewed")
            return None
        try:
            try:
                read = await adapter.poll(
                    access_token=token,
                    cursor=grant.poll_cursor,
                    places=places,
                    html_places=html_places,
                )
            except portals.PortalError as exc:
                if (exc.details or {}).get("status") != 401:
                    raise
                # A 401 from the API proves only that this access token is unusable
                # - it expired early, or was revoked on its own - not that the grant
                # is: that is the token endpoint's to say. One refresh, one retry.
                renewed = await _refresh_under_lock(grant, rejected=token)
                if renewed is None:
                    # No refresh token left - refused and dropped, or never issued -
                    # means the rejected access token was the last of the grant.
                    payload = _decode_payload(grant, grant.oauth_payload)
                    if payload is None or payload.refresh_token is None:
                        return await self._revoked(grant)
                    await self._record_poll_failure(
                        grant, "The connected account could not be renewed"
                    )
                    return None
                read = await adapter.poll(
                    access_token=renewed,
                    cursor=grant.poll_cursor,
                    places=places,
                    html_places=html_places,
                )
        except portals.PortalError as exc:
            if (exc.details or {}).get("status") == 401:
                return await self._revoked(grant)
            # The provider's own words are not carried: a portal's error body echoes
            # the request, and the request carries a bearer token (#423).
            logger.warning(
                "portal_poll_failed",
                extra={"portal_key": grant.portal_key, "error": exc.__class__.__name__},
            )
            await self._record_poll_failure(grant, "The provider refused or could not be reached")
            return None
        if grant.last_status != "ok":
            await mcp_connection_repo.update(
                self.db,
                db_connection=grant,
                update_data={"last_status": "ok", "last_error": None},
            )
        return read

    async def store_poll_cursor(self, grant: McpConnection, *, cursor: dict[str, Any]) -> None:
        """Advance where the reader has got to, after its fires were dispatched.

        Written last on purpose. In the other order a crash between the two loses
        every message the poll read - the cursor claims they were handled and
        nothing handled them. This way a crash re-reads them and the delivery-id
        claim dedups: at-least-once with the duplicate suppressed, rather than
        at-most-once with a silent hole.
        """
        await mcp_connection_repo.update(
            self.db,
            db_connection=grant,
            update_data={
                "poll_cursor": cursor,
                "last_checked_at": datetime.now(UTC),
                "polled_at": datetime.now(UTC),
            },
        )

    async def _revoked(self, grant: McpConnection) -> RevokedGrant:
        """Record on the grant that it needs a new consent, and say so to the caller."""
        logger.warning("portal_grant_revoked", extra={"portal_key": grant.portal_key})
        await self._record_poll_failure(grant, GRANT_REVOKED)
        return RevokedGrant()

    async def _record_poll_failure(self, grant: McpConnection, reason: str) -> None:
        """Say on the row why a mailbox could not be read.

        The reason is written here, not taken from the provider: `last_error` is
        rendered to everyone who can see the connection, and a provider's message
        carries the failing request URL - which carries a token (#423).
        """
        await mcp_connection_repo.update(
            self.db,
            db_connection=grant,
            update_data={
                "last_status": "error",
                "last_error": reason,
                "last_checked_at": datetime.now(UTC),
                "polled_at": datetime.now(UTC),
            },
        )

    async def oauth_start_for_polled_portal(self, ctx: AuthContext, *, portal_key: str) -> str:
        """Begin the consent flow for a portal this platform *reads* rather than
        registers a webhook at.

        Gmail and Outlook are the cases: the grant is spent by the heartbeat's
        poller, not by a provider posting to us, so there is nothing to register
        and the only thing the flow has to produce is a refreshable token with the
        portal's read scopes on it. Which provider's consent it is follows from
        the portal's `oauth_app_kind`; Microsoft's endpoints are the tenant's,
        read off the app registration.

        **The client is the organization's, from the vault** - the same shape as
        GitHub's, and for the reason that outranks any argument about who owns a
        Google project: every secret at rest in this repository goes through
        `app/core/vault.py`, and there is no second mechanism. It is emphatically
        *not* the deployment's `GOOGLE_CLIENT_ID`, which is sign-in.

        The grant is staged on a `purpose = 'portal'` row, so it never appears
        among the organization's MCP servers: it has no tools and nobody should be
        offered it to bind an agent to. One row per portal per organization, so
        re-consenting replaces the grant rather than leaving two mailboxes with
        nothing to choose between them.

        Raises:
            BadRequestError: If `portal_key` names no portal, or one that is not
                polled - a webhook portal connects through its own flow.
            NotFoundError: If the organization has stored no org-visible secret
                of the portal's `oauth_app_kind` - a 4xx the card shows as a
                prerequisite, the same way a missing GitHub OAuth App is, never a
                500.
            BadRequestError: If more than one is stored, or `portal_key` names no
                polled portal.
            AuthorizationError: When the request runs under an impersonation - the
                administrator's own grant would be bound as the member's (#1490).
        """
        refuse_binding_while_impersonating("Connecting an integration")
        _require_shared_mcp(ctx)
        portal = portal_catalog.get_portal(portal_key)
        if portal is None or portal.delivery is not portal_catalog.DeliveryMode.POLLING:
            raise BadRequestError(
                message="This portal is not one the platform polls",
                details={"portal_key": portal_key},
            )
        if portal.oauth_app_kind is None:
            raise BadRequestError(
                message="This portal declares no OAuth client to connect with",
                details={"portal_key": portal_key},
            )
        creds = await OrganizationSecretService(self.db).oauth_app(
            ctx, kind=SecretKind(portal.oauth_app_kind)
        )
        redirect_uri = _oauth_redirect_uri()
        state = secrets.token_urlsafe(32)
        scopes = [*portal.read_scopes, *portal.write_scopes]
        code_verifier: str | None = None
        if isinstance(creds, MicrosoftOAuthAppSecret):
            pkce = mcp_oauth.new_pkce()
            code_verifier = pkce.code_verifier
            provider = microsoft_oauth.PROVIDER
            authorization_endpoint = microsoft_oauth.authorize_endpoint_for(creds.tenant_id)
            token_endpoint = microsoft_oauth.token_endpoint_for(creds.tenant_id)
            consent_url = microsoft_oauth.authorization_url(
                tenant_id=creds.tenant_id,
                client_id=creds.client_id,
                redirect_uri=redirect_uri,
                scopes=scopes,
                state=state,
                code_challenge=pkce.code_challenge,
            )
        else:
            provider = google_oauth.PROVIDER
            authorization_endpoint = google_oauth.AUTHORIZE_ENDPOINT
            token_endpoint = google_oauth.TOKEN_ENDPOINT
            consent_url = google_oauth.authorization_url(
                client_id=creds.client_id,
                redirect_uri=redirect_uri,
                scopes=scopes,
                state=state,
                # A mailbox may need a different account even with a single Google session.
                select_account=True,
            )
        payload = McpOAuthPayload(
            # A portal grant points at the API it reads rather than at an MCP
            # server. The column is not nullable and the value is not a lie: it is
            # where the token is spent.
            mcp_initiator_id=ctx.subject_id,
            server_url=_POLLED_PORTAL_URL[portal_key],
            started_at=_now_epoch(),
            authorization_endpoint=authorization_endpoint,
            token_endpoint=token_endpoint,
            client_id=creds.client_id,
            client_secret=creds.client_secret,
            scope=" ".join(scopes),
            resource=_POLLED_PORTAL_URL[portal_key],
            redirect_uri=redirect_uri,
            provider=provider,
            code_verifier=code_verifier,
        )
        existing = await mcp_connection_repo.get_portal_grant(
            self.db, organization_id=ctx.organization_id, portal_key=portal_key
        )
        await self._stage_pending_oauth(
            name=portal.name,
            url=_POLLED_PORTAL_URL[portal_key],
            existing=existing,
            vault_scope=VaultScope.organization(ctx.organization_id),
            create=lambda **kwargs: mcp_connection_repo.create_org_scoped(
                self.db,
                organization_id=ctx.organization_id,
                created_by_user_id=ctx.subject_id,
                allowed_tools=None,
                catalog_key=None,
                sealed_token=None,
                purpose="portal",
                portal_key=portal_key,
                **kwargs,
            ),
            payload=payload,
            state=state,
        )
        return consent_url

    async def github_app_access_token(self, grant: McpConnection) -> str:
        """Mint a token for a resolved organization's installed GitHub App."""
        if grant.organization_id is None or grant.portal_key != GitHubAppPortalAdapter.portal_key:
            raise BadRequestError(message="This connection is not a GitHub App installation")
        secret = TypeAdapter(GithubAppSecret).validate_python(
            await OrganizationSecretService(self.db).app_secret(
                grant.organization_id, kind=SecretKind.GITHUB_APP
            )
        )
        return await github_app.installation_token(
            app_id=secret.app_id,
            private_key=secret.private_key.get_secret_value(),
            installation_id=grant.portal_account_id or "",
        )

    async def connect_github_app(self, ctx: AuthContext, *, installation_id: str) -> McpConnection:
        """Record which GitHub App installation this organization's triggers belong to.

        The one portal here with no OAuth dance, because an App has none: somebody
        installs it on the repositories they chose, GitHub shows an installation
        id, and that id plus the App's own key in the vault is the whole grant.
        Without this the portal declared a Connect action nothing could complete -
        the frontend sends every GitHub portal to `oauth_start_for_org_github`,
        which wants a `github_oauth_app` secret and makes an ordinary OAuth
        connection, so an organization that stored only the App secret could
        install the App, receive its deliveries, and have none of them match a
        grant (#1072).

        **The installation is proved before the row is written.** Minting a token
        exercises the App id, the private key and the installation id together, so
        a mistyped id or a PEM that lost its line breaks is refused here rather
        than discovered as deliveries that quietly match nothing. It is also the
        only moment any of the three can be checked: the vault never shows a
        stored secret again.

        Re-running it moves an existing grant to the new installation rather than
        adding a second - the partial unique index allows one grant per portal per
        organization, and two would be two installations with nothing to say which
        a trigger meant.

        Raises:
            NotFoundError: The organization has stored no `github_app` secret.
            BadRequestError: More than one such secret, or the portal is missing
                from the catalog.
            ExternalServiceError: GitHub would not mint a token for this
                installation, which means the three values do not agree.
            AuthorizationError: Under an impersonation, for the reason every other
                binding is refused there (#1490).
        """
        refuse_binding_while_impersonating("Connecting an integration")
        _require_shared_mcp(ctx)
        portal = portal_catalog.get_portal(GitHubAppPortalAdapter.portal_key)
        if portal is None:
            raise BadRequestError(
                message="This deployment does not offer the GitHub App portal",
                details={"portal_key": GitHubAppPortalAdapter.portal_key},
            )
        secret = TypeAdapter(GithubAppSecret).validate_python(
            await OrganizationSecretService(self.db).app_secret(
                ctx.organization_id, kind=SecretKind.GITHUB_APP
            )
        )
        try:
            await github_app.installation_token(
                app_id=secret.app_id,
                private_key=secret.private_key.get_secret_value(),
                installation_id=installation_id,
            )
        except portals.PortalError as failure:
            raise ExternalServiceError(
                message=(
                    "GitHub would not mint a token for that installation. Check the "
                    "installation id, and that the private key was pasted whole."
                ),
                details={"installation_id": installation_id},
            ) from failure

        existing = await mcp_connection_repo.get_portal_grant(
            self.db, organization_id=ctx.organization_id, portal_key=portal.key
        )
        if existing is not None:
            connection = await mcp_connection_repo.update(
                self.db,
                db_connection=existing,
                update_data={"portal_account_id": installation_id, "is_enabled": True},
            )
        else:
            connection = await mcp_connection_repo.create_org_scoped(
                self.db,
                organization_id=ctx.organization_id,
                created_by_user_id=ctx.subject_id,
                name=portal.name,
                url=_GITHUB_APP_GRANT_URL,
                sealed_token=None,
                secret_key_version=0,
                allowed_tools=None,
                catalog_key=None,
                auth_type="none",
                purpose="portal",
                portal_key=portal.key,
            )
            connection = await mcp_connection_repo.update(
                self.db,
                db_connection=connection,
                update_data={"portal_account_id": installation_id},
            )
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="portal.github_app.connected",
            target_type="mcp_connection",
            target_id=str(connection.id),
            # The installation id is not a credential - it is in every delivery -
            # and it is the one value an operator needs to recognise the grant.
            details={"portal_key": portal.key, "installation_id": installation_id},
        )
        return connection

    async def _reconnect_account(
        self,
        ctx: AuthContext,
        connection_id: UUID | None,
        *,
        provider: str,
        auth_type: str,
        for_organization: bool,
    ) -> McpConnection | None:
        # All account mutations share the callback's owner-before-row lock order.
        await mcp_connection_repo.lock_account_owner(
            self.db,
            user_id=None if for_organization else ctx.subject_id,
            organization_id=ctx.organization_id if for_organization else None,
        )
        if connection_id is None:
            return None
        account = await mcp_connection_repo.get_by_id_for_update(self.db, connection_id)
        if (
            account is None
            or account.purpose != "account"
            or account.catalog_key != provider
            or (
                for_organization
                and (account.scope != "org" or account.organization_id != ctx.organization_id)
            )
            or (
                not for_organization
                and (
                    account.scope != "user"
                    or account.user_id != ctx.subject_id
                    or account_source_organization(account) != ctx.organization_id
                )
            )
        ):
            raise NotFoundError(message="Connected account not found")
        if for_organization and not await self._may_manage_connection(ctx, account):
            raise NotFoundError(message="Connected account not found")
        if account.auth_type != auth_type:
            raise BadRequestError(
                message="Reconnect using this account's existing authentication method"
            )
        return account

    async def account_start(
        self,
        ctx: AuthContext,
        *,
        for_organization: bool,
        browser_nonce: str,
        credentials_source: Literal["own", "agenticos"] = "own",
        provider: str = "google",
        products: list[str] | None = None,
        write: bool = False,
        label: str = "",
        connection_id: UUID | None = None,
    ) -> str:
        """Begin provider consent for a named Google, Microsoft or Slack account.

        The organization's own OAuth client, from the vault, as for a polled portal
        - and the account is either the caller's (`for_organization=False`), found
        by a mount bound to "each person's own account" whenever they talk to the
        agent, or the organization's, which a mount names by id. A person may
        connect several; each is labelled with its address once Google says it.

        Raises:
            NotFoundError: The organization has stored no org-visible
                `google_oauth_app` secret - a prerequisite the page shows.
            BadRequestError: More than one is stored.
            AuthorizationError: The request runs under an impersonation - the
                administrator's own grant would be stored as the member's (#1490).
        """
        refuse_binding_while_impersonating("Connecting an account")
        existing = await self._reconnect_account(
            ctx,
            connection_id,
            provider=provider,
            auth_type="oauth",
            for_organization=for_organization,
        )
        from app.core.secret_kinds import MicrosoftOAuthAppSecret
        from app.services.integrations import PRODUCTS

        if provider not in {"google", "microsoft", "slack"}:
            raise BadRequestError(message="This provider does not support account OAuth")
        selected = [PRODUCTS[key] for key in products or () if key in PRODUCTS]
        if products is not None and (
            not selected
            or len(selected) != len(products)
            or any(p.provider != provider for p in selected)
        ):
            raise BadRequestError(message="Choose products belonging to this integration provider")
        account_scopes = (
            list(google_oauth.ACCOUNT_SCOPES)
            if products is None and provider == "google"
            else ["openid", "email"]
            if provider == "google"
            else ["openid", "profile", "offline_access", "User.Read"]
        )
        for product in selected:
            for operation in product.operations:
                if not operation.side_effecting or write:
                    account_scopes.append(operation.scopes[0])
        if provider == "slack":
            account_scopes = list(
                dict.fromkeys(
                    scope
                    for product in selected
                    for operation in product.operations
                    if write or not operation.side_effecting
                    for scope in operation.scopes
                )
            )
        account_scopes = list(dict.fromkeys(account_scopes))
        creds = None
        source_id = source_generation = None
        if credentials_source == "own":
            creds, source_id, source_generation = await OrganizationSecretService(
                self.db
            ).oauth_app_identity(
                ctx,
                kind={
                    "google": SecretKind.GOOGLE_OAUTH_APP,
                    "microsoft": SecretKind.MICROSOFT_OAUTH_APP,
                    "slack": SecretKind.SLACK_OAUTH_APP,
                }[provider],
            )
        redirect_uri = _oauth_redirect_uri()
        verifier = (
            secrets.token_urlsafe(48)
            if provider == "microsoft" or credentials_source == "agenticos"
            else None
        )
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
            .rstrip(b"=")
            .decode()
            if verifier
            else None
        )
        server_url = _GOOGLE_APIS if provider == "google" else "https://graph.microsoft.com"
        tenant_id = creds.tenant_id if isinstance(creds, MicrosoftOAuthAppSecret) else "common"
        authorization_endpoint = (
            google_oauth.AUTHORIZE_ENDPOINT
            if provider == "google"
            else microsoft_oauth.authorize_endpoint_for(tenant_id)
        )
        token_endpoint = (
            google_oauth.TOKEN_ENDPOINT
            if provider == "google"
            else microsoft_oauth.token_endpoint_for(tenant_id)
        )
        if provider == "slack":
            server_url = "https://slack.com/api"
            authorization_endpoint = slack_oauth.AUTHORIZE_ENDPOINT
            token_endpoint = slack_oauth.TOKEN_ENDPOINT
        state = secrets.token_urlsafe(32)
        bridge_start = None
        if credentials_source == "agenticos":
            from app.services.integrations import bridge

            if existing is not None:
                live = _decode_payload(existing, existing.oauth_payload)
                if live is None or not live.bridge_url:
                    raise BadRequestError(
                        message="Reconnect with the account's original credential source"
                    )
            bridge_start = await bridge.start(
                provider=provider,
                redirect_uri=redirect_uri,
                state=state,
                scopes=account_scopes,
                challenge=challenge or "",
            )
        elif existing is not None:
            live = _decode_payload(existing, existing.oauth_payload)
            if live is not None and live.bridge_url:
                raise BadRequestError(message="Reconnect this account through AgenticOS")
        payload = McpOAuthPayload(
            # The token is spent only at this provider's fixed API endpoint.
            server_url=server_url,
            started_at=_now_epoch(),
            authorization_endpoint=authorization_endpoint,
            token_endpoint=token_endpoint,
            client_id=bridge_start.client_id if bridge_start else creds.client_id if creds else "",
            client_secret=creds.client_secret if creds else None,
            bridge_url=settings.OAUTH_BRIDGE_URL if bridge_start else None,
            scope=" ".join(account_scopes),
            resource=server_url,
            redirect_uri=redirect_uri,
            provider=provider,
            integration_write_enabled=write,
            account_reconnect_id=connection_id,
            code_verifier=verifier,
            browser_nonce_digest=hashlib.sha256(browser_nonce.encode()).hexdigest(),
            account_initiator_id=ctx.subject_id,
            account_source_organization_id=ctx.organization_id,
            account_source_secret_id=source_id,
            account_source_generation=source_generation,
        )
        # A placeholder until Google names the account; names are unique per owner.
        name = f"{provider}-account-{secrets.token_hex(6)}"
        from app.repositories import member_repo

        if (
            await member_repo.get_active(
                self.db, organization_id=ctx.organization_id, user_id=ctx.subject_id
            )
            is None
        ):
            raise AuthorizationError(
                message="Connecting an account requires current organization membership"
            )
        if existing is None:
            existing = await mcp_connection_repo.get_pending_account(
                self.db,
                provider=provider,
                user_id=None if for_organization else ctx.subject_id,
                organization_id=ctx.organization_id if for_organization else None,
            )
            # Leave another manager's pending consent intact.
            if (
                for_organization
                and existing is not None
                and not await self._may_manage_connection(ctx, existing)
            ):
                existing = None
        if for_organization:
            await self._stage_pending_oauth(
                name=name,
                url=server_url,
                existing=existing,
                vault_scope=VaultScope.organization(ctx.organization_id),
                create=lambda **kwargs: mcp_connection_repo.create_org_scoped(
                    self.db,
                    organization_id=ctx.organization_id,
                    created_by_user_id=ctx.subject_id,
                    allowed_tools=None,
                    catalog_key=provider,
                    label=label or None,
                    sealed_token=None,
                    purpose="account",
                    account_source_organization_id=ctx.organization_id,
                    **kwargs,
                ),
                payload=payload,
                state=state,
                label=label or (existing.label if existing else None),
            )
        else:
            await self._stage_pending_oauth(
                name=name,
                url=server_url,
                existing=existing,
                vault_scope=VaultScope.user(ctx.subject_id),
                create=lambda **kwargs: mcp_connection_repo.create(
                    self.db,
                    user_id=ctx.subject_id,
                    auth_token=None,
                    allowed_tools=None,
                    catalog_key=provider,
                    label=label or None,
                    purpose="account",
                    account_source_organization_id=ctx.organization_id,
                    **kwargs,
                ),
                payload=payload,
                state=state,
                label=label or (existing.label if existing else None),
            )
        if bridge_start is not None:
            return bridge_start.authorization_url
        if provider == "slack":
            return slack_oauth.authorization_url(
                client_id=payload.client_id,
                redirect_uri=redirect_uri,
                scopes=account_scopes,
                state=state,
            )
        if provider == "microsoft":
            return microsoft_oauth.authorization_url(
                tenant_id=tenant_id,
                client_id=payload.client_id,
                redirect_uri=redirect_uri,
                scopes=account_scopes,
                state=state,
                code_challenge=challenge or "",
            )
        return google_oauth.authorization_url(
            client_id=payload.client_id,
            redirect_uri=redirect_uri,
            scopes=account_scopes,
            state=state,
        )

    async def connect_application_account(
        self,
        ctx: AuthContext,
        *,
        provider: str,
        secret_id: UUID,
        subject: str | None,
        products: list[str],
        write: bool,
        label: str,
        for_organization: bool = True,
        connection_id: UUID | None = None,
    ) -> McpConnection:
        """Bind a permitted vault credential as a named personal or organization account."""
        refuse_binding_while_impersonating("Connecting an account")
        from app.repositories import member_repo
        from app.services.integrations import PRODUCTS, application_scopes

        # Same stale-context refuse as account_start / IMAP / Odoo / Slack (F-972).
        if (
            await member_repo.get_active(
                self.db, organization_id=ctx.organization_id, user_id=ctx.subject_id
            )
            is None
        ):
            raise AuthorizationError(
                message="Connecting an account requires current organization membership"
            )
        existing = await self._reconnect_account(
            ctx,
            connection_id,
            provider=provider,
            auth_type="application",
            for_organization=for_organization,
        )

        expected = SecretKind.GCP_SERVICE_ACCOUNT if provider == "google" else SecretKind.ENTRA_APP
        # Choosing an application subject can impersonate any provider user.
        # Viewing a shared credential is not permission to delegate that authority.
        row = await OrganizationSecretService(self.db).get_usable(
            ctx, secret_id, kind=expected, perm=Perm.SECRETS_EDIT
        )
        selected = [PRODUCTS[key] for key in products if key in PRODUCTS]
        if (
            not selected
            or len(selected) != len(products)
            or any(p.provider != provider for p in selected)
        ):
            raise BadRequestError(message="Choose products belonging to this integration provider")
        if provider == "google" and any(p.id == "gmail" for p in selected) and not subject:
            raise BadRequestError(
                message="A Gmail service account needs the mailbox user to impersonate"
            )
        if provider == "microsoft" and any(p.id == "excel" for p in selected):
            raise BadRequestError(
                message="Excel tools require delegated OAuth; Graph does not provide equivalent app-only access"
            )
        if (
            provider == "microsoft"
            and any(p.id in {"outlook_mail", "outlook_calendar", "teams"} for p in selected)
            and not subject
        ):
            raise BadRequestError(
                message="An application mailbox account needs the mailbox address it acts as"
            )
        if provider == "microsoft" and any(p.id == "teams" for p in selected):
            try:
                UUID(subject or "")
            except ValueError:
                raise BadRequestError(
                    message="A Teams application account needs the directory object ID of the user it reads"
                ) from None
        scopes = sorted(
            {
                scopes[0]
                for p in selected
                for op in p.operations
                if write or not op.side_effecting
                if (
                    scopes := application_scopes(p.id, op) if provider == "microsoft" else op.scopes
                )
            }
        )
        secrets_service = OrganizationSecretService(self.db)
        application_id = None
        if provider == "microsoft":
            grant = await secrets_service.integration_grant(
                organization_id=ctx.organization_id,
                secret_id=row.id,
                provider=provider,
                subject=subject,
                scopes=scopes,
            )
            allowed = {
                role
                for p in selected
                for op in p.operations
                if write or not op.side_effecting
                for role in application_scopes(p.id, op)
            }
            application_id = grant.application_id
            scopes = sorted(grant.granted_scopes & allowed)
            if not scopes:
                raise AuthorizationError(
                    message="Microsoft granted none of the selected products' application permissions"
                )
        else:
            await secrets_service.integration_token(
                organization_id=ctx.organization_id,
                secret_id=row.id,
                provider=provider,
                subject=subject,
                scopes=scopes,
            )
        source = "google_service_account" if provider == "google" else "microsoft_app"
        server_url = _GOOGLE_APIS if provider == "google" else "https://graph.microsoft.com"
        payload = McpOAuthPayload(
            server_url=server_url,
            started_at=_now_epoch(),
            authorization_endpoint="",
            token_endpoint="",
            client_id=str(row.id),
            scope=" ".join(scopes),
            resource=server_url,
            redirect_uri="",
            provider=source,
            integration_subject=subject,
            integration_application_id=application_id,
            integration_write_enabled=write,
            account_source_organization_id=ctx.organization_id,
            account_source_secret_id=row.id,
            account_source_generation=row.authorization_generation,
        )
        sealed = seal(
            payload.model_dump_json(),
            scope=VaultScope.organization(ctx.organization_id)
            if for_organization
            else VaultScope.user(ctx.subject_id),
        )
        if existing is not None:
            account = existing
        elif for_organization:
            account = await mcp_connection_repo.create_org_scoped(
                self.db,
                organization_id=ctx.organization_id,
                created_by_user_id=ctx.subject_id,
                name=f"{provider}-account-{uuid4().hex}",
                label=label or (subject or row.name)[:64],
                url=server_url,
                sealed_token=None,
                secret_key_version=sealed.key_version,
                allowed_tools=None,
                catalog_key=provider,
                purpose="account",
                auth_type="application",
                account_source_organization_id=ctx.organization_id,
            )
        else:
            account = await mcp_connection_repo.create(
                self.db,
                user_id=ctx.subject_id,
                name=f"{provider}-account-{uuid4().hex}",
                label=label or (subject or row.name)[:64],
                url=server_url,
                auth_token=None,
                secret_key_version=sealed.key_version,
                allowed_tools=None,
                catalog_key=provider,
                purpose="account",
                auth_type="application",
                account_source_organization_id=ctx.organization_id,
            )
        saved = await mcp_connection_repo.update(
            self.db,
            db_connection=account,
            update_data={
                "url": server_url,
                "auth_type": "application",
                "auth_token": None,
                "secret_key_version": sealed.key_version,
                "is_enabled": True,
                "oauth_state": None,
                "oauth_pending_payload": None,
                "poll_cursor": None,
                "last_error": None,
                "label": label or account.label,
                "account_source_organization_id": ctx.organization_id,
                "oauth_payload": sealed.ciphertext,
                "granted_scopes": scopes,
                "account_email": subject,
                "last_status": "ok",
                "authorization_generation": uuid4(),
            },
        )

        return await self._record_native_connection(ctx, saved)

    async def connect_imap_account(
        self,
        ctx: AuthContext,
        *,
        credential: ImapCredential,
        label: str,
        for_organization: bool,
        connection_id: UUID | None = None,
    ) -> McpConnection:
        refuse_binding_while_impersonating("Connecting an account")
        from app.repositories import member_repo
        from app.services.integrations.imap import mailbox

        if (
            await member_repo.get_active(
                self.db, organization_id=ctx.organization_id, user_id=ctx.subject_id
            )
            is None
        ):
            raise AuthorizationError(
                message="Connecting an account requires current organization membership"
            )
        existing = await self._reconnect_account(
            ctx, connection_id, provider="imap", auth_type="imap", for_organization=for_organization
        )
        async with mailbox(credential):
            pass
        payload = McpOAuthPayload(
            server_url="imap://mailbox",
            started_at=_now_epoch(),
            authorization_endpoint="",
            token_endpoint="",
            client_id="",
            resource="",
            redirect_uri="",
            provider="imap",
            integration_mail=credential,
            account_source_organization_id=ctx.organization_id,
        )
        scope = (
            VaultScope.organization(ctx.organization_id)
            if for_organization
            else VaultScope.user(ctx.subject_id)
        )
        sealed = seal(payload.model_dump_json(), scope=scope)
        name = f"imap-account-{uuid4().hex}"
        if existing is not None:
            row = existing
        elif for_organization:
            row = await mcp_connection_repo.create_org_scoped(
                self.db,
                organization_id=ctx.organization_id,
                created_by_user_id=ctx.subject_id,
                name=name,
                label=label or credential.username[:64],
                url="imap://mailbox",
                sealed_token=None,
                secret_key_version=sealed.key_version,
                allowed_tools=None,
                catalog_key="imap",
                purpose="account",
                auth_type="imap",
                account_source_organization_id=ctx.organization_id,
            )
        else:
            row = await mcp_connection_repo.create(
                self.db,
                user_id=ctx.subject_id,
                name=name,
                label=label or credential.username[:64],
                url="imap://mailbox",
                auth_token=None,
                secret_key_version=sealed.key_version,
                allowed_tools=None,
                catalog_key="imap",
                purpose="account",
                auth_type="imap",
                account_source_organization_id=ctx.organization_id,
            )
        saved = await mcp_connection_repo.update(
            self.db,
            db_connection=row,
            update_data={
                "url": "imap://mailbox",
                "auth_type": "imap",
                "auth_token": None,
                "secret_key_version": sealed.key_version,
                "is_enabled": True,
                "oauth_state": None,
                "oauth_pending_payload": None,
                "poll_cursor": None,
                "last_error": None,
                "label": label or row.label,
                "account_source_organization_id": ctx.organization_id,
                "authorization_generation": uuid4(),
                "oauth_payload": sealed.ciphertext,
                "granted_scopes": ["mail:read"],
                "account_email": credential.username,
                "last_status": "ok",
            },
        )

        return await self._record_native_connection(ctx, saved)

    def integration_mail_credential(
        self, account: McpConnection, *, organization_id: UUID
    ) -> ImapCredential:
        if (
            account.auth_type != "imap"
            or account_source_organization(account) != organization_id
            or not account.is_enabled
        ):
            raise AuthorizationError(message="This is not an authorized IMAP account")
        payload = _decode_payload(account, account.oauth_payload)
        if payload is None or payload.integration_mail is None:
            raise AuthorizationError(message="This IMAP account needs to be connected again")
        return payload.integration_mail

    async def connect_odoo_account(
        self,
        ctx: AuthContext,
        *,
        credential: OdooCredential,
        label: str,
        write: bool,
        for_organization: bool,
        connection_id: UUID | None = None,
    ) -> McpConnection:
        refuse_binding_while_impersonating("Connecting an account")
        from app.repositories import member_repo
        from app.services.integrations.odoo import identify

        if (
            await member_repo.get_active(
                self.db, organization_id=ctx.organization_id, user_id=ctx.subject_id
            )
            is None
        ):
            raise AuthorizationError(
                message="Connecting an account requires current organization membership"
            )
        existing = await self._reconnect_account(
            ctx, connection_id, provider="odoo", auth_type="odoo", for_organization=for_organization
        )
        await identify(credential)
        payload = McpOAuthPayload(
            server_url=credential.origin,
            started_at=_now_epoch(),
            authorization_endpoint="",
            token_endpoint="",
            client_id="",
            resource="",
            redirect_uri="",
            provider="odoo",
            integration_write_enabled=write,
            integration_odoo=credential,
            account_source_organization_id=ctx.organization_id,
        )
        scope = (
            VaultScope.organization(ctx.organization_id)
            if for_organization
            else VaultScope.user(ctx.subject_id)
        )
        sealed = seal(payload.model_dump_json(), scope=scope)
        name = f"odoo-account-{uuid4().hex}"
        if existing is not None:
            row = existing
        elif for_organization:
            row = await mcp_connection_repo.create_org_scoped(
                self.db,
                organization_id=ctx.organization_id,
                created_by_user_id=ctx.subject_id,
                name=name,
                label=label or credential.database[:64],
                url=credential.origin,
                sealed_token=None,
                secret_key_version=sealed.key_version,
                allowed_tools=None,
                catalog_key="odoo",
                purpose="account",
                auth_type="odoo",
                account_source_organization_id=ctx.organization_id,
            )
        else:
            row = await mcp_connection_repo.create(
                self.db,
                user_id=ctx.subject_id,
                name=name,
                label=label or credential.database[:64],
                url=credential.origin,
                auth_token=None,
                secret_key_version=sealed.key_version,
                allowed_tools=None,
                catalog_key="odoo",
                purpose="account",
                auth_type="odoo",
                account_source_organization_id=ctx.organization_id,
            )
        saved = await mcp_connection_repo.update(
            self.db,
            db_connection=row,
            update_data={
                "url": credential.origin,
                "auth_type": "odoo",
                "auth_token": None,
                "secret_key_version": sealed.key_version,
                "is_enabled": True,
                "oauth_state": None,
                "oauth_pending_payload": None,
                "poll_cursor": None,
                "last_error": None,
                "label": label or row.label,
                "account_source_organization_id": ctx.organization_id,
                "authorization_generation": uuid4(),
                "oauth_payload": sealed.ciphertext,
                "granted_scopes": ["odoo:read", "odoo:write"] if write else ["odoo:read"],
                "account_email": credential.database,
                "last_status": "ok",
            },
        )

        return await self._record_native_connection(ctx, saved)

    def integration_odoo_credential(
        self, account: McpConnection, *, organization_id: UUID
    ) -> OdooCredential:
        if (
            account.auth_type != "odoo"
            or account_source_organization(account) != organization_id
            or not account.is_enabled
        ):
            raise AuthorizationError(message="This is not an authorized Odoo account")
        payload = _decode_payload(account, account.oauth_payload)
        if payload is None or payload.integration_odoo is None:
            raise AuthorizationError(message="This Odoo account needs to be connected again")
        return payload.integration_odoo

    async def connect_slack_token(
        self,
        ctx: AuthContext,
        *,
        token: SecretStr,
        label: str,
        for_organization: bool,
        connection_id: UUID | None = None,
        write: bool = False,
    ) -> McpConnection:
        """Validate and seal a workspace user or bot token as a named account."""
        refuse_binding_while_impersonating("Connecting an account")
        if not token.get_secret_value().startswith(("xoxp-", "xoxb-")):
            raise BadRequestError(message="Use a Slack user token or bot token")
        from app.repositories import member_repo

        if (
            await member_repo.get_active(
                self.db, organization_id=ctx.organization_id, user_id=ctx.subject_id
            )
            is None
        ):
            raise AuthorizationError(
                message="Connecting an account requires current organization membership"
            )
        existing = await self._reconnect_account(
            ctx,
            connection_id,
            provider="slack",
            auth_type="bearer",
            for_organization=for_organization,
        )
        try:
            identity, scopes = await slack_oauth.identify(token)
        except OAuthError as exc:
            raise BadRequestError(message=str(exc)) from None
        scope = (
            VaultScope.organization(ctx.organization_id)
            if for_organization
            else VaultScope.user(ctx.subject_id)
        )
        sealed = seal(token.get_secret_value(), scope=scope)
        name = f"slack-account-{uuid4().hex}"
        if existing is not None:
            row = existing
        elif for_organization:
            row = await mcp_connection_repo.create_org_scoped(
                self.db,
                organization_id=ctx.organization_id,
                created_by_user_id=ctx.subject_id,
                name=name,
                label=label or identity[:64],
                url="https://slack.com/api",
                sealed_token=sealed.ciphertext,
                secret_key_version=sealed.key_version,
                allowed_tools=None,
                catalog_key="slack",
                purpose="account",
                account_source_organization_id=ctx.organization_id,
            )
        else:
            row = await mcp_connection_repo.create(
                self.db,
                user_id=ctx.subject_id,
                name=name,
                label=label or identity[:64],
                url="https://slack.com/api",
                auth_token=sealed.ciphertext,
                secret_key_version=sealed.key_version,
                allowed_tools=None,
                catalog_key="slack",
                purpose="account",
                account_source_organization_id=ctx.organization_id,
            )
        policy = McpOAuthPayload(
            server_url="https://slack.com/api",
            started_at=_now_epoch(),
            authorization_endpoint="",
            token_endpoint="",
            client_id="",
            resource="",
            redirect_uri="",
            provider="slack",
            integration_write_enabled=write,
            account_source_organization_id=ctx.organization_id,
        )
        sealed_policy = seal(policy.model_dump_json(), scope=scope, key_version=sealed.key_version)
        saved = await mcp_connection_repo.update(
            self.db,
            db_connection=row,
            update_data={
                "url": "https://slack.com/api",
                "auth_type": "bearer",
                "auth_token": sealed.ciphertext,
                "oauth_payload": sealed_policy.ciphertext,
                "secret_key_version": sealed.key_version,
                "is_enabled": True,
                "oauth_state": None,
                "oauth_pending_payload": None,
                "poll_cursor": None,
                "last_error": None,
                "label": label or row.label,
                "account_source_organization_id": ctx.organization_id,
                "authorization_generation": uuid4(),
                "granted_scopes": scopes,
                "account_email": identity,
                "last_status": "ok",
            },
        )

        return await self._record_native_connection(ctx, saved)

    async def _record_native_connection(
        self, ctx: AuthContext, account: McpConnection
    ) -> McpConnection:
        if account.scope == "org":
            await record_audit(
                self.db,
                actor_user_id=ctx.subject_id,
                organization_id=ctx.organization_id,
                action="account.connected",
                target_type="mcp_connection",
                target_id=str(account.id),
                details={"provider": account.catalog_key},
            )
        return account

    @staticmethod
    async def _native_account_email(provider: str, access_token: str) -> str | None:
        if provider == "microsoft":
            return await microsoft_oauth.account_email(access_token)
        if provider == "slack":
            identity, _ = await slack_oauth.identify(SecretStr(access_token))
            return identity
        return await google_oauth.account_email(access_token)

    async def _name_account(
        self, connection: McpConnection, access_token: str, *, authority: AuthContext | None = None
    ) -> McpConnection:
        """Label a just-connected account with its address, folding a re-consent into the
        grant the same address already has rather than holding the account twice."""
        provider = connection.catalog_key or "google"
        email = await self._native_account_email(provider, access_token)
        siblings = await mcp_connection_repo.list_accounts(
            self.db,
            provider=provider,
            user_id=connection.user_id if connection.scope == "user" else None,
            organization_id=connection.organization_id if connection.scope == "org" else None,
        )
        earlier = next(
            (
                row
                for row in siblings
                if email is not None
                and row.id != connection.id
                and (row.account_email or row.label) == email
                and account_source_organization(row) == account_source_organization(connection)
            ),
            None,
        )
        if earlier is None:
            return await mcp_connection_repo.update(
                self.db,
                db_connection=connection,
                update_data={
                    "account_source_organization_id": account_source_organization(connection),
                    "account_email": email,
                    "label": connection.label or (email or f"{provider.title()} account")[:64],
                    "name": f"{provider}-account-{connection.id.hex}",
                },
            )
        # A first consent for a known address becomes a reconnect. Only the
        # temporary row belongs to this flow until the earlier grant is authorized.
        if connection.scope == "org" and (
            authority is None or not await self._may_manage_connection(authority, earlier)
        ):
            await mcp_connection_repo.delete(self.db, db_connection=connection)
            raise OAuthError("You cannot reconnect this organization account.")
        payload = _decode_payload(connection, connection.oauth_payload)
        if payload is None:
            raise OAuthError("The new account grant cannot be read; connect it again.")
        live = _decode_payload(earlier, earlier.oauth_payload)
        refused = None
        if live is not None and bool(live.bridge_url) != bool(payload.bridge_url):
            refused = "Reconnect with the account's original credential source"
        elif live is not None and live.refresh_token and payload.refresh_token is None:
            if await _same_direct_oauth_account(live, payload):
                payload = payload.model_copy(update={"refresh_token": live.refresh_token})
            else:
                refused = (
                    "The provider did not grant offline access. Reconnect and allow "
                    "offline access to replace the existing account."
                )
        if refused is not None:
            # The callback reports refusal as a normal response. Remove its
            # temporary row in the same transaction so it cannot become a connection.
            await mcp_connection_repo.delete(self.db, db_connection=connection)
            raise OAuthError(refused)
        sealed = seal(payload.model_dump_json(), scope=connection_scope(earlier))
        earlier = await mcp_connection_repo.update(
            self.db,
            db_connection=earlier,
            update_data={
                "authorization_generation": uuid4(),
                "oauth_payload": sealed.ciphertext,
                "secret_key_version": sealed.key_version,
                "oauth_pending_payload": None,
                "oauth_state": None,
                "auth_token": None,
                "account_email": email,
                "label": connection.label or earlier.label,
                "granted_scopes": connection.granted_scopes,
                "last_status": "ok",
                "last_error": None,
                "last_checked_at": datetime.now(UTC),
            },
        )
        await mcp_connection_repo.delete(self.db, db_connection=connection)
        return earlier

    async def list_accounts(
        self, ctx: AuthContext, *, for_organization: bool, provider: str | None = "google"
    ) -> list[McpConnection]:
        """The caller's own connected accounts, or the organization's."""
        accounts = await mcp_connection_repo.list_accounts(
            self.db,
            provider=provider,
            user_id=None if for_organization else ctx.subject_id,
            organization_id=ctx.organization_id if for_organization else None,
        )

        return (
            accounts
            if for_organization
            else [
                account
                for account in accounts
                if account_source_organization(account) in (None, ctx.organization_id)
            ]
        )

    async def get_org_account(self, ctx: AuthContext, account_id: UUID) -> McpConnection:
        """Resolve an organization account without opening its credentials."""
        account = await mcp_connection_repo.get_account(self.db, account_id)
        if (
            account is None
            or account.scope != "org"
            or account.organization_id != ctx.organization_id
        ):
            raise NotFoundError(message="Connected account not found")
        return account

    async def delete_account(
        self, ctx: AuthContext, account_id: UUID, *, for_organization: bool
    ) -> None:
        """Disconnect an account: the grant is deleted here, not revoked at Google.

        Raises:
            NotFoundError: No such account belongs to the caller, or to the
                organization - the same answer, so an id is no probe.
        """
        await mcp_connection_repo.lock_account_owner(
            self.db,
            user_id=None if for_organization else ctx.subject_id,
            organization_id=ctx.organization_id if for_organization else None,
        )
        account = await mcp_connection_repo.get_account(self.db, account_id)
        owned = account is not None and (
            (account.scope == "org" and account.organization_id == ctx.organization_id)
            if for_organization
            else (account.scope == "user" and account.user_id == ctx.subject_id)
        )
        if (
            account is None
            or not owned
            or (for_organization and not await self._may_manage_connection(ctx, account))
        ):
            raise NotFoundError(
                message="Connected account not found", details={"account_id": account_id}
            )
        from app.services.agent_trigger import AgentTriggerService

        source_org = account.organization_id or account_source_organization(account)
        if source_org is not None:
            await AgentTriggerService(self.db).release_polled_connection(
                organization_id=source_org, connection_id=account.id
            )
        await mcp_connection_repo.delete(self.db, db_connection=account)
        if for_organization:
            await record_audit(
                self.db,
                actor_user_id=ctx.subject_id,
                organization_id=ctx.organization_id,
                action="account.disconnected",
                target_type="mcp_connection",
                target_id=str(account.id),
                details={"provider": account.catalog_key},
            )

    async def _account_source_current(
        self, account: McpConnection, payload: McpOAuthPayload, organization_id: UUID
    ) -> bool:
        from app.repositories import organization_secret_repo

        if payload.account_source_organization_id != organization_id or (
            account.scope == "org" and account.organization_id != organization_id
        ):
            return False
        if account.scope == "user":
            membership = (
                await PrincipalService(self.db).for_deferred_member(
                    organization_id=organization_id, user_id=account.user_id
                )
                if account.user_id is not None
                else None
            )
            if membership is None:
                return False
            if account.auth_type == "application" and payload.account_source_secret_id is not None:
                # A personal application grant carries the member's permission to
                # use this vault credential; unlike delegated OAuth it has no
                # provider-side user consent limiting the resulting authority.
                try:
                    await OrganizationSecretService(self.db).get_usable(
                        membership,
                        payload.account_source_secret_id,
                        kind=SecretKind.GCP_SERVICE_ACCOUNT
                        if payload.provider == "google_service_account"
                        else SecretKind.ENTRA_APP,
                        perm=Perm.SECRETS_EDIT,
                    )
                except NotFoundError:
                    return False
        if payload.bridge_url is not None:
            return (
                account.purpose == "account"
                and account.auth_type == "oauth"
                and payload.provider in {"google", "microsoft", "slack"}
                and payload.client_secret is None
                and payload.account_source_secret_id is None
                and payload.account_source_generation is None
                and bool(settings.OAUTH_BRIDGE_URL)
                and payload.bridge_url == settings.OAUTH_BRIDGE_URL
            )
        if payload.account_source_secret_id is None or payload.account_source_generation is None:
            return False
        if payload.organization_oauth_client:
            from app.core.secret_kinds import normalized_mcp_server

            source = await organization_secret_repo.mcp_oauth_client(
                self.db,
                organization_id=organization_id,
                server_url=normalized_mcp_server(payload.server_url),
            )
            return (
                source is not None
                and source.id == payload.account_source_secret_id
                and source.authorization_generation == payload.account_source_generation
            )
        return (
            await organization_secret_repo.authorization_generation(
                self.db, payload.account_source_secret_id, organization_id=organization_id
            )
            == payload.account_source_generation
        )

    @staticmethod
    def integration_application_id(account: McpConnection) -> str:
        payload = _decode_payload(account, account.oauth_payload)
        if payload is None or payload.integration_application_id is None:
            raise BadRequestError(
                message="Reconnect this application account to identify its file edits"
            )
        return payload.integration_application_id

    @staticmethod
    def integration_writes_enabled(account: McpConnection) -> bool:
        if account.auth_type == "bearer" and account.oauth_payload is None:
            return True
        payload = _decode_payload(account, account.oauth_payload)
        return payload is not None and payload.integration_write_enabled

    async def account_needs_reconnect(
        self, account: McpConnection, *, organization_id: UUID
    ) -> bool:
        """Check stored authorization and its source generation without a provider call."""
        if not account.account_authorized or account.authorization_expired:
            return True
        if account.auth_type not in {"oauth", "application"}:
            return False
        payload = _decode_payload(account, account.oauth_payload)
        return payload is None or not await self._account_source_current(
            account, payload, organization_id
        )

    async def integration_access_token(
        self, account: McpConnection, *, organization_id: UUID
    ) -> SecretStr | None:
        """A current account's credential, handed only to the native API transport.

        Account ownership is checked by IntegrationService before this call. OAuth
        grants additionally remain tied to the organization's live client generation.
        """
        if account.auth_type == "bearer":
            if account_source_organization(account) != organization_id or not account.is_enabled:
                return None
            headers = await resolve_auth_headers(account)
            value = headers.get("Authorization", "") if headers else ""
            return SecretStr(value.removeprefix("Bearer ")) if value.startswith("Bearer ") else None
        payload = _decode_payload(account, account.oauth_payload)
        if payload is None or not await self._account_source_current(
            account, payload, organization_id
        ):
            return None
        if account.auth_type == "application" and payload.account_source_secret_id is not None:
            return await OrganizationSecretService(self.db).integration_token(
                organization_id=organization_id,
                secret_id=payload.account_source_secret_id,
                provider="google" if payload.provider == "google_service_account" else "microsoft",
                subject=payload.integration_subject,
                scopes=list(account.granted_scopes or ()),
            )
        headers = await resolve_auth_headers(account)
        authorization = headers.get("Authorization", "") if headers else ""
        return (
            SecretStr(authorization.removeprefix("Bearer "))
            if authorization.startswith("Bearer ")
            else None
        )

    async def account_grant(
        self, account: McpConnection, *, organization_id: UUID
    ) -> AccountGrant | None:
        """What a mount signs in to the account with, or `None` for one that cannot.

        The refresh token and the client it was issued to, handed to the library
        that refreshes the access token itself through the run. `None` for a grant
        that will not unseal or has no refresh token - the person connects again.
        """
        if account.authorization_expired:
            return None
        payload = _decode_payload(account, account.oauth_payload)
        if (
            payload is None
            or payload.refresh_token is None
            or payload.client_secret is None
            or payload.account_source_secret_id is None
            or payload.account_source_generation is None
        ):
            return None
        if not await self._account_source_current(account, payload, organization_id):
            return None
        return AccountGrant(
            email=account.account_email or account.label or account.name,
            client_id=payload.client_id,
            client_secret=payload.client_secret,
            refresh_token=payload.refresh_token,
            scopes=frozenset(account.granted_scopes or ()),
        )

    async def _may_finish_org_consent(
        self, connection: McpConnection, initiator_id: UUID, provider: str | None
    ) -> bool:
        """Repeat the start checks with current membership before exchanging the code."""
        ctx = await PrincipalService(self.db).for_continuation(
            organization_id=connection_scope(connection).subject_id, user_id=initiator_id
        )
        if ctx is None or not PrincipalService.holds(ctx, Perm.MCP_MANAGE):
            return False
        if connection.purpose == "portal":
            return can_manage_shared_mcp(ctx)
        if provider == github_oauth.PROVIDER and not can_manage_shared_mcp(ctx):
            return False
        return await self._may_manage_connection(ctx, connection)

    async def oauth_callback(
        self,
        *,
        state: str,
        code: str,
        browser_nonce: str | None = None,
        acting_user_id: UUID | None = None,
    ) -> McpConnection:
        """Complete the flow: exchange the code for tokens and store them.

        Authenticated by *state* (an unguessable CSRF token we issued), so this
        needs no user session for ordinary MCP/portal connections. A connected
        account additionally requires its starting browser nonce and signed-in user.
        The provider redirect lands here without our
        cookies. The pending flow is promoted to the live payload only now, so
        a flow that is never completed leaves the previous tokens in place.
        """
        connection = await mcp_connection_repo.get_by_oauth_state(self.db, state)
        if connection is None or not connection.oauth_pending_payload:
            raise NotFoundError(message="OAuth session not found or already completed")
        if connection.purpose == "account":
            await mcp_connection_repo.lock_account_owner(
                self.db,
                user_id=connection.user_id if connection.scope == "user" else None,
                organization_id=connection.organization_id if connection.scope == "org" else None,
            )
            connection = await mcp_connection_repo.get_by_oauth_state(self.db, state)
            if connection is None or not connection.oauth_pending_payload:
                raise NotFoundError(message="OAuth session not found or already completed")
        payload = _decode_payload(connection, connection.oauth_pending_payload)
        if payload is None:
            raise OAuthError("This authorization session is no longer valid - start again.")
        if connection.purpose == "mcp":
            await mcp_policy.require_server(
                self.db,
                connection.organization_id or payload.mcp_organization_id,
                key=connection.catalog_key,
                url=payload.server_url,
            )
        if _now_epoch() - payload.started_at > mcp_oauth.FLOW_TTL_SECS:
            raise OAuthError("This authorization session has expired - start again.")
        # Newly staged organization flows carry the initiator in the sealed
        # pending payload. Discard it before promoting the credential.
        if payload.mcp_initiator_id is not None:
            if not await self._may_finish_org_consent(
                connection, payload.mcp_initiator_id, payload.provider
            ):
                raise OAuthError("Your organization access changed. Start consent again.")
            payload = payload.model_copy(update={"mcp_initiator_id": None})
        authority: AuthContext | None = None
        if connection.purpose == "account":
            if (
                browser_nonce is None
                or payload.browser_nonce_digest is None
                or not secrets.compare_digest(
                    payload.browser_nonce_digest, hashlib.sha256(browser_nonce.encode()).hexdigest()
                )
                or acting_user_id is None
                or acting_user_id != payload.account_initiator_id
            ):
                raise OAuthError(
                    "Complete account consent in the browser and account that started it."
                )
            if connection.scope == "org":
                authority = await PrincipalService(self.db).for_continuation(
                    organization_id=connection_scope(connection).subject_id,
                    user_id=acting_user_id,
                )
                if (
                    authority is None
                    or not PrincipalService.holds(authority, Perm.MCP_MANAGE)
                    or not await self._may_manage_connection(authority, connection)
                ):
                    raise OAuthError(
                        "Your organization access changed; start account consent again."
                    )
        if (connection.purpose == "account" or payload.organization_oauth_client) and (
            (
                connection.purpose == "account"
                and connection.scope == "user"
                and connection.account_source_organization_id
                != payload.account_source_organization_id
            )
            or payload.account_source_organization_id is None
            or not await self._account_source_current(
                connection, payload, payload.account_source_organization_id
            )
        ):
            raise OAuthError(
                "The account's organization or OAuth client changed; start consent again."
            )
        previous_refresh = None
        if payload.bridge_url:
            from app.services.integrations import bridge

            grant = await bridge.token(payload, code=code)
            payload = _apply_token(payload, grant.token()).model_copy(
                update={"bridge_receipt": grant.receipt, "code_verifier": None}
            )
            granted_scopes = (grant.scope or "").replace(",", " ").split()
        elif payload.provider == "slack":
            slack_token = await slack_oauth.exchange_code(
                client_id=payload.client_id,
                client_secret=_revealed(payload.client_secret) or "",
                code=code,
                redirect_uri=payload.redirect_uri,
            )
            payload = payload.model_copy(
                update={
                    "access_token": slack_token.access_token,
                    "refresh_token": slack_token.refresh_token,
                    "expires_at": _now_epoch() + slack_token.expires_in
                    if slack_token.expires_in
                    else None,
                }
            )
            granted_scopes = slack_token.scope.split(",")
        elif payload.provider == github_oauth.PROVIDER:
            payload, granted_scopes = await _complete_github_flow(payload, code)
        elif payload.provider in {google_oauth.PROVIDER, microsoft_oauth.PROVIDER}:
            complete = (
                _complete_google_flow
                if payload.provider == google_oauth.PROVIDER
                else _complete_microsoft_flow
            )
            payload, granted_scopes = await complete(payload, code)
            if payload.refresh_token is None and connection.oauth_payload:
                live = _decode_payload(connection, connection.oauth_payload)
                if live is not None and live.refresh_token:
                    if connection.purpose != "account":
                        # Wait for the mailbox identity before retaining offline access.
                        previous_refresh = live.refresh_token
                    else:
                        # The account picker can switch identities, and the displayed
                        # address is not proof that the old token belongs to this grant.
                        raise OAuthError(
                            "The provider did not grant offline access. Reconnect and allow "
                            "offline access to replace the existing account."
                        )
        else:
            payload, granted_scopes = await _complete_mcp_flow(payload, code)
        # A polled grant's reading position starts *now*, at consent - not at the
        # first heartbeat up to a minute later. The first poll with no cursor
        # snapshots the mailbox and emits nothing, so mail arriving inside that
        # gap would be inside the snapshot and permanently skipped as if it
        # predated the connection. Best-effort: a provider that cannot answer
        # right now leaves the cursor to the first poll, which is the old window
        # rather than a broken flow.
        #
        # On a re-consent the position already reached is kept - a snapshot would
        # skip everything between the last poll and now - but only for the same
        # account. The consent screen asks which account to use, and a cursor
        # (Gmail's history id, Outlook's folder ids and delta links) belongs to
        # the one it was read from: kept across a switch, it is polled against the
        # new account and never advances again (Codex on #2195). Each cursor
        # names its account, so the fresh snapshot is what tells them apart.
        poll_cursor = connection.poll_cursor
        access_token = _revealed(payload.access_token)
        reconnect_identity = None
        if payload.account_reconnect_id is not None:
            if payload.account_reconnect_id != connection.id:
                raise OAuthError("This reconnect session belongs to another account")
            reconnect_identity = await self._native_account_email(
                connection.catalog_key or "google", access_token or ""
            )
            siblings = await mcp_connection_repo.list_accounts(
                self.db,
                provider=connection.catalog_key or "google",
                user_id=connection.user_id if connection.scope == "user" else None,
                organization_id=connection.organization_id if connection.scope == "org" else None,
            )
            if reconnect_identity is not None and any(
                row.id != connection.id
                and row.account_email == reconnect_identity
                and account_source_organization(row) == account_source_organization(connection)
                for row in siblings
            ):
                raise OAuthError(
                    "This identity is already connected to another account; reconnect that account instead"
                )
            poll_cursor = None
        elif connection.purpose == "account":
            siblings = await mcp_connection_repo.list_accounts(
                self.db,
                provider=connection.catalog_key or "google",
                user_id=connection.user_id if connection.scope == "user" else None,
                organization_id=connection.organization_id if connection.scope == "org" else None,
            )
            if any(row.auth_type != "oauth" for row in siblings):
                identity = await self._native_account_email(
                    connection.catalog_key or "google", access_token or ""
                )
                if identity is not None and any(
                    row.auth_type != "oauth"
                    and row.account_email == identity
                    and account_source_organization(row) == account_source_organization(connection)
                    for row in siblings
                ):
                    raise OAuthError(
                        "This identity uses another authentication method; reconnect its existing account instead"
                    )
        if connection.purpose == "portal" and connection.portal_key is not None:
            fresh = (
                await _initial_poll_cursor(
                    portal_key=connection.portal_key, access_token=access_token
                )
                if access_token
                else None
            )
            if not _same_account(poll_cursor, fresh):
                if previous_refresh and connection.portal_key in portal_catalog.MAILBOX_PORTAL_KEYS:
                    raise OAuthError(
                        "Could not confirm the same mailbox. Reconnect and allow offline access "
                        "to replace the existing account."
                    )
                poll_cursor = fresh
        if previous_refresh:
            payload = payload.model_copy(update={"refresh_token": previous_refresh})
        identity_consent_cleared = False
        identity_consent_actor = payload.mcp_initiator_id
        if (
            connection.scope == "org"
            and connection.purpose == "mcp"
            and connection.organization_id is not None
        ):
            # Serialize the endpoint change with settings edits that can grant consent.
            locked = await mcp_connection_repo.get_org_scoped_by_id(
                self.db,
                organization_id=connection.organization_id,
                connection_id=connection.id,
                for_update=True,
            )
            if locked is None or locked.oauth_state != state:
                raise NotFoundError(message="OAuth session not found or already completed")
            connection = locked
            identity_consent_cleared = bool(
                connection.send_identity and connection.url != payload.server_url
            )
        connection = await mcp_connection_repo.update(
            self.db,
            db_connection=connection,
            update_data={
                "poll_cursor": poll_cursor,
                "authorization_generation": uuid4(),
                "last_tools": None,
                # The URL moves together with the tokens issued for it.
                "url": payload.server_url,
                **({"send_identity": False} if identity_consent_cleared else {}),
                # A row staged as an upgrade (a pre-OAuth bearer connection to a
                # catalog entry) is promoted only now, with the consent in hand:
                # the OAuth token takes over and the static one is dropped, so a
                # flow abandoned at the consent screen never broke the bearer.
                "auth_type": "oauth",
                "auth_token": None,
                "oauth_payload": _seal_for(connection, payload.model_dump_json()).ciphertext,
                **(
                    {"account_source_organization_id": payload.account_source_organization_id}
                    if connection.purpose == "mcp"
                    else {}
                ),
                "oauth_pending_payload": None,
                "oauth_state": None,
                # The scopes the provider actually granted, mirrored out of the
                # sealed payload into a plain column so the trigger-portal webhook
                # path can read them without unwrapping the token. Only that path
                # reads it; tool-calling is unaffected.
                "granted_scopes": granted_scopes,
                **(
                    {"account_email": reconnect_identity}
                    if payload.account_reconnect_id is not None
                    else {}
                ),
                "last_status": "ok",
                "last_error": None,
                "last_checked_at": datetime.now(UTC),
            },
        )
        if identity_consent_cleared and connection.organization_id is not None:
            # The setting change is audited like one made in the connection's
            # settings, attributed to whoever started the OAuth flow (#4267).
            await record_audit(
                self.db,
                actor_user_id=identity_consent_actor,
                organization_id=connection.organization_id,
                action="mcp_connection.updated",
                target_type="mcp_connection",
                target_id=str(connection.id),
                details={"fields": ["send_identity", "url"], "send_identity": False},
            )
        if connection.purpose == "portal":
            return connection
        if connection.purpose == "account":
            named = (
                connection
                if payload.account_reconnect_id is not None
                else await self._name_account(connection, access_token or "", authority=authority)
            )
            if named.scope == "org":
                await record_audit(
                    self.db,
                    actor_user_id=acting_user_id,
                    organization_id=named.organization_id,
                    action="account.connected",
                    target_type="mcp_connection",
                    target_id=str(named.id),
                    details={"provider": named.catalog_key},
                )
            return named
        # Listed now, with the consent just granted, rather than on somebody's
        # first click of Check: a server connected from the Builder or a chat
        # has its tools to choose from by the time the person is back there.
        # `_probe` records a server that will not answer as the error it is.
        connection, _, _ = await self._probe(
            connection,
            organization_id=payload.mcp_organization_id,
            auth_headers={"Authorization": f"Bearer {access_token}"} if access_token else {},
        )
        return connection

    async def _get_owned(
        self, *, user_id: UUID, connection_id: UUID, for_update: bool = False
    ) -> McpConnection:
        fetch = (
            mcp_connection_repo.get_by_id_for_update
            if for_update
            else mcp_connection_repo.get_by_id
        )
        db_connection = await fetch(self.db, connection_id)
        # The scope check is the load-bearing half. These routes authorize on
        # `user_id` alone and demand no organization permission, so without it
        # whoever created an organization connection could repoint a published
        # agent's server at a host of their choosing.
        if (
            db_connection is None
            or db_connection.purpose != "mcp"
            or db_connection.scope != "user"
            or db_connection.user_id != user_id
        ):
            raise NotFoundError(
                message="MCP connection not found",
                details={"connection_id": str(connection_id)},
            )
        return db_connection

    async def list_for_org(
        self, ctx: AuthContext, *, include_archived: bool = False
    ) -> tuple[list[McpConnection], int]:
        """Servers this caller can manage, including explicit grants. Archived ones only
        when asked for."""
        rows, _ = await mcp_connection_repo.list_org_scoped(
            self.db, organization_id=ctx.organization_id
        )
        rows = [row for row in rows if include_archived or row.archived_at is None]
        reached = await self.manageable_connection_ids(ctx, rows)
        kept = [row for row in rows if row.id in reached]
        return kept, len(kept)

    async def list_usable(self, ctx: AuthContext) -> list[McpConnection]:
        """Servers a workflow may bind, including disabled ones a step can still name,
        and leaving archived ones out.

        Organization-wide servers are available to workflow editors even when
        their role cannot manage the connection. Restricted audiences still apply.
        """
        rows, _ = await mcp_connection_repo.list_org_scoped(
            self.db, organization_id=ctx.organization_id
        )
        rows = [row for row in rows if row.archived_at is None]
        narrowed = [row for row in rows if row.visibility != Visibility.ORG.value]
        reached = await self.manageable_connection_ids(ctx, narrowed)
        return [row for row in rows if row.visibility == Visibility.ORG.value or row.id in reached]

    async def used_by(
        self, ctx: AuthContext, connections: list[McpConnection]
    ) -> dict[UUID, list[AgentUsage]]:
        """The agents binding each of these connections that the caller may see (#2072)."""
        return await agents_using_mcp(self.db, ctx, [row.id for row in connections])

    async def recent_calls(
        self, ctx: AuthContext, *, connection_id: UUID, limit: int = RECENT_CALLS
    ) -> list[McpToolCallRead]:
        """What agents asked one organization server to do, newest first (#2072).

        Found by the connection each call recorded, so a member's own connection
        that shares the server's name is not listed here, and calls from before it
        was recorded are not listed at all. The tool is named without the prefix
        the server's current name gives it. The caller must reach the server;
        arguments and results are never read.
        """
        connection = await self._get_org(ctx, connection_id)
        prefix = tool_prefix(connection.name)
        calls = await conversation_repo.recent_tool_calls(
            self.db, organization_id=ctx.organization_id, connection_id=connection.id, limit=limit
        )
        return [
            McpToolCallRead(
                tool=call.tool_name.removeprefix(f"{prefix}_"),
                status=call.status,
                started_at=call.started_at,
                duration_ms=call.duration_ms,
                agent_id=call.agent_id,
                agent_name=call.agent_name,
                run_id=call.run_id,
            )
            for call in calls
        ]

    async def _known_catalog_key(self, catalog_key: str) -> bool:
        """Whether a key names a server this deployment can identify.

        Two catalogs answer to this, and the second is the reason the check is
        not `get_entry` alone: the listing serves 99 curated entries beside
        5,703 mirrored from the public registry, and it hands back the registry
        row's own id as the key. Validating against the curated set alone
        refused every unreviewed server with `Unknown catalog server` - so the
        mirror was searchable and connectable personally, and unusable for the
        organization connections agents actually bind to.
        """
        if get_entry(catalog_key) is not None:
            return True
        return await mcp_registry_server_repo.get(self.db, catalog_key) is not None

    async def publish_template(
        self, ctx: AuthContext, slug: str, data: McpFieldTemplate | None, revision: str | None
    ) -> McpFieldTemplateRead | None:
        """Publish public field metadata or withdraw it. An edit always retires the old grant."""
        key = f"org-{slug}-{ctx.organization_id.hex}"
        # A template belongs to the organization. Editing one retires all of its
        # grants, including those for connections owned by other members.
        _require_shared_mcp(ctx)
        if template_owner(key) != ctx.organization_id:
            raise refused_field("slug", "Use up to 26 lowercase letters, digits and hyphens")
        response = None
        candidate = None
        if data:
            await _checked_url(data.url)
            candidate = StoredMcpTemplate(**data.model_dump(), grant=uuid4())
            try:
                entry = template_entry(key, candidate)
            except ValueError as exc:
                raise refused_field("personal_fields", str(exc)) from exc
            response = McpFieldTemplateRead.model_validate(
                {**data.model_dump(), "key": key, "field_revision": entry.field_revision}
            )
        org = await organization_repo.lock_mcp_field_templates(self.db, ctx.organization_id)
        if org is None:
            raise NotFoundError(message="Organization not found", details={})
        templates = dict(org.mcp_field_templates or {})
        current = templates.get(key)
        if current is None and (revision or not candidate):
            raise NotFoundError(message="Server template not found", details={})
        if (
            current is not None
            and template_entry(key, StoredMcpTemplate.model_validate(current)).field_revision
            != revision
        ):
            raise AlreadyExistsError(
                message="Reload the latest server definition before editing", details={}
            )
        if candidate:
            if not current and len(templates) >= 64:
                raise refused_field(
                    "slug", "Each organization can publish up to 64 personal servers"
                )
            templates[key] = candidate.model_dump(mode="json")
        else:
            del templates[key]
        await organization_repo.set_mcp_field_templates(self.db, org, templates)
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="mcp_template.published" if candidate else "mcp_template.removed",
            target_type="mcp_template",
            target_id=slug,
            details={"slug": slug, "key": key},
        )
        return response

    async def create_for_org(self, ctx: AuthContext, data: OrgMcpConnectionCreate) -> McpConnection:
        """Seal a credential for this organization and store the connection.

        Raises:
            BadRequestError: If `catalog_key` names neither a curated catalog
                entry nor a mirrored registry row. A key nothing recognises
                would show up in the Builder as a server with no name and no
                logo, which reads as a broken row rather than as the typo it is.
            AlreadyExistsError: If the name is taken inside this organization.
                The name becomes the agent's tool prefix, so two servers sharing
                one is two sets of tools nobody can tell apart.
        """
        entry = get_entry(data.catalog_key or "")
        if (entry and entry.personal_fields) or template_owner(data.catalog_key or ""):
            raise refused_field("catalog_key", "Each member must connect their own account")
        if data.catalog_key is not None and not await self._known_catalog_key(data.catalog_key):
            raise BadRequestError(
                message=f"Unknown catalog server: {data.catalog_key}",
                details={"catalog_key": data.catalog_key},
            )
        await mcp_policy.require_server(
            self.db, ctx.organization_id, key=data.catalog_key, url=data.url
        )
        url = await _checked_url(data.url)
        existing = await mcp_connection_repo.get_org_scoped_by_name(
            self.db, organization_id=ctx.organization_id, name=data.name
        )
        if existing is not None:
            refuse_archived_connection(existing)
            raise AlreadyExistsError(
                message="This organization already has an MCP server with that name",
                details={"name": data.name},
            )
        if data.catalog_key is not None:
            await self._refuse_an_unnamed_second_org_account(
                ctx, catalog_key=data.catalog_key, name=data.name, label=data.label
            )
        token = data.auth_token.strip() if data.auth_token else None
        if token:
            refuse_binding_while_impersonating("Adding an integration token")
        sealed = seal(token, scope=VaultScope.organization(ctx.organization_id)) if token else None
        try:
            connection = await mcp_connection_repo.create_org_scoped(
                self.db,
                organization_id=ctx.organization_id,
                created_by_user_id=ctx.subject_id,
                name=data.name,
                url=url,
                sealed_token=sealed.ciphertext if sealed else None,
                secret_key_version=sealed.key_version if sealed else current_key_version(),
                allowed_tools=data.allowed_tools,
                catalog_key=data.catalog_key,
                is_enabled=data.is_enabled,
                label=_stored_label(data.label),
                visibility=data.visibility.value,
            )
        except IntegrityError as exc:
            raise AlreadyExistsError(
                message="This organization already has an MCP server with that name",
                details={"name": data.name},
            ) from exc
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="mcp_connection.created",
            target_type="mcp_connection",
            target_id=str(connection.id),
            # The token never reaches the audit log. What identifies the row is
            # the name and where it points, both of which are already public.
            details={"name": data.name, "url": url, "catalog_key": data.catalog_key},
        )
        if data.group_ids or data.user_ids:
            await SharingService(self.db).restrict_to(
                ctx,
                connection,
                resource_type=MCP_CONNECTION,
                group_ids=data.group_ids,
                user_ids=data.user_ids,
            )
        return connection

    async def update_for_org(
        self, ctx: AuthContext, *, connection_id: UUID, data: OrgMcpConnectionUpdate
    ) -> McpConnection:
        # Locked from the read - same reason as `update` above.
        db_connection = await self._get_org(ctx, connection_id, for_update=True)
        refuse_archived_connection(db_connection)
        if data.url or data.is_enabled or data.auth_token:
            await mcp_policy.require_server(
                self.db,
                ctx.organization_id,
                key=db_connection.catalog_key,
                url=data.url or db_connection.url,
            )
        update_data: dict[str, Any] = writable(
            data,
            over=McpConnection,
            exclude={"clear_allowed_tools", "send_identity_endpoint"},
        )
        # Consent covers the exact configured URL. A replacement requires a
        # fresh explicit opt-in even if the original recipient was opted in.
        url = db_connection.url
        if "url" in update_data:
            url = update_data["url"] = await _checked_url(update_data["url"])
            _refuse_token_left_behind(db_connection, update_data)
        moved = url != db_connection.url
        if moved and db_connection.send_identity and "send_identity" not in update_data:
            update_data["send_identity"] = False
        if data.send_identity is not None and (
            data.send_identity_endpoint is None or data.send_identity_endpoint.strip() != url
        ):
            # The row is locked, so this is the endpoint the change would apply
            # to. A grant or withdrawal made for another endpoint - because the
            # connection was repointed after the administrator opened it - needs
            # the administrator to look at the current endpoint and consent again.
            raise ConflictError(
                message=(
                    "The server's endpoint is not the one reviewed for member identity. "
                    "Reload the connection and choose again for its current endpoint."
                ),
                details={"refused_field": "send_identity"},
            )
        if data.send_identity is True:
            refuse_binding_while_impersonating("Sharing member identity with an MCP server")
            if not supported_endpoint(url):
                raise refused_field(
                    "send_identity",
                    "Member identity requires an HTTPS Streamable HTTP or SSE MCP endpoint",
                )
        if not moved and update_data.get("send_identity") == db_connection.send_identity:
            update_data.pop("send_identity", None)

        # What the caller changed, snapshotted before the staleness resets below
        # add their own keys - those are bookkeeping, not an edit the audit should
        # report (#1521).
        edited_fields = set(update_data)
        if data.clear_allowed_tools:
            edited_fields.add("allowed_tools")

        if "label" in update_data:
            update_data["label"] = _stored_label(update_data["label"])

        if "name" in update_data and update_data["name"] != db_connection.name:
            collision = await mcp_connection_repo.get_org_scoped_by_name(
                self.db, organization_id=ctx.organization_id, name=update_data["name"]
            )
            if collision is not None:
                raise AlreadyExistsError(
                    message="This organization already has an MCP server with that name",
                    details={"name": update_data["name"]},
                )

        if "auth_token" in update_data:
            token = (update_data["auth_token"] or "").strip()
            if token:
                refuse_binding_while_impersonating("Adding an integration token")
            # "" clears the stored token; a non-empty value replaces it, sealed at
            # the row's version - one version column covers every envelope in the
            # row, so bumping it would orphan the OAuth siblings (#552).
            sealed = _seal_for(db_connection, token) if token else None
            update_data["auth_token"] = sealed.ciphertext if sealed else None

        if data.clear_allowed_tools:
            update_data["allowed_tools"] = None

        # URL or credentials changed → the previous check result is stale.
        if "url" in update_data or "auth_token" in update_data:
            update_data.setdefault("last_status", None)
            update_data.setdefault("last_error", None)
            update_data.setdefault("last_checked_at", None)

        # OAuth tokens are bound to the resource they were issued for - never
        # carry them over to a different host. The same safeguard the personal
        # path has, and here it is also a boundary between administrators: an
        # org connection's GitHub token must not follow a repointed URL to a
        # host another `mcp:manage` holder chose. The mirrored scopes go with
        # the token they described; the organization re-authorizes instead.
        if moved or "auth_token" in update_data:
            update_data["authorization_generation"] = uuid4()
            update_data.setdefault("last_tools", None)
        if moved and db_connection.auth_type == "oauth":
            update_data["oauth_payload"] = None
            update_data["oauth_pending_payload"] = None
            update_data["oauth_state"] = None
            update_data["granted_scopes"] = None

        # The same reason as on the personal path, and it matters more here:
        # every agent bound to this connection reads the Builder's cached tool
        # list, so a repointed URL would offer the old host's tools to all of
        # them at once.
        if moved:
            update_data.setdefault("last_tools", None)

        if not update_data:
            return db_connection
        connection = await mcp_connection_repo.update(
            self.db, db_connection=db_connection, update_data=update_data
        )
        # `create_for_org` records who created a shared credential; an update that
        # repoints or re-keys one is the same authority and left no trail at all
        # (#1521). Under an impersonation `record_audit` stamps the administrator
        # behind it, so a change made while acting as somebody else is attributable
        # to who really made it. The fields that changed, never their values: the
        # token is sealed and must not reach the log, and the rest is on the row.
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="mcp_connection.updated",
            target_type="mcp_connection",
            target_id=str(connection.id),
            details={
                "fields": sorted(edited_fields),
                **(_trust_details(connection) if "trust_read_only_hints" in edited_fields else {}),
                **(
                    {"send_identity": connection.send_identity}
                    if "send_identity" in edited_fields
                    else {}
                ),
            },
        )
        return connection

    async def delete_for_org(self, ctx: AuthContext, *, connection_id: UUID) -> None:
        db_connection = await self._get_org(ctx, connection_id)
        # Any trigger webhook this account registered is deregistered first,
        # while its token still exists, and the trigger falls back to manual -
        # otherwise the trigger FK's SET NULL trips the shape CHECK (a registered
        # hook with no account to remove it by) and the delete fails at flush.
        # Imported locally: the trigger service imports this module at module scope.
        from app.services.agent_trigger import AgentTriggerService

        await AgentTriggerService(self.db).release_connection(ctx, connection_id)
        await mcp_connection_repo.delete(self.db, db_connection=db_connection)
        await resource_grant_repo.delete_for_resource(
            self.db,
            organization_id=ctx.organization_id,
            resource_type=MCP_CONNECTION.key,
            resource_id=connection_id,
        )
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="mcp_connection.deleted",
            target_type="mcp_connection",
            target_id=str(connection_id),
            details={"name": db_connection.name},
        )

    async def test_for_org(
        self, ctx: AuthContext, *, connection_id: UUID
    ) -> tuple[McpConnection, list[McpToolInfo], str | None]:
        """Probe an organization server, persist the result, return its tools."""
        db_connection = await self._get_org(ctx, connection_id)
        refuse_archived_connection(db_connection)
        return await self._probe(db_connection)

    async def archive_impact_for_org(
        self, ctx: AuthContext, *, connection_id: UUID
    ) -> McpConnectionArchiveImpact:
        """What archiving an organization connection reaches: the agents binding it, the
        routines set up through it, the watches reading it and the published workflows
        calling it."""
        connection = await self._get_org(ctx, connection_id)
        agents, hidden = await agents_binding_mcp(self.db, ctx, connection_id=connection.id)
        return McpConnectionArchiveImpact(
            agents=agents,
            hidden_agents=hidden,
            routines=await agent_trigger_repo.count_active_for_connection(
                self.db, connection_id=connection.id, organization_id=ctx.organization_id
            ),
            watches=await watch_repo.count_active_for_connection(
                self.db, connection_id=connection.id
            ),
            workflows=await workflow_repo.count_published_calling_mcp(
                self.db, organization_id=ctx.organization_id, connection_id=connection.id
            ),
        )

    async def archive_for_org(self, ctx: AuthContext, *, connection_id: UUID) -> McpConnection:
        """Put an organization connection away without deleting it.

        Nothing uses it while it is archived: runs leave its tools out and the
        health and token sweeps skip it. An open outage is closed and an
        unfinished consent dropped, so nothing reports on a connection nobody
        uses. Its credential, tools and bindings are kept, and its name stays
        taken.
        """
        connection = await self._get_org(ctx, connection_id, for_update=True)
        return await self._archive(connection, actor_user_id=ctx.subject_id)

    async def unarchive_for_org(
        self, ctx: AuthContext, *, connection_id: UUID
    ) -> tuple[McpConnection, bool]:
        """Restore an organization connection, and check it once.

        Returns the connection and whether that check failed, which means it is
        connected again before an agent can use it.
        """
        connection = await self._get_org(ctx, connection_id, for_update=True)
        return await self._unarchive(connection, actor_user_id=ctx.subject_id)

    async def archive_impact(
        self, *, user_id: UUID, connection_id: UUID
    ) -> McpConnectionArchiveImpact:
        """What archiving one of a member's own connections reaches: their watches on it.

        No agent binds a personal connection by id, so none is listed.
        """
        connection = await self._get_owned(user_id=user_id, connection_id=connection_id)
        return McpConnectionArchiveImpact(
            agents=[],
            hidden_agents=0,
            routines=0,
            watches=await watch_repo.count_active_for_connection(
                self.db, connection_id=connection.id
            ),
            workflows=0,
        )

    async def archive(self, *, user_id: UUID, connection_id: UUID) -> McpConnection:
        """Put one of a member's own connections away; see `archive_for_org`."""
        connection = await self._get_owned(
            user_id=user_id, connection_id=connection_id, for_update=True
        )
        return await self._archive(connection, actor_user_id=user_id)

    async def unarchive(self, *, user_id: UUID, connection_id: UUID) -> tuple[McpConnection, bool]:
        """Restore one of a member's own connections; see `unarchive_for_org`."""
        connection = await self._get_owned(
            user_id=user_id, connection_id=connection_id, for_update=True
        )
        return await self._unarchive(connection, actor_user_id=user_id)

    async def _archive(self, connection: McpConnection, *, actor_user_id: UUID) -> McpConnection:
        if connection.archived_at is not None:
            return connection
        connection = await mcp_connection_repo.update(
            self.db,
            db_connection=connection,
            update_data={
                "archived_at": datetime.now(UTC),
                "unreachable_since": None,
                "oauth_state": None,
                "oauth_pending_payload": None,
            },
        )
        from app.repositories import member_repo
        from app.services.housekeeping import HousekeepingService

        # A member's own connection belongs to no organization, and only its owner
        # archives it; each of the owner's organizations judges it.
        organizations = (
            [connection.organization_id]
            if connection.organization_id is not None
            else await member_repo.list_organization_ids(self.db, user_id=actor_user_id)
        )
        await hold_housekeeping_then_audit(
            self.db, organizations=organizations, audit_organization_id=connection.organization_id
        )
        await record_audit(
            self.db,
            actor_user_id=actor_user_id,
            organization_id=connection.organization_id,
            action="mcp_connection.archived",
            target_type="mcp_connection",
            target_id=str(connection.id),
            details={"name": connection.name},
        )
        housekeeping = HousekeepingService(self.db)
        for organization_id in organizations:
            await housekeeping.reconsider(
                organization_id,
                resource_type="mcp_connection",
                resource_id=connection.id,
                actor_user_id=actor_user_id,
                change=None,
            )
        return connection

    async def _unarchive(
        self, connection: McpConnection, *, actor_user_id: UUID
    ) -> tuple[McpConnection, bool]:
        if connection.archived_at is None:
            return connection, False
        connection = await mcp_connection_repo.update(
            self.db, db_connection=connection, update_data={"archived_at": None}
        )
        await record_audit(
            self.db,
            actor_user_id=actor_user_id,
            organization_id=connection.organization_id,
            action="mcp_connection.unarchived",
            target_type="mcp_connection",
            target_id=str(connection.id),
            details={"name": connection.name},
        )
        # A switched-off connection is restored switched off, and is not reached.
        if not connection.usable:
            return connection, False
        connection, _tools, error = await self._probe(connection)
        return connection, error is not None

    async def webhook_access_token(
        self,
        ctx: AuthContext,
        connection_id: UUID,
        *,
        required_scopes: Sequence[str],
        deregistering: bool = False,
    ) -> str | None:
        """A live token for an org connection that consented to `required_scopes`.

        For the trigger portals: registering a provider webhook needs a scope a
        plain tool connection never requested, so this hands back a token only
        when the account was re-authorized for it. `None` - the connection lacks
        the scope, or its token cannot be refreshed - is the signal to fall back
        to manual setup, never an error. A connection in another tenant is still
        a `NotFoundError`, because a bad id is a client mistake, not a fallback.

        `deregistering` also hands back the token of an archived connection, so a
        hook registered through it can still be removed at the provider before
        the connection is deleted.
        """
        connection = await self._get_org(ctx, connection_id, for_binding=True)
        # Disabled means disabled everywhere: the agent tool path already skips a
        # disabled row, and a caller who kept a trigger's connection_id must not
        # be able to keep enumerating repositories or registering hooks with a
        # credential an administrator switched off.
        if not (connection.usable or (deregistering and connection.is_enabled)):
            return None
        if not set(required_scopes).issubset(connection.granted_scopes or ()):
            return None
        return await _oauth_access_token(connection)

    async def get_org_portal_grant(self, ctx: AuthContext, portal_key: str) -> McpConnection | None:
        """The organization's grant for one polled portal, or `None`.

        What tells a portal card that its mailbox is connected. A polled portal has
        no entry in the MCP server catalog - there is no server, only an account we
        read - so the catalog listing cannot find its connection the way an
        `auto_webhook` portal's is found, by catalog key.
        """
        return await mcp_connection_repo.get_portal_grant(
            self.db, organization_id=ctx.organization_id, portal_key=portal_key
        )

    async def portal_read_token(self, *, organization_id: UUID, portal_key: str) -> str | None:
        """A live access token for the organization's grant on one polled portal.

        For a step that reads the mailbox the poll reads (a mail's attachments), run
        from a worker with no member's request behind it, so the tenant is the
        argument and the lookup is by it. `None` when the organization has no grant,
        an administrator switched it off, or it cannot be renewed - never an error,
        because the caller degrades. The token goes to the caller's one provider
        call and nowhere else.
        """
        grant = await mcp_connection_repo.get_portal_grant(
            self.db, organization_id=organization_id, portal_key=portal_key
        )
        if grant is None or not grant.usable:
            return None
        return await _oauth_access_token(grant)

    async def portal_write_token(self, *, organization_id: UUID, portal_key: str) -> str | None:
        """A live access token for a step that changes mail the poll reads.

        As `portal_read_token`, and `None` for the same reasons, but the grant must
        also hold the portal's `write_scopes`. A grant consented before those were
        asked for keeps polling; only writing waits for the reconnect.

        Raises:
            PortalWriteNotGranted: The grant does not hold the write scopes.
        """
        grant = await mcp_connection_repo.get_portal_grant(
            self.db, organization_id=organization_id, portal_key=portal_key
        )
        if grant is None or not grant.is_enabled:
            return None
        portal = portal_catalog.BY_KEY[portal_key]
        if not portal_catalog.covers_scopes(portal.write_scopes, grant.granted_scopes or ()):
            raise PortalWriteNotGranted(details={"portal_key": portal_key})
        return await _oauth_access_token(grant)

    async def reply_mailbox_token(
        self,
        ctx: AuthContext,
        *,
        portal_key: str,
        connection_id: UUID,
        authorization_generation: UUID | None,
    ) -> tuple[UUID, SecretStr] | None:
        """Read one explicitly selected organization mailbox, without retargeting a wait.

        A resumed expectation pins its consent generation. Replacing the grant,
        revoking consent therefore requires a new review.
        """
        connection = await self.get_org_portal_connection(ctx, connection_id)
        grant = await self.get_org_portal_grant(ctx, portal_key)
        if (
            grant is None
            or grant.id != connection.id
            or not connection.usable
            or (
                authorization_generation is not None
                and connection.authorization_generation != authorization_generation
            )
        ):
            return None
        token = await _oauth_access_token(connection)
        return (connection.authorization_generation, SecretStr(token)) if token else None

    async def set_poll_interval(
        self, ctx: AuthContext, *, connection_id: UUID, minutes: int
    ) -> McpConnection:
        """Set how often the organization's polled mailbox is read.

        One setting for the grant, which every trigger and workflow on that mailbox
        shares: a single read of it serves them all. Only a mailbox portal
        (Gmail, Outlook) has one: the calendar and file portals read on a fixed minute,
        so their grants get the same refusal a missing one does.

        Raises:
            NotFoundError: If the grant is not the caller's organization's, or its
                portal is not a mailbox.
        """
        _require_shared_mcp(ctx)
        grant = await self.get_org_portal_connection(ctx, connection_id)
        if grant.portal_key not in portal_catalog.MAILBOX_PORTAL_KEYS:
            raise NotFoundError(
                message="Connection not found", details={"connection_id": connection_id}
            )
        previous = grant.poll_interval_minutes
        if previous != minutes:
            grant = await mcp_connection_repo.update(
                self.db, db_connection=grant, update_data={"poll_interval_minutes": minutes}
            )
            await record_audit(
                self.db,
                actor_user_id=ctx.subject_id,
                organization_id=ctx.organization_id,
                action="mcp_connection.poll_interval_set",
                target_type="mcp_connection",
                target_id=str(grant.id),
                details={
                    "portal_key": grant.portal_key,
                    "from_minutes": previous,
                    "to_minutes": minutes,
                },
            )
        return grant

    async def get_polled_connection(
        self,
        ctx: AuthContext,
        connection_id: UUID,
        *,
        portal_key: str,
        channels: tuple[str, ...] | None = None,
    ) -> McpConnection:
        from app.services.integrations import (
            PRODUCTS,
            AccountSelection,
            IntegrationService,
            can_read_feed,
        )

        row = await mcp_connection_repo.get_by_id(self.db, connection_id)
        if row is None:
            raise NotFoundError(message="Connected account not found")
        if row.purpose == "portal":
            grant = await self.get_org_portal_connection(ctx, connection_id)
            if grant.portal_key != portal_key:
                raise BadRequestError(
                    message="This connection is for another service",
                    details={
                        "fields": [
                            {
                                "field": "connection_id",
                                "message": "This connection is for another service",
                            }
                        ]
                    },
                )
            return grant
        product_id = {
            "google": "gmail",
            "microsoft": "outlook_mail",
            "google_calendar": "google_calendar",
            "outlook_calendar": "outlook_calendar",
            "google_drive": "google_drive",
            "microsoft_files": "microsoft_files",
            "google_sheets": "google_sheets",
            "slack": "slack",
            "teams": "teams",
            "imap": "imap_mail",
        }.get(portal_key, portal_key if portal_key.startswith("odoo_") else None)
        if row.purpose != "account" or product_id is None:
            raise NotFoundError(message="Connected account not found")
        if row.scope == "user":
            if (
                row.user_id != ctx.subject_id
                or account_source_organization(row) != ctx.organization_id
            ):
                raise NotFoundError(message="Connected account not found")
            if row.catalog_key != PRODUCTS[product_id].provider or not row.is_enabled:
                raise BadRequestError(
                    message="This connection is disabled or belongs to another provider"
                )
        else:
            row = await IntegrationService(self.db).binding_account(
                PRODUCTS[product_id],
                AccountSelection(account="organization", connection_id=row.id),
                ctx,
            )
        if await self.account_needs_reconnect(row, organization_id=ctx.organization_id):
            raise BadRequestError(message="Reconnect this native trigger account")
        if not can_read_feed(row, product_id, channels):
            raise BadRequestError(
                message="Reconnect this account with the selected product's read permissions"
            )
        await IntegrationService(self.db).validate_feed_selection(
            row, channels or (), organization_id=ctx.organization_id
        )
        return row

    async def get_org_portal_connection(
        self, ctx: AuthContext, connection_id: UUID
    ) -> McpConnection:
        """One *portal grant* by id, resolved for the caller's tenant.

        The counterpart of :meth:`get_org_connection` for a polled portal, whose
        grant is not an MCP connection and is deliberately invisible to every
        MCP-facing read. A trigger being created against a connected mailbox proves
        the id is its own organization's through here.

        Raises:
            NotFoundError: If no grant with this id is visible to the caller's
                organization - the same unprobeable refusal every org-scoped
                connection lookup gives.
        """
        grant = await mcp_connection_repo.get_org_scoped_portal_by_id(
            self.db, connection_id=connection_id, organization_id=ctx.organization_id
        )
        if grant is None:
            raise NotFoundError(
                message="Connection not found", details={"connection_id": connection_id}
            )
        return grant

    async def get_org_connection(
        self, ctx: AuthContext, connection_id: UUID, *, for_binding: bool = False
    ) -> McpConnection:
        """Resolve a managed server, or a usable server for a workflow or trigger binding.

        Both paths enforce the deployment policy. An inaccessible or missing
        connection raises NotFoundError.
        """
        connection = await self._get_org(ctx, connection_id, for_binding=for_binding)
        if not await mcp_policy.connection_allowed(self.db, connection, ctx.organization_id):
            raise NotFoundError(message="MCP connection not found", details={})
        return connection

    async def _get_org(
        self,
        ctx: AuthContext,
        connection_id: UUID,
        *,
        for_update: bool = False,
        for_binding: bool = False,
    ) -> McpConnection:
        """One organization connection, or a refusal that reveals nothing.

        Reported as "not found" rather than "forbidden" for the same reason as
        every other resource here: a distinguishable refusal turns an id into a
        probe for what another tenant owns.
        """
        db_connection = await mcp_connection_repo.get_org_scoped_by_id(
            self.db,
            connection_id=connection_id,
            organization_id=ctx.organization_id,
            for_update=for_update,
        )
        # Only binding a shared server uses the organization's audience alone.
        # Management, including a write under lock, always checks the row.
        if db_connection is None or (
            not (for_binding and db_connection.visibility == Visibility.ORG.value)
            and not await self._may_manage_connection(ctx, db_connection)
        ):
            raise NotFoundError(
                message="MCP connection not found",
                details={"connection_id": str(connection_id)},
            )
        return db_connection


def _refuse_an_unnamed_second_account(
    others: Sequence[McpConnection], *, name: str, label: str | None
) -> None:
    """Refuse a second account on one service that says nothing about which one it is.

    Two accounts of one server show as the same service name everywhere a person
    picks or approves one, and each answers under a prefix of its own (#2125); the
    label is what tells "Outlook" from "Outlook - info@". The first account needs
    none, and connecting the same one again under its own name is a
    re-authorization, not a second account.

    Raises:
        BadRequestError: Naming `label`, when another account on the service exists
            and this one has no label.
    """
    if _stored_label(label) is not None:
        return
    if any(other.name != name for other in others):
        raise refused_field(
            "label",
            "You already have an account on this service. Name this one so you can tell them apart.",
        )


def _stored_label(label: str | None) -> str | None:
    """A label as the column holds it: trimmed, and empty means none.

    `""` is how a PATCH says "clear this" - `None` is the sentinel for
    "unchanged" everywhere in an update body, so it cannot also mean "remove".
    Storing the empty string instead would make a connection whose label was
    cleared render as a blank line rather than as its slug.
    """
    trimmed = (label or "").strip()
    return trimmed or None


PersonalServiceGapKind = Literal["nobody_to_speak_as"] | OwnAccountGap


@dataclass(frozen=True)
class UnavailablePersonalService:
    """A personal binding this turn could not honour, and why.

    Each gap is a different sentence to the person talking, which is why the
    reason is a value rather than a log line: nobody at the keyboard, no
    connection of their own to this service, several with none marked default
    (#1342), or one whose credential no longer opens the server.
    """

    catalog_key: str
    gap: PersonalServiceGapKind


@dataclass(frozen=True)
class UnavailablePrefixCollision:
    """Two of the agent's reachable servers reduce to one tool prefix, so only the
    first of them is attached this turn.

    The other would emit the same tool names and pydantic-ai raises on the
    duplicate, aborting the run. Refused at publish; reached at run time only for
    an agent published before that check existed or a connection renamed to a
    colliding name afterwards, where it used to vanish with a log line nobody
    reads (#1442). Decided among the servers whose probe answered, so `kept` is
    a server the turn really has. Not a personal gap - the person talking cannot
    fix it, the agent's author renames one connection - so it briefs the model
    but is kept off the chat's connect card.

    `server` and `kept` are the names the two present their tools under; they
    can be the same name (an organization connection and a personal binding
    both called `notion`), which is why each also carries its *binding* - the
    connection, or each person's own account - so the briefing can tell the model
    which of two same-named servers it holds. One connection bound twice is a
    duplicate, not a collision, and is dropped without a report.
    """

    server: str
    prefix: str
    kept: str
    server_binding: str
    kept_binding: str


@dataclass(frozen=True)
class UnavailablePlatformServer:
    """This platform's own server, bound but not attached: nobody to act as.

    Its tools act as the person the run is for, so a visitor, an unlinked chat
    account or a schedule acting as nobody gets no server - briefed rather than
    left silent, so a model told about the tools does not reach for them.
    """


@dataclass(frozen=True)
class UnavailableUnreachableServer:
    """A bound server that did not answer its probe, so the turn runs without it.

    Skipped rather than attached because a dead server aborts the whole turn once
    pydantic-ai enters its toolset - but skipped silently it is invisible to the
    model, which then answers as though the agent never had the service ("no data
    available") instead of saying the service is down. A slow server is the usual
    case, not a dead one: a bridge whose `tools/list` takes longer than
    :data:`~app.agents.mcp.HANDSHAKE_TIMEOUT_SECS` is left out of one turn and
    attached on the next, and the person asking should hear that a retry may help.

    `held_by` names another binding that answered under the same tool prefix:
    those tools are attached, so the model is told whose they are rather than
    that the prefix has none.
    """

    server: str
    binding: str
    held_by: str | None = None


# A binding a turn could not honour: a personal one with nobody or nothing to
# speak through, the platform's own with nobody to act as, a server dropped
# because its tool prefix collided, or one that did not answer its probe.
UnavailableBinding = (
    UnavailablePersonalService
    | UnavailablePlatformServer
    | UnavailablePrefixCollision
    | UnavailableUnreachableServer
)


@dataclass(frozen=True)
class AccountNote:
    """One of several accounts on one service a turn reaches, and its tool prefix.

    Written only where a service answers through more than one account - two
    of the organization's Outlook connections, or a person's own work and
    private Notion - because there the prefixes alone do not say which mailbox
    `outlook_info_send` writes from, and the model has to be told (#2125).
    """

    service: str
    prefix: str
    account: str
    whose: Literal["organization", "personal"]


@dataclass(frozen=True)
class ResolvedMcpToolsets:
    """What a spec's MCP bindings amount to for one turn.

    The toolsets that could be built, and the bindings that could not. Two lists
    rather than one because the second is not a failure: a personal binding with
    nobody to speak as is the designed outcome on an API key or a schedule, and a
    prefix collision narrows the agent rather than aborting it - the run proceeds,
    told in its instructions what is missing.
    """

    toolsets: list[Any]
    unavailable: list[UnavailableBinding]
    accounts: list[AccountNote] = field(default_factory=list)
    """The accounts of each service reached through more than one, by prefix."""
    sources: dict[UUID, McpSourceIdentity] = field(default_factory=dict)
    """The concrete accounts this turn is bound to, without credentials: those attached,
    and those that missed their probe while no attached server can take their tool names."""
    origins: dict[str, UUID] = field(default_factory=dict)
    """Each tool a connection serves, by the name the model calls, mapped to that
    connection. Filled as the run lists its tools, so read it once
    the run has run - it is what the transcript records each call against."""
    project_context: ProjectMcpContext | None = None
    shares_identity: bool = False


def _held(spec: McpServerSpec, writes_ask: bool, *, in_room: bool) -> McpServerSpec:
    """Apply the audience restrictions after the account has been selected."""
    return replace(
        spec,
        writes_ask=spec.writes_ask or writes_ask,
        ask_every_call=spec.ask_every_call or in_room,
    )


async def build_toolsets_for_agent(
    db: AsyncSession,
    *,
    organization_id: UUID,
    refs: Sequence[McpServerRef],
    sender_user_id: UUID | None = None,
    test_connections: Mapping[UUID, UUID | None] | None = None,
    platform_credential: str | None = None,
    include_project_workspace: bool = False,
    personal_sources: Mapping[UUID, McpSourceIdentity] | None = None,
    organization_sources: Mapping[UUID, McpSourceIdentity] | None = None,
    taken_names: Mapping[str, str] | None = None,
    recheck_sources: bool = False,
    agent_id: UUID | None = None,
    allow_mcp_apps: bool = False,
    identity_subject: McpIdentitySubject | None = None,
    identity_agent_name: str | None = None,
    with_the_person: bool = False,
    read_alone: bool = True,
    quotes_others: bool = False,
    in_room: bool = False,
) -> ResolvedMcpToolsets:
    """Agent toolsets for a published agent: exactly the servers its spec names.

    `allow_mcp_apps` is explicit only for authenticated text web chat. Other
    surfaces keep the ordinary MCP client and text result, even when the account
    opted into pages, so the server sees the same host capabilities as before.

    Deliberately never the servers the person running the turn has enabled:
    what an agent can reach is part of the agent, and one that answers
    differently depending on whose Slack account triggered it cannot be
    reasoned about or reviewed. An organization binding resolves only an
    organization-scoped row, so a member's personal token never ends up behind
    a shared agent by accident.

    A **personal** binding is the one place a member's own connection is
    reached, and it is reached on purpose: the spec says every person speaks to
    this service as themselves. `sender_user_id` is who is talking - the author
    of this message, never the thread's first speaker - and `None` where nobody
    is: a key without personal MCP delegation, the widget, a schedule, a channel sender with no linked
    account. The binding is then reported unavailable rather than quietly
    skipped, so the run can say so and say where the person connects one.

    A **platform** binding is this deployment's own `/mcp`, reached in-process
    with `platform_credential` - minted by the runner for the person the run is
    for, and `None` where there is nobody, which leaves the server out.

    A person holding several accounts on one service is reached through every
    one of them, or those the binding names by label: each under its own tool
    prefix, and listed on `accounts` so the run can be told which is which
    (#2125).

    `test_connections` is the run's environment speaking: an organization
    binding whose connection is a key there runs against the test connection it
    maps to, under the production connection's name - so the model sees the same
    tool names in staging as in production, and an eval's trajectory is
    comparable across the two. A key mapping to `None` is a binding switched off
    in that environment, as is a test connection that is gone, disabled or
    without credentials: the production connection is never the fallback.

    `taken_names` are the names the run's other tools hold, and whose each is -
    its capabilities' and the platform's own, from
    :func:`app.agents.tool_names.taken_tool_names`. A prefix keeps one server's
    tools apart from another's but not from those, so every server is attached
    inside :class:`~app.agents.mcp.LeftOutOnClash`, which leaves it out of a step
    where one of its tool names is taken (#2890).

    `with_the_person` is a run in a conversation with the person it is for, where
    the platform binding's `never` on a waivable tool stands (`platform_spec`).
    `read_alone` is a run whose answer only its person reads; elsewhere the
    platform server leaves out the tools reading their own day and accounts.
    `quotes_others` is a run whose input quotes other people: every call to any
    bound server that does not declare it only reads asks the person afresh,
    whatever the binding says - the platform's own and every external one alike.
    In a room, each read also requires approval because the answer is shared.

    `recheck_sources` guards delegated external runs against connected-account
    revocation or narrowing before each tool call, using a fresh session.

    `agent_id` is the agent whose spec `refs` are. Each server carries it and the
    binding it came from, so an MCP Apps page shown with one of its calls is held
    to that binding as the agent has it now (#3450).

    Runs in the caller's session rather than opening its own: an OAuth refresh
    spent here has to be persisted by the same transaction that recorded the run.
    """
    overrides = test_connections or {}
    specs: list[McpServerSpec] = []
    bindings: dict[int, str] = {}
    # Which service and account each spec reaches, for the accounts briefing.
    reaches: dict[int, AccountNote] = {}
    # Whether each organization server had an outage open when this run read it.
    outage_open: dict[UUID, bool] = {}
    unavailable: list[UnavailableBinding] = []
    org_ids = [ref.connection_id for ref in refs if isinstance(ref, OrgMcpServerRef)]
    found = await mcp_connection_repo.get_org_scoped_by_ids(
        db,
        connection_ids=[
            *org_ids,
            *(test_id for ref_id in org_ids if (test_id := overrides.get(ref_id)) is not None),
        ],
        organization_id=organization_id,
    )
    for ref in refs:
        if isinstance(ref, PlatformMcpServerRef):
            # This platform's own server, as whoever the run is for. Nobody to
            # act as - a visitor, a schedule - is no credential and no server.
            if platform_credential is not None:
                # Never below `writes` as a default: the credential is the asker's
                # own authority, an Admin's included, and an agent anybody published
                # must not invite, revoke or reconfigure with it without asking them
                # first. A change runs unasked only where the spec names that one
                # tool `never`, an explicit decision published with the agent.
                spec = platform_spec(
                    platform_credential,
                    allowed_tools=ref.allowed_tools,
                    approval="all" if ref.approval == "all" else "writes",
                    tool_approval=ref.tool_approval,
                    with_the_person=with_the_person,
                    read_alone=read_alone,
                    quotes_others=quotes_others,
                    in_room=in_room,
                )
                specs.append(spec)
                bindings[id(spec)] = "this platform's own server"
            else:
                unavailable.append(UnavailablePlatformServer())
            continue
        if isinstance(ref, PersonalMcpServerRef):
            own, gap = await _personal_specs(
                db,
                ref,
                sender_user_id=sender_user_id,
                approved_sources=personal_sources,
                organization_id=organization_id,
            )
            for account in own:
                own_spec = _held(
                    _bound(account.spec, agent_id, ref, allow_mcp_apps=allow_mcp_apps),
                    quotes_others,
                    in_room=in_room,
                )
                specs.append(own_spec)
                bindings[id(own_spec)] = f"each person's own {ref.catalog_key}"
                reaches[id(own_spec)] = AccountNote(
                    service=ref.catalog_key,
                    prefix=tool_prefix(own_spec.name),
                    account=account.label,
                    whose="personal",
                )
            if gap is not None:
                unavailable.append(UnavailablePersonalService(ref.catalog_key, gap))
            continue
        if ref.connection_id in overrides:
            production = found.get(ref.connection_id)
            if (
                recheck_sources
                and overrides[ref.connection_id] is not None
                and (production is None or not production.usable)
            ):
                raise AuthorizationError(
                    message="The production MCP account is no longer available"
                )
            spec = await _test_spec(
                db,
                ref,
                production=found.get(ref.connection_id),
                test_id=overrides[ref.connection_id],
                found=found,
            )
            if spec is not None:
                spec = _held(
                    _bound(spec, agent_id, ref, allow_mcp_apps=allow_mcp_apps),
                    quotes_others,
                    in_room=in_room,
                )
                test = found.get(spec.source_connection_id) if spec.source_connection_id else None
                if test is not None and agent_id is not None and identity_agent_name is not None:
                    spec = replace(
                        spec,
                        identity=McpIdentityDispatch.bind(
                            test,
                            identity_subject,
                            agent_id=agent_id,
                            agent_name=identity_agent_name,
                        ),
                    )
                specs.append(spec)
                bindings[id(spec)] = f"the connection {spec.name!r}"
            continue
        connection = found.get(ref.connection_id)
        if connection is None or not connection.usable:
            # Deleted, disabled or moved out of the organization since publish.
            # A binding that was already broken is refused at publish, where
            # somebody can still fix it; one that broke afterwards narrows the
            # agent instead of taking the conversation down with it.
            logger.warning(
                "Agent references MCP connection %s, which this organization (%s) no longer offers",
                ref.connection_id,
                organization_id,
            )
            continue
        if not _source_allows(connection, organization_sources):
            raise AuthorizationError(
                message="This routine's admitted MCP account changed. Start a new run after reviewing its access."
            )
        await mcp_policy.require_connection(db, connection, organization_id)
        headers = await resolve_auth_headers(connection)
        if headers is None:
            # OAuth not authorized / expired, or an undecryptable bearer token.
            # Warning rather than info: this server was bound on purpose, so
            # losing it is an operator's problem, not the routine attrition of
            # an ambient connection somebody enabled once in Settings.
            logger.warning(
                "Skipping MCP connection %r for this run: no usable credentials",
                connection.name,
            )
            continue
        payload = (
            _decode_payload(connection, connection.oauth_payload)
            if connection.auth_type == "oauth"
            else None
        )
        spec = McpServerSpec(
            recheck_source=payload is not None and payload.organization_oauth_client,
            name=(organization_sources[connection.id].tool_prefix or connection.name)
            if organization_sources is not None
            else connection.name,
            url=connection.url,
            headers=headers,
            allowed_tools=_narrowed_tools(connection.allowed_tools, ref.allowed_tools),
            trust_read_only_hints=connection.trust_read_only_hints,
            approval=ref.approval,
            tool_approval=ref.tool_approval,
            tool_ui_visibility=ref.tool_ui_visibility,
            include_instructions=connection.include_instructions,
            mcp_apps=allow_mcp_apps and connection.mcp_apps,
            identity=McpIdentityDispatch.bind(
                connection,
                identity_subject,
                agent_id=agent_id,
                agent_name=identity_agent_name,
            )
            if agent_id is not None and identity_agent_name is not None
            else None,
            # Its label, where it has one: an organization holding two accounts on a
            # service names the second (#2125), and an approval should say which.
            account=connection.label,
            connection_id=connection.id,
            source_connection_id=connection.id,
            authorization_generation=connection.authorization_generation,
            agent_id=agent_id,
            binding_key=binding_key(ref),
            writes_ask=quotes_others,
            ask_every_call=in_room,
        )
        specs.append(spec)
        bindings[id(spec)] = f"the connection {connection.name!r}"
        reaches[id(spec)] = AccountNote(
            service=connection.catalog_key or connection.name,
            prefix=tool_prefix(connection.name),
            account=connection.label or connection.name,
            whose="organization",
        )
        outage_open[connection.id] = connection.unreachable_since is not None
    # The same prefix arithmetic publish refuses a collision with, applied to the
    # servers that answered their probe: a duplicate reaching pydantic-ai aborts
    # the turn, so the loser is dropped - but reported on `unavailable`, not left
    # to a log line, so the model can say the server is not available (#1442).
    # Decided after the probe, not before it, so an unreachable first holder does
    # not both lose the turn and be reported as the one attached; among those
    # reachable, the first in binding order keeps the prefix. One connection
    # bound twice is the same binding on both sides: dropped, nothing to report.
    probed = await probe_toolsets(specs)
    reachable = [(spec, toolset) for spec, toolset in probed if toolset is not None]
    # Only what looks like news is handed on: the row read above says whether an
    # outage is open, and a server found as it was recorded needs no write.
    changed: list[tuple[UUID, bool]] = []
    for spec, toolset in probed:
        connection_id = spec.connection_id
        if connection_id is None or connection_id not in outage_open:
            continue
        answered = toolset is not None
        if answered == outage_open[connection_id]:
            changed.append((connection_id, answered))
    if changed:
        spawn_after_commit(db, _record_run_reachability(changed), name="mcp-reachability")
    dropped: set[int] = set()
    for prefix, held in prefix_collisions((spec.name, spec) for spec, _ in reachable).items():
        kept = held[0]
        for loser in held[1:]:
            dropped.add(id(loser))
            if bindings[id(loser)] == bindings[id(kept)]:
                continue
            unavailable.append(
                UnavailablePrefixCollision(
                    server=loser.name,
                    prefix=prefix,
                    kept=kept.name,
                    server_binding=bindings[id(loser)],
                    kept_binding=bindings[id(kept)],
                )
            )
    origins: dict[str, UUID] = {}
    attached = [(spec, toolset) for spec, toolset in reachable if id(spec) not in dropped]
    # A server whose probe failed is briefed, not left to the warning in the log.
    # Where another binding answered under its prefix, those tools are present,
    # so the briefing says whose they are: read as this binding's, the other
    # account's results would pass for the one that is down. The same binding
    # bound twice and answering once is not missing at all.
    held = {tool_prefix(spec.name): bindings[id(spec)] for spec, _ in attached}
    for spec, toolset in probed:
        if toolset is not None:
            continue
        holder = held.get(tool_prefix(spec.name))
        if holder == bindings[id(spec)]:
            continue
        unavailable.append(
            UnavailableUnreachableServer(
                server=spec.name, binding=bindings[id(spec)], held_by=holder
            )
        )
    # Counted over every account bound, not those that answered: the rule for
    # choosing one is in the system prompt, which an outage must not change.
    holders: dict[str, McpServerSpec] = {}
    for spec, _ in [*attached, *probed]:
        holders.setdefault(tool_prefix(spec.name), spec)
    toolsets: list[Any] = []
    project_context = None
    for spec, toolset in attached:
        if include_project_workspace and spec.in_process:
            from app.services.platform_mcp._projects import ProjectMcpContext, project_mcp_toolset

            context = ProjectMcpContext()
            projects = project_mcp_toolset(context, spec)
            if projects is not None:
                project_context = context
                toolset = CombinedToolset([toolset, projects])
        guarded = _usable_checked(
            _guarded(toolset, spec, binding=bindings[id(spec)], taken=taken_names), spec
        )
        if spec.connection_id is not None:
            guarded = ToolOrigins(guarded, connection_id=spec.connection_id, seen=origins)
        # Outermost, so a source refused on recheck lists no tools and records no use.
        if (
            recheck_sources or spec.recheck_source or settings.MCP_SERVER_POLICY_FILE is not None
        ) and spec.source_connection_id is not None:
            guarded = AuthorityChecked(
                wrapped=guarded,
                check=_delegated_source_check(
                    spec, organization_id=organization_id, user_id=sender_user_id
                ),
            )
        toolsets.append(guarded)
    return ResolvedMcpToolsets(
        toolsets=toolsets,
        unavailable=unavailable,
        accounts=_several_accounts(
            [
                reaches[id(spec)]
                for spec, _ in probed
                if id(spec) in reaches and holders[tool_prefix(spec.name)] is spec
            ]
        ),
        origins=origins,
        project_context=project_context,
        shares_identity=any(spec.identity is not None for spec, _ in attached),
        # A server that misses one probe stays in: a parked run's replay is bound to
        # this set, and a timeout must not refuse the run a person just approved.
        # Not where an attached server could present a tool under its name - the
        # approval is matched by call id alone, and would run on the other account.
        sources={
            spec.source_connection_id: McpSourceIdentity(
                endpoint_hash=hashlib.sha256(spec.url.encode()).hexdigest(),
                authorization_generation=spec.authorization_generation,
                tool_prefix=tool_prefix(spec.name),
            )
            for spec in [
                *(spec for spec, _ in attached),
                *(
                    spec
                    for spec, toolset in probed
                    if toolset is None
                    and not any(_prefixes_overlap(tool_prefix(spec.name), taken) for taken in held)
                ),
            ]
            if spec.source_connection_id is not None and spec.authorization_generation is not None
        },
    )


def _prefixes_overlap(first: str, second: str) -> bool:
    """Whether servers under these prefixes could present a tool of the same name.

    `github` serving `work_read` and `github_work` serving `read` both present
    `github_work_read`.
    """
    return f"{first}_".startswith(f"{second}_") or f"{second}_".startswith(f"{first}_")


def _delegated_source_check(
    spec: McpServerSpec, *, organization_id: UUID, user_id: UUID | None
) -> Callable[[], Awaitable[None]]:
    """Keep a cached toolset from outliving its connected account's authority."""

    async def check() -> None:
        assert spec.source_connection_id is not None
        async with get_db_context() as db:
            connection = await mcp_connection_repo.get_by_id(db, spec.source_connection_id)
            if (
                connection is None
                or not connection.usable
                or connection.purpose != "mcp"
                or connection.url != spec.url
                or connection.authorization_generation != spec.authorization_generation
                or (spec.include_instructions and not connection.include_instructions)
                or (spec.mcp_apps and not connection.mcp_apps)
                or (spec.trust_read_only_hints and not connection.trust_read_only_hints)
                or (
                    connection.scope == "user"
                    and (user_id is None or connection.user_id != user_id)
                )
                or (connection.scope == "org" and connection.organization_id != organization_id)
                or (
                    connection.allowed_tools is not None
                    and (
                        spec.allowed_tools is None
                        or not set(spec.allowed_tools).issubset(connection.allowed_tools)
                    )
                )
            ):
                raise AuthorizationError(
                    message="An MCP account changed or was disconnected. Reconnect it and start a new run."
                )
            await mcp_policy.require_connection(db, connection, organization_id)
            payload = (
                _decode_payload(connection, connection.oauth_payload)
                if connection.auth_type == "oauth"
                else None
            )
            if (
                payload is not None
                and payload.organization_oauth_client
                and not await McpConnectionService(db)._account_source_current(
                    connection, payload, organization_id
                )
            ):
                raise AuthorizationError(
                    message="The organization's MCP OAuth client changed. Reconnect this account.",
                    details={},
                )
            if spec.ceiling_source is not None:
                ceiling_id, identity = spec.ceiling_source
                ceiling = await mcp_connection_repo.get_by_id(db, ceiling_id)
                if (
                    ceiling is None
                    or not ceiling.usable
                    or ceiling.purpose != "mcp"
                    or ceiling.scope != "org"
                    or ceiling.organization_id != organization_id
                    or hashlib.sha256(ceiling.url.encode()).hexdigest() != identity.endpoint_hash
                    or ceiling.authorization_generation != identity.authorization_generation
                    or (
                        ceiling.allowed_tools is not None
                        and (
                            spec.allowed_tools is None
                            or not set(spec.allowed_tools).issubset(ceiling.allowed_tools)
                        )
                    )
                ):
                    raise AuthorizationError(
                        message="The production MCP account changed. Start a new run."
                    )
                await mcp_policy.require_connection(db, ceiling, organization_id)

    return check


def _usable_checked(toolset: Any, spec: McpServerSpec) -> Any:
    """`toolset`, refusing each call once the connection it reaches is off or archived.

    The platform's own server has no connection row and is returned as it is.
    """
    connection_id = spec.source_connection_id
    if connection_id is None:
        return toolset

    async def usable() -> bool:
        async with get_db_context() as db:
            return await mcp_connection_repo.is_usable(db, connection_id)

    return UsableChecked(wrapped=toolset, server=spec.name, usable=usable)


def _guarded(
    toolset: Any, spec: McpServerSpec, *, binding: str, taken: Mapping[str, str] | None
) -> Any:
    """`toolset`, left out of a step where one of its tool names is already taken (#2890)."""
    if not taken:
        return toolset
    return LeftOutOnClash(toolset, server=spec.name, binding=binding, taken=taken)


def _trust_details(connection: McpConnection) -> dict[str, Any]:
    """What believing this server's `readOnlyHint` covers: how many of its tools claim it.

    Counted from the last probe, so the count is null until anything reached it.
    """
    tools = connection.last_tools
    return {
        "trust_read_only_hints": connection.trust_read_only_hints,
        "read_only_hint_tools": None
        if tools is None
        else sum(1 for tool in tools if tool.get("read_only") is True),
    }


async def _test_spec(
    db: AsyncSession,
    ref: OrgMcpServerRef,
    *,
    production: McpConnection | None,
    test_id: UUID | None,
    found: Mapping[UUID, McpConnection],
) -> McpServerSpec | None:
    """The environment's test connection in place of the one the spec binds, or none.

    Both allowlists narrow it - the production connection's, so the test side
    offers no tool production does not, and the test connection's own - and so
    does the binding's.
    """
    test = found.get(test_id) if test_id is not None else None
    if test is None or not test.usable:
        logger.warning(
            "MCP connection %s is switched off in this environment: its test connection "
            "is gone or disabled",
            ref.connection_id,
        )
        return None
    if production is not None:
        await mcp_policy.require_connection(db, production)
    await mcp_policy.require_connection(db, test)
    headers = await resolve_auth_headers(test)
    if headers is None:
        logger.warning(
            "Skipping test MCP connection %r for this run: no usable credentials", test.name
        )
        return None
    ceiling = _narrowed_tools(
        production.allowed_tools if production is not None else None, ref.allowed_tools
    )
    payload = _decode_payload(test, test.oauth_payload) if test.auth_type == "oauth" else None
    return McpServerSpec(
        recheck_source=payload is not None and payload.organization_oauth_client,
        name=production.name if production is not None else test.name,
        url=test.url,
        headers=headers,
        allowed_tools=_narrowed_tools(test.allowed_tools, ceiling),
        test=True,
        trust_read_only_hints=test.trust_read_only_hints,
        approval=ref.approval,
        tool_approval=ref.tool_approval,
        tool_ui_visibility=ref.tool_ui_visibility,
        include_instructions=test.include_instructions,
        mcp_apps=test.mcp_apps,
        account=test.label,
        connection_id=test.id,
        source_connection_id=test.id,
        authorization_generation=test.authorization_generation,
        ceiling_source=(
            production.id,
            McpSourceIdentity(
                endpoint_hash=hashlib.sha256(production.url.encode()).hexdigest(),
                authorization_generation=production.authorization_generation,
            ),
        )
        if production is not None
        else None,
    )


def _several_accounts(notes: list[AccountNote]) -> list[AccountNote]:
    """The notes of every service this turn holds more than one account on."""
    per_service = Counter(note.service for note in notes)
    return [note for note in notes if per_service[note.service] > 1]


@dataclass(frozen=True)
class _OwnAccount:
    """One of a person's own accounts on a service, as a server, and what they call it."""

    spec: McpServerSpec
    label: str
    connection_id: UUID


async def _personal_specs(
    db: AsyncSession,
    ref: PersonalMcpServerRef,
    *,
    sender_user_id: UUID | None,
    organization_id: UUID | None = None,
    approved_sources: Mapping[UUID, McpSourceIdentity] | None = None,
) -> tuple[list[_OwnAccount], PersonalServiceGapKind | None]:
    """The sender's own accounts on this service as servers, or why there are none."""
    if sender_user_id is None:
        return [], "nobody_to_speak_as"
    own = await _own_specs(
        db,
        ref,
        user_id=sender_user_id,
        approved_sources=approved_sources,
        organization_id=organization_id,
    )
    return (own, None) if isinstance(own, list) else ([], own)


async def _own_specs(
    db: AsyncSession,
    ref: PersonalMcpServerRef,
    *,
    user_id: UUID,
    organization_id: UUID | None = None,
    approved_sources: Mapping[UUID, McpSourceIdentity] | None = None,
) -> list[_OwnAccount] | OwnAccountGap:
    """One person's own accounts on this service as servers, or why there are none.

    Every account they hold - the one marked default first, else the first
    connected. That one's tool prefix is the catalog key, so an agent presents
    `notion_search` to everyone whatever each person called their own Notion; every other account adds its label to the
    key (#2125). The allowlist is the binding's ceiling intersected with the
    person's own - the same fold an organization binding makes, with the
    administrator's side coming from the spec because there is no connection
    row of the organization's to read it from.

    An account whose credential no longer works is left out and the rest
    answer; only when none does is the gap `unauthorized`.
    """
    if not await mcp_policy.allowed(db, organization_id, key=ref.catalog_key):
        raise AuthorizationError(message=mcp_policy.DENIED, details={})
    owner = template_owner(ref.catalog_key)
    if owner and owner != organization_id:
        return "not_connected"
    owned = await mcp_connection_repo.list_user_scoped_by_catalog_key(
        db, user_id=user_id, catalog_key=ref.catalog_key
    )
    if approved_sources is not None:
        # Before resolving a credential or probing a server: a new account or
        # changed endpoint must not widen an existing watch's source consent.
        owned = [account for account in owned if _source_allows(account, approved_sources)]
    if not owned:
        return "not_connected"
    primary = next((account for account in owned if account.is_default), owned[0])
    accounts: list[_OwnAccount] = []
    taken: set[str] = set()
    for account in [primary, *(other for other in owned if other is not primary)]:
        await mcp_policy.require_connection(db, account, organization_id)
        payload = (
            _decode_payload(account, account.oauth_payload)
            if account.auth_type == "oauth"
            else None
        )
        if (
            payload is not None
            and payload.organization_oauth_client
            and (
                organization_id is None
                or not await McpConnectionService(db)._account_source_current(
                    account, payload, organization_id
                )
            )
        ):
            continue
        headers = await resolve_auth_headers(account)
        if headers is None:
            logger.info(
                "Skipping one of the sender's own %r connections for this run: "
                "no usable credentials",
                ref.catalog_key,
            )
            continue
        prefix = binding_name(ref.catalog_key)
        name = prefix if account is primary else _extra_prefix(prefix, account)
        reviewed_prefix = (
            None if approved_sources is None else approved_sources[account.id].tool_prefix
        )
        if reviewed_prefix is not None:
            name = reviewed_prefix
        if name in taken:
            # Two labels that read the same as a tool name (`Sales US`, `Sales-US`)
            # would share one prefix, and the resolver keeps only the first.
            name = f"{name[:55]}-{account.id.hex[:8]}"
        taken.add(name)
        spec = McpServerSpec(
            recheck_source=payload is not None and payload.organization_oauth_client,
            name=name,
            url=account.url,
            headers=headers,
            allowed_tools=_narrowed_tools(ref.allowed_tools, account.allowed_tools),
            approval=ref.approval,
            tool_approval=ref.tool_approval,
            include_instructions=account.include_instructions,
            mcp_apps=account.mcp_apps,
            # Named on an approval wherever it is a question: one of several accounts
            # on the service, or one its person labelled.
            account=_account_name(account) if len(owned) > 1 else account.label,
            connection_id=account.id,
            source_connection_id=account.id,
            authorization_generation=account.authorization_generation,
        )
        accounts.append(
            _OwnAccount(spec=spec, label=_account_name(account), connection_id=account.id)
        )
    return accounts or "unauthorized"


async def watched_connection_spec(connection: McpConnection) -> McpServerSpec | None:
    """One of a person's own connections as a server a watch reads (#2301), or `None`.

    `None` where its credential no longer works. Everything it offers is
    listed; the watch keeps only the tools the server marks read-only, so the
    approval policy here never comes into play.
    """
    if settings.MCP_SERVER_POLICY_FILE is not None:
        async with get_db_context() as db:
            await mcp_policy.require_connection(db, connection)
    headers = await resolve_auth_headers(connection)
    if headers is None:
        return None
    return McpServerSpec(
        name=connection.catalog_key or connection.name,
        url=connection.url,
        headers=headers,
        allowed_tools=connection.allowed_tools,
        include_instructions=connection.include_instructions,
        account=_account_name(connection),
    )


def reviewed_personal_sources(
    catalog_key: str, accounts: Sequence[McpConnection]
) -> dict[UUID, McpSourceIdentity]:
    """Metadata-only aliases for an explicit routine review, without opening credentials.

    The routine resolver subsequently keeps these reviewed names even when a
    different account becomes the default or an earlier account goes offline.
    """
    if not accounts:
        return {}
    primary = next((account for account in accounts if account.is_default), accounts[0])
    taken: set[str] = set()
    sources: dict[UUID, McpSourceIdentity] = {}
    for account in [primary, *(other for other in accounts if other is not primary)]:
        name = tool_prefix(
            catalog_key if account is primary else _extra_prefix(catalog_key, account)
        )
        if name in taken:
            name = f"{name[:55]}_{account.id.hex[:8]}"
        taken.add(name)
        sources[account.id] = McpSourceIdentity(
            endpoint_hash=hashlib.sha256(account.url.encode()).hexdigest(),
            authorization_generation=account.authorization_generation,
            tool_prefix=name,
        )
    return sources


def _account_name(account: McpConnection) -> str:
    """What a person calls one of their accounts: its label, else its name."""
    return account.label or account.name


def _extra_prefix(catalog_key: str, account: McpConnection) -> str:
    """The server name a person's second, third... account on a service answers under.

    The key and the account's own label, so `outlook` and `outlook-info` sit
    side by side and the tool names say which mailbox each one is. The key is
    not repeated where the label already starts with it (`notion-2`, not
    `notion-notion-2`), and an account whose label holds nothing a tool name
    can carry falls back to its id.
    """
    slug = re.sub(r"[^a-z0-9]+", "-", _account_name(account).casefold()).strip("-")
    slug = "" if slug == catalog_key else slug.removeprefix(f"{catalog_key}-")
    return f"{catalog_key}-{slug or account.id.hex[:8]}"[:64]


async def connect_personal_toolset(
    ref: PersonalMcpServerRef,
    *,
    user_id: UUID,
    origins: dict[str, UUID],
    organization_id: UUID | None = None,
    taken_names: Mapping[str, str] | None = None,
) -> ServiceOutcome:
    """A person's own connection to this service, read again once they say they made it.

    What `connect_account` attaches mid-run (`app.agents.connect_on_use`). In a
    session of its own rather than the run's: the call arrives in the middle of
    a run whose session is busy with it, and the connection it looks for was
    committed by another request after this run's transaction began. An OAuth
    refresh spent on the way is committed with that session. `taken_names` keeps
    it off the run's other tools' names, as `build_toolsets_for_agent` keeps the
    servers it attached (#2890). `origins` is the run's own
    `ResolvedMcpToolsets.origins`, so the calls are recorded against the account.
    """
    if settings.MCP_SERVER_POLICY_FILE is not None and organization_id is None:
        raise AuthorizationError(message=mcp_policy.DENIED, details={})
    async with get_db_context() as db:
        own = await _own_specs(db, ref, user_id=user_id, organization_id=organization_id)
    if not isinstance(own, list):
        return own
    # One account answers the turn that waited - their default, else their
    # first; any others of theirs join from their next message on.
    ((spec, toolset),) = await probe_toolsets([own[0].spec])
    if toolset is None:
        return "unreachable"
    if settings.MCP_SERVER_POLICY_FILE is not None and organization_id is not None:
        toolset = AuthorityChecked(
            wrapped=toolset,
            check=_delegated_source_check(spec, organization_id=organization_id, user_id=user_id),
        )
    checked = _usable_checked(
        _guarded(toolset, spec, binding=f"each person's own {ref.catalog_key}", taken=taken_names),
        spec,
    )
    return ToolOrigins(checked, connection_id=own[0].connection_id, seen=origins)


def presented_tool_names(
    connection: McpConnection, binding: list[str] | None
) -> list[tuple[str, str]]:
    """Each tool a connection's last check listed, beside the name the model calls it (#2890).

    The prefix and the server's own name joined, and fitted, as the run's toolset
    presents them, for the tools both allowlists let through: what publish
    compares with the agent's other tools. Empty where nothing has reached the
    server yet - its names are unknown, and the run decides on what it lists.
    """
    if connection.last_tools is None:
        return []
    allowed = _narrowed_tools(connection.allowed_tools, binding)
    prefix = tool_prefix(connection.name)
    return [
        (tool["name"], fitted_tool_name(f"{prefix}_{tool['name']}"))
        for tool in connection.last_tools
        if allowed is None or tool["name"] in allowed
    ]


def _bound(
    spec: McpServerSpec, agent_id: UUID | None, ref: McpServerRef, *, allow_mcp_apps: bool = False
) -> McpServerSpec:
    """`spec`, naming the agent and the binding of its spec it was attached by."""
    return replace(
        spec,
        agent_id=agent_id,
        binding_key=binding_key(ref),
        mcp_apps=allow_mcp_apps and spec.mcp_apps,
    )


def _narrowed_tools(connection: list[str] | None, binding: list[str] | None) -> list[str] | None:
    """The tools this binding may call: both allowlists, intersected.

    Null on either side means "no narrowing from here" - the connection's null is
    every tool the server offers, and the binding's is every tool the connection
    allows. So the answer is null only when neither narrows.

    Intersected rather than overridden, and that is the whole rule: the
    connection's list is an administrator's ceiling for everybody bound to it,
    and an agent published before a tool was excluded must not keep reaching it.
    A binding naming a tool the connection has since excluded loses that tool
    rather than the agent losing the server (#1341).
    """
    if connection is None:
        return binding
    if binding is None:
        return connection
    within = set(binding)
    return [tool for tool in connection if tool in within]


def _source_allows(
    connection: McpConnection, sources: Mapping[UUID, McpSourceIdentity] | None
) -> bool:
    if sources is None:
        return True
    identity = sources.get(connection.id)
    return (
        identity is not None
        and identity.endpoint_hash == hashlib.sha256(connection.url.encode()).hexdigest()
        and identity.authorization_generation == connection.authorization_generation
    )
