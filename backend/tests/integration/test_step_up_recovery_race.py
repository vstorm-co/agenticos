"""A credential minted while the account is being recovered does not outlive the recovery.

Recovering an account locks the person's row, ends their sessions and revokes
what acts as them. The recent-sign-in check a credential is minted under holds a
share of that row until the mint commits, so a mint racing a recovery waits for
it and then finds its session ended. Only two transactions on a real database
can show it.
"""

import asyncio
import contextlib
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.core.exceptions import StepUpRequiredError
from app.db.models.user import User
from app.repositories import session_repo, user_repo
from app.services.session import SessionService, hash_token

pytestmark = [pytest.mark.anyio, pytest.mark.security]


async def test_a_mint_racing_a_recovery_waits_and_then_finds_its_session_ended(
    engine: AsyncEngine,
) -> None:
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as setup:
        user = User(
            id=uuid.uuid4(),
            email=f"{uuid.uuid4().hex}@example.com",
            hashed_password="x",
            is_active=True,
        )
        setup.add(user)
        await setup.flush()
        row = await session_repo.create(
            setup,
            user_id=user.id,
            refresh_token_hash=hash_token(uuid.uuid4().hex),
            expires_at=datetime.now(UTC) + timedelta(days=1),
            authenticated_at=datetime.now(UTC),
        )
        await setup.commit()
    payload = {"sub": str(user.id), "sid": str(row.id)}

    recovery = factory()
    mint: asyncio.Task[None] | None = None
    try:
        await user_repo.get_by_id_for_update(recovery, user.id)

        async def check() -> None:
            async with factory() as session:
                await SessionService(session).require_recent_sign_in(payload=payload, user=user)

        mint = asyncio.create_task(check())
        await asyncio.sleep(0.4)
        assert not mint.done()

        await session_repo.deactivate_all_user_sessions(recovery, user.id)
        await recovery.commit()

        with pytest.raises(StepUpRequiredError):
            await mint
        mint = None
    finally:
        if mint is not None:
            mint.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await mint
        await recovery.close()
