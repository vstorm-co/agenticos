"""Failed factors remain spent after request rollback and across fresh challenges."""

import asyncio
from datetime import UTC, datetime
from hashlib import sha256
from uuid import UUID, uuid4

import pyotp
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.exceptions import AuthenticationError
from app.core.vault import VaultScope, seal
from app.db import session as database
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.user import UserMfaAttempts
from app.repositories import user as user_repo
from app.services.mfa import MfaService, unlock_factor_attempts
from app.services.session import SessionService
from tests.integration.test_mfa_sign_in import PendingSignIns

pytestmark = [pytest.mark.anyio, pytest.mark.security]

_RECOVERY = "5d137007557843aba815a54377c7e55f"


async def _account(engine: AsyncEngine) -> tuple[UUID, str]:
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    seed = pyotp.random_base32()
    async with sessions.begin() as db:
        user = await user_repo.create(db, email=f"{uuid4()}@example.com", hashed_password="hash")
        sealed = seal(seed, scope=VaultScope.user(user.id))
        user.totp_secret = sealed.ciphertext
        user.totp_secret_key_version = sealed.key_version
        user.totp_recovery_hashes = [sha256(_RECOVERY.encode()).hexdigest()]
        user.totp_last_step = pyotp.TOTP(seed).timecode(datetime.now(UTC)) - 1
        return user.id, seed


def _wrong_totp(seed: str) -> str:
    totp = pyotp.TOTP(seed)
    current = totp.timecode(datetime.now(UTC))
    # Exclude a rollover on either side of the verification window as well.
    valid = {totp.generate_otp(current + offset) for offset in (-2, -1, 0, 1, 2)}
    return next(f"{value:06d}" for value in range(1000) if f"{value:06d}" not in valid)


def _service(db: AsyncSession) -> MfaService:
    return MfaService(db, PendingSignIns(), SessionService(db))


async def test_a_failed_factor_commits_only_its_budget_with_a_full_one_connection_pool(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    user_id, seed = await _account(engine)
    one_connection = create_async_engine(engine.url, pool_size=1, max_overflow=0, pool_timeout=1)
    sessions = async_sessionmaker(one_connection, expire_on_commit=False)
    monkeypatch.setattr(database, "async_session_maker", sessions)
    monkeypatch.setattr(database, "on_the_pooled_loop", lambda: True)
    try:
        async with sessions() as db:
            user = await user_repo.lock_for_authentication(db, user_id)
            assert user is not None
            user.about = "This request must roll back"
            await db.flush()
            with pytest.raises(AuthenticationError) as denied:
                await asyncio.wait_for(_service(db)._consume_factor(user, _wrong_totp(seed)), 5)
            assert denied.value.details == {"reason": "mfa_invalid_code"}
            await db.rollback()
        async with sessions() as verify:
            attempts = await verify.get(UserMfaAttempts, user_id)
            user = await user_repo.get_by_id(verify, user_id)
            assert attempts is not None and attempts.totp_failures == 1
            assert attempts.recovery_failures == 0 and attempts.totp_locked_at is None
            assert user is not None and user.about is None
    finally:
        await one_connection.dispose()


@pytest.mark.parametrize("factor", ["totp", "recovery"])
async def test_parallel_failures_lock_at_the_account_limit_without_overspending(
    engine: AsyncEngine,
    factor: str,
) -> None:
    user_id, seed = await _account(engine)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions.begin() as setup:
        setup.add(
            UserMfaAttempts(
                user_id=user_id,
                totp_failures=99 if factor == "totp" else 0,
                recovery_failures=99 if factor == "recovery" else 0,
            )
        )

    async def fail() -> None:
        async with sessions() as db:
            user = await user_repo.lock_for_authentication(db, user_id)
            assert user is not None
            with pytest.raises(AuthenticationError) as denied:
                await _service(db)._consume_factor(
                    user, _wrong_totp(seed) if factor == "totp" else "not-a-recovery-code"
                )
            assert denied.value.details == {"reason": "mfa_factor_locked", "factor": factor}
            await db.rollback()

    await asyncio.wait_for(asyncio.gather(fail(), fail()), 10)
    async with sessions() as verify:
        attempts = await verify.get(UserMfaAttempts, user_id)
        assert attempts is not None
        assert attempts.totp_failures == (100 if factor == "totp" else 0)
        assert attempts.recovery_failures == (100 if factor == "recovery" else 0)
        assert (attempts.totp_locked_at is not None) is (factor == "totp")
        assert (attempts.recovery_locked_at is not None) is (factor == "recovery")
        assert (
            await verify.scalar(
                select(func.count())
                .select_from(AppAdminAuditLog)
                .where(
                    AppAdminAuditLog.action == "user.mfa_factor_locked",
                    AppAdminAuditLog.target_id == str(user_id),
                )
            )
            == 1
        )


@pytest.mark.parametrize("factor", ["totp", "recovery"])
async def test_a_locked_method_is_refused_before_even_checking_a_correct_code(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch, factor: str
) -> None:
    from unittest.mock import AsyncMock

    user_id, seed = await _account(engine)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions.begin() as setup:
        setup.add(
            UserMfaAttempts(
                user_id=user_id,
                totp_failures=100 if factor == "totp" else 0,
                recovery_failures=100 if factor == "recovery" else 0,
                totp_locked_at=datetime.now(UTC) if factor == "totp" else None,
                recovery_locked_at=datetime.now(UTC) if factor == "recovery" else None,
            )
        )
    check = AsyncMock(side_effect=AssertionError("A locked method must not validate a code"))
    monkeypatch.setattr(MfaService, "_consume_unlocked_factor", check)
    async with sessions.begin() as db:
        user = await user_repo.lock_for_authentication(db, user_id)
        assert user is not None
        code = pyotp.TOTP(seed).now() if factor == "totp" else _RECOVERY
        with pytest.raises(AuthenticationError) as denied:
            await _service(db)._consume_factor(user, code)
        assert denied.value.details == {"reason": "mfa_factor_locked", "factor": factor}
    check.assert_not_awaited()


@pytest.mark.parametrize("factor", ["totp", "recovery"])
async def test_the_other_valid_method_resets_both_budgets_without_replacing_enrollment(
    engine: AsyncEngine, factor: str
) -> None:
    user_id, seed = await _account(engine)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions.begin() as setup:
        setup.add(
            UserMfaAttempts(
                user_id=user_id,
                totp_failures=99 if factor == "totp" else 100,
                recovery_failures=99 if factor == "recovery" else 100,
                totp_locked_at=datetime.now(UTC) if factor != "totp" else None,
                recovery_locked_at=datetime.now(UTC) if factor != "recovery" else None,
            )
        )
    async with sessions.begin() as db:
        user = await user_repo.lock_for_authentication(db, user_id)
        assert user is not None
        before = (user.totp_secret, user.totp_secret_key_version, user.credential_version)
        code = pyotp.TOTP(seed).now() if factor == "totp" else _RECOVERY
        await _service(db)._consume_factor(user, code)
        assert (user.totp_secret, user.totp_secret_key_version, user.credential_version) == before
        if factor == "recovery":
            assert user.totp_recovery_hashes == []
    async with sessions() as verify:
        attempts = await verify.get(UserMfaAttempts, user_id)
        assert attempts is not None
        assert attempts.totp_failures == attempts.recovery_failures == 0
        assert attempts.totp_locked_at is attempts.recovery_locked_at is None


async def test_fresh_challenges_and_replaced_seed_do_not_reset_either_budget(
    engine: AsyncEngine,
) -> None:
    user_id, seed = await _account(engine)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions.begin() as db:
        user = await user_repo.lock_for_authentication(db, user_id)
        assert user is not None
        service = _service(db)
        for code in (_wrong_totp(seed), "not-a-recovery-code"):
            with pytest.raises(AuthenticationError):
                await service._consume_factor(user, code)
        first = await service.start_sign_in(user)
        second = await service.start_sign_in(user)
        assert first is not None and second is not None and first.challenge != second.challenge
        replacement = seal(pyotp.random_base32(), scope=VaultScope.user(user.id))
        user.totp_secret = replacement.ciphertext
        user.totp_secret_key_version = replacement.key_version
    async with sessions() as verify:
        attempts = await verify.get(UserMfaAttempts, user_id)
        assert attempts is not None
        assert attempts.totp_failures == attempts.recovery_failures == 1


async def test_operator_unlock_changes_counters_only_and_audits_recovery(
    engine: AsyncEngine,
) -> None:
    user_id, _ = await _account(engine)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions.begin() as setup:
        user = await user_repo.get_by_id(setup, user_id)
        assert user is not None
        before = (
            user.totp_secret,
            user.totp_last_step,
            user.totp_recovery_hashes,
            user.credential_version,
        )
        setup.add(
            UserMfaAttempts(
                user_id=user_id,
                totp_failures=100,
                recovery_failures=100,
                totp_locked_at=datetime.now(UTC),
                recovery_locked_at=datetime.now(UTC),
            )
        )
    await unlock_factor_attempts(user_id, reason="Owner identity checked by the local operator")
    async with sessions() as verify:
        user = await user_repo.get_by_id(verify, user_id)
        attempts = await verify.get(UserMfaAttempts, user_id)
        assert user is not None and attempts is not None
        assert (
            user.totp_secret,
            user.totp_last_step,
            user.totp_recovery_hashes,
            user.credential_version,
        ) == before
        assert attempts.totp_failures == attempts.recovery_failures == 0
        assert attempts.totp_locked_at is attempts.recovery_locked_at is None
        entry = await verify.scalar(
            select(AppAdminAuditLog).where(
                AppAdminAuditLog.action == "user.mfa_factor_unlocked",
                AppAdminAuditLog.target_id == str(user_id),
            )
        )
        assert entry is not None and entry.details == {
            "via": "operator_command",
            "reason": "Owner identity checked by the local operator",
        }
