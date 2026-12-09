"""Manage a personal authenticator and finish a pending local sign-in."""

from typing import Any

from fastapi import APIRouter, Request, Response

from app.api.browser_session import (
    COOKIE_RESPONSE,
    BrowserSessionMode,
    browser_session_response,
    set_browser_session,
)
from app.api.deps import (
    CurrentSessionId,
    CurrentUser,
    DeploymentSettingsSvc,
    MfaSvc,
    enforce_auth_limit,
)
from app.schemas.mfa import (
    MfaPassword,
    MfaStatus,
    MfaVerify,
    TotpConfirm,
    TotpDisable,
    TotpEnabled,
    TotpEnrollment,
    TotpRecoveryCodes,
)
from app.schemas.token import MagicLinkToken, Token

router = APIRouter()


@router.get("", response_model=MfaStatus)
async def read_status(current_user: CurrentUser, mfa: MfaSvc) -> Any:
    """Report whether the account has a password and an active authenticator."""
    return mfa.status(current_user)


@router.post("/totp/enroll", response_model=TotpEnrollment)
async def enroll(
    request: Request,
    response: Response,
    body: MfaPassword,
    current_user: CurrentUser,
    session_id: CurrentSessionId,
    mfa: MfaSvc,
    branding: DeploymentSettingsSvc,
) -> Any:
    """Start a ten-minute, session-bound setup after proving the current password."""
    await enforce_auth_limit(request, surface="auth_mfa_manage", identifier=str(current_user.id))
    await branding.require_password_sign_in()
    response.headers["Cache-Control"] = "no-store"
    return await mfa.enroll(
        current_user,
        session_id,
        body.password.get_secret_value(),
        await branding.effective_app_name(),
    )


@router.post("/totp/confirm", response_model=TotpEnabled | TotpRecoveryCodes)
async def confirm(
    request: Request,
    response: Response,
    body: TotpConfirm,
    current_user: CurrentUser,
    session_id: CurrentSessionId,
    mfa: MfaSvc,
    branding: DeploymentSettingsSvc,
) -> Any:
    """Enable TOTP, show recovery codes once and replace the current session."""
    await enforce_auth_limit(request, surface="auth_mfa_manage", identifier=str(current_user.id))
    await branding.require_password_sign_in()
    user, codes = await mfa.confirm(
        current_user, session_id, body.enrollment, body.code.get_secret_value()
    )
    tokens = await mfa.tokens(
        user,
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("User-Agent"),
        mfa_method="totp",
        method="password",
    )
    if getattr(request.state, "cookie_authenticated", False):
        set_browser_session(response, tokens)
        return TotpRecoveryCodes(recovery_codes=codes)
    response.headers["Cache-Control"] = "no-store"
    return TotpEnabled(**tokens.model_dump(), recovery_codes=codes)


@router.post("/totp/disable", response_model=Token, responses=COOKIE_RESPONSE)
async def disable(
    request: Request,
    body: TotpDisable,
    current_user: CurrentUser,
    session_id: CurrentSessionId,
    mfa: MfaSvc,
) -> Any:
    """Remove TOTP after proving the current password and an unused second factor."""
    await enforce_auth_limit(request, surface="auth_mfa_manage", identifier=str(current_user.id))
    user = await mfa.disable(
        current_user, session_id, body.password.get_secret_value(), body.code.get_secret_value()
    )
    tokens = await mfa.tokens(
        user,
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("User-Agent"),
        method="password",
    )
    if getattr(request.state, "cookie_authenticated", False):
        return browser_session_response(tokens)
    return tokens


@router.post("/verify", response_model=MagicLinkToken, responses=COOKIE_RESPONSE)
async def verify(
    request: Request,
    response: Response,
    body: MfaVerify,
    mfa: MfaSvc,
    branding: DeploymentSettingsSvc,
    browser: BrowserSessionMode,
) -> Any:
    """Complete the second factor and spend the pending sign-in exactly once."""
    await enforce_auth_limit(request, surface="auth_mfa_verify")
    await branding.require_password_sign_in()
    proof = await mfa.read_sign_in(body.challenge)
    await enforce_auth_limit(
        request, surface="auth_mfa_verify_account", identifier=str(proof.user_id)
    )
    user = await mfa.finish_sign_in(body.challenge, proof, body.code.get_secret_value())
    tokens = await mfa.tokens(
        user,
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("User-Agent"),
        proved_email=proof.proved_email if proof.proved_email == user.email else None,
        mfa_method="totp",
        method=proof.sign_in_method,
    )
    if browser:
        return browser_session_response(tokens)
    response.headers["Cache-Control"] = "no-store"
    return MagicLinkToken(
        **tokens.model_dump(), return_to=proof.return_to, password_cleared=proof.password_cleared
    )
