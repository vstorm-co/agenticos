"""Issue short-lived member assertions at the organization MCP HTTP boundary."""

import asyncio
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from secrets import token_hex
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastmcp.mcp_config import infer_transport_type_from_url
from jwt.algorithms import ECAlgorithm
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import current_impersonator, record_audit
from app.core.config import settings
from app.core.exceptions import ConflictError, ExternalServiceError
from app.core.vault import VaultScope, current_key_version, seal, unseal
from app.db.models.mcp_connection import McpConnection
from app.db.models.mcp_identity_key import McpIdentityKey
from app.db.session import get_independent_db_context
from app.repositories import channel_identity_repo, mcp_connection_repo, member_repo, user_repo
from app.repositories import mcp_identity as repo

IDENTITY_HEADER = "X-AgenticOS-Identity"
IDENTITY_TYPE = "agenticos-identity+jwt"
JWKS_PATH = "/.well-known/agenticos/identity-jwks.json"
JWKS_CACHE_SECONDS = 3600
TOKEN_LIFETIME_SECONDS = 120
MAX_TOKEN_LIFETIME_SECONDS = 300
VERIFIER_SKEW_SECONDS = 30
_KEY_LOCK = "agenticos:mcp-identity-keys"

type IdentitySurface = Literal["dashboard", "channel", "api", "page"]


class McpIdentityError(ExternalServiceError):
    """The connection cannot dispatch its member assertion."""


def supported_endpoint(url: str) -> bool:
    return urlsplit(url).scheme == "https" and infer_transport_type_from_url(url) in {
        "http",
        "sse",
    }


def _new_key(activate_at: datetime) -> McpIdentityKey:
    private = ec.generate_private_key(ec.SECP256R1())
    pem = private.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("ascii")
    sealed = seal(pem, scope=VaultScope.deployment(), key_version=current_key_version())
    kid = uuid4()
    public = json.loads(ECAlgorithm.to_jwk(private.public_key()))
    return McpIdentityKey(
        id=kid,
        public_jwk={**public, "kid": str(kid), "alg": "ES256", "use": "sig"},
        sealed_private_key=sealed.ciphertext,
        secret_key_version=sealed.key_version,
        active_from=activate_at,
    )


class McpIdentityKeys:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def public_keys(self) -> list[dict[str, str]]:
        return [
            {name: key[name] for name in ("kty", "crv", "x", "y", "kid", "alg", "use")}
            for key in await repo.published(self.db, datetime.now(UTC))
        ]

    async def rotate(self) -> McpIdentityKey:
        await repo.lock(self.db, _KEY_LOCK)
        now = datetime.now(UTC)
        current = await repo.latest(self.db)
        if current is not None and current.active_from > now:
            raise ConflictError(message="An MCP identity key is already waiting to activate")
        activate_at = now
        if current is not None:
            activate_at += timedelta(seconds=JWKS_CACHE_SECONDS)
            await repo.retire(
                self.db,
                current,
                activate_at
                + timedelta(
                    seconds=JWKS_CACHE_SECONDS + MAX_TOKEN_LIFETIME_SECONDS + VERIFIER_SKEW_SECONDS
                ),
            )
        await repo.prune(self.db, now)
        key = _new_key(activate_at)
        await repo.add(self.db, key)
        return key

    async def signing_key(self) -> McpIdentityKey:
        key = await repo.latest(self.db, as_of=datetime.now(UTC))
        if key is not None:
            return key
        await repo.lock(self.db, _KEY_LOCK)
        now = datetime.now(UTC)
        key = await repo.latest(self.db, as_of=now)
        if key is None:
            key = _new_key(now)
            await repo.add(self.db, key)
        return key


@dataclass(frozen=True, slots=True)
class McpIdentitySubject:
    """Original admitted member and root run, shared with its delegates."""

    user_id: UUID
    organization_id: UUID
    run_id: UUID
    surface: IdentitySurface
    check_delegation: Callable[[], Awaitable[None]] | None = field(default=None, repr=False)
    channel_identity_id: UUID | None = None


@dataclass(slots=True)
class McpIdentityDispatch:
    """A runtime-only assertion source bound to one connection and endpoint."""

    subject: McpIdentitySubject
    connection_id: UUID
    url: str
    generation: UUID
    agent_id: UUID
    agent_name: str
    _audit_lock: asyncio.Lock = field(default_factory=asyncio.Lock, init=False, repr=False)
    _audited: bool = field(default=False, init=False)

    @classmethod
    def bind(
        cls,
        connection: McpConnection,
        subject: McpIdentitySubject | None,
        *,
        agent_id: UUID,
        agent_name: str,
    ) -> McpIdentityDispatch | None:
        if subject is None or connection.send_identity is not True:
            return None
        if (
            connection.scope != "org"
            or connection.purpose != "mcp"
            or connection.organization_id != subject.organization_id
            or not supported_endpoint(connection.url)
        ):
            raise McpIdentityError(message="This connection cannot send member identity")
        return cls(
            subject,
            connection.id,
            connection.url,
            connection.authorization_generation,
            agent_id,
            agent_name,
        )

    async def issue(self) -> str | None:
        """Recheck consent and authority, then mint and audit just before dispatch."""
        if current_impersonator() is not None:
            return None
        try:
            if self.subject.check_delegation is not None:
                await self.subject.check_delegation()
            async with self._audit_lock:
                async with get_independent_db_context() as db:
                    token = await self._issue(db)
                if token is not None:
                    self._audited = True
                return token
        except McpIdentityError:
            raise
        except Exception:
            raise McpIdentityError(message="Could not sign the MCP member assertion") from None

    async def _issue(self, db: AsyncSession) -> str | None:
        subject = self.subject
        connection = await mcp_connection_repo.get_org_scoped_by_id(
            db, organization_id=subject.organization_id, connection_id=self.connection_id
        )
        if (
            connection is None
            or not connection.is_enabled
            or not connection.send_identity
            or connection.url != self.url
            or connection.authorization_generation != self.generation
        ):
            raise McpIdentityError(message="The MCP connection's identity consent changed")
        if subject.channel_identity_id is not None:
            linked = await channel_identity_repo.get_by_id(db, subject.channel_identity_id)
            if linked is None or not linked.is_active or linked.user_id != subject.user_id:
                raise McpIdentityError(message="The MCP member's channel link changed")
        # The membership itself, not `get_active`: that query drops a membership
        # whose account is disabled, which would make a disabled member look like
        # a non-member and send the shared credential instead of refusing.
        member = await member_repo.get(
            db, organization_id=subject.organization_id, user_id=subject.user_id
        )
        if member is None:
            # Not a member of the organization, such as an app admin running an
            # agent there: there is no member to vouch for, so the request goes
            # with the shared credential alone, as the issue asks (#4267).
            return None
        user = await user_repo.get_by_id(db, subject.user_id)
        if user is None or not user.is_active:
            raise McpIdentityError(message="The MCP member is no longer active")
        if user.email_verified_at is None:
            return None

        key = await McpIdentityKeys(db).signing_key()
        private = unseal(
            key.sealed_private_key,
            scope=VaultScope.deployment(),
            key_version=key.secret_key_version,
        )
        issued_at = int(datetime.now(UTC).timestamp())
        claims = {
            "iss": settings.PUBLIC_BASE_URL,
            "aud": self.url,
            "sub": str(subject.user_id),
            "email": user.email,
            "org": str(subject.organization_id),
            "agent": {"id": str(self.agent_id), "name": self.agent_name},
            "run": str(subject.run_id),
            "surface": subject.surface,
            "iat": issued_at,
            "nbf": issued_at,
            "exp": issued_at + TOKEN_LIFETIME_SECONDS,
            "jti": token_hex(16),
        }
        if user.full_name:
            claims["name"] = user.full_name
        token = jwt.encode(
            claims, private, algorithm="ES256", headers={"typ": IDENTITY_TYPE, "kid": str(key.id)}
        )
        if not self._audited:
            await self._audit(db)
        return token

    async def _audit(self, db: AsyncSession) -> None:
        subject = self.subject
        if subject.surface != "page":
            await repo.lock(db, f"agenticos:mcp-identity:{subject.run_id}:{self.connection_id}")
            if await repo.dispatched(
                db,
                organization_id=subject.organization_id,
                run_id=subject.run_id,
                connection_id=self.connection_id,
            ):
                return
        await record_audit(
            db,
            actor_user_id=subject.user_id,
            organization_id=subject.organization_id,
            action=repo.DISPATCH_ACTION,
            target_type="mcp_connection",
            target_id=str(self.connection_id),
            details={
                "run": str(subject.run_id),
                "agent": str(self.agent_id),
                "surface": subject.surface,
            },
        )
