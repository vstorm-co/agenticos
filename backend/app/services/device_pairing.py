"""Signing a phone in by scanning a code the console shows (#2097).

The console, signed in, asks for a pairing code and draws it as a QR. The phone
scans it and redeems the code for a session of its own. The code is single-use
and lives a minute, like the OAuth exchange code (`oauth_exchange.py`), and it
holds no tokens: the session is created when the code is *redeemed*, under the
phone's own address and user agent, so a code nobody scanned leaves no session
behind in the person's list, and the list names the phone rather than the
laptop that showed the QR.

What the code carries is who asked, from which session, and at which credential
version. A password changed between showing the QR and scanning it - which
revokes every session - refuses the code too, and so does the session that showed
it ending, rather than signing the phone in past either. Showing a code and
redeeming one are both on the person's trail.
"""

import json
import secrets
from dataclasses import dataclass
from typing import TYPE_CHECKING
from uuid import UUID

from app.core.exceptions import AuthenticationError
from app.core.security import create_access_token, create_refresh_token
from app.db.models.user import User
from app.schemas.mfa import MfaMethod
from app.services.security_notice import queue_security_notice

if TYPE_CHECKING:
    from app.clients.redis import RedisClient
    from app.services.session import SessionService
    from app.services.user import UserService

_KEY = "auth:pairing:{code}"
PAIRING_TTL_SECONDS = 60


@dataclass(frozen=True)
class PairingCode:
    code: str
    expires_in: int


@dataclass(frozen=True)
class PairedSession:
    access_token: str
    refresh_token: str


class DevicePairingService:
    """Mint a pairing code for the signed-in person, and redeem one into a session."""

    def __init__(self, redis: RedisClient, users: UserService, sessions: SessionService) -> None:
        self.redis = redis
        self.users = users
        self.sessions = sessions

    async def issue(
        self, user: User, *, issuer_session_id: UUID | None, mfa_method: MfaMethod | None = None
    ) -> PairingCode:
        """Issue a one-use code carrying MFA proof, bound to the session showing it."""
        code = secrets.token_urlsafe(32)
        grant = json.dumps(
            {
                "user_id": str(user.id),
                "credential_version": user.credential_version,
                "mfa_method": mfa_method,
                "session_id": None if issuer_session_id is None else str(issuer_session_id),
            }
        )
        await self.redis.set(_KEY.format(code=code), grant, ttl=PAIRING_TTL_SECONDS)
        if issuer_session_id is not None:
            await self.sessions.record_pairing(
                user.id, action="session.pairing_code_issued", session_id=issuer_session_id
            )
        return PairingCode(code=code, expires_in=PAIRING_TTL_SECONDS)

    async def preview(self, code: str) -> User:
        """Identify the target account without consuming its code or creating a session."""
        raw = await self.redis.get(_KEY.format(code=code))
        if raw is None:
            raise AuthenticationError(message="This pairing code has expired. Show a new one.")
        return await self._user(raw)

    async def _user(self, raw: str, *, for_update: bool = False) -> User:
        grant = json.loads(raw)
        user_id = UUID(grant["user_id"])
        # Enrollment and recovery take the account before its sessions. Refresh
        # stale account state under that lock before admitting another device.
        user = (
            await self.users.lock_for_sign_in(user_id)
            if for_update
            else await self.users.get_by_id(user_id)
        )
        issuer = grant.get("session_id")
        if (
            user is None
            or not user.is_active
            or user.credential_version != grant["credential_version"]
            or issuer is None
            or not await self.sessions.is_live_sign_in(UUID(issuer), user.id, for_update=for_update)
        ):
            raise AuthenticationError(message="This pairing code has expired. Show a new one.")
        return user

    async def redeem(
        self, code: str, *, ip_address: str | None, user_agent: str | None
    ) -> PairedSession:
        """Consume a code and open the device's session.

        Raises:
            AuthenticationError: the code is unknown, spent or expired; or the
                account was deactivated, its password changed or the session that
                showed the code ended since. All are one refusal: a scanner learns
                nothing about which it hit.
        """
        raw = await self.redis.getdel(_KEY.format(code=code))
        if raw is None:
            raise AuthenticationError(message="This pairing code has expired. Show a new one.")
        user = await self._user(raw, for_update=True)
        refresh_token = create_refresh_token(
            subject=str(user.id), credential_version=user.credential_version
        )
        session = await self.sessions.create_session(
            user_id=user.id,
            refresh_token=refresh_token,
            ip_address=ip_address,
            user_agent=user_agent,
            mfa_method=json.loads(raw).get("mfa_method"),
        )
        await self.sessions.record_pairing(
            user.id, action="session.device_paired", session_id=session.id
        )
        await queue_security_notice(self.sessions.db, user_id=user.id, event="device_paired")
        access_token = create_access_token(subject=str(user.id), sid=str(session.id))
        return PairedSession(access_token=access_token, refresh_token=refresh_token)
