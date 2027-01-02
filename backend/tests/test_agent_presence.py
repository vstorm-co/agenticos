"""A person's agents, and what each is doing for them now.

The queries are proved against Postgres in
`tests/integration/test_agent_presence.py`; these cover what the service makes
of the rows: each run's state and place, which ended runs still count, the order,
and that an agent the person cannot see is never shown.
"""

from collections.abc import Collection
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest

from app.agents.ask_user import QuestionItem
from app.core.exceptions import AuthorizationError, NotFoundError
from app.core.permissions import OrgRoleName
from app.db.models.agent_run import AgentRun, RunStatus, RunSurface
from app.repositories.agent_presence import PendingCallKind, PresenceRunRow
from app.schemas.agent import ParkedCall, ParkedQuestion
from app.services import agent_presence as module
from app.services.agent_presence import HEADLINE_LENGTH, RUNS_PER_AGENT, AgentPresenceService
from app.services.authz.types import Credential, Execution, Principal

pytestmark = pytest.mark.anyio
NOW = datetime.now(UTC)


def _ctx(role: OrgRoleName = OrgRoleName.MEMBER) -> Principal:
    return Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role=role,
        credential=Credential.SESSION,
        execution=Execution.REQUEST,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        account_is_app_admin=False,
    )


def _agent(name: str, status: str = "published") -> Any:
    return SimpleNamespace(
        id=uuid4(),
        name=name,
        slug=name.lower().replace(" ", "-"),
        has_avatar=False,
        avatar_color=3,
        status=status,
        description=f"{name} for the team",
    )


def _row(
    agent: Any,
    status: RunStatus,
    *,
    step: str | None = None,
    surface: RunSurface = RunSurface.WEB,
    conversation_id: UUID | None = None,
    title: str | None = "Weekly report",
    trigger: tuple[UUID, str] | None = None,
    parent_agent: UUID | None = None,
    age: timedelta = timedelta(minutes=2),
    project: tuple[UUID, str] | None = None,
) -> PresenceRunRow:
    run = AgentRun(
        id=uuid4(),
        agent_id=agent.id,
        status=status.value,
        current_step=step,
        current_step_at=NOW if step else None,
        started_at=NOW - age,
        created_at=NOW - age,
        ended_at=None if status in (RunStatus.RUNNING,) else NOW,
        parent_run_id=uuid4() if parent_agent else None,
        surface=surface.value,
        trigger_id=trigger[0] if trigger else None,
        conversation_id=conversation_id or uuid4(),
    )
    return PresenceRunRow(
        run=run,
        conversation_title=title,
        trigger_name=trigger[1] if trigger else None,
        parent_agent_id=parent_agent,
        project_id=project[0] if project else None,
        project_name=project[1] if project else None,
    )


@pytest.fixture
def repos(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """The repositories at their boundary; every agent visible unless a test hides one."""
    fakes = SimpleNamespace(
        rows=[],
        unread=set(),
        read={},
        pinned=[],
        recent=[],
        own=[],
        last={},
        active={},
        agents={},
        hidden=set(),
        set_pin=AsyncMock(),
        authorize=AsyncMock(return_value=SimpleNamespace(allowed=True)),
        heads={},
        head_runs=[],
        parked={},
        kinds=[],
        kind_reads=[],
        asked={},
        views={},
    )

    async def latest_view(run_id: str) -> str | None:
        return fakes.views.get(run_id)

    async def answer_heads(*_a: object, run_ids: list[UUID], **_k: object) -> dict[UUID, str]:
        fakes.head_runs.extend(run_ids)
        return {run_id: head for run_id, head in fakes.heads.items() if run_id in run_ids}

    async def pending_call_kinds(
        *_a: object, run_ids: Collection[UUID], **_k: object
    ) -> list[PendingCallKind]:
        fakes.kind_reads.append(set(run_ids))
        return [kind for kind in fakes.kinds if kind.run_id in run_ids]

    class Runner:
        def __init__(self, _db: object) -> None:
            pass

        async def parked_calls(self, _ctx: object, run: AgentRun, *, for_decision: bool) -> Any:
            assert for_decision
            return fakes.parked.get(run.id, [])

        async def parked_questions(self, _ctx: object, run: AgentRun) -> Any:
            return fakes.asked.get(run.id, [])

    async def presence_runs(*_a: object, **_k: object) -> list[PresenceRunRow]:
        return fakes.rows

    async def unread_ids(*_a: object, conversation_ids: set[UUID], **_k: object) -> set[UUID]:
        return fakes.unread & set(conversation_ids)

    async def read_times(
        *_a: object, conversation_ids: set[UUID], **_k: object
    ) -> dict[UUID, datetime]:
        return {key: at for key, at in fakes.read.items() if key in conversation_ids}

    async def pinned_agent_ids(*_a: object, **_k: object) -> list[UUID]:
        return fakes.pinned

    async def recent_agent_ids(*_a: object, **_k: object) -> list[UUID]:
        return fakes.recent

    async def own_agent_ids(*_a: object, **_k: object) -> list[UUID]:
        return fakes.own

    async def last_conversations(
        *_a: object, agent_ids: list[UUID], **_k: object
    ) -> dict[UUID, UUID]:
        return {key: value for key, value in fakes.last.items() if key in agent_ids}

    async def last_active(*_a: object, agent_ids: list[UUID], **_k: object) -> dict[UUID, datetime]:
        return {key: value for key, value in fakes.active.items() if key in agent_ids}

    async def paginate_listing(
        *_a: object, only_ids: list[UUID], **_k: object
    ) -> tuple[list[Any], int]:
        found = [fakes.agents[i] for i in only_ids if i in fakes.agents and i not in fakes.hidden]
        return (found, len(found))

    async def filter_query(_self: object, _principal: object, _action: object, query: object):
        return query

    monkeypatch.setattr(module.agent_presence_repo, "presence_runs", presence_runs)
    monkeypatch.setattr(module.agent_presence_repo, "pending_call_kinds", pending_call_kinds)
    monkeypatch.setattr(module.agent_presence_repo, "pinned_agent_ids", pinned_agent_ids)
    monkeypatch.setattr(module.agent_presence_repo, "recent_agent_ids", recent_agent_ids)
    monkeypatch.setattr(module.agent_presence_repo, "own_agent_ids", own_agent_ids)
    monkeypatch.setattr(module.agent_presence_repo, "last_conversations", last_conversations)
    monkeypatch.setattr(module.agent_presence_repo, "last_active", last_active)
    monkeypatch.setattr(module.agent_presence_repo, "set_pin", fakes.set_pin)
    monkeypatch.setattr(module.conversation_repo, "unread_ids", unread_ids)
    monkeypatch.setattr(module.conversation_repo, "read_times", read_times)
    monkeypatch.setattr(module.agent_repo, "paginate_listing", paginate_listing)
    monkeypatch.setattr(module.agent_repo, "listing_select", MagicMock())
    monkeypatch.setattr("app.services.authz.engine.AuthorizationService.filter_query", filter_query)
    monkeypatch.setattr("app.services.authz.engine.AuthorizationService.authorize", fakes.authorize)
    monkeypatch.setattr(module.agent_presence_repo, "answer_heads", answer_heads)
    monkeypatch.setattr(module, "AgentRunnerService", Runner)
    monkeypatch.setattr(module.live_browse, "latest_view", latest_view)
    return fakes


def _known(repos: SimpleNamespace, *agents: Any) -> None:
    for agent in agents:
        repos.agents[agent.id] = agent


async def test_a_running_run_is_working_in_a_tool_and_thinking_without_one(
    repos: SimpleNamespace,
) -> None:
    tooling, reasoning = (_agent("AgenticOS"), _agent("Architect"))
    _known(repos, tooling, reasoning)
    repos.rows = [
        _row(tooling, RunStatus.RUNNING, step="search_knowledge"),
        _row(reasoning, RunStatus.RUNNING),
    ]
    result = await AgentPresenceService(AsyncMock()).for_person(_ctx())
    by_name = {item.name: item for item in result.items}
    working = by_name["AgenticOS"].runs[0]
    assert (working.state, working.step, working.place) == ("working", "search_knowledge", "chat")
    assert working.step_started_at == NOW
    assert by_name["Architect"].state == "thinking"
    assert by_name["Architect"].runs[0].step is None


async def test_turns_of_one_chat_are_that_chat_once(repos: SimpleNamespace) -> None:
    """Three answered turns of one chat counted as three and listed the chat three times."""
    agent = _agent("AgenticOS")
    _known(repos, agent)
    chat, other = uuid4(), uuid4()
    repos.unread = {chat, other}
    repos.rows = [
        _row(agent, RunStatus.COMPLETED, conversation_id=chat, age=timedelta(minutes=1)),
        _row(agent, RunStatus.RUNNING, conversation_id=chat, age=timedelta(minutes=3)),
        _row(agent, RunStatus.COMPLETED, conversation_id=chat, age=timedelta(minutes=5)),
        _row(agent, RunStatus.COMPLETED, conversation_id=other, age=timedelta(minutes=7)),
    ]

    (item,) = (await AgentPresenceService(AsyncMock()).for_person(_ctx())).items

    assert [(run.conversation_id, run.state) for run in item.runs] == [
        (chat, "thinking"),
        (other, "done"),
    ]


@pytest.mark.parametrize(
    ("latest", "unread", "expected"),
    [
        (RunStatus.RUNNING, False, "thinking"),
        (RunStatus.AWAITING_APPROVAL, True, "waiting"),
        (RunStatus.COMPLETED, True, "done"),
        (RunStatus.COMPLETED, False, "idle"),
        (RunStatus.FAILED, False, "stopped"),
    ],
)
async def test_old_failure_cannot_resurface_after_a_new_turn_in_the_same_chat(
    repos: SimpleNamespace, latest: RunStatus, unread: bool, expected: str
) -> None:
    agent = _agent("Writer")
    _known(repos, agent)
    chat = uuid4()
    previous = _row(agent, RunStatus.FAILED, conversation_id=chat, age=timedelta(hours=1))
    # A stale-run sweep may close the older turn after the new reply has been read.
    previous.run.ended_at = NOW + timedelta(seconds=1)
    current = _row(agent, latest, conversation_id=chat)
    repos.rows = [current, previous]
    repos.recent = [agent.id]
    repos.unread = {chat} if unread else set()

    (item,) = (await AgentPresenceService(AsyncMock()).for_person(_ctx())).items

    assert item.state == expected
    assert [run.run_id for run in item.runs] == ([] if expected == "idle" else [current.run.id])


async def test_new_reply_only_supersedes_failures_for_that_agent_and_chat(
    repos: SimpleNamespace,
) -> None:
    author, reviewer = _agent("Writer"), _agent("Reviewer")
    _known(repos, author, reviewer)
    chat, other = uuid4(), uuid4()
    repos.rows = [
        _row(author, RunStatus.COMPLETED, conversation_id=chat),
        _row(reviewer, RunStatus.FAILED, conversation_id=chat),
        _row(author, RunStatus.FAILED, conversation_id=other),
    ]

    result = await AgentPresenceService(AsyncMock()).for_person(_ctx())

    assert {(item.agent_id, item.runs[0].conversation_id) for item in result.items} == {
        (author.id, other),
        (reviewer.id, chat),
    }


async def test_runs_with_no_chat_each_stand_for_themselves(repos: SimpleNamespace) -> None:
    agent = _agent("Scheduler")
    _known(repos, agent)
    first = _row(agent, RunStatus.RUNNING, age=timedelta(minutes=1))
    second = _row(agent, RunStatus.RUNNING, age=timedelta(minutes=2))
    first.run.conversation_id = second.run.conversation_id = None
    repos.rows = [first, second]

    (item,) = (await AgentPresenceService(AsyncMock()).for_person(_ctx())).items

    assert [run.run_id for run in item.runs] == [first.run.id, second.run.id]


async def test_an_idle_agent_says_when_it_last_ran_or_what_it_is(repos: SimpleNamespace) -> None:
    used, new = _agent("Sales recap"), _agent("Legal reviewer")
    _known(repos, used, new)
    repos.pinned = [used.id, new.id]
    repos.active = {used.id: NOW - timedelta(hours=2)}

    items = {i.name: i for i in (await AgentPresenceService(AsyncMock()).for_person(_ctx())).items}

    assert (items["Sales recap"].state, items["Sales recap"].last_active_at) == (
        "idle",
        NOW - timedelta(hours=2),
    )
    assert items["Legal reviewer"].last_active_at is None
    assert items["Legal reviewer"].description == "Legal reviewer for the team"


async def test_a_parked_run_says_what_it_waits_for(repos: SimpleNamespace) -> None:
    approver, asker = (_agent("Sales Researcher"), _agent("Support Triage"))
    _known(repos, approver, asker)
    repos.rows = [
        _row(approver, RunStatus.AWAITING_APPROVAL),
        _row(asker, RunStatus.AWAITING_ANSWER),
    ]
    result = await AgentPresenceService(AsyncMock()).for_person(_ctx())
    assert {(i.name, i.state, i.runs[0].waiting_for) for i in result.items} == {
        ("Sales Researcher", "waiting", "approval"),
        ("Support Triage", "waiting", "answer"),
    }


async def test_a_waiting_run_carries_what_it_asks_to_settle_it_in_the_row(
    repos: SimpleNamespace,
) -> None:
    approver, asker = (_agent("Sales Researcher"), _agent("Support Triage"))
    _known(repos, approver, asker)
    parked, asking = (
        _row(approver, RunStatus.AWAITING_APPROVAL),
        _row(asker, RunStatus.AWAITING_ANSWER),
    )
    repos.rows = [parked, asking]
    call = ParkedCall(id=uuid4(), tool_name="send_email", tool_args={"to": "ana@example.com"})
    question = ParkedQuestion(
        tool_call_id="call-1", questions=[QuestionItem(question="Which region?")]
    )
    repos.parked = {parked.run.id: [call]}
    repos.asked = {asking.run.id: [question]}
    result = await AgentPresenceService(AsyncMock()).for_person(_ctx())
    by_name = {item.name: item.runs[0] for item in result.items}
    assert by_name["Sales Researcher"].approvals == [call]
    assert by_name["Sales Researcher"].questions == []
    assert by_name["Support Triage"].questions == [question]
    assert by_name["Support Triage"].approvals == []
    assert repos.head_runs == []


async def test_a_run_under_way_offers_the_screen_it_has_open(repos: SimpleNamespace) -> None:
    browsing, parked, done = (_agent("Browser"), _agent("Signer"), _agent("Done"))
    _known(repos, browsing, parked, done)
    running = _row(browsing, RunStatus.RUNNING, step="browser_click")
    waiting = _row(parked, RunStatus.AWAITING_APPROVAL)
    ended = _row(done, RunStatus.COMPLETED)
    repos.rows = [running, waiting, ended]
    repos.unread = {ended.run.conversation_id}
    repos.views = {str(row.run.id): f"call-{index}" for index, row in enumerate(repos.rows)}
    result = await AgentPresenceService(AsyncMock()).for_person(_ctx())
    views = {item.name: item.runs[0].live_view for item in result.items}
    assert views == {"Browser": "call-0", "Signer": "call-1", "Done": None}


async def test_an_ended_run_says_in_one_line_what_came_of_it(repos: SimpleNamespace) -> None:
    finance, legal, quiet = (_agent("Finance"), _agent("Legal"), _agent("Quiet"))
    _known(repos, finance, legal, quiet)
    done = _row(finance, RunStatus.COMPLETED)
    stopped = _row(legal, RunStatus.FAILED)
    stopped.run.error = "Budget of $5 reached.\nTraceback follows"
    silent = _row(quiet, RunStatus.COMPLETED)
    repos.rows = [done, stopped, silent]
    repos.unread = {row.run.conversation_id for row in repos.rows}
    repos.heads = {done.run.id: "\n## **Q4 spend** is 6% over plan\n\nDetails below."}
    result = await AgentPresenceService(AsyncMock()).for_person(_ctx())
    by_name = {item.name: item.runs[0].headline for item in result.items}
    assert by_name == {
        "Finance": "Q4 spend is 6% over plan",
        "Legal": "Budget of $5 reached.",
        "Quiet": None,
    }
    assert set(repos.head_runs) == {done.run.id, silent.run.id}


async def test_a_long_headline_is_cut_with_an_ellipsis(repos: SimpleNamespace) -> None:
    agent = _agent("Writer")
    _known(repos, agent)
    row = _row(agent, RunStatus.COMPLETED)
    repos.rows, repos.unread = ([row], {row.run.conversation_id})
    repos.heads = {row.run.id: "word " * 100}
    result = await AgentPresenceService(AsyncMock()).for_person(_ctx())
    headline = result.items[0].runs[0].headline
    assert headline is not None
    assert len(headline) == HEADLINE_LENGTH
    assert headline.endswith("…")


async def test_an_ended_run_counts_only_while_its_answer_is_unopened(
    repos: SimpleNamespace,
) -> None:
    finance, legal, writer = (_agent("Finance"), _agent("Legal"), _agent("Writer"))
    _known(repos, finance, legal, writer)
    unopened, failed, opened = (uuid4(), uuid4(), uuid4())
    repos.rows = [
        _row(finance, RunStatus.COMPLETED, conversation_id=unopened),
        _row(legal, RunStatus.BUDGET_EXCEEDED, conversation_id=failed),
        _row(writer, RunStatus.COMPLETED, conversation_id=opened),
    ]
    repos.unread = {unopened, failed}
    result = await AgentPresenceService(AsyncMock()).for_person(_ctx())
    assert [(i.name, i.state) for i in result.items] == [("Legal", "stopped"), ("Finance", "done")]


async def test_a_stopped_run_with_no_answer_stays_until_opened_after_it_stopped(
    repos: SimpleNamespace,
) -> None:
    never, before, after = (_agent("Never"), _agent("Before"), _agent("After"))
    _known(repos, never, before, after)
    repos.rows = [_row(agent, RunStatus.FAILED) for agent in (never, before, after)]
    repos.read = {
        repos.rows[1].run.conversation_id: NOW - timedelta(minutes=5),
        repos.rows[2].run.conversation_id: NOW + timedelta(minutes=1),
    }
    result = await AgentPresenceService(AsyncMock()).for_person(_ctx())
    assert sorted((i.name, i.state) for i in result.items) == [
        ("Before", "stopped"),
        ("Never", "stopped"),
    ]


async def test_a_finished_run_without_a_chat_is_not_shown(repos: SimpleNamespace) -> None:
    agent = _agent("Scheduler")
    _known(repos, agent)
    finished = _row(agent, RunStatus.FAILED)
    finished.run.conversation_id = None
    repos.rows = [finished]
    result = await AgentPresenceService(AsyncMock()).for_person(_ctx())
    assert result.items == []


async def test_the_place_names_where_the_work_happens(repos: SimpleNamespace) -> None:
    coordinator, specialist = (_agent("AgenticOS"), _agent("Legal Reviewer"))
    _known(repos, coordinator, specialist)
    routine = (uuid4(), "Morning briefing")
    repos.rows = [
        _row(specialist, RunStatus.RUNNING, parent_agent=coordinator.id, age=timedelta(minutes=1)),
        _row(coordinator, RunStatus.RUNNING, surface=RunSurface.SCHEDULE, trigger=routine),
        _row(coordinator, RunStatus.RUNNING, surface=RunSurface.SLACK, title="#support"),
        _row(coordinator, RunStatus.RUNNING, surface=RunSurface.API, title=None),
    ]
    result = await AgentPresenceService(AsyncMock()).for_person(_ctx())
    by_name = {item.name: item for item in result.items}
    delegated = by_name["Legal Reviewer"].runs[0]
    assert (delegated.place, delegated.for_agent_id) == ("delegation", coordinator.id)
    places = {(run.place, run.place_label) for run in by_name["AgenticOS"].runs}
    assert places == {("routine", "Morning briefing"), ("channel", "#support"), ("api", None)}
    assert all(run.for_agent_id is None for run in by_name["AgenticOS"].runs)


async def test_a_run_in_a_project_names_its_project(repos: SimpleNamespace) -> None:
    agent = _agent("Analyst")
    _known(repos, agent)
    launch = (uuid4(), "Q1 launch")
    repos.rows = [_row(agent, RunStatus.RUNNING, project=launch), _row(agent, RunStatus.RUNNING)]
    result = await AgentPresenceService(AsyncMock()).for_person(_ctx())
    assert {(run.project_id, run.project_name) for run in result.items[0].runs} == {
        launch,
        (None, None),
    }


async def test_the_most_demanding_agent_comes_first_then_pinned_then_recent(
    repos: SimpleNamespace,
) -> None:
    busy, waiting, pinned, recent = (
        _agent("Busy"),
        _agent("Waiting"),
        _agent("Pinned"),
        _agent("Recent"),
    )
    _known(repos, busy, waiting, pinned, recent)
    repos.rows = [_row(busy, RunStatus.RUNNING), _row(waiting, RunStatus.AWAITING_APPROVAL)]
    repos.pinned = [pinned.id]
    repos.recent = [recent.id, busy.id]
    result = await AgentPresenceService(AsyncMock()).for_person(_ctx())
    assert [(i.name, i.state, i.pinned) for i in result.items] == [
        ("Waiting", "waiting", False),
        ("Busy", "thinking", False),
        ("Pinned", "idle", True),
        ("Recent", "idle", False),
    ]
    assert result.total == 4


async def test_an_agent_lists_its_most_demanding_runs_first_and_only_a_few(
    repos: SimpleNamespace,
) -> None:
    agent = _agent("AgenticOS")
    _known(repos, agent)
    repos.rows = [
        _row(agent, RunStatus.RUNNING, age=timedelta(minutes=n)) for n in range(RUNS_PER_AGENT + 2)
    ]
    repos.rows.append(_row(agent, RunStatus.AWAITING_APPROVAL, age=timedelta(hours=3)))
    result = await AgentPresenceService(AsyncMock()).for_person(_ctx())
    runs = result.items[0].runs
    assert len(runs) == RUNS_PER_AGENT
    assert runs[0].state == "waiting"
    assert [run.started_at for run in runs[1:]] == sorted(
        (run.started_at for run in runs[1:]), reverse=True
    )


def _parked(
    repos: SimpleNamespace, ctx: Principal, agent: Any, *, theirs: bool, hours: int
) -> UUID:
    """A run of the reader's parked on a call: one only they may answer, or an administrator's."""
    row = _row(agent, RunStatus.AWAITING_APPROVAL, age=timedelta(hours=hours))
    row.run.user_id = ctx.user_id
    repos.rows.append(row)
    repos.kinds.append(
        PendingCallKind(
            run_id=row.run.id, always_asks=theirs, platform_call=theirs, person_may_answer=False
        )
    )
    return row.run.id


async def test_a_run_waiting_for_the_reader_comes_before_newer_ones_waiting_for_others(
    repos: SimpleNamespace,
) -> None:
    ctx, agent = _ctx(), _agent("Legal")
    _known(repos, agent)
    others = [_parked(repos, ctx, agent, theirs=False, hours=n) for n in range(RUNS_PER_AGENT)]
    call = _parked(repos, ctx, agent, theirs=True, hours=20)
    question = _row(agent, RunStatus.AWAITING_ANSWER, age=timedelta(hours=30))
    repos.rows += [question, _row(agent, RunStatus.FAILED)]

    result = await AgentPresenceService(AsyncMock()).for_person(ctx)

    assert [run.run_id for run in result.items[0].runs] == [
        call,
        question.run.id,
        *others[: RUNS_PER_AGENT - 2],
    ]


async def test_somebody_who_decides_for_everybody_reads_the_newest_waiting_run_first(
    repos: SimpleNamespace,
) -> None:
    ctx, agent = _ctx(OrgRoleName.ADMIN), _agent("Legal")
    _known(repos, agent)
    newer = _parked(repos, ctx, agent, theirs=False, hours=1)
    older = _parked(repos, ctx, agent, theirs=True, hours=2)

    result = await AgentPresenceService(AsyncMock()).for_person(ctx)

    assert [run.run_id for run in result.items[0].runs] == [newer, older]


async def test_an_agent_waiting_for_the_reader_comes_before_one_waiting_for_others(
    repos: SimpleNamespace,
) -> None:
    ctx = _ctx()
    others, theirs, stopped = _agent("Others"), _agent("Theirs"), _agent("Stopped")
    _known(repos, others, theirs, stopped)
    waiting = {
        _parked(repos, ctx, others, theirs=False, hours=1),
        _parked(repos, ctx, theirs, theirs=True, hours=2),
    }
    repos.rows.append(_row(stopped, RunStatus.FAILED))

    result = await AgentPresenceService(AsyncMock()).for_person(ctx)

    assert [item.name for item in result.items] == ["Theirs", "Others", "Stopped"]
    assert repos.kind_reads == [waiting]


async def test_an_agent_the_person_is_building_is_shown_as_a_draft_after_the_rest(
    repos: SimpleNamespace,
) -> None:
    """A draft has never run, so only its maker's recent edits bring it to the list."""
    recent, draft = _agent("Recent"), _agent("Scout", status="draft")
    _known(repos, recent, draft)
    repos.recent = [recent.id]
    repos.own = [draft.id, recent.id]

    result = await AgentPresenceService(AsyncMock()).for_person(_ctx())

    assert [(i.name, i.draft) for i in result.items] == [("Recent", False), ("Scout", True)]


async def test_an_agent_carries_the_persons_last_chat_with_it(repos: SimpleNamespace) -> None:
    talked, never = _agent("Talked"), _agent("Never")
    _known(repos, talked, never)
    repos.recent = [talked.id, never.id]
    chat = uuid4()
    repos.last = {talked.id: chat}

    result = await AgentPresenceService(AsyncMock()).for_person(_ctx())

    assert {i.name: i.last_conversation_id for i in result.items} == {
        "Talked": chat,
        "Never": None,
    }


async def test_an_agent_the_person_cannot_see_is_never_shown(repos: SimpleNamespace) -> None:
    """A grant withdrawn after the run, or after the pin, takes the agent out."""
    kept, withdrawn = (_agent("Kept"), _agent("Withdrawn"))
    _known(repos, kept, withdrawn)
    repos.hidden = {withdrawn.id}
    repos.rows = [_row(withdrawn, RunStatus.RUNNING)]
    repos.pinned = [withdrawn.id, kept.id]
    result = await AgentPresenceService(AsyncMock()).for_person(_ctx())
    assert [item.name for item in result.items] == ["Kept"]


async def test_nobody_listed_asks_for_no_agents(repos: SimpleNamespace) -> None:
    result = await AgentPresenceService(AsyncMock()).for_person(_ctx())
    assert result.items == []
    assert result.total == 0


async def test_pinning_needs_an_agent_the_person_can_see(repos: SimpleNamespace) -> None:
    ctx = _ctx()
    hidden = _agent("Hidden")
    _known(repos, hidden)
    repos.hidden = {hidden.id}
    with pytest.raises(NotFoundError):
        await AgentPresenceService(AsyncMock()).set_pin(ctx, hidden.id, pinned=True)
    repos.set_pin.assert_not_awaited()


async def test_pinning_a_visible_agent_and_unpinning_any(repos: SimpleNamespace) -> None:
    """Unpinning only takes away the caller's own row."""
    ctx = _ctx()
    visible, gone = (_agent("Visible"), uuid4())
    _known(repos, visible)
    service = AgentPresenceService(AsyncMock())
    await service.set_pin(ctx, visible.id, pinned=True)
    await service.set_pin(ctx, gone, pinned=False)
    assert [call.kwargs for call in repos.set_pin.await_args_list] == [
        {"user_id": ctx.subject_id, "agent_id": visible.id, "pinned": True},
        {"user_id": ctx.subject_id, "agent_id": gone, "pinned": False},
    ]


async def test_pinning_rechecks_the_agents_resource_access(repos: SimpleNamespace) -> None:
    agent = _agent("Revoked access")
    _known(repos, agent)
    repos.authorize.return_value = SimpleNamespace(allowed=False)
    with pytest.raises(NotFoundError):
        await AgentPresenceService(AsyncMock()).set_pin(_ctx(), agent.id, pinned=True)
    repos.set_pin.assert_not_awaited()


@pytest.mark.parametrize("pinned", [True, False])
async def test_pin_changes_need_the_api_key_scope(repos: SimpleNamespace, pinned: bool) -> None:
    ctx = replace(_ctx(), key_scopes=frozenset())
    with pytest.raises(AuthorizationError):
        await AgentPresenceService(AsyncMock()).set_pin(ctx, uuid4(), pinned=pinned)
    repos.set_pin.assert_not_awaited()
