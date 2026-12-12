"""Meetings: a bot that joins a call, keeps its live captions and records its audio (#2093).

`MeetingService` is what an agent's tools use; `run_meeting` is the job that
attends; `reap` is the sweep that closes a meeting whose job died;
`transcribe_live`, `final_pass` and `purge_expired_audio` turn the recorded
audio into transcript versions and delete it when it expires; `remove_files`
removes a deleted meeting's audio files and says how it went; `summarize` is the
meeting assistant's job; `answer_question` answers what somebody asked the bot in
the call's chat; `MeetingCalendarService` and the `sync_calendars` sweep send bots
to the calls on members' calendars. The bot and its browser are internals of this
package.
"""

from app.services.meetings.calendar import MeetingCalendarService, send_due_bots, sync_calendars
from app.services.meetings.chat import answer_question, settle_lost_question
from app.services.meetings.removals import (
    forget_finished_removals,
    remove_files,
    settle_lost_removal,
)
from app.services.meetings.runner import reap, run_meeting
from app.services.meetings.service import MeetingService
from app.services.meetings.summaries import settle_lost_summary, summarize
from app.services.meetings.transcripts import (
    final_pass,
    purge_expired_audio,
    settle_lost_final_pass,
    settle_lost_live_minute,
    transcribe_live,
)

__all__ = [
    "MeetingCalendarService",
    "MeetingService",
    "answer_question",
    "final_pass",
    "forget_finished_removals",
    "purge_expired_audio",
    "reap",
    "remove_files",
    "run_meeting",
    "send_due_bots",
    "settle_lost_final_pass",
    "settle_lost_live_minute",
    "settle_lost_question",
    "settle_lost_removal",
    "settle_lost_summary",
    "summarize",
    "sync_calendars",
    "transcribe_live",
]
