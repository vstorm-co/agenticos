"""Which scorers a dataset's configuration turns on, without a database.
The integration suite scores with every scorer on; these are the switches that
leave one out.
"""

import threading
import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.exceptions import AuthorizationError, BadRequestError
from app.core.permissions import OrgRoleName
from app.db.models.case_score import CaseScore
from app.db.models.dataset import DatasetCase
from app.repositories import agent_repo
from app.schemas.scoring import (
    ChecksScorer,
    DatasetScoring,
    JudgeCreate,
    JudgeScorer,
    RubricCriterion,
    TrajectoryScorer,
)
from app.services import scoring
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.scorers import (
    JUDGE_PROMPT_VERSION,
    CaseView,
    ScoredAnswer,
    ScoredCall,
    judge_criteria,
)
from app.services.scoring import Evaluation, ScoringService

pytestmark = pytest.mark.anyio
CASE = CaseView(
    input="Refund window?",
    history=[],
    reference_answer=None,
    counter_example=None,
    expected_tool_calls=[{"tool": "search_kb", "args": {}}],
    order_mode="any",
    checks=[{"type": "contains", "value": "days"}],
)
ANSWER = ScoredAnswer(text="thirty days", calls=(ScoredCall(tool="search_kb", args={}),))


def _ctx() -> Principal:
    return Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role=OrgRoleName.OWNER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
    )


async def test_switched_off_scorers_leave_no_result() -> None:
    scoring = DatasetScoring(
        checks=ChecksScorer(enabled=False), trajectory=TrajectoryScorer(enabled=False)
    )
    assert await ScoringService(AsyncMock()).evaluate(_ctx(), CASE, ANSWER, scoring) == Evaluation(
        []
    )


async def test_a_case_with_no_expected_calls_has_no_trajectory_to_score() -> None:
    case = CaseView(**{**CASE.__dict__, "expected_tool_calls": [], "checks": []})
    assert await ScoringService(AsyncMock()).evaluate(
        _ctx(), case, ANSWER, DatasetScoring()
    ) == Evaluation([])


async def test_rule_based_checks_run_off_the_event_loop(monkeypatch) -> None:
    threads: list[int] = []
    real = scoring.run_checks

    def recorded(*args, **kwargs):
        threads.append(threading.get_ident())
        return real(*args, **kwargs)

    monkeypatch.setattr(scoring, "run_checks", recorded)
    case = CaseView(**{**CASE.__dict__, "expected_tool_calls": []})
    evaluation = await ScoringService(AsyncMock()).evaluate(_ctx(), case, ANSWER, DatasetScoring())
    assert [result.name for result in evaluation.results] == ["contains 'days'"]
    assert threads and threads[0] != threading.get_ident()


def test_a_score_names_its_case_and_run() -> None:
    case_id, run_id = (uuid.uuid4(), uuid.uuid4())
    assert (
        repr(CaseScore(case_id=case_id, run_id=run_id, passed=True))
        == f"<CaseScore(case={case_id}, run={run_id}, passed=True)>"
    )


class TestJudgePin:
    """Which judge a score names when the run cannot say which version it was."""

    SCORING = DatasetScoring(
        judge=JudgeScorer(
            enabled=True, criteria=[RubricCriterion(name="tone", description="Polite")]
        )
    )

    async def _pin(self, run: MagicMock, scoring: DatasetScoring = SCORING):
        criteria = judge_criteria(CASE, scoring, [])
        return await ScoringService(AsyncMock())._pin(_ctx(), run, criteria, scoring)

    async def test_a_dataset_model_is_pinned_when_its_run_version_was_removed(self) -> None:
        """The explicit model override belongs to the score, even without its base version."""
        scoring = self.SCORING.model_copy(
            update={
                "judge": self.SCORING.judge.model_copy(update={"model_profile_id": uuid.uuid4()})
            }
        )
        pin = await self._pin(MagicMock(agent_id=uuid.uuid4(), agent_version_id=None), scoring)
        assert (pin.model_profile_id, pin.agent_version_id, pin.spec_version) == (
            scoring.judge.model_profile_id,
            None,
            None,
        )
        assert len(pin.rubric_hash) == 64

    async def test_a_version_no_longer_readable_pins_only_its_id(self, monkeypatch) -> None:
        monkeypatch.setattr(agent_repo, "get_version", AsyncMock(return_value=None))
        version_id = uuid.uuid4()
        pin = await self._pin(MagicMock(agent_id=None, agent_version_id=version_id))
        assert (pin.model_profile_id, pin.agent_version_id, pin.spec_version) == (
            None,
            version_id,
            None,
        )


async def test_a_long_run_is_scored_on_its_last_answer(monkeypatch) -> None:
    """The transcript reads oldest first, so a run longer than a page reads its tail."""
    run = MagicMock(id=uuid.uuid4(), started_at=None, ended_at=None, cost_usd=None)
    turns = [MagicMock(role="assistant", content=f"answer {n}") for n in range(150)]

    async def transcript(self, ctx, run_id, *, skip=0, limit=100):
        return (run, turns[skip : skip + limit], len(turns))

    monkeypatch.setattr(scoring.AgentRunnerService, "get_run_transcript", transcript)
    service = ScoringService(AsyncMock())
    monkeypatch.setattr(service, "_calls_of", AsyncMock(return_value=((), True)))
    answer = await service.answer_of(_ctx(), run.id)
    assert answer.text == "answer 149"


async def test_a_role_that_may_not_create_agents_cannot_create_a_judge() -> None:
    """A dataset shared for editing does not make a Viewer someone who creates agents."""
    service = ScoringService(AsyncMock())
    service.datasets.get = AsyncMock(return_value=MagicMock(name="refunds"))
    viewer = Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role=OrgRoleName.VIEWER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=None,
        role_perms=None,
    )
    with pytest.raises(AuthorizationError):
        await service.create_judge(
            viewer, uuid.uuid4(), JudgeCreate(name="Refunds judge", instructions="Be strict.")
        )


async def test_a_score_no_judge_graded_is_scored_again_without_asking_the_judge() -> None:
    service = ScoringService(AsyncMock())
    service.judge = MagicMock(require_runnable=AsyncMock())
    score = MagicMock(results=[{"scorer": "check", "status": "error"}])
    await service._judge_unchanged(_ctx(), score)
    service.judge.require_runnable.assert_not_awaited()


@pytest.mark.parametrize("pinned", [JUDGE_PROMPT_VERSION - 1, None])
async def test_an_eval_runs_score_graded_from_another_prompt_is_not_graded_again(
    pinned, monkeypatch
) -> None:
    monkeypatch.setattr("app.services.scoring.eval_run_repo.get", AsyncMock(return_value=None))
    service = ScoringService(AsyncMock())
    service.judge = MagicMock(require_runnable=AsyncMock())
    score = MagicMock(
        results=[{"scorer": "judge", "status": "error"}],
        scoring=DatasetScoring().model_dump(mode="json", by_alias=True),
        eval_run_id=uuid.uuid4(),
        judge={"prompt_version": pinned},
    )
    with pytest.raises(BadRequestError, match="asked differently") as refused:
        await service._judge_unchanged(_ctx(), score)
    assert refused.value.details["prompt_version"] == pinned


async def test_an_eval_runs_score_its_judge_ran_on_without_a_pin_is_not_graded_again(
    monkeypatch,
) -> None:
    monkeypatch.setattr("app.services.scoring.eval_run_repo.get", AsyncMock(return_value=None))
    service = ScoringService(AsyncMock())
    service.judge = MagicMock(require_runnable=AsyncMock())
    score = MagicMock(
        results=[{"scorer": "judge", "status": "error", "judge_run_id": str(uuid.uuid4())}],
        scoring=DatasetScoring().model_dump(mode="json", by_alias=True),
        eval_run_id=uuid.uuid4(),
        judge=None,
    )
    with pytest.raises(BadRequestError, match="asked differently"):
        await service._judge_unchanged(_ctx(), score)


async def test_an_eval_runs_score_its_judge_never_ran_on_is_graded_again(monkeypatch) -> None:
    monkeypatch.setattr("app.services.scoring.eval_run_repo.get", AsyncMock(return_value=None))
    service = ScoringService(AsyncMock())
    service.judge = MagicMock(require_runnable=AsyncMock())
    score = MagicMock(
        results=[{"scorer": "judge", "status": "skipped", "judge_run_id": None}],
        scoring=DatasetScoring().model_dump(mode="json", by_alias=True),
        eval_run_id=uuid.uuid4(),
        judge=None,
    )
    await service._judge_unchanged(_ctx(), score)
    service.judge.require_runnable.assert_awaited_once()


async def test_no_judge_is_called_when_no_scoped_criterion_applies() -> None:
    from dataclasses import replace

    service = ScoringService(AsyncMock())
    service.judge = MagicMock(run=AsyncMock())
    config = DatasetScoring.model_validate(
        {
            "checks": {"enabled": False},
            "trajectory": {"enabled": False},
            "judge": {
                "enabled": True,
                "criteria": [{"name": "Refund", "description": "Refund rules", "tags": ["refund"]}],
            },
        }
    )
    evaluation = await service.evaluate(
        _ctx(),
        replace(CASE, tags=["delivery"]),
        ScoredAnswer(text="Delivery is free.", calls=()),
        config,
    )
    assert evaluation.results == []
    service.judge.run.assert_not_awaited()


@pytest.mark.security
async def test_a_refused_eval_verdict_does_not_write_or_invalidate_results(monkeypatch):
    from app.core.exceptions import RateLimitError
    from app.schemas.scoring import CaseVerdict

    ctx = _ctx()
    dataset_id, score_id = uuid.uuid4(), uuid.uuid4()
    revision = DatasetCase(id=uuid.uuid4(), dataset_id=dataset_id, from_room=False)
    row = CaseScore(
        id=score_id,
        eval_run_id=uuid.uuid4(),
        human_passed=None,
        case_revision=revision,
        case_revision_id=revision.id,
    )
    service = ScoringService(AsyncMock())
    service.datasets.get = AsyncMock()
    monkeypatch.setattr(scoring.case_score_repo, "get", AsyncMock(return_value=row))
    write = AsyncMock()
    invalidate = AsyncMock()
    monkeypatch.setattr(scoring.case_score_repo, "update", write)
    monkeypatch.setattr(scoring.eval_run_repo, "forget_outcomes", invalidate)
    monkeypatch.setattr(scoring.rate_limit, "_redis", None)
    monkeypatch.setattr(
        scoring.rate_limit,
        "consume_with_local_floor",
        AsyncMock(return_value=scoring.rate_limit.Decision(False, 17)),
    )
    with pytest.raises(RateLimitError) as refused:
        await service.set_verdict(ctx, dataset_id, score_id, CaseVerdict(passed=False))
    assert refused.value.details == {"retry_after_seconds": 17}
    assert row.human_passed is None
    write.assert_not_awaited()
    invalidate.assert_not_awaited()


@pytest.mark.security
async def test_verdict_authorization_precedes_work_admission(monkeypatch):
    from app.schemas.scoring import CaseVerdict

    service = ScoringService(AsyncMock())
    service.datasets.get = AsyncMock(side_effect=AuthorizationError(message="private dataset"))
    admission = MagicMock()
    monkeypatch.setattr(scoring.rate_limit, "eval_computation", admission)
    with pytest.raises(AuthorizationError):
        await service.set_verdict(_ctx(), uuid.uuid4(), uuid.uuid4(), CaseVerdict(passed=False))
    admission.assert_not_called()


async def test_a_code_mode_runs_calls_are_read_as_what_its_script_called(monkeypatch) -> None:
    script = MagicMock(
        tool_call_id="c9",
        tool_name="run_code",
        args={"code": "..."},
        script_calls={
            "calls": [
                {
                    "tool_call_id": "c9__1",
                    "tool_name": "send_email",
                    "args": {"to": "ada@example.com"},
                    "result": "held",
                    "outcome": "success",
                }
            ],
            "omitted": 0,
        },
    )
    monkeypatch.setattr(
        scoring.conversation_repo,
        "list_tool_calls_for_run",
        AsyncMock(return_value=[(script, MagicMock())]),
    )
    monkeypatch.setattr(
        scoring.intercepted_tool_call_repo,
        "list_for_run",
        AsyncMock(return_value=[MagicMock(tool_call_id="c9__1", outcome="blocked")]),
    )
    calls, kept = await ScoringService(AsyncMock())._calls_of(_ctx(), uuid.uuid4())
    assert calls == (ScoredCall(tool="send_email", args={"to": "ada@example.com"}, blocked=True),)
    assert kept


async def test_an_eval_answer_graded_again_reads_a_scripts_calls_in_its_place(monkeypatch) -> None:
    attempt = MagicMock(
        answer="sent",
        cost_usd=None,
        latency_ms=None,
        agent_run_id=uuid.uuid4(),
        calls=[
            {
                "tool": "run_code",
                "args": {},
                "outcome": "executed",
                "reason": None,
                "script": True,
                "omitted": 2,
            },
            {
                "tool": "lookup",
                "args": {"q": 1},
                "outcome": "executed",
                "reason": None,
                "parent": "c9",
            },
            {"tool": "send_email", "args": {}, "outcome": "blocked", "reason": "writes"},
        ],
    )
    monkeypatch.setattr(scoring.eval_run_repo, "case_of_score", AsyncMock(return_value=attempt))
    score = MagicMock(eval_run_id=uuid.uuid4(), id=uuid.uuid4())
    answer = await ScoringService(AsyncMock()).answer_for(_ctx(), score)
    assert answer.calls == (
        ScoredCall(tool="lookup", args={"q": 1}),
        ScoredCall(tool="send_email", args={}, blocked=True),
    )
    assert not answer.calls_kept
