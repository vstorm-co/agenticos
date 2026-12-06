"""Signing somebody in through an identity provider.

One pair of routes for every provider, because the flow is one flow: OpenID
Connect's authorization-code exchange, ending in a single-use code the frontend
swaps for the token pair. `google` and a deployment's own `oidc` differ in their
discovery document and in nothing this module does (#1419).
"""

import logging
import secrets
from typing import Any
from urllib.parse import urlencode
from uuid import uuid4

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse

from app.api.deps import (
    DirectorySyncSvc,
    InvitationStagingSvc,
    MfaSvc,
    OAuthExchangeSvc,
    SessionSvc,
    UserSvc,
)
from app.api.routes.v1._oauth_claims import (
    claims_for,
    require_matching_subject,
    verify_authentication_context,
)
from app.core.config import settings
from app.core.exceptions import AppException, AuthenticationError
from app.core.oauth import (
    groups_claim,
    identity_key,
    redirect_uri_for,
    refusal_reason,
    required_authentication_contexts,
    sign_in_client,
    username_claim,
    verification_claim_names,
    verified_identity,
)
from app.core.security import create_access_token, create_refresh_token
from app.schemas.token import OAuthExchangeRequest, SignInToken
from app.services.mfa import require_external_sign_in
from app.services.oauth_exchange import native_code_challenge

logger = logging.getLogger(__name__)

router = APIRouter()


#: Which client started each pending sign-in, while the caller is away at the
#: provider - keyed by that attempt's OAuth `state`.
#:
#: The same session cookie as the invitation below, and for the same reason: the
#: callback has to know where to send the result, and a query parameter on the
#: *return* would let anybody who can reach the callback choose the redirect.
#: An attempt absent from here is the console in a browser, which is every flow
#: but the desktop's.
#:
#: **Keyed by state, not one value for the session.** One browser can have two
#: sign-ins in flight - a desktop one it started and an ordinary one somebody
#: began in the same browser afterwards - and a single marker meant the second
#: start erased the first, or the first callback consumed it. Either way one
#: result went to the wrong place despite both attempts holding a valid, separate
#: state. The state is what tells them apart, so the state is the key (#1532).
_CLIENT_KEY = "oauth_clients"
_DESKTOP = "desktop"

#: How many pending attempts one session may hold markers for.
#:
#: A browser that starts sign-ins and abandons them would otherwise grow the
#: session cookie without bound; oldest goes first, which for an abandoned flow
#: is the right one to lose.
_MAX_PENDING = 4


# routes-helper: session bookkeeping over this module's own keys, which are
# private to these handlers. A service would have to be handed the request to
# read them, which is the coupling the rule exists to prevent.
def _remember_client(
    request: Request, state: str, *, client: str | None, nonce: str | None
) -> None:
    """Record that this attempt was started by the desktop shell, and by which one."""
    native_code_challenge(client, nonce)
    pending = dict(request.session.get(_CLIENT_KEY) or {})
    if client == _DESKTOP:
        pending[state] = {"client": _DESKTOP, "nonce": nonce or ""}
    while len(pending) > _MAX_PENDING:
        pending.pop(next(iter(pending)))
    if pending:
        request.session[_CLIENT_KEY] = pending
    else:
        request.session.pop(_CLIENT_KEY, None)


# routes-helper: the other half of the two lines above, for the same reason.
def _return_url(request: Request, code: str) -> str:
    """Where the browser goes with the single-use code.

    The console for an ordinary sign-in, and the desktop shell's deep link for
    one the shell started - which is what makes the system-browser handoff work
    at all: the browser that completed the flow is not the one the app is in, so
    the result has to cross back to it by a route the operating system routes
    (#1532). The scheme is the deployment's setting, never the caller's.

    The attempt is identified by the `state` the provider echoed, which authlib
    has already validated against this session by the time this runs - so the
    marker read here belongs to the flow that completed and to no other one the
    same browser may have in flight.

    The desktop's own nonce rides back with the code. It is not a credential and
    it decides nothing here; it is what lets the shell refuse a deep link it did
    not ask for, since any local process can invoke a custom scheme.
    """
    pending = dict(request.session.get(_CLIENT_KEY) or {})
    started = pending.pop(request.query_params.get("state") or "", None)
    if pending:
        request.session[_CLIENT_KEY] = pending
    else:
        request.session.pop(_CLIENT_KEY, None)
    if isinstance(started, dict) and started.get("client") == _DESKTOP:
        params = urlencode({"code": code, "desktop_nonce": started.get("nonce") or ""})
        return f"{settings.DESKTOP_DEEP_LINK_SCHEME}://auth/callback?{params}"
    return f"{settings.FRONTEND_URL.rstrip('/')}/auth/callback?{urlencode({'code': code})}"


#: Where an invitation token waits while the caller is away at the provider.
#:
#: The session cookie authlib already uses for its own CSRF `state`, because the
#: token has to survive a round trip this app does not control and must not travel
#: back through a query string somebody can hand to a third party. Holding the
#: token *is* the proof an invitation admits an address nothing else recognises, so
#: it is kept where only this browser can produce it.
_INVITATION_KEY = "oauth_invitation_token"


@router.get("/{provider}/login", response_model=None)
async def provider_login(
    provider: str,
    request: Request,
    staging: InvitationStagingSvc,
    invitation_handle: str | None = None,
    client: str | None = None,
    desktop_nonce: str | None = None,
):
    """Send the browser to `provider` to sign in.

    `client=desktop` says the desktop shell started this, so the callback returns
    through the shell's deep link rather than the console's URL. Recorded in the
    session here rather than read off the return, because the callback builds a
    redirect out of it (#1532).

    `invitation_handle` names the invitation a signed-out invitee staged before the
    sign-in detour (#1414). It is peeked - not consumed - into the token the callback
    needs for admission, so the raw token never rides this query and the same handle
    still closes the acceptance afterwards. Without it an `invite_only` deployment
    refused the provider button for exactly the invitations that need it: a link
    constraining neither an address nor a domain is invisible to the address-based
    fallback, so the same person could register with a password and not with the
    provider offered beside it.
    """
    # Named for the provider, because `client` is the query parameter saying
    # which of *our* clients started this - the console or the desktop shell.
    provider_client = sign_in_client(provider)
    token = await staging.peek(invitation_handle) if invitation_handle else None
    if token:
        request.session[_INVITATION_KEY] = token
    else:
        request.session.pop(_INVITATION_KEY, None)
    # `?client=desktop` is recorded here and read at the callback, never taken
    # from the return: the callback builds a redirect out of it, and a value a
    # caller could hand it on the way back is an open redirect.
    #
    # The state is generated here rather than left to authlib, because the marker
    # is filed under it - a session-wide marker is the one two concurrent
    # sign-ins in one browser would hand to each other.
    state = secrets.token_urlsafe(32)
    _remember_client(request, state, client=client, nonce=desktop_nonce)
    contexts = required_authentication_contexts(provider)
    if contexts:
        return await provider_client.authorize_redirect(
            request, redirect_uri_for(provider), state=state, acr_values=" ".join(contexts)
        )
    return await provider_client.authorize_redirect(
        request, redirect_uri_for(provider), state=state
    )


@router.get("/{provider}/callback", response_model=None)
async def provider_callback(
    provider: str,
    request: Request,
    user_service: UserSvc,
    exchange_service: OAuthExchangeSvc,
    session_service: SessionSvc,
    mfa: MfaSvc,
    directory_sync: DirectorySyncSvc,
):
    """Finish the round trip and hand the frontend a code for its tokens.

    For the generic provider with `OIDC_GROUPS_CLAIM` set, the groups in the
    token are applied to the person's directory-managed memberships, exactly as
    a directory sign-in applies its own (#1773).
    """
    client = sign_in_client(provider)
    frontend = settings.FRONTEND_URL.rstrip("/")
    try:
        token = await client.authorize_access_token(request)
        mfa_subject = verify_authentication_context(
            token, required_authentication_contexts(provider)
        )
        claims = await claims_for(client, token, provider=provider)
        identity = verified_identity(claims)

        if identity is None:
            # One sentence for three refusals - no subject, no address, an
            # address the provider has not verified. Which one it was goes to
            # the log: a redirect a stranger can read is not the place to say
            # that an address exists at this provider but is unconfirmed. The
            # claim names, never their values, show an operator which claim
            # the provider has not been configured to send.
            logger.warning(
                "oauth_callback_claims_rejected",
                extra={
                    "provider": provider,
                    "reason": refusal_reason(claims),
                    "claim_names": sorted(claims or {}),
                    "verification_claims": list(verification_claim_names()),
                },
            )
            params = urlencode({"error": "That account cannot be used to sign in here."})
            return RedirectResponse(url=f"{frontend}/login?{params}")

        subject, email, full_name = identity
        require_matching_subject(mfa_subject, subject)
        # Google reports no groups, and only the deployment's own provider is
        # trusted to say which of its groups somebody is in.
        groups = groups_claim(claims) if provider == "oidc" else None

        # Taken off the session rather than read: an invitation is consumed by the
        # attempt it was started for, so a token left behind cannot admit a second,
        # unrelated sign-in from the same browser.
        account = await user_service.get_or_create_oauth_account(
            provider=provider,
            # Namespaced by issuer for the generic provider: an OIDC `sub` is
            # unique within its issuer and nowhere else, and this match happens
            # before the address is ever compared.
            provider_id=identity_key(provider, subject),
            email=email,
            full_name=full_name,
            invitation_token=request.session.pop(_INVITATION_KEY, None),
            admitted_by_directory=groups is not None and await directory_sync.admits(groups),
        )
        user = account.user
        # A deactivated account is refused before anything is written for it:
        # it can still authenticate at its provider, and must not keep
        # reshaping memberships from there.
        if not user.is_active:
            logger.warning("oauth_callback_account_disabled", extra={"user_id": str(user.id)})
            params = urlencode({"error": "User account is disabled"})
            return RedirectResponse(url=f"{frontend}/login?{params}")
        user = await mfa.lock_sign_in(user)
        require_external_sign_in(user, verified_mfa=mfa_subject is not None)
        # Before the group sync: that audits, taking the organization's audit
        # chain, and nothing may lock a row for this person after it (#1763).
        username = username_claim(claims) if provider == "oidc" else None
        if username is not None:
            await user_service.record_oidc_username(user, username)
        if groups is not None:
            await directory_sync.apply(user.id, groups, provider=provider)

        refresh_token = create_refresh_token(
            subject=str(user.id), credential_version=user.credential_version
        )

        # An OAuth sign-in is an ordinary session, so the access token names its
        # session row in `sid` - otherwise signing out everywhere could not revoke
        # it, the way it could not for any login before #1501. The id is chosen up
        # front so the row can be written *after* the code is issued: a failure
        # handing out the code then leaves no phantom session behind.
        session_id = uuid4()
        access_token = create_access_token(subject=str(user.id), sid=str(session_id))

        # A single-use code, not the tokens: a token in the redirect URL reaches
        # the address bar, the server access log, and the `Referer` of the next
        # same-origin request, and the refresh token is good for a week (#14).
        started = (request.session.get(_CLIENT_KEY) or {}).get(
            request.query_params.get("state") or "", {}
        )
        code = await exchange_service.issue(
            access_token=access_token,
            refresh_token=refresh_token,
            code_challenge=native_code_challenge(started.get("client"), started.get("nonce")),
            is_new_user=account.is_new_user,
        )
        await session_service.create_session(
            user_id=user.id,
            refresh_token=refresh_token,
            ip_address=request.client.host if request.client else None,
            user_agent=request.headers.get("User-Agent"),
            session_id=session_id,
            proved_email=email,
            mfa_method="oidc" if mfa_subject is not None else None,
            signed_in=True,
            method="provider",
        )
        if mfa_subject is not None:
            await user_service.record_oidc_mfa(user)
        return RedirectResponse(url=_return_url(request, code))

    except AppException as exc:
        # A refusal this repository wrote, and the sign-up policy is the one that
        # matters: an `invite_only` or domain-limited deployment must turn an OIDC
        # sign-in away exactly as it turns the registration form away, or closing
        # sign-up closes nothing. Its sentence was written for the person reading
        # it, so it is carried to the login page rather than flattened into
        # "Sign-in failed" beside every timeout and misconfiguration.
        logger.warning("oauth_callback_refused", extra={"provider": provider})
        params = urlencode({"error": exc.message})
        return RedirectResponse(url=f"{frontend}/login?{params}")
    except Exception:
        logger.exception("oauth_callback_failed", extra={"provider": provider})
        params = urlencode({"error": "Sign-in failed. Please try again."})
        return RedirectResponse(url=f"{frontend}/login?{params}")


@router.post("/exchange", response_model=SignInToken)
async def exchange_code(body: OAuthExchangeRequest, exchange_service: OAuthExchangeSvc) -> Any:
    """Swap a single-use OAuth code for its token pair, server to server."""
    tokens = await exchange_service.redeem(body.code, code_verifier=body.code_verifier)
    if tokens is None:
        raise AuthenticationError(message="Invalid or expired exchange code")
    return tokens
