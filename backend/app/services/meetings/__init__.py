"""Meetings: a bot that joins a call, keeps its live captions and records its audio (#2093).

`MeetingService` is what an agent's tools use; `run_meeting` is the job that
attends; `reap` is the sweep that closes a meeting whose job died;
`transcribe_live`, `final_pass` and `purge_expired_audio` turn the recorded
audio into transcript versions and delete it when it expires; `summarize` is the
meeting assistant's job. The bot and its browser are internals of this package.
"""

from app.services.meetings.runner import reap, run_meeting
from app.services.meetings.service import MeetingService
from app.services.meetings.summaries import settle_lost_summary, summarize
from app.services.meetings.transcripts import (
    final_pass,
    purge_expired_audio,
    settle_lost_final_pass,
    transcribe_live,
)

__all__ = [
    "MeetingService",
    "final_pass",
    "purge_expired_audio",
    "reap",
    "run_meeting",
    "settle_lost_final_pass",
    "settle_lost_summary",
    "summarize",
    "transcribe_live",
]
