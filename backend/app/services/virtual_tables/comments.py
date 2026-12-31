"""Comments on a record, for the record's page (#3900).

Anybody who can view a table can read its records' comments and write one: a
comment is a conversation about the record, not a change to it, so it needs no
edit access. Only the person who wrote a comment changes it - one an agent or a
key wrote on their behalf stays as written - and its member or somebody who may
edit the table deletes it. Threads are one level deep: a reply to a reply joins
its thread.

Naming a member with `@` tells them, as a chat mention does, when they can open
the table; a member who cannot is named in the comment and in `unreached`, and
is not told. A comment never grants access to the table.
"""

from collections.abc import Mapping, Sequence
from uuid import UUID

from pydantic import ValidationError

from app.core.exceptions import AuthorizationError, NotFoundError
from app.core.permissions import Perm
from app.db.models.record_comment import RecordComment
from app.db.models.virtual_table import VirtualTable, VirtualTableRecord
from app.repositories import member as member_repo
from app.repositories import record_comment as comment_repo
from app.repositories import virtual_table as virtual_table_repo
from app.schemas.virtual_table import (
    ColumnDef,
    CommentMention,
    RecordCommentCreate,
    RecordCommentList,
    RecordCommentRead,
    RecordCommentUpdate,
    RecordCommentWrite,
    RecordSource,
)
from app.services.access import TABLE
from app.services.authz import AuthorizationService, PrincipalService
from app.services.authz.list_reach import action_and_target
from app.services.authz.types import Principal
from app.services.notifications import NotificationService
from app.services.virtual_tables import quotas
from app.services.virtual_tables._base import Operations
from app.services.virtual_tables.record_sources import SYSTEM_SOURCE, source_for

MAX_COMMENT_PAGE = 200
EXCERPT_LENGTH = 200


def stored_source(stored: dict[str, object]) -> RecordSource:
    """Who wrote a comment, as its row recorded them."""
    try:
        return RecordSource.model_validate(stored)
    except ValidationError:
        return SYSTEM_SOURCE


def _written_by(ctx: Principal, comment: RecordComment) -> bool:
    return ctx.user_id is not None and comment.author_user_id == ctx.user_id


def _editable_by(ctx: Principal, comment: RecordComment) -> bool:
    """Only a person's own words: an agent's comment stays the agent's, even to its member."""
    return _written_by(ctx, comment) and comment.source.get("kind") == "user"


def record_title(values: Mapping[str, object], columns: Sequence[ColumnDef], fallback: str) -> str:
    """What a record is called: its first live text column's value, else `fallback`."""
    for column in columns:
        if column.archived or column.type != "text":
            continue
        value = values.get(str(column.id))
        if isinstance(value, str) and value.strip():
            return value.strip()
    return fallback


class CommentOperations(Operations):
    """Read and write the comments on a record."""

    async def _commented_record(
        self, ctx: Principal, table_id: UUID, record_id: UUID
    ) -> tuple[VirtualTable, VirtualTableRecord]:
        table = await self._load_table(ctx, table_id, Perm.TABLES_VIEW)
        record = await virtual_table_repo.get_record(
            self.db, record_id, table_id=table.id, organization_id=ctx.organization_id
        )
        if record is None:
            raise NotFoundError(message="Record not found", details={"record_id": record_id})
        return table, record

    async def _comment(
        self, ctx: Principal, table: VirtualTable, record_id: UUID, comment_id: UUID
    ) -> RecordComment:
        comment = await comment_repo.get(
            self.db,
            comment_id,
            organization_id=ctx.organization_id,
            table_id=table.id,
            record_id=record_id,
        )
        if comment is None:
            raise NotFoundError(message="Comment not found", details={"comment_id": comment_id})
        return comment

    async def _may_edit_table(self, ctx: Principal, table: VirtualTable) -> bool:
        action, target = action_and_target(TABLE.key, table, Perm.TABLES_EDIT)
        return (await AuthorizationService(self.db).authorize(ctx, action, target)).allowed

    def _comment_read(
        self, ctx: Principal, comment: RecordComment, *, edits_table: bool
    ) -> RecordCommentRead:
        return RecordCommentRead(
            id=comment.id,
            record_id=comment.record_id,
            parent_id=comment.parent_id,
            body=comment.body,
            author=stored_source(comment.source),
            mentions=[CommentMention.model_validate(item) for item in comment.mentions],
            created_at=comment.created_at,
            edited_at=comment.updated_at,
            can_edit=_editable_by(ctx, comment),
            can_delete=_written_by(ctx, comment) or edits_table,
        )

    async def list_comments(
        self, ctx: Principal, table_id: UUID, record_id: UUID, *, skip: int = 0, limit: int = 100
    ) -> RecordCommentList:
        """The record's comments, oldest first."""
        table, record = await self._commented_record(ctx, table_id, record_id)
        page = min(limit, MAX_COMMENT_PAGE)
        rows = await comment_repo.list_for_record(
            self.db,
            organization_id=ctx.organization_id,
            table_id=table.id,
            record_id=record.id,
            skip=skip,
            limit=page + 1,
        )
        edits_table = await self._may_edit_table(ctx, table)
        return RecordCommentList(
            items=[self._comment_read(ctx, row, edits_table=edits_table) for row in rows[:page]],
            has_more=len(rows) > page,
        )

    async def _named(self, ctx: Principal, people: Sequence[UUID]) -> list[CommentMention]:
        """The members a comment names, once each; anybody else's id is dropped."""
        ids = list(dict.fromkeys(people))
        names = await member_repo.get_names_for_users(
            self.db, organization_id=ctx.organization_id, user_ids=ids
        )
        return [
            CommentMention(id=user_id, name=names[user_id]) for user_id in ids if user_id in names
        ]

    async def _tell(
        self,
        ctx: Principal,
        table: VirtualTable,
        record: VirtualTableRecord,
        comment: RecordComment,
        named: Sequence[CommentMention],
        author: str,
    ) -> list[str]:
        """Tell each named member who can open the table; the names of the rest."""
        unreached: list[str] = []
        title = record_title(record.values, await self._columns(table), table.name)
        excerpt = comment.body[:EXCERPT_LENGTH]
        notifications = NotificationService(self.db)
        for person in named:
            if person.id == ctx.user_id:
                continue
            reader = await PrincipalService(self.db).for_tool_member(
                organization_id=ctx.organization_id, user_id=person.id
            )
            if (
                reader is None
                or not (
                    await AuthorizationService(self.db).authorize(
                        reader, *action_and_target(TABLE.key, table, Perm.TABLES_VIEW)
                    )
                ).allowed
            ):
                unreached.append(person.name)
                continue
            await notifications.mentioned_in_comment(
                recipient=person.id,
                organization_id=ctx.organization_id,
                table_id=table.id,
                record_id=record.id,
                comment_id=comment.id,
                record_title=title,
                author=author,
                excerpt=excerpt,
                actor_user_id=ctx.user_id,
            )
        return unreached

    async def create_comment(
        self, ctx: Principal, table_id: UUID, record_id: UUID, data: RecordCommentCreate
    ) -> RecordCommentWrite:
        """Comment on the record, or answer a thread, and tell the people it names.

        Raises:
            NotFoundError: The table, the record or `parent_id` is not one the caller
                can reach.
        """
        table, record = await self._commented_record(ctx, table_id, record_id)
        parent_id = None
        if data.parent_id is not None:
            parent = await self._comment(ctx, table, record.id, data.parent_id)
            parent_id = parent.parent_id or parent.id
        named = await self._named(ctx, data.mentions)
        source = await source_for(self.db, ctx)
        # Comments count toward the organization's table storage, under its lock, so
        # a scripted thread cannot grow the database past the ceiling (#3959 review).
        await quotas.lock_storage(self.db, ctx)
        async with self.db.begin_nested():
            comment = await comment_repo.add(
                self.db,
                organization_id=ctx.organization_id,
                table_id=table.id,
                record_id=record.id,
                parent_id=parent_id,
                author_user_id=ctx.user_id,
                source=source.stored(),
                body=data.body,
                mentions=[item.model_dump(mode="json") for item in named],
            )
            await quotas.enforce_storage(self.db, ctx, table)
        unreached = await self._tell(ctx, table, record, comment, named, source.name)
        return RecordCommentWrite(
            comment=self._comment_read(
                ctx, comment, edits_table=await self._may_edit_table(ctx, table)
            ),
            unreached=unreached,
        )

    async def update_comment(
        self,
        ctx: Principal,
        table_id: UUID,
        record_id: UUID,
        comment_id: UUID,
        data: RecordCommentUpdate,
    ) -> RecordCommentWrite:
        """Change the caller's own comment; a member it names for the first time is told.

        Raises:
            AuthorizationError: Somebody else wrote it, or an agent or a key did.
        """
        table, record = await self._commented_record(ctx, table_id, record_id)
        comment = await self._comment(ctx, table, record.id, comment_id)
        if not _editable_by(ctx, comment):
            raise AuthorizationError(message="Only the person who wrote a comment can change it")
        named = await self._named(ctx, data.mentions)
        before = {item["id"] for item in comment.mentions}
        await quotas.lock_storage(self.db, ctx)
        async with self.db.begin_nested():
            comment = await comment_repo.edit(
                self.db,
                comment,
                body=data.body,
                mentions=[item.model_dump(mode="json") for item in named],
            )
            await quotas.enforce_storage(self.db, ctx, table)
        unreached = await self._tell(
            ctx,
            table,
            record,
            comment,
            [person for person in named if str(person.id) not in before],
            stored_source(comment.source).name,
        )
        return RecordCommentWrite(
            comment=self._comment_read(
                ctx, comment, edits_table=await self._may_edit_table(ctx, table)
            ),
            unreached=unreached,
        )

    async def delete_comment(
        self, ctx: Principal, table_id: UUID, record_id: UUID, comment_id: UUID
    ) -> None:
        """Delete a comment and, for a thread's first one, its replies.

        Raises:
            AuthorizationError: The caller neither wrote it nor may edit the table.
        """
        table, record = await self._commented_record(ctx, table_id, record_id)
        comment = await self._comment(ctx, table, record.id, comment_id)
        if not _written_by(ctx, comment) and not await self._may_edit_table(ctx, table):
            raise AuthorizationError(
                message="Only its author or someone who may edit the table can delete a comment"
            )
        await comment_repo.delete(self.db, comment)
