"""Table Views against a real database: visibility, ownership, tenant isolation,

and the dependency checker that refuses archiving a column a view still uses.
"""

import uuid
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import AlreadyExistsError, AuthorizationError, NotFoundError
from app.db.models.resource_grant import GrantLevel
from app.repositories import resource_grant_repo, table_view_repo
from app.schemas.table_view import (
    KanbanConfig,
    TableDisplay,
    TableViewConfig,
    TableViewCreate,
    TableViewUpdate,
)
from app.schemas.virtual_table import RecordFilter, RecordSort, SchemaUpdate
from app.services.access import TABLE
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.virtual_tables import TableViewService, VirtualTableService
from app.services.virtual_tables.exceptions import (
    InvalidQueryError,
    SchemaDependencyError,
    TableArchivedError,
)
from tests.integration.virtual_table_support import (
    cid,
    column,
    ctx_for,
    make_org,
    make_user,
    orders_table,
)

pytestmark = pytest.mark.anyio


class _FakeDbApiError(Exception):
    """Stands in for the asyncpg exception `IntegrityError.orig` wraps.

    asyncpg's own `PostgresError` subclasses carry `constraint_name` from the
    server's diagnostics, which is exactly what the service inspects to tell a
    genuine name clash from some other constraint reaching the same `except`.
    """

    def __init__(self, constraint_name: str) -> None:
        super().__init__(f"constraint {constraint_name!r} violated")
        self.constraint_name = constraint_name


async def _setup(db):
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    tables = VirtualTableService(db)
    views = TableViewService(db)
    ctx = ctx_for(owner, org)
    table = await orders_table(tables, ctx)
    return views, tables, ctx, owner, org, table


async def test_a_view_is_created_and_read_back(db):
    views, _tables, ctx, _owner, _org, table = await _setup(db)

    created = await views.create_view(
        ctx,
        table.id,
        TableViewCreate(name="Open orders", kind="table", config=TableViewConfig()),
    )

    assert created.name == "Open orders"
    assert created.kind == "table"
    assert created.visibility == "private"
    assert created.can_manage is True
    fetched = await views.get_view(ctx, table.id, created.id)
    assert fetched == created


async def test_two_views_of_the_same_name_under_one_table_are_refused(db):
    views, _tables, ctx, _owner, _org, table = await _setup(db)
    await views.create_view(ctx, table.id, TableViewCreate(name="Mine", kind="table"))

    with pytest.raises(AlreadyExistsError):
        await views.create_view(ctx, table.id, TableViewCreate(name="Mine", kind="kanban"))


async def test_a_duplicate_name_racing_past_the_check_is_still_a_409(db, monkeypatch):
    # The get-by-name check above is not atomic: two concurrent creates of the
    # same name both pass it, and `UniqueConstraint(table_id, owner_user_id,
    # name)` refuses the second insert. That `IntegrityError` must become the
    # same 409 the check raises, not an unhandled 500.
    views, _tables, ctx, _owner, _org, table = await _setup(db)
    monkeypatch.setattr(
        table_view_repo,
        "create",
        AsyncMock(
            side_effect=IntegrityError("insert", {}, _FakeDbApiError("uq_table_view_owner_name"))
        ),
    )

    with pytest.raises(AlreadyExistsError):
        await views.create_view(ctx, table.id, TableViewCreate(name="Mine", kind="table"))


async def test_a_different_constraint_violation_on_create_is_not_mistaken_for_a_name_clash(
    db, monkeypatch
):
    # A create that hits some other constraint must not be reported as "this
    # name is taken" just because it reached the same `except IntegrityError`.
    views, _tables, ctx, _owner, _org, table = await _setup(db)
    monkeypatch.setattr(
        table_view_repo,
        "create",
        AsyncMock(
            side_effect=IntegrityError("insert", {}, _FakeDbApiError("table_views_org_table_fkey"))
        ),
    )

    with pytest.raises(IntegrityError):
        await views.create_view(ctx, table.id, TableViewCreate(name="Mine", kind="table"))


async def test_a_duplicate_rename_racing_past_the_check_is_still_a_409(db, monkeypatch):
    views, _tables, ctx, _owner, _org, table = await _setup(db)
    view = await views.create_view(ctx, table.id, TableViewCreate(name="Mine", kind="table"))
    monkeypatch.setattr(
        table_view_repo,
        "update",
        AsyncMock(
            side_effect=IntegrityError("update", {}, _FakeDbApiError("uq_table_view_owner_name"))
        ),
    )

    with pytest.raises(AlreadyExistsError):
        await views.update_view(ctx, table.id, view.id, TableViewUpdate(name="Taken"))


async def test_an_integrity_error_on_a_non_rename_update_is_not_mistaken_for_a_name_clash(
    db, monkeypatch
):
    # Only a concurrent rename can legitimately hit the unique constraint here;
    # translating every `IntegrityError` into "name already exists" would
    # misreport a different failure as one about a name this caller never
    # asked to change.
    views, _tables, ctx, _owner, _org, table = await _setup(db)
    view = await views.create_view(ctx, table.id, TableViewCreate(name="Mine", kind="table"))
    monkeypatch.setattr(
        table_view_repo,
        "update",
        AsyncMock(
            side_effect=IntegrityError("update", {}, _FakeDbApiError("uq_table_view_owner_name"))
        ),
    )

    with pytest.raises(IntegrityError):
        await views.update_view(ctx, table.id, view.id, TableViewUpdate(visibility="shared"))


async def test_a_different_constraint_violation_on_a_rename_is_not_mistaken_for_a_name_clash(
    db, monkeypatch
):
    # A rename that hits some other constraint - the organization/table
    # foreign key, say - is not a name clash just because a name changed in
    # the same request. Only the constraint the check itself guards against
    # (`uq_table_view_owner_name`) may be translated into the 409.
    views, _tables, ctx, _owner, _org, table = await _setup(db)
    view = await views.create_view(ctx, table.id, TableViewCreate(name="Mine", kind="table"))
    monkeypatch.setattr(
        table_view_repo,
        "update",
        AsyncMock(
            side_effect=IntegrityError("update", {}, _FakeDbApiError("table_views_org_table_fkey"))
        ),
    )

    with pytest.raises(IntegrityError):
        await views.update_view(ctx, table.id, view.id, TableViewUpdate(name="Renamed"))


async def test_creating_a_view_needs_table_edit_not_merely_view(db):
    views, _tables, _ctx, _owner, org, table = await _setup(db)
    colleague = await make_user(db)
    viewer_ctx = ctx_for(colleague, org, "viewer")
    await resource_grant_repo.upsert(
        db,
        organization_id=org.id,
        subject_user_id=colleague.id,
        resource_type=TABLE.key,
        resource_id=table.id,
        level=GrantLevel.READ,
    )

    with pytest.raises(NotFoundError):
        await views.create_view(viewer_ctx, table.id, TableViewCreate(name="Nope", kind="table"))


async def test_a_private_view_is_invisible_to_a_colleague_and_a_shared_one_is_not(db):
    views, _tables, ctx, owner, org, table = await _setup(db)
    colleague = await make_user(db)
    colleague_ctx = ctx_for(colleague, org, "member")
    await resource_grant_repo.upsert(
        db,
        organization_id=org.id,
        subject_user_id=colleague.id,
        resource_type=TABLE.key,
        resource_id=table.id,
        level=GrantLevel.EDIT,
    )
    private_view = await views.create_view(
        ctx, table.id, TableViewCreate(name="Private", kind="table")
    )
    shared_view = await views.create_view(
        ctx, table.id, TableViewCreate(name="Shared", kind="list", visibility="shared")
    )

    listing = await views.list_views(colleague_ctx, table.id)
    assert [item.id for item in listing.items] == [shared_view.id]
    with pytest.raises(NotFoundError):
        await views.get_view(colleague_ctx, table.id, private_view.id)
    seen_shared = await views.get_view(colleague_ctx, table.id, shared_view.id)
    assert (seen_shared.can_manage, seen_shared.can_delete) == (False, False)


async def test_only_the_owner_or_an_all_scope_caller_may_change_or_delete_a_view(db):
    views, _tables, ctx, owner, org, table = await _setup(db)
    colleague = await make_user(db)
    colleague_ctx = ctx_for(colleague, org, "member")
    await resource_grant_repo.upsert(
        db,
        organization_id=org.id,
        subject_user_id=colleague.id,
        resource_type=TABLE.key,
        resource_id=table.id,
        level=GrantLevel.EDIT,
    )
    shared_view = await views.create_view(
        ctx, table.id, TableViewCreate(name="Shared", kind="list", visibility="shared")
    )

    # The colleague can see it (it is shared) but does not own it and holds no
    # `tables:edit` scope of `ALL` - refused as a 404, the same as a private view.
    with pytest.raises(NotFoundError):
        await views.update_view(
            colleague_ctx, table.id, shared_view.id, TableViewUpdate(name="Mine now")
        )
    with pytest.raises(NotFoundError):
        await views.delete_view(colleague_ctx, table.id, shared_view.id)

    # An admin (`tables:edit` = ALL) may manage it without being its owner.
    admin = await make_user(db)
    admin_ctx = ctx_for(admin, org, "admin")
    renamed = await views.update_view(
        admin_ctx, table.id, shared_view.id, TableViewUpdate(name="Renamed")
    )
    assert renamed.name == "Renamed"
    await views.delete_view(admin_ctx, table.id, shared_view.id)
    with pytest.raises(NotFoundError):
        await views.get_view(ctx, table.id, shared_view.id)


@pytest.mark.security
async def test_an_all_scope_caller_can_delete_a_colleagues_private_view_but_never_change_it(db):
    # `_manageable_view` must not route through `_visible_view`: that hides a
    # private view from anyone but its owner, which would also hide it from an
    # admin `_may_manage` already says may manage it - leaving no one able to
    # delete an orphaned private view (say, its owner left the organization)
    # that still blocks archiving a column it references.
    views, _tables, ctx, _owner, org, table = await _setup(db)
    private_view = await views.create_view(
        ctx, table.id, TableViewCreate(name="Mine", kind="table", visibility="private")
    )

    admin = await make_user(db)
    admin_ctx = ctx_for(admin, org, "admin")
    for change in (
        TableViewUpdate(name="Reclaimed"),
        TableViewUpdate(visibility="shared"),
        TableViewUpdate(),
    ):
        with pytest.raises(NotFoundError) as refused:
            await views.update_view(admin_ctx, table.id, private_view.id, change)
        assert "config" not in str(refused.value.details)
    untouched = await views.get_view(ctx, table.id, private_view.id)
    assert (untouched.name, untouched.visibility) == ("Mine", "private")

    await views.delete_view(admin_ctx, table.id, private_view.id)
    with pytest.raises(NotFoundError):
        await views.get_view(ctx, table.id, private_view.id)


@pytest.mark.security
async def test_only_the_owner_shares_a_view_or_makes_it_private(db):
    views, _tables, ctx, _owner, org, table = await _setup(db)
    view = await views.create_view(
        ctx, table.id, TableViewCreate(name="Mine", kind="table", visibility="private")
    )
    shared = await views.update_view(ctx, table.id, view.id, TableViewUpdate(visibility="shared"))
    assert shared.visibility == "shared"

    admin_ctx = ctx_for(await make_user(db), org, "admin")
    with pytest.raises(AuthorizationError) as refused:
        await views.update_view(
            admin_ctx, table.id, view.id, TableViewUpdate(visibility="private", name="Hidden")
        )
    assert refused.value.details["fields"][0]["field"] == "visibility"
    after = await views.get_view(ctx, table.id, view.id)
    assert (after.name, after.visibility) == ("Mine", "shared")

    # Restating the visibility it already has is not a change of it.
    renamed = await views.update_view(
        admin_ctx, table.id, view.id, TableViewUpdate(visibility="shared", name="Team")
    )
    assert (renamed.name, renamed.visibility) == ("Team", "shared")


async def test_renaming_to_a_taken_name_is_refused_and_a_no_op_rename_is_not(db):
    views, _tables, ctx, _owner, _org, table = await _setup(db)
    await views.create_view(ctx, table.id, TableViewCreate(name="Taken", kind="table"))
    view = await views.create_view(ctx, table.id, TableViewCreate(name="Mine", kind="table"))

    with pytest.raises(AlreadyExistsError):
        await views.update_view(ctx, table.id, view.id, TableViewUpdate(name="Taken"))

    same = await views.update_view(ctx, table.id, view.id, TableViewUpdate(name="Mine"))
    assert same.name == "Mine"


async def test_updating_config_and_visibility_persists_and_reads_back(db):
    views, _tables, ctx, _owner, _org, table = await _setup(db)
    status_id = next(c.id for c in table.columns if c.label == "Status")
    view = await views.create_view(ctx, table.id, TableViewCreate(name="Board", kind="kanban"))

    updated = await views.update_view(
        ctx,
        table.id,
        view.id,
        TableViewUpdate(
            visibility="shared",
            config=TableViewConfig(
                filters=[
                    RecordFilter(
                        column_id=status_id,
                        op="eq",
                        value=str(
                            next(c for c in table.columns if c.id == status_id).options[0].id
                        ),
                    )
                ],
                search="  rush ",
                sort=RecordSort(by="created_at", direction="desc"),
                group_by=status_id,
            ),
        ),
    )

    assert updated.visibility == "shared"
    assert updated.config.group_by == status_id
    assert updated.config.filters[0].column_id == status_id
    fetched = await views.get_view(ctx, table.id, view.id)
    assert fetched.config.sort.direction == "desc"
    assert fetched.config.search == "rush"


async def test_an_update_with_nothing_set_changes_nothing(db):
    views, _tables, ctx, _owner, _org, table = await _setup(db)
    view = await views.create_view(ctx, table.id, TableViewCreate(name="Mine", kind="table"))

    same = await views.update_view(ctx, table.id, view.id, TableViewUpdate())

    assert same == view


async def test_listing_can_be_narrowed_to_one_kind(db):
    views, _tables, ctx, _owner, _org, table = await _setup(db)
    await views.create_view(ctx, table.id, TableViewCreate(name="Grid", kind="table"))
    await views.create_view(ctx, table.id, TableViewCreate(name="Board", kind="kanban"))

    only_kanban = await views.list_views(ctx, table.id, kind="kanban")

    assert [item.name for item in only_kanban.items] == ["Board"]


@pytest.mark.security
async def test_another_organizations_table_has_no_views_to_see(db):
    views, _tables, ctx, _owner, _org, table = await _setup(db)
    await views.create_view(ctx, table.id, TableViewCreate(name="Mine", kind="table"))
    outsider = await make_user(db)
    other_org = await make_org(db, owner=outsider)
    intruder = ctx_for(outsider, other_org, "owner")

    with pytest.raises(NotFoundError):
        await views.list_views(intruder, table.id)


async def test_archiving_a_column_a_view_still_uses_is_refused(db):
    views, tables, ctx, _owner, _org, table = await _setup(db)
    status_id = next(c.id for c in table.columns if c.label == "Status")
    await views.create_view(
        ctx,
        table.id,
        TableViewCreate(
            name="Board",
            kind="kanban",
            config=TableViewConfig(group_by=status_id),
        ),
    )

    with pytest.raises(SchemaDependencyError) as raised:
        await tables.update_schema(
            ctx,
            table.id,
            SchemaUpdate(
                expected_version=1,
                columns=[
                    column(c.label, c.type, id=c.id) for c in table.columns if c.label != "Status"
                ],
            ),
        )
    dependents = raised.value.details["dependents"]
    assert [(item["kind"], item["name"]) for item in dependents] == [("table_view", "Board")]


async def test_archiving_a_column_no_view_uses_is_not_refused(db):
    views, tables, ctx, _owner, _org, table = await _setup(db)
    status_id = next(c.id for c in table.columns if c.label == "Status")
    await views.create_view(
        ctx,
        table.id,
        TableViewCreate(name="Board", kind="kanban", config=TableViewConfig(group_by=status_id)),
    )
    quantity_id = next(c.id for c in table.columns if c.label == "Quantity")

    changed = await tables.update_schema(
        ctx,
        table.id,
        SchemaUpdate(
            expected_version=1,
            columns=[
                column(c.label, c.type, id=c.id) for c in table.columns if c.label != "Quantity"
            ],
        ),
    )

    archived = next(c for c in changed.columns if c.id == quantity_id)
    assert archived.archived is True


async def test_archiving_the_whole_table_does_not_ask_the_view_checker(db):
    views, tables, ctx, _owner, _org, table = await _setup(db)
    status_id = next(c.id for c in table.columns if c.label == "Status")
    await views.create_view(
        ctx,
        table.id,
        TableViewCreate(name="Board", kind="kanban", config=TableViewConfig(group_by=status_id)),
    )

    archived = await tables.archive_table(ctx, table.id)

    assert archived.archived_at is not None


async def _builders_table_and_an_editing_member(db):
    """A table a builder owns, and a member holding an edit grant on it.

    The builder's `tables:edit` scope is `SHARED`, so the member's private views
    are none of theirs - the shape that let a lower principal block a higher one.
    """
    org_owner = await make_user(db)
    org = await make_org(db, owner=org_owner)
    tables = VirtualTableService(db)
    views = TableViewService(db)
    builder = await make_user(db)
    builder_ctx = ctx_for(builder, org, "builder")
    table = await orders_table(tables, builder_ctx)
    member = await make_user(db)
    await resource_grant_repo.upsert(
        db,
        organization_id=org.id,
        subject_user_id=member.id,
        resource_type=TABLE.key,
        resource_id=table.id,
        level=GrantLevel.EDIT,
    )
    return views, tables, builder_ctx, ctx_for(member, org, "member"), table


def _without(table, label: str) -> SchemaUpdate:
    """The schema update that archives the column `label`, leaving the rest as they are."""
    return SchemaUpdate(
        expected_version=table.schema_version,
        columns=[column(c.label, c.type, id=c.id) for c in table.columns if c.label != label],
    )


@pytest.mark.security
async def test_another_members_private_view_neither_blocks_a_column_archive_nor_is_named(db):
    """The archive used to be refused with the private view's id in the details -
    an id `get_view` answers 404 for, naming a row the caller may not know exists,
    and blocking them with no way to see or clear it."""
    views, tables, builder_ctx, member_ctx, table = await _builders_table_and_an_editing_member(db)
    status_id = next(c.id for c in table.columns if c.label == "Status")
    private = await views.create_view(
        member_ctx,
        table.id,
        TableViewCreate(
            name="My board",
            kind="kanban",
            config=TableViewConfig(
                filters=[RecordFilter(column_id=status_id, op="is_null", value=False)],
                sort=RecordSort(by=str(status_id), direction="desc"),
                group_by=status_id,
            ),
        ),
    )

    changed = await tables.update_schema(builder_ctx, table.id, _without(table, "Status"))

    assert next(c for c in changed.columns if c.id == status_id).archived is True
    # Its owner reads it with everything that named the archived column dropped.
    after = await views.get_view(member_ctx, table.id, private.id)
    assert after.config.filters == []
    assert after.config.sort == RecordSort()
    assert after.config.group_by is None


async def test_only_a_view_the_caller_can_change_blocks_a_column_archive_and_is_named(db):
    """A member's shared view used to block a builder who could see it but neither
    change nor delete it - their archive refused with no way to clear what refused it.
    It now blocks only someone who could clear it: its owner, or an `ALL`-scope caller."""
    views, tables, builder_ctx, member_ctx, table = await _builders_table_and_an_editing_member(db)
    status_id = next(c.id for c in table.columns if c.label == "Status")
    shared = await views.create_view(
        member_ctx,
        table.id,
        TableViewCreate(
            name="Team board",
            kind="kanban",
            visibility="shared",
            config=TableViewConfig(group_by=status_id),
        ),
    )
    own = await views.create_view(
        builder_ctx,
        table.id,
        TableViewCreate(
            name="Mine",
            kind="table",
            config=TableViewConfig(sort=RecordSort(by=str(status_id))),
        ),
    )
    admin_ctx = Principal(
        active_member_role="admin",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.NONE
        if Execution.REQUEST in (Execution.JOB, Execution.TRIGGER_FIRE, Execution.WORKFLOW_DISPATCH)
        else Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        user_id=(await make_user(db)).id,
        organization_id=builder_ctx.organization_id,
    )

    with pytest.raises(SchemaDependencyError) as by_builder:
        await tables.update_schema(builder_ctx, table.id, _without(table, "Status"))
    with pytest.raises(SchemaDependencyError) as by_admin:
        await tables.update_schema(admin_ctx, table.id, _without(table, "Status"))

    assert [item["id"] for item in by_builder.value.details["dependents"]] == [own.id]
    assert [item["id"] for item in by_admin.value.details["dependents"]] == [shared.id]

    await views.delete_view(builder_ctx, table.id, own.id)
    await tables.update_schema(builder_ctx, table.id, _without(table, "Status"))
    # The shared view it did not block reads on, with the archived grouping dropped.
    assert (await views.get_view(member_ctx, table.id, shared.id)).config.group_by is None


async def test_a_view_that_only_shows_a_column_does_not_block_archiving_it(db):
    views, tables, ctx, _owner, _org, table = await _setup(db)
    customer_id = next(c.id for c in table.columns if c.label == "Customer")
    status_id = next(c.id for c in table.columns if c.label == "Status")
    view = await views.create_view(
        ctx,
        table.id,
        TableViewCreate(
            name="Narrow",
            kind="table",
            config=TableViewConfig(
                visible_columns=[customer_id, status_id],
                display=TableDisplay(
                    column_order=["updated_at", status_id, customer_id], wrap_text=True
                ),
            ),
        ),
    )

    await tables.update_schema(ctx, table.id, _without(table, "Status"))

    listed = await views.list_views(ctx, table.id)
    assert [item.config.visible_columns for item in listed.items if item.id == view.id] == [
        [customer_id]
    ]
    projected = next(item.config.display for item in listed.items if item.id == view.id)
    assert projected.column_order == ["updated_at", customer_id]
    assert projected.wrap_text is True


async def test_a_view_left_showing_no_live_column_shows_them_all(db):
    """Pruned to `[]`, the view rendered a grid with no columns and no row to open."""
    views, tables, ctx, _owner, _org, table = await _setup(db)
    status_id = next(c.id for c in table.columns if c.label == "Status")
    view = await views.create_view(
        ctx,
        table.id,
        TableViewCreate(
            name="Only status", kind="table", config=TableViewConfig(visible_columns=[status_id])
        ),
    )

    await tables.update_schema(ctx, table.id, _without(table, "Status"))

    assert (await views.get_view(ctx, table.id, view.id)).config.visible_columns is None


@pytest.mark.security
async def test_a_view_owner_who_lost_edit_access_cannot_reshape_or_reshare_it_but_can_delete_it(
    db,
):
    """Creating a view needs `tables:edit`; changing one used to need only
    `tables:view`, so an owner downgraded to read could still publish it to every
    reader of the table."""
    views, _tables, _builder_ctx, member_ctx, table = await _builders_table_and_an_editing_member(
        db
    )
    view = await views.create_view(member_ctx, table.id, TableViewCreate(name="Mine", kind="table"))
    await resource_grant_repo.upsert(
        db,
        organization_id=member_ctx.organization_id,
        subject_user_id=member_ctx.subject_id,
        resource_type=TABLE.key,
        resource_id=table.id,
        level=GrantLevel.READ,
    )

    with pytest.raises(NotFoundError):
        await views.update_view(
            member_ctx,
            table.id,
            view.id,
            TableViewUpdate(name="Published", visibility="shared"),
        )
    after = await views.get_view(member_ctx, table.id, view.id)
    assert after.visibility == "private"
    # What the console offers agrees: no rename or reshare, but still a delete.
    assert (after.can_manage, after.can_delete) == (False, True)
    await views.delete_view(member_ctx, table.id, view.id)
    with pytest.raises(NotFoundError):
        await views.get_view(member_ctx, table.id, view.id)


async def test_listing_views_pages_them_and_counts_them_all(db):
    views, _tables, ctx, _owner, _org, table = await _setup(db)
    for name in ("C", "A", "B"):
        await views.create_view(ctx, table.id, TableViewCreate(name=name, kind="table"))

    first = await views.list_views(ctx, table.id, limit=2)
    rest = await views.list_views(ctx, table.id, skip=2, limit=2)

    assert [item.name for item in first.items] == ["A", "B"]
    assert [item.name for item in rest.items] == ["C"]
    assert first.total == rest.total == 3


async def _a_colleague_with(db, org, table):
    """A member holding an edit grant on `table`."""
    colleague = await make_user(db)
    await resource_grant_repo.upsert(
        db,
        organization_id=org.id,
        subject_user_id=colleague.id,
        resource_type=TABLE.key,
        resource_id=table.id,
        level=GrantLevel.EDIT,
    )
    return ctx_for(colleague, org, "member")


def _is_view_not_found(error: NotFoundError, view_id: uuid.UUID) -> bool:
    return error.message == "View not found" and error.details == {"view_id": view_id}


@pytest.mark.security
async def test_a_colleague_cannot_find_a_private_view_by_id(db):
    views, _tables, ctx, _owner, org, table = await _setup(db)
    colleague_ctx = await _a_colleague_with(db, org, table)
    private = await views.create_view(ctx, table.id, TableViewCreate(name="Mine", kind="table"))

    with pytest.raises(NotFoundError) as raised:
        await views.find_view(colleague_ctx, private.id)

    assert _is_view_not_found(raised.value, private.id)


@pytest.mark.security
async def test_an_org_owner_cannot_find_someone_else_s_private_view(db):
    views, _tables, owner_ctx, _owner, org, table = await _setup(db)
    member_ctx = await _a_colleague_with(db, org, table)
    private = await views.create_view(
        member_ctx, table.id, TableViewCreate(name="Mine", kind="table")
    )

    with pytest.raises(NotFoundError) as raised:
        await views.find_view(owner_ctx, private.id)

    assert _is_view_not_found(raised.value, private.id)


@pytest.mark.security
async def test_a_member_app_admin_cannot_find_someone_else_s_private_view(db):
    """A platform superadmin holds every permission at `ALL`, and still no one's private view."""
    views, _tables, owner_ctx, _owner, org, table = await _setup(db)
    private = await views.create_view(
        owner_ctx, table.id, TableViewCreate(name="Mine", kind="table")
    )
    app_admin = Principal(
        active_member_role="member",
        account_is_app_admin=True,
        execution=Execution.REQUEST,
        credential=Credential.NONE
        if Execution.REQUEST in (Execution.JOB, Execution.TRIGGER_FIRE, Execution.WORKFLOW_DISPATCH)
        else Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        user_id=(await make_user(db)).id,
        organization_id=org.id,
    )

    with pytest.raises(NotFoundError) as raised:
        await views.find_view(app_admin, private.id)

    assert _is_view_not_found(raised.value, private.id)


@pytest.mark.security
async def test_a_view_in_another_org_is_not_found(db):
    views, _tables, ctx, _owner, _org, table = await _setup(db)
    shared = await views.create_view(
        ctx, table.id, TableViewCreate(name="Team", kind="table", visibility="shared")
    )
    outsider = await make_user(db)
    intruder = ctx_for(outsider, await make_org(db, owner=outsider), "owner")

    with pytest.raises(NotFoundError) as raised:
        await views.find_view(intruder, shared.id)

    assert _is_view_not_found(raised.value, shared.id)


async def test_a_shared_view_is_found_with_its_live_config(db):
    views, tables, builder_ctx, member_ctx, table = await _builders_table_and_an_editing_member(db)
    status_id = next(c.id for c in table.columns if c.label == "Status")
    customer_id = next(c.id for c in table.columns if c.label == "Customer")
    shared = await views.create_view(
        member_ctx,
        table.id,
        TableViewCreate(
            name="Team board",
            kind="kanban",
            visibility="shared",
            config=TableViewConfig(
                filters=[RecordFilter(column_id=status_id, op="is_null", value=False)],
                visible_columns=[customer_id, status_id],
                group_by=status_id,
            ),
        ),
    )
    await tables.update_schema(builder_ctx, table.id, _without(table, "Status"))

    bound = await views.find_view(builder_ctx, shared.id)

    assert bound.view.id == shared.id
    assert bound.table_id == table.id
    assert bound.config.filters == []
    assert bound.config.group_by is None
    assert bound.config.visible_columns == [customer_id]
    assert bound.filters_dropped is True
    # The current schema, the archived column included.
    assert [(c.id, c.archived) for c in bound.columns if c.id == status_id] == [(status_id, True)]
    assert len(bound.columns) == len(table.columns)


async def test_a_view_with_every_filter_live_has_none_dropped(db):
    views, _tables, ctx, _owner, _org, table = await _setup(db)
    status_id = next(c.id for c in table.columns if c.label == "Status")
    view = await views.create_view(
        ctx,
        table.id,
        TableViewCreate(
            name="Open",
            kind="table",
            config=TableViewConfig(
                filters=[RecordFilter(column_id=status_id, op="is_null", value=False)]
            ),
        ),
    )

    bound = await views.find_view(ctx, view.id)

    assert [item.column_id for item in bound.config.filters] == [status_id]
    assert bound.filters_dropped is False


async def test_a_view_on_an_archived_table_is_refused(db):
    views, tables, ctx, _owner, _org, table = await _setup(db)
    own = await views.create_view(ctx, table.id, TableViewCreate(name="Mine", kind="table"))
    await tables.archive_table(ctx, table.id)

    with pytest.raises(TableArchivedError):
        await views.find_view(ctx, own.id)


@pytest.mark.security
async def test_someone_else_s_private_view_on_an_archived_table_is_not_found(db):
    views, tables, owner_ctx, _owner, org, table = await _setup(db)
    member_ctx = await _a_colleague_with(db, org, table)
    private = await views.create_view(
        member_ctx, table.id, TableViewCreate(name="Mine", kind="table")
    )
    await tables.archive_table(owner_ctx, table.id)

    with pytest.raises(NotFoundError) as raised:
        await views.find_view(owner_ctx, private.id)

    assert _is_view_not_found(raised.value, private.id)


@pytest.mark.security
async def test_a_view_on_an_unreachable_table_and_a_missing_view_raise_the_same_error(db):
    """The table's own 404 names the table: re-raised as is, it would say a view exists there."""
    views, _tables, ctx, _owner, org, table = await _setup(db)
    shared = await views.create_view(
        ctx, table.id, TableViewCreate(name="Team", kind="table", visibility="shared")
    )
    stranger_ctx = ctx_for(await make_user(db), org, "member")
    missing_id = uuid.uuid4()

    with pytest.raises(NotFoundError) as unreachable:
        await views.find_view(stranger_ctx, shared.id)
    with pytest.raises(NotFoundError) as missing:
        await views.find_view(stranger_ctx, missing_id)

    assert unreachable.value.message == missing.value.message == "View not found"
    assert unreachable.value.code == missing.value.code
    assert unreachable.value.details == {"view_id": shared.id}
    assert missing.value.details == {"view_id": missing_id}
    assert unreachable.value.__cause__ is None
    assert unreachable.value.__suppress_context__ is True


async def test_find_view_reads_the_view_once(db, monkeypatch):
    views, _tables, ctx, _owner, _org, table = await _setup(db)
    view = await views.create_view(ctx, table.id, TableViewCreate(name="Mine", kind="table"))
    spy = AsyncMock(wraps=table_view_repo.get)
    monkeypatch.setattr(table_view_repo, "get", spy)

    await views.find_view(ctx, view.id)

    assert spy.await_count == 1


@pytest.mark.parametrize("value", ["bad\x00", "bad\ud800", float("nan")])
@pytest.mark.parametrize("create", [False, True])
def test_saved_view_requests_refuse_jsonb_incompatible_filter_values(value, create):
    from pydantic import ValidationError

    payload = {
        "config": {"filters": [{"column_id": str(uuid.uuid4()), "op": "eq", "value": value}]}
    }
    if create:
        payload.update(name="View", kind="table")
    with pytest.raises(ValidationError):
        (TableViewCreate if create else TableViewUpdate).model_validate(payload)


@pytest.mark.security
async def test_a_private_view_loses_clauses_invalidated_by_another_members_retyping(db):
    from app.schemas.virtual_table import OptionInput, RecordQuery

    views, tables, editor, member, table = await _builders_table_and_an_editing_member(db)
    ids = {c.label: c.id for c in table.columns}
    saved = await views.create_view(
        member,
        table.id,
        TableViewCreate(
            name="Private",
            kind="kanban",
            config=TableViewConfig(
                filters=[
                    RecordFilter(column_id=ids["Customer"], op="contains", value="Ada"),
                    RecordFilter(column_id=ids["Paid"], op="eq", value=True),
                ],
                sort=RecordSort(by=str(ids["Status"])),
                group_by=ids["Status"],
            ),
        ),
    )
    await tables.update_schema(
        editor,
        table.id,
        SchemaUpdate(
            expected_version=table.schema_version,
            columns=[
                column(
                    c.label,
                    {"Customer": "number", "Status": "multi_select"}.get(c.label, c.type),
                    id=c.id,
                    **({"options": [OptionInput(label="One")]} if c.label == "Status" else {}),
                )
                for c in table.columns
            ],
        ),
    )
    read = await views.get_view(member, table.id, saved.id)
    assert [item.column_id for item in read.config.filters] == [ids["Paid"]]
    assert read.config.sort == RecordSort() and read.config.group_by is None
    bound = await views.find_view(member, saved.id)
    assert bound.filters_dropped is True
    # Stored private state belongs to its owner; projection does not rewrite it.
    stored = await table_view_repo.get(db, organization_id=member.organization_id, view_id=saved.id)
    assert stored is not None and len(stored.config["filters"]) == 2
    await tables.list_records(
        member, table.id, RecordQuery(filters=read.config.filters, sort=read.config.sort)
    )


async def test_view_presentation_round_trips_without_changing_the_table(db):
    views, tables, ctx, _owner, _org, table = await _setup(db)
    live = [column for column in table.columns if not column.archived]
    display = TableDisplay(
        column_order=["updated_at", live[-1].id, live[0].id],
        hidden_system_columns=["created_by"],
        wrap_text=True,
        date_format="day_first",
        time_format="24h",
    )
    created = await views.create_view(
        ctx,
        table.id,
        TableViewCreate(
            name="Reading",
            kind="table",
            config=TableViewConfig(display=display, visible_columns=[live[0].id]),
        ),
    )
    assert created.config.display == display
    loaded = await views.get_view(ctx, table.id, created.id)
    assert loaded.config.display == display
    updated = await views.update_view(
        ctx,
        table.id,
        created.id,
        TableViewUpdate(
            config=loaded.config.model_copy(
                update={"display": display.model_copy(update={"time_format": "hidden"})}
            ),
        ),
    )
    assert updated.config.display.time_format == "hidden"
    assert updated.config.visible_columns == [live[0].id]
    unchanged = await tables.describe_table(ctx, table.id)
    assert unchanged.columns == table.columns
    assert unchanged.schema_version == table.schema_version


async def test_a_view_can_intentionally_hide_every_custom_column(db):
    views, _tables, ctx, _owner, _org, table = await _setup(db)
    created = await views.create_view(
        ctx,
        table.id,
        TableViewCreate(
            name="Only metadata",
            kind="table",
            config=TableViewConfig(visible_columns=[]),
        ),
    )
    assert (await views.get_view(ctx, table.id, created.id)).config.visible_columns == []


async def test_default_view_must_be_shared_and_belong_to_the_table_and_resets_on_delete(db):
    from app.core.exceptions import BadRequestError
    from app.db.models.virtual_table import VirtualTable
    from app.schemas.virtual_table import TableCreate, TableUpdate

    views, tables, ctx, owner, org, table = await _setup(db)
    private = await views.create_view(ctx, table.id, TableViewCreate(name="Only me", kind="table"))
    with pytest.raises(BadRequestError, match="shared saved view"):
        await tables.update_table(ctx, table.id, TableUpdate(default_view_id=private.id))
    shared = await views.create_view(
        ctx, table.id, TableViewCreate(name="Everyone", kind="table", visibility="shared")
    )
    updated = await tables.update_table(ctx, table.id, TableUpdate(default_view_id=shared.id))
    assert updated.default_view_id == shared.id
    with pytest.raises(BadRequestError, match="another default"):
        await views.update_view(ctx, table.id, shared.id, TableViewUpdate(visibility="private"))
    other = await tables.create_table(ctx, TableCreate(name="Other tasks"))
    with pytest.raises(BadRequestError, match="shared saved view"):
        await tables.update_table(ctx, other.id, TableUpdate(default_view_id=shared.id))
    await views.delete_view(ctx, table.id, shared.id)
    persisted = await db.get(VirtualTable, table.id)
    await db.refresh(persisted)
    assert (await tables.describe_table(ctx, table.id)).default_view_id is None


async def test_a_board_keeps_its_rows_limits_and_sum_and_refuses_ones_that_do_not_fit(db):
    views, _tables, ctx, _owner, _org, table = await _setup(db)
    status = next(item for item in table.columns if item.label == "Status")
    lane = status.options[0].id
    fitting = TableViewConfig(
        group_by=status.id,
        kanban=KanbanConfig(
            column_limits={lane: 2},
            card_sum_field=uuid.UUID(cid(table, "Quantity")),
        ),
    )

    board = await views.create_view(
        ctx, table.id, TableViewCreate(name="Board", kind="kanban", config=fitting)
    )
    assert board.config.kanban == fitting.kanban

    wrong = fitting.model_copy(
        update={"kanban": KanbanConfig(card_sum_field=uuid.UUID(cid(table, "Customer")))}
    )
    with pytest.raises(InvalidQueryError):
        await views.create_view(
            ctx, table.id, TableViewCreate(name="Wrong", kind="kanban", config=wrong)
        )
    with pytest.raises(InvalidQueryError):
        await views.update_view(ctx, table.id, board.id, TableViewUpdate(config=wrong))


async def test_an_undo_archives_a_table_only_while_nothing_changed_it(db):
    """#3959 review: the undo compared what the client last read, and raced a write."""
    from datetime import timedelta

    from app.core.exceptions import ConflictError
    from app.schemas.virtual_table import RecordCreate

    views, tables, ctx, owner, _org, table = await _setup(db)
    made = await tables.describe_table(ctx, table.id)
    moment = made.updated_at or made.created_at

    await tables.create_record(ctx, table.id, RecordCreate(values={}))
    with pytest.raises(ConflictError) as refused:
        await tables.archive_table(ctx, table.id, unchanged_since=moment - timedelta(seconds=1))
    assert refused.value.details["changed"] == "records"
    assert refused.value.details["changed_by"] == (owner.full_name or owner.email)
    assert (await tables.describe_table(ctx, table.id)).archived_at is None

    archived = await tables.archive_table(
        ctx, table.id, unchanged_since=moment + timedelta(minutes=5)
    )
    assert archived.archived_at is not None


async def test_a_view_or_a_schema_change_counts_as_a_change_too(db):
    from datetime import timedelta

    from app.repositories import virtual_table_repo

    views, _tables, ctx, owner, _org, table = await _setup(db)
    row = await virtual_table_repo.get_table(db, table.id, organization_id=ctx.organization_id)
    assert row is not None
    moment = row.created_at - timedelta(seconds=1)
    assert (
        await virtual_table_repo.change_since(db, row, row.created_at + timedelta(hours=1)) is None
    )

    row.updated_at = row.created_at + timedelta(seconds=1)
    assert await virtual_table_repo.change_since(db, row, moment) == ("table", None)

    await views.create_view(
        ctx, table.id, TableViewCreate(name="Open", kind="table", config=TableViewConfig())
    )
    assert await virtual_table_repo.change_since(db, row, moment) == ("views", owner.id)
