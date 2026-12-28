"""User management routes."""

import logging
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, File, Header, Query, Request, UploadFile, status

from app.api.deps import (
    AccessPayload,
    AuditSvc,
    Auth,
    ConsoleExperienceSvc,
    ContentReportSvc,
    CredentialRevocationSvc,
    CurrentAppAdmin,
    CurrentSessionId,
    CurrentUser,
    DBSession,
    DeploymentSettingsSvc,
    PreConfirmationSvc,
    SessionSvc,
    UserSvc,
    key_needs,
    personal_key_needs,
    require_personal_onboarding_session,
    require_recent_sign_in,
)
from app.api.public_api import PUBLIC
from app.api.routes.v1._stored_bytes import stored_image_response
from app.api.routes.v1.admin_users import delete_user as admin_delete_user
from app.api.routes.v1.admin_users import update_user as admin_update_user
from app.core.config import settings
from app.core.exceptions import AuthorizationError, BadRequestError, NotFoundError
from app.core.permissions import Perm
from app.schemas.audit import AccountActivityList
from app.schemas.console_experience import (
    ConsoleExperienceRead,
    ConsoleExperienceUpdate,
    SidebarPromotionClient,
    SidebarPromotionsRead,
)
from app.schemas.content_report import AiProcessingRead, MemberBlockList
from app.schemas.credential_revocation import ActingCredentialList, CredentialsRevoked
from app.schemas.pre_confirmation import (
    PreConfirmationAction,
    PreConfirmationKind,
    PreConfirmationList,
)
from app.schemas.user import (
    CurrentUserUpdate,
    UserAgentContext,
    UserLocale,
    UserPreferences,
    UserRead,
    UserUpdate,
)
from app.services.email.service import get_email_service
from app.services.impersonation import current_impersonation

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/me", response_model=UserRead)
async def read_current_user(
    current_user: CurrentUser,
) -> Any:
    """Get current user profile."""
    return current_user


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def delete_current_user(
    current_user: CurrentUser,
    user_service: UserSvc,
    payload: AccessPayload,
    sessions: SessionSvc,
) -> None:
    """Delete the signed-in person's own account after a recent sign-in."""

    async def verify_sign_in() -> None:
        await require_recent_sign_in(current_user, payload, sessions)

    await user_service.delete_own(current_user.id, verify_sign_in=verify_sign_in)


@router.patch("/me", response_model=UserRead)
async def update_current_user(
    user_in: CurrentUserUpdate,
    current_user: CurrentUser,
    user_service: UserSvc,
    current_session_id: CurrentSessionId,
    branding: DeploymentSettingsSvc,
    payload: AccessPayload,
    sessions: SessionSvc,
) -> Any:
    """Update current user profile.

    No privilege can be granted from here. `UserUpdate` carries no role and no
    `is_app_admin`, so the guard this used to need - stripping a role a
    non-admin had put in the body - has nothing left to strip. Deployment
    access has a separate admin-only confirmation endpoint.

    It can still take one away from its owner, though: `is_active` is on this
    schema and this route reaches the same column the admin route does, so
    `update_current` refuses an app admin suspending themselves here - otherwise
    it is the way around #941's guard.

    An `email` is *staged* rather than written, and this route mails the proof it
    waits for: a link to the new address, and a notice to the old one saying the
    change was asked for. The account keeps using its current address until that
    link comes back (#1772), which is why the answer still carries it -
    `pending_email` beside it is what the form reads to say so.

    Asking for a new address needs a recent sign-in, or the password typed again
    (`POST /auth/step-up`): a session that is somebody else's must not be able
    to move the account to their mailbox. The notice to the old address carries
    a link that cancels the change without signing in.
    """
    if user_in.calendar_presence is not None and current_impersonation() is not None:
        raise AuthorizationError(message="Only the account holder can change calendar sharing")
    if user_in.email is not None and user_in.email != current_user.email:
        await require_recent_sign_in(current_user, payload, sessions)
    updated, token = await user_service.update_current(
        current_user, user_in, current_session_id=current_session_id
    )
    if token is not None and updated.pending_email is not None:
        app_name = await branding.effective_app_name()
        name = updated.full_name or updated.email
        # Best-effort, like every other send on this surface: the staging is
        # committed either way, and a provider outage must not roll back the
        # rest of the patch. The address simply stays unconfirmed, which is the
        # safe end of the two.
        frontend = settings.FRONTEND_URL.rstrip("/")
        try:
            confirm_url = f"{frontend}/auth/email-change?token={token}"
            cancel_url = (
                f"{frontend}/auth/email-change/cancel"
                f"?token={user_service.email_change_cancel_token(updated)}"
            )
            await get_email_service().send_email_change_verification(
                to=updated.pending_email, name=name, confirm_url=confirm_url, app_name=app_name
            )
            await get_email_service().send_email_change_notice(
                to=updated.email,
                name=name,
                new_email=updated.pending_email,
                cancel_url=cancel_url,
                app_name=app_name,
            )
        except Exception:
            logger.exception("email_change_mail_failed", extra={"user_id": str(updated.id)})
    return updated


@router.get("/me/credentials", response_model=ActingCredentialList)
async def list_acting_credentials(
    current_user: CurrentUser, credentials: CredentialRevocationSvc
) -> Any:
    """What acts as me without a session, in every organization I belong to.

    API keys I issued, applications I connected, chat accounts linked to me, and
    the signing secrets of routines that run as me. The separate explicit revoke
    action ends them; changing or resetting my password preserves them.
    """
    return await credentials.list_for(current_user.id)


@router.get("/me/pre-confirmation", response_model=PreConfirmationList)
async def list_pre_confirmation(current_user: CurrentUser, review: PreConfirmationSvc) -> Any:
    """What this account set up before its address was confirmed, for its owner to review.

    Empty unless a first confirmation of the address ended what came before it.
    Routines, triggers, watches and the account's own MCP connections were
    paused then; agents, organizations and organization MCP connections are
    listed so the owner knows they exist. Only what the account can still reach
    is listed.
    """
    return await review.list_for(current_user.id)


@router.post(
    "/me/pre-confirmation/{kind}/{item_id}/{action}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
)
async def act_on_pre_confirmation(
    kind: PreConfirmationKind,
    item_id: UUID,
    action: PreConfirmationAction,
    current_user: CurrentUser,
    review: PreConfirmationSvc,
) -> None:
    """Turn a listed item back on (`resume`) or delete it (`delete`).

    Goes through the item's own service, with the access check it always makes.
    """
    await review.act(current_user.id, kind=kind, item_id=item_id, action=action)


@router.post(
    "/me/pre-confirmation/dismiss",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
)
async def dismiss_pre_confirmation(current_user: CurrentUser, review: PreConfirmationSvc) -> None:
    """Close the review. Anything still paused stays paused."""
    await review.dismiss(current_user.id)


@router.get("/me/security-activity", response_model=AccountActivityList)
async def list_security_activity(
    current_user: CurrentUser,
    audit: AuditSvc,
    skip: int = Query(0, ge=0, description="Items to skip"),
    limit: int = Query(50, ge=1, le=100, description="Max items to return"),
) -> Any:
    """What happened to my account, newest first: sign-ins and where they came from,
    password changes, revoked sessions and credentials, linked chat accounts."""
    return await audit.account_activity(current_user.id, skip=skip, limit=limit)


@router.post("/me/credentials/revoke", response_model=CredentialsRevoked)
async def revoke_acting_credentials(
    current_user: CurrentUser, credentials: CredentialRevocationSvc
) -> Any:
    """Revoke everything that acts as me without a session, at once.

    Signing out everywhere ends sessions only; this ends the rest. An
    administrator impersonating the person cannot do it for them.
    """
    if current_impersonation() is not None:
        raise AuthorizationError(
            message="Only the person themselves can do this, not while impersonating them"
        )
    return await credentials.revoke_all(
        current_user.id, reason="requested", actor_user_id=current_user.id
    )


@router.post(
    "/me/credentials/review/dismiss",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
)
async def dismiss_credential_review(
    current_user: CurrentUser, credentials: CredentialRevocationSvc
) -> Any:
    """Stop showing what a password change or reset left acting as me. It all stays.

    An administrator impersonating the person cannot dismiss it for them.
    """
    if current_impersonation() is not None:
        raise AuthorizationError(
            message="Only the person themselves can do this, not while impersonating them"
        )
    await credentials.dismiss_review(current_user.id)


@router.get("/me/blocks", response_model=MemberBlockList)
async def list_blocked_members(ctx: Auth, service: ContentReportSvc) -> Any:
    """The members I blocked in the active organization: their messages are hidden from me."""
    return MemberBlockList(items=await service.list_blocks(ctx))


@router.delete("/me/blocks/{user_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def unblock_member(user_id: UUID, ctx: Auth, service: ContentReportSvc) -> None:
    """Show a member's messages to me again."""
    await service.unblock(ctx, user_id)


@router.get("/me/ai-processing", response_model=AiProcessingRead)
async def read_ai_processing(ctx: Auth, service: ContentReportSvc) -> Any:
    """Which AI providers my messages go to, and whether I agreed in the phone app."""
    return await service.ai_processing(ctx)


@router.post("/me/ai-processing/consent", response_model=AiProcessingRead)
async def consent_to_ai_processing(ctx: Auth, service: ContentReportSvc) -> Any:
    """Agree that my messages go to the AI providers the organization's models run on.

    Asked once by the phone app before the first message; agreeing again keeps the
    first date.
    """
    return await service.consent_to_ai_processing(ctx)


@router.get(
    "/me/preferences",
    response_model=UserPreferences,
    dependencies=[PUBLIC, Depends(personal_key_needs(Perm.AGENTS_RUN))],
)
async def read_current_user_preferences(current_user: CurrentUser) -> Any:
    """Read my console theme, style and language, without exposing account details."""
    return current_user


@router.patch(
    "/me/preferences",
    response_model=UserPreferences,
    dependencies=[PUBLIC, Depends(personal_key_needs(Perm.AGENTS_RUN))],
)
async def update_current_user_preferences(
    data: UserPreferences,
    current_user: CurrentUser,
    user_service: UserSvc,
) -> Any:
    """Change my reversible console preferences, as Settings or my agent.

    Only supplied fields change; no caller-selected user ID is accepted. Open
    consoles synchronize theme/style and in-chat changes apply immediately.
    """
    changes = UserUpdate.model_validate(data.model_dump(exclude_unset=True))
    return await user_service.update(current_user.id, changes)


@router.put(
    "/me/locale",
    response_model=UserLocale,
    dependencies=[PUBLIC, Depends(personal_key_needs(Perm.AGENTS_RUN))],
)
async def set_current_user_locale(
    data: UserLocale, current_user: CurrentUser, user_service: UserSvc
) -> Any:
    """Set the console's language for me, on every device I sign in on.

    Public, unlike the rest of `/users/me`, so an agent asked to "switch to
    English" can do it through the platform's MCP server, which calls as the
    person with a key (#2301). It changes nothing but the one preference, so a
    key reaching it reaches no email, name or account state - and only a key
    issued for `agents:run`, which the credential a run is minted holds.
    """
    await user_service.update(current_user.id, UserUpdate(locale=data.locale))
    return data


@router.patch(
    "/me/agent-context",
    response_model=UserAgentContext,
    dependencies=[PUBLIC, Depends(key_needs(Perm.AGENTS_RUN))],
)
async def set_current_user_agent_context(
    data: UserAgentContext, current_user: CurrentUser, user_service: UserSvc
) -> Any:
    """Set what every agent is told about me: my role and what I work on.

    Public for the same reason as `/me/locale`: AgenticOS saves what somebody
    told it in its welcome interview through the platform's MCP server (#2301).
    The two fields and nothing else on the account, and only for a key issued for
    `agents:run`.
    """
    # Only the fields the caller sent: one left out stays as it is.
    changes = UserUpdate.model_validate(
        {name: getattr(data, name) for name in data.model_fields_set}
    )
    updated = await user_service.update(current_user.id, changes)
    return UserAgentContext(job_title=updated.job_title, about=updated.about)


@router.post("/me/avatar", response_model=UserRead)
async def upload_avatar(
    user_service: UserSvc,
    current_user: CurrentUser,
    file: UploadFile = File(...),
) -> Any:
    """Upload or replace avatar image for the current user."""
    data = await file.read()
    try:
        user = await user_service.update_avatar(current_user.id, data, file.content_type or "")
    except ValueError as e:
        raise BadRequestError(message=str(e)) from None
    return user


@router.get("/avatar/{user_id}", response_model=None)
async def get_avatar(user_id: UUID, user_service: UserSvc) -> Any:
    """Get user avatar image."""
    user = await user_service.get_by_id(user_id)
    if not user.avatar_url:
        raise NotFoundError(message="No avatar set")
    # Pinned to the file's actual image type, and refused if it is not an image at
    # all: the avatar is served from the app's own origin, and the upload kept
    # whatever suffix the caller's filename had (#702). Hardcoding image/jpeg here
    # named a lie for a stored png and, worse, said nothing about a stored .html.
    response = await stored_image_response(
        user.avatar_url, headers={"X-Content-Type-Options": "nosniff"}
    )
    if response is None:
        raise NotFoundError(message="Avatar file not found")
    return response


@router.get("/{user_id}", response_model=UserRead)
async def read_user(
    user_id: UUID,
    user_service: UserSvc,
    _: CurrentAppAdmin,
) -> Any:
    """Get user by ID (admin only)."""
    return await user_service.get_by_id(user_id)


@router.patch("/{user_id}", response_model=UserRead)
async def update_user_by_id(
    user_id: UUID,
    user_in: UserUpdate,
    request: Request,
    admin: CurrentAppAdmin,
    db: DBSession,
    user_service: UserSvc,
) -> Any:
    """Update user by ID (admin only).

    Delegates to `admin_users.update_user` rather than repeating its audit
    and notification write here - the two routers reach the same action from
    two paths, and a second copy of "record it, then notify" is a second copy
    that silently stopped being audited when only one of them was kept
    current (#1598).
    """
    return await admin_update_user(user_id, user_in, request, admin, db, user_service)


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def delete_user_by_id(
    user_id: UUID,
    request: Request,
    admin: CurrentAppAdmin,
    db: DBSession,
    user_service: UserSvc,
    reason: str | None = Query(
        default=None,
        max_length=500,
        description="Why this account was deleted. Recorded in the audit trail.",
    ),
) -> None:
    """Delete user by ID (admin only). Delegates to `admin_users.delete_user`,
    for the same reason `update_user_by_id` above does."""
    await admin_delete_user(user_id, request, admin, db, user_service, reason=reason)


@router.get(
    "/me/sidebar-promotions",
    response_model=SidebarPromotionsRead,
    dependencies=[PUBLIC, Depends(require_personal_onboarding_session)],
)
async def read_sidebar_promotions(
    actor: CurrentUser,
    service: ConsoleExperienceSvc,
    client: SidebarPromotionClient = Query(default="desktop-browser"),
    organization_id: Annotated[UUID | None, Header(alias="X-Organization-Id")] = None,
) -> Any:
    """Read ordered invitations, including deployment setup before joining an organization."""
    return await service.sidebar_promotions(actor, organization_id, client)


@router.post(
    "/me/sidebar-promotions/desktop-dismissal",
    response_model=SidebarPromotionsRead,
    dependencies=[PUBLIC, Depends(require_personal_onboarding_session)],
)
async def dismiss_sidebar_desktop(
    actor: CurrentUser,
    service: ConsoleExperienceSvc,
    client: SidebarPromotionClient = Query(default="desktop-browser"),
    organization_id: Annotated[UUID | None, Header(alias="X-Organization-Id")] = None,
) -> Any:
    """Snooze only this signed-in account's Desktop invitation across devices and organizations."""
    return await service.dismiss_sidebar_desktop(actor, organization_id, client)


@router.get(
    "/me/console-experience",
    response_model=ConsoleExperienceRead,
    dependencies=[PUBLIC, Depends(key_needs(Perm.AGENTS_RUN))],
)
async def read_console_experience(service: ConsoleExperienceSvc, ctx: Auth) -> Any:
    """Read chat-home presentation for my active organization membership."""
    return await service.read(ctx)


@router.patch(
    "/me/console-experience",
    response_model=ConsoleExperienceRead,
    dependencies=[PUBLIC, Depends(key_needs(Perm.AGENTS_RUN))],
)
async def update_console_experience(
    data: ConsoleExperienceUpdate, service: ConsoleExperienceSvc, ctx: Auth
) -> Any:
    """Change my active membership's presentation; null preferences restores inheritance.

    Deployment availability remains a ceiling. This changes neither resource
    permissions nor an agent's instructions, autonomy or approval policy.
    """
    return await service.update(ctx, data)
