"""What the Tables home shows beside each table: what it belongs to, its views, its last change.

Read for a page at a time (`app.repositories.table_home`), and only as far as the
caller may see: a project a table is linked to is named only when the caller may
open that project, so a table shared with someone does not tell them the name of
a project that is not.
"""

from collections.abc import Sequence
from typing import Literal, NamedTuple
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.authz.types import Principal
from app.db.models.virtual_table import VirtualTable
from app.repositories import table_home as table_home_repo
from app.schemas.virtual_table import RecordSource, TableBelonging, TableLastChange
from app.services.authz import Action, AuthorizationService

_BOARD_KINDS: dict[str, Literal["organization", "group", "agent", "project", "room"]] = {
    "organization": "organization",
    "group": "group",
    "room": "room",
    "agent": "agent",
    "project": "project",
}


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
    db: AsyncSession, ctx: Principal, projects: dict[UUID, list[table_home_repo.ProjectLink]]
) -> set[UUID]:
    """Apply the same scopes, key ceiling and grants as a project read, in one batch."""
    return await AuthorizationService(db).accessible_ids(
        ctx,
        Action.PROJECTS_VIEW,
        (link for rows in projects.values() for link in rows),
    )


async def home_facts(
    db: AsyncSession, ctx: Principal, tables: Sequence[VirtualTable]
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
