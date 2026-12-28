"""Eval suites end to end against Postgres, with the model replaced by a scripted answer.

What the issue promises, checked where only a database shows it:

- a suite on a daily schedule runs once a day and records its result; a paused
  suite does not run;
- publishing a version starts the suites set to run on publish, and only those;
- a result below the threshold tells the owner once, naming the failing cases;
- a change to a bound skill fires the suites watching it, and an unrelated one
  does not;
- a publish, a promotion or a dependency change records a change for the
  suites whose checked version it reaches, and a scheduled run records whether
  it followed one;

and the refusals: another organization, the grants, a script or an
administrator acting as somebody, the budget, the cost ceiling, model readiness, and an owner who has left.
"""

import json
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import delete, event, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    AlreadyExistsError,
    AuthorizationError,
    BadRequestError,
    ConfigurationError,
    EvalSuiteNotRunnableError,
    NotFoundError,
    SystemAgentRestrictedError,
)
from app.core.permissions import CUSTOM_ROLE, AuthContext, OrgRoleName, Perm, Scope
from app.db.models.agent import Agent, AgentVersion
from app.db.models.agent_environment import AgentEnvironment
from app.db.models.agent_run import AgentRun
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.dataset import Dataset
from app.db.models.eval_run import EvalRun
from app.db.models.eval_suite import EvalSuite, EvalSuiteResult
from app.db.models.notification import Notification
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.resource_grant import GrantLevel, ResourceGrant
from app.db.models.user import User
from app.repositories import agent_environment_repo, eval_suite_repo
from app.schemas.agent_environment import EnvironmentCreate, EnvironmentUpdate
from app.schemas.dataset import DatasetCaseCreate, DatasetCreate
from app.schemas.eval_run import ArmSummaryRead, EvalRunRequest
from app.schemas.eval_suite import (
    EvalSuiteCreate,
    EvalSuiteEstimateRequest,
    EvalSuiteSchedule,
    EvalSuiteThreshold,
    EvalSuiteUpdate,
)
from app.schemas.scoring import DatasetScoring
from app.schemas.skill import SkillUpdate
from app.services.access import resolve_access
from app.services.agent_environment import AgentEnvironmentService
from app.services.agent_registry import AgentRegistryService, PublishedCandidate
from app.services.agent_runner import AgentRunnerService
from app.services.dataset import DatasetService
from app.services.eval_run import EvalRunService
from app.services.eval_run_worker import EvalRunWorker
from app.services.eval_suite import EvalSuiteService
from app.services.model_profile import ModelProfileService
from app.services.run_reaper import RunReaperService
from app.services.skills import SkillService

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


async def _owner(db: AsyncSession) -> AuthContext:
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
    return AuthContext(user_id=user.id, organization_id=org.id, role=OrgRoleName.OWNER.value)


async def _member(db: AsyncSession, ctx: AuthContext, role: OrgRoleName) -> AuthContext:
    user = await _user(db)
    db.add(
        OrganizationMember(
            id=uuid.uuid4(), organization_id=ctx.organization_id, user_id=user.id, role=role.value
        )
    )
    await db.flush()
    return AuthContext(user_id=user.id, organization_id=ctx.organization_id, role=role.value)


async def _agent(
    db: AsyncSession, ctx: AuthContext, *, spec: dict[str, Any] | None = None
) -> tuple[Agent, AgentVersion]:
    """An agent with one published version, served by its default environment."""
    agent = Agent(
        id=uuid.uuid4(),
        organization_id=ctx.organization_id,
        owner_user_id=ctx.user_id,
        visibility="org",
        slug=f"clerk-{uuid.uuid4().hex[:8]}",
        name="Clerk",
        status="published",
        draft_spec={"name": "Clerk", "instructions": "v2", **(spec or {})},
    )
    db.add(agent)
    await db.flush()
    version = AgentVersion(
        id=uuid.uuid4(),
        agent_id=agent.id,
        organization_id=ctx.organization_id,
        version=1,
        spec={"name": "Clerk", "instructions": "v1", **(spec or {})},
    )
    db.add(version)
    await db.flush()
    agent.current_version_id = version.id
    await db.flush()
    await agent_environment_repo.create(
        db,
        organization_id=ctx.organization_id,
        agent_id=agent.id,
        name="production",
        version_id=version.id,
        is_default=True,
        created_by_user_id=ctx.user_id,
    )
    return agent, version


async def _dataset(
    db: AsyncSession,
    ctx: AuthContext,
    *,
    cases: int = 4,
    checks: list[dict[str, Any]] | None = None,
) -> Dataset:
    service = DatasetService(db)
    dataset = await service.create(
        ctx,
        DatasetCreate(name=f"refunds-{uuid.uuid4().hex[:6]}", improvement_holdout_share=Decimal(1)),
    )
    for index in range(cases):
        await service.add_case(
            ctx,
            dataset.id,
            DatasetCaseCreate(
                input=f"Question {index}",
                checks=checks if checks is not None else [{"type": "contains", "value": "30 days"}],
            ),
        )
    stored = await db.get(Dataset, dataset.id)
    assert stored is not None
    return stored


def _suite_data(dataset: Dataset, **values: Any) -> EvalSuiteCreate:
    # These scenarios need a quality floor; bootstrap without one is tested separately.
    values.setdefault("threshold", EvalSuiteThreshold(min_pass_rate=0.8))
    return EvalSuiteCreate(name=f"nightly-{uuid.uuid4().hex[:6]}", dataset_id=dataset.id, **values)


class Model:
    """Stands in for the runner: answers from a script and writes the run row a real run would."""

    def __init__(self, db: AsyncSession, *, answer: Any = lambda prompt: _PASS) -> None:
        self.db = db
        self.answer = answer
        self.calls = 0

    async def execute(self, runner: AgentRunnerService, ctx: AuthContext, agent_id, prompt, **kw):
        self.calls += 1
        candidate = kw["candidate"]
        started = datetime.now(UTC)
        run = AgentRun(
            improvement_run_id=kw["isolation"].improvement_run_id if kw.get("isolation") else None,
            organization_id=ctx.organization_id,
            agent_id=agent_id,
            agent_version_id=candidate.version_id
            if isinstance(candidate, PublishedCandidate)
            else None,
            user_id=ctx.user_id,
            surface=kw["surface"].value,
            status="completed",
            model_label="gpt-test",
            cost_usd=Decimal("0.01"),
            input_tokens=100,
            output_tokens=20,
            started_at=started,
            ended_at=started + timedelta(milliseconds=500),
        )
        self.db.add(run)
        await self.db.flush()
        text = self.answer(prompt)
        # A system agent answers in its schema; one whose script is not JSON answers nothing.
        if kw.get("output_schema") is not None:
            with suppress(ValueError):
                kw["structured"].append(json.loads(text))
        return text, run


def _sessions(db: AsyncSession):
    @asynccontextmanager
    async def session() -> AsyncIterator[AsyncSession]:
        yield db

    return session


@pytest.fixture(autouse=True)
def _environment():
    """No real model, no dispatch and no Redis - the session is shared, so serial."""

    def dropped(_db, coro, *, name):
        coro.close()

    with (
        patch.object(
            ModelProfileService,
            "resolve",
            new=AsyncMock(
                return_value=SimpleNamespace(label="gpt-test", model="gpt-test", provider="openai")
            ),
        ),
        patch.object(AgentRegistryService, "validate_spec", new=AsyncMock()),
        patch("app.services.eval_suite.spawn_after_commit", side_effect=dropped),
        patch("app.services.notifications.spawn_after_commit", side_effect=dropped),
        patch("app.services.eval_run_worker.settings.EVAL_RUN_CONCURRENCY", 1),
        patch("app.services.eval_run.settings.EVAL_FALLBACK_CASE_COST_USD", Decimal("0.05")),
    ):
        yield


async def _finish_runs(db: AsyncSession, model: Model) -> None:
    """Run every eval run a suite started to its end, as the worker would."""

    async def execute(runner, *args, **kwargs):
        return await model.execute(runner, *args, **kwargs)

    for result in (
        await db.execute(select(EvalSuiteResult).where(EvalSuiteResult.status == "running"))
    ).scalars():
        assert result.eval_run_id is not None
        with patch.object(AgentRunnerService, "execute", new=execute):
            await EvalRunWorker(
                result.eval_run_id,
                result.organization_id,
                sessions=_sessions(db),
                sleep=AsyncMock(),
            ).run()


async def _sweep(db: AsyncSession, model: Model, *, now: datetime) -> None:
    """One tick of the sweep with the eval runs it started carried to their end."""
    service = EvalSuiteService(db)
    await service.fire_schedules(now=now)
    await service.start_due(now=now)
    await _finish_runs(db, model)
    await service.settle_finished(now=now + timedelta(seconds=1))


async def _results(db: AsyncSession, suite_id) -> list[EvalSuiteResult]:
    return list(
        (
            await db.execute(
                select(EvalSuiteResult)
                .where(EvalSuiteResult.suite_id == suite_id)
                .order_by(EvalSuiteResult.created_at, EvalSuiteResult.due_at)
            )
        ).scalars()
    )


async def _notifications(db: AsyncSession, user_id) -> list[Notification]:
    return list(
        (
            await db.execute(
                select(Notification).where(
                    Notification.recipient_user_id == user_id,
                    Notification.event_type == "eval_suite_failed",
                )
            )
        ).scalars()
    )


async def test_a_daily_suite_runs_once_a_day_and_records_its_result(db) -> None:
    ctx = await _owner(db)
    agent, version = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    created = await service.create(
        ctx,
        agent.id,
        _suite_data(
            dataset, schedule=EvalSuiteSchedule(cron="0 6 * * *", timezone="Europe/Warsaw")
        ),
    )
    suite = await db.get(EvalSuite, created.id)
    assert suite is not None and suite.next_fire_at is not None
    due = suite.next_fire_at
    # 06:00 in Warsaw the next day, which is 23 or 25 hours on across a change of clocks.
    tomorrow = (due.astimezone(ZoneInfo("Europe/Warsaw")) + timedelta(days=1)).astimezone(UTC)
    model = Model(db)

    await _sweep(db, model, now=due)
    await _sweep(db, model, now=due + timedelta(minutes=1))
    await _sweep(db, model, now=tomorrow - timedelta(hours=1))

    [result] = await _results(db, suite.id)
    assert (result.trigger, result.status, result.version_number) == ("schedule", "passed", 1)
    assert result.summary is not None and result.summary["pass_rate"] == 1.0
    assert model.calls == 4
    await db.refresh(suite)
    assert suite.next_fire_at == tomorrow

    await _sweep(db, model, now=tomorrow)
    results = await _results(db, suite.id)
    assert [r.status for r in results] == ["passed", "passed"]
    # The second day measures the same version against the first day's run.
    assert results[1].baseline_eval_run_id == results[0].eval_run_id

    read = await service.get(ctx, agent.id, suite.id)
    assert read.last_result is not None and read.last_result.id == results[1].id
    assert read.schedule is not None and read.schedule.timezone == "Europe/Warsaw"
    assert results[0].eval_run_id is not None
    run = await service.evals.get(ctx, results[0].eval_run_id)
    assert run.suite is not None
    assert (run.suite.id, run.suite.trigger) == (suite.id, "schedule")


async def test_a_paused_suite_does_not_run(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    created = await service.create(
        ctx,
        agent.id,
        _suite_data(dataset, on_publish=True, schedule=EvalSuiteSchedule(cron="0 6 * * *")),
    )
    suite = await db.get(EvalSuite, created.id)
    assert suite is not None and suite.next_fire_at is not None
    due = suite.next_fire_at

    paused = await service.update(ctx, agent.id, suite.id, EvalSuiteUpdate(is_active=False))
    await _sweep(db, Model(db), now=due + timedelta(days=3))
    await AgentRegistryService(db).publish(ctx, agent.id)

    assert paused.is_active is False
    assert await _results(db, suite.id) == []
    with pytest.raises(EvalSuiteNotRunnableError) as refused:
        await service.run_now(ctx, agent.id, suite.id)
    assert refused.value.details == {"suite_id": suite.id, "reason": "paused"}

    resumed = await service.update(ctx, agent.id, suite.id, EvalSuiteUpdate(is_active=True))
    assert resumed.is_active and resumed.next_fire_at is not None
    assert resumed.next_fire_at > datetime.now(UTC)


async def test_pausing_forgets_a_run_that_was_waiting(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    suite = await service.create(ctx, agent.id, _suite_data(dataset, on_publish=True))
    await AgentRegistryService(db).publish(ctx, agent.id)
    assert [r.status for r in await _results(db, suite.id)] == ["pending"]

    await service.update(ctx, agent.id, suite.id, EvalSuiteUpdate(is_active=False))

    assert await _results(db, suite.id) == []


async def test_publishing_starts_the_on_publish_suites_of_that_agent_and_only_those(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    other, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    watching = await service.create(ctx, agent.id, _suite_data(dataset, on_publish=True))
    scheduled = await service.create(
        ctx, agent.id, _suite_data(dataset, schedule=EvalSuiteSchedule(cron="0 6 * * *"))
    )
    elsewhere = await service.create(ctx, other.id, _suite_data(dataset, on_publish=True))

    published = await AgentRegistryService(db).publish(ctx, agent.id)

    [result] = await _results(db, watching.id)
    assert (result.trigger, result.version_number, result.baseline_version_number) == (
        "publish",
        published.version,
        1,
    )
    assert await _results(db, scheduled.id) == []
    assert await _results(db, elsewhere.id) == []

    model = Model(db)
    await _sweep(db, model, now=datetime.now(UTC))
    [settled] = await _results(db, watching.id)
    assert settled.status == "passed"
    assert settled.summary is not None and settled.summary["paired"] is True
    # Four cases on the new version and four on the one before it, side by side.
    assert model.calls == 8


async def _queued_sweeps(db: AsyncSession) -> int:
    from app.db.models.background_job import BackgroundJob

    return await db.scalar(
        select(func.count())
        .select_from(BackgroundJob)
        .where(BackgroundJob.kind == "check-eval-suites", BackgroundJob.status == "queued")
    )


async def test_a_publish_and_its_finished_run_wake_the_sweep_instead_of_waiting_a_tick(
    db,
) -> None:
    from sqlalchemy import update

    from app.db.models.background_job import BackgroundJob

    async def settle_jobs() -> None:
        await db.execute(
            update(BackgroundJob).where(BackgroundJob.status == "queued").values(status="succeeded")
        )

    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    suite = await service.create(ctx, agent.id, _suite_data(dataset, on_publish=True))
    assert await _queued_sweeps(db) == 0

    await AgentRegistryService(db).publish(ctx, agent.id)
    await AgentRegistryService(db).publish(ctx, agent.id)
    assert await _queued_sweeps(db) == 1

    await settle_jobs()
    now = datetime.now(UTC)
    await service.start_due(now=now)
    assert await _queued_sweeps(db) == 0
    await _finish_runs(db, Model(db))
    assert await _queued_sweeps(db) == 1
    await service.settle_finished(now=now + timedelta(seconds=1))
    # The second publish's result waits for the first; one runs per suite at a time.
    assert [result.status for result in await _results(db, suite.id)] == ["passed", "pending"]


async def test_an_environment_following_a_publish_is_a_promotion_onto_it(db) -> None:
    ctx = await _owner(db)
    agent, version = await _agent(db, ctx)
    dev = await AgentEnvironmentService(db).create(
        ctx, agent.id, EnvironmentCreate(name="dev", version_id=version.id, tracks_latest=True)
    )
    dataset = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    promoted = await service.create(
        ctx, agent.id, _suite_data(dataset, environment_id=dev.id, on_promotion=True)
    )
    both = await service.create(
        ctx,
        agent.id,
        _suite_data(dataset, environment_id=dev.id, on_publish=True, on_promotion=True),
    )
    pinned = await service.create(ctx, agent.id, _suite_data(dataset, on_promotion=True))

    await AgentRegistryService(db).publish(ctx, agent.id)

    [result] = await _results(db, promoted.id)
    assert (result.trigger, result.version_number, result.baseline_version_number) == (
        "promotion",
        2,
        1,
    )
    # One run for a suite watching both: the publish and the promotion are one version.
    assert [r.trigger for r in await _results(db, both.id)] == ["publish"]
    # Production is pinned, so the publish did not reach it.
    assert await _results(db, pinned.id) == []


async def test_promoting_a_version_onto_the_suites_environment_runs_it_against_the_one_replaced(
    db,
) -> None:
    ctx = await _owner(db)
    agent, version = await _agent(db, ctx)
    newer = AgentVersion(
        id=uuid.uuid4(),
        agent_id=agent.id,
        organization_id=ctx.organization_id,
        version=2,
        spec={"name": "Clerk"},
    )
    db.add(newer)
    await db.flush()
    environments = AgentEnvironmentService(db)
    staging = await environments.create(
        ctx, agent.id, EnvironmentCreate(name="staging", version_id=version.id)
    )
    qa = await environments.create(
        ctx, agent.id, EnvironmentCreate(name="qa", version_id=version.id)
    )
    dataset = await _dataset(db, ctx)
    suite = await EvalSuiteService(db).create(
        ctx, agent.id, _suite_data(dataset, environment_id=staging.id, on_promotion=True)
    )

    await environments.update(ctx, agent.id, qa.id, EnvironmentUpdate(version_id=newer.id))
    assert await _results(db, suite.id) == []

    await environments.update(ctx, agent.id, staging.id, EnvironmentUpdate(version_id=newer.id))
    [result] = await _results(db, suite.id)
    assert (result.trigger, result.version_number, result.baseline_version_number) == (
        "promotion",
        2,
        1,
    )


async def test_a_suite_naming_no_environment_watches_promotions_onto_the_default(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    newer = AgentVersion(
        id=uuid.uuid4(),
        agent_id=agent.id,
        organization_id=ctx.organization_id,
        version=2,
        spec={"name": "Clerk"},
    )
    db.add(newer)
    await db.flush()
    dataset = await _dataset(db, ctx)
    suite = await EvalSuiteService(db).create(
        ctx, agent.id, _suite_data(dataset, on_promotion=True)
    )
    environments = AgentEnvironmentService(db)
    production = next(
        env for env in await environments.list_for_agent(ctx, agent.id) if env.is_default
    )

    await environments.update(ctx, agent.id, production.id, EnvironmentUpdate(version_id=newer.id))

    [result] = await _results(db, suite.id)
    assert (result.trigger, result.version_number, result.baseline_version_number) == (
        "promotion",
        2,
        1,
    )


async def test_a_result_below_the_threshold_tells_the_owner_once_naming_the_failing_cases(
    db,
) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    suite = await service.create(
        ctx, agent.id, _suite_data(dataset, threshold=EvalSuiteThreshold(min_pass_rate=0.9))
    )
    half = Model(
        db, answer=lambda prompt: _FAIL if prompt in {"Question 1", "Question 3"} else _PASS
    )

    await service.run_now(ctx, agent.id, suite.id)
    await _finish_runs(db, half)
    await service.settle_finished(now=datetime.now(UTC))

    [result] = await _results(db, suite.id)
    assert result.status == "failed"
    assert result.summary is not None
    assert [r["code"] for r in result.summary["reasons"]] == ["pass_rate_below"]
    assert {case["input"] for case in result.summary["failing_cases"]} == {
        "Question 1",
        "Question 3",
    }
    [notice] = await _notifications(db, ctx.user_id)
    assert "Question 1" in notice.summary and "Question 3" in notice.summary
    assert "pass rate 50% is below 90%" in notice.summary
    assert notice.context_url is not None and str(result.eval_run_id) in notice.context_url

    await service.run_now(ctx, agent.id, suite.id)
    await _finish_runs(db, half)
    await service.settle_finished(now=datetime.now(UTC))
    assert len(await _notifications(db, ctx.user_id)) == 1

    await service.run_now(ctx, agent.id, suite.id)
    await _finish_runs(db, Model(db))
    await service.settle_finished(now=datetime.now(UTC))
    await service.run_now(ctx, agent.id, suite.id)
    await _finish_runs(db, half)
    await service.settle_finished(now=datetime.now(UTC))

    assert [r.status for r in await _results(db, suite.id)] == [
        "failed",
        "failed",
        "passed",
        "failed",
    ]
    assert len(await _notifications(db, ctx.user_id)) == 2


async def test_a_confirmed_regression_fails_the_suite_by_default(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    suite = await EvalSuiteService(db).create(ctx, agent.id, _suite_data(dataset, on_publish=True))
    published = await AgentRegistryService(db).publish(ctx, agent.id)

    def answer(prompt: str) -> str:
        return _PASS

    model = Model(db, answer=answer)
    service = EvalSuiteService(db)
    await service.start_due(now=datetime.now(UTC))
    [running] = await _results(db, suite.id)
    # The new version breaks "Question 2" every time it is asked; the old one never does.
    model.answer = lambda prompt: _PASS
    calls: list[tuple[str, Any]] = []

    async def execute(runner, ctx_, agent_id, prompt, **kw):
        calls.append((prompt, kw["candidate"]))
        broken = (
            isinstance(kw["candidate"], PublishedCandidate)
            and kw["candidate"].version_id == published.id
        )
        model.answer = lambda _p: _FAIL if broken and prompt == "Question 2" else _PASS
        return await model.execute(runner, ctx_, agent_id, prompt, **kw)

    assert running.eval_run_id is not None
    with patch.object(AgentRunnerService, "execute", new=execute):
        await EvalRunWorker(
            running.eval_run_id, ctx.organization_id, sessions=_sessions(db), sleep=AsyncMock()
        ).run()
    await service.settle_finished(now=datetime.now(UTC))

    [result] = await _results(db, suite.id)
    assert result.status == "failed"
    assert result.summary is not None
    assert result.summary["regressions_confirmed"] == 1
    assert [r["code"] for r in result.summary["reasons"]] == [
        "pass_rate_below",
        "regressions",
    ]
    assert result.summary["failing_cases"][0] == {
        "case_id": result.summary["failing_cases"][0]["case_id"],
        "input": "Question 2",
        "kind": "regression",
    }


async def test_a_bound_skill_changing_fires_the_suite_and_an_unrelated_one_does_not(db) -> None:
    ctx = await _owner(db)
    skills = SkillService(db)
    bound = await skills.create(ctx, name="refunds", description="Refund policy", content="30 days")
    unrelated = await skills.create(ctx, name="shipping", description="Shipping", content="2 days")
    agent, _ = await _agent(db, ctx, spec={"skill_ids": [str(bound.id)]})
    dataset = await _dataset(db, ctx)
    suite = await EvalSuiteService(db).create(
        ctx, agent.id, _suite_data(dataset, on_dependency_change=True)
    )

    await skills.update(ctx, unrelated.id, SkillUpdate(content="3 days"))
    assert await _results(db, suite.id) == []

    before = datetime.now(UTC)
    await skills.update(ctx, bound.id, SkillUpdate(content="45 days"))
    await skills.update(ctx, bound.id, SkillUpdate(content="30 days"))

    [result] = await _results(db, suite.id)
    assert result.trigger == "dependency"
    assert result.trigger_detail == {"kind": "skill", "id": str(bound.id)}
    # Due once the burst is over, so the second edit joined the first.
    assert result.due_at >= before + timedelta(minutes=9)
    assert await EvalSuiteService(db).start_due(now=before) == 0


async def test_a_specialists_skill_is_the_versions_too(db) -> None:
    ctx = await _owner(db)
    skill = await SkillService(db).create(
        ctx, name="refunds", description="Refunds", content="30 days"
    )
    delegation = {
        "id": "subagents",
        "enabled": True,
        "config": {
            "inline": [
                {
                    "name": "Refunds",
                    "description": "Refunds",
                    "instructions": "Answer refund questions.",
                    "skill_ids": [str(skill.id)],
                }
            ]
        },
    }
    agent, _ = await _agent(db, ctx, spec={"capabilities": [delegation]})
    dataset = await _dataset(db, ctx)
    suite = await EvalSuiteService(db).create(
        ctx, agent.id, _suite_data(dataset, on_dependency_change=True)
    )

    await SkillService(db).update(ctx, skill.id, SkillUpdate(content="45 days"))

    assert [r.trigger for r in await _results(db, suite.id)] == ["dependency"]


@pytest.mark.security
async def test_nothing_crosses_organizations(db) -> None:
    ctx = await _owner(db)
    stranger = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    suite = await service.create(ctx, agent.id, _suite_data(dataset))

    with pytest.raises(NotFoundError):
        await service.get(stranger, agent.id, suite.id)
    with pytest.raises(NotFoundError):
        await service.run_now(stranger, agent.id, suite.id)
    assert (await service.list_visible(stranger)).items == []
    own, _ = await _agent(db, stranger)
    # A suite id is not reachable through an agent of the other organization either.
    with pytest.raises(NotFoundError):
        await service.get(stranger, own.id, suite.id)


@pytest.mark.security
async def test_an_edit_grant_lets_an_operator_set_one_up_and_nothing_else_does(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    other, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    operator = await _member(db, ctx, OrgRoleName.OPERATOR)
    service = EvalSuiteService(db)

    with pytest.raises(NotFoundError):
        await service.create(operator, agent.id, _suite_data(dataset))
    grant = ResourceGrant(
        organization_id=ctx.organization_id,
        subject_user_id=operator.user_id,
        resource_type="agent",
        resource_id=agent.id,
        level=GrantLevel.READ.value,
    )
    db.add(grant)
    await db.flush()
    with pytest.raises(AuthorizationError):
        await service.create(operator, agent.id, _suite_data(dataset))
    grant.level = GrantLevel.EDIT.value
    await db.flush()

    created = await service.create(operator, agent.id, _suite_data(dataset))
    assert created.owner_user_id == operator.user_id
    with pytest.raises(NotFoundError):
        await service.create(operator, other.id, _suite_data(dataset))


@pytest.mark.security
@pytest.mark.parametrize("with_key", [False, True])
async def test_suite_owner_email_requires_directory_access(
    db: AsyncSession, with_key: bool
) -> None:
    owner = await _owner(db)
    agent, _ = await _agent(db, owner)
    service = EvalSuiteService(db)
    created = await service.create(owner, agent.id, _suite_data(await _dataset(db, owner)))
    assert created.owner_email is not None
    member = await _member(db, owner, OrgRoleName.BUILDER)
    scopes = frozenset({Perm.RUNS_VIEW, Perm.AGENTS_VIEW})
    if with_key:
        reader = replace(member, api_key_id=uuid.uuid4(), key_scopes=scopes)
        agent_reader = replace(reader, key_scopes=scopes | {Perm.AGENTS_CONFIGURATION})
        allowed = replace(
            agent_reader, key_scopes=scopes | {Perm.AGENTS_CONFIGURATION, Perm.MEMBERS_VIEW}
        )
    else:
        grants = ((Perm.RUNS_VIEW, Scope.ALL), (Perm.AGENTS_VIEW, Scope.SHARED))
        reader = replace(member, role=CUSTOM_ROLE, custom_role_id=uuid.uuid4(), role_perms=grants)
        agent_grants = (*grants, (Perm.AGENTS_CONFIGURATION, Scope.SHARED))
        agent_reader = replace(reader, role_perms=agent_grants)
        allowed = replace(agent_reader, role_perms=(*agent_grants, (Perm.MEMBERS_VIEW, Scope.ALL)))

    with patch("app.repositories.member.get_emails_for_users", new_callable=AsyncMock) as emails:
        [dashboard] = (await service.list_visible(reader)).items
        [listed] = (await service.list_for_agent(agent_reader, agent.id)).items
        detail = await service.get(agent_reader, agent.id, created.id)
        emails.assert_not_awaited()
    for row in (dashboard, listed, detail):
        assert row.id == created.id
        assert row.owner_email is None
    assert (await service.get(allowed, agent.id, created.id)).owner_email == created.owner_email


@pytest.mark.security
async def test_reading_suites_needs_permission_to_view_runs(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    viewer = await _member(db, ctx, OrgRoleName.VIEWER)

    with pytest.raises(AuthorizationError):
        await EvalSuiteService(db).list_for_agent(viewer, agent.id)


@pytest.mark.security
async def test_only_a_person_signed_in_as_themselves_saves_a_suite(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    scripted = replace(ctx, api_key_id=uuid.uuid4())

    with pytest.raises(AuthorizationError):
        await EvalSuiteService(db).create(scripted, agent.id, _suite_data(dataset))
    with (
        patch("app.services.eval_suite.current_impersonator", return_value=uuid.uuid4()),
        pytest.raises(AuthorizationError),
    ):
        await EvalSuiteService(db).create(ctx, agent.id, _suite_data(dataset))


@pytest.mark.security
async def test_a_dataset_the_saver_cannot_run_is_refused(db) -> None:
    ctx = await _owner(db)
    stranger = await _owner(db)
    agent, _ = await _agent(db, ctx)
    theirs = await _dataset(db, stranger)
    suite = await EvalSuiteService(db).create(ctx, agent.id, _suite_data(await _dataset(db, ctx)))

    with pytest.raises(NotFoundError):
        await EvalSuiteService(db).create(ctx, agent.id, _suite_data(theirs))
    with pytest.raises(NotFoundError):
        await EvalSuiteService(db).update(
            ctx, agent.id, suite.id, EvalSuiteUpdate(dataset_id=theirs.id)
        )


async def test_a_system_agent_has_no_suites(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    agent.kind = "judge"
    await db.flush()
    dataset = await _dataset(db, ctx)

    with pytest.raises(SystemAgentRestrictedError):
        await EvalSuiteService(db).create(ctx, agent.id, _suite_data(dataset))


async def test_a_suite_name_is_one_per_agent_and_an_environment_must_be_the_agents(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    other, other_version = await _agent(db, ctx)
    foreign = await AgentEnvironmentService(db).create(
        ctx, other.id, EnvironmentCreate(name="staging", version_id=other_version.id)
    )
    dataset = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    await service.create(ctx, agent.id, EvalSuiteCreate(name="nightly", dataset_id=dataset.id))

    with pytest.raises(AlreadyExistsError):
        await service.create(ctx, agent.id, EvalSuiteCreate(name="nightly", dataset_id=dataset.id))
    with pytest.raises(NotFoundError):
        await service.create(ctx, agent.id, _suite_data(dataset, environment_id=foreign.id))


@pytest.mark.security
async def test_a_run_past_the_budget_is_skipped_and_said(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=20)
    org = await db.get(Organization, ctx.organization_id)
    assert org is not None
    org.monthly_budget_usd = Decimal("0.10")
    await db.flush()
    suite = await EvalSuiteService(db).create(
        ctx, agent.id, _suite_data(dataset, schedule=EvalSuiteSchedule(cron="0 6 * * *"))
    )
    row = await db.get(EvalSuite, suite.id)
    assert row is not None and row.next_fire_at is not None

    await _sweep(db, Model(db), now=row.next_fire_at)

    [result] = await _results(db, suite.id)
    assert (result.status, result.reason) == ("skipped", "budget")
    assert result.eval_run_id is None
    [notice] = await _notifications(db, ctx.user_id)
    assert "did not run" in notice.summary


async def test_a_run_over_the_suites_ceiling_is_skipped_and_refused_by_hand(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=20)
    service = EvalSuiteService(db)
    suite = await service.create(
        ctx, agent.id, _suite_data(dataset, on_publish=True, max_run_usd=Decimal("0.10"))
    )

    with pytest.raises(BadRequestError) as refused:
        await service.run_now(ctx, agent.id, suite.id)
    assert refused.value.details is not None and refused.value.details["reason"] == "over_cost_cap"

    await AgentRegistryService(db).publish(ctx, agent.id)
    await service.start_due(now=datetime.now(UTC))
    [result] = await _results(db, suite.id)
    assert (result.status, result.reason) == ("skipped", "over_cost_cap")


async def test_a_legacy_ai_flag_does_not_skip_a_judged_suite(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    judged = await _dataset(db, ctx, checks=[{"type": "judge", "criterion": "Cites the policy"}])
    checked = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    one = await service.create(ctx, agent.id, _suite_data(judged, on_publish=True))
    two = await service.create(ctx, agent.id, _suite_data(checked, on_publish=True))

    await AgentRegistryService(db).publish(ctx, agent.id)
    await _sweep(db, Model(db), now=datetime.now(UTC))

    [skipped] = await _results(db, one.id)
    [ran] = await _results(db, two.id)
    assert skipped.status != "skipped"
    assert skipped.reason != "ai_assistance_off"
    assert skipped.eval_run_id is not None
    assert ran.status == "passed"


async def test_a_suite_whose_owner_left_pauses_and_says_why(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    builder = await _member(db, ctx, OrgRoleName.BUILDER)
    suite = await EvalSuiteService(db).create(
        builder, agent.id, _suite_data(dataset, on_publish=True)
    )

    await db.execute(
        delete(OrganizationMember).where(
            OrganizationMember.organization_id == ctx.organization_id,
            OrganizationMember.user_id == builder.user_id,
        )
    )
    await AgentRegistryService(db).publish(ctx, agent.id)
    await EvalSuiteService(db).start_due(now=datetime.now(UTC))

    row = await db.get(EvalSuite, suite.id)
    assert row is not None
    assert (row.is_active, row.paused_reason) == (False, "owner_inactive")
    [result] = await _results(db, suite.id)
    assert (result.status, result.reason) == ("skipped", "owner_inactive")
    audits = (
        await db.execute(
            select(func.count()).where(
                AppAdminAuditLog.action == "eval_suite.disabled",
                AppAdminAuditLog.organization_id == ctx.organization_id,
            )
        )
    ).scalar_one()
    assert audits == 1


async def test_a_suite_on_an_unpublished_agent_says_there_is_nothing_to_check(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    suite = await service.create(
        ctx, agent.id, _suite_data(dataset, schedule=EvalSuiteSchedule(cron="0 6 * * *"))
    )
    agent.current_version_id = None
    await db.flush()
    row = await db.get(EvalSuite, suite.id)
    assert row is not None and row.next_fire_at is not None

    await service.fire_schedules(now=row.next_fire_at)

    [result] = await _results(db, suite.id)
    assert (result.status, result.reason) == ("skipped", "not_published")
    with pytest.raises(BadRequestError):
        await service.run_now(ctx, agent.id, suite.id)
    with pytest.raises(BadRequestError):
        await service.estimate(ctx, agent.id, EvalSuiteEstimateRequest(dataset_id=dataset.id))


async def test_a_suite_already_running_is_not_run_again_by_hand(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    suite = await service.create(ctx, agent.id, _suite_data(dataset))
    await service.run_now(ctx, agent.id, suite.id)

    with pytest.raises(EvalSuiteNotRunnableError) as refused:
        await service.run_now(ctx, agent.id, suite.id)
    assert refused.value.details == {"suite_id": suite.id, "reason": "running"}


async def test_a_cancelled_eval_run_leaves_the_result_inconclusive_and_the_suite_free(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    suite = await service.create(ctx, agent.id, _suite_data(dataset))
    started = await service.run_now(ctx, agent.id, suite.id)
    assert started.eval_run_id is not None
    # Its job withdrawn from the queue before a worker took it.
    await RunReaperService(db).settle_lost_eval(
        started.eval_run_id, organization_id=ctx.organization_id, why="cancelled"
    )

    await service.settle_finished(now=datetime.now(UTC))

    [result] = await _results(db, suite.id)
    assert (result.status, result.reason) == ("inconclusive", "cancelled")
    assert result.summary is not None
    assert result.summary["message"] == "Its eval run was cancelled."
    again = await service.run_now(ctx, agent.id, suite.id)
    assert again.eval_run_id not in (None, started.eval_run_id)


async def test_a_run_graded_under_other_scoring_than_the_suite_reads_is_no_baseline(db) -> None:
    """A guard whose pin moved onto new scoring is held to its own numbers once, not
    compared with a pass graded the old way - which would only come out inconclusive."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    created = await service.create(
        ctx, agent.id, _suite_data(dataset, schedule=EvalSuiteSchedule(cron="0 6 * * *"))
    )
    suite = await db.get(EvalSuite, created.id)
    assert suite is not None and suite.next_fire_at is not None
    day = suite.next_fire_at

    await _sweep(db, Model(db), now=day)
    suite.pinned_dataset_version = dataset.latest_version
    suite.pinned_scoring = DatasetScoring.model_validate(
        {**dataset.scoring, "trajectory": {"enabled": False, "required": False}}
    ).model_dump(mode="json")
    await db.flush()
    await _sweep(db, Model(db), now=day + timedelta(days=1))
    await _sweep(db, Model(db), now=day + timedelta(days=2))

    first, second, third = await _results(db, suite.id)
    assert [r.status for r in (first, second, third)] == ["passed", "passed", "passed"]
    assert second.baseline_eval_run_id is None
    assert third.baseline_eval_run_id == second.eval_run_id


async def test_an_eval_run_that_failed_ends_the_result_in_error(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    suite = await service.create(ctx, agent.id, _suite_data(dataset))
    started = await service.run_now(ctx, agent.id, suite.id)
    assert started.eval_run_id is not None
    await RunReaperService(db).settle_lost_eval(
        started.eval_run_id, organization_id=ctx.organization_id, why="worker killed"
    )

    await service.settle_finished(now=datetime.now(UTC))

    [result] = await _results(db, suite.id)
    assert (result.status, result.reason) == ("error", "failed")
    assert result.summary is not None
    assert result.summary["message"] == "This eval's job ended before the run did. Run it again."


async def test_the_estimate_prices_a_run_a_paired_run_and_a_month(db) -> None:
    ctx = await _owner(db)
    agent, version = await _agent(db, ctx)
    newer = AgentVersion(
        id=uuid.uuid4(),
        agent_id=agent.id,
        organization_id=ctx.organization_id,
        version=2,
        spec={"name": "Clerk"},
    )
    db.add(newer)
    await db.flush()
    agent.current_version_id = newer.id
    await db.flush()
    dataset = await _dataset(db, ctx)

    estimate = await EvalSuiteService(db).estimate(
        ctx,
        agent.id,
        EvalSuiteEstimateRequest(
            dataset_id=dataset.id, schedule=EvalSuiteSchedule(cron="0 6 * * *")
        ),
    )

    assert estimate.run.cases == 4
    assert estimate.paired_run is not None and len(estimate.paired_run.arms) == 2
    assert estimate.fires_per_month == 30
    assert estimate.monthly_usd == (estimate.run.total_usd + estimate.run.rerun_ceiling_usd) * 30
    assert version.version == 1


async def test_an_edit_takes_the_suite_over_and_is_audited(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    other = await _dataset(db, ctx)
    builder = await _member(db, ctx, OrgRoleName.BUILDER)
    service = EvalSuiteService(db)
    suite = await service.create(
        ctx, agent.id, _suite_data(dataset, schedule=EvalSuiteSchedule(cron="0 6 * * *"))
    )

    updated = await service.update(
        builder,
        agent.id,
        suite.id,
        EvalSuiteUpdate(
            name="renamed",
            description="Checked nightly",
            dataset_id=other.id,
            threshold=EvalSuiteThreshold(min_pass_rate=0.8, max_p95_rise=0.5),
            on_publish=True,
            schedule=None,
            max_run_usd=Decimal("2"),
        ),
    )

    assert updated.owner_user_id == builder.user_id
    assert (updated.name, updated.dataset_id, updated.on_publish) == ("renamed", other.id, True)
    assert updated.schedule is None and updated.next_fire_at is None
    assert updated.threshold.min_pass_rate == 0.8 and updated.threshold.max_p95_rise == 0.5
    assert updated.max_run_usd == Decimal("2")
    listed = await service.list_for_agent(ctx, agent.id)
    assert [item.name for item in listed.items] == ["renamed"]
    assert listed.items[0].owner_email is not None

    await service.delete(ctx, agent.id, suite.id)
    assert (await service.list_for_agent(ctx, agent.id)).items == []
    actions = (
        (
            await db.execute(
                select(AppAdminAuditLog.action).where(
                    AppAdminAuditLog.organization_id == ctx.organization_id
                )
            )
        )
        .scalars()
        .all()
    )
    assert {"eval_suite.created", "eval_suite.updated", "eval_suite.deleted"} <= set(actions)


async def test_the_results_list_is_newest_first(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    suite = await service.create(ctx, agent.id, _suite_data(dataset))
    await service.run_now(ctx, agent.id, suite.id)
    await _finish_runs(db, Model(db))
    await service.settle_finished(now=datetime.now(UTC))
    second = await service.run_now(ctx, agent.id, suite.id)

    page = await service.results(ctx, agent.id, suite.id)

    assert page.total == 2
    assert page.items[0].id == second.id
    read = await service.get(ctx, agent.id, suite.id)
    assert read.open_result is not None and read.open_result.id == second.id


async def _role(db: AsyncSession, ctx: AuthContext, user_id: uuid.UUID, role: OrgRoleName) -> None:
    member = (
        await db.execute(
            select(OrganizationMember).where(
                OrganizationMember.organization_id == ctx.organization_id,
                OrganizationMember.user_id == user_id,
            )
        )
    ).scalar_one()
    member.role = role.value
    await db.flush()


async def test_an_owner_who_lost_access_after_an_incomparable_result_pauses_the_suite(
    db,
) -> None:
    """The pair the suite would run is priced as its owner: a refusal there pauses the
    suite as any start refused for want of access does, not fails it every time."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    builder = await _member(db, ctx, OrgRoleName.BUILDER)
    service = EvalSuiteService(db)
    created = await service.create(
        builder,
        agent.id,
        _suite_data(
            dataset, schedule=EvalSuiteSchedule(cron="0 6 * * *"), max_run_usd=Decimal("5")
        ),
    )
    suite = await db.get(EvalSuite, created.id)
    assert suite is not None and suite.next_fire_at is not None
    day = suite.next_fire_at
    real = EvalRunService.compare

    async def judged_anew(self, reader, run_id, *, include_criteria=True):
        read = await real(self, reader, run_id, include_criteria=include_criteria)
        return read.model_copy(
            update={"verdict": "invalid", "invalid_reason": "A different judge graded it."}
        )

    await _sweep(db, Model(db), now=day)
    with patch.object(EvalRunService, "compare", new=judged_anew):
        await _sweep(db, Model(db), now=day + timedelta(days=1))
    await _role(db, ctx, builder.user_id, OrgRoleName.VIEWER)
    await _sweep(db, Model(db), now=day + timedelta(days=2))

    await db.refresh(suite)
    assert (suite.is_active, suite.paused_reason) == (False, "owner_lacks_access")
    *_, third = await _results(db, suite.id)
    assert (third.status, third.reason) == ("error", "owner_lacks_access")


async def test_an_owner_who_lost_access_pauses_the_suite_and_hears_why(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    builder = await _member(db, ctx, OrgRoleName.BUILDER)
    suite = await EvalSuiteService(db).create(
        builder, agent.id, _suite_data(dataset, on_publish=True)
    )
    await _role(db, ctx, builder.user_id, OrgRoleName.VIEWER)

    await AgentRegistryService(db).publish(ctx, agent.id)
    await EvalSuiteService(db).start_due(now=datetime.now(UTC))

    row = await db.get(EvalSuite, suite.id)
    assert row is not None and (row.is_active, row.paused_reason) == (False, "owner_lacks_access")
    [result] = await _results(db, suite.id)
    assert (result.status, result.reason) == ("error", "owner_lacks_access")
    [notice] = await _notifications(db, builder.user_id)
    assert "did not run" in notice.summary


async def test_a_result_whose_version_is_gone_is_skipped(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    suite = await EvalSuiteService(db).create(ctx, agent.id, _suite_data(dataset, on_publish=True))
    await AgentRegistryService(db).publish(ctx, agent.id)
    [waiting] = await _results(db, suite.id)
    waiting.agent_version_id = None
    await db.flush()

    await EvalSuiteService(db).start_due(now=datetime.now(UTC))

    [result] = await _results(db, suite.id)
    assert (result.status, result.reason) == ("skipped", "version_gone")


async def test_a_run_whose_eval_run_is_gone_ends_in_error(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    suite = await service.create(ctx, agent.id, _suite_data(dataset))
    started = await service.run_now(ctx, agent.id, suite.id)
    [running] = await _results(db, suite.id)
    running.eval_run_id = None
    await db.flush()

    await service.settle_finished(now=datetime.now(UTC))

    [result] = await _results(db, suite.id)
    assert result.id == started.id
    assert (result.status, result.reason) == ("error", "run_gone")


async def test_a_run_whose_runner_left_or_lost_access_ends_in_error(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    gone = await _member(db, ctx, OrgRoleName.BUILDER)
    demoted = await _member(db, ctx, OrgRoleName.BUILDER)
    service = EvalSuiteService(db)
    first = await service.create(gone, agent.id, _suite_data(dataset))
    second = await service.create(demoted, agent.id, _suite_data(dataset))
    await service.run_now(gone, agent.id, first.id)
    await service.run_now(demoted, agent.id, second.id)
    await _finish_runs(db, Model(db))
    await db.execute(delete(OrganizationMember).where(OrganizationMember.user_id == gone.user_id))
    await _role(db, ctx, demoted.user_id, OrgRoleName.MEMBER)

    await service.settle_finished(now=datetime.now(UTC))

    [left] = await _results(db, first.id)
    [refused] = await _results(db, second.id)
    assert (left.status, left.reason) == ("error", "owner_inactive")
    assert (refused.status, refused.reason) == ("error", "owner_lacks_access")
    for suite_id, reason in ((first.id, "owner_inactive"), (second.id, "owner_lacks_access")):
        row = await db.get(EvalSuite, suite_id)
        assert row is not None
        await db.refresh(row)
        assert (row.is_active, row.paused_reason) == (False, reason)


async def test_a_hand_run_by_someone_who_left_does_not_pause_the_owners_suite(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    gone = await _member(db, ctx, OrgRoleName.BUILDER)
    service = EvalSuiteService(db)
    suite = await service.create(ctx, agent.id, _suite_data(dataset))
    await service.run_now(gone, agent.id, suite.id)
    await _finish_runs(db, Model(db))
    await db.execute(delete(OrganizationMember).where(OrganizationMember.user_id == gone.user_id))

    await service.settle_finished(now=datetime.now(UTC))

    [result] = await _results(db, suite.id)
    assert (result.status, result.reason) == ("error", "owner_inactive")
    assert (await service.get(ctx, agent.id, suite.id)).is_active


async def test_at_most_twenty_failing_cases_are_named(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=22)
    service = EvalSuiteService(db)
    suite = await service.create(
        ctx, agent.id, _suite_data(dataset, threshold=EvalSuiteThreshold(min_pass_rate=0.5))
    )
    await service.run_now(ctx, agent.id, suite.id)
    await _finish_runs(db, Model(db, answer=lambda prompt: _FAIL))
    await service.settle_finished(now=datetime.now(UTC))

    [result] = await _results(db, suite.id)
    assert result.summary is not None and len(result.summary["failing_cases"]) == 20


async def test_a_run_within_the_ceiling_starts(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    staging = await AgentEnvironmentService(db).create(
        ctx, agent.id, EnvironmentCreate(name="staging", version_id=agent.current_version_id)
    )
    service = EvalSuiteService(db)
    suite = await service.create(
        ctx,
        agent.id,
        _suite_data(dataset, environment_id=staging.id, max_run_usd=Decimal("5")),
    )

    started = await service.run_now(ctx, agent.id, suite.id)

    assert (started.status, started.version_number, started.environment_id) == (
        "running",
        1,
        staging.id,
    )
    moved = await service.update(ctx, agent.id, suite.id, EvalSuiteUpdate(environment_id=None))
    assert moved.environment_id is None
    back = await service.update(ctx, agent.id, suite.id, EvalSuiteUpdate(environment_id=staging.id))
    assert back.environment_name == "staging"


async def _settle_failed_cases(db: AsyncSession, ctx: AuthContext, agent: Agent, dataset: Dataset):
    """A suite whose last result named failing cases, read back by the caller."""
    service = EvalSuiteService(db)
    suite = await service.create(
        ctx, agent.id, _suite_data(dataset, threshold=EvalSuiteThreshold(min_pass_rate=0.9))
    )
    await service.run_now(ctx, agent.id, suite.id)
    await _finish_runs(db, Model(db, answer=lambda prompt: _FAIL))
    await service.settle_finished(now=datetime.now(UTC))
    return suite


@pytest.mark.security
async def test_a_reader_who_cannot_open_the_dataset_reads_no_case_of_it(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    suite = await _settle_failed_cases(db, ctx, agent, dataset)
    # A key issued to read runs and agents, and nothing of datasets.
    narrow = replace(
        ctx,
        api_key_id=uuid.uuid4(),
        key_scopes=frozenset({Perm.RUNS_VIEW, Perm.AGENTS_VIEW, Perm.AGENTS_CONFIGURATION}),
    )
    service = EvalSuiteService(db)

    own = await service.get(ctx, agent.id, suite.id)
    assert own.last_result is not None and own.last_result.summary is not None
    assert own.last_result.summary.failing_cases

    reads = [
        (await service.get(narrow, agent.id, suite.id)).last_result,
        (await service.list_for_agent(narrow, agent.id)).items[0].last_result,
        (await service.list_visible(narrow)).items[0].last_result,
        (await service.results(narrow, agent.id, suite.id)).items[0],
    ]
    for result in reads:
        assert result is not None and result.summary is not None
        assert result.summary.failing_cases == []
    assert (await service.get(narrow, agent.id, suite.id)).dataset_name is None


async def test_a_run_in_which_nothing_could_be_graded_is_inconclusive(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    suite = await service.create(ctx, agent.id, _suite_data(dataset))
    await service.run_now(ctx, agent.id, suite.id)
    await _finish_runs(db, Model(db))

    ungraded = ArmSummaryRead(
        cases=4,
        passed=0,
        failed=0,
        incomplete=4,
        ungraded=0,
        pass_rate=None,
        first_pass_rate=None,
        cost_usd=Decimal("0.04"),
        cost_per_pass_usd=None,
        avg_tokens=None,
        p50_ms=None,
        p95_ms=None,
    )
    real = EvalRunService.get

    async def nothing_graded(self, reader, run_id):
        read = await real(self, reader, run_id)
        arms = [arm.model_copy(update={"summary": ungraded}) for arm in read.arms]
        return read.model_copy(update={"arms": arms})

    with patch.object(EvalRunService, "get", new=nothing_graded):
        await service.settle_finished(now=datetime.now(UTC))

    [result] = await _results(db, suite.id)
    assert (result.status, result.reason) == ("inconclusive", None)
    assert result.summary is not None
    assert [r["code"] for r in result.summary["reasons"]] == ["nothing_graded"]


async def test_a_result_queued_as_its_suite_was_paused_never_starts(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    suite = await EvalSuiteService(db).create(ctx, agent.id, _suite_data(dataset, on_publish=True))
    await AgentRegistryService(db).publish(ctx, agent.id)
    # The pause committed after the publish read the suite as running.
    row = await db.get(EvalSuite, suite.id)
    assert row is not None
    row.is_active = False
    await db.flush()

    started = await EvalSuiteService(db).start_due(now=datetime.now(UTC))

    assert started == 0
    assert await _results(db, suite.id) == []


async def test_a_start_that_fails_unexpectedly_ends_that_result_and_spares_the_rest(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    other, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    broken = await service.create(ctx, agent.id, _suite_data(dataset, on_publish=True))
    fine = await service.create(ctx, other.id, _suite_data(dataset, on_publish=True))
    await AgentRegistryService(db).publish(ctx, agent.id)
    await AgentRegistryService(db).publish(ctx, other.id)
    real = EvalRunService.start

    async def start(self, owner, agent_id, request, **kwargs):
        if agent_id == agent.id:
            raise ConfigurationError(message="The provider is not configured")
        return await real(self, owner, agent_id, request, **kwargs)

    with patch.object(EvalRunService, "start", new=start):
        assert await service.start_due(now=datetime.now(UTC)) == 1

    [failed] = await _results(db, broken.id)
    [running] = await _results(db, fine.id)
    assert (failed.status, failed.reason) == ("error", "start_failed")
    assert failed.summary is not None
    assert failed.summary["message"] == "The provider is not configured"
    assert running.status == "running"


async def test_a_settlement_that_fails_unexpectedly_ends_that_result_in_error(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    suite = await service.create(ctx, agent.id, _suite_data(dataset))
    await service.run_now(ctx, agent.id, suite.id)
    await _finish_runs(db, Model(db))

    with patch.object(EvalRunService, "compare", new=AsyncMock(side_effect=RuntimeError("bug"))):
        await service.settle_finished(now=datetime.now(UTC))

    [result] = await _results(db, suite.id)
    # An unplanned failure's own text is the server's, so the result keeps none.
    assert (result.status, result.reason, result.summary) == ("error", "settle_failed", None)


async def test_a_case_that_breaks_overnight_on_the_same_version_fails_the_daily_suite(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    created = await service.create(
        ctx, agent.id, _suite_data(dataset, schedule=EvalSuiteSchedule(cron="0 6 * * *"))
    )
    suite = await db.get(EvalSuite, created.id)
    assert suite is not None and suite.next_fire_at is not None
    day = suite.next_fire_at

    await _sweep(db, Model(db), now=day)
    # The provider changed the model overnight: one case now fails every time.
    drifted = Model(db, answer=lambda prompt: _FAIL if prompt == "Question 2" else _PASS)
    await _sweep(db, drifted, now=day + timedelta(days=1))

    # Nothing changes on the third day: the case is still broken.
    await _sweep(db, drifted, now=day + timedelta(days=2))

    first, second, third = await _results(db, suite.id)
    assert (first.status, second.status, third.status) == ("passed", "failed", "failed")
    assert second.summary is not None
    assert second.summary["regressions_confirmed"] == 1
    assert second.summary["baseline_run_id"] == str(first.eval_run_id)
    assert second.summary["failing_cases"][0]["kind"] == "regression"
    # Measured against the last good day, not against yesterday's failure.
    assert third.summary is not None
    assert third.summary["baseline_run_id"] == str(first.eval_run_id)
    assert third.summary["regressions_confirmed"] == 1
    # One notice for the run of failures, on the day it began.
    assert (second.notified_at is not None, third.notified_at) == (True, None)
    assert len(await _notifications(db, ctx.user_id)) == 1


async def test_a_suite_moved_to_another_dataset_is_not_measured_against_the_old_one(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    first = await _dataset(db, ctx)
    second = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    suite = await service.create(ctx, agent.id, _suite_data(first))
    await service.run_now(ctx, agent.id, suite.id)
    await _finish_runs(db, Model(db))
    await service.settle_finished(now=datetime.now(UTC))
    await service.update(ctx, agent.id, suite.id, EvalSuiteUpdate(dataset_id=second.id))

    rerun = await service.run_now(ctx, agent.id, suite.id)

    assert rerun.baseline_eval_run_id is None


@pytest.mark.security
async def test_saving_a_suite_needs_permission_to_run_the_agent(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    real = resolve_access

    async def no_run(db_, ctx_, resource, perm, **kwargs):
        return False if perm is Perm.AGENTS_RUN else await real(db_, ctx_, resource, perm, **kwargs)

    with (
        patch("app.services.eval_suite.resolve_access", new=no_run),
        pytest.raises(AuthorizationError, match="permission to run it"),
    ):
        await EvalSuiteService(db).create(ctx, agent.id, _suite_data(dataset))


async def test_a_suite_on_an_environment_being_removed_pauses_and_says_why(db) -> None:
    ctx = await _owner(db)
    agent, version = await _agent(db, ctx)
    environments = AgentEnvironmentService(db)
    staging = await environments.create(
        ctx, agent.id, EnvironmentCreate(name="staging", version_id=version.id)
    )
    dataset = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    suite = await service.create(ctx, agent.id, _suite_data(dataset, environment_id=staging.id))
    paused_already = await service.create(
        ctx, agent.id, _suite_data(dataset, environment_id=staging.id)
    )
    await service.update(ctx, agent.id, paused_already.id, EvalSuiteUpdate(is_active=False))

    await environments.delete(ctx, agent.id, staging.id)

    row = await db.get(EvalSuite, suite.id)
    assert row is not None
    await db.refresh(row)
    assert (row.is_active, row.paused_reason, row.environment_id) == (
        False,
        "environment_gone",
        None,
    )
    # One paused by hand is marked too: resumed as it is, it would quietly move
    # onto the agent's current version.
    kept = await db.get(EvalSuite, paused_already.id)
    assert kept is not None
    await db.refresh(kept)
    assert kept.paused_reason == "environment_gone"
    with pytest.raises(BadRequestError, match="Choose the one this suite checks"):
        await service.update(ctx, agent.id, kept.id, EvalSuiteUpdate(is_active=True))
    resumed = await service.update(
        ctx, agent.id, kept.id, EvalSuiteUpdate(is_active=True, environment_id=None)
    )
    assert (resumed.is_active, resumed.paused_reason, resumed.environment_id) == (True, None, None)


async def test_a_case_no_scorer_decided_keeps_the_suite_from_passing_and_says_which(db) -> None:
    """A reference answer nothing compares with: the cases graded all pass, the suite does not."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)
    await DatasetService(db).add_case(
        ctx,
        dataset.id,
        DatasetCaseCreate(input="Name one primary colour.", reference_answer="Red."),
    )
    service = EvalSuiteService(db)
    suite = await service.create(
        ctx,
        agent.id,
        _suite_data(dataset, threshold=EvalSuiteThreshold(min_pass_rate=0.9)),
    )
    await service.run_now(ctx, agent.id, suite.id)
    await _finish_runs(db, Model(db))

    await service.settle_finished(now=datetime.now(UTC))

    [result] = await _results(db, suite.id)
    assert result.status == "inconclusive"
    assert result.summary is not None
    assert result.summary["pass_rate"] == 1.0
    assert [(r["code"], r["value"]) for r in result.summary["reasons"]] == [("ungraded", 1.0)]
    assert [(c["input"], c["kind"]) for c in result.summary["failing_cases"]] == [
        ("Name one primary colour.", "ungraded")
    ]
    [notice] = await _notifications(db, ctx.user_id)
    assert "could not decide" in notice.summary and "Name one primary colour." in notice.summary


@pytest.mark.security
async def test_a_result_shows_its_cases_by_the_dataset_it_checked_not_the_suites_current_one(
    db,
) -> None:
    """Moved onto a dataset its reader may open, a suite does not open the old one's cases."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    old = await _dataset(db, ctx)
    new = await _dataset(db, ctx)
    suite = await _settle_failed_cases(db, ctx, agent, old)
    service = EvalSuiteService(db)
    await service.update(ctx, agent.id, suite.id, EvalSuiteUpdate(dataset_id=new.id))
    [before] = (await service.results(ctx, agent.id, suite.id)).items
    assert before.summary is not None and before.summary.failing_cases

    # Nobody may open a dataset that is gone; the suite's current one is still there.
    await db.delete(old)
    await db.flush()

    [after] = (await service.results(ctx, agent.id, suite.id)).items
    last = (await service.get(ctx, agent.id, suite.id)).last_result
    assert after.summary is not None and after.summary.failing_cases == []
    assert last is not None and last.summary is not None and last.summary.failing_cases == []


async def test_moving_a_suite_to_another_dataset_drops_the_run_waiting_on_the_old_one(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    first = await _dataset(db, ctx)
    second = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    created = await service.create(
        ctx, agent.id, _suite_data(first, schedule=EvalSuiteSchedule(cron="0 6 * * *"))
    )
    suite = await db.get(EvalSuite, created.id)
    assert suite is not None and suite.next_fire_at is not None
    await service.fire_schedules(now=suite.next_fire_at)
    assert [r.status for r in await _results(db, suite.id)] == ["pending"]

    await service.update(ctx, agent.id, suite.id, EvalSuiteUpdate(dataset_id=first.id))
    assert [r.status for r in await _results(db, suite.id)] == ["pending"]
    await service.update(ctx, agent.id, suite.id, EvalSuiteUpdate(dataset_id=second.id))

    assert await _results(db, suite.id) == []


async def test_a_run_due_while_the_suite_is_running_waits_for_it_to_settle(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    created = await service.create(
        ctx, agent.id, _suite_data(dataset, schedule=EvalSuiteSchedule(cron="0 6 * * *"))
    )
    suite = await db.get(EvalSuite, created.id)
    assert suite is not None and suite.next_fire_at is not None
    due = suite.next_fire_at
    await service.run_now(ctx, agent.id, suite.id)
    await service.fire_schedules(now=due)

    assert await service.start_due(now=due) == 0
    assert sorted(r.status for r in await _results(db, suite.id)) == ["pending", "running"]
    # A sweep that claimed the result before the press committed, then waited on the
    # suite's lock, finds the run started meanwhile and leaves its result waiting.
    [pending] = [r for r in await _results(db, suite.id) if r.status == "pending"]
    assert await service._start(pending, now=due) is False
    assert pending.status == "pending"

    await _finish_runs(db, Model(db))
    await service.settle_finished(now=due)
    assert await service.start_due(now=due + timedelta(seconds=1)) == 1


@pytest.mark.parametrize(("ceiling", "paired"), [("0.15", False), ("0.30", True)])
async def test_after_an_incomparable_result_a_pair_runs_only_within_the_suites_ceiling(
    db, ceiling: str, paired: bool
) -> None:
    """Both sides would cost more than the suite allows where the candidate alone would not:
    it runs alone, held to its own numbers, rather than being skipped every time."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    created = await service.create(
        ctx,
        agent.id,
        _suite_data(dataset, schedule=EvalSuiteSchedule(cron="0 6 * * *")),
    )
    suite = await db.get(EvalSuite, created.id)
    assert suite is not None and suite.next_fire_at is not None
    day = suite.next_fire_at
    real = EvalRunService.compare

    async def judged_anew(self, reader, run_id, *, include_criteria=True):
        read = await real(self, reader, run_id, include_criteria=include_criteria)
        return read.model_copy(
            update={"verdict": "invalid", "invalid_reason": "A different judge graded it."}
        )

    await _sweep(db, Model(db), now=day)
    with patch.object(EvalRunService, "compare", new=judged_anew):
        await _sweep(db, Model(db), now=day + timedelta(days=1))
    # A cent a case: with reruns one side is $0.12, the pair $0.24. Graded anew, the
    # earlier answers cannot stand in for the pair's second side.
    suite.max_run_usd = Decimal(ceiling)
    await db.flush()
    with patch.object(EvalRunService, "_cached", new=AsyncMock(return_value=None)):
        await _sweep(db, Model(db), now=day + timedelta(days=2))

    *_, third = await _results(db, suite.id)
    assert third.status == "passed" and third.eval_run_id is not None
    run = await service.evals.get(ctx, third.eval_run_id)
    stored = await db.get(EvalRun, third.eval_run_id)
    assert stored is not None and stored.quoted_usd == Decimal(ceiling)
    told = [n for n in await _notifications(db, ctx.user_id) if "Not compared" in n.summary]
    if paired:
        assert (run.paired, third.reason, told) == (True, None, [])
        return
    assert (run.paired, [arm.role for arm in run.arms]) == (False, ["candidate"])
    assert third.reason == "not_compared_cost_cap"
    assert third.summary is not None and third.summary["message"] == (
        "Not compared: running the earlier version too would exceed the suite's cost cap."
    )
    assert len(told) == 1


async def test_after_a_result_that_could_not_be_compared_the_next_run_sets_a_new_reference(
    db,
) -> None:
    """A judge republished since the last good run makes the next result inconclusive,
    once: the run after it measures the version beside itself, graded the way it is
    now, and, passing, becomes the reference."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    created = await service.create(
        ctx, agent.id, _suite_data(dataset, schedule=EvalSuiteSchedule(cron="0 6 * * *"))
    )
    suite = await db.get(EvalSuite, created.id)
    assert suite is not None and suite.next_fire_at is not None
    day = suite.next_fire_at
    real = EvalRunService.compare

    async def judged_anew(self, reader, run_id, *, include_criteria=True):
        read = await real(self, reader, run_id, include_criteria=include_criteria)
        return read.model_copy(
            update={"verdict": "invalid", "invalid_reason": "A different judge graded it."}
        )

    await _sweep(db, Model(db), now=day)
    with patch.object(EvalRunService, "compare", new=judged_anew):
        await _sweep(db, Model(db), now=day + timedelta(days=1))
    await _sweep(db, Model(db), now=day + timedelta(days=2))
    await _sweep(db, Model(db), now=day + timedelta(days=3))

    first, second, third, fourth = await _results(db, suite.id)
    assert [r.status for r in (first, second, third, fourth)] == [
        "passed",
        "inconclusive",
        "passed",
        "passed",
    ]
    assert second.baseline_eval_run_id == first.eval_run_id
    assert third.baseline_eval_run_id is None and third.eval_run_id is not None
    beside = await service.evals.get(ctx, third.eval_run_id)
    assert beside.paired and [arm.role for arm in beside.arms] == ["candidate", "baseline"]
    assert fourth.baseline_eval_run_id == third.eval_run_id


@pytest.mark.security
async def test_an_owner_who_can_no_longer_read_runs_starts_no_run(db) -> None:
    """A Member still runs the agent and the dataset, but starting an eval needs
    runs:view - so the scheduled run is refused before anything is spent."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    builder = await _member(db, ctx, OrgRoleName.BUILDER)
    suite = await EvalSuiteService(db).create(
        builder, agent.id, _suite_data(dataset, on_publish=True)
    )
    await _role(db, ctx, builder.user_id, OrgRoleName.MEMBER)

    await AgentRegistryService(db).publish(ctx, agent.id)
    await EvalSuiteService(db).start_due(now=datetime.now(UTC))

    row = await db.get(EvalSuite, suite.id)
    assert row is not None and (row.is_active, row.paused_reason) == (False, "owner_lacks_access")
    [result] = await _results(db, suite.id)
    assert (result.status, result.reason) == ("error", "owner_lacks_access")
    assert (await db.scalar(select(func.count()).select_from(EvalRun))) == 0


async def test_a_first_all_failed_measurement_sets_a_nonpassing_baseline(db: AsyncSession) -> None:
    ctx = await _owner(db)
    agent, version = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    service = EvalSuiteService(db)
    suite = await service.create(
        ctx, agent.id, _suite_data(dataset, threshold=EvalSuiteThreshold())
    )
    first = await service.run_now(ctx, agent.id, suite.id)
    with patch.object(service, "_follow", new=AsyncMock()) as follow:
        await _finish_runs(db, Model(db, answer=lambda prompt: _FAIL))
        await service.settle_finished(now=datetime.now(UTC))
        follow.assert_not_awaited()
    row = await db.get(EvalSuiteResult, first.id)
    assert row is not None and row.status == "baseline_set"
    assert row.summary is not None and row.summary["pass_rate"] == 0
    stored = await db.get(EvalSuite, suite.id)
    assert stored is not None
    baseline = await service._earlier_run(stored, version.id, now=datetime.now(UTC))
    assert baseline is not None and baseline.id == first.id and baseline.status != "passed"
    second = await service.run_now(ctx, agent.id, suite.id)
    assert second.baseline_eval_run_id == first.eval_run_id


async def test_unknown_estimate_environment_is_a_not_found_refusal(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    with pytest.raises(NotFoundError, match="Environment not found"):
        await EvalSuiteService(db).estimate(
            ctx,
            agent.id,
            EvalSuiteEstimateRequest(dataset_id=dataset.id, environment_id=uuid.uuid4()),
        )


async def test_a_concurrent_suite_name_conflict_is_a_409_and_preserves_the_transaction(
    db, monkeypatch
) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    data = _suite_data(dataset)
    first = await service.create(ctx, agent.id, data)
    other = await service.create(ctx, agent.id, _suite_data(dataset))
    monkeypatch.setattr(eval_suite_repo, "get_by_name", AsyncMock(return_value=None))
    for _ in range(2):
        with pytest.raises(AlreadyExistsError, match="suite with this name") as conflict:
            await service.create(ctx, agent.id, data)
        assert conflict.value.status_code == 409
    with pytest.raises(AlreadyExistsError, match="suite with this name"):
        await service.update(ctx, agent.id, other.id, EvalSuiteUpdate(name=data.name))
    assert (await service.get(ctx, agent.id, first.id)).name == data.name


async def test_an_integrity_failure_other_than_a_taken_name_is_not_called_a_conflict(db) -> None:
    """Only the name's unique constraint answers 409; any other violation stays the error it is."""
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    suite = await service.create(ctx, agent.id, _suite_data(dataset))
    # Past the schema's own bound, so the table's CHECK is what refuses it.
    outside_schema = {"max_run_usd": Decimal("0")}

    with pytest.raises(IntegrityError, match="ck_eval_suite_max_run_usd"):
        await service.create(ctx, agent.id, _suite_data(dataset).model_copy(update=outside_schema))
    with pytest.raises(IntegrityError, match="ck_eval_suite_max_run_usd"):
        await service.update(
            ctx, agent.id, suite.id, EvalSuiteUpdate().model_copy(update=outside_schema)
        )

    assert [read.id for read in (await service.list_for_agent(ctx, agent.id)).items] == [suite.id]
    assert (await service.get(ctx, agent.id, suite.id)).max_run_usd is None


async def test_running_a_suite_whose_environment_was_removed_meanwhile_is_not_found(db) -> None:
    """Another request removed the environment after this one read the suite: the run is
    refused rather than quietly checking the agent's current version instead."""
    ctx = await _owner(db)
    agent, version = await _agent(db, ctx)
    staging = await AgentEnvironmentService(db).create(
        ctx, agent.id, EnvironmentCreate(name="staging", version_id=version.id)
    )
    service = EvalSuiteService(db)
    created = await service.create(
        ctx, agent.id, _suite_data(await _dataset(db, ctx), environment_id=staging.id)
    )
    read_before = await db.get(EvalSuite, created.id)
    assert read_before is not None
    await db.execute(delete(AgentEnvironment).where(AgentEnvironment.id == staging.id))

    with pytest.raises(NotFoundError, match="Environment not found"):
        await service.run_now(ctx, agent.id, created.id)
    assert await _results(db, created.id) == []


async def test_suite_cap_includes_confirming_reruns(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    estimate = await service.evals.estimate(ctx, agent.id, EvalRunRequest(dataset_id=dataset.id))
    assert estimate.rerun_ceiling_usd > 0
    suite = await service.create(
        ctx, agent.id, _suite_data(dataset, max_run_usd=estimate.total_usd)
    )
    with pytest.raises(BadRequestError) as refused:
        await service.run_now(ctx, agent.id, suite.id)
    assert refused.value.details["reason"] == "over_cost_cap"
    assert not await _results(db, suite.id)


@pytest.mark.security
async def test_a_suite_run_by_hand_is_held_to_the_suites_ceiling_while_it_runs(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    capped = await _dataset(db, ctx)
    uncapped = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    with_ceiling = await service.create(
        ctx, agent.id, _suite_data(capped, max_run_usd=Decimal("5"))
    )
    without = await service.create(ctx, agent.id, _suite_data(uncapped))

    held = await service.run_now(ctx, agent.id, with_ceiling.id)
    free = await service.run_now(ctx, agent.id, without.id)

    assert held.eval_run_id is not None and free.eval_run_id is not None
    run = await db.get(EvalRun, held.eval_run_id)
    assert run is not None and run.quoted_usd == Decimal("5")
    run = await db.get(EvalRun, free.eval_run_id)
    assert run is not None and run.quoted_usd is None


async def test_first_suite_estimate_includes_the_only_published_version(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    estimate = await EvalSuiteService(db).estimate(
        ctx, agent.id, EvalSuiteEstimateRequest(dataset_id=dataset.id)
    )
    assert estimate.paired_run is not None
    assert len(estimate.paired_run.arms) == 2
    assert estimate.paired_run.total_usd == 2 * estimate.run.total_usd


async def test_the_listing_finds_the_datasets_already_testing_an_agent(db):
    from app.services.dataset import DatasetService

    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    guarded = await _dataset(db, ctx)
    once_run = await _dataset(db, ctx)
    await _dataset(db, ctx)
    service = EvalSuiteService(db)
    await service.create(ctx, agent.id, _suite_data(guarded))
    passing = await service.create(ctx, agent.id, _suite_data(once_run))
    await service.run_now(ctx, agent.id, passing.id)
    await service.delete(ctx, agent.id, passing.id)

    found = await DatasetService(db).list_readable(ctx, agent_id=agent.id)

    assert {item.id for item in found.items} == {guarded.id, once_run.id}


@pytest.mark.parametrize(
    ("details", "reason"),
    [
        ({"reason": "no_scorer"}, "no_scorer"),
        ({"reason": "unrecognized"}, "not_runnable"),
        (None, "not_runnable"),
    ],
)
async def test_a_start_refused_after_pricing_is_skipped_without_pausing_the_suite(
    db: AsyncSession, details: dict[str, str] | None, reason: str
) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    suite = await service.create(ctx, agent.id, _suite_data(dataset, on_publish=True))
    await AgentRegistryService(db).publish(ctx, agent.id)
    refusal = BadRequestError(message="The case set changed after pricing.", details=details)
    with patch.object(EvalRunService, "start", AsyncMock(side_effect=refusal)):
        await service.start_due(now=datetime.now(UTC))
    [result] = await _results(db, suite.id)
    assert (result.status, result.reason) == ("skipped", reason)
    assert result.summary is not None and result.summary["message"] == refusal.message
    current = await db.get(EvalSuite, suite.id)
    assert current is not None and current.is_active


async def _changed_at(db: AsyncSession, suite_id) -> datetime | None:
    suite = await db.get(EvalSuite, suite_id)
    assert suite is not None
    await db.refresh(suite)
    return suite.changed_at


async def _default(db: AsyncSession, agent_id) -> AgentEnvironment:
    return (
        await db.execute(
            select(AgentEnvironment).where(
                AgentEnvironment.agent_id == agent_id, AgentEnvironment.is_default.is_(True)
            )
        )
    ).scalar_one()


async def _default_follows_publishes(db: AsyncSession, agent_id) -> None:
    (await _default(db, agent_id)).tracks_latest = True
    await db.flush()


async def test_a_publish_records_a_change_for_the_suites_whose_version_it_moves(db) -> None:
    ctx = await _owner(db)
    agent, version = await _agent(db, ctx)
    await _default_follows_publishes(db, agent.id)
    environments = AgentEnvironmentService(db)
    dev = await environments.create(
        ctx, agent.id, EnvironmentCreate(name="dev", version_id=version.id, tracks_latest=True)
    )
    staging = await environments.create(
        ctx, agent.id, EnvironmentCreate(name="staging", version_id=version.id)
    )
    dataset = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    current = await service.create(ctx, agent.id, _suite_data(dataset))
    following = await service.create(ctx, agent.id, _suite_data(dataset, environment_id=dev.id))
    pinned = await service.create(ctx, agent.id, _suite_data(dataset, environment_id=staging.id))
    before = datetime.now(UTC)

    await AgentRegistryService(db).publish(ctx, agent.id)

    for moved in (current, following):
        changed = await _changed_at(db, moved.id)
        assert changed is not None and changed >= before
    assert await _changed_at(db, pinned.id) is None


async def test_a_publish_that_leaves_the_default_pinned_records_no_change_for_the_current_version(
    db,
) -> None:
    ctx = await _owner(db)
    agent, version = await _agent(db, ctx)
    assert not (await _default(db, agent.id)).tracks_latest
    dev = await AgentEnvironmentService(db).create(
        ctx, agent.id, EnvironmentCreate(name="dev", version_id=version.id, tracks_latest=True)
    )
    dataset = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    current = await service.create(ctx, agent.id, _suite_data(dataset))
    following = await service.create(ctx, agent.id, _suite_data(dataset, environment_id=dev.id))

    await AgentRegistryService(db).publish(ctx, agent.id)

    assert await _changed_at(db, current.id) is None
    assert await _changed_at(db, following.id) is not None


async def test_promoting_the_default_records_a_change_for_a_suite_on_the_current_version(
    db,
) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    newer = AgentVersion(
        id=uuid.uuid4(),
        agent_id=agent.id,
        organization_id=ctx.organization_id,
        version=2,
        spec={"name": "Clerk"},
    )
    db.add(newer)
    await db.flush()
    environments = AgentEnvironmentService(db)
    qa = await environments.create(ctx, agent.id, EnvironmentCreate(name="qa", version_id=newer.id))
    dataset = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    current = await service.create(ctx, agent.id, _suite_data(dataset))
    on_qa = await service.create(ctx, agent.id, _suite_data(dataset, environment_id=qa.id))
    production = await _default(db, agent.id)

    await environments.update(ctx, agent.id, production.id, EnvironmentUpdate(version_id=newer.id))

    assert await _changed_at(db, current.id) is not None
    assert await _changed_at(db, on_qa.id) is None


async def test_a_promotion_records_a_change_for_the_suites_on_that_environment_only(db) -> None:
    ctx = await _owner(db)
    agent, version = await _agent(db, ctx)
    newer = AgentVersion(
        id=uuid.uuid4(),
        agent_id=agent.id,
        organization_id=ctx.organization_id,
        version=2,
        spec={"name": "Clerk"},
    )
    db.add(newer)
    await db.flush()
    environments = AgentEnvironmentService(db)
    staging = await environments.create(
        ctx, agent.id, EnvironmentCreate(name="staging", version_id=version.id)
    )
    qa = await environments.create(
        ctx, agent.id, EnvironmentCreate(name="qa", version_id=version.id)
    )
    dataset = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    on_staging = await service.create(
        ctx, agent.id, _suite_data(dataset, environment_id=staging.id)
    )
    on_qa = await service.create(ctx, agent.id, _suite_data(dataset, environment_id=qa.id))
    current = await service.create(ctx, agent.id, _suite_data(dataset))

    await environments.update(ctx, agent.id, staging.id, EnvironmentUpdate(version_id=newer.id))

    assert await _changed_at(db, on_staging.id) is not None
    assert await _changed_at(db, on_qa.id) is None
    assert await _changed_at(db, current.id) is None


async def test_a_dependency_change_is_recorded_for_a_scheduled_suite_without_running_it(
    db,
) -> None:
    ctx = await _owner(db)
    skills = SkillService(db)
    bound = await skills.create(ctx, name="refunds", description="Refund policy", content="30 days")
    unrelated = await skills.create(ctx, name="shipping", description="Shipping", content="2 days")
    agent, _ = await _agent(db, ctx, spec={"skill_ids": [str(bound.id)]})
    dataset = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    daily = EvalSuiteSchedule(cron="0 6 * * *")
    scheduled = await service.create(ctx, agent.id, _suite_data(dataset, schedule=daily))
    unscheduled = await service.create(ctx, agent.id, _suite_data(dataset))
    paused = await service.create(ctx, agent.id, _suite_data(dataset, schedule=daily))
    await service.update(ctx, agent.id, paused.id, EvalSuiteUpdate(is_active=False))
    unpublished, _ = await _agent(db, ctx, spec={"skill_ids": [str(bound.id)]})
    nothing_to_check = await service.create(
        ctx, unpublished.id, _suite_data(dataset, schedule=daily)
    )
    unpublished.current_version_id = None
    await db.flush()

    await skills.update(ctx, unrelated.id, SkillUpdate(content="3 days"))
    assert await _changed_at(db, scheduled.id) is None

    await skills.update(ctx, bound.id, SkillUpdate(content="45 days"))

    assert await _changed_at(db, scheduled.id) is not None
    assert await _changed_at(db, paused.id) is None
    assert await _changed_at(db, unscheduled.id) is None
    assert await _changed_at(db, nothing_to_check.id) is None
    assert await _results(db, scheduled.id) == []

    await service.update(ctx, agent.id, paused.id, EvalSuiteUpdate(is_active=True))
    assert await _changed_at(db, paused.id) is not None


async def test_a_dependency_change_reads_the_suites_in_as_many_queries_however_many_there_are(
    db, engine
) -> None:
    ctx = await _owner(db)
    bound = await SkillService(db).create(
        ctx, name="refunds", description="Refund policy", content="30 days"
    )
    dataset = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    daily = EvalSuiteSchedule(cron="0 6 * * *")

    async def statements() -> int:
        seen: list[str] = []

        def record(conn, cursor, statement, parameters, context, executemany) -> None:
            seen.append(statement)

        event.listen(engine.sync_engine, "before_cursor_execute", record)
        try:
            await service.dependency_changed(
                organization_id=ctx.organization_id, kind="skill", resource_id=bound.id
            )
        finally:
            event.remove(engine.sync_engine, "before_cursor_execute", record)
        return len(seen)

    agent, _ = await _agent(db, ctx, spec={"skill_ids": [str(bound.id)]})
    await service.create(ctx, agent.id, _suite_data(dataset, schedule=daily))
    await service.create(ctx, agent.id, _suite_data(dataset, schedule=daily))
    few = await statements()
    for _ in range(3):
        agent, _ = await _agent(db, ctx, spec={"skill_ids": [str(bound.id)]})
        await service.create(ctx, agent.id, _suite_data(dataset, schedule=daily))

    assert await statements() == few


async def test_a_scheduled_run_records_whether_it_followed_a_change(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    await _default_follows_publishes(db, agent.id)
    dataset = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    created = await service.create(
        ctx, agent.id, _suite_data(dataset, schedule=EvalSuiteSchedule(cron="0 6 * * *"))
    )
    suite = await db.get(EvalSuite, created.id)
    assert suite is not None
    model = Model(db)

    async def fire(at: datetime) -> None:
        assert suite is not None
        await eval_suite_repo.update(db, suite=suite, values={"next_fire_at": at})
        await _sweep(db, model, now=at)

    started = datetime.now(UTC) - timedelta(days=3)
    await fire(started)
    await fire(started + timedelta(days=1))
    await AgentRegistryService(db).publish(ctx, agent.id)
    await fire(datetime.now(UTC))

    results = await _results(db, suite.id)
    assert [(r.trigger, r.after_change) for r in results] == [
        ("schedule", None),
        ("schedule", False),
        ("schedule", True),
    ]


async def test_a_promotion_while_a_run_waits_is_a_change_for_the_next_run(db) -> None:
    ctx = await _owner(db)
    agent, version = await _agent(db, ctx)
    newer = AgentVersion(
        id=uuid.uuid4(),
        agent_id=agent.id,
        organization_id=ctx.organization_id,
        version=2,
        spec={"name": "Clerk"},
    )
    db.add(newer)
    await db.flush()
    environments = AgentEnvironmentService(db)
    staging = await environments.create(
        ctx, agent.id, EnvironmentCreate(name="staging", version_id=version.id)
    )
    dataset = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    created = await service.create(
        ctx,
        agent.id,
        _suite_data(
            dataset, environment_id=staging.id, schedule=EvalSuiteSchedule(cron="0 6 * * *")
        ),
    )
    suite = await db.get(EvalSuite, created.id)
    assert suite is not None
    model = Model(db)

    async def fire(at: datetime) -> None:
        assert suite is not None
        await eval_suite_repo.update(db, suite=suite, values={"next_fire_at": at})
        await _sweep(db, model, now=at)

    await fire(datetime.now(UTC) - timedelta(days=2))
    await environments.update(ctx, agent.id, staging.id, EnvironmentUpdate(version_id=newer.id))
    [waited] = await _results(db, suite.id)
    waited.started_at = datetime.now(UTC) + timedelta(minutes=1)
    await db.flush()

    await fire(datetime.now(UTC) + timedelta(minutes=2))

    results = await _results(db, suite.id)
    assert [(r.version_number, r.after_change) for r in results] == [(1, None), (2, True)]


async def test_run_on_change_only_stops_the_schedule(db) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx)
    service = EvalSuiteService(db)
    created = await service.create(
        ctx, agent.id, _suite_data(dataset, schedule=EvalSuiteSchedule(cron="0 6 * * *"))
    )

    changed = await service.update(
        ctx,
        agent.id,
        created.id,
        EvalSuiteUpdate.model_validate(
            {"schedule": None, "on_promotion": True, "on_dependency_change": True}
        ),
    )
    await _sweep(db, Model(db), now=datetime.now(UTC) + timedelta(days=3))

    assert (changed.schedule, changed.on_promotion, changed.on_dependency_change) == (
        None,
        True,
        True,
    )
    assert await _results(db, created.id) == []

    await _default_follows_publishes(db, agent.id)
    await AgentRegistryService(db).publish(ctx, agent.id)

    assert [r.trigger for r in await _results(db, created.id)] == ["promotion"]
