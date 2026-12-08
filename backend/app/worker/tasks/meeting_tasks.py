"""Meeting bots (#2093): the job that attends a call, and the sweep behind it."""

import logging

from app.worker.jobs import RunMeetingBot

logger = logging.getLogger(__name__)


async def run_meeting_bot(payload: RunMeetingBot) -> None:
    from app.services.meetings import run_meeting

    await run_meeting(payload)


async def reap_meetings() -> int:
    """Close meetings whose bot stopped beating. Returns how many."""
    from app.services.meetings import reap

    reaped = await reap()
    if reaped:
        logger.warning("Meeting sweep: %d meeting(s) closed", reaped)
    return reaped
