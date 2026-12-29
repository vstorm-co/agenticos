"""Who has a table open, told only to people who may read it (#3902)."""

from uuid import UUID

from app.core.exceptions import AuthorizationError, NotFoundError
from app.services.authz.types import Principal
from app.core.permissions import Perm
from app.repositories import member_repo, user_repo, virtual_table_repo
from app.schemas.conversation import ChatPerson
from app.schemas.presence import TableViewer, TableViewerList
from app.services import table_viewers
from app.services.virtual_tables._base import Operations


class ViewerOperations(Operations):
    async def view_table(
        self,
        ctx: Principal,
        table_id: UUID,
        socket: str,
        *,
        record_id: UUID | None,
        column_id: UUID | None,
    ) -> bool:
        """Count the caller's console tab as looking at this table, record and cell.

        Checked first, so nobody is kept for a table they may not read, a record of
        another table or a column the table does not have - each answered as a 404,
        like reading it would be. A key is a script, not somebody looking. True when
        the others should be told: an arrival or a move (`table_viewers.view`).
        """
        if ctx.user_id is None or ctx.api_key_id is not None:
            raise AuthorizationError(message="Only a person in the console views a table.")
        table = await self._load_table(ctx, table_id, Perm.TABLES_VIEW)
        if record_id is not None and (
            await virtual_table_repo.get_record(
                self.db, record_id, table_id=table.id, organization_id=ctx.organization_id
            )
            is None
        ):
            raise NotFoundError(message="Record not found", details={"record_id": record_id})
        if column_id is not None and column_id not in {
            item.id for item in await self._columns(table)
        }:
            raise NotFoundError(message="Column not found", details={"column_id": column_id})
        return await table_viewers.view(
            table.id, ctx.user_id, socket, record_id=record_id, column_id=column_id
        )

    async def table_viewers(self, ctx: Principal, table_id: UUID) -> TableViewerList:
        """Who has the table open, and where in it, for a caller who may read it.

        Somebody no longer in the organization is left out, though their tab may
        not have said goodbye yet.
        """
        table = await self._load_table(ctx, table_id, Perm.TABLES_VIEW)
        seen = await table_viewers.viewers(table.id)
        people = [viewing.user_id for viewing in seen]
        members = await member_repo.list_member_ids_for(
            self.db, organization_id=ctx.organization_id, user_ids=people
        )
        users = await user_repo.get_many(
            self.db, [person for person in people if person in members]
        )
        return TableViewerList(
            items=[
                TableViewer(
                    **ChatPerson.of(users[viewing.user_id]).model_dump(),
                    record_id=viewing.record_id,
                    column_id=viewing.column_id,
                )
                for viewing in seen
                if viewing.user_id in users
            ]
        )
