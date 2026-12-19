"""Invitation routes.

Two keys address the same invitation, because two different people hold them.
An administrator works from the members list and has the id; an invitee has only
the token that arrived in their email. So revoking exists twice: by id under the
organization, and by token for the person the invitation was sent to.

The token itself leaves the building exactly once, in the response to the POST
that mints it. It is a bearer credential - whoever holds one joins the
organization as the role offered to somebody else's address - so nothing reads
it back, and listing invitations returns everything except it.
"""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, status

from app.api.deps import (
    CurrentSessionId,
    CurrentUser,
    InvitationStagingSvc,
    InvitationSvc,
    PathOrgAuth,
    RecentSignInUnlessKey,
    enforce_auth_limit,
    require_in_path_org,
)
from app.api.public_api import PUBLIC
from app.api.routes.v1._stored_bytes import stored_image_response
from app.core.exceptions import NotFoundError
from app.core.permissions import Perm
from app.schemas.organization import (
    InvitationAccepted,
    InvitationCreate,
    InvitationCreated,
    InvitationList,
    InvitationRead,
    InvitationStaged,
    InvitationStageRequest,
    InviteLinkCreate,
    ReceivedInvitation,
    StagedInvitationPreview,
)

org_router = APIRouter(dependencies=[PUBLIC])
token_router = APIRouter()


@org_router.post(
    "/{org_id}/invitations",
    response_model=InvitationCreated,
    status_code=status.HTTP_201_CREATED,
    # An invitation assigns a role, so it needs what a role change needs: a key
    # narrowed to membership work must not invite an Admin.
    dependencies=[
        Depends(require_in_path_org(Perm.MEMBERS_MANAGE, Perm.ROLES_MANAGE)),
        RecentSignInUnlessKey,
    ],
)
async def create_invitation(
    org_id: UUID,
    data: InvitationCreate,
    service: InvitationSvc,
    ctx: PathOrgAuth,
) -> Any:
    """Invite a user to the organization by email. Requires Owner or Admin.

    The token is shown once, here. It is emailed to the invitee as well; this
    copy is for the inviter, whose mail may not arrive. No later request returns
    it.

    `email_delivered` says whether it did arrive at a mail server, because a
    caller that assumed it had told the inviter so on a deployment that mails
    nobody (#1484).
    """
    invite, delivered = await service.invite(
        org_id, data.email, data.role, ctx, custom_role_id=data.custom_role_id
    )
    return InvitationCreated(
        id=invite.id,
        organization_id=invite.organization_id,
        email=invite.email,
        role=invite.role,
        custom_role_id=invite.custom_role_id,
        custom_role_name=invite.custom_role.name if invite.custom_role else None,
        status=invite.status,
        invitation_token=invite.token,
        email_delivered=delivered,
        expires_at=invite.expires_at,
        created_at=invite.created_at,
    )


@org_router.post(
    "/{org_id}/invitations/link",
    response_model=InvitationCreated,
    status_code=status.HTTP_201_CREATED,
    # An invitation assigns a role, so it needs what a role change needs: a key
    # narrowed to membership work must not invite an Admin.
    dependencies=[
        Depends(require_in_path_org(Perm.MEMBERS_MANAGE, Perm.ROLES_MANAGE)),
        RecentSignInUnlessKey,
    ],
)
async def create_invite_link(
    org_id: UUID,
    data: InviteLinkCreate,
    service: InvitationSvc,
    ctx: PathOrgAuth,
) -> Any:
    """Mint a shareable link. Requires Owner or Admin.

    The token is returned once, here, because a link is only useful if somebody
    can copy it - and it is never returned again: the listing carries no tokens,
    for the same reason it never has.
    """
    invite = await service.create_link(
        org_id,
        data.role,
        ctx,
        custom_role_id=data.custom_role_id,
        max_uses=data.max_uses,
        email_domain=data.email_domain,
    )
    return InvitationCreated(
        id=invite.id,
        organization_id=invite.organization_id,
        email=None,
        role=invite.role,
        custom_role_id=invite.custom_role_id,
        custom_role_name=invite.custom_role.name if invite.custom_role else None,
        status=invite.status,
        max_uses=invite.max_uses,
        used_count=invite.used_count,
        email_domain=invite.email_domain,
        invitation_token=invite.token,
        expires_at=invite.expires_at,
        created_at=invite.created_at,
    )


@org_router.get(
    "/{org_id}/invitations",
    response_model=InvitationList,
    dependencies=[Depends(require_in_path_org(Perm.MEMBERS_MANAGE))],
)
async def list_invitations(
    org_id: UUID,
    service: InvitationSvc,
    ctx: PathOrgAuth,
    status_filter: str | None = Query(None, alias="status", description="Filter by status"),
    skip: int = Query(0, ge=0, description="Items to skip"),
    limit: int = Query(50, ge=1, le=100, description="Max items to return"),
) -> Any:
    """List invitations for an organization. Requires Owner or Admin.

    Without the tokens. Revoking from this list goes through the id below.
    """
    invites = await service.list_for_org(org_id, ctx, status=status_filter, skip=skip, limit=limit)
    items = [
        InvitationRead(
            id=inv.id,
            organization_id=inv.organization_id,
            email=inv.email,
            role=inv.role,
            custom_role_id=inv.custom_role_id,
            custom_role_name=inv.custom_role.name if inv.custom_role else None,
            status=inv.status,
            max_uses=inv.max_uses,
            used_count=inv.used_count,
            reserved_count=len(inv.reserved_emails),
            email_domain=inv.email_domain,
            expires_at=inv.expires_at,
            created_at=inv.created_at,
        )
        for inv in invites
    ]
    return InvitationList(items=items, total=len(items))


@org_router.delete(
    "/{org_id}/invitations/{invitation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    dependencies=[Depends(require_in_path_org(Perm.MEMBERS_MANAGE))],
)
async def revoke_invitation_by_id(
    org_id: UUID,
    invitation_id: UUID,
    service: InvitationSvc,
    ctx: PathOrgAuth,
) -> None:
    """Revoke a pending invitation from the members list. Requires Owner or Admin.

    Addressed by id rather than by token: an authenticated administrator has no
    reason to put a live credential in a URL, where it reaches server logs and
    browser history. An invitation belonging to another organization answers 404.
    """
    await service.revoke_by_id(org_id, invitation_id, ctx)


@token_router.get("/invitations/received", response_model=list[ReceivedInvitation])
async def received_invitations(
    service: InvitationSvc,
    user: CurrentUser,
    session_id: CurrentSessionId,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
) -> Any:
    """List live invitations addressed to the signed-in account, across organizations.

    A live session that proved the current mailbox is required; an unproved
    session receives an empty list. Pagination uses skip/limit.
    No organization membership or active organization is required. Shareable links,
    expired invitations and existing memberships are excluded; bearer tokens never leave the server.
    """
    return await service.received(user.id, session_id, skip=skip, limit=limit)


@token_router.get("/invitations/received/{invitation_id}/avatar", response_model=None)
async def received_invitation_avatar(
    invitation_id: UUID, service: InvitationSvc, user: CurrentUser, session_id: CurrentSessionId
) -> Any:
    """Preview an organization's logo through a live invitation to the current account.

    The session must have proved the current mailbox. No membership is needed.
    Expired, revoked and other recipients' invitations return 404.
    """
    path = await service.received_avatar(invitation_id, user.id, session_id)
    response = await stored_image_response(
        path, headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"}
    )
    if response is None:
        raise NotFoundError(
            message="Invitation avatar not found", details={"invitation_id": invitation_id}
        )
    return response


@token_router.post(
    "/invitations/received/{invitation_id}/accept", response_model=InvitationAccepted
)
async def accept_received_invitation(
    invitation_id: UUID, service: InvitationSvc, user: CurrentUser, session_id: CurrentSessionId
) -> Any:
    """Accept by id only when this session proved the account's current mailbox."""
    invite = await service.accept_received(invitation_id, user.id, session_id)
    return InvitationAccepted(organization_id=invite.organization_id)


@token_router.post("/invitations/stage", response_model=InvitationStaged)
async def stage_invitation(
    request: Request,
    body: InvitationStageRequest,
    service: InvitationSvc,
    staging: InvitationStagingSvc,
) -> Any:
    """Exchange an invitation token for an opaque, single-use handle (#1414).

    The one endpoint here that takes no session: an invitee follows a deep link
    while signed out, and this runs before they have one. It validates the token
    and stores it server-side under a fresh handle, which the caller's server
    layer sets as an `httpOnly` cookie - so the raw token never rides the sign-in
    round trip through a `returnTo` query, browser history, or `sessionStorage`.

    A forged, expired or spent token is one refusal that names nothing, because
    the endpoint is public and "expired" versus "never existed" would let a
    stranger probe which tokens are real. It is rate limited per IP, because a
    caller holding one live token could otherwise mint handles into Redis without
    bound - the staging store is not a ceiling the accept relies on, but it is
    memory.
    """
    await enforce_auth_limit(request, surface="invitation_stage")
    await service.ensure_stageable(body.token)
    handle = await staging.stage(body.token)
    return InvitationStaged(handle=handle)


@token_router.get("/invitations/staged", response_model=StagedInvitationPreview)
async def preview_staged_invitation(
    request: Request,
    service: InvitationSvc,
    staging: InvitationStagingSvc,
    handle: Annotated[str, Header(alias="X-Invitation-Handle")],
) -> Any:
    """Describe the invitation a staged handle stands for, without consuming it.

    Public like the staging it follows: the sign-in and sign-up pages read it to
    name the organization. The handle is peeked, so the acceptance after sign-in still
    redeems it. An unknown, expired or spent handle is a 404 that names nothing.
    """
    await enforce_auth_limit(request, surface="invitation_preview")
    token = await staging.peek(handle)
    if token is None:
        raise NotFoundError(message="Invitation not found or no longer valid")
    return await service.preview(token)


@token_router.post("/invitations/staged/accept", response_model=InvitationAccepted)
async def accept_staged_invitation(
    request: Request,
    service: InvitationSvc,
    staging: InvitationStagingSvc,
    user: CurrentUser,
    handle: Annotated[str, Header(alias="X-Invitation-Handle")],
) -> Any:
    """Redeem a staged handle and accept the invitation as the signed-in user.

    The other half of the exchange, once the round trip is over. The handle
    arrives in a header the caller's server layer copies from the `httpOnly`
    cookie; an unknown, expired or spent handle is a 404 that reveals nothing,
    the same as a forged one. The token it stands for never leaves the server -
    it goes straight into `accept`, which makes the same membership decision a
    direct accept would. Rate limited per IP alongside the staging endpoint it
    completes.

    The handle is spent by the acceptance, not before it. A refusal that leaves
    the invitation open - another account signed in, no free seat - keeps it, so
    signing in as the invited address or retrying once a seat frees up still has
    the invitation to close. Spending it first lost the invitation on exactly the
    refusals a person can fix. A replay after success finds it gone, and two
    acceptances racing are serialized by the row lock in `accept`.
    """
    await enforce_auth_limit(request, surface="invitation_accept_staged")
    token = await staging.peek(handle)
    if token is None:
        raise NotFoundError(message="Invitation not found or already used")
    invite = await service.accept(token, accepting_user_id=user.id)
    await staging.redeem(handle)
    return InvitationAccepted(organization_id=invite.organization_id)


@token_router.post("/invitations/{token}/accept", response_model=InvitationAccepted)
async def accept_invitation(
    token: str,
    service: InvitationSvc,
    user: CurrentUser,
) -> Any:
    """Accept an invitation token. Adds the current user to the organization.

    Answers with the organization joined, so the console can switch to it: the
    person accepted an invitation to work there (#2156).
    """
    invite = await service.accept(token, accepting_user_id=user.id)
    return InvitationAccepted(organization_id=invite.organization_id)


@token_router.delete(
    "/invitations/{token}", status_code=status.HTTP_204_NO_CONTENT, response_model=None
)
async def revoke_invitation(
    token: str,
    request: Request,
    service: InvitationSvc,
    user: CurrentUser,
) -> None:
    """Revoke a pending invitation by its token - the invitee's route.

    Kept because the token is the only thing an invitee has: the invitation
    arrives by email, and they know neither its id nor the organization it is
    for. Administrators revoke by id above.
    """
    await service.revoke(
        token,
        requester_id=user.id,
        mfa_verified=getattr(request.state, "mfa_verified", False) is True,
    )
