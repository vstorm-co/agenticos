"""Tests for run notifications - who hears about a run nobody was watching.

What is worth guarding here is not the wording. It is who a row is written
for, that the run itself never fails because a write did, and that a weekly
report about nothing is never written.

Two resolvers do all the work, and the split between them is a security
boundary:

- `member_repo.list_member_ids_by_role` + `list_app_admin_ids` answer the
  `admins` audience, and are deliberately wider than one organization.
- `member_repo.list_member_ids_for` answers everything keyed on a *person* -
  the agent's owner, the run's initiator, and the ids an author typed into
  `AlertSpec.user_ids`. It is membership-scoped.

These are unit tests, so they pin the **wiring**: which organization and which
ids reach the scoped resolver, and that nothing keyed on a person bypasses it.
Whether the query itself is really scoped, and really honours `is_active`, is
SQL - see `tests/integration/test_notification_recipients.py`. What each write
actually does with a resolved audience - dedup, preference, the savepoint - is
`tests/integration/test_notification_center.py`'s job; here, only that
`NotificationCenterService.write` is called with the right arguments.
"""

import hashlib
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from decimal import Decimal
from html import escape
from typing import Any
from unittest.mock import ANY, AsyncMock, MagicMock, patch

import pytest

from app.agents.capabilities.budget import BudgetScope
from app.agents.spec import AgentSpec, AlertAudience, AlertSpec, NotificationSpec
from app.core.config import settings
from app.core.currency import ReportingQuote
from app.db.models.notification import NotificationEventType
from app.services.email.service import EmailKey
from app.services.email.templates import render_email
from app.services.notification_center import (
    APPROVABLE_BY,
    APPROVABLE_CALLS,
    NotificationCenterService,
)
from app.services.notification_delivery import NotificationDeliveryService
from app.services.notifications import (
    APPROVAL_EMAIL_VALUE_CHARS,
    ROUTINE_EXCERPT_CHARS,
    NotificationService,
    approval_action,
    approval_email_calls,
    onlooker_approval_calls,
)

MODULE = "app.services.notifications"

# Pinned rather than read from the environment: half of what these tests assert
# is that the email's copy of a link carries this and the stored column does not.
FRONTEND = "https://console.example"


def _run(
    *,
    org_id=None,
    user_id=None,
    cost="1.50",
    initiated_by_publisher_fallback=False,
    runs_as_agent=False,
    channel_identity_id=None,
    exposure_id=None,
):
    run = MagicMock()
    run.id = uuid.uuid4()
    run.routine_origin_id = None
    run.parent_run_id = None
    run.routine_kind = "trigger"
    run.organization_id = org_id or uuid.uuid4()
    run.user_id = user_id
    run.cost_usd = Decimal(cost)
    run.cost_is_partial = False
    run.initiated_by_publisher_fallback = initiated_by_publisher_fallback
    run.runs_as_agent = runs_as_agent
    run.channel_identity_id = channel_identity_id
    run.exposure_id = exposure_id
    return run


def _approvals(*tool_ids: str) -> list[MagicMock]:
    """A pending `ToolApproval` per tool id, each with its own fresh id -
    what `approval_requested`'s occurrence key is now built from."""
    approvals = []
    for tool_id in tool_ids:
        approval = MagicMock()
        approval.id = uuid.uuid4()
        approval.account = None
        approval.tool_id = tool_id
        approval.tool_args = {}
        approval.capability_tool_id = None
        approval.subagent_name = None
        approval.always_asks = tool_id.startswith("agenticos_")
        approval.platform_call = tool_id.startswith("agenticos_")
        approval.person_may_answer = tool_id.startswith("own_")
        approvals.append(approval)
    return approvals


def _agent(*, owner_user_id=None, name="Support", org_id=None):
    agent = MagicMock()
    agent.id = uuid.uuid4()
    agent.name = name
    agent.owner_user_id = owner_user_id
    agent.organization_id = org_id or uuid.uuid4()
    return agent


def _spec(**alerts) -> AgentSpec:
    """A spec whose notification block is whatever the test is about.

    Defaulted, so a test that does not mention an alert exercises the shipped
    default for it rather than a value the test invented.
    """
    return AgentSpec(name="Support", notifications=NotificationSpec(**alerts))


class _Written:
    """Records what `NotificationCenterService.write` was asked to do.

    Returns one placeholder row per recipient - every real caller only
    reaches `write()` once it already has a non-empty recipient list, and a
    caller like `usage_report` reads this return value to decide whether it
    actually wrote anything (Decision 2), so an always-empty stub would make
    every one of those callers look like a silently swallowed failure.
    """

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def __call__(self, **kwargs: Any) -> list[Any]:
        self.calls.append(kwargs)
        return [MagicMock() for _ in kwargs.get("recipients", [])]


@pytest.fixture
def written(monkeypatch) -> _Written:
    recorder = _Written()
    monkeypatch.setattr(NotificationCenterService, "write", recorder)
    return recorder


@pytest.fixture(autouse=True)
def _reporting_snapshot():
    with patch(
        "app.services.currency.CurrencyService.reporting_quote",
        new=AsyncMock(return_value=ReportingQuote()),
    ):
        yield


@pytest.fixture(autouse=True)
def _pinned_frontend(monkeypatch):
    """One origin for the whole file, so an assertion can name it."""
    monkeypatch.setattr(settings, "FRONTEND_URL", FRONTEND)


@pytest.fixture(autouse=True)
def _no_app_admins():
    """No app admins unless a test says otherwise.

    Autouse because every audience that includes `admins` asks for them, and an
    unpatched `MagicMock` session would answer with a mock that is neither a
    set of ids nor an error anybody could read.
    """
    with patch(f"{MODULE}.member_repo.list_app_admin_ids", new=AsyncMock(return_value=[])):
        yield


@pytest.fixture(autouse=True)
def _no_run_person():
    """Nobody's run unless a test names its person: an approval asks who it is for."""
    with patch(f"{MODULE}.user_repo.get_by_id", new=AsyncMock(return_value=None)):
        yield


def _roles(*ids: uuid.UUID) -> AsyncMock:
    return AsyncMock(return_value=list(ids))


def _members(*ids: uuid.UUID) -> AsyncMock:
    return AsyncMock(return_value=set(ids))


def _runs_by_agent(rows: list[tuple[uuid.UUID, str, Decimal, int]]) -> AsyncMock:
    async def counted(_db, *, where=None, **_window) -> list[tuple[uuid.UUID, str, int]]:
        counts: dict[uuid.UUID, int] = {}
        for agent_id, _model, _cost, runs in rows:
            if where is None or where.agent_id in (None, agent_id):
                counts[agent_id] = counts.get(agent_id, 0) + runs
        return [(agent_id, "Agent", runs) for agent_id, runs in counts.items()]

    return AsyncMock(side_effect=counted)


@contextmanager
def _ran(rows: list[tuple[uuid.UUID, str, Decimal, int]]) -> Iterator[None]:
    """A window holding these (agent, model, cost, runs) rows and nothing the reports leave out."""
    with (
        patch(f"{MODULE}.agent_run_repo.cost_breakdown", new=AsyncMock(return_value=rows)),
        patch(
            f"{MODULE}.agent_run_repo.count_runs",
            new=AsyncMock(return_value=sum(row[3] for row in rows)),
        ),
        patch(f"{MODULE}.agent_run_repo.runs_by_agent", new=_runs_by_agent(rows)),
    ):
        yield


def _bill(amount: str) -> AsyncMock:
    """`app.services.spend.organization_spend_since` - runs plus ingestion.

    Deliberately not the sum of whatever breakdown a test also passes: the
    point of reading it from there is that the two are different numbers.
    """
    return AsyncMock(return_value=Decimal(amount))


def _window_days(since: datetime, window_start: datetime) -> int:
    return round((window_start - since).total_seconds() / 86_400)


class TestBudgetExceeded:
    @pytest.mark.anyio
    async def test_a_ceiling_set_on_one_run_is_reported_by_whoever_set_it(self, written):
        """A workflow step's `max_cost_usd`: the workflow run fails with it, so
        nobody is mailed about an agent's or an organization's cap that did not bind."""
        await NotificationService(MagicMock()).budget_exceeded(
            _run(), agent=_agent(), spec=_spec(), reason="cap", scope=BudgetScope.RUN
        )

        assert written.calls == []

    @pytest.mark.anyio
    async def test_the_owner_and_the_admins_are_both_told(self, written):
        """The builder fixes the agent; the people paying decide if the cap was too low."""
        admin_id, owner_id = uuid.uuid4(), uuid.uuid4()
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(admin_id)),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(owner_id)),
            patch(f"{MODULE}.organization_repo.get_by_id", new=AsyncMock(return_value=None)),
        ):
            await NotificationService(MagicMock()).budget_exceeded(
                _run(),
                agent=_agent(owner_user_id=owner_id),
                spec=_spec(),
                reason="Monthly cap reached",
                scope=BudgetScope.AGENT,
            )

        call = written.calls[0]
        assert call["event_type"] is NotificationEventType.BUDGET_EXCEEDED
        assert set(call["recipients"]) == {admin_id, owner_id}
        # No amounts were handed over, so none are claimed for the console to word.
        assert "limit_usd" not in call["render_context"]

    @pytest.mark.anyio
    async def test_the_limit_and_spend_are_kept_for_the_reader_s_language(self, written):
        """The sentence is English; the numbers and which cap bound are what a console words."""
        admin_id = uuid.uuid4()
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(admin_id)),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members()),
            patch(f"{MODULE}.organization_repo.get_by_id", new=AsyncMock(return_value=None)),
        ):
            await NotificationService(MagicMock()).budget_exceeded(
                _run(),
                agent=_agent(),
                spec=_spec(),
                reason="Agent monthly budget exhausted: $0.0008 spent of $0.0005 limit",
                scope=BudgetScope.AGENT,
                limit_usd=Decimal("0.0005"),
                spent_usd=Decimal("0.0008"),
            )

        context = written.calls[0]["render_context"]
        assert "subject" not in context
        assert context["scope"] == "agent"
        assert context["limit_usd"] == "0.0005"
        assert context["spent_usd"] == "0.0008"

    @pytest.mark.anyio
    async def test_a_department_s_cap_names_the_department(self, written):
        """A person can be in several capped departments; the row says whose cap it was."""
        admin_id = uuid.uuid4()
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(admin_id)),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members()),
            patch(f"{MODULE}.organization_repo.get_by_id", new=AsyncMock(return_value=None)),
        ):
            await NotificationService(MagicMock()).budget_exceeded(
                _run(),
                agent=_agent(),
                spec=_spec(),
                reason="Sales department monthly budget exhausted",
                scope=BudgetScope.ORGANIZATION,
                limit_usd=Decimal("10"),
                spent_usd=Decimal("10.02"),
                subject="Sales",
            )

        assert written.calls[0]["render_context"]["subject"] == "Sales"

    @pytest.mark.anyio
    async def test_an_id_reached_two_ways_is_notified_once(self, written):
        """The common case in a small organization - and two identical rows read as a bug."""
        boss_id = uuid.uuid4()
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(boss_id)),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(boss_id)),
            patch(f"{MODULE}.organization_repo.get_by_id", new=AsyncMock(return_value=None)),
        ):
            await NotificationService(MagicMock()).budget_exceeded(
                _run(),
                agent=_agent(owner_user_id=uuid.uuid4()),
                spec=_spec(),
                reason="cap",
                scope=BudgetScope.AGENT,
            )

        assert written.calls[0]["recipients"] == [boss_id]

    @pytest.mark.anyio
    async def test_nothing_is_written_when_there_is_nobody_to_write_to(self, written):
        """A deleted owner and an organization with no admins is not an error to raise."""
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles()),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members()),
        ):
            await NotificationService(MagicMock()).budget_exceeded(
                _run(), agent=_agent(), spec=_spec(), reason="cap", scope=BudgetScope.AGENT
            )

        assert written.calls == []

    @pytest.mark.anyio
    async def test_an_agent_can_silence_its_own_budget_alert(self, written):
        """The whole reason this moved into the spec: one noisy agent should be
        quietenable without going deaf to the others."""
        with patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(uuid.uuid4())):
            await NotificationService(MagicMock()).budget_exceeded(
                _run(),
                agent=_agent(),
                spec=_spec(budget=AlertSpec(enabled=False)),
                reason="cap",
                scope=BudgetScope.AGENT,
            )

        assert written.calls == []

    @pytest.mark.anyio
    async def test_the_organizations_cap_ignores_what_the_agent_asked_for(self, written):
        """A spec cannot silence a limit its author cannot raise.

        The organization's cap has just stopped this run and is about to stop
        every other one in the organization.
        """
        admin_id = uuid.uuid4()
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(admin_id)),
            patch(f"{MODULE}.organization_repo.get_by_id", new=AsyncMock(return_value=None)),
        ):
            await NotificationService(MagicMock()).budget_exceeded(
                _run(),
                agent=_agent(),
                spec=_spec(budget=AlertSpec(enabled=False)),
                reason="cap",
                scope=BudgetScope.ORGANIZATION,
            )

        assert written.calls[0]["recipients"] == [admin_id]

    @pytest.mark.anyio
    async def test_the_deployments_app_admins_hear_about_the_organizations_cap(self, written):
        """An app admin holds no membership row, so a query scoped to one misses
        exactly the person who administers the deployment."""
        root_id = uuid.uuid4()
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles()),
            patch(
                f"{MODULE}.member_repo.list_app_admin_ids", new=AsyncMock(return_value=[root_id])
            ),
            patch(f"{MODULE}.organization_repo.get_by_id", new=AsyncMock(return_value=None)),
        ):
            await NotificationService(MagicMock()).budget_exceeded(
                _run(),
                agent=_agent(),
                spec=_spec(),
                reason="cap",
                scope=BudgetScope.ORGANIZATION,
            )

        assert written.calls[0]["recipients"] == [root_id]

    @pytest.mark.anyio
    async def test_the_write_carries_a_savepoint(self, written):
        """`finish` cannot afford a write failure here to poison the transaction
        that just recorded the run's own outcome (Decision 2)."""
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(uuid.uuid4())),
            patch(f"{MODULE}.organization_repo.get_by_id", new=AsyncMock(return_value=None)),
        ):
            await NotificationService(MagicMock()).budget_exceeded(
                _run(), agent=_agent(), spec=_spec(), reason="cap", scope=BudgetScope.AGENT
            )

        assert written.calls[0]["use_savepoint"] is True

    @pytest.mark.anyio
    async def test_the_occurrence_id_is_the_run(self, written):
        """One report per run, at the moment it is recorded as stopped - not per
        model request that was refused. Enforced by the database now: the
        dedup key is the run id."""
        run = _run()
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(uuid.uuid4())),
            patch(f"{MODULE}.organization_repo.get_by_id", new=AsyncMock(return_value=None)),
        ):
            await NotificationService(MagicMock()).budget_exceeded(
                run, agent=_agent(), spec=_spec(), reason="cap", scope=BudgetScope.AGENT
            )

        assert written.calls[0]["occurrence_id"] == str(run.id)

    @pytest.mark.anyio
    async def test_the_hourly_breaker_is_reported_once_an_hour(self, written):
        """Every unattended run is refused until the hour ends; the owner hears once (#3959)."""
        from app.services.spend import hour_start

        agent = _agent()
        run = _run()
        run.ended_at = datetime(2026, 12, 10, 14, 37, tzinfo=UTC)
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(uuid.uuid4())),
            patch(f"{MODULE}.organization_repo.get_by_id", new=AsyncMock(return_value=None)),
        ):
            await NotificationService(MagicMock()).budget_exceeded(
                run, agent=agent, spec=_spec(), reason="cap", scope=BudgetScope.HOUR
            )

        assert hour_start(run.ended_at) == datetime(2026, 12, 10, 14, tzinfo=UTC)
        assert written.calls[0]["occurrence_id"] == f"{agent.id}:hour:2026-12-10T14"


class TestAnApprovalAskedInAWorkflow:
    """An agent step parked on a call: the notice names the workflow waiting on it (#3938)."""

    @pytest.mark.anyio
    async def test_the_summary_and_the_email_name_the_workflow(self, written):
        person = uuid.uuid4()
        run = _run(user_id=person)
        run.surface = "workflow"
        node = MagicMock(workflow_run_id=uuid.uuid4())
        workflow = MagicMock()
        workflow.name = "Inbound leads"
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles()),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(person)),
            patch(
                f"{MODULE}.workflow_run_repo.find_node_run_for_agent_run",
                new=AsyncMock(return_value=node),
            ),
            patch(
                f"{MODULE}.workflow_run_repo.workflows_for_runs",
                new=AsyncMock(return_value={node.workflow_run_id: workflow}),
            ),
        ):
            await NotificationService(MagicMock()).approval_requested(
                run,
                agent=_agent(),
                spec=_spec(approvals=AlertSpec(to=[AlertAudience.INITIATOR])),
                approvals=_approvals("send_email"),
            )

        call = written.calls[0]
        assert call["recipients"] == [person]
        assert call["summary"] == "Support is waiting on your approval in Inbound leads"
        assert call["render_context"]["asked_by"] == "Asked in the workflow Inbound leads."
        # The console words the notice itself, from the params the row exports.
        assert call["render_context"]["workflow_name"] == "Inbound leads"

    @pytest.mark.anyio
    @pytest.mark.parametrize("step_found", [False, True])
    async def test_a_step_or_workflow_no_longer_found_keeps_the_plain_wording(
        self, written, step_found
    ):
        person = uuid.uuid4()
        run = _run(user_id=person)
        run.surface = "workflow"
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles()),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(person)),
            patch(
                f"{MODULE}.workflow_run_repo.find_node_run_for_agent_run",
                new=AsyncMock(return_value=MagicMock() if step_found else None),
            ),
            patch(f"{MODULE}.workflow_run_repo.workflows_for_runs", new=AsyncMock(return_value={})),
        ):
            await NotificationService(MagicMock()).approval_requested(
                run,
                agent=_agent(),
                spec=_spec(approvals=AlertSpec(to=[AlertAudience.INITIATOR])),
                approvals=_approvals("send_email"),
            )

        assert written.calls[0]["summary"] == "Support is waiting on your approval"
        assert "workflow_name" not in written.calls[0]["render_context"]


class TestAnApprovalAskedByAChatStranger:
    """A group chat's unlinked speaker runs as the binding's publisher.

    Only the wording names the chat account. Who is told stays what it was: the
    publisher still owns the run, and a queue nobody is told about is a run that
    sits parked.
    """

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_a_chat_strangers_approval_still_reaches_the_publisher_named_as_asked_by_the_chat_account(
        self, written
    ):
        publisher = uuid.uuid4()
        run = _run(
            user_id=publisher,
            initiated_by_publisher_fallback=True,
            channel_identity_id=uuid.uuid4(),
            exposure_id=uuid.uuid4(),
        )
        identity = MagicMock(
            platform="slack",
            platform_display_name="Ana",
            platform_username=None,
            platform_user_id="U9",
        )
        bot = MagicMock()
        bot.name = "Support"
        resolved = _members(publisher)

        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles()),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=resolved),
            patch(
                f"{MODULE}.channel_identity_repo.get_by_id", new=AsyncMock(return_value=identity)
            ),
            patch(
                f"{MODULE}.agent_exposure_repo.get",
                new=AsyncMock(return_value=MagicMock(channel_bot_id=uuid.uuid4())),
            ),
            patch(f"{MODULE}.channel_bot_repo.get_for_org", new=AsyncMock(return_value=bot)),
        ):
            await NotificationService(MagicMock()).approval_requested(
                run,
                agent=_agent(),
                spec=_spec(approvals=AlertSpec(to=[AlertAudience.INITIATOR])),
                approvals=_approvals("send_email"),
            )

        call = written.calls[0]
        assert call["recipients"] == [publisher]
        assert resolved.await_args.kwargs["user_ids"] == [publisher]
        assert (
            call["render_context"]["asked_by"]
            == "Asked in Slack by Ana (unverified), through Support."
        )
        assert "your" not in call["summary"]
        assert call["summary"] == (
            "Support is waiting on an approval asked in Slack by Ana (unverified)"
        )

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_an_approval_of_an_agent_running_as_itself_names_the_chat_account(self, written):
        approver = uuid.uuid4()
        run = _run(runs_as_agent=True, channel_identity_id=uuid.uuid4())
        identity = MagicMock(
            platform="slack",
            platform_display_name="Ana",
            platform_username=None,
            platform_user_id="U9",
        )

        with (
            patch(
                f"{MODULE}.member_repo.list_member_ids_by_role",
                new=_roles(approver),
            ),
            patch(
                f"{MODULE}.channel_identity_repo.get_by_id", new=AsyncMock(return_value=identity)
            ),
        ):
            await NotificationService(MagicMock()).approval_requested(
                run,
                agent=_agent(),
                spec=_spec(approvals=AlertSpec(to=[AlertAudience.ADMINS])),
                approvals=_approvals("send_email"),
            )

        call = written.calls[0]
        assert call["recipients"] == [approver]
        assert call["render_context"]["asked_by"] == "Asked in Slack by Ana (unverified)."
        assert call["render_context"]["on_behalf_of"] == ""
        assert call["summary"] == (
            "Support is waiting on an approval asked in Slack by Ana (unverified)"
        )

    @pytest.mark.anyio
    async def test_a_binding_that_is_gone_leaves_the_bot_out_of_the_line(self, written):
        publisher = uuid.uuid4()
        run = _run(
            user_id=publisher,
            initiated_by_publisher_fallback=True,
            channel_identity_id=uuid.uuid4(),
            exposure_id=None,
        )
        identity = MagicMock(
            platform="telegram",
            platform_display_name=None,
            platform_username="ana",
            platform_user_id="7",
        )

        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles()),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(publisher)),
            patch(
                f"{MODULE}.channel_identity_repo.get_by_id", new=AsyncMock(return_value=identity)
            ),
        ):
            await NotificationService(MagicMock()).approval_requested(
                run,
                agent=_agent(),
                spec=_spec(approvals=AlertSpec(to=[AlertAudience.INITIATOR])),
                approvals=_approvals("send_email"),
            )

        assert written.calls[0]["render_context"]["asked_by"] == (
            "Asked in Telegram by @ana (unverified)."
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize("exposure_gone", [True, False])
    async def test_a_deleted_binding_or_bot_leaves_the_bot_out(self, written, exposure_gone):
        publisher = uuid.uuid4()
        run = _run(
            user_id=publisher,
            initiated_by_publisher_fallback=True,
            channel_identity_id=uuid.uuid4(),
            exposure_id=uuid.uuid4(),
        )
        identity = MagicMock(
            platform="slack",
            platform_display_name="Ana",
            platform_username=None,
            platform_user_id="U9",
        )
        exposure = None if exposure_gone else MagicMock(channel_bot_id=uuid.uuid4())

        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles()),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(publisher)),
            patch(
                f"{MODULE}.channel_identity_repo.get_by_id", new=AsyncMock(return_value=identity)
            ),
            patch(f"{MODULE}.agent_exposure_repo.get", new=AsyncMock(return_value=exposure)),
            patch(f"{MODULE}.channel_bot_repo.get_for_org", new=AsyncMock(return_value=None)),
        ):
            await NotificationService(MagicMock()).approval_requested(
                run,
                agent=_agent(),
                spec=_spec(approvals=AlertSpec(to=[AlertAudience.INITIATOR])),
                approvals=_approvals("send_email"),
            )

        assert written.calls[0]["render_context"]["asked_by"] == (
            "Asked in Slack by Ana (unverified)."
        )

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_a_deleted_identity_reads_as_an_ordinary_approval(self, written):
        publisher = uuid.uuid4()
        run = _run(
            user_id=publisher,
            initiated_by_publisher_fallback=True,
            channel_identity_id=uuid.uuid4(),
        )

        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles()),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(publisher)),
            patch(f"{MODULE}.channel_identity_repo.get_by_id", new=AsyncMock(return_value=None)),
        ):
            await NotificationService(MagicMock()).approval_requested(
                run,
                agent=_agent(),
                spec=_spec(approvals=AlertSpec(to=[AlertAudience.INITIATOR])),
                approvals=_approvals("send_email"),
            )

        assert written.calls[0]["render_context"]["asked_by"] == ""

    @pytest.mark.security
    @pytest.mark.anyio
    async def test_a_members_approval_reads_as_before(self, written):
        member = uuid.uuid4()

        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles()),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(member)),
        ):
            await NotificationService(MagicMock()).approval_requested(
                _run(user_id=member),
                agent=_agent(),
                spec=_spec(approvals=AlertSpec(to=[AlertAudience.INITIATOR])),
                approvals=_approvals("send_email"),
            )

        call = written.calls[0]
        assert call["render_context"]["asked_by"] == ""
        assert call["summary"] == "Support is waiting on your approval"


class TestEveryPersonIsResolvedInsideTheOrganization:
    """The tenant boundary on alert recipients.

    `AlertSpec.user_ids` is written by whoever may edit the agent. Resolved
    globally, an author could name a user id belonging to another organization
    and have them notified of this organization's name, the agent's name, the
    reason a run stopped and what it spent - all of which go into
    `render_context`. So every audience keyed on a person goes through one
    membership-scoped resolver, and these tests are about the argument it is
    handed.
    """

    @pytest.mark.anyio
    async def test_chosen_ids_are_resolved_only_among_this_organizations_members(self, written):
        chosen = [uuid.uuid4(), uuid.uuid4()]
        run = _run()
        scoped = _members(uuid.uuid4())

        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles()),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=scoped),
        ):
            await NotificationService(MagicMock()).approval_requested(
                run,
                agent=_agent(),
                spec=_spec(approvals=AlertSpec(to=[AlertAudience.CHOSEN], user_ids=chosen)),
                approvals=_approvals("send_email"),
            )

        kwargs = scoped.await_args.kwargs
        # The run's organization, not the agent's and not none: this is the
        # tenant the alert is about, and it is what bounds who may be notified.
        assert kwargs["organization_id"] == run.organization_id
        assert kwargs["user_ids"] == chosen

    @pytest.mark.anyio
    async def test_a_foreign_id_contributes_no_recipient(self, written):
        """The regression. The scoped resolver answers with nobody for an id
        that is not a member, and nobody is what must then be notified - rather
        than the identity being resolved some other way."""
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles()),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members()),
        ):
            await NotificationService(MagicMock()).approval_requested(
                _run(),
                agent=_agent(),
                spec=_spec(approvals=AlertSpec(to=[AlertAudience.CHOSEN], user_ids=[uuid.uuid4()])),
                approvals=_approvals("x"),
            )

        assert written.calls == []

    @pytest.mark.anyio
    async def test_the_owner_goes_through_the_scoped_resolver_too(self, written):
        """Not because an agent's owner is likely to be foreign, but because one
        resolver for all three cannot be right for two of them and wrong for the
        third."""
        owner = uuid.uuid4()
        scoped = _members(owner)

        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles()),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=scoped),
            patch(f"{MODULE}.organization_repo.get_by_id", new=AsyncMock(return_value=None)),
        ):
            await NotificationService(MagicMock()).budget_exceeded(
                _run(),
                agent=_agent(owner_user_id=owner),
                spec=_spec(budget=AlertSpec(to=[AlertAudience.OWNER])),
                reason="cap",
                scope=BudgetScope.AGENT,
            )

        assert scoped.await_args.kwargs["user_ids"] == [owner]

    @pytest.mark.anyio
    async def test_the_initiator_goes_through_the_scoped_resolver_too(self, written):
        initiator = uuid.uuid4()
        scoped = _members(initiator)

        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles()),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=scoped),
        ):
            await NotificationService(MagicMock()).approval_requested(
                _run(user_id=initiator),
                agent=_agent(),
                spec=_spec(approvals=AlertSpec(to=[AlertAudience.INITIATOR])),
                approvals=_approvals("x"),
            )

        assert scoped.await_args.kwargs["user_ids"] == [initiator]

    @pytest.mark.anyio
    async def test_an_audience_naming_nobody_costs_no_query(self, written):
        """An `admins`-only alert must not ask the scoped resolver about an empty
        list - and, more to the point, must not ask it about `None`."""
        scoped = _members()

        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(uuid.uuid4())),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=scoped),
            patch(f"{MODULE}.organization_repo.get_by_id", new=AsyncMock(return_value=None)),
        ):
            await NotificationService(MagicMock()).budget_exceeded(
                _run(),
                agent=_agent(owner_user_id=uuid.uuid4()),
                spec=_spec(budget=AlertSpec(to=[AlertAudience.ADMINS])),
                reason="cap",
                scope=BudgetScope.AGENT,
            )

        scoped.assert_not_awaited()

    @pytest.mark.anyio
    async def test_a_run_with_no_initiator_asks_about_nobody(self, written):
        """A scheduled run has no user. Passing `None` into an `IN (...)` would
        be a query about a null id rather than about nobody."""
        scoped = _members()

        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(uuid.uuid4())),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=scoped),
        ):
            await NotificationService(MagicMock()).approval_requested(
                _run(user_id=None), agent=_agent(owner_user_id=None), spec=_spec(), approvals=[]
            )

        scoped.assert_not_awaited()


class TestApprovalRequested:
    """One row per recipient, regardless of who may currently decide.

    The split into "gets the request" and "gets the fact" happens at send
    time now (`notification_delivery_sweep`) and at read time
    (`NotificationCenterService`'s gate), against each recipient's *current*
    standing - not here, against a snapshot from the moment the run parked.
    """

    @pytest.mark.anyio
    async def test_the_whole_audience_is_written_undivided(self, written):
        boss_id, asker_id = uuid.uuid4(), uuid.uuid4()
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(boss_id)),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(asker_id)),
        ):
            await NotificationService(MagicMock()).approval_requested(
                _run(user_id=uuid.uuid4()),
                agent=_agent(),
                spec=_spec(),
                approvals=_approvals("send_email"),
            )

        assert len(written.calls) == 1
        call = written.calls[0]
        assert call["event_type"] is NotificationEventType.APPROVAL_REQUESTED
        assert set(call["recipients"]) == {boss_id, asker_id}
        assert call["render_context"]["tools"] == "send_email"

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        ("tools", "in_a_conversation", "named"),
        [
            (("agenticos_accept_improvement", "send_email"), True, True),
            (("send_email",), True, False),
            (("agenticos_accept_improvement",), False, True),
            (("own_jira_create_issue", "send_email"), True, True),
        ],
    )
    async def test_the_runs_person_gets_their_own_notice_beside_their_own_platform_call(
        self, written, tools: tuple[str, ...], in_a_conversation: bool, named: bool
    ):
        """Their notice opens the conversation the call was asked in, where its card comes
        back, or their Inbox for a run asked in none; everyone else's opens the queue."""
        person, admin = uuid.uuid4(), uuid.uuid4()
        run = _run(user_id=person)
        run.conversation_id = uuid.uuid4() if in_a_conversation else None
        approvals = _approvals(*tools)
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(admin)),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(person)),
        ):
            await NotificationService(MagicMock()).approval_requested(
                run, agent=_agent(), spec=_spec(), approvals=approvals
            )

        by_recipient = {tuple(call["recipients"]): call for call in written.calls}
        if not named:
            [call] = written.calls
            assert APPROVABLE_BY not in call["render_context"]
            return
        own, queue = by_recipient[(person,)], by_recipient[(admin,)]
        assert own["render_context"][APPROVABLE_BY] == str(person)
        assert own["render_context"][APPROVABLE_CALLS] == [str(approvals[0].id)]
        where = f"/chat?id={run.conversation_id}" if in_a_conversation else "/inbox"
        assert where in own["context_url"]
        assert where in own["render_context"]["approvals_url"]
        assert APPROVABLE_BY not in queue["render_context"]
        assert "tab=approvals" in queue["context_url"]

    @pytest.mark.anyio
    @pytest.mark.security
    @pytest.mark.parametrize(
        "alert",
        [AlertSpec(enabled=False), AlertSpec(to=[AlertAudience.ADMINS])],
        ids=["switched-off", "admins-only"],
    )
    async def test_the_runs_person_is_told_of_their_platform_call_whatever_the_alert_names(
        self, written, alert: AlertSpec
    ):
        """Nobody else may approve it, so an audience leaving them out would leave it unseen."""
        person = uuid.uuid4()
        run = _run(user_id=person)
        run.conversation_id = uuid.uuid4()
        approvals = _approvals("agenticos_publish_agent")
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles()),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(person)),
        ):
            await NotificationService(MagicMock()).approval_requested(
                run, agent=_agent(), spec=_spec(approvals=alert), approvals=approvals
            )

        [call] = written.calls
        assert call["recipients"] == [person]
        assert call["render_context"][APPROVABLE_CALLS] == [str(approvals[0].id)]
        assert f"/chat?id={run.conversation_id}" in call["context_url"]

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_a_runs_person_who_left_is_not_told_of_their_platform_call(self, written):
        run = _run(user_id=uuid.uuid4())
        run.conversation_id = uuid.uuid4()
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles()),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members()),
        ):
            await NotificationService(MagicMock()).approval_requested(
                run,
                agent=_agent(),
                spec=_spec(approvals=AlertSpec(enabled=False)),
                approvals=_approvals("agenticos_publish_agent"),
            )

        assert written.calls == []

    @pytest.mark.anyio
    async def test_a_person_who_is_the_whole_audience_gets_only_their_own_notice(self, written):
        person = uuid.uuid4()
        run = _run(user_id=person)
        run.conversation_id = uuid.uuid4()
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles()),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(person)),
        ):
            await NotificationService(MagicMock()).approval_requested(
                run,
                agent=_agent(),
                spec=_spec(),
                approvals=_approvals("agenticos_publish_agent"),
            )

        [notice] = written.calls
        assert notice["recipients"] == [person]
        assert notice["render_context"][APPROVABLE_BY] == str(person)
        assert f"/chat?id={run.conversation_id}" in notice["context_url"]

    @pytest.mark.anyio
    async def test_a_call_that_names_its_account_lists_it_beside_the_tool(self, written):
        approvals = _approvals("gmail_send", "notion_search")
        approvals[0].account = "Work"
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles()),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(uuid.uuid4())),
        ):
            await NotificationService(MagicMock()).approval_requested(
                _run(user_id=uuid.uuid4()), agent=_agent(), spec=_spec(), approvals=approvals
            )

        assert written.calls[0]["render_context"]["tools"] == "gmail_send (Work), notion_search"

    @pytest.mark.anyio
    async def test_an_app_admin_is_part_of_the_admins_audience(self, written):
        """They hold no membership row; the `admins` resolver reaches them the
        same way it reaches an organization's own owners and admins."""
        root_id = uuid.uuid4()
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles()),
            patch(
                f"{MODULE}.member_repo.list_app_admin_ids", new=AsyncMock(return_value=[root_id])
            ),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members()),
        ):
            await NotificationService(MagicMock()).approval_requested(
                _run(user_id=None), agent=_agent(), spec=_spec(), approvals=_approvals("x")
            )

        assert written.calls[0]["recipients"] == [root_id]

    @pytest.mark.anyio
    async def test_a_run_with_no_user_still_reaches_the_admins(self, written):
        """A scheduled or channel run has nobody attached, and a parked run
        nobody is told about sits parked until somebody happens to look."""
        admin_id = uuid.uuid4()
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(admin_id)),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members()),
        ):
            await NotificationService(MagicMock()).approval_requested(
                _run(user_id=None), agent=_agent(), spec=_spec(), approvals=[]
            )

        call = written.calls[0]
        assert call["recipients"] == [admin_id]
        assert call["render_context"]["tools"] == "a tool call"

    @pytest.mark.anyio
    async def test_a_parked_run_with_nobody_at_all_is_not_an_error(self, written):
        """Every recipient gone is a state to survive, not to raise inside a `finally`."""
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles()),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members()),
        ):
            await NotificationService(MagicMock()).approval_requested(
                _run(user_id=uuid.uuid4()), agent=_agent(), spec=_spec(), approvals=_approvals("x")
            )

        assert written.calls == []

    @pytest.mark.anyio
    async def test_an_agent_can_send_approvals_only_to_whoever_asked(self, written):
        """The ticket's other case: an agent whose approvals are nobody's
        business but the asker's."""
        asker_id = uuid.uuid4()
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=AsyncMock()) as roles,
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(asker_id)),
        ):
            await NotificationService(MagicMock()).approval_requested(
                _run(user_id=uuid.uuid4()),
                agent=_agent(),
                spec=_spec(approvals=AlertSpec(to=[AlertAudience.INITIATOR])),
                approvals=_approvals("send_email"),
            )

        assert written.calls[0]["recipients"] == [asker_id]
        # Asked once, and only about who may decide has nothing to do with the
        # write path any more - `admins` was not named, and an audience that is
        # not named must not cost a query.
        roles.assert_not_awaited()

    @pytest.mark.anyio
    async def test_the_occurrence_id_is_the_approval_not_the_run(self, written):
        """A resumed run can park again on a new gated call while keeping the
        same `AgentRun.id` - the design's own occurrence key for this event
        is the approval id, precisely so the second request is not discarded
        as a repeat of the first."""
        run = _run(user_id=uuid.uuid4())
        approvals = _approvals("x")
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(uuid.uuid4())),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(uuid.uuid4())),
        ):
            await NotificationService(MagicMock()).approval_requested(
                run, agent=_agent(), spec=_spec(), approvals=approvals
            )

        assert (
            written.calls[0]["occurrence_id"]
            == hashlib.sha256(str(approvals[0].id).encode()).hexdigest()
        )
        assert written.calls[0]["occurrence_id"] != str(run.id)

    @pytest.mark.anyio
    async def test_two_pauses_on_the_same_run_get_two_occurrence_ids(self, written):
        run = _run(user_id=uuid.uuid4())
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(uuid.uuid4())),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(uuid.uuid4())),
        ):
            await NotificationService(MagicMock()).approval_requested(
                run, agent=_agent(), spec=_spec(), approvals=_approvals("x")
            )
            await NotificationService(MagicMock()).approval_requested(
                run, agent=_agent(), spec=_spec(), approvals=_approvals("y")
            )

        first, second = written.calls[0]["occurrence_id"], written.calls[1]["occurrence_id"]
        assert first != second

    @pytest.mark.anyio
    async def test_several_calls_parked_at_once_share_one_occurrence_id(self, written):
        """One write per pause, not per tool call - the sorted, joined set of
        approval ids is stable regardless of which order they are handed in."""
        run = _run(user_id=uuid.uuid4())
        approvals = _approvals("send_email", "delete_file")
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(uuid.uuid4())),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(uuid.uuid4())),
        ):
            await NotificationService(MagicMock()).approval_requested(
                run, agent=_agent(), spec=_spec(), approvals=approvals
            )

        assert (
            written.calls[0]["occurrence_id"]
            == hashlib.sha256(":".join(sorted(str(a.id) for a in approvals)).encode()).hexdigest()
        )

    @pytest.mark.anyio
    async def test_many_approvals_parked_at_once_fit_the_occurrence_id_column(self, written):
        """`notifications.occurrence_id` is `String(255)`; seven or more
        colon-joined UUIDs (37 chars apiece) would overflow it - the digest
        this event's occurrence key hashes to never does, regardless of how
        many tool calls parked at once."""
        run = _run(user_id=uuid.uuid4())
        approvals = _approvals(*[f"tool_{i}" for i in range(12)])
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(uuid.uuid4())),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(uuid.uuid4())),
        ):
            await NotificationService(MagicMock()).approval_requested(
                run, agent=_agent(), spec=_spec(), approvals=approvals
            )

        assert len(written.calls[0]["occurrence_id"]) <= 255

    @pytest.mark.anyio
    async def test_the_write_carries_a_savepoint(self, written):
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(uuid.uuid4())),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(uuid.uuid4())),
        ):
            await NotificationService(MagicMock()).approval_requested(
                _run(user_id=uuid.uuid4()), agent=_agent(), spec=_spec(), approvals=_approvals("x")
            )

        assert written.calls[0]["use_savepoint"] is True


def _parked(tool_id: str = "gmail_send-email", **args: object) -> MagicMock:
    """One parked call with these arguments, as `approval_email_calls` reads it."""
    approval = _approvals(tool_id)[0]
    approval.tool_args = args
    return approval


def _fields(approval: MagicMock) -> dict[str, str]:
    [call] = approval_email_calls([approval])
    return {field["label"]: field["value"] for field in call["fields"]}


class TestTheApprovalEmailNamesTheAction:
    @pytest.mark.parametrize(
        ("tool_id", "said"),
        [
            # Not "Email in Send": an unknown prefix is no service without hyphens.
            ("send_email", "Send email"),
            ("notion_notion-search", "Search in Notion"),
            ("github_create_issue", "Create issue in GitHub"),
            ("gmail_send-email", "Send email in Gmail"),
            ("agenticos_publish_agent", "Publish agent in AgenticOS"),
            ("notion_notion", "Notion notion"),
            ("x", "X"),
            ("__", "__"),
        ],
    )
    def test_a_tool_reads_as_what_it_does(self, tool_id: str, said: str) -> None:
        assert approval_action(tool_id) == said


class TestTheApprovalEmailQuotesTheDecidingArguments:
    """What the console's approval card shows before its Details fold, and nothing secret."""

    def test_where_it_goes_then_what_it_is_about_and_the_rest_is_counted(self) -> None:
        approval = _parked(
            to=["marta@client.example", "ops@client.example"],
            subject="Invoice NW-20418\nis overdue",
            body="Hello Marta",
            reason="The customer asked for a reminder",
            cc=[],
            bcc=None,
            notes="  ",
        )
        approval.account = "finance@northwind.example"

        [call] = approval_email_calls([approval])

        assert call["action"] == "Send email in Gmail"
        assert call["tool"] == "gmail_send-email"
        assert call["account"] == "finance@northwind.example"
        assert call["fields"] == [
            {"label": "To", "value": "marta@client.example, ops@client.example"},
            {"label": "Subject", "value": "Invoice NW-20418 is overdue"},
        ]
        # `body` and the agent's `reason` stay in the console; the empty ones are not counted.
        assert call["more"] == "2 more arguments in the console"

    def test_a_wrapped_subject_is_found_and_named_by_its_path(self) -> None:
        approval = _parked(
            "agenticos_create_task", payload={"title": "Call Marta", "to": "marta@client.example"}
        )

        assert _fields(approval) == {
            "Payload \u203a To": "marta@client.example",
            "Payload \u203a Title": "Call Marta",
        }

    def test_without_a_telling_name_the_first_spoken_argument_says_it(self) -> None:
        approval = _parked("run_job", reason="because", job="nightly-export", retries=3)

        [call] = approval_email_calls([approval])

        assert call["fields"] == [{"label": "Job", "value": "nightly-export"}]
        assert call["more"] == "2 more arguments in the console"

    def test_a_call_with_nothing_to_quote_is_its_action_alone(self) -> None:
        [call] = approval_email_calls([_parked("restart")])

        assert call["fields"] == []
        assert call["more"] == ""
        assert call["delegate"] == ""

    @pytest.mark.security
    def test_a_capabilitys_private_keys_are_never_quoted_or_counted(self) -> None:
        """The queue shows them only to somebody who may see the run, and one email
        is written for every recipient."""
        approval = _parked("share_memory", claim="Anna is on sick leave until May", audience="team")
        approval.capability_tool_id = "share_memory"

        [call] = approval_email_calls([approval])

        assert "sick leave" not in str(call)
        assert call["fields"] == [{"label": "Audience", "value": "team"}]
        assert call["more"] == ""

    @pytest.mark.security
    def test_an_argument_named_like_a_credential_is_never_quoted(self) -> None:
        approval = _parked(
            "http_request",
            url="https://api.example.com/v1/charge",
            api_key="hunter2",
            Authorization="Basic abc",
            client_secret="s3cr3t",
            password="pw",
        )

        [call] = approval_email_calls([approval])

        assert call["fields"] == [{"label": "Url", "value": "https://api.example.com/v1/charge"}]
        for secret in ("hunter2", "Basic abc", "s3cr3t", "pw"):
            assert secret not in str(call["fields"])
        assert call["more"] == "4 more arguments in the console"

    @pytest.mark.security
    def test_a_credential_inside_a_quoted_value_is_redacted(self) -> None:
        fields = _fields(
            _parked("fetch", url="https://bot:pa55word@api.example.com/x?token=abc123")
        )

        assert fields["Url"] == (
            "https://[redacted:url_credentials]@api.example.com/x?[redacted:query_secret]"
        )

    @pytest.mark.security
    def test_invisible_and_direction_changing_characters_are_written_out(self) -> None:
        """Text that reads differently from what the call will be given is no reason to approve."""
        fields = _fields(_parked("write_file", path="invoice\u202efdp.exe"))

        assert fields["Path"] == "invoice\\u{202E}fdp.exe"

    def test_an_id_that_is_only_an_id_is_left_for_the_console(self) -> None:
        approval = _parked("delete_row", record_id=str(uuid.uuid4()), name="Q4 forecast")

        [call] = approval_email_calls([approval])

        assert call["fields"] == [{"label": "Name", "value": "Q4 forecast"}]
        assert call["more"] == "1 more argument in the console"

    def test_a_long_value_is_cut_short(self) -> None:
        fields = _fields(_parked("post", message="word " * 100))

        assert len(fields["Message"]) == APPROVAL_EMAIL_VALUE_CHARS
        assert fields["Message"].endswith("…")

    def test_a_delegate_asking_is_named(self) -> None:
        approval = _parked("send_email")
        approval.subagent_name = "Researcher"

        [call] = approval_email_calls([approval])

        assert call["delegate"] == "Researcher"


class TestTheApprovalEmailContext:
    @pytest.mark.anyio
    async def test_the_calls_and_the_sentence_are_kept_for_the_email(self, written):
        approval = _parked(to="marta@client.example", subject="Overdue")
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(uuid.uuid4())),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members()),
        ):
            await NotificationService(MagicMock()).approval_requested(
                _run(), agent=_agent(), spec=_spec(), approvals=[approval]
            )

        context = written.calls[0]["render_context"]
        assert context["wants_to"] == "send email in Gmail"
        assert context["calls"][0]["fields"][0] == {"label": "To", "value": "marta@client.example"}
        assert context["calls_more"] == ""
        assert context["on_behalf_of"] == ""

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        ("parked", "shown", "more"),
        [(2, 2, ""), (5, 3, "2 more calls in the console"), (4, 3, "1 more call in the console")],
    )
    async def test_past_the_first_few_calls_the_rest_are_counted(
        self, written, parked: int, shown: int, more: str
    ):
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(uuid.uuid4())),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members()),
        ):
            await NotificationService(MagicMock()).approval_requested(
                _run(),
                agent=_agent(),
                spec=_spec(),
                approvals=_approvals(*[f"tool_{i}" for i in range(parked)]),
            )

        context = written.calls[0]["render_context"]
        assert len(context["calls"]) == shown
        assert context["calls_more"] == more
        assert context["wants_to"] == f"make {parked} tool calls"

    @pytest.mark.anyio
    async def test_a_run_with_no_call_leaves_the_sentence_to_the_tool_list(self, written):
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(uuid.uuid4())),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members()),
        ):
            await NotificationService(MagicMock()).approval_requested(
                _run(), agent=_agent(), spec=_spec(), approvals=[]
            )

        context = written.calls[0]["render_context"]
        assert context["wants_to"] == "" and context["calls"] == []

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        ("full_name", "named"),
        [("Anna Kowalska", "Anna Kowalska"), (None, "anna@northwind.example")],
    )
    async def test_the_runs_person_is_named_as_whose_run_it_is(
        self, written, full_name: str | None, named: str
    ):
        person = uuid.uuid4()
        user = MagicMock(full_name=full_name, email="anna@northwind.example")
        lookup = AsyncMock(return_value=user)
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles()),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(person)),
            patch(f"{MODULE}.user_repo.get_by_id", new=lookup),
        ):
            await NotificationService(MagicMock()).approval_requested(
                _run(user_id=person), agent=_agent(), spec=_spec(), approvals=_approvals("x")
            )

        assert written.calls[0]["render_context"]["on_behalf_of"] == named
        lookup.assert_awaited_once_with(ANY, person)

    @pytest.mark.anyio
    async def test_a_run_whose_person_is_gone_names_nobody(self, written):
        person = uuid.uuid4()
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles()),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(person)),
        ):
            await NotificationService(MagicMock()).approval_requested(
                _run(user_id=person), agent=_agent(), spec=_spec(), approvals=_approvals("x")
            )

        assert written.calls[0]["render_context"]["on_behalf_of"] == ""

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_a_chat_strangers_run_is_not_said_to_be_the_publishers(self, written):
        """The publisher asked nothing; `asked_by` names who did."""
        publisher = uuid.uuid4()
        lookup = AsyncMock()
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles()),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(publisher)),
            patch(f"{MODULE}.channel_identity_repo.get_by_id", new=AsyncMock(return_value=None)),
            patch(f"{MODULE}.user_repo.get_by_id", new=lookup),
        ):
            await NotificationService(MagicMock()).approval_requested(
                _run(
                    user_id=publisher,
                    initiated_by_publisher_fallback=True,
                    channel_identity_id=uuid.uuid4(),
                ),
                agent=_agent(),
                spec=_spec(),
                approvals=_approvals("x"),
            )

        assert written.calls[0]["render_context"]["on_behalf_of"] == ""
        lookup.assert_not_awaited()


class TestAnOnlookerReadsOnlyTheAction:
    @pytest.mark.security
    def test_arguments_and_the_asking_delegate_are_dropped(self) -> None:
        approval = _parked(to="marta@client.example", subject="Overdue")
        approval.account = "Work"
        approval.subagent_name = "Researcher"

        [call] = onlooker_approval_calls(approval_email_calls([approval]))

        assert call == {
            "action": "Send email in Gmail",
            "tool": "gmail_send-email",
            "account": "Work",
            "delegate": "",
            "fields": [],
            "more": "",
        }

    @pytest.mark.parametrize("stored", [None, "send_email", {"calls": []}])
    def test_a_notice_stored_without_calls_has_none(self, stored: object) -> None:
        assert onlooker_approval_calls(stored) == []

    @pytest.mark.security
    @pytest.mark.parametrize(("may_decide", "pending"), [(False, True), (True, False)])
    def test_the_send_time_split_strips_arguments_and_person_for_an_onlooker(
        self, may_decide: bool, pending: bool
    ) -> None:
        """The stored row is the same for everyone; what is mailed depends on who reads it."""
        approval = _parked(to="marta@client.example")
        notification = MagicMock(
            event_type=NotificationEventType.APPROVAL_REQUESTED.value,
            render_context={
                "agent_name": "Invoice Triage",
                "calls": approval_email_calls([approval]),
                "on_behalf_of": "Anna Kowalska",
                "approvals_url": "https://console.example/runs?tab=approvals",
            },
        )

        key, context = NotificationDeliveryService(MagicMock())._render(
            notification, recipient=MagicMock(is_app_admin=False), may_decide=may_decide
        )

        assert (key is EmailKey.APPROVAL_PENDING) is pending
        assert ("on_behalf_of" in context) is not pending
        assert ("marta@client.example" in str(context)) is not pending
        assert context["calls"][0]["action"] == "Send email in Gmail"

    def test_a_stored_entry_that_is_not_a_call_is_skipped(self) -> None:
        assert onlooker_approval_calls(["send_email", {"action": "Run"}]) == [
            {"action": "Run", "tool": "", "account": "", "delegate": "", "fields": [], "more": ""}
        ]


class TestAnsweredWhileAway:
    """#2108: a chat turn that finished after its person left links back to the chat."""

    @pytest.mark.anyio
    async def test_the_person_is_told_the_answer_landed_and_where(self, written):
        person, conversation = uuid.uuid4(), uuid.uuid4()
        run = _run(user_id=person)
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(person)):
            await NotificationService(MagicMock()).answered_while_away(
                run, agent=_agent(), conversation_id=conversation, error=None
            )

        call = written.calls[0]
        assert call["event_type"] is NotificationEventType.RUN_COMPLETED
        assert call["recipients"] == [person]
        assert f"/chat?id={conversation}" in call["context_url"]
        assert "answered while you were away" in call["summary"]

    @pytest.mark.anyio
    async def test_a_turn_that_did_not_finish_is_told_as_a_failure_with_its_reason(self, written):
        person = uuid.uuid4()
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(person)):
            await NotificationService(MagicMock()).answered_while_away(
                _run(user_id=person),
                agent=_agent(),
                conversation_id=uuid.uuid4(),
                error="it timed out",
            )

        call = written.calls[0]
        assert call["event_type"] is NotificationEventType.RUN_FAILED
        assert "it timed out" in call["summary"]

    @pytest.mark.anyio
    async def test_a_person_no_longer_a_member_is_told_nothing(self, written):
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members()):
            await NotificationService(MagicMock()).answered_while_away(
                _run(user_id=uuid.uuid4()), agent=_agent(), conversation_id=uuid.uuid4(), error=None
            )

        assert written.calls == []


class TestWorkflowFinished:
    """#3959 review: a workflow an agent stopped waiting on tells its person how it ended."""

    @staticmethod
    def _workflow_run(status: str, principal: uuid.UUID | None) -> MagicMock:
        return MagicMock(
            id=uuid.uuid4(),
            workflow_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            execution_principal_user_id=principal,
            status=status,
            error={"message": "secret upstream detail"},
        )

    @pytest.mark.anyio
    async def test_a_finished_run_links_to_itself(self, written):
        person = uuid.uuid4()
        run = self._workflow_run("succeeded", person)
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(person)):
            await NotificationService(MagicMock()).workflow_finished(run, workflow_name="Invoices")

        call = written.calls[0]
        assert call["event_type"] is NotificationEventType.RUN_COMPLETED
        assert call["recipients"] == [person]
        assert call["occurrence_id"] == str(run.id)
        assert f"/workflows/{run.workflow_id}/runs/{run.id}" in call["context_url"]
        assert call["summary"] == "Invoices finished."
        assert call["render_context"]["wording"] == "workflow_finished"

    @pytest.mark.anyio
    @pytest.mark.security
    async def test_a_run_that_did_not_finish_names_how_it_ended_never_its_error(self, written):
        person = uuid.uuid4()
        run = self._workflow_run("budget_exceeded", person)
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(person)):
            await NotificationService(MagicMock()).workflow_finished(run, workflow_name="Invoices")

        call = written.calls[0]
        assert call["event_type"] is NotificationEventType.RUN_FAILED
        assert call["summary"] == "Invoices did not finish: budget exceeded."
        assert call["render_context"]["status"] == "budget_exceeded"
        assert "secret upstream detail" not in str(call)

    @pytest.mark.anyio
    @pytest.mark.parametrize("member", [True, False])
    async def test_nobody_is_told_without_a_person_who_is_still_a_member(self, written, member):
        person = uuid.uuid4()
        run = self._workflow_run("succeeded", person if member else None)
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members()):
            await NotificationService(MagicMock()).workflow_finished(run, workflow_name="Invoices")

        assert written.calls == []


class TestRunCompletedAndFailed:
    """A run that ended off a surface nobody was watching live - `WEB`'s
    exclusion is `_notify`'s job (`tests/test_coverage_edges.py`), not this
    service's; these tests are about the audience and the write itself."""

    @pytest.mark.anyio
    async def test_the_initiator_is_told_a_run_completed(self, written):
        initiator = uuid.uuid4()
        run = _run(user_id=initiator)
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(initiator)):
            await NotificationService(MagicMock()).run_completed(run, agent=_agent())

        call = written.calls[0]
        assert call["event_type"] is NotificationEventType.RUN_COMPLETED
        assert call["recipients"] == [initiator]
        assert call["occurrence_id"] == str(run.id)
        assert call["use_savepoint"] is True

    @pytest.mark.anyio
    async def test_the_row_keeps_the_agents_face_for_the_inbox(self, written):
        initiator = uuid.uuid4()
        agent = _agent()
        agent.slug = "support"
        agent.has_avatar = False
        agent.avatar_color = 3
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(initiator)):
            await NotificationService(MagicMock()).run_completed(
                _run(user_id=initiator), agent=agent
            )

        context = written.calls[0]["render_context"]
        assert context["agent_id"] == str(agent.id)
        assert context["agent_slug"] == "support"
        assert context["agent_has_avatar"] is False
        assert context["agent_avatar_color"] == 3

    @pytest.mark.anyio
    async def test_a_run_with_no_initiator_notifies_nobody(self, written):
        await NotificationService(MagicMock()).run_completed(_run(user_id=None), agent=_agent())

        assert written.calls == []

    @pytest.mark.anyio
    async def test_an_initiator_no_longer_a_member_notifies_nobody(self, written):
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members()):
            await NotificationService(MagicMock()).run_completed(
                _run(user_id=uuid.uuid4()), agent=_agent()
            )

        assert written.calls == []

    @pytest.mark.anyio
    async def test_a_publisher_fallback_run_notifies_nobody(self, written):
        """A public embed, a hosted page or an unlinked channel message runs
        as the surface's publisher - `user_id` is set, but that person did
        not start this run, and a busy public surface would otherwise mail
        its publisher after every anonymous visitor's turn."""
        publisher = uuid.uuid4()
        run = _run(user_id=publisher, initiated_by_publisher_fallback=True)
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(publisher)):
            await NotificationService(MagicMock()).run_completed(run, agent=_agent())

        assert written.calls == []

    @pytest.mark.anyio
    async def test_the_initiator_is_told_a_run_failed_with_its_reason(self, written):
        initiator = uuid.uuid4()
        run = _run(user_id=initiator)
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(initiator)):
            await NotificationService(MagicMock()).run_failed(
                run, agent=_agent(), error="provider timeout"
            )

        call = written.calls[0]
        assert call["event_type"] is NotificationEventType.RUN_FAILED
        assert call["recipients"] == [initiator]
        assert "provider timeout" in call["summary"]

    @pytest.mark.anyio
    async def test_a_failure_with_no_reason_still_notifies(self, written):
        initiator = uuid.uuid4()
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(initiator)):
            await NotificationService(MagicMock()).run_failed(
                _run(user_id=initiator), agent=_agent(), error=None
            )

        assert len(written.calls) == 1

    @pytest.mark.anyio
    async def test_a_failed_run_with_no_initiator_notifies_nobody(self, written):
        await NotificationService(MagicMock()).run_failed(
            _run(user_id=None), agent=_agent(), error="x"
        )

        assert written.calls == []

    @pytest.mark.anyio
    async def test_a_failed_runs_initiator_no_longer_a_member_notifies_nobody(self, written):
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members()):
            await NotificationService(MagicMock()).run_failed(
                _run(user_id=uuid.uuid4()), agent=_agent(), error="x"
            )

        assert written.calls == []

    @pytest.mark.anyio
    async def test_a_failed_publisher_fallback_run_notifies_nobody(self, written):
        publisher = uuid.uuid4()
        run = _run(user_id=publisher, initiated_by_publisher_fallback=True)
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(publisher)):
            await NotificationService(MagicMock()).run_failed(run, agent=_agent(), error="x")

        assert written.calls == []


_UNSET = object()


def _doc(
    *, org_id=_UNSET, initiated_by=None, kb_id=None, filename="handbook.pdf", collection="docs"
):
    doc = MagicMock()
    doc.id = uuid.uuid4()
    doc.organization_id = uuid.uuid4() if org_id is _UNSET else org_id
    doc.initiated_by_user_id = initiated_by
    doc.knowledge_base_id = kb_id
    doc.filename = filename
    doc.collection_name = collection
    return doc


class TestIngestionFailed:
    """A single document's own outcome, and only the bad one.

    There used to be a matching `ingestion_completed`, written once per file
    that indexed cleanly. It is gone: a notification saying nothing went wrong,
    one per file, in a feature whose ordinary use is dropping thirty files into
    a collection at once. The audience, the dedup key and the organization gate
    tested below are the ones it shared, and they are still the contract - it
    is only the success case that no longer writes.
    """

    @pytest.mark.anyio
    async def test_the_uploader_is_told_a_document_did_not_index(self, written):
        uploader = uuid.uuid4()
        doc = _doc(initiated_by=uploader)
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(uploader)):
            await NotificationService(MagicMock()).ingestion_failed(
                doc, attempt=1, error_message="unreadable PDF"
            )

        call = written.calls[0]
        assert call["event_type"] is NotificationEventType.INGESTION_FAILED
        assert call["recipients"] == [uploader]
        assert call["occurrence_id"] == f"{doc.id}:1"
        assert call["organization_id"] == doc.organization_id
        assert call["use_savepoint"] is True

    @pytest.mark.anyio
    async def test_a_document_that_indexed_cleanly_tells_nobody(self, written):
        """The producer is gone, and so is the method - a call site that still
        expects one is a failure here rather than a silent reappearance of the
        noisiest thing the inbox had."""
        assert not hasattr(NotificationService, "ingestion_completed")

    @pytest.mark.anyio
    async def test_the_occurrence_id_carries_the_attempt_it_settled(self, written):
        """Not `doc.ingestion_attempt` - the caller's own, passed in (#1598)."""
        uploader = uuid.uuid4()
        doc = _doc(initiated_by=uploader)
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(uploader)):
            await NotificationService(MagicMock()).ingestion_failed(
                doc, attempt=3, error_message="x"
            )

        assert written.calls[0]["occurrence_id"] == f"{doc.id}:3"

    @pytest.mark.anyio
    async def test_a_synced_document_falls_back_to_the_administrators(self, written):
        """No uploader to tell individually - a connector sync's rows carry
        no `initiated_by_user_id` at all."""
        admin = uuid.uuid4()
        doc = _doc(initiated_by=None)
        with patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(admin)):
            await NotificationService(MagicMock()).ingestion_failed(
                doc, attempt=1, error_message="x"
            )

        assert written.calls[0]["recipients"] == [admin]

    @pytest.mark.anyio
    async def test_the_uploader_is_told_a_document_failed_with_its_reason(self, written):
        uploader = uuid.uuid4()
        doc = _doc(initiated_by=uploader)
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(uploader)):
            await NotificationService(MagicMock()).ingestion_failed(
                doc, attempt=2, error_message="unreadable PDF"
            )

        call = written.calls[0]
        assert call["event_type"] is NotificationEventType.INGESTION_FAILED
        assert call["occurrence_id"] == f"{doc.id}:2"
        assert "unreadable PDF" in call["summary"]

    @pytest.mark.anyio
    async def test_a_failed_documents_organization_gates_it_too(self, written):
        doc = _doc(org_id=None, initiated_by=uuid.uuid4())

        await NotificationService(MagicMock()).ingestion_failed(doc, attempt=1, error_message="x")

        assert written.calls == []

    @pytest.mark.anyio
    async def test_a_failed_documents_uploader_no_longer_a_member_notifies_nobody(self, written):
        """No admin fallback here, the same as `run_completed`'s: the id was
        real, not null, so this is not the case the fallback is for."""
        doc = _doc(initiated_by=uuid.uuid4())
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members()):
            await NotificationService(MagicMock()).ingestion_failed(
                doc, attempt=1, error_message="x"
            )

        assert written.calls == []


class TestSyncCompletedAndFailed:
    """The whole-attempt half of Decision 1's ingestion events - a connector
    sync's own outcome, wired at the `rag_tasks.py` call sites rather than
    inside `RAGSyncService`/`SyncSourceService` (Decision 1's "hooking both
    double-fires" rule)."""

    @pytest.mark.anyio
    async def test_the_triggering_user_is_told_the_sync_finished(self, written):
        triggerer = uuid.uuid4()
        org_id = uuid.uuid4()
        kb_id = uuid.uuid4()
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(triggerer)):
            await NotificationService(MagicMock()).sync_completed(
                organization_id=org_id,
                initiator_user_id=triggerer,
                occurrence_id="log-1:2024-01-01",
                collection_name="docs",
                collection_id=kb_id,
                ingested=3,
                updated=1,
                skipped=2,
                removed=4,
                failed=0,
            )

        call = written.calls[0]
        # Every category the run counted, removals included: a removal-only
        # sync used to read as one that did nothing.
        assert call["summary"] == (
            "Sync of 'docs' finished: 3 ingested, 1 updated, 2 skipped, 4 removed, 0 failed."
        )
        assert call["event_type"] is NotificationEventType.INGESTION_COMPLETED
        assert call["recipients"] == [triggerer]
        assert call["occurrence_id"] == "log-1:2024-01-01"
        assert call["organization_id"] == org_id
        assert str(kb_id) in call["render_context"]["collection_id"]

    @pytest.mark.anyio
    async def test_a_scheduled_syncs_completion_falls_back_to_the_administrators(self, written):
        admin = uuid.uuid4()
        with patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(admin)):
            await NotificationService(MagicMock()).sync_completed(
                organization_id=uuid.uuid4(),
                initiator_user_id=None,
                occurrence_id="log-2:2024-01-01",
                collection_name="docs",
                collection_id=None,
                ingested=0,
                updated=0,
                skipped=0,
                removed=0,
                failed=0,
            )

        assert written.calls[0]["recipients"] == [admin]
        assert written.calls[0]["render_context"]["collection_id"] == ""

    @pytest.mark.anyio
    async def test_nobody_to_notify_writes_nothing(self, written):
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members()):
            await NotificationService(MagicMock()).sync_completed(
                organization_id=uuid.uuid4(),
                initiator_user_id=uuid.uuid4(),
                occurrence_id="log-3:2024-01-01",
                collection_name="docs",
                collection_id=None,
                ingested=1,
                updated=0,
                skipped=0,
                removed=0,
                failed=0,
            )

        assert written.calls == []

    @pytest.mark.anyio
    async def test_the_triggering_user_is_told_the_sync_failed_with_its_reason(self, written):
        triggerer = uuid.uuid4()
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(triggerer)):
            await NotificationService(MagicMock()).sync_failed(
                organization_id=uuid.uuid4(),
                initiator_user_id=triggerer,
                occurrence_id="src-1:2024-01-01",
                collection_name="docs",
                collection_id=None,
                error="Unknown connector: not_a_real_connector",
            )

        call = written.calls[0]
        assert call["event_type"] is NotificationEventType.INGESTION_FAILED
        assert "Unknown connector" in call["summary"]

    @pytest.mark.anyio
    async def test_a_failed_syncs_no_initiator_falls_back_to_the_administrators(self, written):
        admin = uuid.uuid4()
        with patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(admin)):
            await NotificationService(MagicMock()).sync_failed(
                organization_id=uuid.uuid4(),
                initiator_user_id=None,
                occurrence_id="src-2:2024-01-01",
                collection_name="docs",
                collection_id=None,
                error="Source has no assigned collection.",
            )

        assert written.calls[0]["recipients"] == [admin]

    @pytest.mark.anyio
    async def test_a_source_with_no_collection_keeps_the_gates_empty_marker(self, written):
        """An empty `collection_name` beside an empty `collection_id` is what
        tells `_collections_visible` a source was never assigned a collection
        from one whose collection was deleted mid-sync - and the two are shown
        to different people, so a readable stand-in in this field hides the
        failure from the very person who triggered it."""
        triggerer = uuid.uuid4()
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(triggerer)):
            await NotificationService(MagicMock()).sync_failed(
                organization_id=uuid.uuid4(),
                initiator_user_id=triggerer,
                occurrence_id="src-4:2024-01-01",
                collection_name="",
                collection_id=None,
                error="Source has no assigned collection.",
            )

        call = written.calls[0]
        assert call["render_context"]["collection_name"] == ""
        assert call["render_context"]["collection_id"] == ""
        # The sentence still reads, without an empty pair of quotes in it.
        assert call["summary"] == (
            "Sync of a source with no collection failed: Source has no assigned collection."
        )

    @pytest.mark.anyio
    async def test_a_failed_sync_with_nobody_to_tell_writes_nothing(self, written):
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members()):
            await NotificationService(MagicMock()).sync_failed(
                organization_id=uuid.uuid4(),
                initiator_user_id=uuid.uuid4(),
                occurrence_id="src-3:2024-01-01",
                collection_name="docs",
                collection_id=None,
                error="x",
            )

        assert written.calls == []


def _entry(
    *,
    action: str,
    org_id=_UNSET,
    actor=_UNSET,
    target_type="user",
    impersonator=None,
):
    entry = MagicMock()
    entry.id = uuid.uuid4()
    entry.action = action
    entry.organization_id = uuid.uuid4() if org_id is _UNSET else org_id
    entry.actor_user_id = uuid.uuid4() if actor is _UNSET else actor
    entry.target_type = target_type
    # `MagicMock()` is truthy by default, and `security_event` reads this
    # with `entry.impersonator_user_id or entry.actor_user_id` - an
    # unconfigured mock here would silently win that `or` on every test that
    # never mentions impersonation, rather than falling through to the actor
    # every one of them actually means to assert on.
    entry.impersonator_user_id = impersonator
    return entry


class TestSecurityEventAndConfigurationChanged:
    """The two mandatory events, wired at the record_audit call sites this
    plan curates as genuinely security-sensitive (#1598) - impersonation, an
    organization's own secrets and sandbox connections, an app admin's user
    management, and the deployment's own settings.

    Rate limiting itself is not this class's job: both methods pass
    `actor_user_id` through to `NotificationCenterService.write`, which
    already carries the per-`(actor_user_id, event_type)` mandatory-write
    limit (built in phase 2, `tests/integration/test_notification_center.py`
    - `test_a_rate_limited_mandatory_write_coalesces_rather_than_dropping` and
    its siblings). What belongs here is that the id reaches that call
    correctly."""

    @pytest.mark.anyio
    async def test_an_org_scoped_entry_reaches_that_organizations_admins(self, written):
        admin = uuid.uuid4()
        entry = _entry(action="secret.created", target_type="secret")
        with patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(admin)):
            await NotificationService(MagicMock()).security_event(entry)

        call = written.calls[0]
        assert call["event_type"] is NotificationEventType.SECURITY_EVENT
        assert call["recipients"] == [admin]
        assert call["occurrence_id"] == str(entry.id)
        assert call["organization_id"] == entry.organization_id
        assert call["actor_user_id"] == entry.actor_user_id
        assert call["use_savepoint"] is True
        assert call["context_url"] == f"/vault?org={entry.organization_id}"

    @pytest.mark.anyio
    async def test_an_impersonated_write_rate_limits_the_impersonator_not_the_target(self, written):
        """`record_audit` records an impersonated write's *actor* as the
        impersonated account and the *impersonator* separately - keying the
        rate limit on the actor alone gave every impersonated target its own
        fresh budget and never bounded the administrator actually doing the
        impersonating."""
        admin = uuid.uuid4()
        impersonator = uuid.uuid4()
        entry = _entry(action="secret.created", target_type="secret", impersonator=impersonator)
        with patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(admin)):
            await NotificationService(MagicMock()).security_event(entry)

        assert written.calls[0]["actor_user_id"] == impersonator
        assert written.calls[0]["actor_user_id"] != entry.actor_user_id

    @pytest.mark.anyio
    async def test_an_org_scoped_entry_never_reaches_a_deployment_app_admin_alone(self, written):
        """`_security_audience` never unions in app admins for an org-scoped
        row - unlike `_administrator_ids` - because an app admin with no
        membership in this organization has no standing over its secret."""
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles()),
            patch(
                f"{MODULE}.member_repo.list_app_admin_ids",
                new=AsyncMock(return_value=[uuid.uuid4()]),
            ),
        ):
            await NotificationService(MagicMock()).security_event(
                _entry(action="secret.created", target_type="secret")
            )

        assert written.calls == []

    @pytest.mark.anyio
    async def test_an_app_admin_scoped_entry_reaches_deployment_app_admins(self, written):
        app_admin = uuid.uuid4()
        entry = _entry(action="admin.user.impersonate", org_id=None, target_type="user")
        with patch(
            f"{MODULE}.member_repo.list_app_admin_ids", new=AsyncMock(return_value=[app_admin])
        ):
            await NotificationService(MagicMock()).security_event(entry)

        call = written.calls[0]
        assert call["recipients"] == [app_admin]
        assert call["organization_id"] is None
        assert call["context_url"] == "/admin/users"

    @pytest.mark.anyio
    async def test_an_unrecognised_target_type_falls_back_to_the_admin_console(self, written):
        with patch(
            f"{MODULE}.member_repo.list_app_admin_ids", new=AsyncMock(return_value=[uuid.uuid4()])
        ):
            await NotificationService(MagicMock()).security_event(
                _entry(action="something.new", org_id=None, target_type="something_new")
            )

        assert written.calls[0]["context_url"] == "/admin"

    @pytest.mark.anyio
    async def test_an_action_with_no_curated_sentence_still_names_itself(self, written):
        with patch(
            f"{MODULE}.member_repo.list_app_admin_ids", new=AsyncMock(return_value=[uuid.uuid4()])
        ):
            await NotificationService(MagicMock()).security_event(
                _entry(action="something.new", org_id=None, target_type=None)
            )

        assert "something.new" in written.calls[0]["summary"]

    @pytest.mark.anyio
    async def test_nobody_to_tell_writes_nothing(self, written):
        with patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles()):
            await NotificationService(MagicMock()).security_event(
                _entry(action="secret.created", target_type="secret")
            )

        assert written.calls == []

    @pytest.mark.anyio
    async def test_an_actorless_entry_passes_no_actor_through(self, written):
        """The approval expiry sweep is the one `record_audit` caller with no
        actor - not one of this plan's curated call sites, but `write`'s own
        rate limit only turns on for a mandatory event type when
        `actor_user_id is not None` (`NotificationCenterService.write`), so a
        null one here must reach it as `None`, not skip the write outright."""
        admin = uuid.uuid4()
        with patch(f"{MODULE}.member_repo.list_app_admin_ids", new=AsyncMock(return_value=[admin])):
            await NotificationService(MagicMock()).security_event(
                _entry(action="secret.created", org_id=None, actor=None, target_type="secret")
            )

        call = written.calls[0]
        assert call["recipients"] == [admin]
        assert call["actor_user_id"] is None

    @pytest.mark.anyio
    async def test_configuration_changed_always_reaches_app_admins_never_org_admins(self, written):
        app_admin = uuid.uuid4()
        entry = _entry(action="deployment.settings_updated", org_id=None, target_type="deployment")
        with (
            patch(
                f"{MODULE}.member_repo.list_app_admin_ids", new=AsyncMock(return_value=[app_admin])
            ),
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(uuid.uuid4())),
            patch(f"{MODULE}.user_repo.get_by_id", new=AsyncMock(return_value=None)),
        ):
            await NotificationService(MagicMock()).configuration_changed(entry)

        call = written.calls[0]
        assert call["event_type"] is NotificationEventType.CONFIGURATION_CHANGED
        assert call["recipients"] == [app_admin]
        assert call["organization_id"] is None
        assert call["actor_user_id"] == entry.actor_user_id

    @pytest.mark.anyio
    async def test_configuration_changed_names_who_changed_what(self, written):
        """Three bare "settings were updated" rows told an administrator
        nothing: the row names the person and the fields the audit entry
        recorded - the real administrator, not the account they acted as."""
        admin, impersonator = uuid.uuid4(), uuid.uuid4()
        entry = _entry(
            action="deployment.settings_updated",
            org_id=None,
            target_type="deployment",
            impersonator=impersonator,
        )
        entry.details = {"fields": ["maintenance_mode", "currency_settings"]}
        person = MagicMock(full_name="Ada Admin", email="ada@example.com")
        get_user = AsyncMock(return_value=person)
        with (
            patch(f"{MODULE}.member_repo.list_app_admin_ids", new=AsyncMock(return_value=[admin])),
            patch(f"{MODULE}.user_repo.get_by_id", new=get_user),
        ):
            await NotificationService(MagicMock()).configuration_changed(entry)

        call = written.calls[0]
        get_user.assert_awaited_once_with(ANY, impersonator)
        assert call["summary"] == (
            "Ada Admin changed the deployment's settings: maintenance mode, currency settings."
        )
        assert call["render_context"]["actor_name"] == "Ada Admin"
        assert call["render_context"]["fields"] == "maintenance mode, currency settings"

    @pytest.mark.anyio
    async def test_configuration_changed_without_a_person_or_fields_keeps_the_plain_sentence(
        self, written
    ):
        entry = _entry(
            action="deployment.settings_updated", org_id=None, actor=None, target_type="deployment"
        )
        entry.details = None
        with patch(
            f"{MODULE}.member_repo.list_app_admin_ids", new=AsyncMock(return_value=[uuid.uuid4()])
        ):
            await NotificationService(MagicMock()).configuration_changed(entry)

        call = written.calls[0]
        assert call["summary"] == "The deployment's settings were updated."
        assert call["render_context"]["actor_name"] is None
        assert call["render_context"]["fields"] is None

    @pytest.mark.anyio
    async def test_configuration_changed_with_no_app_admins_writes_nothing(self, written):
        with patch(f"{MODULE}.member_repo.list_app_admin_ids", new=AsyncMock(return_value=[])):
            await NotificationService(MagicMock()).configuration_changed(
                _entry(action="deployment.settings_updated", org_id=None, target_type="deployment")
            )

        assert written.calls == []


class TestUsageReport:
    @pytest.mark.anyio
    async def test_an_organization_that_ran_nothing_gets_no_report(self, written):
        """A weekly '0 runs, $0.00' is what teaches people to filter the sender."""
        with patch(f"{MODULE}.agent_run_repo.cost_breakdown", new=AsyncMock(return_value=[])):
            reported = await NotificationService(MagicMock()).usage_report(
                uuid.uuid4(), period="weekly", window_start=datetime.now(UTC)
            )

        assert reported is False
        assert written.calls == []

    @pytest.mark.anyio
    async def test_a_swallowed_write_failure_reports_nothing_written(self, monkeypatch):
        """`write()` can return `[]` for a reason other than "nothing to
        report" - a rate limit, or a savepoint that swallowed a DB error
        (Decision 2). `usage_report` must not claim a report went out when
        the underlying write never actually landed."""
        monkeypatch.setattr(NotificationCenterService, "write", AsyncMock(return_value=[]))
        rows = [(uuid.uuid4(), "gpt-5", Decimal("2.00"), 3)]
        with (
            _ran(rows),
            patch(f"{MODULE}.organization_spend_since", new=_bill("2.00")),
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(uuid.uuid4())),
            patch(f"{MODULE}.organization_repo.get_by_id", new=AsyncMock(return_value=None)),
        ):
            reported = await NotificationService(MagicMock()).usage_report(
                uuid.uuid4(), period="weekly", window_start=datetime.now(UTC)
            )

        assert reported is False

    @pytest.mark.anyio
    async def test_the_run_count_sums_every_row_and_the_agents_are_counted_once(self, written):
        """The breakdown is per agent *and* model, so one agent that was
        repointed mid-window appears on two rows - four runs, one agent, not
        two."""
        one_agent = uuid.uuid4()
        rows = [
            (one_agent, "gpt-5", Decimal("2.00"), 3),
            (one_agent, "claude", Decimal("0.50"), 1),
        ]
        with (
            _ran(rows),
            patch(f"{MODULE}.organization_spend_since", new=_bill("2.50")),
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(uuid.uuid4())),
            patch(f"{MODULE}.organization_repo.get_by_id", new=AsyncMock(return_value=None)),
        ):
            reported = await NotificationService(MagicMock()).usage_report(
                uuid.uuid4(), period="monthly", window_start=datetime.now(UTC)
            )

        assert reported is True
        context = written.calls[0]["render_context"]
        assert context["runs"] == "4"
        assert context["agents"] == "1"
        assert context["period"] == "month"

    @pytest.mark.anyio
    @pytest.mark.parametrize(("bill", "reported"), [("0", False), ("1.32", True)])
    async def test_a_window_with_no_counted_run_is_reported_only_when_it_cost_something(
        self, written, bill, reported
    ):
        """Evals alone leave no run to count; what they spent still has to be told."""
        rows = [(uuid.uuid4(), "gpt-5", Decimal(bill), 7)]
        with (
            patch(f"{MODULE}.agent_run_repo.cost_breakdown", new=AsyncMock(return_value=rows)),
            patch(f"{MODULE}.agent_run_repo.count_runs", new=AsyncMock(return_value=0)),
            patch(f"{MODULE}.agent_run_repo.runs_by_agent", new=AsyncMock(return_value=[])),
            patch(f"{MODULE}.organization_spend_since", new=_bill(bill)),
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(uuid.uuid4())),
            patch(f"{MODULE}.organization_repo.get_by_id", new=AsyncMock(return_value=None)),
        ):
            sent = await NotificationService(MagicMock()).usage_report(
                uuid.uuid4(), period="weekly", window_start=datetime.now(UTC)
            )

        assert sent is reported
        assert [
            (call["render_context"]["runs"], call["render_context"]["total"])
            for call in written.calls
        ] == ([("0", bill)] if reported else [])

    @pytest.mark.anyio
    async def test_the_total_is_the_bill_and_not_the_sum_of_the_breakdown(self, written):
        """This report said $1.40 for $1.00 of work.

        Summing the breakdown got the arithmetic wrong in both directions at
        once: a delegated run appeared twice, because a delegate's tokens are
        already inside its parent's `cost_usd`, and ingestion's embedding
        spend appeared not at all. `app.services.spend` is the one place that
        question is answered, so this figure now agrees with the budget the
        platform enforces.
        """
        rows = [(uuid.uuid4(), "gpt-5", Decimal("1.00"), 1)]
        bill = _bill("1.12")
        window_start = datetime.now(UTC)
        with (
            _ran(rows),
            patch(f"{MODULE}.organization_spend_since", new=bill),
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(uuid.uuid4())),
            patch(f"{MODULE}.organization_repo.get_by_id", new=AsyncMock(return_value=None)),
        ):
            await NotificationService(MagicMock()).usage_report(
                uuid.uuid4(), period="weekly", window_start=window_start
            )

        context = written.calls[0]["render_context"]
        assert context["total"] == "1.12"
        # And over the window the report says it covers, not the calendar
        # month a cap is metered on - "over the past week" has to mean the
        # past week.
        assert _window_days(bill.await_args.args[2], window_start) == 7

    @pytest.mark.anyio
    async def test_a_report_with_nobody_to_read_it_is_not_written(self, written):
        """An organization whose last admin left still has runs; it has no reader."""
        rows = [(uuid.uuid4(), "gpt-5", Decimal("1.00"), 1)]
        with (
            _ran(rows),
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles()),
        ):
            reported = await NotificationService(MagicMock()).usage_report(
                uuid.uuid4(), period="weekly", window_start=datetime.now(UTC)
            )

        assert reported is False
        assert written.calls == []

    @pytest.mark.anyio
    async def test_the_occurrence_id_carries_the_window_so_a_retry_does_not_duplicate(
        self, written
    ):
        """A restarted report flow must compute the same occurrence id on its
        second attempt, or the dedup constraint has nothing to catch - every
        organization already notified once would be notified again."""
        organization_id = uuid.uuid4()
        window_start = datetime.now(UTC)
        rows = [(uuid.uuid4(), "gpt-5", Decimal("1.00"), 1)]
        with (
            _ran(rows),
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(uuid.uuid4())),
            patch(f"{MODULE}.organization_repo.get_by_id", new=AsyncMock(return_value=None)),
            patch(f"{MODULE}.organization_spend_since", new=_bill("1.00")),
        ):
            await NotificationService(MagicMock()).usage_report(
                organization_id, period="weekly", window_start=window_start
            )

        assert (
            written.calls[0]["occurrence_id"]
            == f"{organization_id}:weekly:{window_start.isoformat()}"
        )

    @pytest.mark.anyio
    async def test_the_write_carries_a_savepoint(self, written):
        """The report flow shares one session across every organization in the
        estate - a write failure here must not poison the loop's remaining
        iterations."""
        rows = [(uuid.uuid4(), "gpt-5", Decimal("1.00"), 1)]
        with (
            _ran(rows),
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(uuid.uuid4())),
            patch(f"{MODULE}.organization_repo.get_by_id", new=AsyncMock(return_value=None)),
            patch(f"{MODULE}.organization_spend_since", new=_bill("1.00")),
        ):
            await NotificationService(MagicMock()).usage_report(
                uuid.uuid4(), period="weekly", window_start=datetime.now(UTC)
            )

        assert written.calls[0]["use_savepoint"] is True


class TestPerAgentUsageReport:
    """The opt-in report about one agent, rather than the estate."""

    @pytest.mark.anyio
    async def test_an_agent_that_did_not_ask_gets_no_report(self, written):
        """Off by default: a weekly report per agent for forty agents is forty
        rows nobody reads, which is how the one that mattered gets filtered."""
        reported = await NotificationService(MagicMock()).agent_usage_report(
            _agent(), _spec(), period="weekly", window_start=datetime.now(UTC)
        )

        assert reported is False
        assert written.calls == []

    @pytest.mark.anyio
    async def test_the_report_covers_this_agent_and_not_its_neighbours(self, written):
        """The breakdown is the organization's, so the wrong filter here would
        report the estate's spend as one agent's."""
        agent = _agent()
        rows = [
            (agent.id, "gpt-5", Decimal("2.00"), 3),
            (uuid.uuid4(), "gpt-5", Decimal("90.00"), 100),
        ]
        with (
            _ran(rows),
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(uuid.uuid4())),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members()),
            patch(f"{MODULE}.organization_repo.get_by_id", new=AsyncMock(return_value=None)),
        ):
            reported = await NotificationService(MagicMock()).agent_usage_report(
                agent,
                _spec(usage=AlertSpec(enabled=True)),
                period="weekly",
                window_start=datetime.now(UTC),
            )

        assert reported is True
        context = written.calls[0]["render_context"]
        assert context["total"] == "2.00"
        assert context["runs"] == "3"
        assert context["agents"] == agent.name

    @pytest.mark.anyio
    async def test_it_counts_the_runs_this_agent_was_delegated_into(self, written):
        """The mirror image of the organization's report, and the one question
        that wants the child rows.

        An agent used as somebody's delegate spends money in runs that are
        recorded only as its own delegated rows - so a report that excluded
        them would tell the person answerable for that agent it had cost
        nothing.
        """
        agent = _agent()
        rows = [(agent.id, "claude", Decimal("0.40"), 1)]
        breakdown = AsyncMock(return_value=rows)
        with (
            patch(f"{MODULE}.agent_run_repo.cost_breakdown", new=breakdown),
            patch(f"{MODULE}.agent_run_repo.runs_by_agent", new=_runs_by_agent(rows)),
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(uuid.uuid4())),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members()),
            patch(f"{MODULE}.organization_repo.get_by_id", new=AsyncMock(return_value=None)),
        ):
            await NotificationService(MagicMock()).agent_usage_report(
                agent,
                _spec(usage=AlertSpec(enabled=True)),
                period="weekly",
                window_start=datetime.now(UTC),
            )

        assert breakdown.await_args.kwargs["include_delegations"] is True
        assert written.calls[0]["render_context"]["total"] == "0.40"

    @pytest.mark.anyio
    @pytest.mark.parametrize(("cost", "reported"), [("0", False), ("0.40", True)])
    async def test_an_agent_with_no_counted_run_is_reported_only_when_it_cost_something(
        self, written, cost, reported
    ):
        agent = _agent()
        rows = [(agent.id, "gpt-5", Decimal(cost), 7)]
        with (
            patch(f"{MODULE}.agent_run_repo.cost_breakdown", new=AsyncMock(return_value=rows)),
            patch(f"{MODULE}.agent_run_repo.runs_by_agent", new=AsyncMock(return_value=[])),
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(uuid.uuid4())),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members()),
            patch(f"{MODULE}.organization_repo.get_by_id", new=AsyncMock(return_value=None)),
        ):
            sent = await NotificationService(MagicMock()).agent_usage_report(
                agent,
                _spec(usage=AlertSpec(enabled=True)),
                period="weekly",
                window_start=datetime.now(UTC),
            )

        assert sent is reported
        assert [
            (call["render_context"]["runs"], call["render_context"]["total"])
            for call in written.calls
        ] == ([("0", cost)] if reported else [])

    @pytest.mark.anyio
    async def test_a_per_agent_report_is_scoped_to_the_agents_own_organization(self, written):
        """It has no run to take a tenant from, so the agent's own column is
        what bounds who may be notified."""
        agent = _agent(owner_user_id=uuid.uuid4())
        rows = [(agent.id, "gpt-5", Decimal("1.00"), 1)]
        scoped = _members(uuid.uuid4())

        with (
            _ran(rows),
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles()),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=scoped),
            patch(f"{MODULE}.organization_repo.get_by_id", new=AsyncMock(return_value=None)),
        ):
            await NotificationService(MagicMock()).agent_usage_report(
                agent,
                _spec(usage=AlertSpec(enabled=True, to=[AlertAudience.OWNER])),
                period="weekly",
                window_start=datetime.now(UTC),
            )

        assert scoped.await_args.kwargs["organization_id"] == agent.organization_id

    @pytest.mark.anyio
    async def test_an_agent_that_ran_nothing_is_silent_even_when_asked(self, written):
        agent = _agent()
        rows = [(uuid.uuid4(), "gpt-5", Decimal("5.00"), 2)]
        with _ran(rows):
            reported = await NotificationService(MagicMock()).agent_usage_report(
                agent,
                _spec(usage=AlertSpec(enabled=True)),
                period="weekly",
                window_start=datetime.now(UTC),
            )

        assert reported is False
        assert written.calls == []

    @pytest.mark.anyio
    async def test_a_report_nobody_is_left_to_read_is_not_written(self, written):
        agent = _agent()
        rows = [(agent.id, "gpt-5", Decimal("1.00"), 1)]
        with (
            _ran(rows),
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles()),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members()),
        ):
            reported = await NotificationService(MagicMock()).agent_usage_report(
                agent,
                _spec(usage=AlertSpec(enabled=True)),
                period="weekly",
                window_start=datetime.now(UTC),
            )

        assert reported is False
        assert written.calls == []

    @pytest.mark.anyio
    async def test_the_occurrence_id_carries_the_window_so_a_retry_does_not_duplicate(
        self, written
    ):
        agent = _agent()
        window_start = datetime.now(UTC)
        rows = [(agent.id, "gpt-5", Decimal("1.00"), 1)]
        with (
            _ran(rows),
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(uuid.uuid4())),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members()),
            patch(f"{MODULE}.organization_repo.get_by_id", new=AsyncMock(return_value=None)),
        ):
            await NotificationService(MagicMock()).agent_usage_report(
                agent,
                _spec(usage=AlertSpec(enabled=True)),
                period="weekly",
                window_start=window_start,
            )

        assert written.calls[0]["occurrence_id"] == f"{agent.id}:weekly:{window_start.isoformat()}"


class TestEveryLinkNamesItsOrganization:
    """An alert opens the tenant it is about, not the one the reader last used.

    `apiClient` stamps `X-Organization-Id` from a selection persisted per
    browser, and every alert URL was organization-agnostic - so somebody in two
    organizations who was last working in Globex opened the approval alert for a
    run in Acme and read Globex's queue: very likely empty, and reading as
    "nothing is waiting" about a run that is parked and ageing towards
    `ApprovalService.expire_stale` (#1204). The agent links were worse in a
    quieter way: `/agents/{id}` under the wrong organization is a refusal for an
    agent the reader can genuinely see, one switch away.

    One parameter name, decided in `_link` rather than at four call sites.
    """

    @pytest.mark.anyio
    async def test_the_budget_alert_names_the_runs_organization(self, written):
        run = _run()
        agent = _agent()
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(uuid.uuid4())),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members()),
            patch(f"{MODULE}.organization_repo.get_by_id", new=AsyncMock(return_value=None)),
        ):
            await NotificationService(MagicMock()).budget_exceeded(
                run,
                agent=agent,
                spec=_spec(),
                reason="cap",
                scope=BudgetScope.AGENT,
            )

        call = written.calls[0]
        assert call["context_url"] == f"/agents/{agent.id}?org={run.organization_id}"
        assert call["render_context"]["run_url"] == f"{FRONTEND}{call['context_url']}"
        assert call["organization_id"] == run.organization_id

    @pytest.mark.anyio
    async def test_the_approval_alert_names_the_runs_organization(self, written):
        """The run's, not the agent's: they are the same today and the run is
        what the alert is about, so a delegated run in another tenant would
        still open the queue holding it."""
        run = _run(org_id=uuid.uuid4())
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(uuid.uuid4())),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(uuid.uuid4())),
        ):
            await NotificationService(MagicMock()).approval_requested(
                run, agent=_agent(), spec=_spec(), approvals=_approvals("send_email")
            )

        call = written.calls[0]
        assert call["context_url"] == f"/runs?tab=approvals&org={run.organization_id}"
        assert call["render_context"]["approvals_url"] == f"{FRONTEND}{call['context_url']}"

    @pytest.mark.anyio
    @pytest.mark.parametrize("period", ["weekly", "monthly"])
    async def test_the_organization_report_opens_its_dashboard(self, written, period):
        organization_id = uuid.uuid4()
        rows = [(uuid.uuid4(), "gpt-5", Decimal("2.00"), 3)]
        with (
            _ran(rows),
            patch(f"{MODULE}.organization_spend_since", new=_bill("2.00")),
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(uuid.uuid4())),
            patch(f"{MODULE}.organization_repo.get_by_id", new=AsyncMock(return_value=None)),
        ):
            await NotificationService(MagicMock()).usage_report(
                organization_id, period=period, window_start=datetime(2026, 10, 24, tzinfo=UTC)
            )

        call = written.calls[0]
        first = "2026-10-17" if period == "weekly" else "2026-09-24"
        assert call["context_url"] == (
            f"/dashboard?view=org&period={first}..2026-10-23&org={organization_id}"
        )
        assert call["render_context"]["dashboard_url"] == f"{FRONTEND}{call['context_url']}"

        _, html, _ = render_email("usage_report", call["render_context"])
        assert escape(call["render_context"]["dashboard_url"], quote=True) in html
        assert "Open console" in html
        assert "Open agents" not in html

    @pytest.mark.anyio
    async def test_the_agent_report_names_the_agents_organization(self, written):
        agent = _agent(org_id=uuid.uuid4(), owner_user_id=uuid.uuid4())
        rows = [(agent.id, "gpt-5", Decimal("1.00"), 2)]
        with (
            _ran(rows),
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(uuid.uuid4())),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members()),
            patch(f"{MODULE}.organization_repo.get_by_id", new=AsyncMock(return_value=None)),
        ):
            await NotificationService(MagicMock()).agent_usage_report(
                agent,
                _spec(usage=AlertSpec(enabled=True, to=[AlertAudience.ADMINS])),
                period="weekly",
                window_start=datetime.now(UTC),
            )

        call = written.calls[0]
        assert call["context_url"] == f"/agents/{agent.id}?org={agent.organization_id}"
        assert call["render_context"]["dashboard_url"] == f"{FRONTEND}{call['context_url']}"
        _, html, _ = render_email("usage_report", call["render_context"])
        assert "Open console" in html

    def test_the_parameter_name_is_decided_in_one_place(self):
        """Four call sites inventing one is what the issue is about, one level up."""
        service = NotificationService(MagicMock())
        organization_id = uuid.uuid4()

        assert service._link("/agents", organization_id) == f"/agents?org={organization_id}"
        # The approvals link already carries `?tab=`, and a second `?` would
        # name no organization at all - the console would read the whole tail
        # as the tab.
        assert (
            service._link("/runs?tab=approvals", organization_id)
            == f"/runs?tab=approvals&org={organization_id}"
        )


class TestWhereAnAlertSends:
    """The link is the whole point of an alert, and nothing else checks it.

    An email that says a run is parked is read by somebody who has to decide,
    and the only thing they can do with it is click. Every one of these URLs
    is a hand-built f-string that no route table, no type and no other test
    looks at - so a page that moves, or a surface built somewhere other than
    where the string guessed, is found by a person following the link and not
    finding the control.
    """

    @pytest.mark.anyio
    async def test_the_approval_alert_addresses_the_queue_not_the_builder(self, written):
        """The regression. `/agents/{id}` is the Builder: it holds one sentence
        of prose about tool calls reaching a queue, and no queue. So the click
        landed on a page whose own subject is editing the agent, while the
        parked run aged towards `ApprovalService.expire_stale` (#935)."""
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(uuid.uuid4())),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members()),
        ):
            await NotificationService(MagicMock()).approval_requested(
                _run(), agent=_agent(), spec=_spec(), approvals=_approvals("send_email")
            )

        approvals_url = written.calls[0]["render_context"]["approvals_url"]
        assert "/runs?tab=approvals&" in approvals_url
        # Named because it is what the link used to be, and the agent id is
        # still in scope at the call site.
        assert "/agents/" not in approvals_url


class TestWhatTheColumnHoldsAndWhatAnEmailPrints:
    """The column holds a path; the email's copy of it holds a URL.

    A destination carrying an origin is somewhere else entirely as far as the
    console's router is concerned, so the click reloaded the whole document to
    reach a page the reader was usually already standing inside - throwing the
    query cache away and racing the mark-read write against the unload. An
    email has no origin to resolve a path against, which is the whole of why
    the two differ. This file is the only place that sees every producer, so
    the pairing is pinned here rather than once per event type.
    """

    @pytest.mark.anyio
    async def test_the_column_never_carries_an_origin(self, written):
        """Across a run alert, a sync alert (the `&org=` separator, through
        `_collection_link`) and an app-admin security event (no `?org=` at
        all) - three shapes, one rule."""
        run = _run()
        app_admin = uuid.uuid4()
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(uuid.uuid4())),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(uuid.uuid4())),
            patch(
                f"{MODULE}.member_repo.list_app_admin_ids",
                new=AsyncMock(return_value=[app_admin]),
            ),
        ):
            service = NotificationService(MagicMock())
            await service.approval_requested(
                run, agent=_agent(), spec=_spec(), approvals=_approvals("send_email")
            )
            await service.sync_completed(
                organization_id=uuid.uuid4(),
                initiator_user_id=uuid.uuid4(),
                occurrence_id="log-1:2024-01-01",
                collection_name="docs",
                collection_id=uuid.uuid4(),
                ingested=1,
                updated=0,
                skipped=0,
                removed=0,
                failed=0,
            )
            await service.security_event(
                _entry(action="admin.user.impersonate", org_id=None, target_type="user")
            )

        assert len(written.calls) == 3
        for call in written.calls:
            context_url = call["context_url"]
            assert context_url.startswith("/"), context_url
            assert not context_url.startswith("//"), context_url
            assert FRONTEND not in context_url

    @pytest.mark.anyio
    async def test_the_email_prints_the_same_destination_with_the_origin_back_on(self, written):
        """`sync_url` is a `render_context` key no bespoke template reads yet.
        It is absolute anyway, because "every `*_url` here is absolute" is one
        rule a future template author can rely on, where a list of exceptions
        is a thing they have to be told."""
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(uuid.uuid4())):
            await NotificationService(MagicMock()).sync_completed(
                organization_id=uuid.uuid4(),
                initiator_user_id=uuid.uuid4(),
                occurrence_id="log-1:2024-01-01",
                collection_name="docs",
                collection_id=uuid.uuid4(),
                ingested=1,
                updated=0,
                skipped=0,
                removed=0,
                failed=0,
            )

        call = written.calls[0]
        assert call["render_context"]["sync_url"] == f"{FRONTEND}{call['context_url']}"


class TestMcpServerOutages:
    """A server's managers and the owners of agents bound to it hear once per outage (#2100)."""

    @staticmethod
    def _server() -> MagicMock:
        server = MagicMock()
        server.id = uuid.uuid4()
        server.name = "linear"
        return server

    @pytest.mark.anyio
    async def test_the_administrators_and_the_bound_agents_owners_are_told(self, written):
        admin_id, owner_id, stranger_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        server, org_id = self._server(), uuid.uuid4()
        bound = {server.id: [_agent(owner_user_id=owner_id), _agent(owner_user_id=None)]}
        began = datetime(2026, 10, 11, 9, 0, tzinfo=UTC)
        member_check = _members(owner_id)
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles(admin_id)),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=member_check),
            patch(
                f"{MODULE}.agent_repo.binding_mcp_connections", new=AsyncMock(return_value=bound)
            ),
        ):
            await NotificationService(MagicMock()).mcp_server_down(
                server, organization_id=org_id, since=began
            )

        (call,) = written.calls
        assert call["event_type"] is NotificationEventType.MCP_SERVER_DOWN
        assert set(call["recipients"]) == {admin_id, owner_id}
        assert stranger_id not in call["recipients"]
        # An owner is a member of this organization or nobody: a departed owner
        # is filtered here, not trusted from the agent row.
        assert member_check.call_args.kwargs["user_ids"] == [owner_id]
        assert call["occurrence_id"] == f"{server.id}:{began.isoformat()}"
        assert "linear stopped answering" in call["summary"]
        assert call["context_url"] == f"/mcp-servers?org={org_id}"
        assert call["use_savepoint"] is True

    @pytest.mark.anyio
    async def test_the_return_closes_the_same_outage(self, written):
        """Keyed on the outage's start, so its end is said once and the next outage
        - a start of its own - alerts again."""
        server, org_id = self._server(), uuid.uuid4()
        began = datetime(2026, 10, 11, 9, 0, tzinfo=UTC)
        with (
            patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles()),
            patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members()),
            patch(
                f"{MODULE}.agent_repo.binding_mcp_connections",
                new=AsyncMock(return_value={server.id: []}),
            ),
            patch(f"{MODULE}.notification_repo.dismiss_occurrence", new=AsyncMock()) as closed,
        ):
            await NotificationService(MagicMock()).mcp_server_recovered(
                server, organization_id=org_id, since=began
            )

        # The alert of that outage waits in an inbox no longer.
        assert closed.call_args.kwargs["event_type"] is NotificationEventType.MCP_SERVER_DOWN
        assert closed.call_args.kwargs["occurrence"] == f"{server.id}:{began.isoformat()}"

        (call,) = written.calls
        assert call["event_type"] is NotificationEventType.MCP_SERVER_RECOVERED
        assert call["occurrence_id"] == f"{server.id}:{began.isoformat()}"
        assert call["summary"] == "The MCP server linear is answering again."


class TestRoutineFinished:
    """#2301: a routine's creator is told what it said, not only that it ran."""

    @pytest.mark.anyio
    async def test_the_creator_reads_the_start_of_the_answer(self, written):
        creator = uuid.uuid4()
        run = _run()
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(creator)):
            await NotificationService(MagicMock()).routine_finished(
                run,
                agent=_agent(),
                routine_name="Monday digest",
                creator_id=creator,
                answer="Three new\n\ntickets  overnight.",
            )

        call = written.calls[0]
        assert call["event_type"] is NotificationEventType.RUN_COMPLETED
        assert call["recipients"] == [creator]
        assert call["occurrence_id"] == str(run.id)
        assert call["summary"] == "Monday digest: Three new tickets overnight."
        assert call["render_context"]["routine_name"] == "Monday digest"

    @pytest.mark.anyio
    async def test_a_routine_started_from_a_chat_links_back_to_that_chat(self, written):
        creator, conversation, run = uuid.uuid4(), uuid.uuid4(), _run()
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(creator)):
            await NotificationService(MagicMock()).routine_finished(
                run,
                agent=_agent(),
                routine_name="Digest",
                creator_id=creator,
                answer="done",
                source_conversation_id=conversation,
            )

        assert written.calls[0]["context_url"] == (
            f"/chat?id={conversation}&org={run.organization_id}"
        )

    @pytest.mark.anyio
    async def test_a_long_answer_is_cut_and_an_unnamed_routine_takes_the_agents_name(self, written):
        creator = uuid.uuid4()
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(creator)):
            await NotificationService(MagicMock()).routine_finished(
                _run(),
                agent=_agent(name="Support"),
                routine_name=None,
                creator_id=creator,
                answer="word " * 100,
            )

        excerpt = written.calls[0]["render_context"]["excerpt"]
        assert len(excerpt) == ROUTINE_EXCERPT_CHARS
        assert excerpt.endswith("…")
        assert written.calls[0]["summary"].startswith("Support: word word")

    @pytest.mark.anyio
    async def test_an_empty_answer_still_says_it_finished(self, written):
        creator = uuid.uuid4()
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(creator)):
            await NotificationService(MagicMock()).routine_finished(
                _run(), agent=_agent(), routine_name="Digest", creator_id=creator, answer="  "
            )

        assert written.calls[0]["summary"] == "Digest finished."

    @pytest.mark.anyio
    @pytest.mark.parametrize("creator_left", [False, True])
    async def test_nobody_is_told_without_a_creator_who_is_still_a_member(
        self, written, creator_left
    ):
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members()) as lookup:
            await NotificationService(MagicMock()).routine_finished(
                _run(),
                agent=_agent(),
                routine_name="Digest",
                creator_id=uuid.uuid4() if creator_left else None,
                answer="done",
            )

        assert written.calls == []
        assert lookup.await_count == (1 if creator_left else 0)


class TestCapabilityRequested:
    """#2301: somebody who cannot edit an agent asks its owner to switch a capability on."""

    @pytest.mark.anyio
    async def test_the_owner_is_told_who_asked_for_what_and_why(self, written):
        owner, asker = uuid.uuid4(), uuid.uuid4()
        agent = _agent(owner_user_id=owner)
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(owner)):
            await NotificationService(MagicMock()).capability_requested(
                agent=agent,
                capability_name="Web search",
                capability_id="web_search",
                reason="to check the news",
                requester_id=asker,
                requester_name="Ada",
            )

        call = written.calls[0]
        assert call["event_type"] is NotificationEventType.CAPABILITY_REQUESTED
        assert call["recipients"] == [owner]
        assert call["actor_user_id"] == asker
        # Asking twice tells the owner once.
        assert call["occurrence_id"] == f"{agent.id}:web_search:{asker}"
        assert call["summary"] == "Ada asked for Web search in Support: to check the news"
        assert "highlight=agent-capabilities" in call["context_url"]

    @pytest.mark.anyio
    async def test_an_agent_nobody_owns_or_an_owner_asking_themselves_tells_nobody(self, written):
        owner = uuid.uuid4()
        for agent, asker in ((_agent(), uuid.uuid4()), (_agent(owner_user_id=owner), owner)):
            await NotificationService(MagicMock()).capability_requested(
                agent=agent,
                capability_name="Web search",
                capability_id="web_search",
                reason="r",
                requester_id=asker,
                requester_name="Ada",
            )

        assert written.calls == []

    @pytest.mark.anyio
    async def test_an_owner_who_left_the_organization_is_told_nothing(self, written):
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members()):
            await NotificationService(MagicMock()).capability_requested(
                agent=_agent(owner_user_id=uuid.uuid4()),
                capability_name="Web search",
                capability_id="web_search",
                reason="r",
                requester_id=uuid.uuid4(),
                requester_name="Ada",
            )

        assert written.calls == []


class TestAnUrgentFinding:
    """#2301: what a watch was asked to say at once, one row per finding."""

    @pytest.mark.anyio
    async def test_one_row_per_finding_with_its_title(self, written):
        person, finding = uuid.uuid4(), uuid.uuid4()
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(person)):
            await NotificationService(MagicMock()).finding(
                organization_id=uuid.uuid4(),
                user_id=person,
                finding_id=finding,
                title="Invoice from OVH is overdue",
            )

        (call,) = written.calls
        assert call["event_type"] is NotificationEventType.FINDING
        assert call["occurrence_id"] == str(finding)
        assert call["summary"] == "Invoice from OVH is overdue"
        assert "/inbox" in call["context_url"]

    @pytest.mark.anyio
    async def test_somebody_who_left_hears_nothing(self, written):
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members()):
            await NotificationService(MagicMock()).finding(
                organization_id=uuid.uuid4(),
                user_id=uuid.uuid4(),
                finding_id=uuid.uuid4(),
                title="x",
            )

        assert written.calls == []


class TestTheMorningBriefing:
    """#2301: what the watches found, announced once a morning under the same switch."""

    @pytest.mark.anyio
    @pytest.mark.parametrize(("count", "summary"), [(1, "1 new thing"), (4, "4 new things")])
    async def test_one_row_a_day_pointing_at_the_inbox(self, written, count, summary):
        person = uuid.uuid4()
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(person)):
            await NotificationService(MagicMock()).briefing(
                organization_id=uuid.uuid4(),
                user_id=person,
                count=count,
                now=datetime(2026, 10, 23, 6, tzinfo=UTC),
            )

        (call,) = written.calls
        assert call["event_type"] is NotificationEventType.FINDING
        assert call["occurrence_id"] == f"briefing:{person}:2026-10-23"
        assert summary in call["summary"]
        assert "/inbox" in call["context_url"]

    @pytest.mark.anyio
    async def test_the_days_part_names_only_what_it_holds(self, written):
        """#3959: with Daily briefing & suggestions on, the counts beyond findings."""
        person = uuid.uuid4()
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(person)):
            await NotificationService(MagicMock()).briefing(
                organization_id=uuid.uuid4(),
                user_id=person,
                count=0,
                now=datetime(2026, 12, 10, 6, tzinfo=UTC),
                waiting=2,
                problems=0,
                learned=3,
            )

        (call,) = written.calls
        assert call["occurrence_id"] == f"briefing:{person}:2026-12-10"
        assert call["summary"] == "Morning briefing - waiting for you: 2, new in your memory: 3"
        assert call["render_context"] == {
            "wording": "morning",
            "findings": 0,
            "finished": 0,
            "waiting": 2,
            "problems": 0,
            "learned": 3,
        }

    @pytest.mark.anyio
    async def test_a_night_of_only_finished_work_says_so(self, written):
        """Completed overnight runs alone make a briefing, and it names them."""
        person = uuid.uuid4()
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(person)):
            await NotificationService(MagicMock()).briefing(
                organization_id=uuid.uuid4(),
                user_id=person,
                count=0,
                now=datetime(2026, 12, 10, 6, tzinfo=UTC),
                finished=4,
            )

        (call,) = written.calls
        assert call["summary"] == "Morning briefing - finished overnight: 4"
        assert call["render_context"]["finished"] == 4

    @pytest.mark.anyio
    async def test_somebody_who_left_hears_nothing(self, written):
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members()):
            await NotificationService(MagicMock()).briefing(
                organization_id=uuid.uuid4(), user_id=uuid.uuid4(), count=2, now=datetime.now(UTC)
            )

        assert written.calls == []


class TestTheBriefingWithNoModel:
    """#3959: suggestions on with no model, said to whoever may choose one."""

    @pytest.mark.anyio
    async def test_one_row_a_day_linking_to_the_setting(self, written):
        person, org = uuid.uuid4(), uuid.uuid4()
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(person)):
            await NotificationService(MagicMock()).briefing_needs_model(
                organization_id=org, user_id=person, now=datetime(2026, 12, 11, 6, tzinfo=UTC)
            )

        (call,) = written.calls
        assert call["occurrence_id"] == f"briefing-model:{person}:2026-12-11"
        assert call["render_context"] == {"wording": "briefing_needs_model"}
        assert call["context_url"] == f"/orgs/{org}/members?tab=assistant&org={org}"

    @pytest.mark.anyio
    async def test_somebody_who_left_hears_nothing(self, written):
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members()):
            await NotificationService(MagicMock()).briefing_needs_model(
                organization_id=uuid.uuid4(), user_id=uuid.uuid4(), now=datetime.now(UTC)
            )

        assert written.calls == []


class TestSuggestionsReady:
    """#2301: the night's proposals announced once, however many there are."""

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        ("count", "summary"), [(1, "a new suggestion"), (3, "3 new suggestions")]
    )
    async def test_one_row_a_day_naming_how_many(self, written, count, summary):
        person = uuid.uuid4()
        now = datetime(2026, 10, 22, 5, tzinfo=UTC)
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(person)):
            await NotificationService(MagicMock()).suggestions_ready(
                organization_id=uuid.uuid4(), user_id=person, count=count, now=now
            )

        call = written.calls[0]
        assert call["event_type"] is NotificationEventType.SUGGESTION
        assert call["occurrence_id"] == f"{person}:2026-10-22"
        assert summary in call["summary"]
        assert "agent=agenticos" in call["context_url"]

    @pytest.mark.anyio
    async def test_somebody_who_left_hears_nothing(self, written):
        with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members()):
            await NotificationService(MagicMock()).suggestions_ready(
                organization_id=uuid.uuid4(), user_id=uuid.uuid4(), count=2, now=datetime.now(UTC)
            )

        assert written.calls == []


@pytest.mark.anyio
async def test_an_urgent_finding_inside_a_requested_report_does_not_send_a_second_external_notice(
    written,
):
    from app.db.models.notification import NotificationChannel

    person = uuid.uuid4()
    with patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(person)):
        await NotificationService(MagicMock()).finding(
            organization_id=uuid.uuid4(),
            user_id=person,
            finding_id=uuid.uuid4(),
            title="Urgent",
            watch_id=uuid.uuid4(),
            external_delivery=False,
        )
    assert written.calls[0]["channels"] == {NotificationChannel.IN_APP}
    assert written.calls[0]["render_context"]["routine_kind"] == "watch"


@pytest.mark.anyio
async def test_routine_health_does_not_hide_a_failure_before_its_savepoint_opens():
    from sqlalchemy.exc import SQLAlchemyError

    db = MagicMock(is_active=True)
    db.begin_nested.side_effect = SQLAlchemyError("savepoint could not open")
    run = _run()
    run.routine_origin_id = uuid.uuid4()
    run.status = "failed"
    with pytest.raises(SQLAlchemyError):
        await NotificationService(db).routine_result(run)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "change",
    ["live", "expired", "paused", "stopped_delivery", "unknown", "no_clock", "auto_stopped"],
)
async def test_watch_health_notices_reflect_current_observation_and_expiry(
    monkeypatch, written, change
):
    from datetime import timedelta

    from app.db.models.watch import Watch, WatchAttemptStatus
    from app.services.outcome import OutcomeService

    owner, org = uuid.uuid4(), uuid.uuid4()
    watch = Watch(
        id=uuid.uuid4(),
        organization_id=org,
        user_id=owner,
        title="Inbox check",
        is_active=change != "paused",
        ends_at=datetime.now(UTC) - timedelta(seconds=1) if change == "expired" else None,
        auto_stopped_at=datetime.now(UTC)
        if change in {"auto_stopped", "stopped_delivery"}
        else None,
        consecutive_failures=3,
        last_attempt_at=None if change == "no_clock" else datetime.now(UTC),
        source_conversation_id=None,
    )
    closed = AsyncMock()
    monkeypatch.setattr(OutcomeService, "resolve_routine_attention", closed)
    monkeypatch.setattr(
        OutcomeService, "routine_failure_occurrence", AsyncMock(return_value="current-case")
    )
    monkeypatch.setattr(
        "app.services.notifications.member_repo.list_member_ids_for", _members(owner)
    )
    status = (
        WatchAttemptStatus.DELIVERY_UNAVAILABLE
        if change == "stopped_delivery"
        else WatchAttemptStatus.COMPLETED
        if change == "unknown"
        else WatchAttemptStatus.NOT_COMPLETED
    )
    await NotificationService(MagicMock()).watch_blocked(watch, status)
    if change in {"live", "auto_stopped"}:
        assert len(written.calls) == 1
        assert written.calls[0]["recipients"] == [owner]
        if change == "auto_stopped":
            assert "Paused automatically after 3 unsuccessful checks" in written.calls[0]["summary"]
            context = written.calls[0]["render_context"]
            assert (context["wording"], context["routine_detail"], context["failures"]) == (
                "routine_blocked",
                "watch_auto_stopped",
                3,
            )
    else:
        assert written.calls == []
    assert closed.await_count == (1 if change == "expired" else 0)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "change",
    ["missing", "tenant", "person", "expired", "paused", "older", "no_clock", "recovered_stopped"],
)
async def test_terminal_routine_notifications_do_not_revive_obsolete_work(
    monkeypatch, written, change
):
    from datetime import timedelta

    from app.db.models.agent_run import AgentRun
    from app.db.models.agent_trigger import AgentTrigger
    from app.services.outcome import OutcomeService

    org, owner, origin = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    now = datetime.now(UTC)
    run = AgentRun(
        id=uuid.uuid4(),
        organization_id=org,
        user_id=owner,
        routine_origin_id=origin,
        routine_kind="trigger",
        status="completed" if change == "recovered_stopped" else "failed",
        started_at=None if change == "no_clock" else now,
        ended_at=None,
        conversation_id=None,
    )
    trigger = AgentTrigger(
        id=origin,
        organization_id=uuid.uuid4() if change == "tenant" else org,
        created_by_user_id=uuid.uuid4() if change == "person" else owner,
        is_active=change != "paused",
        ends_at=now - timedelta(seconds=1) if change == "expired" else None,
        auto_stopped_at=now if change == "recovered_stopped" else None,
    )
    monkeypatch.setattr(
        "app.services.notifications.agent_trigger_repo.get_by_id",
        AsyncMock(return_value=None if change == "missing" else trigger),
    )
    monkeypatch.setattr(
        "app.services.notifications.agent_run_repo.latest_terminal_for_trigger",
        AsyncMock(return_value=uuid.uuid4() if change == "older" else run.id),
    )
    closed = AsyncMock()
    monkeypatch.setattr(OutcomeService, "resolve_routine_attention", closed)
    await NotificationService(MagicMock()).routine_result(run)
    assert written.calls == []
    assert closed.await_count == (1 if change == "expired" else 0)


def test_notification_links_preserve_project_binding_without_trusting_malformed_ids():
    from app.db.models.agent_run import AgentRun
    from app.services.notifications import _outcome_links

    project = uuid.uuid4()
    run = AgentRun(
        id=uuid.uuid4(),
        routine_origin_id=uuid.uuid4(),
        routine_kind="watch",
        routine_policy={"approved_sources": {"project_id": str(project)}},
    )
    assert _outcome_links(run)["project_id"] == str(project)
    assert _outcome_links(run)["cause"] == f"watch:{run.routine_origin_id}"
    run.routine_policy = {"approved_sources": {"project_id": "not-a-project"}}
    assert _outcome_links(run)["project_id"] == ""


@pytest.mark.anyio
@pytest.mark.security
@pytest.mark.parametrize("kind", ["trigger", "watch", "unknown"])
@pytest.mark.parametrize(
    "change", ["current", "missing", "tenant", "paused", "person", "older", "no_occurrence"]
)
async def test_budget_incidents_belong_only_to_the_current_routine_attempt(
    monkeypatch, written, kind, change
):
    from datetime import timedelta

    from app.services.outcome import OutcomeService

    owner, org, origin = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    now = datetime.now(UTC)
    run = _run(org_id=org, user_id=owner)
    run.routine_origin_id, run.routine_kind = origin, kind
    run.ended_at, run.started_at, run.routine_activation_at = now, now, now
    run.routine_policy = {}
    service = NotificationService(MagicMock())
    service._audience_ids = AsyncMock(return_value={owner})
    routine = MagicMock(
        id=origin,
        organization_id=uuid.uuid4() if change == "tenant" else org,
        is_active=change != "paused",
        user_id=uuid.uuid4() if change == "person" else owner,
        created_by_user_id=uuid.uuid4() if change == "person" else owner,
        last_attempt_at=now + timedelta(seconds=1) if change == "older" else now,
    )
    monkeypatch.setattr(
        f"{MODULE}.agent_trigger_repo.get_by_id",
        AsyncMock(return_value=None if change == "missing" else routine),
    )
    monkeypatch.setattr(
        f"{MODULE}.watch_repo.get_by_id",
        AsyncMock(return_value=None if change == "missing" else routine),
    )
    monkeypatch.setattr(
        f"{MODULE}.agent_run_repo.latest_terminal_for_trigger",
        AsyncMock(return_value=uuid.uuid4() if change == "older" else run.id),
    )
    occurrence = AsyncMock(return_value=None if change == "no_occurrence" else "incident")
    monkeypatch.setattr(OutcomeService, "routine_failure_occurrence", occurrence)
    monkeypatch.setattr(f"{MODULE}.organization_repo.get_by_id", AsyncMock(return_value=None))
    await service.budget_exceeded(
        run=run,
        agent=_agent(owner_user_id=owner),
        spec=AgentSpec(name="Worker"),
        reason="Limit",
        scope=BudgetScope.AGENT,
    )
    expected = kind != "unknown" and change in {"current", "no_occurrence"}
    assert bool(occurrence.await_count) is expected
    assert bool(written.calls) is (kind == "unknown" or change not in {"no_occurrence", "older"})


@pytest.mark.anyio
@pytest.mark.security
@pytest.mark.parametrize(
    "change", ["missing", "tenant", "person", "no_clock", "newer", "current", "budget"]
)
async def test_watch_terminal_results_do_not_report_an_obsolete_attempt(monkeypatch, change):
    from datetime import timedelta

    from app.db.models.agent_run import AgentRun

    org, owner, origin = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    now = datetime.now(UTC)
    run = AgentRun(
        id=uuid.uuid4(),
        organization_id=org,
        user_id=owner,
        routine_origin_id=origin,
        routine_kind="watch",
        status="budget_exceeded" if change == "budget" else "failed",
        started_at=None if change == "no_clock" else now,
        routine_activation_at=None,
    )
    watch = MagicMock(
        organization_id=uuid.uuid4() if change == "tenant" else org,
        user_id=uuid.uuid4() if change == "person" else owner,
        auto_stopped_at=None,
        last_attempt_at=now + timedelta(seconds=1) if change == "newer" else now,
    )
    monkeypatch.setattr(
        f"{MODULE}.watch_repo.get_by_id",
        AsyncMock(return_value=None if change == "missing" else watch),
    )
    service = NotificationService(MagicMock())
    service.watch_blocked = AsyncMock()
    await service._routine_result(run, origin_id=origin, budget_recipients=set())
    assert service.watch_blocked.await_count == (1 if change in {"current", "budget"} else 0)


@pytest.mark.anyio
@pytest.mark.parametrize("count", [1, 7])
async def test_a_trusting_routines_growth_is_told_to_its_creator_alone(monkeypatch, written, count):
    from app.db.models.agent_trigger import AgentTrigger

    owner, org = uuid.uuid4(), uuid.uuid4()
    members = _members(owner)
    monkeypatch.setattr(f"{MODULE}.member_repo.list_member_ids_for", members)
    trigger = AgentTrigger(
        id=uuid.uuid4(), organization_id=org, created_by_user_id=owner, name="Weekly digest"
    )
    sources = [f"Source {index}" for index in range(count)]
    service = NotificationService(MagicMock())
    await service.routine_access_expanded(trigger, sources=sources)
    await service.routine_access_expanded(trigger, sources=sources)
    assert members.await_args.kwargs == {"organization_id": org, "user_ids": [owner]}
    [first, second] = written.calls
    assert first["recipients"] == [owner]
    # Each expansion is its own notice: the ceiling moved, so it is not repeated.
    assert first["occurrence_id"] != second["occurrence_id"]
    named = (
        "Source 0" if count == 1 else "Source 0, Source 1, Source 2, Source 3, Source 4 and 2 more"
    )
    assert first["summary"] == f"Weekly digest trusts its agent and now also reaches: {named}"
    context = first["render_context"]
    assert (context["wording"], context["sources"], context["routine_name"]) == (
        "routine_access_expanded",
        named,
        "Weekly digest",
    )
    assert context["routine_origin_id"] == str(trigger.id)
    assert first["context_url"].startswith("/routines")


@pytest.mark.anyio
@pytest.mark.parametrize("who", ["no_creator", "left"])
async def test_a_trusting_routines_growth_is_told_to_nobody_else(monkeypatch, written, who):
    from app.db.models.agent_trigger import AgentTrigger

    monkeypatch.setattr(f"{MODULE}.member_repo.list_member_ids_for", _members())
    trigger = AgentTrigger(
        id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        created_by_user_id=None if who == "no_creator" else uuid.uuid4(),
    )
    await NotificationService(MagicMock()).routine_access_expanded(trigger, sources=["Linear"])
    assert written.calls == []


@pytest.mark.anyio
async def test_an_unnamed_routines_growth_reads_as_your_routine(monkeypatch, written):
    from app.db.models.agent_trigger import AgentTrigger

    owner = uuid.uuid4()
    monkeypatch.setattr(f"{MODULE}.member_repo.list_member_ids_for", _members(owner))
    trigger = AgentTrigger(id=uuid.uuid4(), organization_id=uuid.uuid4(), created_by_user_id=owner)
    await NotificationService(MagicMock()).routine_access_expanded(trigger, sources=["Linear"])
    [call] = written.calls
    assert call["summary"].startswith("Your routine trusts its agent")
    assert "routine_name" not in call["render_context"]


@pytest.mark.anyio
async def test_a_routine_without_a_recipient_does_not_invent_one(written):
    await NotificationService(MagicMock()).routine_blocked(
        organization_id=uuid.uuid4(),
        owner_user_id=None,
        routine_id=uuid.uuid4(),
        routine_kind="trigger",
        reason="run",
        name="Routine",
        detail="run_failed",
        observed_at=datetime.now(UTC),
    )
    assert written.calls == []


@pytest.mark.anyio
async def test_department_warning_keeps_a_sub_cent_limit() -> None:
    service = NotificationService(AsyncMock())
    group = MagicMock(id=uuid.uuid4(), name="Sales", monthly_budget_usd=Decimal("0.0005"))
    with (
        patch.object(service, "_capped_groups", AsyncMock(return_value=[group])),
        patch.object(service, "_department_audience", AsyncMock(return_value={uuid.uuid4()})),
        patch(f"{MODULE}.agent_run_repo.sum_cost_since", AsyncMock(return_value=Decimal("0.0004"))),
        patch.object(service._center, "write", AsyncMock()) as write,
    ):
        await service.department_budget_warnings(_run())
    assert write.await_args.kwargs["render_context"]["limit"] == "0.0005"
    assert write.await_args.kwargs["render_context"]["share"] == 80


@pytest.mark.anyio
@pytest.mark.security
async def test_budget_delivery_and_console_numbers_share_the_same_retained_quote(written):
    owner_id = uuid.uuid4()
    snapshot = ReportingQuote(currency="PLN", units_per_usd="4")
    with (
        patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles()),
        patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(owner_id)),
        patch(f"{MODULE}.organization_repo.get_by_id", new=AsyncMock(return_value=None)),
        patch(
            "app.services.currency.CurrencyService.reporting_quote",
            new=AsyncMock(return_value=snapshot),
        ),
    ):
        await NotificationService(MagicMock()).budget_exceeded(
            _run(cost="2"),
            agent=_agent(owner_user_id=owner_id),
            spec=_spec(),
            reason="Original accounting reason",
            scope=BudgetScope.AGENT,
            limit_usd=Decimal("25"),
            spent_usd=Decimal("26"),
        )
    call = written.calls[0]
    assert "PLN 104.00 spent; PLN 100.00 limit" in call["summary"]
    context = call["render_context"]
    assert context["reporting_quote"] == {"currency": "PLN", "units_per_usd": "4"}
    assert context["limit_usd"] == "25" and context["spent_usd"] == "26"
    assert context["reported_spent"] == "PLN 8.00"
    _, html, text = render_email("budget_exceeded", context)
    assert "PLN 8.00" in text and "PLN 100.00" in text
    assert "PLN 8.00" in html and "$8.00" not in text


@pytest.mark.anyio
async def test_unpriced_run_notice_does_not_present_its_known_floor_as_a_complete_bill(written):
    owner_id = uuid.uuid4()
    run = _run(cost="0")
    run.cost_is_partial = True
    with (
        patch(f"{MODULE}.member_repo.list_member_ids_by_role", new=_roles()),
        patch(f"{MODULE}.member_repo.list_member_ids_for", new=_members(owner_id)),
        patch(f"{MODULE}.organization_repo.get_by_id", new=AsyncMock(return_value=None)),
    ):
        await NotificationService(MagicMock()).budget_exceeded(
            run,
            agent=_agent(owner_user_id=owner_id),
            spec=_spec(),
            reason="A provider bill could not be converted",
            scope=BudgetScope.AGENT,
        )
    assert written.calls[0]["render_context"]["reported_spent"] == "USD amount unavailable"


@pytest.mark.anyio
@pytest.mark.parametrize(("reason", "alerts"), [(None, False), ("tool_calls_limit", True)])
async def test_a_completed_trigger_run_with_a_partial_answer_needs_attention(
    monkeypatch, reason, alerts
):
    from app.db.models.agent_run import AgentRun
    from app.db.models.agent_trigger import AgentTrigger
    from app.services.outcome import OutcomeService

    org, owner, origin = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    now = datetime.now(UTC)
    run = AgentRun(
        id=uuid.uuid4(),
        organization_id=org,
        user_id=owner,
        routine_origin_id=origin,
        routine_kind="trigger",
        status="completed",
        partial_reason=reason,
        started_at=now,
        ended_at=now,
        conversation_id=None,
    )
    trigger = AgentTrigger(
        id=origin,
        organization_id=org,
        created_by_user_id=owner,
        is_active=True,
        name="Daily",
        consecutive_failures=0,
    )
    monkeypatch.setattr(
        "app.services.notifications.agent_trigger_repo.get_by_id", AsyncMock(return_value=trigger)
    )
    monkeypatch.setattr(
        "app.services.notifications.agent_run_repo.latest_terminal_for_trigger",
        AsyncMock(return_value=run.id),
    )
    resolved = AsyncMock()
    monkeypatch.setattr(OutcomeService, "resolve_routine_failure", resolved)
    service = NotificationService(MagicMock())
    service.routine_blocked = AsyncMock()
    await service._routine_result(run, origin_id=origin, budget_recipients=set())
    assert service.routine_blocked.await_count == (1 if alerts else 0)
    assert resolved.await_count == (0 if alerts else 1)
    if alerts:
        kwargs = service.routine_blocked.await_args.kwargs
        assert kwargs["detail"] == "run_partial"
        assert kwargs["partial_reason"] == reason


@pytest.mark.anyio
async def test_a_completed_watch_run_with_a_partial_answer_is_not_reported_as_not_completed(
    monkeypatch,
):
    """The watch's own check delivers the summary and records the attention; the run's end must not."""
    from app.db.models.agent_run import AgentRun
    from app.db.models.watch import Watch

    org, owner, origin = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    now = datetime.now(UTC)
    run = AgentRun(
        id=uuid.uuid4(),
        organization_id=org,
        user_id=owner,
        routine_origin_id=origin,
        routine_kind="watch",
        status="completed",
        partial_reason="request_limit",
        started_at=now,
        ended_at=now,
    )
    watch = Watch(id=origin, organization_id=org, user_id=owner, is_active=True, title="Reviews")
    monkeypatch.setattr(
        "app.services.notifications.watch_repo.get_by_id", AsyncMock(return_value=watch)
    )
    service = NotificationService(MagicMock())
    service.watch_blocked = AsyncMock()

    await service._routine_result(run, origin_id=origin, budget_recipients=set())

    service.watch_blocked.assert_not_awaited()


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("reason", "said"),
    [
        ("request_limit", "it reached its step limit"),
        ("tool_calls_limit", "it reached its tool-call limit"),
        ("goal_unmet", "it did not meet its goal"),
        ("unverified", "its work was not verified"),
    ],
)
async def test_a_partial_routine_run_says_why_it_is_partial(monkeypatch, written, reason, said):
    from app.services.outcome import OutcomeService

    owner = uuid.uuid4()
    monkeypatch.setattr(
        OutcomeService, "routine_failure_occurrence", AsyncMock(return_value="current-case")
    )
    monkeypatch.setattr(
        "app.services.notifications.member_repo.list_member_ids_for", _members(owner)
    )

    await NotificationService(MagicMock()).routine_blocked(
        organization_id=uuid.uuid4(),
        owner_user_id=owner,
        routine_id=uuid.uuid4(),
        routine_kind="trigger",
        reason="run",
        name="Daily",
        detail="run_partial",
        partial_reason=reason,
        observed_at=datetime.now(UTC),
    )

    call = written.calls[0]
    assert (
        call["summary"] == f"Daily needs attention: The run finished with a partial answer: {said}."
    )
    assert call["render_context"]["routine_detail"] == "run_partial"
    assert call["render_context"]["partial_reason"] == reason
