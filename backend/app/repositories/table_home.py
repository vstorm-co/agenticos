"""What the Tables home reads about a page of tables, each fact in one query (#3900).

Which scope a table falls in, the kinds of its views, what it belongs to and its
last change. Every function takes the page's table ids and answers for all of
them at once: the home lists fifty cards, and a query per card is what it must
not cost.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, NamedTuple
from uuid import UUID

from sqlalchemy import (
    ColumnElement,
    String,
    and_,
    column,
    exists,
    false,
    func,
    or_,
    select,
    true,
    values,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.agent import Agent
from app.db.models.conversation import Conversation
from app.db.models.group import Group
from app.db.models.project import Project
from app.db.models.project_resource import ProjectResource
from app.db.models.resource_grant import Visibility
from app.db.models.table_view import TableView
from app.db.models.task_board import TaskBoard
from app.db.models.user import User
from app.db.models.virtual_table import VirtualTable, VirtualTableRecord
from app.schemas.virtual_table import TableScope


def _board(*kinds: str, scope_id: UUID | None = None) -> ColumnElement[bool]:
    where = [TaskBoard.table_id == VirtualTable.id, TaskBoard.scope_kind.in_(kinds)]
    if scope_id is not None:
        where.append(TaskBoard.scope_id == scope_id)
    return exists().where(*where)


def _written_by_an_agent() -> ColumnElement[bool]:
    return exists().where(
        VirtualTableRecord.organization_id == VirtualTable.organization_id,
        VirtualTableRecord.table_id == VirtualTable.id,
        or_(
            VirtualTableRecord.created_source["kind"].astext == "agent",
            VirtualTableRecord.updated_source["kind"].astext == "agent",
        ),
    )


def scope_clause(
    scope: TableScope, *, user_id: UUID, shared_ids: Sequence[UUID]
) -> ColumnElement[bool]:
    """The predicate that puts a visible table in `scope` for this member.

    - *Mine*: they own it, or it is their own task board.
    - *Organization*: everyone in it may open it, or it is a group's, a
      room's or the organization's task board.
    - *Agents*: an agent's task board, or a table with a record an agent made or
      changed last. It reads the records as they are now, not their history: a
      record a person changed after the agent, or a deleted one, no longer counts.
    - *Projects*: a project's task board, or a table linked to a project.
    - *Shared with me*: somebody else's table shared with them by a grant.
    """
    if scope is TableScope.MINE:
        return or_(VirtualTable.owner_user_id == user_id, _board("private", scope_id=user_id))
    if scope is TableScope.ORGANIZATION:
        return or_(
            VirtualTable.visibility == Visibility.ORG.value, _board("group", "organization", "room")
        )
    if scope is TableScope.AGENTS:
        return or_(_board("agent"), _written_by_an_agent())
    if scope is TableScope.PROJECTS:
        return or_(
            _board("project"),
            exists().where(ProjectResource.table_id == VirtualTable.id),
        )
    if not shared_ids:
        return false()
    return and_(
        VirtualTable.id.in_(shared_ids),
        or_(VirtualTable.owner_user_id.is_(None), VirtualTable.owner_user_id != user_id),
    )


async def scope_counts(
    db: AsyncSession,
    *,
    where: Sequence[ColumnElement[bool]],
    user_id: UUID,
    shared_ids: Sequence[UUID],
) -> dict[TableScope, int]:
    """How many of the tables `where` admits fall in each scope, in one query."""
    columns = [
        func.count(VirtualTable.id).filter(
            scope_clause(scope, user_id=user_id, shared_ids=shared_ids)
        )
        for scope in TableScope
    ]
    row = (await db.execute(select(*columns).where(*where))).one()
    return {scope: int(count) for scope, count in zip(TableScope, row, strict=True)}


async def view_kinds(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID, table_ids: Sequence[UUID]
) -> dict[UUID, list[str]]:
    """The kinds of the views this member can open on each table: the shared ones and their own."""
    if not table_ids:
        return {}
    rows = await db.execute(
        select(TableView.table_id, TableView.kind)
        .where(
            TableView.organization_id == organization_id,
            TableView.table_id.in_(table_ids),
            or_(TableView.visibility == "shared", TableView.owner_user_id == user_id),
        )
        .distinct()
        .order_by(TableView.table_id, TableView.kind)
    )
    kinds: dict[UUID, list[str]] = {}
    for table_id, kind in rows.all():
        kinds.setdefault(table_id, []).append(kind)
    return kinds


class LastChange(NamedTuple):
    at: datetime
    source: dict[str, Any] | None


async def last_changes(
    db: AsyncSession, *, organization_id: UUID, table_ids: Sequence[UUID]
) -> dict[UUID, LastChange]:
    """Each table's most recently written record: when, and the source that wrote it."""
    if not table_ids:
        return {}
    changed = func.coalesce(VirtualTableRecord.updated_at, VirtualTableRecord.created_at)
    rows = await db.execute(
        select(
            VirtualTableRecord.table_id,
            changed,
            func.coalesce(VirtualTableRecord.updated_source, VirtualTableRecord.created_source),
        )
        .where(
            VirtualTableRecord.organization_id == organization_id,
            VirtualTableRecord.table_id.in_(table_ids),
        )
        .distinct(VirtualTableRecord.table_id)
        .order_by(VirtualTableRecord.table_id, changed.desc(), VirtualTableRecord.id.desc())
    )
    return {table_id: LastChange(at, source) for table_id, at, source in rows.all()}


class Belonging(NamedTuple):
    """The scope of a table that backs a task board."""

    kind: str
    id: UUID | None
    name: str | None


@dataclass(slots=True)
class ProjectLink:
    """The project fields needed to check access before displaying the link."""

    id: UUID
    organization_id: UUID
    name: str
    visibility: str
    owner_user_id: UUID | None


async def belongings(
    db: AsyncSession, *, organization_id: UUID, table_ids: Sequence[UUID]
) -> tuple[dict[UUID, Belonging], dict[UUID, list[ProjectLink]]]:
    """Each table's task-board scope, and the projects each is linked to, in two queries.

    A board names its agent, project, group or room; a private board names nobody, it
    is its person's. Owners are read by the caller from the table itself.
    """
    if not table_ids:
        return {}, {}
    boards = await db.execute(
        select(
            TaskBoard.table_id,
            TaskBoard.scope_kind,
            TaskBoard.scope_id,
            func.coalesce(Agent.name, Project.name, Group.name, Conversation.title),
        )
        .outerjoin(Agent, and_(TaskBoard.scope_kind == "agent", Agent.id == TaskBoard.scope_id))
        .outerjoin(
            Project, and_(TaskBoard.scope_kind == "project", Project.id == TaskBoard.scope_id)
        )
        .outerjoin(Group, and_(TaskBoard.scope_kind == "group", Group.id == TaskBoard.scope_id))
        .outerjoin(
            Conversation,
            and_(TaskBoard.scope_kind == "room", Conversation.id == TaskBoard.scope_id),
        )
        .where(TaskBoard.organization_id == organization_id, TaskBoard.table_id.in_(table_ids))
    )
    by_board = {
        table_id: Belonging(kind, scope_id, name) for table_id, kind, scope_id, name in boards.all()
    }
    links = await db.execute(
        select(
            VirtualTable.id,
            Project.id,
            Project.name,
            Project.visibility,
            Project.owner_user_id,
        )
        .join(ProjectResource, ProjectResource.table_id == VirtualTable.id)
        .join(Project, Project.id == ProjectResource.project_id)
        .where(Project.organization_id == organization_id, VirtualTable.id.in_(table_ids))
        .order_by(VirtualTable.id, Project.name)
    )
    by_project: dict[UUID, list[ProjectLink]] = {}
    for table_id, project_id, name, visibility, owner in links.all():
        by_project.setdefault(table_id, []).append(
            ProjectLink(project_id, organization_id, name, visibility, owner)
        )
    return by_board, by_project


async def owner_names(db: AsyncSession, *, user_ids: Sequence[UUID]) -> dict[UUID, str]:
    """Owners' names, their full name where they gave one, for a page in one query."""
    if not user_ids:
        return {}
    rows = await db.execute(
        select(User.id, func.coalesce(User.full_name, User.email)).where(User.id.in_(user_ids))
    )
    return dict(rows.all())


PREVIEW_COLUMNS = 3
PREVIEW_ROWS = 3
PREVIEW_TEXT = 60


async def preview_rows(
    db: AsyncSession, *, organization_id: UUID, columns: Mapping[UUID, Sequence[UUID]]
) -> dict[UUID, list[list[str | None]]]:
    """The newest records of each table, as text cells of the columns asked for, in one query.

    `columns` names up to `PREVIEW_COLUMNS` columns per table. Each table's rows
    are a range scan of its created order, and only the start of each cell leaves
    the database: a record can hold a whole document. Postgres still reads that
    document to cut it, so the caller sets a `statement_timeout` first.
    """
    if not columns:
        return {}
    names = [f"column_{index}" for index in range(PREVIEW_COLUMNS)]
    asked = (
        values(
            column("table_id", PG_UUID(as_uuid=True)),
            *(column(name, String) for name in names),
            name="asked",
        )
        .data(
            [
                (table_id, *(str(key) for key in keys), *[""] * (PREVIEW_COLUMNS - len(keys)))
                for table_id, keys in columns.items()
            ]
        )
        .alias("asked")
    )
    newest = (
        select(
            VirtualTableRecord.id,
            VirtualTableRecord.created_at,
            *(
                func.left(
                    VirtualTableRecord.values.op("->>", return_type=String)(asked.c[name]),
                    PREVIEW_TEXT,
                ).label(name)
                for name in names
            ),
        )
        .where(
            VirtualTableRecord.organization_id == organization_id,
            VirtualTableRecord.table_id == asked.c.table_id,
        )
        .order_by(VirtualTableRecord.created_at.desc(), VirtualTableRecord.id.desc())
        .limit(PREVIEW_ROWS)
        .lateral("newest")
    )
    found = await db.execute(
        select(asked.c.table_id, *(newest.c[name] for name in names))
        .select_from(asked.join(newest, true()))
        .order_by(asked.c.table_id, newest.c.created_at.desc(), newest.c.id.desc())
    )
    rows: dict[UUID, list[list[str | None]]] = {}
    for table_id, *cells in found.all():
        rows.setdefault(table_id, []).append(cells[: len(columns[table_id])])
    return rows
