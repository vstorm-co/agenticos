"""What a watch's checks leave in the run history, and the agents watches keep in use."""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.watch_sources import REPORTING_TOOL, reported_item
from app.core.exceptions import ConflictError
from app.core.permissions import AuthContext
from app.db.models.agent import STARTER_SLUG, Agent
from app.db.models.agent_run import AgentRun, RunStatus
from app.db.models.conversation import Conversation, Message
from app.db.models.notification import Notification
from app.db.models.organization import Organization
from app.db.models.outcome import Outcome, OutcomeStatus
from app.db.models.suggestion import Suggestion
from app.db.models.user import User
from app.db.models.watch import Watch
from app.repositories import agent_run_repo
from app.repositories.agent_run import RunFilters
from app.schemas.routine_notifications import RoutineFinding
from app.services.agent_runner import AgentRunnerService
from app.services.conversation import ConversationService
from app.services.proactive._watch import WatchLook
from app.services.routine_delivery import RoutineFindingService
from app.services.stats import StatsService
from app.services.transcript import RecordedToolCall
from app.services.watches import WatchService
from tests.integration.test_routine_incidents import World, make_watch
from tests.integration.test_routine_incidents import world as world

pytestmark = pytest.mark.anyio


async def _check(
    db: AsyncSession, world: World, watch: Watch, *, revision: str | None = None
) -> AgentRun:
    """One look through a source that holds `revision` of an item, or nothing to report."""
    ran: list[AgentRun] = []

    async def read(
        _runner: AgentRunnerService, ctx: AuthContext, agent_id: uuid.UUID, *_: object, **asked
    ) -> tuple[str, AgentRun]:
        run = await agent_run_repo.create_run(
            db,
            organization_id=ctx.organization_id,
            agent_id=agent_id,
            agent_version_id=world.version.id,
            user_id=ctx.user_id,
            conversation_id=None,
            surface=asked["surface"].value,
            model_label="test",
            started_at=datetime.now(UTC),
            routine_kind=ctx.routine_kind or "",
            routine_origin_id=ctx.routine_id,
        )
        if revision is not None:
            await RoutineFindingService(db).publish(
                run=run,
                user_id=world.user.id,
                origin_id=watch.id,
                origin_kind="watch",
                item=RoutineFinding(
                    key="pull/7", revision=revision, title="Review", content="Waits for you"
                ),
            )
        run.status, run.ended_at = RunStatus.COMPLETED.value, datetime.now(UTC)
        await db.flush()
        asked["watch_receipt"].completed_calls = 1
        asked["watch_receipt"].check = AsyncMock()
        ran.append(run)
        return "Checked.", run

    with patch.object(AgentRunnerService, "execute", new=read):
        await WatchLook(db).look(watch.id)
    (run,) = ran
    return run


async def test_a_check_stays_listed_for_what_it_found_whatever_a_later_one_makes_of_it(
    db: AsyncSession, world: World
) -> None:
    """The finding moves to the check that updates it, and the one that made it did find it."""
    watch = await make_watch(db, world)
    found = await _check(db, world, watch, revision="1")
    updated = await _check(db, world, watch, revision="2")
    unchanged = await _check(db, world, watch, revision="2")
    empty = await _check(db, world, watch)

    listed = {
        shown: {
            run.id
            for run in (
                await agent_run_repo.list_runs(
                    db,
                    organization_id=world.org.id,
                    filters=RunFilters(include_background=shown),
                    limit=10,
                )
            )[0]
        }
        for shown in (True, False)
    }

    assert await db.scalar(select(Outcome.source_run_id)) == updated.id
    assert listed == {
        True: {run.id for run in (found, updated, unchanged, empty)},
        False: {found.id, updated.id},
    }


async def _agent(db: AsyncSession, org: Organization, world: World, slug: str) -> Agent:
    agent = Agent(organization_id=org.id, owner_user_id=world.user.id, name=slug, slug=slug)
    db.add(agent)
    await db.flush()
    return agent


async def test_agents_somebody_watches_with_and_the_starter_are_on_duty(
    db: AsyncSession, world: World
) -> None:
    elsewhere = Organization(
        name="Globex", slug=f"globex-{uuid.uuid4()}", created_by_user_id=world.user.id
    )
    db.add(elsewhere)
    await db.flush()
    starter, until_tomorrow, ended, paused, deleted, _unwatched = [
        await _agent(db, world.org, world, slug)
        for slug in (STARTER_SLUG, "until-tomorrow", "ended", "paused", "deleted", "unwatched")
    ]
    foreign = await _agent(db, elsewhere, world, STARTER_SLUG)
    watch, now = await make_watch(db, world), datetime.now(UTC)
    for agent, fields in (
        (world.agent, {}),
        (until_tomorrow, {"ends_at": now + timedelta(days=1)}),
        (ended, {"ends_at": now - timedelta(days=1)}),
        (paused, {"is_active": False}),
        (deleted, {"agent_id": None}),
        (foreign, {}),
    ):
        db.add(
            Watch(
                organization_id=agent.organization_id,
                user_id=world.user.id,
                connection_id=watch.connection_id,
                approved_sources=watch.approved_sources,
                title="Reviews",
                instructions="Look for reviews",
                interval_minutes=60,
                next_run_at=now,
                **{"agent_id": agent.id, **fields},
            )
        )
    await db.flush()

    everybody = await StatsService(db).usage(world.ctx)
    mine = await StatsService(db).usage(world.ctx, scope="own")
    world.org.proactive_watches_enabled = False
    await db.flush()
    switched_off = await StatsService(db).usage(world.ctx)

    assert everybody.agents_on_duty == sorted([world.agent.id, starter.id, until_tomorrow.id])
    assert mine.agents_on_duty is None
    assert switched_off.agents_on_duty == [starter.id]


@dataclass
class Mailbox:
    """A watched mailbox whose every named thread the agent reports, 25 messages a check."""

    db: AsyncSession
    world: World
    watch: Watch
    threads: list[str] = field(default_factory=list)
    """The thread of each message in order; an empty one holds nothing to report."""
    down: bool = False
    """The platform fails to store what is reported to it."""

    async def _report(self, run: AgentRun, uid: int, thread: str) -> None:
        if self.down:
            raise ConnectionError
        async with self.db.begin_nested():
            await RoutineFindingService(self.db).publish(
                run=run,
                user_id=self.world.user.id,
                origin_id=self.watch.id,
                origin_kind="watch",
                item=RoutineFinding(
                    key=thread, revision=str(uid), title=thread, content=f"Message {uid}"
                ),
                notify=False,
                max_findings=8,
            )

    async def check(self) -> None:
        async def read(
            _runner: AgentRunnerService, ctx: AuthContext, agent_id: uuid.UUID, *_: object, **asked
        ) -> tuple[str, AgentRun]:
            run = await agent_run_repo.create_run(
                self.db,
                organization_id=ctx.organization_id,
                agent_id=agent_id,
                agent_version_id=self.world.version.id,
                user_id=ctx.user_id,
                conversation_id=None,
                surface=asked["surface"].value,
                model_label="test",
                started_at=datetime.now(UTC),
                routine_kind=ctx.routine_kind or "",
                routine_origin_id=ctx.routine_id,
            )
            receipt, last = asked["watch_receipt"], self.watch.integration_cursor["last_uid"]
            batch = list(enumerate(self.threads, start=1))[last : last + 25]
            for uid, thread in batch:
                if not thread:
                    continue
                arguments = {"finding": {"key": thread, "revision": str(uid)}}
                asked["tool_calls"].append(
                    RecordedToolCall(
                        tool_call_id=str(uid), tool_name=REPORTING_TOOL, args=arguments
                    )
                )
                try:
                    await self._report(run, uid, thread)
                except ConflictError:
                    continue
                except ConnectionError:
                    receipt.failed_reports.add(str(uid))
                    continue
                receipt.answered_reports.add(reported_item(arguments))
            run.status, run.ended_at = RunStatus.COMPLETED.value, datetime.now(UTC)
            await self.db.flush()
            receipt.completed_calls, receipt.check = 1, AsyncMock()
            receipt.integration_cursor = {"last_uid": batch[-1][0] if batch else last}
            return "Checked.", run

        with patch.object(AgentRunnerService, "execute", new=read):
            await WatchLook(self.db).look(self.watch.id)

    async def chat_of(self, thread: str) -> Conversation:
        finding = await self.db.scalar(
            select(Suggestion).where(
                Suggestion.watch_id == self.watch.id, Suggestion.title == thread
            )
        )
        assert finding is not None
        chat = await self.db.get(Conversation, uuid.UUID(finding.payload["conversation_id"]))
        assert chat is not None
        return chat

    async def said_in(self, chat: Conversation) -> list[str]:
        said = select(Message.content).where(Message.conversation_id == chat.id)
        return [content.splitlines()[-1] for content in await self.db.scalars(said)]

    async def lost(self) -> list[Notification]:
        """The notices of a finding that could not be saved which the owner still sees."""
        notes = await self.db.scalars(
            select(Notification).where(
                Notification.recipient_user_id == self.world.user.id,
                Notification.dismissed_at.is_(None),
            )
        )
        return [
            note
            for note in notes
            if (note.render_context or {}).get("routine_detail") == "finding_not_saved"
        ]


@pytest.fixture
async def mailbox(db: AsyncSession, world: World) -> Mailbox:
    watch = await make_watch(db, world)
    watch.integration_cursor = {"last_uid": 0}
    await db.flush()
    return Mailbox(db, world, watch)


async def _give_away(db: AsyncSession, chat: Conversation) -> None:
    """The finding's chat is no longer its owner's, so nothing more is stored in it."""
    other = User(email=f"{uuid.uuid4()}@example.com", hashed_password="x")
    db.add(other)
    await db.flush()
    chat.user_id = other.id
    await db.flush()


async def test_a_reply_in_a_thread_whose_chat_was_archived_opens_a_new_chat(
    db: AsyncSession, world: World, mailbox: Mailbox
) -> None:
    mailbox.threads = ["invoice-7"]
    await mailbox.check()
    archived = await mailbox.chat_of("invoice-7")
    await ConversationService(db).archive_conversation(
        archived.id, organization_id=world.org.id, user_id=world.user.id
    )

    mailbox.threads.append("invoice-7")
    await mailbox.check()

    chat = await mailbox.chat_of("invoice-7")
    assert chat.id != archived.id
    assert (chat.user_id, chat.is_archived) == (world.user.id, False)
    assert await mailbox.said_in(chat) == ["Message 2"]
    assert await mailbox.said_in(archived) == ["Message 1"]
    assert archived.is_archived
    case = (await db.scalars(select(Outcome).where(Outcome.kind == "finding"))).one()
    assert (case.source_conversation_id, case.status) == (chat.id, OutcomeStatus.OPEN.value)
    assert mailbox.watch.integration_cursor == {"last_uid": 2}
    assert await mailbox.lost() == []

    mailbox.threads.append("invoice-7")
    await mailbox.check()
    assert (await mailbox.chat_of("invoice-7")).id == chat.id


async def test_a_finding_refused_twice_does_not_hide_the_messages_after_it(
    db: AsyncSession, mailbox: Mailbox
) -> None:
    mailbox.threads = ["invoice-7"]
    await mailbox.check()
    await _give_away(db, await mailbox.chat_of("invoice-7"))

    mailbox.threads += ["invoice-7", *[""] * 29, "invoice-8"]
    await mailbox.check()
    assert mailbox.watch.integration_cursor["last_uid"] == 1
    assert await mailbox.lost() == []

    await mailbox.check()
    assert mailbox.watch.integration_cursor == {"last_uid": 26}
    (note,) = await mailbox.lost()
    assert note.summary == (
        "Reviews needs attention: It found something but could not save it. "
        "Check its source yourself."
    )

    await mailbox.check()
    assert await mailbox.said_in(await mailbox.chat_of("invoice-8")) == ["Message 32"]
    assert [kept.id for kept in await mailbox.lost()] == [note.id]


async def test_a_refused_finding_is_told_of_when_another_of_the_same_check_was_saved(
    db: AsyncSession, mailbox: Mailbox
) -> None:
    mailbox.threads = ["invoice-7"]
    await mailbox.check()
    await _give_away(db, await mailbox.chat_of("invoice-7"))

    mailbox.threads += ["invoice-7", "invoice-8"]
    await mailbox.check()
    assert await mailbox.lost() == []
    await mailbox.check()
    assert len(await mailbox.lost()) == 1
    assert mailbox.watch.integration_cursor == {"last_uid": 3}
    assert await mailbox.said_in(await mailbox.chat_of("invoice-8")) == ["Message 3"]


async def test_a_finding_over_the_limit_of_one_check_is_saved_by_the_next(
    mailbox: Mailbox,
) -> None:
    mailbox.threads = [f"invoice-{number}" for number in range(9)]
    await mailbox.check()
    assert mailbox.watch.integration_cursor["last_uid"] == 0

    await mailbox.check()
    for uid, thread in enumerate(mailbox.threads, start=1):
        assert await mailbox.said_in(await mailbox.chat_of(thread)) == [f"Message {uid}"]
    assert mailbox.watch.integration_cursor == {"last_uid": 9}
    assert await mailbox.lost() == []


async def test_a_passing_failure_to_save_a_finding_is_made_up_at_the_next_check(
    mailbox: Mailbox,
) -> None:
    mailbox.threads, mailbox.down = ["invoice-7"], True
    await mailbox.check()
    assert mailbox.watch.integration_cursor["last_uid"] == 0

    mailbox.down = False
    await mailbox.check()
    assert await mailbox.said_in(await mailbox.chat_of("invoice-7")) == ["Message 1"]
    assert mailbox.watch.integration_cursor == {"last_uid": 1}
    assert await mailbox.lost() == []


async def test_a_deleted_watch_takes_its_notice_of_a_lost_finding_with_it(
    db: AsyncSession, world: World, mailbox: Mailbox
) -> None:
    mailbox.threads = ["invoice-7"]
    await mailbox.check()
    await _give_away(db, await mailbox.chat_of("invoice-7"))
    mailbox.threads.append("invoice-7")
    await mailbox.check()
    await mailbox.check()
    assert len(await mailbox.lost()) == 1

    await WatchService(db).delete(world.ctx, mailbox.watch.id)
    assert await mailbox.lost() == []
