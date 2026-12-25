"""TOTP enrollment and completion of a previously verified local sign-in."""

import asyncio
import secrets
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from hashlib import sha256
from uuid import UUID

import pyotp
from pydantic import BaseModel, SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.redis import RedisClient
from app.core.audit import record_audit
from app.core.exceptions import (
    AuthenticationError,
    AuthorizationError,
    BadRequestError,
    ConfigurationError,
    DatabaseError,
    MfaPolicyError,
    NotFoundError,
)
from app.core.redaction import holds_credential
from app.core.security import create_access_token, create_refresh_token, verify_password
from app.core.vault import VaultScope, seal, unseal
from app.db.models.user import User
from app.db.session import get_independent_db_context
from app.repositories import deployment_settings_repo, organization_repo
from app.repositories import user as user_repo
from app.schemas.mfa import MfaFactor, MfaMethod, MfaRequired, MfaStatus, TotpEnrollment
from app.schemas.token import Token
from app.services.session import SessionService, SignInMethod

_LOGIN_TTL = 300
_ENROLLMENT_TTL = 600
_RECOVERY_COUNT = 10
_FACTOR_FAILURE_LIMIT = 100
_ATTEMPT_WRITE_SECONDS = 5


class FirstFactorProof(BaseModel):
    user_id: UUID
    credential_version: int
    proved_email: str | None = None
    return_to: str | None = None
    sign_in_method: SignInMethod | None = None
    password_cleared: bool = False


class _Enrollment(BaseModel):
    user_id: UUID
    session_id: UUID
    credential_version: int
    ciphertext: str
    key_version: int


def _key(purpose: str, handle: str) -> str:
    return f"auth:mfa:{purpose}:{sha256(handle.encode()).hexdigest()}"


def _expired() -> AuthenticationError:
    return AuthenticationError(
        message="This verification request has expired. Start again.",
        details={"reason": "mfa_expired"},
    )


def _invalid_code() -> AuthenticationError:
    return AuthenticationError(
        message="The verification code is invalid or has already been used.",
        details={"reason": "mfa_invalid_code"},
    )


def _locked_factor(factor: MfaFactor) -> AuthenticationError:
    return AuthenticationError(
        message=(
            "This verification method is locked after too many failed attempts. "
            "Use your other method or ask the deployment operator to unlock it."
        ),
        details={"reason": "mfa_factor_locked", "factor": factor},
    )


def _matching_step(seed: str, code: str, *, after: int | None = None) -> int:
    totp = pyotp.TOTP(seed)
    current = totp.timecode(datetime.now(UTC))
    if len(code) == 6 and code.isascii() and code.isdecimal():
        for step in (current, current - 1, current + 1):
            if (after is None or step > after) and secrets.compare_digest(
                totp.generate_otp(step), code
            ):
                return step
    raise _invalid_code()


def _recovery_hash(code: str) -> str:
    return sha256(code.strip().lower().replace("-", "").encode()).hexdigest()


@asynccontextmanager
async def _attempt_transaction() -> AsyncGenerator[AsyncSession]:
    try:
        async with asyncio.timeout(_ATTEMPT_WRITE_SECONDS), get_independent_db_context() as db:
            yield db
    except TimeoutError as failure:
        raise DatabaseError(
            message="MFA verification state is unavailable. Try again later."
        ) from failure


async def unlock_factor_attempts(user_id: UUID, *, reason: str) -> None:
    """A local operator resets counters only; no HTTP endpoint exposes this recovery."""
    if not reason.strip() or len(reason) > 500:
        raise BadRequestError(message="Provide an operator recovery reason of 1-500 characters.")
    if holds_credential(reason):
        raise BadRequestError(message="Remove credentials from the operator recovery reason.")
    async with _attempt_transaction() as db:
        if await user_repo.get_by_id(db, user_id) is None:
            raise NotFoundError(message="Account not found.")
        attempts = await user_repo.lock_mfa_attempts(db, user_id)
        attempts.totp_failures = attempts.recovery_failures = 0
        attempts.totp_locked_at = attempts.recovery_locked_at = None
        await db.flush()
        await record_audit(
            db,
            actor_user_id=None,
            action="user.mfa_factor_unlocked",
            target_type="user",
            target_id=str(user_id),
            details={"via": "operator_command", "reason": reason.strip()},
        )


def require_external_sign_in(user: User, *, verified_mfa: bool = False) -> None:
    """An externally matched account keeps the same second-factor requirement."""
    if user.totp_secret is not None and not verified_mfa:
        raise AuthenticationError(
            message="Sign in with your local credentials and two-step verification."
        )


async def deployment_requires_mfa(db: AsyncSession) -> bool:
    return await deployment_settings_repo.mfa_required(db)


def require_policy_session(*, verified: bool, organization_id: UUID | None = None) -> None:
    if not verified:
        details = {"scope": "deployment"}
        if organization_id is not None:
            details = {"scope": "organization", "org_id": str(organization_id)}
        raise MfaPolicyError(
            message="Two-step verification is required for access.", details=details
        )


async def organization_requires_mfa(db: AsyncSession, organization_id: UUID) -> bool:
    """Whether the organization requires a verified second factor."""
    org = await organization_repo.get_by_id(db, organization_id)
    return org is not None and org.require_mfa is True


async def require_organization_session(
    db: AsyncSession, organization_id: UUID, *, verified: bool
) -> None:
    if not verified and await organization_requires_mfa(db, organization_id):
        require_policy_session(verified=False, organization_id=organization_id)


def require_policy_editor(mfa_verified: bool) -> None:
    if not mfa_verified:
        raise MfaPolicyError(
            message="Sign in with two-step verification before changing the policy.",
            details={"reason": "mfa_policy_editor"},
        )


class MfaService:
    def __init__(self, db: AsyncSession, redis: RedisClient, sessions: SessionService) -> None:
        self.db = db
        self.redis = redis
        self.sessions = sessions

    async def lock_sign_in(self, user: User) -> User:
        """Hold the account through session creation so revocation cannot miss a racing sign-in."""
        version = user.credential_version
        locked = await user_repo.lock_for_authentication(self.db, user.id)
        if locked is None or not locked.is_active or locked.credential_version != version:
            raise _expired()
        return locked

    async def start_sign_in(
        self,
        user: User,
        *,
        method: SignInMethod | None = None,
        proved_email: str | None = None,
        return_to: str | None = None,
        password_cleared: bool = False,
    ) -> MfaRequired | None:
        if user.totp_secret is None:
            return None
        challenge = secrets.token_urlsafe(32)
        proof = FirstFactorProof(
            user_id=user.id,
            credential_version=user.credential_version,
            proved_email=proved_email,
            return_to=return_to,
            sign_in_method=method,
            password_cleared=password_cleared,
        )
        await self.redis.set(_key("login", challenge), proof.model_dump_json(), ttl=_LOGIN_TTL)
        return MfaRequired(challenge=challenge)

    async def read_sign_in(self, challenge: str) -> FirstFactorProof:
        raw = await self.redis.get(_key("login", challenge))
        if raw is None:
            raise _expired()
        return FirstFactorProof.model_validate_json(raw)

    async def finish_sign_in(self, challenge: str, proof: FirstFactorProof, code: str) -> User:
        user = await user_repo.lock_for_authentication(self.db, proof.user_id)
        if (
            user is None
            or not user.is_active
            or user.credential_version != proof.credential_version
            or user.totp_secret is None
        ):
            raise _expired()
        await self._consume_factor(user, code)
        if not await self.redis.delete_if_equal(_key("login", challenge), proof.model_dump_json()):
            raise _expired()
        return user

    def status(self, user: User) -> MfaStatus:
        return MfaStatus(
            available=user.hashed_password is not None, enabled=user.totp_secret is not None
        )

    async def require_personal_session(self, user: User, session_id: UUID | None) -> UUID:
        if session_id is None or not await self.sessions.is_personal_session(user.id, session_id):
            raise AuthenticationError(
                message="Sign in to your own account to change two-step verification."
            )
        return session_id

    async def _verify_password(self, user: User, password: str) -> None:
        stored = user.hashed_password
        if stored is None or not await asyncio.to_thread(verify_password, password, stored):
            raise AuthenticationError(
                message="Current password is incorrect.", details={"reason": "mfa_wrong_password"}
            )

    async def enroll(
        self, user: User, session_id: UUID | None, password: str, issuer: str
    ) -> TotpEnrollment:
        user = await self.lock_sign_in(user)
        session_id = await self.require_personal_session(user, session_id)
        if user.totp_secret is not None:
            raise BadRequestError(message="Two-step verification is already enabled.")
        await self._verify_password(user, password)
        seed = pyotp.random_base32()
        sealed = seal(seed, scope=VaultScope.user(user.id))
        pending = _Enrollment(
            user_id=user.id,
            session_id=session_id,
            credential_version=user.credential_version,
            ciphertext=sealed.ciphertext,
            key_version=sealed.key_version,
        )
        handle = secrets.token_urlsafe(32)
        await self.redis.set(_key("enroll", handle), pending.model_dump_json(), ttl=_ENROLLMENT_TTL)
        return TotpEnrollment(
            enrollment=handle,
            provisioning_uri=SecretStr(
                pyotp.TOTP(seed).provisioning_uri(name=user.email, issuer_name=issuer)
            ),
            manual_key=SecretStr(seed),
        )

    async def confirm(
        self, user: User, session_id: UUID | None, handle: str, code: str
    ) -> tuple[User, list[SecretStr]]:
        user = await self.lock_sign_in(user)
        session_id = await self.require_personal_session(user, session_id)
        raw = await self.redis.get(_key("enroll", handle))
        if raw is None:
            raise _expired()
        pending = _Enrollment.model_validate_json(raw)
        if (
            pending.user_id != user.id
            or pending.session_id != session_id
            or pending.credential_version != user.credential_version
            or user.totp_secret is not None
        ):
            raise _expired()
        seed = unseal(
            pending.ciphertext, scope=VaultScope.user(user.id), key_version=pending.key_version
        )
        step = _matching_step(seed, code)
        # Re-seal at the active key version in case the operator rotated it during setup.
        sealed = seal(seed, scope=VaultScope.user(user.id))
        if not await self.redis.delete_if_equal(_key("enroll", handle), raw):
            raise _expired()
        codes = [SecretStr(secrets.token_hex(16)) for _ in range(_RECOVERY_COUNT)]
        updated = await self._replace_factor(
            user,
            enabled=True,
            fields={
                "totp_secret": sealed.ciphertext,
                "totp_secret_key_version": sealed.key_version,
                "totp_last_step": step,
                "totp_recovery_hashes": [
                    _recovery_hash(value.get_secret_value()) for value in codes
                ],
            },
        )
        return updated, codes

    async def confirm_admin_change(
        self, user: User, session_id: UUID | None, password: str, code: str | None
    ) -> None:
        """Prove this action even when the session already has recent proof."""
        user = await self.lock_sign_in(user)
        if session_id is None or not await self.sessions.is_personal_session(user.id, session_id):
            raise AuthorizationError(message="Sign in to your own account to change admin access.")
        try:
            await self._verify_password(user, password)
            if user.totp_secret is not None:
                if not code:
                    raise BadRequestError(message="Enter an authenticator or recovery code.")
                await self._consume_factor(user, code)
            elif await deployment_requires_mfa(self.db):
                raise AuthorizationError(message="Use the server command for this MFA policy.")
        except AuthenticationError as exc:
            # A rejected confirmation must not trigger 401 session refresh and resubmission.
            raise BadRequestError(message=exc.message, details=exc.details) from exc

    async def disable(self, user: User, session_id: UUID | None, password: str, code: str) -> User:
        user = await self.lock_sign_in(user)
        await self.require_personal_session(user, session_id)
        if await deployment_requires_mfa(self.db):
            raise BadRequestError(message="This deployment requires two-step verification.")
        await self._verify_password(user, password)
        await self._consume_factor(user, code)
        return await self._replace_factor(
            user,
            enabled=False,
            fields={
                "totp_secret": None,
                "totp_secret_key_version": None,
                "totp_last_step": None,
                "totp_recovery_hashes": None,
            },
        )

    async def _consume_factor(self, user: User, code: str) -> None:
        """Persist failed attempts independently of a refused request's rollback.

        The caller holds the user's NO KEY UPDATE lock through factor consumption.
        A separate row permits independently committed security writes without
        committing anything in that request. NullPool avoids waiting for the
        connection already held by the request when the application pool is full.
        Denials are raised only after this owned transaction commits.
        """
        secret = user.totp_secret
        if secret is None:
            raise _invalid_code()
        candidate = code.strip()
        factor: MfaFactor = (
            "totp"
            if len(candidate) == 6 and candidate.isascii() and candidate.isdecimal()
            else "recovery"
        )
        failure: AuthenticationError | None = None
        async with _attempt_transaction() as security_db:
            attempts = await user_repo.lock_mfa_attempts(security_db, user.id)
            locked_at = attempts.totp_locked_at if factor == "totp" else attempts.recovery_locked_at
            if locked_at is not None:
                failure = _locked_factor(factor)
            else:
                try:
                    await self._consume_unlocked_factor(user, candidate, factor, secret=secret)
                except AuthenticationError as invalid:
                    failures = (
                        attempts.totp_failures if factor == "totp" else attempts.recovery_failures
                    ) + 1
                    locked = failures == _FACTOR_FAILURE_LIMIT
                    if factor == "totp":
                        attempts.totp_failures = failures
                        attempts.totp_locked_at = datetime.now(UTC) if locked else None
                    else:
                        attempts.recovery_failures = failures
                        attempts.recovery_locked_at = datetime.now(UTC) if locked else None
                    failure = _locked_factor(factor) if locked else invalid
                    if locked:
                        await record_audit(
                            security_db,
                            actor_user_id=None,
                            action="user.mfa_factor_locked",
                            target_type="user",
                            target_id=str(user.id),
                            details={"factor": factor},
                        )
                else:
                    was_locked = (
                        attempts.totp_locked_at is not None
                        or attempts.recovery_locked_at is not None
                    )
                    attempts.totp_failures = attempts.recovery_failures = 0
                    attempts.totp_locked_at = attempts.recovery_locked_at = None
                    if was_locked:
                        await record_audit(
                            security_db,
                            actor_user_id=user.id,
                            action="user.mfa_factor_unlocked",
                            target_type="user",
                            target_id=str(user.id),
                            details={"via_factor": factor},
                        )
            await security_db.flush()
        if failure is not None:
            raise failure

    async def _consume_unlocked_factor(
        self, user: User, candidate: str, factor: MfaFactor, *, secret: str
    ) -> None:
        if factor == "totp":
            version = user.totp_secret_key_version
            if version is None:
                raise ConfigurationError(message="The authenticator has no vault key version.")
            seed = unseal(secret, scope=VaultScope.user(user.id), key_version=version)
            step = _matching_step(seed, candidate, after=user.totp_last_step)
            await user_repo.update(self.db, db_user=user, update_data={"totp_last_step": step})
            return
        digest = _recovery_hash(candidate)
        stored = user.totp_recovery_hashes or []
        remaining = [value for value in stored if not secrets.compare_digest(value, digest)]
        if len(remaining) == len(stored):
            raise _invalid_code()
        await user_repo.update(
            self.db, db_user=user, update_data={"totp_recovery_hashes": remaining}
        )

    async def _replace_factor(
        self, user: User, *, enabled: bool, fields: dict[str, str | int | list[str] | None]
    ) -> User:
        updated = await user_repo.update(
            self.db,
            db_user=user,
            update_data={**fields, "credential_version": user.credential_version + 1},
        )
        await self.sessions.logout_all_sessions(user.id)
        await record_audit(
            self.db,
            actor_user_id=user.id,
            action="user.totp_enabled" if enabled else "user.totp_disabled",
            target_type="user",
            target_id=str(user.id),
        )
        return updated

    async def tokens(
        self,
        user: User,
        *,
        ip_address: str | None,
        user_agent: str | None,
        proved_email: str | None = None,
        mfa_method: MfaMethod | None = None,
        method: SignInMethod | None = None,
    ) -> Token:
        refresh = create_refresh_token(
            subject=str(user.id), credential_version=user.credential_version
        )
        session = await self.sessions.create_session(
            user_id=user.id,
            refresh_token=refresh,
            ip_address=ip_address,
            user_agent=user_agent,
            proved_email=proved_email,
            mfa_method=mfa_method,
            signed_in=True,
            method=method,
        )
        return Token(
            access_token=create_access_token(subject=str(user.id), sid=str(session.id)),
            refresh_token=refresh,
        )
