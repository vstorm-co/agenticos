"""What the Tables home shows beside each table: what it belongs to, its views, its last change.

Read for a page at a time (`app.repositories.table_home`), and only as far as the
caller may see: a project a table is linked to is named only when the caller may
open that project, so a table shared with someone does not tell them the name of
a project that is not.
"""

from collections.abc import Callable, Sequence
from typing import Literal, NamedTuple
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import AuthContext, Perm
from app.db.models.resource_grant import Visibility
from app.db.models.virtual_table import VirtualTable
from app.repositories import table_home as table_home_repo
from app.schemas.virtual_table import RecordSource, TableBelonging, TableLastChange
from app.services.access import PROJECT, visible_resource_ids
from app.services.authz import PrincipalService

_BOARD_KINDS: dict[str, Literal["organization", "group", "agent", "project"]] = {
    "organization": "organization",
    "group": "group",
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


async def project_filter(
    db: AsyncSession, ctx: AuthContext, *, needed: bool
) -> Callable[[table_home_repo.Belonging], bool]:
    """Whether the caller may see a project a table is linked to, by its name.

    `needed` is whether any link is to be judged; without one no grant is read. A
    caller without `projects:view`, held and allowed to the key, sees none, their
    own private projects included (Codex on #3959).
    """
    if not (
        PrincipalService.holds(ctx, Perm.PROJECTS_VIEW)
        and PrincipalService.key_allows(ctx, Perm.PROJECTS_VIEW)
    ):
        return lambda _project: False
    me = ctx.subject_id
    granted = (
        await visible_resource_ids(db, ctx, resource_type=PROJECT, perm=Perm.PROJECTS_VIEW)
        if needed
        else []
    )

    def may_see(project: table_home_repo.Belonging) -> bool:
        return (
            granted is None
            or project.project_owner_id == me
            or project.project_visibility == Visibility.ORG.value
            or project.id in granted
        )

    return may_see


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
    may_see = await project_filter(db, ctx, needed=any(projects.values()))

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
        project = next((link for link in projects.get(table.id, []) if may_see(link)), None)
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
