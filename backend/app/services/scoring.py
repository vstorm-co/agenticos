"""Score answers against dataset cases, and keep what each scorer found.

A dataset says how its cases are scored (`DatasetScoring`): rule-based checks,
the tool calls the agent made against the ones expected, and the eval judge on a
rubric and on the reference answer. Scoring one answer runs every configured
scorer and writes a `CaseScore` - the results, whether the case passed, and a
copy of the configuration used. A person's verdict is written beside it later
and never replaces what the scorers said.

The judge is the platform's seeded system agent, run as the person asking for the
score: budget-checked, recorded, visible in Activity. When it cannot run - its
model unavailable, the judge unpublished, the budget spent - its criteria
are recorded as skipped with the reason, the rule-based scorers still score, and
a case whose required judge was skipped or errored is left unscored rather than
passed or failed - and can be graded again, on the same answer, once the cause is
fixed.
"""

import asyncio
import hashlib
from collections.abc import Awaitable, Callable, Iterable, Sequence
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from typing import Any
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.spec import AgentSpec
from app.agents.system_agents import JUDGE
from app.core.audit import record_audit
from app.core.exceptions import (
    AuthorizationError,
    BadRequestError,
    NotFoundError,
    NothingToScoreError,
    SystemAgentOutputError,
    SystemAgentRunError,
    SystemAgentUnavailableError,
)
from app.core.field_errors import field_problems, refused_field
from app.core.permissions import AuthContext, Perm, Scope
from app.core.redaction import redact_secrets
from app.db.locks import LockScope, hold_subject
from app.db.models.agent import Agent, AgentKind
from app.db.models.agent_run import AgentRun, RunStatus
from app.db.models.case_score import CaseScore
from app.db.models.dataset import Dataset, DatasetCase
from app.db.models.intercepted_tool_call import InterceptionOutcome
from app.db.models.resource_grant import Visibility
from app.repositories import (
    agent_repo,
    agent_run_repo,
    case_score_repo,
    conversation_repo,
    credential_repo,
    dataset_repo,
    eval_run_repo,
    intercepted_tool_call_repo,
    knowledge_base_repo,
    personal_data_repo,
    skill_check_repo,
)
from app.schemas.dataset import DatasetRead
from app.schemas.scoring import (
    CaseScoreCreate,
    CaseScoreList,
    CaseScoreRead,
    CaseVerdict,
    DatasetScoring,
    DatasetScoringUpdate,
    JudgeAgreement,
    JudgeCreate,
    JudgePin,
    JudgeTemplate,
    KnowledgeFinding,
    PendingDataset,
    PendingScore,
    Rescored,
    RescoreRequest,
    ReviewQueue,
    ReviewRequest,
    ReviewRequested,
    ReviewWithdrawn,
    RubricCriterion,
    ScoreOutcome,
    ScorerResult,
    SkillCheckAnswer,
)
from app.services import rate_limit
from app.services.access import (
    AGENT,
    DATASET,
    accessible_ids,
    resolve_access,
    visible_resource_ids,
)
from app.services.agent_runner import AgentRunnerService
from app.services.authz import PrincipalService
from app.services.collection_access import readable_kb
from app.services.dataset import DatasetService
from app.services.model_outputs import model_outputs
from app.services.monetary import MonetaryService
from app.services.scorers import (
    JUDGE_PROMPT_VERSION,
    CaseView,
    JudgeCriterion,
    JudgeVerdict,
    ScoredAnswer,
    ScoredCall,
    case_passed,
    every_call_kept,
    graded,
    judge_criteria,
    judge_prompt,
    judge_verdict,
    not_graded,
    rubric_hash,
    run_checks,
    score_trajectory,
    scored_calls,
    verdict_schema,
)
from app.services.system_agent_runner import SystemAgentRunner
from app.services.system_agents import SystemAgentService

_MAX_TURNS = 100
# Enough of an answer to review it; a longer one is read in full from its run.
_MAX_ANSWER = 8_000
# Enough of an unreadable judge answer to see what went wrong. Kept on the score, behind
# the dataset's access - never on the run, which every reader of runs can open.
_SAID = 2_000


def _redact(text: str | None) -> str | None:
    if not text:
        return text
    verdict = redact_secrets(text)
    if verdict.action == "replace" and isinstance(verdict.replacement, str):
        return verdict.replacement
    return text


@dataclass(frozen=True)
class Evaluation:
    """Every scorer's result for one answer, and which judge graded it, if one did."""

    results: list[ScorerResult]
    judge: JudgePin | None = None


@dataclass(frozen=True)
class _AnswerAccess:
    """Whose answers a reader may see: `runs:view`, and view access to the agent that gave them.

    Attributes:
        reads_runs: The reader holds `runs:view`.
        agents: The answering agents still in the organization, by id.
        hidden: The ids among `agents` the reader may not view.
        sees_every_agent: The reader may view every agent, so an answer whose
            agent is gone is checked against nothing and still shown.
    """

    reads_runs: bool
    agents: dict[UUID, Agent]
    hidden: frozenset[UUID]
    sees_every_agent: bool

    def shows(self, agent_id: UUID | None, *, answered: bool) -> bool:
        if not self.reads_runs:
            return False
        agent = None if agent_id is None else self.agents.get(agent_id)
        if agent is None:
            return not answered or self.sees_every_agent
        return agent.id not in self.hidden


def _rank(score: CaseScore) -> tuple[bool, datetime]:
    """Which of a case's scores the review queue keeps: a graded one, then the newest."""
    return score.passed is not None, score.created_at


def ungraded(score: CaseScore) -> bool:
    """Whether some scorer on a score reached no verdict, and could be asked again."""
    return any(result.get("status") in ("skipped", "error") for result in score.results)


def _kept_answer(text: str) -> str | None:
    clipped = text if len(text) <= _MAX_ANSWER else f"{text[:_MAX_ANSWER]}…"
    return _redact(clipped)


# What a new judge grades until the dataset says otherwise - general enough to
# fit any dataset, so a person replaces it rather than keeps it.
STARTING_CRITERION = RubricCriterion(
    name="answers the question",
    description=(
        "Quote what in the answer settles the question, then say whether it is right by "
        "the reference answer or what you were told, and what the question asked that "
        "the answer leaves out."
    ),
)


def _changed_sections(before: DatasetScoring, after: DatasetScoring) -> list[str]:
    """The scorers a scoring change touched, by name: what an audit entry may keep of it.

    A rubric and the checks quote the dataset's own words, so the entry names
    the section and leaves its contents where they are.
    """
    return [
        section
        for section in DatasetScoring.model_fields
        if getattr(before, section) != getattr(after, section)
    ]


def _judge_instructions(dataset: Dataset) -> str:
    """The default judge's prompt, which holds the rules of grading, and what the dataset is."""
    about = f" It is about: {dataset.description}" if dataset.description else ""
    return (
        f"{JUDGE.instructions}\n\nThe answers you grade are to the test questions of the "
        f'dataset "{dataset.name}".{about}'
    )


def _with_knowledge(instructions: str, knowledge: str | None) -> str:
    if knowledge is None or not knowledge.strip():
        return instructions
    return f"{instructions}\n\nWhat you must know to grade:\n{knowledge.strip()}"


def _merged(kept: dict[str, Any], changed: dict[str, Any]) -> dict[str, Any]:
    """`kept` with every value `changed` gives in its place, object by object."""
    merged = dict(kept)
    for key, value in changed.items():
        before = merged.get(key)
        both = isinstance(value, dict) and isinstance(before, dict)
        merged[key] = _merged(before, value) if both else value
    return merged


def _by_dataset(
    counts: list[tuple[Dataset, bool | None, int]], *, editable: set[UUID]
) -> list[PendingDataset]:
    """Each dataset's waiting scores by outcome, the dataset with the most first."""
    tallies: dict[UUID, dict[str, int]] = {}
    names: dict[UUID, str] = {}
    for dataset, passed, count in counts:
        names[dataset.id] = dataset.name
        outcome = "unscored" if passed is None else "passed" if passed else "failed"
        tallies.setdefault(dataset.id, {})[outcome] = count
    datasets = [
        PendingDataset(
            dataset_id=dataset_id,
            name=names[dataset_id],
            can_edit=dataset_id in editable,
            **tally,
        )
        for dataset_id, tally in tallies.items()
    ]
    return sorted(datasets, key=lambda d: (-(d.failed + d.unscored + d.passed), d.name))


def case_view(case: DatasetCase, *, candidate_rooms: Sequence[UUID | None] = ()) -> CaseView:
    return CaseView(
        source_room_ids=tuple(dict.fromkeys((*candidate_rooms, *case.source_room_ids))),
        input=case.input,
        history=case.history,
        reference_answer=case.reference_answer,
        counter_example=case.counter_example,
        expected_tool_calls=case.expected_tool_calls,
        order_mode=case.order_mode,
        checks=case.checks,
        note=case.note,
        tags=case.tags,
    )


def _redacted_finding(found: KnowledgeFinding) -> KnowledgeFinding:
    return found.model_copy(
        update={"source": _redact(found.source), "quote": _redact(found.quote) or found.quote}
    )


def _kept_results(results: list[ScorerResult]) -> list[dict[str, Any]]:
    """Results as a score keeps them: the judge's words, and what it found, with any secret redacted."""
    return [
        result.model_copy(
            update={
                "reason": _redact(result.reason),
                "rule": _redact(result.rule),
                "judge_said": _redact(result.judge_said),
                "unverified_quotes": [
                    _redact(quote) or quote for quote in result.unverified_quotes
                ],
                "knowledge": [_redacted_finding(found) for found in result.knowledge],
            }
        ).model_dump(mode="json")
        for result in results
    ]


class ScoringService:
    """Configure a dataset's scoring, score answers, and record people's verdicts."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.datasets = DatasetService(db)
        self.judge = SystemAgentRunner(db)

    async def judge_by_reference(
        self, ctx: AuthContext, dataset_id: UUID, judge_id: UUID | None
    ) -> DatasetRead:
        """Grade a dataset with a judge, `judge_id` or the default one: on, with a starting
        criterion unless it has one, and comparing with each case's reference answer -
        never the counter-example. Raises as :meth:`set_scoring` does."""
        dataset = await self.datasets.get(ctx, dataset_id, perm=Perm.DATASETS_EDIT)
        await self.db.refresh(dataset)
        scoring = DatasetScoring.model_validate(dataset.scoring)
        scoring.judge.agent_id = judge_id
        scoring.judge.enabled = True
        if not scoring.judge.criteria:
            scoring.judge.criteria = [STARTING_CRITERION]
        scoring.reference.enabled = True
        return await self.set_scoring(
            ctx, dataset_id, DatasetScoringUpdate.model_validate(scoring.model_dump())
        )

    async def set_scoring(
        self, ctx: AuthContext, dataset_id: UUID, changes: DatasetScoringUpdate
    ) -> DatasetRead:
        """Change how a dataset's cases are scored. Needs `datasets:edit` on it.

        Only the fields `changes` sets change, at any depth: a setting left out
        keeps its stored value, and a list given - the criteria, the default
        checks - replaces the stored one whole. Scores already written keep the
        configuration they were computed with.

        Raises:
            NotFoundError: The dataset is not one the caller may edit.
            BadRequestError: The settings changed do not fit the ones kept, such
                as a pass mark above the stored scale; every scorer is off, the
                judge is on with nothing to grade, the judge picked is not one of
                the organization's judges, or the selected model is not a
                usable chat profile of this organization.
        """
        dataset = await self.datasets.lock_for_edit(ctx, dataset_id)
        stored = DatasetScoring.model_validate(dataset.scoring)
        kept = stored.model_dump(mode="json", by_alias=True)
        changed = changes.model_dump(mode="json", by_alias=True, exclude_unset=True)
        try:
            data = DatasetScoring.model_validate(_merged(kept, changed))
        except ValidationError as exc:
            raise BadRequestError(
                message="These settings do not fit the ones the dataset keeps",
                details={"fields": field_problems(exc.errors(), root="")},
            ) from exc
        scorers = (data.checks, data.trajectory, data.judge, data.reference)
        if not any(scorer.enabled for scorer in scorers):
            raise refused_field("checks.enabled", "Turn on at least one scorer")
        if data.judge.enabled and not data.judge.criteria:
            raise refused_field("judge.criteria", "Give the judge at least one criterion")
        if data.judge.model_profile_id is not None:
            profile = await credential_repo.get_profile(
                self.db, data.judge.model_profile_id, organization_id=ctx.organization_id
            )
            if profile is None:
                raise refused_field(
                    "judge.model_profile_id", "Choose a model from this organization"
                )
            if not model_outputs(profile.provider, profile.model, base_url=profile.base_url).chat:
                raise refused_field(
                    "judge.model_profile_id", "Choose a model that answers messages"
                )
        judge_id = data.judge.agent_id
        if judge_id is not None and judge_id != stored.judge.agent_id:
            judge = await agent_repo.get(self.db, judge_id, organization_id=ctx.organization_id)
            if judge is None or judge.kind != AgentKind.JUDGE.value:
                raise refused_field("judge.agent_id", "This organization has no such judge")
        normalized_checks = await MonetaryService(self.db).checks(
            ctx.organization_id,
            data.checks.defaults,
            previous=stored.checks.defaults,
        )
        data = data.model_copy(
            update={"checks": data.checks.model_copy(update={"defaults": normalized_checks})}
        )
        await dataset_repo.update(
            self.db,
            dataset=dataset,
            update_data={"scoring": data.model_dump(mode="json", by_alias=True)},
        )
        changed = _changed_sections(stored, data)
        if changed:
            await record_audit(
                self.db,
                actor_user_id=ctx.subject_id,
                organization_id=ctx.organization_id,
                action="dataset.scoring_changed",
                target_type="dataset",
                target_id=str(dataset.id),
                details={"name": dataset.name, "sections": changed},
            )
        return await self.datasets.describe(ctx, dataset)

    async def create_judge(
        self, ctx: AuthContext, dataset_id: UUID, data: JudgeCreate
    ) -> DatasetRead:
        """Create a judge of the dataset's own and make it the one grading the dataset.

        Needs `datasets:edit` on the dataset and `agents:edit`, since a judge is
        an agent; it is as widely visible as the dataset, and stays a draft for a
        caller who may not publish it. Its prompt is the one edited from :meth:`judge_template`, or
        that template when none is sent. The rubric stays the dataset's; only
        which judge grades changes, so scores graded before keep the judge they
        were graded by. What the judge must know is added to its instructions
        under its own heading.

        The judge is enabled in the same write, so the dataset grades from the
        next score: on its rubric, or on one starting criterion when it has
        none, and on the reference answer as well once a case has one.

        Raises:
            NotFoundError: The dataset is not one the caller may edit, or the
                model is not one of the organization's.
            AuthorizationError: The caller's role may not create agents.
            AlreadyExistsError: An agent of the organization holds the name.
        """
        dataset = await self.datasets.get(ctx, dataset_id, perm=Perm.DATASETS_EDIT)
        if not PrincipalService.holds(ctx, Perm.AGENTS_CREATE):
            raise AuthorizationError(
                message="Creating a judge creates an agent, which your role does not allow"
            )
        instructions = data.instructions or _judge_instructions(dataset)
        judge = await SystemAgentService(self.db).create_judge(
            ctx,
            name=data.name,
            description=f"Grades the cases of the dataset '{dataset.name}'.",
            instructions=_with_knowledge(instructions, data.knowledge),
            visibility=Visibility(dataset.visibility),
            model_profile_id=data.model_profile_id,
        )
        scoring = DatasetScoring.model_validate(dataset.scoring)
        scoring.judge.agent_id = judge.id
        scoring.judge.enabled = True
        if not scoring.judge.criteria:
            scoring.judge.criteria = [STARTING_CRITERION]
        stats = await dataset_repo.case_stats(
            self.db, [dataset.id], organization_id=ctx.organization_id
        )
        if dataset.id in stats and stats[dataset.id].with_reference > 0:
            scoring.reference.enabled = True
        await dataset_repo.update(
            self.db,
            dataset=dataset,
            update_data={"scoring": scoring.model_dump(mode="json", by_alias=True)},
        )
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="dataset.judge_created",
            target_type="dataset",
            target_id=str(dataset.id),
            details={"name": dataset.name, "judge_agent_id": str(judge.id)},
        )
        return await self.datasets.describe(ctx, dataset)

    async def judge_template(self, ctx: AuthContext, dataset_id: UUID) -> JudgeTemplate:
        """The prompt a judge made for this dataset starts from. Needs `datasets:edit` on it.

        Raises:
            NotFoundError: The dataset is not one the caller may edit.
        """
        dataset = await self.datasets.get(ctx, dataset_id, perm=Perm.DATASETS_EDIT)
        return JudgeTemplate(instructions=_judge_instructions(dataset))

    async def score_run(
        self, ctx: AuthContext, dataset_id: UUID, case_id: UUID, data: CaseScoreCreate
    ) -> CaseScoreRead:
        """Score a recorded run's answer against one case, and keep the score.

        Needs `datasets:run` on the dataset - scoring may spend on the judge - and
        `runs:view`, since the answer is read from the run's transcript.

        Raises:
            NotFoundError: The dataset, the case or the run is not one the caller
                may reach.
            AuthorizationError: The caller may not read runs.
            BadRequestError: The run kept no transcript to score, or the
                dataset's scorers have nothing to check on the case.
        """
        dataset = await self.datasets.get(ctx, dataset_id, perm=Perm.DATASETS_RUN)
        case = await self.datasets.case_at(ctx, dataset, case_id, version=data.version)
        answer = await self.answer_of(ctx, data.run_id)
        score = await self.score_case(
            ctx, dataset=dataset, case=case, answer=answer, enqueue_review=True
        )
        return (await self._reads(ctx, [score]))[0]

    async def answer_of(self, ctx: AuthContext, run_id: UUID) -> ScoredAnswer:
        """What a recorded run answered and called, read from its transcript.

        Raises:
            NotFoundError: The run is not in the caller's organization.
            AuthorizationError: The caller does not hold `runs:view`.
            BadRequestError: The run has no answer to score - it kept no
                transcript, or never answered.
        """
        runs = AgentRunnerService(self.db)
        run, messages, total = await runs.get_run_transcript(ctx, run_id, limit=_MAX_TURNS)
        if total > len(messages):
            run, messages, _ = await runs.get_run_transcript(
                ctx, run_id, skip=total - _MAX_TURNS, limit=_MAX_TURNS
            )
        answers = [message for message in messages if message.role == "assistant"]
        if not answers:
            raise BadRequestError(
                message="This run kept no answer to score",
                details={"run_id": run_id, "status": run.status},
            )
        started, ended = run.started_at, run.ended_at
        latency = (
            None
            if started is None or ended is None
            else int((ended - started).total_seconds() * 1000)
        )
        calls, kept = await self._calls_of(ctx, run.id)
        return ScoredAnswer(
            text=answers[-1].content,
            calls=calls,
            calls_kept=kept,
            cost_usd=run.cost_usd,
            latency_ms=latency,
            run_id=run.id,
            agent_id=run.agent_id,
        )

    async def _calls_of(
        self, ctx: AuthContext, run_id: UUID
    ) -> tuple[tuple[ScoredCall, ...], bool]:
        """A run's tool calls in the order it made them, with the writes it was kept from,
        and whether they are all of them (`every_call_kept`).

        A call an isolated run held back still has its row in the transcript, so
        it is joined by its call id. Only the run's own calls are read: a
        delegate's calls belong to the delegate's run.
        """
        calls = await conversation_repo.list_tool_calls_for_run(
            self.db, run_id=run_id, organization_id=ctx.organization_id
        )
        held = await intercepted_tool_call_repo.list_for_run(
            self.db, run_id=run_id, organization_id=ctx.organization_id
        )
        blocked = {
            call.tool_call_id for call in held if call.outcome == InterceptionOutcome.BLOCKED
        }
        rows = [call for call, _ in calls]
        return scored_calls(rows, blocked=blocked), every_call_kept(rows)

    async def score_case(
        self,
        ctx: AuthContext,
        *,
        dataset: Dataset,
        case: DatasetCase,
        answer: ScoredAnswer,
        enqueue_review: bool,
        scoring: DatasetScoring | None = None,
        eval_run_id: UUID | None = None,
        candidate_rooms: Sequence[UUID | None] = (),
        judge_version_id: UUID | None = None,
        judge_pinned: bool = False,
        improvement_run_id: UUID | None = None,
        on_judge_open: Callable[[AgentRun], Awaitable[None]] | None = None,
    ) -> CaseScore:
        """Run every configured scorer on one answer to one case, and keep the score.

        The entry point for an eval run as much as for a single score: `scoring`
        overrides the dataset's configuration, as a suite may. The caller has
        already decided the caller may score this dataset.

        Args:
            enqueue_review: Whether the dataset's review setting may send the
                score to the review queue, through :meth:`route_to_review`. A
                score asked for by hand passes `True`; an eval run passes
                `False` and sends what a person chooses with
                :meth:`request_reviews`.
            eval_run_id: The eval run scoring the answer, if one is.
            candidate_rooms: Rooms that shaped the candidate answering this question.
            on_judge_open: Persist correlation for each opened judge run before
                model IO and the runner's opening commit. It uses this service's
                database transaction and must not commit it. The callback also
                sees delegated children, already included in their root's cost.

        Raises:
            NothingToScoreError: No configured scorer has anything to check on
                this case - nothing is kept, and the judge is not called.
        """
        config = scoring or DatasetScoring.model_validate(dataset.scoring)
        if not judge_pinned and config.judge.instructions is None:
            config = config.model_copy(deep=True)
            config.judge.instructions = JUDGE.instructions
        evaluation = await self.evaluate(
            ctx,
            case_view(case, candidate_rooms=candidate_rooms),
            answer,
            config,
            judge_version_id=judge_version_id,
            judge_pinned=judge_pinned,
            improvement_run_id=improvement_run_id,
            on_judge_open=on_judge_open,
        )
        results = evaluation.results
        if not results:
            raise NothingToScoreError(case_id=case.case_id)
        passed = case_passed(results)
        select = config.review.select
        waits = enqueue_review and (select == "all" or (select == "failed" and passed is not True))
        score = await case_score_repo.create(
            self.db,
            organization_id=ctx.organization_id,
            dataset_id=dataset.id,
            case_revision_id=case.id,
            case_id=case.case_id,
            run_id=answer.run_id,
            agent_id=answer.agent_id,
            eval_run_id=eval_run_id,
            answer=_kept_answer(answer.text),
            scoring=config.model_dump(mode="json", by_alias=True),
            results=_kept_results(results),
            judge=None if evaluation.judge is None else evaluation.judge.model_dump(mode="json"),
            passed=passed,
            review_state="none",
            created_by_user_id=ctx.user_id,
        )
        if waits:
            await self.route_to_review(ctx, dataset_id=dataset.id, score_ids=[score.id])
        return score

    async def rescore(self, ctx: AuthContext, dataset_id: UUID, data: RescoreRequest) -> Rescored:
        """Grade again the scores that reached no verdict, on the answers they graded.

        Needs `datasets:run` on the dataset, as scoring does. The agent is not
        run again: each score is graded anew on the same answer, the same case
        revision and the configuration it was graded with, and keeps its id, its
        eval run and any person's verdict. A score every scorer reached a verdict
        on is kept as it is. Every answer is read, and the judge checked, before
        any is graded, so a refusal leaves every score as it was.

        A score of an eval run also needs `runs:view` and view access to the
        agent that answered, as a person's verdict on it does, and a new grade
        settles again what was built on its run, as that verdict would. Grading
        one shares the verdict's comparison admission, taken before any grade.

        Raises:
            NotFoundError: The dataset is not one the caller may run, or it has
                no score with one of the ids.
            AuthorizationError: An answer is read from its run, and the caller
                may not read runs; or a score belongs to an eval run whose answer
                the caller may not read.
            RateLimitError: A score of an eval run would be graded while the
                organization's comparison admission is taken or spent.
            SystemAgentUnavailableError: The judge still cannot run, and why.
            BadRequestError: A score's answer can no longer be read, or an eval
                run's judge has been published anew since it failed.
        """
        dataset = await self.datasets.get(ctx, dataset_id, perm=Perm.DATASETS_RUN)
        wanted = list(dict.fromkeys(data.score_ids))
        scores = await case_score_repo.get_many(
            self.db, wanted, organization_id=ctx.organization_id, dataset_id=dataset.id
        )
        missing = [score_id for score_id in wanted if score_id not in scores]
        if missing:
            raise NotFoundError(
                message="This dataset has no score with some of these ids",
                details={"dataset_id": dataset_id, "missing": missing},
            )
        await self._require_answer_access(ctx, [scores[score_id] for score_id in wanted])
        stale = [scores[score_id] for score_id in wanted if ungraded(scores[score_id])]
        kept = [score_id for score_id in wanted if not ungraded(scores[score_id])]
        evaluated = any(score.eval_run_id is not None for score in stale)
        admission = rate_limit.eval_computation(ctx) if evaluated else nullcontext()
        async with admission:
            for score in stale:
                await self._judge_unchanged(ctx, score)
            answers = [await self.answer_for(ctx, score) for score in stale]
            rescored = [
                await self._rescore(ctx, score, answer)
                for score, answer in zip(stale, answers, strict=True)
            ]
            graded_in = sorted({score.eval_run_id for score in rescored if score.eval_run_id})
            if graded_in:
                await self._recompute_after_review(ctx, graded_in, undo=False)
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="case_score.rescored",
            target_type="dataset",
            target_id=str(dataset_id),
            details={"score_ids": [str(score.id) for score in rescored]},
        )
        return Rescored(rescored=await self._reads(ctx, rescored), kept=kept)

    async def _judge_unchanged(self, ctx: AuthContext, score: CaseScore) -> None:
        """Refuse to grade a score again when its judge cannot run, or an eval run's has changed.

        The cause a judge was skipped for - model unavailable, the judge gone or
        unpublished - is refused as it stands rather than recorded again. A judge
        published anew since its run failed, or a judge prompt changed since the
        score was pinned, would grade with other instructions, so a score of an
        eval run would no longer compare with the rest of it. A judge that ran
        and left no pin was asked from a prompt nothing recorded, and is refused
        the same way. A score graded on its own has no run to compare with, and
        is graded by the version published now, which its pin then names.

        Raises:
            SystemAgentUnavailableError: The judge cannot run, and why.
            BadRequestError: An eval run's judge has a newer version, or a newer
                prompt, than the one that graded it.
        """
        judged = [r for r in score.results if r.get("scorer") in ("judge", "reference")]
        if not judged:
            return
        config = DatasetScoring.model_validate(score.scoring)
        pinned_run = (
            None
            if score.eval_run_id is None
            else await eval_run_repo.get(
                self.db, score.eval_run_id, organization_id=ctx.organization_id
            )
        )
        version_id = pinned_run.judge_version_id if pinned_run and pinned_run.judge_pinned else None
        if pinned_run and pinned_run.judge_pinned and version_id is None:
            raise BadRequestError(
                message="This guard run has no pinned judge. Move the suite pin and run it again."
            )
        judge = await self.judge.require_runnable(
            ctx, key=JUDGE.key, agent_id=config.judge.agent_id, version_id=version_id
        )
        if score.eval_run_id is None:
            return
        asked = (score.judge or {}).get("prompt_version")
        ran = any(r.get("judge_run_id") for r in judged)
        if (score.judge is not None or ran) and asked != JUDGE_PROMPT_VERSION:
            raise BadRequestError(
                message=(
                    "The judge has been asked differently since it graded this answer, so a new "
                    "grade would not compare with the rest. Run the eval again."
                ),
                details={"score_id": score.id, "prompt_version": asked},
            )
        for run_id in {r["judge_run_id"] for r in judged if r.get("judge_run_id")}:
            run = await agent_run_repo.get_run(
                self.db, UUID(run_id), organization_id=ctx.organization_id
            )
            if run is not None and run.agent_version_id not in (
                None,
                version_id or judge.current_version_id,
            ):
                raise BadRequestError(
                    message=(
                        f"'{judge.name}' has been published anew since it failed on this answer, "
                        "so a new grade would not compare with the rest. Run the eval again."
                    ),
                    details={"score_id": score.id, "judge_version_id": run.agent_version_id},
                )

    async def answer_for(self, ctx: AuthContext, score: CaseScore) -> ScoredAnswer:
        """The answer a score graded, read again in full from where it is kept.

        An eval run's answer is kept on its attempt, because the run that gave
        it wrote no transcript.

        Raises:
            BadRequestError: The score names no run, or its run kept no answer.
        """
        if score.eval_run_id is not None:
            attempt = await eval_run_repo.case_of_score(
                self.db, score.id, organization_id=ctx.organization_id
            )
            if attempt is not None and attempt.answer is not None:
                return ScoredAnswer(
                    text=attempt.answer,
                    calls=tuple(
                        ScoredCall(
                            tool=call["tool"],
                            args=call["args"],
                            blocked=call["outcome"] == InterceptionOutcome.BLOCKED.value,
                        )
                        for call in attempt.calls
                        if not call.get("script")
                    ),
                    calls_kept=not any(call.get("omitted") for call in attempt.calls),
                    cost_usd=attempt.cost_usd,
                    latency_ms=attempt.latency_ms,
                    run_id=attempt.agent_run_id,
                )
        if score.run_id is None:
            raise BadRequestError(
                message="This score names no run, so its answer cannot be graded again",
                details={"score_id": score.id},
            )
        return await self.answer_of(ctx, score.run_id)

    async def _rescore(self, ctx: AuthContext, score: CaseScore, answer: ScoredAnswer) -> CaseScore:
        """Grade the answer again, keeping the new grade unless an erasure reached the case meanwhile.

        The judge's run commits, so the case can be anonymised - or lose an
        erased person's turns - while it grades. The revision is then held in
        share mode and compared with what was graded: a changed one keeps no
        grade, and the judge's runs forget what they were shown. The judge runs
        a new grade replaces forget it too, since nothing names them any more.
        """
        config = DatasetScoring.model_validate(score.scoring)
        graded = score.case_revision
        asked = (graded.input, list(graded.history or []))
        replaced = personal_data_repo.judge_runs_of(score)
        pinned_run = (
            None
            if score.eval_run_id is None
            else await eval_run_repo.get(
                self.db, score.eval_run_id, organization_id=ctx.organization_id
            )
        )
        evaluation = await self.evaluate(
            ctx,
            case_view(
                graded, candidate_rooms=(pinned_run.source_room_ids or ()) if pinned_run else ()
            ),
            answer,
            config,
            judge_version_id=pinned_run.judge_version_id if pinned_run else None,
            judge_pinned=pinned_run.judge_pinned if pinned_run else False,
        )
        judged = {result.judge_run_id for result in evaluation.results if result.judge_run_id}
        held = await dataset_repo.lock_revision(
            self.db, score.case_revision_id, organization_id=ctx.organization_id
        )
        if held is None or held.anonymised_at is not None or (held.input, held.history) != asked:
            await personal_data_repo.forget_runs(self.db, replaced | judged)
            personal_data_repo.forget_answer(score)
            return score
        await personal_data_repo.forget_runs(self.db, replaced - judged)
        passed = case_passed(evaluation.results)
        # A score waiting because nothing graded it, now graded a pass, has
        # nothing left for a person to decide; one somebody decided stays decided.
        settled = passed is True and score.review_state == "pending" and score.human_passed is None
        return await case_score_repo.update(
            self.db,
            score=score,
            update_data={
                "results": _kept_results(evaluation.results),
                "passed": passed,
                "judge": (
                    None if evaluation.judge is None else evaluation.judge.model_dump(mode="json")
                ),
                "review_state": "none" if settled else score.review_state,
            },
        )

    async def evaluate(
        self,
        ctx: AuthContext,
        case: CaseView,
        answer: ScoredAnswer,
        scoring: DatasetScoring,
        *,
        judge_version_id: UUID | None = None,
        judge_pinned: bool = False,
        improvement_run_id: UUID | None = None,
        on_judge_open: Callable[[AgentRun], Awaitable[None]] | None = None,
    ) -> Evaluation:
        """Every configured scorer's result for one answer, without keeping them.

        Initial scoring uses the original answer in memory, before evidence is
        redacted for storage in Review and eval attempts. Rescoring reads the
        retained, redacted answer; raw secrets are never recovered for a scorer.
        """
        results: list[ScorerResult] = []
        judged = []
        if scoring.checks.enabled:
            defaults = [check.model_dump(by_alias=True) for check in scoring.checks.defaults]
            # A keys check scans the answer once per key: off the event loop.
            checked, judged = await asyncio.to_thread(
                partial(run_checks, required=scoring.checks.required),
                [*defaults, *case.checks],
                answer,
            )
            results.extend(checked)
        if scoring.trajectory.enabled:
            trajectory = score_trajectory(
                case.expected_tool_calls,
                answer.calls,
                order_mode=case.order_mode,
                required=scoring.trajectory.required,
                complete=answer.calls_kept,
            )
            if trajectory is not None:
                results.append(trajectory)
        criteria = judge_criteria(case, scoring, judged)
        if not criteria:
            return Evaluation(results)
        judging = await self._judge(
            ctx,
            case,
            answer,
            criteria,
            scoring,
            judge_version_id=judge_version_id,
            judge_pinned=judge_pinned,
            improvement_run_id=improvement_run_id,
            on_judge_open=on_judge_open,
        )
        return Evaluation([*results, *judging.results], judging.judge)

    async def _judge(
        self,
        ctx: AuthContext,
        case: CaseView,
        answer: ScoredAnswer,
        criteria: list[JudgeCriterion],
        scoring: DatasetScoring,
        *,
        judge_version_id: UUID | None = None,
        judge_pinned: bool = False,
        improvement_run_id: UUID | None = None,
        on_judge_open: Callable[[AgentRun], Awaitable[None]] | None = None,
    ) -> Evaluation:
        if judge_pinned and judge_version_id is None:
            return Evaluation(
                not_graded(
                    criteria,
                    skipped=True,
                    code="judge_unpublished",
                    reason="The guard has no published judge pinned. Move its pin before grading.",
                )
            )
        try:
            result = await self.judge.run(
                ctx,
                key=JUDGE.key,
                prompt=judge_prompt(case, answer, criteria, scale_max=scoring.judge.scale_max),
                output_type=JudgeVerdict,
                schema=verdict_schema(criteria, scale_max=scoring.judge.scale_max),
                agent_id=scoring.judge.agent_id,
                model_profile_id=scoring.judge.model_profile_id,
                instructions=scoring.judge.instructions,
                version_id=judge_version_id,
                improvement_run_id=improvement_run_id,
                source_room_ids=case.source_room_ids,
                on_run_open=on_judge_open,
                knowledge_base_ids=await self._answering_bases(ctx, answer),
            )
        except NotFoundError as exc:
            return Evaluation(
                not_graded(criteria, skipped=True, code="judge_missing", reason=exc.message)
            )
        except SystemAgentUnavailableError as exc:
            skipped = not_graded(
                criteria, skipped=True, code=f"judge_{exc.reason}", reason=exc.message
            )
            return Evaluation(skipped)
        except SystemAgentRunError as exc:
            budget = exc.status == RunStatus.BUDGET_EXCEEDED.value
            failed = not_graded(
                criteria,
                skipped=budget,
                code="judge_budget" if budget else "judge_run_failed",
                reason=exc.message,
                run_id=exc.run_id,
            )
            return Evaluation(failed, await self._failed_pin(ctx, exc.run_id, criteria, scoring))
        except SystemAgentOutputError as exc:
            said = " ".join(exc.answer.split()) or None
            failed = not_graded(
                criteria,
                skipped=False,
                code="judge_output_invalid",
                reason=exc.message,
                run_id=exc.run_id,
                said=said if said is None or len(said) <= _SAID else f"{said[:_SAID]}…",
            )
            return Evaluation(failed, await self._failed_pin(ctx, exc.run_id, criteria, scoring))
        grades = graded(
            criteria,
            result.output,
            answer=answer.text,
            scale_max=scoring.judge.scale_max,
            pass_at=scoring.judge.pass_at,
            run_id=result.run.id,
            counter_example=case.counter_example,
        )
        if result.found:
            found = [
                KnowledgeFinding(
                    source=item.source,
                    quote=item.quote,
                    knowledge_base_ids=list(item.knowledge_base_ids),
                )
                for item in result.found
            ]
            grades = [grade.model_copy(update={"knowledge": found}) for grade in grades]
        return Evaluation(grades, await self._pin(ctx, result.run, criteria, scoring))

    async def _answering_bases(self, ctx: AuthContext, answer: ScoredAnswer) -> list[UUID]:
        """The knowledge bases of the agent whose answer is graded, as it answered.

        Read from the version its run ran on, or its draft for a run of none; a
        judge that searches checks the answer's facts against these alone.
        """
        if answer.agent_id is None:
            return []
        run = (
            None
            if answer.run_id is None
            else await agent_run_repo.get_run(
                self.db, answer.run_id, organization_id=ctx.organization_id
            )
        )
        if run is not None and run.agent_version_id is not None:
            version = await agent_repo.get_version(
                self.db, run.agent_version_id, organization_id=ctx.organization_id
            )
            spec = None if version is None else version.spec
        else:
            agent = await agent_repo.get(
                self.db, answer.agent_id, organization_id=ctx.organization_id
            )
            spec = None if agent is None else agent.draft_spec
        return [] if spec is None else [UUID(str(base)) for base in spec.get("collection_ids", [])]

    async def _failed_pin(
        self,
        ctx: AuthContext,
        run_id: UUID,
        criteria: list[JudgeCriterion],
        scoring: DatasetScoring,
    ) -> JudgePin | None:
        """The judge that ran and failed, pinned as one that graded is.

        A judge that failed still answered to a version and a prompt; grading
        the answer again from other ones would leave its eval run graded two ways.
        """
        run = await agent_run_repo.get_run(self.db, run_id, organization_id=ctx.organization_id)
        return None if run is None else await self._pin(ctx, run, criteria, scoring)

    async def _pin(
        self,
        ctx: AuthContext,
        run: AgentRun,
        criteria: list[JudgeCriterion],
        scoring: DatasetScoring,
    ) -> JudgePin:
        """The judge that graded: its version, the model it ran on, and what it was asked."""
        version = (
            None
            if run.agent_version_id is None
            else await agent_repo.get_version(
                self.db, run.agent_version_id, organization_id=ctx.organization_id
            )
        )
        published = None if version is None else version.spec.get("model_profile_id")
        return JudgePin(
            agent_id=run.agent_id,
            model_profile_id=scoring.judge.model_profile_id or published,
            agent_version_id=run.agent_version_id,
            spec_version=None if version is None else version.version,
            rubric_hash=rubric_hash(criteria, scale_max=scoring.judge.scale_max),
            instructions_hash=(
                hashlib.sha256(scoring.judge.instructions.encode()).hexdigest()
                if scoring.judge.instructions is not None
                else hashlib.sha256(
                    AgentSpec.model_validate(version.spec).instructions.encode()
                ).hexdigest()
                if version is not None
                else None
            ),
            prompt_version=JUDGE_PROMPT_VERSION,
        )

    async def list_scores(
        self,
        ctx: AuthContext,
        dataset_id: UUID,
        *,
        case_id: UUID | None = None,
        pending: bool = False,
        outcome: ScoreOutcome | None = None,
        agent_id: UUID | None = None,
        eval_run_id: UUID | None = None,
        judge_id: UUID | None = None,
        tag: str | None = None,
        skip: int = 0,
        limit: int = 50,
    ) -> CaseScoreList:
        """A dataset's scores, newest first, narrowed as the filters say. Needs
        `datasets:view` on it."""
        await self.datasets.get(ctx, dataset_id)
        items, total = await case_score_repo.list_for_dataset(
            self.db,
            organization_id=ctx.organization_id,
            dataset_id=dataset_id,
            case_id=case_id,
            review_state="pending" if pending else None,
            outcome=outcome,
            agent_id=agent_id,
            eval_run_id=eval_run_id,
            judge_id=judge_id,
            tag=tag,
            skip=skip,
            limit=limit,
        )
        return CaseScoreList(items=await self._reads(ctx, items), total=total)

    async def review_queue(
        self, ctx: AuthContext, *, skip: int = 0, limit: int = 50
    ) -> ReviewQueue:
        """Scores waiting for a person, across every dataset the caller may see."""
        shared = await visible_resource_ids(
            self.db, ctx, resource_type=DATASET, perm=Perm.DATASETS_VIEW
        )
        view_scope, shared_ids = PrincipalService.scope_for(ctx, Perm.DATASETS_VIEW), shared or []
        items, total = await case_score_repo.list_pending(
            self.db,
            organization_id=ctx.organization_id,
            user_id=ctx.subject_id,
            view_scope=view_scope,
            shared_ids=shared_ids,
            skip=skip,
            limit=limit,
        )
        counts = await case_score_repo.pending_counts(
            self.db,
            organization_id=ctx.organization_id,
            user_id=ctx.subject_id,
            view_scope=view_scope,
            shared_ids=shared_ids,
        )
        reads = await self._reads(ctx, [score for score, _ in items])
        held = {dataset.id: dataset for dataset, _, _ in counts}
        editable = await accessible_ids(
            self.db, ctx, held.values(), Perm.DATASETS_EDIT, resource_type=DATASET
        )
        return ReviewQueue(
            items=[
                PendingScore(**read.model_dump(), dataset_name=name)
                for read, (_, name) in zip(reads, items, strict=True)
            ],
            total=total,
            datasets=_by_dataset(counts, editable=editable),
        )

    async def judge_agreement(self, ctx: AuthContext, judge_id: UUID) -> JudgeAgreement:
        """How often a person's decision agreed with the judge's own verdict.

        The judge's verdict is read from its results alone - the rubric and the
        reference answer - so a check failing beside it is not counted against
        it. Only scores the judge graded to a verdict count, once somebody
        decided them, and only in the datasets the caller may see.
        """
        shared = await visible_resource_ids(
            self.db, ctx, resource_type=DATASET, perm=Perm.DATASETS_VIEW
        )
        rows = await case_score_repo.decided_for_judge(
            self.db,
            organization_id=ctx.organization_id,
            judge_id=judge_id,
            user_id=ctx.subject_id,
            view_scope=PrincipalService.scope_for(ctx, Perm.DATASETS_VIEW),
            shared_ids=[] if shared is None else shared,
        )
        pairs = [
            (judge_verdict([ScorerResult.model_validate(r) for r in results]), human)
            for results, human in rows
        ]
        judged = [(verdict, human) for verdict, human in pairs if verdict is not None]
        return JudgeAgreement(
            agreed=sum(verdict == human for verdict, human in judged), decided=len(judged)
        )

    async def _reads(self, ctx: AuthContext, scores: list[CaseScore]) -> list[CaseScoreRead]:
        """Scores as read, each with the name and version number of the agent that
        answered, and the name of the model the judge graded on.

        A reader who may not view the agent that answered reads the outcome and
        the case, not the answer: it, and every result's reason, quotes and what
        the judge said, are left out, and `answer_hidden` says so. An answer
        whose run or agent is gone is read only by somebody who may view every
        agent, since nothing is left to check the reader against.
        """
        hidden = await self._hidden_candidates(ctx, scores)
        reads = [CaseScoreRead.model_validate(score) for score in scores]
        cases = await self.datasets.case_reads(ctx, [score.case_revision for score in scores])
        for index, case in enumerate(cases):
            if case.masked:
                reads[index] = reads[index].model_copy(
                    update={
                        "question": case.input,
                        "reference_answer": None,
                        "expected_tool_calls": [],
                        "checks": [],
                        "case_masked": True,
                    }
                )
        models = await credential_repo.get_profiles_by_ids(
            self.db,
            list(
                {
                    read.judge.model_profile_id
                    for read in reads
                    if read.judge is not None and read.judge.model_profile_id is not None
                }
            ),
            organization_id=ctx.organization_id,
        )
        access = await self._answer_access(ctx, {read.agent_id for read in reads})
        bases = await readable_bases(self.db, ctx, reads)
        versions = await agent_repo.get_versions_by_ids(
            self.db,
            list({read.agent_version_id for read in reads if read.agent_version_id is not None}),
            organization_id=ctx.organization_id,
        )
        checked = await skill_check_repo.check_answers(
            self.db, [read.id for read in reads], organization_id=ctx.organization_id
        )
        attempts = await eval_run_repo.score_attempts(
            self.db, [read.id for read in reads], organization_id=ctx.organization_id
        )
        named = []
        for read in reads:
            agent = None if read.agent_id is None else access.agents.get(read.agent_id)
            shown = (
                read.eval_run_id not in hidden
                and not read.case_masked
                and access.shows(read.agent_id, answered=read.answer is not None)
            )
            read = with_readable_knowledge(read, bases) if shown else _without_answer(read)
            version = None if read.agent_version_id is None else versions.get(read.agent_version_id)
            judged_on = (
                None
                if read.judge is None or read.judge.model_profile_id is None
                else models.get(read.judge.model_profile_id)
            )
            named.append(
                read.model_copy(
                    update={
                        "agent_name": None if agent is None else agent.name,
                        "agent_version": None if version is None else version.version,
                        "judge_model": None if judged_on is None else judged_on.label,
                        "skill_check": None
                        if not shown or read.id not in checked
                        else SkillCheckAnswer(
                            skill_id=checked[read.id].skill_id,
                            check_id=checked[read.id].check_id,
                            arm="proposed" if checked[read.id].proposed else "current",
                            version=checked[read.id].version,
                        ),
                        "eval_attempt": attempts.get(read.id),
                    }
                )
            )
        return named

    async def _answer_access(self, ctx: AuthContext, agent_ids: set[UUID | None]) -> _AnswerAccess:
        agents = await agent_repo.get_many(
            self.db,
            [agent_id for agent_id in agent_ids if agent_id is not None],
            organization_id=ctx.organization_id,
        )
        hidden = frozenset(
            {
                agent.id
                for agent in agents.values()
                if not await resolve_access(
                    self.db, ctx, agent, Perm.AGENTS_VIEW, resource_type=AGENT
                )
            }
        )
        return _AnswerAccess(
            reads_runs=PrincipalService.holds(ctx, Perm.RUNS_VIEW),
            agents=agents,
            hidden=hidden,
            sees_every_agent=PrincipalService.scope_for(ctx, Perm.AGENTS_VIEW) >= Scope.ALL,
        )

    async def _hidden_candidates(self, ctx: AuthContext, scores: list[CaseScore]) -> set[UUID]:
        return await eval_run_repo.hidden_candidates(
            self.db,
            {score.eval_run_id for score in scores if score.eval_run_id is not None},
            organization_id=ctx.organization_id,
            user_id=ctx.user_id,
        )

    async def _require_answer_access(self, ctx: AuthContext, scores: list[CaseScore]) -> None:
        """Refuse a decision on an eval run's answer that the caller may not read.

        A verdict or a new grade on an eval run's score moves every verdict built
        on that run - its comparison, a suite's gate, an improvement session, a
        skill check - so it needs what reading the answer needs. A score graded
        on its own changes only its dataset's numbers, and keeps the dataset's
        own permission.

        Raises:
            AuthorizationError: One of the scores belongs to an eval run, and the
                caller lacks `runs:view` or view access to the agent that answered.
        """
        evaluated = [score for score in scores if score.eval_run_id is not None]
        if not evaluated:
            return
        access = await self._answer_access(ctx, {score.agent_id for score in evaluated})
        masked = await self.datasets.masked_case_ids(
            ctx, [score.case_revision for score in evaluated]
        )
        hidden = await self._hidden_candidates(ctx, evaluated)
        refused = [
            score.id
            for score in evaluated
            if score.eval_run_id in hidden
            or score.case_revision_id in masked
            or not access.shows(score.agent_id, answered=score.answer is not None)
        ]
        if refused:
            raise AuthorizationError(
                message=(
                    "Deciding on an eval run's answer needs runs:view and access to the agent "
                    "that gave it"
                ),
                details={
                    "required": [Perm.RUNS_VIEW.value, Perm.AGENTS_VIEW.value],
                    "score_ids": refused,
                },
            )

    async def _recompute_after_review(
        self, ctx: AuthContext, eval_run_ids: list[UUID], *, undo: bool
    ) -> None:
        """Drop the eval runs' kept outcomes, and settle again what was built on them."""
        affected = await eval_run_repo.forget_outcomes(
            self.db, eval_run_ids, organization_id=ctx.organization_id
        )
        from app.services.eval_suite import EvalSuiteService

        await EvalSuiteService(self.db).recompute_after_review(ctx, affected, undo=undo)
        from app.services.improvement_pipeline import ImprovementPipelineService

        await ImprovementPipelineService(self.db).recompute_after_review(ctx, affected)
        from app.services.skill_check import SkillCheckService

        await SkillCheckService(self.db).recompute_after_review(ctx.organization_id, affected)

    async def _score(self, ctx: AuthContext, dataset_id: UUID, score_id: UUID) -> CaseScore:
        await self.datasets.get(ctx, dataset_id, perm=Perm.DATASETS_EDIT)
        score = await case_score_repo.get(
            self.db, score_id, organization_id=ctx.organization_id, dataset_id=dataset_id
        )
        if score is None:
            raise NotFoundError(
                message="This dataset has no such score",
                details={"dataset_id": dataset_id, "score_id": score_id},
            )
        return score

    async def set_verdict(
        self, ctx: AuthContext, dataset_id: UUID, score_id: UUID, data: CaseVerdict
    ) -> CaseScoreRead:
        """Record a person's verdict on a score, or withdraw it. Needs `datasets:edit`.

        Only the verdict's own columns change: the scorers' results, the judge's
        grades among them, stay as they were written. A withdrawn verdict sends
        the score back to the review queue as :meth:`route_to_review` does, so
        it stays out when a newer score of its case and agent waits there. A
        score of an eval run drops the run's kept verdict, given or withdrawn,
        so it is compared afresh - and so also needs `runs:view` and view
        access to the agent that answered, as reading its answer does.

        Eval-backed writes share comparison admission after authorization and
        before any score or cache mutation; a rate refusal leaves them unchanged.

        Raises:
            NotFoundError: The dataset is not one the caller may edit, or it has
                no such score.
            AuthorizationError: The score belongs to an eval run whose answer the
                caller may not read.
        """
        score = await self._score(ctx, dataset_id, score_id)
        await self._require_answer_access(ctx, [score])
        admission = nullcontext() if score.eval_run_id is None else rate_limit.eval_computation(ctx)
        async with admission:
            decided = data.passed is not None
            score = await case_score_repo.update(
                self.db,
                score=score,
                update_data={
                    "human_passed": data.passed,
                    "human_note": _redact(data.note) if decided else None,
                    "reviewed_by_user_id": ctx.user_id if decided else None,
                    "reviewed_at": datetime.now(UTC) if decided else None,
                    "review_state": "done" if decided else "none",
                },
            )
            if not decided:
                await self.route_to_review(ctx, dataset_id=dataset_id, score_ids=[score.id])
            if score.eval_run_id is not None:
                await self._recompute_after_review(ctx, [score.eval_run_id], undo=not decided)
            await record_audit(
                self.db,
                actor_user_id=ctx.subject_id,
                organization_id=ctx.organization_id,
                action="case_score.verdict",
                target_type="case_score",
                target_id=str(score.id),
                details={"dataset_id": str(dataset_id), "passed": data.passed},
            )
            return (await self._reads(ctx, [score]))[0]

    async def request_review(
        self, ctx: AuthContext, dataset_id: UUID, score_id: UUID
    ) -> CaseScoreRead:
        """Put a score in the review queue. Needs `datasets:edit`.

        It replaces an older score of its case and agent waiting there, as
        `route_to_review` says; a decided one stays decided.
        """
        score = await self._score(ctx, dataset_id, score_id)
        await self.route_to_review(ctx, dataset_id=dataset_id, score_ids=[score.id])
        return (await self._reads(ctx, [score]))[0]

    async def request_reviews(
        self, ctx: AuthContext, dataset_id: UUID, data: ReviewRequest
    ) -> ReviewRequested:
        """Put several of a dataset's scores in the review queue. Needs `datasets:edit`.

        All of them or none: one that is not a score of this dataset refuses the
        request. Each case gets one score in the queue for each agent, as
        `route_to_review` says.

        Raises:
            NotFoundError: The dataset is not one the caller may edit, or it has
                no score with one of the ids.
        """
        wanted = await self._scores_of(ctx, dataset_id, data)
        return await self.route_to_review(ctx, dataset_id=dataset_id, score_ids=wanted)

    async def route_to_review(
        self,
        ctx: AuthContext,
        *,
        dataset_id: UUID,
        score_ids: list[UUID],
        displace: bool = True,
    ) -> ReviewRequested:
        """Send scores to the review queue, one per case and agent, the newest
        replacing an older one.

        For the eval run's own worker, which has already decided what deserves a
        person - its confirmed regressions and the scores its judge failed on -
        and for the routes and :meth:`score_case`, which check their permission
        first; none is checked here. Only scores of one case answered by one
        agent compete: another agent's result never replaces it. A graded score
        - a regression, or a fail sent by hand - outranks one no scorer reached
        a verdict on, such as a judge's error, so a judge failing on a case never
        pushes its regression out of the queue. Of the scores sent for one case
        and agent the highest ranked is queued, the newest of those, and the
        first given among those scored at the same moment. A waiting score of
        that case and agent ranked no higher and scored earlier leaves the queue
        undecided and stays a score; one ranked higher, or scored as late or
        later, keeps its place, and the one sent is not queued. A decided score
        is never touched, and one already waiting or decided is not queued
        again. Ids of another dataset are ignored. `displace` false never takes
        a waiting score's place: a case and agent with one waiting queues none.
        """
        scores = await case_score_repo.get_many(
            self.db, score_ids, organization_id=ctx.organization_id, dataset_id=dataset_id
        )
        newest: dict[tuple[UUID, UUID | None], CaseScore] = {}
        for score_id in dict.fromkeys(score_ids):
            score = scores.get(score_id)
            if score is None or score.review_state != "none":
                continue
            held = newest.get((score.case_id, score.agent_id))
            if held is None or _rank(score) > _rank(held):
                newest[(score.case_id, score.agent_id)] = score
        cases = sorted({case_id for case_id, _ in newest})
        for case_id in cases:
            await hold_subject(self.db, LockScope.REVIEW_PER_CASE, case_id)
        waiting = await case_score_repo.waiting_for_cases(
            self.db, cases, organization_id=ctx.organization_id, dataset_id=dataset_id
        )
        chosen, older = [], []
        for key, score in newest.items():
            others = [other for other in waiting if (other.case_id, other.agent_id) == key]
            if any(_rank(other) >= _rank(score) for other in others) or (others and not displace):
                continue
            chosen.append(score.id)
            older.extend(other.id for other in others)
        replaced = await case_score_repo.dequeue(
            self.db, older, organization_id=ctx.organization_id, dataset_id=dataset_id
        )
        queued = await case_score_repo.queue_for_review(
            self.db, chosen, organization_id=ctx.organization_id, dataset_id=dataset_id
        )
        return ReviewRequested(
            queued=queued, replaced=replaced, already=len(set(score_ids)) - queued
        )

    async def withdraw_reviews(
        self, ctx: AuthContext, dataset_id: UUID, data: ReviewRequest
    ) -> ReviewWithdrawn:
        """Take several of a dataset's scores out of the review queue, undecided.

        Needs `datasets:edit`. All of them or none, as when sending them; a score
        somebody already decided keeps its decision, and one not waiting is left
        as it is.

        Raises:
            NotFoundError: The dataset is not one the caller may edit, or it has
                no score with one of the ids.
        """
        wanted = await self._scores_of(ctx, dataset_id, data)
        removed = await case_score_repo.dequeue(
            self.db, wanted, organization_id=ctx.organization_id, dataset_id=dataset_id
        )
        return ReviewWithdrawn(removed=removed, kept=len(wanted) - removed)

    async def _scores_of(
        self, ctx: AuthContext, dataset_id: UUID, data: ReviewRequest
    ) -> list[UUID]:
        await self.datasets.get(ctx, dataset_id, perm=Perm.DATASETS_EDIT)
        wanted = list(dict.fromkeys(data.score_ids))
        found = await case_score_repo.existing_ids(
            self.db, wanted, organization_id=ctx.organization_id, dataset_id=dataset_id
        )
        missing = [score_id for score_id in wanted if score_id not in found]
        if missing:
            raise NotFoundError(
                message="This dataset has no score with some of these ids",
                details={"dataset_id": dataset_id, "missing": missing},
            )
        return wanted


async def readable_bases(
    db: AsyncSession, ctx: AuthContext, reads: Iterable[CaseScoreRead]
) -> set[UUID]:
    """The knowledge bases named by the scores' judge passages that the reader may read."""
    named = {
        base_id
        for read in reads
        for result in read.results
        for found in result.knowledge
        for base_id in found.knowledge_base_ids
    }
    bases = await knowledge_base_repo.get_by_ids(db, sorted(named))
    return {base.id for base in bases.values() if await readable_kb(db, ctx, base)}


def with_readable_knowledge(read: CaseScoreRead, readable: set[UUID]) -> CaseScoreRead:
    """A score with only the judge's passages from knowledge bases the reader may read.

    A passage that names no base is shown to nobody: it may have come from a
    personal base, which even a reader of every organization collection may not
    read. Each passage is redacted on the way out too, whatever was redacted when
    it was kept.
    """
    return read.model_copy(
        update={
            "results": [
                result.model_copy(
                    update={
                        "knowledge": [
                            _redacted_finding(found)
                            for found in result.knowledge
                            if found.knowledge_base_ids
                            and readable.issuperset(found.knowledge_base_ids)
                        ]
                    }
                )
                for result in read.results
            ]
        }
    )


def _without_answer(read: CaseScoreRead) -> CaseScoreRead:
    """A score with the answer, and everything that can repeat it, left out."""
    return read.model_copy(
        update={
            "answer": None,
            "answer_hidden": True,
            "human_note": None,
            "results": [
                result.model_copy(
                    update={
                        "name": result.scorer,
                        "reason": "",
                        "unverified_quotes": [],
                        "judge_said": None,
                        "rule": None,
                        "knowledge": [],
                    }
                )
                for result in read.results
            ],
        }
    )
