"""Who is viewing a table, told only to people who may read it (#3902).

The access checks are joins between a membership, a table's visibility and its
schema, so they run against Postgres; Redis is an in-memory hash, the one thing
here that is transport.
"""

import uuid
from collections.abc import Iterator
from unittest.mock import MagicMock

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.redis import RedisClient
from app.core.exceptions import AuthorizationError, NotFoundError
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.user import User
from app.schemas.presence import TableViewer
from app.schemas.virtual_table import RecordCreate, TableCreate, TableRead
from app.services import table_viewers
from app.services.authz.types import Credential, Execution, Principal
from app.services.virtual_tables import VirtualTableService
from tests.integration.virtual_table_support import column, ctx_for, make_org, make_user

pytestmark = pytest.mark.anyio


class _Transaction:
    """A MULTI/EXEC: the commands are queued and run together at `execute`."""

    def __init__(self, store: _Hashes) -> None:
        self.store = store
        self.calls: list[tuple[str, tuple[object, ...]]] = []

    async def __aenter__(self) -> _Transaction:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        return None

    def hget(self, *args: object) -> _Transaction:
        self.calls.append(("hget", args))
        return self

    def hset(self, *args: object) -> _Transaction:
        self.calls.append(("hset", args))
        return self

    def expire(self, *args: object) -> _Transaction:
        self.calls.append(("expire", args))
        return self

    async def execute(self) -> list[object]:
        self.store.transactions.append([name for name, _ in self.calls])
        return [await getattr(self.store, name)(*args) for name, args in self.calls]


class _Hashes:
    def __init__(self) -> None:
        self.hashes: dict[str, dict[str, str]] = {}
        self.transactions: list[list[str]] = []

    def pipeline(self, *, transaction: bool) -> _Transaction:
        assert transaction
        return _Transaction(self)

    async def hget(self, key: str, field: str) -> str | None:
        return self.hashes.get(key, {}).get(field)

    async def hset(self, key: str, field: str, value: str) -> int:
        self.hashes.setdefault(key, {})[field] = value
        return 1

    async def hdel(self, key: str, *fields: str) -> int:
        held = self.hashes.get(key, {})
        return sum(held.pop(field, None) is not None for field in fields)

    async def hgetall(self, key: str) -> dict[str, str]:
        return dict(self.hashes.get(key, {}))

    async def expire(self, key: str, seconds: int) -> bool:
        return True


@pytest.fixture
def hashes() -> Iterator[_Hashes]:
    hashes = _Hashes()
    client = MagicMock(spec=RedisClient)
    client.raw = hashes
    table_viewers.configure(client)
    yield hashes
    table_viewers.configure(None)


async def _member(db: AsyncSession, org: Organization, name: str) -> User:
    user = await make_user(db)
    user.full_name = name
    db.add(OrganizationMember(organization_id=org.id, user_id=user.id, role="member"))
    await db.flush()
    return user


async def _table(
    db: AsyncSession, owner: User, org: Organization, visibility: str, name: str = "Orders"
) -> TableRead:
    return await VirtualTableService(db).create_table(
        ctx_for(owner, org),
        TableCreate(name=name, visibility=visibility, columns=[column("Due", "date")]),
    )


async def _record(db: AsyncSession, owner: User, org: Organization, table: TableRead) -> uuid.UUID:
    written = await VirtualTableService(db).create_record(
        ctx_for(owner, org), table.id, RecordCreate(values={})
    )
    return written.record.id


async def test_a_reader_is_listed_with_the_record_and_cell_they_are_on(
    db: AsyncSession, hashes: _Hashes
) -> None:
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    anna = await _member(db, org, "Anna Nowak")
    table = await _table(db, owner, org, "org")
    record = await _record(db, owner, org, table)
    due = table.columns[0].id
    service = VirtualTableService(db)

    assert await service.view_table(
        ctx_for(anna, org, "member"), table.id, "tab-1", record_id=record, column_id=due
    )
    assert not await service.view_table(
        ctx_for(anna, org, "member"), table.id, "tab-1", record_id=record, column_id=due
    )

    listed = await service.table_viewers(ctx_for(owner, org), table.id)
    assert listed.items == [
        TableViewer(user_id=anna.id, name="Anna Nowak", record_id=record, column_id=due)
    ]


@pytest.mark.security
async def test_a_member_who_cannot_read_the_table_is_neither_kept_nor_told(
    db: AsyncSession, hashes: _Hashes
) -> None:
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    outsider = await _member(db, org, "Piotr")
    table = await _table(db, owner, org, "private")
    service = VirtualTableService(db)
    await service.view_table(ctx_for(owner, org), table.id, "tab-1", record_id=None, column_id=None)

    with pytest.raises(NotFoundError):
        await service.view_table(
            ctx_for(outsider, org, "member"), table.id, "tab-2", record_id=None, column_id=None
        )
    with pytest.raises(NotFoundError):
        await service.table_viewers(ctx_for(outsider, org, "member"), table.id)
    assert [
        item.user_id for item in (await service.table_viewers(ctx_for(owner, org), table.id)).items
    ] == [owner.id]


@pytest.mark.security
async def test_a_table_of_another_organization_is_not_found(
    db: AsyncSession, hashes: _Hashes
) -> None:
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    stranger = await make_user(db)
    elsewhere = await make_org(db, owner=stranger)
    table = await _table(db, owner, org, "org")

    with pytest.raises(NotFoundError):
        await VirtualTableService(db).view_table(
            ctx_for(stranger, elsewhere), table.id, "tab-1", record_id=None, column_id=None
        )
    assert hashes.hashes == {}


async def test_a_record_of_another_table_or_a_column_not_in_it_is_refused(
    db: AsyncSession, hashes: _Hashes
) -> None:
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    table = await _table(db, owner, org, "org")
    other = await _table(db, owner, org, "org", "Returns")
    foreign = await _record(db, owner, org, other)
    record = await _record(db, owner, org, table)
    service = VirtualTableService(db)
    ctx = ctx_for(owner, org)

    with pytest.raises(NotFoundError):
        await service.view_table(ctx, table.id, "tab-1", record_id=foreign, column_id=None)
    with pytest.raises(NotFoundError):
        await service.view_table(
            ctx, table.id, "tab-1", record_id=record, column_id=other.columns[0].id
        )
    assert hashes.hashes == {}


@pytest.mark.security
async def test_a_key_is_not_somebody_looking_at_the_table(
    db: AsyncSession, hashes: _Hashes
) -> None:
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    table = await _table(db, owner, org, "org")
    key = Principal(
        user_id=owner.id,
        organization_id=org.id,
        active_member_role="owner",
        api_key_id=uuid.uuid4(),
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )

    with pytest.raises(AuthorizationError):
        await VirtualTableService(db).view_table(
            key, table.id, "tab-1", record_id=None, column_id=None
        )
    assert hashes.hashes == {}


async def test_somebody_who_left_the_organization_is_not_listed(
    db: AsyncSession, hashes: _Hashes
) -> None:
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    anna = await _member(db, org, "Anna")
    table = await _table(db, owner, org, "org")
    service = VirtualTableService(db)
    await service.view_table(
        ctx_for(anna, org, "member"), table.id, "tab-1", record_id=None, column_id=None
    )

    await db.execute(
        delete(OrganizationMember).where(
            OrganizationMember.organization_id == org.id, OrganizationMember.user_id == anna.id
        )
    )

    assert (await service.table_viewers(ctx_for(owner, org), table.id)).items == []
