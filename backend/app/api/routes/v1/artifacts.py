"""Artifact routes - opening, sharing and managing pages agents published.

Routes acting on the collection carry a `require(...)` gate; routes acting on
one artifact deliberately do not, and delegate to `ArtifactService`, whose
`resolve_access` sees the grants a role gate cannot.

Nothing here publishes. An artifact's content is written by a run, through the
`artifacts` capability, and a person changes it by asking the agent again - or
by restoring one of its kept versions, which republishes bytes a run wrote.

Three routers take no account at all, and all three are deliberate:
`public_router` answers an "anyone with the link" key, `content_router` serves
the bytes behind a signed address minted by one of the authenticated routes -
so the page can be served where no cookie reaches it - and the library set those
pages load, and `embed_router` serves the document another site frames for a
public link.
"""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response, status
from fastapi.exceptions import RequestValidationError
from pydantic import JsonValue, TypeAdapter, ValidationError
from starlette.datastructures import UploadFile

from app.api.deps import (
    ArtifactPublicDataSvc,
    ArtifactRequestSvc,
    ArtifactStreamScope,
    ArtifactSvc,
    Auth,
    DBSession,
    McpAppSvc,
    limit_artifact_content,
    limit_artifact_data,
    limit_artifact_file,
    limit_map_tiles,
    limit_mcp_app_page,
    limit_public_artifact,
    require,
)
from app.api.public_api import PUBLIC
from app.api.routes.v1._artifact_bytes import (
    app_file_response,
    artifact_response,
    embed_response,
    library_response,
    map_tile_response,
    mcp_app_page_response,
    visual_frame_response,
)
from app.core.exceptions import BadRequestError
from app.core.permissions import Perm
from app.schemas.artifact import (
    ArtifactActionRun,
    ArtifactActionRunCreate,
    ArtifactActionRunStarted,
    ArtifactAgentList,
    ArtifactAutoConsentUpdate,
    ArtifactConsentCreate,
    ArtifactData,
    ArtifactDetail,
    ArtifactDisclosure,
    ArtifactList,
    ArtifactOwnerUpdate,
    ArtifactPublicDataCreate,
    ArtifactPublicDataDisclosure,
    ArtifactPublicLinkUpdate,
    ArtifactThumbnailRead,
    ArtifactUpdate,
    ArtifactVersionList,
    ArtifactView,
    PublicArtifactRead,
    PublicArtifactUnlock,
    PublicFormSubmission,
    VisitorReceipt,
)
from app.schemas.artifact_share_request import (
    ArtifactAccessRequestCreate,
    ArtifactAccessRequested,
    ArtifactShareRequestList,
    ArtifactShareRequestRead,
    ArtifactVersionReview,
)
from app.schemas.workflow_exposure import WorkflowFormSubmitted
from app.services import public_app, tile_proxy
from app.services.artifact import library_file
from app.services.visual import frame_document
from app.services.workflow_execution.resume import read_workflow_body
from app.services.workflow_execution.staged_files import Upload

router = APIRouter(dependencies=[PUBLIC])
public_router = APIRouter()
content_router = APIRouter()
embed_router = APIRouter()


@router.get("", response_model=ArtifactList, dependencies=[Depends(require(Perm.ARTIFACTS_VIEW))])
async def list_artifacts(
    service: ArtifactSvc,
    ctx: Auth,
    q: str | None = Query(None, max_length=100, description="Match on title or name"),
    shared_with_me: bool = Query(
        False, description="Only what was shared with the caller - never their own rows"
    ),
    agent_id: UUID | None = Query(None, description="Only the pages this agent published"),
    include_archived: bool = Query(
        False, description="List archived pages too; they are left out otherwise"
    ),
    group_id: UUID | None = Query(None, description="Only what is shared with this group"),
    project_id: UUID | None = Query(
        None, description="Only the pages made in this project's chats"
    ),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
) -> Any:
    """The artifacts the caller may open, most recently published first."""
    return await service.list_readable(
        ctx,
        shared_with_me=shared_with_me,
        include_archived=include_archived,
        search=q,
        agent_id=agent_id,
        group_id=group_id,
        project_id=project_id,
        skip=skip,
        limit=limit,
    )


@router.get(
    "/agents",
    response_model=ArtifactAgentList,
    dependencies=[Depends(require(Perm.ARTIFACTS_VIEW))],
)
async def list_artifact_agents(service: ArtifactSvc, ctx: Auth) -> Any:
    """The agents behind the artifacts the caller may open, by name - the list's filter."""
    return await service.publishing_agents(ctx)


@router.get("/{artifact_id}", response_model=ArtifactDetail)
async def get_artifact(artifact_id: UUID, service: ArtifactSvc, ctx: Auth) -> Any:
    """One artifact. An archived one is found only by a caller who may edit it."""
    return await service.read(ctx, artifact_id)


@router.patch("/{artifact_id}", response_model=ArtifactDetail)
async def update_artifact(
    artifact_id: UUID, data: ArtifactUpdate, service: ArtifactSvc, ctx: Auth
) -> Any:
    """Retitle an artifact. Its content changes only when the agent republishes it."""
    return await service.update(ctx, artifact_id, data)


@router.delete("/{artifact_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def delete_artifact(artifact_id: UUID, service: ArtifactSvc, ctx: Auth) -> None:
    """Delete it with every version, its grants and its public link.

    Returns 409 with nothing deleted if an active writer keeps its source locks
    busy beyond the short retry window. The caller may retry the deletion.
    """
    await service.delete(ctx, artifact_id)


@router.post("/{artifact_id}/archive", response_model=ArtifactDetail)
async def archive_artifact(artifact_id: UUID, service: ArtifactSvc, ctx: Auth) -> Any:
    """Archive a page. It keeps its versions, grants and name, and serves nothing.

    Its public link is turned off. Until it is restored, every other route here -
    and its public link, its embed and the agent's tools - answers as though it
    were not there. Archiving an archived page changes nothing.
    """
    return await service.archive(ctx, artifact_id)


@router.post(
    "/{artifact_id}/unarchive",
    response_model=ArtifactDetail,
    responses={400: {"description": "`BAD_REQUEST`: the artifact is not archived"}},
)
async def unarchive_artifact(artifact_id: UUID, service: ArtifactSvc, ctx: Auth) -> Any:
    """Restore an archived page, so it is served again. Its public link stays off.

    Needs the same edit right as archiving.
    """
    return await service.unarchive(ctx, artifact_id)


@router.get("/{artifact_id}/versions", response_model=ArtifactVersionList)
async def list_artifact_versions(artifact_id: UUID, service: ArtifactSvc, ctx: Auth) -> Any:
    """The versions still kept that the caller may open, newest first.

    The page's audience is listed only consented or unbound versions, up to the one it
    is served.
    """
    return await service.versions(ctx, artifact_id)


@router.post("/{artifact_id}/versions/{version_id}/restore", response_model=ArtifactDetail)
async def restore_artifact_version(
    artifact_id: UUID, version_id: UUID, service: ArtifactSvc, ctx: Auth
) -> Any:
    """Make a kept version current again, as a new version. History is never rewritten.

    The version's page queries are kept and what they reach is read again. A 403
    when the caller or the page's owner cannot read a table they reach; a 400 when
    a table no longer answers one of their filters or their sort.
    """
    return await service.restore_version(ctx, artifact_id, version_id)


@router.get("/{artifact_id}/versions/{version_id}/disclosure", response_model=ArtifactDisclosure)
async def read_artifact_disclosure(
    artifact_id: UUID, version_id: UUID, service: ArtifactSvc, ctx: Auth
) -> Any:
    """What confirming a version's data would share, and with whom, in words.

    For the page's owner, or an Owner or Admin confirming for them; a 403 for anyone
    else who may open the page. `problem` says why it cannot be confirmed now.
    """
    return await service.disclosure(ctx, artifact_id, version_id)


@router.post(
    "/{artifact_id}/versions/{version_id}/actions/{workflow_id}/runs",
    response_model=ArtifactActionRunStarted,
    status_code=status.HTTP_201_CREATED,
    responses={
        409: {"description": "The workflow is archived or no longer starts by hand"},
        422: {"description": "`WORKFLOW_RUN_INPUT_INVALID`: the input does not fit its fields"},
        429: {"description": "Too many starts from this page, or the admission quota"},
    },
)
async def start_artifact_action(
    artifact_id: UUID,
    version_id: UUID,
    workflow_id: UUID,
    data: ArtifactActionRunCreate,
    service: ArtifactSvc,
    ctx: Auth,
) -> Any:
    """Start a workflow the page declares, as the caller. The console asks the person first.

    `version_id` must be the version the caller is served (`/view`); the workflow must be
    one that version declares and the caller may view and run. The run is the caller's:
    their access, budget and run history. A 403 for an impersonated session, a 404 for
    anything else that does not fit, never saying which.
    """
    return await service.start_action(ctx, artifact_id, version_id, workflow_id, data)


@router.post(
    "/{artifact_id}/versions/{version_id}/agent-actions/{agent_id}/runs",
    response_model=ArtifactActionRunStarted,
    status_code=status.HTTP_201_CREATED,
    responses={
        400: {"description": "The input is not a `prompt` and the task's `files`"},
        429: {"description": "Too many starts from this page"},
    },
)
async def start_artifact_agent_action(
    artifact_id: UUID,
    version_id: UUID,
    agent_id: UUID,
    data: ArtifactActionRunCreate,
    service: ArtifactSvc,
    ctx: Auth,
) -> Any:
    """Run an agent the page declares, as the caller. The console asks the person first.

    The input is `{"prompt": ..., "files": [task input ids]}`; files need a `task_id`,
    and every agent run of one task continues one conversation. The run is queued and
    the answer is the run request to read it by. A 403 for an impersonated session, a
    404 for anything else that does not fit, never saying which.
    """
    return await service.start_agent_action(ctx, artifact_id, version_id, agent_id, data)


@router.get("/{artifact_id}/actions/agent-runs/{request_id}", response_model=ArtifactActionRun)
async def get_artifact_agent_action_run(
    artifact_id: UUID, request_id: UUID, service: ArtifactSvc, ctx: Auth
) -> Any:
    """How an agent run this page queued for the caller stands: its status, latest answer,
    the questions it waits on (answer them at `POST /runs/{agent_run_id}/answers`), the
    files it presented and a short error. A 404 for any other run."""
    return await service.agent_action_run(ctx, artifact_id, request_id)


@router.get("/{artifact_id}/actions/runs/{run_id}", response_model=ArtifactActionRun)
async def get_artifact_action_run(
    artifact_id: UUID, run_id: UUID, service: ArtifactSvc, ctx: Auth
) -> Any:
    """How a run this page started for the caller stands: status, answer text, structured
    answer without files, a short error, and a console path while it waits on a person.
    A 404 for any other run."""
    return await service.action_run(ctx, artifact_id, run_id)


@router.post(
    "/{artifact_id}/versions/{version_id}/consent",
    response_model=ArtifactDetail,
    responses={
        409: {"description": "`CONFLICT`: a newer version, or other page queries than shown"}
    },
)
async def confirm_artifact_data(
    artifact_id: UUID,
    version_id: UUID,
    data: ArtifactConsentCreate,
    service: ArtifactSvc,
    ctx: Auth,
) -> Any:
    """Confirm that everyone who opens the page may read the latest version's data.

    Carries the `fingerprint` of the page queries the person was shown; a 409 when the
    version is no longer the latest or its queries are not those. By the page's owner,
    or an Owner or Admin for them, signed in as themselves - a 403 for anyone else, and
    when the owner can no longer read a table the data reads.
    """
    return await service.confirm_data(ctx, artifact_id, version_id, data)


@router.delete("/{artifact_id}/consent", response_model=ArtifactDetail)
async def withdraw_artifact_consent(artifact_id: UUID, service: ArtifactSvc, ctx: Auth) -> Any:
    """Withdraw every consent to share the page's data. Anyone who may edit it, as themselves.

    The page's audience keeps the page and its data waits for the owner to confirm it
    again; auto-consent is turned off.
    """
    return await service.withdraw_consent(ctx, artifact_id)


@router.get("/{artifact_id}/public-data", response_model=ArtifactPublicDataDisclosure)
async def read_artifact_public_data(
    artifact_id: UUID, service: ArtifactPublicDataSvc, ctx: Auth
) -> Any:
    """What confirming the page's data for anyone with its link would share, and with whom.

    The served version's page queries in words, and the public audience: the link, its
    password, its expiry and each embedding site. For the page's owner, or an Owner or
    Admin confirming for them; a 403 for anyone else.
    """
    return await service.disclosure(ctx, artifact_id)


@router.post(
    "/{artifact_id}/public-data",
    response_model=ArtifactDetail,
    responses={409: {"description": "`CONFLICT`: other page queries than the ones shown"}},
)
async def confirm_artifact_public_data(
    artifact_id: UUID, data: ArtifactPublicDataCreate, service: ArtifactPublicDataSvc, ctx: Auth
) -> Any:
    """Confirm that anyone with the page's link may read the data of the version it serves.

    Carries the `fingerprint` of the page queries shown and `confirmed: true`. By the
    page's owner, or an Owner or Admin for them, signed in as themselves - a 403 for
    anyone else. A 400 while the organization's switch is off, the page has no link, or the
    version has no consent from the members.
    """
    return await service.confirm(ctx, artifact_id, data)


@router.delete("/{artifact_id}/public-data", response_model=ArtifactDetail)
async def withdraw_artifact_public_data(
    artifact_id: UUID, service: ArtifactPublicDataSvc, ctx: Auth
) -> Any:
    """Take back the consent to show the page's data on its public link. Anyone who may
    edit it, as themselves."""
    return await service.withdraw(ctx, artifact_id)


@router.patch("/{artifact_id}/auto-consent", response_model=ArtifactDetail)
async def update_artifact_auto_consent(
    artifact_id: UUID, data: ArtifactAutoConsentUpdate, service: ArtifactSvc, ctx: Auth
) -> Any:
    """Turn "don't ask for consent on republish" on or off.

    Only the page's owner, signed in as themselves, turns it on, confirming the text
    that says what it does; the owner or an Owner or Admin turns it off.
    """
    return await service.set_auto_consent(ctx, artifact_id, data)


@router.put("/{artifact_id}/owner", response_model=ArtifactDetail)
async def change_artifact_owner(
    artifact_id: UUID, data: ArtifactOwnerUpdate, service: ArtifactSvc, ctx: Auth
) -> Any:
    """Hand the page to another active member of its organization.

    Its owner, or an Owner or Admin for any page (one whose owner has left included),
    signed in as themselves. Immediate: the page's data waits for the new owner to
    confirm it, and auto-consent goes off. The old and the new owner are told.
    """
    return await service.change_owner(ctx, artifact_id, data)


@router.get("/{artifact_id}/versions/{version_id}/review", response_model=ArtifactVersionReview)
async def review_artifact_version(
    artifact_id: UUID, version_id: UUID, service: ArtifactRequestSvc, ctx: Auth
) -> Any:
    """What a version's page queries read that the audience's version did not.

    Binding by binding - added, removed, or changed field by field, filter by filter,
    linked table by linked table, the limit and the order - each marked as widening
    what is read, narrowing it, or neither. For the page's owner, or an Owner or Admin
    for them; a 403 for anyone else who may open the page.
    """
    return await service.review(ctx, artifact_id, version_id)


@router.get("/{artifact_id}/share-requests", response_model=ArtifactShareRequestList)
async def list_artifact_share_requests(
    artifact_id: UUID,
    service: ArtifactRequestSvc,
    ctx: Auth,
    include_decided: bool = Query(
        False, description="Approved, declined and voided requests too; only pending ones otherwise"
    ),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
) -> Any:
    """The requests about a page that the caller may see: the pending ones first, then
    newest first, a page at a time (`total` counts them all).

    Whoever decides them - the owner, or an Owner or Admin - sees every one. An editor
    sees their own, and the requests for access to a page that reads no data; anyone
    else who may open the page sees their own.
    """
    return await service.list_requests(
        ctx, artifact_id, pending_only=not include_decided, skip=skip, limit=limit
    )


@router.post(
    "/{artifact_id}/access-requests",
    response_model=ArtifactAccessRequested,
    status_code=status.HTTP_201_CREATED,
    responses={
        400: {"description": "`BAD_REQUEST`: the caller can open the page already"},
        429: {"description": "`RATE_LIMIT_EXCEEDED`: too many requests in the last hour"},
    },
)
async def request_artifact_access(
    artifact_id: UUID, data: ArtifactAccessRequestCreate, service: ArtifactRequestSvc, ctx: Auth
) -> Any:
    """Ask for access to a page the caller cannot open.

    For an active member of the page's organization; anyone else is told it was not
    found. A second request replaces the first. It is the page's owner who is told - or
    the Owners and Admins, when it has none left.
    """
    return await service.request_access(ctx, artifact_id, data)


@router.post(
    "/{artifact_id}/share-requests/{request_id}/approve",
    response_model=ArtifactShareRequestRead,
    responses={409: {"description": "`CONCURRENT_CHANGE`: it was decided or voided meanwhile"}},
)
async def approve_artifact_share_request(
    artifact_id: UUID, request_id: UUID, service: ArtifactRequestSvc, ctx: Auth
) -> Any:
    """Approve a request: confirm the version's data, or share the page as asked.

    For a page that reads data, by its owner or an Owner or Admin, signed in as
    themselves - approving is the consent its data needs. Access to a page that reads
    none may be approved by any editor of it.
    """
    return await service.approve(ctx, artifact_id, request_id)


@router.post(
    "/{artifact_id}/share-requests/{request_id}/decline",
    response_model=ArtifactShareRequestRead,
    responses={409: {"description": "`CONCURRENT_CHANGE`: it was decided or voided meanwhile"}},
)
async def decline_artifact_share_request(
    artifact_id: UUID, request_id: UUID, service: ArtifactRequestSvc, ctx: Auth
) -> Any:
    """Decline a request. A declined version is marked so in the page's history and its
    audience keeps the version it was served; by whoever may approve it."""
    return await service.decline(ctx, artifact_id, request_id)


@router.put("/{artifact_id}/follow", response_model=ArtifactDetail)
async def follow_artifact(artifact_id: UUID, service: ArtifactSvc, ctx: Auth) -> Any:
    """Be notified in the inbox when the page gets a new version."""
    return await service.follow(ctx, artifact_id)


@router.delete("/{artifact_id}/follow", response_model=ArtifactDetail)
async def unfollow_artifact(artifact_id: UUID, service: ArtifactSvc, ctx: Auth) -> Any:
    """Stop being notified about new versions."""
    return await service.unfollow(ctx, artifact_id)


@router.get("/{artifact_id}/thumbnail", response_model=ArtifactThumbnailRead)
async def artifact_thumbnail(
    artifact_id: UUID,
    service: ArtifactSvc,
    ctx: Auth,
    version_id: UUID | None = Query(None, description="A version this caller may open"),
) -> Any:
    """A cached preview image without running the page in the listing or loading live records."""
    return await service.thumbnail(ctx, artifact_id, version_id=version_id)


@router.get("/{artifact_id}/view", response_model=ArtifactView)
async def view_artifact(
    artifact_id: UUID,
    service: ArtifactSvc,
    ctx: Auth,
    version_id: UUID | None = Query(None, description="A kept version; omit for the current one"),
    data: bool = Query(
        False,
        description=(
            "Serve the page with its bindings' data written in. Only the console's page "
            "viewer asks; thumbnails, cards and history previews leave it off"
        ),
    ),
) -> Any:
    """A short-lived signed address for the page, for a frame to load.

    Without `version_id`, the version the caller is served: the latest for the page's
    owner, its editors and the roles that read every table, the newest consented one
    for anyone else - a 404 with `not_available_yet` when there is none.

    The address is the caller's own: framed by the console alone, and for `data` it
    carries the caller, so the page is served with the data they are allowed -
    each binding's page query, read once on load. Without `data` the page has none.
    """
    return await service.view(ctx, artifact_id, version_id=version_id, data=data)


@router.get(
    "/{artifact_id}/versions/{version_id}/data",
    response_model=ArtifactData,
    dependencies=[Depends(limit_artifact_data)],
)
async def read_artifact_data(
    artifact_id: UUID,
    version_id: UUID,
    service: ArtifactSvc,
    ctx: Auth,
    response: Response,
    rows: bool = Query(
        True,
        description=(
            "Read the records. Off, no record is loaded: each binding says only whether its "
            "query could be run and, for an editor, why not. It counts against its own "
            "per-minute allowance. For a strip beside a page that was served with its data"
        ),
    ),
) -> Any:
    """The records a live page's bindings read: each page query, read with the owner's access.

    Everyone served the data reads the same records, whatever their own access to
    the tables. The owner and the roles that read every table are always served it;
    anyone else only while the owner's consent to that version holds, and otherwise
    gets every binding `unavailable` with `awaiting_consent`. A binding is also
    `unavailable` when its owner is gone or can no longer read a table it reaches, or
    when what it reaches changed since it was published; why is said only to a
    caller who may edit the page. Only the version the caller is served gets data. A
    404 for a version the caller may not open. Never cached.
    """
    response.headers["Cache-Control"] = "private, no-store"
    return await service.data(ctx, artifact_id, version_id, rows=rows)


@router.put("/{artifact_id}/public-link", response_model=ArtifactDetail)
async def set_artifact_public_link(artifact_id: UUID, service: ArtifactSvc, ctx: Auth) -> Any:
    """Turn on the "anyone with the link" address, or rotate the one that is on."""
    return await service.set_public_link(ctx, artifact_id)


@router.patch("/{artifact_id}/public-link", response_model=ArtifactDetail)
async def update_artifact_public_link(
    artifact_id: UUID, data: ArtifactPublicLinkUpdate, service: ArtifactSvc, ctx: Auth
) -> Any:
    """Change the link's expiry, pinned version, password or embedding sites."""
    return await service.update_public_link(ctx, artifact_id, data)


@router.delete("/{artifact_id}/public-link", response_model=ArtifactDetail)
async def clear_artifact_public_link(artifact_id: UUID, service: ArtifactSvc, ctx: Auth) -> Any:
    """Turn the public address off. The old link stops opening anything."""
    return await service.clear_public_link(ctx, artifact_id)


@public_router.get(
    "/{public_key}",
    response_model=PublicArtifactRead,
    dependencies=[Depends(limit_public_artifact)],
)
async def get_public_artifact(public_key: str, service: ArtifactSvc) -> Any:
    """The version behind a public link - no account needed, nothing about its owner.

    Behind a password, only that one is needed.
    """
    return await service.public_view(public_key)


@public_router.post(
    "/{public_key}/unlock",
    response_model=PublicArtifactRead,
    dependencies=[Depends(limit_public_artifact)],
)
async def unlock_public_artifact(
    public_key: str, data: PublicArtifactUnlock, service: ArtifactSvc
) -> Any:
    """The version behind a public link with a password. Counted against the link's limit."""
    return await service.public_view(public_key, password=data.password)


@public_router.post(
    "/{public_key}/form",
    response_model=WorkflowFormSubmitted,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(limit_public_artifact)],
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": PublicFormSubmission.model_json_schema()}},
        }
    },
)
async def submit_public_artifact_form(
    public_key: str, request: Request, service: ArtifactSvc
) -> Any:
    """Send a public page's values to the form its version declares, as the form's publisher.

    Posted by the public page or the embed document for the page in their frame. Counted
    against the link's limit, and against the form's own per-minute allowance. Values that
    do not fit the form's fields are `422` with `details.problems`, as on the form's own
    page; a link that opens nothing, another version than `version`, or no open form is
    `404`, whichever it is.
    """
    body = await read_workflow_body(request.stream())
    try:
        data = PublicFormSubmission.model_validate_json(body)
    except ValidationError as exc:
        problems = [
            {**problem, "loc": ("body", *problem["loc"])}
            for problem in exc.errors(include_url=False, include_input=False, include_context=False)
        ]
        raise RequestValidationError(problems) from exc
    return await service.submit_public_form(public_key, data)


@content_router.get("/lib/{name:path}", response_class=Response)
async def get_artifact_library_file(name: str) -> Response:
    """One file of the library set pages may load. Static, versioned by name."""
    data, media_type = await library_file(name)
    return library_response(data, media_type)


@content_router.get(
    "/tiles/{z}/{x}/{y}", response_class=Response, dependencies=[Depends(limit_map_tiles)]
)
async def get_map_tile(z: int, x: int, y: int) -> Response:
    """One map tile of the deployment's tile server, for a visual or an app to draw on.

    Fetched here so a page never learns the server's address or key and can send
    it nothing but three numbers. 404 when the deployment names no tile server.
    """
    data, media_type = await tile_proxy.tile(z, x, y)
    return map_tile_response(data, media_type)


@content_router.get("/visual-frame", response_class=Response)
async def get_visual_frame(diagram: bool = False) -> Response:
    """The page a visual is drawn in: fixed, holding no visual, under the app sandbox.

    The console posts the drawing into it while the agent writes it.
    """
    return visual_frame_response(await frame_document(), diagram=diagram)


@content_router.get(
    "/mcp-app/{token}", response_class=Response, dependencies=[Depends(limit_mcp_app_page)]
)
async def get_mcp_app_page(token: str, service: McpAppSvc) -> Response:
    """The MCP Apps page behind a signed address, read from its server now (#3450).

    Declared above `/{token}`, which would take `mcp-app` for a token.
    """
    page = await service.page(token)
    return mcp_app_page_response(page.document, policy=page.policy)


@content_router.get(
    "/{token}/files/{file_id}",
    response_class=Response,
    response_model=None,
    dependencies=[Depends(limit_artifact_file)],
)
async def get_app_file(
    token: str,
    file_id: UUID,
    service: ArtifactSvc,
    scope: ArtifactStreamScope,
    cover: bool = False,
    range_header: str | None = Header(default=None, alias="Range"),
) -> Any:
    """Serve only a referenced file of this signed, still-accessible version."""
    file = await service.view_file(token, file_id, cover=cover)
    return await app_file_response(file, range_header, scope=scope, caller=token)


@content_router.get(
    "/{token}", response_class=Response, dependencies=[Depends(limit_artifact_content)]
)
async def get_artifact_content(token: str, service: ArtifactSvc) -> Response:
    """The page behind a signed address, served inside a sandbox policy.

    Counted per address before anything is read: one address is one frame's load
    and a reload or two, not a way to pull the page out of storage on a loop. A
    member's page served with its data also counts against that member's data
    loads, which the data route shares. Never cached: the body can hold records.
    """
    return artifact_response(await service.content(token))


@embed_router.get(
    "/{public_key}", response_class=Response, dependencies=[Depends(limit_public_artifact)]
)
async def get_artifact_embed(public_key: str, service: ArtifactSvc) -> Response:
    """The document another site puts in an `<iframe>` for a public link."""
    return embed_response(await service.embed(public_key))


@embed_router.post(
    "/{public_key}/tasks",
    response_model=VisitorReceipt,
    dependencies=[Depends(limit_public_artifact)],
)
async def start_public_app_task(
    public_key: str,
    db: DBSession,
    request: Request,
    generation: UUID = Header(alias="X-App-Generation"),
) -> Any:
    """Submit one anonymous multipart task. Pair each file with its declared field."""
    # A FastAPI File/Form parameter would parse and spool the whole request
    # before checking the link. Admit first and cap even the multipart parser.
    grant = await public_app.admit(db, public_key, generation)
    uploads: list[Upload] = []
    remaining = grant.max_mb * 1024 * 1024
    async with request.form(
        max_files=grant.max_files, max_fields=1 + grant.max_files, max_part_size=65536
    ) as form:
        files = form.getlist("files")
        fields = form.getlist("fields")
        payload = form.get("payload")
        if len(files) != len(fields) or not isinstance(payload, str):
            raise BadRequestError(message="Check the file fields.")
        try:
            values = TypeAdapter(dict[str, JsonValue]).validate_json(payload)
        except ValidationError as exc:
            raise BadRequestError(message="Check the inputs.") from exc
        for field, file in zip(fields, files, strict=True):
            if not isinstance(field, str) or not isinstance(file, UploadFile):
                raise BadRequestError(message="Check the file fields.")
            data = await file.read(remaining + 1)
            remaining -= len(data)
            if remaining < 0:
                raise BadRequestError(message="The files are too large.")
            uploads.append(Upload(field=field, filename=file.filename, data=data))
    return await public_app.start(db, public_key, generation, values, uploads)


@embed_router.post(
    "/{public_key}/tasks/state",
    response_model=ArtifactActionRun,
    dependencies=[Depends(limit_public_artifact)],
)
async def public_app_task_state(public_key: str, receipt: VisitorReceipt, db: DBSession) -> Any:
    """Read only this receipt's status and final answer, never the workflow log."""
    return await public_app.state(db, public_key, receipt)


@embed_router.post(
    "/{public_key}/tasks/files/{file_id}",
    response_class=Response,
    dependencies=[Depends(limit_public_artifact)],
)
async def public_app_task_file(
    public_key: str, file_id: UUID, receipt: VisitorReceipt, db: DBSession
) -> Response:
    """Fetch an output of the visitor's task as inert bytes."""
    return Response(
        content=await public_app.download(db, public_key, receipt, file_id),
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": "attachment",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        },
    )
