"""Who may talk to a Google Chat app, and how the app talks back.

**Inbound.** A Chat app configured with an *HTTP endpoint URL* authentication
audience receives every event with a Google-signed OpenID Connect ID token in
its `Authorization` header. An event is believed only once that token checks
out: an RS256 signature against a key Google publishes, the issuer
`accounts.google.com`, an audience that is *this* bot's own endpoint URL, a
lifetime that has not run out, and an `email` claim that is Chat's own service
account, verified. The audience is what binds a token to one bot: a genuine
token Google minted for another app's endpoint does not open this one.

The *project number* audience signs differently - a self-signed JWT from
Chat's service account with no endpoint in it - and is not accepted; the
console tells the operator which option to choose.

**Outbound.** The app answers by calling the Chat API as its own service
account: a JWT assertion signed with the account's private key, exchanged at
Google's token endpoint for an access token with the `chat.bot` scope.

No SDK. `google-auth` signs over `requests`, which would block the event loop,
and the whole protocol is a JWT check, a JWT signature and a handful of JSON
calls.
"""

import asyncio
import json
import logging
import time
from dataclasses import dataclass
from typing import Any

import httpx
import jwt

logger = logging.getLogger(__name__)

GOOGLE_ISSUERS = ("https://accounts.google.com", "accounts.google.com")
GOOGLE_CERTS_URL = "https://www.googleapis.com/oauth2/v3/certs"
CHAT_ISSUER_EMAIL = "chat@system.gserviceaccount.com"
TOKEN_URL = "https://oauth2.googleapis.com/token"
CHAT_BOT_SCOPE = "https://www.googleapis.com/auth/chat.bot"
CLOCK_SKEW_SECONDS = 300

KEYS_TTL_SECONDS = 6 * 3600
"""How long Google's published keys are trusted before they are fetched again.

Google rotates them over days and announces each a while before it signs with
it. An unknown `kid` refetches sooner, at most once per `MISS_COOLDOWN_SECONDS`.
"""

MISS_COOLDOWN_SECONDS = 300
"""The least time between two refetches an unknown `kid` causes.

The `kid` is read before the signature is checked, so anybody who knows a bot's
endpoint can name a fresh one on every request; without a floor each would cost
a call to Google.
"""


REFUSALS = frozenset(
    {
        "no bearer token",
        "a malformed token",
        "a token not signed with RS256 by a named key",
        "Google's signing keys could not be read",
        "a token signed with a key Google does not publish",
        "a token issued for another endpoint",
        "a token from an issuer this bot does not trust",
        "an expired token",
        "a token whose signature does not verify",
        "a token not issued to Google Chat",
    }
)
"""Every reason a request is refused, fixed here so a log can name one safely."""


class GoogleChatAuthError(Exception):
    """An inbound request this bot must not believe. The message says which check failed."""


@dataclass(frozen=True)
class GoogleChatCredentials:
    """A Chat app's service account: who it signs in as, and the key it signs with.

    Carried through the channel layer as the bot's "token" - one string, like
    every other platform's. Built from the key file the operator downloads from
    the Google Cloud console; only the fields signing needs are kept.
    """

    client_email: str
    private_key: str
    private_key_id: str | None = None

    def encode(self) -> str:
        return json.dumps(
            {
                "client_email": self.client_email,
                "private_key": self.private_key,
                "private_key_id": self.private_key_id,
            }
        )

    @classmethod
    def decode(cls, token: str) -> GoogleChatCredentials:
        """Read a service account key file, or what `encode` wrote.

        Raises:
            ValueError: If the text is not a service account key - not JSON, a
                key of another type, or one missing its address or private key.
        """
        try:
            data = json.loads(token)
        except ValueError as exc:
            raise ValueError("A Google Chat bot's token is its service account's JSON key") from exc
        if not isinstance(data, dict):
            data = {}
        kind = data.get("type")
        if kind is not None and kind != "service_account":
            raise ValueError("The key is not a service account key")
        email, key = data.get("client_email"), data.get("private_key")
        if not isinstance(email, str) or not email or not isinstance(key, str):
            raise ValueError("The service account key has no client_email or private_key")
        if "PRIVATE KEY-----" not in key:
            raise ValueError("The service account key's private_key is not a PEM key")
        key_id = data.get("private_key_id")
        return cls(
            client_email=email,
            private_key=key,
            private_key_id=key_id if isinstance(key_id, str) and key_id else None,
        )


class _GoogleKeys:
    """Google's published OIDC signing keys, fetched lazily and refetched on a miss."""

    def __init__(self) -> None:
        self._keys: dict[str, dict[str, Any]] = {}
        self._fetched_at = float("-inf")
        self._lock = asyncio.Lock()

    async def key(self, kid: str, client: httpx.AsyncClient) -> dict[str, Any] | None:
        if kid in self._keys and time.monotonic() - self._fetched_at < KEYS_TTL_SECONDS:
            return self._keys[kid]
        async with self._lock:
            age = time.monotonic() - self._fetched_at
            if age >= KEYS_TTL_SECONDS or (kid not in self._keys and age >= MISS_COOLDOWN_SECONDS):
                body = (await client.get(GOOGLE_CERTS_URL)).raise_for_status().json()
                self._keys = {key["kid"]: key for key in body.get("keys", []) if "kid" in key}
                self._fetched_at = time.monotonic()
        return self._keys.get(kid)


class GoogleChatAuth:
    """Verifies inbound Chat event tokens and mints outbound access tokens."""

    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client
        self._keys = _GoogleKeys()
        self._tokens: dict[str, tuple[str, float]] = {}
        self._token_lock = asyncio.Lock()

    async def verify(self, authorization: str | None, *, audience: str) -> dict[str, Any]:
        """The token's claims, if Google Chat issued it for this bot's endpoint.

        Raises:
            GoogleChatAuthError: Naming the first check that failed - a missing
                or malformed header, an unknown key, a bad signature, the wrong
                issuer, audience, time or sender. The route answers 401 and logs which.
        """
        if not authorization or not authorization.startswith("Bearer "):
            raise GoogleChatAuthError("no bearer token")
        token = authorization.removeprefix("Bearer ").strip()
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise GoogleChatAuthError("a malformed token") from exc
        if header.get("alg") != "RS256" or not header.get("kid"):
            raise GoogleChatAuthError("a token not signed with RS256 by a named key")
        try:
            jwk = await self._keys.key(str(header["kid"]), self._client)
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            raise GoogleChatAuthError("Google's signing keys could not be read") from exc
        if jwk is None:
            raise GoogleChatAuthError("a token signed with a key Google does not publish")
        try:
            claims: dict[str, Any] = jwt.decode(
                token,
                jwt.PyJWK(jwk).key,
                algorithms=["RS256"],
                audience=audience,
                issuer=list(GOOGLE_ISSUERS),
                leeway=CLOCK_SKEW_SECONDS,
                options={"require": ["exp", "iss", "aud"]},
            )
        except jwt.InvalidAudienceError as exc:
            raise GoogleChatAuthError("a token issued for another endpoint") from exc
        except jwt.InvalidIssuerError as exc:
            raise GoogleChatAuthError("a token from an issuer this bot does not trust") from exc
        except jwt.ExpiredSignatureError as exc:
            raise GoogleChatAuthError("an expired token") from exc
        except jwt.PyJWTError as exc:
            raise GoogleChatAuthError("a token whose signature does not verify") from exc
        # Any Google service can hold an ID token for an arbitrary audience; only
        # one minted for Chat's own account is Chat speaking.
        if claims.get("email") != CHAT_ISSUER_EMAIL or claims.get("email_verified") is not True:
            raise GoogleChatAuthError("a token not issued to Google Chat")
        return claims

    async def access_token(self, credentials: GoogleChatCredentials) -> str:
        """A token to call the Chat API with, cached until shortly before it expires.

        Raises:
            httpx.HTTPStatusError: If Google refuses the service account's assertion.
            ValueError: If the private key cannot sign.
        """
        cached = self._tokens.get(credentials.client_email)
        if cached is not None and cached[1] > time.monotonic():
            return cached[0]
        async with self._token_lock:
            cached = self._tokens.get(credentials.client_email)
            if cached is not None and cached[1] > time.monotonic():
                return cached[0]
            now = int(time.time())
            try:
                assertion = jwt.encode(
                    {
                        "iss": credentials.client_email,
                        "sub": credentials.client_email,
                        "aud": TOKEN_URL,
                        "scope": CHAT_BOT_SCOPE,
                        "iat": now,
                        "exp": now + 3600,
                    },
                    credentials.private_key,
                    algorithm="RS256",
                    headers={"kid": credentials.private_key_id}
                    if credentials.private_key_id
                    else None,
                )
            except (jwt.PyJWTError, TypeError, ValueError) as exc:
                raise ValueError("The service account's private key cannot sign") from exc
            response = await self._client.post(
                TOKEN_URL,
                data={
                    "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                    "assertion": assertion,
                },
            )
            if response.is_error:
                # Status only: the request carried a signed assertion.
                logger.warning(
                    "google_chat_token_refused",
                    extra={
                        "status": response.status_code,
                        "client_email": credentials.client_email,
                    },
                )
            response.raise_for_status()
            body = response.json()
            token = str(body["access_token"])
            lifetime = int(body.get("expires_in", 3600))
            self._tokens[credentials.client_email] = (
                token,
                time.monotonic() + max(lifetime - 300, 60),
            )
            return token
