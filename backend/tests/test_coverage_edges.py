"""The paths that only run when something has already gone wrong.

Every case here is a branch the happy path never reaches: a provider package
that is not installed, a search API that answers 500, a Logfire token that does
not configure, a capability whose stored config no longer parses. They are the
branches most likely to be wrong, because nobody runs them by accident - and
each one is on the platform layer, which this repository holds to 100%.
"""

import sys
import uuid
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.agents.capabilities.budget import BudgetExceeded, BudgetScope
from app.agents.capabilities.web_research._search import SearchUnavailable, search
from app.agents.observability import instrument_agent
from app.agents.spec import AgentSpec
from app.core.permissions import OrgRoleName
from app.core.secret_kinds import SecretCondition
from app.db.models.agent_run import ApprovalStatus, RunStatus, RunSurface
from app.services.agent_runner import AgentRunnerService
from app.services.authz.types import Credential, Execution, Principal

SEARCH = "app.agents.capabilities.web_research._search"


class TestSearchProvidersThatCannotAnswer:
    """A provider that is unreachable must raise, never return zero results:
    the model reads "no hits" as an answer and carries on from memory."""

    @pytest.mark.anyio
    async def test_a_missing_duckduckgo_package_is_reported(self):
        with (
            patch.dict(sys.modules, {"ddgs": None}),
            pytest.raises(SearchUnavailable, match="ddgs"),
        ):
            await search("q", provider="duckduckgo", api_key=None, max_results=3)

    @pytest.mark.anyio
    async def test_a_duckduckgo_failure_is_reported(self):
        module = MagicMock()
        module.DDGS = MagicMock(side_effect=RuntimeError("ratelimited"))
        with (
            patch.dict(sys.modules, {"ddgs": module}),
            pytest.raises(SearchUnavailable, match="DuckDuckGo search is unavailable"),
        ):
            await search("q", provider="duckduckgo", api_key=None, max_results=3)

    @pytest.mark.anyio
    async def test_a_missing_tavily_package_is_reported(self):
        with (
            patch.dict(sys.modules, {"tavily": None}),
            pytest.raises(SearchUnavailable, match="tavily-python"),
        ):
            await search("q", provider="tavily", api_key="k", max_results=3)

    @pytest.mark.anyio
    async def test_a_brave_failure_is_reported(self):
        with (
            patch("httpx.AsyncClient", side_effect=RuntimeError("connection refused")),
            pytest.raises(SearchUnavailable, match="Brave"),
        ):
            await search("q", provider="brave", api_key="k", max_results=3)

    @pytest.mark.anyio
    async def test_an_exa_failure_is_reported(self):
        with (
            patch("httpx.AsyncClient", side_effect=RuntimeError("connection refused")),
            pytest.raises(SearchUnavailable, match="Exa"),
        ):
            await search("q", provider="exa", api_key="k", max_results=3)


class TestPerAgentTracing:
    """An agent that cannot export traces still answers questions. Refusing to
    build it would turn an observability misconfiguration into an outage."""

    def test_a_configured_instance_is_attached_to_the_agent(self):
        instance = MagicMock()
        agent = MagicMock()
        with patch("logfire.configure", return_value=instance) as configure:
            attached = instrument_agent(
                agent, token="pylf_token", service_name="acme", environment="production"
            )
        assert attached is True
        instance.instrument_pydantic_ai.assert_called_once_with(agent, include_content=True)
        assert configure.call_args.kwargs["service_name"] == "acme"

    def test_the_instance_is_reused_for_the_same_project(self):
        """Configuring starts an exporter and a flush thread; doing it per run
        would leak one of each per conversation."""
        with patch("logfire.configure", return_value=MagicMock()) as configure:
            instrument_agent(
                (agent := MagicMock()), token="same", service_name="s", environment="e"
            )
            instrument_agent(agent, token="same", service_name="s", environment="e")
        configure.assert_called_once()

    def test_a_configuration_failure_is_swallowed(self):
        with patch("logfire.configure", side_effect=RuntimeError("bad token")):
            assert (
                instrument_agent(MagicMock(), token="nope", service_name="x", environment=None)
                is False
            )

    def test_an_instrumentation_failure_is_swallowed(self):
        instance = MagicMock()
        instance.instrument_pydantic_ai.side_effect = RuntimeError("version mismatch")
        with patch("logfire.configure", return_value=instance):
            assert (
                instrument_agent(MagicMock(), token="tok-2", service_name="y", environment=None)
                is False
            )


class TestConditionalSecrets:
    def test_a_configuration_that_does_not_parse_needs_nothing(self):
        """`None` reaches here when a capability has no schema at all; demanding
        a key for it would refuse a binding nothing can satisfy."""
        assert SecretCondition(field="method", equals=("tavily",)).is_met(None) is False

    @pytest.mark.anyio
    async def test_a_binding_whose_stored_config_is_invalid_reports_only_that(self):
        """The caller already names the config problem. Adding "and it needs a
        secret" would be a second complaint about the same broken field."""
        from app.core.exceptions import BadRequestError
        from app.services.agent_registry import AgentRegistryService

        definition = MagicMock()
        definition.secret = MagicMock()
        definition.validate_config.side_effect = BadRequestError(message="bad config")
        binding = MagicMock(id="web_research", config={"method": 42}, secret_id=None)
        problems = await AgentRegistryService(MagicMock())._secret_problems(
            _ctx(), binding, definition
        )
        assert problems == []

    @pytest.mark.anyio
    async def test_a_keyless_configuration_with_nothing_selected_is_fine(self):
        """DuckDuckGo publishes with no key. This is the branch that makes the
        free default usable at all - without it the conditional requirement
        would be a requirement."""
        from app.services.agent_registry import AgentRegistryService

        definition = MagicMock()
        definition.secret = MagicMock()
        definition.needs_secret.return_value = False
        definition.validate_config.return_value = MagicMock()
        binding = MagicMock(id="web_research", config={"method": "duckduckgo"})
        binding.secret_id = None
        problems = await AgentRegistryService(MagicMock())._secret_problems(
            _ctx(), binding, definition
        )
        assert problems == []

    @pytest.mark.anyio
    async def test_a_keyless_configuration_with_a_stored_reference_still_complains(self):
        """DuckDuckGo needs no key, but a binding pointing at one would store a
        reference nothing reads - the quiet half of a misconfiguration, and the
        only one nobody would otherwise notice."""
        from app.services.agent_registry import AgentRegistryService

        definition = MagicMock()
        definition.secret = MagicMock(kind=MagicMock(value="api_key"), description="the key")
        definition.needs_secret.return_value = False
        definition.validate_config.return_value = MagicMock()
        binding = MagicMock(id="web_research", config={"method": "duckduckgo"})
        binding.secret_id = uuid.uuid4()
        with patch(
            "app.services.agent_registry.organization_secret_repo.get",
            new=AsyncMock(return_value=None),
        ):
            problems = await AgentRegistryService(MagicMock())._secret_problems(
                _ctx(), binding, definition
            )
        assert len(problems) == 1
        assert "does not have" in problems[0]


def _ctx() -> Principal:
    return Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role=OrgRoleName.OWNER,
        credential=Credential.SESSION,
        execution=Execution.REQUEST,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        account_is_app_admin=False,
    )


def _notifier() -> MagicMock:
    """`NotificationService` with its every-run department check awaited, not called."""
    service = MagicMock()
    service.return_value.department_budget_warnings = AsyncMock()
    service.return_value.routine_result = AsyncMock()
    return service


class TestRunNotifications:
    @pytest.mark.anyio
    async def test_a_budget_stop_is_reported_with_the_reason_it_gave(self):
        """A run stopped from Slack or a schedule ends silently otherwise, and
        the first anybody hears of the ceiling is somebody asking why the agent
        went quiet."""
        with patch(
            "app.services.agent_runner.NotificationService", new=_notifier()
        ) as notifications:
            notifications.return_value.budget_exceeded = AsyncMock(return_value=set())
            await AgentRunnerService(MagicMock())._notify(
                MagicMock(),
                agent=MagicMock(),
                spec=AgentSpec(name="Support"),
                status=RunStatus.BUDGET_EXCEEDED,
                error="Monthly budget exhausted",
                budget_scope=BudgetScope.ORGANIZATION,
            )
        notifications.return_value.routine_result.assert_awaited_once()
        kwargs = notifications.return_value.budget_exceeded.call_args.kwargs
        assert kwargs["reason"] == "Monthly budget exhausted"
        assert kwargs["scope"] is BudgetScope.ORGANIZATION
        assert kwargs["limit_usd"] is None

    @pytest.mark.anyio
    async def test_a_budget_stop_hands_its_limit_and_spend_to_the_notification(self):
        refusal = BudgetExceeded(
            limit_usd=Decimal("0.0005"),
            spent_usd=Decimal("0.0008"),
            scope=BudgetScope.GROUP,
            subject="Sales",
        )
        with patch(
            "app.services.agent_runner.NotificationService", new=_notifier()
        ) as notifications:
            notifications.return_value.budget_exceeded = AsyncMock(return_value=set())
            await AgentRunnerService(MagicMock())._notify(
                MagicMock(),
                agent=MagicMock(),
                spec=AgentSpec(name="Support"),
                status=RunStatus.BUDGET_EXCEEDED,
                error=str(refusal),
                budget_scope=refusal.scope,
                budget=refusal,
            )
        kwargs = notifications.return_value.budget_exceeded.call_args.kwargs
        assert kwargs["limit_usd"] == Decimal("0.0005")
        assert kwargs["spent_usd"] == Decimal("0.0008")
        assert kwargs["subject"] == "Sales"

    @pytest.mark.anyio
    async def test_a_parked_run_tells_somebody_which_tools_are_waiting(self):
        approvals = [
            MagicMock(tool_id="send_email", status=ApprovalStatus.PENDING.value),
            MagicMock(tool_id="already_decided", status=ApprovalStatus.APPROVED.value),
        ]
        run = MagicMock(id=uuid.uuid4(), organization_id=uuid.uuid4(), cost_usd=Decimal(0))
        with (
            patch(
                "app.services.agent_runner.agent_run_repo.list_approvals_for_run",
                new=AsyncMock(return_value=approvals),
            ),
            patch(
                "app.services.agent_runner.NotificationService", new=_notifier()
            ) as notifications,
        ):
            notifications.return_value.approval_requested = AsyncMock()
            await AgentRunnerService(MagicMock())._notify(
                run,
                agent=MagicMock(),
                spec=AgentSpec(name="Support"),
                status=RunStatus.AWAITING_APPROVAL,
                error=None,
                budget_scope=None,
            )
        passed = notifications.return_value.approval_requested.call_args.kwargs["approvals"]
        assert [approval.tool_id for approval in passed] == ["send_email"]

    @pytest.mark.anyio
    @pytest.mark.parametrize("surface", [RunSurface.WEB, RunSurface.FOLLOW_UPS])
    async def test_a_web_or_helper_run_notifies_nobody_on_completion_or_failure(self, surface):
        """A chat user watching the stream already sees the outcome on screen -
        the whole reason `run_completed`/`run_failed` exist is for the surfaces
        that would otherwise stop silently."""
        run = MagicMock(surface=surface.value)
        for status in (RunStatus.COMPLETED, RunStatus.FAILED, RunStatus.CANCELLED):
            with patch(
                "app.services.agent_runner.NotificationService", new=_notifier()
            ) as notifications:
                await AgentRunnerService(MagicMock())._notify(
                    run,
                    agent=MagicMock(),
                    spec=AgentSpec(name="Support"),
                    status=status,
                    error=None,
                    budget_scope=None,
                )
            notifications.return_value.budget_exceeded.assert_not_called()
            notifications.return_value.approval_requested.assert_not_called()
            notifications.return_value.run_completed.assert_not_called()
            notifications.return_value.run_failed.assert_not_called()

    @pytest.mark.anyio
    @pytest.mark.parametrize("surface", [RunSurface.EVAL, RunSurface.TABLE])
    async def test_one_run_of_many_notifies_nobody_when_it_completes_or_fails(self, surface):
        """An eval's case or a column's cell is one of the many runs its work starts;
        a notification per run would bury the report on the whole."""
        run = MagicMock(surface=surface.value)
        for status in (RunStatus.COMPLETED, RunStatus.FAILED, RunStatus.LOOP_STOPPED):
            with patch(
                "app.services.agent_runner.NotificationService", new=_notifier()
            ) as notifications:
                await AgentRunnerService(MagicMock())._notify(
                    run,
                    agent=MagicMock(),
                    spec=AgentSpec(name="Eval judge"),
                    status=status,
                    error=None,
                    budget_scope=None,
                )
            notifications.return_value.run_completed.assert_not_called()
            notifications.return_value.run_failed.assert_not_called()

    @pytest.mark.anyio
    @pytest.mark.parametrize("tried", [True, False])
    async def test_a_steps_run_is_told_one_by_one_unless_it_tries_a_case(self, tried: bool):
        """**Try** starts up to fifty runs at once and reports on them together."""
        run = MagicMock(surface=RunSurface.WORKFLOW.value, is_test=tried, routine_kind=None)
        with patch(
            "app.services.agent_runner.NotificationService", new=_notifier()
        ) as notifications:
            told = notifications.return_value
            told.run_completed, told.run_failed = AsyncMock(), AsyncMock()
            for status in (RunStatus.COMPLETED, RunStatus.FAILED, RunStatus.LOOP_STOPPED):
                await AgentRunnerService(MagicMock())._notify(
                    run,
                    agent=MagicMock(),
                    spec=AgentSpec(name="Support"),
                    status=status,
                    error=None,
                    budget_scope=None,
                )

        assert told.run_completed.await_count == (0 if tried else 1)
        assert told.run_failed.await_count == (0 if tried else 2)

    @pytest.mark.anyio
    async def test_a_tried_case_still_asks_for_an_approval(self):
        run = MagicMock(surface=RunSurface.WORKFLOW.value, is_test=True)
        with (
            patch(
                "app.services.agent_runner.agent_run_repo.list_approvals_for_run",
                new=AsyncMock(return_value=[MagicMock(status=ApprovalStatus.PENDING.value)]),
            ),
            patch(
                "app.services.agent_runner.NotificationService", new=_notifier()
            ) as notifications,
        ):
            notifications.return_value.approval_requested = AsyncMock()
            await AgentRunnerService(MagicMock())._notify(
                run,
                agent=MagicMock(),
                spec=AgentSpec(name="Support"),
                status=RunStatus.AWAITING_APPROVAL,
                error=None,
                budget_scope=None,
            )

        notifications.return_value.approval_requested.assert_awaited_once()

    @pytest.mark.anyio
    async def test_a_cancelled_run_off_web_still_notifies_nobody(self):
        """Cancellation is a person's own decision, not a silent stop - there
        is nobody left uninformed the way a schedule's failure would leave."""
        run = MagicMock(surface=RunSurface.SLACK.value)
        with patch(
            "app.services.agent_runner.NotificationService", new=_notifier()
        ) as notifications:
            await AgentRunnerService(MagicMock())._notify(
                run,
                agent=MagicMock(),
                spec=AgentSpec(name="Support"),
                status=RunStatus.CANCELLED,
                error=None,
                budget_scope=None,
            )
        notifications.return_value.run_completed.assert_not_called()
        notifications.return_value.run_failed.assert_not_called()

    @pytest.mark.anyio
    async def test_a_completed_run_off_web_notifies_its_initiator(self):
        agent = MagicMock()
        run = MagicMock(surface=RunSurface.SLACK.value)
        with patch(
            "app.services.agent_runner.NotificationService", new=_notifier()
        ) as notifications:
            notifications.return_value.run_completed = AsyncMock()
            await AgentRunnerService(MagicMock())._notify(
                run,
                agent=agent,
                spec=AgentSpec(name="Support"),
                status=RunStatus.COMPLETED,
                error=None,
                budget_scope=None,
            )
        notifications.return_value.run_completed.assert_awaited_once_with(run, agent=agent)

    @pytest.mark.anyio
    async def test_a_completed_routine_leaves_telling_its_creator_to_the_routine(self):
        """The routine says it with its name and the start of the answer (#2301);
        a second, emptier notification beside it would be noise."""
        run = MagicMock(surface=RunSurface.SCHEDULE.value)
        with patch(
            "app.services.agent_runner.NotificationService", new=_notifier()
        ) as notifications:
            await AgentRunnerService(MagicMock())._notify(
                run,
                agent=MagicMock(),
                spec=AgentSpec(name="Support"),
                status=RunStatus.COMPLETED,
                error=None,
                budget_scope=None,
            )
        notifications.return_value.run_completed.assert_not_called()

    @pytest.mark.anyio
    async def test_a_run_stopped_for_looping_off_web_is_reported_as_failed_with_why(self):
        agent = MagicMock()
        run = MagicMock(surface=RunSurface.SCHEDULE.value)
        with patch(
            "app.services.agent_runner.NotificationService", new=_notifier()
        ) as notifications:
            notifications.return_value.run_failed = AsyncMock()
            await AgentRunnerService(MagicMock())._notify(
                run,
                agent=agent,
                spec=AgentSpec(name="Support"),
                status=RunStatus.LOOP_STOPPED,
                error="Stopped: the agent called `search` 4 times in a row.",
                budget_scope=None,
            )
        notifications.return_value.run_failed.assert_awaited_once_with(
            run, agent=agent, error="Stopped: the agent called `search` 4 times in a row."
        )

    @pytest.mark.anyio
    async def test_a_failed_run_off_web_carries_its_error(self):
        agent = MagicMock()
        run = MagicMock(surface=RunSurface.API.value)
        with patch(
            "app.services.agent_runner.NotificationService", new=_notifier()
        ) as notifications:
            notifications.return_value.run_failed = AsyncMock()
            await AgentRunnerService(MagicMock())._notify(
                run,
                agent=agent,
                spec=AgentSpec(name="Support"),
                status=RunStatus.FAILED,
                error="provider timeout",
                budget_scope=None,
            )
        notifications.return_value.run_failed.assert_awaited_once_with(
            run, agent=agent, error="provider timeout"
        )
        notifications.return_value.budget_exceeded.assert_not_called()
        notifications.return_value.approval_requested.assert_not_called()
