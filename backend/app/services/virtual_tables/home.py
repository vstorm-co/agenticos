"""What the Tables home shows beside each table: what it belongs to, its views, its last change.

Read for a page at a time (`app.repositories.table_home`), and only as far as the
caller may see: a project a table is linked to is named only when the caller may
open that project, so a table shared with someone does not tell them the name of
a project that is not.
"""

import logging
from collections.abc import Mapping, Sequence
from typing import Any, Literal, NamedTuple
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import AuthContext, Perm
from app.db.models.virtual_table import VirtualTable
from app.repositories import table_home as table_home_repo
from app.repositories import virtual_table_repo
from app.schemas.virtual_table import (
    ColumnDef,
    ColumnTypeName,
    RecordSource,
    TableBelonging,
    TableLastChange,
    TablePreview,
    TablePreviewCell,
    TablePreviewColumn,
)
from app.services.access import PROJECT, accessible_ids

logger = logging.getLogger(__name__)

PREVIEW_TIMEOUT_MS = 1_000
"""How long a page's previews may take. Cells as large as a record allows would
otherwise make a list of tables cost the shared database seconds a request."""
_QUERY_CANCELED = "57014"
"""Postgres's `query_canceled`: a statement stopped by its `statement_timeout`."""

_BOARD_KINDS: dict[str, Literal["organization", "group", "agent", "project", "room"]] = {
    "organization": "organization",
    "group": "group",
    "room": "room",
    "agent": "agent",
    "project": "project",
}


_PREVIEWED: frozenset[ColumnTypeName] = frozenset(
    {
        "text",
        "long_text",
        "email",
        "url",
        "phone",
        "number",
        "integer",
        "rating",
        "boolean",
        "date",
        "datetime",
        "single_select",
    }
)
"""The types whose stored value is what a person reads. The others hold ids, documents or
nothing at all: a card would spend a query per table to say what they mean."""


class HomeFacts(NamedTuple):
    belongs_to: TableBelonging
    view_kinds: list[str]
    last_change: TableLastChange | None


def _source(stored: dict[str, object] | None) -> RecordSource | None:
    if stored is None:
        return None
    try:
        return RecordSource.model_validate(stored)
    except ValidationError:
        # A source written before its shape settled names nobody rather than
        # failing the whole list.
        return None


async def visible_project_ids(
    db: AsyncSession, ctx: AuthContext, projects: dict[UUID, list[table_home_repo.ProjectLink]]
) -> set[UUID]:
    """Apply the same scopes, key ceiling and grants as a project read, in one batch."""
    return await accessible_ids(
        db,
        ctx,
        (link for rows in projects.values() for link in rows),
        Perm.PROJECTS_VIEW,
        resource_type=PROJECT,
    )


async def home_facts(
    db: AsyncSession, ctx: AuthContext, tables: Sequence[VirtualTable]
) -> dict[UUID, HomeFacts]:
    """Each table's belonging, view kinds and last change, in a fixed number of queries."""
    ids = [table.id for table in tables]
    me = ctx.subject_id
    boards, projects = await table_home_repo.belongings(
        db, organization_id=ctx.organization_id, table_ids=ids
    )
    kinds = await table_home_repo.view_kinds(
        db, organization_id=ctx.organization_id, user_id=me, table_ids=ids
    )
    changes = await table_home_repo.last_changes(
        db, organization_id=ctx.organization_id, table_ids=ids
    )
    visible = await visible_project_ids(db, ctx, projects)

    owners = await table_home_repo.owner_names(
        db,
        user_ids=sorted(
            {
                table.owner_user_id
                for table in tables
                if table.owner_user_id is not None and table.owner_user_id != me
            }
            | {
                board.id
                for board in boards.values()
                if board.kind == "private" and board.id not in (None, me)
            }
        ),
    )

    def belonging(table: VirtualTable) -> TableBelonging:
        board = boards.get(table.id)
        if board is not None:
            if board.kind == "private":
                if board.id == me:
                    return TableBelonging(kind="me")
                return TableBelonging(kind="person", id=board.id, name=owners.get(board.id))
            return TableBelonging(kind=_BOARD_KINDS[board.kind], id=board.id, name=board.name)
        project = next((link for link in projects.get(table.id, []) if link.id in visible), None)
        if project is not None:
            return TableBelonging(kind="project", id=project.id, name=project.name)
        if table.owner_user_id == me:
            return TableBelonging(kind="me")
        if table.owner_user_id is not None:
            return TableBelonging(
                kind="person", id=table.owner_user_id, name=owners.get(table.owner_user_id)
            )
        return TableBelonging(kind="organization")

    facts: dict[UUID, HomeFacts] = {}
    for table in tables:
        change = changes.get(table.id)
        facts[table.id] = HomeFacts(
            belongs_to=belonging(table),
            view_kinds=kinds.get(table.id, []),
            last_change=None
            if change is None
            else TableLastChange(at=change.at, source=_source(change.source)),
        )
    return facts


def _preview_cell(column: ColumnDef, stored: str | None) -> TablePreviewCell:
    if stored is None or column.type != "single_select":
        return TablePreviewCell(text=stored)
    for place, option in enumerate(column.options):
        if str(option.id) == stored:
            return TablePreviewCell(text=option.label, color=option.color, choice=place)
    return TablePreviewCell()


async def previews(
    db: AsyncSession, ctx: AuthContext, columns: Mapping[UUID, Sequence[dict[str, Any]]]
) -> dict[UUID, TablePreview]:
    """The first columns and newest records of tables the caller may already read, in one query.

    `columns` is each table's current schema as stored. A table with no column that
    reads as plain text is left out, and every table is when the records take longer
    than `PREVIEW_TIMEOUT_MS`: the list itself does not wait for its decoration.
    """
    shown = {
        table_id: picked
        for table_id, stored in columns.items()
        if (
            picked := [
                ColumnDef.model_validate(column)
                for column in stored
                if not column.get("archived") and column.get("type") in _PREVIEWED
            ][: table_home_repo.PREVIEW_COLUMNS]
        )
    }
    if not shown:
        return {}
    try:
        async with db.begin_nested():
            prior = await virtual_table_repo.statement_timeout(db)
            await virtual_table_repo.set_statement_timeout(db, ms=PREVIEW_TIMEOUT_MS)
            rows = await table_home_repo.preview_rows(
                db,
                organization_id=ctx.organization_id,
                columns={
                    table_id: [column.id for column in picked] for table_id, picked in shown.items()
                },
            )
            await virtual_table_repo.restore_statement_timeout(db, setting=prior)
    except DBAPIError as failed:
        if getattr(failed.orig, "sqlstate", None) != _QUERY_CANCELED:
            raise
        logger.warning("table_previews_timed_out", extra={"tables": len(shown)})
        return {}
    return {
        table_id: TablePreview(
            columns=[TablePreviewColumn(label=column.label, type=column.type) for column in picked],
            rows=[
                [_preview_cell(column, cell) for column, cell in zip(picked, row, strict=True)]
                for row in rows.get(table_id, [])
            ],
        )
        for table_id, picked in shown.items()
    }
