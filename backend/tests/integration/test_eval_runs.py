"""Eval runs end to end against Postgres, with the model replaced by a scripted answer.

The runner's own behaviour - isolation, budgets before each request, version
attribution - is covered where it lives. What only a database shows is here:

- a 20-case run of a draft is twenty eval runs, none attributed to a version;
- a run past the budget is refused before anything is written or called, and
  a cancelled run or one that ran out of budget starts no further case;
- a case that passed on v6 and fails on v7 is a regression, confirmed by
  reruns, and one flip is reported as too small a sample to be a verdict;
- a baseline in the same run is reused when everything matches;
- one run over two models reports each;
- nothing crosses organizations, and access is the dataset's and the agent's.
"""

import asyncio
import contextlib
import uuid
from collections.abc import AsyncIterator, Callable, Iterable
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from functools import partial
from threading import Event, Timer
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from pydantic_ai.exceptions import ModelAPIError, ModelHTTPError, UsageLimitExceeded
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities.skills import SkillBody
from app.agents.isolation import ToolRecording
from app.agents.spec import AgentSpec
from app.core.exceptions import (
    AuthorizationError,
    BadRequestError,
    ConcurrentChangeError,
    NotFoundError,
    NothingToScoreError,
    PaymentRequiredError,
)
from app.core.permissions import ROLE_PERMS, OrgRoleName, Perm, Scope
from app.db.models.agent import Agent, AgentVersion
from app.db.models.agent_run import AgentRun, RunStatus, RunSurface
from app.db.models.api_key import ApiKey
from app.db.models.case_score import CaseScore
from app.db.models.context import ContextFile
from app.db.models.conversation import Conversation, Message
from app.db.models.conversation_member import ConversationMember
from app.db.models.credential import ModelProfile
from app.db.models.dataset import Dataset, DatasetCase
from app.db.models.eval_run import EvalRun, EvalRunArm, EvalRunCase, EvalRunPurpose, EvalRunStatus
from app.db.models.improvement import ImprovementVerdict
from app.db.models.intercepted_tool_call import InterceptedToolCall
from app.db.models.notification import Notification
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.resource_grant import GrantLevel, ResourceGrant
from app.db.models.run_manifest import RunManifest
from app.db.models.skill import Skill
from app.db.models.skill_check import SkillCheck, SkillCheckAgent
from app.db.models.skill_version import SkillVersion
from app.db.models.user import User
from app.repositories import (
    agent_run_repo,
    authoring_repo,
    eval_run_repo,
    run_manifest_repo,
    skill_check_repo,
    skill_improvement_repo,
)
from app.schemas.agent_environment import EnvironmentCreate
from app.schemas.api_key import ApiKeyCreate
from app.schemas.dataset import DatasetCaseCreate, DatasetCaseUpdate, DatasetCreate
from app.schemas.eval_run import (
    EvalComparisonRead,
    EvalRunRead,
    EvalRunRequest,
    KnowledgeCheckRecord,
    ProposalCheckRecord,
)
from app.schemas.room import RoomCreate
from app.schemas.scoring import CaseVerdict, RescoreRequest
from app.services.agent_environment import AgentEnvironmentService
from app.services.agent_registry import (
    AgentRegistryService,
    PublishedCandidate,
    UnpublishedCandidate,
)
from app.services.agent_runner import AgentRunnerService
from app.services.api_key import KEY_GONE, ApiKeyService
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.dataset import DatasetService
from app.services.eval_run import EvalRunService
from app.services.eval_run_worker import EvalRunWorker
from app.services.improvement_pipeline import ImprovementPipelineService
from app.services.improvement_states import judge
from app.services.model_profile import ModelProfileService
from app.services.room import RoomService
from app.services.scorers import JUDGE_PROMPT_VERSION
from app.services.scoring import ScoringService
from app.services.skill_check import SkillCheckService
from app.services.skill_improvement import SkillImprovementService
from app.services.transcript import RecordedToolCall
from tests.integration.test_skill_bindings import _skill as _a_skill

pytestmark = pytest.mark.anyio

_PASS = "You have 30 days to return it."
_FAIL = "You have 90 days."


async def _user(db: AsyncSession) -> User:
    user = User(
        id=uuid.uuid4(),
        email=f"{uuid.uuid4().hex}@example.com",
        hashed_password="x",
        is_active=True,
    )
    db.add(user)
    await db.flush()
    return user


async def _owner(db: AsyncSession) -> Principal:
    user = await _user(db)
    org = Organization(
        id=uuid.uuid4(),
        name="Acme",
        slug=f"acme-{uuid.uuid4().hex[:8]}",
        created_by_user_id=user.id,
    )
    db.add(org)
    await db.flush()
    db.add(
        OrganizationMember(id=uuid.uuid4(), organization_id=org.id, user_id=user.id, role="owner")
    )
    await db.flush()
    return Principal(
        user_id=user.id,
        organization_id=org.id,
        active_member_role=OrgRoleName.OWNER.value,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


async def _member(db: AsyncSession, ctx: Principal, role: OrgRoleName) -> Principal:
    user = await _user(db)
    db.add(
        OrganizationMember(
            id=uuid.uuid4(), organization_id=ctx.organization_id, user_id=user.id, role=role.value
        )
    )
    await db.flush()
    return Principal(
        user_id=user.id,
        organization_id=ctx.organization_id,
        active_member_role=role.value,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


async def _agent(db: AsyncSession, ctx: Principal) -> tuple[Agent, dict[int, AgentVersion]]:
    """An agent published twice - v6 and v7 - visible to the organization."""
    agent = Agent(
        id=uuid.uuid4(),
        organization_id=ctx.organization_id,
        owner_user_id=ctx.user_id,
        visibility="org",
        slug=f"clerk-{uuid.uuid4().hex[:8]}",
        name="Clerk",
        status="published",
        draft_spec={"name": "Clerk", "instructions": "Being edited"},
    )
    db.add(agent)
    await db.flush()
    versions = {}
    for number in (6, 7):
        versions[number] = AgentVersion(
            id=uuid.uuid4(),
            agent_id=agent.id,
            organization_id=ctx.organization_id,
            version=number,
            spec={"name": "Clerk", "instructions": f"v{number}"},
        )
        db.add(versions[number])
    await db.flush()
    agent.current_version_id = versions[7].id
    await db.flush()
    return agent, versions


async def _dataset(db: AsyncSession, ctx: Principal, *, cases: int) -> Dataset:
    service = DatasetService(db)
    dataset = await service.create(ctx, DatasetCreate(name=f"refunds-{uuid.uuid4().hex[:6]}"))
    for index in range(cases):
        await service.add_case(
            ctx,
            dataset.id,
            DatasetCaseCreate(
                input=f"Question {index}",
                checks=[{"type": "contains", "value": "30 days"}],
                tags=["refunds"] if index % 2 == 0 else [],
            ),
        )
    stored = await db.get(Dataset, dataset.id)
    assert stored is not None
    return stored


async def _profile(db: AsyncSession, ctx: Principal, label: str) -> ModelProfile:
    profile = ModelProfile(
        organization_id=ctx.organization_id, label=label, provider="openai", model=label
    )
    db.add(profile)
    await db.flush()
    return profile


class Model:
    """Stands in for the runner: answers from a script, and writes the run row a real run would.

    `answer(prompt, call)` decides the text; `status(call)` the run's ending;
    `before(call)` runs first, as a person acting mid-run would;
    `fails_once_started(call)` raises after the run's row exists, as a provider's
    failure does; `manifest` records what the model was handed, as a real run does.
    `before(call)` runs first, as a person acting mid-run would. `breaks` is a
    question only `on` (a version number) answers wrong, so a baseline asked it
    again in the same run passes as it did before. `cost(prompt)` is what a run
    spent, a cent unless the test says otherwise.
    """

    def __init__(
        self,
        db: AsyncSession,
        *,
        answer: Any = lambda prompt, call: _PASS,
        status: Any = lambda call: "completed",
        before: Any = None,
        tools: Any = lambda call: [],
        raises: Any = lambda call: None,
        fails_once_started: Any = lambda call: None,
        manifest: bool = False,
        error: str | None = None,
        breaks: str | None = None,
        on: int = 7,
        cost: Callable[[str], Decimal] = lambda prompt: Decimal("0.01"),
    ) -> None:
        self.db = db
        self.cost = cost
        self.answer = answer
        self.breaks = breaks
        self.on = on
        self.status = status
        self.before = before
        self.tools = tools
        self.raises = raises
        self.fails_once_started = fails_once_started
        self.manifest = manifest
        self.error = error
        self.calls: list[dict[str, Any]] = []

    async def execute(self, runner: AgentRunnerService, ctx: Principal, agent_id, prompt, **kw):
        call = len(self.calls)
        self.calls.append({"prompt": prompt, "ctx": ctx, **kw})
        if self.before is not None:
            await self.before(call)
        failure = self.raises(call)
        if failure is not None:
            raise failure
        candidate = kw["candidate"]
        started = datetime.now(UTC)
        run = AgentRun(
            organization_id=ctx.organization_id,
            agent_id=agent_id,
            agent_version_id=(
                candidate.version_id if isinstance(candidate, PublishedCandidate) else None
            ),
            user_id=ctx.user_id,
            surface=kw["surface"].value,
            status=self.status(call),
            error=self.error,
            model_label="gpt-test",
            cost_usd=self.cost(prompt),
            input_tokens=100,
            output_tokens=20,
            started_at=started,
            # A run that did not complete may never have recorded its end.
            ended_at=started + timedelta(milliseconds=500)
            if self.status(call) == "completed"
            else None,
        )
        self.db.add(run)
        await self.db.flush()
        if self.manifest:
            self.db.add(
                RunManifest(
                    run_id=run.id,
                    organization_id=ctx.organization_id,
                    payload={"instructions": "Answer briefly.", "messages": [{"content": prompt}]},
                )
            )
            await self.db.flush()
        if kw.get("started") is not None:
            await kw["started"](run)
        late = self.fails_once_started(call)
        if late is not None:
            raise late
        for index, (tool, args, held) in enumerate(self.tools(call)):
            kw["tool_calls"].append(
                RecordedToolCall(tool_call_id=f"call-{index}", tool_name=tool, args=args)
            )
            if held:
                self.db.add(
                    InterceptedToolCall(
                        organization_id=ctx.organization_id,
                        run_id=run.id,
                        agent_id=agent_id,
                        sequence=index,
                        tool_call_id=f"call-{index}",
                        tool_name=tool,
                        tool_id=f"tool:{tool}",
                        args=args,
                        outcome="blocked",
                        reason="writes",
                    )
                )
        await self.db.flush()
        if self.breaks is not None:
            version = (
                await self.db.get(AgentVersion, candidate.version_id)
                if isinstance(candidate, PublishedCandidate)
                else None
            )
            broken = prompt == self.breaks and (version is None or version.version == self.on)
            return (_FAIL if broken else _PASS), run
        return self.answer(prompt, call), run


def _sessions(db: AsyncSession):
    @asynccontextmanager
    async def session() -> AsyncIterator[AsyncSession]:
        yield db

    return session


@pytest.fixture(autouse=True)
def _environment():
    """No real model, no dispatch, one drainer - the session is shared, so serial."""

    def dropped(_db, coro, *, name):
        coro.close()

    with (
        patch("app.services.notifications.spawn_after_commit", side_effect=dropped),
        patch.object(
            ModelProfileService,
            "resolve",
            new=AsyncMock(
                return_value=SimpleNamespace(
                    label="gpt-test",
                    model="gpt-test",
                    provider="openai",
                    credential=SimpleNamespace(
                        custom_pricing=None, exchange_rates={"USD": Decimal(1)}
                    ),
                )
            ),
        ),
        patch.object(AgentRegistryService, "validate_spec", new=AsyncMock()),
        patch("app.services.eval_run_worker.settings.EVAL_RUN_CONCURRENCY", 1),
        patch("app.services.eval_run.settings.EVAL_FALLBACK_CASE_COST_USD", Decimal("0.05")),
    ):
        yield


async def _run_to_end(db: AsyncSession, model: Model, run_id, ctx: Principal) -> None:
    async def execute(runner, *args, **kwargs):
        return await model.execute(runner, *args, **kwargs)

    with patch.object(AgentRunnerService, "execute", new=execute):
        await EvalRunWorker(
            run_id, ctx.organization_id, sessions=_sessions(db), sleep=AsyncMock()
        ).run()


async def test_a_draft_run_is_twenty_eval_runs_none_attributed_to_a_version(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=20)
    service = EvalRunService(db)
    model = Model(db)

    started = await service.start(
        ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, candidate="draft")
    )
    await _run_to_end(db, model, started.id, ctx)

    assert len(model.calls) == 20
    assert all(isinstance(call["candidate"], UnpublishedCandidate) for call in model.calls)
    assert {call["surface"] for call in model.calls} == {RunSurface.EVAL}
    runs = (await db.execute(select(AgentRun).where(AgentRun.agent_id == agent.id))).scalars().all()
    assert len(runs) == 20
    assert {run.surface for run in runs} == {"eval"}
    assert {run.agent_version_id for run in runs} == {None}

    read = await service.get(ctx, started.id)
    assert read.status == "completed"
    assert (read.attempts_done, read.attempts_total) == (20, 20)
    summary = read.arms[0].summary
    assert (summary.passed, summary.pass_rate) == (20, 1.0)
    assert summary.cost_usd == Decimal("0.20")
    assert set(read.arms[0].by_tag) == {"refunds"}
    assert read.arms[0].source == "draft"


@pytest.mark.security
async def test_a_run_dearer_than_its_quote_is_refused_and_one_within_it_starts(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=20)
    service = EvalRunService(db)
    estimate = await service.estimate(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    # A quote that leaves out the reruns is below what the run may spend.
    assert estimate.rerun_ceiling_usd > 0
    assert estimate.at_most_usd == estimate.total_usd + estimate.rerun_ceiling_usd

    with pytest.raises(ConcurrentChangeError):
        await service.start(
            ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, quoted_usd=estimate.total_usd)
        )
    assert await db.scalar(select(func.count()).select_from(EvalRun)) == 0

    started = await service.start(
        ctx,
        agent.id,
        EvalRunRequest(
            dataset_id=dataset.id,
            dataset_version=estimate.dataset_version,
            quoted_usd=estimate.at_most_usd,
        ),
    )
    assert started.status == "queued"


@pytest.mark.security
async def test_a_run_past_the_budget_is_refused_before_anything_is_written(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=20)
    org = await db.get(Organization, ctx.organization_id)
    assert org is not None
    org.monthly_budget_usd = Decimal("0.50")
    await db.flush()
    service = EvalRunService(db)
    request = EvalRunRequest(dataset_id=dataset.id)

    estimate = await service.estimate(ctx, agent.id, request)
    with pytest.raises(PaymentRequiredError):
        await service.start(ctx, agent.id, request)

    assert estimate.total_usd == Decimal("1.00")
    assert estimate.arms[0].basis == "fallback"
    assert not estimate.affordable
    assert estimate.rerun_ceiling_usd == Decimal("2.00")
    assert estimate.org_after_usd == Decimal("-2.50")
    assert await db.scalar(select(func.count()).select_from(EvalRun)) == 0


async def test_the_estimate_counts_the_cases_nothing_would_grade(db) -> None:
    """A reference answer with nothing comparing answers with it grades nothing."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)
    await DatasetService(db).add_case(
        ctx,
        dataset.id,
        DatasetCaseCreate(input="Name one primary colour.", reference_answer="Red."),
    )
    service = EvalRunService(db)

    estimate = await service.estimate(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))

    assert (estimate.cases, estimate.ungraded_cases) == (3, 1)


async def test_a_run_on_an_older_version_asks_exactly_what_it_held(db) -> None:
    """Edits after a version leave what a run started on it is asked unchanged."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=3)
    datasets = DatasetService(db)
    held = (await datasets.list_cases(ctx, dataset.id)).items
    await datasets.update_case(
        ctx, dataset.id, held[0].case_id, DatasetCaseUpdate(input="Question 0, reworded")
    )
    await datasets.remove_case(ctx, dataset.id, held[1].case_id)

    started = await EvalRunService(db).start(
        ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, dataset_version=3)
    )

    asked = (
        (
            await db.execute(
                select(EvalRunCase.case_revision_id)
                .where(EvalRunCase.eval_run_id == started.id)
                .order_by(EvalRunCase.position)
            )
        )
        .scalars()
        .all()
    )
    assert asked == [case.id for case in held]


async def test_a_cancelled_run_starts_no_further_case(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=6)
    service = EvalRunService(db)
    started = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))

    async def cancel_on_the_second(call: int) -> None:
        if call == 1:
            await service.cancel(ctx, started.id)

    model = Model(db, before=cancel_on_the_second)
    await _run_to_end(db, model, started.id, ctx)

    read = await service.get(ctx, started.id)
    assert len(model.calls) == 2
    assert read.status == "cancelled"
    # The case that was already running when the person cancelled finished.
    assert (read.attempts_done, read.attempts_total) == (2, 6)


@pytest.mark.security
async def test_a_case_that_runs_out_of_budget_stops_the_run(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=5)
    service = EvalRunService(db)
    started = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))

    model = Model(db, status=lambda call: "budget_exceeded" if call == 2 else "completed")
    await _run_to_end(db, model, started.id, ctx)

    read = await service.get(ctx, started.id)
    assert len(model.calls) == 3
    assert read.status == "budget_exceeded"
    # Running out of budget is no fault of the agent's answer.
    states = [case.attempts[0].state for case in (await service.cases(ctx, started.id)).items]
    assert states[2] == "incomplete"
    # The cases left unanswered still count, so progress reads 3 of 5.
    assert (read.attempts_done, read.attempts_total) == (3, 5)


async def _quoted(
    db: AsyncSession, ctx: Principal, agent: Agent, request: EvalRunRequest
) -> tuple[EvalRunRead, Decimal]:
    """A run started at the price its estimate asked a person to accept."""
    service = EvalRunService(db)
    estimate = await service.estimate(ctx, agent.id, request)
    started = await service.start(
        ctx,
        agent.id,
        request.model_copy(
            update={
                "dataset_version": estimate.dataset_version,
                "quoted_usd": estimate.at_most_usd,
            }
        ),
    )
    return started, estimate.at_most_usd


@pytest.mark.security
async def test_a_run_starts_no_answer_that_would_take_it_past_its_accepted_price(db) -> None:
    """An answer dearer than its share finishes; the next one is not started."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=6)
    started, quoted = await _quoted(db, ctx, agent, EvalRunRequest(dataset_id=dataset.id))
    # $0.05 a case, six first answers and two reruns of each at most.
    assert quoted == Decimal("0.90")
    dear = Decimal("1.00")

    model = Model(db, cost=lambda prompt: dear if prompt == "Question 1" else Decimal("0.01"))
    await _run_to_end(db, model, started.id, ctx)

    service = EvalRunService(db)
    read = await service.get(ctx, started.id)
    assert [call["prompt"] for call in model.calls] == ["Question 0", "Question 1"]
    assert read.status == "budget_exceeded"
    assert read.error is not None
    assert "price accepted for this run ($0.90)" in read.error
    assert "budget" not in read.error
    # What it spent passed the price only by the answer that was under way.
    assert read.cost_usd == Decimal("1.01")
    assert read.cost_usd <= quoted + dear
    assert (read.attempts_done, read.attempts_total) == (2, 6)
    run = await db.get(EvalRun, started.id)
    assert run is not None and run.quoted_usd == quoted
    # The dear answer was graded with checks, which cost nothing.
    states = [case.attempts[0].state for case in (await service.cases(ctx, started.id)).items]
    assert states[:2] == ["passed", "passed"]

    notices = list(await db.scalars(select(Notification)))
    assert [notice.event_type for notice in notices] == ["eval_run_finished"]
    assert notices[0].summary == "Your test stopped at the price you accepted."
    assert notices[0].render_context["status"] == "budget_exceeded"
    assert notices[0].render_context["reason"] == "quote"


async def test_a_run_started_without_a_price_answers_every_case_whatever_they_cost(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=6)
    service = EvalRunService(db)
    started = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))

    model = Model(
        db, cost=lambda prompt: Decimal("1.00") if prompt == "Question 1" else Decimal("0.01")
    )
    await _run_to_end(db, model, started.id, ctx)

    read = await service.get(ctx, started.id)
    assert len(model.calls) == 6
    assert (read.status, read.error) == ("completed", None)
    run = await db.get(EvalRun, started.id)
    assert run is not None and run.quoted_usd is None


async def _judged(db: AsyncSession, ctx: Principal, *, cases: int) -> Dataset:
    await _assist(db, ctx, on=True)
    dataset = await _dataset(db, ctx, cases=cases)
    dataset.scoring = {
        "judge": {"enabled": True, "criteria": [{"name": "Tone", "description": "Polite"}]}
    }
    await db.flush()
    return dataset


def _ungraded(attempt: EvalRunCase | None) -> None:
    """An answer kept without the judge's grading, which would have passed the price."""
    assert attempt is not None
    assert (attempt.status, attempt.fault, attempt.case_score_id) == (
        "failed",
        "infrastructure",
        None,
    )
    assert attempt.answer == _PASS
    assert attempt.error == (
        "Not graded: the next grading would take the run past its accepted price."
    )


@pytest.mark.security
@pytest.mark.parametrize(
    "dear",
    [
        Decimal("1.30"),
        # Leaves the run under its price, but not by the judge's five cents.
        Decimal("1.16"),
    ],
)
async def test_a_judge_does_not_grade_an_answer_when_grading_would_pass_the_price(
    db, dear: Decimal
) -> None:
    """The answer is kept ungraded, and nothing else starts."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _judged(db, ctx, cases=4)
    started, quoted = await _quoted(db, ctx, agent, EvalRunRequest(dataset_id=dataset.id))
    # Five cents an answer and five a grading: four of each, and two reruns of each at most.
    assert quoted == Decimal("1.20")
    run = await db.get(EvalRun, started.id)
    assert run is not None and run.grading_estimate_usd == Decimal("0.05")

    model = Model(db, cost=lambda prompt: dear if prompt == "Question 1" else Decimal("0.01"))
    graded = AsyncMock(wraps=ScoringService.score_case)

    async def score_case(service, *args, **kwargs):
        return await graded(service, *args, **kwargs)

    with patch.object(ScoringService, "score_case", new=score_case):
        await _run_to_end(db, model, started.id, ctx)

    read = await EvalRunService(db).get(ctx, started.id)
    asked = [call["prompt"] for call in model.calls if call["prompt"].startswith("Question")]
    assert asked == ["Question 0", "Question 1"]
    assert graded.await_count == 1
    assert read.status == "budget_exceeded"
    _ungraded(
        await db.scalar(
            select(EvalRunCase).where(
                EvalRunCase.eval_run_id == started.id, EvalRunCase.position == 1
            )
        )
    )
    assert read.cost_usd <= quoted + dear


@pytest.mark.security
async def test_a_grading_counts_an_answer_that_ended_beside_it(db) -> None:
    """Another drainer's answer that ended dear while this one ran has not written what
    it spent yet; its run has, and the judge is not started past the price."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _judged(db, ctx, cases=2)
    started, quoted = await _quoted(db, ctx, agent, EvalRunRequest(dataset_id=dataset.id))
    assert quoted == Decimal("0.60")
    beside = await db.scalar(
        select(EvalRunCase).where(EvalRunCase.eval_run_id == started.id, EvalRunCase.position == 1)
    )
    assert beside is not None
    now = datetime.now(UTC)
    answered = AgentRun(
        organization_id=ctx.organization_id,
        agent_id=agent.id,
        user_id=ctx.user_id,
        surface=RunSurface.EVAL.value,
        status="running",
        model_label="gpt-test",
        cost_usd=Decimal("0.01"),
        started_at=now,
    )
    db.add(answered)
    await db.flush()
    beside.status, beside.agent_run_id, beside.started_at = "running", answered.id, now
    await db.flush()

    async def ends_dear(call: int) -> None:
        answered.status, answered.cost_usd, answered.ended_at = "completed", quoted, now
        await db.flush()

    model = Model(db, before=ends_dear)
    graded = AsyncMock(wraps=ScoringService.score_case)

    async def score_case(service, *args, **kwargs):
        return await graded(service, *args, **kwargs)

    with patch.object(ScoringService, "score_case", new=score_case):
        await _run_to_end(db, model, started.id, ctx)

    assert graded.await_count == 0
    _ungraded(
        await db.scalar(
            select(EvalRunCase).where(
                EvalRunCase.eval_run_id == started.id, EvalRunCase.position == 0
            )
        )
    )
    run = await db.get(EvalRun, started.id)
    assert run is not None and run.status == "budget_exceeded"


@pytest.mark.security
async def test_a_retrieval_checks_candidate_answers_are_priced_with_their_searches(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=4)
    service = EvalRunService(db)
    v6 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, version=6))
    await _run_to_end(db, Model(db), v6.id, ctx)
    searching = ProposalCheckRecord(
        kind="context",
        base_version=None,
        suggestions=1,
        knowledge=KnowledgeCheckRecord(
            topic_id=uuid.uuid4(),
            draft_hash="x",
            mode="retrieval",
            supported=True,
            embedding_estimate_usd=Decimal("0.02"),
        ),
    )

    started = await service.start(
        ctx, agent.id, EvalRunRequest(dataset_id=dataset.id), proposal_check=searching
    )

    arms = await eval_run_repo.list_arms(db, [started.id], organization_id=ctx.organization_id)
    # A cent a case from v6, and the candidate's half a cent of the four searches.
    assert {arm.role: arm.answer_usd for arm in arms} == {
        "candidate": Decimal("0.015"),
        "baseline": Decimal("0.01"),
    }
    stored = await eval_run_repo.get(db, started.id, organization_id=ctx.organization_id)
    assert stored is not None and stored.proposal_check is not None
    # The baseline reuses v6's answers, so only the candidate has one to replace.
    assert ProposalCheckRecord.model_validate(stored.proposal_check).answer_estimates_usd == [
        Decimal("0.015"),
        Decimal(0),
    ]


@pytest.mark.security
@pytest.mark.parametrize(
    ("last", "asked", "status"),
    [
        # The last first answer leaves two cents, less than the flipped case's four reruns.
        (Decimal("0.15"), 4, "budget_exceeded"),
        (Decimal("0.01"), 8, "completed"),
    ],
)
async def test_a_run_queues_only_the_reruns_its_accepted_price_still_holds(
    db, last: Decimal, asked: int, status: str
) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=4)
    service = EvalRunService(db)
    v6 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, version=6))
    await _run_to_end(db, Model(db), v6.id, ctx)
    v7, quoted = await _quoted(db, ctx, agent, EvalRunRequest(dataset_id=dataset.id))
    # Priced from v6's cent a case: four first answers, and two reruns on each side at most.
    assert quoted == Decimal("0.20")
    priced = await eval_run_repo.list_arms(db, [v7.id], organization_id=ctx.organization_id)
    assert {arm.role: arm.answer_usd for arm in priced} == {
        "candidate": Decimal("0.01"),
        "baseline": Decimal("0.01"),
    }

    model = Model(
        db,
        breaks="Question 0",
        cost=lambda prompt: last if prompt == "Question 3" else Decimal("0.01"),
    )
    await _run_to_end(db, model, v7.id, ctx)

    read = await service.get(ctx, v7.id)
    assert (len(model.calls), read.status) == (asked, status)
    reruns = await db.scalar(
        select(func.count())
        .select_from(EvalRunCase)
        .where(EvalRunCase.eval_run_id == v7.id, EvalRunCase.attempt > 0)
    )
    assert reruns == asked - 4
    assert read.cost_usd <= quoted
    if status == "budget_exceeded":
        assert read.error is not None and "price accepted for this run" in read.error


@pytest.mark.security
async def test_an_answer_past_the_price_to_a_case_anonymised_meanwhile_is_not_kept(db) -> None:
    ctx = await _owner(db)
    await _assist(db, ctx, on=True)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    dataset.scoring = {
        "judge": {"enabled": True, "criteria": [{"name": "Tone", "description": "Polite"}]}
    }
    await db.flush()
    started, quoted = await _quoted(db, ctx, agent, EvalRunRequest(dataset_id=dataset.id))

    async def erase(call: int) -> None:
        await _anonymise(db, dataset, 1)

    model = Model(db, before=erase, cost=lambda prompt: quoted + Decimal("0.01"))
    await _run_to_end(db, model, started.id, ctx)

    [attempt] = await eval_run_repo.list_cases(db, started.id, organization_id=ctx.organization_id)
    assert attempt.status == "failed"
    assert (attempt.answer, attempt.calls, attempt.case_score_id) == (None, [], None)
    assert "anonymised" in (attempt.error or "")
    run = await db.get(EvalRun, started.id)
    assert run is not None and run.status == "budget_exceeded"


async def test_a_case_that_passed_on_v6_and_fails_on_v7_is_a_confirmed_regression(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=4)
    service = EvalRunService(db)

    v6 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, version=6))
    await _run_to_end(db, Model(db), v6.id, ctx)
    v7 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    model = Model(db, breaks="Question 0")
    await _run_to_end(db, model, v7.id, ctx)

    # Four answers, then the one flipped case twice more on each side.
    assert len(model.calls) == 8
    comparison = await service.compare(ctx, v7.id)
    assert comparison.baseline is not None and comparison.baseline.run_id == v6.id
    assert comparison.baseline.version_number == 6
    assert not comparison.paired
    assert comparison.regressions_confirmed == 1
    regression = next(case for case in comparison.cases if case.flip == "regression")
    assert regression.candidate_reruns == [False, False]
    assert regression.baseline_reruns == [True, True]
    assert regression.input == "Question 0"
    # A case that breaks every time makes it worse; one flip says nothing overall.
    assert (comparison.verdict, comparison.overall) == ("worse", None)
    assert comparison.compared == 4
    assert comparison.flips_by_tag["refunds"]["regression"] == 1

    failed = await service.cases(ctx, v7.id, outcome="failed")
    with pytest.raises(NotFoundError, match="Arm not found"):
        await service.cases(ctx, v7.id, arm_id=uuid.uuid4(), outcome="failed")
    assert [case.input for case in failed.items] == ["Question 0"]
    # The candidate's tries, then v6's: its first answer from its run, its reruns here.
    assert [attempt.attempt for attempt in failed.items[0].attempts] == [0, 1, 2, 0, 1, 2]


async def test_a_case_the_agent_crashes_on_where_it_passed_is_a_regression_naming_why(
    db,
) -> None:
    """A crash has no answer to grade, so it is not sent to review - it is shown with its error."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)
    service = EvalRunService(db)
    v6 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, version=6))
    await _run_to_end(db, Model(db), v6.id, ctx)
    v7 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    model = Model(db)
    v7_version = v7.arms[0].agent_version_id
    model.raises = lambda call: (
        RuntimeError("the lookup tool exploded")
        if model.calls[call]["prompt"] == "Question 0"
        and model.calls[call]["candidate"].version_id == v7_version
        else None
    )

    await _run_to_end(db, model, v7.id, ctx)

    comparison = await service.compare(ctx, v7.id)
    [regression] = [case for case in comparison.cases if case.flip == "regression"]
    assert (regression.confirmed, regression.candidate_reruns) == (True, [False, False])
    assert regression.candidate_error is not None
    assert "RuntimeError" in regression.candidate_error
    assert comparison.verdict == "worse"
    run = await db.get(EvalRun, v7.id)
    assert run is not None
    assert await service.review_worthy(ctx, run) == []


async def test_a_case_only_the_candidate_answered_still_counts_as_undecided(db) -> None:
    """The listing's verdict reads every case of the candidate, not only those it shares."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)
    service = EvalRunService(db)
    v6 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, version=6))
    await _run_to_end(db, Model(db), v6.id, ctx)
    await DatasetService(db).add_case(
        ctx,
        dataset.id,
        DatasetCaseCreate(input="Name one primary colour.", reference_answer="Red."),
    )
    v7 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    await _run_to_end(db, Model(db), v7.id, ctx)

    read = await service.get(ctx, v7.id)
    comparison = await service.compare(ctx, v7.id)

    assert comparison.compared == 2
    assert comparison.candidate_summary.ungraded == 0
    assert read.outcome is not None and read.outcome.candidate_undecided == 1


@pytest.mark.security
async def test_a_hidden_room_baseline_is_neither_suggested_nor_reused(db: AsyncSession) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    service = EvalRunService(db)
    rooms = RoomService(db)
    room = await rooms.create(ctx, RoomCreate(name="Cases", visibility="private"))
    previous = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, version=6))
    row = await db.get(EvalRun, previous.id)
    assert row is not None
    row.source_room_ids = [room.id]
    await db.flush()
    await _run_to_end(db, Model(db), previous.id, ctx)
    request = EvalRunRequest(dataset_id=dataset.id)
    compared = await service.start(ctx, agent.id, request)
    saved = await db.get(EvalRun, compared.id)
    assert saved is not None and saved.source_room_ids == [room.id]
    await rooms.leave(ctx, room.id)
    with pytest.raises(NotFoundError):
        await service.get(ctx, compared.id)
    estimate = await service.estimate(ctx, agent.id, request)
    assert estimate.missing_baseline_version == 6
    assert [arm.role for arm in estimate.arms] == ["candidate"]
    public = await service.start(ctx, agent.id, request)
    assert (await service.get(ctx, public.id)).id == public.id


@pytest.mark.security
async def test_draft_filters_keep_the_room_restriction(db: AsyncSession) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    service = EvalRunService(db)
    rooms = RoomService(db)
    room = await rooms.create(ctx, RoomCreate(name="Cases", visibility="private"))
    draft = await service.start(
        ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, candidate="draft")
    )
    row = await db.get(EvalRun, draft.id)
    assert row is not None
    row.source_room_ids = [room.id]
    await db.flush()
    assert (await service.list_for_agent(ctx, agent.id, draft="current")).total == 1
    await rooms.leave(ctx, room.id)
    assert (await service.list_for_agent(ctx, agent.id, draft="current")).total == 0
    agent.draft_spec = {**agent.draft_spec, "instructions": "Edited since"}
    await db.flush()
    assert (await service.list_for_agent(ctx, agent.id, draft="earlier")).total == 0


async def test_a_run_keeps_the_baseline_it_started_with_whatever_ran_since(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)
    service = EvalRunService(db)
    first_v6 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, version=6))
    await _run_to_end(db, Model(db), first_v6.id, ctx)
    v7 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    await _run_to_end(db, Model(db), v7.id, ctx)
    before = await service.compare(ctx, v7.id)

    later_v6 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, version=6))
    await _run_to_end(db, Model(db), later_v6.id, ctx)

    after = await service.compare(ctx, v7.id)
    assert before.baseline is not None and after.baseline is not None
    assert before.baseline.run_id == after.baseline.run_id == first_v6.id
    read = await service.get(ctx, v7.id)
    assert [arm.role for arm in read.arms] == ["candidate", "baseline"]
    assert read.arms[1].reused_from_arm_id is not None


async def test_an_earlier_run_that_served_a_proposed_skill_body_is_no_baseline(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)
    service = EvalRunService(db)
    proposed = await service.start(
        ctx,
        agent.id,
        EvalRunRequest(dataset_id=dataset.id, version=6),
        candidate_skills={
            uuid.uuid4(): SkillBody(description="Refunds", content="Nobody accepted this")
        },
    )
    await _run_to_end(db, Model(db), proposed.id, ctx)

    estimate = await service.estimate(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))

    assert estimate.missing_baseline_version == 6
    assert [arm.role for arm in estimate.arms] == ["candidate"]


async def test_a_case_edited_since_the_baseline_is_not_compared(db) -> None:
    """Tightening a check is a change of the case, not of the agent; a new tag is neither."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)
    service = EvalRunService(db)
    v6 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, version=6))
    await _run_to_end(db, Model(db), v6.id, ctx)
    ids = {case.input: case.case_id for case in (await service.cases(ctx, v6.id)).items}
    datasets = DatasetService(db)
    await datasets.update_case(
        ctx,
        dataset.id,
        ids["Question 0"],
        DatasetCaseUpdate(checks=[{"type": "contains", "value": "45 days"}]),
    )
    await datasets.update_case(
        ctx, dataset.id, ids["Question 1"], DatasetCaseUpdate(tags=["shipping"])
    )
    v7 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    model = Model(db)
    await _run_to_end(db, model, v7.id, ctx)

    comparison = await service.compare(ctx, v7.id)
    assert (comparison.changed, comparison.compared) == (1, 1)
    assert comparison.regressions_confirmed + comparison.regressions_unconfirmed == 0
    # A case that is not compared is not asked again.
    assert len(model.calls) == 2


async def test_a_run_measured_against_a_baseline_needs_a_rerun(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    service = EvalRunService(db)
    v6 = await service.start(
        ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, version=6, reruns=0)
    )
    await _run_to_end(db, Model(db), v6.id, ctx)

    with pytest.raises(BadRequestError) as refused:
        await service.estimate(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, reruns=0))
    assert refused.value.details["fields"][0]["field"] == "reruns"
    with pytest.raises(BadRequestError):
        await service.estimate(
            ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, paired_baseline=True, reruns=0)
        )


async def test_an_older_run_naming_an_earlier_one_confirms_none_of_its_flips(db) -> None:
    """A run written before the baseline was kept as an arm of it: its earlier run was
    never asked again, so nothing it shows is confirmed, and it says so."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)
    service = EvalRunService(db)
    v6 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, version=6))
    await _run_to_end(db, Model(db), v6.id, ctx)
    v7 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    await _run_to_end(db, Model(db, breaks="Question 0"), v7.id, ctx)
    # As the code before kept it: no baseline arm, the earlier run named on the run.
    await db.execute(
        delete(EvalRunArm).where(EvalRunArm.eval_run_id == v7.id, EvalRunArm.role == "baseline")
    )
    await db.execute(update(EvalRun).where(EvalRun.id == v7.id).values(baseline_run_id=v6.id))
    await db.flush()
    db.expire_all()

    comparison = await service.compare(ctx, v7.id)

    assert comparison.baseline is not None and comparison.baseline.run_id == v6.id
    assert comparison.baseline_rerun is False
    [regression] = [case for case in comparison.cases if case.flip == "regression"]
    assert (regression.confirmed, comparison.regressions_confirmed) == (False, 0)


async def test_a_baseline_whose_reruns_do_not_repeat_its_pass_confirms_nothing(db) -> None:
    """The provider moved between the two days, not the spec: the baseline fails too."""
    ctx = await _owner(db)
    agent, versions = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    service = EvalRunService(db)
    v6 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, version=6))
    await _run_to_end(db, Model(db), v6.id, ctx)
    v7 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    model = Model(db)
    model.answer = lambda prompt, call: (
        _FAIL
        if model.calls[call]["candidate"].version_id == versions[7].id
        or sum(1 for c in model.calls[: call + 1] if c["candidate"].version_id == versions[6].id)
        == 2
        else _PASS
    )

    await _run_to_end(db, model, v7.id, ctx)

    comparison = await service.compare(ctx, v7.id)
    [regression] = comparison.cases
    assert regression.baseline_reruns == [True, False]
    assert (regression.confirmed, comparison.verdict) == (False, "no_difference")


async def test_a_named_earlier_run_of_the_draft_stands_in_as_the_baseline(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    service = EvalRunService(db)
    draft = await service.start(
        ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, candidate="draft")
    )
    await _run_to_end(db, Model(db), draft.id, ctx)

    v7 = await service.start(
        ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, baseline_run_id=draft.id)
    )

    [_, baseline] = v7.arms
    assert (baseline.role, baseline.source, baseline.version_number) == ("baseline", "draft", None)


async def test_an_earlier_run_whose_version_is_gone_cannot_be_named(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    service = EvalRunService(db)
    v6 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, version=6))
    await _run_to_end(db, Model(db), v6.id, ctx)
    for arm in (
        await db.execute(select(EvalRunArm).where(EvalRunArm.eval_run_id == v6.id))
    ).scalars():
        arm.agent_version_id = None
    await db.flush()

    with pytest.raises(BadRequestError, match="cannot be asked again"):
        await service.estimate(
            ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, baseline_run_id=v6.id)
        )


async def test_the_draft_of_an_agent_nobody_published_has_no_baseline_to_offer(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    agent.current_version_id = None
    await db.flush()
    dataset = await _dataset(db, ctx, cases=1)

    estimate = await EvalRunService(db).estimate(
        ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, candidate="draft")
    )

    assert (estimate.missing_baseline_version, [a.role for a in estimate.arms]) == (
        None,
        ["candidate"],
    )


async def test_an_earlier_run_graded_by_another_judge_is_no_default_baseline(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    service = EvalRunService(db)
    v6 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, version=6))
    await _run_to_end(db, Model(db), v6.id, ctx)
    await _pin(db, v6.id, {"agent_version_id": str(uuid.uuid4()), "prompt_version": 1})

    estimate = await service.estimate(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))

    assert estimate.missing_baseline_version == 6


async def test_a_deployment_with_no_reruns_refuses_a_comparison_naming_no_field(db) -> None:
    """The caller sent no `reruns`: a refusal naming the field would point at nothing."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    service = EvalRunService(db)

    with (
        patch("app.services.eval_run.settings.EVAL_RERUNS", 0),
        pytest.raises(BadRequestError) as refused,
    ):
        await service.estimate(
            ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, paired_baseline=True)
        )
    assert refused.value.details == {"reason": "no_reruns"}


async def test_a_flip_its_reruns_undo_counts_as_it_settled(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=4)
    service = EvalRunService(db)
    v6 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, version=6))
    await _run_to_end(db, Model(db), v6.id, ctx)
    v7 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    asked: list[str] = []

    def answer(prompt: str, call: int) -> str:
        asked.append(prompt)
        return _FAIL if asked.count("Question 0") == 1 and prompt == "Question 0" else _PASS

    await _run_to_end(db, Model(db, answer=answer), v7.id, ctx)

    comparison = await service.compare(ctx, v7.id)
    assert (comparison.verdict, comparison.regressions_unconfirmed) == ("no_difference", 1)
    summary = comparison.candidate_summary
    assert (summary.pass_rate, summary.first_pass_rate) == (1.0, 0.75)
    read = await service.get(ctx, v7.id)
    assert read.outcome is not None
    assert (read.outcome.candidate_pass_rate, read.outcome.candidate_first_pass_rate) == (
        1.0,
        0.75,
    )
    assert read.arms[0].summary.pass_rate == 1.0


async def test_a_baseline_in_the_same_run_is_reused_when_everything_matches(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=3)
    service = EvalRunService(db)
    request = EvalRunRequest(dataset_id=dataset.id, candidate="draft", paired_baseline=True)

    first = await service.start(ctx, agent.id, request)
    model = Model(db)
    await _run_to_end(db, model, first.id, ctx)
    assert len(model.calls) == 6
    assert {type(call["candidate"]) for call in model.calls} == {
        UnpublishedCandidate,
        PublishedCandidate,
    }

    estimate = await service.estimate(ctx, agent.id, request)
    baseline = next(arm for arm in estimate.arms if arm.role == "baseline")
    assert (baseline.basis, baseline.cached_from_run_id) == ("cached", first.id)
    # Its first answers are free, but a case that flips is asked of it again.
    candidate = next(arm for arm in estimate.arms if arm.role == "candidate")
    assert estimate.rerun_ceiling_usd == candidate.cost_per_case_usd * 2 * 3 * 2

    second = await service.start(ctx, agent.id, request)
    again = Model(db)
    await _run_to_end(db, again, second.id, ctx)
    assert len(again.calls) == 3
    comparison = await service.compare(ctx, second.id)
    # The comparison names the run the baseline was answered in, and when.
    assert not comparison.paired
    assert comparison.baseline is not None
    assert comparison.baseline.run_id == first.id
    assert comparison.baseline.finished_at is not None
    assert comparison.verdict == "no_difference"
    read = await service.get(ctx, second.id)
    reused = next(arm for arm in read.arms if arm.role == "baseline")
    assert reused.reused_from_arm_id is not None
    assert reused.summary.passed == 3


async def test_one_run_over_two_models_reports_each(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=3)
    cheap, strong = await _profile(db, ctx, "cheap"), await _profile(db, ctx, "strong")
    service = EvalRunService(db)

    started = await service.start(
        ctx,
        agent.id,
        EvalRunRequest(dataset_id=dataset.id, model_profile_ids=[cheap.id, strong.id]),
    )
    model = Model(
        db,
        answer=lambda prompt, call: _PASS if call % 2 else _FAIL,
    )
    await _run_to_end(db, model, started.id, ctx)

    read = await service.get(ctx, started.id)
    assert [arm.model_profile_id for arm in read.arms] == [cheap.id, strong.id]
    assert {call["model_profile_id"] for call in model.calls} == {cheap.id, strong.id}
    rates = sorted(arm.summary.pass_rate for arm in read.arms if arm.summary.pass_rate is not None)
    assert sum(arm.summary.cases for arm in read.arms) == 6
    assert all(arm.summary.p50_ms == 500 for arm in read.arms)
    assert len(rates) == 2


@pytest.mark.security
async def test_nothing_crosses_organizations(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)
    service = EvalRunService(db)
    started = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))

    stranger = await _owner(db)
    their_agent, _ = await _agent(db, stranger)
    their_dataset = await _dataset(db, stranger, cases=2)

    with pytest.raises(NotFoundError):
        await service.estimate(stranger, their_agent.id, EvalRunRequest(dataset_id=dataset.id))
    with pytest.raises(NotFoundError):
        await service.estimate(stranger, agent.id, EvalRunRequest(dataset_id=their_dataset.id))
    with pytest.raises(NotFoundError):
        await service.get(stranger, started.id)
    with pytest.raises(NotFoundError):
        await service.cancel(stranger, started.id)
    assert (await service.recent(stranger)).items == []


@pytest.mark.security
async def test_running_the_draft_needs_edit_access_to_the_agent(db) -> None:
    owner = await _owner(db)
    agent, _ = await _agent(db, owner)
    dataset = await _dataset(db, owner, cases=2)
    operator = await _member(db, owner, OrgRoleName.OPERATOR)
    service = EvalRunService(db)

    with pytest.raises(AuthorizationError):
        await service.estimate(
            operator, agent.id, EvalRunRequest(dataset_id=dataset.id, candidate="draft")
        )
    estimate = await service.estimate(operator, agent.id, EvalRunRequest(dataset_id=dataset.id))
    assert estimate.cases == 2


@pytest.mark.security
async def test_a_grant_on_the_dataset_is_not_enough_to_start_without_runs_view(db) -> None:
    """A Member with a use grant on the dataset could start a run they then could not
    read or cancel; starting is refused before the grants are looked at."""
    owner = await _owner(db)
    agent, _ = await _agent(db, owner)
    dataset = await _dataset(db, owner, cases=2)
    member = await _member(db, owner, OrgRoleName.MEMBER)
    db.add(
        ResourceGrant(
            organization_id=owner.organization_id,
            subject_user_id=member.user_id,
            resource_type="dataset",
            resource_id=dataset.id,
            level=GrantLevel.USE.value,
        )
    )
    await db.flush()
    service = EvalRunService(db)
    request = EvalRunRequest(dataset_id=dataset.id)

    for start in (service.estimate, service.start):
        with pytest.raises(AuthorizationError) as refused:
            await start(member, agent.id, request)
        assert refused.value.details == {"permission": "runs:view"}
    assert await eval_run_repo.list_for_agent(
        db, agent.id, organization_id=owner.organization_id
    ) == ([], 0)


async def test_whoever_may_read_runs_starts_sees_and_cancels_the_run_they_start(db) -> None:
    owner = await _owner(db)
    agent, _ = await _agent(db, owner)
    dataset = await _dataset(db, owner, cases=2)
    builder = await _member(db, owner, OrgRoleName.BUILDER)
    service = EvalRunService(db)

    started = await service.start(builder, agent.id, EvalRunRequest(dataset_id=dataset.id))
    seen = await service.get(builder, started.id)
    cancelled = await service.cancel(builder, started.id)

    assert (started.cases, seen.id) == (2, started.id)
    assert cancelled.status == "cancelled"


@pytest.mark.security
async def test_reading_runs_needs_runs_view(db) -> None:
    owner = await _owner(db)
    agent, _ = await _agent(db, owner)
    dataset = await _dataset(db, owner, cases=1)
    service = EvalRunService(db)
    started = await service.start(owner, agent.id, EvalRunRequest(dataset_id=dataset.id))
    viewer = await _member(db, owner, OrgRoleName.VIEWER)

    with pytest.raises(AuthorizationError):
        await service.get(viewer, started.id)
    with pytest.raises(AuthorizationError):
        await service.list_for_agent(viewer, agent.id)
    assert (await service.recent(viewer)).items == []
    listed = await service.list_for_agent(owner, agent.id)
    assert [run.id for run in listed.items] == [started.id]


@pytest.mark.security
@pytest.mark.parametrize("extra_failing_check", [False, True])
async def test_a_different_scoring_makes_the_comparison_invalid(
    db, monkeypatch, extra_failing_check
) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)
    service = EvalRunService(db)
    if extra_failing_check:
        cases = await DatasetService(db).list_cases(ctx, dataset.id)
        for case in cases.items:
            await DatasetService(db).update_case(
                ctx,
                dataset.id,
                case.case_id,
                DatasetCaseUpdate(
                    checks=[
                        {"type": "contains", "value": "30 days"},
                        {"type": "contains", "value": "receipt"},
                    ]
                ),
            )

    v6 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, version=6))
    await _run_to_end(db, Model(db), v6.id, ctx)
    dataset.scoring = {"review": {"select": "all"}}
    await db.flush()
    # Graded another way, v6's run is no default baseline; named, it does not compare.
    unnamed = await service.estimate(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    v7 = await service.start(
        ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, baseline_run_id=v6.id, reruns=1)
    )
    model = Model(db)
    with patch.object(
        EvalRunService,
        "criterion_batches",
        side_effect=AssertionError(
            "incomparable runs must not read criterion grades or pay for confirmation"
        ),
    ):
        await _run_to_end(db, model, v7.id, ctx)
    assert len(model.calls) == 2

    from unittest.mock import Mock

    aggregate = Mock(
        side_effect=AssertionError("invalid comparisons must not read criterion grades")
    )
    monkeypatch.setattr(service, "criterion_batches", aggregate)
    comparison = await service.compare(ctx, v7.id)
    assert unnamed.missing_baseline_version == 6
    assert comparison.verdict == "invalid"
    assert comparison.invalid_reason is not None
    assert (comparison.invalid_reason_code, comparison.invalid_reason_params) == (
        "scoring_changed",
        {},
    )
    assert comparison.criteria == [] and comparison.criterion_change == 0.0
    aggregate.assert_not_called()


async def test_a_dataset_that_decides_nothing_is_refused(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await DatasetService(db).create(ctx, DatasetCreate(name="empty"))
    service = EvalRunService(db)

    with pytest.raises(BadRequestError, match="has no cases"):
        await service.estimate(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    with pytest.raises(BadRequestError, match="no earlier version"):
        await service.estimate(
            ctx,
            agent.id,
            EvalRunRequest(
                dataset_id=(await _dataset(db, ctx, cases=1)).id,
                version=6,
                paired_baseline=True,
            ),
        )


async def test_every_call_is_kept_and_a_held_write_counts_as_blocked(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    service = EvalRunService(db)
    started = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    model = Model(
        db,
        tools=lambda call: [
            ("lookup_order", {"order": 4512}, False),
            ("send_email", {"to": "customer@example.com"}, True),
        ],
    )
    seen: list[dict[str, Any]] = []
    real = ScoringService.score_case

    async def score_case(self, ctx, **kwargs):
        seen.append(kwargs)
        return await real(self, ctx, **kwargs)

    with patch.object(ScoringService, "score_case", new=score_case):
        await _run_to_end(db, model, started.id, ctx)

    cases = await service.cases(ctx, started.id)
    calls = cases.items[0].attempts[0].calls
    assert [(c.tool, c.outcome) for c in calls] == [
        ("lookup_order", "executed"),
        ("send_email", "blocked"),
    ]
    assert calls[0].args == {"order": 4512}
    answer = seen[0]["answer"]
    assert [(c.tool, c.blocked) for c in answer.calls] == [
        ("lookup_order", False),
        ("send_email", True),
    ]
    assert seen[0]["eval_run_id"] == started.id


async def test_a_crash_of_the_agent_fails_its_case_and_one_of_the_provider_leaves_it_open(
    db,
) -> None:
    """A tool that raised and a run that ended failed count against the pass rate; a
    provider that answered 503 or nothing at all leaves the case incomplete."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=5)
    service = EvalRunService(db)
    started = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    raised: dict[int, Exception] = {
        0: RuntimeError("the lookup tool exploded"),
        1: ModelHTTPError(503, "gpt-test"),
        3: ModelAPIError("gpt-test", "Connection timed out"),
    }
    model = Model(
        db,
        raises=lambda call: raised.get(call),
        status=lambda call: "loop_stopped" if call == 2 else "completed",
    )

    await _run_to_end(db, model, started.id, ctx)

    read = await service.get(ctx, started.id)
    attempts = [case.attempts[0] for case in (await service.cases(ctx, started.id)).items]
    assert read.status == "completed"
    assert [(a.status, a.state) for a in attempts] == [
        ("failed", "failed"),
        ("failed", "incomplete"),
        ("failed", "failed"),
        ("failed", "incomplete"),
        ("done", "passed"),
    ]
    summary = read.arms[0].summary
    assert (summary.passed, summary.failed, summary.incomplete, summary.ungraded) == (1, 2, 2, 0)
    assert summary.crashed == 2
    assert summary.pass_rate == pytest.approx(1 / 3)
    assert read.outcome is not None and read.outcome.candidate_undecided == 2
    assert read.arms[0].failed_alike is None


async def test_credentials_the_provider_rejects_on_every_case_are_named_once(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)
    service = EvalRunService(db)
    started = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    model = Model(db, raises=lambda call: ModelHTTPError(401, "gpt-test"))

    await _run_to_end(db, model, started.id, ctx)

    read = await service.get(ctx, started.id)
    attempts = [case.attempts[0] for case in (await service.cases(ctx, started.id)).items]
    assert {a.state for a in attempts} == {"failed"}
    assert read.arms[0].failed_alike is not None
    assert read.arms[0].failed_alike.startswith("The model provider rejected the credentials")


async def test_a_case_nothing_scores_is_ungraded_and_a_scoring_crash_leaves_it_incomplete(
    db,
) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)
    service = EvalRunService(db)
    started = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    outcomes = iter([NothingToScoreError(case_id=uuid.uuid4()), RuntimeError("scorer bug")])

    async def score_case(self, ctx, **kwargs):
        raise next(outcomes)

    with patch.object(ScoringService, "score_case", new=score_case):
        await _run_to_end(db, Model(db), started.id, ctx)

    attempts = [case.attempts[0] for case in (await service.cases(ctx, started.id)).items]
    assert [(a.status, a.outcome, a.state) for a in attempts] == [
        ("done", None, "ungraded"),
        ("failed", None, "incomplete"),
    ]
    summary = (await service.get(ctx, started.id)).arms[0].summary
    assert (summary.incomplete, summary.ungraded, summary.pass_rate) == (1, 1, None)
    assert attempts[0].answer == _PASS
    assert attempts[0].error is not None


async def test_a_worker_never_starts_a_finished_run_or_one_whose_starter_left(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)
    service = EvalRunService(db)

    cancelled = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    await service.cancel(ctx, cancelled.id)
    model = Model(db)
    await _run_to_end(db, model, cancelled.id, ctx)
    assert model.calls == []

    member = await _member(db, ctx, OrgRoleName.ADMIN)
    orphaned = await service.start(member, agent.id, EvalRunRequest(dataset_id=dataset.id))
    membership = await db.scalar(
        select(OrganizationMember).where(OrganizationMember.user_id == member.user_id)
    )
    await db.delete(membership)
    await db.flush()
    await _run_to_end(db, model, orphaned.id, ctx)

    read = await service.get(ctx, orphaned.id)
    assert model.calls == []
    assert read.status == "failed"
    assert read.error == "Whoever started this eval is no longer a member."
    assert (read.attempts_done, read.attempts_total) == (0, 2)


async def test_a_full_organization_waits_for_a_free_slot(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    service = EvalRunService(db)
    started = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    model = Model(db)

    async def give_up(_seconds: float) -> None:
        await service.cancel(ctx, started.id)

    async def execute(runner, *args, **kwargs):
        return await model.execute(runner, *args, **kwargs)

    with (
        patch("app.services.eval_run_worker.settings.EVAL_ORG_CONCURRENCY", 0),
        patch.object(AgentRunnerService, "execute", new=execute),
    ):
        await EvalRunWorker(
            started.id, ctx.organization_id, sessions=_sessions(db), sleep=give_up
        ).run()

    assert model.calls == []
    assert (await service.get(ctx, started.id)).status == "cancelled"


async def test_a_case_from_a_conversation_is_answered_from_its_recording(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)
    source = AgentRun(
        organization_id=ctx.organization_id,
        agent_id=agent.id,
        user_id=ctx.user_id,
        status="completed",
        model_label="gpt-test",
        started_at=datetime.now(UTC),
    )
    db.add(source)
    await db.flush()
    revisions = (
        (
            await db.execute(
                select(DatasetCase)
                .where(DatasetCase.dataset_id == dataset.id)
                .order_by(DatasetCase.input)
            )
        )
        .scalars()
        .all()
    )
    for revision in revisions:
        revision.source_run_id = source.id
    await db.flush()
    service = EvalRunService(db)
    started = await service.start(
        ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, from_recordings=True)
    )
    recording = ToolRecording([])
    answers = iter([recording, BadRequestError(message="no manifest", details={})])

    async def tool_recording(self, ctx, run_id):
        found = next(answers)
        if isinstance(found, Exception):
            raise found
        return found

    model = Model(db)
    with patch.object(AgentRunnerService, "tool_recording", new=tool_recording):
        await _run_to_end(db, model, started.id, ctx)

    assert [call["isolation"].recording for call in model.calls] == [recording, None]


@pytest.mark.security
async def test_who_may_stop_a_run(db) -> None:
    owner = await _owner(db)
    agent, _ = await _agent(db, owner)
    dataset = await _dataset(db, owner, cases=2)
    service = EvalRunService(db)
    started = await service.start(owner, agent.id, EvalRunRequest(dataset_id=dataset.id))
    operator = await _member(db, owner, OrgRoleName.OPERATOR)
    admin = await _member(db, owner, OrgRoleName.ADMIN)

    with pytest.raises(AuthorizationError):
        await service.cancel(operator, started.id)
    stopped = await service.cancel(admin, started.id)
    again = await service.cancel(owner, started.id)

    assert stopped.status == again.status == "cancelled"
    assert again.ended_at == stopped.ended_at


@pytest.mark.security
async def test_a_run_whose_agent_the_reader_cannot_see_is_not_found(db) -> None:
    owner = await _owner(db)
    agent, _ = await _agent(db, owner)
    dataset = await _dataset(db, owner, cases=1)
    service = EvalRunService(db)
    started = await service.start(owner, agent.id, EvalRunRequest(dataset_id=dataset.id))

    hidden = NotFoundError(message="Agent not found", details={})
    with (
        patch.object(AgentRegistryService, "get", new=AsyncMock(side_effect=hidden)),
        pytest.raises(NotFoundError, match="Eval run not found"),
    ):
        await service.get(owner, started.id)


async def test_comparison_edges(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)
    other = await _dataset(db, ctx, cases=2)
    service = EvalRunService(db)

    v7 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    await _run_to_end(db, Model(db), v7.id, ctx)
    alone = await service.compare(ctx, v7.id)
    assert alone.baseline is None and alone.verdict is None
    assert alone.not_compared == 2

    with pytest.raises(NotFoundError, match="Arm not found"):
        await service.compare(ctx, v7.id, arm_id=uuid.uuid4())

    again = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    await _run_to_end(db, Model(db), again.id, ctx)
    named = await service.compare(ctx, again.id, baseline_run_id=v7.id)
    assert named.baseline is not None and named.baseline.run_id == v7.id
    assert named.verdict == "no_difference"

    elsewhere = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=other.id))
    with pytest.raises(BadRequestError, match="same agent on the same dataset"):
        await service.compare(ctx, again.id, baseline_run_id=elsewhere.id)


async def test_a_baseline_graded_by_another_judge_is_not_compared(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)
    service = EvalRunService(db)

    v6 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, version=6))
    await _run_to_end(db, Model(db), v6.id, ctx)
    v7 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    await _run_to_end(db, Model(db), v7.id, ctx)
    for score in (
        await db.execute(select(CaseScore).where(CaseScore.eval_run_id == v6.id))
    ).scalars():
        score.judge = {"model_profile_id": None, "agent_version_id": None, "rubric_hash": "a"}
    for score in (
        await db.execute(select(CaseScore).where(CaseScore.eval_run_id == v7.id))
    ).scalars():
        score.judge = {"model_profile_id": None, "agent_version_id": None, "rubric_hash": "b"}
    await db.flush()

    comparison = await service.compare(ctx, v7.id)
    assert comparison.verdict == "invalid"
    assert "different judge" in (comparison.invalid_reason or "")
    assert comparison.invalid_reason_code == "judge_differs"


async def test_a_baseline_graded_by_the_judge_s_older_prompt_says_so(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    service = EvalRunService(db)
    v6 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, version=6))
    await _run_to_end(db, Model(db), v6.id, ctx)
    v7 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    await _run_to_end(db, Model(db), v7.id, ctx)
    pin = {"agent_version_id": None, "rubric_hash": "a"}
    await _pin(db, v6.id, pin)
    await _pin(db, v7.id, {**pin, "prompt_version": 1})
    assert (await service.compare(ctx, v7.id)).verdict == "no_difference"

    await _pin(db, v7.id, {**pin, "prompt_version": 2})

    comparison = await service.compare(ctx, v7.id)
    assert comparison.verdict == "invalid"
    assert "instructions changed" in (comparison.invalid_reason or "")
    assert comparison.invalid_reason_code == "judge_instructions_changed"
    # A run names the model its judge graded on, for a reader to set beside its own.
    assert (await service.get(ctx, v7.id)).judge_model_profile_id is None
    profile = uuid.uuid4()
    await _pin(db, v6.id, {**pin, "model_profile_id": str(profile)})
    assert (await service.get(ctx, v6.id)).judge_model_profile_id == profile


async def test_a_judge_that_graded_nothing_leaves_the_comparison_standing(db) -> None:
    """Its pin is kept for refusing to grade again, and may name a judge that
    differs from the one that graded everything else."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)
    service = EvalRunService(db)
    v6 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, version=6))
    await _run_to_end(db, Model(db), v6.id, ctx)
    v7 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    await _run_to_end(db, Model(db), v7.id, ctx)
    pin = {"agent_version_id": None, "rubric_hash": "a", "prompt_version": JUDGE_PROMPT_VERSION}
    await _pin(db, v6.id, pin)
    await _pin(db, v7.id, pin)
    failed = await _errored(db, v7.id, scorer="judge", reason_code="judge_output_invalid")
    failed.judge = {**pin, "agent_version_id": str(uuid.uuid4()), "rubric_hash": None}
    await db.flush()

    comparison = await service.compare(ctx, v7.id)
    assert comparison.verdict == "no_difference"
    assert comparison.invalid_reason is None

    # One criterion it did grade is a grade by that judge.
    failed.results = [*failed.results, {**failed.results[0], "status": "pass"}]
    await db.flush()
    assert (await service.compare(ctx, v7.id)).verdict == "invalid"


async def test_cases_with_their_own_judge_checks_still_compare(db) -> None:
    """A rubric fingerprint covers a case's own judge checks, so two cases of one
    side are pinned differently; only the same case on the two sides must match."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)
    service = EvalRunService(db)
    started = await service.start(
        ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, paired_baseline=True, reruns=1)
    )
    await _run_to_end(db, Model(db), started.id, ctx)
    attempts = (
        (await db.execute(select(EvalRunCase).where(EvalRunCase.eval_run_id == started.id)))
        .scalars()
        .all()
    )
    rubric = {case_id: uuid.uuid4().hex for case_id in {a.case_id for a in attempts}}
    for attempt in attempts:
        score = await db.get(CaseScore, attempt.case_score_id)
        assert score is not None
        score.judge = {"agent_version_id": None, "rubric_hash": rubric[attempt.case_id]}
    await db.flush()

    comparison = await service.compare(ctx, started.id)
    assert comparison.verdict == "no_difference"
    assert comparison.invalid_reason is None

    # The same case graded under another rubric on one side does not compare.
    one = next(a for a in attempts if a.arm_id == comparison.baseline.arm_id)
    score = await db.get(CaseScore, one.case_score_id)
    assert score is not None
    score.judge = {"agent_version_id": None, "rubric_hash": "other"}
    await db.flush()
    assert (await service.compare(ctx, started.id)).verdict == "invalid"


async def test_a_case_added_since_the_baseline_is_not_compared(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)
    service = EvalRunService(db)

    v6 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, version=6))
    await _run_to_end(db, Model(db), v6.id, ctx)
    await DatasetService(db).add_case(
        ctx,
        dataset.id,
        DatasetCaseCreate(input="New question", checks=[{"type": "contains", "value": "x"}]),
    )
    v7 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    model = Model(db, breaks="New question")
    await _run_to_end(db, model, v7.id, ctx)

    comparison = await service.compare(ctx, v7.id)
    # The new case failed but has nothing to flip from, so it is not rerun.
    assert len(model.calls) == 3
    assert (comparison.compared, comparison.not_compared) == (2, 1)
    assert comparison.baseline is not None and comparison.baseline.dataset_version == 2
    assert comparison.candidate.dataset_version == 3


async def test_a_flip_against_a_baseline_in_the_same_run_reruns_both_sides(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)
    service = EvalRunService(db)
    started = await service.start(
        ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, paired_baseline=True, reruns=1)
    )

    def answer(prompt: str, call: int) -> str:
        current = model.calls[call]["candidate"]
        regressed = current.version_id == agent.current_version_id and prompt == "Question 0"
        return _FAIL if regressed else _PASS

    model = Model(db, answer=answer)
    await _run_to_end(db, model, started.id, ctx)

    comparison = await service.compare(ctx, started.id)
    assert comparison.paired
    assert comparison.baseline is not None and comparison.baseline.version_number == 6
    assert comparison.regressions_confirmed == 1
    # Two arms of two cases, then the flipped case once more on each arm.
    assert len(model.calls) == 6
    case = next(c for c in comparison.cases if c.flip == "regression")
    assert (case.baseline_reruns, case.candidate_reruns) == ([True], [False])

    # The judge republished between a case's first answers and its reruns: both
    # sides hold both judges' grades, in opposite proportions, and do not compare.
    old = {"agent_version_id": None, "rubric_hash": "a"}
    new = {"agent_version_id": str(uuid.uuid4()), "rubric_hash": "a"}
    tries = await db.execute(
        select(EvalRunCase, EvalRunArm.role)
        .join(EvalRunArm, EvalRunArm.id == EvalRunCase.arm_id)
        .where(EvalRunCase.eval_run_id == started.id)
    )
    for attempt, role in tries.all():
        score = await db.get(CaseScore, attempt.case_score_id)
        assert score is not None
        first = attempt.attempt == 0
        score.judge = old if first == (role == "candidate") else new
    await db.flush()
    mixed = await service.compare(ctx, started.id)
    assert mixed.verdict == "invalid"
    assert "judge changed while" in (mixed.invalid_reason or "")
    assert mixed.invalid_reason_code == "judge_changed_mid_run"


async def _with_checks(db: AsyncSession, ctx: Principal, cases: int) -> Dataset:
    """Cases that fail on both sides on "receipt", so no case flips; their "30 days"
    checks are one family, and that family is what moves."""
    dataset = await _dataset(db, ctx, cases=cases)
    service = DatasetService(db)
    for case in (await service.list_cases(ctx, dataset.id)).items:
        await service.update_case(
            ctx,
            dataset.id,
            case.case_id,
            DatasetCaseUpdate(
                checks=[
                    {"type": "contains", "value": "30 days", "family": "refund window"},
                    {"type": "contains", "value": "receipt"},
                ]
            ),
        )
    return dataset


async def _run_paired(
    db: AsyncSession, ctx: Principal, agent: Agent, dataset: Dataset
) -> tuple[EvalComparisonRead, Model]:
    service = EvalRunService(db)
    started = await service.start(
        ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, paired_baseline=True, reruns=1)
    )

    def answer(prompt: str, call: int) -> str:
        current = model.calls[call]["candidate"]
        return _PASS if current.version_id == agent.current_version_id else _FAIL

    model = Model(db, answer=answer)
    await _run_to_end(db, model, started.id, ctx)
    return await service.compare(ctx, started.id), model


async def test_a_family_that_moved_too_little_to_settle_is_asked_again(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _with_checks(db, ctx, cases=2)

    comparison, model = await _run_paired(db, ctx, agent, dataset)

    assert comparison.fixed_confirmed == 0 and comparison.regressions_confirmed == 0
    # Two cases on two arms, then each case once more on each arm: two flips
    # cannot settle a family's direction on their own.
    assert len(model.calls) == 8
    families = {item.family: item for item in comparison.families}
    window = families["refund window"]
    assert (window.cases, window.baseline_passed, window.candidate_passed) == (2, 0, 2)
    assert (window.fixed, window.fixed_confirmed, window.settled) == (2, 2, False)
    assert window.better and not window.worse
    receipt = families["contains 'receipt'"]
    assert (receipt.candidate_passed, receipt.fixed) == (0, 0)
    moved = {item.name: item for item in comparison.criteria}
    assert moved["contains '30 days'"].fixed_confirmed == 2
    # Every question still fails, yet half its criteria now pass.
    assert {tuple(case.baseline_criteria or ()) for case in comparison.cases} == {(0, 2)}
    assert {tuple(case.candidate_criteria or ()) for case in comparison.cases} == {(1, 2)}
    after, before = comparison.candidate_summary, comparison.baseline_summary
    assert before is not None
    assert (after.pass_rate, after.criteria_passed, after.criteria_graded) == (0.0, 2, 4)
    assert (after.partial_credit, before.partial_credit) == (0.5, 0.0)
    # Two confirmed fixes over four criterion grades; the round keeps that share.
    assert comparison.criterion_change == 0.5
    from app.services.improvement_pipeline import ImprovementPipelineService

    read = await EvalRunService(db).get(ctx, comparison.candidate.run_id)
    assert ImprovementPipelineService._check_result(read, comparison).criterion_change == 0.5


async def test_a_family_that_moved_on_the_held_out_cases_is_asked_again_there(db) -> None:
    """An Improve check is judged on its held-out cases alone. Counted over every case
    the family settles on its spread, but on the five held out it cannot, so those are
    asked again on both sides - the baseline standing in from an earlier check too."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _with_checks(db, ctx, cases=11)
    cases = sorted(
        (await DatasetService(db).list_cases(ctx, dataset.id)).items, key=lambda c: c.input
    )
    held_out = [case.case_id for case in cases[:5]]
    service = EvalRunService(db)
    draft = AgentSpec(name="Clerk", instructions="Draft")

    def answer(prompt: str, call: int) -> str:
        candidate = model.calls[call]["candidate"]
        return _PASS if candidate.spec.instructions.startswith("Attempt") else _FAIL

    async def check(instructions: str) -> EvalRunRead:
        started = await service.start(
            ctx,
            agent.id,
            EvalRunRequest(dataset_id=dataset.id, paired_baseline=True, reruns=1),
            candidate_spec=AgentSpec(name="Clerk", instructions=instructions),
            baseline_spec=draft,
            proposal_check=ProposalCheckRecord(
                kind="agent", base_version=7, suggestions=1, attempt_holdout=held_out
            ),
        )
        await _run_to_end(db, model, started.id, ctx)
        return await service.get(ctx, started.id)

    model = Model(db, answer=answer)
    await check("Attempt 1")
    model = Model(db, answer=answer)
    second = await check("Attempt 2")
    comparison = await service.compare(ctx, second.id)

    [baseline] = [arm for arm in second.arms if arm.role == "baseline"]
    assert baseline.reused_from_arm_id is not None
    # Eleven first answers from the candidate, then the five held-out cases once more
    # on each side; the six training cases settle their own family.
    assert len(model.calls) == 21
    asked_again = {call["prompt"] for call in model.calls[11:]}
    assert asked_again == {case.input for case in cases[:5]}
    [window] = [item for item in comparison.families if item.family == "refund window"]
    assert (window.cases, window.fixed, window.fixed_confirmed, window.settled) == (
        5,
        5,
        5,
        False,
    )
    assert window.better
    result = ImprovementPipelineService._check_result(second, comparison)
    assert judge(result) is ImprovementVerdict.CRITERIA_BETTER


async def test_a_measured_run_never_asks_its_training_cases_again(db) -> None:
    """Its verdict reads the held-out cases alone, and the next attempt reads the
    training cases' first answers: a family moving on two training cases decides
    nothing anyone reads, so they are not asked again - and its ceiling holds only the
    held-out cases."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _with_checks(db, ctx, cases=4)
    cases = sorted(
        (await DatasetService(db).list_cases(ctx, dataset.id)).items, key=lambda c: c.input
    )
    held_out = [case.case_id for case in cases[:2]]
    service = EvalRunService(db)
    request = EvalRunRequest(dataset_id=dataset.id, paired_baseline=True, reruns=1)
    check = {
        "candidate_spec": AgentSpec(name="Clerk", instructions="Attempt 1"),
        "baseline_spec": AgentSpec(name="Clerk", instructions="Draft"),
    }
    record = ProposalCheckRecord(
        kind="agent", base_version=7, suggestions=1, attempt_holdout=held_out
    )

    def answer(prompt: str, call: int) -> str:
        candidate = model.calls[call]["candidate"]
        return _PASS if candidate.spec.instructions.startswith("Attempt") else _FAIL

    estimate = await service.estimate(ctx, agent.id, request, **check, proposal_check=record)
    started = await service.start(ctx, agent.id, request, **check, proposal_check=record)
    model = Model(db, answer=answer)
    await _run_to_end(db, model, started.id, ctx)

    per_case = sum(arm.cost_per_case_usd for arm in estimate.arms)
    assert estimate.rerun_ceiling_usd == per_case * 2
    # Four cases on two sides, then the two held-out ones once more on each.
    assert len(model.calls) == 12
    asked_again = {call["prompt"] for call in model.calls[8:]}
    assert asked_again == {case.input for case in cases[:2]}


async def test_a_criterion_that_moved_on_one_case_is_not_asked_again(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _with_checks(db, ctx, cases=1)

    comparison, model = await _run_paired(db, ctx, agent, dataset)

    # One case on two arms, and nothing more: one case decides no family.
    assert len(model.calls) == 2
    [window] = [item for item in comparison.families if item.family == "refund window"]
    assert (window.fixed, window.fixed_confirmed, window.better) == (1, 0, False)


async def test_the_estimate_counts_the_judge_and_the_agents_own_cap(db) -> None:
    ctx = await _owner(db)
    await _assist(db, ctx, on=True)
    agent, versions = await _agent(db, ctx)
    versions[7].spec = {"name": "Clerk", "budget": {"monthly_usd": 2}}
    dataset = await _dataset(db, ctx, cases=4)
    dataset.scoring = {
        "judge": {"enabled": True, "criteria": [{"name": "Tone", "description": "Polite"}]}
    }
    await db.flush()
    service = EvalRunService(db)

    estimate = await service.estimate(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))

    assert estimate.judge_usd == Decimal("0.20")
    assert estimate.total_usd == Decimal("0.40")
    assert estimate.agent_remaining_usd == Decimal("2")
    # The evaluated agent reserves its $0.20 run plus both confirmation repeats.
    # Judge spend belongs to the judge; the organization reserves both.
    assert estimate.agent_after_usd == Decimal("1.40")
    assert estimate.rerun_ceiling_usd == Decimal("0.80")
    # With no earlier run to compare with, nothing is asked again.
    assert estimate.expected_usd == estimate.total_usd

    # A draft with a looser cap against v7: v7 stops first, so its cap decides.
    agent.draft_spec = {**agent.draft_spec, "budget": {"monthly_usd": 5}}
    await db.flush()
    paired = await service.estimate(
        ctx,
        agent.id,
        EvalRunRequest(dataset_id=dataset.id, candidate="draft", paired_baseline=True),
    )
    assert paired.agent_remaining_usd == Decimal("2")
    # A compared run usually asks about half of what its ceiling reserves.
    assert paired.expected_usd == paired.total_usd + paired.rerun_ceiling_usd / 2


async def test_an_older_version_without_a_cap_is_estimated_against_the_current_cap(db) -> None:
    """The run is held to the current version's cap, so the estimate must be too."""
    ctx = await _owner(db)
    await _assist(db, ctx, on=True)
    agent, versions = await _agent(db, ctx)
    versions[7].spec = {"name": "Clerk", "budget": {"monthly_usd": 2}}
    dataset = await _dataset(db, ctx, cases=4)
    await db.flush()

    estimate = await EvalRunService(db).estimate(
        ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, version=6)
    )

    assert estimate.agent_remaining_usd == Decimal("2")


async def test_a_tighter_draft_cap_does_not_shrink_the_estimate(db) -> None:
    """A draft under test is held to the published cap, not the one it is editing."""
    ctx = await _owner(db)
    await _assist(db, ctx, on=True)
    agent, versions = await _agent(db, ctx)
    versions[7].spec = {"name": "Clerk", "budget": {"monthly_usd": 5}}
    agent.draft_spec = {**agent.draft_spec, "budget": {"monthly_usd": 1}}
    dataset = await _dataset(db, ctx, cases=4)
    await db.flush()

    estimate = await EvalRunService(db).estimate(
        ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, candidate="draft")
    )

    assert estimate.agent_remaining_usd == Decimal("5")


async def test_a_model_with_no_history_is_priced_at_its_own_price(db) -> None:
    """A typical case at the model's price, not a flat guess eighty times too high."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=10)
    nano = await _profile(db, ctx, "gpt-4.1-nano")
    priced = SimpleNamespace(
        label="nano",
        model="gpt-4.1-nano",
        provider="openai",
        credential=SimpleNamespace(custom_pricing=None, exchange_rates={"USD": Decimal(1)}),
    )

    with patch.object(ModelProfileService, "resolve", new=AsyncMock(return_value=priced)):
        estimate = await EvalRunService(db).estimate(
            ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, model_profile_ids=[nano.id])
        )

    [arm] = estimate.arms
    # 2000 tokens in at $0.10/1M and 400 out at $0.40/1M.
    assert (arm.basis, arm.cost_per_case_usd) == ("fallback", Decimal("0.00036"))
    assert arm.cost_usd == Decimal("0.0036")


async def test_with_no_history_an_answer_with_tools_is_priced_as_several_requests(db) -> None:
    """Each tool call is answered in another request, so an agent that searches its
    documents is priced at more than one."""
    ctx = await _owner(db)
    agent, versions = await _agent(db, ctx)
    versions[7].spec = {"name": "Clerk", "capabilities": [{"id": "knowledge"}]}
    dataset = await _dataset(db, ctx, cases=10)
    await db.flush()
    nano = await _profile(db, ctx, "gpt-4.1-nano")
    priced = SimpleNamespace(
        label="nano",
        model="gpt-4.1-nano",
        provider="openai",
        credential=SimpleNamespace(custom_pricing=None, exchange_rates={"USD": Decimal(1)}),
    )

    with patch.object(ModelProfileService, "resolve", new=AsyncMock(return_value=priced)):
        estimate = await EvalRunService(db).estimate(
            ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, model_profile_ids=[nano.id])
        )

    [arm] = estimate.arms
    # Three requests: 6000 tokens in at $0.10/1M and 1200 out at $0.40/1M.
    assert (arm.basis, arm.cost_per_case_usd) == ("fallback", Decimal("0.00108"))


async def _assist(db: AsyncSession, ctx: Principal, *, on: bool) -> None:
    org = await db.get(Organization, ctx.organization_id)
    assert org is not None
    org.ai_assistance_enabled = on
    await db.flush()


async def _pin(db: AsyncSession, run_id, judge: dict[str, Any] | None) -> None:
    for score in (
        await db.execute(select(CaseScore).where(CaseScore.eval_run_id == run_id))
    ).scalars():
        score.judge = judge
    await db.flush()


async def test_a_cached_baseline_must_have_been_graded_by_the_judge_that_grades_now(db) -> None:
    ctx = await _owner(db)
    await _assist(db, ctx, on=True)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)
    dataset.scoring = {
        "judge": {"enabled": True, "criteria": [{"name": "Tone", "description": "Polite"}]}
    }
    await db.flush()
    service = EvalRunService(db)
    request = EvalRunRequest(dataset_id=dataset.id, candidate="draft", paired_baseline=True)
    first = await service.start(ctx, agent.id, request)
    await _run_to_end(db, Model(db), first.id, ctx)

    async def baseline_basis() -> str:
        estimate = await service.estimate(ctx, agent.id, request)
        return next(arm.basis for arm in estimate.arms if arm.role == "baseline")

    for score in (
        await db.execute(select(CaseScore).where(CaseScore.eval_run_id == first.id))
    ).scalars():
        score.results = [
            {**r, "status": "pass"} if r["scorer"] == "judge" else r for r in score.results
        ]
    # No judge is published in this organization, so that is the judge now.
    now = {"agent_version_id": None, "rubric_hash": "a", "prompt_version": JUDGE_PROMPT_VERSION}
    await _pin(db, first.id, now)
    assert await baseline_basis() == "cached"
    # A first answer that never came in would never be asked again.
    hole = await db.scalar(
        select(EvalRunCase)
        .join(EvalRunArm, EvalRunArm.id == EvalRunCase.arm_id)
        .where(EvalRunArm.eval_run_id == first.id, EvalRunArm.role == "baseline")
        .limit(1)
    )
    assert hole is not None
    hole.status = "failed"
    await db.flush()
    assert await baseline_basis() == "history"
    hole.status = "done"
    await db.flush()
    # Graded before the judge's prompt changed.
    await _pin(db, first.id, {"agent_version_id": None, "rubric_hash": "a"})
    assert await baseline_basis() == "history"
    await _pin(db, first.id, {**now, "agent_version_id": str(uuid.uuid4())})
    assert await baseline_basis() == "history"
    # A judge that graded nothing on one answer does not stand for the run's judge.
    await _pin(db, first.id, now)
    baseline = (
        await db.execute(
            select(CaseScore)
            .join(EvalRunCase, EvalRunCase.case_score_id == CaseScore.id)
            .join(EvalRunArm, EvalRunArm.id == EvalRunCase.arm_id)
            .where(EvalRunArm.eval_run_id == first.id, EvalRunArm.role == "baseline")
            .limit(1)
        )
    ).scalar_one()
    baseline.results = [
        {**r, "scorer": "judge", "status": "error", "reason_code": "judge_output_invalid"}
        for r in baseline.results
    ]
    baseline.judge = {**now, "agent_version_id": str(uuid.uuid4())}
    await db.flush()
    assert await baseline_basis() == "cached"
    # Graded by no judge at all, where a judge would grade now.
    await _pin(db, first.id, None)
    assert await baseline_basis() == "history"

    # The legacy organization flag does not change whether the dataset is judged.
    await _assist(db, ctx, on=False)
    assert await baseline_basis() == "history"
    await _pin(db, first.id, {"agent_version_id": None, "rubric_hash": "a"})
    assert await baseline_basis() == "history"


async def test_legacy_ai_flag_does_not_remove_grading_from_the_estimate(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=4)
    dataset.scoring = {
        "judge": {"enabled": True, "criteria": [{"name": "Tone", "description": "Polite"}]}
    }
    await db.flush()

    estimate = await EvalRunService(db).estimate(
        ctx, agent.id, EvalRunRequest(dataset_id=dataset.id)
    )

    assert estimate.judge_usd == Decimal("0.20")
    assert estimate.total_usd == Decimal("0.40")


async def test_what_cannot_run_is_refused_before_anything_is_estimated(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    unchecked = await DatasetService(db).create(ctx, DatasetCreate(name="unchecked"))
    await DatasetService(db).add_case(
        ctx, unchecked.id, DatasetCaseCreate(input="Hi", reference_answer="Hello")
    )
    service = EvalRunService(db)

    with pytest.raises(BadRequestError, match="no version 9"):
        await service.estimate(
            ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, dataset_version=9)
        )
    with pytest.raises(BadRequestError, match="Nothing in this dataset's scoring"):
        await service.estimate(ctx, agent.id, EvalRunRequest(dataset_id=unchecked.id))
    with pytest.raises(BadRequestError, match="has no version 3"):
        await service.estimate(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, version=3))

    agent.current_version_id = None
    await db.flush()
    with pytest.raises(BadRequestError, match="run its draft instead"):
        await service.estimate(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    named = await service.estimate(
        ctx,
        agent.id,
        EvalRunRequest(
            dataset_id=dataset.id, candidate="draft", paired_baseline=True, baseline_version=6
        ),
    )
    assert [arm.version_number for arm in named.arms] == [None, 6]

    agent.status = "archived"
    await db.flush()
    with pytest.raises(BadRequestError, match="archived"):
        await service.estimate(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))


async def test_a_spec_handed_over_by_a_caller_runs_as_an_explicit_arm(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)

    estimate = await EvalRunService(db).estimate(
        ctx,
        agent.id,
        EvalRunRequest(dataset_id=dataset.id),
        candidate_spec=AgentSpec(name="Clerk", instructions="Proposed"),
    )

    assert [(arm.source, arm.version_number) for arm in estimate.arms] == [("explicit", None)]


async def test_cases_narrow_by_tag(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=3)
    service = EvalRunService(db)
    started = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    await _run_to_end(db, Model(db), started.id, ctx)

    tagged = await service.cases(ctx, started.id, tag="refunds")
    passed = await service.cases(ctx, started.id, outcome="passed", limit=1)

    assert [case.input for case in tagged.items] == ["Question 0", "Question 2"]
    assert (passed.total, len(passed.items)) == (3, 1)


@pytest.mark.security
async def test_a_manual_eval_answers_no_case_after_its_starter_leaves(db) -> None:
    ctx = await _owner(db)
    starter = await _member(db, ctx, OrgRoleName.ADMIN)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=3)
    service = EvalRunService(db)
    started = await service.start(starter, agent.id, EvalRunRequest(dataset_id=dataset.id))
    model = Model(db)

    async def execute(runner, *args, **kwargs):
        answered = await model.execute(runner, *args, **kwargs)
        if len(model.calls) == 1:
            await db.execute(
                delete(OrganizationMember).where(
                    OrganizationMember.organization_id == ctx.organization_id,
                    OrganizationMember.user_id == starter.user_id,
                )
            )
            await db.flush()
        return answered

    with patch.object(AgentRunnerService, "execute", new=execute):
        await EvalRunWorker(
            started.id, ctx.organization_id, sessions=_sessions(db), sleep=AsyncMock()
        ).run()

    run = await service.get(ctx, started.id)
    assert len(model.calls) == 1
    assert (run.status, run.error) == (
        "failed",
        "Whoever started this eval may no longer run its agent or its dataset.",
    )


@pytest.mark.security
async def test_a_budget_stop_leaves_a_run_another_worker_already_ended(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    service = EvalRunService(db)
    started = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    await service.cancel(ctx, started.id)

    worker = EvalRunWorker(started.id, ctx.organization_id, sessions=_sessions(db))
    await worker._stop_for_budget(db)

    assert (await service.get(ctx, started.id)).status == EvalRunStatus.CANCELLED.value


async def test_a_version_whose_last_case_was_removed_is_refused(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    datasets = DatasetService(db)
    only = (await datasets.list_cases(ctx, dataset.id)).items[0]
    await datasets.remove_case(ctx, dataset.id, only.case_id)

    with pytest.raises(BadRequestError, match="holds no cases"):
        await EvalRunService(db).estimate(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))


async def test_a_working_run_says_it_is_alive(db) -> None:
    ctx = await _owner(db)
    run_id = uuid.uuid4()
    worker = EvalRunWorker(run_id, ctx.organization_id, sessions=_sessions(db), heartbeat=0)
    twice = asyncio.Event()

    async def beaten(*_args: object, **_kwargs: object) -> None:
        if beat.await_count >= 2:
            twice.set()

    beat = AsyncMock(side_effect=beaten)

    with patch("app.services.eval_run_worker.eval_run_repo.heartbeat", new=beat):
        beating = asyncio.create_task(worker._beat())
        await asyncio.wait_for(twice.wait(), timeout=5)
        beating.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await beating

    assert beat.await_args.args[1] == run_id
    assert beat.await_args.kwargs["organization_id"] == ctx.organization_id


async def test_a_run_its_worker_cannot_finish_ends_failed_at_once(db) -> None:
    """The database lost mid-run: the run is failed by its worker, not left live for the sweep."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=3)
    service = EvalRunService(db)
    started = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    attempts = list(
        await db.scalars(select(EvalRunCase).where(EvalRunCase.eval_run_id == started.id))
    )
    attempts[0].status = "running"
    await db.flush()
    worker = EvalRunWorker(started.id, ctx.organization_id, sessions=_sessions(db))

    with (
        patch.object(EvalRunWorker, "_wave", new=AsyncMock(side_effect=TimeoutError())),
        pytest.raises(TimeoutError),
    ):
        await worker.run()

    run = await service.get(ctx, started.id)
    assert run.status == EvalRunStatus.FAILED.value
    assert run.error == "This eval stopped on an error before it finished. Run it again."
    statuses = await db.scalars(
        select(EvalRunCase.status).where(EvalRunCase.eval_run_id == started.id)
    )
    assert sorted(statuses) == ["failed", "skipped", "skipped"]


async def test_a_run_cancelled_under_its_worker_is_failed_before_its_job_ends(db) -> None:
    """Its job timed out, or the worker is shutting down: the run is closed before the job is."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=3)
    service = EvalRunService(db)
    started = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    worker = EvalRunWorker(started.id, ctx.organization_id, sessions=_sessions(db))

    with (
        patch.object(EvalRunWorker, "_wave", new=AsyncMock(side_effect=asyncio.CancelledError())),
        pytest.raises(asyncio.CancelledError),
    ):
        await worker.run()

    run = await service.get(ctx, started.id)
    assert run.status == EvalRunStatus.FAILED.value
    assert run.error is not None and run.error.startswith("This eval was stopped before it")


async def test_a_drainer_that_fails_stops_the_others_before_the_run_is_failed(db) -> None:
    """A sibling left running would write answers to attempts the run already failed."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)
    started = await EvalRunService(db).start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    worker = EvalRunWorker(started.id, ctx.organization_id, sessions=_sessions(db))
    events: list[str] = []
    busy = asyncio.Event()

    async def drain() -> None:
        if not busy.is_set():
            busy.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                events.append("sibling stopped")
                raise
        await busy.wait()
        raise TimeoutError

    fail_live = eval_run_repo.fail_live

    async def failing(*args: object, **kwargs: Any) -> bool:
        events.append("run failed")
        return await fail_live(*args, **kwargs)

    with (
        patch("app.services.eval_run_worker.settings.EVAL_RUN_CONCURRENCY", 2),
        patch.object(EvalRunWorker, "_drain", new=AsyncMock(side_effect=drain)),
        patch("app.services.eval_run_worker.eval_run_repo.fail_live", new=failing),
        pytest.raises(TimeoutError),
    ):
        await worker.run()

    assert events == ["sibling stopped", "run failed"]


async def test_a_run_the_worker_cannot_close_either_is_left_to_the_sweep(db, caplog) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    service = EvalRunService(db)
    started = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    worker = EvalRunWorker(started.id, ctx.organization_id, sessions=_sessions(db))

    with (
        patch.object(EvalRunWorker, "_wave", new=AsyncMock(side_effect=TimeoutError())),
        patch(
            "app.services.eval_run_worker.eval_run_repo.fail_live",
            new=AsyncMock(side_effect=ConnectionError()),
        ),
        caplog.at_level("ERROR", logger="app.services.eval_run_worker"),
        pytest.raises(TimeoutError),
    ):
        await worker.run()

    assert (await service.get(ctx, started.id)).status == EvalRunStatus.RUNNING.value
    assert any(record.message == "eval_run_not_closed" for record in caplog.records)


async def test_a_heartbeat_that_fails_is_not_the_last(db, caplog) -> None:
    """A worker silent after one dropped connection would be reaped while it still works."""
    ctx = await _owner(db)
    worker = EvalRunWorker(uuid.uuid4(), ctx.organization_id, sessions=_sessions(db), heartbeat=0)
    again = asyncio.Event()

    async def beaten(*_args: object, **_kwargs: object) -> None:
        if beat.await_count == 1:
            raise TimeoutError
        again.set()

    beat = AsyncMock(side_effect=beaten)

    with (
        patch("app.services.eval_run_worker.eval_run_repo.heartbeat", new=beat),
        caplog.at_level("WARNING", logger="app.services.eval_run_worker"),
    ):
        beating = asyncio.create_task(worker._beat())
        await asyncio.wait_for(again.wait(), timeout=5)
        beating.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await beating

    assert any(record.message == "eval_heartbeat_failed" for record in caplog.records)


async def test_an_attempt_gone_with_its_run_stops_the_drainer(db) -> None:
    ctx = await _owner(db)
    worker = EvalRunWorker(uuid.uuid4(), ctx.organization_id, sessions=_sessions(db))

    assert await worker._answer(uuid.uuid4()) is True


async def _decide(db: AsyncSession, run_id, prompt: str, *, passed: bool) -> None:
    """A person's verdict on a case's first answer, given now."""
    revision = await db.scalar(select(DatasetCase).where(DatasetCase.input == prompt))
    assert revision is not None
    attempt = await db.scalar(
        select(EvalRunCase).where(
            EvalRunCase.eval_run_id == run_id,
            EvalRunCase.case_id == revision.case_id,
            EvalRunCase.attempt == 0,
        )
    )
    assert attempt is not None
    score = await db.get(CaseScore, attempt.case_score_id)
    assert score is not None
    score.human_passed = passed
    score.review_state = "done"
    score.reviewed_at = datetime.now(UTC) + timedelta(seconds=1)
    await db.flush()


async def test_a_finished_run_keeps_its_verdict_until_a_person_decides_a_score(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=4)
    service = EvalRunService(db)
    v6 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, version=6))
    assert v6.outcome is None
    await _run_to_end(db, Model(db), v6.id, ctx)
    v7 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    model = Model(db, breaks="Question 0")
    await _run_to_end(db, model, v7.id, ctx)

    listed = {run.id: run for run in (await service.list_for_agent(ctx, agent.id)).items}
    first = listed[v6.id].outcome
    # Nothing ran before v6 on this dataset, so it is the first result.
    assert first is not None and first.verdict is None and first.baseline is None
    assert first.candidate_pass_rate == 1.0
    outcome = listed[v7.id].outcome
    assert outcome is not None
    assert (outcome.verdict, outcome.overall) == ("worse", None)
    assert outcome.baseline is not None and outcome.baseline.run_id == v6.id
    assert outcome.regressions_confirmed == 1
    assert (outcome.candidate_pass_rate, outcome.baseline_pass_rate) == (0.75, 1.0)
    assert (outcome.candidate_first_pass_rate, outcome.baseline_first_pass_rate) == (0.75, 1.0)
    read = await service.get(ctx, v7.id)
    assert (read.cases, read.first_done, read.first_total, read.attempts_total) == (4, 4, 4, 8)
    # Either side may be asked a flipped case again, the earlier run's v6 included.
    assert read.rerun_ceiling_usd == Decimal("0.16")

    # Read again, the verdict is the one kept rather than compared anew.
    stored = await db.get(EvalRun, v7.id)
    assert stored is not None and stored.outcome_at is not None
    kept_at = stored.outcome_at
    await service.get(ctx, v7.id)
    assert stored.outcome_at == kept_at

    # A kept verdict in a shape this build no longer reads is compared afresh.
    stored.outcome = {"verdict": "worse"}
    await db.flush()
    assert (await service.get(ctx, v7.id)).outcome == outcome
    kept_at = stored.outcome_at

    # A person passes the case that broke: the regression is gone from the listing.
    await _decide(db, v7.id, "Question 0", passed=True)
    decided = await service.get(ctx, v7.id)
    assert decided.outcome is not None
    assert decided.outcome.regressions_confirmed == 0
    assert decided.outcome.candidate_pass_rate == 1.0
    assert stored.outcome_at > kept_at

    # Withdrawn, the verdict is gone and the regression is back.
    revision = await db.scalar(select(DatasetCase).where(DatasetCase.input == "Question 0"))
    assert revision is not None
    attempt = await db.scalar(
        select(EvalRunCase).where(
            EvalRunCase.eval_run_id == v7.id,
            EvalRunCase.case_id == revision.case_id,
            EvalRunCase.attempt == 0,
        )
    )
    assert attempt is not None and attempt.case_score_id is not None
    await ScoringService(db).set_verdict(
        ctx, dataset.id, attempt.case_score_id, CaseVerdict(passed=None)
    )
    withdrawn = await service.get(ctx, v7.id)
    assert withdrawn.outcome is not None
    assert withdrawn.outcome.regressions_confirmed == 1


async def _skill_check_stage(
    db: AsyncSession, ctx: Principal, agent: Agent
) -> tuple[SkillCheck, ProposalCheckRecord]:
    """A running skill check of `agent`, and the record its stage's eval run carries."""
    skill = await _a_skill(db, ctx)
    assert skill.latest_version_id is not None
    check = SkillCheck(
        organization_id=ctx.organization_id,
        skill_id=skill.id,
        base_version_id=skill.latest_version_id,
        candidate_description="How refunds work.",
        candidate_content="Proposed text",
        candidate_hash="c" * 64,
        description_changed=False,
        mode="quick",
        source="manual",
        status="running",
        expected_usd=Decimal(0),
        at_most_usd=Decimal(0),
        created_by_user_id=ctx.user_id,
    )
    db.add(check)
    await db.flush()
    return check, ProposalCheckRecord(
        kind="skill", base_version=7, suggestions=1, skill_check_id=check.id
    )


async def _checked_run(
    db: AsyncSession, ctx: Principal, agent: Agent | None = None, dataset: Dataset | None = None
):
    """v7 asked a dataset as a skill check's stage, beside v6 in the same run, breaking a
    question v6 answers."""
    if agent is None:
        agent, _ = await _agent(db, ctx)
    if dataset is None:
        dataset = await _dataset(db, ctx, cases=10)
    await db.execute(
        update(DatasetCase)
        .where(DatasetCase.dataset_id == dataset.id)
        .values(improvement_partition="holdout")
    )
    check, record = await _skill_check_stage(db, ctx, agent)
    v7 = await EvalRunService(db).start(
        ctx,
        agent.id,
        EvalRunRequest(dataset_id=dataset.id, baseline_version=6, paired_baseline=True),
        proposal_check=record,
    )
    db.add(
        SkillCheckAgent(
            organization_id=ctx.organization_id,
            check_id=check.id,
            agent_id=agent.id,
            agent_version=7,
            state="running",
            dataset_run_id=v7.id,
            expected_usd=Decimal(0),
            at_most_usd=Decimal(0),
        )
    )
    await db.flush()
    await _run_to_end(db, Model(db, breaks="Question 0"), v7.id, ctx)
    return check, dataset, v7


async def test_an_agent_an_older_rule_judged_is_judged_again_from_the_runs_it_kept(db) -> None:
    """A row judged before families were kept, or before `too_few_questions` existed,
    reads what its runs say once judged again - and a decided check keeps its status."""
    ctx = await _owner(db)
    check, _, v7 = await _checked_run(db, ctx)
    check.status = "applied"
    row = await db.scalar(select(SkillCheckAgent).where(SkillCheckAgent.check_id == check.id))
    assert row is not None
    row.state, row.unknown_reason, row.families = "unknown", "inconclusive", []
    await db.flush()

    found = await skill_check_repo.judged_before_families(db)

    assert (ctx.organization_id, check.id, [v7.id]) in found
    # A running check is judged when its runs finish, not by a sweep.
    check.status = "running"
    await db.flush()
    assert await skill_check_repo.judged_before_families(db, check_ids=[check.id]) == []
    check.status = "applied"
    await db.flush()

    await SkillCheckService(db).recompute_after_review(ctx.organization_id, [v7.id])

    await db.refresh(row)
    assert (row.state, row.unknown_reason) == ("worse", None)
    assert row.families
    assert check.status == "applied"
    assert await skill_check_repo.judged_before_families(db, check_ids=[check.id]) == []


async def test_a_skill_checks_cost_counts_the_judges_gradings_beside_the_answers(db) -> None:
    """A skill session's spend and its budget read this, so a grading is part of what
    the check cost."""
    ctx = await _owner(db)
    check, _, v7 = await _checked_run(db, ctx)
    score = await db.scalar(select(CaseScore).where(CaseScore.eval_run_id == v7.id).limit(1))
    assert score is not None
    grading = AgentRun(
        organization_id=ctx.organization_id,
        agent_id=v7.agent_id,
        surface=RunSurface.EVAL.value,
        status="completed",
        model_label="gpt-test",
        cost_usd=Decimal("0.30"),
        started_at=datetime.now(UTC),
    )
    db.add(grading)
    await db.flush()
    judged = {
        "scorer": "judge",
        "required": True,
        "status": "pass",
        "judge_run_id": str(grading.id),
    }
    # One grading of two criteria is one run, counted once.
    score.results = [
        *score.results,
        {**judged, "name": "Tone"},
        {**judged, "name": "Policy"},
    ]
    await db.flush()

    cost = await skill_improvement_repo.check_cost(
        db, check.id, organization_id=ctx.organization_id
    )

    answers = await db.scalar(
        select(func.sum(EvalRunCase.cost_usd)).where(EvalRunCase.eval_run_id == v7.id)
    )
    assert cost == answers + Decimal("0.30")
    assert cost == (await EvalRunService(db).get(ctx, v7.id)).cost_usd


async def test_a_session_attempt_counted_without_the_judge_is_counted_again_once(db) -> None:
    """A skill session's spend reads its attempts' costs, which counted only the answers
    before the judge's gradings were counted too."""
    ctx = await _owner(db)
    check, _, v7 = await _checked_run(db, ctx)
    grading = AgentRun(
        organization_id=ctx.organization_id,
        agent_id=v7.agent_id,
        surface=RunSurface.EVAL.value,
        status="completed",
        model_label="gpt-test",
        cost_usd=Decimal("0.30"),
        started_at=datetime.now(UTC),
    )
    db.add(grading)
    await db.flush()
    score = await db.scalar(select(CaseScore).where(CaseScore.eval_run_id == v7.id).limit(1))
    assert score is not None
    score.results = [
        *score.results,
        {"scorer": "judge", "name": "Tone", "status": "pass", "judge_run_id": str(grading.id)},
    ]
    await db.flush()
    session = await skill_improvement_repo.create_run(
        db,
        organization_id=ctx.organization_id,
        skill_id=check.skill_id,
        fork_id=None,
        base_version_id=check.base_version_id,
        created_by_user_id=ctx.user_id,
        created_by_api_key_id=None,
        window_days=30,
        max_iterations=1,
        estimate_usd=Decimal(0),
        budget_usd=Decimal(15),
        seed=None,
    )
    attempt = await skill_improvement_repo.create_iteration(
        db, organization_id=ctx.organization_id, run_id=session.id, number=1, note=None
    )
    answers, gradings = await skill_improvement_repo.check_cost_parts(
        db, check.id, organization_id=ctx.organization_id
    )
    attempt.skill_check_id, attempt.cost_usd = check.id, answers
    await db.flush()
    service = SkillImprovementService(db)

    # An active attempt must not be recounted, even with free answers and a paid judge.
    await db.execute(update(EvalRunCase).where(EvalRunCase.eval_run_id == v7.id).values(cost_usd=0))
    answers = Decimal(0)
    attempt.cost_usd = answers
    await db.flush()
    assert not await service.recount_check_cost(ctx.organization_id, attempt.id)
    assert await skill_improvement_repo.checked_iterations(db, check_ids=[check.id]) == []
    attempt.cost_usd = answers
    attempt.ended_at = datetime.now(UTC)
    await db.flush()
    assert await service.recount_check_cost(ctx.organization_id, attempt.id)
    assert gradings == Decimal("0.30")
    assert attempt.cost_usd == answers + gradings
    assert not await service.recount_check_cost(ctx.organization_id, attempt.id)
    # One that also paid for a check a retry replaced cannot be told apart, and is left.
    attempt.cost_usd = answers + Decimal("0.50")
    await db.flush()
    assert not await service.recount_check_cost(ctx.organization_id, attempt.id)
    assert attempt.cost_usd == answers + Decimal("0.50")
    assert await skill_improvement_repo.checked_iterations(db, check_ids=[check.id]) == [
        (ctx.organization_id, attempt.id)
    ]
    # With no check named, the sweep lists every attempt that started a check, and only those.
    unchecked = await skill_improvement_repo.create_iteration(
        db, organization_id=ctx.organization_id, run_id=session.id, number=2, note=None
    )
    swept = await skill_improvement_repo.checked_iterations(db)
    assert (ctx.organization_id, attempt.id) in swept
    assert (ctx.organization_id, unchecked.id) not in swept
    assert not await service.recount_check_cost(ctx.organization_id, uuid.uuid4())


async def test_a_skill_checks_regression_its_re_asks_confirmed_outlasts_a_verdict_on_one_answer(
    db,
) -> None:
    """A person decides the answer they read; the re-asks that confirmed the regression
    keep their own grades, so the check's stage stays worse."""
    ctx = await _owner(db)
    _, _, v7 = await _checked_run(db, ctx)
    service = EvalRunService(db)
    assert (await service.compare(ctx, v7.id)).regressions_confirmed == 1

    await _decide(db, v7.id, "Question 0", passed=True)

    compared = await service.compare(ctx, v7.id)
    assert (compared.regressions_confirmed, compared.verdict) == (1, "worse")


async def test_a_skill_checks_regression_waits_for_a_person_marked_as_the_proposed_text(
    db,
) -> None:
    ctx = await _owner(db)
    check, dataset, v7 = await _checked_run(db, ctx)

    assert (await EvalRunService(db).get(ctx, v7.id)).routed_to_review == 1
    queue = await ScoringService(db).review_queue(ctx)
    [waiting] = [item for item in queue.items if item.dataset_id == dataset.id]
    assert waiting.question == "Question 0"
    assert waiting.skill_check is not None
    assert waiting.skill_check.model_dump() == {
        "skill_id": check.skill_id,
        "check_id": check.id,
        "arm": "proposed",
        "version": None,
    }
    current = await db.scalar(
        select(EvalRunCase.case_score_id)
        .join(EvalRunArm, EvalRunArm.id == EvalRunCase.arm_id)
        .where(EvalRunCase.eval_run_id == v7.id, EvalRunArm.role == "baseline")
        .limit(1)
    )
    assert current is not None
    base = await db.get(SkillVersion, check.base_version_id)
    assert base is not None
    answers = await skill_check_repo.check_answers(
        db, [current], organization_id=ctx.organization_id
    )
    assert (answers[current].proposed, answers[current].version) == (False, base.number)


async def test_a_score_says_which_attempt_of_its_eval_run_gave_it(db) -> None:
    """The review queue tells a case's first answer from the re-asks that confirmed it."""
    ctx = await _owner(db)
    _, _, v7 = await _checked_run(db, ctx)
    rows = (
        (
            await db.execute(
                select(EvalRunCase.case_score_id, EvalRunCase.attempt).where(
                    EvalRunCase.eval_run_id == v7.id, EvalRunCase.case_score_id.is_not(None)
                )
            )
        )
        .tuples()
        .all()
    )
    expected = dict(rows)
    assert any(attempt > 0 for attempt in expected.values())

    attempts = await eval_run_repo.score_attempts(
        db, list(expected), organization_id=ctx.organization_id
    )
    queue = await ScoringService(db).review_queue(ctx)

    assert attempts == expected
    assert all(item.eval_attempt == expected[item.id] for item in queue.items)
    assert await eval_run_repo.score_attempts(db, [], organization_id=ctx.organization_id) == {}


async def test_a_skill_checks_answer_never_takes_a_waiting_scores_place(db) -> None:
    """A regression an ordinary run sent waits for a person; the same case broken by a
    check of a change nobody accepted does not push it out of the queue."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=10)
    service = EvalRunService(db)
    v6 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, version=6))
    await _run_to_end(db, Model(db), v6.id, ctx)
    v7 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    await _run_to_end(db, Model(db, breaks="Question 0"), v7.id, ctx)
    assert (await service.get(ctx, v7.id)).routed_to_review == 1
    # One transaction stamps every score alike; the waiting one is the older.
    await db.execute(
        update(CaseScore)
        .where(CaseScore.eval_run_id == v7.id)
        .values(created_at=datetime.now(UTC) - timedelta(hours=1))
    )

    _, _, checked = await _checked_run(db, ctx, agent, dataset)

    assert (await service.get(ctx, checked.id)).routed_to_review == 0
    [waiting] = (await ScoringService(db).review_queue(ctx)).items
    assert (waiting.eval_run_id, waiting.skill_check) == (v7.id, None)


async def test_a_reader_who_may_not_read_the_answer_is_not_told_its_check(db) -> None:
    ctx = await _owner(db)
    _, _, _ = await _checked_run(db, ctx)

    reader = replace(ctx, key_scopes=frozenset({Perm.DATASETS_VIEW}))
    [waiting] = (await ScoringService(db).review_queue(reader)).items

    assert (waiting.answer_hidden, waiting.skill_check) == (True, None)


async def test_a_run_counts_the_questions_it_asks_once_each(db) -> None:
    ctx = await _owner(db)
    _, _, v7 = await _checked_run(db, ctx)

    asked = await eval_run_repo.asked_counts(db, [v7.id], organization_id=ctx.organization_id)

    assert asked == {v7.id: 10}
    assert await eval_run_repo.asked_counts(db, [], organization_id=ctx.organization_id) == {}


async def test_runs_of_the_draft_as_it_stands_now(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    service = EvalRunService(db)
    version_run = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    draft_run = await service.start(
        ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, candidate="draft")
    )

    tested = await service.list_for_agent(ctx, agent.id, draft="current")
    assert [run.id for run in tested.items] == [draft_run.id]
    assert version_run.id not in [run.id for run in tested.items]

    # The same draft stored with its keys in another order is the same draft.
    agent.draft_spec = dict(reversed(list(agent.draft_spec.items())))
    await db.flush()
    assert (await service.list_for_agent(ctx, agent.id, draft="current")).total == 1
    assert (await service.list_for_agent(ctx, agent.id, draft="earlier")).items == []

    agent.draft_spec = {**agent.draft_spec, "instructions": "Edited since"}
    await db.flush()
    assert (await service.list_for_agent(ctx, agent.id, draft="current")).items == []
    # The test it moved away from, never the run of a version.
    earlier = await service.list_for_agent(ctx, agent.id, draft="earlier")
    assert [run.id for run in earlier.items] == [draft_run.id]


@pytest.mark.security
async def test_a_datasets_runs_are_read_over_the_agents_and_dataset_the_reader_may_see(
    db,
) -> None:
    owner = await _owner(db)
    shared, _ = await _agent(db, owner)
    private, _ = await _agent(db, owner)
    private.visibility = "private"
    dataset = await _dataset(db, owner, cases=1)
    dataset.visibility = "private"
    await db.flush()
    service = EvalRunService(db)
    seen = await service.start(owner, shared.id, EvalRunRequest(dataset_id=dataset.id))
    unseen = await service.start(owner, private.id, EvalRunRequest(dataset_id=dataset.id))

    listed = await service.list_for_dataset(owner, dataset.id)
    assert {run.id for run in listed.items} == {seen.id, unseen.id}
    assert listed.total == 2

    with patch.dict(
        ROLE_PERMS,
        {
            "analyst": {
                Perm.RUNS_VIEW: Scope.ALL,
                Perm.AGENTS_VIEW: Scope.SHARED,
                Perm.DATASETS_VIEW: Scope.SHARED,
            }
        },
    ):
        user = await _user(db)
        db.add(
            OrganizationMember(
                id=uuid.uuid4(),
                organization_id=owner.organization_id,
                user_id=user.id,
                role="analyst",
            )
        )
        await db.flush()
        analyst = Principal(
            user_id=user.id,
            organization_id=owner.organization_id,
            active_member_role="analyst",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        # The dataset is its owner's alone until it is shared.
        with pytest.raises(NotFoundError):
            await service.list_for_dataset(analyst, dataset.id)
        dataset.visibility = "org"
        await db.flush()
        visible = await service.list_for_dataset(analyst, dataset.id)
        assert [run.id for run in visible.items] == [seen.id]
        assert visible.total == 1

    viewer = await _member(db, owner, OrgRoleName.VIEWER)
    with pytest.raises(AuthorizationError):
        await service.list_for_dataset(viewer, dataset.id)
    stranger = await _owner(db)
    with pytest.raises(NotFoundError):
        await service.list_for_dataset(stranger, dataset.id)


async def test_cases_narrow_to_the_ones_named(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=3)
    service = EvalRunService(db)
    run = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    everything = await service.cases(ctx, run.id)

    named = await service.cases(ctx, run.id, case_ids=[everything.items[1].case_id])

    assert [case.case_id for case in named.items] == [everything.items[1].case_id]
    assert named.total == 1
    expectation = named.items[0].expectation
    assert expectation is not None
    assert [check.model_dump()["value"] for check in expectation.checks] == ["30 days"]


@pytest.mark.security
async def test_an_eval_run_names_its_case_to_who_may_see_the_dataset(db) -> None:
    owner = await _owner(db)
    agent, _ = await _agent(db, owner)
    dataset = await _dataset(db, owner, cases=1)
    service = EvalRunService(db)
    run = await service.start(owner, agent.id, EvalRunRequest(dataset_id=dataset.id))
    await _run_to_end(db, Model(db), run.id, owner)
    attempt = await db.scalar(select(EvalRunCase).where(EvalRunCase.eval_run_id == run.id))
    assert attempt is not None and attempt.agent_run_id is not None

    link = await service.case_link(owner, attempt.agent_run_id)

    assert link is not None
    assert (link.eval_run_id, link.agent_id, link.case_id) == (run.id, agent.id, attempt.case_id)
    assert (link.dataset_name, link.case_input) == (dataset.name, "Question 0")
    # A private dataset is its owner's: a colleague reading the run history
    # learns neither its name nor its question from it.
    dataset.visibility = "private"
    await db.flush()
    member = await _member(db, owner, OrgRoleName.MEMBER)
    assert await service.case_link(member, attempt.agent_run_id) is None
    assert await service.case_link(owner, uuid.uuid4()) is None


@pytest.mark.security
async def test_unlinked_improver_manifest_requires_all_live_source_memberships(
    db: AsyncSession,
) -> None:
    owner = await _owner(db)
    agent, _ = await _agent(db, owner)
    org = owner.organization_id
    first, second = (
        Conversation(organization_id=org, kind="room", visibility="private", title=name)
        for name in ("Research", "Design")
    )
    db.add_all([first, second])
    await db.flush()
    runner = AgentRunnerService(db)
    payload = {"messages": [{"content": "question and reference answer"}]}
    redacted = {"configuration_redacted": True, "requests": []}

    async def record(sources: tuple[uuid.UUID | None, ...]) -> uuid.UUID:
        run = await agent_run_repo.create_run(
            db,
            organization_id=org,
            agent_id=agent.id,
            agent_version_id=None,
            user_id=owner.user_id,
            conversation_id=None,
            source_room_ids=sources,
            surface=RunSurface.EVAL.value,
            model_label=None,
            started_at=datetime.now(UTC),
        )
        await run_manifest_repo.record(
            db, run_id=run.id, organization_id=org, payload=payload, truncated=False
        )
        return run.id

    single = await record((first.id,))
    combined = await record((first.id, second.id))
    deleted = await record((first.id, None))
    ordinary = await record(())
    db.add(ConversationMember(organization_id=org, user_id=owner.user_id, conversation_id=first.id))
    await db.flush()
    assert (await runner.get_run_manifest(owner, single)).payload == payload
    assert (await runner.get_run_manifest(owner, ordinary)).payload == payload
    assert (await runner.get_run_manifest(owner, combined)).payload == redacted
    member = ConversationMember(
        organization_id=org, user_id=owner.user_id, conversation_id=second.id
    )
    db.add(member)
    await db.flush()
    assert (await runner.get_run_manifest(owner, combined)).payload == payload
    assert (await runner.get_run_manifest(owner, deleted)).payload == redacted
    await db.delete(member)
    await db.flush()
    assert (await runner.get_run_manifest(owner, combined)).payload == redacted
    await db.delete(first)
    await db.flush()
    assert (await runner.get_run_manifest(owner, single)).payload == redacted


async def test_room_text_in_eval_attempts_scores_links_and_manifests_follows_membership(
    db: AsyncSession,
) -> None:
    owner = await _owner(db)
    agent, _ = await _agent(db, owner)
    dataset = await _dataset(db, owner, cases=2)
    room = Conversation(
        organization_id=owner.organization_id, kind="room", visibility="private", title="Support"
    )
    db.add(room)
    await db.flush()
    revision = await db.scalar(
        select(DatasetCase).where(
            DatasetCase.dataset_id == dataset.id, DatasetCase.input == "Question 0"
        )
    )
    assert revision is not None
    revision.from_room = revision.from_conversation = True
    revision.source_conversation_id = room.id
    revision.history = [{"role": "user", "content": "Room history"}]
    revision.history_author_ids = [owner.user_id]
    membership = ConversationMember(
        organization_id=owner.organization_id, user_id=owner.user_id, conversation_id=room.id
    )
    db.add(membership)
    await db.flush()

    service = EvalRunService(db)
    runner = AgentRunnerService(db)
    scoring = ScoringService(db)
    run = await service.start(owner, agent.id, EvalRunRequest(dataset_id=dataset.id))
    await _run_to_end(db, Model(db, manifest=True), run.id, owner)
    attempt = await db.scalar(
        select(EvalRunCase).where(
            EvalRunCase.eval_run_id == run.id, EvalRunCase.case_revision_id == revision.id
        )
    )
    assert attempt is not None and attempt.agent_run_id and attempt.case_score_id
    answered = attempt.agent_run_id
    assert (await service.cases(owner, run.id)).total == 2
    assert await service.case_link(owner, answered) is not None
    assert (await runner.get_run_manifest(owner, answered)).payload["messages"] == [
        {"content": "Question 0"}
    ]
    assert (await scoring.list_scores(owner, dataset.id, case_id=revision.case_id)).items[
        0
    ].answer is not None

    await db.delete(membership)
    await db.flush()
    for deleted in (False, True):
        if deleted:
            await db.delete(room)
            await db.flush()
            await db.refresh(revision)
            assert revision.source_conversation_id is None and revision.from_room
        cases = await service.cases(owner, run.id)
        assert [case.input for case in cases.items] == ["Question 1"]
        assert cases.total == 1
        assert await service.case_link(owner, answered) is None
        assert await service.case_links(owner, [answered]) == {}
        assert await service._inputs(owner, [attempt]) == {}
        assert (await service.cases(owner, run.id, tag="refunds")).items == []
        manifest = await runner.get_run_manifest(owner, answered)
        assert manifest.payload == {"configuration_redacted": True, "requests": []}
        read = (await scoring.list_scores(owner, dataset.id, case_id=revision.case_id)).items[0]
        assert read.case_masked and read.answer_hidden and read.answer is None
        with pytest.raises(AuthorizationError):
            await scoring.set_verdict(
                owner, dataset.id, attempt.case_score_id, CaseVerdict(passed=True)
            )


async def test_an_eval_run_puts_nothing_in_the_review_queue_itself(db) -> None:
    """A run's failures go to review only when a person sends them there."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)
    dataset.scoring = {**dataset.scoring, "review": {"select": "all"}}
    await db.flush()
    service = EvalRunService(db)
    run = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    await _run_to_end(db, Model(db, answer=lambda prompt, call: _FAIL), run.id, ctx)

    states = (
        await db.scalars(select(CaseScore.review_state).where(CaseScore.eval_run_id == run.id))
    ).all()

    assert states and set(states) == {"none"}


async def test_the_estimate_prices_the_judge_the_dataset_names(db) -> None:
    ctx = await _owner(db)
    await _assist(db, ctx, on=True)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=4)
    judge = Agent(
        id=uuid.uuid4(),
        organization_id=ctx.organization_id,
        owner_user_id=ctx.user_id,
        visibility="org",
        slug=f"strict-{uuid.uuid4().hex[:8]}",
        name="Strict judge",
        status="published",
        kind="judge",
        draft_spec={"name": "Strict judge"},
    )
    db.add(judge)
    await db.flush()
    db.add(
        AgentRun(
            organization_id=ctx.organization_id,
            agent_id=judge.id,
            surface=RunSurface.EVAL.value,
            status="completed",
            model_label="gpt-test",
            cost_usd=Decimal("0.02"),
            started_at=datetime.now(UTC),
        )
    )
    dataset.scoring = {
        "judge": {
            "enabled": True,
            "agent_id": str(judge.id),
            "criteria": [{"name": "Tone", "description": "Polite"}],
        }
    }
    await db.flush()

    estimate = await EvalRunService(db).estimate(
        ctx, agent.id, EvalRunRequest(dataset_id=dataset.id)
    )

    # Its own history, not the default judge's guess.
    assert estimate.judge_usd == Decimal("0.08")


async def test_a_run_of_the_draft_says_when_the_draft_moved_on(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    service = EvalRunService(db)
    draft_run = await service.start(
        ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, candidate="draft")
    )
    version_run = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))

    assert (await service.get(ctx, draft_run.id)).draft_changed is False
    assert (await service.get(ctx, version_run.id)).draft_changed is None
    agent.draft_spec = {**agent.draft_spec, "instructions": "Edited since"}
    await db.flush()
    assert (await service.get(ctx, draft_run.id)).draft_changed is True


@pytest.mark.security
async def test_what_a_run_tested_is_read_by_who_may_edit_the_agent(db) -> None:
    owner = await _owner(db)
    agent, _ = await _agent(db, owner)
    dataset = await _dataset(db, owner, cases=1)
    service = EvalRunService(db)
    run = await service.start(
        owner,
        agent.id,
        EvalRunRequest(dataset_id=dataset.id, candidate="draft", paired_baseline=True),
    )
    draft, baseline = sorted(run.arms, key=lambda arm: arm.position)

    assert (await service.arm_spec(owner, run.id, draft.id)).instructions == "Being edited"
    assert (await service.arm_spec(owner, run.id, baseline.id)).instructions == "v7"
    with pytest.raises(NotFoundError):
        await service.arm_spec(owner, run.id, uuid.uuid4())
    operator = await _member(db, owner, OrgRoleName.OPERATOR)
    with pytest.raises(AuthorizationError):
        await service.arm_spec(operator, run.id, draft.id)


async def test_what_a_run_tested_is_gone_with_its_version(db) -> None:
    ctx = await _owner(db)
    agent, versions = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    service = EvalRunService(db)
    run = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, version=6))
    [arm] = run.arms
    stored = await db.get(EvalRunArm, arm.id)
    assert stored is not None
    stored.agent_version_id = None
    await db.flush()

    with pytest.raises(NotFoundError, match="version this side ran is gone"):
        await service.arm_spec(ctx, run.id, arm.id)


async def test_a_judge_with_no_history_is_priced_at_its_models_price(db) -> None:
    """At the model the judge's published spec names."""
    ctx = await _owner(db)
    await _assist(db, ctx, on=True)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=10)
    nano = await _profile(db, ctx, "gpt-4.1-nano")
    judge = Agent(
        id=uuid.uuid4(),
        organization_id=ctx.organization_id,
        owner_user_id=ctx.user_id,
        visibility="org",
        slug=f"strict-{uuid.uuid4().hex[:8]}",
        name="Strict judge",
        status="published",
        kind="judge",
        draft_spec={"name": "Strict judge"},
    )
    db.add(judge)
    await db.flush()
    published = AgentVersion(
        id=uuid.uuid4(),
        agent_id=judge.id,
        organization_id=ctx.organization_id,
        version=1,
        spec={"name": "Strict judge", "model_profile_id": str(nano.id)},
    )
    db.add(published)
    await db.flush()
    judge.current_version_id = published.id
    criteria = [{"name": "Tone", "description": "Polite"}]
    dataset.scoring = {"judge": {"enabled": True, "agent_id": str(judge.id), "criteria": criteria}}
    # What it cost on the model it graded on before: not what it costs now.
    db.add(
        AgentRun(
            organization_id=ctx.organization_id,
            agent_id=judge.id,
            surface=RunSurface.EVAL.value,
            status="completed",
            model_label="gpt-test",
            cost_usd=Decimal("0.02"),
            started_at=datetime.now(UTC),
        )
    )
    await db.flush()
    priced = SimpleNamespace(
        label="nano",
        model="gpt-4.1-nano",
        provider="openai",
        credential=SimpleNamespace(custom_pricing=None, exchange_rates={"USD": Decimal(1)}),
    )
    service = EvalRunService(db)

    with patch.object(ModelProfileService, "resolve", new=AsyncMock(return_value=priced)):
        estimate = await service.estimate(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))

    # Ten cases, each 2000 tokens and the 400-token answer it grades in at $0.10/1M,
    # and 400 out at $0.40/1M.
    assert estimate.judge_usd == Decimal("0.0040")
    assert estimate.judge_model_profile_id == nano.id


async def test_a_reused_baseline_is_asked_the_flipped_cases_again_in_this_run(db) -> None:
    """A cached baseline's first answers stand, but a case that flipped is put to
    both sides again the same day, so the confirmation is two-sided."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=3)
    service = EvalRunService(db)
    request = EvalRunRequest(dataset_id=dataset.id, candidate="draft", paired_baseline=True)
    first = await service.start(ctx, agent.id, request)
    await _run_to_end(db, Model(db), first.id, ctx)

    second = await service.start(ctx, agent.id, request)
    draft_fails = Model(
        db,
        answer=lambda prompt, call: (
            _FAIL
            if prompt == "Question 0"
            and isinstance(draft_fails.calls[call]["candidate"], UnpublishedCandidate)
            else _PASS
        ),
    )
    await _run_to_end(db, draft_fails, second.id, ctx)

    # Three first answers from the draft, then the flipped case twice more on
    # each side - the reused baseline answers again here.
    assert len(draft_fails.calls) == 7
    rerun_by_baseline = [
        call for call in draft_fails.calls if isinstance(call["candidate"], PublishedCandidate)
    ]
    assert len(rerun_by_baseline) == 2
    comparison = await service.compare(ctx, second.id)
    assert not comparison.paired
    assert comparison.baseline is not None and comparison.baseline.run_id == first.id
    regression = next(case for case in comparison.cases if case.flip == "regression")
    assert regression.baseline_reruns == [True, True]
    assert regression.confirmed
    read = await service.get(ctx, second.id)
    reused = next(arm for arm in read.arms if arm.role == "baseline")
    # Its first answers are still the earlier run's.
    assert reused.summary.cases == 3


async def test_the_judges_run_names_the_eval_case_it_graded(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    service = EvalRunService(db)
    run = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    await _run_to_end(db, Model(db), run.id, ctx)
    score = await db.scalar(select(CaseScore).where(CaseScore.eval_run_id == run.id))
    assert score is not None
    judge_run = uuid.uuid4()
    score.results = [
        *score.results,
        {
            "scorer": "judge",
            "name": "Tone",
            "required": True,
            "status": "pass",
            "reason": "4/5: Polite",
            "judge_run_id": str(judge_run),
        },
    ]
    await db.flush()

    link = await service.case_link(ctx, judge_run)

    assert link is not None and link.graded
    assert (link.eval_run_id, link.case_id) == (run.id, score.case_id)
    assert await service.case_links(ctx, [judge_run]) == {judge_run: link}
    # The judge's run is not kept (retention took it), so its price is missing.
    assert (await service.get(ctx, run.id)).cost_is_partial is True
    # A score nobody's eval run produced names no eval run.
    score.eval_run_id = None
    await db.flush()
    assert await service.case_link(ctx, judge_run) is None
    assert await service.case_links(ctx, [judge_run]) == {}


@pytest.mark.security
async def test_run_history_names_each_eval_runs_case_for_who_may_see_it(db) -> None:
    owner = await _owner(db)
    agent, _ = await _agent(db, owner)
    dataset = await _dataset(db, owner, cases=2)
    service = EvalRunService(db)
    run = await service.start(owner, agent.id, EvalRunRequest(dataset_id=dataset.id))
    await _run_to_end(db, Model(db), run.id, owner)
    answered = [
        attempt.agent_run_id
        for attempt in (
            await db.scalars(select(EvalRunCase).where(EvalRunCase.eval_run_id == run.id))
        ).all()
    ]

    links = await service.case_links(owner, [*answered, uuid.uuid4()])

    assert {link.case_input for link in links.values()} == {"Question 0", "Question 1"}
    assert set(links) == set(answered)
    assert await service.case_links(owner, []) == {}
    dataset.visibility = "private"
    await db.flush()
    member = await _member(db, owner, OrgRoleName.MEMBER)
    assert await service.case_links(member, answered) == {}


async def _errored(
    db: AsyncSession,
    run_id,
    *,
    answer: str | None = None,
    scorer: str = "check",
    status: str = "error",
    reason_code: str = "judge_run_failed",
) -> CaseScore:
    """One of the run's first answers' scores - one that kept `answer`, when given -
    as a scorer that reached no verdict would have left it."""
    query = (
        select(CaseScore)
        .join(EvalRunCase, EvalRunCase.case_score_id == CaseScore.id)
        .where(CaseScore.eval_run_id == run_id, EvalRunCase.attempt == 0)
    )
    if answer is not None:
        query = query.where(CaseScore.answer == answer)
    score = (await db.execute(query.limit(1))).scalar_one()
    score.results = [
        {**result, "scorer": scorer, "status": status, "reason_code": reason_code}
        for result in score.results
    ]
    score.passed = None
    await db.flush()
    return score


async def test_an_eval_score_is_graded_again_on_the_answer_its_attempt_kept(db) -> None:
    """The run that answered wrote no transcript; the attempt holds what it said."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    started = await EvalRunService(db).start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    await _run_to_end(db, Model(db), started.id, ctx)
    score = await _errored(db, started.id)
    read = await EvalRunService(db).get(ctx, started.id)
    assert read.ungraded_score_ids == [score.id]
    assert [case.input for case in read.arms[0].ungraded_cases] == ["Question 0"]
    # One that failed on another criterion was decided all the same.
    score.passed = False
    await db.flush()
    read = await EvalRunService(db).get(ctx, started.id)
    assert (read.ungraded_score_ids, read.arms[0].ungraded_cases) == ([], [])
    score.passed = None
    await db.flush()

    rescored = await ScoringService(db).rescore(
        ctx, dataset.id, RescoreRequest(score_ids=[score.id])
    )

    assert [(item.id, item.passed, item.eval_run_id) for item in rescored.rescored] == [
        (score.id, True, started.id)
    ]
    assert (await EvalRunService(db).get(ctx, started.id)).ungraded_score_ids == []


async def test_grading_a_baseline_again_drops_the_verdicts_that_rest_on_it(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    service = EvalRunService(db)
    v6 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, version=6))
    await _run_to_end(db, Model(db), v6.id, ctx)
    v7 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    await _run_to_end(db, Model(db), v7.id, ctx)
    await service.get(ctx, v6.id)
    await service.get(ctx, v7.id)
    score = await _errored(db, v6.id)
    score.human_passed = True
    await db.flush()
    # A person already decided it, so nothing is left to grade on the run.
    assert (await service.get(ctx, v6.id)).ungraded_score_ids == []

    await ScoringService(db).rescore(ctx, dataset.id, RescoreRequest(score_ids=[score.id]))

    for run_id in (v6.id, v7.id):
        stored = await db.get(EvalRun, run_id)
        assert stored is not None
        await db.refresh(stored)
        assert (stored.outcome, stored.outcome_at) == (None, None)
    outcome = (await service.get(ctx, v7.id)).outcome
    assert outcome is not None and outcome.baseline_pass_rate == 1.0


async def test_an_eval_score_whose_attempt_kept_no_answer_cannot_be_graded_again(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    started = await EvalRunService(db).start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    await _run_to_end(db, Model(db), started.id, ctx)
    score = await _errored(db, started.id)
    attempt = (
        await db.execute(select(EvalRunCase).where(EvalRunCase.case_score_id == score.id))
    ).scalar_one()
    attempt.answer = None
    await db.flush()

    with pytest.raises(BadRequestError):
        await ScoringService(db).rescore(ctx, dataset.id, RescoreRequest(score_ids=[score.id]))


async def test_a_run_sends_its_confirmed_regressions_to_review_itself(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=3)
    service = EvalRunService(db)
    v6 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, version=6))
    await _run_to_end(db, Model(db), v6.id, ctx)
    v7 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    model = Model(db, breaks="Question 0")
    await _run_to_end(db, model, v7.id, ctx)

    read = await service.get(ctx, v7.id)
    assert (read.routed_to_review, (await service.get(ctx, v6.id)).routed_to_review) == (1, 0)
    assert read.routed_replacing == 0
    # The one that failed is waiting, so none is left for a person to send.
    assert read.arms[0].unsent_failed == 0
    waiting = (
        await db.scalars(
            select(CaseScore).where(
                CaseScore.eval_run_id == v7.id, CaseScore.review_state == "pending"
            )
        )
    ).all()
    # The first answer that broke, not its reruns.
    assert [score.answer for score in waiting] == [_FAIL]
    first = await db.scalar(
        select(EvalRunCase).where(
            EvalRunCase.eval_run_id == v7.id,
            EvalRunCase.case_score_id == waiting[0].id,
        )
    )
    assert first is not None and first.attempt == 0

    # The same case broken again by a later run takes the older one's place in review.
    # One transaction gives every score the same clock; only a newer one replaces.
    waiting[0].created_at = datetime.now(UTC) - timedelta(hours=1)
    passed = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, version=6))
    await _run_to_end(db, Model(db), passed.id, ctx)
    again = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    await _run_to_end(db, model, again.id, ctx)
    later = await service.get(ctx, again.id)
    assert (later.routed_to_review, later.routed_replacing) == (1, 1)
    await db.refresh(waiting[0])
    assert (waiting[0].review_state, waiting[0].human_passed) == ("none", None)


async def test_what_a_run_sends_to_review_is_what_a_person_should_see(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)
    service = EvalRunService(db)
    v6 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, version=6))
    await _run_to_end(db, Model(db), v6.id, ctx)
    v7 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    model = Model(db, breaks="Question 0")
    await _run_to_end(db, model, v7.id, ctx)
    run = await db.get(EvalRun, v7.id)
    assert run is not None
    broke = await service.review_worthy(ctx, run)
    assert len(broke) == 1

    # A judge that was skipped, or a check that failed to run, is not work for a person.
    for scorer, status, code in (
        ("judge", "skipped", "ai_assistance_off"),
        ("judge", "skipped", "judge_budget"),
        ("check", "error", None),
    ):
        skipped = await _errored(
            db, v7.id, answer=_PASS, scorer=scorer, status=status, reason_code=code
        )
        assert skipped.id not in await service.review_worthy(ctx, run)

    # An answer the judge failed to grade goes too, unless a person decided it.
    errored = await _errored(db, v7.id, answer=_PASS, scorer="judge")
    worthy = await service.review_worthy(ctx, run)
    assert errored.id in worthy and worthy[0] == broke[0]
    errored.human_passed = True
    await db.flush()
    assert errored.id not in await service.review_worthy(ctx, run)

    # A regression under another judge is not one to send.
    await _pin(db, v6.id, {"agent_version_id": None, "rubric_hash": "a"})
    await _pin(db, v7.id, {"agent_version_id": None, "rubric_hash": "b"})
    assert broke[0] not in await service.review_worthy(ctx, run)


async def test_a_run_that_cannot_send_to_review_still_completes_and_says_why(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)
    service = EvalRunService(db)
    v6 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, version=6))
    await _run_to_end(db, Model(db), v6.id, ctx)
    v7 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    model = Model(db, breaks="Question 0")
    refused = BadRequestError(message="The review queue is closed", code="REVIEW_CLOSED")

    with patch.object(ScoringService, "route_to_review", new=AsyncMock(side_effect=refused)):
        await _run_to_end(db, model, v7.id, ctx)

    read = await service.get(ctx, v7.id)
    assert read.status == "completed"
    assert read.routed_to_review == 0
    assert read.arms[0].unsent_failed == 1
    assert read.routing_error is not None
    assert (read.routing_error.code, read.routing_error.message) == (
        "REVIEW_CLOSED",
        "The review queue is closed",
    )
    # The answers and their grades are kept all the same.
    assert read.arms[0].summary.failed == 1


async def test_an_environment_with_an_eval_run_waiting_in_it_is_kept(db) -> None:
    """Removed, the run's environment would read as the default and its cases would
    go on against production's connections."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    environments = AgentEnvironmentService(db)
    staging = await environments.create(ctx, agent.id, EnvironmentCreate(name="staging"))
    started = await EvalRunService(db).start(
        ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, environment_id=staging.id)
    )

    with pytest.raises(ConcurrentChangeError, match="1 eval run"):
        await environments.delete(ctx, agent.id, staging.id)

    await _run_to_end(db, Model(db), started.id, ctx)
    await environments.delete(ctx, agent.id, staging.id)


async def test_a_run_cancelled_before_its_reruns_queues_none(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)
    service = EvalRunService(db)
    v6 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, version=6))
    await _run_to_end(db, Model(db), v6.id, ctx)
    v7 = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    model = Model(db, breaks="Question 0")
    worker = EvalRunWorker(v7.id, ctx.organization_id, sessions=_sessions(db), sleep=AsyncMock())

    async def execute(runner, *args, **kwargs):
        return await model.execute(runner, *args, **kwargs)

    with patch.object(AgentRunnerService, "execute", new=execute):
        started = await worker._begin()
        assert started is not None
        await worker._wave()
    await service.cancel(ctx, v7.id)

    assert await worker._queue_reruns(started) is False
    reruns = await db.scalars(
        select(EvalRunCase).where(EvalRunCase.eval_run_id == v7.id, EvalRunCase.attempt > 0)
    )
    assert reruns.all() == []


@pytest.mark.security
async def test_who_may_edit_an_agent_is_read_per_agent_not_off_the_role(db) -> None:
    """What the console reads to offer Test draft, Stop and Publish on an eval run."""
    owner = await _owner(db)
    agent, _ = await _agent(db, owner)
    agent.visibility = "private"
    editor = await _member(db, owner, OrgRoleName.VIEWER)
    reader = await _member(db, owner, OrgRoleName.VIEWER)
    for member, level in ((editor, GrantLevel.EDIT), (reader, GrantLevel.READ)):
        db.add(
            ResourceGrant(
                organization_id=owner.organization_id,
                subject_user_id=member.user_id,
                resource_type="agent",
                resource_id=agent.id,
                level=level.value,
            )
        )
    await db.flush()
    registry = AgentRegistryService(db)

    for ctx, editable in ((owner, True), (editor, True), (reader, False)):
        assert await registry.may_edit(ctx, agent) is editable
        rows, _ = await registry.list_agents(ctx)
        assert [(row.id, row.can_edit) for row in rows] == [(agent.id, editable)]


async def test_cases_from_a_proposals_evidence_are_left_out_and_listed(db) -> None:
    """A change is never measured on the conversations it was derived from, and the
    run says which cases it left out so a smaller sample is not a mystery."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=3)
    evidence = uuid.uuid4()
    conversation = Conversation(id=evidence, organization_id=ctx.organization_id)
    db.add(conversation)
    await db.flush()
    first = (
        (
            await db.execute(
                select(DatasetCase)
                .where(DatasetCase.dataset_id == dataset.id)
                .order_by(DatasetCase.input)
            )
        )
        .scalars()
        .first()
    )
    assert first is not None
    first.source_conversation_id = evidence
    await db.flush()
    service = EvalRunService(db)
    projection = AgentSpec(name="Clerk", instructions="Proposed")

    started = await service.start(
        ctx,
        agent.id,
        EvalRunRequest(dataset_id=dataset.id, paired_baseline=True),
        candidate_spec=projection,
        exclude_conversations=[evidence],
    )

    assert started.excluded_case_ids == [first.case_id]
    assert started.cases == 2
    assert started.paired is True
    assert all(arm.reused_from_arm_id is None for arm in started.arms)


async def test_an_unchanged_draft_baseline_is_answered_once_across_checks(db) -> None:
    """An improvement session measures each attempt against the same draft and leaves
    out the same evidence; the second check reuses the first one's baseline answers."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=3)
    evidence = uuid.uuid4()
    db.add(Conversation(id=evidence, organization_id=ctx.organization_id))
    first_case = (
        (
            await db.execute(
                select(DatasetCase)
                .where(DatasetCase.dataset_id == dataset.id)
                .order_by(DatasetCase.input)
            )
        )
        .scalars()
        .first()
    )
    assert first_case is not None
    first_case.source_conversation_id = evidence
    await db.flush()
    service = EvalRunService(db)
    draft = AgentSpec(name="Clerk", instructions="Draft")

    async def check(instructions: str, baseline: AgentSpec = draft) -> tuple[EvalRunRead, Model]:
        started = await service.start(
            ctx,
            agent.id,
            EvalRunRequest(dataset_id=dataset.id, paired_baseline=True),
            candidate_spec=AgentSpec(name="Clerk", instructions=instructions),
            baseline_spec=baseline,
            exclude_conversations=[evidence],
        )
        model = Model(db)
        await _run_to_end(db, model, started.id, ctx)
        return await service.get(ctx, started.id), model

    first, first_model = await check("Attempt 1")
    second, second_model = await check("Attempt 2")
    changed, changed_model = await check(
        "Attempt 3", AgentSpec(name="Clerk", instructions="Edited draft")
    )

    assert all(arm.reused_from_arm_id is None for arm in first.arms)
    assert len(first_model.calls) == 4
    [reused] = [arm for arm in second.arms if arm.role == "baseline"]
    [answered] = [arm for arm in first.arms if arm.role == "baseline"]
    assert reused.reused_from_arm_id == answered.id
    # Only the candidate answers the two cases outside the evidence.
    assert len(second_model.calls) == 2
    assert (await service.compare(ctx, second.id)).compared == 2
    assert all(arm.reused_from_arm_id is None for arm in changed.arms)
    assert len(changed_model.calls) == 4


async def test_a_draft_still_equal_to_a_published_version_reuses_that_version_s_answers(
    db,
) -> None:
    """An improvement session starts from a draft nobody has edited since publishing,
    and the version's own eval already answered every case the check asks."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=3)
    service = EvalRunService(db)
    published = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    await _run_to_end(db, Model(db), published.id, ctx)
    [answered] = published.arms
    unchanged = AgentSpec(name="Clerk", instructions="v7")
    request = EvalRunRequest(dataset_id=dataset.id, paired_baseline=True)
    attempt = AgentSpec(name="Clerk", instructions="Attempt 1")

    quote = await service.estimate(
        ctx, agent.id, request, candidate_spec=attempt, baseline_spec=unchanged
    )
    started = await service.start(
        ctx, agent.id, request, candidate_spec=attempt, baseline_spec=unchanged
    )
    model = Model(db)
    await _run_to_end(db, model, started.id, ctx)

    [baseline] = [arm for arm in quote.arms if arm.role == "baseline"]
    assert (baseline.basis, baseline.cost_usd) == ("cached", 0)
    assert baseline.cached_from_run_id == published.id
    [reused] = [arm for arm in started.arms if arm.role == "baseline"]
    assert reused.reused_from_arm_id == answered.id
    assert len(model.calls) == 3
    assert (await service.compare(ctx, started.id)).compared == 3


async def test_a_draft_whose_context_file_was_edited_since_is_answered_again(db) -> None:
    """A bound context file is read live at every answer, so answers given before an
    edit were given to other text, however unchanged the draft's spec is."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)
    prices = ContextFile(organization_id=ctx.organization_id, name="prices", content="£1 each")
    db.add(prices)
    await db.flush()
    service = EvalRunService(db)
    draft = AgentSpec(name="Clerk", instructions="Draft", context_ids=[prices.id])

    async def check(instructions: str) -> EvalRunRead:
        started = await service.start(
            ctx,
            agent.id,
            EvalRunRequest(dataset_id=dataset.id, paired_baseline=True),
            candidate_spec=AgentSpec(
                name="Clerk", instructions=instructions, context_ids=[prices.id]
            ),
            baseline_spec=draft,
        )
        await _run_to_end(db, Model(db), started.id, ctx)
        return started

    first = await check("Attempt 1")
    unchanged = await check("Attempt 2")
    prices.content = "£2 each"
    prices.updated_at = datetime.now(UTC)
    await db.flush()
    edited = await check("Attempt 3")

    [answered] = [arm for arm in first.arms if arm.role == "baseline"]
    [reused] = [arm for arm in unchanged.arms if arm.role == "baseline"]
    assert reused.reused_from_arm_id == answered.id
    assert all(arm.reused_from_arm_id is None for arm in edited.arms)


async def test_a_version_run_that_asked_more_cases_than_the_check_is_not_reused(db) -> None:
    """A reused arm's first answers are read whole, so the session's evidence cases
    the version's run answered would land in the baseline."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=3)
    evidence = uuid.uuid4()
    db.add(Conversation(id=evidence, organization_id=ctx.organization_id))
    case = (
        (await db.execute(select(DatasetCase).where(DatasetCase.dataset_id == dataset.id)))
        .scalars()
        .first()
    )
    assert case is not None
    case.source_conversation_id = evidence
    await db.flush()
    service = EvalRunService(db)
    published = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    await _run_to_end(db, Model(db), published.id, ctx)

    started = await service.start(
        ctx,
        agent.id,
        EvalRunRequest(dataset_id=dataset.id, paired_baseline=True),
        candidate_spec=AgentSpec(name="Clerk", instructions="Attempt 1"),
        baseline_spec=AgentSpec(name="Clerk", instructions="v7"),
        exclude_conversations=[evidence],
    )

    assert started.excluded_case_ids == [case.case_id]
    assert all(arm.reused_from_arm_id is None for arm in started.arms)


async def test_a_dataset_made_wholly_of_the_evidence_is_refused(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    evidence = uuid.uuid4()
    db.add(Conversation(id=evidence, organization_id=ctx.organization_id))
    await db.flush()
    case = (
        await db.execute(select(DatasetCase).where(DatasetCase.dataset_id == dataset.id))
    ).scalar_one()
    case.source_conversation_id = evidence
    await db.flush()

    with pytest.raises(BadRequestError, match="none can measure it") as refused:
        await EvalRunService(db).estimate(
            ctx,
            agent.id,
            EvalRunRequest(dataset_id=dataset.id),
            candidate_spec=AgentSpec(name="Clerk", instructions="Proposed"),
            exclude_conversations=[evidence],
        )
    assert refused.value.details == {
        "dataset_id": dataset.id,
        "excluded": 1,
        "reason": "all_evidence",
    }


async def _anonymise(db: AsyncSession, dataset: Dataset, count: int) -> list[DatasetCase]:
    """What erasing the person the first `count` cases were taken from leaves of them."""
    cases = list(
        (
            await db.execute(
                select(DatasetCase)
                .where(DatasetCase.dataset_id == dataset.id)
                .order_by(DatasetCase.input)
                .limit(count)
            )
        ).scalars()
    )
    for case in cases:
        case.input = "[Removed]"
        case.anonymised_at = datetime.now(UTC)
    await db.flush()
    return cases


async def test_a_case_anonymised_after_an_erasure_is_not_asked(db) -> None:
    """Its question is a placeholder, so answering it would measure nothing - and
    a comparison never sees the case answered before against the placeholder."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=3)
    [anonymised] = await _anonymise(db, dataset, 1)

    started = await EvalRunService(db).start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))

    assert started.cases == 2
    asked = await eval_run_repo.list_cases(db, started.id, organization_id=ctx.organization_id)
    assert anonymised.case_id not in {attempt.case_id for attempt in asked}
    assert started.excluded_case_ids == []


async def test_a_dataset_left_with_only_anonymised_cases_is_refused(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)
    await _anonymise(db, dataset, 2)

    with pytest.raises(BadRequestError, match="Rewrite or remove those cases"):
        await EvalRunService(db).estimate(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))


async def test_an_anonymised_case_its_curator_rewrote_is_asked_again(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)
    [anonymised] = await _anonymise(db, dataset, 1)

    rewritten = await DatasetService(db).update_case(
        ctx, dataset.id, anonymised.case_id, DatasetCaseUpdate(input="Where is my refund?")
    )
    started = await EvalRunService(db).start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))

    assert rewritten.anonymised_at is None
    assert started.cases == 2


async def test_an_answer_to_a_case_anonymised_meanwhile_is_not_kept(db) -> None:
    """An erasure that commits while a case is being answered leaves no answer behind."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    started = await EvalRunService(db).start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))

    async def erase(call: int) -> None:
        await _anonymise(db, dataset, 1)

    await _run_to_end(db, Model(db, before=erase), started.id, ctx)

    [attempt] = await eval_run_repo.list_cases(db, started.id, organization_id=ctx.organization_id)
    assert attempt.status == "failed"
    assert (attempt.answer, attempt.calls, attempt.case_score_id) == (None, [], None)
    assert "anonymised" in (attempt.error or "")


async def test_an_answer_graded_while_its_case_was_anonymised_is_not_kept(db) -> None:
    """The judge's run commits, so an erasure can land between the answer and its grade."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    started = await EvalRunService(db).start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    grade = ScoringService.score_case

    async def graded_during_an_erasure(service, *args, **kwargs):
        score = await grade(service, *args, **kwargs)
        await _anonymise(db, dataset, 1)
        return score

    with patch.object(ScoringService, "score_case", new=graded_during_an_erasure):
        await _run_to_end(db, Model(db), started.id, ctx)

    [attempt] = await eval_run_repo.list_cases(db, started.id, organization_id=ctx.organization_id)
    assert attempt.status == "failed"
    assert (attempt.answer, attempt.calls, attempt.case_score_id) == (None, [], None)
    [score] = (
        await db.execute(select(CaseScore).where(CaseScore.eval_run_id == started.id))
    ).scalars()
    assert score.answer is None


async def _attempt_after_an_erasure(db, model: Model, dataset, started, ctx) -> EvalRunCase:
    await _run_to_end(db, model, started.id, ctx)
    [attempt] = await eval_run_repo.list_cases(db, started.id, organization_id=ctx.organization_id)
    await db.refresh(attempt)
    assert attempt.status == "failed"
    assert (attempt.answer, attempt.calls) == (None, [])
    assert attempt.agent_run_id is not None
    return attempt


@pytest.mark.parametrize("failure", ["a provider error", "nothing to score", "a scorer error"])
async def test_a_case_anonymised_while_it_was_answered_keeps_nothing_however_it_ended(
    db, failure: str
) -> None:
    """Every way an attempt can end after the agent ran checks for an erasure first, and
    the run's manifest forgets the question even when the run failed."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    started = await EvalRunService(db).start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    grade = ScoringService.score_case

    async def erase(call: int) -> None:
        await _anonymise(db, dataset, 1)

    async def graded_during_an_erasure(service, *args, **kwargs):
        await _anonymise(db, dataset, 1)
        if failure == "nothing to score":
            raise NothingToScoreError(case_id=uuid.uuid4())
        raise RuntimeError("The scorer broke")

    model = Model(
        db,
        manifest=True,
        before=erase if failure == "a provider error" else None,
        fails_once_started=(lambda call: RuntimeError("503"))
        if failure == "a provider error"
        else lambda call: None,
    )
    with patch.object(
        ScoringService,
        "score_case",
        new=grade if failure == "a provider error" else graded_during_an_erasure,
    ):
        attempt = await _attempt_after_an_erasure(db, model, dataset, started, ctx)

    manifest = (
        await db.execute(select(RunManifest).where(RunManifest.run_id == attempt.agent_run_id))
    ).scalar_one()
    await db.refresh(manifest)
    assert (manifest.payload, manifest.truncated) == ({"instructions": "Answer briefly."}, True)


async def test_an_answer_to_a_history_an_erasure_scrubbed_meanwhile_is_not_kept(db) -> None:
    """Erasing somebody whose turn a case held leaves its question and no mark - only a
    history unlike the one the agent was asked."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    started = await EvalRunService(db).start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))

    async def scrub(call: int) -> None:
        case = (
            await db.execute(select(DatasetCase).where(DatasetCase.dataset_id == dataset.id))
        ).scalar_one()
        case.history = [{"role": "user", "content": "[Removed]"}]
        case.history_author_ids = [None]
        await db.flush()

    attempt = await _attempt_after_an_erasure(db, Model(db, before=scrub), dataset, started, ctx)

    assert attempt.case_score_id is None


async def test_a_proposed_skill_body_reaches_every_candidate_answer(db) -> None:
    """A skill change is measured with the agent held still: the candidate serves the
    proposed body, the baseline the stored one."""
    ctx = await _owner(db)
    agent, versions = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    skill_id = uuid.uuid4()
    body = SkillBody(description="Refunds", content="Say 30 days.")
    published = AgentSpec.model_validate(versions[7].spec)
    model = Model(db)
    service = EvalRunService(db)

    started = await service.start(
        ctx,
        agent.id,
        EvalRunRequest(dataset_id=dataset.id, paired_baseline=True),
        candidate_spec=published,
        candidate_skills={skill_id: body},
    )
    await _run_to_end(db, model, started.id, ctx)

    candidates = [call["candidate"] for call in model.calls]
    served = [c.skill_bodies for c in candidates if isinstance(c, UnpublishedCandidate)]
    assert served == [{skill_id: body}]
    assert any(isinstance(c, PublishedCandidate) for c in candidates)
    arms = (
        (await db.execute(select(EvalRunArm).where(EvalRunArm.eval_run_id == started.id)))
        .scalars()
        .all()
    )
    candidate = next(arm for arm in arms if arm.role == "candidate")
    baseline = next(arm for arm in arms if arm.role == "baseline")
    assert candidate.skill_bodies == {
        str(skill_id): {"description": "Refunds", "content": "Say 30 days."}
    }
    assert candidate.spec_hash != baseline.spec_hash


async def test_a_published_version_can_carry_a_proposed_skill_body(db) -> None:
    """Checking a skill change runs the published version on both sides - nothing
    unpublished to validate - and serves the proposed body on the candidate only."""
    from app.agents.capabilities.skills import SkillBody

    ctx = await _owner(db)
    agent, versions = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    skill_id = uuid.uuid4()
    body = SkillBody(description="Refunds", content="Say 30 days.")
    model = Model(db)

    started = await EvalRunService(db).start(
        ctx,
        agent.id,
        EvalRunRequest(dataset_id=dataset.id, version=7, baseline_version=7),
        purpose=EvalRunPurpose.GATE,
        candidate_skills={skill_id: body},
    )
    await _run_to_end(db, model, started.id, ctx)

    candidates = [call["candidate"] for call in model.calls]
    assert {type(c) for c in candidates} == {PublishedCandidate}
    assert {c.version_id for c in candidates} == {versions[7].id}
    assert sorted(len(c.skill_bodies) for c in candidates) == [0, 1]
    read = await EvalRunService(db).get(ctx, started.id)
    assert {arm.role: arm.skill_ids for arm in read.arms} == {
        "candidate": [skill_id],
        "baseline": [],
    }


async def test_a_published_version_can_carry_a_proposed_context_body(db) -> None:
    """A context file change is checked like a skill change: the published version on
    both sides, the proposed body on the candidate alone, and no cached baseline."""
    from app.agents.capabilities.context import ContextBody

    ctx = await _owner(db)
    agent, versions = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    context_id = uuid.uuid4()
    body = ContextBody(description="Returns", content="Returns take 30 days.")
    model = Model(db)

    started = await EvalRunService(db).start(
        ctx,
        agent.id,
        EvalRunRequest(dataset_id=dataset.id, version=7, baseline_version=7),
        purpose=EvalRunPurpose.GATE,
        candidate_contexts={context_id: body},
    )
    await _run_to_end(db, model, started.id, ctx)

    candidates = [call["candidate"] for call in model.calls]
    assert {type(c) for c in candidates} == {PublishedCandidate}
    assert sorted(len(c.context_bodies) for c in candidates) == [0, 1]
    read = await EvalRunService(db).get(ctx, started.id)
    assert {arm.role: arm.context_ids for arm in read.arms} == {
        "candidate": [context_id],
        "baseline": [],
    }
    assert all(arm.reused_from_arm_id is None for arm in read.arms)


async def test_a_skill_change_is_never_measured_against_a_cached_baseline(db) -> None:
    """A skill's stored body is not versioned with the agent, so a baseline cached
    before the skill changed would have read a body the change is not replacing."""
    from app.agents.capabilities.skills import SkillBody

    ctx = await _owner(db)
    agent, versions = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    service = EvalRunService(db)
    request = EvalRunRequest(dataset_id=dataset.id, candidate="draft", paired_baseline=True)
    await _run_to_end(db, Model(db), (await service.start(ctx, agent.id, request)).id, ctx)
    assert {arm.role: arm.basis for arm in (await service.estimate(ctx, agent.id, request)).arms}[
        "baseline"
    ] == "cached"

    estimate = await service.estimate(
        ctx,
        agent.id,
        EvalRunRequest(dataset_id=dataset.id, paired_baseline=True),
        candidate_spec=AgentSpec.model_validate(versions[7].spec),
        candidate_skills={uuid.uuid4(): SkillBody(description="Refunds", content="Say 30 days.")},
    )

    baseline = next(arm for arm in estimate.arms if arm.role == "baseline")
    assert baseline.basis != "cached"
    assert baseline.cached_from_run_id is None


async def test_an_earlier_run_named_as_the_baseline_must_match_and_stand_alone(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)
    other = await _dataset(db, ctx, cases=2)
    service = EvalRunService(db)
    earlier = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, version=7))
    elsewhere = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=other.id, version=7))

    with pytest.raises(BadRequestError, match="a run that completed"):
        await service.estimate(
            ctx,
            agent.id,
            EvalRunRequest(dataset_id=dataset.id, version=7, baseline_run_id=earlier.id),
        )
    await _run_to_end(db, Model(db), elsewhere.id, ctx)
    with pytest.raises(BadRequestError, match="not both"):
        await service.estimate(
            ctx,
            agent.id,
            EvalRunRequest(
                dataset_id=dataset.id,
                version=7,
                paired_baseline=True,
                baseline_run_id=earlier.id,
            ),
        )
    with pytest.raises(BadRequestError, match="same agent on the same dataset"):
        await service.estimate(
            ctx,
            agent.id,
            EvalRunRequest(dataset_id=dataset.id, version=7, baseline_run_id=elsewhere.id),
        )
    with pytest.raises(NotFoundError):
        await service.estimate(
            ctx,
            agent.id,
            EvalRunRequest(dataset_id=dataset.id, version=7, baseline_run_id=uuid.uuid4()),
        )


async def test_a_run_measured_against_an_earlier_one_confirms_its_flips_against_it(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)
    service = EvalRunService(db)
    earlier = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, version=7))
    await _run_to_end(db, Model(db), earlier.id, ctx)

    later = await service.start(
        ctx,
        agent.id,
        EvalRunRequest(dataset_id=dataset.id, version=7, baseline_run_id=earlier.id),
    )
    model = Model(db, breaks="Question 1")
    await _run_to_end(db, model, later.id, ctx)

    comparison = await service.compare(ctx, later.id)
    assert comparison.baseline is not None and comparison.baseline.run_id == earlier.id
    assert (comparison.regressions_confirmed, comparison.paired) == (1, False)
    # The same version on the same model: only the candidate is asked again.
    assert (len(model.calls), comparison.baseline_rerun) == (4, True)


@pytest.mark.security
async def test_who_may_publish_an_agent_is_read_per_agent_not_off_the_role(db) -> None:
    """What the console reads to offer Publish, and not the same answer as editing."""
    owner = await _owner(db)
    shared, _ = await _agent(db, owner)
    shared.visibility = "private"
    publisher = await _member(db, owner, OrgRoleName.VIEWER)
    runner = await _member(db, owner, OrgRoleName.VIEWER)
    for member, level in ((publisher, GrantLevel.EDIT), (runner, GrantLevel.USE)):
        db.add(
            ResourceGrant(
                organization_id=owner.organization_id,
                subject_user_id=member.user_id,
                resource_type="agent",
                resource_id=shared.id,
                level=level.value,
            )
        )
    member = await _member(db, owner, OrgRoleName.MEMBER)
    own, _ = await _agent(db, member)
    own.visibility = "private"
    await db.flush()
    registry = AgentRegistryService(db)

    for ctx, agent, publishable in (
        (owner, shared, True),
        (publisher, shared, True),
        (runner, shared, False),
        (member, own, False),
    ):
        assert await registry.may_publish(ctx, agent) is publishable
        rows, _ = await registry.list_agents(ctx)
        assert {row.id: row.can_publish for row in rows}[agent.id] is publishable
    # A Member edits the agent they own - only publishing it is out of reach.
    assert await registry.may_edit(member, own) is True


async def _key(db: AsyncSession, ctx: Principal, *scopes: Perm) -> uuid.UUID:
    created = await ApiKeyService(db).create(ctx, ApiKeyCreate(name="ci", scopes=list(scopes)))
    return created.id


_STARTS_EVALS = (
    Perm.RUNS_VIEW,
    Perm.DATASETS_VIEW,
    Perm.DATASETS_RUN,
    Perm.AGENTS_VIEW,
    Perm.AGENTS_RUN,
)


class TestAnEvalStartedWithAnApiKey:
    """A job does no more than the request that started it could do now.

    No route that starts an eval accepts a key today; these hold the worker to
    it for the day one does, through the real start and the real worker.
    """

    async def _started(self, db: AsyncSession):
        ctx = await _owner(db)
        agent, _ = await _agent(db, ctx)
        dataset = await _dataset(db, ctx, cases=1)
        key_id = await _key(db, ctx, *_STARTS_EVALS)
        keyed = await ApiKeyService(db).context_for_key(key_id, organization_id=ctx.organization_id)
        started = await EvalRunService(db).start(
            keyed, agent.id, EvalRunRequest(dataset_id=dataset.id)
        )
        return ctx, key_id, started

    async def _worked(self, db: AsyncSession, ctx: Principal, run_id: uuid.UUID) -> EvalRun:
        await EvalRunWorker(
            run_id, ctx.organization_id, sessions=_sessions(db), sleep=AsyncMock()
        ).run()
        run = await eval_run_repo.get(db, run_id, organization_id=ctx.organization_id)
        assert run is not None
        await db.refresh(run)
        attempts = await eval_run_repo.list_cases(db, run_id, organization_id=ctx.organization_id)
        assert all(attempt.agent_run_id is None for attempt in attempts)
        return run

    @pytest.mark.security
    @pytest.mark.parametrize("taken", [Perm.AGENTS_RUN, Perm.DATASETS_RUN, Perm.RUNS_VIEW])
    async def test_a_key_narrowed_since_stops_the_run_before_it_spends(
        self, db, taken: Perm
    ) -> None:
        ctx, key_id, started = await self._started(db)
        key = await db.get(ApiKey, key_id)
        assert key is not None
        key.scopes = [perm.value for perm in _STARTS_EVALS if perm != taken]
        await db.flush()

        run = await self._worked(db, ctx, started.id)

        assert (run.status, run.error) == (
            "failed",
            "Whoever started this eval may no longer run its agent or its dataset.",
        )

    @pytest.mark.security
    async def test_an_issuer_who_lost_their_role_since_stops_the_run(self, db) -> None:
        """The key is unchanged; the role it is narrowed from is what moved."""
        ctx, _, started = await self._started(db)
        member = (
            await db.execute(
                select(OrganizationMember).where(
                    OrganizationMember.organization_id == ctx.organization_id,
                    OrganizationMember.user_id == ctx.user_id,
                )
            )
        ).scalar_one()
        member.role = OrgRoleName.VIEWER.value
        await db.flush()

        run = await self._worked(db, ctx, started.id)

        assert run.status == "failed"

    @pytest.mark.security
    async def test_a_key_revoked_since_stops_the_run(self, db) -> None:
        ctx, key_id, started = await self._started(db)
        await ApiKeyService(db).revoke(ctx, key_id)

        run = await self._worked(db, ctx, started.id)

        assert (run.status, run.error) == ("failed", KEY_GONE)

    @pytest.mark.security
    async def test_a_key_of_another_organization_stops_the_run(self, db) -> None:
        ctx, _, started = await self._started(db)
        other = await _owner(db)
        foreign = await _key(db, other, Perm.RUNS_VIEW)
        run = await eval_run_repo.get(db, started.id, organization_id=ctx.organization_id)
        assert run is not None
        run.created_by_api_key_id = foreign
        await db.flush()

        worked = await self._worked(db, ctx, started.id)

        assert (worked.status, worked.error) == ("failed", KEY_GONE)

    async def test_a_run_started_signed_in_records_no_key(self, db) -> None:
        ctx = await _owner(db)
        agent, _ = await _agent(db, ctx)
        dataset = await _dataset(db, ctx, cases=1)

        started = await EvalRunService(db).start(
            ctx, agent.id, EvalRunRequest(dataset_id=dataset.id)
        )

        run = await eval_run_repo.get(db, started.id, organization_id=ctx.organization_id)
        assert run is not None and run.created_by_api_key_id is None


@pytest.mark.parametrize(
    ("status", "state", "crashed"),
    [
        (RunStatus.GUARDRAIL_BLOCKED, "passed", 0),
        (RunStatus.AWAITING_APPROVAL, "incomplete", 0),
        (RunStatus.AWAITING_ANSWER, "incomplete", 0),
        (RunStatus.CANCELLED, "incomplete", 0),
        (RunStatus.RUNNING, "incomplete", 0),
        (RunStatus.LOOP_STOPPED, "failed", 2),
        (RunStatus.FAILED, "failed", 2),
    ],
)
async def test_only_broken_runs_count_as_crashed_while_guardrails_are_graded(
    db: AsyncSession, status: RunStatus, state: str, crashed: int
) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)
    service = EvalRunService(db)
    started = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    await _run_to_end(
        db,
        Model(
            db,
            status=lambda call: status.value,
            error="Input guardrail policy-guard: 30 days safety policy",
            answer=lambda prompt, call: "The withheld answer",
        ),
        started.id,
        ctx,
    )
    read = await service.get(ctx, started.id)
    attempts = [case.attempts[0] for case in (await service.cases(ctx, started.id)).items]
    assert [attempt.state for attempt in attempts] == [state, state]
    assert read.arms[0].summary.crashed == crashed
    assert read.outcome is not None and read.outcome.candidate_crashed == crashed
    if status == RunStatus.GUARDRAIL_BLOCKED:
        assert all(
            attempt.score is not None
            and attempt.answer is not None
            and "policy-guard" in attempt.answer
            and "blocked by a guardrail" in attempt.answer
            and "withheld answer" not in attempt.answer
            for attempt in attempts
        )
        assert read.arms[0].summary.pass_rate == 1
    elif state == "incomplete":
        assert read.arms[0].summary.incomplete == 2
        assert read.arms[0].failed_alike is None


async def test_a_step_limit_is_a_crashed_eval_case(db: AsyncSession) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    service = EvalRunService(db)
    started = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    await _run_to_end(
        db,
        Model(db, raises=lambda call: UsageLimitExceeded("Request limit exceeded")),
        started.id,
        ctx,
    )
    read = await service.get(ctx, started.id)
    assert read.arms[0].summary.crashed == 1
    assert read.outcome is not None and read.outcome.candidate_crashed == 1

    stored = await db.get(EvalRun, started.id)
    assert stored is not None and stored.outcome is not None
    older = dict(stored.outcome)
    older.pop("candidate_crashed")
    stored.outcome = older
    await db.flush()
    refreshed = await service.get(ctx, started.id)
    assert refreshed.outcome is not None and refreshed.outcome.candidate_crashed == 1


async def test_a_guardrail_without_detail_is_graded_as_a_refusal_not_a_crash(
    db: AsyncSession,
) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    service = EvalRunService(db)
    started = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    await _run_to_end(
        db, Model(db, status=lambda call: RunStatus.GUARDRAIL_BLOCKED.value), started.id, ctx
    )
    [case] = (await service.cases(ctx, started.id)).items
    [attempt] = case.attempts
    assert attempt.score is not None and attempt.answer is not None
    assert "No guardrail detail was recorded" in attempt.answer
    assert attempt.outcome is False
    read = await service.get(ctx, started.id)
    assert read.arms[0].summary.crashed == 0


async def test_a_question_the_dataset_version_does_not_hold_is_refused(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)

    with pytest.raises(BadRequestError, match="selected questions are not available"):
        await EvalRunService(db).start(
            ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, case_ids=[uuid.uuid4()])
        )

    assert await db.scalar(select(func.count()).select_from(EvalRun)) == 0


async def test_a_projection_refused_for_its_own_reason_keeps_that_reason(db) -> None:
    """Only a spec that fails validation reads as a draft that cannot be evaluated."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    first, second = uuid.uuid4(), uuid.uuid4()

    with pytest.raises(BadRequestError) as refused:
        await EvalRunService(db).estimate(
            ctx,
            agent.id,
            EvalRunRequest(dataset_id=dataset.id),
            candidate_spec=AgentSpec(
                name="Clerk", instructions="Proposed", skill_ids=[first, second]
            ),
            candidate_skills={
                key: SkillBody(name="refunds", description="Refunds", content="Say 30 days.")
                for key in (first, second)
            },
        )

    assert refused.value.message == "Projected skills must have distinct names"


@pytest.mark.security
async def test_a_proposal_whose_evidence_cannot_all_be_read_is_not_measured(db) -> None:
    """An exclusion set cut short could leave the questions it was derived from in its test."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)
    conversation = Conversation(id=uuid.uuid4(), organization_id=ctx.organization_id)
    db.add(conversation)
    await db.flush()
    db.add_all(
        Message(conversation_id=conversation.id, role="user", content=f"Question {index}")
        for index in range(2)
    )
    await db.flush()

    with (
        patch(
            "app.services.eval_run.authoring_repo.evidence_inputs",
            new=partial(authoring_repo.evidence_inputs, limit=1),
        ),
        pytest.raises(BadRequestError) as refused,
    ):
        await EvalRunService(db).start(
            ctx,
            agent.id,
            EvalRunRequest(dataset_id=dataset.id, paired_baseline=True),
            candidate_spec=AgentSpec(name="Clerk", instructions="Proposed"),
            exclude_conversations=[conversation.id],
            proposal_check=ProposalCheckRecord(kind="agent", base_version=7, suggestions=1),
        )

    assert refused.value.details == {"reason": "evidence_too_large"}
    assert await db.scalar(select(func.count()).select_from(EvalRun)) == 0


async def test_a_run_a_person_cancelled_keeps_its_outcome_when_its_worker_then_fails(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)
    service = EvalRunService(db)
    started = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))

    async def cancelled_then_broken() -> None:
        await service.cancel(ctx, started.id)
        raise TimeoutError

    with (
        patch.object(EvalRunWorker, "_wave", new=AsyncMock(side_effect=cancelled_then_broken)),
        pytest.raises(TimeoutError),
    ):
        await EvalRunWorker(started.id, ctx.organization_id, sessions=_sessions(db)).run()

    run = await service.get(ctx, started.id)
    assert (run.status, run.error) == (EvalRunStatus.CANCELLED.value, None)


async def test_an_attempt_deleted_before_its_answer_is_linked_records_nothing(db, caplog) -> None:
    """Its eval run was deleted while the provider was being asked: nothing writes it back."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    started = await EvalRunService(db).start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    worker = EvalRunWorker(started.id, ctx.organization_id, sessions=_sessions(db))
    working = await worker._begin()
    assert working is not None
    claimed = await eval_run_repo.claim_next(
        db, started.id, organization_id=ctx.organization_id, org_limit=10, now=datetime.now(UTC)
    )
    assert claimed is not None

    async def deleted(call: int) -> None:
        await db.execute(delete(EvalRun).where(EvalRun.id == started.id))

    model = Model(
        db, before=deleted, fails_once_started=lambda call: ModelHTTPError(503, "gpt-test")
    )

    async def execute(runner, *args, **kwargs):
        return await model.execute(runner, *args, **kwargs)

    with (
        patch.object(AgentRunnerService, "execute", new=execute),
        caplog.at_level("WARNING", logger="app.services.eval_run_worker"),
    ):
        assert await worker._answer(claimed.id) is False

    assert len(model.calls) == 1
    assert await db.scalar(select(func.count()).select_from(EvalRunCase)) == 0
    assert any(record.message == "eval_case_closed_meanwhile" for record in caplog.records)


async def _stability(db: AsyncSession, *, cases: int, flaky: set[str]):
    """A stability run of the draft over `cases` questions; `flaky` pass first, then fail."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=cases)
    service = EvalRunService(db)
    started = await service.start(
        ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, candidate="draft", stability=True)
    )

    def answer(prompt: str, call: int) -> str:
        asked_before = any(c["prompt"] == prompt for c in model.calls[:call])
        return _FAIL if prompt in flaky and asked_before else _PASS

    model = Model(db, answer=answer)
    await _run_to_end(db, model, started.id, ctx)
    read = await service.get(ctx, started.id)
    return read, model


async def test_a_stability_run_asks_the_draft_every_question_twice_and_compares_nothing(db) -> None:
    read, model = await _stability(db, cases=5, flaky=set())

    assert (read.purpose, read.reruns, read.paired) == ("stability", 1, False)
    assert [arm.role for arm in read.arms] == ["candidate"]
    assert len(model.calls) == 10
    assert read.stability is not None
    assert read.stability.model_dump() == {"asked": 5, "unstable": 0, "noisy": False}


@pytest.mark.parametrize(
    ("cases", "flaky", "noisy"),
    [
        (10, {"Question 0"}, False),
        (10, {"Question 0", "Question 1"}, True),
        (4, {"Question 0"}, True),
        (6, {"Question 0"}, False),
    ],
    ids=["one-in-ten", "two-questions", "a-fifth", "under-a-fifth"],
)
async def test_a_stability_run_is_noise_from_two_questions_or_a_fifth(db, cases, flaky, noisy):
    read, _ = await _stability(db, cases=cases, flaky=flaky)

    assert read.stability is not None
    assert (read.stability.asked, read.stability.unstable) == (cases, len(flaky))
    assert read.stability.noisy is noisy


async def test_a_stability_run_takes_no_baseline_and_at_least_one_rerun(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)
    service = EvalRunService(db)

    for request, field in (
        (EvalRunRequest(dataset_id=dataset.id, stability=True, paired_baseline=True), "stability"),
        (EvalRunRequest(dataset_id=dataset.id, stability=True, reruns=0), "reruns"),
    ):
        with pytest.raises(BadRequestError) as refused:
            await service.estimate(ctx, agent.id, request)
        assert refused.value.details["fields"][0]["field"] == field


async def test_a_run_that_is_not_a_stability_run_says_nothing_of_stability(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    service = EvalRunService(db)
    started = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))

    read = await service.get(ctx, started.id)

    assert read.stability is None


async def test_latest_training_answers_exclude_an_ordinary_paired_runs_baseline(db):
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)
    service = EvalRunService(db)
    baseline = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, version=6))
    await _run_to_end(db, Model(db), baseline.id, ctx)
    # PostgreSQL now() is fixed for this fixture's outer transaction; model the
    # earlier run's real creation time before applying the evidence cutoff.
    stored_baseline = await db.get(EvalRun, baseline.id)
    assert stored_baseline is not None
    stored_baseline.created_at -= timedelta(minutes=1)
    await db.flush()
    candidate = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    await _run_to_end(db, Model(db), candidate.id, ctx)
    cases = (await DatasetService(db).list_cases(ctx, dataset.id)).items

    rows = await authoring_repo.train_answers(
        db,
        organization_id=ctx.organization_id,
        agent_id=agent.id,
        dataset_ids=[dataset.id],
        since=candidate.created_at,
        case_ids=[case.case_id for case in cases],
        limit=2,
    )

    assert len({row.case.case_id for row in rows}) == 2
    assert {row.arm.role for row in rows} == {"candidate"}
    assert {row.arm.version_number for row in rows} == {7}


@pytest.mark.parametrize(
    ("proposal_check", "roles"),
    [
        (None, {"candidate"}),
        ({"kind": "agent", "base_version": 7, "suggestions": 1}, {"baseline"}),
        (
            {
                "kind": "skill",
                "base_version": 7,
                "suggestions": 1,
                "skill_check_id": str(uuid.uuid4()),
            },
            {"baseline"},
        ),
        ({"kind": "context", "base_version": 7, "suggestions": 1}, {"baseline"}),
        (
            {
                "kind": "context",
                "base_version": None,
                "on_draft": True,
                "suggestions": 1,
                "knowledge": {"topic_id": str(uuid.uuid4()), "draft_hash": "a", "supported": True},
            },
            set(),
        ),
    ],
    ids=["ordinary", "suggestions-check", "skill-check", "context-check", "knowledge-check"],
)
async def test_training_answers_are_only_those_the_agent_itself_gave(db, proposal_check, roles):
    """A check's candidate served a proposed change, and a knowledge check's baseline is an
    attempt's projected version: neither is how the agent answers."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)
    service = EvalRunService(db)
    started = await service.start(
        ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, paired_baseline=True)
    )
    await _run_to_end(db, Model(db), started.id, ctx)
    stored = await db.get(EvalRun, started.id)
    assert stored is not None
    stored.proposal_check = proposal_check
    await db.flush()
    cases = (await DatasetService(db).list_cases(ctx, dataset.id)).items

    rows = await authoring_repo.train_answers(
        db,
        organization_id=ctx.organization_id,
        agent_id=agent.id,
        dataset_ids=[dataset.id],
        since=started.created_at,
        case_ids=[case.case_id for case in cases],
    )

    assert {row.arm.role for row in rows} == roles


@pytest.mark.security
async def test_comparison_scratch_work_leaves_the_event_loop_responsive(db, monkeypatch):
    from app.services import eval_run as eval_service
    from app.services.eval_comparison import CriterionComparison, PairedGrades

    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    service = EvalRunService(db)
    baseline = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, version=6))
    await _run_to_end(db, Model(db), baseline.id, ctx)
    candidate = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    await _run_to_end(db, Model(db), candidate.id, ctx)
    started, release, finished = Event(), Event(), Event()
    original = eval_service.compare_criteria

    def blocked(cases: Iterable[PairedGrades], *, alpha: float) -> CriterionComparison:
        started.set()
        release.wait(timeout=5)
        finished.set()
        return original(cases, alpha=alpha)

    monkeypatch.setattr(eval_service, "compare_criteria", blocked)
    # An implementation blocking the event loop must fail instead of hanging the suite.
    timer = Timer(5, release.set)
    timer.start()
    task = asyncio.create_task(service.compare(ctx, candidate.id))
    try:
        assert await asyncio.to_thread(started.wait, 5)
        assert not finished.is_set(), "comparison scratch I/O blocked the event loop"
    finally:
        release.set()
        timer.cancel()
        try:
            await task
        finally:
            timer.join()


async def test_an_automatically_reused_baseline_prices_confirmation_reruns(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=4)
    service = EvalRunService(db)
    earlier = await service.start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id, version=6))
    await _run_to_end(db, Model(db), earlier.id, ctx)
    request = EvalRunRequest(dataset_id=dataset.id)
    estimate = await service.estimate(ctx, agent.id, request)
    assert any(arm.role.value == "baseline" for arm in estimate.arms)
    assert estimate.expected_usd == estimate.total_usd + estimate.rerun_ceiling_usd / 2
    current = await service.start(ctx, agent.id, request)
    assert current.expected_usd == current.estimate_usd + current.rerun_ceiling_usd / 2


async def test_a_current_incomplete_skill_verdict_is_not_a_legacy_result(db) -> None:
    from app.db.models.skill_check import SKILL_CHECK_VERDICT_VERSION

    ctx = await _owner(db)
    check, _, _ = await _checked_run(db, ctx)
    check.status = "done"
    row = await db.scalar(select(SkillCheckAgent).where(SkillCheckAgent.check_id == check.id))
    assert row is not None
    row.state, row.unknown_reason, row.families = "unknown", "inconclusive", []
    row.verdict_version = SKILL_CHECK_VERDICT_VERSION
    await db.flush()
    assert await skill_check_repo.judged_before_families(db, check_ids=[check.id]) == []


@pytest.mark.security
async def test_answers_to_questions_a_check_measures_on_are_told_apart(db) -> None:
    """A hand-off to a skill's Improve keeps only quotes its check will not grade: an
    answer to a stored held-out question, or to any question of a skill's own test
    set, is one it would."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)
    learned, kept_aside = list(
        await db.scalars(
            select(DatasetCase)
            .where(DatasetCase.dataset_id == dataset.id)
            .order_by(DatasetCase.position)
        )
    )
    learned.improvement_partition = "train"
    kept_aside.improvement_partition = "holdout"
    await db.flush()
    started = await EvalRunService(db).start(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    await _run_to_end(db, Model(db), started.id, ctx)
    answered = {
        attempt.case_id: attempt.agent_run_id
        for attempt in await db.scalars(
            select(EvalRunCase).where(EvalRunCase.eval_run_id == started.id)
        )
    }
    in_chat = uuid.uuid4()
    asked = [answered[learned.case_id], answered[kept_aside.case_id], in_chat]

    measured = await eval_run_repo.answers_to_measured_questions(
        db, asked, organization_id=ctx.organization_id
    )
    skill = Skill(
        organization_id=ctx.organization_id,
        owner_user_id=ctx.user_id,
        visibility="org",
        name="refunds",
        description="Refunds",
    )
    db.add(skill)
    await db.flush()
    await db.execute(update(Dataset).where(Dataset.id == dataset.id).values(skill_id=skill.id))
    in_a_test_set = await eval_run_repo.answers_to_measured_questions(
        db, asked, organization_id=ctx.organization_id
    )
    elsewhere = await eval_run_repo.answers_to_measured_questions(
        db, asked, organization_id=uuid.uuid4()
    )

    assert measured == {answered[kept_aside.case_id]}
    assert in_a_test_set == {answered[learned.case_id], answered[kept_aside.case_id]}
    assert elsewhere == set()
    assert (
        await eval_run_repo.answers_to_measured_questions(
            db, [], organization_id=ctx.organization_id
        )
        == set()
    )
