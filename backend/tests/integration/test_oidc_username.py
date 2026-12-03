"""One identity provider username, one account (#3736).

A Matrix sender is linked to whoever holds `users.oidc_username`, so the column
has to name one person. Here rather than in the unit suite because both halves
are Postgres's answer: the unique index refusing a second holder, and the
release-then-take that lets a later sign-in claim a name an earlier account held.
"""

import uuid

import pytest
from sqlalchemy.exc import IntegrityError

from app.db.models.user import User
from app.repositories import user as user_repo
from app.services.user import UserService

pytestmark = pytest.mark.anyio


async def _user(db, *, username: str | None = None) -> User:
    user = User(
        id=uuid.uuid4(),
        email=f"{uuid.uuid4().hex}@example.com",
        is_active=True,
        oauth_provider="oidc",
        oauth_id=uuid.uuid4().hex,
        oidc_username=username,
    )
    db.add(user)
    await db.flush()
    return user


@pytest.mark.security
async def test_two_accounts_cannot_hold_one_username(db) -> None:
    await _user(db, username="alice")
    with pytest.raises(IntegrityError):
        await _user(db, username="alice")


async def test_accounts_without_a_username_do_not_collide(db) -> None:
    await _user(db)
    await _user(db)


async def test_a_later_sign_in_takes_the_username_from_its_earlier_holder(db) -> None:
    """A provider that recreated an account, or gave a freed name to somebody
    else, is believed: the account it names now is the one a vouch reaches."""
    earlier = await _user(db, username="alice")
    later = await _user(db)

    await UserService(db).record_oidc_username(later, "Alice")
    await db.refresh(earlier)

    assert earlier.oidc_username is None
    assert (await user_repo.get_by_oidc_username(db, "alice")).id == later.id
