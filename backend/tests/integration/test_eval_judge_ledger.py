"""Paid judges are durably attributed before model IO and before a score exists."""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Never
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import dialect
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.exceptions import BadRequestError
from app.core.permissions import AuthContext
from app.db.models.agent import Agent
from app.db.models.agent_run import AgentRun
from app.db.models.case_score import CaseScore
from app.db.models.eval_run import EvalRun, EvalRunCaseJudgeRun
from app.repositories import eval_run_repo
from app.schemas.eval_run import EvalRunRequest
from app.services.eval_run import EvalRunService
from app.services.eval_run_worker import EvalRunWorker, _QuoteStop
from app.services.system_agent_runner import SystemAgentRunner
from tests.integration.test_eval_runs import (
    Model,
    _agent,
    _dataset,
    _judged,
    _owner,
    _quoted,
    _run_to_end,
)
from tests.integration.test_eval_runs import _environment as _environment

pytestmark = pytest.mark.anyio


def _judge(ctx: AuthContext, agent: Agent, cost: str = "0.25") -> AgentRun:
    return AgentRun(
        organization_id=ctx.organization_id,
        agent_id=agent.id,
        user_id=ctx.user_id,
        surface="eval",
        status="completed",
        model_label="test",
        cost_usd=Decimal(cost),
        started_at=datetime.now(UTC),
    )


@pytest.mark.security
async def test_committed_dear_judge_blocks_next_answer_before_any_score_link_and_survives_failure(
    db: AsyncSession,
    engine: AsyncEngine,
) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _judged(db, ctx, cases=2)
    started, _ = await _quoted(db, ctx, agent, EvalRunRequest(dataset_id=dataset.id))
    run = await db.get(EvalRun, started.id)
    assert run is not None
    run.quoted_usd, run.grading_estimate_usd = Decimal("0.30"), Decimal("0.05")
    arms = await eval_run_repo.list_arms(db, [run.id], organization_id=ctx.organization_id)
    arms[0].answer_usd = Decimal("0.10")
    await db.commit()
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    opened: list[UUID] = []

    async def judging(
        self: SystemAgentRunner,
        judge_ctx: AuthContext,
        *,
        on_run_open: Callable[[AgentRun], Awaitable[None]] | None = None,
        **_kwargs: object,
    ) -> Never:
        judge = _judge(ctx, agent, "0")
        db.add(judge)
        await db.flush()
        callback = on_run_open
        assert callback is not None
        await callback(judge)
        child = _judge(ctx, agent)
        child.parent_run_id = judge.id
        db.add(child)
        await db.flush()
        await callback(child)
        await db.commit()
        judge.cost_usd = Decimal("0.25")
        await db.commit()
        opened.append(judge.id)
        # Another drainer can see the completed judge while score_case still awaits it.
        assert await db.scalar(select(CaseScore.id)) is None
        async with sessions.begin() as other:
            stop = await EvalRunWorker(run.id, ctx.organization_id)._quote_reached(other)
            assert stop is not None and not stop.missing_prices
        raise RuntimeError("grading failed after its paid model call")

    model = Model(db, cost=lambda _: Decimal("0.10"))
    with patch.object(SystemAgentRunner, "run", new=judging):
        await _run_to_end(db, model, run.id, ctx)

    assert len(model.calls) == len(opened) == 1
    assert (
        list(
            await db.scalars(
                eval_run_repo.judge_run_ids(
                    select(EvalRun.id).where(EvalRun.id == run.id),
                    organization_id=ctx.organization_id,
                )
            )
        )
        == opened
    )
    spending = await eval_run_repo.spending(db, run.id, organization_id=ctx.organization_id)
    assert spending.spent_usd == Decimal("0.35")
    read = await EvalRunService(db).get(ctx, run.id)
    assert read.cost_usd == Decimal("0.35")
    retained_judge = await db.get(AgentRun, opened[0])
    assert retained_judge is not None
    await db.delete(retained_judge)
    await db.flush()
    retained = await EvalRunService(db).get(ctx, run.id)
    assert retained.cost_usd == Decimal("0.10")
    assert retained.cost_is_partial


@pytest.mark.security
async def test_multiple_judges_are_counted_once_beside_legacy_score_links(db: AsyncSession) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=1)
    started, _ = await _quoted(db, ctx, agent, EvalRunRequest(dataset_id=dataset.id))
    await _run_to_end(db, Model(db), started.id, ctx)
    [attempt] = await eval_run_repo.list_cases(db, started.id, organization_id=ctx.organization_id)
    score = await db.get(CaseScore, attempt.case_score_id)
    assert score is not None
    first, second = _judge(ctx, agent, "0.20"), _judge(ctx, agent, "0.30")
    db.add_all([first, second])
    await db.flush()
    for judge in (first, second, first):
        await eval_run_repo.record_judge_run(
            db,
            eval_run_id=started.id,
            eval_run_case_id=attempt.id,
            agent_run_id=judge.id,
            organization_id=ctx.organization_id,
        )
    score.results = [
        *score.results,
        {**score.results[0], "judge_run_id": str(first.id)},
        {**score.results[0], "judge_run_id": str(first.id)},
    ]
    await db.flush()
    ids = list(
        await db.scalars(
            eval_run_repo.judge_run_ids(
                select(EvalRun.id).where(EvalRun.id == started.id),
                organization_id=ctx.organization_id,
            )
        )
    )
    assert set(ids) == {first.id, second.id}
    spending = await eval_run_repo.spending(db, started.id, organization_id=ctx.organization_id)
    assert spending.spent_usd == Decimal("0.51")
    assert (await EvalRunService(db).get(ctx, started.id)).cost_usd == Decimal("0.51")
    await db.delete(first)
    await db.flush()
    retained = await EvalRunService(db).get(ctx, started.id)
    assert retained.cost_usd == Decimal("0.31")
    assert retained.cost_is_partial


@pytest.mark.security
@pytest.mark.parametrize(
    "mismatch", ["org", "eval", "existing_eval", "case", "run", "binding", "child"]
)
async def test_judge_links_refuse_other_tenants_attempts_and_runs(
    db: AsyncSession,
    mismatch: str,
) -> None:
    ctx = await _owner(db)
    agent, _ = await _agent(db, ctx)
    dataset = await _dataset(db, ctx, cases=2)
    started, _ = await _quoted(db, ctx, agent, EvalRunRequest(dataset_id=dataset.id))
    cases = await eval_run_repo.list_cases(db, started.id, organization_id=ctx.organization_id)
    judge = _judge(ctx, agent)
    db.add(judge)
    await db.flush()
    if mismatch == "binding":
        await eval_run_repo.record_judge_run(
            db,
            eval_run_id=started.id,
            eval_run_case_id=cases[1].id,
            agent_run_id=judge.id,
            organization_id=ctx.organization_id,
        )
    if mismatch == "existing_eval":
        await eval_run_repo.record_judge_run(
            db,
            eval_run_id=started.id,
            eval_run_case_id=cases[0].id,
            agent_run_id=judge.id,
            organization_id=ctx.organization_id,
        )
    if mismatch == "child":
        judge.parent_run_id = judge.id
        await db.flush()
    with pytest.raises(BadRequestError, match="does not belong"):
        await eval_run_repo.record_judge_run(
            db,
            eval_run_id=uuid4() if mismatch in ("eval", "existing_eval") else started.id,
            eval_run_case_id=uuid4() if mismatch == "case" else cases[0].id,
            agent_run_id=uuid4() if mismatch == "run" else judge.id,
            organization_id=uuid4() if mismatch == "org" else ctx.organization_id,
        )
    if mismatch not in ("binding", "existing_eval"):
        assert await db.scalar(select(EvalRunCaseJudgeRun.agent_run_id)) is None


@pytest.mark.parametrize("status", [None, "cancelled", "completed", "failed"])
async def test_legacy_price_stop_preserves_missing_or_terminal_runs(
    db: AsyncSession,
    status: str | None,
) -> None:
    ctx = await _owner(db)
    run_id = uuid4()
    if status is not None:
        agent, _ = await _agent(db, ctx)
        dataset = await _dataset(db, ctx, cases=1)
        started, _ = await _quoted(db, ctx, agent, EvalRunRequest(dataset_id=dataset.id))
        run_id = started.id
        run = await db.get(EvalRun, run_id)
        assert run is not None
        run.status, run.error = status, "previous outcome"
        await db.flush()
    await EvalRunWorker(run_id, ctx.organization_id)._stop_for_price(
        db, _QuoteStop(Decimal(1), missing_prices=True)
    )
    if status is not None:
        assert run.status == status and run.error == "previous outcome"


def test_judge_query_keeps_ledger_ids_in_sql_with_bounded_parameters() -> None:
    query = eval_run_repo.judge_run_ids(
        select(EvalRun.id).where(EvalRun.id == uuid4()), organization_id=uuid4()
    )
    compiled = query.compile(dialect=dialect())
    assert " UNION " in str(compiled)
    assert "eval_run_case_judge_runs" in str(compiled)
    # Ledger size and repeated legacy criteria never create a parameter per judge.
    assert len(compiled.params) < 10
