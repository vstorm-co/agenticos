"""Sensitive session actions serialize before updating the same account row."""

import asyncio
import contextlib
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.core.exceptions import AuthenticationError
from app.db.models.user import User
from app.repositories import session_repo, user_repo
from app.services.session import SessionService, hash_token

pytestmark = [pytest.mark.anyio, pytest.mark.security]


async def test_two_recent_account_writers_wait_before_updating_their_user(
    engine: AsyncEngine,
) -> None:
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions.begin() as setup:
        user = User(email=f"{uuid4()}@example.com", hashed_password="hash", is_active=True)
        setup.add(user)
        await setup.flush()
        session = await session_repo.create(
            setup,
            user_id=user.id,
            refresh_token_hash=hash_token(uuid4().hex),
            expires_at=datetime.now(UTC) + timedelta(days=1),
            authenticated_at=datetime.now(UTC),
        )
    payload = {"sub": str(user.id), "sid": str(session.id)}
    first = sessions()
    second: asyncio.Task[None] | None = None
    second_pid: asyncio.Future[int] = asyncio.get_running_loop().create_future()
    try:
        await SessionService(first).require_recent_sign_in(payload=payload, user=user)
        first_pid = (await first.execute(text("SELECT pg_backend_pid()"))).scalar_one()

        async def write_second() -> None:
            async with sessions.begin() as db:
                loaded = await user_repo.get_by_id(db, user.id)
                assert loaded is not None
                second_pid.set_result(
                    (await db.execute(text("SELECT pg_backend_pid()"))).scalar_one()
                )
                await SessionService(db).require_recent_sign_in(payload=payload, user=loaded)
                await user_repo.update(db, db_user=loaded, update_data={"about": "second"})

        second = asyncio.create_task(write_second())
        pid = await asyncio.wait_for(second_pid, 5)
        # Observe PostgreSQL's actual wait, rather than hoping requests overlap.
        async with sessions() as observer, asyncio.timeout(5):
            while True:
                blockers = (
                    await observer.execute(text("SELECT pg_blocking_pids(:pid)"), {"pid": pid})
                ).scalar_one()
                if first_pid in blockers:
                    break
                if second.done():
                    await second
                    pytest.fail("The second writer did not wait for the account gate")
                await asyncio.sleep(0.01)
        loaded = await user_repo.get_by_id(first, user.id)
        assert loaded is not None
        await user_repo.update(first, db_user=loaded, update_data={"about": "first"})
        await first.commit()
        await asyncio.wait_for(second, 5)
        second = None
        async with sessions() as verify:
            persisted = await user_repo.get_by_id(verify, user.id)
            assert persisted is not None and persisted.about == "second"
    finally:
        await first.rollback()
        await first.close()
        if second is not None:
            second.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await second


@pytest.mark.parametrize("missing", [False, True])
async def test_a_recent_check_revalidates_the_account_after_locking(
    engine: AsyncEngine, missing: bool
) -> None:
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions.begin() as setup:
        stale = User(email=f"{uuid4()}@example.com", hashed_password="hash", is_active=True)
        setup.add(stale)
        await setup.flush()
    async with sessions.begin() as change:
        current = await user_repo.get_by_id(change, stale.id)
        assert current is not None
        if missing:
            await change.delete(current)
        else:
            current.is_active = False
    async with sessions() as db:
        with pytest.raises(AuthenticationError, match="Session has ended"):
            await SessionService(db).require_recent_sign_in(payload=None, user=stale)
