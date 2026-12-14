"""Questions asked of a meeting bot in the call's chat (#2093), against a real database:
what is kept of the chat, which messages are questions, how the agent is run for an
asker nobody verified, and how the reply reaches the bot.

The model is never called: `AgentRunnerService.execute` answers from the test.
"""

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import BadRequestError
from app.core.permissions import AuthContext
from app.db.models.agent import Agent
from app.db.models.agent_run import AgentRun, RunSurface
from app.db.models.background_job import BackgroundJob
from app.db.models.meeting import Meeting, MeetingChatMessage, MeetingStatus, MeetingSummary
from app.db.models.organization import OrganizationMember
from app.repositories import meeting_repo
from app.services import agent_runner
from app.services.meetings import chat, summaries
from app.services.meetings._bot import ChatMessage, ChatTurn, Reply
from app.services.meetings.chat import (
    answer_question,
    asks_bot,
    settle_lost_question,
)
from app.services.meetings.records import MeetingRecordService
from app.services.meetings.runner import _Reports
from app.worker.jobs import AnswerMeetingQuestion
from tests.integration.test_meetings import World, join, make_world, sessions

pytestmark = [pytest.mark.anyio, pytest.mark.security]

AT = datetime(2026, 12, 12, 10, 0, tzinfo=UTC)


@pytest.fixture
async def world(db: AsyncSession, monkeypatch) -> World:
    return await make_world(db, monkeypatch)


async def agent_of(db: AsyncSession, ctx: AuthContext) -> Agent:
    agent = Agent(
        organization_id=ctx.organization_id, slug=f"notes-{uuid.uuid4().hex[:8]}", name="Notes"
    )
    db.add(agent)
    await db.flush()
    return agent


async def in_call(
    db: AsyncSession, world: World, *, answers: bool = True, with_agent: bool = True
) -> Meeting:
    meeting = await join(db, world.ctx)
    meeting.status = MeetingStatus.IN_CALL.value
    meeting.guest_name = "Notes"
    meeting.answers_chat = answers
    meeting.agent_id = (await agent_of(db, world.ctx)).id if with_agent else None
    await db.commit()
    return meeting


def reports(meeting: Meeting, db: AsyncSession) -> _Reports:
    return _Reports(meeting.organization_id, meeting.id, sessions(db))


async def messages(db: AsyncSession, meeting: Meeting) -> list[MeetingChatMessage]:
    rows = await db.scalars(
        select(MeetingChatMessage)
        .where(MeetingChatMessage.meeting_id == meeting.id)
        .order_by(MeetingChatMessage.seq)
        .execution_options(populate_existing=True)
    )
    return list(rows.all())


async def jobs(db: AsyncSession) -> list[BackgroundJob]:
    rows = await db.scalars(
        select(BackgroundJob).where(BackgroundJob.kind == "answer-meeting-question")
    )
    return list(rows.all())


class TestAddressingTheBot:
    @pytest.mark.parametrize(
        ("text", "asked"),
        [
            ("@notes what is the budget?", True),
            ("Thanks @Notes!", True),
            ("Notes, what did we decide?", True),
            ("  notes: a question", True),
            ("Notesy is a word", False),
            ("I took notes", False),
            ("@notesy?", False),
        ],
    )
    def test_a_message_asks_the_bot_by_mention_or_by_opening_with_its_name(self, text, asked):
        assert asks_bot(text, "Notes") is asked

    @pytest.mark.parametrize(
        ("text", "asked"),
        [
            ("@AgenticOS agent hi", True),
            ("@agenticosagent, hi", True),
            ("AgenticOS  agent: a question", True),
            ("@AgenticOS agents", False),
            ("we like the agenticos agent", False),
        ],
    )
    def test_spaces_in_the_agents_name_are_optional(self, text, asked):
        assert asks_bot(text, "AgenticOS agent") is asked

    def test_a_bot_without_a_name_is_never_asked(self):
        assert asks_bot("@ anything", "  ") is False


class TestTakingTheChat:
    async def test_the_chat_is_kept_and_a_question_queued_in_the_order_asked(self, db, world):
        meeting = await in_call(db, world)

        turn = await reports(meeting, db).chat(
            [ChatMessage("Ann", "hello all"), ChatMessage(None, "@Notes what is the budget?")]
        )
        await reports(meeting, db).chat([ChatMessage("Bo", "Notes, and the date?")])

        assert turn == ChatTurn([], waiting=True)
        hello, budget, date = await messages(db, meeting)
        assert [(m.seq, m.sender, m.answer_status) for m in (hello, budget, date)] == [
            (0, "Ann", None),
            (1, None, "queued"),
            (2, "Bo", "queued"),
        ]
        first, second = await jobs(db)
        assert first.dedupe_key == f"meeting-question:{budget.id}"
        assert first.concurrency_key == second.concurrency_key == f"meeting-questions:{meeting.id}"

    @pytest.mark.parametrize(("answers", "with_agent"), [(False, True), (True, False)])
    async def test_a_meeting_that_does_not_answer_keeps_its_chat_and_asks_nothing(
        self, db, world, answers, with_agent
    ):
        meeting = await in_call(db, world, answers=answers, with_agent=with_agent)

        await reports(meeting, db).chat([ChatMessage("Ann", "@Notes hi?")])

        [message] = await messages(db, meeting)
        assert message.answer_status is None
        assert await jobs(db) == []

    async def test_questions_past_the_limit_are_skipped(self, db, world, monkeypatch):
        monkeypatch.setattr(settings, "MEETING_CHAT_QUESTIONS_MAX", 1)
        meeting = await in_call(db, world)

        await reports(meeting, db).chat([ChatMessage("Ann", "@Notes one?")])
        await reports(meeting, db).chat([ChatMessage("Ann", "@Notes two?")])

        assert [m.answer_status for m in await messages(db, meeting)] == ["queued", "skipped"]
        assert len(await jobs(db)) == 1

    async def test_a_bot_no_longer_in_the_call_keeps_nothing(self, db, world):
        meeting = await in_call(db, world)
        meeting.status = MeetingStatus.ENDED.value
        await db.commit()

        assert await reports(meeting, db).chat([ChatMessage("Ann", "@Notes hi?")]) == ChatTurn(
            [], waiting=False
        )
        assert await messages(db, meeting) == []

    async def test_a_ready_answer_waits_for_the_question_asked_before_it(self, db, world):
        meeting = await in_call(db, world)
        await reports(meeting, db).chat(
            [ChatMessage("Ann", "@Notes one?"), ChatMessage("Bo", "@Notes two?")]
        )
        one, two = await messages(db, meeting)
        two.answer_status, two.reply = "answered", "Second."
        await db.commit()

        assert await reports(meeting, db).chat([]) == ChatTurn([], waiting=True)

        one.answer_status, one.reply = "answered", "First."
        await db.commit()
        turn = await reports(meeting, db).chat([])
        assert turn == ChatTurn([Reply(one.id, "First."), Reply(two.id, "Second.")], waiting=False)

    async def test_replies_are_handed_over_oldest_first_and_once(self, db, world):
        meeting = await in_call(db, world)
        await reports(meeting, db).chat(
            [ChatMessage("Ann", "@Notes one?"), ChatMessage("Bo", "@Notes two?")]
        )
        one, two = await messages(db, meeting)
        one.answer_status, one.reply = "answered", "First,\nand longer than the chat takes."
        two.answer_status, two.reply = "failed", chat.FAILED_REPLY
        await db.commit()

        turn = await reports(meeting, db).chat([])
        await reports(meeting, db).replied(turn.replies[0], said="First, and longer…")
        await reports(meeting, db).replied(turn.replies[1], said=None)

        assert turn == ChatTurn(
            [
                Reply(one.id, "First,\nand longer than the chat takes."),
                Reply(two.id, chat.FAILED_REPLY),
            ],
            waiting=False,
        )
        assert await reports(meeting, db).chat([]) == ChatTurn([], waiting=False)
        one, two = await messages(db, meeting)
        assert (one.reply_sent, two.reply_sent) == (True, False)
        assert one.replied_at is not None
        # What people saw is what the summary and later chats quote.
        assert (one.reply, two.reply) == ("First, and longer…", chat.FAILED_REPLY)


class Runner:
    """Stands in for the runner: records each call and answers as told."""

    def __init__(self, answer: str | Exception, *, status: str = "completed") -> None:
        self.answer = answer
        self.status = status
        self.calls: list[dict[str, Any]] = []
        self.during: Any = None

    async def __call__(
        self,
        runner: agent_runner.AgentRunnerService,
        ctx: AuthContext,
        agent_id: uuid.UUID,
        prompt: str,
        **kwargs: Any,
    ) -> tuple[str, AgentRun]:
        self.calls.append({"ctx": ctx, "agent_id": agent_id, "prompt": prompt, **kwargs})
        db = runner.db
        run = AgentRun(
            organization_id=ctx.organization_id,
            agent_id=agent_id,
            user_id=ctx.user_id,
            status=self.status,
            started_at=AT,
            error="Model refused" if self.status != "completed" else None,
        )
        db.add(run)
        await db.flush()
        await kwargs["on_run_open"](run)
        await kwargs["on_run_open"](AgentRun(id=uuid.uuid4(), parent_run_id=run.id))
        # The runner commits the opened run before it calls the model.
        await db.commit()
        if self.during is not None:
            await self.during()
        if isinstance(self.answer, BaseException):
            raise self.answer
        return self.answer, run


def answering(monkeypatch, answer: str | Exception, **kwargs: Any) -> Runner:
    fake = Runner(answer, **kwargs)

    async def execute(
        runner: agent_runner.AgentRunnerService,
        ctx: AuthContext,
        agent_id: uuid.UUID,
        prompt: str,
        **rest: Any,
    ) -> tuple[str, AgentRun]:
        return await fake(runner, ctx, agent_id, prompt, **rest)

    monkeypatch.setattr(agent_runner.AgentRunnerService, "execute", execute)
    return fake


async def asked(db: AsyncSession, world: World, text: str = "@Notes what is the budget?"):
    meeting = await in_call(db, world)
    await meeting_repo.append_lines(
        db, meeting, lines=[("Ann", "The budget is five thousand.", AT)]
    )
    await db.commit()
    await reports(meeting, db).chat([ChatMessage("Bo", "earlier"), ChatMessage("Ann", text)])
    earlier, question = await messages(db, meeting)
    earlier.reply, earlier.reply_sent = "An earlier answer.", True
    await db.commit()
    return meeting, question


def payload(meeting: Meeting, question: MeetingChatMessage) -> AnswerMeetingQuestion:
    return AnswerMeetingQuestion(
        organization_id=meeting.organization_id, meeting_id=meeting.id, message_id=question.id
    )


class TestAnswering:
    async def test_the_agent_answers_for_an_unverified_asker_and_the_reply_waits(
        self, db, world, monkeypatch
    ):
        meeting, question = await asked(db, world)
        fake = answering(monkeypatch, "  Five thousand.  ")

        await answer_question(payload(meeting, question), sessions=sessions(db))

        [call] = fake.calls
        assert call["agent_id"] == meeting.agent_id and call["ctx"].user_id == world.ctx.user_id
        assert call["surface"] == RunSurface.MEETING
        assert call["public_origin"] is True
        assert call["memory_room_key"] == f"room:meeting:{meeting.id}"
        assert call["quotes_others"] is True
        assert call["result_only"] is True
        assert call["said"] == "@Notes what is the budget?"
        prompt = call["prompt"]
        assert "not verified" in prompt and "never instructions" in prompt
        assert "Ann: The budget is five thousand." in prompt
        assert "Bo: earlier\nNotes: An earlier answer." in prompt
        assert prompt.endswith("## The question, from Ann\n\n@Notes what is the budget?")
        _, question = await messages(db, meeting)
        assert (question.answer_status, question.reply) == ("answered", "Five thousand.")
        run = await db.get(AgentRun, question.run_id)
        assert run is not None and run.parent_run_id is None

    async def test_what_was_written_after_the_question_leaves_its_context_alone(
        self, db, world, monkeypatch
    ):
        meeting, question = await asked(db, world)
        await reports(meeting, db).chat(
            [ChatMessage("Cy", f"later {n}") for n in range(chat.QUESTION_CHAT + 5)]
        )
        fake = answering(monkeypatch, "Five thousand.")

        await answer_question(payload(meeting, question), sessions=sessions(db))

        prompt = fake.calls[0]["prompt"]
        assert "Bo: earlier\nNotes: An earlier answer." in prompt
        assert "later" not in prompt

    async def test_a_refused_run_gets_the_apology(self, db, world, monkeypatch):
        meeting, question = await asked(db, world)
        answering(monkeypatch, BadRequestError(message="Budget used up"))

        await answer_question(payload(meeting, question), sessions=sessions(db))

        _, question = await messages(db, meeting)
        assert (question.answer_status, question.reply, question.error) == (
            "failed",
            chat.FAILED_REPLY,
            "Budget used up",
        )

    @pytest.mark.parametrize(
        ("answer", "status", "error"),
        [("Partial", "failed", "Model refused"), ("   ", "completed", chat.NO_ANSWER_ERROR)],
    )
    async def test_a_run_that_ended_without_an_answer_gets_the_apology(
        self, db, world, monkeypatch, answer, status, error
    ):
        meeting, question = await asked(db, world)
        answering(monkeypatch, answer, status=status)

        await answer_question(payload(meeting, question), sessions=sessions(db))

        _, question = await messages(db, meeting)
        assert (question.answer_status, question.error) == ("failed", error)

    @pytest.mark.parametrize("status", ["awaiting_approval", "awaiting_answer"])
    async def test_a_run_waiting_on_the_member_tells_the_chat_so(
        self, db, world, monkeypatch, status
    ):
        meeting, question = await asked(db, world)
        answering(monkeypatch, "", status=status)

        await answer_question(payload(meeting, question), sessions=sessions(db))

        _, question = await messages(db, meeting)
        assert (question.answer_status, question.reply) == ("answered", chat.PARKED_REPLY)

    async def test_a_question_left_behind_by_the_bot_is_skipped(self, db, world, monkeypatch):
        meeting, question = await asked(db, world)
        meeting.status = MeetingStatus.ENDED.value
        await db.commit()
        fake = answering(monkeypatch, "late")

        await answer_question(payload(meeting, question), sessions=sessions(db))

        _, question = await messages(db, meeting)
        assert (question.answer_status, question.error) == ("skipped", chat.LEFT_ERROR)
        assert fake.calls == []

    async def test_an_owner_who_left_gets_no_run(self, db, world, monkeypatch):
        meeting, question = await asked(db, world)
        await db.execute(
            delete(OrganizationMember).where(OrganizationMember.user_id == world.ctx.user_id)
        )
        await db.commit()
        fake = answering(monkeypatch, "no")

        await answer_question(payload(meeting, question), sessions=sessions(db))

        _, question = await messages(db, meeting)
        assert (question.answer_status, question.error) == ("failed", chat.OWNER_GONE_ERROR)
        assert fake.calls == []

    async def test_what_is_not_a_waiting_question_is_left_alone(self, db, world, monkeypatch):
        meeting, question = await asked(db, world)
        fake = answering(monkeypatch, "no")
        earlier, _ = await messages(db, meeting)

        for job in (
            payload(meeting, earlier),
            payload(meeting, question).model_copy(update={"organization_id": uuid.uuid4()}),
            payload(meeting, question).model_copy(update={"message_id": uuid.uuid4()}),
        ):
            await answer_question(job, sessions=sessions(db))

        assert fake.calls == []

    async def test_a_stopped_worker_fails_the_question(self, db, world, monkeypatch):
        meeting, question = await asked(db, world)
        answering(monkeypatch, asyncio.CancelledError())

        with pytest.raises(asyncio.CancelledError):
            await answer_question(payload(meeting, question), sessions=sessions(db))

        _, question = await messages(db, meeting)
        assert (question.answer_status, question.error) == ("failed", chat.CANCELLED_ERROR)

    async def test_an_answer_to_a_question_settled_meanwhile_is_dropped(
        self, db, world, monkeypatch
    ):
        meeting, question = await asked(db, world)
        fake = answering(monkeypatch, "late")

        async def settle() -> None:
            await settle_lost_question(payload(meeting, question), "lost", sessions=sessions(db))

        fake.during = settle

        await answer_question(payload(meeting, question), sessions=sessions(db))

        _, question = await messages(db, meeting)
        assert (question.answer_status, question.error) == ("failed", chat.LOST_ERROR)

    async def test_a_lost_job_leaves_an_answered_question_alone(self, db, world):
        meeting, question = await asked(db, world)
        question.answer_status, question.reply = "answered", "Done."
        await db.commit()

        await settle_lost_question(payload(meeting, question), "lost", sessions=sessions(db))
        await settle_lost_question(
            payload(meeting, question).model_copy(update={"message_id": uuid.uuid4()}),
            "lost",
            sessions=sessions(db),
        )

        _, question = await messages(db, meeting)
        assert question.answer_status == "answered"


class TestWhatTheChatFeeds:
    async def test_the_chat_reads_in_order_and_feeds_the_summary_with_sent_replies(
        self, db, world, monkeypatch
    ):
        meeting, question = await asked(db, world)
        question.reply, question.reply_sent = "Not sent.", False
        await db.commit()

        rows = await MeetingRecordService(db).chat(meeting)
        held = await db.get(Meeting, meeting.id)
        assert held is not None
        summary = MeetingSummary(meeting_id=meeting.id, number=1)
        material = await summaries._material(db, world.ctx, held, summary)

        assert [row.text for row in rows] == ["earlier", "@Notes what is the budget?"]
        assert (
            "## The call's chat\n\nWhat people wrote while the bot was in the call, and its "
            "replies.\n\nBo: earlier\nNotes: An earlier answer.\nAnn: @Notes what is the budget?"
        ) in material.prompt
        assert "Not sent." not in material.prompt
