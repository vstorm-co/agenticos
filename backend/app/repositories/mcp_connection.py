"""Data access for MCP server connections (PostgreSQL async).

Two owners share one table, so nearly every query here filters on `scope` as
well as on the id that identifies the owner. The filter is not belt-and-braces:
a personal query that matched an organization row would hand a member a shared
credential to edit, and an organization query that matched a personal one would
put somebody's private token inside a published agent.
"""

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import delete as sql_delete
from sqlalchemy import func, or_, select
from sqlalchemy import update as sql_update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import lazyload
from sqlalchemy.sql import Select

from app.db.locks import LockScope, hold_name, try_hold_name
from app.db.models.mcp_connection import McpConnection
from app.db.models.resource_grant import Visibility
from app.db.models.user import User


async def get_by_id(
    db: AsyncSession, connection_id: UUID, *, fresh: bool = False
) -> McpConnection | None:
    result = await db.execute(
        select(McpConnection)
        .where(McpConnection.id == connection_id)
        .execution_options(populate_existing=fresh)
    )
    return result.scalar_one_or_none()


async def is_usable(db: AsyncSession, connection_id: UUID) -> bool:
    """Whether the connection exists, is enabled and is not archived, read from its columns alone."""
    row = (
        await db.execute(
            select(McpConnection.is_enabled, McpConnection.archived_at).where(
                McpConnection.id == connection_id
            )
        )
    ).one_or_none()
    return row is not None and row.is_enabled and row.archived_at is None


async def get_by_id_for_update(db: AsyncSession, connection_id: UUID) -> McpConnection | None:
    """Fetch a connection and lock the row (`SELECT ... FOR UPDATE`).

    Used when editing or replacing a credential. `lazyload` drops the model's eager join on `users`
    (PostgreSQL refuses `FOR UPDATE` on the nullable side of an outer join),
    and `populate_existing` re-reads the columns so the caller sees what the
    other transaction committed rather than the stale identity-map copy.
    """
    result = await db.execute(
        select(McpConnection)
        .where(McpConnection.id == connection_id)
        .options(lazyload(McpConnection.user))
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return result.scalar_one_or_none()


async def get_for_token_refresh(db: AsyncSession, connection_id: UUID) -> McpConnection | None:
    """Serialize credential rotation without blocking foreign-key readers."""
    result = await db.execute(
        select(McpConnection)
        .where(McpConnection.id == connection_id)
        .options(lazyload(McpConnection.user))
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    )
    return result.scalar_one_or_none()


async def get_org_scoped_by_id(
    db: AsyncSession,
    *,
    connection_id: UUID,
    organization_id: UUID,
    for_update: bool = False,
    fresh: bool = False,
) -> McpConnection | None:
    """One organization-scoped connection, looked up inside one organization.

    Both filters carry weight. `organization_id` stops an agent spec from
    another tenant reaching this row, and `scope` stops a member's personal
    connection being bound to a published agent even though it belongs to the
    same organization - a shared agent must not run on somebody's private token.

    `for_update` locks the row, with the same options
    :func:`get_by_id_for_update` needs. A writer about to seal a credential at
    the row's recorded key version must hold the row from the read, or a
    rotation committing in between leaves its envelope tagged with a version it
    was not sealed under.
    """
    stmt = select(McpConnection).where(
        McpConnection.purpose == "mcp",
        McpConnection.id == connection_id,
        McpConnection.organization_id == organization_id,
        McpConnection.scope == "org",
    )
    stmt = stmt.execution_options(populate_existing=fresh)
    if for_update:
        stmt = (
            stmt.options(lazyload(McpConnection.user))
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    result = await db.execute(stmt)
    return result.scalar_one_or_none()


async def get_org_scoped_by_ids(
    db: AsyncSession, *, connection_ids: Sequence[UUID], organization_id: UUID
) -> dict[UUID, McpConnection]:
    """Several organization-scoped connections at once, keyed by id.

    The batch form of :func:`get_org_scoped_by_id`, for a caller resolving a
    whole spec's bindings: one statement rather than a lookup per id. Carries the
    same two filters - `organization_id` and `scope == "org"` - so a member's
    personal connection or another tenant's row is absent from the map exactly as
    it is absent from the single read. A missing or unreachable id is simply not a
    key, and the caller validates each id against the map as it did per row.
    """
    if not connection_ids:
        return {}
    result = await db.execute(
        select(McpConnection).where(
            McpConnection.purpose == "mcp",
            McpConnection.id.in_(list(connection_ids)),
            McpConnection.organization_id == organization_id,
            McpConnection.scope == "org",
        )
    )
    return {connection.id: connection for connection in result.scalars().all()}


async def list_org_scoped(
    db: AsyncSession, *, organization_id: UUID
) -> tuple[list[McpConnection], int]:
    """Every organization-scoped connection in one organization.

    Ordered like :func:`list_for_user` - by creation - because a run that needs
    to lock several rows takes them in list order, and two lists that disagree
    on the order are two ways to deadlock.
    """
    stmt = (
        select(McpConnection)
        .where(
            # Servers only. A `portal` row is a third-party grant a trigger spends
            # - it has no tools and must never be offered as something to bind an
            # agent to, which is the whole price of one table serving both (#1068).
            McpConnection.purpose == "mcp",
            McpConnection.organization_id == organization_id,
            McpConnection.scope == "org",
        )
        .order_by(McpConnection.created_at.asc())
    )
    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = (await db.execute(count_stmt)).scalar_one()
    items = list((await db.execute(stmt)).scalars())
    return items, total


async def get_by_name(db: AsyncSession, *, user_id: UUID, name: str) -> McpConnection | None:
    result = await db.execute(
        select(McpConnection).where(
            McpConnection.purpose == "mcp",
            McpConnection.user_id == user_id,
            McpConnection.name == name,
            McpConnection.scope == "user",
        )
    )
    return result.scalar_one_or_none()


async def get_org_scoped_by_name(
    db: AsyncSession, *, organization_id: UUID, name: str
) -> McpConnection | None:
    """The organization connection called *name*, if there is one.

    Names are how a person tells two servers apart in the Builder and they
    become the agent's tool prefix, so a duplicate is not a cosmetic problem.
    """
    result = await db.execute(
        select(McpConnection).where(
            McpConnection.purpose == "mcp",
            McpConnection.organization_id == organization_id,
            McpConnection.name == name,
            McpConnection.scope == "org",
        )
    )
    return result.scalar_one_or_none()


async def get_org_scoped_by_catalog_key(
    db: AsyncSession, *, organization_id: UUID, catalog_key: str
) -> McpConnection | None:
    """The organization's connection for this catalog entry, whatever it is named.

    The catalog key is the identity the frontend joins a trigger portal to its
    connection by, so a flow that must find "the GitHub connection" looks here
    rather than at the name - a name is the person's label and may be anything.
    `first()` rather than `one`: nothing constrains an organization to a single
    row per catalog entry, and for an upgrade the oldest is the one agents were
    bound to.
    """
    result = await db.execute(
        select(McpConnection)
        .where(
            McpConnection.purpose == "mcp",
            McpConnection.organization_id == organization_id,
            McpConnection.catalog_key == catalog_key,
            McpConnection.scope == "org",
        )
        .order_by(McpConnection.created_at.asc())
    )
    return result.scalars().first()


async def list_user_scoped_by_catalog_key(
    db: AsyncSession, *, user_id: UUID, catalog_key: str, fresh: bool = False
) -> list[McpConnection]:
    """This person's own enabled connections to one catalog entry, archived ones left out.

    A list rather than one row: somebody may hold two Notion accounts, and an
    agent bound to their own account reaches every one of them (#2125). Oldest
    first, because without a default the first connected keeps the plain prefix.
    """
    result = await db.execute(
        select(McpConnection)
        .where(
            McpConnection.purpose == "mcp",
            McpConnection.user_id == user_id,
            McpConnection.scope == "user",
            McpConnection.catalog_key == catalog_key,
            McpConnection.is_enabled.is_(True),
            McpConnection.archived_at.is_(None),
        )
        .order_by(McpConnection.created_at.asc())
        .execution_options(populate_existing=fresh)
    )
    return list(result.scalars())


async def clear_default_for_catalog_key(
    db: AsyncSession, *, user_id: UUID, catalog_key: str, except_id: UUID
) -> None:
    """Un-nominate this person's other accounts on one service.

    Run before the row being nominated is written, so the partial unique index
    on `(user_id, catalog_key) WHERE is_default` is never asked to hold two.
    """
    # `sql_update`, because this module defines its own `update` - the row-level
    # one every repository here has.
    await db.execute(
        sql_update(McpConnection)
        .where(
            McpConnection.user_id == user_id,
            McpConnection.scope == "user",
            McpConnection.catalog_key == catalog_key,
            McpConnection.id != except_id,
            McpConnection.is_default.is_(True),
        )
        .values(is_default=False)
    )
    await db.flush()


async def get_portal_grant(
    db: AsyncSession, *, organization_id: UUID, portal_key: str
) -> McpConnection | None:
    """The organization's grant for one trigger portal, or `None`.

    A partial unique index makes this at most one row, so re-consenting replaces
    the grant rather than adding a second: two Gmail grants would be two mailboxes
    polled under one portal with nothing to say which a trigger meant.
    """
    result = await db.execute(
        select(McpConnection).where(
            McpConnection.purpose == "portal",
            McpConnection.organization_id == organization_id,
            McpConnection.portal_key == portal_key,
        )
    )
    return result.scalar_one_or_none()


async def get_org_scoped_portal_by_id(
    db: AsyncSession, *, connection_id: UUID, organization_id: UUID
) -> McpConnection | None:
    """One portal grant by id, inside one organization.

    The sibling of :func:`get_org_scoped_by_id` on the other purpose, and separate
    rather than a `purpose` argument with a default: every MCP-facing read must
    filter to `mcp` or a trigger portal's grant surfaces as a server an agent can
    bind to, and a defaulted parameter is one keyword away from being weakened at a
    call site. A caller that wants a grant says so in the name.
    """
    result = await db.execute(
        select(McpConnection).where(
            McpConnection.purpose == "portal",
            McpConnection.id == connection_id,
            McpConnection.organization_id == organization_id,
            McpConnection.scope == "org",
        )
    )
    return result.scalar_one_or_none()


# A grant is due this much before its interval has run out, so the minute tick that
# finds a one-minute grant a few seconds short of a full minute still takes it
# instead of leaving it for the tick after.
_POLL_SLACK = timedelta(seconds=5)


def _portal_poll_query(*, portal_keys: list[str], now: datetime) -> Select[McpConnection]:
    interval = func.make_interval(0, 0, 0, 0, 0, McpConnection.poll_interval_minutes)
    from app.db.models.agent_trigger import AgentTrigger

    native = (
        select(AgentTrigger.id)
        .where(
            AgentTrigger.connection_id == McpConnection.id,
            AgentTrigger.is_active.is_(True),
            AgentTrigger.portal_key.in_(portal_keys),
        )
        .exists()
    )
    return select(McpConnection).where(
        or_(
            (McpConnection.purpose == "portal") & McpConnection.portal_key.in_(portal_keys),
            (McpConnection.purpose == "account") & native,
        ),
        McpConnection.is_enabled.is_(True),
        or_(McpConnection.oauth_payload.is_not(None), McpConnection.auth_token.is_not(None)),
        or_(
            McpConnection.polled_at.is_(None),
            McpConnection.polled_at + interval <= now + _POLL_SLACK,
        ),
    )


async def portal_poll_candidates(
    db: AsyncSession, *, portal_keys: list[str], now: datetime, limit: int
) -> list[UUID]:
    """Bound discovery without locking credential rows across a batch.

    A grant is due when it was never polled or its own `poll_interval_minutes`
    has passed since `polled_at` - decided per row, in SQL.
    """
    if not portal_keys:
        return []
    stmt = (
        _portal_poll_query(portal_keys=portal_keys, now=now)
        .with_only_columns(McpConnection.id)
        .order_by(McpConnection.polled_at.asc().nulls_first(), McpConnection.id.asc())
        .limit(limit)
    )
    return list((await db.execute(stmt)).scalars())


async def claim_portal_grant_to_poll(
    db: AsyncSession, *, connection_id: UUID, portal_keys: list[str], now: datetime
) -> McpConnection | None:
    """Own one poll until its cursor and queued fires commit together.

    A transaction advisory lock leaves the credential row available to the
    independent OAuth rotation transaction. Re-read eligibility after claiming:
    another worker may have completed this candidate since discovery.
    """
    if not await try_hold_name(db, LockScope.PORTAL_POLL, str(connection_id)):
        return None
    stmt = (
        _portal_poll_query(portal_keys=portal_keys, now=now)
        .where(McpConnection.id == connection_id)
        .options(lazyload(McpConnection.user))
        .execution_options(populate_existing=True)
    )
    return (await db.execute(stmt)).scalar_one_or_none()


async def list_oauth_connections(db: AsyncSession) -> list[McpConnection]:
    """Every OAuth connection on the deployment, for the scheduled sweep.

    Deliberately unscoped: the sweep is about the deployment's health, not about
    a tenant, and it reads nothing a tenant could see - only whether a token
    still refreshes. Anything serving a member goes through
    :func:`list_for_user` or :func:`list_org_scoped`. Grep for this function
    when auditing cross-tenant reads.
    """
    result = await db.execute(
        select(McpConnection).where(
            McpConnection.auth_type == "oauth",
            McpConnection.oauth_payload.is_not(None),
            McpConnection.archived_at.is_(None),
        )
    )
    return list(result.scalars().all())


async def list_org_servers_to_check(db: AsyncSession, *, limit: int = 64) -> list[McpConnection]:
    """A bounded batch of the least recently checked organization servers, for the scheduled check (#2100).

    Deliberately unscoped, like :func:`list_oauth_connections`: the check is
    about whether servers answer, and a tenant learns only about its own through
    the notifications it writes. Grep for this function when auditing
    cross-tenant reads.
    """
    result = await db.execute(
        select(McpConnection)
        .where(
            McpConnection.purpose == "mcp",
            McpConnection.scope == "org",
            McpConnection.is_enabled.is_(True),
            McpConnection.archived_at.is_(None),
        )
        .order_by(McpConnection.health_checked_at.asc(), McpConnection.id.asc())
        .limit(limit)
    )
    return list(result.scalars().all())


async def open_outage(db: AsyncSession, *, connection: McpConnection, at: datetime) -> bool:
    """Record that this server stopped answering at `at`, unless an outage is already open.

    One conditional statement rather than a read and a write, so two runs that
    find the server down at once open one outage between them, and only the one
    that opened it is told True - which is what makes one outage one
    notification.
    """
    result = await db.execute(
        sql_update(McpConnection)
        .where(McpConnection.id == connection.id, McpConnection.unreachable_since.is_(None))
        .values(unreachable_since=at)
        .returning(McpConnection.id)
    )
    opened = result.scalar_one_or_none() is not None
    await db.refresh(connection, ["unreachable_since"])
    return opened


async def close_outage(db: AsyncSession, *, connection: McpConnection) -> datetime | None:
    """Record that this server answers again; when its outage began, or None if none was open.

    The start is read back from the row the statement closed, not from the
    caller's copy, so of two checks finding the server back only one is handed
    an outage to announce the end of.
    """
    previous = (
        select(McpConnection.id, McpConnection.unreachable_since)
        .where(McpConnection.id == connection.id, McpConnection.unreachable_since.is_not(None))
        .with_for_update()
        .cte("previous")
    )
    result = await db.execute(
        sql_update(McpConnection)
        .where(McpConnection.id == previous.c.id)
        .values(unreachable_since=None)
        .returning(previous.c.unreachable_since)
    )
    since = result.scalar_one_or_none()
    await db.refresh(connection, ["unreachable_since"])
    return since


async def get_by_oauth_state(db: AsyncSession, state: str) -> McpConnection | None:
    """Find the connection awaiting this OAuth callback (state is the CSRF token)."""
    result = await db.execute(
        select(McpConnection)
        .where(McpConnection.oauth_state == state)
        .execution_options(populate_existing=True)
    )
    return result.scalar_one_or_none()


async def list_for_user(
    db: AsyncSession, *, user_id: UUID, enabled_only: bool = False
) -> tuple[list[McpConnection], int]:
    stmt = (
        select(McpConnection)
        .where(
            McpConnection.purpose == "mcp",
            McpConnection.user_id == user_id,
            McpConnection.scope == "user",
        )
        .order_by(McpConnection.created_at.asc())
    )
    if enabled_only:
        stmt = stmt.where(McpConnection.is_enabled.is_(True), McpConnection.archived_at.is_(None))
    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = (await db.execute(count_stmt)).scalar_one()
    items = list((await db.execute(stmt)).scalars())
    return items, total


async def create(
    db: AsyncSession,
    *,
    user_id: UUID,
    name: str,
    url: str,
    auth_token: str | None,
    secret_key_version: int,
    allowed_tools: list[str] | None,
    is_enabled: bool = True,
    auth_type: str = "bearer",
    oauth_state: str | None = None,
    oauth_payload: str | None = None,
    oauth_pending_payload: str | None = None,
    label: str | None = None,
    catalog_key: str | None = None,
    purpose: str = "mcp",
    account_source_organization_id: UUID | None = None,
) -> McpConnection:
    connection = McpConnection(
        user_id=user_id,
        catalog_key=catalog_key,
        purpose=purpose,
        account_source_organization_id=account_source_organization_id,
        name=name,
        url=url,
        auth_token=auth_token,
        secret_key_version=secret_key_version,
        allowed_tools=allowed_tools,
        is_enabled=is_enabled,
        label=label,
        auth_type=auth_type,
        oauth_state=oauth_state,
        oauth_payload=oauth_payload,
        oauth_pending_payload=oauth_pending_payload,
    )
    db.add(connection)
    await db.flush()
    await db.refresh(connection)
    return connection


async def create_org_scoped(
    db: AsyncSession,
    *,
    organization_id: UUID,
    created_by_user_id: UUID,
    name: str,
    url: str,
    sealed_token: str | None,
    secret_key_version: int,
    allowed_tools: list[str] | None,
    catalog_key: str | None,
    is_enabled: bool = True,
    auth_type: str = "bearer",
    oauth_state: str | None = None,
    oauth_pending_payload: str | None = None,
    purpose: str = "mcp",
    account_source_organization_id: UUID | None = None,
    portal_key: str | None = None,
    label: str | None = None,
    visibility: str = Visibility.ORG.value,
) -> McpConnection:
    """Store a connection the organization owns.

    Separate from :func:`create` rather than a flag on it, because the two
    differ in the fields that matter: no `user_id` (the check constraint
    refuses one), a `created_by_user_id` that owns rather than holds it, a
    visibility, and a catalog key. A single function taking both shapes would make the wrong
    combination expressible.

    `purpose="portal"` with a `portal_key` stores a third-party grant a trigger
    spends rather than an MCP server - see the column's own comment. A check
    constraint ties the two together, so neither can be passed alone.
    """
    connection = McpConnection(
        organization_id=organization_id,
        created_by_user_id=created_by_user_id,
        scope="org",
        name=name,
        url=url,
        auth_token=sealed_token,
        secret_key_version=secret_key_version,
        allowed_tools=allowed_tools,
        catalog_key=catalog_key,
        is_enabled=is_enabled,
        auth_type=auth_type,
        oauth_state=oauth_state,
        oauth_pending_payload=oauth_pending_payload,
        purpose=purpose,
        account_source_organization_id=account_source_organization_id,
        portal_key=portal_key,
        label=label,
        visibility=visibility,
    )
    db.add(connection)
    await db.flush()
    await db.refresh(connection)
    return connection


async def update(
    db: AsyncSession,
    *,
    db_connection: McpConnection,
    update_data: dict[str, Any],
) -> McpConnection:
    for field, value in update_data.items():
        setattr(db_connection, field, value)
    await db.flush()
    await db.refresh(db_connection)
    return db_connection


async def delete(db: AsyncSession, *, db_connection: McpConnection) -> None:
    await db.delete(db_connection)
    await db.flush()


async def portal_grants_for_account(
    db: AsyncSession, *, portal_key: str, portal_account_id: str
) -> list[McpConnection]:
    """Every grant of one portal on one provider-side account, across tenants.

    Deliberately unscoped by organization, and the only read here that is: a
    GitHub App delivery arrives at one shared URL carrying an installation id and
    nothing else, so the grant has to be found before there is an organization to
    scope to (#1072). What settles which grant a delivery belongs to is the HMAC
    against that organization's own webhook secret, checked by the caller - this
    only narrows the candidates.

    A list rather than one row, because two organizations could in principle hold
    grants the provider numbered the same, and answering the first would give one
    of them the other's deliveries.

    A disabled grant is not a candidate. Every other path that consumes one
    filters on `is_enabled` - the polling claim and `webhook_access_token` both
    do - and without it here, turning the integration off would leave deliveries
    arriving, authenticating against the organization's own secret and firing its
    triggers. The toggle has to be the kill switch it looks like.
    """
    result = await db.execute(
        select(McpConnection).where(
            McpConnection.purpose == "portal",
            McpConnection.portal_key == portal_key,
            McpConnection.portal_account_id == portal_account_id,
            McpConnection.is_enabled.is_(True),
        )
    )
    return list(result.scalars().all())


async def list_accounts(
    db: AsyncSession,
    *,
    provider: str | None,
    user_id: UUID | None = None,
    organization_id: UUID | None = None,
) -> list[McpConnection]:
    """Connected accounts on one provider: a person's own, or an organization's.

    Exactly one of `user_id` and `organization_id`; the two are different owners
    and a read across both would show a person the organization's grants as theirs.
    Only accounts whose consent completed - a row still waiting at the consent
    screen has no grant to mount. With no provider filter, list all of that owner's accounts.
    """
    owner = (
        McpConnection.user_id == user_id
        if user_id is not None
        else (McpConnection.scope == "org") & (McpConnection.organization_id == organization_id)
    )
    query = (
        select(McpConnection)
        .execution_options(populate_existing=True)
        .where(
            owner,
            McpConnection.purpose == "account",
            or_(McpConnection.oauth_payload.is_not(None), McpConnection.auth_token.is_not(None)),
        )
        .order_by(McpConnection.created_at)
    )
    if provider is not None:
        query = query.where(McpConnection.catalog_key == provider)
    result = await db.execute(query)
    return list(result.scalars().all())


async def list_calendar_accounts(
    db: AsyncSession, *, providers: Sequence[str]
) -> list[McpConnection]:
    """Every person's own account on one of `providers` that may show them in a meeting (#3902).

    Across every organization, for the sweep that reads them: accounts whose consent
    completed and that are switched on, of active people who have not turned
    `users.calendar_presence` off. The caller works out the organization each
    belongs to and reads it with that person's own authority.
    """
    result = await db.execute(
        select(McpConnection)
        .join(User, User.id == McpConnection.user_id)
        .where(
            McpConnection.scope == "user",
            McpConnection.purpose == "account",
            McpConnection.catalog_key.in_(providers),
            McpConnection.is_enabled.is_(True),
            or_(McpConnection.oauth_payload.is_not(None), McpConnection.auth_token.is_not(None)),
            User.is_active.is_(True),
            User.calendar_presence.is_(True),
        )
        .order_by(McpConnection.user_id, McpConnection.created_at)
    )
    return list(result.scalars().all())


async def get_account(db: AsyncSession, account_id: UUID) -> McpConnection | None:
    """One connected account by id, whoever owns it - the caller checks the owner."""
    result = await db.execute(
        select(McpConnection)
        .execution_options(populate_existing=True)
        .where(McpConnection.id == account_id, McpConnection.purpose == "account")
    )
    return result.scalar_one_or_none()


async def get_pending_account(
    db: AsyncSession,
    *,
    provider: str,
    user_id: UUID | None = None,
    organization_id: UUID | None = None,
) -> McpConnection | None:
    """Reuse an abandoned consent row instead of creating one on every attempt."""
    await lock_account_owner(db, user_id=user_id, organization_id=organization_id)
    owner = (
        (McpConnection.scope == "user") & (McpConnection.user_id == user_id)
        if user_id is not None
        else (McpConnection.scope == "org") & (McpConnection.organization_id == organization_id)
    )
    result = await db.execute(
        select(McpConnection)
        .where(
            owner,
            McpConnection.purpose == "account",
            McpConnection.catalog_key == provider,
            McpConnection.oauth_payload.is_(None),
        )
        .order_by(McpConnection.created_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def lock_account_owner(
    db: AsyncSession,
    *,
    user_id: UUID | None = None,
    organization_id: UUID | None = None,
) -> None:
    """Serialize consent, deduplication and disconnect for one account owner."""
    if (user_id is None) == (organization_id is None):
        raise ValueError("An account has exactly one owner")
    subject = f"user:{user_id}" if user_id is not None else f"org:{organization_id}"
    await hold_name(db, LockScope.CONNECTED_ACCOUNTS, subject)


async def delete_accounts_for_member(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID
) -> None:
    """A later invitation must not resurrect a former member's copied OAuth client."""
    await lock_account_owner(db, user_id=user_id)
    await db.execute(
        sql_delete(McpConnection).where(
            McpConnection.scope == "user",
            McpConnection.purpose == "account",
            McpConnection.user_id == user_id,
            McpConnection.account_source_organization_id == organization_id,
        )
    )
    await db.flush()
