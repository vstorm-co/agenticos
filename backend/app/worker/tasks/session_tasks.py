"""Scheduled upkeep for sign-in sessions."""

import logging
from datetime import UTC, datetime, timedelta

from app.core.config import settings
from app.db.session import get_db_context
from app.repositories import session_repo

logger = logging.getLogger(__name__)


async def sweep_refresh_history() -> int:
    """Forget refresh tokens spent longer ago than any session may live.

    No live session can still hold a chain that old, so nothing a replay could
    present is lost. Returns how many were forgotten.
    """
    before = datetime.now(UTC) - timedelta(days=settings.SESSION_MAX_LIFETIME_DAYS)
    async with get_db_context() as db:
        forgotten = await session_repo.delete_spent_before(db, before=before)
    if forgotten:
        logger.info("Refresh history sweep: %d spent token(s) forgotten", forgotten)
    return forgotten
