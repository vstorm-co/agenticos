"""Who may talk to a Feishu / Lark app, and how the app talks back.

One platform, two editions: Feishu (`cn`, open.feishu.cn) and Lark (`intl`,
open.larksuite.com) speak the same protocol from different hosts, and an app
exists in exactly one of them. A bot's edition decides the host; nothing the
platform sends can change it, and a request is never retried on the other one.

**Webhooks.** In this mode events and card callbacks arrive at the
bot's endpoint, encrypted with the app's *Encrypt Key* (AES-256-CBC, the key being
the SHA-256 of the Encrypt Key). An event is believed only after all of these hold:
the request carries a signature of `timestamp + nonce + Encrypt Key + body` that
matches, from a moment near this one; the body decrypts; and the event's own
`header.token`, app and tenant match the registered bot. The address check
(`url_verification`) is the one exception to the signature - Feishu does not sign
it - so it is answered only after decrypting and matching the token, and answers
nothing but the challenge it was given.

**Outbound.** The app calls the Open API as itself with a tenant access token,
minted from App ID and App Secret and cached until shortly before it expires.

WebSockets authenticate at connection time. They need neither webhook secret.
"""

import asyncio
import base64
import binascii
import hashlib
import hmac
import json
import logging
import math
import re
import time
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from typing import Final, Literal, cast
from uuid import UUID

import httpx
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from pydantic import SecretStr

from app.core.exceptions import AuthenticationError

logger = logging.getLogger(__name__)

FeishuRegion = Literal["cn", "intl"]

REGION_HOSTS: Final[Mapping[str, str]] = {
    "cn": "https://open.feishu.cn",
    "intl": "https://open.larksuite.com",
}
"""Where each edition's Open API lives. The only place a host is named."""

CREDENTIALS_VERSION: Final = 1
SOCKET_SECRETS_VERSION: Final = 2

SIGNATURE_WINDOW_SECONDS: Final = 300
"""How far a request's signed timestamp may be from now.

A redelivery is a new request with its own timestamp, so this bounds replay of a
captured one without refusing Feishu's retries. The message's own creation time is
a different thing and is never compared with it.
"""

TOKEN_REFRESH_MARGIN_SECONDS: Final = 300
"""How long before a tenant token's expiry the next call fetches a fresh one."""

BOT_IDENTITY_TTL_SECONDS: Final = 3600
USER_KEY_VERSION: Final = "fs1"
_ID: Final = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


def valid_id(value: str) -> bool:
    """Whether a platform id is safe to put in a key and in a URL path."""
    return _ID.fullmatch(value) is not None


def user_key(
    *, organization_id: UUID, region: str, app_id: str, tenant_key: str, open_id: str
) -> str | None:
    """Canonical sender key for messages, presses and account diagnostics.

    An open ID belongs to one app. No component can contain the separator.
    """
    if region not in REGION_HOSTS or not all(valid_id(v) for v in (app_id, tenant_key, open_id)):
        return None
    return f"{USER_KEY_VERSION}:{organization_id}:{region}:{app_id}:{tenant_key}:{open_id}"


def room_scope(organization_id: UUID, region: str, app_id: str, tenant_key: str) -> str:
    """Stable across secret rotations; compact enough for room memory and queues."""
    source = f"{organization_id}:{region}:{app_id}:{tenant_key}"
    return hashlib.sha256(source.encode()).hexdigest()[:32]


class FeishuAuthError(AuthenticationError):
    """An inbound request this bot must not believe. The message says which check failed."""


class WebhookRefusal(Enum):
    """Only the member name goes into logs, never an exception message."""

    MISSING_ENCRYPT_KEY = "no Encrypt Key is configured"
    MISSING_VERIFICATION_TOKEN = "no Verification Token is configured"
    SUBSCRIPTION_MISMATCH = "another application or tenant"
    UNSIGNED_EVENT = "an unsigned event"
    MISSING_PAYLOAD = "no encrypted payload"
    INVALID_ENCODING = "a payload that is not base64"
    INVALID_LENGTH = "a payload of the wrong length"
    DECRYPTION_FAILED = "a payload that does not decrypt"
    UNSIGNED_REQUEST = "an unsigned request"
    INVALID_TIMESTAMP = "a malformed timestamp"
    STALE_TIMESTAMP = "a request signed at another time"
    SIGNATURE_MISMATCH = "a signature that does not match"
    TOKEN_MISMATCH = "a verification token that does not match"


class FeishuWebhookError(FeishuAuthError):
    def __init__(self, reason: WebhookRefusal) -> None:
        self.reason = reason.name.lower()
        super().__init__(message=reason.value, details={"reason": self.reason})


class FeishuSubscriptionError(FeishuAuthError):
    """An event or an open socket no longer matches the registered bot."""

    def __init__(
        self,
        reason: Literal[
            "inactive_subscription",
            "edition_mismatch",
            "app_mismatch",
            "stale_generation",
            "tenant_mismatch",
        ],
    ) -> None:
        super().__init__(message="Feishu subscription refused", details={"reason": reason})
        self.reason = reason


class FeishuApiError(Exception):
    """The Open API refused a call: `code` is Feishu's own.

    Use a local description: vendor error messages can echo request parameters.
    """

    def __init__(self, code: int, message: str) -> None:
        super().__init__(f"Feishu API error {code}: {message}")
        self.code = code

    @property
    def credentials_refused(self) -> bool:
        """Whether the tenant token was refused, so a fresh one may help once."""
        return self.code in TOKEN_REFUSED_CODES


TOKEN_REFUSED_CODES: Final = frozenset({99991661, 99991663, 99991668, 99991671})
"""Access token missing, invalid or expired."""


@dataclass(frozen=True)
class FeishuSecrets:
    """The App Secret plus a Verification Token only for webhook bots.

    One envelope for both so the bot's `token_encrypted` stays the single sealed
    credential column, as it is on every other platform; the Encrypt Key is the
    bot's webhook secret. A rotation of one keeps the other (`with_changes`).
    """

    app_secret: SecretStr
    verification_token: SecretStr | None

    def encode(self) -> str:
        if self.verification_token is None:
            return json.dumps(
                {"v": SOCKET_SECRETS_VERSION, "app_secret": self.app_secret.get_secret_value()}
            )
        return json.dumps(
            {
                "v": CREDENTIALS_VERSION,
                "app_secret": self.app_secret.get_secret_value(),
                "verification_token": self.verification_token.get_secret_value(),
            }
        )

    @classmethod
    def decode(cls, token: str) -> FeishuSecrets:
        """Read what `encode` wrote.

        Raises:
            ValueError: If the text is not a version this build reads, or lacks a part.
        """
        try:
            data = json.loads(token)
        except ValueError as exc:
            raise ValueError("A Feishu bot's credentials are not readable") from exc
        if not isinstance(data, dict) or data.get("v") not in (
            CREDENTIALS_VERSION,
            SOCKET_SECRETS_VERSION,
        ):
            raise ValueError("A Feishu bot's credentials are of a version this build cannot read")
        secret, verification = data.get("app_secret"), data.get("verification_token")
        if not isinstance(secret, str) or not secret:
            raise ValueError("A Feishu bot needs its App Secret")
        if data["v"] == SOCKET_SECRETS_VERSION and "verification_token" not in data:
            return cls(app_secret=SecretStr(secret), verification_token=None)
        if (
            data["v"] != CREDENTIALS_VERSION
            or not isinstance(verification, str)
            or not verification
        ):
            raise ValueError("A Feishu bot needs its Verification Token")
        return cls(app_secret=SecretStr(secret), verification_token=SecretStr(verification))

    def with_changes(
        self, *, app_secret: str | None = None, verification_token: str | None = None
    ) -> FeishuSecrets:
        """These secrets with the given ones replaced and the others kept."""
        return FeishuSecrets(
            app_secret=SecretStr(app_secret) if app_secret is not None else self.app_secret,
            verification_token=(
                SecretStr(verification_token)
                if verification_token is not None
                else self.verification_token
            ),
        )


@dataclass(frozen=True)
class FeishuCredentials:
    """What an outbound call needs: the edition, the app and its secret.

    Carried through the channel layer as the bot's "token", one string like every
    other platform's. Built from the trusted bot row, so the edition and the app
    come from what the operator configured and never from a payload. The
    Verification Token and Encrypt Key are for inbound checks and are not here.
    """

    region: FeishuRegion
    app_id: str
    app_secret: SecretStr
    room_scope: str
    cache_scope: str = ""
    """The organization, bot and authorization generation this belongs to, so a
    cached token or bot identity cannot outlive a rotation or cross a tenant."""

    @property
    def host(self) -> str:
        return REGION_HOSTS[self.region]

    def encode(self) -> str:
        return json.dumps(
            {
                "v": CREDENTIALS_VERSION,
                "region": self.region,
                "app_id": self.app_id,
                "app_secret": self.app_secret.get_secret_value(),
                "cache_scope": self.cache_scope,
                "room_scope": self.room_scope,
            }
        )

    @classmethod
    def decode(cls, token: str) -> FeishuCredentials:
        """Read what `encode` wrote.

        Raises:
            ValueError: If the text is not this version, or names an edition this
                build does not know - never defaulting to one.
        """
        try:
            data = json.loads(token)
        except ValueError as exc:
            raise ValueError("A Feishu bot's credentials are not readable") from exc
        if not isinstance(data, dict) or data.get("v") != CREDENTIALS_VERSION:
            raise ValueError("A Feishu bot's credentials are of a version this build cannot read")
        region, app_id, secret = data.get("region"), data.get("app_id"), data.get("app_secret")
        if region not in REGION_HOSTS:
            raise ValueError("A Feishu bot is registered in Feishu (cn) or Lark (intl)")
        if not isinstance(app_id, str) or not app_id or not isinstance(secret, str) or not secret:
            raise ValueError("A Feishu bot needs its App ID and App Secret")
        room = data.get("room_scope")
        if not isinstance(room, str) or not room:
            raise ValueError("A Feishu bot needs its room scope")
        scope = data.get("cache_scope")
        return cls(
            region=cast(FeishuRegion, region),
            app_id=app_id,
            app_secret=SecretStr(secret),
            room_scope=room,
            cache_scope=scope if isinstance(scope, str) else "",
        )

    def cache_key(self) -> str:
        """Bind anything cached to the edition, the app, the secret and the bot's generation."""
        return hashlib.sha256(self.encode().encode()).hexdigest()


def decrypt_payload(encrypted: object, encrypt_key: str) -> str:
    """The plaintext of an `encrypt` field: base64(iv + AES-256-CBC(PKCS7)), key = SHA-256(Encrypt Key).

    Raises:
        FeishuAuthError: For anything that is not exactly that, whatever the reason -
            the caller answers all of them alike.
    """
    if not isinstance(encrypted, str) or not encrypted:
        raise FeishuWebhookError(WebhookRefusal.MISSING_PAYLOAD)
    try:
        raw = base64.b64decode(encrypted, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise FeishuWebhookError(WebhookRefusal.INVALID_ENCODING) from exc
    if len(raw) < 32 or len(raw) % 16 != 0:
        raise FeishuWebhookError(WebhookRefusal.INVALID_LENGTH)
    key = hashlib.sha256(encrypt_key.encode()).digest()
    decryptor = Cipher(algorithms.AES(key), modes.CBC(raw[:16])).decryptor()
    unpadder = padding.PKCS7(128).unpadder()
    try:
        padded = decryptor.update(raw[16:]) + decryptor.finalize()
        return (unpadder.update(padded) + unpadder.finalize()).decode()
    except ValueError as exc:
        raise FeishuWebhookError(WebhookRefusal.DECRYPTION_FAILED) from exc


def verify_signature(
    headers: Mapping[str, str], body: bytes, *, encrypt_key: str, now: float | None = None
) -> None:
    """Check `X-Lark-Signature` over the exact bytes received.

    Raises:
        FeishuAuthError: If a header is missing, the timestamp is not near now, or the
            signature differs.
    """
    timestamp = headers.get("x-lark-request-timestamp")
    nonce = headers.get("x-lark-request-nonce")
    signature = headers.get("x-lark-signature")
    if not timestamp or not nonce or not signature:
        raise FeishuWebhookError(WebhookRefusal.UNSIGNED_REQUEST)
    try:
        signed_at = float(timestamp)
    except ValueError as exc:
        raise FeishuWebhookError(WebhookRefusal.INVALID_TIMESTAMP) from exc
    if signed_at > 1e11:  # milliseconds
        signed_at /= 1000
    if (
        not math.isfinite(signed_at)
        or abs((time.time() if now is None else now) - signed_at) > SIGNATURE_WINDOW_SECONDS
    ):
        raise FeishuWebhookError(WebhookRefusal.STALE_TIMESTAMP)
    expected = hashlib.sha256(
        timestamp.encode() + nonce.encode() + encrypt_key.encode() + body
    ).hexdigest()
    if not hmac.compare_digest(expected.encode(), signature.lower().encode()):
        raise FeishuWebhookError(WebhookRefusal.SIGNATURE_MISMATCH)


def verify_token(given: object, expected: str) -> None:
    """Compare the token an event carries with the app's Verification Token.

    Raises:
        FeishuAuthError: If it is absent or different.
    """
    if not isinstance(given, str) or not hmac.compare_digest(given.encode(), expected.encode()):
        raise FeishuWebhookError(WebhookRefusal.TOKEN_MISMATCH)


class FeishuAuth:
    """Mints and caches the tenant access tokens an app calls the Open API with."""

    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client
        self._tokens: dict[str, tuple[str, float]] = {}
        self._lock = asyncio.Lock()

    def forget(self, credentials: FeishuCredentials) -> None:
        """Drop a cached token the platform refused, so the next call mints another."""
        self._tokens.pop(credentials.cache_key(), None)

    async def tenant_token(self, credentials: FeishuCredentials) -> str:
        """A token to call the Open API with, shared by concurrent callers and refreshed early.

        Raises:
            FeishuApiError: If the platform refuses the App ID and App Secret.
            httpx.HTTPError: If it cannot be reached.
        """
        key = credentials.cache_key()
        cached = self._tokens.get(key)
        if cached is not None and cached[1] > time.monotonic():
            return cached[0]
        async with self._lock:
            cached = self._tokens.get(key)
            if cached is not None and cached[1] > time.monotonic():
                return cached[0]
            response = await self._client.post(
                f"{credentials.host}/open-apis/auth/v3/tenant_access_token/internal",
                json={
                    "app_id": credentials.app_id,
                    "app_secret": credentials.app_secret.get_secret_value(),
                },
            )
            try:
                body = response.json()
            except ValueError:
                body = {}
            code = body.get("code") if isinstance(body, dict) else None
            token = body.get("tenant_access_token") if isinstance(body, dict) else None
            if response.is_error or code != 0 or not isinstance(token, str) or not token:
                # Vendor strings can echo the App Secret, including in a malformed code.
                error_code = code if isinstance(code, int) else -1
                logger.warning(
                    "feishu_token_refused",
                    extra={
                        "status": response.status_code,
                        "code": error_code,
                        "region": credentials.region,
                    },
                )
                raise FeishuApiError(
                    error_code,
                    "the app's credentials were refused",
                )
            lifetime = body.get("expire")
            seconds = lifetime if isinstance(lifetime, int) and lifetime > 0 else 3600
            now = time.monotonic()
            self._tokens = {k: v for k, v in self._tokens.items() if v[1] > now}
            self._tokens[key] = (token, now + max(seconds - TOKEN_REFRESH_MARGIN_SECONDS, 0))
            return token
