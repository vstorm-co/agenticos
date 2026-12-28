"""User-scoped MCP server connections (Settings → Integrations).

Routes are nested under `/me/mcp-connections` because they always operate
on the current user - there's no cross-user view of these. The stored bearer
token never appears in any response (only `has_auth_token`).
"""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.agents.mcp_oauth import OAuthError
from app.api.deps import (
    Auth,
    CurrentUser,
    McpConnectionSvc,
    McpPolicyOrg,
    OptionalCurrentUser,
    key_needs,
    require_in_person,
)
from app.api.public_api import ASSISTANT, PUBLIC
from app.core.exceptions import NotFoundError
from app.core.permissions import Perm
from app.schemas.mcp_connection import (
    McpConnectionArchiveImpact,
    McpConnectionCreate,
    McpConnectionList,
    McpConnectionRead,
    McpConnectionRestored,
    McpConnectionTestResult,
    McpConnectionUpdate,
    McpOAuthCallback,
    McpOAuthCallbackResult,
    McpOAuthStart,
    McpOAuthStartResult,
    McpSignInProbe,
    McpSignInProbeResult,
    McpToolRead,
)

router = APIRouter()


@router.get(
    "",
    response_model=McpConnectionList,
    dependencies=[PUBLIC, Depends(key_needs(Perm.AGENTS_RUN))],
)
async def list_mcp_connections(
    service: McpConnectionSvc,
    user: CurrentUser,
    include_archived: bool = Query(False, description="Also list archived connections"),
) -> Any:
    """List the current user's MCP server connections.

    Public, the one route here that is: an agent suggesting what to connect
    reads what its person already has through the platform's MCP server (#2301).
    The tokens are never in it, and a key reads it only when issued for
    `agents:run`.
    """
    items, total = await service.list_for_user(user_id=user.id, include_archived=include_archived)
    return McpConnectionList(
        items=[McpConnectionRead.from_model(c) for c in items],
        total=total,
    )


@router.post("", response_model=McpConnectionRead, status_code=status.HTTP_201_CREATED)
async def create_mcp_connection(
    data: McpConnectionCreate,
    service: McpConnectionSvc,
    user: CurrentUser,
    organization_id: McpPolicyOrg,
) -> Any:
    """Add an MCP server connection. The URL is SSRF-validated."""
    db_connection = await service.create(
        user_id=user.id, organization_id=organization_id, data=data
    )
    return McpConnectionRead.from_model(db_connection)


@router.patch("/{connection_id}", response_model=McpConnectionRead)
async def update_mcp_connection(
    connection_id: UUID,
    data: McpConnectionUpdate,
    service: McpConnectionSvc,
    user: CurrentUser,
    organization_id: McpPolicyOrg,
) -> Any:
    """Patch a connection. `auth_token: ""` clears the stored token."""
    db_connection = await service.update(
        user_id=user.id, organization_id=organization_id, connection_id=connection_id, data=data
    )
    return McpConnectionRead.from_model(db_connection)


@router.delete("/{connection_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def delete_mcp_connection(
    connection_id: UUID,
    service: McpConnectionSvc,
    user: CurrentUser,
) -> Any:
    """Remove a connection."""
    await service.delete(user_id=user.id, connection_id=connection_id)
    return None


@router.post("/probe", response_model=McpSignInProbeResult)
async def probe_mcp_sign_in(data: McpSignInProbe, service: McpConnectionSvc, ctx: Auth) -> Any:
    """Whether a server added by its address supports OAuth sign-in (#2073).

    Runs the discovery a sign-in would, registering nothing. A server that answers
    with no OAuth metadata is `sign_in: false` - a token or no credential, then.
    """
    return await service.probe_sign_in(data.url, ctx)


@router.post("/oauth/start", response_model=McpOAuthStartResult)
async def start_mcp_oauth(
    data: McpOAuthStart,
    service: McpConnectionSvc,
    ctx: Auth,
) -> Any:
    """Begin the OAuth flow; returns the provider consent URL to redirect to."""
    try:
        authorization_url = await service.oauth_start(
            user_id=ctx.subject_id,
            ctx=ctx,
            name=data.name,
            url=data.url,
            catalog_key=data.catalog_key,
            label=data.label,
            client_id=data.client_id,
            client_secret=data.client_secret,
        )
    except OAuthError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return McpOAuthStartResult(authorization_url=authorization_url)


@router.post("/oauth/callback", response_model=McpOAuthCallbackResult)
async def complete_mcp_oauth(
    data: McpOAuthCallback,
    service: McpConnectionSvc,
    user: OptionalCurrentUser,
) -> Any:
    """Finish the OAuth flow. Authenticated by the `state` token (no session),
    except connected accounts, which also require the initiating session and nonce."""
    try:
        connection = await service.oauth_callback(
            state=data.state,
            code=data.code,
            browser_nonce=data.browser_nonce,
            acting_user_id=user.id if user is not None else None,
        )
    except (OAuthError, NotFoundError) as exc:
        return McpOAuthCallbackResult(ok=False, error=str(exc))
    if connection.purpose == "account":
        # A connected account is named by its address and bound by a terminal's
        # mount, never added to an agent as a server - so no id to offer that with.
        return McpOAuthCallbackResult(ok=True, connection_name=connection.label or connection.name)
    return McpOAuthCallbackResult(
        ok=True,
        connection_name=connection.name,
        connection_id=connection.id,
        scope="org" if connection.scope == "org" else "user",
    )


@router.post(
    "/{connection_id}/test",
    response_model=McpConnectionTestResult,
    dependencies=[PUBLIC, Depends(key_needs(Perm.AGENTS_RUN))],
)
async def test_mcp_connection(
    connection_id: UUID,
    service: McpConnectionSvc,
    user: CurrentUser,
    organization_id: McpPolicyOrg,
) -> Any:
    """Probe the server and return its tool list; persists last_status."""
    _connection, tools, error = await service.test(
        user_id=user.id, organization_id=organization_id, connection_id=connection_id
    )
    return McpConnectionTestResult(
        ok=error is None,
        error=error,
        tools=[McpToolRead.model_validate(t, from_attributes=True) for t in tools],
    )


@router.get("/{connection_id}/archive-impact", response_model=McpConnectionArchiveImpact)
async def mcp_connection_archive_impact(
    connection_id: UUID, service: McpConnectionSvc, user: CurrentUser
) -> Any:
    """What archiving this connection would pause: the watches reading it."""
    return await service.archive_impact(user_id=user.id, connection_id=connection_id)


@router.post(
    "/{connection_id}/archive",
    response_model=McpConnectionRead,
    dependencies=[ASSISTANT, Depends(key_needs(Perm.AGENTS_RUN)), Depends(require_in_person)],
)
async def archive_mcp_connection(
    connection_id: UUID, service: McpConnectionSvc, user: CurrentUser
) -> Any:
    """Put a connection away: kept whole, used by nothing, until it is restored."""
    connection = await service.archive(user_id=user.id, connection_id=connection_id)
    return McpConnectionRead.from_model(connection)


@router.post("/{connection_id}/unarchive", response_model=McpConnectionRestored)
async def unarchive_mcp_connection(
    connection_id: UUID, service: McpConnectionSvc, user: CurrentUser
) -> Any:
    """Restore a connection and check it once; `needs_reconnect` says the check failed."""
    connection, needs_reconnect = await service.unarchive(
        user_id=user.id, connection_id=connection_id
    )
    return McpConnectionRestored(
        **McpConnectionRead.from_model(connection).model_dump(), needs_reconnect=needs_reconnect
    )
