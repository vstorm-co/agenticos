"""Meetings: a listen-only bot that joins a call and keeps its live captions (#2093).

`MeetingService` is what an agent's tools use; `run_meeting` is the job that
attends; `reap` is the sweep that closes a meeting whose job died. The bot and
its browser are internals of this package.
"""

from app.services.meetings.runner import reap, run_meeting
from app.services.meetings.service import MeetingService

__all__ = ["MeetingService", "reap", "run_meeting"]
