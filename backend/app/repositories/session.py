"""Session repository (PostgreSQL async)."""

from datetime import UTC, datetime
from uuid import UUID

from pydantic import JsonValue
from sqlalchemy import Select, cast, delete, func, select, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.session import Session, SessionRefreshHistory
from app.schemas.mfa import MfaMethod


async def get_by_id(
    db: AsyncSession, session_id: UUID, *, for_update: bool = False
) -> Session | None:
    """Get session by ID."""
    if for_update:
        result = await db.execute(
            select(Session)
            .where(Session.id == session_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()
    return await db.get(Session, session_id)


async def active_device(
    db: AsyncSession, *, session_id: UUID, user_id: UUID, now: datetime
) -> Session | None:
    """Recheck device revocation at admission/tool time, independently of presence TTL."""
    result = await db.execute(
        select(Session)
        .where(
            Session.id == session_id,
            Session.user_id == user_id,
            Session.is_active.is_(True),
            Session.expires_at > now,
            Session.app_platform.in_(("macos", "windows", "linux")),
        )
        .execution_options(populate_existing=True)
    )
    return result.scalar_one_or_none()


async def get_by_refresh_token_hash(
    db: AsyncSession, token_hash: str, *, for_update: bool = False
) -> Session | None:
    """Get session by refresh token hash.

    `for_update` locks the row for the rest of the transaction, so a refresh
    serializes against a concurrent one bearing the same token: the second blocks
    until the first commits, then re-reads and finds the hash already rotated away,
    so it refuses cleanly rather than both rotating the row and one client walking
    off with a refresh token the row no longer holds (#1501 review).
    """
    query = select(Session).where(
        Session.refresh_token_hash == token_hash,
        Session.is_active.is_(True),
    )
    if for_update:
        query = query.with_for_update()
    result = await db.execute(query)
    return result.scalar_one_or_none()


async def get_by_previous_refresh_token_hash(
    db: AsyncSession, token_hash: str, *, for_update: bool = False
) -> Session | None:
    """The live session whose *last rotation spent* this token, if any.

    Read only when a refresh token matched no live session, which is the shape a
    replay takes: rotation re-keys the row in place, so a token spent a moment
    ago names no row by its current hash and looks exactly like a typo. Matching
    the hash rotation replaced is what tells the two apart (#1519).

    Restricted to an active row, because a chain already ended has nothing left
    to revoke and re-reporting it on every retry would turn one breach signal
    into a stream of them.
    """
    query = select(Session).where(
        Session.previous_refresh_token_hash == token_hash,
        Session.is_active.is_(True),
    )
    if for_update:
        query = query.with_for_update()
    result = await db.execute(query)
    return result.scalar_one_or_none()


def _own[*Ts](query: Select[*Ts]) -> Select[*Ts]:
    """Narrow a user's sessions to the ones that are theirs.

    An impersonation is a row under the user's id that an administrator holds,
    not a device the person signed in from - so it is not in their devices list,
    not in the count the admin drawer shows as "open sessions", and not the
    "last seen" that would otherwise report somebody present who was not there.
    Whether the person is told about it at all is the deployment's policy
    (`notify_impersonated_users`), and a row in their devices list would decide
    that policy for them (#1044).

    Revocation is deliberately *not* narrowed: `deactivate_all_user_sessions`
    ends every row under the id, impersonations included, so a password reset by
    email and "sign out everywhere" end an administrator's access along with the
    person's own sessions.
    """
    return query.where(Session.impersonator_user_id.is_(None))


def _open[*Ts](query: Select[*Ts], *, now: datetime) -> Select[*Ts]:
    """Narrow a session query to the ones actually still usable.

    `is_active` alone is not that. A session is deactivated when somebody signs
    out or an administrator revokes it, but nothing sweeps the ones that simply
    ran out: the row stays `is_active` until the next refresh finds it expired
    and declines it. So a query on `is_active` counts sessions that cannot be
    used again, which is how the admin drawer reported open sessions for an
    account whose every session had lapsed (#1256).

    `now` is the caller's, not this function's, because a response can be built
    from two statements: `SessionService.list_sessions` asks for a page and then
    for the total, and a session lapsing between them would otherwise be in the
    page and outside the count.
    """
    return query.where(Session.is_active.is_(True), Session.expires_at > now)


async def get_user_sessions(
    db: AsyncSession,
    user_id: UUID,
    *,
    open_only: bool = True,
    now: datetime | None = None,
    skip: int = 0,
    limit: int | None = None,
) -> list[Session]:
    """Get sessions for a user, most recently used first.

    `limit` of None returns every session, which is what the callers that
    revoke or validate one need. The listing route passes a page.

    `open_only=False` is the whole history, which is what answers "when were
    they last here": somebody who has signed out has no open session and has
    very much been here.
    """
    query = _own(select(Session).where(Session.user_id == user_id))
    if open_only:
        query = _open(query, now=now or datetime.now(UTC))
    # `last_used_at` alone is not a total order - a user who signs in twice in
    # the same request cycle gets two rows with the same timestamp, and an
    # unstable order means a row can appear on two pages or on neither. `id`
    # breaks the tie.
    query = query.order_by(Session.last_used_at.desc(), Session.id).offset(skip)
    if limit is not None:
        query = query.limit(limit)
    result = await db.execute(query)
    return list(result.scalars().all())


async def count_user_sessions(
    db: AsyncSession,
    user_id: UUID,
    *,
    open_only: bool = True,
    now: datetime | None = None,
) -> int:
    """How many sessions the user has, for the page count."""
    query = _own(select(func.count(Session.id)).where(Session.user_id == user_id))
    if open_only:
        query = _open(query, now=now or datetime.now(UTC))
    return (await db.execute(query)).scalar_one()


async def admin_activity_for(
    db: AsyncSession, user_ids: list[UUID]
) -> dict[UUID, tuple[datetime, int]]:
    """Last real sign-in activity and live session count for one page of users."""
    if not user_ids:
        return {}
    now = datetime.now(UTC)
    result = await db.execute(
        _own(
            select(
                Session.user_id,
                func.max(Session.last_used_at),
                func.count(Session.id).filter(
                    Session.is_active.is_(True), Session.expires_at > now
                ),
            ).where(Session.user_id.in_(user_ids))
        ).group_by(Session.user_id)
    )
    return {user_id: (last_seen, active) for user_id, last_seen, active in result.all()}


async def create(
    db: AsyncSession,
    *,
    user_id: UUID,
    refresh_token_hash: str,
    expires_at: datetime,
    device_name: str | None = None,
    device_type: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
    impersonator_user_id: UUID | None = None,
    session_id: UUID | None = None,
    proved_email: str | None = None,
    mfa_method: MfaMethod | None = None,
    authenticated_at: datetime | None = None,
    sign_in_method: str | None = None,
) -> Session:
    """Create a new session.

    `session_id` lets the caller decide the id, for the one row whose credential
    has to name it before it exists - an impersonation's access token carries the
    row's id as a claim. Every other caller leaves it to the column default.
    """
    session = Session(
        user_id=user_id,
        refresh_token_hash=refresh_token_hash,
        expires_at=expires_at,
        device_name=device_name,
        device_type=device_type,
        ip_address=ip_address,
        user_agent=user_agent,
        proved_email=proved_email,
        mfa_method=mfa_method,
        impersonator_user_id=impersonator_user_id,
        authenticated_at=authenticated_at,
        sign_in_method=sign_in_method,
    )
    if session_id is not None:
        session.id = session_id
    db.add(session)
    await db.flush()
    await db.refresh(session)
    return session


async def set_app(
    db: AsyncSession, *, session_id: UUID, user_id: UUID, platform: str, version: str
) -> bool:
    """Record the app an open session of the user's signs in through.

    Whether a row matched: someone else's session, an ended one or an
    impersonation is none of this caller's to label.
    """
    result = await db.execute(
        update(Session)
        .where(
            Session.id == session_id,
            Session.user_id == user_id,
            Session.is_active.is_(True),
            Session.impersonator_user_id.is_(None),
        )
        .values(app_platform=platform, app_version=version)
    )
    await db.flush()
    return bool(getattr(result, "rowcount", 0))


async def update_last_used(db: AsyncSession, session_id: UUID) -> None:
    """Update session last used timestamp."""
    await db.execute(
        update(Session).where(Session.id == session_id).values(last_used_at=datetime.now(UTC))
    )
    await db.flush()


async def rotate(
    db: AsyncSession,
    *,
    session: Session,
    refresh_token_hash: str,
    expires_at: datetime,
    device_name: str | None = None,
    device_type: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> Session:
    """Re-key a session row to a rotated refresh token, keeping its id.

    The id is what a live access token names in `sid`, so it has to survive a
    refresh (#1501); the hash and the window move, `last_used_at` gets the same
    touch a plain use gives it, and the device and address move to where the
    refresh came from so the sessions list shows where the credential is used now.

    The hash being replaced is kept in `previous_refresh_token_hash`, which is
    what makes a later presentation of the spent token recognisable as a replay
    rather than as any other invalid token (#1519), and in the session's refresh
    history with when it was spent, which recognises one from any earlier
    generation.
    """
    now = datetime.now(UTC)
    db.add(
        SessionRefreshHistory(
            token_hash=session.refresh_token_hash, session_id=session.id, spent_at=now
        )
    )
    session.previous_refresh_token_hash = session.refresh_token_hash
    session.rotated_at = now
    session.refresh_token_hash = refresh_token_hash
    session.expires_at = expires_at
    session.last_used_at = now
    session.device_name = device_name
    session.device_type = device_type
    session.ip_address = ip_address
    session.user_agent = user_agent
    db.add(session)
    await db.flush()
    await db.refresh(session)
    return session


async def mark_authenticated(db: AsyncSession, session: Session, *, at: datetime) -> Session:
    """Record that the person proved who they are in this session at `at`."""
    session.authenticated_at = at
    await db.flush()
    await db.refresh(session)
    return session


async def deactivate(db: AsyncSession, session_id: UUID) -> Session | None:
    """Deactivate a session (logout)."""
    session = await get_by_id(db, session_id)
    if session:
        session.is_active = False
        db.add(session)
        await db.flush()
    return session


async def deactivate_all_user_sessions(
    db: AsyncSession, user_id: UUID, *, except_session_id: UUID | None = None
) -> int:
    """Deactivate a user's sessions, optionally sparing one. Returns the count closed.

    `except_session_id` keeps the caller's own session alive when a password change
    revokes the account's others (#1439); with none given every session is closed,
    which is the safe default for a reset the account holder did not make.
    """
    predicate = [Session.user_id == user_id, Session.is_active.is_(True)]
    if except_session_id is not None:
        predicate.append(Session.id != except_session_id)
    result = await db.execute(update(Session).where(*predicate).values(is_active=False))
    await db.flush()
    return getattr(result, "rowcount", 0) or 0


async def deactivate_by_refresh_token_hash(db: AsyncSession, token_hash: str) -> Session | None:
    """Deactivate session by refresh token hash."""
    session = await get_by_refresh_token_hash(db, token_hash)
    if session:
        session.is_active = False
        db.add(session)
        await db.flush()
    return session


async def push_preferences_for(
    db: AsyncSession, *, user_id: UUID, session_ids: list[UUID]
) -> dict[UUID, dict[str, JsonValue]]:
    if not session_ids:
        return {}
    result = await db.execute(
        select(Session.id, Session.push_preferences).where(
            Session.user_id == user_id, Session.id.in_(session_ids), Session.is_active.is_(True)
        )
    )
    return {session_id: raw for session_id, raw in result.all() if raw is not None}


async def update_push_preferences(
    db: AsyncSession, *, user_id: UUID, session_id: UUID, patch: dict[str, JsonValue]
) -> bool:
    # JSONB concatenation merges this patch atomically. A focus heartbeat must
    # never overwrite a concurrently saved privacy choice (or the reverse).
    result = await db.execute(
        update(Session)
        .where(
            Session.id == session_id,
            Session.user_id == user_id,
            Session.is_active.is_(True),
            Session.expires_at > datetime.now(UTC),
        )
        .values(
            push_preferences=func.coalesce(Session.push_preferences, cast({}, JSONB)).op("||")(
                cast(patch, JSONB)
            )
        )
    )
    await db.flush()
    return bool(getattr(result, "rowcount", 0))


async def get_live_by_spent_hash(
    db: AsyncSession, token_hash: str, *, for_update: bool = False
) -> tuple[Session, datetime] | None:
    """The live session that spent this refresh token in any earlier rotation, and when."""
    query = (
        select(Session, SessionRefreshHistory.spent_at)
        .join(SessionRefreshHistory, SessionRefreshHistory.session_id == Session.id)
        .where(SessionRefreshHistory.token_hash == token_hash, Session.is_active.is_(True))
    )
    if for_update:
        query = query.with_for_update(of=Session)
    row = (await db.execute(query)).one_or_none()
    return None if row is None else (row[0], row[1])


async def delete_spent_before(db: AsyncSession, *, before: datetime) -> int:
    """Forget refresh tokens spent before `before`; returns how many."""
    result = await db.execute(
        delete(SessionRefreshHistory).where(SessionRefreshHistory.spent_at < before)
    )
    await db.flush()
    return int(getattr(result, "rowcount", 0) or 0)
