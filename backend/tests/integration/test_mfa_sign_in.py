"""Concurrency guarantees that require PostgreSQL's account row lock."""

import asyncio
from hashlib import sha256

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.clients.redis import RedisClient
from app.core.exceptions import AuthenticationError
from app.core.vault import VaultScope, seal
from app.repositories import user as user_repo
from app.services.mfa import MfaService
from app.services.session import SessionService

pytestmark = [pytest.mark.anyio, pytest.mark.security]

_RECOVERY_CODE = "5d137007557843aba815a54377c7e55f"


class PendingSignIns(RedisClient):
    def __init__(self) -> None:
        super().__init__()
        self.values: dict[str, str] = {}

    async def set(self, key: str, value: str, ttl: int | None = None, nx: bool = False) -> bool:
        self.values[key] = value
        return True

    async def get(self, key: str) -> str | None:
        return self.values.get(key)

    async def delete_if_equal(self, key: str, value: str) -> bool:
        if self.values.get(key) != value:
            return False
        del self.values[key]
        return True


def _mfa(db: AsyncSession, pending: PendingSignIns) -> MfaService:
    return MfaService(db, pending, SessionService(db))


async def test_two_sign_ins_cannot_spend_the_same_recovery_code(engine: AsyncEngine) -> None:
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    pending = PendingSignIns()
    async with sessions.begin() as db:
        user = await user_repo.create(db, email="mfa@example.com", hashed_password=None)
        user_id = user.id
        sealed = seal("unused-totp-seed", scope=VaultScope.user(user.id))
        user.totp_secret = sealed.ciphertext
        user.totp_secret_key_version = sealed.key_version
        user.totp_recovery_hashes = [sha256(_RECOVERY_CODE.encode()).hexdigest()]
        service = _mfa(db, pending)
        first = await service.start_sign_in(user)
        second = await service.start_sign_in(user)
        assert first is not None and second is not None

    loaded_before_spend = asyncio.Event()
    first_spent = asyncio.Event()
    about_to_verify = asyncio.Event()

    async def competing_sign_in() -> None:
        async with sessions.begin() as db:
            service = _mfa(db, pending)
            # The second session deliberately keeps the stale row in its identity map.
            stale = await user_repo.get_by_id(db, user_id)
            assert stale is not None and stale.totp_recovery_hashes
            loaded_before_spend.set()
            await first_spent.wait()
            proof = await service.read_sign_in(second.challenge)
            about_to_verify.set()
            with pytest.raises(AuthenticationError, match="already been used"):
                await service.finish_sign_in(second.challenge, proof, _RECOVERY_CODE)

    async with asyncio.TaskGroup() as tasks:
        tasks.create_task(competing_sign_in())
        await loaded_before_spend.wait()
        async with sessions.begin() as db:
            service = _mfa(db, pending)
            proof = await service.read_sign_in(first.challenge)
            winner = await service.finish_sign_in(first.challenge, proof, _RECOVERY_CODE)
            assert winner.totp_recovery_hashes == []
            first_spent.set()
            await about_to_verify.wait()
