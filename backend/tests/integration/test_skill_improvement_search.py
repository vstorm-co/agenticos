"""A search over a skill's body across real PostgreSQL transactions, with scripted models.

The line's evidence, its price and the multi-agent check are fixed as the step-by-step
session's tests fix them; what is real is everything the search reads and writes -
which agent answers, which questions it is asked, what the improver is shown, what
each unit costs and what reaches Changes.
"""

import asyncio
import json
import time
import uuid
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from pydantic_ai.exceptions import ModelHTTPError
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    AuthorizationError,
    BadRequestError,
    ConcurrentChangeError,
    NotFoundError,
    ValidationError,
)
from app.core.permissions import OrgRoleName, Perm
from app.db.models.agent import Agent
from app.db.models.agent_run import AgentRun
from app.db.models.authoring import HunkKind, SpecProposalBatch, SpecProposalHunk
from app.db.models.background_job import BackgroundJob
from app.db.models.conversation_member import ConversationMember
from app.db.models.credential import ModelProfile
from app.db.models.dataset import Dataset, DatasetCase
from app.db.models.eval_run import EvalRun
from app.db.models.improvement import ImprovementRun, ImprovementSearchVariant
from app.db.models.resource_grant import GrantLevel, ResourceGrant
from app.db.models.skill import Skill
from app.db.models.skill_check import SkillCheck
from app.db.models.skill_improvement import SkillImprovementIteration, SkillImprovementRun
from app.repositories import (
    dataset_repo,
    improvement_repo,
    personal_data_repo,
    skill_improvement_repo,
)
from app.schemas.dataset import DatasetCaseCreate, DatasetCreate
from app.schemas.eval_run import EvalRunRequest, ProposalCheckRecord
from app.schemas.improvement import (
    ChangeEdit,
    ImprovementSelection,
    SearchChoice,
    SearchOptions,
)
from app.schemas.room import RoomCreate
from app.schemas.skill import SkillUpdate
from app.schemas.skill_improvement import (
    SkillContinuationConsent,
    SkillContinue,
    SkillImprovementApply,
    SkillImprovementFork,
    SkillImprovementStart,
    SkillImprovementTarget,
)
from app.services import improvement_search as search_module
from app.services.authz import Principal
from app.services.dataset import DatasetService
from app.services.eval_run import EvalRunService
from app.services.improvement_data import input_hash
from app.services.improvement_search import MAX_PROPOSAL_ATTEMPTS, ImprovementSearchService
from app.services.room import RoomService
from app.services.scoring import ScoringService
from app.services.skill_agents import SkillAgentService
from app.services.skill_check import SkillCheckService
from app.services.skill_improvement import SkillImprovementService
from app.services.skill_improvement_search import SkillSearchService, SkillSearchWorker
from app.services.skills import SkillService
from app.services.system_agent_runner import SystemAgentRunner
from tests.integration._keys import provider_key
from tests.integration.test_authoring import _answering, _improver, _member, _owner, _sessions
from tests.integration.test_authoring import _environment as _environment
from tests.integration.test_improvement_search import _priced, _proposal_costs
from tests.integration.test_skill_bindings import _fork, _serving, _skill, _spec
from tests.integration.test_skill_improvement import (
    _BODY,
    FakeChecks,
    _checked,
    _finish,
    _recheck,
    _settle,
    fixed_evidence,
)

pytestmark = [pytest.mark.anyio, pytest.mark.security, pytest.mark.usefixtures("_environment")]

_WINDOW = _BODY.replace("14 days", "30 days")
_POLITE = _BODY + "\nThank the customer."


class Searcher:
    """Every model: an agent answers by the skill body it is served, the improver by script."""

    def __init__(
        self,
        db: AsyncSession,
        *,
        variants: list[dict[str, Any]] | None = None,
        crash: str | None = None,
        cost: str = "0.01",
        before: Callable[[str], Any] | None = None,
        failing: list[Exception] | None = None,
    ) -> None:
        self.db = db
        self.before = before
        self.failing = list(failing or [])
        """Errors the next rounds of proposals raise, each after its run is recorded."""
        self.variants = (
            variants
            if variants is not None
            else [
                {"instructions": _WINDOW, "rationale": "Name the window"},
                {"instructions": _POLITE, "rationale": "Thank them"},
            ]
        )
        self.crash = crash
        self.cost = Decimal(cost)
        self.asked: list[str] = []
        self.answering: set[uuid.UUID] = set()
        self.proposals: list[str] = []
        self.lines: set[uuid.UUID | None] = set()

    async def execute(self, runner: Any, ctx: Principal, agent_id: Any, prompt: str, **kw: Any):
        proposing = kw.get("output_schema") is not None
        if not proposing and self.before is not None:
            await self.before(prompt)
        if prompt == self.crash and not proposing:
            raise RuntimeError("the provider hung up")
        now = datetime.now(UTC)
        run = AgentRun(
            organization_id=ctx.organization_id,
            agent_id=agent_id,
            user_id=ctx.user_id,
            surface=kw["surface"].value,
            status="completed",
            model_label="gpt-test",
            cost_usd=Decimal("0.02") if proposing else self.cost,
            started_at=now,
            ended_at=now,
        )
        self.db.add(run)
        await self.db.flush()
        if proposing and self.failing:
            run.status = "failed"
            await self.db.flush()
            raise self.failing.pop(0)
        if proposing:
            self.proposals.append(prompt)
            answer = {"variants": self.variants}
            kw["structured"].append(answer)
            return json.dumps(answer), run
        self.asked.append(prompt)
        self.answering.add(agent_id)
        served = next(iter(kw["candidate"].skill_bodies.values()))
        self.lines.add(served.fork_id)
        body = served.content
        return ("You have 30 days." if "30 days" in body else "You have 14 days."), run


async def _dataset(
    db: AsyncSession,
    ctx: Principal,
    marker: str,
    *,
    agent: Agent | None = None,
    skill: Skill | None = None,
    train: int = 12,
    held: int = 5,
) -> Dataset:
    """A dataset whose questions are named for it: `<marker> train …` and `<marker> held …`."""
    service = DatasetService(db)
    created = await service.create(
        ctx,
        DatasetCreate(
            name=f"{marker}-{uuid.uuid4().hex[:6]}", improvement_holdout_share=Decimal(1)
        ),
    )
    for part, count in (("train", train), ("held", held)):
        for index in range(count):
            await service.add_case(
                ctx,
                created.id,
                DatasetCaseCreate(
                    input=f"{marker} {part} question {index}",
                    checks=[{"type": "contains", "value": "30 days"}],
                ),
            )
    rows = await db.scalars(select(DatasetCase).where(DatasetCase.dataset_id == created.id))
    for row in rows:
        row.improvement_partition = "train" if f"{marker} train" in row.input else "holdout"
    dataset = await db.get(Dataset, created.id)
    assert dataset is not None
    dataset.agent_id = None if agent is None else agent.id
    dataset.skill_id = None if skill is None else skill.id
    await db.flush()
    return dataset


async def _changed_after(db: AsyncSession, later: Dataset, earlier: Dataset) -> None:
    """Order two datasets by when they changed; one transaction stamps both the same."""
    now = datetime.now(UTC)
    earlier.updated_at, later.updated_at = now - timedelta(hours=1), now
    await db.flush()


async def _stopped_session(db: AsyncSession, ctx: Principal, agent: Agent, dataset: Dataset):
    """An agent's own Improve session on `dataset`, which a skill check then measures it on."""
    db.add(
        ImprovementRun(
            organization_id=ctx.organization_id,
            agent_id=agent.id,
            status="stopped",
            base_draft_hash="0" * 64,
            dataset_id=dataset.id,
            dataset_version=dataset.latest_version,
            holdout_share=dataset.improvement_holdout_share,
            scoring_hash="0" * 64,
            window_days=30,
            estimate_usd=Decimal(0),
            budget_usd=Decimal(1),
        )
    )
    await db.flush()


class Line:
    """A skill on main with two agents, each with its own questions, and its own test set.

    The clerk, the most used, has two datasets. The later one comes first among those
    testing it, but its newest Improve session measures it on the earlier one, so that is
    the one its check - and so its search - uses.
    """

    def __init__(self, ctx: Principal, skill: Skill, clerk: Agent, other: Agent) -> None:
        self.ctx = ctx
        self.skill = skill
        self.clerk = clerk
        self.other = other


async def _line(db: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> Line:
    fixed_evidence(monkeypatch)
    ctx = await _owner(db)
    await _improver(db, ctx)
    skill = await _skill(db, ctx, f"refunds-{uuid.uuid4().hex[:6]}")
    await SkillService(db).update(ctx, skill.id, SkillUpdate(content=_BODY))
    await db.refresh(skill)
    clerk = await _serving(db, ctx, "Clerk", _spec(skill))
    other = await _serving(db, ctx, "Desk", _spec(skill))
    measured = await _dataset(db, ctx, "Clerk", agent=clerk)
    later = await _dataset(db, ctx, "Clerk-later", agent=clerk)
    await _changed_after(db, later, measured)
    await _stopped_session(db, ctx, clerk, measured)
    await _dataset(db, ctx, "Desk", agent=other)
    await _dataset(db, ctx, "Skill-set", skill=skill)
    await _uses(db, ctx, skill, clerk, 3)
    await _uses(db, ctx, skill, other, 1)
    return Line(ctx, skill, clerk, other)


async def _uses(db: AsyncSession, ctx: Principal, skill: Skill, agent: Agent, count: int) -> None:
    from app.db.models.skill_usage import RunSkillUse

    for _ in range(count):
        now = datetime.now(UTC)
        run = AgentRun(
            organization_id=ctx.organization_id,
            agent_id=agent.id,
            user_id=ctx.user_id,
            surface="web",
            status="completed",
            started_at=now,
            ended_at=now,
        )
        db.add(run)
        await db.flush()
        db.add(
            RunSkillUse(
                organization_id=ctx.organization_id,
                run_id=run.id,
                agent_id=agent.id,
                skill_id=skill.id,
                skill_version_id=skill.latest_version_id,
                loaded=True,
                created_at=now,
            )
        )
    await db.flush()


def _options(**values: Any) -> SearchOptions:
    values.setdefault("budget_usd", Decimal("3"))
    values.setdefault("max_variants", 3)
    values.setdefault("per_generation", 2)
    values.setdefault("patience", 1)
    return SearchOptions(**values)


def _searching(**values: Any) -> SkillImprovementStart:
    values.setdefault("search", _options())
    values.setdefault("max_iterations", 2)
    return SkillImprovementStart(budget_usd=Decimal("10"), mode="search", **values)


async def _row(db: AsyncSession, run_id: uuid.UUID) -> SkillImprovementRun:
    run = await db.get(SkillImprovementRun, run_id)
    assert run is not None
    await db.refresh(run)
    return run


async def _attempt(db: AsyncSession, run: SkillImprovementRun) -> SkillImprovementIteration:
    iteration = await skill_improvement_repo.get_iteration(
        db, organization_id=run.organization_id, run_id=run.id, number=run.iteration
    )
    assert iteration is not None
    await db.refresh(iteration)
    return iteration


async def _understood(db: AsyncSession, ctx: Principal, run_id: uuid.UUID) -> SkillImprovementRun:
    """Through the analysis to Understand."""
    service = SkillImprovementService(db)
    await service.advance(run_id, ctx.organization_id)
    run = await _row(db, run_id)
    assert run.analysis_request_id is not None
    await _finish(
        db,
        run.analysis_request_id,
        {
            "problems": [
                {
                    "title": "Wrong refund window",
                    "summary": "The skill says 14 days; the policy is 30.",
                    "cause": "skill",
                    "run_ids": [],
                    "evidence": [],
                }
            ],
            "usage_unknown": 0,
        },
    )
    await service.advance(run_id, ctx.organization_id)
    return await _row(db, run_id)


async def _next_step(db: AsyncSession, ctx: Principal, run: SkillImprovementRun) -> None:
    service = SkillImprovementService(db)
    quote = await service.estimate_continuation(ctx, run.skill_id, run.id, SkillContinue())
    await service.continue_run(
        ctx,
        run.skill_id,
        run.id,
        SkillContinuationConsent(
            confirmed=True,
            estimate_usd=quote.total_usd,
            candidate_hash=quote.candidate_hash,
            budget_usd=run.budget_usd,
        ),
    )


async def _to_search(db: AsyncSession, line: Line, **start: Any) -> SkillImprovementRun:
    """A search session through Understand and the person's next step."""
    read = await SkillImprovementService(db).start(line.ctx, line.skill.id, _searching(**start))
    run = await _understood(db, line.ctx, read.id)
    assert run.status == "waiting" and run.stage == "classifying"
    await _next_step(db, line.ctx, run)
    run = await _row(db, read.id)
    assert run.status == "running" and run.stage == "searching"
    return run


async def _begun(db: AsyncSession, line: Line, **start: Any) -> SkillImprovementRun:
    """A search session through Understand and the search's first advance."""
    run = await _to_search(db, line, **start)
    with _priced():
        await SkillImprovementService(db).advance(run.id, line.ctx.organization_id)
    return await _row(db, run.id)


async def _units(db: AsyncSession, run: SkillImprovementRun, model: Searcher) -> None:
    """The search's units one after another until it says it ended."""
    with (
        _answering(model),
        _priced(),
        _proposal_costs(),
        patch("app.services.improvement_search.CASE_PARALLELISM", 1),
    ):
        for _ in range(40):
            await SkillSearchWorker(run.id, run.organization_id, sessions=_sessions(db)).run()
            search = (await _attempt(db, run)).search
            assert search is not None
            if search.get("stop_reason") is not None:
                return
    raise AssertionError("the search never ended")


async def _settled(db: AsyncSession, line: Line, run: SkillImprovementRun) -> SkillImprovementRun:
    service = SkillImprovementService(db)
    for _ in range(2):
        await service.advance(run.id, line.ctx.organization_id)
    return await _row(db, run.id)


class TestTheSearch:
    async def test_the_best_body_reaches_changes_read_from_one_agents_training_questions_only(
        self, db, monkeypatch
    ):
        line = await _line(db, monkeypatch)
        _checked(db, monkeypatch)
        run = await _begun(db, line)
        model = Searcher(db)

        await _units(db, run, model)
        run = await _settled(db, line, run)

        assert run.status == "waiting" and run.stage == "filtering"
        assert model.answering == {line.clerk.id}
        assert model.asked and all(q.startswith("Clerk train question") for q in model.asked)
        everything = "\n".join(model.asked + model.proposals)
        for unseen in ("held question", "Clerk-later", "Desk", "Skill-set"):
            assert unseen not in everything
        assert "Clerk train question" in model.proposals[0] and "skill body" in model.proposals[0]
        attempt = await _attempt(db, run)
        hunks = list(
            await db.scalars(
                select(SpecProposalHunk).where(SpecProposalHunk.batch_id == attempt.batch_id)
            )
        )
        assert [h.kind for h in hunks] == [HunkKind.SKILL_BODY.value]
        assert hunks[0].new_text == "Refunds take 30 days.\n"
        batch = await db.get(SpecProposalBatch, attempt.batch_id)
        assert batch is not None and batch.skill_improvement_run_id == run.id
        assert batch.request_id is None and batch.status == "candidate"
        read = await SkillImprovementService(db).read(line.ctx, line.skill.id, run.id)
        found = read.iterations[0].variant_search
        assert found is not None and found.stop_reason == "max_variants"
        assert (found.agent_id, found.agent_name, found.agent_version) == (
            line.clerk.id,
            "Clerk",
            1,
        )
        assert found.seed_score == 0.0 and found.best_score == 1.0
        assert [v.content for v in found.top] == [_WINDOW]
        assert found.chosen_variant_id == found.top[0].id
        assert read.next_step == "check" and read.mode == "search"

    async def test_the_search_costs_are_its_own_and_count_in_the_sessions_spend(
        self, db, monkeypatch
    ):
        line = await _line(db, monkeypatch)
        _checked(db, monkeypatch)
        run = await _begun(db, line)
        spent_before = await skill_improvement_repo.spent(
            db, run.id, organization_id=run.organization_id
        )

        await _units(db, run, Searcher(db))

        attempt = await _attempt(db, run)
        variants = list(
            await db.scalars(
                select(ImprovementSearchVariant).where(
                    ImprovementSearchVariant.skill_iteration_id == attempt.id
                )
            )
        )
        scored = sum((v.cost_usd for v in variants), Decimal(0))
        # Three variants of twelve answers at 0.01, and one round of proposals at 0.02.
        assert scored == Decimal("0.36")
        assert attempt.search_cost_usd == Decimal("0.38")
        assert attempt.cost_usd == 0
        spent = await skill_improvement_repo.spent(db, run.id, organization_id=run.organization_id)
        assert spent - spent_before == Decimal("0.38")
        read = await SkillImprovementService(db).read(line.ctx, line.skill.id, run.id)
        assert read.iterations[0].search_cost_usd == Decimal("0.38")
        assert read.iterations[0].variant_search is not None
        assert read.iterations[0].variant_search.cost_usd == Decimal("0.38")

    async def test_an_answer_whose_cost_is_unknown_is_counted_at_its_cap(self, db, monkeypatch):
        line = await _line(db, monkeypatch)
        _checked(db, monkeypatch)
        run = await _begun(db, line, search=_options(max_variants=2, per_generation=1))
        attempt = await _attempt(db, run)
        assert attempt.search is not None
        first = attempt.search["case_ids"][0]
        crashed = (
            await db.scalars(select(DatasetCase).where(DatasetCase.case_id == first))
        ).first()
        assert crashed is not None

        await _units(db, run, Searcher(db, crash=crashed.input))

        seed = await db.scalar(
            select(ImprovementSearchVariant).where(
                ImprovementSearchVariant.skill_iteration_id == attempt.id,
                ImprovementSearchVariant.generation == 0,
            )
        )
        # Eleven answers at 0.01 and the one that raised at twice its 0.01 share.
        assert seed is not None and seed.cost_usd == Decimal("0.13")

    async def test_the_search_stops_at_its_budget_by_at_most_the_variant_in_flight(
        self, db, monkeypatch
    ):
        line = await _line(db, monkeypatch)
        _checked(db, monkeypatch)
        run = await _begun(db, line, search=_options(budget_usd=Decimal("0.20"), max_variants=5))

        await _units(db, run, Searcher(db))

        attempt = await _attempt(db, run)
        assert attempt.search is not None and attempt.search["stop_reason"] == "budget"
        # A variant of twelve questions is priced at 0.12: the starting body fits, a round of
        # proposals at 0.02 then fits what is left, and a second variant no longer does.
        assert attempt.search_cost_usd == Decimal("0.14")

    async def test_a_search_that_beats_nothing_stops_the_session(self, db, monkeypatch):
        line = await _line(db, monkeypatch)
        _checked(db, monkeypatch)
        run = await _begun(db, line)

        await _units(db, run, Searcher(db, variants=[{"instructions": _POLITE}]))
        run = await _settled(db, line, run)

        assert run.status == "stopped" and run.stop_reason == "no_variant"
        assert run.stage == "searching"

    async def test_the_search_stops_when_the_agent_publishes_another_version(self, db, monkeypatch):
        line = await _line(db, monkeypatch)
        _checked(db, monkeypatch)
        run = await _begun(db, line)
        environment = await _default_environment(db, line.clerk)
        from app.db.models.agent import AgentVersion

        newer = AgentVersion(
            agent_id=line.clerk.id,
            organization_id=line.ctx.organization_id,
            version=2,
            spec=_spec(line.skill),
        )
        db.add(newer)
        await db.flush()
        environment.version_id = newer.id
        await db.flush()

        await SkillSearchWorker(run.id, run.organization_id, sessions=_sessions(db)).run()
        run = await _settled(db, line, run)

        assert run.status == "stopped" and run.stop_reason == "stale"
        assert run.error is not None and "published another version" in run.error

    async def test_a_lost_unit_is_queued_again_and_shares_one_slot_with_agent_searches(
        self, db, monkeypatch
    ):
        line = await _line(db, monkeypatch)
        _checked(db, monkeypatch)
        run = await _begun(db, line)
        queued = list(
            await db.scalars(
                select(BackgroundJob).where(BackgroundJob.kind == "search-skill-improvement")
            )
        )
        assert [job.concurrency_key for job in queued] == [
            f"improvement-search:{line.ctx.organization_id}"
        ]
        await db.execute(
            delete(BackgroundJob).where(BackgroundJob.kind == "search-skill-improvement")
        )

        await SkillImprovementService(db).advance(run.id, line.ctx.organization_id)

        again = await db.scalar(
            select(BackgroundJob).where(BackgroundJob.kind == "search-skill-improvement")
        )
        assert again is not None and again.dedupe_key == f"skill-improvement-search:{run.id}"

    async def test_a_failed_search_is_retried_where_it_stopped(self, db, monkeypatch):
        line = await _line(db, monkeypatch)
        _checked(db, monkeypatch)
        run = await _begun(db, line)
        run.status, run.stop_reason = "failed", None
        await db.flush()

        read = await SkillImprovementService(db).retry(line.ctx, line.skill.id, run.id)

        assert read.status == "running" and read.stage == "searching"
        attempt = await _attempt(db, run)
        assert attempt.search is not None and "target" in attempt.search

    async def test_a_second_attempt_searches_again_with_the_same_agent(self, db, monkeypatch):
        line = await _line(db, monkeypatch)
        fake = _checked(db, monkeypatch)
        run = await _begun(db, line)
        await _units(db, run, Searcher(db, variants=[{"instructions": _POLITE}]))
        run = await _settled(db, line, run)
        assert run.stop_reason == "no_variant"
        assert isinstance(fake, FakeChecks)

        quote = await SkillImprovementService(db).estimate_continuation(
            line.ctx, line.skill.id, run.id, SkillContinue()
        )
        assert quote.mode == "next_round" and quote.total_usd == Decimal("3")
        await _next_step(db, line.ctx, run)

        run = await _row(db, run.id)
        assert run.iteration == 2 and run.stage == "searching"
        attempt = await _attempt(db, run)
        assert attempt.search is not None
        assert attempt.search.get("agent_id") == str(line.clerk.id)


async def _default_environment(db: AsyncSession, agent: Agent):
    from app.db.models.agent_environment import AgentEnvironment

    environment = await db.scalar(
        select(AgentEnvironment).where(
            AgentEnvironment.agent_id == agent.id, AgentEnvironment.is_default.is_(True)
        )
    )
    assert environment is not None
    return environment


class TestChoosingTheAgent:
    async def test_the_estimate_lists_the_lines_agents_most_used_first_with_the_default(
        self, db, monkeypatch
    ):
        line = await _line(db, monkeypatch)
        _checked(db, monkeypatch)

        quote = await SkillImprovementService(db).estimate(
            line.ctx,
            line.skill.id,
            SkillImprovementTarget(mode="search", search=_options()),
        )

        assert [(a.name, a.uses, a.train_questions, a.available) for a in quote.search_agents] == [
            ("Clerk", 3, 12, True),
            ("Desk", 1, 12, True),
        ]
        assert quote.search_agent_id == line.clerk.id and quote.train_questions == 12
        assert quote.search_usd == Decimal("3")
        assert quote.total_usd == Decimal("0.05") + Decimal("3") + FakeChecks(db).price

    async def test_an_agent_with_too_few_training_questions_is_offered_disabled_and_refused(
        self, db, monkeypatch
    ):
        fixed_evidence(monkeypatch)
        _checked(db, monkeypatch)
        ctx = await _owner(db)
        skill = await _skill(db, ctx, f"refunds-{uuid.uuid4().hex[:6]}")
        clerk = await _serving(db, ctx, "Clerk", _spec(skill))
        await _dataset(db, ctx, "Clerk", agent=clerk, train=9)
        service = SkillImprovementService(db)

        quote = await service.estimate(
            ctx, skill.id, SkillImprovementTarget(mode="search", search=_options())
        )
        assert [(a.available, a.reason) for a in quote.search_agents] == [
            (False, "too_few_questions")
        ]
        with pytest.raises(ValidationError) as refused:
            await service.start(ctx, skill.id, _searching())

        assert refused.value.status_code == 422
        assert refused.value.details is not None
        assert refused.value.details["fields"][0]["field"] == "mode"

    async def test_an_agent_without_a_dataset_or_run_access_is_named_with_why(
        self, db, monkeypatch
    ):
        fixed_evidence(monkeypatch)
        _checked(db, monkeypatch)
        ctx = await _owner(db)
        skill = await _skill(db, ctx, f"refunds-{uuid.uuid4().hex[:6]}")
        await _serving(db, ctx, "Clerk", _spec(skill))
        service = SkillImprovementService(db)

        quote = await service.estimate(
            ctx, skill.id, SkillImprovementTarget(mode="search", search=_options())
        )
        assert [a.reason for a in quote.search_agents] == ["no_dataset"]
        with pytest.raises(BadRequestError, match="No dataset tests this agent"):
            await service.start(ctx, skill.id, _searching())

        narrowed = replace(
            ctx,
            key_scopes=frozenset(
                {Perm.SKILLS_VIEW, Perm.SKILLS_EDIT, Perm.RUNS_VIEW, Perm.AGENTS_VIEW}
            ),
        )
        quote = await service.estimate(
            narrowed, skill.id, SkillImprovementTarget(mode="search", search=_options())
        )
        assert [a.reason for a in quote.search_agents] == ["no_run_access"]

    async def test_an_agent_off_the_line_or_out_of_sight_is_refused(self, db, monkeypatch):
        line = await _line(db, monkeypatch)
        _checked(db, monkeypatch)
        service = SkillImprovementService(db)
        elsewhere = await _serving(db, line.ctx, "Elsewhere", {"name": "Elsewhere"})
        stranger = await _owner(db)
        theirs = await _serving(db, stranger, "Theirs", {"name": "Theirs"})

        with pytest.raises(BadRequestError) as off_line:
            await service.start(line.ctx, line.skill.id, _searching(search_agent_id=elsewhere.id))
        assert off_line.value.details is not None
        assert off_line.value.details["fields"][0]["field"] == "search_agent_id"
        with pytest.raises(NotFoundError):
            await service.start(line.ctx, line.skill.id, _searching(search_agent_id=theirs.id))

    async def test_an_agent_the_person_may_not_see_is_counted_never_named(self, db, monkeypatch):
        line = await _line(db, monkeypatch)
        _checked(db, monkeypatch)
        blind = replace(
            line.ctx, key_scopes=frozenset({Perm.SKILLS_VIEW, Perm.SKILLS_EDIT, Perm.RUNS_VIEW})
        )

        quote = await SkillImprovementService(db).estimate(
            blind, line.skill.id, SkillImprovementTarget(mode="search", search=_options())
        )

        dumped = quote.model_dump_json()
        assert quote.search_agents == [] and quote.search_agent_id is None
        assert quote.hidden_agents == 2
        for agent in (line.clerk, line.other):
            assert str(agent.id) not in dumped and agent.name not in dumped

    async def test_a_body_longer_than_a_variant_may_be_is_refused_before_anything_is_spent(
        self, db, monkeypatch
    ):
        line = await _line(db, monkeypatch)
        _checked(db, monkeypatch)
        monkeypatch.setattr("app.services.skill_improvement.MAX_VARIANT_CHARS", len(_BODY) - 1)
        service = SkillImprovementService(db)

        with pytest.raises(BadRequestError, match="at most") as quoted:
            await service.estimate(
                line.ctx, line.skill.id, SkillImprovementTarget(mode="search", search=_options())
            )
        with pytest.raises(BadRequestError, match="at most"):
            await service.start(line.ctx, line.skill.id, _searching())

        assert quoted.value.details is not None
        assert quoted.value.details["fields"][0]["field"] == "mode"
        assert (
            await db.scalar(
                select(SkillImprovementRun.id).where(SkillImprovementRun.skill_id == line.skill.id)
            )
            is None
        )
        quote = await service.estimate(line.ctx, line.skill.id, SkillImprovementTarget())
        assert quote.search_usd == 0 and quote.search_agents == []

    async def test_a_search_budget_above_the_limit_or_a_foreign_grading_model_is_refused(
        self, db, monkeypatch
    ):
        line = await _line(db, monkeypatch)
        _checked(db, monkeypatch)
        service = SkillImprovementService(db)
        stranger = await _owner(db)
        foreign = ModelProfile(
            id=uuid.uuid4(),
            organization_id=stranger.organization_id,
            label=f"theirs-{uuid.uuid4().hex[:4]}",
            provider="openai",
            model="gpt-4o-mini",
            secret_id=await provider_key(db, stranger.organization_id),
        )
        db.add(foreign)
        await db.flush()

        with pytest.raises(BadRequestError, match="fit within"):
            await service.start(
                line.ctx,
                line.skill.id,
                SkillImprovementStart(
                    budget_usd=Decimal("10"),
                    mode="search",
                    search=_options(budget_usd=Decimal("11")),
                ),
            )
        with pytest.raises(BadRequestError, match="from this organization"):
            await service.start(
                line.ctx,
                line.skill.id,
                _searching(search=_options(grading_model_profile_id=foreign.id)),
            )


class TestChoosingAVariant:
    async def _at_changes(self, db, monkeypatch) -> tuple[Line, SkillImprovementRun]:
        line = await _line(db, monkeypatch)
        _checked(db, monkeypatch)
        run = await _begun(db, line, search=_options(max_variants=4, per_generation=3))
        better = [
            {"instructions": _WINDOW, "rationale": "Name the window"},
            {"instructions": _WINDOW + "\nThank the customer.", "rationale": "Both"},
            {"instructions": _POLITE, "rationale": "Thank them"},
        ]
        await _units(db, run, Searcher(db, variants=better))
        return line, await _settled(db, line, run)

    async def test_another_of_the_best_replaces_the_winner_before_the_check(self, db, monkeypatch):
        line, run = await self._at_changes(db, monkeypatch)
        service = SkillImprovementService(db)
        found = (await service.read(line.ctx, line.skill.id, run.id)).iterations[0].variant_search
        assert found is not None and len(found.top) == 2
        before = (await _attempt(db, run)).batch_id

        read = await service.choose_variant(
            line.ctx, line.skill.id, run.id, SearchChoice(variant_id=found.top[1].id)
        )
        await service.advance(run.id, line.ctx.organization_id)

        assert read.iterations[0].variant_search is not None
        assert read.iterations[0].variant_search.chosen_variant_id == found.top[1].id
        superseded = await db.get(SpecProposalBatch, before)
        assert superseded is not None and superseded.status == "superseded"
        assert (await _row(db, run.id)).stage == "filtering"

    async def test_choosing_is_refused_outside_changes_and_for_a_variant_not_offered(
        self, db, monkeypatch
    ):
        line, run = await self._at_changes(db, monkeypatch)
        service = SkillImprovementService(db)

        with pytest.raises(NotFoundError):
            await service.choose_variant(
                line.ctx, line.skill.id, run.id, SearchChoice(variant_id=uuid.uuid4())
            )
        run.status = "running"
        await db.flush()
        with pytest.raises(BadRequestError, match="only at Changes"):
            await service.choose_variant(
                line.ctx, line.skill.id, run.id, SearchChoice(variant_id=uuid.uuid4())
            )

    async def test_room_membership_is_required_for_skill_variants_and_adopted_edits(
        self, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        line, run = await self._at_changes(db, monkeypatch)
        service = SkillImprovementService(db)
        ctx, skill_id = line.ctx, line.skill.id
        found = (await service.read(ctx, skill_id, run.id)).iterations[0].variant_search
        assert found is not None and found.top
        variant = await db.get(ImprovementSearchVariant, found.top[1].id)
        assert variant is not None
        room = await RoomService(db).create(ctx, RoomCreate(name="Cases", visibility="private"))
        variant.source_room_ids = [room.id]
        await db.flush()
        await service.choose_variant(ctx, skill_id, run.id, SearchChoice(variant_id=variant.id))
        await service.advance(run.id, ctx.organization_id)
        batch = await db.get(SpecProposalBatch, (await _attempt(db, run)).batch_id)
        assert batch is not None and batch.source_room_ids == [room.id]
        assert await service.changes(ctx, skill_id, run.id)

        membership = await db.get(ConversationMember, (room.id, ctx.user_id))
        assert membership is not None
        await db.delete(membership)
        await db.flush()
        hidden = await service.read(ctx, skill_id, run.id)
        attempt = hidden.iterations[0]
        assert hidden.text_hidden and attempt.text_hidden
        assert attempt.variant_search is not None and attempt.variant_search.top == []
        with pytest.raises(NotFoundError):
            await service.choose_variant(ctx, skill_id, run.id, SearchChoice(variant_id=variant.id))

        with pytest.raises(AuthorizationError):
            await service.changes(ctx, skill_id, run.id)

    @pytest.mark.security
    async def test_a_generated_skill_check_keeps_the_rooms_of_its_batch(
        self, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        line, run = await self._at_changes(db, monkeypatch)
        rooms = RoomService(db)
        room = await rooms.create(line.ctx, RoomCreate(name="Cases", visibility="private"))
        batch = await db.get(SpecProposalBatch, (await _attempt(db, run)).batch_id)
        assert batch is not None
        batch.source_room_ids = [room.id]
        await db.flush()
        await _next_step(db, line.ctx, run)
        check_id = (await _attempt(db, run)).skill_check_id
        assert check_id is not None
        saved = await db.get(SkillCheck, check_id)
        assert saved is not None and saved.source_room_ids == [room.id]
        checks = SkillCheckService(db)
        assert not (await checks.read(line.ctx, line.skill.id, check_id)).text_hidden
        await rooms.leave(line.ctx, room.id)
        hidden = await checks.read(line.ctx, line.skill.id, check_id)
        assert hidden.text_hidden and hidden.candidate.content == ""

    async def test_who_may_choose_and_read_the_variants(self, db, monkeypatch):
        line, run = await self._at_changes(db, monkeypatch)
        service = SkillImprovementService(db)
        found = (await service.read(line.ctx, line.skill.id, run.id)).iterations[0].variant_search
        assert found is not None
        choice = SearchChoice(variant_id=found.top[1].id)
        stranger = await _owner(db)

        with pytest.raises(NotFoundError):
            await service.choose_variant(stranger, line.skill.id, run.id, choice)
        for missing in (Perm.RUNS_VIEW, Perm.SKILLS_EDIT, Perm.AGENTS_RUN, Perm.DATASETS_RUN):
            scopes = {
                Perm.SKILLS_VIEW,
                Perm.SKILLS_EDIT,
                Perm.RUNS_VIEW,
                Perm.AGENTS_VIEW,
                Perm.AGENTS_RUN,
                Perm.DATASETS_VIEW,
                Perm.DATASETS_RUN,
            } - {missing}
            narrowed = replace(line.ctx, key_scopes=frozenset(scopes))
            with pytest.raises(AuthorizationError):
                await service.choose_variant(narrowed, line.skill.id, run.id, choice)
        reader = replace(
            line.ctx,
            key_scopes=frozenset(
                {Perm.SKILLS_VIEW, Perm.SKILLS_EDIT, Perm.RUNS_VIEW, Perm.AGENTS_VIEW}
            ),
        )
        hidden = (await service.read(reader, line.skill.id, run.id)).iterations[0].variant_search
        assert hidden is not None and hidden.top == [] and hidden.tried == found.tried

        operator = await _member(db, line.ctx, OrgRoleName.OPERATOR)
        with pytest.raises(AuthorizationError):
            await service.choose_variant(operator, line.skill.id, run.id, choice)
        db.add(
            ResourceGrant(
                organization_id=line.ctx.organization_id,
                subject_user_id=operator.user_id,
                resource_type="skill",
                resource_id=line.skill.id,
                level=GrantLevel.EDIT.value,
            )
        )
        await db.flush()
        read = await service.choose_variant(operator, line.skill.id, run.id, choice)
        assert read.iterations[0].variant_search is not None
        assert read.iterations[0].variant_search.chosen_variant_id == choice.variant_id

    async def test_choosing_the_variant_already_chosen_changes_nothing(self, db, monkeypatch):
        line, run = await self._at_changes(db, monkeypatch)
        service = SkillImprovementService(db)
        found = (await service.read(line.ctx, line.skill.id, run.id)).iterations[0].variant_search
        assert found is not None and found.chosen_variant_id == found.top[0].id
        before = (await _attempt(db, run)).batch_id

        read = await service.choose_variant(
            line.ctx, line.skill.id, run.id, SearchChoice(variant_id=found.top[0].id)
        )

        assert read.iterations[0].variant_search is not None
        assert read.iterations[0].variant_search.chosen_variant_id == found.top[0].id
        assert (await _attempt(db, run)).batch_id == before

    async def test_choosing_on_a_line_that_moved_is_refused(self, db, monkeypatch):
        line, run = await self._at_changes(db, monkeypatch)
        service = SkillImprovementService(db)
        found = (await service.read(line.ctx, line.skill.id, run.id)).iterations[0].variant_search
        assert found is not None
        before = (await _attempt(db, run)).batch_id
        await SkillService(db).update(
            line.ctx, line.skill.id, SkillUpdate(content=f"{_BODY}\nBe brief.")
        )

        with pytest.raises(ConcurrentChangeError) as refused:
            await service.choose_variant(
                line.ctx, line.skill.id, run.id, SearchChoice(variant_id=found.top[1].id)
            )

        assert refused.value.code == "LINE_MOVED"
        assert (await _attempt(db, run)).batch_id == before


class TestASearchsTextGoesOnlyToWhoMayRunItsSource:
    """A search writes its text from one agent's dataset; someone who may not run that agent
    and that dataset may neither read the text nor check or apply it."""

    async def _at_changes(self, db, monkeypatch) -> tuple[Line, SkillImprovementRun]:
        line = await _line(db, monkeypatch)
        _checked(db, monkeypatch)
        run = await _begun(db, line)
        await _units(db, run, Searcher(db))
        return line, await _settled(db, line, run)

    @staticmethod
    def _without_the_dataset(line: Line) -> Principal:
        return replace(
            line.ctx,
            key_scopes=frozenset(
                {
                    Perm.SKILLS_VIEW,
                    Perm.SKILLS_EDIT,
                    Perm.RUNS_VIEW,
                    Perm.AGENTS_VIEW,
                    Perm.AGENTS_RUN,
                    Perm.DATASETS_VIEW,
                }
            ),
        )

    async def test_the_changes_and_every_step_on_them_are_refused(self, db, monkeypatch):
        line, run = await self._at_changes(db, monkeypatch)
        service = SkillImprovementService(db)
        reader = self._without_the_dataset(line)
        owned = await service.changes(line.ctx, line.skill.id, run.id)
        assert owned and owned[0].new_text.rstrip() == "Refunds take 30 days."
        consent = SkillContinuationConsent(
            confirmed=True,
            estimate_usd=Decimal("1"),
            candidate_hash="a" * 64,
            budget_usd=Decimal("10"),
        )
        reviewed = {"check_id": uuid.uuid4(), "result_hash": "a" * 64}

        refusals = [
            service.changes(reader, line.skill.id, run.id),
            service.changes(reader, line.skill.id, run.id, attempt=1),
            service.edit_change(
                reader, line.skill.id, run.id, owned[0].id, ChangeEdit(edited_text="x")
            ),
            service.choose_changes(
                reader, line.skill.id, run.id, ImprovementSelection(hunk_ids=[owned[0].id])
            ),
            service.continue_run(reader, line.skill.id, run.id, consent),
            service.apply(
                reader,
                line.skill.id,
                run.id,
                SkillImprovementApply(confirmed=True, acknowledge_unknown=True, **reviewed),
            ),
            service.fork(
                reader,
                line.skill.id,
                run.id,
                SkillImprovementFork(confirmed=True, name="x", **reviewed),
            ),
            service.recheck(reader, line.skill.id, run.id, consent),
        ]
        for refusal in refusals:
            with pytest.raises(AuthorizationError, match="may not see, check or apply") as caught:
                await refusal
            assert caught.value.details == {"permissions": ["agents:run", "datasets:run"]}
        assert (await _row(db, run.id)).stage == "filtering"

    async def test_the_session_says_its_text_is_withheld_and_lists_no_variants(
        self, db, monkeypatch
    ):
        line, run = await self._at_changes(db, monkeypatch)
        service = SkillImprovementService(db)
        await _next_step(db, line.ctx, run)

        owner = await service.read(line.ctx, line.skill.id, run.id)
        hidden = await service.read(self._without_the_dataset(line), line.skill.id, run.id)

        assert not owner.text_hidden and owner.iterations[0].variant_search is not None
        assert owner.iterations[0].variant_search.top != []
        assert hidden.text_hidden and hidden.check is not None
        assert hidden.iterations[0].variant_search is not None
        assert hidden.iterations[0].variant_search.top == []

    async def test_the_skill_checks_api_reads_the_checked_text_without_its_body(
        self, db, monkeypatch
    ):
        line, run = await self._at_changes(db, monkeypatch)
        await _next_step(db, line.ctx, run)
        checks = SkillCheckService(db)
        check_id = (await _attempt(db, run)).skill_check_id
        assert check_id is not None
        viewer = replace(line.ctx, key_scopes=frozenset({Perm.SKILLS_VIEW, Perm.RUNS_VIEW}))

        owner = await checks.read(line.ctx, line.skill.id, check_id)
        assert not owner.text_hidden and owner.candidate.content != ""
        for reader in (viewer, self._without_the_dataset(line)):
            read = await checks.read(reader, line.skill.id, check_id)
            [listed] = (
                await checks.list_checks(reader, line.skill.id, fork_id=None, skip=0, limit=10)
            ).items
            for seen in (read, listed):
                assert seen.text_hidden and seen.candidate.content == ""
                assert seen.candidate.description == owner.candidate.description

    async def test_a_check_a_recheck_replaced_still_withholds_the_text(self, db, monkeypatch):
        line, run = await self._at_changes(db, monkeypatch)
        await _next_step(db, line.ctx, run)
        first = (await _attempt(db, run)).skill_check_id
        run = await _settle(db, run, status="done", verdict="passed")
        await SkillService(db).update(
            line.ctx, line.skill.id, SkillUpdate(content=f"{_BODY}\nBe brief.")
        )
        await _recheck(db, line.ctx, run)
        second = (await _attempt(db, run)).skill_check_id
        viewer = replace(line.ctx, key_scopes=frozenset({Perm.SKILLS_VIEW, Perm.RUNS_VIEW}))

        assert first is not None and second is not None and second != first
        for check_id in (first, second):
            read = await SkillCheckService(db).read(viewer, line.skill.id, check_id)
            assert read.text_hidden and read.candidate.content == ""
        listed = await SkillCheckService(db).list_checks(
            viewer, line.skill.id, fork_id=None, skip=0, limit=10
        )
        assert {item.id for item in listed.items} == {first, second}
        assert all(item.text_hidden and not item.candidate.content for item in listed.items)


class TestTheLinesOwnQuestions:
    async def test_the_check_and_the_search_take_the_same_dataset_of_an_agent(
        self, db, monkeypatch
    ):
        """The newest Improve session's dataset, not the first testing the agent."""
        line = await _line(db, monkeypatch)
        checks = SkillCheckService(db)

        measured = await checks.own_dataset(line.ctx, line.clerk.id)
        desk = await checks.own_dataset(line.ctx, line.other.id)

        testing = await dataset_repo.testing_agent(
            db, line.clerk.id, organization_id=line.ctx.organization_id
        )
        assert testing[0].name.startswith("Clerk-later")
        assert measured is not None and measured.name.startswith("Clerk-")
        assert not measured.name.startswith("Clerk-later")
        assert desk is not None and desk.name.startswith("Desk-")
        options, hidden = await SkillSearchService(db).options(
            line.ctx, line.skill, None, window_days=30
        )
        assert hidden == 0
        assert {o.agent.id: o.dataset for o in options} == {
            line.clerk.id: measured,
            line.other.id: desk,
        }

    async def test_without_an_improve_session_the_first_readable_dataset_is_used(
        self, db, monkeypatch
    ):
        fixed_evidence(monkeypatch)
        ctx = await _owner(db)
        skill = await _skill(db, ctx, f"refunds-{uuid.uuid4().hex[:6]}")
        clerk = await _serving(db, ctx, "Clerk", _spec(skill))
        earlier = await _dataset(db, ctx, "Earlier", agent=clerk)
        later = await _dataset(db, ctx, "Later", agent=clerk)
        await _changed_after(db, later, earlier)
        hidden = replace(
            ctx, key_scopes=frozenset({Perm.AGENTS_VIEW, Perm.SKILLS_VIEW, Perm.RUNS_VIEW})
        )

        assert await SkillCheckService(db).own_dataset(ctx, clerk.id) == later
        assert await SkillCheckService(db).own_dataset(hidden, clerk.id) is None

    async def test_the_training_count_is_what_the_search_would_read(self, db, monkeypatch):
        fixed_evidence(monkeypatch)
        ctx = await _owner(db)
        skill = await _skill(db, ctx, f"refunds-{uuid.uuid4().hex[:6]}")
        clerk = await _serving(db, ctx, "Clerk", _spec(skill))
        dataset = await _dataset(db, ctx, "Clerk", agent=clerk, train=12, held=5)
        erased = await db.scalar(
            select(DatasetCase).where(
                DatasetCase.dataset_id == dataset.id, DatasetCase.input.like("Clerk train%")
            )
        )
        assert erased is not None
        erased.anonymised_at = datetime.now(UTC)
        await db.flush()
        versions = {dataset.id: dataset.latest_version}

        counted = await dataset_repo.train_case_counts(
            db, versions, organization_id=ctx.organization_id
        )

        read = await ImprovementSearchService(db).train_questions(
            organization_id=ctx.organization_id,
            dataset_id=dataset.id,
            dataset_version=dataset.latest_version,
            drawn=None,
        )
        assert counted == {dataset.id: len(read)} == {dataset.id: 11}
        options, _ = await SkillSearchService(db).options(ctx, skill, None, window_days=30)
        assert [o.train_questions for o in options] == [11]
        stranger = await _owner(db)
        assert (
            await dataset_repo.train_case_counts(
                db, versions, organization_id=stranger.organization_id
            )
            == {}
        )
        assert (
            await dataset_repo.train_case_counts(db, {}, organization_id=ctx.organization_id) == {}
        )

    async def test_a_skill_test_set_is_never_an_agents_own(self, db, monkeypatch):
        fixed_evidence(monkeypatch)
        ctx = await _owner(db)
        skill = await _skill(db, ctx, f"refunds-{uuid.uuid4().hex[:6]}")
        clerk = await _serving(db, ctx, "Clerk", _spec(skill))
        await _dataset(db, ctx, "Skill-set", agent=clerk, skill=skill)

        assert await SkillCheckService(db).own_dataset(ctx, clerk.id) is None


class TestMergesAndVariantsOwners:
    async def test_a_merge_session_cannot_search(self, db, monkeypatch):
        fixed_evidence(monkeypatch)
        ctx = await _owner(db)
        skill = await _skill(db, ctx, f"refunds-{uuid.uuid4().hex[:6]}")
        fork = await _fork(db, ctx, skill, "Refunds take 21 days.")
        run = SkillImprovementRun(
            organization_id=ctx.organization_id,
            skill_id=skill.id,
            fork_id=fork.id,
            purpose="catch_up",
            mode="search",
            base_version_id=uuid.uuid4(),
            window_days=30,
            estimate_usd=Decimal(0),
            budget_usd=Decimal(1),
        )
        with pytest.raises(IntegrityError, match="run_search"):
            async with db.begin_nested():
                db.add(run)

    async def test_a_variant_belongs_to_one_attempt_and_one_is_never_read_as_the_other(
        self, db, monkeypatch
    ):
        line = await _line(db, monkeypatch)
        _checked(db, monkeypatch)
        run = await _begun(db, line)
        attempt = await _attempt(db, run)

        assert (
            await improvement_repo.list_variants(
                db, organization_id=run.organization_id, iteration_id=attempt.id
            )
            == []
        )
        stranger = await _owner(db)
        assert (
            await improvement_repo.list_variants(
                db, organization_id=stranger.organization_id, skill_iteration_id=attempt.id
            )
            == []
        )
        variant = ImprovementSearchVariant(
            organization_id=run.organization_id,
            generation=1,
            instructions="x",
            text_hash="x" * 64,
            status="pending",
            cases_scored=0,
            cases_passed=0,
            estimate_usd=Decimal(0),
            cost_usd=Decimal(0),
        )
        with pytest.raises(IntegrityError, match="owner"):
            async with db.begin_nested():
                db.add(variant)


class TestScoring:
    async def test_variants_are_graded_on_the_datasets_grading_not_the_skill_test_set(
        self, db, monkeypatch
    ):
        line = await _line(db, monkeypatch)
        _checked(db, monkeypatch)
        run = await _begun(db, line, search=_options(max_variants=2, per_generation=1))
        graded: list[str] = []
        original = ScoringService.evaluate

        async def evaluate(self, ctx, view, *args, **kwargs):
            graded.append(view.input)
            assert kwargs["improvement_run_id"] is None
            return await original(self, ctx, view, *args, **kwargs)

        with patch.object(ScoringService, "evaluate", new=evaluate):
            await _units(db, run, Searcher(db))

        assert len(graded) == 24
        assert all(question.startswith("Clerk train question") for question in graded)


class TestWhatTheSearchAnswersWith:
    async def test_the_person_may_choose_another_agent_of_the_line(self, db, monkeypatch):
        line = await _line(db, monkeypatch)
        _checked(db, monkeypatch)
        run = await _begun(db, line, search_agent_id=line.other.id)
        model = Searcher(db)

        await _units(db, run, model)

        assert model.answering == {line.other.id}
        assert model.asked and all(q.startswith("Desk train question") for q in model.asked)
        assert model.lines == {None}

    async def test_a_dataset_the_person_may_not_run_is_named_and_refused(self, db, monkeypatch):
        line = await _line(db, monkeypatch)
        _checked(db, monkeypatch)
        service = SkillImprovementService(db)
        narrowed = replace(
            line.ctx,
            key_scopes=frozenset(
                {
                    Perm.SKILLS_VIEW,
                    Perm.SKILLS_EDIT,
                    Perm.RUNS_VIEW,
                    Perm.AGENTS_VIEW,
                    Perm.AGENTS_RUN,
                    Perm.DATASETS_VIEW,
                }
            ),
        )

        quote = await service.estimate(
            narrowed, line.skill.id, SkillImprovementTarget(mode="search", search=_options())
        )
        assert {a.reason for a in quote.search_agents} == {"no_dataset_access"}
        with pytest.raises(BadRequestError, match="may not run the dataset"):
            await service.start(narrowed, line.skill.id, _searching())

    async def test_a_search_on_a_fork_serves_its_variants_on_the_fork_alone(self, db, monkeypatch):
        fixed_evidence(monkeypatch)
        _checked(db, monkeypatch)
        ctx = await _owner(db)
        await _improver(db, ctx)
        skill = await _skill(db, ctx, f"refunds-{uuid.uuid4().hex[:6]}")
        await SkillService(db).update(ctx, skill.id, SkillUpdate(content=_BODY))
        await db.refresh(skill)
        fork = await _fork(db, ctx, skill)
        clerk = await _serving(db, ctx, "Clerk", _spec(skill, fork_id=str(fork.id)))
        await _dataset(db, ctx, "Clerk", agent=clerk)
        line = Line(ctx, skill, clerk, clerk)
        model = Searcher(db)

        run = await _begun(db, line, fork_id=fork.id)
        await _units(db, run, model)
        run = await _settled(db, line, run)

        assert model.lines == {fork.id}
        assert run.stage == "filtering" and run.fork_id == fork.id
        batch = await db.get(SpecProposalBatch, (await _attempt(db, run)).batch_id)
        assert batch is not None and batch.fork_id == fork.id


class TestASearchThatCannotGoOn:
    async def test_an_agent_with_too_few_questions_left_stops_it_before_anything_is_spent(
        self, db, monkeypatch
    ):
        line = await _line(db, monkeypatch)
        _checked(db, monkeypatch)
        run = await _to_search(db, line)
        rows = await db.scalars(select(DatasetCase).where(DatasetCase.input.like("Clerk train%")))
        for row in rows:
            row.improvement_partition = "holdout"
        await db.flush()

        await SkillImprovementService(db).advance(run.id, line.ctx.organization_id)

        run = await _row(db, run.id)
        assert (run.status, run.stop_reason) == ("stopped", "no_data")
        assert run.error is not None and "training questions" in run.error
        assert (await _attempt(db, run)).search_cost_usd == 0

    async def test_lost_access_stops_it_as_a_permission_the_same_step_takes_again(
        self, db, monkeypatch
    ):
        line = await _line(db, monkeypatch)
        _checked(db, monkeypatch)
        run = await _to_search(db, line)
        service = SkillImprovementService(db)

        with patch(
            "app.services.skill_improvement_search.runs_dataset", AsyncMock(return_value=False)
        ):
            await service.advance(run.id, line.ctx.organization_id)

        run = await _row(db, run.id)
        assert (run.status, run.stop_reason) == ("stopped", "permission")
        assert run.error is not None and "can no longer run" in run.error
        with _priced():
            quote = await service.estimate_continuation(
                line.ctx, line.skill.id, run.id, SkillContinue()
            )
        assert (quote.mode, quote.number) == ("resume", 1)

    async def test_an_agent_that_left_the_line_stops_it_as_stale(self, db, monkeypatch):
        line = await _line(db, monkeypatch)
        _checked(db, monkeypatch)
        run = await _to_search(db, line)
        service = SkillImprovementService(db)
        others = [
            item
            for item in await service.search.skill_agents.line_agents(line.skill, None)
            if item.agent.id != line.clerk.id
        ]

        with patch.object(SkillAgentService, "line_agents", AsyncMock(return_value=others)):
            await service.advance(run.id, line.ctx.organization_id)

        run = await _row(db, run.id)
        assert (run.status, run.stop_reason) == ("stopped", "stale")
        assert run.error == "The agent chosen for the search no longer answers on this line"

    async def test_an_agent_the_actor_no_longer_sees_stops_it_for_permission(self, db, monkeypatch):
        line = await _line(db, monkeypatch)
        _checked(db, monkeypatch)
        run = await _to_search(db, line)

        with patch(
            "app.services.authz.engine.AuthorizationService.accessible_ids",
            AsyncMock(return_value=set()),
        ):
            await SkillImprovementService(db).advance(run.id, line.ctx.organization_id)

        run = await _row(db, run.id)
        assert (run.status, run.stop_reason) == ("stopped", "permission")
        assert run.error == (
            "Whoever took the step can no longer see the agent chosen for the search"
        )

    async def test_a_search_with_no_progress_for_too_long_fails_as_stalled(self, db, monkeypatch):
        line = await _line(db, monkeypatch)
        _checked(db, monkeypatch)
        run = await _begun(db, line)
        long_ago = datetime.now(UTC) - timedelta(days=2)
        run.heartbeat_at = run.stage_started_at = run.created_at = long_ago
        await db.flush()

        await SkillImprovementService(db).advance(run.id, line.ctx.organization_id)

        run = await _row(db, run.id)
        assert (run.status, run.stage, run.stop_reason) == ("failed", "searching", "stalled")

    async def test_questions_that_cannot_be_scored_stop_it_with_why(self, db, monkeypatch):
        line = await _line(db, monkeypatch)
        _checked(db, monkeypatch)
        run = await _to_search(db, line)
        from app.services.eval_run import EvalRunService

        refused = BadRequestError(message="Nothing in this dataset can be graded")
        with patch.object(EvalRunService, "plan", side_effect=refused):
            await SkillImprovementService(db).advance(run.id, line.ctx.organization_id)

        run = await _row(db, run.id)
        assert (run.status, run.stop_reason) == ("stopped", "stale")
        assert run.error == (
            "The chosen agent's questions cannot be scored: Nothing in this dataset can be graded"
        )

    async def test_a_dataset_whose_grading_changed_stops_it_as_stale(self, db, monkeypatch):
        from app.schemas.scoring import DatasetScoring

        line = await _line(db, monkeypatch)
        _checked(db, monkeypatch)
        run = await _begun(db, line)
        attempt = await _attempt(db, run)
        assert attempt.search is not None
        dataset = await db.get(Dataset, uuid.UUID(attempt.search["target"]["dataset_id"]))
        assert dataset is not None
        scoring = DatasetScoring.model_validate(dataset.scoring or {})
        judge = scoring.judge.model_copy(update={"pass_at": max(1, scoring.judge.pass_at - 1)})
        dataset.scoring = scoring.model_copy(update={"judge": judge}).model_dump(mode="json")
        await db.flush()

        await SkillSearchWorker(run.id, run.organization_id, sessions=_sessions(db)).run()
        run = await _settled(db, line, run)

        assert (run.status, run.stop_reason) == ("stopped", "stale")
        assert run.error is not None and "grading" in run.error


class TestTheCheckOfASearchWinner:
    async def test_copies_of_the_searchs_training_questions_are_not_measured_anywhere(
        self, db, monkeypatch
    ):
        """The skill's test set and other agents' questions may hold a copy of a question
        the search trained on; the check, run for real, measures neither copy."""
        line = await _line(db, monkeypatch)
        copied = "Clerk train question 1"
        service = DatasetService(db)
        datasets = {
            name: await db.scalar(select(Dataset).where(Dataset.name.like(f"{name}-%")))
            for name in ("Skill-set", "Desk")
        }
        for dataset in datasets.values():
            assert dataset is not None
            await service.add_case(
                line.ctx,
                dataset.id,
                DatasetCaseCreate(input=copied, checks=[{"type": "contains", "value": "30 days"}]),
            )
        for row in await db.scalars(select(DatasetCase).where(DatasetCase.input == copied)):
            if row.dataset_id in {d.id for d in datasets.values() if d is not None}:
                row.improvement_partition = "holdout"
        await db.flush()
        run = await _begun(db, line)
        await _units(db, run, Searcher(db))
        run = await _settled(db, line, run)
        assert run.stage == "filtering"
        copies = {
            row.dataset_id: row.case_id
            for row in await db.scalars(select(DatasetCase).where(DatasetCase.input == copied))
        }

        await _next_step(db, line.ctx, run)

        check = await db.scalar(select(SkillCheck).where(SkillCheck.skill_id == line.skill.id))
        assert check is not None and input_hash(copied) in check.evidence_input_hashes
        target = (await _attempt(db, run)).search["target"]
        assert check.search_source == {
            "agent_id": target["agent_id"],
            "dataset_id": target["dataset_id"],
        }
        skill_set = datasets["Skill-set"]
        assert skill_set is not None
        runs = list(await db.scalars(select(EvalRun).where(EvalRun.dataset_id == skill_set.id)))
        assert runs
        for eval_run in runs:
            measured = ProposalCheckRecord.model_validate(eval_run.proposal_check).measurement
            assert measured is not None
            assert copies[skill_set.id] in measured.excluded_case_ids
            assert copies[skill_set.id] not in measured.holdout_case_ids
        desk = datasets["Desk"]
        assert desk is not None
        quote = await EvalRunService(db).estimate(
            line.ctx,
            line.other.id,
            EvalRunRequest(dataset_id=desk.id, version=1, baseline_version=1, paired_baseline=True),
            proposal_check=ProposalCheckRecord(
                kind="skill",
                base_version=1,
                suggestions=1,
                evidence_run_ids=check.evidence_run_ids,
                evidence_input_hashes=check.evidence_input_hashes,
            ),
        )
        assert quote.proposal_check is not None and quote.proposal_check.measurement is not None
        assert copies[desk.id] in quote.proposal_check.measurement.excluded_case_ids


class TestASearchsCostIsNeverLost:
    async def test_a_unit_killed_before_it_records_keeps_what_its_answers_spent(
        self, db, monkeypatch
    ):
        line = await _line(db, monkeypatch)
        _checked(db, monkeypatch)
        run = await _begun(db, line)

        async def killed(self, unit, answered):
            raise asyncio.CancelledError

        with (
            _answering(Searcher(db)),
            _priced(),
            patch("app.services.improvement_search.CASE_PARALLELISM", 1),
            patch.object(SkillSearchWorker, "_record_score", new=killed),
            pytest.raises(asyncio.CancelledError),
        ):
            await SkillSearchWorker(run.id, run.organization_id, sessions=_sessions(db)).run()

        attempt = await _attempt(db, run)
        assert attempt.search_cost_usd == Decimal("0.12")
        assert await skill_improvement_repo.spent(
            db, run.id, organization_id=run.organization_id
        ) >= Decimal("0.12")

    async def test_a_session_stopped_while_its_answers_land_still_counts_them(
        self, db, monkeypatch
    ):
        line = await _line(db, monkeypatch)
        _checked(db, monkeypatch)
        run = await _begun(db, line)
        stopped = False

        async def stop_midway(self, unit, answered):
            nonlocal stopped
            stopped = True
            await SkillImprovementService(db).cancel(line.ctx, line.skill.id, run.id)
            return await original(self, unit, answered)

        original = SkillSearchWorker._record_score
        with (
            _answering(Searcher(db)),
            _priced(),
            patch("app.services.improvement_search.CASE_PARALLELISM", 1),
            patch.object(SkillSearchWorker, "_record_score", new=stop_midway),
        ):
            await SkillSearchWorker(run.id, run.organization_id, sessions=_sessions(db)).run()

        assert stopped and (await _row(db, run.id)).status == "cancelled"
        assert (await _attempt(db, run)).search_cost_usd == Decimal("0.12")

    async def test_a_proposal_refused_before_it_ran_costs_nothing(self, db, monkeypatch):
        line = await _line(db, monkeypatch)
        _checked(db, monkeypatch)
        run = await _begun(db, line)
        refused = AsyncMock(side_effect=BadRequestError(message="No model for the improver"))

        with patch.object(SystemAgentRunner, "run", new=refused):
            await _units(db, run, Searcher(db))

        attempt = await _attempt(db, run)
        assert attempt.search is not None and attempt.search["stop_reason"] == "proposal"
        # The starting body's twelve answers at 0.01; the refused round adds nothing.
        assert attempt.search_cost_usd == Decimal("0.12")


class TestASkillSearchTakesTheLoopsLimits:
    """What the search loop does for an agent - a unit's deadline, the proposal attempts,
    the per-unit access check, the longer-text surcharge, erasure - it does for a skill."""

    @staticmethod
    def _clock() -> tuple[Any, Callable[[str], Any]]:
        now = [0.0]

        async def tick(_prompt: str) -> None:
            now[0] += 1

        return SimpleNamespace(monotonic=lambda: now[0]), tick

    async def test_a_variant_is_scored_over_units_with_each_question_asked_once(
        self, db, monkeypatch
    ):
        line = await _line(db, monkeypatch)
        _checked(db, monkeypatch)
        run = await _begun(db, line)
        clock, tick = self._clock()
        model = Searcher(db, before=tick)

        with (
            patch("app.services.improvement_search.UNIT_SECONDS", 5),
            patch("app.services.improvement_search.time", clock),
        ):
            await _units(db, run, model)

        attempt = await _attempt(db, run)
        variants = await improvement_repo.list_variants(
            db, organization_id=line.ctx.organization_id, skill_iteration_id=attempt.id
        )
        seed = next(v for v in variants if v.generation == 0)
        scored = [v for v in variants if v.status == "scored"]
        assert (seed.status, seed.cases_scored, seed.cost_usd) == ("scored", 12, Decimal("0.12"))
        for number in range(12):
            assert model.asked.count(f"Clerk train question {number}") == len(scored)
        assert attempt.search is not None and attempt.search.get("partial") is None
        assert attempt.search_cost_usd == Decimal("0.01") * len(model.asked) + Decimal(
            "0.02"
        ) * len(model.proposals)

    async def test_an_answer_cut_at_the_stop_is_counted_at_its_cap(self, db, monkeypatch):
        line = await _line(db, monkeypatch)
        _checked(db, monkeypatch)
        run = await _begun(db, line)
        attempt = await _attempt(db, run)
        questions = [SimpleNamespace(case_id=uuid.uuid4()) for _ in range(2)]
        done = search_module._Answered(share=1.0)

        async def answer(_unit: object, question: SimpleNamespace) -> object:
            if question is questions[0]:
                await asyncio.sleep(30)
            return done

        worker = SkillSearchWorker(run.id, run.organization_id, sessions=_sessions(db))
        with (
            patch.object(worker, "_answer", answer),
            patch.object(worker, "_still_searching", AsyncMock(return_value=True)),
        ):
            now = time.monotonic()
            answered = await worker._answer_all(
                SimpleNamespace(  # ty: ignore[invalid-argument-type]
                    questions=questions, iteration_id=attempt.id, answer_cap=Decimal("0.05")
                ),
                now + 60,
                now + 0.2,
            )

        assert answered[questions[0].case_id].deferred
        assert answered[questions[1].case_id] == done
        await db.refresh(attempt)
        assert attempt.search_cost_usd == Decimal("0.05")

    async def test_a_model_that_keeps_failing_ends_the_search_after_its_attempts(
        self, db, monkeypatch
    ):
        line = await _line(db, monkeypatch)
        _checked(db, monkeypatch)
        run = await _begun(db, line)
        model = Searcher(db, failing=[ModelHTTPError(503, "gpt-test") for _ in range(5)])

        await _units(db, run, model)

        attempt = await _attempt(db, run)
        assert attempt.search is not None and attempt.search["stop_reason"] == "proposal"
        assert len(model.failing) == 5 - MAX_PROPOSAL_ATTEMPTS
        assert attempt.search_cost_usd >= Decimal("0.12")

    async def test_a_round_the_model_failed_once_is_asked_again(self, db, monkeypatch):
        line = await _line(db, monkeypatch)
        _checked(db, monkeypatch)
        run = await _begun(db, line)
        model = Searcher(db, failing=[ModelHTTPError(429, "gpt-test")])

        await _units(db, run, model)

        search = (await _attempt(db, run)).search
        assert search is not None and search["stop_reason"] != "proposal"
        assert search["proposal_attempts"] == 0
        assert model.failing == [] and model.proposals

    async def test_a_note_given_with_try_again_reaches_every_round_of_proposals(
        self, db, monkeypatch
    ):
        line = await _line(db, monkeypatch)
        _checked(db, monkeypatch)
        run = await _begun(db, line)
        attempt = await _attempt(db, run)
        attempt.note = "Keep every answer under fifty words"
        await db.flush()
        model = Searcher(db)

        await _units(db, run, model)

        assert model.proposals
        for prompt in model.proposals:
            assert "<note>\nKeep every answer under fifty words\n</note>" in prompt
            assert "<skill_body>" in prompt and "each version's skill body" in prompt

    async def test_an_actor_who_loses_access_meanwhile_stops_it_for_permission(
        self, db, monkeypatch
    ):
        line = await _line(db, monkeypatch)
        _checked(db, monkeypatch)
        run = await _begun(db, line)
        model = Searcher(db)

        with patch("app.services.skill_search_access.runs_dataset", AsyncMock(return_value=False)):
            with _answering(model), _priced():
                await SkillSearchWorker(run.id, run.organization_id, sessions=_sessions(db)).run()
            await SkillImprovementService(db).advance(run.id, line.ctx.organization_id)

        assert model.asked == []
        run = await _row(db, run.id)
        assert (run.status, run.stop_reason) == ("stopped", "permission")
        assert run.error is not None and "can no longer run" in run.error

    async def test_a_longer_body_is_not_charged_on_top_of_the_reserved_body(self, db, monkeypatch):
        line = await _line(db, monkeypatch)
        _checked(db, monkeypatch)
        run = await _begun(db, line)
        surcharge = AsyncMock(return_value=Decimal(1))

        with patch("app.services.improvement_search._longer_instructions_usd", surcharge):
            await _units(db, run, Searcher(db))

        surcharge.assert_not_awaited()
        search = (await _attempt(db, run)).search
        assert search is not None and search["stop_reason"] != "budget"

    async def test_erasing_a_person_in_its_dataset_clears_the_variants_edits_and_check(
        self, db, monkeypatch
    ):
        line = await _line(db, monkeypatch)
        _checked(db, monkeypatch)
        run = await _begun(db, line, search=_options(max_variants=4, per_generation=3))
        better = [
            {"instructions": _WINDOW, "rationale": "Name the window"},
            {"instructions": _WINDOW + "\nThank the customer.", "rationale": "Both"},
        ]
        await _units(db, run, Searcher(db, variants=better))
        run = await _settled(db, line, run)
        service = SkillImprovementService(db)
        found = (await service.read(line.ctx, line.skill.id, run.id)).iterations[0].variant_search
        assert found is not None and len(found.top) == 2
        replaced = (await _attempt(db, run)).batch_id
        await service.choose_variant(
            line.ctx, line.skill.id, run.id, SearchChoice(variant_id=found.top[1].id)
        )
        await service.advance(run.id, line.ctx.organization_id)
        await _next_step(db, line.ctx, run)
        attempt = await _attempt(db, run)
        assert attempt.batch_id is not None and attempt.skill_check_id is not None
        assert replaced is not None and replaced != attempt.batch_id
        case = await db.scalar(
            select(DatasetCase).where(DatasetCase.input == "Clerk train question 0")
        )
        assert case is not None

        variants = await personal_data_repo.clear_search_variant_text(db, [case.id])
        winners = await personal_data_repo.clear_skill_search_winners(db, [case.id])

        assert variants > 0 and winners > 0
        kept = await improvement_repo.list_variants(
            db, organization_id=line.ctx.organization_id, skill_iteration_id=attempt.id
        )
        assert all(v.instructions == "" and v.rationale == "" for v in kept)
        assert all(v.train_score is not None for v in kept if v.status == "scored")
        hunks = list(
            await db.scalars(
                select(SpecProposalHunk).where(
                    SpecProposalHunk.batch_id.in_([attempt.batch_id, replaced])
                )
            )
        )
        assert {h.batch_id for h in hunks} == {attempt.batch_id, replaced}
        assert all(h.new_text == "" and h.edited_text is None for h in hunks)
        check = await db.get(SkillCheck, attempt.skill_check_id)
        assert check is not None
        await db.refresh(check)
        assert check.candidate_content == ""
        stopped = await _row(db, run.id)
        assert (stopped.status, stopped.stop_reason) == ("stale", "stale")
        assert stopped.error is not None and "was erased" in stopped.error


async def test_a_search_start_keeps_its_budgets_monetary_terms(db, monkeypatch):
    line = await _line(db, monkeypatch)
    _checked(db, monkeypatch)

    run = await _to_search(db, line)

    assert {"budget_usd", "search.budget_usd"} <= set(run.monetary_terms)


async def test_a_search_resumed_after_losing_access_is_quoted_what_it_has_left(db, monkeypatch):
    line = await _line(db, monkeypatch)
    _checked(db, monkeypatch)
    run = await _begun(db, line)
    service = SkillImprovementService(db)
    with _answering(Searcher(db)), _priced(), _proposal_costs():
        await SkillSearchWorker(run.id, run.organization_id, sessions=_sessions(db)).run()
    spent = (await _attempt(db, run)).search_cost_usd
    assert spent > 0
    with patch("app.services.skill_search_access.runs_dataset", AsyncMock(return_value=False)):
        await service.advance(run.id, line.ctx.organization_id)
    assert (await _row(db, run.id)).stop_reason == "permission"

    quote = await service.estimate_continuation(line.ctx, line.skill.id, run.id, SkillContinue())

    assert quote.mode == "resume" and quote.total_usd == Decimal("3") - spent


async def test_an_earlier_attempt_withheld_leaves_the_current_one_to_act_on(db, monkeypatch):
    line = await _line(db, monkeypatch)
    _checked(db, monkeypatch)
    run = await _begun(db, line)
    await _units(db, run, Searcher(db, variants=[{"instructions": _POLITE}]))
    run = await _settled(db, line, run)
    await _next_step(db, line.ctx, run)
    earlier = await skill_improvement_repo.get_iteration(
        db, organization_id=line.ctx.organization_id, run_id=run.id, number=1
    )
    assert earlier is not None and earlier.search is not None
    # The earlier attempt answered from a dataset that is gone since.
    gone = {**earlier.search["target"], "dataset_id": str(uuid.uuid4())}
    earlier.search = {**earlier.search, "target": gone}
    await db.flush()

    read = await SkillImprovementService(db).read(line.ctx, line.skill.id, run.id)

    assert [attempt.text_hidden for attempt in read.iterations] == [True, False]
    assert read.text_hidden is False
