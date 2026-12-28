"""When a member last acted in an organization themselves, for housekeeping to judge.

A console request, a key the member issued, or a message from their linked chat
account counts. An administrator impersonating them does not, nor does anything the
platform runs on their behalf (a routine fire, a run credential).
"""

import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import current_impersonator
from app.core.background import spawn_after_commit
from app.db.session import get_db_context
from app.repositories import member_repo

logger = logging.getLogger(__name__)

STAMP_EVERY = timedelta(hours=1)
"""How stale the recorded time may grow before a request records it again."""


def note_member_activity(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    last_active_at: datetime | None,
) -> None:
    """Record the member's activity once `db` commits, when the last record is stale.

    `last_active_at` is what the caller's membership row already says, so a request
    inside the window costs nothing; `None` when it was never stamped or not read. The write runs in its own short transaction
    after the commit: a request never holds the membership row while it streams, and
    a stamp that fails is logged rather than failing or slowing the request.
    """
    if current_impersonator() is not None:
        return
    now = datetime.now(UTC)
    if last_active_at is not None and last_active_at >= now - STAMP_EVERY:
        return
    spawn_after_commit(
        db,
        _stamp(organization_id=organization_id, user_id=user_id, at=now),
        name="member-activity-stamp",
    )


async def _stamp(*, organization_id: UUID, user_id: UUID, at: datetime) -> None:
    try:
        async with get_db_context() as db:
            await member_repo.stamp_active(
                db,
                organization_id=organization_id,
                user_id=user_id,
                at=at,
                stale_before=at - STAMP_EVERY,
            )
    except Exception:
        # Best effort by design: the next request an hour on records it again.
        logger.warning(
            "member_activity_stamp_failed",
            extra={"organization_id": str(organization_id), "user_id": str(user_id)},
            exc_info=True,
        )
