"""A Desktop snooze changes only its account, without an organization dependency."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.user import User
from app.repositories import user as users

pytestmark = [pytest.mark.anyio, pytest.mark.security]


async def test_desktop_snooze_updates_only_the_named_account(db: AsyncSession) -> None:
    owner = User(email=f"{uuid4()}@example.com", is_active=True)
    other = User(email=f"{uuid4()}@example.com", is_active=True)
    db.add_all([owner, other])
    await db.flush()
    until = datetime.now(UTC) + timedelta(days=14)
    assert await users.set_desktop_install_snooze(db, user_id=owner.id, until=until) is owner
    await db.refresh(other)
    assert owner.desktop_install_snoozed_until == until
    assert other.desktop_install_snoozed_until is None
    assert await users.set_desktop_install_snooze(db, user_id=uuid4(), until=until) is None
