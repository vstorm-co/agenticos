"""One identity provider username, one account, for good (#3736).

A Matrix homeserver that imports its localparts from `preferred_username` binds
`@alice` to whoever registered as `alice` first and keeps it there. So a name
here never moves to a second account: a second account presenting it, or its
holder presenting another name, leaves it naming nobody. Here rather than in the
unit suite because every rule is Postgres's answer: the upsert's conflict, the
`SET NULL` of a deleted holder, and two sign-ins racing for one name.
"""

import asyncio
import uuid

import pytest
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.db.models.oidc_username import OidcUsername
from app.db.models.user import User
from app.repositories import oidc_username_repo
from app.services.user import UserService

pytestmark = pytest.mark.anyio


async def _user(db: AsyncSession) -> User:
    user = User(
        id=uuid.uuid4(),
        email=f"{uuid.uuid4().hex}@example.com",
        is_active=True,
        oauth_provider="oidc",
        oauth_id=uuid.uuid4().hex,
    )
    db.add(user)
    await db.flush()
    return user


async def _holder(db: AsyncSession, name: str) -> uuid.UUID | None:
    user = await oidc_username_repo.holder(db, name)
    return user.id if user is not None else None


async def test_the_first_account_to_present_a_name_holds_it(db: AsyncSession) -> None:
    ada = await _user(db)

    await UserService(db).record_oidc_username(ada, "ada")
    await UserService(db).record_oidc_username(ada, "ada")

    assert await _holder(db, "ada") == ada.id
    assert await oidc_username_repo.current_of(db, ada.id) == "ada"


@pytest.mark.security
async def test_a_second_account_presenting_a_name_leaves_it_naming_nobody(
    db: AsyncSession,
) -> None:
    """The provider renamed somebody or gave a freed name away; the homeserver
    did not move `@ada`. Neither account is believed, now or later."""
    first, second = await _user(db), await _user(db)
    await UserService(db).record_oidc_username(first, "ada")

    await UserService(db).record_oidc_username(second, "ada")
    assert await _holder(db, "ada") is None

    await UserService(db).record_oidc_username(first, "ada")
    assert await _holder(db, "ada") is None


@pytest.mark.security
async def test_a_name_its_holder_stopped_using_never_names_anybody_else(db: AsyncSession) -> None:
    """`@ada` may still be the renamed person's account, so the freed name
    does not go to the next account the provider calls `ada`."""
    renamed, newcomer = await _user(db), await _user(db)
    await UserService(db).record_oidc_username(renamed, "ada")

    await UserService(db).record_oidc_username(renamed, "ada.lovelace")
    await UserService(db).record_oidc_username(newcomer, "ada")

    assert await _holder(db, "ada") is None
    assert await _holder(db, "ada.lovelace") == renamed.id


@pytest.mark.security
async def test_a_deleted_holder_does_not_free_the_name(db: AsyncSession) -> None:
    gone, newcomer = await _user(db), await _user(db)
    await UserService(db).record_oidc_username(gone, "ada")

    await db.execute(delete(User).where(User.id == gone.id))
    await UserService(db).record_oidc_username(newcomer, "ada")

    assert await _holder(db, "ada") is None
    row = await db.scalar(select(OidcUsername).where(OidcUsername.username == "ada"))
    assert row is not None and row.user_id is None


async def test_a_name_that_cannot_be_a_localpart_is_recorded_as_none(db: AsyncSession) -> None:
    ada = await _user(db)
    await UserService(db).record_oidc_username(ada, "ada")

    await UserService(db).record_oidc_username(ada, "ada lovelace")

    assert await oidc_username_repo.current_of(db, ada.id) is None
    assert await _holder(db, "ada") is None


@pytest.mark.security
async def test_one_account_cannot_hold_two_names(db: AsyncSession) -> None:
    ada = await _user(db)
    db.add(OidcUsername(username="ada", user_id=ada.id))
    await db.flush()
    db.add(OidcUsername(username="lovelace", user_id=ada.id))
    with pytest.raises(IntegrityError):
        await db.flush()


async def test_two_sign_ins_racing_for_one_name_both_succeed_and_neither_holds_it(
    engine: AsyncEngine,
) -> None:
    """The second insert waits on the first's row and then empties it, rather
    than failing its sign-in on a unique violation."""
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions() as setup:
        first, second = await _user(setup), await _user(setup)
        await setup.commit()

    async with sessions() as one, sessions() as two:
        await UserService(one).record_oidc_username(first, "ada")
        racing = asyncio.create_task(UserService(two).record_oidc_username(second, "ada"))
        await asyncio.sleep(0.2)
        assert not racing.done(), "the second insert should wait on the first's row"
        await one.commit()
        await racing
        await two.commit()

    async with sessions() as check:
        assert await _holder(check, "ada") is None
