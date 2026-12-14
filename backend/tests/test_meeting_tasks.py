"""The worker's half of a meeting bot: the job attends, the sweep closes the silent ones (#2093)."""

import logging
import uuid
from unittest.mock import AsyncMock

import pytest

from app.db.models.meeting import (
    Meeting,
    MeetingAssistantSettings,
    MeetingAttachment,
    MeetingAudioSegment,
    MeetingCalendarJoin,
    MeetingCalendarSettings,
    MeetingChatMessage,
    MeetingCorrection,
    MeetingFileRemoval,
    MeetingParticipant,
    MeetingSeries,
    MeetingShare,
    MeetingSummary,
    MeetingTaskCandidate,
    MeetingTranscriptLine,
    MeetingTranscriptVersion,
)
from app.services import meetings
from app.worker.jobs import (
    AnswerMeetingQuestion,
    RemoveMeetingFiles,
    RunMeetingBot,
    SummarizeMeeting,
    TranscribeMeeting,
    TranscribeMeetingAudio,
)
from app.worker.tasks import meeting_tasks

pytestmark = pytest.mark.anyio


async def test_the_job_hands_its_meeting_to_the_runner(monkeypatch) -> None:
    run = AsyncMock()
    monkeypatch.setattr(meetings, "run_meeting", run)
    job = RunMeetingBot(organization_id=uuid.uuid4(), meeting_id=uuid.uuid4())

    await meeting_tasks.run_meeting_bot(job)

    run.assert_awaited_once_with(job)


@pytest.mark.parametrize(
    ("task", "runner", "payload_type"),
    [
        ("transcribe_meeting_audio", "transcribe_live", TranscribeMeetingAudio),
        ("transcribe_meeting", "final_pass", TranscribeMeeting),
    ],
)
async def test_the_transcription_jobs_hand_their_meeting_on(
    monkeypatch, task, runner, payload_type
) -> None:
    run = AsyncMock()
    monkeypatch.setattr(meetings, runner, run)
    fields = {"organization_id": uuid.uuid4(), "meeting_id": uuid.uuid4()}
    job = (
        payload_type(**fields, seq=3)
        if payload_type is TranscribeMeetingAudio
        else payload_type(**fields)
    )

    await getattr(meeting_tasks, task)(job)

    run.assert_awaited_once_with(job)


async def test_the_summary_job_hands_its_summary_on(monkeypatch) -> None:
    run = AsyncMock()
    monkeypatch.setattr(meetings, "summarize", run)
    job = SummarizeMeeting(organization_id=uuid.uuid4(), meeting_id=uuid.uuid4(), number=2)

    await meeting_tasks.summarize_meeting(job)

    run.assert_awaited_once_with(job)


async def test_the_question_job_hands_its_question_on(monkeypatch) -> None:
    run = AsyncMock()
    monkeypatch.setattr(meetings, "answer_question", run)
    job = AnswerMeetingQuestion(
        organization_id=uuid.uuid4(), meeting_id=uuid.uuid4(), message_id=uuid.uuid4()
    )

    await meeting_tasks.answer_meeting_question(job)

    run.assert_awaited_once_with(job)


@pytest.mark.parametrize(
    ("task", "settler", "payload"),
    [
        (
            "settle_lost_final_pass",
            "settle_lost_final_pass",
            TranscribeMeeting(organization_id=uuid.uuid4(), meeting_id=uuid.uuid4()),
        ),
        (
            "settle_lost_live_minute",
            "settle_lost_live_minute",
            TranscribeMeetingAudio(organization_id=uuid.uuid4(), meeting_id=uuid.uuid4(), seq=1),
        ),
        (
            "settle_lost_summary",
            "settle_lost_summary",
            SummarizeMeeting(organization_id=uuid.uuid4(), meeting_id=uuid.uuid4(), number=1),
        ),
        (
            "settle_lost_question",
            "settle_lost_question",
            AnswerMeetingQuestion(
                organization_id=uuid.uuid4(), meeting_id=uuid.uuid4(), message_id=uuid.uuid4()
            ),
        ),
        (
            "settle_lost_file_removal",
            "settle_lost_removal",
            RemoveMeetingFiles(organization_id=uuid.uuid4(), removal_id=uuid.uuid4()),
        ),
    ],
)
async def test_a_lost_job_is_settled_with_its_reason(monkeypatch, task, settler, payload) -> None:
    settle = AsyncMock()
    monkeypatch.setattr(meetings, settler, settle)

    await getattr(meeting_tasks, task)(payload, "worker died")

    settle.assert_awaited_once_with(payload, "worker died")


async def test_the_file_removal_job_hands_its_removal_on(monkeypatch) -> None:
    run = AsyncMock()
    monkeypatch.setattr(meetings, "remove_files", run)
    job = RemoveMeetingFiles(organization_id=uuid.uuid4(), removal_id=uuid.uuid4())

    await meeting_tasks.remove_meeting_files(job)

    run.assert_awaited_once_with(job)


async def test_the_audio_sweep_says_for_how_many_meetings_it_deleted_audio(monkeypatch) -> None:
    forget = AsyncMock()
    monkeypatch.setattr(meetings, "purge_expired_audio", AsyncMock(return_value=3))
    monkeypatch.setattr(meetings, "forget_finished_removals", forget)

    assert await meeting_tasks.purge_meeting_audio() == 3
    forget.assert_awaited_once_with()


async def test_the_calendar_sweeps_say_how_many_they_read_and_sent(monkeypatch) -> None:
    monkeypatch.setattr(meetings, "sync_calendars", AsyncMock(return_value=5))
    monkeypatch.setattr(meetings, "send_due_bots", AsyncMock(return_value=2))

    assert await meeting_tasks.sync_meeting_calendars() == 5
    assert await meeting_tasks.send_calendar_bots() == 2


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


def test_a_version_and_a_recorded_minute_name_themselves_without_their_content() -> None:
    meeting_id = uuid.uuid4()

    assert repr(MeetingTranscriptVersion(meeting_id=meeting_id, number=2)) == (
        f"<MeetingTranscriptVersion(meeting_id={meeting_id}, number=2)>"
    )
    segment = MeetingAudioSegment(meeting_id=meeting_id, seq=7, storage_path="meetings/x/7.webm")
    assert repr(segment) == f"<MeetingAudioSegment(meeting_id={meeting_id}, seq=7)>"


def test_a_chat_message_names_itself_without_what_was_written() -> None:
    message = MeetingChatMessage(meeting_id=uuid.uuid4(), seq=3, sender="Ann", text="Salary?")

    assert "Salary" not in repr(message) and "Ann" not in repr(message) and "seq=3" in repr(message)


def test_people_shares_attachments_and_corrections_name_no_personal_content() -> None:
    meeting_id, user_id, series_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    person = MeetingParticipant(meeting_id=meeting_id, name="Ann", email="ann@example.com")
    correction = MeetingCorrection(meeting_id=meeting_id, revision=3, after={"text": "secret"})

    assert "ann@" not in repr(person) and "Ann" not in repr(person)
    assert repr(MeetingShare(meeting_id=meeting_id, user_id=user_id)) == (
        f"<MeetingShare(meeting_id={meeting_id}, user_id={user_id})>"
    )
    assert repr(MeetingAttachment(meeting_id=meeting_id, kind="note", note="agenda")) == (
        f"<MeetingAttachment(meeting_id={meeting_id}, kind=note)>"
    )
    assert repr(correction) == f"<MeetingCorrection(meeting_id={meeting_id}, revision=3)>"
    assert repr(MeetingSeries(id=series_id, platform="teams", call="https://x", key="k")) == (
        f"<MeetingSeries(id={series_id}, platform=teams)>"
    )


def test_summaries_tasks_and_calendar_rows_name_themselves_without_their_content() -> None:
    meeting_id, user_id, join_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    summary = MeetingSummary(meeting_id=meeting_id, number=2, status="ready", body="Salary 90k")
    task = MeetingTaskCandidate(meeting_id=meeting_id, state="open", title="Pay Ann")
    join = MeetingCalendarJoin(id=join_id, status="scheduled", title="Salary review")

    assert repr(summary) == f"<MeetingSummary(meeting_id={meeting_id}, number=2, status=ready)>"
    assert repr(task) == f"<MeetingTaskCandidate(meeting_id={meeting_id}, state=open)>"
    assert repr(MeetingAssistantSettings(series_id=meeting_id)) == (
        f"<MeetingAssistantSettings(scope={meeting_id})>"
    )
    assert repr(MeetingCalendarSettings(user_id=user_id, auto_join="all")) == (
        f"<MeetingCalendarSettings(user_id={user_id}, auto_join=all)>"
    )
    assert repr(join) == f"<MeetingCalendarJoin(id={join_id}, status=scheduled)>"
    assert repr(MeetingFileRemoval(id=join_id, status="failed")) == (
        f"<MeetingFileRemoval(id={join_id}, status=failed)>"
    )


def test_the_worker_knows_every_meeting_job_kind() -> None:
    """A kind missing from `jobs.TASKS` fails permanently the moment it is claimed."""
    from app.worker import handlers, jobs

    meeting_kinds = {
        task.kind
        for task in (
            jobs.RUN_MEETING_BOT,
            jobs.TRANSCRIBE_MEETING_AUDIO,
            jobs.TRANSCRIBE_MEETING,
            jobs.SUMMARIZE_MEETING,
            jobs.ANSWER_MEETING_QUESTION,
            jobs.REMOVE_MEETING_FILES,
            jobs.REAP_MEETINGS,
            jobs.PURGE_MEETING_AUDIO,
            jobs.SYNC_MEETING_CALENDARS,
            jobs.SEND_CALENDAR_BOTS,
        )
    }

    assert meeting_kinds <= set(jobs.TASKS)
    assert meeting_kinds <= set(handlers.production())
    # Only bots hold the meeting pool: a pass after the call never keeps one from joining.
    assert {task.kind for task in jobs.TASKS.values() if task.pool is jobs.Pool.MEETING} == {
        jobs.RUN_MEETING_BOT.kind
    }
    # A pass or a summary whose job is lost would otherwise stay "running" for good.
    assert {
        jobs.TRANSCRIBE_MEETING_AUDIO.kind,
        jobs.TRANSCRIBE_MEETING.kind,
        jobs.SUMMARIZE_MEETING.kind,
        jobs.ANSWER_MEETING_QUESTION.kind,
    } <= set(handlers._settlers())
