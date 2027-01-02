"""Which runs and pins make up a person's agent presence, against Postgres.

The service decides what a row means; which rows come back is the WHERE clause's
contract, and only the database can say which rows a WHERE returned: somebody
else's run, a builder's test, an eval case, a platform agent at work, a stale
ended run and another organization's run all must stay out.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.core.permissions import Perm
from app.db.models.agent import Agent, AgentKind
from app.db.models.agent_pin import AgentPin
from app.db.models.agent_run import (
    AgentRun,
    ApprovalStatus,
    RunStatus,
    RunSurface,
    ToolApproval,
)
from app.db.models.conversation import Conversation, Message
from app.db.models.conversation_member import ConversationMember
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.project import Project
from app.db.models.resource_grant import ResourceGrant
from app.db.models.user import User
from app.repositories import agent_presence_repo, agent_run_repo, organization_repo
from app.repositories.agent_presence import PendingCallKind
from app.services.agent_presence import AgentPresenceService
from app.services.authz import PrincipalService
from app.services.authz.types import Credential, Execution, Principal

pytestmark = pytest.mark.anyio

ACTIVE = (RunStatus.RUNNING.value, RunStatus.AWAITING_APPROVAL.value)
ENDED = (RunStatus.COMPLETED.value, RunStatus.FAILED.value)


async def _person(db: AsyncSession) -> User:
    user = User(
        id=uuid.uuid4(),
        email=f"{uuid.uuid4().hex}@example.com",
        hashed_password="x",
        is_active=True,
    )
    db.add(user)
    await db.flush()
    return user


async def _org(db: AsyncSession, owner: User) -> Organization:
    org = Organization(
        id=uuid.uuid4(),
        name="Acme",
        slug=f"acme-{uuid.uuid4().hex[:8]}",
        created_by_user_id=owner.id,
    )
    db.add(org)
    await db.flush()
    db.add(
        OrganizationMember(id=uuid.uuid4(), organization_id=org.id, user_id=owner.id, role="owner")
    )
    await db.flush()
    return org


async def _agent(
    db: AsyncSession,
    org: Organization,
    *,
    kind: AgentKind = AgentKind.AGENT,
    maker: User | None = None,
    status: str = "draft",
    edited_ago: timedelta = timedelta(0),
) -> Agent:
    at = datetime.now(UTC) - edited_ago
    agent = Agent(
        id=uuid.uuid4(),
        organization_id=org.id,
        slug=f"clerk-{uuid.uuid4().hex[:8]}",
        name="Clerk",
        draft_spec={},
        kind=kind.value,
        created_by_user_id=None if maker is None else maker.id,
        status=status,
        created_at=at,
        updated_at=at,
    )
    db.add(agent)
    await db.flush()
    return agent


async def _run(
    db: AsyncSession,
    org: Organization,
    agent: Agent,
    person: User | None,
    *,
    status: RunStatus,
    ended_ago: timedelta | None = None,
    chat: Conversation | None = None,
    surface: RunSurface = RunSurface.WEB,
    is_test: bool = False,
    publisher_fallback: bool = False,
    parent: AgentRun | None = None,
    age: timedelta = timedelta(minutes=5),
) -> AgentRun:
    now = datetime.now(UTC)
    run = AgentRun(
        id=uuid.uuid4(),
        organization_id=org.id,
        agent_id=agent.id,
        user_id=None if person is None else person.id,
        status=status.value,
        surface=surface.value,
        is_test=is_test,
        initiated_by_publisher_fallback=publisher_fallback,
        conversation_id=None if chat is None else chat.id,
        parent_run_id=None if parent is None else parent.id,
        started_at=now - age,
        created_at=now - age,
        ended_at=None if ended_ago is None else now - ended_ago,
    )
    db.add(run)
    await db.flush()
    return run


async def _chat(db: AsyncSession, org: Organization, person: User) -> Conversation:
    chat = Conversation(organization_id=org.id, user_id=person.id, title="Weekly report")
    db.add(chat)
    await db.flush()
    return chat


@pytest.mark.security
async def test_room_departure_hides_active_views_and_conversation_links(db: AsyncSession) -> None:
    person = await _person(db)
    org = await _org(db, person)
    agent = await _agent(db, org)
    chat = await _chat(db, org, person)
    chat.kind, chat.visibility = "room", "private"
    seat = ConversationMember(organization_id=org.id, conversation_id=chat.id, user_id=person.id)
    db.add(seat)
    run = await _run(db, org, agent, person, status=RunStatus.RUNNING, chat=chat)
    run.was_in_room = True
    await db.flush()

    async def visible() -> list[uuid.UUID]:
        rows = await agent_presence_repo.presence_runs(
            db,
            organization_id=org.id,
            user_id=person.id,
            active=ACTIVE,
            ended=ENDED,
            ended_since=datetime.now(UTC),
            limit=1,
        )
        return [row.run.id for row in rows]

    assert await visible() == [run.id]
    await db.delete(seat)
    await db.flush()
    assert await visible() == []
    assert not await agent_presence_repo.last_conversations(
        db,
        organization_id=org.id,
        user_id=person.id,
        agent_ids=[agent.id],
    )
    run.conversation_id = None
    await db.flush()
    assert await visible() == []


@pytest.mark.security
@pytest.mark.parametrize("closed_by", ["leaving the room", "switching rooms off"])
async def test_a_chat_that_quotes_a_room_leaves_every_list_with_the_room(
    db: AsyncSession, closed_by: str
) -> None:
    person = await _person(db)
    org = await _org(db, person)
    agent = await _agent(db, org)
    room, chat = await _chat(db, org, person), await _chat(db, org, person)
    room.kind, room.visibility = "room", "private"
    seat = ConversationMember(organization_id=org.id, conversation_id=room.id, user_id=person.id)
    db.add(seat)
    run = await _run(db, org, agent, person, status=RunStatus.RUNNING, chat=chat)
    run.source_room_ids = [room.id]
    await db.flush()

    async def listed() -> tuple[list[uuid.UUID], list[uuid.UUID], dict, dict]:
        whose = {"organization_id": org.id, "user_id": person.id}
        since = datetime.now(UTC) - timedelta(days=14)
        rows = await agent_presence_repo.presence_runs(
            db, **whose, active=ACTIVE, ended=ENDED, ended_since=since, limit=5
        )
        return (
            [row.run.id for row in rows],
            await agent_presence_repo.recent_agent_ids(db, **whose, since=since, limit=5),
            await agent_presence_repo.last_conversations(db, **whose, agent_ids=[agent.id]),
            await agent_presence_repo.last_active(db, **whose, agent_ids=[agent.id]),
        )

    assert await listed() == (
        [run.id],
        [agent.id],
        {agent.id: chat.id},
        {agent.id: run.created_at},
    )
    if closed_by == "leaving the room":
        await db.delete(seat)
        await db.flush()
    else:
        await organization_repo.set_rooms_enabled(db, org, enabled=False)

    assert await listed() == ([], [], {}, {})


async def test_only_the_persons_own_runs_worth_showing_come_back(db: AsyncSession) -> None:
    person = await _person(db)
    other = await _person(db)
    org = await _org(db, person)
    elsewhere = await _org(db, other)
    agent = await _agent(db, org)
    judge = await _agent(db, org, kind=AgentKind.JUDGE)
    foreign = await _agent(db, elsewhere)
    chat = await _chat(db, org, person)

    running = await _run(db, org, agent, person, status=RunStatus.RUNNING, chat=chat)
    parked = await _run(
        db, org, agent, person, status=RunStatus.AWAITING_APPROVAL, surface=RunSurface.SCHEDULE
    )
    finished = await _run(
        db, org, agent, person, status=RunStatus.COMPLETED, ended_ago=timedelta(hours=2), chat=chat
    )
    # Each of these is somebody else's errand, or no errand at all.
    await _run(db, org, agent, other, status=RunStatus.RUNNING)
    await _run(
        db,
        org,
        agent,
        person,
        status=RunStatus.RUNNING,
        surface=RunSurface.EMBED,
        publisher_fallback=True,
    )
    await _run(db, org, agent, person, status=RunStatus.RUNNING, is_test=True)
    await _run(db, org, agent, person, status=RunStatus.RUNNING, surface=RunSurface.EVAL)
    await _run(db, org, judge, person, status=RunStatus.RUNNING)
    await _run(db, elsewhere, foreign, person, status=RunStatus.RUNNING)
    # Ended, but with nothing to open, or too long ago, or cancelled.
    await _run(db, org, agent, person, status=RunStatus.COMPLETED, ended_ago=timedelta(hours=1))
    await _run(
        db, org, agent, person, status=RunStatus.FAILED, ended_ago=timedelta(days=9), chat=chat
    )
    await _run(
        db, org, agent, person, status=RunStatus.CANCELLED, ended_ago=timedelta(hours=1), chat=chat
    )

    rows = await agent_presence_repo.presence_runs(
        db,
        organization_id=org.id,
        user_id=person.id,
        active=ACTIVE,
        ended=ENDED,
        ended_since=datetime.now(UTC) - timedelta(days=7),
        limit=50,
    )

    assert {row.run.id for row in rows} == {running.id, parked.id, finished.id}
    titled = next(row for row in rows if row.run.id == running.id)
    assert titled.conversation_title == "Weekly report"
    assert titled.trigger_name is None
    assert (titled.project_id, titled.project_name) == (None, None)


async def test_a_waiting_run_outlasts_newer_runs_that_have_ended(db: AsyncSession) -> None:
    person = await _person(db)
    org = await _org(db, person)
    agent = await _agent(db, org)
    chat = await _chat(db, org, person)
    parked = await _run(
        db, org, agent, person, status=RunStatus.AWAITING_APPROVAL, age=timedelta(days=2)
    )
    for minutes in (1, 2, 3):
        await _run(
            db,
            org,
            agent,
            person,
            status=RunStatus.COMPLETED,
            ended_ago=timedelta(minutes=minutes),
            chat=chat,
            age=timedelta(minutes=minutes + 1),
        )

    rows = await agent_presence_repo.presence_runs(
        db,
        organization_id=org.id,
        user_id=person.id,
        active=ACTIVE,
        ended=ENDED,
        ended_since=datetime.now(UTC) - timedelta(days=7),
        limit=2,
    )

    assert rows[0].run.id == parked.id
    assert len(rows) == 2


async def test_only_calls_still_undecided_say_who_a_run_waits_for(db: AsyncSession) -> None:
    person = await _person(db)
    org, elsewhere = await _org(db, person), await _org(db, person)
    agent = await _agent(db, org)
    runs = [
        await _run(db, org, agent, person, status=RunStatus.AWAITING_APPROVAL) for _ in range(3)
    ]

    def call(run: AgentRun, status: ApprovalStatus, *, own: bool) -> ToolApproval:
        return ToolApproval(
            organization_id=org.id,
            run_id=run.id,
            agent_id=agent.id,
            tool_id="send_email",
            tool_args={},
            status=status.value,
            always_asks=own,
            platform_call=own,
        )

    db.add_all(
        [
            call(runs[0], ApprovalStatus.PENDING, own=False),
            call(runs[0], ApprovalStatus.PENDING, own=False),
            call(runs[0], ApprovalStatus.APPROVED, own=True),
            call(runs[1], ApprovalStatus.PENDING, own=True),
            call(runs[2], ApprovalStatus.PENDING, own=True),
        ]
    )
    await db.flush()
    asked = [runs[0].id, runs[1].id]

    kinds = await agent_presence_repo.pending_call_kinds(db, organization_id=org.id, run_ids=asked)

    assert sorted(kinds, key=lambda kind: kind.always_asks) == [
        PendingCallKind(
            run_id=runs[0].id, always_asks=False, platform_call=False, person_may_answer=False
        ),
        PendingCallKind(
            run_id=runs[1].id, always_asks=True, platform_call=True, person_may_answer=False
        ),
    ]
    assert not await agent_presence_repo.pending_call_kinds(
        db, organization_id=elsewhere.id, run_ids=asked
    )


async def test_a_run_in_a_project_chat_names_the_project(db: AsyncSession) -> None:
    person = await _person(db)
    org = await _org(db, person)
    agent = await _agent(db, org)
    project = Project(organization_id=org.id, owner_user_id=person.id, name="Launch")
    db.add(project)
    await db.flush()
    chat = await _chat(db, org, person)
    chat.project_id = project.id
    await db.flush()
    running = await _run(db, org, agent, person, status=RunStatus.RUNNING, chat=chat)

    (row,) = await agent_presence_repo.presence_runs(
        db,
        organization_id=org.id,
        user_id=person.id,
        active=ACTIVE,
        ended=ENDED,
        ended_since=datetime.now(UTC) - timedelta(days=7),
        limit=50,
    )

    assert row.run.id == running.id
    assert (row.project_id, row.project_name) == (project.id, "Launch")


async def test_a_delegated_run_names_the_agent_that_delegated_it(db: AsyncSession) -> None:
    person = await _person(db)
    org = await _org(db, person)
    coordinator = await _agent(db, org)
    specialist = await _agent(db, org)
    parent = await _run(db, org, coordinator, person, status=RunStatus.RUNNING)
    child = await _run(db, org, specialist, person, status=RunStatus.RUNNING, parent=parent)

    rows = await agent_presence_repo.presence_runs(
        db,
        organization_id=org.id,
        user_id=person.id,
        active=ACTIVE,
        ended=ENDED,
        ended_since=datetime.now(UTC) - timedelta(days=7),
        limit=50,
    )

    by_run = {row.run.id: row for row in rows}
    assert by_run[child.id].parent_agent_id == coordinator.id
    assert by_run[parent.id].parent_agent_id is None


async def test_recent_agents_are_the_persons_latest_top_level_runs(db: AsyncSession) -> None:
    person = await _person(db)
    org = await _org(db, person)
    older, newer, delegate = await _agent(db, org), await _agent(db, org), await _agent(db, org)
    first = await _run(
        db,
        org,
        older,
        person,
        status=RunStatus.COMPLETED,
        age=timedelta(days=2),
        ended_ago=timedelta(days=2),
    )
    await _run(db, org, newer, person, status=RunStatus.COMPLETED, age=timedelta(hours=1))
    # Only reached through a delegation: the person never chose it.
    await _run(db, org, delegate, person, status=RunStatus.COMPLETED, parent=first)
    # Older than the window.
    stale = await _agent(db, org)
    await _run(db, org, stale, person, status=RunStatus.COMPLETED, age=timedelta(days=30))
    guest_agent = await _agent(db, org)
    await _run(
        db,
        org,
        guest_agent,
        person,
        status=RunStatus.COMPLETED,
        surface=RunSurface.EMBED,
        publisher_fallback=True,
    )

    recent = await agent_presence_repo.recent_agent_ids(
        db,
        organization_id=org.id,
        user_id=person.id,
        since=datetime.now(UTC) - timedelta(days=14),
        limit=5,
    )

    assert recent == [newer.id, older.id]


async def test_own_agents_are_the_ones_the_person_made_and_edited_lately(
    db: AsyncSession,
) -> None:
    person = await _person(db)
    org = await _org(db, person)
    other = await _person(db)
    older = await _agent(db, org, maker=person, edited_ago=timedelta(days=3))
    newer = await _agent(db, org, maker=person, status="published", edited_ago=timedelta(hours=1))
    await _agent(db, org, maker=person, status="archived")
    await _agent(db, org, maker=person, edited_ago=timedelta(days=30))
    await _agent(db, org, maker=person, kind=AgentKind.JUDGE)
    await _agent(db, org, maker=other)

    own = await agent_presence_repo.own_agent_ids(
        db,
        organization_id=org.id,
        user_id=person.id,
        since=datetime.now(UTC) - timedelta(days=14),
        limit=5,
    )

    assert own == [newer.id, older.id]


async def test_the_last_chat_is_the_persons_latest_open_one_with_the_agent(
    db: AsyncSession,
) -> None:
    person = await _person(db)
    org = await _org(db, person)
    agent, quiet = await _agent(db, org), await _agent(db, org)
    old_chat, new_chat, archived = (
        await _chat(db, org, person),
        await _chat(db, org, person),
        await _chat(db, org, person),
    )
    archived.is_archived = True
    await _run(
        db, org, agent, person, status=RunStatus.COMPLETED, chat=old_chat, age=timedelta(days=2)
    )
    await _run(
        db, org, agent, person, status=RunStatus.COMPLETED, chat=new_chat, age=timedelta(hours=2)
    )
    await _run(
        db, org, agent, person, status=RunStatus.COMPLETED, chat=archived, age=timedelta(minutes=1)
    )
    # Somebody else's chat with the same agent is not the person's.
    other = await _person(db)
    await _run(db, org, agent, other, status=RunStatus.COMPLETED, chat=await _chat(db, org, other))

    last = await agent_presence_repo.last_conversations(
        db, organization_id=org.id, user_id=person.id, agent_ids=[agent.id, quiet.id]
    )

    assert last == {agent.id: new_chat.id}
    active = await agent_presence_repo.last_active(
        db, organization_id=org.id, user_id=person.id, agent_ids=[agent.id, quiet.id]
    )
    # The archived chat's run was the latest, and an idle row says so; the other
    # person's later run is not this person's.
    assert set(active) == {agent.id}
    assert datetime.now(UTC) - active[agent.id] < timedelta(minutes=5)
    assert (
        await agent_presence_repo.last_active(
            db, organization_id=org.id, user_id=person.id, agent_ids=[]
        )
        == {}
    )


async def test_an_explicit_grant_allows_a_pin_without_org_wide_agent_view(db: AsyncSession) -> None:
    person = await _person(db)
    org = await _org(db, person)
    shared, private = await _agent(db, org), await _agent(db, org)
    grant = ResourceGrant(
        organization_id=org.id,
        resource_type="agent",
        resource_id=shared.id,
        subject_user_id=person.id,
        level="read",
    )
    db.add(grant)
    await db.flush()
    ctx = Principal(
        user_id=person.id,
        organization_id=org.id,
        active_member_role="no-agent-view",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    assert not PrincipalService.holds(ctx, Perm.AGENTS_VIEW)
    service = AgentPresenceService(db)

    await service.set_pin(ctx, shared.id, pinned=True)
    with pytest.raises(NotFoundError):
        await service.set_pin(ctx, private.id, pinned=True)
    assert await agent_presence_repo.pinned_agent_ids(db, user_id=person.id) == [shared.id]

    await db.delete(grant)
    await db.flush()
    await service.set_pin(ctx, shared.id, pinned=False)
    assert await agent_presence_repo.pinned_agent_ids(db, user_id=person.id) == []


async def test_a_pin_is_one_row_however_often_it_is_set(db: AsyncSession) -> None:
    person = await _person(db)
    org = await _org(db, person)
    first, second = await _agent(db, org), await _agent(db, org)

    await agent_presence_repo.set_pin(db, user_id=person.id, agent_id=first.id, pinned=True)
    await agent_presence_repo.set_pin(db, user_id=person.id, agent_id=second.id, pinned=True)
    await agent_presence_repo.set_pin(db, user_id=person.id, agent_id=first.id, pinned=True)
    assert set(await agent_presence_repo.pinned_agent_ids(db, user_id=person.id)) == {
        first.id,
        second.id,
    }

    await agent_presence_repo.set_pin(db, user_id=person.id, agent_id=first.id, pinned=False)
    await agent_presence_repo.set_pin(db, user_id=person.id, agent_id=first.id, pinned=False)
    assert await agent_presence_repo.pinned_agent_ids(db, user_id=person.id) == [second.id]


async def test_a_deleted_agent_takes_its_pins_with_it(db: AsyncSession) -> None:
    person = await _person(db)
    org = await _org(db, person)
    agent = await _agent(db, org)
    await agent_presence_repo.set_pin(db, user_id=person.id, agent_id=agent.id, pinned=True)

    await db.delete(agent)
    await db.flush()

    assert (await db.execute(select(AgentPin))).scalars().all() == []


async def test_a_beat_writes_the_step_only_while_the_run_is_running(db: AsyncSession) -> None:
    person = await _person(db)
    org = await _org(db, person)
    agent = await _agent(db, org)
    live = await _run(db, org, agent, person, status=RunStatus.RUNNING)
    ended = await _run(db, org, agent, person, status=RunStatus.COMPLETED, ended_ago=timedelta(0))
    at = datetime.now(UTC)

    for run in (live, ended):
        await agent_run_repo.beat_run(db, run_id=run.id, at=at, step="web_fetch", step_at=at)
    await db.flush()
    for run in (live, ended):
        await db.refresh(run)

    assert (live.current_step, live.current_step_at) == ("web_fetch", at)
    assert (ended.current_step, ended.current_step_at) == (None, None)


async def test_an_answer_head_is_the_start_of_each_runs_last_answer(db: AsyncSession) -> None:
    person = await _person(db)
    org = await _org(db, person)
    agent = await _agent(db, org)
    chat = await _chat(db, org, person)
    answered = await _run(db, org, agent, person, status=RunStatus.COMPLETED, chat=chat)
    silent = await _run(db, org, agent, person, status=RunStatus.COMPLETED, chat=chat)
    other = await _run(db, org, agent, person, status=RunStatus.COMPLETED, chat=chat)
    for role, content, run in (
        ("user", "How is Q4?", answered),
        ("assistant", "First draft.", answered),
        ("assistant", "Q4 spend is 6% over plan, mostly travel.", answered),
        ("assistant", "Not asked about.", other),
    ):
        db.add(Message(conversation_id=chat.id, run_id=run.id, role=role, content=content))
        await db.flush()

    heads = await agent_presence_repo.answer_heads(db, run_ids=[answered.id, silent.id], length=13)

    assert heads == {answered.id: "Q4 spend is 6"}
    assert await agent_presence_repo.answer_heads(db, run_ids=[], length=13) == {}
