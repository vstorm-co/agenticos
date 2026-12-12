"""Meeting bots (#2093): the job that attends a call, the sweeps behind it, and its transcriptions."""

import logging

from app.worker.jobs import RunMeetingBot, TranscribeMeeting, TranscribeMeetingAudio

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


async def transcribe_meeting_audio(payload: TranscribeMeetingAudio) -> None:
    from app.services.meetings import transcribe_live

    await transcribe_live(payload)


async def transcribe_meeting(payload: TranscribeMeeting) -> None:
    from app.services.meetings import final_pass

    await final_pass(payload)


async def purge_meeting_audio() -> int:
    """Delete recorded meeting audio past its retention. Returns for how many meetings."""
    from app.services.meetings import purge_expired_audio

    return await purge_expired_audio()
