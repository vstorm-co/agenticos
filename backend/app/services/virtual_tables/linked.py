"""What points at a record, for its page: records that link to it and projects holding it (#3900).

Only what the caller may read is listed. A linking record is named only when the
caller can view its table, and a project only when they can open it, so a record
page never reveals a table or a project its reader could not find for themselves.
"""

from uuid import UUID

from app.core.exceptions import NotFoundError
from app.core.permissions import Perm
from app.repositories import table_home as table_home_repo
from app.repositories import virtual_table as virtual_table_repo
from app.schemas.virtual_table import (
    ColumnDef,
    LinkedFromRecord,
    LinkedProject,
    RecordLinkedFrom,
)
from app.services.access import TABLE
from app.services.authz import AuthorizationService
from app.services.authz.list_reach import action_and_target
from app.services.authz.types import Principal
from app.services.virtual_tables._base import Operations
from app.services.virtual_tables.comments import record_title
from app.services.virtual_tables.home import visible_project_ids

MAX_LINKED_FROM = 50


class LinkedFromOperations(Operations):
    """List what links to a record."""

    async def linked_from(
        self, ctx: Principal, table_id: UUID, record_id: UUID
    ) -> RecordLinkedFrom:
        """Up to 50 records of readable tables that link here, and the visible projects holding the table."""
        table = await self._load_table(ctx, table_id, Perm.TABLES_VIEW)
        record = await virtual_table_repo.get_record(
            self.db, record_id, table_id=table.id, organization_id=ctx.organization_id
        )
        if record is None:
            raise NotFoundError(message="Record not found", details={"record_id": record_id})
        found: list[LinkedFromRecord] = []
        more = False
        for source, stored in await virtual_table_repo.tables_linking_to(
            self.db, organization_id=ctx.organization_id, table_id=table.id
        ):
            if len(found) >= MAX_LINKED_FROM:
                more = True
                break
            columns = [ColumnDef.model_validate(column) for column in stored]
            links = {
                column.id: column
                for column in columns
                if column.type == "link"
                and column.link_table_id == table.id
                and not column.archived
            }
            if (
                not links
                or not (
                    await AuthorizationService(self.db).authorize(
                        ctx, *action_and_target(TABLE.key, source, Perm.TABLES_VIEW)
                    )
                ).allowed
            ):
                continue
            room = MAX_LINKED_FROM - len(found)
            rows = await virtual_table_repo.records_linking(
                self.db,
                organization_id=ctx.organization_id,
                table_id=source.id,
                column_ids=list(links),
                record_id=record.id,
                limit=room + 1,
            )
            more = more or len(rows) > room
            for row in rows[:room]:
                column = next(
                    link
                    for link in links.values()
                    if str(record.id) in (row.values.get(str(link.id)) or [])
                )
                found.append(
                    LinkedFromRecord(
                        table_id=source.id,
                        table_name=source.name,
                        column_id=column.id,
                        column_label=column.label,
                        record_id=row.id,
                        title=record_title(row.values, columns, source.name),
                    )
                )
        _boards, projects = await table_home_repo.belongings(
            self.db, organization_id=ctx.organization_id, table_ids=[table.id]
        )
        links_to_projects = projects.get(table.id, [])
        visible = await visible_project_ids(self.db, ctx, projects)
        return RecordLinkedFrom(
            records=found,
            projects=[
                LinkedProject(id=project.id, name=project.name)
                for project in links_to_projects
                if project.id in visible
            ],
            has_more=more,
        )
