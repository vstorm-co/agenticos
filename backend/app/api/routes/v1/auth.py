"""Authentication routes."""

import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Request, status
from fastapi.security import OAuth2PasswordRequestForm

from app.api.deps import (
    AccessPayload,
    CredentialRevocationSvc,
    CurrentSessionId,
    CurrentUser,
    DeploymentSettingsSvc,
    DevicePairingSvc,
    ImpersonationSvc,
    InvitationStagingSvc,
    RecentSignIn,
    SessionSvc,
    UserSvc,
    enforce_auth_limit,
)
from app.core.config import settings
from app.core.exceptions import AuthenticationError
from app.core.security import (
    create_access_token,
    create_refresh_token,
    verify_special_token,
    verify_token,
)
from app.schemas.password_reset import (
    EmailChangeCancel,
    EmailChangeCancelResponse,
    EmailChangeConfirm,
    EmailChangeConfirmResponse,
    MagicLinkRequest,
    MagicLinkVerifyRequest,
    PasswordChangeRequest,
    PasswordResetConfirm,
    PasswordResetConfirmResponse,
    PasswordResetRequest,
    PasswordResetResponse,
    StepUpRequest,
)
from app.schemas.token import (
    MagicLinkToken,
    PairingCodeRead,
    PairingIdentityRead,
    PairingRedeem,
    RefreshTokenRequest,
    Token,
)
from app.schemas.user import MeRead, UserCreate, UserRead
from app.services.email.service import get_email_service
from app.services.session import refresh_expiry, successor_refresh_token

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post("/login", response_model=Token)
async def login(
    request: Request,
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
    user_service: UserSvc,
    session_service: SessionSvc,
    branding: DeploymentSettingsSvc,
) -> Any:
    """OAuth2 password login, returns access and refresh tokens."""
    await enforce_auth_limit(request, surface="auth_login", identifier=form_data.username)
    await branding.require_password_sign_in()
    user = await user_service.authenticate(form_data.username, form_data.password)
    refresh_token = create_refresh_token(
        subject=str(user.id), credential_version=user.credential_version
    )

    # The session row is created before the access token is minted, so the token
    # can name it in `sid` - which is what lets signing out everywhere revoke the
    # access token, not only stop the next refresh (#1501).
    session = await session_service.create_session(
        user_id=user.id,
        refresh_token=refresh_token,
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("User-Agent"),
        signed_in=True,
        method="password",
    )
    access_token = create_access_token(subject=str(user.id), sid=str(session.id))
    return Token(access_token=access_token, refresh_token=refresh_token)


@router.post(
    "/pairing-codes",
    response_model=PairingCodeRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[RecentSignIn],
)
async def create_pairing_code(
    request: Request,
    current_user: CurrentUser,
    session_id: CurrentSessionId,
    pairing: DevicePairingSvc,
) -> Any:
    """A single-use code that signs a phone in as the caller, drawn as a QR (#2097).

    Valid for a minute and redeemed once; the session is created at redemption,
    under the phone's address and user agent. Needs a recent sign-in, or the
    password typed again, and stops working if this session ends first.
    """
    await enforce_auth_limit(request, surface="auth_pairing", identifier=str(current_user.id))
    issued = await pairing.issue(current_user, issuer_session_id=session_id)
    return PairingCodeRead(code=issued.code, expires_in=issued.expires_in)


@router.post("/pairing-codes/preview", response_model=PairingIdentityRead)
async def preview_pairing_code(
    request: Request, body: PairingRedeem, pairing: DevicePairingSvc
) -> Any:
    """Show which account a scanned code opens, without changing any session.

    The device must show this identity and ask for confirmation before redeeming
    the code. Preview does not consume the code or extend its one-minute lifetime.
    """
    await enforce_auth_limit(request, surface="auth_pairing_redeem")
    return await pairing.preview(body.code)


@router.post("/pairing-codes/redeem", response_model=Token)
async def redeem_pairing_code(
    request: Request, body: PairingRedeem, pairing: DevicePairingSvc
) -> Any:
    """Swap a scanned pairing code for the phone's own token pair."""
    await enforce_auth_limit(request, surface="auth_pairing_redeem")
    paired = await pairing.redeem(
        body.code,
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("User-Agent"),
    )
    return Token(access_token=paired.access_token, refresh_token=paired.refresh_token)


@router.post("/register", response_model=UserRead, status_code=status.HTTP_201_CREATED)
async def register(
    request: Request,
    user_in: UserCreate,
    user_service: UserSvc,
    staging: InvitationStagingSvc,
    branding: DeploymentSettingsSvc,
    invitation_handle: Annotated[str | None, Header(alias="X-Invitation-Handle")] = None,
) -> Any:
    """Register a new user.

    When the registration arrives through a staged invitation (#1414) the token
    is not in the body - it was exchanged for an `httpOnly` handle before the
    invitee ever reached this form. The handle is peeked, not redeemed, so the
    same handle still closes the acceptance after sign-in; the token it resolves
    to feeds the sign-up admission check and is never returned or logged.
    """
    await enforce_auth_limit(request, surface="auth_register", identifier=user_in.email)
    await branding.require_password_sign_in()
    if invitation_handle and not user_in.invitation_token:
        staged_token = await staging.peek(invitation_handle)
        if staged_token is not None:
            user_in = user_in.model_copy(update={"invitation_token": staged_token})
    return await user_service.register(user_in)


@router.post("/refresh", response_model=Token)
async def refresh_token(
    request: Request,
    body: RefreshTokenRequest,
    user_service: UserSvc,
    session_service: SessionSvc,
) -> Any:
    """Exchange a refresh token for a new access token."""
    await enforce_auth_limit(request, surface="auth_refresh")

    session = await session_service.validate_refresh_token(body.refresh_token)
    within_grace = False
    if not session:
        session = await session_service.claim_refresh_grace(body.refresh_token)
        within_grace = session is not None
    if not session:
        # Before the refusal, and only on the path where one is already certain:
        # a token that validated no live session may be a typo, an expired one, a
        # revoked one - or one this account rotated away a moment ago, now being
        # presented by somebody else. Rotation re-keys the row in place, so all
        # of those failed identically and the replay was the one nothing saw
        # (#1519). The answer to the caller does not change; what changes is that
        # the chain ends and the trail records it.
        await session_service.detect_refresh_reuse(
            body.refresh_token,
            ip_address=request.client.host if request.client else None,
        )
        raise AuthenticationError(message="Invalid or expired refresh token")

    user = await user_service.get_by_id(session.user_id)
    if not user.is_active:
        raise AuthenticationError(message="User account is disabled")

    # The presented token must be at the account's current credential version. A
    # password change bumps it, so a token minted before the change - even one
    # whose session row a concurrent revocation had not yet closed - cannot rotate
    # past it (#1517). A token minted before the claim existed carries no `cv` and
    # reads as 0, which matches an account that has never changed its password.
    payload = verify_token(body.refresh_token)
    if payload is None or payload.get("cv", 0) != user.credential_version:
        raise AuthenticationError(message="Invalid or expired refresh token")

    if within_grace:
        # A token this row spent seconds ago - a lost response, or one request of
        # a burst on the same cookie. Answered with the successor the row already
        # holds, not a new rotation, so every request in the burst gets the same
        # token and the cookie jar converges on it.
        new_refresh_token = session_service.reissue_within_grace(
            session, body.refresh_token, credential_version=user.credential_version
        )
    else:
        # Rotate the refresh token in place, keeping the row's id: the new access
        # token names the same `sid`, so a live socket or a second tab holding the
        # old access token is not cut off by a routine refresh (#1437, #1501). The
        # old refresh token's hash is replaced, which is what makes it unusable.
        # The successor is derived from the spent token, so a grace-window reissue
        # can rebuild it byte for byte.
        expires_at = refresh_expiry(session.created_at)
        new_refresh_token = successor_refresh_token(
            body.refresh_token,
            subject=str(user.id),
            credential_version=user.credential_version,
            expires_at=expires_at,
        )
        await session_service.rotate_session(
            session,
            new_refresh_token,
            expires_at=expires_at,
            ip_address=request.client.host if request.client else None,
            user_agent=request.headers.get("User-Agent"),
        )
    access_token = create_access_token(subject=str(user.id), sid=str(session.id))
    return Token(access_token=access_token, refresh_token=new_refresh_token)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def logout(
    request: Request,
    body: RefreshTokenRequest,
    session_service: SessionSvc,
) -> None:
    """Logout and invalidate the current session.

    Invalidates the refresh token, preventing further token refresh.
    """
    await enforce_auth_limit(request, surface="auth_logout")
    await session_service.logout_by_refresh_token(body.refresh_token)


@router.post("/password/change", response_model=Token)
async def change_password(
    request: Request,
    body: PasswordChangeRequest,
    current_user: CurrentUser,
    user_service: UserSvc,
    session_service: SessionSvc,
    credentials: CredentialRevocationSvc,
) -> Any:
    """Change the signed-in user's password and open this device a fresh session.

    The current password is proved here, which `PATCH /users/me` cannot ask for -
    the flow the Settings form posts to (#1517). The change bumps the credential
    version and revokes every session, the caller's own included - so its stale
    refresh token cannot rotate past the change - and a fresh session is minted at
    the new version and returned, keeping the one who made the change signed in
    while every other device, an impersonation among them, is logged out (#1439).

    Unless `revoke_credentials` is false, it also revokes what acts as the person
    without a session - API keys, connected applications, chat accounts, routine
    signing secrets - which whoever held one of their sessions could have set up.
    """
    # Identified by the account, not only the caller's address: a stolen access
    # token spread across source IPs would otherwise get a fresh guess budget per
    # address against the same account's current password (#1517).
    await enforce_auth_limit(
        request, surface="auth_password_change", identifier=str(current_user.id)
    )
    updated = await user_service.change_password(
        current_user,
        current_password=body.current_password,
        new_password=body.new_password,
    )
    if body.revoke_credentials:
        await credentials.revoke_all(
            updated.id, reason="password_changed", actor_user_id=updated.id
        )
    refresh_token = create_refresh_token(
        subject=str(updated.id), credential_version=updated.credential_version
    )
    session = await session_service.create_session(
        user_id=updated.id,
        refresh_token=refresh_token,
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("User-Agent"),
        signed_in=True,
    )
    access_token = create_access_token(subject=str(updated.id), sid=str(session.id))
    return Token(access_token=access_token, refresh_token=refresh_token)


@router.post("/step-up", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def step_up(
    request: Request,
    body: StepUpRequest,
    current_user: CurrentUser,
    payload: AccessPayload,
    user_service: UserSvc,
    session_service: SessionSvc,
) -> None:
    """Confirm it's you by typing your password again.

    Changing the account's email, handing over or deleting an organization,
    inviting people, issuing an API key and connecting an application are
    allowed only for a few minutes after signing in, or after this. The proof
    belongs to the session that gave it. An account with no password here
    confirms by signing in again instead.
    """
    await enforce_auth_limit(request, surface="auth_step_up", identifier=str(current_user.id))
    await user_service.prove_password(current_user, body.password)
    await session_service.confirm_identity(payload=payload, user=current_user)


@router.get("/me", response_model=MeRead)
async def get_current_user_info(
    current_user: CurrentUser,
    impersonation: ImpersonationSvc,
    sessions: SessionSvc,
    session_id: CurrentSessionId,
) -> Any:
    """The account this request acts as - and, when an administrator is acting as
    it, who and until when, which is what the console's banner is drawn from."""
    me = MeRead.model_validate(current_user)
    return me.model_copy(
        update={
            "impersonation": await impersonation.describe(),
            "email_verified": await sessions.has_mailbox_proof(
                current_user.id, current_user.email, session_id
            ),
        }
    )


@router.delete("/impersonation", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def end_impersonation(
    request: Request, _: CurrentUser, impersonation: ImpersonationSvc
) -> None:
    """End the impersonation this request runs under.

    Authenticated with the impersonation's own token rather than the
    administrator's, because that is the only credential the administrator's
    browser holds while acting as somebody else. Refused for a request that is
    nobody acting as anybody (#1044).
    """
    await impersonation.end(ip_address=request.client.host if request.client else None)


@router.post("/password-reset/request", response_model=PasswordResetResponse)
async def request_password_reset(
    request: Request,
    body: PasswordResetRequest,
    user_service: UserSvc,
    branding: DeploymentSettingsSvc,
) -> Any:
    """Email a single-use reset link to the address.

    Always returns 200 with the same body - we don't disclose whether the
    email is in our system. The caller (email service) is best-effort.
    """
    await enforce_auth_limit(request, surface="auth_password_reset", identifier=body.email)
    await branding.require_password_sign_in()
    issued = await user_service.issue_password_reset_token(body.email)
    if issued is not None:
        reset_user, token = issued
        try:
            reset_url = user_service.password_reset_url(token)
            await get_email_service().send_password_reset(
                to=body.email,
                name=reset_user.full_name or body.email,
                reset_url=reset_url,
                app_name=await branding.effective_app_name(),
            )
        except Exception:
            logger.exception("password_reset_email_failed", extra={"email": body.email})
    return PasswordResetResponse()


@router.post("/password-reset/confirm", response_model=PasswordResetConfirmResponse)
async def confirm_password_reset(
    request: Request,
    body: PasswordResetConfirm,
    user_service: UserSvc,
    branding: DeploymentSettingsSvc,
    credentials: CredentialRevocationSvc,
) -> Any:
    """Set a new password using a token from the reset email.

    Unless `revoke_credentials` is false, it also revokes what acts as the person
    without a session, as changing the password does.
    """
    await enforce_auth_limit(request, surface="auth_password_reset_confirm")
    await branding.require_password_sign_in()
    user = await user_service.confirm_password_reset(body.token, body.new_password)
    if body.revoke_credentials:
        await credentials.revoke_all(user.id, reason="password_reset", actor_user_id=user.id)
    return PasswordResetConfirmResponse()


@router.post("/email-change/confirm", response_model=EmailChangeConfirmResponse)
async def confirm_email_change(
    request: Request,
    body: EmailChangeConfirm,
    user_service: UserSvc,
    branding: DeploymentSettingsSvc,
) -> Any:
    """Move a staged address across, using the token mailed to it.

    Unauthenticated for the reason the reset confirm beside it is: the link is
    followed from the new address, routinely in a different browser from the one
    that asked for the change. The token is the whole of the proof, and it is
    refused unless the address it names is still the one staged on that account
    (#1772).

    Every other session of the account is signed out once the address moves, and
    the address it moved away from is told it did.
    """
    await enforce_auth_limit(request, surface="auth_email_change_confirm")
    moved, previous = await user_service.confirm_email_change(body.token)
    try:
        await get_email_service().send_email_change_completed(
            to=previous,
            name=moved.full_name or moved.email,
            new_email=moved.email,
            app_name=await branding.effective_app_name(),
        )
    except Exception:
        logger.exception("email_change_completed_mail_failed", extra={"user_id": str(moved.id)})
    return EmailChangeConfirmResponse()


@router.post("/email-change/cancel", response_model=EmailChangeCancelResponse)
async def cancel_email_change(
    request: Request,
    body: EmailChangeCancel,
    user_service: UserSvc,
) -> Any:
    """Cancel a requested address change, from the link the current address was sent.

    Unauthenticated: whoever asked for the change may be holding the session, and
    the person reading the account's current address must still be able to stop
    it. The link works once, for that one request.
    """
    await enforce_auth_limit(request, surface="auth_email_change_cancel")
    await user_service.cancel_email_change(body.token)
    return EmailChangeCancelResponse()


@router.post("/magic-link/request", response_model=PasswordResetResponse)
async def request_magic_link(
    request: Request,
    body: MagicLinkRequest,
    user_service: UserSvc,
    branding: DeploymentSettingsSvc,
) -> Any:
    """Email a single-use sign-in link.

    Symmetric response to request_password_reset to avoid email enumeration.
    """
    await enforce_auth_limit(request, surface="auth_magic_link", identifier=body.email)
    await branding.require_password_sign_in()
    issued = await user_service.issue_magic_link_token(body.email, return_to=body.return_to)
    if issued is not None:
        link_user, token = issued
        try:
            login_url = f"{settings.FRONTEND_URL.rstrip('/')}/auth/magic-link?token={token}"
            await get_email_service().send_welcome(
                to=body.email,
                name=link_user.full_name or body.email,
                login_url=login_url,
                app_name=await branding.effective_app_name(),
            )
        except Exception:
            logger.exception("magic_link_email_failed", extra={"email": body.email})
    return PasswordResetResponse(message="Check your email for a sign-in link.")


@router.post("/magic-link/verify", response_model=MagicLinkToken)
async def verify_magic_link(
    request: Request,
    body: MagicLinkVerifyRequest,
    user_service: UserSvc,
    session_service: SessionSvc,
    branding: DeploymentSettingsSvc,
) -> Any:
    """Exchange a magic-link token for an access + refresh token pair.

    Answers with the return path the link was minted for, unapplied: the client
    navigates, and `postSignInDestination` there is the one place that decides
    whether a path is safe to honour - the same judgement for every door in.
    """
    await enforce_auth_limit(request, surface="auth_magic_link_verify")
    await branding.require_password_sign_in()
    used = await user_service.consume_magic_link_token(
        body.token, current_refresh_token=body.current_refresh_token
    )
    user = used.user
    proof = verify_special_token(body.token, expected_type="magic_link")
    proved_email = user.email if proof is not None and proof.get("email") == user.email else None
    refresh_token = create_refresh_token(
        subject=str(user.id), credential_version=user.credential_version
    )
    session = await session_service.create_session(
        user_id=user.id,
        refresh_token=refresh_token,
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("User-Agent"),
        proved_email=proved_email,
        signed_in=True,
        method="sign_in_link",
    )
    access_token = create_access_token(subject=str(user.id), sid=str(session.id))
    return MagicLinkToken(
        access_token=access_token,
        refresh_token=refresh_token,
        return_to=used.return_to,
        password_cleared=used.password_cleared,
    )
