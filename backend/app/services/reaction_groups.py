"""A message's reactions as a reader sees them: grouped by emoji, theirs marked."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories import message_reaction as reaction_repo
from app.repositories.message_reaction import ReactionRow
from app.schemas.message_reaction import PEOPLE_SHOWN, ReactionGroup


def groups_of(
    rows: Sequence[ReactionRow], reader_id: UUID | None, *, names_others: bool = True
) -> list[ReactionGroup]:
    """One message's reactions grouped by emoji, in the order each first appeared.

    Without `names_others` a group names the reader alone; its count stays whole.
    """
    groups: dict[str, list[ReactionRow]] = {}
    for row in rows:
        groups.setdefault(row.emoji, []).append(row)
    return [
        ReactionGroup(
            emoji=emoji,
            count=len(members),
            mine=any(member.user_id == reader_id for member in members),
            people=[
                member.name for member in members if names_others or member.user_id == reader_id
            ][:PEOPLE_SHOWN],
        )
        for emoji, members in groups.items()
    ]


async def reactions_by_message(
    db: AsyncSession,
    message_ids: Sequence[UUID],
    reader_id: UUID | None,
    *,
    names_others: bool = True,
) -> dict[UUID, list[ReactionGroup]]:
    """Each message's reaction groups, for a transcript page; absent when it has none."""
    by_message: dict[UUID, list[ReactionRow]] = {}
    for row in await reaction_repo.rows_for(db, message_ids):
        by_message.setdefault(row.message_id, []).append(row)
    return {
        message_id: groups_of(rows, reader_id, names_others=names_others)
        for message_id, rows in by_message.items()
    }
