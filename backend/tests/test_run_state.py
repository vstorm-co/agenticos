"""What the state variables tell an agent about its person and itself."""

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest

from app.core.exceptions import AuthorizationError
from app.core.permissions import Perm
from app.db.models.mcp_connection import McpConnection
from app.schemas.agent_trigger import TriggerRead
from app.schemas.outcome import InboxItem, InboxItems
from app.schemas.task import TaskBoardRead, TaskList, TaskRead
from app.schemas.watch import WatchRead
from app.services import run_state
from app.services.authz.types import Credential, Execution, Principal
from app.services.run_state import LIMIT, RunStateService

pytestmark = pytest.mark.anyio

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
ZONE = ZoneInfo("Europe/Warsaw")
PERSON = uuid.uuid4()
AGENT = uuid.uuid4()
CTX = Principal(
    user_id=PERSON,
    organization_id=uuid.uuid4(),
    active_member_role="member",
    account_is_app_admin=False,
    execution=Execution.REQUEST,
    credential=Credential.SESSION,
    impersonator_id=None,
    key_scopes=None,
    deployment_admin_granted=False,
)


def _routine(**fields: object) -> TriggerRead:
    values: dict[str, object] = {
        "id": uuid.uuid4(),
        "agent_id": AGENT,
        "name": "Morning report",
        "prompt": "Summarise my mail",
        "created_by_user_id": PERSON,
        "is_active": True,
        "trigger_type": "schedule",
        "schedule_kind": "cron",
        "cron_expression": "0 9 * * 1-5",
        "time_zone": "Europe/Warsaw",
        "interval_seconds": None,
        "event_source": None,
        "next_fire_at": NOW + timedelta(hours=20),
        "auto_stopped_at": None,
        "paused_for_budget": False,
        "setup_required": False,
        "setup_issues": [],
        "last_run_id": None,
    }
    values.update(fields)
    return TriggerRead.model_construct(**values)


def _watch(**fields: object) -> WatchRead:
    values: dict[str, object] = {
        "id": uuid.uuid4(),
        "agent_id": AGENT,
        "title": "New invoices",
        "connection_name": "Gmail",
        "interval_minutes": 30,
        "is_active": True,
        "stopped": None,
        "auto_stopped_at": None,
        "next_run_at": NOW + timedelta(minutes=10),
        "last_attempt_status": None,
    }
    values.update(fields)
    return WatchRead.model_construct(**values)


def _connection(**fields: object) -> McpConnection:
    values: dict[str, object] = {
        "name": "Linear",
        "label": None,
        "purpose": "mcp",
        "is_enabled": True,
        "auth_type": "none",
        "auth_token": None,
        "oauth_payload": None,
        "last_status": None,
        "last_error": None,
    }
    values.update(fields)
    return McpConnection(**values)


def _service(monkeypatch: pytest.MonkeyPatch, name: str, **methods: object) -> None:
    fake = MagicMock()
    for method, value in methods.items():
        setattr(fake, method, value)
    monkeypatch.setattr(run_state, name, lambda _db: fake)


async def _values(*names: str) -> dict[str, str]:
    return await RunStateService(MagicMock()).values(
        CTX, agent_id=AGENT, names=names, now=NOW, zone=ZONE
    )


class TestAutomations:
    async def test_the_person_s_routines_and_watches_on_this_agent_are_listed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        failed = uuid.uuid4()
        routines = [
            _routine(last_run_id=failed),
            _routine(name=None, prompt="Check the shared inbox {{user_email}}", is_active=False),
            _routine(name="Somebody else's", created_by_user_id=uuid.uuid4()),
            _routine(name="Hourly", schedule_kind="interval", interval_seconds=3600),
            _routine(name="On push", trigger_type="event", event_source="github"),
            _routine(name="Stopped", auto_stopped_at=NOW),
            _routine(name="Broke", paused_for_budget=True),
            _routine(name="Setup", setup_required=True, setup_issues=["Connect\nGmail"]),
            _routine(name="Unscheduled", next_fire_at=None, last_run_id=uuid.uuid4()),
        ]
        watches = [
            _watch(),
            _watch(title="Elsewhere", agent_id=uuid.uuid4()),
            _watch(title="Off", is_active=False, last_attempt_status="completed"),
            _watch(title="No agent", stopped="needs_agent"),
            _watch(title="Failing", auto_stopped_at=NOW, last_attempt_status="access_revoked"),
        ]
        _service(
            monkeypatch, "AgentTriggerService", list_for_agent=AsyncMock(return_value=routines)
        )
        _service(monkeypatch, "WatchService", list_mine=AsyncMock(return_value=watches))
        failures = AsyncMock(return_value={failed: "Gmail\nrefused"})
        monkeypatch.setattr(run_state.agent_run_repo, "failures", failures)

        text = (await _values("automations"))["automations"]

        assert text.splitlines() == [
            '- Routine "Morning report": cron 0 9 * * 1-5 (Europe/Warsaw), '
            "next run 2026-12-11 09:00, on, last run failed: Gmail refused",
            '- Routine "Check the shared inbox ((user_email))": cron 0 9 * * 1-5 '
            "(Europe/Warsaw), next run 2026-12-11 09:00, off",
            '- Routine "Hourly": every 60 minutes, next run 2026-12-11 09:00, on',
            '- Routine "On push": on github events, next run 2026-12-11 09:00, on',
            '- Routine "Stopped": cron 0 9 * * 1-5 (Europe/Warsaw), next run 2026-12-11 09:00, '
            "stopped after repeated failures",
            '- Routine "Broke": cron 0 9 * * 1-5 (Europe/Warsaw), next run 2026-12-11 09:00, '
            "paused: its budget is spent",
            '- Routine "Setup": cron 0 9 * * 1-5 (Europe/Warsaw), next run 2026-12-11 09:00, '
            "needs setup: Connect Gmail",
            '- Routine "Unscheduled": cron 0 9 * * 1-5 (Europe/Warsaw), next run not scheduled, on',
            '- Watch "New invoices" on Gmail: every 30 minutes, next check 2026-12-10 13:10, on',
            '- Watch "Off" on Gmail: every 30 minutes, next check 2026-12-10 13:10, off',
            '- Watch "No agent" on Gmail: every 30 minutes, next check 2026-12-10 13:10, '
            "stopped: needs_agent",
            '- Watch "Failing" on Gmail: every 30 minutes, next check 2026-12-10 13:10, '
            "stopped after repeated failures, last check: access_revoked",
        ]
        # Only the routines that ran are asked about, in the run's organization.
        assert failures.await_args is not None
        assert set(failures.await_args.args[1]) == {
            routines[0].last_run_id,
            routines[8].last_run_id,
        }
        assert failures.await_args.kwargs == {"organization_id": CTX.organization_id}

    async def test_a_person_with_none_is_told_so(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _service(monkeypatch, "AgentTriggerService", list_for_agent=AsyncMock(return_value=[]))
        _service(monkeypatch, "WatchService", list_mine=AsyncMock(return_value=[]))

        assert (await _values("automations")) == {
            "automations": "None: the person has no routine or watch on this agent."
        }

    async def test_a_long_list_is_cut_and_says_how_much_is_left(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        routines = [_routine(name=f"R{index}") for index in range(LIMIT + 2)]
        _service(
            monkeypatch, "AgentTriggerService", list_for_agent=AsyncMock(return_value=routines)
        )
        _service(monkeypatch, "WatchService", list_mine=AsyncMock(return_value=[]))
        monkeypatch.setattr(run_state.agent_run_repo, "failures", AsyncMock(return_value={}))

        lines = (await _values("automations"))["automations"].splitlines()

        assert len(lines) == LIMIT + 1
        assert lines[-1] == "- and 2 more routines"


def _task(title: str, due: datetime | None, **fields: object) -> TaskRead:
    values: dict[str, object] = {
        "id": uuid.uuid4(),
        "title": title,
        "status": "planned",
        "due_at": due,
        "assignee_user_id": PERSON,
    }
    values.update(fields)
    return TaskRead.model_construct(**values)


def _board(kind: str, scope_id: UUID) -> TaskBoardRead:
    return TaskBoardRead.model_construct(
        id=uuid.uuid4(), scope_kind=kind, scope_id=scope_id, table_id=uuid.uuid4()
    )


def _tasks(monkeypatch: pytest.MonkeyPatch, pages: Sequence[tuple[TaskBoardRead, list[TaskRead]]]):
    by_table = {board.table_id: tasks for board, tasks in pages}

    # What the query's filters keep, as `TaskService.due_before` asks the table for.
    async def due_before(
        _ctx: Principal,
        table_id: UUID,
        before: datetime,
        *,
        assignee_user_id: UUID | None,
        limit: int,
    ) -> TaskList:
        kept = sorted(
            (
                task
                for task in by_table[table_id]
                if task.due_at is not None
                and task.due_at < before
                and task.status not in ("done", "cancelled")
                and (assignee_user_id is None or task.assignee_user_id == assignee_user_id)
            ),
            key=lambda task: task.due_at or before,
        )
        return TaskList.model_construct(items=kept[:limit], has_more=len(kept) > limit)

    _service(
        monkeypatch,
        "TaskService",
        boards=AsyncMock(return_value=[board for board, _ in pages]),
        due_before=due_before,
    )


class TestWaitingForTheUser:
    async def test_approvals_inbox_and_due_tasks_are_listed_in_the_person_s_day(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        inbox = InboxItems(
            items=[
                InboxItem(
                    id=uuid.uuid4(),
                    title="Refund {{x}}",
                    detail=None,
                    kind="finding",
                    urgent=True,
                    url="/inbox",
                ),
                InboxItem(
                    id=uuid.uuid4(),
                    title="Try a routine",
                    detail=None,
                    kind="suggestion",
                    urgent=False,
                    url="/inbox",
                ),
            ],
            total=2,
            pending_approvals=3,
        )
        _service(monkeypatch, "OutcomeService", inbox_items=AsyncMock(return_value=inbox))
        team = _board("project", uuid.uuid4())
        _tasks(
            monkeypatch,
            [
                (
                    team,
                    [
                        _task("Mine, tonight", datetime(2026, 12, 10, 22, 30, tzinfo=UTC)),
                        _task("Somebody else's", NOW, assignee_user_id=uuid.uuid4()),
                    ],
                ),
                (
                    _board("private", PERSON),
                    [
                        _task("Late", datetime(2026, 12, 8, 9, tzinfo=UTC), assignee_user_id=None),
                        _task("Done", NOW - timedelta(days=3), status="done"),
                        _task("Next week", NOW + timedelta(days=7)),
                        _task("Whenever", None),
                    ],
                ),
            ],
        )

        assert (await _values("waiting_for_user"))["waiting_for_user"].splitlines() == [
            "Approvals waiting: 3.",
            "Inbox cards: 2.",
            "- [urgent] Refund ((x)) (finding)",
            "- Try a routine (suggestion)",
            "Tasks due:",
            '- "Late" overdue since 2026-12-08',
            # 22:30 UTC is 23:30 in Warsaw: still today there.
            '- "Mine, tonight" due today at 23:30',
        ]

    async def test_a_board_with_more_due_than_read_says_there_are_more(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        empty = InboxItems(items=[], total=0, pending_approvals=0)
        _service(monkeypatch, "OutcomeService", inbox_items=AsyncMock(return_value=empty))
        late = [_task(f"Late {n:02}", NOW - timedelta(days=30 - n)) for n in range(15)]
        _tasks(monkeypatch, [(_board("private", PERSON), late)])

        lines = (await _values("waiting_for_user"))["waiting_for_user"].splitlines()

        assert lines[0] == "Tasks due:"
        assert lines[1].startswith('- "Late 00" overdue since')
        assert len(lines) == 12
        assert lines[-1] == "- and more tasks"

    async def test_boards_past_those_read_are_named_even_when_nothing_was_due(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """#3959 review: a task due on the 21st board read as "nothing is waiting"."""
        empty = InboxItems(items=[], total=0, pending_approvals=0)
        _service(monkeypatch, "OutcomeService", inbox_items=AsyncMock(return_value=empty))
        boards = [(_board("project", uuid.uuid4()), []) for _ in range(20)]
        last = [_task("Only on the last board", NOW - timedelta(hours=1))]
        _tasks(monkeypatch, [*boards, (_board("project", uuid.uuid4()), last)])

        assert (await _values("waiting_for_user"))["waiting_for_user"] == (
            "Task boards not read here: 1. Read their tasks with the task tools before "
            "saying nothing is due."
        )

    async def test_a_run_that_may_not_read_the_inbox_says_so_rather_than_empty(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        refusal = AsyncMock(side_effect=AuthorizationError(message="not here"))
        _service(monkeypatch, "OutcomeService", inbox_items=refusal)
        _tasks(monkeypatch, [])

        assert (await _values("waiting_for_user")) == {
            "waiting_for_user": "Inbox and approvals: not readable in this run."
        }

    async def test_nothing_waiting_is_said_plainly(self, monkeypatch: pytest.MonkeyPatch) -> None:
        empty = InboxItems(items=[], total=0, pending_approvals=0)
        _service(monkeypatch, "OutcomeService", inbox_items=AsyncMock(return_value=empty))
        _tasks(monkeypatch, [])

        assert (await _values("waiting_for_user")) == {
            "waiting_for_user": "Nothing is waiting for the person."
        }


class TestConnections:
    async def test_own_and_organization_connections_with_their_state(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        own_accounts = [
            _connection(
                name="google-account",
                label="ada@example.com",
                purpose="account",
                auth_type="oauth",
            )
        ]
        org_accounts = [_connection(name="Shared Slack", purpose="account", is_enabled=False)]
        service = MagicMock(
            list_for_user=AsyncMock(return_value=([_connection()], 1)),
            list_for_org=AsyncMock(
                return_value=([_connection(name="CRM", last_error="Timed\nout")], 1)
            ),
            list_accounts=AsyncMock(side_effect=[own_accounts, org_accounts]),
        )
        monkeypatch.setattr(run_state, "McpConnectionService", lambda _db: service)

        assert (await _values("user_connections"))["user_connections"].splitlines() == [
            "- Linear, personal server: connected",
            "- google-account (ada@example.com), personal account: needs sign-in",
            "- CRM, organization server: last check failed: Timed out",
            "- Shared Slack, organization account: switched off",
        ]
        service.list_for_user.assert_awaited_once_with(user_id=PERSON)
        assert [call.kwargs for call in service.list_accounts.await_args_list] == [
            {"for_organization": False, "provider": None},
            {"for_organization": True, "provider": None},
        ]

    async def test_nothing_connected_is_said_plainly(self, monkeypatch: pytest.MonkeyPatch) -> None:
        service = MagicMock(
            list_for_user=AsyncMock(return_value=([], 0)),
            list_for_org=AsyncMock(return_value=([], 0)),
            list_accounts=AsyncMock(return_value=[]),
        )
        monkeypatch.setattr(run_state, "McpConnectionService", lambda _db: service)

        assert (await _values("user_connections")) == {
            "user_connections": (
                "None: the person has connected nothing, and neither has the organization."
            )
        }


class TestRole:
    async def test_the_role_and_what_it_gives(self) -> None:
        text = (await _values("user_role"))["user_role"]

        assert text.startswith("Role: member. Permissions: ")
        assert f"{Perm.AGENTS_RUN.value} (" in text

    async def test_a_key_s_narrower_scopes_are_what_is_listed(self) -> None:
        narrowed = Principal(
            user_id=PERSON,
            organization_id=CTX.organization_id,
            active_member_role="member",
            key_scopes=frozenset({Perm.AGENTS_RUN}),
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            deployment_admin_granted=False,
        )

        values = await RunStateService(MagicMock()).values(
            narrowed, agent_id=AGENT, names=["user_role"], now=NOW, zone=ZONE
        )

        assert values == {
            "user_role": f"Role: member. Permissions: {Perm.AGENTS_RUN.value} (shared)."
        }

    async def test_a_key_with_nothing_lists_none(self) -> None:
        bare = Principal(
            user_id=PERSON,
            organization_id=CTX.organization_id,
            active_member_role="member",
            key_scopes=frozenset(),
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            deployment_admin_granted=False,
        )

        values = await RunStateService(MagicMock()).values(
            bare, agent_id=AGENT, names=["user_role"], now=NOW, zone=ZONE
        )

        assert values == {"user_role": "Role: member. Permissions: none."}
