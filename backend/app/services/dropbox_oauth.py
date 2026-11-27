"""Dropbox's OAuth token endpoint: the refresh token's exchange for an access token.

A flat module with no database and an injectable transport. Each call makes exactly
one request; retrying is the caller's choice, because a sync job retries and an
interactive caller does not.

The hosts are fixed. The app key, the app secret and the refresh token go to the
token endpoint and nowhere else, and nothing a Dropbox answer says is copied into
an exception: `DropboxTokenRefused.code` is a tag that matched a fixed shape, never
the endpoint's prose (`error_description`), which can quote what was sent.
"""

import logging
import re
from dataclasses import dataclass

import httpx
from pydantic import BaseModel, SecretStr, ValidationError

from app.core.exceptions import ExternalServiceError

logger = logging.getLogger(__name__)

TOKEN_URL = "https://api.dropboxapi.com/oauth2/token"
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
class AccessToken:
    """A short-lived access token and how long Dropbox says it lasts, in seconds."""

    value: SecretStr
    expires_in: int


class _TokenAnswer(BaseModel):
    access_token: SecretStr
    expires_in: int


def _refusal_code(response: httpx.Response) -> str:
    """The `error` the token endpoint named, cut at the first `:`, or `HTTP <status>`.

    `invalid_client` arrives as `invalid_client: <prose>`; only the tag is kept.
    """
    try:
        body = response.json()
    except ValueError:
        body = None
    error = body.get("error") if isinstance(body, dict) else None
    code = error.split(":", 1)[0].strip() if isinstance(error, str) else ""
    return code if _ERROR_CODE.fullmatch(code) else f"HTTP {response.status_code}"


class DropboxOAuth:
    """A client for Dropbox's token endpoint.

    `transport` replaces the network for a test.
    """

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._client = httpx.AsyncClient(
            timeout=_TIMEOUT, follow_redirects=False, transport=transport
        )

    async def refresh(
        self, app_key: str, app_secret: SecretStr, refresh_token: SecretStr
    ) -> AccessToken:
        """Exchange a refresh token for an access token.

        Raises:
            DropboxTokenRefused: Dropbox refused the app or the refresh token.
            DropboxUnavailable: throttled, a server error, or not reachable.
            ExternalServiceError: any other answer, or one with no usable token.
        """
        try:
            response = await self._client.post(
                TOKEN_URL,
                data={
                    "grant_type": "refresh_token",
                    "refresh_token": refresh_token.get_secret_value(),
                    "client_id": app_key,
                    "client_secret": app_secret.get_secret_value(),
                },
            )
        except httpx.TransportError:
            raise DropboxUnavailable from None
        status = response.status_code
        if status in (400, 401):
            logger.warning(
                "Dropbox refused a token refresh (HTTP %d, request %s)",
                status,
                response.headers.get("x-dropbox-request-id"),
            )
            raise DropboxTokenRefused(_refusal_code(response))
        if status in _TRANSIENT:
            header = (response.headers.get("retry-after") or "").strip()
            raise DropboxUnavailable(float(header) if header.isdigit() else None)
        if status != 200:
            raise ExternalServiceError(
                message=f"Dropbox answered HTTP {status} when the app signed in.",
                details={"status": status},
            )
        try:
            answer = _TokenAnswer.model_validate_json(response.content)
        except ValidationError:
            # The validation error would quote the answer, and the answer is the token.
            raise ExternalServiceError(
                message="Dropbox answered the sign-in with no usable token."
            ) from None
        return AccessToken(value=answer.access_token, expires_in=answer.expires_in)

    async def aclose(self) -> None:
        """Release the HTTP client."""
        await self._client.aclose()
