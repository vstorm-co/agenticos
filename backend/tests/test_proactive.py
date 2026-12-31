"""The platform's own initiative, all of it in background jobs (#2301).

What is asserted is what a person would notice: nothing is spent past a limit or
without a starter agent, a model call leaves a run row either way, the nightly
look proposes only what is new and offers nothing twice, the sweep reaches each
person early in their own morning, a role pack makes each routine once, and a
welcome that fails on one platform still greets on the next.
"""

import asyncio
import hashlib
import json
import uuid
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from pydantic import ValidationError
from pydantic_ai import RunContext
from pydantic_ai.exceptions import ModelHTTPError, ModelRetry
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart
from pydantic_ai.models import Model
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.models.test import TestModel
from pydantic_ai.profiles import ModelProfile
from pydantic_ai.usage import RequestUsage, RunUsage

from app.agents.capabilities.budget import BudgetScope, SpendLimit
from app.agents.member_assertion import MemberSource
from app.core.exceptions import BadRequestError
from app.core.permissions import OrgRoleName
from app.db.models.agent_run import RunStatus, RunSurface
from app.db.models.suggestion import SuggestionKind
from app.repositories.conversation import PersonRequest
from app.repositories.member import SweepCandidate
from app.schemas.user import WorkingHours
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.memory import extraction
from app.services.model_member import RunModelMember
from app.services.proactive import _role_pack, _thinker, _welcome
from app.services.proactive._nightly import (
    NightlyLook,
    NightlyReading,
    ProfileUpdate,
    RepeatedRequest,
    repair_missing_schedule,
    select_repeats,
)
from app.services.proactive._thinker import ProactiveThinker
from app.services.proactive.facade import ProactiveService, _its_time
from app.services.role_packs import PACKS, pack, routines_of
from app.worker.jobs import BRIEF_PERSON, INSTALL_ROLE_PACK, THINK_FOR_PERSON, WELCOME_MEMBER

pytestmark = pytest.mark.anyio

THINKER = "app.services.proactive._thinker"
NIGHTLY = "app.services.proactive._nightly"
FACADE = "app.services.proactive.facade"
WELCOME = "app.services.proactive._welcome"
PACK = "app.services.proactive._role_pack"

ORG = uuid.uuid4()
USER = uuid.uuid4()
MODEL = uuid.uuid4()


def _ctx() -> Principal:
    return Principal(
        user_id=USER,
        organization_id=ORG,
        active_member_role=OrgRoleName.MEMBER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
    )


def _agent(*, published: bool = True) -> MagicMock:
    return MagicMock(id=uuid.uuid4(), current_version_id=uuid.uuid4() if published else None)


def _organization(
    limit: str = "1",
    cap: str | None = None,
    *,
    enabled: bool = True,
    watches: bool = False,
    model: uuid.UUID | None = MODEL,
) -> MagicMock:
    return MagicMock(
        proactive_enabled=enabled,
        proactive_watches_enabled=watches,
        proactive_model_profile_id=model,
        proactive_limit_usd=Decimal(limit),
        monthly_budget_usd=None if cap is None else Decimal(cap),
    )


@dataclass
class _Request:
    """What the thinker reads of a resolved `ModelRequestSpec`, building `model_client`.

    A dataclass, as the spec is, so the thinker can hand it the run's member;
    `built_for` is shared by its copies and lists the member of each build.
    """

    model_client: Callable[[], Model]
    label: str = "Sonnet"
    provider: str = "anthropic"
    model: str = "claude"
    secret_id: uuid.UUID | None = None
    params: dict[str, object] = field(default_factory=dict)
    member: MemberSource | None = None
    built_for: list[MemberSource | None] = field(default_factory=list)

    def build(self) -> Model:
        self.built_for.append(self.member)
        return self.model_client()


_LIMITS_MIDWAY = ProactiveThinker._limits


@pytest.fixture(autouse=True)
def _nobody_erased(monkeypatch: pytest.MonkeyPatch) -> None:
    """Erasure during a run is covered against Postgres, where its lock is real."""
    monkeypatch.setattr(ProactiveThinker, "_erased_during", AsyncMock(return_value=False))


@pytest.fixture(autouse=True)
def _no_limits_midway(monkeypatch: pytest.MonkeyPatch) -> None:
    """`TestTheLimitsMidway` covers the limits; every other run here is under none."""
    monkeypatch.setattr(ProactiveThinker, "_limits", AsyncMock(return_value=[]))


class TestTheLimits:
    async def test_an_organization_without_a_published_starter_agent_gets_nothing(self):
        thinker = ProactiveThinker(MagicMock())
        with patch(f"{THINKER}.agent_repo.get_by_slug", new=AsyncMock(return_value=None)):
            assert await thinker.starter_agent(ORG) is None
        with patch(
            f"{THINKER}.agent_repo.get_by_slug",
            new=AsyncMock(return_value=_agent(published=False)),
        ):
            assert await thinker.starter_agent(ORG) is None

    @pytest.mark.parametrize(
        ("organization", "org_spent", "mine", "allowed"),
        [
            (None, "0", "0", False),
            (_organization(enabled=False), "0", "0", False),
            (_organization(model=None), "0", "0", False),
            (_organization(limit="0"), "0", "0", False),
            (_organization(cap="10"), "10", "0", False),
            (_organization(), "0", "1", False),
            (_organization(cap="10"), "9", "0.99", True),
        ],
        ids=[
            "no-organization",
            "turned-off",
            "no-model-chosen",
            "zero-limit",
            "org-cap-reached",
            "person-limit-reached",
            "room",
        ],
    )
    async def test_background_work_spends_only_where_turned_on_and_inside_both_limits(
        self, organization, org_spent, mine, allowed
    ):
        with (
            patch(
                f"{THINKER}.organization_repo.get_by_id", new=AsyncMock(return_value=organization)
            ),
            patch(
                f"{THINKER}.organization_spend_since",
                new=AsyncMock(return_value=Decimal(org_spent)),
            ),
            patch(
                f"{THINKER}.agent_run_repo.proactive_spend_since",
                new=AsyncMock(return_value=Decimal(mine)),
            ),
        ):
            # Room is the organization's chosen model; anything else is nothing.
            assert await ProactiveThinker(MagicMock()).allowance(_ctx(), "nightly") == (
                MODEL if allowed else None
            )

    @pytest.mark.parametrize(
        ("organization", "feature", "allowed"),
        [
            (_organization(enabled=True, watches=False), "watches", False),
            (_organization(enabled=False, watches=True), "watches", True),
            (_organization(enabled=False, watches=True), "nightly", False),
        ],
        ids=["watches-off", "watches-on-nightly-off", "nightly-off"],
    )
    async def test_each_feature_answers_to_its_own_switch(self, organization, feature, allowed):
        """The watches and the nightly look share a model and a limit, not a switch."""
        with (
            patch(
                f"{THINKER}.organization_repo.get_by_id", new=AsyncMock(return_value=organization)
            ),
            patch(
                f"{THINKER}.agent_run_repo.proactive_spend_since",
                new=AsyncMock(return_value=Decimal(0)),
            ),
        ):
            assert await ProactiveThinker(MagicMock()).allowance(_ctx(), feature) == (
                MODEL if allowed else None
            )

    async def test_nobody_signed_in_has_no_limit_to_spend_against(self):
        ctx = Principal(
            user_id=None,
            organization_id=ORG,
            active_member_role=OrgRoleName.MEMBER,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
        )
        with patch(
            f"{THINKER}.organization_repo.get_by_id", new=AsyncMock(return_value=_organization())
        ):
            assert await ProactiveThinker(MagicMock()).allowance(ctx, "nightly") is None


def _session() -> MagicMock:
    """A session the thinker can commit its run on."""
    db = MagicMock(commit=AsyncMock())
    db.begin_nested.return_value.__aenter__ = AsyncMock()
    db.begin_nested.return_value.__aexit__ = AsyncMock(return_value=False)
    return db


class TestTheLimitsMidway:
    """What each of a background run's requests is checked against, once it has started."""

    @staticmethod
    def _repos(*, organization, agent_cap=None, mine="0", agent_spent="0", org_spent="0"):
        return (
            patch(
                f"{THINKER}.organization_repo.get_by_id", new=AsyncMock(return_value=organization)
            ),
            patch(
                f"{THINKER}.agent_run_repo.proactive_spend_since",
                new=AsyncMock(return_value=Decimal(mine)),
            ),
            patch(
                f"{THINKER}.agent_repo.published_budget_caps",
                new=AsyncMock(side_effect=lambda _db, version_ids: {version_ids[0]: agent_cap}),
            ),
            patch(
                f"{THINKER}.agent_run_repo.sum_cost_since",
                new=AsyncMock(return_value=Decimal(agent_spent)),
            ),
            patch(
                f"{THINKER}.organization_spend_since",
                new=AsyncMock(return_value=Decimal(org_spent)),
            ),
        )

    @pytest.fixture(autouse=True)
    def own_session(self, monkeypatch):
        """The spend each limit meters is read on a short session of its own."""
        session = MagicMock(name="own session")

        @asynccontextmanager
        async def opened():
            yield session

        monkeypatch.setattr(_thinker, "get_worker_db_context", opened)
        return session

    async def test_a_briefing_is_held_to_what_is_left_and_to_the_agent_and_the_organization(
        self, own_session
    ):
        run_id = uuid.uuid4()
        org, proactive, caps, agent_total, org_total = self._repos(
            organization=_organization("1", "50"),
            agent_cap=5.0,
            mine="0.25",
            agent_spent="2",
            org_spent="30",
        )
        with org, proactive, caps, agent_total as agent_spend, org_total as org_spend:
            limits = await _LIMITS_MIDWAY(
                ProactiveThinker(MagicMock()),
                _ctx(),
                "nightly",
                _agent(),
                run_id=run_id,
                started_at=datetime.now(UTC),
            )
            spent = [await limit.period_spend() if limit.period_spend else None for limit in limits]

        assert [(limit.scope.value, limit.limit_usd) for limit in limits] == [
            ("run", Decimal("0.75")),
            ("agent", Decimal("5.0")),
            ("organization", Decimal("50")),
        ]
        assert spent == [None, Decimal("2"), Decimal("30")]
        assert agent_spend.await_args.kwargs["exclude_run_id"] == run_id
        assert org_spend.await_args.kwargs["exclude_run_id"] == run_id
        assert agent_spend.await_args.args[0] is own_session
        assert org_spend.await_args.args[0] is own_session

    async def test_an_uncapped_agent_and_organization_add_no_limit_of_their_own(self):
        org, proactive, caps, agent_total, org_total = self._repos(organization=_organization("1"))
        with org, proactive, caps, agent_total, org_total:
            limits = await _LIMITS_MIDWAY(
                ProactiveThinker(MagicMock()),
                _ctx(),
                "nightly",
                _agent(),
                run_id=uuid.uuid4(),
                started_at=datetime.now(UTC),
            )

        assert [limit.scope.value for limit in limits] == ["run"]

    async def test_what_has_no_limit_adds_none(self):
        """No organization, no published agent, no person and no maintenance budget."""
        org, proactive, caps, agent_total, org_total = self._repos(organization=_organization("1"))
        thinker = ProactiveThinker(MagicMock())
        nobody = Principal(
            user_id=None,
            organization_id=ORG,
            active_member_role=OrgRoleName.MEMBER,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
        )
        with (
            org,
            proactive,
            caps,
            agent_total,
            org_total,
            patch(
                f"{THINKER}.system_agent_repo.get",
                new=AsyncMock(return_value=MagicMock(monthly_budget_usd=None)),
            ),
        ):
            unpublished = await _LIMITS_MIDWAY(
                thinker,
                nobody,
                "nightly",
                _agent(published=False),
                run_id=uuid.uuid4(),
                started_at=datetime.now(UTC),
            )
            unbudgeted = await _LIMITS_MIDWAY(
                thinker,
                _ctx(),
                "maintenance",
                _agent(published=False),
                run_id=uuid.uuid4(),
                started_at=datetime.now(UTC),
            )
        with patch(f"{THINKER}.organization_repo.get_by_id", new=AsyncMock(return_value=None)):
            gone = await _LIMITS_MIDWAY(
                thinker,
                _ctx(),
                "nightly",
                _agent(),
                run_id=uuid.uuid4(),
                started_at=datetime.now(UTC),
            )

        assert (unpublished, unbudgeted, gone) == ([], [], [])

    async def test_maintenance_is_held_to_its_profiles_month(self):
        profile = MagicMock(monthly_budget_usd=Decimal("2"))
        org, proactive, caps, agent_total, org_total = self._repos(organization=_organization("1"))
        with (
            org,
            proactive,
            caps,
            agent_total,
            org_total,
            patch(f"{THINKER}.system_agent_repo.get", new=AsyncMock(return_value=profile)),
            patch(
                f"{THINKER}.agent_run_repo.role_spend_since",
                new=AsyncMock(return_value=Decimal("1.5")),
            ),
        ):
            limits = await _LIMITS_MIDWAY(
                ProactiveThinker(MagicMock()),
                _ctx(),
                "maintenance",
                _agent(),
                run_id=uuid.uuid4(),
                started_at=datetime.now(UTC),
            )

        assert [(limit.scope.value, limit.limit_usd) for limit in limits] == [
            ("run", Decimal("0.5"))
        ]


class TestThinking:
    async def test_admission_uses_the_run_start_month_before_creating_it(self):
        started = datetime(2026, 10, 31, 23, 59, tzinfo=UTC)
        get_slug, _allowance, version, profiles, create, finish = self._patches(TestModel())
        with (
            get_slug,
            version,
            profiles,
            create,
            finish,
            patch(
                f"{THINKER}.organization_repo.get_by_id",
                new=AsyncMock(return_value=_organization("1", "50")),
            ),
            patch(
                f"{THINKER}.organization_spend_since", new=AsyncMock(return_value=Decimal("0"))
            ) as org_spend,
            patch(
                f"{THINKER}.agent_run_repo.proactive_spend_since",
                new=AsyncMock(return_value=Decimal("0")),
            ) as feature_spend,
        ):
            answer = await ProactiveThinker(_session()).think(
                _ctx(),
                feature="nightly",
                output_type=NightlyReading,
                instructions="Read.",
                prompt="{}",
                started_at=started,
            )
        assert isinstance(answer, NightlyReading)
        for lookup in (org_spend, feature_spend):
            assert lookup.await_args.kwargs["since"] == datetime(2026, 10, 1, tzinfo=UTC)
            assert lookup.await_args.kwargs["until"] == datetime(2026, 11, 1, tzinfo=UTC)

    async def test_a_background_run_checks_the_closed_month_it_started_in(self, monkeypatch):
        started = datetime(2026, 10, 31, 23, 59, tzinfo=UTC)
        since = datetime(2026, 10, 1, tzinfo=UTC)
        until = datetime(2026, 11, 1, tzinfo=UTC)
        monkeypatch.setattr(ProactiveThinker, "_limits", _LIMITS_MIDWAY)

        @asynccontextmanager
        async def opened():
            yield MagicMock()

        monkeypatch.setattr(_thinker, "get_worker_db_context", opened)
        get_slug, allowance, version, profiles, create, finish = self._patches(TestModel())
        org, proactive, caps, agent_total, org_total = TestTheLimitsMidway._repos(
            organization=_organization("1", "50"), agent_cap=5.0
        )
        with (
            get_slug,
            allowance,
            version,
            profiles,
            create as create_run,
            finish,
            org,
            proactive as feature_spend,
            caps,
            agent_total as agent_spend,
            org_total as org_spend,
        ):
            create_run.return_value.started_at = started
            answer = await ProactiveThinker(_session()).think(
                _ctx(),
                feature="nightly",
                output_type=NightlyReading,
                instructions="Read.",
                prompt="{}",
                started_at=started,
            )
        assert isinstance(answer, NightlyReading)
        for lookup in (feature_spend, agent_spend, org_spend):
            assert lookup.await_args.kwargs["since"] == since
            assert lookup.await_args.kwargs["until"] == until

    @pytest.fixture(autouse=True)
    def recorded_manifest(self, monkeypatch):
        record = AsyncMock()
        monkeypatch.setattr(_thinker.run_manifest_repo, "record", record)
        return record

    async def test_limits_that_cannot_be_read_leave_no_run_behind(self, monkeypatch):
        """Read before the run is committed, so a failure there is rolled back with it."""
        monkeypatch.setattr(
            ProactiveThinker, "_limits", AsyncMock(side_effect=RuntimeError("database gone"))
        )
        db = _session()
        get_slug, limits, version, profiles, create, finish = self._patches(TestModel())
        with (
            get_slug,
            limits,
            version,
            profiles,
            create,
            finish as finish_run,
            pytest.raises(RuntimeError, match="database gone"),
        ):
            await ProactiveThinker(db).think(
                _ctx(),
                feature="nightly",
                output_type=NightlyReading,
                instructions="Read.",
                prompt="{}",
            )

        db.commit.assert_not_awaited()
        finish_run.assert_not_awaited()

    async def test_a_run_that_reaches_a_limit_midway_stops_there_and_books_what_it_spent(
        self, monkeypatch
    ):
        """The first request books more than is left; the retry it would make is refused."""
        requests: list[int] = []

        def unreadable(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
            requests.append(1)
            return ModelResponse(
                parts=[TextPart("not the reading")],
                usage=RequestUsage(input_tokens=1000, output_tokens=100),
            )

        monkeypatch.setattr(
            ProactiveThinker,
            "_limits",
            AsyncMock(
                return_value=[SpendLimit(scope=BudgetScope.RUN, limit_usd=Decimal("0.000001"))]
            ),
        )
        get_slug, limits, version, profiles, create, finish = self._patches(
            FunctionModel(unreadable, model_name="gpt-4.1")
        )
        with get_slug, limits, version, profiles, create, finish as finish_run:
            answer = await ProactiveThinker(_session()).think(
                _ctx(),
                feature="nightly",
                output_type=NightlyReading,
                instructions="Read.",
                prompt="{}",
            )

        assert answer is None
        assert len(requests) == 1
        finished = finish_run.await_args.kwargs
        assert finished["status"] == RunStatus.BUDGET_EXCEEDED.value
        assert finished["cost_usd"] > 0
        assert "budget exhausted" in finished["error"]

    @staticmethod
    def _patches(model, *, version=True, resolve_error=None):
        request = _Request(lambda: model)
        resolve = (
            AsyncMock(side_effect=resolve_error)
            if resolve_error
            else AsyncMock(return_value=request)
        )
        run = MagicMock(id=uuid.uuid4())
        stored = MagicMock(id=uuid.uuid4())
        stored.spec = {"name": "AgenticOS"}
        return (
            patch(f"{THINKER}.agent_repo.get_by_slug", new=AsyncMock(return_value=_agent())),
            patch.object(ProactiveThinker, "allowance", new=AsyncMock(return_value=MODEL)),
            patch(
                f"{THINKER}.agent_repo.get_version",
                new=AsyncMock(return_value=stored if version else None),
            ),
            patch(f"{THINKER}.ModelProfileService", return_value=MagicMock(resolve=resolve)),
            patch(f"{THINKER}.agent_run_repo.create_run", new=AsyncMock(return_value=run)),
            patch(f"{THINKER}.agent_run_repo.finish_run", new=AsyncMock()),
        )

    async def test_background_requests_honor_the_configured_generation_parameters(self) -> None:
        observed: list[AgentInfo] = []

        def answer(_messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            observed.append(info)
            return ModelResponse(parts=[TextPart("done")])

        get_slug, limits, version, profiles, create, finish = self._patches(
            FunctionModel(answer, profile=ModelProfile(supports_thinking=True))
        )
        with get_slug, limits, version, profiles as service, create, finish:
            service.return_value.resolve.return_value.params = {
                "thinking": "low",
                "max_tokens": 6144,
            }
            assert (
                await ProactiveThinker(_session()).think(
                    _ctx(), feature="nightly", output_type=str, instructions="Read.", prompt="Read."
                )
                == "done"
            )
        assert len(observed) == 1
        assert observed[0].model_settings is not None
        assert observed[0].model_settings["max_tokens"] == 6144
        assert observed[0].model_request_parameters.thinking == "low"

    async def test_an_answer_is_returned_and_the_run_is_written_down(self, recorded_manifest):
        get_slug, limits, version, profiles, create, finish = self._patches(TestModel())
        with (
            get_slug,
            limits,
            version,
            profiles as service,
            create as create_run,
            finish as finish_run,
        ):
            answer = await ProactiveThinker(_session()).think(
                _ctx(),
                feature="nightly",
                output_type=NightlyReading,
                instructions="Read.",
                prompt="{}",
                validate_output=lambda _ctx, output: output.model_copy(
                    update={"starters": ["Validated"]}
                ),
            )

        assert isinstance(answer, NightlyReading)
        assert answer.starters == ["Validated"]
        # On the model the organization chose for it, not the agent's own.
        assert service.return_value.resolve.await_args.kwargs == {"profile_id": MODEL}
        assert create_run.await_args.kwargs["surface"] == RunSurface.PROACTIVE.value
        assert create_run.await_args.kwargs["user_id"] == USER
        # Attributed to the platform role that did the work, not left as the starter's.
        assert create_run.await_args.kwargs["system_role"] == "daily_briefing"
        assert create_run.await_args.kwargs["agent_version_id"] is None
        finished = finish_run.await_args.kwargs
        assert finished["status"] == RunStatus.COMPLETED.value
        # The test model is not priced: recorded as zero and marked partial, not lost.
        assert finished["cost_usd"] == Decimal(0)
        assert finished["cost_is_partial"] is True
        payload = recorded_manifest.await_args.kwargs["payload"]
        assert payload["instructions"] == "Read."
        assert payload["messages"][0]["kind"] == "request"
        responses = [message for message in payload["transcript"] if message["kind"] == "response"]
        assert responses[-1]["parts"][0]["tool_name"] == "final_result"
        assert payload["requests"][0]["input_tokens"] > 0

    async def test_a_gateway_that_asks_is_told_the_person_the_run_is_for(self):
        """A profile asserting its members names the run row's person, not nobody."""
        get_slug, limits, version, profiles, create, finish = self._patches(TestModel())
        with get_slug, limits, version, profiles as service, create as create_run, finish:
            await ProactiveThinker(_session()).think(
                _ctx(), feature="nightly", output_type=str, instructions="Read.", prompt="Read."
            )

        request = service.return_value.resolve.return_value
        [member] = request.built_for
        assert isinstance(member, RunModelMember)
        assert (member.organization_id, member.run_id, member.agent_id, member.person_id) == (
            ORG,
            create_run.return_value.id,
            create_run.await_args.kwargs["agent_id"],
            USER,
        )
        assert not member.impersonated
        # The resolved request is not changed for anyone else holding it.
        assert request.member is None

    async def test_a_run_told_not_to_keep_its_messages_keeps_only_its_cost(self, recorded_manifest):
        """Material that must not outlive its job - a person's edited draft - leaves no
        copy in the run's manifest, which still says what the run cost."""
        get_slug, limits, version, profiles, create, finish = self._patches(TestModel())
        with get_slug, limits, version, profiles, create, finish as finish_run:
            await ProactiveThinker(_session()).think(
                _ctx(),
                feature="nightly",
                output_type=NightlyReading,
                instructions="Read.",
                prompt='{"edited": "Hi Anna"}',
                keep_messages=False,
            )

        assert finish_run.await_args.kwargs["status"] == RunStatus.COMPLETED.value
        kwargs = recorded_manifest.await_args.kwargs
        assert kwargs["truncated"] is True
        assert "Hi Anna" not in json.dumps(kwargs["payload"])
        assert "transcript" not in kwargs["payload"]
        assert "messages" not in kwargs["payload"]

    async def test_a_watch_reads_through_the_tools_it_is_given_before_answering(self):
        from pydantic_ai.toolsets import FunctionToolset

        read: list[str] = []

        def list_pull_requests() -> str:
            """The pull requests waiting on a review."""
            read.append("listed")
            return "#12 waiting since Monday"

        get_slug, limits, version, profiles, create, finish = self._patches(TestModel())
        with get_slug, limits, version, profiles, create, finish:
            answer = await ProactiveThinker(_session()).think(
                _ctx(),
                feature="watches",
                output_type=NightlyReading,
                instructions="Read.",
                prompt="{}",
                toolsets=[FunctionToolset([list_pull_requests])],
            )

        assert isinstance(answer, NightlyReading)
        assert read == ["listed"]

    async def test_the_run_can_be_dated_from_before_the_call(self):
        """The nightly look reads first; its run says when it read, not when it asked."""
        read_at = datetime.now(UTC) - timedelta(seconds=5)
        get_slug, limits, version, profiles, create, finish = self._patches(TestModel())
        with get_slug, limits, version, profiles, create as create_run, finish:
            await ProactiveThinker(_session()).think(
                _ctx(),
                feature="nightly",
                output_type=NightlyReading,
                instructions="Read.",
                prompt="{}",
                started_at=read_at,
            )

        assert create_run.await_args.kwargs["started_at"] == read_at

    async def test_a_model_that_fails_leaves_a_failed_run_and_no_answer(self, recorded_manifest):
        def broken(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
            raise ModelHTTPError(status_code=500, model_name="claude")

        get_slug, limits, version, profiles, create, finish = self._patches(FunctionModel(broken))
        with get_slug, limits, version, profiles, create, finish as finish_run:
            answer = await ProactiveThinker(_session()).think(
                _ctx(),
                feature="nightly",
                output_type=NightlyReading,
                instructions="Read.",
                prompt="{}",
            )

        assert answer is None
        assert finish_run.await_args.kwargs["status"] == RunStatus.FAILED.value
        assert finish_run.await_args.kwargs["error"]
        payload = recorded_manifest.await_args.kwargs["payload"]
        assert payload["requests"][0]["failed"] == "ModelHTTPError"
        assert payload["transcript"][0]["kind"] == "request"

    async def test_the_run_is_committed_before_the_model_is_called(self):
        """A worker killed mid-call must leave the run behind for the limit to count."""
        session = _session()
        committed_at_call: list[bool] = []

        def answer(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
            committed_at_call.append(session.commit.await_count == 1)
            raise ModelHTTPError(status_code=500, model_name="claude")

        get_slug, limits, version, profiles, create, finish = self._patches(FunctionModel(answer))
        with get_slug, limits, version, profiles, create, finish:
            await ProactiveThinker(session).think(
                _ctx(),
                feature="nightly",
                output_type=NightlyReading,
                instructions="Read.",
                prompt="{}",
            )

        assert committed_at_call == [True]

    async def test_a_run_that_fails_after_the_model_answered_books_what_it_used(self):
        """Output validation out of retries raises after the provider charged."""

        def unreadable(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
            return ModelResponse(parts=[TextPart("not the reading")])

        get_slug, limits, version, profiles, create, finish = self._patches(
            FunctionModel(unreadable)
        )
        with get_slug, limits, version, profiles, create, finish as finish_run:
            answer = await ProactiveThinker(_session()).think(
                _ctx(),
                feature="nightly",
                output_type=NightlyReading,
                instructions="Read.",
                prompt="{}",
            )

        assert answer is None
        finished = finish_run.await_args.kwargs
        assert finished["status"] == RunStatus.FAILED.value
        assert finished["input_tokens"] > 0
        assert finished["output_tokens"] > 0

    async def test_tool_discovery_failure_does_not_create_an_empty_manifest(
        self, recorded_manifest
    ):
        from pydantic_ai.toolsets import FunctionToolset

        class BrokenTools(FunctionToolset):
            async def get_tools(self, ctx):
                raise RuntimeError("connection unavailable")

        patches = self._patches(TestModel())
        from contextlib import ExitStack

        with ExitStack() as stack:
            for item in patches:
                stack.enter_context(item)
            with pytest.raises(RuntimeError, match="connection unavailable"):
                await ProactiveThinker(_session()).think(
                    _ctx(),
                    feature="watches",
                    output_type=NightlyReading,
                    instructions="Read.",
                    prompt="{}",
                    toolsets=[BrokenTools()],
                )
        recorded_manifest.assert_not_awaited()

    async def test_a_tool_failure_retains_the_model_call_that_selected_it(self, recorded_manifest):
        from contextlib import ExitStack

        from pydantic_ai.toolsets import FunctionToolset

        def lookup():
            raise RuntimeError("connection unavailable")

        with ExitStack() as stack:
            for item in self._patches(TestModel()):
                stack.enter_context(item)
            with pytest.raises(RuntimeError, match="connection unavailable"):
                await ProactiveThinker(_session()).think(
                    _ctx(),
                    feature="watches",
                    output_type=NightlyReading,
                    instructions="Read.",
                    prompt="{}",
                    toolsets=[FunctionToolset([lookup])],
                )
        payload = recorded_manifest.await_args.kwargs["payload"]
        assert payload["transcript"][-1]["kind"] == "response"
        assert payload["transcript"][-1]["parts"][0]["tool_name"] == "lookup"

    async def test_a_model_nobody_may_use_spends_nothing(self):
        get_slug, limits, version, profiles, create, finish = self._patches(
            TestModel(), resolve_error=BadRequestError(message="no model")
        )
        with get_slug, limits, version, profiles, create as create_run, finish:
            assert (
                await ProactiveThinker(_session()).think(
                    _ctx(),
                    feature="nightly",
                    output_type=NightlyReading,
                    instructions="",
                    prompt="",
                )
                is None
            )
        create_run.assert_not_awaited()

    async def test_nothing_is_called_without_a_version_a_starter_or_room_in_the_limit(self):
        get_slug, limits, version, profiles, create, finish = self._patches(
            TestModel(), version=False
        )
        with get_slug, limits, version, profiles, create as create_run, finish:
            assert (
                await ProactiveThinker(_session()).think(
                    _ctx(),
                    feature="nightly",
                    output_type=NightlyReading,
                    instructions="",
                    prompt="",
                )
                is None
            )
        create_run.assert_not_awaited()

        with patch(f"{THINKER}.agent_repo.get_by_slug", new=AsyncMock(return_value=None)):
            assert (
                await ProactiveThinker(_session()).think(
                    _ctx(),
                    feature="nightly",
                    output_type=NightlyReading,
                    instructions="",
                    prompt="",
                )
                is None
            )

        with (
            patch(f"{THINKER}.agent_repo.get_by_slug", new=AsyncMock(return_value=_agent())),
            patch.object(ProactiveThinker, "allowance", new=AsyncMock(return_value=None)),
        ):
            assert (
                await ProactiveThinker(_session()).think(
                    _ctx(),
                    feature="nightly",
                    output_type=NightlyReading,
                    instructions="",
                    prompt="",
                )
                is None
            )


def _user(**overrides):
    values = {
        "id": USER,
        "is_active": True,
        "is_app_admin": False,
        "locale": "pl",
        "time_zone": "Europe/Warsaw",
        "job_title": None,
        "about": None,
        "working_hours": None,
        "is_app_admin": False,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _request(content: str, *, thread=None) -> PersonRequest:
    message = MagicMock(
        content=content,
        id=uuid.uuid4(),
        conversation_id=thread or uuid.uuid4(),
        created_at=datetime.now(UTC),
    )
    return PersonRequest(message, None)


def test_maintenance_output_rejects_two_values_for_one_normalized_subject() -> None:
    with pytest.raises(ValidationError, match="one claim per subject"):
        extraction._Extraction.model_validate(
            {
                "claims": [
                    {"subject": "Team role", "statement": "Reviewer", "evidence": "Reviewer"},
                    {"subject": "team_role", "statement": "Editor", "evidence": "Editor"},
                ]
            }
        )


@pytest.mark.parametrize("evidence", ["I am a reviewer", "I am", "    ", " rev ", "I am reviewer"])
def test_memory_extraction_requires_one_verbatim_user_quote(evidence: str) -> None:
    found = extraction._Extraction.model_validate(
        {"claims": [{"statement": "Works as a reviewer", "evidence": evidence}]}
    )
    utterances = ["I am a reviewer", "The reviewer approved this"]
    if evidence in {"I am a reviewer", "I am"}:
        assert extraction.require_grounded_claims(found, utterances) is found
    else:
        with pytest.raises(ModelRetry, match="Copy evidence exactly"):
            extraction.require_grounded_claims(found, utterances)


@pytest.mark.parametrize(
    ("value", "effective_date", "quote", "error"),
    [
        (38, "2026-01-01", "Atlas had 38 employees from 2026-01-01.", None),
        (38, None, "Atlas had 138 employees.", "exact scalar"),
        (38, None, "Atlas reported 38.5 FTEs.", "exact scalar"),
        (True, None, "The normalized flag is true.", None),
        (False, None, "The normalized flag is true.", "exact scalar"),
        ("Atlas", None, "This project belongs to Atlas.", None),
        (38, "2026-01-02", "Atlas had 38 employees from 2026-01-01.", "explicit ISO date"),
    ],
)
def test_memory_extraction_checks_typed_annotations_against_the_evidence(
    value: str | int | bool,
    effective_date: str | None,
    quote: str,
    error: str | None,
) -> None:
    found = extraction._Extraction.model_validate(
        {
            "claims": [
                {
                    "statement": quote,
                    "evidence": quote,
                    "value": value,
                    "effective_date": effective_date,
                }
            ]
        }
    )
    if error is None:
        assert extraction.require_grounded_claims(found, [quote]) is found
    else:
        with pytest.raises(ModelRetry, match=error):
            extraction.require_grounded_claims(found, [quote])


def test_automatic_note_rejects_a_patch_without_an_exact_anchor_or_quote() -> None:
    note = {"action": "update", "name": "handoff", "content": "New steps", "evidence": "True quote"}
    with pytest.raises(ValidationError, match="exact previous block"):
        extraction._Extraction.model_validate({"note": note})
    patch = extraction._Extraction.model_validate({"note": {**note, "before": "Old steps"}})
    with pytest.raises(ModelRetry, match="note evidence"):
        extraction.require_grounded_claims(patch, ["Different source text"])


def test_memory_extraction_accepts_an_empty_result() -> None:
    found = extraction._Extraction()
    assert extraction.require_grounded_claims(found, []) is found


class TestTheNightlyLook:
    @staticmethod
    def _patches(
        *,
        user=None,
        member=True,
        agent=True,
        requests=(),
        reading=None,
        starters=None,
        erased=None,
        erased_meanwhile=False,
        claims=(),
        prior=(),
        connections=(),
        open_proposals=(),
        replace_succeeds=True,
    ):
        thinker = MagicMock()
        thinker.starter_agent = AsyncMock(return_value=_agent() if agent else None)
        thinker.think = AsyncMock(return_value=reading)
        return {
            "thinker": thinker,
            "patches": [
                patch(
                    f"{NIGHTLY}.user_repo.get_by_id", new=AsyncMock(return_value=user or _user())
                ),
                patch(
                    f"{NIGHTLY}.member_repo.get_active",
                    new=AsyncMock(
                        return_value=(
                            MagicMock(role="member", personal_starters=starters) if member else None
                        )
                    ),
                ),
                patch(
                    f"{NIGHTLY}.conversation_repo.person_requests_since",
                    new=AsyncMock(return_value=list(requests)),
                ),
                patch(f"{NIGHTLY}.memory_repo.list_for_owner", new=AsyncMock(return_value=[])),
                patch(
                    f"{NIGHTLY}.claim_repo.list_in_scopes", new=AsyncMock(return_value=list(claims))
                ),
                patch(
                    f"{NIGHTLY}.suggestion_repo.list_all", new=AsyncMock(return_value=list(prior))
                ),
                patch(
                    f"{NIGHTLY}.agent_trigger_repo.routine_prompts_for_screening",
                    new=AsyncMock(return_value=[]),
                ),
                patch(
                    f"{NIGHTLY}.mcp_connection_repo.list_for_user",
                    new=AsyncMock(return_value=(list(connections), len(connections))),
                ),
                patch(f"{NIGHTLY}.user_repo.update", new=AsyncMock()),
                patch(f"{NIGHTLY}.member_repo.set_personal_starters", new=AsyncMock()),
                patch(
                    f"{NIGHTLY}.suggestion_repo.propose", new=AsyncMock(return_value=MagicMock())
                ),
                patch(
                    f"{NIGHTLY}.NotificationService",
                    return_value=MagicMock(suggestions_ready=AsyncMock()),
                ),
                patch(f"{NIGHTLY}.conversation_repo.mark_nightly_reads", new=AsyncMock()),
                patch(
                    f"{NIGHTLY}.audit_log_repo.current_snapshot",
                    new=AsyncMock(return_value="100:100:"),
                ),
                patch(
                    f"{NIGHTLY}.audit_log_repo.latest_memory_erasure",
                    new=AsyncMock(return_value=erased),
                ),
                patch(f"{NIGHTLY}.hold_subject", new=AsyncMock()),
                patch(f"{NIGHTLY}.hold_subject_shared", new=AsyncMock()),
                patch(
                    f"{NIGHTLY}.audit_log_repo.memory_erased_since",
                    new=AsyncMock(return_value=erased_meanwhile),
                ),
                patch(
                    f"{NIGHTLY}.suggestion_repo.list_open",
                    new=AsyncMock(return_value=list(open_proposals)),
                ),
                patch(
                    f"{NIGHTLY}.suggestion_repo.remove_open_generated",
                    new=AsyncMock(return_value=replace_succeeds),
                ),
            ],
        }

    async def _look(self, *, refresh_open=False, **kwargs):
        setup = self._patches(**kwargs)
        look = NightlyLook(MagicMock())
        look.thinker = setup["thinker"]
        started = [p.start() for p in setup["patches"]]
        try:
            made = await look.look(ORG, USER, refresh_open=refresh_open)
        finally:
            for p in setup["patches"]:
                p.stop()
        names = [
            "get",
            "member",
            "requests",
            "notes",
            "claims",
            "prior",
            "routines",
            "connections",
            "update",
            "starters",
            "propose",
            "notify",
            "mark_read",
            "snapshot",
            "erased",
            "lock",
            "agent_lock",
            "erased_meanwhile",
            "open_proposals",
            "replace",
        ]
        return made, setup["thinker"], dict(zip(names, started, strict=True))

    async def test_lost_membership_before_the_nightly_model_call_skips_the_reading(self) -> None:
        with patch(
            f"{NIGHTLY}.PrincipalService.for_deferred_member", new=AsyncMock(return_value=None)
        ) as refresh:
            made, thinker, _ = await self._look(requests=[_request("Plan my week")])
        refresh.assert_awaited_once_with(organization_id=ORG, user_id=USER)
        assert made == 0
        thinker.think.assert_not_awaited()

    async def test_a_quiet_week_with_first_messages_written_costs_nothing(self):
        made, thinker, _ = await self._look(starters=["a"], requests=())

        assert made == 0
        thinker.think.assert_not_awaited()

    @pytest.mark.parametrize("case", ["valid", "no-reading", "decided", "erased", "protected"])
    async def test_refresh_keeps_old_proposals_until_a_valid_reading_and_unchanged_open_set(
        self, case
    ):
        proposal = SimpleNamespace(
            id=uuid.uuid4(),
            kind="finding" if case == "protected" else "agent",
            watch_id=None,
            outcome_id=None,
            title="Old",
            status="open",
            payload={"request": "Old"},
        )
        request = _request("New request")
        request.message.nightly_read_by_user_id = USER
        request.message.nightly_read_content_hash = hashlib.sha256(b"New request").hexdigest()
        made, thinker, mocks = await self._look(
            refresh_open=True,
            starters=["Existing"],
            requests=[request],
            reading=None if case == "no-reading" else NightlyReading(),
            prior=[proposal],
            open_proposals=[proposal],
            replace_succeeds=case != "decided",
            erased_meanwhile=case == "erased",
        )
        assert made == 0
        if case == "protected":
            thinker.think.assert_not_awaited()
        else:
            material = json.loads(thinker.think.await_args.kwargs["prompt"])
            assert material["prior_proposals"] == []
        if case in {"valid", "decided"}:
            assert mocks["replace"].await_args.kwargs["expected_ids"] == {proposal.id}
        else:
            mocks["replace"].assert_not_awaited()
        if case == "valid":
            mocks["mark_read"].assert_awaited_once()
        else:
            mocks["mark_read"].assert_not_awaited()

    @pytest.mark.parametrize(
        ("time_zone", "weekday", "date"),
        [("Europe/Warsaw", "Thursday", "2026-11-19"), (None, "Wednesday", "2026-11-18")],
    )
    async def test_proposal_keeps_local_timing_evidence_and_ready_action_prompt(
        self, time_zone, weekday, date
    ):
        requests = [_request("Przygotuj agendę VstormPedia") for _ in range(3)]
        for request in requests:
            request.message.created_at = datetime(2026, 11, 18, 23, 30, tzinfo=UTC)
        repeat = RepeatedRequest(
            intent="prepare-vstormpedia-agenda",
            evidence=[1, 2, 3],
            as_agent=False,
            cron="0 17 * * 4",
            required_services=[],
            title="Agenda VstormPedia",
            why="Powtarzasz przygotowanie agendy.",
            prompt="Przygotuj agendę VstormPedia.",
            chat_prompt="Ustaw przygotowanie agendy na czwartek; potwierdź ze mną godzinę.",
        )
        _, thinker, mocks = await self._look(
            user=_user(time_zone=time_zone),
            requests=requests,
            reading=NightlyReading(repeats=[repeat]),
        )
        material = json.loads(thinker.think.await_args.kwargs["prompt"])
        first = material["requests_this_week"][0]
        assert first["weekday_local"] == weekday
        assert first["local_date"] == date
        assert first["date_utc"] == "2026-11-18"
        payload = mocks["propose"].await_args.kwargs["payload"]
        assert payload["chat_prompt"] == repeat.chat_prompt
        assert {item["message_id"] for item in payload["evidence"]} == {
            str(request.message.id) for request in requests
        }
        assert all(item["weekday_local"] == weekday for item in payload["evidence"])

    @pytest.mark.parametrize("case", ["gone", "suspended", "not-a-member", "no-starter"])
    async def test_nobody_who_cannot_be_reached_is_read(self, case):
        made, thinker, _ = (
            await self._look(
                user=_user(is_active=case != "suspended"),
                member=case != "not-a-member",
                agent=case != "no-starter",
            )
            if case != "gone"
            else (0, None, None)
        )
        if case == "gone":
            with (
                patch(f"{NIGHTLY}.user_repo.get_by_id", new=AsyncMock(return_value=None)),
                patch(f"{NIGHTLY}.member_repo.get_active", new=AsyncMock(return_value=None)),
            ):
                made = await NightlyLook(MagicMock()).look(ORG, USER)
        else:
            thinker.think.assert_not_awaited()
        assert made == 0

    async def test_a_look_after_forget_me_reads_only_what_was_asked_since(self):
        erased = datetime.now(UTC) - timedelta(days=2)

        _, thinker, mocks = await self._look(requests=[_request("x")], erased=erased)

        assert mocks["requests"].await_args.kwargs["since"] == erased
        kwargs = thinker.think.await_args.kwargs
        assert kwargs["erased_since"] == kwargs["started_at"]
        assert kwargs["erased_snapshot"] == "100:100:"

    async def test_an_erasure_older_than_the_week_does_not_shorten_it(self):
        erased = datetime.now(UTC) - timedelta(days=30)

        _, thinker, mocks = await self._look(requests=[_request("x")], erased=erased)

        since = mocks["requests"].await_args.kwargs["since"]
        assert since > erased
        assert since == thinker.think.await_args.kwargs["started_at"] - timedelta(days=7)

    async def test_an_erasure_during_the_model_call_saves_nothing_it_read(self):
        reading = NightlyReading(starters=["Plan na dziś"], role_pack="sales")

        made, _, mocks = await self._look(
            reading=reading, requests=[_request("x")], erased_meanwhile=True
        )

        assert made == 0
        assert mocks["erased_meanwhile"].await_args.kwargs["snapshot"] == "100:100:"
        mocks["lock"].assert_awaited_once()
        agent_id = mocks["agent_lock"].await_args.args[2]
        assert mocks["erased_meanwhile"].await_args.kwargs["agent_id"] == agent_id
        mocks["mark_read"].assert_not_awaited()
        mocks["starters"].assert_not_awaited()
        mocks["propose"].assert_not_awaited()

    async def test_a_model_that_could_not_answer_proposes_nothing(self):
        made, _, mocks = await self._look(reading=None, requests=[_request("x")])

        assert made == 0
        mocks["propose"].assert_not_awaited()

    def test_selection_prefers_a_routine_and_skips_unusable_proposals(self) -> None:
        repeat = RepeatedRequest(
            intent="check-atlas-specs",
            evidence=[1, 3, 4],
            title="Atlas",
            why="Repeated three times",
            prompt="Review Atlas specs",
            cron="0 16 * * *",
            as_agent=False,
            required_services=[],
        )
        duplicate = repeat.model_copy(update={"as_agent": True, "cron": None})
        renamed = duplicate.model_copy(
            update={"intent": "read-atlas-specs", "prompt": "Check for meaningful Atlas changes"}
        )
        assert select_repeats([duplicate, repeat], []) == [repeat]
        assert select_repeats([renamed, repeat], []) == [repeat]
        for unusable in (
            repeat.model_copy(update={"cron": None}),
            repeat.model_copy(update={"cron": "invalid"}),
            repeat.model_copy(update={"as_agent": True}),
            repeat.model_copy(update={"prompt": " "}),
            repeat.model_copy(update={"evidence": [1, 1, 1]}),
        ):
            assert select_repeats([unusable, renamed], []) == [renamed]
        same_wording = duplicate.model_copy(update={"intent": "check-specs", "evidence": [4, 5, 6]})
        assert select_repeats([same_wording, repeat], []) == [repeat]
        incomplete = NightlyReading(repeats=[repeat.model_copy(update={"cron": None})])
        ctx = RunContext(deps=None, model=TestModel(), usage=RunUsage())
        with pytest.raises(ModelRetry, match="five-field UTC cron"):
            repair_missing_schedule(ctx, incomplete)
        assert repair_missing_schedule(ctx, NightlyReading(repeats=[repeat])).repeats == [repeat]
        ctx.retry = 1
        assert repair_missing_schedule(ctx, incomplete) is incomplete

    async def test_what_it_read_becomes_first_messages_and_proposals_in_their_language(self):
        reading = NightlyReading(
            repeats=[
                RepeatedRequest(
                    intent="write-sales-report",
                    evidence=[1, 2, 3],
                    required_services=["Notion"],
                    title="Raport",
                    why="3x",
                    prompt="Raport sprzedaży",
                    chat_prompt="  Ustaw raport sprzedaży z Notion w poniedziałki.  ",
                    cron="0 7 * * 1",
                    as_agent=False,
                ),
                RepeatedRequest(
                    intent="answer-customers",
                    evidence=[4, 5, 6],
                    title="Agent",
                    why="3x",
                    prompt="Odpowiadaj klientom",
                    as_agent=True,
                    cron=None,
                    required_services=[],
                ),
            ],
            profile=ProfileUpdate(
                job_title="Head of sales",
                about=None,
                working_hours=WorkingHours(days=[1, 2, 3, 4, 5], start="09:00", end="17:00"),
                title="Zapisać rolę?",
                why="Notatka mówi",
            ),
            starters=["  Pokaż mój pipeline  ", "", "Plan na dziś"],
            role_pack="sales",
            role_pack_title="Pakiet sprzedaży",
        )
        made, _, mocks = await self._look(
            reading=reading,
            connections=[SimpleNamespace(name="Notion")],
            claims=[
                SimpleNamespace(
                    agent_id=None, kind="fact", statement="Head of sales, 09:00 to 17:00"
                )
            ],
            requests=[
                _request(text)
                for text in ("Raport", "Raport", "Raport", "Odpowiedź", "Odpowiedź", "Odpowiedź")
            ],
        )

        assert made == 4
        # Kept on the membership: they come from this organization's week (Codex on #2324).
        assert mocks["starters"].await_args.kwargs["starters"] == [
            "Pokaż mój pipeline",
            "Plan na dziś",
        ]
        proposed = [call.kwargs for call in mocks["propose"].await_args_list]
        assert [p["kind"] for p in proposed] == ["routine", "agent", "profile", "role_pack"]
        assert proposed[0]["payload"]["prompt"] == "Raport sprzedaży"
        assert proposed[0]["payload"]["cron"] == "0 7 * * 1"
        assert (
            proposed[0]["payload"]["chat_prompt"]
            == "Ustaw raport sprzedaży z Notion w poniedziałki."
        )
        assert len(proposed[0]["payload"]["evidence_ids"]) == 3
        assert len(proposed[0]["payload"]["evidence"]) == 3
        assert all(
            item["time_zone"] == "Europe/Warsaw" for item in proposed[0]["payload"]["evidence"]
        )
        assert proposed[1]["payload"]["request"] == "Odpowiadaj klientom"
        assert "chat_prompt" not in proposed[1]["payload"]
        assert proposed[2]["payload"]["job_title"] == "Head of sales"
        assert "about" not in proposed[2]["payload"]
        assert proposed[3]["payload"] == {"pack": "sales"}
        # Keys are stable per proposal, so the same one tomorrow is the same key.
        assert proposed[0]["dedupe_key"].startswith("repeat:")
        mocks["notify"].return_value.suggestions_ready.assert_awaited_once()

    async def test_reads_only_current_profile_and_matching_starter_claims(self):
        claim = SimpleNamespace(
            agent_id=None, kind="preference", statement="Woli zwięzłe odpowiedzi"
        )
        made, thinker, mocks = await self._look(claims=[claim], requests=[_request("Hej")])

        assert made == 0
        lookup = mocks["claims"].await_args.kwargs
        assert lookup["organization_id"] == ORG
        assert lookup["in_effect"] is True
        assert len(lookup["scopes"]) == 2
        assert all(scope.scope_key == f"person:{USER}" for scope in lookup["scopes"])
        assert lookup["scopes"][0].agent_id is None and lookup["scopes"][1].agent_id is not None
        prompt = json.loads(thinker.think.await_args.kwargs["prompt"])
        assert prompt["current_memory"] == [
            {"scope": "profile", "kind": "preference", "statement": "Woli zwięzłe odpowiedzi"}
        ]

    @pytest.mark.parametrize(
        "duplicate",
        [
            "intent",
            "evidence",
            "wording",
            "same-thread",
            "unknown-evidence",
            "no-service",
        ],
    )
    async def test_repeat_requires_independent_evidence_and_unseen_work(self, duplicate):
        thread = uuid.uuid4() if duplicate == "same-thread" else None
        requests = [_request("Podsumuj aktualizacje", thread=thread) for _ in range(3)]
        prior = []
        repeat = RepeatedRequest(
            title="Podsumowanie",
            why="Powtarza się",
            prompt="Podsumuj aktualizacje!",
            as_agent=True,
            cron=None,
            intent="summarize-updates",
            evidence=[1, 2, 4] if duplicate == "unknown-evidence" else [1, 2, 3],
            required_services=["Notion"] if duplicate == "no-service" else [],
        )
        if duplicate in {"intent", "evidence", "wording"}:
            metadata = {
                "intent": {"intent": repeat.intent, "prompt": "Inny opis"},
                "evidence": {
                    "evidence_ids": [str(request.message.id) for request in requests[:2]],
                    "prompt": "Inny opis",
                },
                "wording": {"prompt": "Podsumuj aktualizacje"},
            }
            prior = [
                SimpleNamespace(
                    id=uuid.uuid4(),
                    kind="routine",
                    status="dismissed",
                    title="Starsza propozycja",
                    payload=metadata[duplicate],
                )
            ]
        made, thinker, mocks = await self._look(
            requests=requests, reading=NightlyReading(repeats=[repeat]), prior=prior
        )
        assert made == 0
        mocks["propose"].assert_not_awaited()
        if prior:
            prompt = json.loads(thinker.think.await_args.kwargs["prompt"])
            assert prompt["prior_proposals"][0]["status"] == "dismissed"

    async def test_a_profile_it_already_has_and_an_unknown_pack_propose_nothing(self):
        reading = NightlyReading(
            profile=ProfileUpdate(job_title="Head of support", title="t", why="w"),
            role_pack="astronaut",
        )
        made, _, mocks = await self._look(
            user=_user(job_title="CFO"),
            reading=reading,
            claims=[SimpleNamespace(agent_id=None, kind="fact", statement="I lead support")],
        )

        assert made == 0
        mocks["propose"].assert_not_awaited()
        mocks["update"].assert_not_awaited()
        mocks["notify"].return_value.suggestions_ready.assert_not_awaited()

    async def test_a_starter_claim_cannot_fill_a_profile_field(self):
        reading = NightlyReading(
            profile=ProfileUpdate(job_title="Migration lead", title="Save role?", why="From chat")
        )
        made, _, mocks = await self._look(
            reading=reading,
            requests=[_request("Draft a handoff")],
            claims=[
                SimpleNamespace(
                    agent_id=uuid.uuid4(), kind="fact", statement="I lead the migration here"
                )
            ],
        )

        assert made == 0
        mocks["propose"].assert_not_awaited()

    async def test_a_proposal_already_made_does_not_count_as_new(self):
        reading = NightlyReading(role_pack="sales")
        setup = self._patches(reading=reading)
        look = NightlyLook(MagicMock())
        look.thinker = setup["thinker"]
        for p in setup["patches"]:
            p.start()
        try:
            with patch(f"{NIGHTLY}.suggestion_repo.propose", new=AsyncMock(return_value=None)):
                assert await look.look(ORG, USER) == 0
        finally:
            for p in setup["patches"]:
                p.stop()

    @pytest.mark.parametrize(
        ("last", "due"),
        [(None, True), (timedelta(hours=21), True), (timedelta(hours=2), False)],
    )
    async def test_a_person_is_due_once_most_of_a_day_has_passed(self, last, due):
        now = datetime.now(UTC)
        with patch(
            f"{NIGHTLY}.agent_run_repo.last_nightly_run_at",
            new=AsyncMock(return_value=None if last is None else now - last),
        ):
            assert await NightlyLook(MagicMock()).due(ORG, USER, now=now) is due


class TestTheSweep:
    async def test_refresh_jobs_are_scoped_deduplicated_and_serialized_with_the_persons_nightly_work(
        self,
    ):
        another = uuid.uuid4()
        job_id = uuid.uuid4()
        with (
            patch(
                f"{FACADE}.suggestion_repo.open_generated_people",
                new=AsyncMock(return_value={USER: 2, another: 1}),
            ) as candidates,
            patch(f"{FACADE}.enqueue", new=AsyncMock(side_effect=[job_id, None])) as enqueue,
        ):
            assert await ProactiveService(MagicMock()).queue_open_refresh(ORG) == [job_id]
        assert candidates.await_args.kwargs == {"organization_id": ORG}
        for call in enqueue.await_args_list:
            payload = call.args[2]
            assert payload.organization_id == ORG and payload.refresh_open is True
            assert call.kwargs["concurrency_key"] == f"proactivity:{ORG}:{payload.user_id}"
            assert call.kwargs["dedupe_active"] is True

    @pytest.mark.parametrize(
        ("local", "due"),
        [
            # Monday 00:30 is not the tail of Monday 23:00: Sunday is not a day.
            (datetime(2026, 10, 19, 0, 30, tzinfo=UTC), False),
            (datetime(2026, 10, 19, 23, 30, tzinfo=UTC), True),
            # Tuesday 01:30 is the tail of Monday's 23:00.
            (datetime(2026, 10, 20, 1, 30, tzinfo=UTC), True),
            (datetime(2026, 10, 20, 2, 0, tzinfo=UTC), False),
            # Saturday 01:00 is the tail of Friday's 23:00; Saturday 23:00 is no day.
            (datetime(2026, 10, 24, 1, 0, tzinfo=UTC), True),
            (datetime(2026, 10, 24, 23, 30, tzinfo=UTC), False),
        ],
    )
    def test_a_late_hour_is_its_own_day_not_the_next_mornings(self, local, due):
        """Codex on #2324: an hour compared modulo 24 read Monday's first minutes
        as Monday's 23:00 window, and ran the look before the weekend was over."""
        candidate = SweepCandidate(
            organization_id=ORG,
            user_id=USER,
            time_zone="UTC",
            working_hours=None,
            days=[1, 2, 3, 4, 5],
            hour=23,
            timing="fixed",
        )

        assert _its_time(candidate, local) is due

    async def test_each_person_is_queued_at_the_organizations_hour_in_their_own_zone(self):
        # Wednesday 03:30 UTC: 05:30 in Warsaw (summer), 23:30 Tuesday in New York,
        # 03:30 in UTC.
        now = datetime(2026, 7, 1, 3, 30, tzinfo=UTC)
        warsaw, new_york, utc, rested, weekend, early, late = (uuid.uuid4() for _ in range(7))

        def candidate(user_id, zone, *, days=(1, 2, 3, 4, 5), timing="fixed", hours=None):
            return SweepCandidate(
                organization_id=ORG,
                user_id=user_id,
                time_zone=zone,
                working_hours=hours,
                days=list(days),
                hour=5,
                timing=timing,
            )

        candidates = [
            candidate(warsaw, "Europe/Warsaw"),
            candidate(new_york, "America/New_York"),
            candidate(utc, None),
            candidate(rested, "Europe/Warsaw"),
            # Not one of the organization's days.
            candidate(weekend, "Europe/Warsaw", days=(6, 7)),
            # An hour before a 06:30 start is the 05:00 hour; before a 10:00 one, 09:00.
            candidate(
                early,
                "Europe/Warsaw",
                timing="before_work",
                hours={"days": [1, 2, 3, 4, 5], "start": "06:30", "end": "15:00"},
            ),
            candidate(
                late,
                "Europe/Warsaw",
                timing="before_work",
                hours={"days": [1, 2, 3, 4, 5], "start": "10:00", "end": "18:00"},
            ),
        ]
        enqueue = AsyncMock()

        async def due(_self, _org, user_id, *, now):
            return user_id != rested

        # The briefing keeps the same hour, and owes nothing to the night's look
        # having run: somebody looked at yesterday still has findings to hear.
        briefed = [
            candidate(rested, "Europe/Warsaw"),
            candidate(weekend, "Europe/Warsaw", days=(6,)),
        ]
        with (
            patch(f"{FACADE}.member_repo.sweep_candidates", new=AsyncMock(return_value=candidates)),
            patch(f"{FACADE}.member_repo.briefing_candidates", new=AsyncMock(return_value=briefed)),
            patch.object(NightlyLook, "due", new=due),
            patch(f"{FACADE}.enqueue", new=enqueue),
        ):
            queued = await ProactiveService(MagicMock()).sweep(now=now)

        assert queued == 3
        queued_as = {(call.args[1].kind, call.args[2].user_id) for call in enqueue.await_args_list}
        assert queued_as == {
            (THINK_FOR_PERSON.kind, warsaw),
            (THINK_FOR_PERSON.kind, early),
            (BRIEF_PERSON.kind, rested),
        }
        # A look or briefing still queued at the next sweep is not queued twice.
        keys = [call.kwargs["dedupe_key"] for call in enqueue.await_args_list]
        assert len(set(keys)) == 3 and all(str(ORG) in key for key in keys)
        assert all(call.kwargs["dedupe_active"] for call in enqueue.await_args_list)
        for call in enqueue.await_args_list:
            if call.args[1] is THINK_FOR_PERSON:
                assert call.kwargs["concurrency_key"] == f"proactivity:{ORG}:{call.args[2].user_id}"

    async def test_a_role_pack_and_a_welcome_are_queued_not_done_in_the_request(self):
        enqueue = AsyncMock()
        with patch(f"{FACADE}.enqueue", new=enqueue):
            service = ProactiveService(MagicMock())
            await service.queue_role_pack(ORG, USER, "sales")
            await service.queue_welcome(ORG, USER)

        (_, pack_task, pack_payload), (_, welcome_task, welcome_payload) = (
            call.args for call in enqueue.await_args_list
        )
        assert pack_task is INSTALL_ROLE_PACK and pack_payload.pack_id == "sales"
        # Codex on #2324: a double click must not install the pack twice.
        pack_call = enqueue.await_args_list[0].kwargs
        assert pack_call["dedupe_key"] == f"role-pack:{ORG}:{USER}:sales"
        assert pack_call["dedupe_active"] is True
        assert welcome_task is WELCOME_MEMBER and welcome_payload.user_id == USER

    async def test_the_worker_side_hands_each_job_to_its_module(self):
        service = ProactiveService(MagicMock())
        with (
            patch(
                "app.services.proactive._personal.PersonalLook.look", new=AsyncMock(return_value=2)
            ),
            patch(f"{PACK}.install", new=AsyncMock(return_value=3)),
            patch(f"{WELCOME}.welcome", new=AsyncMock(return_value=1)),
        ):
            assert await service.think_for(ORG, USER) == 2
            assert await service.install_role_pack(ORG, USER, "sales") == 3
            assert await service.welcome(ORG, USER) == 1


class TestRolePacks:
    def test_every_pack_installs_only_schedule_templates_it_names(self):
        for role_pack in PACKS:
            templates = routines_of(role_pack)
            assert [template.key for template in templates] == list(role_pack.routines)
            assert all(template.trigger_type == "schedule" for template in templates)
        assert pack("nobody") is None

    async def test_installing_makes_each_routine_once_as_the_person(self):
        sales = pack("sales")
        assert sales is not None
        already = routines_of(sales)[0].prompt
        create = AsyncMock()
        with (
            patch(
                "app.services.authz.principals.member_repo.get_active",
                new=AsyncMock(return_value=MagicMock(role="member")),
            ),
            patch(
                "app.services.authz.principals.user_repo.get_by_id",
                new=AsyncMock(return_value=_user()),
            ),
            patch.object(ProactiveThinker, "starter_agent", new=AsyncMock(return_value=_agent())),
            patch(
                f"{PACK}.agent_trigger_repo.prompts_created_by",
                new=AsyncMock(return_value=[already]),
            ),
            patch(f"{PACK}.AgentTriggerService", return_value=MagicMock(create=create)),
        ):
            made = await _role_pack.install(MagicMock(), ORG, USER, "sales")

        assert made == len(sales.routines) - 1
        ctx, _agent_id, data = create.await_args.args
        assert ctx.user_id == USER
        assert data.trigger_type == "schedule"
        assert data.prompt != already

    @pytest.mark.parametrize("missing", ["pack", "member", "agent"])
    async def test_nothing_is_installed_for_an_unknown_pack_a_leaver_or_no_starter(self, missing):
        with (
            patch(
                "app.services.authz.principals.member_repo.get_active",
                new=AsyncMock(
                    return_value=None if missing == "member" else MagicMock(role="member")
                ),
            ),
            patch(
                "app.services.authz.principals.user_repo.get_by_id",
                new=AsyncMock(return_value=_user()),
            ),
            patch.object(
                ProactiveThinker,
                "starter_agent",
                new=AsyncMock(return_value=None if missing == "agent" else _agent()),
            ),
        ):
            pack_id = "nobody" if missing == "pack" else "sales"
            assert await _role_pack.install(MagicMock(), ORG, USER, pack_id) == 0


def _bot(platform: str, *, active: bool = True) -> MagicMock:
    bot = MagicMock(id=uuid.uuid4(), platform=platform, is_active=active, api_base_url=None)
    bot.name = f"{platform} bot"
    return bot


class TestTheWelcome:
    async def _welcome(
        self,
        bots_by_platform,
        adapters,
        *,
        user=None,
        shared=(),
        enabled=True,
        words=None,
        member=True,
    ):
        async def by_platform(_db, platform, *, organization_id):
            return bots_by_platform.get(platform, [])

        organization = MagicMock(welcome_dm_enabled=enabled, welcome_dm_text=words)
        organization.name = "Acme"

        class Fake:
            def __init__(self, platform):
                self.platform = platform

            async def __aenter__(self):
                return adapters[self.platform]

            async def __aexit__(self, *_):
                return False

        with (
            patch(
                f"{WELCOME}.user_repo.get_by_id",
                new=AsyncMock(
                    return_value=user
                    or SimpleNamespace(email="ada@acme.com", locale="de", is_active=True)
                ),
            ),
            patch(
                f"{WELCOME}.organization_repo.get_by_id", new=AsyncMock(return_value=organization)
            ),
            patch(
                f"{WELCOME}.member_repo.get_active",
                new=AsyncMock(return_value=MagicMock() if member else None),
            ),
            patch(f"{WELCOME}.channel_bot_repo.get_by_platform", new=by_platform),
            patch(
                f"{WELCOME}.teams_conversation_repo.list_shared",
                new=AsyncMock(return_value=list(shared)),
            ),
            patch(f"{WELCOME}.unseal_bot_token", return_value="token"),
            patch(f"{WELCOME}._adapter", new=Fake),
        ):
            return await _welcome.welcome(MagicMock(), ORG, USER)

    async def test_every_connected_platform_that_knows_them_greets_them_in_their_language(self):
        slack, teams = _bot("slack"), _bot("teams")
        adapters = {
            "slack": MagicMock(welcome=AsyncMock(return_value=True)),
            "teams": MagicMock(welcome=AsyncMock(return_value=True)),
        }
        shared = [MagicMock(bot_id=teams.id, key="k1"), MagicMock(bot_id=uuid.uuid4(), key="other")]

        greeted = await self._welcome(
            {"slack": [slack, _bot("slack", active=False)], "teams": [teams]},
            adapters,
            shared=shared,
        )

        assert greeted == 2
        args = adapters["slack"].welcome.await_args
        assert args.args[1] == "ada@acme.com"
        assert args.args[2].startswith("Willkommen bei Acme! Ich bin slack bot")
        # Teams looks people up only in the conversations its own bot is in.
        assert adapters["teams"].welcome.await_args.kwargs["places"] == ["k1"]

    async def test_a_turkish_member_receives_the_localized_greeting_and_console_link(self):
        adapters = {"slack": MagicMock(welcome=AsyncMock(return_value=True))}
        greeted = await self._welcome(
            {"slack": [_bot("slack")]},
            adapters,
            user=SimpleNamespace(email="ada@acme.com", locale="tr", is_active=True),
        )
        assert greeted == 1
        said = adapters["slack"].welcome.await_args.args[2]
        assert said.startswith("Acme kuruluşuna hoş geldiniz! Ben slack bot")
        assert "konsolu açabilirsiniz: http" in said

    @pytest.mark.parametrize(
        ("locale", "opening", "console_link"),
        [
            ("nl", "Welkom bij Acme! Ik ben slack bot", "open de console: http"),
            ("pt", "Bem-vindo à Acme! Sou slack bot", "abra o console: http"),
        ],
    )
    async def test_new_console_languages_follow_the_member_into_chat_apps(
        self, locale: str, opening: str, console_link: str
    ) -> None:
        adapters = {"slack": MagicMock(welcome=AsyncMock(return_value=True))}
        greeted = await self._welcome(
            {"slack": [_bot("slack")]},
            adapters,
            user=SimpleNamespace(email="ada@acme.com", locale=locale, is_active=True),
        )
        assert greeted == 1
        said = adapters["slack"].welcome.await_args.args[2]
        assert said.startswith(opening)
        assert console_link in said

    async def test_nobody_is_greeted_where_the_organization_has_not_turned_it_on(self):
        adapters = {"slack": MagicMock(welcome=AsyncMock(return_value=True))}

        assert await self._welcome({"slack": [_bot("slack")]}, adapters, enabled=False) == 0
        adapters["slack"].welcome.assert_not_awaited()

    async def test_somebody_removed_before_the_greeting_went_out_is_not_greeted(self):
        """Codex on #2324: the greeting is queued when they join and sent later."""
        adapters = {"slack": MagicMock(welcome=AsyncMock(return_value=True))}

        assert await self._welcome({"slack": [_bot("slack")]}, adapters, member=False) == 0
        adapters["slack"].welcome.assert_not_awaited()

    async def test_the_organizations_own_words_are_said_with_only_its_names_filled_in(self):
        """An administrator's text is not a format string: a stray brace in it, or
        a placeholder reaching for an attribute, is said as written."""
        adapters = {"slack": MagicMock(welcome=AsyncMock(return_value=True))}

        await self._welcome(
            {"slack": [_bot("slack")]},
            adapters,
            words="Hi from {bot} at {organization} {braces} {bot.__class__}: {url}",
        )

        said = adapters["slack"].welcome.await_args.args[2]
        assert said.startswith("Hi from slack bot at Acme {braces} {bot.__class__}: http")

    async def test_one_platform_failing_does_not_cost_the_others_their_greeting(self):
        adapters = {
            "slack": MagicMock(welcome=AsyncMock(side_effect=httpx.ConnectError("down"))),
            "mattermost": MagicMock(welcome=AsyncMock(return_value=True)),
        }

        greeted = await self._welcome(
            {"slack": [_bot("slack")], "mattermost": [_bot("mattermost")]}, adapters
        )

        assert greeted == 1

    async def test_nobody_is_greeted_without_bots_an_account_or_an_organization(self):
        assert await self._welcome({}, {}) == 0
        assert (
            await self._welcome(
                {"slack": [_bot("slack")]},
                {"slack": MagicMock(welcome=AsyncMock(return_value=True))},
                user=SimpleNamespace(email="x@acme.com", locale=None, is_active=False),
            )
            == 0
        )

    async def test_the_process_adapter_is_used_and_a_borrowed_one_is_closed(self):
        registered = MagicMock()
        with patch(f"{WELCOME}.get_adapter", return_value=registered):
            async with _welcome._adapter("slack") as adapter:
                assert adapter is registered

        closes = AsyncMock()
        with (
            patch(f"{WELCOME}.get_adapter", side_effect=KeyError("slack")),
            patch("app.services.channels.slack.SlackAdapter.aclose", new=closes),
        ):
            async with _welcome._adapter("slack") as adapter:
                assert adapter.platform == "slack"
        closes.assert_awaited_once()

        mattermost_close = AsyncMock()
        with (
            patch(f"{WELCOME}.get_adapter", side_effect=KeyError("mattermost")),
            patch(
                "app.services.channels.mattermost.MattermostAdapter.aclose", new=mattermost_close
            ),
        ):
            async with _welcome._adapter("mattermost") as adapter:
                assert adapter.platform == "mattermost"
        mattermost_close.assert_awaited_once()

        with (
            patch(f"{WELCOME}.get_adapter", side_effect=KeyError("teams")),
            patch("app.services.channels.teams.teams_adapter", return_value="teams-adapter"),
        ):
            async with _welcome._adapter("teams") as adapter:
                assert adapter == "teams-adapter"

    def test_every_greeting_names_the_organization_the_bot_and_the_console(self):
        for text in _welcome.GREETING.values():
            filled = text.format(organization="O", bot="B", url="U")
            assert "O" in filled and "B" in filled and "U" in filled


def test_suggestion_kinds_match_what_the_look_proposes():
    assert {kind.value for kind in SuggestionKind} == {
        "routine",
        "agent",
        "profile",
        "role_pack",
        "finding",
        "personal",
    }


@pytest.mark.parametrize("settlement_fails", [False, True])
async def test_cancellation_settles_a_paid_response_even_if_shutdown_cancels_twice(
    settlement_fails: bool,
) -> None:
    from pydantic_ai.toolsets import FunctionToolset

    entered, settling, release = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def read_account() -> str:
        entered.set()
        await asyncio.Event().wait()
        return "unreachable"

    async def finish(*args: object, **kwargs: object) -> None:
        settling.set()
        await release.wait()
        if settlement_fails:
            raise OSError("database unavailable")

    get_slug, limits, version, profiles, create, stored = TestThinking._patches(TestModel())
    session = _session()
    with get_slug, limits, version, profiles, create as made, stored as finished:
        finished.side_effect = finish
        task = asyncio.create_task(
            ProactiveThinker(session).think(
                _ctx(),
                feature="watches",
                output_type=str,
                instructions="Read.",
                prompt="Read.",
                toolsets=[FunctionToolset([read_account])],
            )
        )
        try:
            await asyncio.wait_for(entered.wait(), 2)
            run_id = made.return_value.id
            assert any(t.get_name() == f"run-heartbeat:{run_id}" for t in asyncio.all_tasks())
            task.cancel()
            await asyncio.wait_for(settling.wait(), 2)
            task.cancel()
            await asyncio.sleep(0)
            assert not task.done()
            release.set()
            with pytest.raises(asyncio.CancelledError):
                await task
        finally:
            release.set()
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    recorded = finished.await_args.kwargs
    assert recorded["status"] == RunStatus.CANCELLED.value
    assert recorded["input_tokens"] > 0 and recorded["output_tokens"] > 0
    assert recorded["cost_is_partial"] is True
    assert session.commit.await_count == (1 if settlement_fails else 2)
    assert not any(t.get_name() == f"run-heartbeat:{run_id}" for t in asyncio.all_tasks())


async def test_proactive_spend_uses_each_response_model_not_the_profile_name() -> None:
    from pydantic_ai.usage import RequestUsage

    def answer(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        return ModelResponse(
            parts=[TextPart("done")],
            model_name="gpt-4.1-mini",
            usage=RequestUsage(input_tokens=100, output_tokens=5),
        )

    get_slug, limits, version, profiles, create, stored = TestThinking._patches(
        FunctionModel(answer, model_name="gpt-4.1-mini")
    )
    with get_slug, limits, version, profiles, create, stored as finished:
        assert (
            await ProactiveThinker(_session()).think(
                _ctx(), feature="nightly", output_type=str, instructions="Read.", prompt="Read."
            )
            == "done"
        )
    assert finished.await_args.kwargs["cost_usd"] > 0
    assert finished.await_args.kwargs["cost_is_partial"] is False


@pytest.mark.parametrize("provider_fails", [False, True])
async def test_terminal_persistence_errors_surface_without_masking_a_provider_bug(
    provider_fails: bool,
) -> None:
    def answer(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        if provider_fails:
            raise RuntimeError("provider bug")
        return ModelResponse(parts=[TextPart("done")])

    get_slug, limits, version, profiles, create, stored = TestThinking._patches(
        FunctionModel(answer)
    )
    with get_slug, limits, version, profiles, create, stored as finished:
        finished.side_effect = OSError("database unavailable")
        with pytest.raises(
            RuntimeError if provider_fails else OSError,
            match="provider bug" if provider_fails else "database unavailable",
        ):
            await ProactiveThinker(_session()).think(
                _ctx(), feature="nightly", output_type=str, instructions="Read.", prompt="Read."
            )
    assert (
        finished.await_args.kwargs["status"]
        == (RunStatus.FAILED if provider_fails else RunStatus.COMPLETED).value
    )


def _role_profile(
    *, enabled: bool = True, model: uuid.UUID | None = MODEL, budget: str | None = None
) -> MagicMock:
    return MagicMock(
        enabled=enabled,
        model_profile_id=model,
        monthly_budget_usd=None if budget is None else Decimal(budget),
    )


class TestMemoryMaintenanceAllowance:
    """The role answers to its own profile and budget, never to a person's limit."""

    @pytest.mark.parametrize(
        ("organization", "profile", "org_spent", "role_spent", "allowed"),
        [
            (None, _role_profile(), "0", "0", False),
            (_organization(), None, "0", "0", False),
            (_organization(), _role_profile(enabled=False), "0", "0", False),
            (_organization(), _role_profile(model=None), "0", "0", False),
            (_organization(cap="10"), _role_profile(), "10", "0", False),
            (_organization(), _role_profile(budget="2"), "0", "2", False),
            (_organization(cap="10"), _role_profile(budget="2"), "9", "1.99", True),
            (_organization(), _role_profile(), "0", "500", True),
        ],
        ids=[
            "no-organization",
            "never-provisioned",
            "switched-off",
            "no-model-chosen",
            "organization-cap-reached",
            "role-budget-reached",
            "inside-both",
            "no-budget-of-its-own",
        ],
    )
    async def test_it_runs_only_on_a_chosen_model_inside_both_limits(
        self, organization, profile, org_spent, role_spent, allowed
    ):
        with (
            patch(
                f"{THINKER}.organization_repo.get_by_id", new=AsyncMock(return_value=organization)
            ),
            patch(f"{THINKER}.system_agent_repo.get", new=AsyncMock(return_value=profile)),
            patch(
                f"{THINKER}.organization_spend_since",
                new=AsyncMock(return_value=Decimal(org_spent)),
            ),
            patch(
                f"{THINKER}.agent_run_repo.role_spend_since",
                new=AsyncMock(return_value=Decimal(role_spent)),
            ) as spent,
            patch(f"{THINKER}.agent_run_repo.proactive_spend_since", new=AsyncMock()) as personal,
        ):
            allowance = await ProactiveThinker(MagicMock()).allowance(_ctx(), "maintenance")

        assert allowance == (profile.model_profile_id if allowed else None)
        assert not personal.await_count, "a person's proactivity limit is not this role's"
        if profile is not None and profile.monthly_budget_usd is not None and organization:
            assert spent.await_args.kwargs["role"] == "memory_maintenance"

    async def test_its_runs_are_attributed_to_the_role(self):
        get_slug, limits, version, profiles, create, finish = TestThinking._patches(TestModel())
        source = _agent()
        db = _session()
        with (
            get_slug as starter,
            patch.object(
                _thinker.agent_repo, "get", new=AsyncMock(return_value=source)
            ) as originating,
            limits,
            version,
            profiles,
            create as create_run,
            finish,
            patch.object(_thinker.run_manifest_repo, "record", new=AsyncMock()),
        ):
            await ProactiveThinker(db).think(
                _ctx(),
                feature="maintenance",
                source_agent_id=source.id,
                output_type=NightlyReading,
                instructions="Read.",
                prompt="{}",
            )

        assert create_run.await_args.kwargs["system_role"] == "memory_maintenance"
        assert create_run.await_args.kwargs["agent_id"] == source.id
        starter.assert_not_awaited()
        originating.assert_awaited_once_with(db, source.id, organization_id=ORG)


@pytest.mark.parametrize(
    "locale, heading, more",
    [
        ("tr", "Watch'larınızdan 7 yeni bulgu:", "…ve 2 bulgu daha."),
        ("uk", "Нові результати ваших спостережень (7):", "…і ще 2."),  # noqa: RUF001 - Ukrainian Cyrillic
        ("zh-hans", "你的监视有 7 条新发现：", "…还有 2 条。"),  # noqa: RUF001 - Chinese full-width punctuation
        ("zh-hant", "你的監視有 7 條新發現：", "…還有 2 條。"),  # noqa: RUF001 - Chinese full-width punctuation
        ("it", "Novità dai tuoi monitoraggi (7):", "…e altre 2."),
        ("ro", "Noutăți din monitorizările tale (7):", "…și încă 2."),
    ],
)
def test_localized_briefing_keeps_the_count_and_console_link(
    locale: str, heading: str, more: str
) -> None:
    from app.services.proactive._briefing import _message

    titles = [f"Finding {index}" for index in range(7)]
    message = _message(locale, titles, "https://console.example/inbox")
    assert message.startswith(heading)
    assert more in message
    assert "https://console.example/inbox" in message
    assert "Finding 4" in message and "Finding 5" not in message
