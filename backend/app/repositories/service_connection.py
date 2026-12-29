"""Data access for service connections."""

from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.organization import Organization
from app.db.models.service_connection import ServiceConnection


def _visible_to(organization_id: UUID | None):
    """The rows one organization may name: its own, and the deployment's.

    `None` is a caller with no organization - an app-scoped collection - which
    sees the deployment's rows and nobody else's.
    """
    if organization_id is None:
        return ServiceConnection.organization_id.is_(None)
    return or_(
        ServiceConnection.organization_id == organization_id,
        ServiceConnection.organization_id.is_(None),
    )


async def get_visible(
    db: AsyncSession,
    service_id: UUID,
    *,
    organization_id: UUID | None,
    for_update: bool = False,
    for_no_key_update: bool = False,
) -> ServiceConnection | None:
    """One service, if this organization may name it.

    The scope is not decoration: without it a service id from another tenant
    resolves, and what it resolves to is a host somebody else's documents would
    be sent to.

    `for_no_key_update` locks the row as an edit keeping its key would: it
    excludes an edit, a move and a deletion, but not the `FOR KEY SHARE` a write
    referencing the row takes through its foreign key.
    """
    statement = select(ServiceConnection).where(
        ServiceConnection.id == service_id, _visible_to(organization_id)
    )
    if for_update or for_no_key_update:
        statement = statement.with_for_update(key_share=for_no_key_update).execution_options(
            populate_existing=True
        )
    result = await db.execute(statement)
    return result.scalar_one_or_none()


async def get_speech_default(
    db: AsyncSession, service_id: UUID, *, organization_id: UUID
) -> ServiceConnection | None:
    """This connection, if the organization's speech-to-text default still names it.

    The choice and the address are read in one statement. Moving a `speech`
    connection unnames it in the transaction that changes its address
    (`organization_repo.forget_speech_server`), so one snapshot holds either the
    choice and the address chosen, or neither: two reads could pair a choice
    read before a move with the address the move gave. Not locked: a lock on the
    connection alone waits for a move and then re-reads only the locked row,
    pairing the new address with the choice as it was; and a recording is
    uploaded while the row is held. The row is re-read over the session's copy,
    which may hold an address from before a move.
    """
    result = await db.execute(
        select(ServiceConnection)
        .join(Organization, Organization.speech_to_text_service_id == ServiceConnection.id)
        .where(
            ServiceConnection.id == service_id,
            Organization.id == organization_id,
            _visible_to(organization_id),
        )
        .execution_options(populate_existing=True)
    )
    return result.scalar_one_or_none()


async def list_visible(
    db: AsyncSession, *, organization_id: UUID | None
) -> list[ServiceConnection]:
    result = await db.execute(
        select(ServiceConnection)
        .where(_visible_to(organization_id))
        .order_by(
            ServiceConnection.kind,
            ServiceConnection.organization_id.is_(None),
            ServiceConnection.name,
        )
    )
    return list(result.scalars().all())


async def get_by_name(
    db: AsyncSession, *, organization_id: UUID | None, kind: str, name: str
) -> ServiceConnection | None:
    """A row of this kind by name, within one owner - the organization's or the deployment's."""
    owner = (
        ServiceConnection.organization_id.is_(None)
        if organization_id is None
        else ServiceConnection.organization_id == organization_id
    )
    result = await db.execute(
        select(ServiceConnection).where(
            owner, ServiceConnection.kind == kind, ServiceConnection.name == name
        )
    )
    return result.scalar_one_or_none()


async def create(
    db: AsyncSession,
    *,
    organization_id: UUID | None,
    kind: str,
    provider: str,
    name: str,
    base_url: str,
    created_by_user_id: UUID | None,
    secret_id: UUID | None,
    requires_key: bool,
    price_per_million_tokens: Decimal | None = None,
    model: str | None = None,
    response_format: str | None = None,
) -> ServiceConnection:
    row = ServiceConnection(
        model=model,
        response_format=response_format,
        organization_id=organization_id,
        kind=kind,
        provider=provider,
        name=name,
        base_url=base_url,
        created_by_user_id=created_by_user_id,
        secret_id=secret_id,
        requires_key=requires_key,
        price_per_million_tokens=price_per_million_tokens,
    )
    db.add(row)
    await db.flush()
    await db.refresh(row)
    return row


async def update(
    db: AsyncSession, *, row: ServiceConnection, update_data: dict[str, Any]
) -> ServiceConnection:
    for field, value in update_data.items():
        setattr(row, field, value)
    await db.flush()
    await db.refresh(row)
    return row


async def delete(db: AsyncSession, *, row: ServiceConnection) -> None:
    await db.delete(row)
    await db.flush()


async def hold_owned(db: AsyncSession, organization_ids: list[UUID]) -> None:
    """Lock `FOR NO KEY UPDATE`, sorted by id, every connection these organizations own.

    What deleting an organization reaches through its cascade, taken before the
    organization's row: a settings PATCH and a move or deletion of a connection
    lock the connection and then the organization, and sorted is the order a
    PATCH holding two of them takes them in.

    Not `FOR UPDATE`, which the cascade takes itself once it holds the
    organization. This lock is only the order. `FOR UPDATE` also excluded the
    `FOR KEY SHARE` of a write merely referencing a connection, taken in an order
    nobody chooses: a PATCH that updates the organization's row and then names one
    of these connections as its attachment reader held the row and waited here,
    while the deletion held the connection and waited for the row. The same with a
    channel turn that stored an attachment and then wrote the usage row of a voice
    note.

    What it is ordered against is a write to one of these rows, which
    `FOR NO KEY UPDATE` excludes as well: an edit's - a PATCH's, a move's, a
    deletion's - and a cascade's from another table. Deleting an account nulls
    `created_by_user_id` on each connection the person created, in any
    organization; it waited for one held here while holding the person's
    memberships, which the organization's cascade then waited for, so the
    account's deletion takes those locks before any organization or user row
    (`hold_owned_or_created`). Deleting a vault key nulls `secret_id` on each
    connection carrying it, which it holds the same way before the key's row
    (`hold_keyed_by`).
    """
    await db.execute(
        select(ServiceConnection.id)
        .where(ServiceConnection.organization_id.in_(organization_ids))
        .order_by(ServiceConnection.id)
        .with_for_update(key_share=True)
    )


async def hold_owned_or_created(
    db: AsyncSession, organization_ids: list[UUID], *, user_id: UUID
) -> None:
    """`hold_owned`, and every connection this user created, in one sorted lock.

    What deleting an account reaches: its personal organizations' connections
    through their cascade, and through `created_by_user_id`'s `SET NULL` each
    connection the person created, in any organization. Taken before every
    organization and user row the deletion locks, the order an organization's
    deletion holds its own connections in, and sorted together, so a PATCH holding
    two of them never meets the two sets taken one after the other.
    """
    await db.execute(
        select(ServiceConnection.id)
        .where(
            or_(
                ServiceConnection.organization_id.in_(organization_ids),
                ServiceConnection.created_by_user_id == user_id,
            )
        )
        .order_by(ServiceConnection.id)
        .with_for_update(key_share=True)
    )


async def lock_created_nowait(db: AsyncSession, *, user_id: UUID) -> None:
    """Lock `FOR NO KEY UPDATE NOWAIT`, sorted by id, every connection this user created.

    What an account's deletion takes once it holds the user's row, past which no
    connection naming the user as its creator can be inserted: one created since
    `hold_owned_or_created` may be held by somebody this deletion never ordered
    itself against. Raises `DBAPIError` with SQLSTATE `55P03` where another transaction
    holds a lock on one of them that conflicts with this one - an edit's, a
    deletion's, a PATCH's, a purge's - but not for the `FOR KEY SHARE` of a write
    merely referencing it.
    """
    await db.execute(
        select(ServiceConnection.id)
        .where(ServiceConnection.created_by_user_id == user_id)
        .order_by(ServiceConnection.id)
        .with_for_update(key_share=True, nowait=True)
    )


async def hold_keyed_by(db: AsyncSession, secret_id: UUID) -> None:
    """Lock `FOR NO KEY UPDATE`, sorted by id, every connection carrying this vault key.

    What deleting the key reaches through `secret_id`'s `SET NULL`, taken before the
    key's row. An account's deletion holds the connections its person created
    before any other row and then, through `created_by_user_id`'s `SET NULL`,
    writes the keys they stored; an organization's deletion holds its connections
    before its cascade deletes its keys. Left to the cascade, the key's deletion
    held the key and waited for the connection, while either of those held the
    connection and waited for the key.
    """
    await db.execute(
        select(ServiceConnection.id)
        .where(ServiceConnection.secret_id == secret_id)
        .order_by(ServiceConnection.id)
        .with_for_update(key_share=True)
    )


async def hold_key_share(db: AsyncSession, service_id: UUID) -> None:
    """Take `FOR KEY SHARE` on the connection's row, as a foreign key referencing it would.

    For an insert naming a connection and its organization: taken before
    `organization_repo.hold_key_share`, the order a deletion of the organization
    locks them in, rather than the order the new row's foreign keys are checked
    in, which follows their triggers' names and so differs between a schema built
    from the models and a migrated one.
    """
    await db.execute(
        select(ServiceConnection.id)
        .where(ServiceConnection.id == service_id)
        .with_for_update(read=True, key_share=True)
    )


async def lock_owned_nowait(db: AsyncSession, organization_ids: list[UUID]) -> None:
    """Lock `FOR UPDATE NOWAIT`, sorted by id, every connection these organizations own.

    What an organization's deletion takes once it holds the organization's row, in
    place of waiting for its cascade to take it. Raises `DBAPIError` with SQLSTATE
    `55P03` where another transaction holds a lock on one of them.
    """
    await db.execute(
        select(ServiceConnection.id)
        .where(ServiceConnection.organization_id.in_(organization_ids))
        .order_by(ServiceConnection.id)
        .with_for_update(nowait=True)
    )
