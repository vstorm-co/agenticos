"""The organization's MCP servers - the ones an agent may be built on.

Distinct from `/me/mcp-connections`, which is a person's own. A connection
here belongs to the organization, is gated on `mcp:manage`, and is the
only kind an agent spec can bind: a published agent whose reach depended on
whose session ran it would be neither reviewable nor reproducible.

The route gate requires MCP management. The service applies its scope to
individual connections. Shared templates have no individual owner and
require a scope that reaches organization-visible resources.

The credential is write-only, like a provider key: it goes in, it is sealed for
this organization, and nothing here ever returns it.
"""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.agents.mcp_oauth import OAuthError
from app.api.deps import Auth, McpConnectionSvc, require
from app.api.public_api import ASSISTANT, PUBLIC
from app.core.permissions import Perm
from app.schemas.mcp_connection import (
    GithubAppInstall,
    GithubOAuthStart,
    McpConnectionArchiveImpact,
    McpConnectionRead,
    McpConnectionRestored,
    McpConnectionTestResult,
    McpFieldTemplate,
    McpFieldTemplateRead,
    McpOAuthStartResult,
    McpToolCallList,
    McpToolRead,
    OrgMcpConnectionCreate,
    OrgMcpConnectionList,
    OrgMcpConnectionUpdate,
    OrgMcpOAuthStart,
    PortalPollIntervalRead,
    PortalPollIntervalUpdate,
)

router = APIRouter()


@router.put(
    "/templates/{slug}",
    response_model=McpFieldTemplateRead,
    dependencies=[Depends(require(Perm.MCP_MANAGE))],
)
async def publish_personal_server(
    slug: str,
    data: McpFieldTemplate,
    service: McpConnectionSvc,
    ctx: Auth,
    revision: str | None = None,
) -> Any:
    """Publish a personal server in this organization's gallery.

    Requires at least SHARED scope on MCP management. For edits, supply the
    current field revision.
    """
    return await service.publish_template(ctx, slug, data, revision)


@router.delete(
    "/templates/{slug}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    dependencies=[Depends(require(Perm.MCP_MANAGE))],
)
async def withdraw_personal_server(
    slug: str, revision: str, service: McpConnectionSvc, ctx: Auth
) -> Any:
    """Withdraw the definition and revoke the corresponding personal field grants.

    Requires at least SHARED scope on MCP management.
    """
    await service.publish_template(ctx, slug, None, revision)


@router.get(
    "",
    response_model=OrgMcpConnectionList,
    dependencies=[PUBLIC, Depends(require(Perm.MCP_MANAGE))],
)
async def list_org_mcp_connections(
    service: McpConnectionSvc,
    ctx: Auth,
    include_archived: bool = Query(False, description="Also list archived servers"),
) -> Any:
    """The MCP servers this organization has connected."""
    items, total = await service.list_for_org(ctx, include_archived=include_archived)
    used = await service.used_by(ctx, items)
    return OrgMcpConnectionList(
        items=[
            McpConnectionRead.from_model(c).model_copy(update={"used_by": used[c.id]})
            for c in items
        ],
        total=total,
    )


@router.post(
    "",
    response_model=McpConnectionRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require(Perm.MCP_MANAGE))],
)
async def create_org_mcp_connection(
    data: OrgMcpConnectionCreate, service: McpConnectionSvc, ctx: Auth
) -> Any:
    """Connect a server for the whole organization. The URL is SSRF-validated."""
    connection = await service.create_for_org(ctx, data)
    return McpConnectionRead.from_model(connection)


@router.post(
    "/oauth/start",
    response_model=McpOAuthStartResult,
    dependencies=[Depends(require(Perm.MCP_MANAGE))],
)
async def start_org_mcp_oauth(data: OrgMcpOAuthStart, service: McpConnectionSvc, ctx: Auth) -> Any:
    """Begin the OAuth flow for a server the organization will own.

    Somebody consents, and the connection that comes back belongs to the
    organization - which is what a shared service account is for. The grant is
    still theirs at the provider, so revoking their access there stops the
    organization's server working until it is authorized again. An organization
    that wants this should consent with an account it controls.

    Declared above `/{connection_id}` because that route parses its segment as
    a UUID and would answer this path with a 422 instead.
    """
    try:
        authorization_url = await service.oauth_start_for_org(
            ctx,
            name=data.name,
            url=data.url,
            catalog_key=data.catalog_key,
            label=data.label,
            client_id=data.client_id,
            client_secret=data.client_secret,
            audience=data,
        )
    except OAuthError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return McpOAuthStartResult(authorization_url=authorization_url)


@router.post(
    "/oauth/start/github",
    response_model=McpOAuthStartResult,
    dependencies=[Depends(require(Perm.MCP_MANAGE))],
)
async def start_org_github_oauth(
    data: GithubOAuthStart, service: McpConnectionSvc, ctx: Auth
) -> Any:
    """Begin the GitHub OAuth App flow for a trigger portal, using the org's own creds.

    GitHub does not support the discovery-and-registration flow the sibling
    `/oauth/start` runs. This one instead reads the organization's stored
    `github_oauth_app` secret, builds GitHub's consent URL for the portal's scopes
    (`repo` to see events, `admin:repo_hook` to register the webhook), and stages the
    flow on the organization's connection - keyed to the portal's MCP catalog entry
    so the trigger and the agent's tools share one connected account.

    A `github_oauth_app` secret that has not been added yet is a `NotFoundError`
    (404) the UI shows as a prerequisite, and a portal that does not connect through
    GitHub is a `BadRequestError` (400); both are the platform's domain exceptions,
    so no `OAuthError` translation is needed here.
    """
    authorization_url = await service.oauth_start_for_org_github(ctx, portal_key=data.portal_key)
    return McpOAuthStartResult(authorization_url=authorization_url)


@router.post(
    "/portals/github-app",
    response_model=McpConnectionRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require(Perm.MCP_MANAGE))],
)
async def connect_github_app_portal(
    data: GithubAppInstall, service: McpConnectionSvc, ctx: Auth
) -> Any:
    """Record which GitHub App installation this organization's triggers belong to.

    The App portal's Connect action, and it is not an OAuth start: an App has no
    consent flow to begin. The organization stores the App's own credentials in
    the vault, installs the App on the repositories it chose, and this binds the
    installation id GitHub assigned - which is what an inbound delivery carries
    and what selects the grant it belongs to.

    Answers 201 with the grant, the same `mcp:manage` gate its OAuth siblings
    carry, and the same refusals: no App secret is a 404 the card shows as a
    prerequisite, and an installation GitHub will not mint a token for is a 503
    naming what to check rather than a grant that matches no delivery.
    """
    connection = await service.connect_github_app(ctx, installation_id=data.installation_id)
    return McpConnectionRead.from_model(connection)


@router.post(
    "/oauth/start/portal",
    response_model=McpOAuthStartResult,
    dependencies=[Depends(require(Perm.MCP_MANAGE))],
)
async def start_org_polled_portal_oauth(
    data: GithubOAuthStart, service: McpConnectionSvc, ctx: Auth
) -> Any:
    """Begin the consent flow for a portal the platform polls rather than is posted to.

    Gmail is the case: nothing registers a webhook, so the flow's only job is a
    refreshable token carrying the portal's read scopes. It uses the deployment's
    own Google client rather than a per-organization OAuth App - see
    `google_oauth`'s docstring for why - so a deployment with none configured is a
    `NotFoundError` (404) the card shows as a prerequisite, and a portal that is
    not polled is a `BadRequestError` (400).

    Same body as its GitHub sibling (a portal key) and the same
    `mcp:manage` gate: connecting an account for the whole organization is the
    permission that route already demands.
    """
    authorization_url = await service.oauth_start_for_polled_portal(ctx, portal_key=data.portal_key)
    return McpOAuthStartResult(authorization_url=authorization_url)


@router.put(
    "/portals/{connection_id}/poll-interval",
    response_model=PortalPollIntervalRead,
    dependencies=[Depends(require(Perm.MCP_MANAGE))],
)
async def set_portal_poll_interval(
    connection_id: UUID, data: PortalPollIntervalUpdate, service: McpConnectionSvc, ctx: Auth
) -> Any:
    """Set how often a connected mailbox (Gmail, Outlook) is checked for new mail.

    The setting belongs to the mailbox, not to a trigger: one read of it serves
    every trigger and workflow listening there, so it applies to all of them. One
    of 1, 5, 15, 30 or 60 minutes; anything else is a 422 naming the field. A grant
    that is not this organization's, or whose portal is not a mailbox, is a 404.
    """
    grant = await service.set_poll_interval(
        ctx, connection_id=connection_id, minutes=data.poll_interval_minutes
    )
    return PortalPollIntervalRead(
        connection_id=grant.id, poll_interval_minutes=grant.poll_interval_minutes
    )


@router.patch(
    "/{connection_id}",
    response_model=McpConnectionRead,
    dependencies=[Depends(require(Perm.MCP_MANAGE))],
)
async def update_org_mcp_connection(
    connection_id: UUID,
    data: OrgMcpConnectionUpdate,
    service: McpConnectionSvc,
    ctx: Auth,
) -> Any:
    """Patch a connection.

    An empty auth token clears the credential. Enabling member assertions requires
    an HTTPS Streamable HTTP or SSE endpoint, and `send_identity_endpoint` must
    name the endpoint the administrator reviewed: if the connection now points
    elsewhere, the change is refused with a conflict and consent is asked again.
    Changing the URL resets consent unless the patch explicitly enables
    assertions for the new endpoint.
    """
    connection = await service.update_for_org(ctx, connection_id=connection_id, data=data)
    return McpConnectionRead.from_model(connection)


@router.delete(
    "/{connection_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    dependencies=[Depends(require(Perm.MCP_MANAGE))],
)
async def delete_org_mcp_connection(
    connection_id: UUID, service: McpConnectionSvc, ctx: Auth
) -> None:
    """Remove a connection. Agents still naming it lose that server, not the run."""
    await service.delete_for_org(ctx, connection_id=connection_id)


@router.get(
    "/{connection_id}/calls",
    response_model=McpToolCallList,
    dependencies=[Depends(require(Perm.MCP_MANAGE))],
)
async def list_org_mcp_tool_calls(connection_id: UUID, service: McpConnectionSvc, ctx: Auth) -> Any:
    """The latest tool calls agents made to this server: which tool, which agent, how it went.

    Never the arguments or results, which belong to the conversations they were
    made in.
    """
    items = await service.recent_calls(ctx, connection_id=connection_id)
    return McpToolCallList(items=items, total=len(items))


@router.post(
    "/{connection_id}/test",
    response_model=McpConnectionTestResult,
    dependencies=[Depends(require(Perm.MCP_MANAGE))],
)
async def test_org_mcp_connection(connection_id: UUID, service: McpConnectionSvc, ctx: Auth) -> Any:
    """Probe the server and return the tools it offers; persists `last_status`."""
    _connection, tools, error = await service.test_for_org(ctx, connection_id=connection_id)
    return McpConnectionTestResult(
        ok=error is None,
        error=error,
        tools=[McpToolRead.model_validate(t, from_attributes=True) for t in tools],
    )


@router.get(
    "/{connection_id}/archive-impact",
    response_model=McpConnectionArchiveImpact,
    dependencies=[Depends(require(Perm.MCP_MANAGE))],
)
async def org_mcp_connection_archive_impact(
    connection_id: UUID, service: McpConnectionSvc, ctx: Auth
) -> Any:
    """What archiving this server reaches: agents binding it, routines and watches."""
    return await service.archive_impact_for_org(ctx, connection_id=connection_id)


@router.post(
    "/{connection_id}/archive",
    response_model=McpConnectionRead,
    dependencies=[ASSISTANT, Depends(require(Perm.MCP_MANAGE))],
)
async def archive_org_mcp_connection(
    connection_id: UUID, service: McpConnectionSvc, ctx: Auth
) -> Any:
    """Put a server away: kept whole, its bindings kept, used by nothing until restored."""
    connection = await service.archive_for_org(ctx, connection_id=connection_id)
    return McpConnectionRead.from_model(connection)


@router.post(
    "/{connection_id}/unarchive",
    response_model=McpConnectionRestored,
    dependencies=[Depends(require(Perm.MCP_MANAGE))],
)
async def unarchive_org_mcp_connection(
    connection_id: UUID, service: McpConnectionSvc, ctx: Auth
) -> Any:
    """Restore a server and check it once; `needs_reconnect` says the check failed."""
    connection, needs_reconnect = await service.unarchive_for_org(ctx, connection_id=connection_id)
    return McpConnectionRestored(
        **McpConnectionRead.from_model(connection).model_dump(), needs_reconnect=needs_reconnect
    )
