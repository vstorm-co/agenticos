"""Who is in a meeting, read from each person's own calendar (#3902).

The sweep behind `calendar_presence`. One transaction to list the people to read
and then one per person, so a refusal or a token refreshed for one person is
committed or rolled back on its own.

People are read a few at a time, each within a deadline, in a new order every
tick: a provider that stops answering costs each of its people the deadline and
holds back nobody else, and the people it does not reach in one tick are not the
same in the next. A reading lives three ticks (`meeting_presence.KEPT_FOR`).
"""

import asyncio
import logging
import secrets
from collections import Counter
from datetime import UTC, datetime

from app.db.session import get_worker_db_context
from app.services import change_feed, meeting_presence
from app.services.calendar_presence import CalendarHolder, CalendarPresenceService, Reading

logger = logging.getLogger(__name__)

READ_CONCURRENCY = 8
"""People read at once, each on a database connection of their own."""

PERSON_DEADLINE_SECONDS = 45.0
"""How long one person's calendars may take: two accounts at the client's 20 s each."""


async def read_calendar_presence() -> dict[str, int]:
    """Read every calendar that may show its person in a meeting.

    Returns how many people were found in a meeting, free, or with no calendar
    that answered in time, so the job's result says what the tick found.
    """
    await meeting_presence.connect_in_worker()
    await change_feed.connect_in_worker()
    now = datetime.now(UTC)
    async with get_worker_db_context() as db:
        holders = await CalendarPresenceService(db).holders()
    secrets.SystemRandom().shuffle(holders)
    room = asyncio.Semaphore(READ_CONCURRENCY)
    async with asyncio.TaskGroup() as group:
        readings = [group.create_task(_read(holder, now=now, room=room)) for holder in holders]
    return dict(Counter(reading.result() for reading in readings))


async def _read(holder: CalendarHolder, *, now: datetime, room: asyncio.Semaphore) -> Reading:
    async with room:
        try:
            async with asyncio.timeout(PERSON_DEADLINE_SECONDS), get_worker_db_context() as db:
                return await CalendarPresenceService(db).read(holder, now=now)
        except TimeoutError:
            logger.warning("calendar_presence_too_slow")
            return "unreadable"
