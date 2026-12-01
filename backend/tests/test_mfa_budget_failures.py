"""Unavailable or cancelled budget writes never turn into a successful factor check."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.redis import RedisClient
from app.core.exceptions import BadRequestError, DatabaseError, NotFoundError
from app.db.models.user import User
from app.services import mfa
from app.services.session import SessionService

pytestmark = [pytest.mark.anyio, pytest.mark.security]


@pytest.mark.parametrize("cancelled", [False, True])
async def test_failed_security_boundary_closes_its_context_and_never_checks_a_factor(
    monkeypatch: pytest.MonkeyPatch, cancelled: bool
) -> None:
    opened, closed = asyncio.Event(), asyncio.Event()
    db = AsyncMock(spec=AsyncSession)

    @asynccontextmanager
    async def security_transaction() -> AsyncIterator[AsyncSession]:
        try:
            yield db
        finally:
            closed.set()

    async def unavailable(_db: AsyncSession, _user_id: object) -> None:
        opened.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(mfa, "get_independent_db_context", security_transaction)
    monkeypatch.setattr(mfa, "_ATTEMPT_WRITE_SECONDS", 30 if cancelled else 0.01)
    monkeypatch.setattr(mfa.user_repo, "lock_mfa_attempts", unavailable)
    service = mfa.MfaService(db, RedisClient(), SessionService(db))
    check = AsyncMock()
    monkeypatch.setattr(service, "_consume_unlocked_factor", check)
    user = User(id=uuid4(), totp_secret="Never decrypted")
    task = asyncio.create_task(service._consume_factor(user, "000000"))
    await opened.wait()
    if cancelled:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    else:
        with pytest.raises(DatabaseError, match="verification state is unavailable"):
            await task
    assert closed.is_set()
    check.assert_not_awaited()


@pytest.mark.parametrize("reason", ["", " ", "x" * 501])
async def test_operator_unlock_requires_a_meaningful_bounded_audit_reason(reason: str) -> None:
    with pytest.raises(BadRequestError):
        await mfa.unlock_factor_attempts(uuid4(), reason=reason)


async def test_operator_unlock_refuses_an_unknown_account_without_creating_a_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = AsyncMock(spec=AsyncSession)

    @asynccontextmanager
    async def security_transaction() -> AsyncIterator[AsyncSession]:
        yield db

    monkeypatch.setattr(mfa, "get_independent_db_context", security_transaction)
    monkeypatch.setattr(mfa.user_repo, "get_by_id", AsyncMock(return_value=None))
    lock = AsyncMock()
    monkeypatch.setattr(mfa.user_repo, "lock_mfa_attempts", lock)
    with pytest.raises(NotFoundError):
        await mfa.unlock_factor_attempts(uuid4(), reason="Recovery verified")
    lock.assert_not_awaited()


async def test_operator_unlock_rejects_a_pasted_credential_before_any_security_write(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    credential = "sk-proj-" + "A1b2" * 10
    transaction, audit = MagicMock(), AsyncMock()
    monkeypatch.setattr(mfa, "get_independent_db_context", transaction)
    monkeypatch.setattr(mfa, "record_audit", audit)
    with pytest.raises(BadRequestError) as denied:
        await mfa.unlock_factor_attempts(uuid4(), reason=f"Owner sent {credential}")
    assert credential not in denied.value.message
    assert credential not in str(denied.value.details)
    transaction.assert_not_called()
    audit.assert_not_awaited()
