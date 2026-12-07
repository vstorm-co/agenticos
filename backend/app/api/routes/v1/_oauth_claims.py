"""Where a provider actually keeps the claims this sign-in needs.

Authlib parses the ID token into `token["userinfo"]` when `openid` is in scope,
and for Google that is the whole story. It is not the whole story in general: an
OIDC provider is entitled to keep `email` and `email_verified` at its UserInfo
endpoint and put neither in the ID token, and a callback reading only the parsed
token rejects such a provider for supplying nothing - having been given a valid,
verified identity one request away.

So the ID token's claims are used when they are sufficient, and the discovered
UserInfo endpoint is asked when they are not. Asked *second* rather than always:
it is a network round trip per sign-in, and the providers that need it are the
minority.
"""

import logging
from collections.abc import Mapping
from typing import Any

from app.core.exceptions import AuthenticationError
from app.services.sign_in_identity import github_claims

logger = logging.getLogger(__name__)

#: What has to be present before the UserInfo endpoint can be skipped.
_SUFFICIENT = ("sub", "email")


def verify_authentication_context(token: Mapping[str, object], required: list[str]) -> str | None:
    """Return the subject of the verified ID token that proves the required context."""
    if not required:
        return None
    parsed = token.get("userinfo")
    if token.get("id_token") and isinstance(parsed, Mapping):
        acr, subject = parsed.get("acr"), parsed.get("sub")
        if isinstance(acr, str) and acr in required and isinstance(subject, str) and subject:
            return subject
    raise AuthenticationError(
        message="Your identity provider did not confirm the required multi-factor authentication."
    )


def require_matching_subject(verified_subject: str | None, identity_subject: str) -> None:
    if verified_subject is not None and verified_subject != identity_subject:
        raise AuthenticationError(
            message="Your identity provider returned inconsistent account details."
        )


async def claims_for(client: Any, token: dict[str, Any], *, provider: str) -> dict[str, Any] | None:
    """The claims to judge this sign-in on, from the ID token or UserInfo.

    Args:
        client: The authlib client the round trip was made with.
        token: What `authorize_access_token` returned.
        provider: `google`, `github` or `oidc`. Groups and the username are read only
            from the deployment's own provider, so only its sign-in fetches
            UserInfo for them.

    Returns:
        The merged claims, or None where neither source produced any. UserInfo is
        merged *over* the ID token: where both carry a claim, the endpoint the
        provider directs profile reads at is the one that is current.
    """
    if provider == "github":
        return await github_claims(token.get("access_token"))
    parsed: dict[str, Any] = dict(token.get("userinfo") or {})
    if (
        all(parsed.get(name) for name in _SUFFICIENT)
        and _says_verified(parsed)
        and _has_groups_if_read(parsed, provider)
        and _has_username_if_read(parsed, provider)
    ):
        return parsed

    try:
        fetched = await client.userinfo(token=token)
    except Exception as exc:
        logger.warning("oauth_userinfo_fetch_failed", exc_info=True)
        # Where the deployment reads groups and only UserInfo could have said
        # which, the claims in hand do not say "no groups" - they say nothing.
        # Signing in on them would strip every membership the directory gave
        # the person, so the sign-in is refused for them to try again.
        if not _has_groups_if_read(parsed, provider):
            raise AuthenticationError(
                message="Your groups could not be read from the identity provider. Try again."
            ) from exc
        # Otherwise not fatal on its own: the ID token may still carry enough,
        # and the caller refuses on the claims rather than on the fetch.
        return parsed or None
    return {**parsed, **dict(fetched or {})} or None


def _says_verified(claims: dict[str, Any]) -> bool:
    """Whether some verification claim is present at all - not whether it is true.

    A present `email_verified: false` is an answer, and fetching UserInfo would
    not change it. An absent one is the case worth a round trip.
    """
    from app.core.oauth import verification_claim_names

    return any(name in claims for name in verification_claim_names())


def _has_groups_if_read(claims: dict[str, Any], provider: str) -> bool:
    """Whether the groups claim is here, where the deployment reads one.

    A provider may keep group membership at UserInfo only - Okta's org
    authorization server does unless the claim is added to the ID token - and a
    token without it would read as "in no groups", removing every membership the
    directory gave the person. So its absence is worth the round trip too.
    """
    from app.core.config import settings

    return (
        provider != "oidc" or not settings.OIDC_GROUPS_CLAIM or settings.OIDC_GROUPS_CLAIM in claims
    )


def _has_username_if_read(claims: dict[str, Any], provider: str) -> bool:
    """Whether `preferred_username` is here, where Matrix links by it (#3736).

    Keycloak can keep it at UserInfo only ("Add to ID token" off), and a token
    without it would leave the person unlinkable however often they sign in.
    Unlike groups, a fetch that fails costs nothing: a missing claim leaves the
    name the account holds as it was.
    """
    from app.core.config import settings

    return (
        provider != "oidc" or not settings.MATRIX_OIDC_HOMESERVERS or "preferred_username" in claims
    )
