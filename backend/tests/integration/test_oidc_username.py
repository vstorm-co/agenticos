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
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import settings
from app.core.oauth import identity_key
from app.db.models.channel_identity import ChannelIdentity
from app.db.models.oidc_username import OidcUsername
from app.db.models.user import User
from app.repositories import channel_identity_repo, channel_link_request_repo, oidc_username_repo
from app.services.channel_link import ChannelLinkService
from app.services.user import UserService

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def oidc_issuer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "OIDC_ISSUER", "https://id.example.org/current")


async def _user(db: AsyncSession) -> User:
    user = User(
        id=uuid.uuid4(),
        email=f"{uuid.uuid4().hex}@example.com",
        is_active=True,
        oauth_provider="oidc",
        oauth_id=identity_key("oidc", uuid.uuid4().hex),
    )
    db.add(user)
    await db.flush()
    return user


async def _holder(db: AsyncSession, name: str) -> uuid.UUID | None:
    user = await oidc_username_repo.holder(db, username=name)
    return user.id if user is not None else None


async def _matrix_identity(
    db: AsyncSession, localpart: str = "ada", *, server_url: str = "https://matrix.example.org"
) -> ChannelIdentity:
    identity = ChannelIdentity(
        platform="matrix", platform_user_id=f"@{localpart}:example.org", server_url=server_url
    )
    db.add(identity)
    await db.flush()
    return identity


async def test_the_first_account_to_present_a_name_holds_it(db: AsyncSession) -> None:
    ada = await _user(db)

    await UserService(db).record_oidc_username(ada, "ada")
    await UserService(db).record_oidc_username(ada, "ada")

    assert await _holder(db, "ada") == ada.id
    assert await oidc_username_repo.current_of(db, user_id=ada.id) == "ada"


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


@pytest.mark.security
async def test_a_name_that_cannot_be_a_localpart_is_recorded_as_none(db: AsyncSession) -> None:
    ada = await _user(db)
    await UserService(db).record_oidc_username(ada, "ada")

    await UserService(db).record_oidc_username(ada, "ada lovelace")

    assert await oidc_username_repo.current_of(db, user_id=ada.id) is None
    assert await _holder(db, "ada") is None


@pytest.mark.security
async def test_one_account_cannot_hold_two_names(db: AsyncSession) -> None:
    ada = await _user(db)
    db.add(OidcUsername(username="ada", user_id=ada.id))
    await db.flush()
    db.add(OidcUsername(username="lovelace", user_id=ada.id))
    with pytest.raises(IntegrityError):
        await db.flush()


@pytest.mark.security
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


@pytest.mark.security
async def test_a_name_that_comes_to_name_nobody_undoes_the_links_made_by_it(
    db: AsyncSession,
) -> None:
    """The first account to present `ada` here need not be the person the
    homeserver gave `@ada`. When a second account presents it, the link the
    vouch made through it goes too: the sender uses `link` like anybody."""
    first, second = await _user(db), await _user(db)
    await UserService(db).record_oidc_username(first, "ada")
    identity = await _matrix_identity(db)
    assert await ChannelLinkService(db).link_vouched_username(identity, "ada") is True
    assert identity.user_id == first.id and identity.vouched_username == "ada"
    linked_generation = identity.authorization_generation

    await UserService(db).record_oidc_username(second, "ada")

    await db.refresh(identity)
    assert identity.user_id is None and identity.vouched_username is None
    assert identity.authorization_generation != linked_generation
    assert identity.vouch_declined is False


async def test_a_renamed_holder_keeps_the_link_its_old_name_made(db: AsyncSession) -> None:
    """The homeserver kept `@ada` with them, so the link still names the right
    person; the old name only stops linking anybody new."""
    renamed = await _user(db)
    await UserService(db).record_oidc_username(renamed, "ada")
    identity = await _matrix_identity(db)
    await ChannelLinkService(db).link_vouched_username(identity, "ada")

    await UserService(db).record_oidc_username(renamed, "ada.lovelace")

    await db.refresh(identity)
    assert identity.user_id == renamed.id


async def test_a_link_its_owner_made_is_not_undone_with_the_name(db: AsyncSession) -> None:
    """Linked by the person themselves, the identity no longer rests on the name."""
    first, second = await _user(db), await _user(db)
    await UserService(db).record_oidc_username(first, "ada")
    identity = await _matrix_identity(db)
    await ChannelLinkService(db).link_vouched_username(identity, "ada")
    await channel_identity_repo.update(db, db_identity=identity, update_data={"user_id": first.id})
    assert identity.vouched_username is None

    await UserService(db).record_oidc_username(second, "ada")

    await db.refresh(identity)
    assert identity.user_id == first.id


async def test_a_vouch_does_not_link_an_identity_already_linked(db: AsyncSession) -> None:
    """Two first messages in two chats both read the sender unlinked; the second
    must not link again and void what the first one issued."""
    ada, other = await _user(db), await _user(db)
    identity = await _matrix_identity(db)
    assert await channel_identity_repo.link_vouched(
        db, identity=identity, user_id=ada.id, vouched_username="ada"
    )
    generation = identity.authorization_generation

    again = await channel_identity_repo.link_vouched(
        db, identity=identity, user_id=other.id, vouched_username="ada"
    )

    assert again is False
    assert identity.user_id == ada.id
    assert identity.authorization_generation == generation


@pytest.mark.security
async def test_a_vouch_does_not_link_an_identity_its_owner_unlinked(db: AsyncSession) -> None:
    ada = await _user(db)
    identity = await _matrix_identity(db)
    identity.vouch_declined = True
    await db.flush()

    assert not await channel_identity_repo.link_vouched(
        db, identity=identity, user_id=ada.id, vouched_username="ada"
    )
    assert identity.user_id is None


@pytest.mark.security
async def test_only_an_unlink_on_the_mapped_homeserver_holds_under_every_url(
    db: AsyncSession,
) -> None:
    """The owner's unlink on the mapped homeserver holds under every homeserver
    URL, such as the fresh row a moved bot starts. An unlink sent through another
    homeserver - which can forge the user id - holds only on its own row."""
    mapped = await _matrix_identity(db, server_url="https://old.example.org")
    mapped.vouch_declined = mapped.vouch_declined_everywhere = True
    forged = await _matrix_identity(db, "bob", server_url="https://matrix.attacker.example")
    forged.vouch_declined = True
    await db.flush()

    assert await channel_identity_repo.declined_everywhere(
        db, platform="matrix", platform_user_id="@ada:example.org"
    )
    assert not await channel_identity_repo.declined_everywhere(
        db, platform="matrix", platform_user_id="@bob:example.org"
    )


@pytest.mark.security
async def test_relink_on_mapped_homeserver_restores_global_consent(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    old_url = "https://old.example.org"
    new_url = "https://matrix.example.org"
    other_url = "https://unmapped.example.org"
    monkeypatch.setattr(settings, "MATRIX_OIDC_HOMESERVERS", {"example.org": new_url})
    old = await _matrix_identity(db, server_url=old_url)
    await channel_identity_repo.unlink_declining(db, identity=old, everywhere=True)
    unrelated = await _matrix_identity(db, "bob", server_url=old_url)
    await channel_identity_repo.unlink_declining(db, identity=unrelated, everywhere=True)
    user = await _user(db)
    service = ChannelLinkService(db)

    for homeserver in (other_url, new_url):
        request = await channel_link_request_repo.create(
            db,
            token=uuid.uuid4().hex,
            platform="matrix",
            platform_user_id=old.platform_user_id,
            platform_username=None,
            platform_display_name=None,
            expires_at=datetime.now(UTC) + timedelta(minutes=15),
            server_url=homeserver,
        )
        assert await service.confirm(request.token, user.id) is not None
        assert await channel_identity_repo.declined_everywhere(
            db, platform="matrix", platform_user_id=old.platform_user_id
        ) is (homeserver != new_url)

    assert await channel_identity_repo.declined_everywhere(
        db, platform="matrix", platform_user_id=unrelated.platform_user_id
    )
    await db.refresh(old)
    assert old.vouch_declined


@pytest.mark.security
async def test_issuer_rotation_leaves_the_previous_holder_unlinked(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    old_holder = await _user(db)
    await UserService(db).record_oidc_username(old_holder, "ada")
    monkeypatch.setattr(settings, "OIDC_ISSUER", "https://id.example.org/next")
    sender = await _matrix_identity(db)

    assert not await ChannelLinkService(db).link_vouched_username(sender, "ada")
    assert sender.user_id is None


@pytest.mark.security
async def test_a_contest_racing_a_vouch_undoes_the_link_once_it_commits(
    engine: AsyncEngine,
) -> None:
    """The vouch holds the name's row from reading its holder until it commits,
    so a sign-in contesting the name waits, and then undoes the new link too."""
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions() as setup:
        first, second = await _user(setup), await _user(setup)
        await UserService(setup).record_oidc_username(first, "ada")
        identity = await _matrix_identity(setup)
        await setup.commit()

    async with sessions() as vouch, sessions() as sign_in:
        holder = await oidc_username_repo.holder(vouch, username="ada", lock=True)
        assert holder is not None and holder.id == first.id
        contest = asyncio.create_task(UserService(sign_in).record_oidc_username(second, "ada"))
        await asyncio.sleep(0.2)
        assert not contest.done(), "the contest should wait for the vouch's read of the name"
        linked = await vouch.get(ChannelIdentity, identity.id)
        assert linked is not None
        assert await channel_identity_repo.link_vouched(
            vouch, identity=linked, user_id=first.id, vouched_username="ada"
        )
        await vouch.commit()
        await contest
        await sign_in.commit()

    async with sessions() as check:
        after = await check.get(ChannelIdentity, identity.id)
        assert after is not None and after.user_id is None and after.vouched_username is None
