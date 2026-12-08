"""The worker's half of a meeting bot: the job attends, the sweep closes the silent ones (#2093)."""

import logging
import uuid
from unittest.mock import AsyncMock

import pytest

from app.db.models.meeting import Meeting, MeetingTranscriptLine
from app.services import meetings
from app.worker.jobs import RunMeetingBot
from app.worker.tasks import meeting_tasks

pytestmark = pytest.mark.anyio


async def test_the_job_hands_its_meeting_to_the_runner(monkeypatch) -> None:
    run = AsyncMock()
    monkeypatch.setattr(meetings, "run_meeting", run)
    job = RunMeetingBot(organization_id=uuid.uuid4(), meeting_id=uuid.uuid4())

    await meeting_tasks.run_meeting_bot(job)

    run.assert_awaited_once_with(job)


@pytest.mark.parametrize(("reaped", "logged"), [(2, True), (0, False)])
async def test_the_sweep_reports_only_when_it_closed_something(
    monkeypatch, caplog, reaped, logged
) -> None:
    monkeypatch.setattr(meetings, "reap", AsyncMock(return_value=reaped))

    with caplog.at_level(logging.WARNING, logger=meeting_tasks.logger.name):
        assert await meeting_tasks.reap_meetings() == reaped

    assert ("2 meeting(s) closed" in caplog.text) is logged


def test_a_meeting_and_its_lines_name_themselves_without_what_was_said() -> None:
    meeting_id = uuid.uuid4()

    assert repr(Meeting(id=meeting_id, platform="google_meet", status="in_call")) == (
        f"<Meeting(id={meeting_id}, platform=google_meet, status=in_call)>"
    )
    line = MeetingTranscriptLine(meeting_id=meeting_id, seq=4, speaker="Ann", text="Salary is 90k")
    assert "Salary" not in repr(line) and "seq=4" in repr(line)
