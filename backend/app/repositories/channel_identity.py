"""ChannelIdentity repository (PostgreSQL async)."""

from collections.abc import Collection
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy import update as sql_update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.channel_identity import ChannelIdentity
from app.db.models.organization import OrganizationMember
from app.db.models.user import User


def require_identity_scope(platform: str, server_url: str) -> None:
    """Refuse an unscoped Matrix lookup rather than trusting legacy global links."""
    if platform == "matrix" and not server_url:
        raise ValueError("Matrix identities require a homeserver scope")


async def get_by_id(
    db: AsyncSession, identity_id: UUID, *, fresh: bool = False
) -> ChannelIdentity | None:
    """Get a channel identity by ID."""
    return await db.get(ChannelIdentity, identity_id, populate_existing=fresh)


async def get_by_platform_user(
    db: AsyncSession,
    platform: str,
    platform_user_id: str,
    *,
    server_url: str = "",
    for_update: bool = False,
) -> ChannelIdentity | None:
    """Get identity by platform + platform_user_id, locked when `for_update`."""
    require_identity_scope(platform, server_url)
    query = select(ChannelIdentity).where(
        ChannelIdentity.platform == platform,
        ChannelIdentity.platform_user_id == platform_user_id,
        ChannelIdentity.server_url == server_url,
    )
    if for_update:
        query = query.with_for_update().execution_options(populate_existing=True)
    result = await db.execute(query)
    return result.scalar_one_or_none()


async def list_for_user(db: AsyncSession, *, user_id: UUID) -> list[ChannelIdentity]:
    """Every chat account this person has connected, oldest first.

    Ordered so the list does not reshuffle between visits: these rows are
    identical at a glance apart from the platform, and a list that reorders
    itself is one somebody unlinks the wrong row from.
    """
    result = await db.execute(
        select(ChannelIdentity)
        .where(ChannelIdentity.user_id == user_id)
        .order_by(ChannelIdentity.created_at)
    )
    return list(result.scalars().all())


async def create(
    db: AsyncSession,
    *,
    platform: str,
    platform_user_id: str,
    platform_username: str | None = None,
    platform_display_name: str | None = None,
    user_id: UUID | None = None,
    server_url: str = "",
) -> ChannelIdentity:
    """Create a new channel identity."""
    require_identity_scope(platform, server_url)
    identity = ChannelIdentity(
        platform=platform,
        platform_user_id=platform_user_id,
        server_url=server_url,
        platform_username=platform_username,
        platform_display_name=platform_display_name,
        user_id=user_id,
    )
    db.add(identity)
    await db.flush()
    await db.refresh(identity)
    return identity


async def get_or_create(
    db: AsyncSession,
    *,
    platform: str,
    platform_user_id: str,
    platform_username: str | None = None,
    platform_display_name: str | None = None,
    user_id: UUID | None = None,
    server_url: str = "",
) -> ChannelIdentity:
    """The identity for this platform user, inserted once under contention.

    One person messaging two chats at once produces two webhooks whose sessions
    race here: both miss the `SELECT`, both `INSERT`, and the second violates
    `uq_channel_identity_platform_user` - the whole event fails and the user gets
    no reply (#17). The router's in-process lock does not help, because it is
    keyed on the chat, not on the identity, so the two webhooks hold different
    locks.

    The insert runs only on a miss, so an existing identity - every message after
    the first - is a plain read that writes nothing and holds no lock. That matters
    because the whole inbound message runs in one transaction, right through the
    agent's model call, and the identity is keyed per platform user rather than per
    chat: anything that wrote or locked the row here would hold it across the LLM
    call and serialise a user active in two chats at once.

    On the miss the insert closes the creation race with `ON CONFLICT DO NOTHING`
    and a re-`SELECT`. `DO NOTHING` waits on a concurrent *uncommitted* insert of
    the same key - it cannot decide whether to insert until that transaction ends -
    so by the time it returns the other row is committed, and the re-`SELECT`, a
    fresh statement under `READ COMMITTED`, reads it. The loser writes nothing and
    takes no row lock, so it does not hold one through its own run; `DO UPDATE`
    would, which is the difference on a first-message burst. The row is always
    present by the `SELECT` - inserted here, or committed by the winner this one
    lost to - so `scalar_one` cannot come up empty, and an existing `user_id`,
    username or display name is left untouched.
    """
    existing = await get_by_platform_user(db, platform, platform_user_id, server_url=server_url)
    if existing is not None:
        return existing

    insert_stmt = pg_insert(ChannelIdentity).values(
        platform=platform,
        platform_user_id=platform_user_id,
        server_url=server_url,
        platform_username=platform_username,
        platform_display_name=platform_display_name,
        user_id=user_id,
    )
    await db.execute(
        insert_stmt.on_conflict_do_nothing(
            index_elements=["platform", "platform_user_id", "server_url"]
        )
    )
    result = await db.execute(
        select(ChannelIdentity).where(
            ChannelIdentity.platform == platform,
            ChannelIdentity.platform_user_id == platform_user_id,
            ChannelIdentity.server_url == server_url,
        )
    )
    return result.scalar_one()


async def update(
    db: AsyncSession,
    *,
    db_identity: ChannelIdentity,
    update_data: dict,
) -> ChannelIdentity:
    """Update a channel identity.

    A change of `user_id` that does not say it is a vouch's also forgets the
    username a vouch linked it by: the link it described is gone.
    """
    if "user_id" in update_data:
        db_identity.authorization_generation = uuid4()
        update_data = {"vouched_username": None, **update_data}
    for field, value in update_data.items():
        setattr(db_identity, field, value)
    db.add(db_identity)
    await db.flush()
    await db.refresh(db_identity)
    return db_identity


async def link_vouched(
    db: AsyncSession, *, identity: ChannelIdentity, user_id: UUID, vouched_username: str | None
) -> bool:
    """Link `identity` to `user_id` for a vouch, if it is still unlinked and not declined.

    Conditional, unlike `update`: two first messages from one sender in two chats
    both read the identity unlinked, and the second must not link it again with a
    new `authorization_generation` - that would void what the first one issued.
    The identity is refreshed either way, so the caller sees who it names now.
    """
    result = await db.execute(
        sql_update(ChannelIdentity)
        .where(
            ChannelIdentity.id == identity.id,
            ChannelIdentity.user_id.is_(None),
            ChannelIdentity.vouch_declined.is_(False),
        )
        .values(
            user_id=user_id, vouched_username=vouched_username, authorization_generation=uuid4()
        )
        .returning(ChannelIdentity.id)
        .execution_options(synchronize_session=False)
    )
    linked = result.scalar_one_or_none() is not None
    await db.refresh(identity)
    return linked


async def unlink_declining(
    db: AsyncSession, *, identity: ChannelIdentity, everywhere: bool
) -> None:
    """Unlink `identity` and decline any platform's vouch for it (#3736).

    `everywhere`: the unlink also holds under the account's other homeserver
    URLs (`identity_scope.unlink_holds_everywhere`).
    """
    await update(
        db,
        db_identity=identity,
        update_data={
            "user_id": None,
            "vouch_declined": True,
            "vouch_declined_everywhere": everywhere,
        },
    )


async def declined_everywhere(db: AsyncSession, *, platform: str, platform_user_id: str) -> bool:
    """Whether this chat account's owner unlinked it where the unlink holds everywhere.

    A Matrix account has one row per homeserver URL its bots used, so a bot moved
    to a new URL starts a fresh row; an unlink made on the mapped homeserver
    still holds there (`vouch_declined_everywhere`).
    """
    result = await db.execute(
        select(ChannelIdentity.id)
        .where(
            ChannelIdentity.platform == platform,
            ChannelIdentity.platform_user_id == platform_user_id,
            ChannelIdentity.vouch_declined_everywhere.is_(True),
        )
        .limit(1)
    )
    return result.first() is not None


async def clear_global_declines(db: AsyncSession, *, identity: ChannelIdentity) -> None:
    """Restore consent across homeserver URLs after a confirmed link on the mapped server."""
    await db.execute(
        sql_update(ChannelIdentity)
        .where(
            ChannelIdentity.platform == identity.platform,
            ChannelIdentity.platform_user_id == identity.platform_user_id,
            ChannelIdentity.vouch_declined_everywhere.is_(True),
        )
        .values(vouch_declined_everywhere=False)
    )


async def unlink_vouched_by(db: AsyncSession, *, username: str) -> list[UUID]:
    """Undo every link a vouch made by `username`; the ids of the identities unlinked.

    For a name a second account presented: whoever it linked may not be the
    person the homeserver gave that localpart. Not declined - the owner did not
    unlink it, and the name no longer links anybody anyway.
    """
    result = await db.execute(
        sql_update(ChannelIdentity)
        .where(ChannelIdentity.vouched_username == username)
        .values(
            user_id=None, vouched_username=None, authorization_generation=func.gen_random_uuid()
        )
        .returning(ChannelIdentity.id)
        .execution_options(synchronize_session=False)
    )
    return list(result.scalars())


async def linked_active_platform_user_ids(
    db: AsyncSession,
    *,
    platform: str,
    platform_user_ids: Collection[str],
    organization_id: UUID,
    server_url: str = "",
) -> set[str]:
    """Which of these platform accounts are linked to an active member of the org.

    The batch question the thread backfill asks under a link-required policy: an
    author it cannot tie to a member who can still sign in must not be quoted into
    the prompt, the same rule the whitelist filter already keeps (#1457). Joined
    through `User.is_active` like `member_repo.get_active`, so a linked account
    whose member is deactivated is absent from the set, not admitted.
    """
    require_identity_scope(platform, server_url)
    if not platform_user_ids:
        return set()
    result = await db.execute(
        select(ChannelIdentity.platform_user_id)
        .join(OrganizationMember, OrganizationMember.user_id == ChannelIdentity.user_id)
        .join(User, User.id == ChannelIdentity.user_id)
        .where(
            ChannelIdentity.platform == platform,
            ChannelIdentity.platform_user_id.in_(list(platform_user_ids)),
            ChannelIdentity.server_url == server_url,
            ChannelIdentity.user_id.is_not(None),
            OrganizationMember.organization_id == organization_id,
            User.is_active.is_(True),
        )
    )
    return set(result.scalars().all())
