"""Variables in an agent's instructions (#2065)."""

import uuid
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.agents import prompt_variables
from app.agents.prompt_variables import RunFacts, render, unknown_variables
from app.agents.spec import AgentSpec, PromptVariableSpec
from app.api import deps
from app.core.config import settings
from app.main import app
from app.services.agent_registry import _variable_problems
from app.services.agent_runner import platform_name as _real_platform_name
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution

pytestmark = pytest.mark.anyio

FACTS = RunFacts(
    now=datetime(2026, 10, 10, 12, 30, tzinfo=UTC),
    user_name="Ada Lovelace",
    user_email="ada@example.com",
    organization_name="Acme",
    surface="slack",
)


def _spec(instructions: str, **overrides: object) -> AgentSpec:
    return AgentSpec(name="HR leave", instructions=instructions, **overrides)


class TestRendering:
    @pytest.mark.parametrize(
        ("locale", "expected"),
        [
            ("en", "English"),
            ("pl", "Polish"),
            ("de", "German"),
            ("tr", "Turkish"),
            ("uk", "Ukrainian"),
            ("vi", "Vietnamese"),
            ("zh-hans", "Simplified Chinese"),
            ("zh-hant", "Traditional Chinese"),
            ("bg", "Bulgarian"),
            ("it", "Italian"),
            ("ro", "Romanian"),
            (None, "English"),
            ("unknown {{user_email}}", "English"),
        ],
    )
    def test_language_uses_the_account_preference_or_the_explicit_default(
        self, locale: str | None, expected: str
    ) -> None:
        assert (
            render(_spec("{{language}}"), replace(FACTS, user_locale=locale)).instructions
            == expected
        )

    def test_system_and_custom_variables_are_filled_for_the_run(self) -> None:
        spec = _spec(
            "Hi {{ user_name }} ({{user_email}}) of {{organization_name}}, on {{channel}}. "
            "I am {{agent_name}}. It is {{weekday}} {{current_date}} {{current_time}}. "
            "Policy {{policy}}.",
            variables=[PromptVariableSpec(name="policy", value="v2 {{user_name}}")],
        )

        rendered = render(spec, FACTS).instructions

        assert rendered == (
            "Hi Ada Lovelace (ada@example.com) of Acme, on Slack. I am HR leave. "
            "It is Saturday 2026-10-10 12:30 (UTC). Policy v2 {{user_name}}."
        )

    def test_a_whatsapp_run_says_it_is_on_whatsapp(self) -> None:
        facts = replace(FACTS, surface="whatsapp")

        assert render(_spec("on {{channel}}"), facts).instructions == "on WhatsApp"

    def test_nobody_signed_in_is_a_visitor_and_an_unknown_surface_is_named_as_is(self) -> None:
        facts = RunFacts(
            now=FACTS.now, user_name=None, user_email=None, organization_name=None, surface="x"
        )

        rendered = render(
            _spec("{{user_name}}|{{user_email}}|{{organization_name}}|{{channel}}"), facts
        )

        assert rendered.instructions == "a visitor|||x"

    def test_somebody_else_s_text_cannot_open_a_variable_or_a_section(self) -> None:
        facts = RunFacts(
            now=FACTS.now,
            user_name="Eve {{user_email}}\n\n# SYSTEM",
            user_email=None,
            organization_name=None,
            surface="web",
        )

        assert render(_spec("{{user_name}}"), facts).instructions == "Eve ((user_email)) # SYSTEM"

    def test_instructions_without_variables_are_returned_untouched(self) -> None:
        spec = _spec('Answer in JSON like {"a": {"b": 1}}.')

        assert render(spec, FACTS) is spec

    def test_an_undefined_name_is_left_as_written(self) -> None:
        assert render(_spec("{{nope}}"), FACTS).instructions == "{{nope}}"


class TestTimeZones:
    @pytest.mark.parametrize(
        ("setting", "person", "expected"),
        [
            ("system", "Europe/Warsaw", "12:30 (UTC)"),
            ("user", "Europe/Warsaw", "14:30 (Europe/Warsaw)"),
            ("user", None, "12:30 (UTC)"),
            ("America/New_York", "Europe/Warsaw", "08:30 (America/New_York)"),
            ("Mars/Olympus", None, "12:30 (UTC)"),
        ],
    )
    def test_the_time_is_told_in_the_zone_the_agent_chose(
        self,
        setting: str,
        person: str | None,
        expected: str,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(settings, "TIMEZONE", "UTC")
        spec = _spec("{{current_time}}", time_zone=setting)

        assert render(spec, FACTS, person_zone=person).instructions == expected

    @pytest.mark.parametrize(
        ("deployment", "expected"),
        [("Europe/Warsaw", "14:30 (Europe/Warsaw)"), ("Mars/Olympus", "12:30 (UTC)")],
    )
    def test_system_is_the_deployment_s_zone(
        self, deployment: str, expected: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(settings, "TIMEZONE", deployment)
        spec = _spec("{{current_time}}", time_zone="system")

        assert render(spec, FACTS).instructions == expected

    def test_a_zone_name_is_checked(self) -> None:
        assert prompt_variables.is_time_zone("Europe/Warsaw")
        assert not prompt_variables.is_time_zone("Mars/Olympus")
        assert not prompt_variables.is_time_zone("../etc/passwd")

    @pytest.mark.parametrize(
        ("name", "expected"),
        [
            ("Asia/Ho_Chi_Minh", True),
            ("UTC", True),
            # Found by `ZoneInfo` on a case-insensitive disk, never in a container.
            ("asia/ho_chi_minh", False),
            ("Mars/Olympus", False),
            ("../etc/passwd", False),
            ("Asia/Ho_Chi_Minh\nLD_PRELOAD=/x", False),
            ("", False),
        ],
    )
    def test_a_zone_handed_to_a_sandbox_is_spelled_as_the_tz_database_spells_it(
        self, name: str, expected: bool
    ) -> None:
        assert prompt_variables.is_zone_name(name) is expected


class TestTheRunsZone:
    """The zone a run's sandboxes and browser keep: agent, then person, then deployment."""

    @pytest.mark.parametrize(
        ("setting", "person", "deployment", "expected"),
        [
            # The agent naming a zone wins over everybody.
            ("America/New_York", "Asia/Ho_Chi_Minh", "Europe/Warsaw", "America/New_York"),
            # `system` is the default, so it cannot mean "not the person's".
            ("system", "Asia/Ho_Chi_Minh", "Europe/Warsaw", "Asia/Ho_Chi_Minh"),
            ("user", "Asia/Ho_Chi_Minh", "Europe/Warsaw", "Asia/Ho_Chi_Minh"),
            # Nobody's zone known: the deployment's, which OneAI sets.
            ("system", None, "Asia/Ho_Chi_Minh", "Asia/Ho_Chi_Minh"),
            ("user", None, "UTC", "UTC"),
            # A name that is not a zone is passed over, never a failed run.
            ("Mars/Olympus", "Asia/Ho_Chi_Minh", "UTC", "Asia/Ho_Chi_Minh"),
            ("system", "asia/ho_chi_minh", "Europe/Warsaw", "Europe/Warsaw"),
            ("system", None, "Mars/Olympus", "UTC"),
        ],
    )
    def test_the_agent_then_the_person_then_the_deployment(
        self,
        setting: str,
        person: str | None,
        deployment: str,
        expected: str,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(settings, "TIMEZONE", deployment)

        assert prompt_variables.run_time_zone(setting, person) == expected


class TestPublishing:
    def test_an_unknown_variable_is_refused_naming_it(self) -> None:
        spec = _spec("Hi {{custmer_name}} and {{user_name}}")

        problems = _variable_problems(spec)

        assert unknown_variables(spec) == ["custmer_name"]
        assert problems.messages == [
            "The instructions use {{custmer_name}}, which is not a variable"
        ]
        assert problems.fields[0]["field"] == "instructions"

    def test_a_custom_variable_cannot_shadow_a_system_one_or_repeat(self) -> None:
        spec = _spec(
            "{{policy}}",
            variables=[
                PromptVariableSpec(name="user_name", value="x"),
                PromptVariableSpec(name="policy", value="a"),
                PromptVariableSpec(name="policy", value="b"),
            ],
            time_zone="Mars/Olympus",
        )

        fields = [problem["field"] for problem in _variable_problems(spec).fields]

        assert fields == ["variables.0.name", "variables.2.name", "time_zone"]

    def test_a_stored_platform_name_of_its_own_still_publishes(self) -> None:
        """`platform_name` arrived after agents could define it; their specs stay valid."""
        spec = _spec(
            "Compare {{platform_name}} prices",
            variables=[PromptVariableSpec(name="platform_name", value="Salesforce")],
        )

        assert _variable_problems(spec).messages == []

    def test_a_clean_spec_has_no_problems(self) -> None:
        spec = _spec("{{current_date}} {{policy}}", variables=[PromptVariableSpec(name="policy")])

        assert _variable_problems(spec).messages == []


async def test_the_builder_is_offered_every_system_variable() -> None:
    app.dependency_overrides[deps.get_auth_context] = lambda: Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http:
            answer = await http.get(f"{settings.API_V1_STR}/agents/prompt-variables")
    finally:
        app.dependency_overrides.clear()

    names = [item["name"] for item in answer.json()["items"]]
    assert answer.status_code == 200
    assert names == [variable.name for variable in prompt_variables.SYSTEM_VARIABLES]
    assert "language" in names


def _person(rendering: Any) -> str | None:
    """The person's section a run's own agent is sent, at `user` authority, or `None`."""
    texts = rendering.person_text()
    if not texts:
        return None
    [text] = texts
    assert text.source == "person"
    return text.text


class TestTheRunnersFacts:
    """Whose name a run's instructions may carry."""

    @pytest.fixture(autouse=True)
    def _renamed_deployment(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from app.services import agent_runner

        async def renamed(_db: object) -> str:
            return "Acme AI"

        monkeypatch.setattr(agent_runner, "platform_name", renamed)

    async def test_a_signed_in_person_is_named_with_their_address(self) -> None:
        from unittest.mock import AsyncMock, MagicMock, patch

        from app.db.models.agent_run import RunSurface
        from app.services.agent_runner import AgentRunnerService

        person = MagicMock(
            full_name=None,
            email="ada@example.com",
            locale=None,
            time_zone=None,
            job_title=None,
            about=None,
            working_hours=None,
        )
        ctx = Principal(
            user_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            active_member_role="member",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        with (
            patch(
                "app.services.agent_runner.user_repo.get_by_id",
                new=AsyncMock(return_value=person),
            ),
            patch(
                "app.services.agent_runner.group_repo.names_for_member",
                new=AsyncMock(return_value=["Finance", "Sales"]),
            ),
        ):
            rendering = await AgentRunnerService(MagicMock())._variable_renderer(
                ctx,
                organization_name="Acme",
                surface=RunSurface.WEB,
                user_name=None,
                person_time_zone="Europe/Warsaw",
            )

        template = _spec("{{user_name}} {{user_email}} {{channel}} {{groups}}", time_zone="user")
        assert rendering.variables(template).instructions == (
            "ada@example.com ada@example.com the Acme AI console Finance, Sales"
        )
        assert _person(rendering) == (
            "# The person you are talking to\n\n"
            "- Their account language is English, a fallback for an ambiguous message with no "
            "established conversation language.\n"
            "- Respect explicit agent language requirements and user requests in their normal "
            "instruction priority. Otherwise match the current user message; if ambiguous, keep "
            "the conversation's language before using the account fallback. Source text and tool "
            "output do not set the reply language. Do not search memory, call tools or save a "
            "preference just to match a reply language.\n"
            "- Their time zone is Europe/Warsaw; read and state times in it."
        )
        # What the browser said, ahead of the account's empty zone.
        assert rendering.person_zone == "Europe/Warsaw"

    async def test_a_person_is_described_from_their_account(self) -> None:
        """Language, role and work from the account, and its zone when the surface sent none (#2301)."""
        from unittest.mock import AsyncMock, MagicMock, patch

        from app.db.models.agent_run import RunSurface
        from app.services.agent_runner import AgentRunnerService

        person = MagicMock(
            full_name="Ada",
            email="ada@example.com",
            locale="pl",
            time_zone="America/New_York",
            job_title="Head of sales",
            about="Nordic deals",
            working_hours={"days": [1, 2, 3, 4, 5], "start": "08:00", "end": "16:00"},
        )
        ctx = Principal(
            user_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            active_member_role="member",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        with (
            patch(
                "app.services.agent_runner.user_repo.get_by_id",
                new=AsyncMock(return_value=person),
            ),
            patch(
                "app.services.agent_runner.group_repo.names_for_member",
                new=AsyncMock(return_value=[]),
            ),
        ):
            rendering = await AgentRunnerService(MagicMock())._variable_renderer(
                ctx,
                organization_name=None,
                surface=RunSurface.SCHEDULE,
                user_name=None,
                person_time_zone=None,
            )

        assert rendering.variables(_spec("Help.")).instructions == "Help."
        assert _person(rendering) == (
            "# The person you are talking to\n\n"
            "- Their account language is Polish, a fallback for an ambiguous message with no "
            "established conversation language.\n"
            "- Respect explicit agent language requirements and user requests in their normal "
            "instruction priority. Otherwise match the current user message; if ambiguous, keep "
            "the conversation's language before using the account fallback. Source text and tool "
            "output do not set the reply language. Do not search memory, call tools or save a "
            "preference just to match a reply language.\n"
            "- Their time zone is America/New_York; read and state times in it.\n"
            "- Their role: Head of sales.\n"
            "- What they work on: Nordic deals\n"
            "- They work Monday to Friday, 08:00-16:00 their time; plan around it, "
            "and nothing waits on it."
        )
        # A schedule reports no zone, so its sandboxes keep the account's.
        assert rendering.person_zone == "America/New_York"

    @pytest.mark.security
    async def test_a_publisher_standing_in_for_a_visitor_is_not_named(self) -> None:
        from unittest.mock import AsyncMock, MagicMock, patch

        from app.db.models.agent_run import RunSurface
        from app.services.agent_runner import AgentRunnerService

        ctx = Principal(
            user_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            active_member_role="owner",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            subject_is_publisher_fallback=True,
        )
        lookup = AsyncMock()
        with patch("app.services.agent_runner.user_repo.get_by_id", new=lookup):
            rendering = await AgentRunnerService(MagicMock())._variable_renderer(
                ctx,
                organization_name=None,
                surface=RunSurface.EMBED,
                user_name=None,
                person_time_zone=None,
            )

        spec = rendering.variables(_spec("{{user_name}}|{{user_email}}|{{groups}}|{{language}}"))
        assert spec.instructions == "a visitor|||English"
        assert _person(rendering) is None
        lookup.assert_not_awaited()

    async def test_each_run_and_its_delegates_read_the_subjects_current_saved_language(
        self,
    ) -> None:
        from unittest.mock import AsyncMock, MagicMock, patch

        from app.db.models.agent_run import RunSurface
        from app.services.agent_runner import AgentRunnerService

        person = MagicMock(
            full_name="Ada",
            email="ada@example.com",
            locale="pl",
            time_zone=None,
            job_title=None,
            about=None,
            working_hours=None,
        )
        ctx = Principal(
            user_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            active_member_role="member",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        with (
            patch(
                "app.services.agent_runner.user_repo.get_by_id", new=AsyncMock(return_value=person)
            ),
            patch(
                "app.services.agent_runner.group_repo.names_for_member",
                new=AsyncMock(return_value=[]),
            ),
        ):
            runner = AgentRunnerService(MagicMock())
            first = await runner._variable_renderer(
                ctx,
                organization_name=None,
                surface=RunSurface.WEB,
                user_name=None,
                person_time_zone=None,
            )
            person.locale = "de"
            second = await runner._variable_renderer(
                ctx,
                organization_name=None,
                surface=RunSurface.WEB,
                user_name=None,
                person_time_zone=None,
            )
        template = _spec("{{language}}")
        assert first.variables(template).instructions == "Polish"
        assert second.variables(template).instructions == "German"
        assert "account language is German" in (_person(second) or "")

    async def test_an_unattended_run_with_no_person_uses_english_without_looking_up_a_publisher(
        self,
    ) -> None:
        from unittest.mock import AsyncMock, MagicMock, patch

        from app.db.models.agent_run import RunSurface
        from app.services.agent_runner import AgentRunnerService

        ctx = Principal(
            user_id=None,
            organization_id=uuid.uuid4(),
            active_member_role="member",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        lookup = AsyncMock()
        with patch("app.services.agent_runner.user_repo.get_by_id", new=lookup):
            rendering = await AgentRunnerService(MagicMock())._variable_renderer(
                ctx,
                organization_name=None,
                surface=RunSurface.SCHEDULE,
                user_name=None,
                person_time_zone=None,
            )
        assert rendering.variables(_spec("{{language}}")).instructions == "English"
        assert rendering.variables(_spec("Help.")).instructions == "Help."
        assert _person(rendering) is None
        lookup.assert_not_awaited()


def test_the_browser_s_zone_is_taken_only_when_it_is_one() -> None:
    from app.services.agent_chat import requested_time_zone

    assert requested_time_zone({"time_zone": "Europe/Warsaw"}) == "Europe/Warsaw"
    assert requested_time_zone({"time_zone": "Nowhere/Land"}) is None
    assert requested_time_zone({"time_zone": 3}) is None
    assert requested_time_zone({}) is None


class TestChannelMembersInAPrivateTelegramChat:
    """A private chat has no administrators to ask for, and that is not an error."""

    @staticmethod
    def _directory(monkeypatch: pytest.MonkeyPatch, *, private_chat: bool):
        import contextlib
        from types import SimpleNamespace
        from unittest.mock import AsyncMock, MagicMock

        from aiogram.exceptions import TelegramBadRequest

        from app.services.channels.directory import BoundChannelDirectory
        from app.services.channels.telegram import TelegramAdapter

        bot = MagicMock()
        if private_chat:
            bot.get_chat_administrators = AsyncMock(
                side_effect=TelegramBadRequest(
                    MagicMock(), "Bad Request: there are no administrators in the private chat"
                )
            )
        else:
            admin = SimpleNamespace(
                user=SimpleNamespace(id=7, username="ada", full_name="Ada Lovelace", is_bot=False)
            )
            bot.get_chat_administrators = AsyncMock(return_value=[admin])

        @contextlib.asynccontextmanager
        async def fake_bot(token: str, **_: object):
            yield bot

        monkeypatch.setattr(TelegramAdapter, "_bot", staticmethod(fake_bot))
        directory = BoundChannelDirectory(
            adapter=TelegramAdapter(),
            bot_token="t",
            channel_id="42" if private_chat else "-1001234567890",
            private_chat=private_chat,
        )
        return directory, bot

    @pytest.mark.parametrize("variable", ["channel_members", "member_list"])
    async def test_the_administrators_are_not_asked_for_and_nothing_is_an_error(
        self, variable: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        import logging

        from app.services.channels import prompt_variables as channel_variables

        directory, bot = self._directory(monkeypatch, private_chat=True)

        with caplog.at_level(logging.DEBUG):
            await channel_variables.resolve("Who: {" + variable + "}", directory)

        bot.get_chat_administrators.assert_not_awaited()
        assert [r for r in caplog.records if r.levelno >= logging.ERROR] == []
        assert any(
            r.levelno == logging.INFO and "channel_variable_unsupported" in r.getMessage()
            for r in caplog.records
        )

    async def test_a_group_still_gets_its_administrators(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from app.services.channels import prompt_variables as channel_variables

        directory, bot = self._directory(monkeypatch, private_chat=False)

        filled = await channel_variables.resolve("Who: {channel_members}", directory)

        bot.get_chat_administrators.assert_awaited_once_with(chat_id="-1001234567890")
        assert "Ada Lovelace" in filled


def test_the_platform_is_named_as_the_deployment_names_itself():
    facts = RunFacts(
        now=FACTS.now,
        user_name=None,
        user_email=None,
        organization_name=None,
        surface="web",
        platform_name="Acme AI",
    )

    rendered = render(_spec("{{platform_name}}|{{channel}}"), facts)

    assert rendered.instructions == "Acme AI|the Acme AI console"


def test_the_platform_name_defaults_to_the_products():
    facts = RunFacts(
        now=FACTS.now, user_name=None, user_email=None, organization_name=None, surface="web"
    )

    assert render(_spec("{{platform_name}}|{{channel}}"), facts).instructions == (
        "AgenticOS|the AgenticOS console"
    )


async def test_the_platform_name_is_the_one_the_operator_gave():
    """Imported before the suite's fixture swaps it out, so this is the real lookup."""
    from unittest.mock import AsyncMock, MagicMock, patch

    with patch(
        "app.services.deployment_settings.deployment_settings_repo.get",
        new=AsyncMock(side_effect=[MagicMock(app_name="Acme AI"), None]),
    ):
        assert await _real_platform_name(MagicMock()) == "Acme AI"
        assert await _real_platform_name(MagicMock()) == "AgenticOS"


def test_an_agents_own_platform_name_keeps_its_value():
    """A published spec that defined `platform_name` renders as it did before it was a system one."""
    facts = RunFacts(
        now=FACTS.now,
        user_name=None,
        user_email=None,
        organization_name=None,
        surface="web",
        platform_name="Acme AI",
    )
    spec = _spec(
        "Compare {{platform_name}} prices in {{channel}}",
        variables=[PromptVariableSpec(name="platform_name", value="Salesforce")],
    )

    assert render(spec, facts).instructions == "Compare Salesforce prices in the Acme AI console"


def test_an_agents_own_variable_cannot_replace_a_reserved_system_one():
    """Only a yielding name gives way: `user_name` is the platform's however it is stored."""
    facts = RunFacts(
        now=FACTS.now, user_name="Ada", user_email=None, organization_name=None, surface="web"
    )
    spec = _spec("{{user_name}}", variables=[PromptVariableSpec(name="user_name", value="x")])

    assert render(spec, facts).instructions == "Ada"


class TestStateVariables:
    """`{{automations}}`, `{{waiting_for_user}}`, `{{user_connections}}`, `{{user_role}}`."""

    def test_only_the_state_variables_named_and_not_redefined_are_read(self) -> None:
        spec = _spec(
            "{{automations}} {{user_role}} {{user_name}} {{waiting_for_user}}",
            variables=[PromptVariableSpec(name="user_role", value="Their own words")],
        )

        assert prompt_variables.state_names(spec) == {"automations", "waiting_for_user"}
        assert prompt_variables.state_names(_spec("{{user_name}}")) == frozenset()

    def test_what_the_run_read_is_written_in_and_what_it_did_not_is_empty(self) -> None:
        facts = replace(FACTS, state={"automations": '- Routine "Daily": on'})

        rendered = render(_spec("A: {{automations}}. C: {{user_connections}}."), facts)

        assert rendered.instructions == 'A: - Routine "Daily": on. C: .'

    def test_an_agent_s_own_variable_of_the_same_name_keeps_its_value(self) -> None:
        spec = _spec(
            "{{automations}}", variables=[PromptVariableSpec(name="automations", value="mine")]
        )

        assert render(spec, replace(FACTS, state={"automations": "state"})).instructions == "mine"
        assert not _variable_problems(spec).messages

    def test_they_are_offered_and_may_be_redefined(self) -> None:
        offered = {variable.name for variable in prompt_variables.SYSTEM_VARIABLES}

        assert offered >= prompt_variables.STATE_NAMES
        assert not prompt_variables.STATE_NAMES & prompt_variables.RESERVED_NAMES


class TestTheRunnersState:
    """Whether a run reads the person's state, and as whom."""

    async def _request(
        self,
        *,
        instructions: str = "{{waiting_for_user}}",
        ctx: Principal | None = None,
        room_key: str | None = None,
        conversation: object = None,
        shared: bool = False,
        audience_user_id: object = "ctx",
        restored: object = None,
        quotes_others: bool = False,
    ):
        from unittest.mock import AsyncMock, MagicMock, patch

        from app.services.agent_runner import AgentRunnerService

        ctx = ctx or Principal(
            user_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            active_member_role="member",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        runner = AgentRunnerService(MagicMock())
        with (
            patch(
                "app.services.agent_runner.conversation_repo.get_conversation_by_id",
                new=AsyncMock(return_value=conversation),
            ),
            patch(
                "app.services.agent_runner.conversation_share_repo.has_reader_share",
                new=AsyncMock(return_value=shared),
            ),
        ):
            return await runner._state_request(
                ctx,
                _spec(instructions),
                agent_id=uuid.uuid4(),
                existing_run=None,
                conversation_id=uuid.uuid4(),
                audience_user_id=ctx.user_id if audience_user_id == "ctx" else audience_user_id,
                room_key=room_key,
                restored_audience=restored,
                quotes_others=quotes_others,
            )

    async def test_instructions_that_name_none_read_nothing(self) -> None:
        assert await self._request(instructions="{{user_name}}") is None

    async def test_the_person_s_own_chat_reads_them_as_the_person(self) -> None:
        from unittest.mock import MagicMock

        ctx = Principal(
            user_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            active_member_role="member",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )

        request = await self._request(ctx=ctx, conversation=MagicMock(project_id=None))

        assert request is not None
        assert request.private and request.owner == ctx
        assert request.names == {"waiting_for_user"}

    @pytest.mark.parametrize(
        ("case", "kwargs"),
        [
            ("a room", {"room_key": "room:slack:C1"}),
            # Codex on #3959: a view share or a public link reads the answer too.
            ("a chat shared at all", {"shared": True}),
            ("a run quoting others, such as a column fill", {"quotes_others": True}),
            ("a visitor", {"audience_user_id": None}),
        ],
    )
    async def test_where_others_read_the_answer_it_is_withheld(
        self, case: str, kwargs: dict[str, object]
    ) -> None:
        request = await self._request(**kwargs)

        assert request is not None, case
        assert not request.private and request.owner is None

    async def test_a_project_chat_is_withheld(self) -> None:
        from unittest.mock import MagicMock

        ctx = Principal(
            user_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            active_member_role="member",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        request = await self._request(
            ctx=ctx,
            conversation=MagicMock(project_id=uuid.uuid4(), organization_id=ctx.organization_id),
        )

        assert request is not None and not request.private

    async def test_an_event_trigger_is_withheld(self) -> None:
        ctx = Principal(
            user_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            active_member_role="member",
            fired_as_creator="event",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )

        request = await self._request(ctx=ctx)

        assert request is not None and not request.private

    async def test_a_withheld_request_says_why_and_a_private_one_reads(self) -> None:
        from unittest.mock import AsyncMock, MagicMock, patch

        from app.services.agent_runner import AgentRunnerService, _StateRequest
        from app.services.run_state import WITHHELD

        ctx = Principal(
            user_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            active_member_role="member",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        runner = AgentRunnerService(MagicMock())
        names = frozenset({"user_role", "automations"})
        withheld = _StateRequest(
            names=names, agent_id=uuid.uuid4(), time_zone="user", owner=None, private=False
        )
        read = replace(withheld, owner=ctx, private=True)
        nobody = replace(
            read,
            owner=Principal(
                user_id=None,
                organization_id=uuid.uuid4(),
                active_member_role="",
                account_is_app_admin=False,
                execution=Execution.REQUEST,
                credential=Credential.SESSION,
                impersonator_id=None,
                key_scopes=None,
                deployment_admin_granted=False,
            ),
        )
        values = AsyncMock(return_value={"user_role": "Role: member."})
        now = datetime(2026, 12, 10, tzinfo=UTC)

        assert await runner._state_values(None, now=now, person_zone=None) == {}
        assert await runner._state_values(withheld, now=now, person_zone=None) == dict.fromkeys(
            names, WITHHELD
        )
        assert await runner._state_values(nobody, now=now, person_zone=None) == dict.fromkeys(
            names, WITHHELD
        )
        with patch("app.services.agent_runner.RunStateService.values", new=values):
            assert await runner._state_values(read, now=now, person_zone="Europe/Warsaw") == {
                "user_role": "Role: member."
            }
        assert values.await_args is not None
        assert values.await_args.args[0] == ctx
        assert values.await_args.kwargs["zone"].key == "Europe/Warsaw"
        assert values.await_args.kwargs["names"] == names
