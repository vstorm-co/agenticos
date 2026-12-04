"""The OIDC provider's usernames and the one account each may link (#3736).

Each write is one statement that cannot conflict: two sign-ins presenting the
same new name at once queue on the primary key, and the second one finds the
first's row and empties it, instead of failing the sign-in on a unique index.
"""

from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.oidc_username import OidcUsername
from app.db.models.user import User


async def holder(db: AsyncSession, *, username: str, lock: bool = False) -> User | None:
    """The one account `username` names, or None where it names nobody.

    With `lock`, holds the name's row until the transaction ends, so a sign-in
    contesting it waits for a link made by it to commit - and then undoes that
    link too.
    """
    stmt = (
        select(User)
        .join(OidcUsername, OidcUsername.user_id == User.id)
        .where(OidcUsername.username == username)
    )
    if lock:
        stmt = stmt.with_for_update(read=True, of=OidcUsername)
    result = await db.execute(stmt)
    return result.scalar_one_or_none()


async def current_of(db: AsyncSession, *, user_id: UUID) -> str | None:
    """The username this account holds now, or None."""
    result = await db.execute(select(OidcUsername.username).where(OidcUsername.user_id == user_id))
    return result.scalar_one_or_none()


async def retire_others(db: AsyncSession, *, user_id: UUID, keep: str | None) -> None:
    """Empty every row this account holds except `keep`: a name it stopped using links nobody."""
    stmt = update(OidcUsername).where(OidcUsername.user_id == user_id)
    if keep is not None:
        stmt = stmt.where(OidcUsername.username != keep)
    await db.execute(stmt.values(user_id=None, updated_at=func.now()))


async def claim(db: AsyncSession, *, user_id: UUID, username: str) -> bool:
    """Bind a name nobody had to this account; empty it where somebody else had it.

    A row that already names this account is left alone, and an emptied row
    stays empty - a name that ever named two accounts never links again.

    Returns:
        Whether this account holds the name afterwards.
    """
    stmt = pg_insert(OidcUsername).values(username=username, user_id=user_id)
    result = await db.execute(
        stmt.on_conflict_do_update(
            index_elements=[OidcUsername.username],
            set_={"user_id": None, "updated_at": func.now()},
            where=OidcUsername.user_id.is_distinct_from(stmt.excluded.user_id),
        ).returning(OidcUsername.user_id)
    )
    # No row back: the conflict's `WHERE` was false, so the row already named this account.
    row = result.first()
    return row is None or row.user_id == user_id
