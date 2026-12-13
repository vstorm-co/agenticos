"""The meeting assistant (#2093), against a real database: when a summary is queued,
what the assistant is given and what is kept of its answer, where the first summary
goes, and what a member does with summaries and action items afterwards.

The model is never called: `SystemAgentRunner.run` answers from the test.
"""

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    AuthorizationError,
    BadRequestError,
    ConflictError,
    NotFoundError,
    SystemAgentUnavailableError,
)
from app.core.memory_keys import person_owner_key, project_owner_key
from app.core.permissions import AuthContext
from app.db.models.agent import Agent, AgentKind
from app.db.models.agent_run import AgentRun
from app.db.models.background_job import BackgroundJob
from app.db.models.chat_file import ChatFile
from app.db.models.conversation import Conversation, Message
from app.db.models.meeting import (
    AttachmentKind,
    FinalPassStatus,
    Meeting,
    MeetingCorrection,
    MeetingParticipant,
    MeetingSummary,
    MeetingTaskCandidate,
    ParticipantSource,
)
from app.db.models.memory_claim import MemoryClaim
from app.db.models.notification import Notification
from app.db.models.organization import OrganizationMember
from app.db.models.project import Project
from app.db.models.user import User
from app.repositories import conversation_repo, meeting_repo
from app.schemas.meeting import (
    AssistantSettingsWrite,
    AttachmentCreate,
    CandidateDecision,
    MeetingUpdate,
    ParticipantCreate,
    SummaryEdit,
    SummaryRedelivery,
    SummaryRequest,
    TasksAdd,
)
from app.services import system_agent_runner
from app.services.agent_runner import AgentRunnerService
from app.services.meetings import summaries, transcripts
from app.services.meetings.assistant import MeetingAssistantService
from app.services.meetings.records import MeetingRecordService
from app.services.meetings.summaries import (
    HeardDecision,
    HeardTask,
    MeetingRecord,
    queue_summary,
    resolve_settings,
    settle_lost_summary,
    summarize,
)
from app.services.meetings.transcripts import settle_lost_final_pass
from app.services.system_agent_runner import SystemAgentResult
from app.worker.jobs import SummarizeMeeting, TranscribeMeeting
from tests.integration.test_meeting_records import AT, email_of, held, project, stranger
from tests.integration.test_meetings import World, make_world, second_member, sessions

pytestmark = [pytest.mark.anyio, pytest.mark.security]


@pytest.fixture
async def world(db: AsyncSession, monkeypatch) -> World:
    return await make_world(db, monkeypatch)


Answer = MeetingRecord | Exception


class Assistant:
    """Stands in for the system agent runner: records each prompt and answers as told."""

    def __init__(self, answer: Answer, *, run: AgentRun | None = None) -> None:
        self.answer = answer
        self.run = run
        self.prompts: list[str] = []
        self.before: Callable[[], Awaitable[None]] | None = None

    async def __call__(self, ctx: AuthContext, **kwargs: Any) -> object:
        self.prompts.append(kwargs["prompt"])
        assert kwargs["key"] == "meeting_assistant"
        assert kwargs["output_type"] is MeetingRecord
        if self.run is not None:
            await kwargs["on_run_open"](self.run)
            # A delegated child reports its run too; the summary keeps the root's.
            await kwargs["on_run_open"](AgentRun(id=uuid.uuid4(), parent_run_id=self.run.id))
        if self.before is not None:
            await self.before()
        if isinstance(self.answer, BaseException):
            raise self.answer
        return SystemAgentResult(output=self.answer, run=self.run or AgentRun())


def answering(monkeypatch, answer: Answer, *, run: AgentRun | None = None) -> Assistant:
    assistant = Assistant(answer, run=run)

    async def run_as(runner: object, ctx: AuthContext, **kwargs: Any) -> object:
        return await assistant(ctx, **kwargs)

    monkeypatch.setattr(system_agent_runner.SystemAgentRunner, "run", run_as)
    return assistant


RECORD = MeetingRecord(
    title="Launch sync",
    summary="We agreed the launch date.",
    decisions=[HeardDecision(text="Launch on Monday", line=1)],
    tasks=[
        HeardTask(title="Send the brief", owner="Ann", line=0, due=date(2026, 12, 20), clear=True),
        HeardTask(title="Book a room", owner="Bob", line=99),
    ],
)


async def assistant_run(db: AsyncSession, ctx: AuthContext) -> AgentRun:
    agent = Agent(
        organization_id=ctx.organization_id,
        slug=f"assistant-{uuid.uuid4().hex[:8]}",
        name="Meeting assistant",
        kind=AgentKind.SUMMARIZER.value,
    )
    db.add(agent)
    await db.flush()
    run = AgentRun(
        organization_id=ctx.organization_id,
        agent_id=agent.id,
        user_id=ctx.user_id,
        status="completed",
        started_at=datetime.now(UTC),
    )
    db.add(run)
    await db.flush()
    return run


async def queued(db: AsyncSession, world: World, meeting: Meeting, **kwargs) -> MeetingSummary:
    summary = await queue_summary(db, meeting, created_by=kwargs.pop("created_by", None), **kwargs)
    assert summary is not None
    await db.commit()
    return summary


def payload(meeting: Meeting, summary: MeetingSummary) -> SummarizeMeeting:
    return SummarizeMeeting(
        organization_id=meeting.organization_id, meeting_id=meeting.id, number=summary.number
    )


async def reread[T](db: AsyncSession, row: T) -> T:
    await db.refresh(row)
    return row


async def candidates(db: AsyncSession, meeting: Meeting) -> list[MeetingTaskCandidate]:
    rows = await db.scalars(
        select(MeetingTaskCandidate)
        .where(MeetingTaskCandidate.meeting_id == meeting.id)
        .order_by(MeetingTaskCandidate.title.desc())
    )
    return list(rows.all())


async def chat(
    db: AsyncSession, world: World, *, project_id: uuid.UUID | None = None
) -> Conversation:
    conversation = Conversation(
        organization_id=world.ctx.organization_id,
        user_id=world.ctx.user_id,
        title="Planning",
        project_id=project_id,
    )
    db.add(conversation)
    await db.flush()
    return conversation


async def summarized(
    db: AsyncSession, world: World, monkeypatch, meeting: Meeting, answer: Answer = RECORD
) -> tuple[MeetingSummary, Assistant]:
    summary = await queued(db, world, meeting)
    assistant = answering(monkeypatch, answer)
    await summarize(payload(meeting, summary), sessions=sessions(db))
    return await reread(db, summary), assistant


def service(db: AsyncSession) -> MeetingAssistantService:
    return MeetingAssistantService(db)


class TestSettings:
    async def test_a_meeting_with_none_set_takes_the_defaults(self, db, world):
        meeting = await held(db, world)

        settings = await resolve_settings(db, meeting)

        assert settings == summaries.DEFAULT_SETTINGS

    async def test_the_narrowest_scope_wins_field_by_field_and_instructions_add_up(self, db, world):
        launch = await project(db, world.ctx.user_id, world.ctx.organization_id)
        meeting = await held(db, world)
        meeting.project_id = launch.id
        meeting.series_id = (
            await meeting_repo.add_series(
                db,
                organization_id=world.ctx.organization_id,
                user_id=world.ctx.user_id,
                platform="google_meet",
                call="https://meet.google.com/abc",
                key="call:https://meet.google.com/abc",
            )
        ).id
        await db.flush()
        for scope, scope_id, values in (
            (
                "project_id",
                launch.id,
                {"preset": "project", "notify": False, "instructions": "Be brief"},
            ),
            (
                "series_id",
                meeting.series_id,
                {"auto_add_tasks": True, "instructions": "Name owners"},
            ),
            ("meeting_id", meeting.id, {"preset": "sales", "instructions": "  "}),
        ):
            await meeting_repo.put_settings(
                db,
                scope,
                scope_id,
                organization_id=world.ctx.organization_id,
                values=values,
                updated_by_user_id=world.ctx.user_id,
            )

        settings = await resolve_settings(db, meeting)

        assert settings.preset.value == "sales"
        assert settings.instructions == ("Be brief", "Name owners")
        assert (settings.auto_add_tasks, settings.notify, settings.post_to_conversation) == (
            True,
            False,
            True,
        )

    async def test_putting_settings_again_replaces_them_whole(self, db, world):
        meeting = await held(db, world)
        for values in ({"preset": "sales", "notify": False}, {"auto_add_tasks": True}):
            row = await meeting_repo.put_settings(
                db,
                "meeting_id",
                meeting.id,
                organization_id=world.ctx.organization_id,
                values=values,
                updated_by_user_id=world.ctx.user_id,
            )

        assert (row.preset, row.notify, row.auto_add_tasks) == (None, None, True)


class TestQueueing:
    async def test_a_call_with_no_pass_to_wait_for_queues_its_summary_at_once(self, db, world):
        meeting = await held(db, world)

        await transcripts.after_call(db, meeting)

        assert meeting.final_status == FinalPassStatus.UNAVAILABLE.value
        [summary] = await meeting_repo.list_summaries(db, meeting.id)
        assert (summary.number, summary.status, summary.preset) == (1, "queued", "general")
        assert summary.transcript_version == meeting.current_version
        [job] = (
            await db.scalars(select(BackgroundJob).where(BackgroundJob.kind == "summarize-meeting"))
        ).all()
        assert job.dedupe_key == f"meeting-summary:{meeting.id}:1"
        assert job.payload["number"] == 1

    async def test_an_empty_transcript_is_not_summarized(self, db, world):
        meeting = await held(db, world, lines=())

        assert await queue_summary(db, meeting, created_by=None) is None
        assert await meeting_repo.list_summaries(db, meeting.id) == []

    async def test_a_call_waiting_for_its_pass_is_summarized_when_the_pass_is_lost(self, db, world):
        meeting = await held(db, world)
        meeting.final_status = FinalPassStatus.QUEUED.value
        await db.commit()

        await settle_lost_final_pass(
            TranscribeMeeting(organization_id=meeting.organization_id, meeting_id=meeting.id),
            "worker died",
            sessions=sessions(db),
        )

        meeting = await reread(db, meeting)
        assert (meeting.final_status, meeting.final_error) == ("failed", transcripts.LOST_ERROR)
        [summary] = await meeting_repo.list_summaries(db, meeting.id)
        assert summary.status == "queued"

    async def test_a_lost_pass_that_made_a_version_fails_that_version(self, db, world):
        meeting = await held(db, world)
        version = await meeting_repo.add_version(
            db, meeting, origin=transcripts.TranscriptOrigin.FINAL, provider="x", model="y"
        )
        meeting.final_status = FinalPassStatus.RUNNING.value
        await db.commit()

        await settle_lost_final_pass(
            TranscribeMeeting(organization_id=meeting.organization_id, meeting_id=meeting.id),
            "worker died",
            sessions=sessions(db),
        )

        version = await reread(db, version)
        meeting = await reread(db, meeting)
        assert (version.status, meeting.final_status) == ("failed", "failed")
        assert len(await meeting_repo.list_summaries(db, meeting.id)) == 1

    async def test_ending_the_pass_of_a_meeting_deleted_meanwhile_queues_nothing(self, db, world):
        await transcripts._end(db, uuid.uuid4(), number=2, status=FinalPassStatus.READY, error=None)

        assert (
            await db.scalars(select(BackgroundJob).where(BackgroundJob.kind == "summarize-meeting"))
        ).all() == []

    async def test_settling_a_pass_that_already_ended_changes_nothing(self, db, world):
        meeting = await held(db, world)
        meeting.final_status = FinalPassStatus.READY.value
        await db.commit()

        await settle_lost_final_pass(
            TranscribeMeeting(organization_id=meeting.organization_id, meeting_id=meeting.id),
            "late",
            sessions=sessions(db),
        )

        assert (await reread(db, meeting)).final_status == "ready"
        assert await meeting_repo.list_summaries(db, meeting.id) == []


class TestWhatTheAssistantReads:
    async def test_an_invitee_nobody_heard_is_named_apart_from_who_was_in_the_call(
        self, db, world, monkeypatch
    ):
        meeting = await held(db, world, lines=(("Ann", "Hello"),))
        for name in ("Ann", "Cy"):
            await meeting_repo.add_participant(
                db,
                meeting.id,
                name=name,
                speaker=None,
                email=f"{name.lower()}@example.com",
                user_id=None,
                source=ParticipantSource.CALENDAR,
            )

        _, assistant = await summarized(db, world, monkeypatch, meeting)

        people = "People in the call: Ann\nInvited, not known to have come: Cy"
        assert people in assistant.prompts[0]

    async def test_it_reads_the_settings_people_attachments_series_and_numbered_transcript(
        self, db, world, monkeypatch
    ):
        first = await held(db, world)
        earlier, _ = await summarized(db, world, monkeypatch, first)
        meeting = await held(db, world, lines=(("Ann", "Hello"), ("Bob", "I will book it")))
        assert (
            meeting.series_id is not None
            and meeting.series_id == (await reread(db, first)).series_id
        )
        records = MeetingRecordService(db)
        await records.add_participant(
            world.ctx,
            meeting.id,
            ParticipantCreate(name="Ann", email=await email_of(db, world.ctx.user_id)),
        )
        await records.add_participant(
            world.ctx, meeting.id, ParticipantCreate(name="Nobody", email="nobody@example.com")
        )
        upload = ChatFile(
            user_id=world.ctx.user_id,
            organization_id=world.ctx.organization_id,
            filename="agenda.pdf",
            mime_type="application/pdf",
            size=3,
            storage_path="x/agenda.pdf",
            file_type="document",
            parsed_content="1. Launch date",
        )
        db.add(upload)
        await db.flush()
        await records.attach(
            world.ctx,
            meeting.id,
            AttachmentCreate(kind=AttachmentKind.NOTE, title="Goal", note="Pick a date"),
        )
        await records.attach(
            world.ctx,
            meeting.id,
            AttachmentCreate(kind=AttachmentKind.FILE, title="Agenda", chat_file_id=upload.id),
        )
        await records.attach(
            world.ctx,
            meeting.id,
            AttachmentCreate(
                kind=AttachmentKind.MEETING, title="Kick-off", linked_meeting_id=first.id
            ),
        )
        unread = ChatFile(
            user_id=world.ctx.user_id,
            organization_id=world.ctx.organization_id,
            filename="scan.png",
            mime_type="image/png",
            size=3,
            storage_path="x/scan.png",
            file_type="image",
        )
        db.add(unread)
        await db.flush()
        await records.attach(
            world.ctx,
            meeting.id,
            AttachmentCreate(kind=AttachmentKind.FILE, title="Blank", chat_file_id=unread.id),
        )
        await meeting_repo.put_settings(
            db,
            "meeting_id",
            meeting.id,
            organization_id=world.ctx.organization_id,
            values={"preset": "project", "instructions": "Mention the budget"},
            updated_by_user_id=world.ctx.user_id,
        )

        _, assistant = await summarized(db, world, monkeypatch, meeting)

        [prompt] = assistant.prompts
        assert summaries.PRESET_GUIDANCE[summaries.AssistantPreset.PROJECT] in prompt
        assert "Mention the budget" in prompt
        assert "People in the call: Ann, Bob, Nobody" in prompt
        assert "Invited, not known to have come" not in prompt
        assert "## Attachment: Goal\n\nPick a date" in prompt
        assert "## Attachment: Agenda\n\n1. Launch date" in prompt
        assert "## Attachment: Kick-off\n\nWe agreed the launch date." in prompt
        assert "Blank" not in prompt
        assert "## The previous meeting of this series" in prompt
        assert "- Send the brief (Ann)" in prompt
        assert "[0] Ann: Hello\n[1] Bob: I will book it" in prompt
        assert earlier.status == "ready"

    @pytest.mark.parametrize(("read", "warned"), [("final", True), ("live", False)])
    async def test_a_summary_of_a_recording_with_gaps_is_told_what_it_misses(
        self, db, world, monkeypatch, read, warned
    ):
        meeting = await held(db, world)
        version = await meeting_repo.add_version(
            db, meeting, origin=transcripts.TranscriptOrigin.FINAL, provider="x", model="y"
        )
        await meeting_repo.add_version_lines(
            db,
            version,
            lines=[("Ann", "Hello there", AT)],
            source=transcripts.LineSource.SPEECH_TO_TEXT,
        )
        meeting.audio_gap_ms = 170_000
        meeting.current_version = version.number if read == "final" else 1
        await db.commit()

        _, assistant = await summarized(db, world, monkeypatch, meeting)

        [prompt] = assistant.prompts
        assert ("For about 3 minutes of the call nothing was recorded" in prompt) is warned

    async def test_a_meeting_in_no_project_is_offered_the_projects_its_owner_works_in(
        self, db, world, monkeypatch
    ):
        launch = await project(db, world.ctx.user_id, world.ctx.organization_id)
        meeting = await held(db, world)

        summary, assistant = await summarized(
            db, world, monkeypatch, meeting, RECORD.model_copy(update={"project": launch.id})
        )

        assert f"- {launch.id}: Launch." in assistant.prompts[0]
        assert summary.proposed_project_id == launch.id

    async def test_no_more_projects_are_offered_than_the_limit(self, db, world, monkeypatch):
        monkeypatch.setattr(summaries, "PROJECTS_OFFERED", 1)
        for _ in range(2):
            await project(db, world.ctx.user_id, world.ctx.organization_id)
        meeting = await held(db, world)

        _, assistant = await summarized(db, world, monkeypatch, meeting)

        assert assistant.prompts[0].count(": Launch.") == 1

    async def test_a_project_it_was_not_offered_is_not_proposed(self, db, world, monkeypatch):
        meeting = await held(db, world)

        summary, assistant = await summarized(
            db, world, monkeypatch, meeting, RECORD.model_copy(update={"project": uuid.uuid4()})
        )

        assert "Projects the owner works in" not in assistant.prompts[0]
        assert summary.proposed_project_id is None

    async def test_an_attached_meeting_its_owner_can_no_longer_read_is_left_out(
        self, db, world, monkeypatch
    ):
        other = await second_member(db, world.ctx)
        theirs = await held(db, World(other, world.connection))
        await MeetingRecordService(db).share(other, theirs.id, world.ctx.user_id)
        meeting = await held(db, world, url="https://meet.google.com/xyz-abcd-efg")
        await MeetingRecordService(db).attach(
            world.ctx,
            meeting.id,
            AttachmentCreate(
                kind=AttachmentKind.MEETING, title="Theirs", linked_meeting_id=theirs.id
            ),
        )
        await MeetingRecordService(db).unshare(other, theirs.id, world.ctx.user_id)

        _, assistant = await summarized(db, world, monkeypatch, meeting)

        assert "Theirs" not in assistant.prompts[0]

    async def test_a_project_the_owner_may_only_view_is_not_offered(self, db, world, monkeypatch):
        viewed = await project(db, world.ctx.user_id, world.ctx.organization_id)
        real = summaries.resolve_access

        async def view_only(db, ctx, resource, perm, **kwargs):
            return resource.id != viewed.id and await real(db, ctx, resource, perm, **kwargs)

        monkeypatch.setattr(summaries, "resolve_access", view_only)
        meeting = await held(db, world)

        _, assistant = await summarized(db, world, monkeypatch, meeting)

        assert str(viewed.id) not in assistant.prompts[0]

    async def test_an_attached_meeting_with_no_summary_is_left_out(self, db, world, monkeypatch):
        bare = await held(db, world, lines=())
        meeting = await held(db, world, url="https://meet.google.com/xyz-abcd-efg")
        await MeetingRecordService(db).attach(
            world.ctx,
            meeting.id,
            AttachmentCreate(kind=AttachmentKind.MEETING, title="Bare", linked_meeting_id=bare.id),
        )

        _, assistant = await summarized(db, world, monkeypatch, meeting)

        assert "Bare" not in assistant.prompts[0]

    async def test_an_edited_previous_summary_still_brings_its_action_items(
        self, db, world, monkeypatch
    ):
        first = await held(db, world)
        await summarized(db, world, monkeypatch, first)
        first = await reread(db, first)
        await service(db).edit(
            world.ctx,
            first.id,
            SummaryEdit(expected_revision=first.revision, body="Reworded"),
        )
        meeting = await held(db, world)

        _, assistant = await summarized(db, world, monkeypatch, meeting)

        assert "Reworded" in assistant.prompts[0]
        assert "- Send the brief (Ann)" in assistant.prompts[0]

    @pytest.mark.parametrize("then", ["open", "done", "deleted", "hidden"])
    async def test_the_next_meeting_follows_up_what_the_board_still_holds_open(
        self, db, world, monkeypatch, then
    ):
        from app.db.models.virtual_table import VirtualTableRecord
        from app.schemas.task import TaskUpdate
        from app.services.tasks import TaskService

        first = await held(db, world)
        await summarized(db, world, monkeypatch, first)
        brief, room = await candidates(db, first)
        await service(db).add_tasks(world.ctx, first.id, TasksAdd(candidate_ids=[brief.id]))
        assert brief.task_id is not None
        tasks = TaskService(db)
        if then == "done":
            task = await tasks.get(world.ctx, brief.task_id)
            fields = task.model_dump(include=set(TaskUpdate.model_fields) - {"expected_revision"})
            await tasks.update(
                world.ctx,
                task.id,
                TaskUpdate(**{**fields, "status": "done"}, expected_revision=task.revision),
            )
        elif then == "deleted":
            await db.delete(await db.get(VirtualTableRecord, brief.task_id))
            await db.flush()
            await db.refresh(brief)
        elif then == "hidden":
            # Its board is one the reader can no longer see.
            async def unseen(self, ctx, task_id):
                raise NotFoundError(message="No such task")

            monkeypatch.setattr(TaskService, "get", unseen)
        await db.commit()
        meeting = await held(db, world)

        _, assistant = await summarized(db, world, monkeypatch, meeting)

        [prompt] = assistant.prompts
        open_items = "What it agreed and is still open on the task board:\n- Send the brief (Ann)"
        assert (open_items in prompt) is (then == "open")
        assert "What it suggested that nobody took up:\n- Book a room (Bob)" in prompt
        assert room.state == "proposed"

    async def test_a_previous_meeting_with_no_summary_adds_nothing(self, db, world, monkeypatch):
        await held(db, world)
        meeting = await held(db, world)
        assert meeting.series_id is not None

        _, assistant = await summarized(db, world, monkeypatch, meeting)

        assert "The previous meeting" not in assistant.prompts[0]

    async def test_a_long_transcript_keeps_its_start_and_end_and_says_what_was_cut(
        self, db, world, monkeypatch
    ):
        monkeypatch.setattr(summaries, "TRANSCRIPT_CHARS", 60)
        lines = [("Ann", "Opening"), *(("Bob", f"Middle {n}") for n in range(6)), ("Ann", "Done")]
        meeting = await held(db, world, lines=lines)
        tasks = [
            HeardTask(title="Cut", owner="Ann", line=3, clear=True),
            HeardTask(title="Kept", owner="Ann", line=7, clear=True),
        ]

        _, assistant = await summarized(
            db, world, monkeypatch, meeting, RECORD.model_copy(update={"tasks": tasks})
        )

        transcript = assistant.prompts[0].split("## Transcript")[1]
        assert "[0] Ann: Opening" in transcript and "[7] Ann: Done" in transcript
        assert "Middle 2" not in transcript and "lines cut here" in transcript
        kept, cut = await candidates(db, meeting)
        assert (kept.line_seq, cut.line_seq) == (7, None)

    async def test_attachments_past_the_shared_budget_are_left_out(self, db, world, monkeypatch):
        monkeypatch.setattr(summaries, "CONTEXT_CHARS", 40)
        meeting = await held(db, world)
        await MeetingRecordService(db).attach(
            world.ctx,
            meeting.id,
            AttachmentCreate(kind=AttachmentKind.NOTE, title="Agenda", note="x" * 60),
        )

        _, assistant = await summarized(db, world, monkeypatch, meeting)

        assert "## Attachment: Agenda" not in assistant.prompts[0]
        assert "## Left out" in assistant.prompts[0]


class TestBeforeTheNextMeeting:
    async def _added(self, db, world, monkeypatch) -> tuple[Meeting, MeetingTaskCandidate]:
        """A summarized meeting whose first action item is on the board."""
        first = await held(db, world)
        await summarized(db, world, monkeypatch, first)
        brief, _ = await candidates(db, first)
        await service(db).add_tasks(world.ctx, first.id, TasksAdd(candidate_ids=[brief.id]))
        assert brief.task_id is not None
        return await reread(db, first), brief

    async def _board(self, db, world, task_id, **change):
        from app.schemas.task import TaskUpdate
        from app.services.tasks import TaskService

        tasks = TaskService(db)
        task = await tasks.get(world.ctx, task_id)
        fields = task.model_dump(include=set(TaskUpdate.model_fields) - {"expected_revision"})
        await tasks.update(
            world.ctx,
            task.id,
            TaskUpdate(**{**fields, **change}, expected_revision=task.revision),
        )

    async def test_it_holds_the_decisions_open_tasks_with_people_s_changes_and_suggestions(
        self, db, world, monkeypatch
    ):
        first, brief = await self._added(db, world, monkeypatch)
        await self._board(
            db,
            world,
            brief.task_id,
            title="Send the final brief",
            due_at=datetime(2026, 12, 22, 12, tzinfo=UTC),
        )
        meeting = await held(db, world)

        prepared = await service(db).preparation(world.ctx, meeting)

        assert prepared.source is not None
        assert (prepared.source.meeting_id, prepared.source.owned, prepared.source.by_person) == (
            first.id,
            True,
            False,
        )
        assert prepared.decisions == ["Launch on Monday"]
        [task] = prepared.open
        assert (task.title, task.heard_title, task.status) == (
            "Send the final brief",
            "Send the brief",
            "planned",
        )
        assert task.changed == ["title", "due"]
        assert task.task_table_id is not None
        assert [item.title for item in prepared.suggested] == ["Book a room"]
        assert prepared.suggested[0].status is None and prepared.closed == []

    async def test_a_task_closed_on_the_board_leaves_the_open_items(self, db, world, monkeypatch):
        _, brief = await self._added(db, world, monkeypatch)
        await self._board(db, world, brief.task_id, status="done")

        prepared = await service(db).preparation(world.ctx, await held(db, world))

        assert prepared.open == []
        assert [(task.title, task.status, task.changed) for task in prepared.closed] == [
            ("Send the brief", "done", [])
        ]

    async def test_a_meeting_taken_out_of_the_series_leaves_the_preparation(
        self, db, world, monkeypatch
    ):
        first, _ = await self._added(db, world, monkeypatch)
        meeting = await held(db, world)
        await MeetingRecordService(db).update(
            world.ctx,
            first.id,
            MeetingUpdate(expected_revision=first.revision, leave_series=True),
        )

        prepared = await service(db).preparation(world.ctx, meeting)

        assert prepared.source is None
        assert (prepared.decisions, prepared.open, prepared.suggested) == ([], [], [])

    async def test_the_latest_summarized_meeting_is_what_every_meeting_of_it_shows(
        self, db, world, monkeypatch
    ):
        first, _ = await self._added(db, world, monkeypatch)
        second = await held(db, world)
        await summarized(db, world, monkeypatch, second)
        await service(db).edit(
            world.ctx,
            second.id,
            SummaryEdit(expected_revision=(await reread(db, second)).revision, body="Edited"),
        )

        from_first = await service(db).preparation(world.ctx, first)
        from_second = await service(db).preparation(world.ctx, second)

        assert from_first.source is not None and from_second.source is not None
        assert from_first.source.meeting_id == from_second.source.meeting_id == second.id
        assert from_second.source.by_person

    async def test_no_series_and_a_meeting_the_reader_may_not_read_bring_nothing(
        self, db, world, monkeypatch
    ):
        first, _ = await self._added(db, world, monkeypatch)
        alone = await held(db, world, url="https://meet.google.com/xyz-abcd-efg")
        later = await held(db, world)
        reader = await second_member(db, world.ctx)
        await MeetingRecordService(db).share(world.ctx, later.id, reader.user_id)

        assert (await service(db).preparation(world.ctx, alone)).source is None
        assert (await service(db).preparation(reader, later)).source is None
        assert first.series_id == later.series_id


@pytest.mark.parametrize(
    ("scope", "assignee", "due_at", "changed"),
    [
        ("project", "named", None, ("due",)),
        ("project", "other", datetime(2026, 12, 20, 12, tzinfo=UTC), ("assignee",)),
        ("private", "owner", datetime(2026, 12, 20, 23, tzinfo=UTC), ()),
    ],
)
def test_a_board_task_says_what_people_changed_on_it(scope, assignee, due_at, changed):
    from types import SimpleNamespace

    named, owner, other = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    item = SimpleNamespace(
        title="Send the brief", assignee_user_id=named, due_on=date(2026, 12, 20)
    )
    task = SimpleNamespace(
        title="Send the brief",
        scope=scope,
        assignee_user_id={"named": named, "owner": owner, "other": other}[assignee],
        due_at=due_at,
    )

    # Late on the 20th in UTC is still the 20th in UTC, the owner's zone here.
    assert summaries._changed(item, task, owner=owner, zone=UTC) == changed


class TestWhatIsKept:
    async def test_the_answer_becomes_the_summary_read_with_its_action_items(
        self, db, world, monkeypatch
    ):
        meeting = await held(db, world)
        await MeetingRecordService(db).add_participant(
            world.ctx,
            meeting.id,
            ParticipantCreate(name="Ann", email=await email_of(db, world.ctx.user_id)),
        )
        run = await assistant_run(db, world.ctx)
        summary = await queued(db, world, meeting)
        answering(monkeypatch, RECORD, run=run)

        await summarize(payload(meeting, summary), sessions=sessions(db))

        summary = await reread(db, summary)
        meeting = await reread(db, meeting)
        assert (summary.status, summary.body, summary.decisions) == (
            "ready",
            "We agreed the launch date.",
            ["Launch on Monday"],
        )
        assert summary.decision_lines == [1]
        assert summary.run_id == summary.memory_run_id == run.id
        assert (meeting.current_summary, meeting.title) == (1, "Launch sync")
        brief, room = await candidates(db, meeting)
        assert (brief.assignee_user_id, brief.line_seq, brief.clear, brief.state) == (
            world.ctx.user_id,
            0,
            True,
            "proposed",
        )
        assert brief.due_on == date(2026, 12, 20)
        assert (room.assignee_name, room.assignee_user_id, room.line_seq) == ("Bob", None, None)
        origins = await AgentRunnerService(db).origins(world.ctx, [run.id])
        assert (origins[run.id].kind, origins[run.id].meeting_id) == ("meeting_summary", meeting.id)

    async def test_a_title_a_member_gave_is_kept(self, db, world, monkeypatch):
        meeting = await held(db, world)
        meeting.title = "Weekly"
        await db.flush()

        await summarized(db, world, monkeypatch, meeting)

        assert (await reread(db, meeting)).title == "Weekly"

    async def test_a_new_summary_waits_beside_a_persons_edit(self, db, world, monkeypatch):
        meeting = await held(db, world)
        await summarized(db, world, monkeypatch, meeting)
        meeting = await reread(db, meeting)
        await service(db).edit(
            world.ctx, meeting.id, SummaryEdit(expected_revision=meeting.revision, body="Mine")
        )
        await db.commit()

        again = await queued(db, world, meeting, created_by=world.ctx.user_id)
        await summarize(payload(meeting, again), sessions=sessions(db))

        assert (await reread(db, again)).status == "ready"
        assert (await reread(db, meeting)).current_summary == 2

    async def test_a_later_summary_waits_to_be_chosen_and_the_first_moves_the_revision(
        self, db, world, monkeypatch
    ):
        meeting = await held(db, world)
        revision = meeting.revision
        await summarized(db, world, monkeypatch, meeting)
        meeting = await reread(db, meeting)
        assert (meeting.current_summary, meeting.revision) == (1, revision + 1)

        again = await queued(db, world, meeting, created_by=world.ctx.user_id)
        await summarize(payload(meeting, again), sessions=sessions(db))

        assert (await reread(db, again)).status == "ready"
        meeting = await reread(db, meeting)
        assert (meeting.current_summary, meeting.revision) == (1, revision + 1)

    async def test_a_failed_run_says_why_and_keeps_its_run(self, db, world, monkeypatch):
        meeting = await held(db, world)
        run = await assistant_run(db, world.ctx)
        summary = await queued(db, world, meeting)
        answering(
            monkeypatch,
            SystemAgentUnavailableError(
                message="No model", key="meeting_assistant", reason="no_model"
            ),
            run=run,
        )

        await summarize(payload(meeting, summary), sessions=sessions(db))

        summary = await reread(db, summary)
        assert (summary.status, summary.error, summary.run_id) == ("failed", "No model", run.id)
        assert (await reread(db, meeting)).current_summary is None

    async def test_an_owner_who_left_the_organization_gets_no_summary(self, db, world, monkeypatch):
        meeting = await held(db, world)
        summary = await queued(db, world, meeting)
        await db.execute(
            delete(OrganizationMember).where(OrganizationMember.user_id == world.ctx.user_id)
        )
        await db.commit()
        assistant = answering(monkeypatch, RECORD)

        await summarize(payload(meeting, summary), sessions=sessions(db))

        summary = await reread(db, summary)
        assert (summary.status, summary.error) == ("failed", summaries.OWNER_GONE_ERROR)
        assert assistant.prompts == []

    async def test_a_summary_not_queued_or_of_another_organization_is_left_alone(
        self, db, world, monkeypatch
    ):
        meeting = await held(db, world)
        summary = await queued(db, world, meeting)
        assistant = answering(monkeypatch, RECORD)

        await summarize(
            SummarizeMeeting(organization_id=uuid.uuid4(), meeting_id=meeting.id, number=1),
            sessions=sessions(db),
        )
        await summarize(
            payload(meeting, summary).model_copy(update={"number": 9}), sessions=sessions(db)
        )
        await summarize(
            SummarizeMeeting(
                organization_id=meeting.organization_id, meeting_id=uuid.uuid4(), number=1
            ),
            sessions=sessions(db),
        )

        assert assistant.prompts == []
        assert (await reread(db, summary)).status == "queued"

    async def test_a_meeting_deleted_while_the_assistant_ran_keeps_nothing(
        self, db, world, monkeypatch
    ):
        meeting = await held(db, world)
        summary = await queued(db, world, meeting)
        assistant = answering(monkeypatch, RECORD)

        async def delete() -> None:
            async with sessions(db)() as other:
                await meeting_repo.delete_closed(other, meeting.id)

        assistant.before = delete

        await summarize(payload(meeting, summary), sessions=sessions(db))

        assert await db.get(Meeting, meeting.id, populate_existing=True) is None

    async def test_a_stopped_worker_fails_the_summary(self, db, world, monkeypatch):
        meeting = await held(db, world)
        summary = await queued(db, world, meeting)
        answering(monkeypatch, asyncio.CancelledError())

        with pytest.raises(asyncio.CancelledError):
            await summarize(payload(meeting, summary), sessions=sessions(db))

        summary = await reread(db, summary)
        assert (summary.status, summary.error) == ("failed", summaries.CANCELLED_ERROR)

    async def test_a_lost_job_fails_its_summary_and_leaves_an_ended_one(self, db, world):
        meeting = await held(db, world)
        summary = await queued(db, world, meeting)

        await settle_lost_summary(payload(meeting, summary), "died", sessions=sessions(db))
        await settle_lost_summary(payload(meeting, summary), "again", sessions=sessions(db))

        summary = await reread(db, summary)
        assert (summary.status, summary.error) == ("failed", summaries.LOST_ERROR)


def delivered(summary: MeetingSummary) -> dict[str, str]:
    return {str(row["effect"]): str(row["status"]) for row in summary.deliveries}


async def notifications(db: AsyncSession, user_id: uuid.UUID) -> list[Notification]:
    rows = await db.scalars(select(Notification).where(Notification.recipient_user_id == user_id))
    return list(rows.all())


async def messages(db: AsyncSession, conversation: Conversation) -> list[Message]:
    rows = await db.scalars(select(Message).where(Message.conversation_id == conversation.id))
    return list(rows.all())


async def automated(db: AsyncSession, world: World) -> tuple[Project, Meeting]:
    """A project meeting that adds clear items and keeps decisions; Ann is the owner's account."""
    launch = await project(db, world.ctx.user_id, world.ctx.organization_id)
    meeting = await held(db, world)
    meeting.project_id = launch.id
    await MeetingRecordService(db).add_participant(
        world.ctx,
        meeting.id,
        ParticipantCreate(name="Ann", email=await email_of(db, world.ctx.user_id)),
    )
    await meeting_repo.put_settings(
        db,
        "project_id",
        launch.id,
        organization_id=world.ctx.organization_id,
        values={"auto_add_tasks": True, "remember_decisions": True},
        updated_by_user_id=world.ctx.user_id,
    )
    return launch, await reread(db, meeting)


async def claims(db: AsyncSession, launch: Project) -> list[MemoryClaim]:
    rows = await db.scalars(
        select(MemoryClaim).where(MemoryClaim.scope_key == project_owner_key(launch.id))
    )
    return list(rows.all())


class TestWhatHappensOnItsOwn:
    """A summary acts on its own only from a settled transcript, sources and agreed items."""

    async def test_an_item_nobody_with_an_account_took_on_stays_a_proposal(
        self, db, world, monkeypatch
    ):
        launch, meeting = await automated(db, world)
        await db.execute(
            delete(MeetingParticipant).where(MeetingParticipant.meeting_id == meeting.id)
        )

        await summarized(db, world, monkeypatch, meeting)

        brief, _ = await candidates(db, meeting)
        assert (brief.clear, brief.assignee_user_id, brief.state) == (True, None, "proposed")

    async def test_an_item_citing_no_line_the_assistant_read_stays_a_proposal(
        self, db, world, monkeypatch
    ):
        _, meeting = await automated(db, world)
        task = HeardTask(title="Send the brief", owner="Ann", line=99, clear=True)

        await summarized(
            db, world, monkeypatch, meeting, RECORD.model_copy(update={"tasks": [task]})
        )

        [brief] = await candidates(db, meeting)
        assert (brief.line_seq, brief.state) == (None, "proposed")

    async def test_on_a_private_board_only_the_owners_own_items_are_added(
        self, db, world, monkeypatch
    ):
        _, meeting = await automated(db, world)
        meeting.project_id = None
        other = await second_member(db, world.ctx)
        await MeetingRecordService(db).add_participant(
            world.ctx,
            meeting.id,
            ParticipantCreate(name="Bob", email=await email_of(db, other.user_id)),
        )
        await meeting_repo.put_settings(
            db,
            "meeting_id",
            meeting.id,
            organization_id=world.ctx.organization_id,
            values={"auto_add_tasks": True},
            updated_by_user_id=world.ctx.user_id,
        )
        tasks = [
            HeardTask(title="Send the brief", owner="Ann", line=0, clear=True),
            HeardTask(title="Book a room", owner="Bob", line=1, clear=True),
        ]

        answer = RECORD.model_copy(update={"tasks": tasks})

        await summarized(db, world, monkeypatch, meeting, answer)

        brief, room = await candidates(db, meeting)
        assert (brief.state, room.state) == ("added", "proposed")

    @pytest.mark.parametrize(
        "final", [FinalPassStatus.FAILED.value, FinalPassStatus.UNAVAILABLE.value]
    )
    async def test_a_summary_of_an_incomplete_transcription_waits_for_its_owner(
        self, db, world, monkeypatch, final
    ):
        launch, meeting = await automated(db, world)
        conversation = await chat(db, world, project_id=launch.id)
        meeting.conversation_id = conversation.id
        meeting.final_status = final
        await db.flush()

        summary, _ = await summarized(db, world, monkeypatch, meeting)

        assert (summary.status, summary.held) == ("ready", "transcript_incomplete")
        brief, _ = await candidates(db, meeting)
        assert brief.state == "proposed"
        assert await messages(db, conversation) == []
        assert await claims(db, launch) == []
        # Its owner still hears it is ready, and can add the item by hand.
        assert len(await notifications(db, world.ctx.user_id)) == 1
        await service(db).add_tasks(world.ctx, meeting.id, TasksAdd(candidate_ids=[brief.id]))
        assert (await reread(db, brief)).state == "added"

    async def test_a_call_kept_live_only_on_purpose_acts_on_its_own(self, db, world, monkeypatch):
        _, meeting = await automated(db, world)
        meeting.records_audio = False
        meeting.final_status = FinalPassStatus.OFF.value
        await db.flush()

        summary, _ = await summarized(db, world, monkeypatch, meeting)

        brief, _ = await candidates(db, meeting)
        assert (summary.held, brief.state) == (None, "added")

    async def test_a_meeting_moved_to_another_project_while_summarized_does_nothing(
        self, db, world, monkeypatch
    ):
        launch, meeting = await automated(db, world)
        other = await project(db, world.ctx.user_id, world.ctx.organization_id)
        summary = await queued(db, world, meeting)
        assistant = answering(monkeypatch, RECORD)

        async def move() -> None:
            meeting.project_id = other.id
            await db.commit()

        assistant.before = move
        await summarize(payload(meeting, summary), sessions=sessions(db))

        summary = await reread(db, summary)
        assert (summary.status, summary.held) == ("ready", "changed")
        brief, _ = await candidates(db, meeting)
        assert brief.state == "proposed"
        assert await claims(db, launch) == []

    async def test_settings_changed_while_summarized_hold_the_summary(self, db, world, monkeypatch):
        launch, meeting = await automated(db, world)
        summary = await queued(db, world, meeting)
        assistant = answering(monkeypatch, RECORD)

        async def opt_out() -> None:
            await meeting_repo.put_settings(
                db,
                "project_id",
                launch.id,
                organization_id=world.ctx.organization_id,
                values={"auto_add_tasks": False},
                updated_by_user_id=world.ctx.user_id,
            )
            await db.commit()

        assistant.before = opt_out
        await summarize(payload(meeting, summary), sessions=sessions(db))

        assert (await reread(db, summary)).held == "changed"
        brief, _ = await candidates(db, meeting)
        assert brief.state == "proposed"


class TestDelivery:
    async def test_the_first_summary_is_posted_where_the_bot_was_sent_and_notified(
        self, db, world, monkeypatch
    ):
        conversation = await chat(db, world)
        meeting = await held(db, world)
        meeting.conversation_id = conversation.id
        await db.flush()

        summary, _ = await summarized(db, world, monkeypatch, meeting)

        assert delivered(summary) == {"conversation": "delivered", "notification": "delivered"}
        [message] = await messages(db, conversation)
        assert message.role == "assistant"
        assert message.content.startswith(
            "**Summary of Launch sync**\n\nWe agreed the launch date."
        )
        assert "**Decisions**\n- Launch on Monday" in message.content
        assert f"/meetings/{meeting.id})" in message.content
        [notice] = await notifications(db, world.ctx.user_id)
        assert notice.summary == "Launch sync: We agreed the launch date."
        assert notice.render_context["wording"] == "meeting_summary_ready"
        assert notice.context_url.startswith(f"/meetings/{meeting.id}")

    async def test_a_summary_somebody_asked_for_again_is_delivered_nowhere(
        self, db, world, monkeypatch
    ):
        conversation = await chat(db, world)
        meeting = await held(db, world)
        meeting.conversation_id = conversation.id
        await db.flush()
        summary = await queued(db, world, meeting, created_by=world.ctx.user_id)
        answering(monkeypatch, RECORD)

        await summarize(payload(meeting, summary), sessions=sessions(db))

        assert await messages(db, conversation) == []
        assert await notifications(db, world.ctx.user_id) == []
        assert (await reread(db, summary)).deliveries == []

    @pytest.mark.parametrize("why", ["archived", "other_project", "gone"])
    async def test_it_is_not_posted_where_the_owner_may_no_longer_write_or_others_read(
        self, db, world, monkeypatch, why
    ):
        launch = await project(db, world.ctx.user_id, world.ctx.organization_id)
        conversation = await chat(
            db, world, project_id=launch.id if why == "other_project" else None
        )
        conversation.is_archived = why == "archived"
        if why == "gone":
            conversation.user_id = (await second_member(db, world.ctx)).user_id
        meeting = await held(db, world)
        meeting.conversation_id = conversation.id
        await db.flush()

        summary, _ = await summarized(db, world, monkeypatch, meeting)

        assert await messages(db, conversation) == []
        [posted] = [row for row in summary.deliveries if row["effect"] == "conversation"]
        reason = "other_project" if why == "other_project" else "conversation_unavailable"
        assert (posted["status"], posted["detail"]) == ("skipped", reason)

    async def test_nothing_is_delivered_that_the_settings_turn_off(self, db, world, monkeypatch):
        conversation = await chat(db, world)
        meeting = await held(db, world)
        meeting.conversation_id = conversation.id
        await meeting_repo.put_settings(
            db,
            "meeting_id",
            meeting.id,
            organization_id=world.ctx.organization_id,
            values={"post_to_conversation": False, "notify": False},
            updated_by_user_id=world.ctx.user_id,
        )

        summary, _ = await summarized(db, world, monkeypatch, meeting)

        assert await messages(db, conversation) == []
        assert await notifications(db, world.ctx.user_id) == []
        assert summary.deliveries == []

    async def test_clear_items_go_to_the_project_board_and_decisions_to_its_memory(
        self, db, world, monkeypatch
    ):
        launch, meeting = await automated(db, world)

        summary, _ = await summarized(db, world, monkeypatch, meeting)

        assert delivered(summary) == {
            "tasks": "delivered",
            "notification": "delivered",
            "memory": "delivered",
        }
        brief, room = await candidates(db, meeting)
        assert (brief.state, room.state) == ("added", "proposed")
        assert brief.task_id is not None and brief.decided_by_user_id == world.ctx.user_id
        [claim] = (
            await db.scalars(
                select(MemoryClaim).where(MemoryClaim.scope_key == project_owner_key(launch.id))
            )
        ).all()
        assert (claim.kind, claim.agent_id) == ("decision", None)
        assert claim.statement.endswith(": Launch on Monday")

    async def test_decisions_go_to_the_sending_agents_memory_of_its_owner(
        self, db, world, monkeypatch
    ):
        run = await assistant_run(db, world.ctx)
        meeting = await held(db, world)
        meeting.agent_id = run.agent_id
        await meeting_repo.put_settings(
            db,
            "meeting_id",
            meeting.id,
            organization_id=world.ctx.organization_id,
            values={"remember_decisions": True},
            updated_by_user_id=world.ctx.user_id,
        )

        await summarized(db, world, monkeypatch, meeting)

        [claim] = (
            await db.scalars(
                select(MemoryClaim).where(
                    MemoryClaim.scope_key == person_owner_key(world.ctx.user_id)
                )
            )
        ).all()
        assert claim.agent_id == run.agent_id

    async def test_no_memory_takes_decisions_without_an_agent_or_a_project_it_may_edit(
        self, db, world, monkeypatch
    ):
        other = await second_member(db, world.ctx)
        theirs = await project(db, other.user_id, world.ctx.organization_id, visibility="org")
        mine = await held(db, world)
        shared = await held(db, world, url="https://meet.google.com/xyz-abcd-efg")
        shared.project_id = theirs.id
        for meeting in (mine, shared):
            await meeting_repo.put_settings(
                db,
                "meeting_id",
                meeting.id,
                organization_id=world.ctx.organization_id,
                values={"remember_decisions": True},
                updated_by_user_id=world.ctx.user_id,
            )

        for meeting in (mine, shared):
            summary, _ = await summarized(db, world, monkeypatch, meeting)
            [kept] = [row for row in summary.deliveries if row["effect"] == "memory"]
            assert (kept["status"], kept["detail"]) == ("skipped", "no_memory")

        claims = await db.scalars(
            select(MemoryClaim).where(MemoryClaim.organization_id == world.ctx.organization_id)
        )
        assert claims.all() == []

    async def test_an_item_the_board_refuses_stays_proposed(self, db, world, monkeypatch, caplog):
        meeting = await held(db, world)
        await MeetingRecordService(db).add_participant(
            world.ctx,
            meeting.id,
            ParticipantCreate(name="Ann", email=await email_of(db, world.ctx.user_id)),
        )
        await meeting_repo.put_settings(
            db,
            "meeting_id",
            meeting.id,
            organization_id=world.ctx.organization_id,
            values={"auto_add_tasks": True},
            updated_by_user_id=world.ctx.user_id,
        )

        async def refuse(self, ctx, data):
            raise BadRequestError(message="Board is full")

        monkeypatch.setattr("app.services.tasks.TaskService.create", refuse)

        summary, _ = await summarized(db, world, monkeypatch, meeting)

        assert [c.state for c in await candidates(db, meeting)] == ["proposed", "proposed"]
        assert "meeting_task_not_added" in caplog.text
        [added] = [row for row in summary.deliveries if row["effect"] == "tasks"]
        assert (added["status"], added["detail"]) == ("failed", "Board is full")

        monkeypatch.undo()
        meeting = await reread(db, meeting)
        retried, tasks = await service(db).redeliver(
            world.ctx, meeting.id, summary.number, SummaryRedelivery(effect="tasks")
        )

        assert delivered(retried)["tasks"] == "delivered"
        assert {task.title: task.state for task in tasks} == {
            "Send the brief": "added",
            "Book a room": "proposed",
        }
        assert len(await notifications(db, world.ctx.user_id)) == 1

    async def test_one_failed_place_is_tried_again_alone_and_nothing_twice(
        self, db, world, monkeypatch
    ):
        from app.services.notifications import NotificationService

        conversation = await chat(db, world)
        meeting = await held(db, world)
        meeting.conversation_id = conversation.id
        await db.flush()
        sent = NotificationService.meeting_summary_ready

        async def down(self, **kwargs):
            raise BadRequestError(message="Notifications are down")

        monkeypatch.setattr(NotificationService, "meeting_summary_ready", down)
        summary, _ = await summarized(db, world, monkeypatch, meeting)
        assert delivered(summary) == {"conversation": "delivered", "notification": "failed"}
        monkeypatch.setattr(NotificationService, "meeting_summary_ready", sent)

        retried, _ = await service(db).redeliver(
            world.ctx, meeting.id, summary.number, SummaryRedelivery(effect="notification")
        )

        assert delivered(retried) == {"conversation": "delivered", "notification": "delivered"}
        assert len(await notifications(db, world.ctx.user_id)) == 1
        assert len(await messages(db, conversation)) == 1
        for effect in ("notification", "conversation", "memory"):
            with pytest.raises(ConflictError, match="Only a delivery that failed"):
                await service(db).redeliver(
                    world.ctx, meeting.id, summary.number, SummaryRedelivery(effect=effect)
                )

    async def test_a_post_tried_again_after_its_conversation_was_deleted_is_skipped(
        self, db, world, monkeypatch
    ):
        conversation = await chat(db, world)
        meeting = await held(db, world)
        meeting.conversation_id = conversation.id
        await db.flush()

        async def refused(self, *args, **kwargs):
            raise BadRequestError(message="Could not write")

        monkeypatch.setattr(conversation_repo, "create_message", refused)
        summary, _ = await summarized(db, world, monkeypatch, meeting)
        assert delivered(summary)["conversation"] == "failed"
        monkeypatch.undo()
        meeting = await reread(db, meeting)
        meeting.conversation_id = None
        await db.flush()

        retried, _ = await service(db).redeliver(
            world.ctx, meeting.id, summary.number, SummaryRedelivery(effect="conversation")
        )

        [posted] = [row for row in retried.deliveries if row["effect"] == "conversation"]
        assert (posted["status"], posted["detail"]) == ("skipped", "conversation_unavailable")

    async def test_only_its_owner_tries_a_delivery_again_and_only_of_a_summary_it_has(
        self, db, world, monkeypatch
    ):
        meeting = await held(db, world)
        summary, _ = await summarized(db, world, monkeypatch, meeting)
        reader = await stranger(db, world.ctx)
        await MeetingRecordService(db).share(world.ctx, meeting.id, reader.user_id)

        with pytest.raises(AuthorizationError):
            await service(db).redeliver(
                reader, meeting.id, summary.number, SummaryRedelivery(effect="notification")
            )
        with pytest.raises(NotFoundError):
            await service(db).redeliver(
                world.ctx, meeting.id, 99, SummaryRedelivery(effect="notification")
            )


async def ready(db: AsyncSession, world: World, monkeypatch, **kwargs) -> Meeting:
    meeting = await held(db, world, **kwargs)
    await summarized(db, world, monkeypatch, meeting)
    return await reread(db, meeting)


class TestReadingAndEditing:
    async def test_no_summary_is_read_before_one_is_ready(self, db, world):
        meeting = await held(db, world)

        with pytest.raises(NotFoundError):
            await service(db).summary(meeting, number=None)
        with pytest.raises(NotFoundError):
            await service(db).summary(meeting, number=3)

    async def test_the_first_edit_copies_the_summary_and_later_ones_change_the_copy(
        self, db, world, monkeypatch
    ):
        meeting = await ready(db, world, monkeypatch)

        edit, items = await service(db).edit(
            world.ctx,
            meeting.id,
            SummaryEdit(expected_revision=meeting.revision, body="Ours", decisions=["Monday"]),
        )
        again, _ = await service(db).edit(
            world.ctx,
            meeting.id,
            SummaryEdit(expected_revision=meeting.revision, body="Ours, final"),
        )

        assert (edit.number, edit.origin, edit.based_on) == (2, "edit", 1)
        # Only the body sent: the decisions stay as they were.
        assert again.number == 2 and again.body == "Ours, final" and again.decisions == ["Monday"]
        assert sorted(item.title for item in items) == ["Book a room", "Send the brief"]
        assert [s.number for s in await service(db).summaries(meeting)] == [1, 2]
        original = await meeting_repo.get_summary(db, meeting.id, 1)
        assert original is not None and original.body == "We agreed the launch date."
        corrections = (
            await db.scalars(
                select(MeetingCorrection).where(
                    MeetingCorrection.meeting_id == meeting.id, MeetingCorrection.kind == "summary"
                )
            )
        ).all()
        assert [c.target for c in corrections] == ["2", "2"]
        assert meeting.current_summary == 2

    async def test_decisions_sent_empty_are_cleared(self, db, world, monkeypatch):
        meeting = await ready(db, world, monkeypatch)

        edit, _ = await service(db).edit(
            world.ctx,
            meeting.id,
            SummaryEdit(expected_revision=meeting.revision, body="Ours", decisions=[]),
        )

        assert edit.decisions == []

    async def test_an_unchanged_edit_writes_nothing(self, db, world, monkeypatch):
        meeting = await ready(db, world, monkeypatch)
        revision = meeting.revision

        summary, _ = await service(db).edit(
            world.ctx,
            meeting.id,
            SummaryEdit(
                expected_revision=revision,
                body="We agreed the launch date.",
                decisions=["Launch on Monday"],
            ),
        )

        assert (summary.number, meeting.revision) == (1, revision)

    async def test_an_edit_on_a_stale_revision_or_by_a_reader_is_refused(
        self, db, world, monkeypatch
    ):
        meeting = await ready(db, world, monkeypatch)
        reader = await stranger(db, world.ctx)
        await MeetingRecordService(db).share(world.ctx, meeting.id, reader.user_id)

        with pytest.raises(ConflictError):
            await service(db).edit(
                world.ctx, meeting.id, SummaryEdit(expected_revision=meeting.revision + 5, body="x")
            )
        with pytest.raises(AuthorizationError):
            await service(db).edit(
                reader, meeting.id, SummaryEdit(expected_revision=meeting.revision, body="x")
            )

    async def test_choosing_the_summary_read(self, db, world, monkeypatch):
        meeting = await ready(db, world, monkeypatch)
        await service(db).edit(
            world.ctx, meeting.id, SummaryEdit(expected_revision=meeting.revision, body="Ours")
        )
        records = MeetingRecordService(db)

        await records.update(
            world.ctx,
            meeting.id,
            MeetingUpdate(expected_revision=meeting.revision, current_summary=1),
        )
        with pytest.raises(BadRequestError):
            await records.update(
                world.ctx,
                meeting.id,
                MeetingUpdate(expected_revision=meeting.revision, current_summary=7),
            )

        assert meeting.current_summary == 1
        [choice] = (
            await db.scalars(
                select(MeetingCorrection).where(
                    MeetingCorrection.meeting_id == meeting.id,
                    MeetingCorrection.kind == "summary_version",
                )
            )
        ).all()
        assert (choice.before, choice.after) == ({"summary": 2}, {"summary": 1})


class TestAskingAgain:
    async def test_another_summary_is_queued_as_a_version_with_the_preset_asked_for(
        self, db, world, monkeypatch
    ):
        meeting = await ready(db, world, monkeypatch)

        summary = await service(db).resummarize(
            world.ctx, meeting.id, SummaryRequest(preset="sales")
        )

        assert (summary.number, summary.status, summary.preset) == (2, "queued", "sales")
        assert summary.created_by_user_id == world.ctx.user_id
        assert meeting.current_summary == 1

    async def test_it_is_refused_while_a_summary_or_the_transcript_is_being_written(
        self, db, world
    ):
        meeting = await held(db, world)
        await queue_summary(db, meeting, created_by=None)

        with pytest.raises(ConflictError):
            await service(db).resummarize(world.ctx, meeting.id, SummaryRequest())
        meeting.final_status = FinalPassStatus.RUNNING.value
        with pytest.raises(ConflictError):
            await service(db).resummarize(world.ctx, meeting.id, SummaryRequest())

    async def test_an_empty_transcript_cannot_be_summarized(self, db, world):
        meeting = await held(db, world, lines=())

        with pytest.raises(BadRequestError):
            await service(db).resummarize(world.ctx, meeting.id, SummaryRequest())


class TestComparingSummaries:
    async def _again(self, db, world, monkeypatch, meeting, answer) -> MeetingSummary:
        summary = await queued(db, world, await reread(db, meeting), created_by=world.ctx.user_id)
        answering(monkeypatch, answer)
        await summarize(payload(meeting, summary), sessions=sessions(db))
        return await reread(db, summary)

    async def test_it_shows_the_corrected_lines_decisions_and_items_heard_differently(
        self, db, world, monkeypatch
    ):
        from app.schemas.meeting import LineCorrection
        from app.schemas.task import TaskUpdate
        from app.services.tasks import TaskService

        meeting = await ready(db, world, monkeypatch)
        brief, _ = await candidates(db, meeting)
        await service(db).add_tasks(world.ctx, meeting.id, TasksAdd(candidate_ids=[brief.id]))
        tasks = TaskService(db)
        task = await tasks.get(world.ctx, brief.task_id)
        fields = task.model_dump(include=set(TaskUpdate.model_fields) - {"expected_revision"})
        await tasks.update(
            world.ctx,
            task.id,
            TaskUpdate(
                **{**fields, "title": "Send the brief to legal"}, expected_revision=task.revision
            ),
        )
        records = MeetingRecordService(db)
        await records.correct_line(
            world.ctx,
            meeting.id,
            1,
            LineCorrection(expected_revision=(await reread(db, meeting)).revision, text="Tuesday"),
        )
        await db.commit()
        again = MeetingRecord(
            summary="We moved the launch.",
            decisions=[HeardDecision(text="Launch on Tuesday", line=1)],
            tasks=[
                HeardTask(
                    title="Send the brief today",
                    owner="Bob",
                    due=date(2026, 12, 21),
                    line=0,
                    on_board=1,
                ),
                HeardTask(title="Write the FAQ", owner="Ann"),
            ],
        )
        second = await self._again(db, world, monkeypatch, meeting, again)

        compared = await service(db).comparison(world.ctx, await reread(db, meeting), second.number)

        assert (compared.read.number, compared.other.number) == (1, second.number)
        assert compared.transcript is not None
        assert (compared.transcript.before_origin, compared.transcript.after_origin) == (
            "live",
            "edit",
        )
        [line] = compared.transcript.lines
        assert (line.before_seq, line.before_text, line.after_seq, line.after_text) == (
            1,
            "Hi there",
            1,
            "Tuesday",
        )
        assert compared.transcript.more == 0
        assert [(d.change, d.text, d.line, d.version) for d in compared.decisions] == [
            ("removed", "Launch on Monday", 1, compared.read.transcript_version),
            ("added", "Launch on Tuesday", 1, compared.other.transcript_version),
        ]
        assert compared.kept_decisions == 0
        by_change = {task.change: task for task in compared.tasks}
        changed = by_change["changed"]
        assert changed.changed == ["title", "assignee", "due"]
        assert changed.before is not None and changed.after is not None
        assert (changed.before.assignee_name, changed.after.assignee_name) == ("Ann", "Bob")
        assert (changed.after.line, changed.after.version) == (0, second.transcript_version)
        assert changed.on_board is not None
        assert changed.on_board.title == "Send the brief to legal"
        assert by_change["removed"].before.title == "Book a room"
        assert by_change["added"].after.title == "Write the FAQ"
        assert by_change["added"].on_board is None and compared.same_tasks == 0

        # Reading the new summary leaves the board's task as people changed it.
        await records.update(
            world.ctx,
            meeting.id,
            MeetingUpdate(
                expected_revision=(await reread(db, meeting)).revision,
                current_summary=second.number,
            ),
        )
        assert (await tasks.get(world.ctx, brief.task_id)).title == "Send the brief to legal"

    async def test_items_heard_alike_are_counted_and_a_lost_board_task_is_not_shown(
        self, db, world, monkeypatch
    ):
        from app.services.tasks import TaskService

        meeting = await ready(db, world, monkeypatch)
        brief, _ = await candidates(db, meeting)
        await service(db).add_tasks(world.ctx, meeting.id, TasksAdd(candidate_ids=[brief.id]))
        await db.commit()
        again = RECORD.model_copy(
            update={
                "tasks": [
                    HeardTask(title="Send the brief", owner="Bob", line=0, on_board=1),
                    HeardTask(title="Book a room", owner="Bob", line=99),
                ]
            }
        )
        second = await self._again(db, world, monkeypatch, meeting, again)

        async def unseen(self, ctx, task_id):
            raise NotFoundError(message="No such task")

        monkeypatch.setattr(TaskService, "get", unseen)
        compared = await service(db).comparison(world.ctx, await reread(db, meeting), second.number)

        assert compared.transcript is None
        assert (compared.decisions, compared.kept_decisions, compared.same_tasks) == ([], 1, 1)
        [brief] = compared.tasks
        assert (brief.change, brief.changed, brief.on_board) == (
            "changed",
            ["assignee", "due"],
            None,
        )

    async def test_a_transcript_version_no_longer_kept_is_not_compared(
        self, db, world, monkeypatch
    ):
        from app.db.models.meeting import MeetingTranscriptVersion
        from app.schemas.meeting import LineCorrection

        meeting = await ready(db, world, monkeypatch)
        await MeetingRecordService(db).correct_line(
            world.ctx, meeting.id, 0, LineCorrection(expected_revision=meeting.revision, text="Hey")
        )
        await db.commit()
        second = await self._again(db, world, monkeypatch, meeting, RECORD)
        await db.execute(
            delete(MeetingTranscriptVersion).where(
                MeetingTranscriptVersion.meeting_id == meeting.id,
                MeetingTranscriptVersion.number == second.transcript_version,
            )
        )

        compared = await service(db).comparison(world.ctx, await reread(db, meeting), second.number)

        assert compared.transcript is None

    async def test_only_another_ready_summary_is_compared(self, db, world, monkeypatch):
        meeting = await held(db, world)
        with pytest.raises(NotFoundError):
            await service(db).comparison(world.ctx, meeting, 1)
        await summarized(db, world, monkeypatch, meeting)
        meeting = await reread(db, meeting)
        pending = await queued(db, world, meeting, created_by=world.ctx.user_id)

        for number in (1, pending.number):
            with pytest.raises(ConflictError):
                await service(db).comparison(world.ctx, await reread(db, meeting), number)

    async def test_a_decision_on_a_line_the_prompt_never_showed_has_none(
        self, db, world, monkeypatch
    ):
        meeting = await held(db, world)
        answer = RECORD.model_copy(
            update={"decisions": [HeardDecision(text="Ship", line=99), HeardDecision(text="Hire")]}
        )

        summary, _ = await summarized(db, world, monkeypatch, meeting, answer)

        assert (summary.decisions, summary.decision_lines) == (["Ship", "Hire"], [None, None])

    async def test_an_edit_keeps_the_line_of_each_decision_it_kept(self, db, world, monkeypatch):
        meeting = await ready(db, world, monkeypatch)

        edit, _ = await service(db).edit(
            world.ctx,
            meeting.id,
            SummaryEdit(
                expected_revision=meeting.revision,
                body="Ours",
                decisions=["Launch on Monday", "Hire a designer"],
            ),
        )

        assert edit.decision_lines == [1, None]


def test_changed_lines_pair_rewordings_and_name_corrected_speakers():
    from types import SimpleNamespace

    from app.services.meetings.comparison import _changed_lines

    def line(seq, speaker, text):
        return SimpleNamespace(seq=seq, speaker=speaker, text=text)

    old = [line(0, "Ann", "Hello"), line(1, "Bob", "Hi there"), line(2, "Ann", "Bye")]
    new = [
        line(0, "Ann", "Hello"),
        line(1, "Bob", "Hi all"),
        line(2, "Cy", "Late"),
        line(3, "Ann", "Bye"),
    ]

    changed = _changed_lines(old, new, {"Bob": "Robert"})

    assert [(c.before_seq, c.before_speaker, c.after_seq, c.after_text) for c in changed] == [
        (1, "Robert", 1, "Hi all"),
        (None, None, 2, "Late"),
    ]


class TestActionItems:
    @pytest.mark.parametrize(
        ("zone", "due"),
        [
            ("Europe/Warsaw", datetime(2026, 12, 20, 12, tzinfo=ZoneInfo("Europe/Warsaw"))),
            ("America/New_York", datetime(2026, 12, 20, 12, tzinfo=ZoneInfo("America/New_York"))),
            ("Not/AZone", datetime(2026, 12, 20, 12, tzinfo=UTC)),
            (None, datetime(2026, 12, 20, 12, tzinfo=UTC)),
        ],
    )
    async def test_a_promised_day_is_that_day_on_the_board_wherever_the_owner_is(
        self, db, world, monkeypatch, zone, due
    ):
        owner = await db.get(User, world.ctx.user_id)
        assert owner is not None
        owner.time_zone = zone
        meeting = await held(db, world)
        await summarized(db, world, monkeypatch, meeting)
        brief, _ = await candidates(db, meeting)

        await service(db).add_tasks(world.ctx, meeting.id, TasksAdd(candidate_ids=[brief.id]))

        from app.services.tasks import TaskService

        task = await TaskService(db).get(world.ctx, brief.task_id)
        assert task.due_at == due

    async def test_an_item_heard_again_in_another_summary_is_the_task_already_on_the_board(
        self, db, world, monkeypatch
    ):
        meeting = await held(db, world)
        await summarized(db, world, monkeypatch, meeting)
        brief, _ = await candidates(db, meeting)
        await service(db).add_tasks(world.ctx, meeting.id, TasksAdd(candidate_ids=[brief.id]))
        await db.commit()
        again = MeetingRecord(
            summary="Again.",
            tasks=[
                HeardTask(title="Send the brief by Friday", owner="Ann", on_board=1),
                HeardTask(title="Send the brief, twice", owner="Ann", on_board=1),
                HeardTask(title="Something it made up", on_board=5),
            ],
        )

        second, assistant = await summarized(
            db, world, monkeypatch, await reread(db, meeting), again
        )

        assert "## Already on the task board" in assistant.prompts[0]
        assert "1. Send the brief (Ann)" in assistant.prompts[0]
        rows = [c for c in await candidates(db, meeting) if c.summary_number == second.number]
        by_title = {row.title: row for row in rows}
        linked = by_title["Send the brief by Friday"]
        assert (linked.state, linked.task_id, linked.task_table_id) == (
            "added",
            brief.task_id,
            brief.task_table_id,
        )
        assert by_title["Send the brief, twice"].state == "proposed"
        assert by_title["Something it made up"].state == "proposed"

    async def test_the_export_says_which_tasks_an_edit_kept_and_from_which_summary(
        self, db, world, monkeypatch
    ):
        from app.services.personal_data import PersonalDataService

        meeting = await held(db, world)
        await summarized(db, world, monkeypatch, meeting)
        brief, _ = await candidates(db, meeting)
        await service(db).add_tasks(world.ctx, meeting.id, TasksAdd(candidate_ids=[brief.id]))
        again = MeetingRecord(
            summary="Again.",
            tasks=[
                HeardTask(title="Send the brief by Friday", owner="Ann", on_board=1),
                HeardTask(title="Book a room"),
            ],
        )
        second, _ = await summarized(db, world, monkeypatch, await reread(db, meeting), again)
        meeting = await reread(db, meeting)
        await MeetingRecordService(db).update(
            world.ctx,
            meeting.id,
            MeetingUpdate(expected_revision=meeting.revision, current_summary=second.number),
        )
        await service(db).edit(
            world.ctx, meeting.id, SummaryEdit(expected_revision=meeting.revision, body="Ours")
        )
        assert world.ctx.user_id is not None

        export = await PersonalDataService(db).export(
            world.ctx.user_id, actor_user_id=world.ctx.user_id
        )

        [row] = export.meetings
        first, assistant_again, edit = row.summaries
        assert row.current_summary == edit.number == 3
        assert (edit.origin, edit.based_on, edit.body) == ("edit", second.number, "Ours")
        assert edit.transcript_version == row.current_version == 1
        kept = {task.title: task.kept_from_summary for task in edit.tasks}
        assert kept == {"Send the brief by Friday": first.number, "Book a room": None}
        assert edit.tasks == assistant_again.tasks
        assert {task.task_id for task in edit.tasks} >= {brief.task_id}
        assert all(task.kept_from_summary is None for task in first.tasks)
        assert (first.decisions, first.decision_lines) == (["Launch on Monday"], [1])
        assert {line.version for line in row.transcript} == {1}
        assert [version.number for version in row.transcript_versions] == [1]

    async def test_adding_items_writes_them_to_the_owners_board_once(self, db, world, monkeypatch):
        meeting = await held(db, world)
        await MeetingRecordService(db).add_participant(
            world.ctx,
            meeting.id,
            ParticipantCreate(name="Ann", email=await email_of(db, world.ctx.user_id)),
        )
        await summarized(db, world, monkeypatch, meeting)
        brief, room = await candidates(db, meeting)

        added = await service(db).add_tasks(
            world.ctx, meeting.id, TasksAdd(candidate_ids=[brief.id, room.id])
        )
        task_id = brief.task_id
        await service(db).add_tasks(world.ctx, meeting.id, TasksAdd(candidate_ids=[brief.id]))

        assert [item.state for item in added] == ["added", "added"]
        assert brief.task_id == task_id
        from app.services.tasks import TaskService

        task = await TaskService(db).get(world.ctx, room.task_id)
        assert task.scope == "private" and task.assignee_user_id == world.ctx.user_id
        assert room.task_table_id == task.table_id
        assert "taken on by Bob" in task.description
        mine = await TaskService(db).get(world.ctx, brief.task_id)
        assert "taken on by" not in mine.description
        assert mine.description.endswith(f"/meetings/{meeting.id}?version=1&line=0")

    async def test_a_colleague_on_a_private_board_is_named_since_the_task_is_the_owners(
        self, db, world, monkeypatch
    ):
        meeting = await held(db, world)
        colleague = await second_member(db, world.ctx)
        await MeetingRecordService(db).add_participant(
            world.ctx,
            meeting.id,
            ParticipantCreate(name="Bob", email=await email_of(db, colleague.user_id)),
        )
        await summarized(db, world, monkeypatch, meeting)
        _, room = await candidates(db, meeting)
        assert room.assignee_user_id == colleague.user_id

        await service(db).add_tasks(world.ctx, meeting.id, TasksAdd(candidate_ids=[room.id]))

        from app.services.tasks import TaskService

        task = await TaskService(db).get(world.ctx, room.task_id)
        assert task.assignee_user_id == world.ctx.user_id
        assert "taken on by Bob" in task.description

    async def test_an_item_of_another_meeting_is_not_found(self, db, world, monkeypatch):
        meeting = await ready(db, world, monkeypatch)

        with pytest.raises(NotFoundError):
            await service(db).add_tasks(
                world.ctx, meeting.id, TasksAdd(candidate_ids=[uuid.uuid4()])
            )

    async def test_dismissing_and_proposing_again(self, db, world, monkeypatch):
        meeting = await ready(db, world, monkeypatch)
        brief, room = await candidates(db, meeting)
        await service(db).add_tasks(world.ctx, meeting.id, TasksAdd(candidate_ids=[brief.id]))

        dismissed = await service(db).decide(
            world.ctx, meeting.id, room.id, CandidateDecision(state="dismissed")
        )
        assert dismissed.state == "dismissed"
        again = await service(db).decide(
            world.ctx, meeting.id, room.id, CandidateDecision(state="proposed")
        )
        assert again.state == "proposed"
        with pytest.raises(ConflictError):
            await service(db).decide(
                world.ctx, meeting.id, brief.id, CandidateDecision(state="dismissed")
            )
        with pytest.raises(NotFoundError):
            await service(db).decide(
                world.ctx, meeting.id, uuid.uuid4(), CandidateDecision(state="dismissed")
            )

    async def test_an_item_is_corrected_before_it_is_added(self, db, world, monkeypatch):
        meeting = await ready(db, world, monkeypatch)
        _, room = await candidates(db, meeting)
        colleague = await stranger(db, world.ctx)
        await MeetingRecordService(db).add_participant(
            world.ctx,
            meeting.id,
            ParticipantCreate(name="Cara", email=await email_of(db, colleague.user_id)),
        )

        cleared = await service(db).decide(
            world.ctx, meeting.id, room.id, CandidateDecision(assignee_name="")
        )
        assert (cleared.state, cleared.assignee_name, cleared.assignee_user_id) == (
            "proposed",
            None,
            None,
        )
        corrected = await service(db).decide(
            world.ctx,
            meeting.id,
            room.id,
            CandidateDecision(
                title="  Book the big room ", assignee_name="cara", due_on=date(2026, 12, 24)
            ),
        )
        [added] = await service(db).add_tasks(
            world.ctx, meeting.id, TasksAdd(candidate_ids=[room.id])
        )

        assert (corrected.title, corrected.assignee_name, corrected.due_on) == (
            "Book the big room",
            "cara",
            date(2026, 12, 24),
        )
        assert corrected.assignee_user_id == colleague.user_id
        assert (added.state, added.title) == ("added", "Book the big room")


class TestSettingsInTheConsole:
    async def test_the_owner_sets_a_meetings_own_and_sees_what_applies(self, db, world):
        meeting = await held(db, world)

        own, effective = await service(db).put_meeting_settings(
            world.ctx, meeting.id, AssistantSettingsWrite(preset="sales", instructions="  Focus  ")
        )

        assert own is not None and (own.preset, own.instructions) == ("sales", "Focus")
        assert effective.preset == "sales" and effective.notify is True
        assert effective.instructions == ["Focus"]
        assert effective.sources == {
            "preset": "meeting",
            "auto_add_tasks": "default",
            "post_to_conversation": "default",
            "notify": "default",
            "remember_decisions": "default",
        }

    async def test_each_setting_says_which_scope_it_comes_from(self, db, world):
        await held(db, world)
        meeting = await held(db, world)
        assert meeting.series_id is not None
        await service(db).put_series_settings(
            world.ctx, meeting.series_id, AssistantSettingsWrite(preset="project", notify=False)
        )
        await service(db).put_meeting_settings(
            world.ctx, meeting.id, AssistantSettingsWrite(preset="sales")
        )

        _, effective = await service(db).meeting_settings(world.ctx, meeting.id)

        assert (effective.preset, effective.notify) == ("sales", False)
        assert (effective.sources["preset"], effective.sources["notify"]) == ("meeting", "series")

    async def test_a_reader_sees_but_does_not_set_a_meetings_settings(self, db, world):
        meeting = await held(db, world)
        reader = await stranger(db, world.ctx)
        await MeetingRecordService(db).share(world.ctx, meeting.id, reader.user_id)

        own, _ = await service(db).meeting_settings(reader, meeting.id)
        assert own is None
        with pytest.raises(AuthorizationError):
            await service(db).put_meeting_settings(reader, meeting.id, AssistantSettingsWrite())

    async def test_a_series_is_set_by_its_member_alone(self, db, world):
        await held(db, world)
        meeting = await held(db, world)
        assert meeting.series_id is not None
        other = await stranger(db, world.ctx)

        row = await service(db).put_series_settings(
            world.ctx, meeting.series_id, AssistantSettingsWrite(auto_add_tasks=True)
        )
        assert (await service(db).series_settings(world.ctx, meeting.series_id)) == row
        with pytest.raises(NotFoundError):
            await service(db).series_settings(other, meeting.series_id)
        with pytest.raises(NotFoundError):
            await service(db).put_series_settings(other, uuid.uuid4(), AssistantSettingsWrite())

    async def test_a_project_is_set_by_those_who_may_edit_it_and_read_by_who_see_it(
        self, db, world
    ):
        other = await stranger(db, world.ctx)
        open_project = await project(
            db, world.ctx.user_id, world.ctx.organization_id, visibility="org"
        )
        private = await project(db, world.ctx.user_id, world.ctx.organization_id)

        row = await service(db).put_project_settings(
            world.ctx, open_project.id, AssistantSettingsWrite(preset="project")
        )
        assert (await service(db).project_settings(other, open_project.id)) == row
        with pytest.raises(AuthorizationError):
            await service(db).put_project_settings(other, open_project.id, AssistantSettingsWrite())
        with pytest.raises(NotFoundError):
            await service(db).project_settings(other, private.id)
