"""Meeting bots (#2093): the job that attends a call, the sweeps behind it, its
transcriptions, its summary, the questions asked of it in the call's chat and the
bots members' calendars send."""

import logging

from app.worker.jobs import (
    AnswerMeetingQuestion,
    RemoveMeetingFiles,
    RunMeetingBot,
    SummarizeMeeting,
    TranscribeMeeting,
    TranscribeMeetingAudio,
)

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


async def settle_lost_live_minute(payload: TranscribeMeetingAudio, reason: str) -> None:
    """A live minute whose job ended for good without settling it: the summary may wait on it."""
    from app.services.meetings import settle_lost_live_minute

    await settle_lost_live_minute(payload, reason)


async def transcribe_meeting(payload: TranscribeMeeting) -> None:
    from app.services.meetings import final_pass

    await final_pass(payload)


async def settle_lost_final_pass(payload: TranscribeMeeting, reason: str) -> None:
    """A final pass whose job ended for good without the pass ending it."""
    from app.services.meetings import settle_lost_final_pass

    await settle_lost_final_pass(payload, reason)


async def summarize_meeting(payload: SummarizeMeeting) -> None:
    from app.services.meetings import summarize

    await summarize(payload)


async def settle_lost_summary(payload: SummarizeMeeting, reason: str) -> None:
    """A summary whose job ended for good without the assistant ending it."""
    from app.services.meetings import settle_lost_summary

    await settle_lost_summary(payload, reason)


async def remove_meeting_files(payload: RemoveMeetingFiles) -> None:
    from app.services.meetings import remove_files

    await remove_files(payload)


async def settle_lost_file_removal(payload: RemoveMeetingFiles, reason: str) -> None:
    """A removal whose job ended for good: the member sees it failed and can try again."""
    from app.services.meetings import settle_lost_removal

    await settle_lost_removal(payload, reason)


async def purge_meeting_audio() -> int:
    """Delete recorded meeting audio past its retention, and forget file removals finished a
    day ago. Returns for how many meetings audio was deleted."""
    from app.services.meetings import forget_finished_removals, purge_expired_audio

    await forget_finished_removals()
    return await purge_expired_audio()


async def sync_meeting_calendars() -> int:
    """Keep calendar bots in step with members' calendars. Returns how many calendars were read."""
    from app.services.meetings import sync_calendars

    return await sync_calendars()


async def send_calendar_bots() -> int:
    """Send the calendar bots whose calls start now. Returns how many."""
    from app.services.meetings import send_due_bots

    return await send_due_bots()


async def answer_meeting_question(payload: AnswerMeetingQuestion) -> None:
    from app.services.meetings import answer_question

    await answer_question(payload)


async def settle_lost_question(payload: AnswerMeetingQuestion, reason: str) -> None:
    """A question whose job ended for good without the agent answering it."""
    from app.services.meetings import settle_lost_question

    await settle_lost_question(payload, reason)
