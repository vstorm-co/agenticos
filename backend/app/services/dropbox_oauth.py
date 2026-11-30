"""Dropbox's OAuth token endpoint: the refresh token's exchange for an access token.

A flat module with no database and an injectable transport. Each call makes exactly
one request; retrying is the caller's choice, because a sync job retries and an
interactive caller does not.

The hosts are fixed. The app key, the app secret and the refresh token go to the
token endpoint and nowhere else, and nothing a Dropbox answer says is copied into
an exception: `DropboxTokenRefused.code` is a tag that matched a fixed shape, never
the endpoint's prose (`error_description`), which can quote what was sent.
"""

import asyncio
import logging
import re
from dataclasses import dataclass
from enum import StrEnum

import httpx
from pydantic import BaseModel, Field, SecretStr, ValidationError

from app.core.exceptions import ExternalServiceError
from app.core.secret_kinds import DropboxAppSecret

logger = logging.getLogger(__name__)

AUTHORIZE_URL = "https://www.dropbox.com/oauth2/authorize"
TOKEN_URL = "https://api.dropboxapi.com/oauth2/token"
SCOPES = ("files.metadata.read", "files.content.read", "account_info.read")
REVOKE_URL = "https://api.dropboxapi.com/2/auth/token/revoke"
RETIRE_TIMEOUT_SECONDS = 15
_TIMEOUT = httpx.Timeout(30.0)
_TRANSIENT = frozenset({429, 500, 502, 503, 504})
_ERROR_CODE = re.compile(r"^[a-z_]{1,64}$")


class DropboxTokenRefused(Exception):
    """The token endpoint refused the request (HTTP 400 or 401).

    `code` is what Dropbox named - `invalid_grant` for a revoked or unknown refresh
    token, `invalid_client` for a wrong app key or secret - or `HTTP <status>` when
    it named nothing of a recognisable shape.
    """

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class DropboxUnavailable(Exception):
    """The token endpoint could not answer now: throttled, failing, or unreachable.

    `retry_after` is the seconds Dropbox asked to wait, uncapped, when it said.
    """

    def __init__(self, retry_after: float | None = None) -> None:
        super().__init__("Dropbox is unavailable")
        self.retry_after = retry_after


@dataclass(frozen=True)
class Grant:
    """What an authorization code was exchanged for: the refresh token and the account.

    The exchange's access token is dropped. `refresh_token` is `None` when Dropbox
    returned none, which the caller refuses; `account_id` is `None` when Dropbox
    named no account.
    """

    refresh_token: SecretStr | None
    account_id: str | None


@dataclass(frozen=True)
class AccessToken:
    """A short-lived access token and how long Dropbox says it lasts, in seconds."""

    value: SecretStr
    expires_in: int


class _TokenAnswer(BaseModel):
    access_token: SecretStr
    expires_in: int


class _ExchangeAnswer(BaseModel):
    refresh_token: SecretStr | None = None
    account_id: str | None = Field(default=None, pattern=r"^dbid:[A-Za-z0-9_-]{1,128}$")


def _refusal_code(response: httpx.Response) -> str:
    """The `error` the token endpoint named, cut at the first `:`, or `HTTP <status>`.

    `invalid_client` arrives as `invalid_client: <prose>`; only the tag is kept.
    """
    try:
        body = response.json()
    except ValueError:
        body = None
    error = body.get("error") if isinstance(body, dict) else None
    if isinstance(error, dict):
        # The revoke endpoint nests it: {"error": {".tag": "invalid_access_token"}}.
        error = error.get(".tag")
    code = error.split(":", 1)[0].strip() if isinstance(error, str) else ""
    return code if _ERROR_CODE.fullmatch(code) else f"HTTP {response.status_code}"


class PreviousAuthorization(StrEnum):
    """What became of the authorization a vault change replaced."""

    REVOKED = "revoked"
    NOT_REVOKED = "not_revoked"
    KEPT = "kept"


class DropboxOAuth:
    """A client for Dropbox's token endpoint.

    `transport` replaces the network for a test.
    """

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._client = httpx.AsyncClient(
            timeout=_TIMEOUT, follow_redirects=False, transport=transport
        )

    async def _post_token(
        self, form: dict[str, str], *, doing: str, refused: str
    ) -> httpx.Response:
        """One request to the token endpoint; anything but a 200 is raised, tagged only.

        Raises:
            DropboxTokenRefused: HTTP 400 or 401; `code` is a tag, never Dropbox's prose.
            DropboxUnavailable: throttled, a server error, or not reachable.
            ExternalServiceError: any other status.
        """
        try:
            response = await self._client.post(TOKEN_URL, data=form)
        except httpx.TransportError:
            raise DropboxUnavailable from None
        status = response.status_code
        if status in (400, 401):
            logger.warning(
                "Dropbox refused %s (HTTP %d, request %s)",
                refused,
                status,
                response.headers.get("x-dropbox-request-id"),
            )
            raise DropboxTokenRefused(_refusal_code(response))
        if status in _TRANSIENT:
            header = (response.headers.get("retry-after") or "").strip()
            raise DropboxUnavailable(float(header) if header.isdigit() else None)
        if status != 200:
            raise ExternalServiceError(
                message=f"Dropbox answered HTTP {status} when {doing}.",
                details={"status": status},
            )
        return response

    async def refresh(
        self, app_key: str, app_secret: SecretStr, refresh_token: SecretStr
    ) -> AccessToken:
        """Exchange a refresh token for an access token.

        Raises:
            DropboxTokenRefused: Dropbox refused the app or the refresh token.
            DropboxUnavailable: throttled, a server error, or not reachable.
            ExternalServiceError: any other answer, or one with no usable token.
        """
        response = await self._post_token(
            {
                "grant_type": "refresh_token",
                "refresh_token": refresh_token.get_secret_value(),
                "client_id": app_key,
                "client_secret": app_secret.get_secret_value(),
            },
            doing="the app signed in",
            refused="a token refresh",
        )
        try:
            answer = _TokenAnswer.model_validate_json(response.content)
        except ValidationError:
            # The validation error would quote the answer, and the answer is the token.
            raise ExternalServiceError(
                message="Dropbox answered the sign-in with no usable token."
            ) from None
        return AccessToken(value=answer.access_token, expires_in=answer.expires_in)

    async def exchange_code(
        self,
        *,
        app_key: str,
        app_secret: SecretStr,
        code: str,
        code_verifier: str,
        redirect_uri: str,
    ) -> Grant:
        """Exchange an authorization code for the refresh token it grants.

        The code is single use and bound to `redirect_uri`; the PKCE verifier and the
        app secret go together, and Dropbox accepts both.

        Raises:
            DropboxTokenRefused: Dropbox refused the code (`invalid_grant` when it
                expired or was used) or the app (`invalid_client`).
            DropboxUnavailable: throttled, a server error, or not reachable.
            ExternalServiceError: any other answer, or one that is not a grant.
        """
        response = await self._post_token(
            {
                "grant_type": "authorization_code",
                "code": code,
                "client_id": app_key,
                "client_secret": app_secret.get_secret_value(),
                "code_verifier": code_verifier,
                "redirect_uri": redirect_uri,
            },
            doing="the authorization was finished",
            refused="an authorization code",
        )
        try:
            answer = _ExchangeAnswer.model_validate_json(response.content)
        except ValidationError:
            # The validation error would quote the answer, and the answer is the token.
            raise ExternalServiceError(
                message="Dropbox answered the authorization with no usable grant."
            ) from None
        return Grant(refresh_token=answer.refresh_token, account_id=answer.account_id)

    async def revoke(self, access_token: SecretStr) -> None:
        """End the refresh-token lineage the access token belongs to, and no other.

        Raises:
            DropboxTokenRefused: Dropbox did not accept the access token.
            DropboxUnavailable: throttled, a server error, or not reachable.
            ExternalServiceError: any other answer.
        """
        try:
            response = await self._client.post(
                REVOKE_URL,
                headers={"Authorization": f"Bearer {access_token.get_secret_value()}"},
            )
        except httpx.TransportError:
            raise DropboxUnavailable from None
        status = response.status_code
        if status == 200:
            return
        if status in (400, 401):
            logger.warning(
                "Dropbox refused a token revocation (HTTP %d, request %s)",
                status,
                response.headers.get("x-dropbox-request-id"),
            )
            raise DropboxTokenRefused(_refusal_code(response))
        if status in _TRANSIENT:
            header = (response.headers.get("retry-after") or "").strip()
            raise DropboxUnavailable(float(header) if header.isdigit() else None)
        raise ExternalServiceError(
            message=f"Dropbox answered HTTP {status} when an authorization was revoked.",
            details={"status": status},
        )

    async def aclose(self) -> None:
        """Release the HTTP client."""
        await self._client.aclose()


_REFUSALS = (DropboxTokenRefused, DropboxUnavailable, ExternalServiceError)


async def _retire(oauth: DropboxOAuth, previous: DropboxAppSecret) -> PreviousAuthorization:
    try:
        token = await oauth.refresh(previous.app_key, previous.app_secret, previous.refresh_token)
    except DropboxTokenRefused as refused:
        # An already revoked refresh token has nothing left to end.
        return (
            PreviousAuthorization.REVOKED
            if refused.code == "invalid_grant"
            else PreviousAuthorization.NOT_REVOKED
        )
    except DropboxUnavailable, ExternalServiceError:
        logger.warning("Dropbox could not be asked for the earlier access token")
        return PreviousAuthorization.NOT_REVOKED
    try:
        await oauth.revoke(token.value)
    except _REFUSALS:
        logger.warning("Dropbox did not revoke the earlier authorization")
        return PreviousAuthorization.NOT_REVOKED
    return PreviousAuthorization.REVOKED


async def retire_authorization(
    oauth: DropboxOAuth,
    previous: DropboxAppSecret,
    *,
    shared: bool,
) -> PreviousAuthorization:
    """Revoke the refresh-token lineage a vault change replaces, if that is safe.

    Best effort inside a 15 second bound, and it never raises for anything Dropbox
    does: the vault operation goes ahead whatever the outcome. `shared` says another
    credential holds the same token, so revoking would break it. Otherwise the
    old lineage is revoked whether or not what replaces it works: a credential that
    is changed to something wrong must not leave the earlier access alive at Dropbox.
    Messages and logs carry no token and no text from Dropbox.
    """
    if shared:
        return PreviousAuthorization.KEPT
    try:
        async with asyncio.timeout(RETIRE_TIMEOUT_SECONDS):
            return await _retire(oauth, previous)
    except TimeoutError:
        logger.warning("Revoking the earlier Dropbox authorization timed out")
        return PreviousAuthorization.NOT_REVOKED
