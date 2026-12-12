"""Who is in a meeting, read from each person's own calendar (#3902).

The sweep behind `calendar_presence`. One transaction to list the people to read
and then one per person, so a provider that answers slowly holds no other
person's reading back, and a refusal or a token refreshed for one person is
committed or rolled back on its own.
"""

from collections import Counter
from datetime import UTC, datetime

from app.db.session import get_worker_db_context
from app.services import change_feed, meeting_presence
from app.services.calendar_presence import CalendarPresenceService


async def read_calendar_presence() -> dict[str, int]:
    """Read every calendar that may show its person in a meeting.

    Returns how many people were found in a meeting, free, or with no calendar
    that answered, so the job's result says what the tick found.
    """
    await meeting_presence.connect_in_worker()
    await change_feed.connect_in_worker()
    now = datetime.now(UTC)
    async with get_worker_db_context() as db:
        holders = await CalendarPresenceService(db).holders()
    counts: Counter[str] = Counter()
    for holder in holders:
        async with get_worker_db_context() as db:
            counts[await CalendarPresenceService(db).read(holder, now=now)] += 1
    return dict(counts)
