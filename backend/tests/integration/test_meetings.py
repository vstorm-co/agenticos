"""Meeting bots against real rows: who may send one, read it and stop it, and how it ends (#2093).

Every report the bot makes is a `WHERE status IN (active)` on its own row, and the
sweep closes a row only when its heartbeat is still old when it gets there; a
mocked session cannot show either. The browser is a fake: what is under test is
what lands in the database.
"""

import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import anyio
import pytest
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agents.browser_sign_ins import SignIn
from app.agents.spec import AgentSpec, CapabilityBindingSpec
from app.core.config import settings
from app.core.exceptions import (
    AuthorizationError,
    BadRequestError,
    ConflictError,
    NotFoundError,
)
from app.core.permissions import AuthContext
from app.db.models.agent import Agent, AgentVersion
from app.db.models.background_job import BackgroundJob
from app.db.models.meeting import (
    Meeting,
    MeetingAttachment,
    MeetingCalendarJoin,
    MeetingCalendarSettings,
    MeetingChatMessage,
    MeetingCorrection,
    MeetingLeaveReason,
    MeetingParticipant,
    MeetingShare,
    MeetingStatus,
    MeetingSummary,
    MeetingTaskCandidate,
    MeetingTranscriptLine,
    MeetingTranscriptVersion,
)
from app.db.models.organization import OrganizationMember
from app.db.models.sandbox_connection import SandboxConnection
from app.db.models.user import User
from app.repositories import meeting_repo
from app.schemas.meeting import GoogleMeetConfig
from app.services import browser_sign_in
from app.services.meetings import MeetingService, reap, run_meeting, runner
from app.services.meetings._bot import NO_CHAT_NOTICE_ERROR, BotOutcome, CaptionLine
from app.services.meetings._browser import OpenedPage, SandboxTarget
from app.services.sandbox_connection import ResolvedConnection, SandboxConnectionService
from app.worker.jobs import RunMeetingBot
from tests.integration.workflow_run_support import seed_member
from tests.meeting_fakes import FakePage

pytestmark = [pytest.mark.anyio, pytest.mark.security]

LINK = "https://meet.google.com/abc-defg-hij"
TEAMS_LINK = "https://teams.live.com/meet/9876543210?p=passcode"


def sessions(db: AsyncSession) -> runner.SessionFactory:
    factory = async_sessionmaker(db.bind, expire_on_commit=False)

    @asynccontextmanager
    async def open_session() -> AsyncGenerator[AsyncSession]:
        async with factory() as session:
            yield session
            await session.commit()

    return open_session


@dataclass
class World:
    ctx: AuthContext
    connection: SandboxConnection
    resolved: list[uuid.UUID | None] = field(default_factory=list)


@pytest.fixture
async def world(db: AsyncSession, monkeypatch) -> World:
    return await make_world(db, monkeypatch)


async def make_world(db: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> World:
    """A member with a sandboxd connection, whose resolution is recorded rather than checked."""
    monkeypatch.setattr(settings, "BROWSER_SANDBOX_ENABLED", True)
    monkeypatch.setattr(settings, "MEETINGS_MAX_ACTIVE_PER_ORG", 2)
    monkeypatch.setattr(settings, "MEETINGS_MAX_ACTIVE", 10)
    monkeypatch.setattr(settings, "MEETING_BOT_MAX_MINUTES", 240)
    user, org = await seed_member(db, role="member")
    connection = SandboxConnection(
        id=uuid.uuid4(),
        organization_id=org.id,
        name="sandboxd",
        kind="docker",
        base_url="http://sandboxd:8080",
    )
    db.add(connection)
    await db.flush()
    state = World(AuthContext(user_id=user.id, organization_id=org.id, role="member"), connection)

    async def resolve(self, ctx, connection_id, *, ensure_default=True):
        state.resolved.append(connection_id)
        row = await db.get(SandboxConnection, connection_id or state.connection.id)
        if row is None or row.organization_id != ctx.organization_id:
            raise BadRequestError(message="No sandbox connection")
        return ResolvedConnection(row=row, token="sandbox-token")

    monkeypatch.setattr(SandboxConnectionService, "resolve", resolve)
    return state


async def join(
    db: AsyncSession, ctx: AuthContext, *, url: str = LINK, key: uuid.UUID | None = None, **kwargs
) -> Meeting:
    return await MeetingService(db).join(
        ctx,
        url=url,
        config=kwargs.pop("config", GoogleMeetConfig(max_duration_minutes=60)),
        request_key=key or uuid.uuid4(),
        agent_id=kwargs.pop("agent_id", None),
        conversation_id=kwargs.pop("conversation_id", None),
        run_id=None,
        signed_in=kwargs.pop("signed_in", False),
        **kwargs,
    )


async def second_member(db: AsyncSession, ctx: AuthContext) -> AuthContext:
    other, _ = await seed_member(db)
    db.add(
        OrganizationMember(
            id=uuid.uuid4(), organization_id=ctx.organization_id, user_id=other.id, role="member"
        )
    )
    await db.flush()
    return AuthContext(user_id=other.id, organization_id=ctx.organization_id, role="member")


async def an_agent(db: AsyncSession, ctx: AuthContext, name: str = "Sales assistant") -> Agent:
    agent = Agent(
        organization_id=ctx.organization_id,
        slug=f"sales-{uuid.uuid4().hex[:8]}",
        name=name,
        avatar_color=3,
    )
    db.add(agent)
    await db.flush()
    return agent


async def published_agent(
    db: AsyncSession, ctx: AuthContext, *, config: dict | None = None
) -> Agent:
    """An agent everyone in the organization may run, published with this meeting configuration."""
    bindings = [] if config is None else [CapabilityBindingSpec(id="google_meet", config=config)]
    spec = AgentSpec(name="Sales notes", capabilities=bindings)
    agent = Agent(
        organization_id=ctx.organization_id,
        slug=f"sales-{uuid.uuid4().hex[:8]}",
        name="Sales notes",
        draft_spec=spec.model_dump(mode="json"),
        visibility="org",
    )
    db.add(agent)
    await db.flush()
    version = AgentVersion(
        agent_id=agent.id,
        organization_id=agent.organization_id,
        version=1,
        spec=spec.model_dump(mode="json"),
    )
    db.add(version)
    await db.flush()
    agent.current_version_id = version.id
    await db.flush()
    return agent


class TestSendingFromTheConsole:
    async def test_the_picked_agent_sends_the_bot_as_its_published_version_says(self, db, world):
        agent = await published_agent(db, world.ctx, config={"guest_name": "Deal notes"})
        key = uuid.uuid4()

        service = MeetingService(db)

        meeting = await service.send(world.ctx, url=LINK, agent_id=agent.id, request_key=key)
        again = await service.send(world.ctx, url=LINK, agent_id=agent.id, request_key=key)

        assert (meeting.agent_id, meeting.guest_name, meeting.signed_in) == (
            agent.id,
            "Deal notes",
            False,
        )
        assert (meeting.conversation_id, meeting.run_id) == (None, None)
        assert again.id == meeting.id

    async def test_without_a_pick_the_organizations_agenticos_agent_sends_it(self, db, world):
        meeting = await MeetingService(db).send(
            world.ctx, url=LINK, agent_id=None, request_key=uuid.uuid4()
        )

        assert (meeting.agent_id, meeting.guest_name) == (None, "AgenticOS")

    async def test_a_project_picked_is_where_the_meeting_goes(self, db, world):
        from tests.integration.test_meeting_records import project, stranger

        mine = await project(db, world.ctx.user_id, world.ctx.organization_id)
        other = await stranger(db, world.ctx)
        assert other.user_id is not None
        theirs = await project(db, other.user_id, world.ctx.organization_id)

        meeting = await MeetingService(db).send(
            world.ctx, url=LINK, agent_id=None, request_key=uuid.uuid4(), project_id=mine.id
        )

        assert meeting.project_id == mine.id
        for refused in (theirs.id, uuid.uuid4()):
            with pytest.raises(NotFoundError, match="No such project"):
                await MeetingService(db).send(
                    world.ctx,
                    url="https://meet.google.com/xyz-abcd-efg",
                    agent_id=None,
                    request_key=uuid.uuid4(),
                    project_id=refused,
                )

    async def test_instructions_given_at_send_become_the_meetings_own(self, db, world):
        from app.services.meetings.summaries import resolve_settings

        meeting = await MeetingService(db).send(
            world.ctx,
            url=LINK,
            agent_id=None,
            request_key=uuid.uuid4(),
            instructions="  Mention the budget  ",
        )
        blank = await MeetingService(db).send(
            world.ctx,
            url="https://meet.google.com/xyz-abcd-efg",
            agent_id=None,
            request_key=uuid.uuid4(),
            instructions="   ",
        )

        assert (await resolve_settings(db, meeting)).instructions == ("Mention the budget",)
        assert (await resolve_settings(db, blank)).instructions == ()

    @pytest.mark.parametrize("same_key", [True, False], ids=["retry", "active_call"])
    async def test_sending_again_preserves_instructions_edited_after_the_first_send(
        self, db: AsyncSession, world: World, same_key: bool
    ) -> None:
        from app.schemas.meeting import AssistantSettingsWrite
        from app.services.meetings.assistant import MeetingAssistantService

        service = MeetingService(db)
        assistant = MeetingAssistantService(db)
        key = uuid.uuid4()
        meeting = await service.send(
            world.ctx, url=LINK, agent_id=None, request_key=key, instructions="Original"
        )
        await assistant.put_meeting_settings(
            world.ctx, meeting.id, AssistantSettingsWrite(instructions="Edited")
        )

        again = await service.send(
            world.ctx,
            url=LINK,
            agent_id=None,
            request_key=key if same_key else uuid.uuid4(),
            instructions="Original",
        )

        assert again.id == meeting.id
        _, effective = await assistant.meeting_settings(world.ctx, meeting.id)
        assert effective.instructions == ["Edited"]

    async def test_an_agent_the_member_may_not_run_is_not_found(self, db, world):
        with pytest.raises(NotFoundError):
            await MeetingService(db).send(
                world.ctx, url=LINK, agent_id=uuid.uuid4(), request_key=uuid.uuid4()
            )

    async def test_an_agent_never_published_is_refused_with_a_reason(self, db, world):
        agent = await an_agent(db, world.ctx)
        agent.visibility = "org"
        await db.flush()

        with pytest.raises(BadRequestError, match="Publish Sales assistant"):
            await MeetingService(db).send(
                world.ctx, url=LINK, agent_id=agent.id, request_key=uuid.uuid4()
            )

    async def test_meeting_settings_that_no_longer_validate_are_refused_with_a_reason(
        self, db, world
    ):
        agent = await published_agent(db, world.ctx, config={"guest_name": "Notes"})
        version = await db.get(AgentVersion, agent.current_version_id)
        assert version is not None
        version.spec = {
            **version.spec,
            "capabilities": [{"id": "google_meet", "config": {"lobby_timeout_seconds": -5}}],
        }
        await db.flush()

        with pytest.raises(BadRequestError, match="publish it again"):
            await MeetingService(db).send(
                world.ctx, url=LINK, agent_id=agent.id, request_key=uuid.uuid4()
            )

    @pytest.mark.parametrize(
        ("published", "questions", "answers"),
        [(True, 20, True), (False, 20, False), (True, 0, False)],
    )
    async def test_the_bot_invites_questions_only_when_one_can_be_answered(
        self, db, world, monkeypatch, published, questions, answers
    ):
        monkeypatch.setattr(settings, "MEETING_CHAT_QUESTIONS_MAX", questions)
        agent = await (published_agent(db, world.ctx) if published else an_agent(db, world.ctx))

        meeting = await join(db, world.ctx, agent_id=agent.id)

        assert meeting.answers_chat is answers


class TestNamingAndAvatar:
    async def test_a_bot_joins_under_its_agents_name_and_shows_its_avatar(self, db, world):
        agent = await an_agent(db, world.ctx)

        meeting = await join(db, world.ctx, agent_id=agent.id)

        assert (meeting.guest_name, meeting.shows_avatar) == ("Sales assistant", True)

    async def test_a_name_the_configuration_gives_wins_and_the_avatar_can_be_off(self, db, world):
        agent = await an_agent(db, world.ctx)
        config = GoogleMeetConfig(guest_name="Ann's notes", show_avatar=False)

        meeting = await join(db, world.ctx, agent_id=agent.id, config=config)

        assert (meeting.guest_name, meeting.shows_avatar) == ("Ann's notes", False)

    async def test_a_bot_with_no_agent_is_named_agenticos_and_shows_no_avatar(self, db, world):
        meeting = await join(db, world.ctx)

        assert (meeting.guest_name, meeting.shows_avatar) == ("AgenticOS", False)

    async def test_a_long_agent_name_is_cut_to_what_the_call_keeps(self, db, world):
        agent = await an_agent(db, world.ctx, name="N" * 120)

        meeting = await join(db, world.ctx, agent_id=agent.id)

        assert meeting.guest_name == "N" * 100

    async def test_the_bots_camera_is_its_agents_blob_as_it_looks_when_it_starts(
        self, db, world, monkeypatch
    ):
        agent = await an_agent(db, world.ctx)
        meeting = await committed(db, world, agent_id=agent.id)
        agent.name, agent.avatar_color = "Renamed", 5
        await db.commit()
        bot = ScriptedBot(BotOutcome(MeetingLeaveReason.CALL_ENDED))
        monkeypatch.setattr(runner, "GoogleMeetBot", bot)
        opened: list[dict[str, object]] = []

        await run_meeting(
            RunMeetingBot(organization_id=world.ctx.organization_id, meeting_id=meeting.id),
            sessions=sessions(db),
            open_page=opener(opened),
        )

        [visit] = opened
        camera = str(visit["camera"])
        assert '"name": "Renamed"' in camera and '"body": "oklch(86% 0.1 55)"' in camera
        assert bot.settings.avatar is True

    async def test_a_bot_whose_agent_is_gone_keeps_its_camera_off(self, db, world, monkeypatch):
        agent = await an_agent(db, world.ctx)
        meeting = await committed(db, world, agent_id=agent.id)
        await db.execute(update(Meeting).where(Meeting.id == meeting.id).values(agent_id=None))
        await db.commit()
        bot = ScriptedBot(BotOutcome(MeetingLeaveReason.CALL_ENDED))
        monkeypatch.setattr(runner, "GoogleMeetBot", bot)
        opened: list[dict[str, object]] = []

        await run_meeting(
            RunMeetingBot(organization_id=world.ctx.organization_id, meeting_id=meeting.id),
            sessions=sessions(db),
            open_page=opener(opened),
        )

        assert opened[0]["camera"] is None


class TestSending:
    async def test_a_join_records_the_meeting_and_queues_its_bot_in_one_transaction(
        self, db, world
    ):
        meeting = await join(db, world.ctx, url=f"  {LINK}  ", duration_minutes=500)

        assert meeting.status == MeetingStatus.JOINING.value
        assert meeting.url == LINK
        assert meeting.max_seconds == 60 * 60
        assert meeting.sandbox_connection_id == world.connection.id
        assert world.resolved == [None]
        [job] = (
            await db.scalars(select(BackgroundJob).where(BackgroundJob.kind == "run-meeting-bot"))
        ).all()
        assert job.dedupe_key == f"meeting:{meeting.id}"
        assert job.payload == {
            "organization_id": str(world.ctx.organization_id),
            "meeting_id": str(meeting.id),
        }

    async def test_the_deployment_limit_caps_a_longer_configured_stay(self, db, world, monkeypatch):
        monkeypatch.setattr(settings, "MEETING_BOT_MAX_MINUTES", 15)

        meeting = await join(db, world.ctx)

        assert meeting.max_seconds == 15 * 60

    async def test_the_same_tool_call_returns_its_meeting_and_another_members_key_conflicts(
        self, db, world
    ):
        key = uuid.uuid4()
        first = await join(db, world.ctx, key=key)

        assert (await join(db, world.ctx, key=key)).id == first.id
        with pytest.raises(ConflictError):
            await join(db, await second_member(db, world.ctx), key=key)

    @pytest.mark.parametrize("change", ["call", "agent", "not_a_link"])
    async def test_a_key_sent_again_for_another_call_or_agent_is_refused(self, db, world, change):
        key = uuid.uuid4()
        await join(db, world.ctx, key=key)
        agent = await an_agent(db, world.ctx)
        url = {"call": "https://meet.google.com/xyz-wxyz-xyz", "not_a_link": "nope"}.get(change)

        with pytest.raises(ConflictError, match="new request"):
            await join(
                db,
                world.ctx,
                key=key,
                url=url or LINK,
                agent_id=agent.id if change == "agent" else None,
            )

    @pytest.mark.parametrize(
        "again", [LINK, f"{LINK}?authuser=0", "https://meet.google.com/ABC-DEFG-HIJ?pli=1#x"]
    )
    async def test_the_member_already_in_a_call_is_not_sent_twice(self, db, world, again):
        """Another account selector or a tracking parameter in the link is still the same call."""
        first = await join(db, world.ctx)

        assert (await join(db, world.ctx, url=again)).id == first.id

    async def test_the_organizations_limit_of_bots_in_calls_is_enforced(self, db, world):
        await join(db, world.ctx, url=LINK)
        await join(db, world.ctx, url="https://meet.google.com/bbb-cccc-ddd")

        with pytest.raises(ConflictError) as refused:
            await join(db, world.ctx, url="https://meet.google.com/eee-ffff-ggg")

        assert refused.value.details == {"limit": 2}

    async def test_the_deployments_limit_of_bots_in_calls_is_enforced(self, db, world, monkeypatch):
        monkeypatch.setattr(settings, "MEETINGS_MAX_ACTIVE", 1)
        await join(db, world.ctx, url=LINK)

        with pytest.raises(ConflictError, match="deployment") as refused:
            await join(db, world.ctx, url="https://meet.google.com/bbb-cccc-ddd")

        assert refused.value.details == {"limit": 1}

    async def test_two_sends_at_once_cannot_both_pass_a_limit_or_share_a_key(
        self, db, world, monkeypatch
    ):
        """Each send waits for the other's transaction, so neither reads a count it is about to change."""
        monkeypatch.setattr(settings, "MEETINGS_MAX_ACTIVE_PER_ORG", 1)
        await db.commit()
        open_session = sessions(db)
        key = uuid.uuid4()
        sent: list[uuid.UUID | str] = []

        async def send(url: str, request_key: uuid.UUID) -> None:
            try:
                async with open_session() as session:
                    sent.append((await join(session, world.ctx, url=url, key=request_key)).id)
            except ConflictError:
                sent.append("refused")

        async with anyio.create_task_group() as group:
            group.start_soon(send, LINK, key)
            group.start_soon(send, "https://meet.google.com/bbb-cccc-ddd", uuid.uuid4())
            group.start_soon(send, LINK, key)

        assert sent.count("refused") == 1
        meetings = {item for item in sent if item != "refused"}
        assert len(meetings) == 1
        assert await meeting_repo.count_active(db, organization_id=world.ctx.organization_id) == 1

    @pytest.mark.parametrize(
        "url",
        [
            "https://meet.google.com/new",
            "https://example.com/abc-defg-hij",
            "https://meet.google.com/abc-defg-hij/../landing",
            "https://teams.microsoft.com/v2/",
        ],
    )
    async def test_a_link_that_is_not_a_meeting_is_refused(self, db, world, url):
        with pytest.raises(BadRequestError, match="Google Meet or Microsoft Teams"):
            await join(db, world.ctx, url=url)

    async def test_a_teams_link_is_sent_as_a_guest_even_when_asked_signed_in(self, db, world):
        """Only a Google sign-in can be lent to the bot; it is never offered to Teams."""
        meeting = await join(db, world.ctx, url=f" {TEAMS_LINK}#x", signed_in=True)

        assert meeting.platform == "teams"
        assert meeting.url == TEAMS_LINK
        assert meeting.signed_in is False

    async def test_without_the_sandbox_browser_nothing_is_sent(self, db, world, monkeypatch):
        monkeypatch.setattr(settings, "BROWSER_SANDBOX_ENABLED", False)

        with pytest.raises(BadRequestError, match="sandbox browser"):
            await join(db, world.ctx)

    async def test_without_a_sandboxd_default_connection_nothing_is_sent(
        self, db, world, monkeypatch
    ):
        world.connection.kind = "daytona"
        await db.flush()

        with pytest.raises(BadRequestError, match="sandboxd host"):
            await join(db, world.ctx)

        async def missing(self, ctx, connection_id, *, ensure_default=True):
            raise BadRequestError(message="No default connection")

        monkeypatch.setattr(SandboxConnectionService, "resolve", missing)
        with pytest.raises(BadRequestError, match="ask an administrator"):
            await join(db, world.ctx)

    async def test_a_run_acting_for_nobody_cannot_send_or_read_a_bot(self, db, world):
        nobody = AuthContext(user_id=None, organization_id=world.ctx.organization_id, role="")

        with pytest.raises(AuthorizationError):
            await join(db, nobody)
        with pytest.raises(AuthorizationError):
            await MeetingService(db).get(nobody, None, conversation_id=None)


class TestReading:
    async def test_a_meeting_is_its_members_alone_and_never_another_organizations(self, db, world):
        meeting = await join(db, world.ctx)
        colleague = await second_member(db, world.ctx)
        outsider_user, outsider_org = await seed_member(db)
        outsider = AuthContext(
            user_id=outsider_user.id, organization_id=outsider_org.id, role="owner"
        )
        service = MeetingService(db)

        assert (await service.get(world.ctx, meeting.id, conversation_id=None)).id == meeting.id
        for stranger in (colleague, outsider):
            with pytest.raises(NotFoundError):
                await service.get(stranger, meeting.id, conversation_id=None)
            with pytest.raises(NotFoundError):
                await service.get(stranger, None, conversation_id=None)

    async def test_a_member_s_export_holds_their_meetings_and_transcripts_and_no_one_else_s(
        self, db, world
    ):
        from app.services.personal_data import PersonalDataService

        meeting = await join(db, world.ctx)
        silent = await join(db, world.ctx, url="https://meet.google.com/bbb-cccc-ddd")
        at = datetime.now(UTC)
        await meeting_repo.append_lines(db, meeting, lines=[("Ann", "One", at), ("Bob", "Two", at)])
        colleague = await second_member(db, world.ctx)
        service = PersonalDataService(db)

        exported = await service.export(world.ctx.subject_id, actor_user_id=world.ctx.subject_id)
        theirs = await service.export(colleague.subject_id, actor_user_id=colleague.subject_id)

        by_id = {row.id: row for row in exported.meetings}
        assert set(by_id) == {meeting.id, silent.id}
        lines = by_id[meeting.id].transcript
        assert [(line.speaker, line.text) for line in lines] == [("Ann", "One"), ("Bob", "Two")]
        assert lines[0].seq < lines[1].seq
        assert by_id[silent.id].transcript == [] and by_id[meeting.id].url == LINK
        assert theirs.meetings == []

    async def test_the_export_holds_everything_kept_about_a_meeting_and_their_calendar(
        self, db, world
    ):
        from app.services.personal_data import PersonalDataService

        meeting = await join(db, world.ctx)
        at = datetime.now(UTC)
        org, user = world.ctx.organization_id, world.ctx.subject_id
        db.add_all(
            [
                MeetingParticipant(
                    meeting_id=meeting.id, name="Ann", email="ann@example.com", source="calendar"
                ),
                MeetingAttachment(meeting_id=meeting.id, kind="note", title="Agenda", note="1."),
                MeetingCorrection(
                    meeting_id=meeting.id,
                    user_id=user,
                    revision=1,
                    kind="title",
                    before={"title": None},
                    after={"title": "Sync"},
                ),
                MeetingSummary(
                    meeting_id=meeting.id,
                    number=1,
                    origin="assistant",
                    status="ready",
                    body="Agreed.",
                    decisions=["Ship"],
                ),
                MeetingTaskCandidate(
                    meeting_id=meeting.id,
                    summary_number=1,
                    title="Write notes",
                    details="",
                    state="proposed",
                    clear=True,
                ),
                MeetingChatMessage(
                    meeting_id=meeting.id, seq=1, text="When?", said_at=at, reply="Friday."
                ),
                MeetingCalendarSettings(organization_id=org, user_id=user, auto_join="all"),
                MeetingCalendarJoin(
                    organization_id=org,
                    user_id=user,
                    event_key="google:e1",
                    title="Planning",
                    platform="google_meet",
                    url=LINK,
                    starts_at=at,
                    ends_at=at + timedelta(minutes=30),
                    attendees=[{"email": "ann@example.com", "name": "Ann"}],
                    source="rule",
                    status="scheduled",
                ),
            ]
        )
        await db.flush()
        colleague = await second_member(db, world.ctx)
        db.add(
            MeetingShare(
                meeting_id=meeting.id, user_id=colleague.subject_id, shared_by_user_id=user
            )
        )
        await db.flush()
        service = PersonalDataService(db)

        exported = await service.export(user, actor_user_id=user)
        theirs = await service.export(colleague.subject_id, actor_user_id=colleague.subject_id)

        [row] = exported.meetings
        assert [(share.user_id, share.shared_by_user_id) for share in row.shares] == [
            (colleague.subject_id, user)
        ]
        assert [person.email for person in row.participants] == ["ann@example.com"]
        assert [(item.title, item.note) for item in row.attachments] == [("Agenda", "1.")]
        edits = [(edit.kind, edit.after) for edit in row.corrections]
        assert edits == [("title", {"title": "Sync"})]
        [summary] = row.summaries
        assert (summary.body, summary.decisions) == ("Agreed.", ["Ship"])
        assert [task.title for task in summary.tasks] == ["Write notes"]
        assert [(message.text, message.reply) for message in row.chat] == [("When?", "Friday.")]
        assert [settings_row.auto_join for settings_row in exported.meeting_calendar_settings] == [
            "all"
        ]
        assert [join_row.title for join_row in exported.meeting_calendar_joins] == ["Planning"]
        assert theirs.meeting_calendar_joins == [] and theirs.meeting_calendar_settings == []

    async def test_the_export_holds_each_summary_s_source_text_and_the_versions_it_came_from(
        self, db, world
    ):
        from app.repositories import personal_data_repo
        from app.services.personal_data import PersonalDataService

        meeting = await join(db, world.ctx)
        at = datetime.now(UTC)
        user = world.ctx.subject_id
        await meeting_repo.append_lines(db, meeting, lines=[("Ann", "live", at)])
        db.add_all(
            [
                MeetingTranscriptVersion(
                    meeting_id=meeting.id, number=2, origin="final", status="ready", lines=1
                ),
                MeetingTranscriptVersion(
                    meeting_id=meeting.id,
                    number=3,
                    origin="edit",
                    status="ready",
                    lines=1,
                    based_on=2,
                    created_by_user_id=user,
                ),
                MeetingTranscriptLine(
                    meeting_id=meeting.id,
                    version=2,
                    seq=1,
                    source="stt",
                    speaker="",
                    text="heard",
                    spoken_at=at,
                ),
                MeetingTranscriptLine(
                    meeting_id=meeting.id,
                    version=3,
                    seq=1,
                    speaker="Ann",
                    text="fixed",
                    spoken_at=at,
                ),
                MeetingSummary(
                    meeting_id=meeting.id,
                    number=1,
                    origin="assistant",
                    status="ready",
                    transcript_version=2,
                    body="Agreed.",
                ),
            ]
        )
        await db.execute(
            update(Meeting)
            .where(Meeting.id == meeting.id)
            .values(current_version=3, current_summary=1, revision=2)
        )
        await db.flush()

        [row] = (await PersonalDataService(db).export(user, actor_user_id=user)).meetings
        size = await personal_data_repo.meeting_export_size(db, user)

        assert (row.current_version, row.current_summary, row.revision) == (3, 1, 2)
        assert [(line.version, line.source, line.text) for line in row.transcript] == [
            (2, "stt", "heard"),
            (3, "captions", "fixed"),
        ]
        versions = {version.number: version for version in row.transcript_versions}
        assert (versions[3].origin, versions[3].based_on) == ("edit", 2)
        assert versions[3].created_by_user_id == user and versions[2].origin == "final"
        [summary] = row.summaries
        assert (summary.transcript_version, summary.based_on, summary.held) == (2, None, None)
        # The live line is in no export and no estimate: nothing read was written from it.
        lines = (len("heard") + 128) + (len("Ann") + len("fixed") + 128)
        assert size == lines + 16384 + len("Agreed.") + 1024

    async def test_without_an_id_the_newest_of_this_conversation_is_read(self, db, world):
        conversation = None
        older = await join(db, world.ctx)
        await db.execute(
            update(Meeting)
            .where(Meeting.id == older.id)
            .values(created_at=datetime.now(UTC) - timedelta(minutes=5))
        )
        newer = await join(db, world.ctx, url="https://meet.google.com/bbb-cccc-ddd")
        service = MeetingService(db)

        assert (await service.get(world.ctx, None, conversation_id=conversation)).id == newer.id
        with pytest.raises(NotFoundError):
            await service.get(world.ctx, None, conversation_id=uuid.uuid4())

    async def test_lines_are_numbered_in_order_and_the_last_few_read_in_spoken_order(
        self, db, world
    ):
        meeting = await join(db, world.ctx)
        at = datetime.now(UTC)
        await meeting_repo.append_lines(db, meeting, lines=[])
        await meeting_repo.append_lines(db, meeting, lines=[("Ann", "One", at), ("Bob", "Two", at)])
        await meeting_repo.append_lines(db, meeting, lines=[("Ann", "Three", at)])
        service = MeetingService(db)

        everything = await service.transcript(meeting, last=None)
        tail = await service.transcript(meeting, last=2)

        assert [(line.seq, line.text, name) for line, name in everything] == [
            (0, "One", "Ann"),
            (1, "Two", "Bob"),
            (2, "Three", "Ann"),
        ]
        assert [line.text for line, _ in tail] == ["Two", "Three"]
        assert meeting.transcript_lines == 3 and meeting.last_caption_at == at

    async def test_leaving_stamps_the_first_request_only_and_a_closed_meeting_is_left_alone(
        self, db, world
    ):
        meeting = await join(db, world.ctx)
        service = MeetingService(db)

        first = (await service.leave(meeting)).stop_requested_at
        again = (await service.leave(meeting)).stop_requested_at

        assert first is not None and again == first
        meeting.status = MeetingStatus.ENDED.value
        meeting.stop_requested_at = None
        await db.flush()
        assert (await service.leave(meeting)).stop_requested_at is None

    async def test_leaving_a_meeting_deleted_since_it_was_read_says_there_is_none(self, db, world):
        meeting = await join(db, world.ctx)
        # Another tool call deleting it once the bot had left, past this session's view.
        await db.execute(
            delete(Meeting)
            .where(Meeting.id == meeting.id)
            .execution_options(synchronize_session=False)
        )

        with pytest.raises(NotFoundError):
            await MeetingService(db).leave(meeting)

    @pytest.mark.parametrize("status", ["joining", "waiting", "in_call"])
    async def test_a_meeting_is_deleted_with_its_transcript_only_once_its_bot_has_left(
        self, db, world, status
    ):
        meeting = await join(db, world.ctx)
        other = await join(db, world.ctx, url="https://meet.google.com/bbb-cccc-ddd")
        at = datetime.now(UTC)
        await meeting_repo.append_lines(db, meeting, lines=[("Ann", "One", at)])
        await meeting_repo.append_lines(db, other, lines=[("Bob", "Kept", at)])
        meeting.status = status
        await db.flush()
        service = MeetingService(db)

        with pytest.raises(ConflictError):
            await service.delete(meeting)
        assert len(await service.transcript(meeting, last=None)) == 1

        meeting.status = MeetingStatus.ENDED.value
        await db.flush()
        await service.delete(meeting)
        db.expunge(meeting)

        assert (
            await meeting_repo.get(db, meeting.id, organization_id=world.ctx.organization_id)
            is None
        )
        assert await service.transcript(meeting, last=None) == []
        assert [line.text for line, _ in await service.transcript(other, last=None)] == ["Kept"]


@dataclass
class ScriptedBot:
    """Stands in for the browser bot: reports what a real visit reports, then leaves."""

    outcome: BotOutcome
    lines: list[CaptionLine] = field(default_factory=list)
    stop_seen: list[bool] = field(default_factory=list)
    before_beat: Callable[[], Awaitable[None]] | None = None

    def __call__(self, page, settings, sink) -> ScriptedBot:
        self.page, self.settings, self.sink = page, settings, sink
        return self

    async def run(self) -> BotOutcome:
        await self.sink.waiting()
        await self.sink.admitted(as_account=self.settings.signed_in)
        await self.sink.noticed(sent=False)
        await self.sink.captions(on=True, language_applied=False)
        if self.before_beat is not None:
            await self.before_beat()
        self.stop_seen.append(await self.sink.beat(self.lines))
        return self.outcome


def opener(
    opened: list[dict[str, object]], *, fails: bool = False, granted: int | None = None
) -> runner.PageOpener:
    @asynccontextmanager
    async def open_page(
        target: SandboxTarget, *, lifetime_seconds: int, **kwargs: object
    ) -> AsyncGenerator[OpenedPage]:
        opened.append({"target": target, "lifetime_seconds": lifetime_seconds, **kwargs})
        if fails:
            raise RuntimeError("sandboxd at 10.0.0.5 refused")
        yield OpenedPage(FakePage(), granted if granted is not None else lifetime_seconds)

    return open_page


async def committed(db: AsyncSession, world: World, **kwargs) -> Meeting:
    meeting = await join(db, world.ctx, **kwargs)
    await db.commit()
    return meeting


async def reread(db: AsyncSession, meeting: Meeting) -> Meeting:
    await db.refresh(meeting)
    return meeting


class TestAttending:
    async def test_a_visit_reports_each_step_and_keeps_its_transcript(self, db, world, monkeypatch):
        meeting = await committed(db, world)
        at = datetime.now(UTC)
        bot = ScriptedBot(
            BotOutcome(MeetingLeaveReason.CALL_ENDED), lines=[CaptionLine("Ann", "Hello", at)]
        )
        monkeypatch.setattr(runner, "GoogleMeetBot", bot)
        opened: list[dict[str, object]] = []

        await run_meeting(
            RunMeetingBot(organization_id=world.ctx.organization_id, meeting_id=meeting.id),
            sessions=sessions(db),
            open_page=opener(opened),
        )

        meeting = await reread(db, meeting)
        assert meeting.status == MeetingStatus.ENDED.value
        assert meeting.leave_reason == "call_ended" and meeting.error is None
        assert meeting.joined_at is not None and meeting.captions_on
        assert meeting.chat_notice_sent is False
        assert meeting.transcript_lines == 1 and meeting.ended_at is not None
        assert bot.stop_seen == [False]
        assert bot.settings.max_seconds == 3600 and bot.settings.guest_name == "AgenticOS"
        assert bot.settings.avatar is False
        [visit] = opened
        target = visit["target"]
        assert isinstance(target, SandboxTarget)
        assert target.token == "sandbox-token" and visit["camera"] is None
        assert visit["lifetime_seconds"] == 3600 + 300 + runner.SANDBOX_MARGIN_SECONDS
        assert world.resolved[-1] == world.connection.id

    async def test_a_call_that_went_silent_ends_the_meeting_rather_than_failing_it(
        self, db, world, monkeypatch
    ):
        meeting = await committed(db, world)
        monkeypatch.setattr(
            runner, "GoogleMeetBot", ScriptedBot(BotOutcome(MeetingLeaveReason.SILENT))
        )

        await run_meeting(
            RunMeetingBot(organization_id=world.ctx.organization_id, meeting_id=meeting.id),
            sessions=sessions(db),
            open_page=opener([]),
        )

        meeting = await reread(db, meeting)
        assert meeting.status == MeetingStatus.ENDED.value
        assert meeting.leave_reason == "silent" and meeting.error is None

    async def test_a_bot_in_as_the_account_without_its_notice_fails_the_meeting(
        self, db, world, monkeypatch
    ):
        meeting = await committed(db, world)
        outcome = BotOutcome(MeetingLeaveReason.NO_CHAT_NOTICE, NO_CHAT_NOTICE_ERROR)
        monkeypatch.setattr(runner, "GoogleMeetBot", ScriptedBot(outcome))

        await run_meeting(
            RunMeetingBot(organization_id=world.ctx.organization_id, meeting_id=meeting.id),
            sessions=sessions(db),
            open_page=opener([]),
        )

        meeting = await reread(db, meeting)
        assert meeting.status == MeetingStatus.FAILED.value
        assert meeting.leave_reason == "no_chat_notice" and meeting.error == NO_CHAT_NOTICE_ERROR
        assert meeting.chat_notice_sent is False

    async def test_a_leave_request_is_read_on_the_next_heartbeat(self, db, world, monkeypatch):
        meeting = await committed(db, world)
        # The member is re-checked on this beat too, and is still an active one.
        monkeypatch.setattr(runner, "MEMBER_CHECK_SECONDS", 0.0)

        async def asked_to_leave() -> None:
            async with sessions(db)() as other:
                current = await meeting_repo.get(
                    other, meeting.id, organization_id=world.ctx.organization_id
                )
                assert current is not None
                await MeetingService(other).leave(current)

        bot = ScriptedBot(BotOutcome(MeetingLeaveReason.REQUESTED), before_beat=asked_to_leave)
        monkeypatch.setattr(runner, "GoogleMeetBot", bot)

        await run_meeting(
            RunMeetingBot(organization_id=world.ctx.organization_id, meeting_id=meeting.id),
            sessions=sessions(db),
            open_page=opener([]),
        )

        assert bot.stop_seen == [True]
        assert (await reread(db, meeting)).leave_reason == "requested"

    async def test_a_row_closed_under_the_bot_makes_it_leave_and_keeps_the_first_ending(
        self, db, world, monkeypatch
    ):
        meeting = await committed(db, world)

        async def reaped() -> None:
            async with sessions(db)() as other:
                await other.execute(
                    update(Meeting)
                    .where(Meeting.id == meeting.id)
                    .values(status=MeetingStatus.FAILED.value, leave_reason="reaped")
                )

        bot = ScriptedBot(BotOutcome(MeetingLeaveReason.DURATION), before_beat=reaped)
        monkeypatch.setattr(runner, "GoogleMeetBot", bot)

        await run_meeting(
            RunMeetingBot(organization_id=world.ctx.organization_id, meeting_id=meeting.id),
            sessions=sessions(db),
            open_page=opener([]),
        )

        assert bot.stop_seen == [True]
        assert (await reread(db, meeting)).leave_reason == "reaped"

    async def test_a_report_landing_after_the_sweep_closed_the_row_does_not_reopen_it(
        self, db, world
    ):
        """The write itself checks the row is active: a report read before the sweep is refused after it."""
        meeting = await committed(db, world)
        org = world.ctx.organization_id
        admitted: dict[str, object] = {
            "status": MeetingStatus.IN_CALL.value,
            "joined_at": datetime.now(UTC),
        }
        async with sessions(db)() as other:
            await other.execute(
                update(Meeting)
                .where(Meeting.id == meeting.id)
                .values(status=MeetingStatus.FAILED.value, leave_reason="reaped")
            )

        async with sessions(db)() as late:
            refused = await meeting_repo.update_active(
                late, meeting.id, organization_id=org, values=admitted
            )

        closed = await reread(db, meeting)
        assert refused is None
        assert (closed.status, closed.leave_reason, closed.joined_at) == ("failed", "reaped", None)

    async def test_a_stay_longer_than_the_browser_is_granted_ends_before_it_and_says_so(
        self, db, world, monkeypatch
    ):
        meeting = await committed(db, world)
        bot = ScriptedBot(BotOutcome(MeetingLeaveReason.DURATION))
        monkeypatch.setattr(runner, "GoogleMeetBot", bot)

        await run_meeting(
            RunMeetingBot(organization_id=world.ctx.organization_id, meeting_id=meeting.id),
            sessions=sessions(db),
            open_page=opener([], granted=1800),
        )

        assert bot.settings.max_seconds == 1800 - runner.LIFETIME_MARGIN_SECONDS
        meeting = await reread(db, meeting)
        assert (meeting.status, meeting.leave_reason) == ("ended", "duration")
        assert meeting.error is not None
        assert (
            "30 minutes" in meeting.error and "SANDBOXD_INTERACTIVE_MAX_LIFETIME" in meeting.error
        )

    async def test_a_stay_the_browser_outlasts_is_left_as_asked(self, db, world, monkeypatch):
        meeting = await committed(db, world)
        bot = ScriptedBot(BotOutcome(MeetingLeaveReason.DURATION))
        monkeypatch.setattr(runner, "GoogleMeetBot", bot)

        await run_meeting(
            RunMeetingBot(organization_id=world.ctx.organization_id, meeting_id=meeting.id),
            sessions=sessions(db),
            open_page=opener([]),
        )

        assert bot.settings.max_seconds == 3600
        assert (await reread(db, meeting)).error is None

    async def test_a_meeting_sent_signed_in_starts_with_the_members_google_cookies(
        self, db, world, monkeypatch
    ):
        meeting = await committed(db, world, signed_in=True)
        assert meeting.signed_in
        bot = ScriptedBot(BotOutcome(MeetingLeaveReason.CALL_ENDED))
        monkeypatch.setattr(runner, "GoogleMeetBot", bot)
        cookie = {"name": "SID", "value": "account-session", "domain": ".google.com"}
        asked: list[tuple[uuid.UUID, uuid.UUID]] = []

        async def sign_in(organization_id: uuid.UUID, user_id: uuid.UUID) -> list:
            asked.append((organization_id, user_id))
            return [cookie]

        opened: list[dict[str, object]] = []
        await run_meeting(
            RunMeetingBot(organization_id=world.ctx.organization_id, meeting_id=meeting.id),
            sessions=sessions(db),
            open_page=opener(opened),
            sign_in=sign_in,
        )

        assert asked == [(world.ctx.organization_id, world.ctx.user_id)]
        assert opened[0]["cookies"] == [cookie]
        assert bot.settings.signed_in
        assert (await reread(db, meeting)).joined_as_account is True

    async def test_a_signed_in_send_with_no_kept_google_sign_in_joins_as_a_guest(
        self, db, world, monkeypatch
    ):
        meeting = await committed(db, world, signed_in=True)
        bot = ScriptedBot(BotOutcome(MeetingLeaveReason.CALL_ENDED))
        monkeypatch.setattr(runner, "GoogleMeetBot", bot)

        async def nothing_kept(organization_id: uuid.UUID, user_id: uuid.UUID) -> list:
            return []

        opened: list[dict[str, object]] = []
        await run_meeting(
            RunMeetingBot(organization_id=world.ctx.organization_id, meeting_id=meeting.id),
            sessions=sessions(db),
            open_page=opener(opened),
            sign_in=nothing_kept,
        )

        assert opened[0]["cookies"] == []
        assert opened[0]["origin"] == "https://meet.google.com"
        assert not bot.settings.signed_in
        assert (await reread(db, meeting)).joined_as_account is False

    @pytest.mark.security
    async def test_a_teams_meeting_is_attended_by_the_teams_bot_without_any_sign_in(
        self, db, world, monkeypatch
    ):
        meeting = await committed(db, world, url=TEAMS_LINK, signed_in=True)
        bot = ScriptedBot(BotOutcome(MeetingLeaveReason.CALL_ENDED))
        monkeypatch.setattr(runner, "TeamsBot", bot)

        async def must_not_load(organization_id: uuid.UUID, user_id: uuid.UUID) -> list:
            raise AssertionError("a Teams bot read the member's sign-ins")

        opened: list[dict[str, object]] = []
        await run_meeting(
            RunMeetingBot(organization_id=world.ctx.organization_id, meeting_id=meeting.id),
            sessions=sessions(db),
            open_page=opener(opened),
            sign_in=must_not_load,
        )

        assert opened[0]["origin"] == "https://teams.live.com"
        assert opened[0]["cookies"] == []
        assert bot.settings.url == TEAMS_LINK and not bot.settings.signed_in
        assert (await reread(db, meeting)).leave_reason == "call_ended"

    @pytest.mark.security
    async def test_a_meeting_not_sent_signed_in_never_reads_the_members_sign_ins(
        self, db, world, monkeypatch
    ):
        meeting = await committed(db, world)
        bot = ScriptedBot(BotOutcome(MeetingLeaveReason.CALL_ENDED))
        monkeypatch.setattr(runner, "GoogleMeetBot", bot)

        async def must_not_load(organization_id: uuid.UUID, user_id: uuid.UUID) -> list:
            raise AssertionError("a guest bot read the member's sign-ins")

        opened: list[dict[str, object]] = []
        await run_meeting(
            RunMeetingBot(organization_id=world.ctx.organization_id, meeting_id=meeting.id),
            sessions=sessions(db),
            open_page=opener(opened),
            sign_in=must_not_load,
        )

        assert opened[0]["cookies"] == []
        assert not bot.settings.signed_in

    @pytest.mark.security
    @pytest.mark.parametrize(("allowed", "sent"), [([], False), (["Sandbox.Ops.Example"], True)])
    async def test_a_sign_in_goes_only_to_a_sandbox_host_the_operator_runs(
        self, db, world, monkeypatch, allowed, sent
    ):
        """An organization administrator can point the sandbox anywhere; a member's session is not theirs."""
        monkeypatch.setattr(settings, "BROWSER_CDP_ALLOWED_HOSTS", allowed)
        meeting = await committed(db, world, signed_in=True)
        # Moved after the bot was sent: the host it starts on is the one checked.
        world.connection.base_url = "https://sandbox.ops.example:8443"
        await db.commit()
        bot = ScriptedBot(BotOutcome(MeetingLeaveReason.CALL_ENDED))
        monkeypatch.setattr(runner, "GoogleMeetBot", bot)
        loaded: list[uuid.UUID] = []

        async def sign_in(organization_id: uuid.UUID, user_id: uuid.UUID) -> list:
            loaded.append(user_id)
            return [{"name": "SID", "value": "account-session", "domain": ".google.com"}]

        opened: list[dict[str, object]] = []
        await run_meeting(
            RunMeetingBot(organization_id=world.ctx.organization_id, meeting_id=meeting.id),
            sessions=sessions(db),
            open_page=opener(opened),
            sign_in=sign_in,
        )

        assert bool(loaded) is sent
        assert bool(opened[0]["cookies"]) is sent
        assert bot.settings.signed_in is sent

    async def test_the_google_sign_in_is_every_google_cookie_the_member_kept(self, db, world):
        await db.commit()
        google = SignIn(
            site="accounts.google.com",
            origin="https://accounts.google.com",
            cookies=[
                {"name": "SID", "value": "account-session", "domain": ".google.com"},
                {"name": "LSID", "value": "accounts-session", "domain": "accounts.google.com"},
                {"name": "YSC", "value": "video-session", "domain": ".youtube.com"},
            ],
        )
        await browser_sign_in.remember(world.ctx.organization_id, world.ctx.user_id, google)

        cookies = await runner.google_sign_in(world.ctx.organization_id, world.ctx.user_id)

        assert cookies == google.cookies[:2]

    async def test_a_job_cancelled_in_the_call_still_closes_its_row(self, db, world, monkeypatch):
        meeting = await committed(db, world)

        class Stuck(ScriptedBot):
            async def run(self) -> BotOutcome:
                await anyio.sleep_forever()
                raise AssertionError

        monkeypatch.setattr(runner, "GoogleMeetBot", Stuck(BotOutcome(MeetingLeaveReason.DURATION)))

        with anyio.move_on_after(0.2):
            await run_meeting(
                RunMeetingBot(organization_id=world.ctx.organization_id, meeting_id=meeting.id),
                sessions=sessions(db),
                open_page=opener([]),
            )

        meeting = await reread(db, meeting)
        assert (meeting.status, meeting.leave_reason) == ("failed", "error")
        assert meeting.error == runner.CANCELLED_ERROR

    async def test_a_member_deactivated_during_the_call_takes_the_bot_out(
        self, db, world, monkeypatch
    ):
        meeting = await committed(db, world)
        monkeypatch.setattr(runner, "MEMBER_CHECK_SECONDS", 0.0)

        async def deactivated() -> None:
            async with sessions(db)() as other:
                await other.execute(
                    update(User).where(User.id == world.ctx.user_id).values(is_active=False)
                )

        bot = ScriptedBot(BotOutcome(MeetingLeaveReason.REQUESTED), before_beat=deactivated)
        monkeypatch.setattr(runner, "GoogleMeetBot", bot)

        await run_meeting(
            RunMeetingBot(organization_id=world.ctx.organization_id, meeting_id=meeting.id),
            sessions=sessions(db),
            open_page=opener([]),
        )

        assert bot.stop_seen == [True]
        meeting = await reread(db, meeting)
        assert (meeting.status, meeting.leave_reason) == ("failed", "member_inactive")

    async def test_a_row_the_sweep_closed_before_the_claim_opens_no_browser(
        self, db, world, monkeypatch
    ):
        meeting = await committed(db, world)
        real = meeting_repo.heartbeat

        async def reaped_first(session, meeting_id, *, at):
            await session.execute(
                update(Meeting)
                .where(Meeting.id == meeting_id)
                .values(status=MeetingStatus.FAILED.value, leave_reason="reaped")
            )
            return await real(session, meeting_id, at=at)

        monkeypatch.setattr(runner.meeting_repo, "heartbeat", reaped_first)
        opened: list[dict[str, object]] = []

        await run_meeting(
            RunMeetingBot(organization_id=world.ctx.organization_id, meeting_id=meeting.id),
            sessions=sessions(db),
            open_page=opener(opened),
        )

        assert opened == []
        assert (await reread(db, meeting)).leave_reason == "reaped"

    async def test_a_sandbox_failure_is_recorded_without_its_cause(self, db, world, caplog):
        meeting = await committed(db, world)

        await run_meeting(
            RunMeetingBot(organization_id=world.ctx.organization_id, meeting_id=meeting.id),
            sessions=sessions(db),
            open_page=opener([], fails=True),
        )

        meeting = await reread(db, meeting)
        assert meeting.status == MeetingStatus.FAILED.value
        assert meeting.error == "The meeting bot stopped unexpectedly."
        assert "10.0.0.5" not in meeting.error
        assert "meeting_bot_failed" in caplog.text

    @pytest.mark.parametrize(
        ("change", "reason", "status"),
        [
            ("stop", "requested", "ended"),
            ("member_gone", "member_inactive", "failed"),
            ("connection_gone", "error", "failed"),
            ("connection_refused", "error", "failed"),
            ("connection_not_sandboxd", "error", "failed"),
        ],
    )
    async def test_a_bot_that_must_not_start_closes_its_row_without_opening_a_browser(
        self, db, world, monkeypatch, change, reason, status
    ):
        meeting = await committed(db, world)
        if change == "stop":
            meeting.stop_requested_at = datetime.now(UTC)
        elif change == "member_gone":
            await db.execute(
                update(User).where(User.id == world.ctx.user_id).values(is_active=False)
            )
        elif change == "connection_gone":
            meeting.sandbox_connection_id = None
        elif change == "connection_refused":

            async def refused(self, ctx, connection_id, *, ensure_default=True):
                raise BadRequestError(message="The sandbox connection is switched off")

            monkeypatch.setattr(SandboxConnectionService, "resolve", refused)
        else:
            world.connection.kind = "e2b"
        await db.commit()
        opened: list[dict[str, object]] = []

        await run_meeting(
            RunMeetingBot(organization_id=world.ctx.organization_id, meeting_id=meeting.id),
            sessions=sessions(db),
            open_page=opener(opened),
        )

        meeting = await reread(db, meeting)
        assert (meeting.leave_reason, meeting.status) == (reason, status)
        assert opened == []

    async def test_a_job_for_a_closed_or_foreign_meeting_does_nothing(self, db, world):
        meeting = await committed(db, world)
        meeting.status = MeetingStatus.ENDED.value
        await db.commit()
        opened: list[dict[str, object]] = []

        for organization_id in (world.ctx.organization_id, uuid.uuid4()):
            await run_meeting(
                RunMeetingBot(organization_id=organization_id, meeting_id=meeting.id),
                sessions=sessions(db),
                open_page=opener(opened),
            )

        assert opened == []
        assert (await reread(db, meeting)).leave_reason is None

    async def test_reports_after_the_row_closed_change_nothing(self, db, world):
        meeting = await committed(db, world)
        meeting.status = MeetingStatus.FAILED.value
        await db.commit()
        reports = runner._Reports(world.ctx.organization_id, meeting.id, sessions(db))

        await reports.admitted(as_account=False)

        assert (await reread(db, meeting)).joined_at is None


@dataclass
class FakeProvider:
    destroyed: list[str] = field(default_factory=list)

    async def __aenter__(self) -> FakeProvider:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None


class TestSweep:
    @pytest.fixture
    def sandbox(self, monkeypatch, world, db):
        provider = FakeProvider()

        async def destroy(target, name):
            provider.destroyed.append(name)

        async def resolve_for_teardown(self, ctx, connection_id):
            assert ctx.user_id is None and ctx.organization_id == world.ctx.organization_id
            row = await db.get(SandboxConnection, connection_id)
            return ResolvedConnection(row=row, token="sandbox-token")

        monkeypatch.setattr(runner._browser, "workspace", lambda target, **_: provider)
        monkeypatch.setattr(runner._browser, "destroy", destroy)
        monkeypatch.setattr(SandboxConnectionService, "resolve_for_teardown", resolve_for_teardown)
        return provider

    async def _stale(
        self, db: AsyncSession, meeting: Meeting, minutes: int = 10, *, picked_up: bool = True
    ) -> datetime:
        at = datetime.now(UTC) - timedelta(minutes=minutes)
        await db.execute(update(Meeting).where(Meeting.id == meeting.id).values(heartbeat_at=at))
        if picked_up:
            await db.execute(
                delete(BackgroundJob).where(BackgroundJob.dedupe_key == f"meeting:{meeting.id}")
            )
        await db.commit()
        return at

    async def test_a_meeting_whose_job_is_still_queued_is_left_until_it_is_too_late(
        self, db, world, sandbox
    ):
        meeting = await committed(db, world)
        await self._stale(db, meeting, picked_up=False)

        assert await reap(sessions=sessions(db)) == 0
        assert (await reread(db, meeting)).status == "joining"

        await db.execute(
            update(Meeting)
            .where(Meeting.id == meeting.id)
            .values(created_at=datetime.now(UTC) - runner.QUEUED_UP_TO - timedelta(minutes=1))
        )
        await db.commit()

        assert await reap(sessions=sessions(db)) == 1
        assert (await reread(db, meeting)).leave_reason == "reaped"

    async def test_a_bot_that_beats_while_the_sweep_closes_keeps_its_row_and_sandbox(
        self, db, world, sandbox, monkeypatch
    ):
        """The sweep read a silent row; the bot beat before the close landed."""
        meeting = await committed(db, world)
        await self._stale(db, meeting)
        real = meeting_repo.close_stale

        async def beat_first(session, meeting_id, **kwargs):
            async with sessions(db)() as bot_session:
                assert (
                    await meeting_repo.heartbeat(bot_session, meeting_id, at=datetime.now(UTC))
                    is not None
                )
            return await real(session, meeting_id, **kwargs)

        monkeypatch.setattr(runner.meeting_repo, "close_stale", beat_first)

        assert await reap(sessions=sessions(db)) == 0
        assert (await reread(db, meeting)).status == "joining"
        assert sandbox.destroyed == []

    async def test_a_silent_bot_is_closed_at_its_last_heartbeat_and_its_session_destroyed(
        self, db, world, sandbox
    ):
        silent = await committed(db, world)
        beating = await committed(db, world, url="https://meet.google.com/bbb-cccc-ddd")
        last = await self._stale(db, silent)

        assert await reap(sessions=sessions(db)) == 1

        silent, beating = await reread(db, silent), await reread(db, beating)
        assert (silent.status, silent.leave_reason) == ("failed", "reaped")
        assert silent.ended_at == last and silent.error == runner.REAPED_ERROR
        assert beating.status == "joining"
        assert sandbox.destroyed == [f"meeting-{silent.id.hex}"]

    async def test_a_session_that_cannot_be_torn_down_still_leaves_the_row_closed(
        self, db, world, sandbox, monkeypatch, caplog
    ):
        meeting = await committed(db, world)
        await self._stale(db, meeting)

        async def broken(target, name):
            raise RuntimeError("sandboxd down")

        monkeypatch.setattr(runner._browser, "destroy", broken)

        assert await reap(sessions=sessions(db)) == 1
        assert (await reread(db, meeting)).leave_reason == "reaped"
        assert "meeting_sandbox_teardown_failed" in caplog.text

    async def test_a_connection_no_longer_sandboxd_or_gone_is_not_torn_down(
        self, db, world, sandbox
    ):
        moved = await committed(db, world)
        orphaned = await committed(db, world, url="https://meet.google.com/bbb-cccc-ddd")
        orphaned.sandbox_connection_id = None
        await db.commit()
        await self._stale(db, moved)
        await self._stale(db, orphaned)
        world.connection.kind = "e2b"
        await db.commit()

        assert await reap(sessions=sessions(db)) == 2
        assert sandbox.destroyed == []

    async def test_one_row_that_fails_does_not_stop_the_rest(
        self, db, world, sandbox, monkeypatch, caplog
    ):
        first = await committed(db, world)
        second = await committed(db, world, url="https://meet.google.com/bbb-cccc-ddd")
        await self._stale(db, first, minutes=20)
        await self._stale(db, second)
        real = runner._reap_one

        async def flaky(organization_id, meeting_id, **kwargs):
            if meeting_id == first.id:
                raise RuntimeError("deadlock")
            return await real(organization_id, meeting_id, **kwargs)

        monkeypatch.setattr(runner, "_reap_one", flaky)

        assert await reap(sessions=sessions(db)) == 1
        assert (await reread(db, second)).leave_reason == "reaped"
        assert "meeting_reap_failed" in caplog.text

    async def test_a_row_that_beat_or_closed_since_it_was_listed_is_left(self, db, world, sandbox):
        meeting = await committed(db, world)
        before = datetime.now(UTC) - runner.STALE_AFTER
        organization_id = world.ctx.organization_id

        assert (
            await runner._reap_one(
                organization_id, meeting.id, before=before, sessions=sessions(db)
            )
            == 0
        )
        meeting.heartbeat_at = None
        await db.commit()
        assert (
            await runner._reap_one(
                organization_id, meeting.id, before=before, sessions=sessions(db)
            )
            == 0
        )
        meeting.status = MeetingStatus.ENDED.value
        await db.commit()
        assert (
            await runner._reap_one(
                organization_id, meeting.id, before=before, sessions=sessions(db)
            )
            == 0
        )
        assert (
            await runner._reap_one(uuid.uuid4(), meeting.id, before=before, sessions=sessions(db))
            == 0
        )
        assert sandbox.destroyed == []
