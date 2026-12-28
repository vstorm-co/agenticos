"""Durable, transactionally advanced improvement sessions.

A transition only coordinates stored children. Paid calls belong to authoring
and eval jobs, each of which has one attempt. The minute sweep recovers a lost
transition without repeating a model call. Only an explicit human finish accepts or publishes.
"""

import hashlib
import json
from collections.abc import AsyncGenerator, Collection, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Literal, NamedTuple
from uuid import UUID

from pydantic_ai.usage import RunUsage
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities.budget import price_request
from app.agents.capabilities.context import ContextBody
from app.agents.capabilities.knowledge._capability import KnowledgeConfig
from app.agents.capabilities.skills import SkillBody
from app.agents.factory import DEFAULT_MAX_STEPS
from app.agents.spec import AgentSpec
from app.agents.system_agents import refuse_system_agent
from app.core.audit import record_audit
from app.core.background import spawn_after_commit
from app.core.config import settings
from app.core.exceptions import (
    AppException,
    AuthenticationError,
    AuthorizationError,
    BadRequestError,
    ConcurrentChangeError,
    NotFoundError,
    PaymentRequiredError,
    ValidationError,
)
from app.core.field_errors import field_details, refused_field
from app.core.hidden_text import holds_refused
from app.core.permissions import AuthContext, Perm, Scope
from app.db.models.agent import Agent, AgentStatus
from app.db.models.authoring import (
    AuthoringStatus,
    BatchStatus,
    HunkKind,
    HunkStatus,
    SpecProposalBatch,
    SpecProposalHunk,
)
from app.db.models.eval_run import ArmRole, EvalRun
from app.db.models.improvement import (
    OPEN_STATUSES,
    DroppedHunk,
    ImprovementIteration,
    ImprovementMode,
    ImprovementRun,
    ImprovementVerdict,
    SearchSettings,
    SearchVariantStatus,
    StopReason,
    VerdictDetail,
)
from app.db.models.improvement import (
    ImprovementStage as Stage,
)
from app.db.models.improvement import (
    ImprovementStatus as Status,
)
from app.db.models.user import User
from app.repositories import (
    agent_repo,
    agent_run_repo,
    authoring_repo,
    dataset_repo,
    eval_run_repo,
    improvement_repo,
    knowledge_base_repo,
    knowledge_gap_repo,
    member_repo,
    organization_repo,
    skill_repo,
    skill_usage_repo,
    user_repo,
)
from app.repositories import (
    background_job as background_job_repo,
)
from app.repositories.agent_run import RunFilter
from app.repositories.monetary import set_terms as set_monetary_terms
from app.schemas.authoring import AuthoringStart, HunkDecision, HunkRead, ProposalCheck
from app.schemas.change_event import ChangeEvent
from app.schemas.dataset_helpers import DatasetHelper, DatasetHelpers
from app.schemas.eval_run import (
    CriterionMoveRead,
    EvalComparisonRead,
    EvalRunRead,
    EvalRunRequest,
    ImprovementMeasurement,
    KnowledgeCheckRecord,
    ProposalCheckRecord,
)
from app.schemas.eval_suite import EvalSuiteCreate, EvalSuiteRead
from app.schemas.eval_threshold import EvalSuiteCheck
from app.schemas.improvement import (
    AttributionConsent,
    AttributionEstimate,
    ChangeEdit,
    CheckAnswers,
    ContinuationConsent,
    ContinuationEstimate,
    EvidenceGrade,
    EvidenceSkill,
    HelperGuidance,
    ImprovementAwaiting,
    ImprovementContinue,
    ImprovementDiscard,
    ImprovementEstimate,
    ImprovementEvent,
    ImprovementEvidence,
    ImprovementEvidenceItem,
    ImprovementFinish,
    ImprovementFinished,
    ImprovementIterationRead,
    ImprovementRead,
    ImprovementSelection,
    ImprovementSkills,
    ImprovementStart,
    ImprovementStopRead,
    ImprovementTarget,
    KnowledgeAdded,
    KnowledgeCheckConsent,
    KnowledgeCheckEstimate,
    KnowledgeCheckTarget,
    NextStepBlocked,
    SearchChoice,
    SelectionConsent,
    SelectionEstimate,
    TopicDeferral,
    TryAgainBlocked,
    VerdictCriterion,
)
from app.schemas.knowledge_gap import CauseBranch, GapCause
from app.schemas.notification import CriterionSources
from app.schemas.scoring import DatasetScoring
from app.services import authoring_fields, authoring_hunks, change_feed
from app.services import improvement_states as rules
from app.services.access import DATASET, SKILL, accessible_ids
from app.services.agent_registry import AgentRegistryService
from app.services.authoring import AuthoringService, refuse_never_accepted
from app.services.authoring_config import published_spec
from app.services.authoring_evidence import MAX_EVIDENCE_RUNS, EvidencePack, PackedRun
from app.services.authz import PrincipalService
from app.services.background_jobs import enqueue
from app.services.collection_access import readable_kb, writable_kb
from app.services.criterion_access import criterion_source_access
from app.services.dataset import DatasetService, redact_credentials
from app.services.embedding_resolution import embeddings_for_collection
from app.services.eval_comparison import CriterionMove
from app.services.eval_run import EvalRunService, family_move, scoring_hash, spec_hash
from app.services.eval_suite import EvalSuiteService
from app.services.improvement_data import (
    MIN_HOLDOUT_CASES,
    drawn_holdout,
    holdout_count,
    input_hash,
    quotes_a_question,
    split_seed,
)
from app.services.improvement_search import (
    MIN_TRAIN_QUESTIONS,
    ImprovementSearchService,
    check_grading_model,
    may_read_variants,
    search_settings,
)
from app.services.improvement_skills import ImprovementSkillService, SkillSeed
from app.services.improvement_states import (
    criterion_details,
    criterion_owners,
    criterion_skill_ids,
    family_details,
    family_skills,
)
from app.services.knowledge_gaps import KnowledgeGapService, draft_fingerprint
from app.services.monetary import MonetaryService
from app.services.notifications import NotificationService
from app.services.step_failure import failure_code
from app.worker.jobs import (
    ADVANCE_IMPROVEMENT,
    CLASSIFY_GAPS,
    AdvanceImprovement,
    ClassifyGaps,
)

ANSWER_TIME_WINDOW = timedelta(days=30)
"""How far back the agent's answers are read to time a session's checks."""

_AWAITING_PERSON = (Status.WAITING.value, Status.READY.value)

UNHELD_KEYS = "The answer misses only keys none of the agent's sources holds."
"""Statuses a session waits in for a person to take the next step or decide."""


@dataclass(frozen=True)
class Inputs:
    agent: Agent
    request: EvalRunRequest
    scoring: DatasetScoring
    current_scoring_hash: str
    suite: EvalSuiteRead | None
    judge_version_id: UUID | None
    base_version_id: UUID | None
    holdout_share: Decimal
    helper_settings: DatasetHelper = field(default_factory=DatasetHelper)

    @property
    def suite_hash(self) -> str | None:
        if self.suite is None:
            return None
        # Every setting the paired check uses, including a guard's grading pin.
        payload = self.suite.model_dump(
            mode="json",
            include={
                "id",
                "dataset_id",
                "environment_id",
                "threshold",
                "pin",
            },
        )
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()

    @property
    def pins(self) -> rules.Pins:
        return rules.Pins(
            spec_hash(AgentSpec.model_validate(self.agent.draft_spec)),
            self.base_version_id,
            self.current_scoring_hash,
            self.request.dataset_id,
            None if self.suite is None else self.suite.id,
            self.suite_hash,
        )


@dataclass(frozen=True)
class KnowledgePlan:
    session: ImprovementRun
    request: EvalRunRequest
    base: AgentSpec
    candidate: AgentSpec
    skills: dict[UUID, SkillBody]
    contexts: dict[UUID, ContextBody]
    record: ProposalCheckRecord
    quote: KnowledgeCheckEstimate


@dataclass(frozen=True)
class SelectionPlan:
    session: ImprovementRun
    iteration: ImprovementIteration
    quote: SelectionEstimate


class KnowledgeSources(NamedTuple):
    """What a session's knowledge sort reads: the bases it may write, and the bad answers."""

    knowledge_base_ids: list[UUID]
    message_ids: list[UUID]
    """Its chat answers rated down, or whose run did not complete."""
    eval_run_ids: list[UUID]
    """Its failed training answers from evals, by the run that gave each."""
    source_run_ids: list[UUID]
    """Every run whose misses the sort groups: its chat runs, then its eval answers."""


@dataclass(frozen=True)
class ContinuationPlan:
    session: ImprovementRun
    iteration: ImprovementIteration
    inputs: Inputs
    measurable: set[UUID]
    """For a new attempt drawn on continuing, the questions its check could measure."""
    quote: ContinuationEstimate


_DECIDING_ON_BEST = frozenset({Status.READY, Status.ACCEPTED, Status.PUBLISHED, Status.REJECTED})
"""Ends that offer or decide the kept attempt, which is not always the latest one."""


def blocked_next_step(
    run: ImprovementRun, iteration: ImprovementIteration | None
) -> NextStepBlocked | None:
    """Why the next step at a Changes stop cannot be taken, read from what the attempt's
    analysis or draw counted; no estimate is made for it."""
    if run.status != Status.WAITING or run.stage != Stage.FILTERING or iteration is None:
        return None
    missing = (iteration.verdict_detail or {}).get("missing_holdout")
    if not isinstance(missing, int) or missing < 1:
        return None
    return NextStepBlocked(reason="missing_holdout", needed=missing)


@dataclass(frozen=True)
class EarlierAttempt:
    """What one measured attempt of a session found, as the next attempt may read it.

    Never what it changed. Every attempt keeps its own questions aside, drawn
    afresh, so the questions an earlier change was written to fix may be the ones
    the next attempt is measured on; its text would carry them into the next
    proposal. Its verdict and counts carry nothing of any question.

    Attributes:
        number: The attempt's number in its session.
        verdict: The check's verdict on it.
        held_out: How many held-out questions the check measured.
        fixed: Held-out questions confirmed fixed - a count, never which.
        broken: Held-out questions confirmed broken - a count, never which.
        criteria: The criteria that moved, counted only on the questions the
            *next* attempt learns from; `None` when its check graded none of them.
    """

    number: int
    verdict: ImprovementVerdict
    held_out: int
    fixed: int
    broken: int
    criteria: tuple[CriterionMoveRead, ...] | None


def result_hash(attempt: ImprovementIteration) -> str:
    """A fingerprint of an attempt's verdict and detail as stored, whoever reads it.

    A person's review of a case judges the attempt again in place, keeping its
    number and its candidate, so these alone do not say what was measured.
    """
    measured = {"verdict": attempt.verdict, "detail": attempt.verdict_detail}
    canonical = json.dumps(measured, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


class ImprovementPipelineService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.registry = AgentRegistryService(db)
        self.authoring = AuthoringService(db)
        self.evals = EvalRunService(db)

    async def _inputs(self, ctx: AuthContext, agent_id: UUID, target: ImprovementTarget) -> Inputs:
        agent = await self.registry.get(ctx, agent_id, perm=Perm.AGENTS_EDIT)
        refuse_system_agent(agent, action="an improvement session")
        if not PrincipalService.holds(ctx, Perm.RUNS_VIEW):
            raise AuthorizationError(
                message="Improving an agent needs runs:view",
                details={"permission": Perm.RUNS_VIEW.value},
            )
        if agent.status == AgentStatus.ARCHIVED.value:
            raise BadRequestError(message="An archived agent cannot be improved")
        checked = await self.authoring._check_request(
            ctx,
            agent.id,
            ProposalCheck(
                dataset_id=target.dataset_id,
                suite_id=target.suite_id,
            ),
        )
        dataset = await DatasetService(self.db).get(
            ctx, checked.request.dataset_id, perm=Perm.DATASETS_RUN
        )
        version = await agent_repo.newest_version(
            self.db, agent_id=agent.id, organization_id=ctx.organization_id
        )
        draft = AgentSpec.model_validate(agent.draft_spec)
        plan = await self.evals.plan(
            ctx,
            agent.id,
            checked.request,
            scoring=checked.scoring,
            candidate_spec=draft,
            baseline_spec=draft,
            judge_version_id=checked.judge_version_id,
            judge_pinned=checked.judge_pinned,
        )
        judge = (
            (await self.evals._judge_agent(ctx, plan.scoring.judge.agent_id))
            if plan.judged
            else None
        )
        suite = (
            None
            if target.suite_id is None
            else await EvalSuiteService(self.db).get(ctx, agent.id, target.suite_id)
        )
        helper = DatasetHelpers.model_validate(dataset.helper_settings or {}).improver
        helper = helper.model_copy(
            update={"model_profile_id": helper.model_profile_id or draft.model_profile_id}
        )
        return Inputs(
            agent,
            checked.request.model_copy(update={"dataset_version": plan.dataset_version.number}),
            plan.scoring,
            scoring_hash(DatasetScoring.model_validate(dataset.scoring)),
            suite,
            checked.judge_version_id
            if checked.judge_pinned
            else (judge.current_version_id if judge else None),
            None if version is None else version.id,
            dataset.improvement_holdout_share,
            helper,
        )

    async def knowledge_sources(self, ctx: AuthContext, run: ImprovementRun) -> KnowledgeSources:
        """Writable bound bases and bad answers from the frozen, unerased evidence only."""
        await self.ensure_current(ctx, run.id, allow_finished=True)
        agent = await self.registry.get(ctx, run.agent_id, perm=Perm.AGENTS_EDIT)
        return await self._knowledge_sources(ctx, agent, run.id)

    async def _knowledge_sources(
        self, ctx: AuthContext, agent: Agent, evidence: EvidencePack | UUID
    ) -> KnowledgeSources:
        """`evidence` is a pack already read, or the session whose frozen pack to read.

        Its chat answers rated down or unfinished, and its failed training answers from
        evals: a session learning from evals alone has those to sort.
        """
        if PrincipalService.scope_for(ctx, Perm.RUNS_VIEW) < Scope.ALL:
            return KnowledgeSources([], [], [], [])
        pack = await self.authoring.evidence.forget_erased(
            await self.authoring.evidence.for_improvement(ctx, evidence)
            if isinstance(evidence, UUID)
            else evidence
        )
        run_ids = [
            item.run_id
            for item in pack.runs
            if item.evidence_kind == "chat" and (item.rating < 0 or item.status != "completed")
        ]
        eval_run_ids = [
            item.run_id
            for item in pack.runs
            if item.evidence_kind == "train_eval" and item.status == "train_eval_failure"
        ]
        if not run_ids and not eval_run_ids:
            return KnowledgeSources([], [], [], [])
        spec = AgentSpec.model_validate(agent.draft_spec)
        bases = await knowledge_base_repo.get_by_ids(self.db, spec.collection_ids)
        ids = [
            kb.id
            for kb in bases.values()
            if kb.organization_id == ctx.organization_id
            and kb.archived_at is None
            and await writable_kb(self.db, ctx, kb)
        ]
        messages = await knowledge_gap_repo.answers_for_runs(
            self.db, organization_id=ctx.organization_id, run_ids=run_ids
        )
        return KnowledgeSources(
            ids, list(messages.values()), eval_run_ids, [*run_ids, *eval_run_ids]
        )

    async def _knowledge_branches(
        self, ctx: AuthContext, run: ImprovementRun
    ) -> tuple[int, int, list[UUID]]:
        sources = await self.knowledge_sources(ctx, run)
        ids, messages, source_runs = (
            sources.knowledge_base_ids,
            sources.message_ids,
            sources.source_run_ids,
        )
        gaps = KnowledgeGapService(self.db)
        causes = await gaps.causes(ctx, ids, messages)
        answered = await gaps.eval_causes(ctx, ids, sources.eval_run_ids)
        pack = await self.authoring.evidence.for_improvement(ctx, run.id)
        training = sum(item.evidence_kind == "train_eval" for item in pack.runs)
        branches = {c.message_id: c.branch for c in causes.values()}
        # An answer whose knowledge was added since has nothing left to draft.
        answers = await knowledge_gap_repo.answers_for_runs(
            self.db, organization_id=run.organization_id, run_ids=source_runs
        )
        run_of = {message_id: run_id for run_id, message_id in answers.items()}
        topics = await knowledge_gap_repo.topic_of_runs(
            self.db, ids, source_runs, organization_id=run.organization_id
        )
        added = await knowledge_gap_repo.covering_documents(
            self.db, list(set(topics.values())), organization_id=run.organization_id
        )
        # A training answer stays the improver's whatever its verdict: it is graded on
        # several criteria, and missing knowledge may explain only some of them.
        agent = (
            training
            + len(source_runs)
            - len(sources.eval_run_ids)
            - len(messages)
            + sum(branch in {"agent", "unknown"} for branch in branches.values())
        )
        missing = sum(
            branch == "missing_knowledge"
            and not ((source := run_of.get(message_id)) is not None and topics.get(source) in added)
            for message_id, branch in branches.items()
        ) + sum(
            branch == "missing_knowledge" and topics.get(run_id) not in added
            for run_id, (branch, _) in answered.items()
        )
        excluded = [
            message_id
            for message_id, branch in branches.items()
            if branch in {"missing_knowledge", "not_a_problem"}
        ]
        return agent, missing, excluded

    async def _knowledge_exclusions(self, ctx: AuthContext, run: ImprovementRun) -> list[UUID]:
        first = await improvement_repo.get_iteration(
            self.db, organization_id=run.organization_id, run_id=run.id, number=1
        )
        job = (
            await background_job_repo.get(self.db, first.classify_job_id)
            if first and first.classify_job_id
            else None
        )
        if job is not None and job.status == "succeeded":
            _, _, excluded = await self._knowledge_branches(ctx, run)
            return excluded
        return []

    async def _knowledge_step(
        self, ctx: AuthContext, run: ImprovementRun, iteration: ImprovementIteration
    ) -> None:
        if run.stage == Stage.DRAFTING:
            # Sessions draft nothing; a row stored in this stage moves on as if its sort just ended.
            agent, missing, _ = await self._knowledge_branches(ctx, run)
            moved = rules.after_classifying(None, agent_answers=agent, missing_knowledge=missing)
            assert moved is not None, "a sort with no job is over"
            await self._move(run, moved)
            return
        sources = await self.knowledge_sources(ctx, run)
        job_id = iteration.classify_job_id
        if job_id is None:
            price = await KnowledgeGapService(self.db).improvement_estimate(
                ctx,
                sources.knowledge_base_ids,
                sources.message_ids,
                source_run_ids=sources.source_run_ids,
                eval_run_ids=sources.eval_run_ids,
            )
            spent = await improvement_repo.spent(
                self.db, run.id, organization_id=run.organization_id
            )
            if not rules.affordable(spent=spent, step_estimate=price, budget=run.budget_usd):
                await self._move(
                    run, rules.Transition(Status.STOPPED, Stage(run.stage), StopReason.BUDGET)
                )
                return
            assert ctx.user_id is not None, (
                "PrincipalService.for_job resolved a key issuer or active member"
            )
            child = await enqueue(
                self.db,
                CLASSIFY_GAPS,
                ClassifyGaps(
                    organization_id=run.organization_id,
                    knowledge_base_ids=sources.knowledge_base_ids,
                    message_ids=sources.message_ids,
                    eval_run_ids=sources.eval_run_ids,
                    user_id=ctx.user_id,
                    improvement_run_id=run.id,
                ),
                organization_id=run.organization_id,
                concurrency_key=f"improvement-knowledge:{run.id}",
                dedupe_key=f"{run.id}:classify",
            )
            assert child is not None, "a fresh step has no queued child"
            await improvement_repo.update_iteration(
                self.db, iteration=iteration, values={"classify_job_id": child}
            )
            await self._audit(run, "child_started")
            return
        job = await background_job_repo.get(self.db, job_id)
        if job is not None and job.organization_id != run.organization_id:
            raise NotFoundError(message="Knowledge step not found")
        agent, missing, _ = await self._knowledge_branches(ctx, run)
        status = job.status if job else None
        transition = rules.after_classifying(status, agent_answers=agent, missing_knowledge=missing)
        if transition is None and rules.stalled(
            Stage(run.stage),
            waiting=status == "queued",
            last_progress=max(
                value
                for value in (job.started_at if job else None, run.stage_started_at, run.created_at)
                if value is not None
            ),
            now=datetime.now(UTC),
        ):
            await self._stop_children(run)
            await self._move(run, rules.stall(Stage(run.stage)))
            return
        if transition is not None:
            if status != "succeeded":
                await self._audit(run, "classification_failed")
                # The conversations remain available to the improver; a failed
                # classifier is never presented as a successful grouping.
                transition = rules.Transition(Status.WAITING, Stage.CLASSIFYING)
            await self._move(run, transition)

    async def _first_measurement(
        self,
        ctx: AuthContext,
        inputs: Inputs,
        request: EvalRunRequest,
        pack: EvidencePack,
        *,
        chat_run_ids: Sequence[UUID] = (),
    ) -> ImprovementMeasurement:
        """How the first attempt's questions split into learning and measured ones, after
        leaving out the copies of its evidence: the analysis records it, and the start
        shows it before the session exists."""
        plan = await self.evals.plan(
            ctx,
            inputs.agent.id,
            request,
            scoring=inputs.scoring,
            candidate_spec=AgentSpec.model_validate(inputs.agent.draft_spec),
            exclude_conversations=pack.conversation_ids,
        )
        return await self.evals.improvement_measurement(
            ctx,
            plan,
            evidence_run_ids=list({*chat_run_ids, *(item.run_id for item in pack.runs)}),
            evidence_conversations=pack.conversation_ids,
        )

    async def _estimate(
        self,
        ctx: AuthContext,
        inputs: Inputs,
        target: ImprovementTarget,
        pack: EvidencePack,
    ) -> ImprovementEstimate:
        """What a session spends before it first waits for a person, with what one attempt
        costs beside it: every step after that stop is priced when somebody takes it."""
        proposal = await self.authoring.estimate_agent(
            ctx,
            inputs.agent.id,
            AuthoringStart(
                window_days=target.window_days,
                improver_agent_id=target.improver_agent_id,
                helper_settings=inputs.helper_settings,
            ),
            evidence=pack,
        )
        draft = AgentSpec.model_validate(inputs.agent.draft_spec)
        measured = await self._first_measurement(ctx, inputs, inputs.request, pack)
        # The check leaves out questions from the conversations the helper reads.
        check = await self.evals.estimate(
            ctx,
            inputs.agent.id,
            inputs.request,
            scoring=inputs.scoring,
            candidate_spec=draft,
            baseline_spec=draft,
            exclude_conversations=pack.conversation_ids,
            judge_version_id=inputs.judge_version_id,
            judge_pinned=True,
            held_out=len(measured.holdout_case_ids),
        )
        full_eval = check.total_usd + check.rerun_ceiling_usd
        # Each round may need one repeat of an inconclusive comparison.
        per_round = proposal.estimate_usd + full_eval * (1 + rules.INCONCLUSIVE_RERUNS)
        sources = await self._knowledge_sources(ctx, inputs.agent, pack)
        total = await KnowledgeGapService(self.db).improvement_estimate(
            ctx,
            sources.knowledge_base_ids,
            sources.message_ids,
            source_run_ids=sources.source_run_ids,
            eval_run_ids=sources.eval_run_ids,
        )
        train = await ImprovementSearchService(self.db).train_questions(
            organization_id=ctx.organization_id,
            dataset_id=inputs.request.dataset_id,
            dataset_version=inputs.request.dataset_version or 1,
            drawn=None,
        )
        search_usd = Decimal(0)
        if target.search is not None:
            # The search runs after Understand and its winner's check after Changes:
            # the session's limit must already cover both.
            search_usd = target.search.budget_usd
            total += search_usd + full_eval
        org_left = await self.evals._org_left(ctx)
        now = datetime.now(UTC)
        answer_ms, _ = await agent_run_repo.latency_percentiles_ms(
            self.db,
            organization_id=ctx.organization_id,
            start=now - ANSWER_TIME_WINDOW,
            end=now,
            where=RunFilter(agent_id=inputs.agent.id),
        )
        return ImprovementEstimate(
            guidance=await self._guidance(ctx, inputs.helper_settings),
            proposal_usd=proposal.estimate_usd,
            knowledge_usd=total,
            eval_usd=full_eval,
            per_round_usd=per_round,
            total_usd=total,
            held_out=measured.gradable_holdout,
            max_iterations=target.max_iterations,
            cases=check.cases,
            evidence_runs=proposal.runs,
            search_usd=search_usd,
            train_questions=len(train),
            estimated_minutes=rules.estimated_minutes(
                rounds=target.max_iterations,
                answers=check.cases * len(check.arms),
                answer_seconds=None if answer_ms is None else answer_ms / 1000,
                concurrency=settings.EVAL_RUN_CONCURRENCY,
            ),
            affordable=proposal.affordable
            and check.affordable
            and (org_left is None or total <= org_left),
            reason=proposal.reason,
        )

    async def _guidance(self, ctx: AuthContext, helper: DatasetHelper) -> HelperGuidance | None:
        """The dataset's guidance for the improver, named by a current member's name alone.

        A person who left, or whose id is not a member here, is a former member: an
        email address is never shown, and nobody outside the organization is named.
        """
        if not helper.instructions:
            return None
        author = helper.instructions_updated_by
        member = (
            None
            if author is None
            else await member_repo.get_active(
                self.db, organization_id=ctx.organization_id, user_id=author
            )
        )
        user = None if member is None else await user_repo.get_by_id(self.db, member.user_id)
        return HelperGuidance(
            text=helper.instructions,
            updated_at=helper.instructions_updated_at,
            updated_by_name=None if user is None else user.full_name,
            updated_by_former_member=author is not None and member is None,
        )

    async def _evidence(
        self, ctx: AuthContext, inputs: Inputs, target: ImprovementTarget
    ) -> EvidencePack:
        """What a new session would read: one pack, priced and frozen from the same read."""
        return await self.authoring.evidence.for_agent(
            ctx,
            inputs.agent.id,
            window_days=target.window_days,
            dataset_id=inputs.request.dataset_id,
        )

    async def estimate(
        self, ctx: AuthContext, agent_id: UUID, target: ImprovementTarget
    ) -> ImprovementEstimate:
        inputs = await self._inputs(ctx, agent_id, target)
        return await self._estimate(ctx, inputs, target, await self._evidence(ctx, inputs, target))

    async def start(
        self, ctx: AuthContext, agent_id: UUID, data: ImprovementStart
    ) -> ImprovementRead:
        inputs = await self._inputs(ctx, agent_id, data)
        pack = await self._evidence(ctx, inputs, data)
        estimate = await self._estimate(ctx, inputs, data, pack)
        existing = await improvement_repo.get_open(
            self.db, organization_id=ctx.organization_id, agent_id=agent_id
        )
        if existing is not None:
            raise self._already_open(existing)
        if data.search is not None:
            await self._check_search(ctx, data, estimate)
        if not estimate.affordable or estimate.total_usd > data.budget_usd:
            raise PaymentRequiredError(
                message="The full improvement estimate exceeds the available budget",
                details={
                    "estimate_usd": str(estimate.total_usd),
                    "budget_usd": str(data.budget_usd),
                },
            )
        async with self._sole_open(organization_id=ctx.organization_id, agent_id=agent_id):
            run = await improvement_repo.create_run(
                self.db,
                organization_id=ctx.organization_id,
                agent_id=agent_id,
                created_by_user_id=ctx.subject_id,
                created_by_api_key_id=ctx.api_key_id,
                base_version_id=inputs.base_version_id,
                base_draft_hash=inputs.pins.draft_hash,
                dataset_id=inputs.request.dataset_id,
                dataset_version=inputs.request.dataset_version or 1,
                holdout_share=inputs.holdout_share,
                suite_id=data.suite_id,
                suite_hash=inputs.suite_hash,
                scoring_hash=inputs.current_scoring_hash,
                window_days=data.window_days,
                estimate_usd=estimate.total_usd,
                budget_usd=data.budget_usd,
                max_iterations=data.max_iterations,
            )
            terms = await MonetaryService(self.db).terms(
                ctx.organization_id,
                values={
                    "budget_usd": data.budget_usd,
                    **(
                        {"search.budget_usd": data.search.budget_usd}
                        if data.search is not None
                        else {}
                    ),
                },
                inputs=data.monetary_inputs,
            )
            await set_monetary_terms(self.db, run, terms=terms, fields=frozenset(terms))
            await improvement_repo.update_run(
                self.db,
                run=run,
                values={
                    "mode": data.mode.value,
                    "pinned_scoring": inputs.scoring.model_dump(mode="json"),
                    "helper_settings": inputs.helper_settings.model_dump(mode="json"),
                    "chat_evidence_run_ids": [
                        item.run_id for item in pack.runs if item.evidence_kind == "chat"
                    ],
                    "improver_agent_id": data.improver_agent_id,
                    "judge_version_id": inputs.judge_version_id,
                },
            )
        first = await improvement_repo.create_iteration(
            self.db, organization_id=ctx.organization_id, run_id=run.id, number=1
        )
        if data.search is not None:
            await improvement_repo.update_iteration(
                self.db,
                iteration=first,
                values={"search": {"settings": search_settings(data.search)}},
            )
        await self._audit(run, "started")
        await self._queue(run)
        return await self._read(ctx, run)

    async def _check_search(
        self, ctx: AuthContext, data: ImprovementStart, estimate: ImprovementEstimate
    ) -> None:
        """Refuse a search the dataset or the chosen grading model cannot carry."""
        assert data.search is not None
        if (estimate.train_questions or 0) < MIN_TRAIN_QUESTIONS:
            message = (
                f"A search needs at least {MIN_TRAIN_QUESTIONS} training questions; this dataset "
                f"has {estimate.train_questions or 0}. Add questions, or improve step by step."
            )
            raise ValidationError(
                message=message,
                details=field_details(
                    "mode",
                    message,
                    train_questions=estimate.train_questions or 0,
                    needed=MIN_TRAIN_QUESTIONS,
                ),
            )
        if data.search.budget_usd > data.budget_usd:
            raise refused_field(
                "search.budget_usd", "The search's budget must fit within the session's limit"
            )
        chosen = data.search.grading_model_profile_id
        if chosen is not None:
            await check_grading_model(self.db, chosen, organization_id=ctx.organization_id)

    @asynccontextmanager
    async def _sole_open(self, *, organization_id: UUID, agent_id: UUID) -> AsyncGenerator[None]:
        """Open a session, refusing as a conflict when another took the agent first.

        One open session per agent is a unique index; two requests that both
        found none still race to it, and the loser is told who won rather than
        answered with a database error.
        """
        try:
            async with self.db.begin_nested():
                yield
        except IntegrityError as exc:
            if "uq_improvement_runs_open" not in {
                getattr(exc.orig, "constraint_name", None),
                getattr(getattr(exc.orig, "__cause__", None), "constraint_name", None),
            }:
                raise
            winner = await improvement_repo.get_open(
                self.db, organization_id=organization_id, agent_id=agent_id
            )
            if winner is None:
                raise
            raise self._already_open(winner) from exc

    @staticmethod
    def _already_open(run: ImprovementRun) -> ConcurrentChangeError:
        return ConcurrentChangeError(
            message="An improvement session is already open for this agent",
            details={"improvement_run_id": str(run.id)},
        )

    async def _row(
        self,
        ctx: AuthContext,
        agent_id: UUID,
        run_id: UUID,
        *,
        lock: bool = False,
        settled: Status | None = None,
    ) -> ImprovementRun:
        """The session; locked, it is about to change, which a closed session refuses.

        `settled` is the status repeating this same action finds, answered as before.
        """
        row = await improvement_repo.get_run(
            self.db, run_id, organization_id=ctx.organization_id, lock=lock
        )
        if row is None or row.agent_id != agent_id:
            raise NotFoundError(message="Improvement session not found")
        if lock and Status(row.status).closed and row.status != settled:
            raise ConcurrentChangeError(
                message="This improvement is finished", details={"status": row.status}
            )
        return row

    async def evidence(
        self,
        ctx: AuthContext,
        agent_id: UUID,
        *,
        run_id: UUID | None = None,
        dataset_id: UUID | None = None,
    ) -> ImprovementEvidence:
        """The bounded, current-readable source examples, never paid classification.

        Sessions use their frozen chat identities and dataset version. Deleted
        or erased sources disappear; a knowledge-base verdict is shown only
        while that base remains readable. Unknown means no usable recorded
        classification, rather than an inferred knowledge gap.
        """
        agent = await self.registry.get(ctx, agent_id)
        if not PrincipalService.holds(ctx, Perm.RUNS_VIEW):
            raise AuthorizationError(message="Reading improvement evidence needs runs:view")
        if run_id is not None:
            await self._row(ctx, agent_id, run_id)
            pack = await self.authoring.evidence.for_improvement(ctx, run_id, as_analyzed=True)
        else:
            if dataset_id is not None:
                await DatasetService(self.db).get(ctx, dataset_id, perm=Perm.DATASETS_RUN)
            pack = await self.authoring.evidence.for_agent(
                ctx, agent_id, window_days=30, dataset_id=dataset_id
            )
        pack = await self.authoring.evidence.forget_erased(pack)
        bases = await knowledge_base_repo.get_by_ids(
            self.db, AgentSpec.model_validate(agent.draft_spec).collection_ids
        )
        readable = [
            kb.id
            for kb in bases.values()
            if kb.organization_id == ctx.organization_id
            and kb.archived_at is None
            and await readable_kb(self.db, ctx, kb)
        ]
        messages = await knowledge_gap_repo.answers_for_runs(
            self.db,
            organization_id=ctx.organization_id,
            run_ids=[item.run_id for item in pack.runs if item.evidence_kind == "chat"],
        )
        gaps = KnowledgeGapService(self.db)
        causes = await gaps.causes(ctx, readable, list(messages.values()))
        trained = [item.run_id for item in pack.runs if item.evidence_kind == "train_eval"]
        answered = await gaps.eval_causes(ctx, readable, trained)
        topics = await knowledge_gap_repo.topic_of_runs(
            self.db, readable, [*messages, *trained], organization_id=ctx.organization_id
        )
        covering = await knowledge_gap_repo.covering_documents(
            self.db, list(set(topics.values())), organization_id=ctx.organization_id
        )
        skills_of = await self._skills_of_runs(ctx, agent.id, [item.run_id for item in pack.runs])
        items: list[ImprovementEvidenceItem] = []
        for item in pack.runs:
            branch, reason = self._evidence_branch(item, causes, messages, answered)
            added = covering.get(topic) if (topic := topics.get(item.run_id)) else None
            items.append(
                ImprovementEvidenceItem(
                    run_id=item.run_id,
                    conversation_id=item.conversation_id,
                    kind=item.evidence_kind,
                    status=item.status,
                    rating=item.rating,
                    question=redact_credentials(item.prompt)[0],
                    answer=redact_credentials(item.answer)[0],
                    comments=[
                        text
                        for comment in item.comments
                        if (text := redact_credentials(comment)[0]) is not None
                    ],
                    grades=[
                        EvidenceGrade(
                            scorer=grade.scorer,
                            name=grade.name,
                            status=grade.status,
                            reason=redact_credentials(grade.reason)[0] or "",
                        )
                        for grade in item.grades
                    ],
                    branch=branch,
                    reason=redact_credentials(reason)[0],
                    topic_id=topics.get(item.run_id),
                    knowledge_added=KnowledgeAdded(
                        document_id=added.document.id,
                        filename=added.document.filename,
                        knowledge_base_id=added.document.knowledge_base_id,
                        added_at=added.covered_at,
                    )
                    if added is not None
                    and branch == "missing_knowledge"
                    and added.document.knowledge_base_id is not None
                    else None,
                    skills=skills_of.get(item.run_id, []),
                )
            )
        return ImprovementEvidence(
            items=items,
            sample_limit=MAX_EVIDENCE_RUNS,
            training_failures=sum(item.status == "train_eval_failure" for item in pack.runs),
        )

    @staticmethod
    def _evidence_branch(
        item: PackedRun,
        causes: Mapping[UUID, GapCause],
        messages: Mapping[UUID, UUID],
        answered: Mapping[UUID, tuple[CauseBranch, str | None]],
    ) -> tuple[CauseBranch, str | None]:
        """Where one source example's fix belongs, and the classifier's reason.

        A training answer from an eval is the agent's unless its verdict found
        missing knowledge, or the only checks it failed ask for keys none of the
        agent's sources holds: the eval graded it a failure, so even a refusal it
        read there is the agent's to look at.
        """
        if item.evidence_kind == "train_eval":
            branch, reason = answered.get(item.run_id, ("agent", None))
            if branch == "missing_knowledge":
                return "missing_knowledge", reason
            if item.knowledge_only:
                return "missing_knowledge", UNHELD_KEYS
            return "agent", None
        if item.rating > 0:
            return "not_a_problem", None
        cause = causes.get(messages[item.run_id]) if item.run_id in messages else None
        return (cause.branch, cause.reason) if cause else ("unknown", None)

    async def defer_topic(
        self, ctx: AuthContext, agent_id: UUID, run_id: UUID, topic_id: UUID, data: TopicDeferral
    ) -> ImprovementRead:
        """Set a knowledge document aside for this session with Not now, or bring it back.

        The topic and its draft are untouched; the session only stops offering it.
        """
        await self.authoring._editable(ctx, agent_id)
        self.authoring._require_runs_view(ctx)
        run = await self._row(ctx, agent_id, run_id, lock=True)
        if (
            await knowledge_gap_repo.get_topic(
                self.db, topic_id, organization_id=ctx.organization_id
            )
            is None
        ):
            raise NotFoundError(
                message="Knowledge gap topic not found", details={"topic_id": topic_id}
            )
        kept = [item for item in run.deferred_topic_ids if item != topic_id]
        await improvement_repo.update_run(
            self.db,
            run=run,
            values={"deferred_topic_ids": [*kept, topic_id] if data.later else kept},
        )
        return await self._read(ctx, run)

    async def read(self, ctx: AuthContext, agent_id: UUID, run_id: UUID) -> ImprovementRead:
        """One session, for a reader of its agent who also holds `runs:view`.

        A session is read from its agent's runs - its notes, verdicts and timeline -
        so reading one asks what starting one asks of the reader.
        """
        await self.registry.get(ctx, agent_id)
        self._require_runs(ctx)
        return await self._read(ctx, await self._row(ctx, agent_id, run_id))

    async def skills(self, ctx: AuthContext, agent_id: UUID, run_id: UUID) -> ImprovementSkills:
        """The agent's skills, with what this session found in each and its line's state.

        Raises:
            AuthorizationError: The caller may not read runs, which the problems quote.
        """
        agent = await self.registry.get(ctx, agent_id)
        self._require_runs(ctx)
        run = await self._row(ctx, agent_id, run_id)
        return await ImprovementSkillService(self.db).read(ctx, agent, run.id)

    async def skill_seed(self, ctx: AuthContext, run_id: UUID, skill_id: UUID) -> SkillSeed:
        """What a skill's Improve starts from when this session hands the skill over.

        Raises:
            NotFoundError: No such session, or not on an agent the caller may see.
            AuthorizationError: The caller may not read runs.
            BadRequestError: The session found no problem in that skill.
        """
        self._require_runs(ctx)
        row = await improvement_repo.get_run(self.db, run_id, organization_id=ctx.organization_id)
        if row is None:
            raise NotFoundError(message="Improvement session not found")
        agent = await self.registry.get(ctx, row.agent_id)
        return await ImprovementSkillService(self.db).seed(
            ctx, agent, row.id, skill_id, base_version_id=row.base_version_id
        )

    async def _skills_of_runs(
        self, ctx: AuthContext, agent_id: UUID, run_ids: list[UUID]
    ) -> dict[UUID, list[EvidenceSkill]]:
        """The skills the agent itself used in each run, named where the caller may see them."""
        used = await skill_usage_repo.skills_in_runs(
            self.db, organization_id=ctx.organization_id, agent_id=agent_id, run_ids=run_ids
        )
        named = await skill_repo.get_many(self.db, list(used), organization_id=ctx.organization_id)
        visible = await accessible_ids(
            self.db, ctx, list(named.values()), Perm.SKILLS_VIEW, resource_type=SKILL
        )
        found: dict[UUID, list[EvidenceSkill]] = {}
        for skill in sorted(named.values(), key=lambda skill: skill.name):
            if skill.id not in visible:
                continue
            for run_id in used[skill.id]:
                found.setdefault(run_id, []).append(
                    EvidenceSkill(skill_id=skill.id, name=skill.name)
                )
        return found

    @staticmethod
    def _require_runs(ctx: AuthContext) -> None:
        if not PrincipalService.holds(ctx, Perm.RUNS_VIEW):
            raise AuthorizationError(
                message="Reading what an improvement found needs runs:view",
                details={"permission": Perm.RUNS_VIEW.value},
            )

    async def awaiting(
        self, ctx: AuthContext, *, open_sessions: bool = False
    ) -> list[ImprovementAwaiting]:
        """Sessions waiting for a person, on the agents this caller may read.

        A session stopped at a step, or with a result ready, waits for whoever may
        take it on; one on an agent the caller cannot see is left out. With
        `open_sessions`, every session not yet closed is listed - running, stopped
        and failed ones too.
        """
        if not PrincipalService.holds(ctx, Perm.RUNS_VIEW):
            raise AuthorizationError(message="Reading improvement sessions needs runs:view")
        statuses = (
            tuple(status.value for status in OPEN_STATUSES) if open_sessions else _AWAITING_PERSON
        )
        rows = await improvement_repo.list_for_person(
            self.db, organization_id=ctx.organization_id, statuses=statuses
        )
        names: dict[UUID, str | None] = {}
        for agent_id in dict.fromkeys(row.agent_id for row in rows):
            try:
                names[agent_id] = (await self.registry.get(ctx, agent_id)).name
            except NotFoundError, AuthorizationError:
                names[agent_id] = None
        return [
            ImprovementAwaiting(
                id=row.id,
                agent_id=row.agent_id,
                agent_name=name,
                status=row.status,
                stage=row.stage,
                iteration=row.iteration,
                max_iterations=row.max_iterations,
                created_at=row.created_at,
                next_step_blocked=blocked_next_step(
                    row,
                    await improvement_repo.get_iteration(
                        self.db,
                        organization_id=row.organization_id,
                        run_id=row.id,
                        number=row.iteration,
                    ),
                ),
            )
            for row in rows
            if (name := names[row.agent_id]) is not None
        ]

    async def read_session(self, ctx: AuthContext, run_id: UUID) -> ImprovementRead:
        """A session by its id alone, read with the same access to its agent as `read`.

        For a caller that kept the session and not its agent - the Architect, a
        few turns into a conversation.
        """
        run = await improvement_repo.get_run(self.db, run_id, organization_id=ctx.organization_id)
        if run is None:
            raise NotFoundError(
                message="Improvement session not found", details={"improvement_run_id": run_id}
            )
        return await self.read(ctx, run.agent_id, run_id)

    async def changes(
        self, ctx: AuthContext, agent_id: UUID, run_id: UUID, *, attempt: int | None = None
    ) -> list[HunkRead]:
        """The changes the session's chosen round measured, wherever their batch is now; with
        `attempt`, every change that attempt proposed, tested or not.

        Raises:
            AuthorizationError: The caller may not view the session's dataset.
        """
        agent = await self.registry.get(ctx, agent_id)
        self.authoring._require_runs_view(ctx)
        run = await self._row(ctx, agent_id, run_id)
        await self.authoring.require_session_datasets(ctx, [run.id])
        rounds = await improvement_repo.list_iterations(
            self.db, organization_id=ctx.organization_id, run_id=run.id
        )
        if attempt is not None:
            proposed = next((item for item in rounds if item.number == attempt), None)
            if proposed is None or proposed.batch_id is None:
                return []
            return await self.authoring.changes_of(ctx, agent, proposed.batch_id, None)
        current = next((item for item in rounds if item.number == run.iteration), None)
        best = next((item for item in rounds if item.id == run.best_iteration_id), None)
        # Until a result keeps an attempt, the attempt in hand - chosen at Changes, then
        # checked - is the one whose changes these are.
        chosen = (
            current
            if best is None or Status(run.status).active or run.status == Status.WAITING
            else best
        )
        if chosen is None or chosen.batch_id is None:
            return []
        return await self.authoring.changes_of(
            ctx, agent, chosen.batch_id, chosen.included_hunk_ids
        )

    async def list_for_agent(self, ctx: AuthContext, agent_id: UUID) -> list[ImprovementRead]:
        """The agent's recent sessions, each without its measurement noise.

        The noise re-reads every attempt's check, which a list of up to twenty
        sessions cannot afford; reading one session gives it. Needs `runs:view`, as
        reading one session does.
        """
        await self.registry.get(ctx, agent_id)
        self._require_runs(ctx)
        rows = await improvement_repo.list_for_agent(
            self.db, organization_id=ctx.organization_id, agent_id=agent_id
        )
        return [await self._read(ctx, row, noise=False) for row in rows]

    async def _read(
        self, ctx: AuthContext, run: ImprovementRun, *, noise: bool = True
    ) -> ImprovementRead:
        self._require_runs(ctx)
        result = ImprovementRead.model_validate(run)
        result.can_discard = ctx.user_id == run.created_by_user_id or PrincipalService.holds(
            ctx, Perm.ORG_SETTINGS
        )
        iterations = await improvement_repo.list_iterations(
            self.db, organization_id=ctx.organization_id, run_id=run.id
        )
        events = await improvement_repo.timeline(
            self.db, run.id, organization_id=ctx.organization_id
        )
        if run.status == Status.READY:
            latest = await agent_repo.newest_version(
                self.db, agent_id=run.agent_id, organization_id=run.organization_id
            )
            result.next_version = 1 if latest is None else latest.version + 1
            result.unmeasured_draft_edits = await self._unmeasured_draft_edits(run)
            suites = await EvalSuiteService(self.db).list_for_agent(ctx, run.agent_id)
            result.offer_automatic_check = not suites.items
        result.can_restart = await self._may_continue(ctx, run)
        if result.can_restart:
            result.try_again_blocked = await self._try_again_blocked(ctx, run, iterations)
        if run.status == Status.WAITING:
            result.next_step = (
                "check"
                if run.stage == Stage.FILTERING
                else "search"
                if run.mode == ImprovementMode.SEARCH
                else "propose"
            )
        result.next_step_blocked = blocked_next_step(
            run, next((item for item in iterations if item.number == run.iteration), None)
        )
        measured = [self._round_result(item) for item in iterations if item.verdict is not None]
        hint = rules.no_progress(measured)
        if hint is not None:
            result.round_hint = "no_change" if hint == StopReason.NO_CHANGE else "inconclusive"
        result.spent_usd = await improvement_repo.spent(
            self.db, run.id, organization_id=run.organization_id
        )
        result.iterations = [
            ImprovementIterationRead.model_validate(item).model_copy(
                update={"result_hash": result_hash(item)}
            )
            for item in iterations
        ]
        searched = [
            (attempt, row)
            for attempt, row in zip(result.iterations, iterations, strict=True)
            if row.search is not None
        ]
        if searched:
            search = ImprovementSearchService(self.db)
            variants_text = await self._may_see_variants(ctx, run)
            for attempt, row in searched:
                attempt.variant_search = await search.read(
                    ctx, run, row, variants_text=variants_text
                )
        await self._redact_criteria(ctx, run, result.iterations)
        for attempt in result.iterations:
            detail = attempt.verdict_detail or {}
            counted = detail.get("held_out", detail.get("gradable_holdout"))
            attempt.held_out = counted if isinstance(counted, int) else None
        first = next((item for item in iterations if item.number == 1), None)
        current = next(
            (item for item in iterations if item.number == run.iteration),
            iterations[-1] if iterations else None,
        )
        result.baseline_answers = await self._answers(run, first, ArmRole.BASELINE)
        result.candidate_answers = await self._answers(run, current, ArmRole.CANDIDATE)
        result.knowledge_eval_run_ids = await improvement_repo.knowledge_checks(
            self.db, run.id, organization_id=ctx.organization_id
        )
        if noise and not Status(run.status).active:
            result.measurement_noise = rules.measurement_noise(
                await self._checked(ctx, run, iterations)
            )
        actors = {
            event.id: UUID(actor)
            for event in events
            if (actor := self._event_detail(event.details, "actor")) is not None
        }
        people = (
            await user_repo.get_many(self.db, list(actors.values()))
            if PrincipalService.holds(ctx, Perm.MEMBERS_VIEW)
            else {}
        )
        result.timeline = [
            ImprovementEvent(
                action=event.action,
                at=event.created_at,
                stage=self._event_detail(event.details, "stage"),
                status=self._event_detail(event.details, "status"),
                reason=self._event_detail(event.details, "reason"),
                actor_user_id=actors.get(event.id),
                actor_name=self._name(people, actors.get(event.id)),
            )
            for event in events
        ]
        return result

    async def _redact_criteria(
        self,
        ctx: AuthContext,
        run: ImprovementRun,
        iterations: list[ImprovementIterationRead],
    ) -> None:
        """Criterion and family text and grades inherit the pinned dataset and named
        skills' access.

        A suite-based session also pins this one dataset at start. Reading the
        shared agent alone grants no access to its private measurement evidence.
        """
        evidence = {"criteria", "criterion_change", "families"}
        details = [
            (attempt, detail)
            for attempt in iterations
            if (detail := attempt.verdict_detail) is not None and evidence & detail.keys()
        ]
        if not details:
            return
        ids: set[UUID] = set()
        for _, detail in details:
            for key in ("criteria", "families"):
                items = detail.get(key)
                if isinstance(items, list):
                    ids.update(item.skill_id for item in items if item.skill_id is not None)
        owners = await self._criterion_access(ctx, run, ids)
        for attempt, detail in details:
            items = [
                item
                for key in ("criteria", "families")
                if isinstance(found := detail.get(key), list)
                for item in found
            ]
            if owners is None or any(
                (item.skill is not None or item.skill_id is not None)
                and (item.skill_id is None or item.skill_id not in owners)
                for item in items
            ):
                attempt.verdict_detail = {
                    key: value for key, value in detail.items() if key not in evidence
                }

    async def _criterion_access(
        self, ctx: AuthContext, run: ImprovementRun, ids: set[UUID]
    ) -> set[UUID] | None:
        """Readable original owners, or None when the measurement itself is private."""
        datasets, owners = await criterion_source_access(
            self.db, ctx, dataset_ids={run.dataset_id}, skill_ids=ids
        )
        return owners if run.dataset_id in datasets else None

    async def _answers(
        self, run: ImprovementRun, round_: ImprovementIteration | None, role: ArmRole
    ) -> CheckAnswers | None:
        """How far one side of a round's latest check has answered."""
        if round_ is None or not round_.eval_run_ids:
            return None
        counted = await eval_run_repo.arm_answers(
            self.db, round_.eval_run_ids[-1], role=role, organization_id=run.organization_id
        )
        return None if counted is None else CheckAnswers(**counted._asdict())

    async def earlier_attempts(
        self,
        ctx: AuthContext,
        run_id: UUID,
        *,
        before: int,
        learns_from: Collection[UUID] | None,
    ) -> list[EarlierAttempt]:
        """The measured attempts numbered below `before`, for the helper writing the next one.

        Each attempt's verdict and held-out counts, and the criteria its check moved
        on `learns_from` - the questions the next attempt learns from - and on no
        others: an earlier attempt's training questions may be held out now.
        """
        iterations = await improvement_repo.list_iterations(
            self.db, organization_id=ctx.organization_id, run_id=run_id
        )
        attempts: list[EarlierAttempt] = []
        for iteration in iterations:
            if (
                iteration.number >= before
                or iteration.verdict is None
                or iteration.batch_id is None
            ):
                continue
            detail = iteration.verdict_detail or {}
            attempts.append(
                EarlierAttempt(
                    number=iteration.number,
                    verdict=ImprovementVerdict(iteration.verdict),
                    held_out=detail.get("held_out") or 0,
                    fixed=detail.get("fixed") or 0,
                    broken=detail.get("broken") or 0,
                    criteria=await self._moved_within(ctx, iteration, learns_from),
                )
            )
        return attempts

    async def _moved_within(
        self,
        ctx: AuthContext,
        iteration: ImprovementIteration,
        learns_from: Collection[UUID] | None,
    ) -> tuple[CriterionMoveRead, ...] | None:
        """The criteria an attempt's check moved on these questions, or `None` if it graded
        none of them."""
        if not iteration.eval_run_ids or not learns_from:
            return None
        try:
            comparison = await self.evals.compare(
                ctx, iteration.eval_run_ids[-1], training_only=True, within=learns_from
            )
        except NotFoundError:
            return None
        if comparison.verdict == "invalid" or not any(move.graded for move in comparison.criteria):
            return None
        return tuple(
            move for move in comparison.criteria if move.fixed_confirmed or move.broken_confirmed
        )

    async def _checked(
        self, ctx: AuthContext, run: ImprovementRun, iterations: list[ImprovementIteration]
    ) -> list[rules.CheckedAttempt]:
        """Each measured attempt's latest check, as the held-out grades it stored.

        A check the caller can no longer read - its agent or dataset hidden from
        them since - is left out rather than failing the whole session read.
        """
        attempts = []
        for iteration in iterations:
            if (
                iteration.verdict is None
                or not iteration.eval_run_ids
                or iteration.number > run.max_iterations
            ):
                continue
            try:
                comparison = await self.evals.compare(
                    ctx, iteration.eval_run_ids[-1], include_criteria=False
                )
            except NotFoundError:
                continue
            if comparison.verdict == "invalid":
                continue
            attempts.append(
                rules.CheckedAttempt(
                    number=iteration.number,
                    cases=tuple(
                        rules.CheckedCase(
                            case_id=case.case_id,
                            input=case.input,
                            baseline=(case.baseline, *case.baseline_reruns),
                            candidate=(case.candidate, *case.candidate_reruns),
                        )
                        for case in comparison.cases
                    ),
                )
            )
        return attempts

    @staticmethod
    def _name(people: dict[UUID, User], user_id: UUID | None) -> str | None:
        person = None if user_id is None else people.get(user_id)
        return None if person is None else person.full_name or person.email

    @staticmethod
    def _event_detail(details: object, key: str) -> str | None:
        if not isinstance(details, dict):
            return None
        value = details.get(key)
        return value if isinstance(value, str) else None

    async def cancel(
        self, ctx: AuthContext, agent_id: UUID, run_id: UUID
    ) -> ImprovementRead | ImprovementStopRead:
        run = await self._row(ctx, agent_id, run_id, lock=True, settled=Status.CANCELLED)
        if ctx.subject_id != run.created_by_user_id and not PrincipalService.holds(
            ctx, Perm.ORG_SETTINGS
        ):
            raise AuthorizationError(
                message="Only the creator or an organization administrator can stop this session"
            )
        if Status(run.status).open:
            # Cancellation must still work after the creator loses resource access.
            await self._stop_children(run)
            await self._move(
                run,
                rules.Transition(Status.CANCELLED, Stage(run.stage) if run.stage else None),
                actor_user_id=ctx.subject_id,
            )
        if not PrincipalService.holds(ctx, Perm.RUNS_VIEW):
            return ImprovementStopRead(id=run.id, status=Status(run.status))
        return await self._read(ctx, run)

    async def finish(
        self, ctx: AuthContext, agent_id: UUID, run_id: UUID, data: ImprovementFinish
    ) -> ImprovementFinished:
        """Accept the selected round and optionally publish, in one human-confirmed transaction.

        With `data.round`, a session that stopped without a round waiting - on a
        criterion that got worse, say - has that round selected first, in the same
        transaction, as `select_round` would.

        Normal authoring and publish validation apply to the confirming person.
        Guarded environments remain on their old version until their checks pass.
        """
        await self.authoring._editable(ctx, agent_id)
        self.authoring._require_runs_view(ctx)
        if await agent_repo.lock(self.db, agent_id, organization_id=ctx.organization_id) is None:
            raise NotFoundError(message="Agent not found")
        run = await self._row(ctx, agent_id, run_id, lock=True)
        if run.status != Status.READY and data.round is not None:
            await self.select_round(ctx, agent_id, run_id, data.round)
            run = await self._row(ctx, agent_id, run_id, lock=True)
        if run.status != Status.READY:
            raise BadRequestError(message="Select a checked round before accepting it")
        await self.ensure_current(ctx, run.id, allow_finished=True)
        if await improvement_repo.has_active_check(
            self.db, run.id, organization_id=ctx.organization_id
        ):
            raise ConcurrentChangeError(
                message="Wait for this session's checks to finish, or stop the session"
            )
        selected, hunks = await self._measured_selection(run)
        if (
            selected.number != data.attempt
            or selected.candidate_spec_hash != data.candidate_spec_hash
            or result_hash(selected) != data.result_hash
        ):
            raise ConcurrentChangeError(
                message=(
                    "The attempt waiting to be accepted, or its result, changed since you "
                    "reviewed it. Refresh the session and review it again."
                ),
                details={"attempt": selected.number, "reviewed_attempt": data.attempt},
            )
        for hunk in hunks:
            if hunk.status == HunkStatus.PENDING:
                refuse_never_accepted(hunk)
        agent = await self.authoring._editable(ctx, agent_id)
        projected, skipped = authoring_hunks.projection(
            AgentSpec.model_validate(agent.draft_spec), hunks
        )
        if (
            skipped
            or spec_hash(projected, authoring_hunks.projected_skills(hunks))
            != selected.candidate_spec_hash
        ):
            raise ConcurrentChangeError(
                message=(
                    "The draft changed since this attempt was measured. Refresh the session "
                    "and check the changes again before accepting them."
                )
            )
        if (
            data.publish
            and not data.publish_unmeasured_edits
            and await self._unmeasured_draft_edits(run)
        ):
            raise refused_field(
                "publish_unmeasured_edits",
                "The draft held edits before this session started, which it did not measure. "
                "Confirm them to publish, or keep the changes as a draft.",
            )
        for hunk in hunks:
            if hunk.status == HunkStatus.PENDING:
                await self.authoring.decide(ctx, agent_id, hunk.id, HunkDecision(action="accept"))
        return await self._conclude(ctx, agent_id, run, data)

    async def _measured_selection(
        self, run: ImprovementRun
    ) -> tuple[ImprovementIteration, list[SpecProposalHunk]]:
        """The selected round and its measured suggestions, while its batch is the open one."""
        rounds = await improvement_repo.list_iterations(
            self.db, organization_id=run.organization_id, run_id=run.id
        )
        selected = next((item for item in rounds if item.id == run.best_iteration_id), None)
        if selected is None or selected.batch_id is None:
            raise BadRequestError(message="No checked round is selected")
        batch = await authoring_repo.get_open_batch(
            self.db, organization_id=run.organization_id, agent_id=run.agent_id
        )
        if batch is None or batch.id != selected.batch_id:
            raise ConcurrentChangeError(message="The selected suggestions were replaced")
        hunks = await authoring_repo.list_hunks(
            self.db, organization_id=run.organization_id, batch_id=batch.id
        )
        return selected, [
            h
            for h in hunks
            if selected.included_hunk_ids is None or h.id in selected.included_hunk_ids
        ]

    async def _conclude(
        self, ctx: AuthContext, agent_id: UUID, run: ImprovementRun, data: ImprovementFinish
    ) -> ImprovementFinished:
        if data.automatic_check:
            suites = await EvalSuiteService(self.db).list_for_agent(ctx, agent_id)
            if not suites.items:
                await EvalSuiteService(self.db).create(
                    ctx,
                    agent_id,
                    EvalSuiteCreate(
                        name="Improvement checks",
                        dataset_id=run.dataset_id,
                        on_publish=True,
                        max_run_usd=run.budget_usd,
                    ),
                )
        version = await self.registry.publish(ctx, agent_id) if data.publish else None
        self._allow(run, Status.PUBLISHED if version else Status.ACCEPTED)
        await improvement_repo.update_run(
            self.db,
            run=run,
            values={
                "status": Status.PUBLISHED.value if version else Status.ACCEPTED.value,
                "published_version_id": None if version is None else version.id,
                "published_version": None if version is None else version.version,
            },
        )
        await self._audit(run, "published" if version else "accepted", actor_user_id=ctx.subject_id)
        self._announce(run)
        return ImprovementFinished(
            session=await self._read(ctx, run),
            version_id=None if version is None else version.id,
            version=None if version is None else version.version,
        )

    async def _unmeasured_draft_edits(self, run: ImprovementRun) -> bool:
        """Whether the draft differed from its published base when the session started.

        Such edits are in both sides of every check, so they were never measured as a
        change, and publishing the accepted attempt releases them with it.
        """
        if run.base_version_id is None:
            return True
        base = await agent_repo.get_version(
            self.db, run.base_version_id, organization_id=run.organization_id
        )
        return base is None or spec_hash(AgentSpec.model_validate(base.spec)) != (
            run.base_draft_hash
        )

    @staticmethod
    def _allow(run: ImprovementRun, to: Status) -> None:
        """Refuse a move the session's state table does not hold; every status write passes here."""
        if not rules.can_move(Status(run.status), to):
            raise ConcurrentChangeError(
                message=f"This session is {run.status} and cannot become {to.value}",
                details={"status": run.status, "to": to.value},
            )

    @staticmethod
    def _acting_as(run: ImprovementRun) -> tuple[UUID | None, UUID | None]:
        """Who the session's own steps run as: whoever took its latest step, else its creator,
        with the credential they acted with."""
        if run.actor_user_id is not None:
            return run.actor_user_id, run.actor_api_key_id
        return run.created_by_user_id, run.created_by_api_key_id

    async def _require_may_continue(self, ctx: AuthContext, agent_id: UUID) -> None:
        """Refuse unless the caller may start a session on this agent, which is all that taking
        a session's next step, trying again, resuming, retrying or confirming a check asks
        of them."""
        await self.authoring._editable(ctx, agent_id)
        self.authoring._require_runs_view(ctx)

    async def _take_over(self, ctx: AuthContext, run: ImprovementRun) -> None:
        """Make whoever confirmed a paid step the one the session's later steps run as."""
        await improvement_repo.update_run(
            self.db,
            run=run,
            values={"actor_user_id": ctx.subject_id, "actor_api_key_id": ctx.api_key_id},
        )

    @staticmethod
    def _resumes(run: ImprovementRun) -> bool:
        """A stopped session continues the step it stopped in, not with another attempt."""
        return run.status == Status.STOPPED and (
            run.stop_reason == StopReason.PERMISSION
            or (
                run.stop_reason == StopReason.BUDGET
                and run.stage
                in {Stage.CLASSIFYING, Stage.DRAFTING, Stage.PROPOSING, Stage.EVALUATING}
            )
        )

    async def _try_again_blocked(
        self, ctx: AuthContext, run: ImprovementRun, rounds: Sequence[ImprovementIteration]
    ) -> TryAgainBlocked | None:
        """Why Try again would be refused, read without pricing anything: the questions a
        new attempt could be measured on, as the analysis counted them, then the evidence
        its proposal would read. Null when Try again is not offered or would go on."""
        current = next((item for item in rounds if item.number == run.iteration), None)
        if run.status not in {Status.READY, Status.STOPPED} or current is None:
            return None
        if self._resumes(run):
            return None
        if current.verdict is None or max(item.number for item in rounds) >= run.max_iterations:
            return None
        if any(
            item.number > current.number
            and item.batch_id is not None
            and item.authoring_request_id is None
            and not item.eval_run_ids
            for item in rounds
        ):
            return None
        first = next((item for item in rounds if item.number == 1), None)
        held = (first.verdict_detail or {}).get("next_holdout") if first else None
        if isinstance(held, int) and held < MIN_HOLDOUT_CASES:
            return TryAgainBlocked(reason="missing_holdout", needed=MIN_HOLDOUT_CASES - held)
        try:
            inputs = await self._current_inputs(ctx, run)
            *_, learning = await self._next_draw(
                ctx, inputs, run, max(item.number for item in rounds) + 1
            )
            pack = await self.authoring.evidence.for_improvement(
                ctx,
                run.id,
                excluded_message_ids=await self._knowledge_exclusions(ctx, run),
                train_case_ids=learning,
            )
        except AuthorizationError, ConcurrentChangeError, NotFoundError:
            # Without the session's questions, or with a session gone stale, the caller
            # meets the refusal on the click.
            return None
        return None if pack.runs else TryAgainBlocked(reason="nothing_to_learn")

    async def _may_continue(self, ctx: AuthContext, run: ImprovementRun) -> bool:
        agent = await agent_repo.get(self.db, run.agent_id, organization_id=run.organization_id)
        return (
            agent is not None
            and agent.status != AgentStatus.ARCHIVED.value
            and PrincipalService.holds(ctx, Perm.RUNS_VIEW)
            and await self.registry.may_edit(ctx, agent)
        )

    async def _may_see_variants(self, ctx: AuthContext, run: ImprovementRun) -> bool:
        """Whether the caller passes every gate of starting the session: a search's variants
        are written from its dataset's questions and reference answers."""
        if not await self._may_continue(ctx, run):
            return False
        try:
            await DatasetService(self.db).get(ctx, run.dataset_id, perm=Perm.DATASETS_RUN)
        except AuthorizationError, NotFoundError:
            return False
        return True

    async def retry(self, ctx: AuthContext, agent_id: UUID, run_id: UUID) -> ImprovementRead:
        """Retry a failed paid step only after a person's explicit request.

        The parent lock makes a repeated click idempotent. The old child remains
        in Activity; its cost counts toward the same budget and the new child
        is created in this transaction. No job retries a paid call implicitly.
        """
        await self._require_may_continue(ctx, agent_id)
        if await agent_repo.lock(self.db, agent_id, organization_id=ctx.organization_id) is None:
            raise NotFoundError(message="Agent not found")
        run = await self._row(ctx, agent_id, run_id, lock=True)
        if Status(run.status).active:
            return await self._read(ctx, run)
        if run.status != Status.FAILED or run.stage not in {
            Stage.PROPOSING,
            Stage.SEARCHING,
            Stage.EVALUATING,
        }:
            raise BadRequestError(
                message="Only a failed proposal, search or test step can be retried"
            )
        iteration = await improvement_repo.get_iteration(
            self.db, organization_id=ctx.organization_id, run_id=run.id, number=run.iteration
        )
        assert iteration is not None
        # A refusal rolls this transaction back, including this temporary status.
        self._allow(run, Status.RUNNING)
        await improvement_repo.update_run(
            self.db,
            run=run,
            values={
                "status": Status.RUNNING.value,
                "error": None,
                "error_code": None,
                "error_params": None,
                "stop_reason": None,
                "finished_at": None,
                "actor_user_id": ctx.subject_id,
                "actor_api_key_id": ctx.api_key_id,
            },
        )
        await self.ensure_current(ctx, run.id)
        if run.stage == Stage.PROPOSING:
            await improvement_repo.update_iteration(
                self.db, iteration=iteration, values={"authoring_request_id": None}
            )
            await self._step(
                ctx,
                await self._inputs(
                    ctx,
                    agent_id,
                    ImprovementTarget(
                        dataset_id=run.dataset_id if run.suite_id is None else None,
                        suite_id=run.suite_id,
                    ),
                ),
                run,
                iteration,
            )
        elif run.stage == Stage.EVALUATING:
            inputs = await self._inputs(
                ctx,
                agent_id,
                ImprovementTarget(
                    dataset_id=run.dataset_id if run.suite_id is None else None,
                    suite_id=run.suite_id,
                ),
            )
            await self._evaluate(ctx, inputs, run, iteration, force_new=True)
        await self._audit(run, "retried", actor_user_id=ctx.subject_id)
        if Status(run.status).active:
            await self._move(run, rules.Transition(Status.RUNNING, Stage(run.stage)))
        return await self._read(ctx, run)

    async def _assert_idle(self, run: ImprovementRun, rounds: list[ImprovementIteration]) -> None:
        if await improvement_repo.has_active_check(
            self.db, run.id, organization_id=run.organization_id
        ):
            raise ConcurrentChangeError(message="Wait for the current checks to finish")
        for iteration in rounds:
            if iteration.authoring_request_id:
                request = await authoring_repo.get_request(
                    self.db, iteration.authoring_request_id, organization_id=run.organization_id
                )
                if request is not None and request.status in {"queued", "running"}:
                    raise ConcurrentChangeError(message="Wait for the current proposal to finish")
            for job_id in (iteration.classify_job_id, iteration.draft_job_id):
                job = await background_job_repo.get(self.db, job_id) if job_id else None
                if job and job.organization_id != run.organization_id:
                    raise NotFoundError(message="Knowledge step not found")
                if job and job.status in {"queued", "running"}:
                    raise ConcurrentChangeError(
                        message="Wait for the current knowledge step to finish"
                    )

    async def _continuation_plan(
        self, ctx: AuthContext, agent_id: UUID, run_id: UUID, data: ImprovementContinue
    ) -> ContinuationPlan:
        await self._require_may_continue(ctx, agent_id)
        run = await self._row(ctx, agent_id, run_id, lock=True)
        if run.status not in {Status.WAITING, Status.READY, Status.STOPPED, Status.FAILED}:
            raise BadRequestError(message="This session cannot be continued")
        inputs = await self._current_inputs(ctx, run)
        rounds = await improvement_repo.list_iterations(
            self.db, organization_id=ctx.organization_id, run_id=run.id
        )
        current = next((item for item in rounds if item.number == run.iteration), None)
        if current is None:
            raise NotFoundError(message="The current improvement round is no longer available")
        await self._assert_idle(run, rounds)
        mode: Literal["next_step", "next_round", "resume", "retry"]
        number = current.number
        measurable: set[UUID] = set()
        learning = current.train_case_ids
        if run.status == Status.WAITING:
            mode = "next_step"
        elif self._resumes(run):
            mode = "resume"
        elif run.status == Status.FAILED and run.stage in {
            Stage.PROPOSING,
            Stage.SEARCHING,
            Stage.EVALUATING,
        }:
            mode = "retry"
        elif current.verdict is not None and run.status in {Status.READY, Status.STOPPED}:
            deferred = next(
                (
                    item
                    for item in rounds
                    if item.number > current.number
                    and item.batch_id is not None
                    and item.authoring_request_id is None
                    and not item.eval_run_ids
                ),
                None,
            )
            number = deferred.number if deferred else max(item.number for item in rounds) + 1
            if number > run.max_iterations:
                raise BadRequestError(message="The session reached its attempt limit")
            mode = "next_round"
            if deferred is None:
                measurable, share, cases, learning = await self._next_draw(ctx, inputs, run, number)
                held = min(holdout_count(len(cases), share), len(measurable & set(cases)))
                if held < MIN_HOLDOUT_CASES:
                    raise BadRequestError(
                        message=f"Another attempt could be checked on only {held} test questions, "
                        f"fewer than the {MIN_HOLDOUT_CASES} a result needs. The session's questions "
                        "are fixed when it starts: end it, add test questions and start a new one.",
                        details={"missing_holdout": MIN_HOLDOUT_CASES - held},
                    )
        else:
            raise BadRequestError(
                message="This step needs a new session or a review decision before it can continue"
            )
        stage = self._continued_stage(run, mode)
        if (
            mode == "next_step"
            and stage == Stage.EVALUATING
            and any(
                item.number != current.number
                and item.eval_run_ids
                and item.candidate_spec_hash == current.candidate_spec_hash
                for item in rounds
            )
        ):
            raise BadRequestError(
                message="An earlier attempt already checked exactly these changes; choose others"
            )
        total, expected, step_affordable = await self._step_price(
            ctx, inputs, run, current, stage, learning=learning
        )
        spent = await improvement_repo.spent(self.db, run.id, organization_id=ctx.organization_id)
        org_left = await self.evals._org_left(ctx)
        fingerprint = hashlib.sha256(
            json.dumps(
                {
                    "run": str(run.id),
                    "base": run.base_draft_hash,
                    "dataset_version": run.dataset_version,
                    "number": number,
                    "mode": mode,
                    "stage": run.stage,
                    "budget": str(data.budget_usd.quantize(Decimal("0.000001"))),
                    "rounds": [
                        (
                            item.number,
                            item.candidate_spec_hash,
                            item.verdict,
                            item.verdict_detail,
                            [str(check_id) for check_id in item.eval_run_ids],
                        )
                        for item in rounds
                    ],
                },
                sort_keys=True,
            ).encode()
        ).hexdigest()
        return ContinuationPlan(
            run,
            current,
            inputs,
            measurable,
            ContinuationEstimate(
                mode=mode,
                number=number,
                total_usd=total,
                expected_usd=expected,
                budget_usd=data.budget_usd,
                candidate_hash=fingerprint,
                affordable=step_affordable
                and spent + total <= data.budget_usd
                and (org_left is None or total <= org_left),
            ),
        )

    @staticmethod
    def _continued_stage(run: ImprovementRun, mode: str) -> Stage | None:
        """The step a continuation starts: what follows a stop, a new attempt's proposal,
        or the step that stopped or failed again."""
        proposing = Stage.SEARCHING if run.mode == ImprovementMode.SEARCH else Stage.PROPOSING
        if mode == "next_round":
            return proposing
        if mode == "next_step":
            return Stage.EVALUATING if run.stage == Stage.FILTERING else proposing
        return None if run.stage is None else Stage(run.stage)

    async def _step_price(
        self,
        ctx: AuthContext,
        inputs: Inputs,
        run: ImprovementRun,
        iteration: ImprovementIteration,
        stage: Stage | None,
        *,
        learning: Sequence[UUID] | None = None,
    ) -> tuple[Decimal, Decimal, bool]:
        """The most the paid step a continuation starts may cost, what it most likely costs,
        and whether its own budgets allow it.

        Only that step: every later paid step waits for a person again. A check may cost
        up to the one repeat an inconclusive result gets, as the check itself would start
        it, and asking again every held-out answer; it most likely costs one check asking
        again the share of them a check usually does.
        """
        if stage == Stage.PROPOSING:
            proposal = await self.authoring.estimate_agent(
                ctx,
                run.agent_id,
                AuthoringStart(
                    window_days=run.window_days,
                    improver_agent_id=run.improver_agent_id,
                    helper_settings=DatasetHelper.model_validate(run.helper_settings or {}),
                ),
                improvement_run_id=run.id,
                excluded_message_ids=await self._knowledge_exclusions(ctx, run),
                train_case_ids=learning,
            )
            if proposal.reason is not None:
                raise BadRequestError(
                    message="Another attempt has nothing to learn from: no answer this session "
                    "reads still fails. Review the result, or end the session and start a new one.",
                    details={"reason": proposal.reason},
                )
            return proposal.estimate_usd, proposal.estimate_usd, proposal.affordable
        if stage == Stage.EVALUATING:
            if iteration.batch_id is None:
                raise NotFoundError(message="The candidate is no longer available")
            projected, _ = await self._candidate(inputs.agent, run, iteration)
            batch = await authoring_repo.get_batch(
                self.db, iteration.batch_id, organization_id=run.organization_id
            )
            if batch is None:
                raise NotFoundError(message="The candidate is no longer available")
            skills = await self.authoring.projected_skills(
                ctx, batch.id, hunk_ids=iteration.included_hunk_ids
            )
            if spec_hash(projected, skills) != iteration.candidate_spec_hash:
                raise ConcurrentChangeError(
                    message="The pending suggestions changed; restore them or start a new session before continuing"
                )
            check = await self.evals.estimate(
                ctx,
                run.agent_id,
                self._eval_request(inputs, run),
                candidate_spec=projected,
                candidate_skills=skills,
                baseline_spec=AgentSpec.model_validate(inputs.agent.draft_spec),
                scoring=DatasetScoring.model_validate(run.pinned_scoring),
                exclude_conversations=batch.evidence_conversation_ids,
                judge_version_id=run.judge_version_id,
                judge_pinned=True,
                proposal_check=await self._check_record(
                    ctx, run, iteration, batch, max(1, len(iteration.included_hunk_ids or []))
                ),
            )
            measured = check.proposal_check.measurement if check.proposal_check else None
            assert measured is not None, "an attempt's check is always measured"
            if measured.gradable_holdout < measured.minimum_holdout:
                missing = measured.minimum_holdout - measured.gradable_holdout
                raise BadRequestError(
                    message=f"Add {missing} more test questions to measure this attempt",
                    details={"missing_holdout": missing},
                )
            completed = await improvement_repo.completed_checks(
                self.db, iteration.eval_run_ids, organization_id=ctx.organization_id
            )
            repeats = max(0, rules.INCONCLUSIVE_RERUNS - completed)
            return (
                (check.total_usd + check.rerun_ceiling_usd) * (1 + repeats),
                check.expected_usd,
                check.affordable,
            )
        if stage == Stage.CLASSIFYING:
            sources = await self._knowledge_sources(ctx, inputs.agent, run.id)
            price = await KnowledgeGapService(self.db).improvement_estimate(
                ctx,
                sources.knowledge_base_ids,
                sources.message_ids,
                source_run_ids=sources.source_run_ids,
                eval_run_ids=sources.eval_run_ids,
            )
            return price, price, True
        if stage == Stage.SEARCHING:
            # The search spends up to its own budget and stops there; its winner's
            # check is priced when a person takes it after Changes.
            budget = Decimal(self._search_settings(iteration)["budget_usd"])
            return budget, budget, True
        return Decimal(0), Decimal(0), True

    @staticmethod
    def _search_settings(iteration: ImprovementIteration) -> SearchSettings:
        """The search settings an attempt of a search session runs with."""
        assert iteration.search is not None, "every attempt of a search session has settings"
        return iteration.search["settings"]

    async def estimate_continuation(
        self, ctx: AuthContext, agent_id: UUID, run_id: UUID, data: ImprovementContinue
    ) -> ContinuationEstimate:
        """Quote a complete next round or a resumed step without changing the session."""
        return (await self._continuation_plan(ctx, agent_id, run_id, data)).quote

    async def continue_run(
        self, ctx: AuthContext, agent_id: UUID, run_id: UUID, data: ContinuationConsent
    ) -> ImprovementRead:
        """Continue only on fresh consent, preserving source pins, history and hard limits.

        Whoever continues takes the session over: its following steps run as them.
        """
        await self._require_may_continue(ctx, agent_id)
        if await agent_repo.lock(self.db, agent_id, organization_id=ctx.organization_id) is None:
            raise NotFoundError(message="Agent not found")
        existing = await self._row(ctx, agent_id, run_id, lock=True)
        if Status(existing.status).active:
            return await self._read(ctx, existing)
        terms = await MonetaryService(self.db).terms(
            ctx.organization_id,
            values={"budget_usd": data.budget_usd}
            if data.budget_usd != existing.budget_usd or data.monetary_inputs
            else {},
            inputs=data.monetary_inputs,
            previous=existing.monetary_terms,
        )
        plan = await self._continuation_plan(ctx, agent_id, run_id, data)
        run, iteration, quote = plan.session, plan.iteration, plan.quote
        if data.candidate_hash != quote.candidate_hash or data.estimate_usd != quote.total_usd:
            raise ConcurrentChangeError(
                message="The continuation estimate or inputs changed; review them again"
            )
        if not quote.affordable:
            raise PaymentRequiredError(
                message="The full continuation estimate exceeds the spending limit or available budget"
            )
        if data.note is not None and quote.mode != "next_round":
            raise refused_field("note", "A note goes only with Try again")
        if data.note is not None and quotes_a_question(
            data.note,
            await self._questions_of(
                ctx, run, await self._kept_aside(run, quote.number, plan.measurable)
            ),
        ):
            raise refused_field("note", "The note quotes a question this attempt is measured on")
        stage = self._continued_stage(run, quote.mode)
        if quote.mode == "next_round":
            following = await improvement_repo.get_iteration(
                self.db, organization_id=ctx.organization_id, run_id=run.id, number=quote.number
            )
            if following is None:
                following = await improvement_repo.create_iteration(
                    self.db, organization_id=ctx.organization_id, run_id=run.id, number=quote.number
                )
                await self._draw_split(run, following, plan.measurable)
                if run.mode == ImprovementMode.SEARCH:
                    await improvement_repo.update_iteration(
                        self.db,
                        iteration=following,
                        values={"search": {"settings": self._search_settings(iteration)}},
                    )
            await improvement_repo.update_iteration(
                self.db, iteration=following, values={"note": data.note}
            )
        elif stage == Stage.PROPOSING:
            await improvement_repo.update_iteration(
                self.db, iteration=iteration, values={"authoring_request_id": None}
            )
        elif stage in {Stage.CLASSIFYING, Stage.DRAFTING}:
            await improvement_repo.update_iteration(
                self.db,
                iteration=iteration,
                values={"classify_job_id" if stage == Stage.CLASSIFYING else "draft_job_id": None},
            )
        await set_monetary_terms(self.db, run, terms=terms, fields=frozenset({"budget_usd"}))
        await improvement_repo.update_run(
            self.db,
            run=run,
            values={
                "iteration": quote.number,
                "budget_usd": data.budget_usd,
                "error": None,
                "error_code": None,
                "error_params": None,
                "actor_user_id": ctx.subject_id,
                "actor_api_key_id": ctx.api_key_id,
            },
        )
        await self._audit(
            run,
            "next_step_taken" if quote.mode == "next_step" else "continuation_confirmed",
            actor_user_id=ctx.subject_id,
            step_estimate_usd=quote.total_usd,
            quote_hash=quote.candidate_hash,
        )
        await self._move(run, rules.Transition(Status.RUNNING, stage))
        if stage == Stage.EVALUATING:
            await self._evaluate(ctx, plan.inputs, run, iteration, force_new=True)
        return await self._read(ctx, run)

    async def choose_changes(
        self, ctx: AuthContext, agent_id: UUID, run_id: UUID, data: ImprovementSelection
    ) -> ImprovementRead:
        """Choose which of the attempt's changes its check measures, while the session waits
        at Changes. Free: the check is priced and started by the next step."""
        await self._require_may_continue(ctx, agent_id)
        run = await self._row(ctx, agent_id, run_id, lock=True)
        if run.status != Status.WAITING or run.stage != Stage.FILTERING:
            raise BadRequestError(
                message="Changes are chosen only while the session waits for its check"
            )
        inputs = await self._current_inputs(ctx, run)
        iteration = await improvement_repo.get_iteration(
            self.db, organization_id=ctx.organization_id, run_id=run.id, number=run.iteration
        )
        assert iteration is not None and iteration.batch_id is not None
        hunks = await authoring_repo.list_hunks(
            self.db, organization_id=ctx.organization_id, batch_id=iteration.batch_id
        )
        pending = {h.id for h in hunks if h.status == HunkStatus.PENDING.value}
        if not set(data.hunk_ids) <= pending:
            raise refused_field("hunk_ids", "Choose among this attempt's pending changes")
        projected, _ = await self._candidate(inputs.agent, run, iteration, hunk_ids=data.hunk_ids)
        skills = await self.authoring.projected_skills(
            ctx, iteration.batch_id, hunk_ids=data.hunk_ids
        )
        await improvement_repo.update_iteration(
            self.db,
            iteration=iteration,
            values={
                "included_hunk_ids": data.hunk_ids,
                "candidate_spec_hash": spec_hash(projected, skills),
            },
        )
        await self._audit(run, "changes_chosen", actor_user_id=ctx.subject_id)
        self._announce(run)
        return await self._read(ctx, run)

    async def edit_change(
        self, ctx: AuthContext, agent_id: UUID, run_id: UUID, hunk_id: UUID, data: ChangeEdit
    ) -> HunkRead:
        """Reword one of the attempt's proposed instructions while the session waits at
        Changes. The check measures the edit, and Accept writes it."""
        await self._require_may_continue(ctx, agent_id)
        run = await self._row(ctx, agent_id, run_id, lock=True)
        if run.status != Status.WAITING or run.stage != Stage.FILTERING:
            raise BadRequestError(
                message="Changes are edited only while the session waits for its check"
            )
        inputs = await self._current_inputs(ctx, run)
        iteration = await improvement_repo.get_iteration(
            self.db, organization_id=ctx.organization_id, run_id=run.id, number=run.iteration
        )
        assert iteration is not None and iteration.batch_id is not None
        hunk = await authoring_repo.get_hunk(self.db, hunk_id, organization_id=ctx.organization_id)
        if (
            hunk is None
            or hunk.batch_id != iteration.batch_id
            or hunk.status != HunkStatus.PENDING.value
        ):
            raise NotFoundError(message="Change not found", details={"hunk_id": hunk_id})
        if hunk.kind != HunkKind.INSTRUCTIONS.value:
            raise refused_field("edited_text", "Only a change to the instructions has text to edit")
        hunk.edited_text = None if data.edited_text == hunk.new_text else data.edited_text
        await self.db.flush()
        projected, _ = await self._candidate(inputs.agent, run, iteration)
        skills = await self.authoring.projected_skills(
            ctx, iteration.batch_id, hunk_ids=iteration.included_hunk_ids
        )
        await improvement_repo.update_iteration(
            self.db,
            iteration=iteration,
            values={"candidate_spec_hash": spec_hash(projected, skills)},
        )
        await self._audit(run, "change_edited", actor_user_id=ctx.subject_id)
        self._announce(run)
        [read] = await self.authoring.changes_of(ctx, inputs.agent, iteration.batch_id, [hunk.id])
        return read

    async def discard(
        self, ctx: AuthContext, agent_id: UUID, run_id: UUID, data: ImprovementDiscard
    ) -> ImprovementRead:
        """Dismiss only this session's pending suggestions; never undo an applied change."""
        await self.authoring._editable(ctx, agent_id)
        self.authoring._require_runs_view(ctx)
        if await agent_repo.lock(self.db, agent_id, organization_id=ctx.organization_id) is None:
            raise NotFoundError(message="Agent not found")
        run = await self._row(ctx, agent_id, run_id, lock=True, settled=Status.REJECTED)
        if ctx.user_id != run.created_by_user_id and not PrincipalService.holds(
            ctx, Perm.ORG_SETTINGS
        ):
            raise AuthorizationError(
                message="Only the creator or an organization administrator can discard this session"
            )
        if run.status == Status.REJECTED:
            return await self._read(ctx, run)
        if Status(run.status).active:
            raise BadRequestError(message="Stop running work first")
        rounds = await improvement_repo.list_iterations(
            self.db, organization_id=ctx.organization_id, run_id=run.id
        )
        await self._assert_idle(run, rounds)
        if await authoring_repo.improvement_has_applied_changes(
            self.db, organization_id=ctx.organization_id, run_id=run.id
        ):
            raise BadRequestError(
                message="Some suggestions were already applied; use the agent's undo or version history"
            )
        await authoring_repo.dismiss_improvement_batches(
            self.db, organization_id=ctx.organization_id, run_id=run.id
        )
        await self._audit(run, "discarded", actor_user_id=ctx.subject_id)
        await self._move(
            run,
            rules.Transition(Status.REJECTED, Stage(run.stage) if run.stage else None),
            actor_user_id=ctx.subject_id,
        )
        return await self._read(ctx, run)

    async def _stop_children(self, run: ImprovementRun) -> None:
        from app.db.models.eval_run import EvalRunStatus
        from app.repositories import eval_run_repo

        for child_id in await improvement_repo.knowledge_checks(
            self.db, run.id, organization_id=run.organization_id
        ):
            await eval_run_repo.cancel_live(
                self.db, child_id, organization_id=run.organization_id, now=datetime.now(UTC)
            )
        iterations = await improvement_repo.list_iterations(
            self.db, organization_id=run.organization_id, run_id=run.id
        )
        for iteration in iterations:
            for job_id in (iteration.classify_job_id, iteration.draft_job_id):
                if job_id is not None:
                    await background_job_repo.cancel_queued(self.db, job_id)
            if iteration.authoring_request_id is not None:
                request = await authoring_repo.get_request(
                    self.db, iteration.authoring_request_id, organization_id=run.organization_id
                )
                if request is not None and request.status in {"queued", "running"}:
                    await authoring_repo.update_request(
                        self.db,
                        request=request,
                        values={
                            "status": AuthoringStatus.FAILED.value,
                            "error": "The improvement session stopped.",
                            "error_code": "session_stopped",
                            "finished_at": datetime.now(UTC),
                        },
                    )
            for child_id in [
                *iteration.eval_run_ids,
                *(UUID(value) for value in iteration.attribution_eval_run_ids.values()),
            ]:
                child = await eval_run_repo.get(
                    self.db, child_id, organization_id=run.organization_id
                )
                if child is not None and not EvalRunStatus(child.status).terminal:
                    await eval_run_repo.cancel_live(
                        self.db,
                        child.id,
                        organization_id=run.organization_id,
                        now=datetime.now(UTC),
                    )

    async def wake(
        self, run_id: UUID, *, organization_id: UUID, after: timedelta | None = None
    ) -> None:
        """Advance a session as soon as a step it waits on has ended, not at the next sweep.

        Called in the transaction that ends the step, so the advance runs on what it
        wrote. A step whose end the queue records only after it returns - a knowledge
        job's - passes `after`, so the advance reads that end rather than racing it.
        """
        run = await improvement_repo.get_run(self.db, run_id, organization_id=organization_id)
        if run is not None and Status(run.status).active:
            await self._queue(run, run_after=None if after is None else datetime.now(UTC) + after)

    async def _queue(self, run: ImprovementRun, *, run_after: datetime | None = None) -> None:
        # State is part of dedupe: the current job may enqueue its successor.
        children = await improvement_repo.get_iteration(
            self.db, organization_id=run.organization_id, run_id=run.id, number=run.iteration
        )
        marker = (
            "" if children is None else f"{children.authoring_request_id}:{children.eval_run_ids}"
        )
        await enqueue(
            self.db,
            ADVANCE_IMPROVEMENT,
            AdvanceImprovement(run_id=run.id, organization_id=run.organization_id),
            organization_id=run.organization_id,
            concurrency_key=f"improvement:{run.agent_id}",
            dedupe_key=f"{run.id}:{run.status}:{run.stage}:{run.iteration}:{marker}",
            dedupe_active=True,
            run_after=run_after,
        )

    async def sweep(self) -> int:
        after = None
        count = 0
        while rows := await improvement_repo.list_active(self.db, after=after):
            for run_id, org_id in rows:
                run = await improvement_repo.get_run(self.db, run_id, organization_id=org_id)
                if run is not None:
                    await self._queue(run)
                    count += 1
            after = rows[-1][0]
        after = None
        while rows := await improvement_repo.list_deciding(self.db, after=after):
            for run_id, org_id in rows:
                run = await improvement_repo.get_run(self.db, run_id, organization_id=org_id)
                if run is not None:
                    await self._queue(run)
                    count += 1
            after = rows[-1][0]
        after = None
        while rows := await improvement_repo.list_resting(self.db, after=after):
            for run_id, org_id in rows:
                await self._end_if_left(run_id, org_id)
            after = rows[-1][0]
        return count

    async def _end_if_left(self, run_id: UUID, organization_id: UUID) -> None:
        """End a session waiting for a person once nobody took it further for a week, or at
        once when its agent or test set changed under it.

        A ready session's draft moves while its candidate is decided in the Builder, so
        only the week ends one; and a session whose person lost access is left for
        whoever acts next to be told.
        """
        run = await improvement_repo.get_run(
            self.db, run_id, organization_id=organization_id, lock=True
        )
        if run is None or Status(run.status).active or not Status(run.status).open:
            return
        stage = Stage(run.stage) if run.stage else None
        if rules.expired(run.stage_started_at or run.created_at, now=datetime.now(UTC)):
            await self._move(run, rules.Transition(Status.STALE, stage, StopReason.EXPIRED))
            return
        if run.status == Status.READY:
            return
        user_id, api_key_id = self._acting_as(run)
        try:
            ctx = await PrincipalService(self.db).for_job(
                organization_id=organization_id, user_id=user_id, api_key_id=api_key_id
            )
            if ctx is None:
                return
            current = await self._inputs(
                ctx,
                run.agent_id,
                ImprovementTarget(
                    dataset_id=run.dataset_id if run.suite_id is None else None,
                    suite_id=run.suite_id,
                ),
            )
        except AuthenticationError, AuthorizationError:
            return
        except NotFoundError:
            # Hidden from whoever it runs as is not gone: they are told when they act.
            agent = await agent_repo.get(self.db, run.agent_id, organization_id=organization_id)
            dataset = await dataset_repo.get(
                self.db, run.dataset_id, organization_id=organization_id
            )
            if agent is not None and dataset is not None:
                return
            current = None
        except BadRequestError:
            current = None
        pins = rules.Pins(
            run.base_draft_hash,
            run.base_version_id,
            run.scoring_hash,
            run.dataset_id,
            run.suite_id,
            run.suite_hash,
        )
        if current is None or rules.stale(pins, current.pins, archived=False):
            await self._move(run, rules.Transition(Status.STALE, stage, StopReason.STALE))

    async def _settle_decisions(self, run: ImprovementRun) -> None:
        """Observe human decisions without acquiring an agent lock after the parent lock.

        A session kept as a draft moves only when a person decides again: a publish of
        what it measured, an undo that puts a change back in front of them - while no
        other session is open on the agent - or dismissing every change it kept.
        """
        rounds = await improvement_repo.list_iterations(
            self.db, organization_id=run.organization_id, run_id=run.id
        )
        selected = next((item for item in rounds if item.id == run.best_iteration_id), None)
        if selected is None or selected.batch_id is None:
            return
        published: dict[str, UUID | int] = {}
        batch = await authoring_repo.get_batch(
            self.db, selected.batch_id, organization_id=run.organization_id
        )
        if batch is not None and batch.status == BatchStatus.SUPERSEDED:
            current = await authoring_repo.get_open_batch(
                self.db, organization_id=run.organization_id, agent_id=run.agent_id
            )
            # Exposing another of its own rounds is not a person's decision.
            if current is not None and current.improvement_run_id == run.id:
                return
        kept = run.status == Status.ACCEPTED
        if batch is None or (batch.status == BatchStatus.SUPERSEDED and not kept):
            status = Status.REJECTED
        else:
            hunks = await authoring_repo.list_hunks(
                self.db, organization_id=run.organization_id, batch_id=batch.id
            )
            hunks = [
                h
                for h in hunks
                if selected.included_hunk_ids is None or h.id in selected.included_hunk_ids
            ]
            accepted = any(h.status == HunkStatus.ACCEPTED for h in hunks)
            pending = any(h.status == HunkStatus.PENDING for h in hunks)
            if batch.status == BatchStatus.SUPERSEDED:
                # A kept draft's changes stay in the draft whatever replaced its batch:
                # only a publish of what it measured, or a draft put back to the
                # published version, still moves it.
                published = await self._measured_version(run, selected, hunks)
                if published:
                    status = Status.PUBLISHED
                elif await self._draft_is_published(run):
                    status = Status.REJECTED
                else:
                    return
            elif batch.status == BatchStatus.PUBLISHED:
                status = Status.PUBLISHED if accepted else Status.REJECTED
                if accepted:
                    published = await self._measured_version(run, selected, hunks)
            elif pending:
                status = Status.READY
            else:
                status = Status.ACCEPTED if accepted else Status.REJECTED
        if (
            kept
            and status == Status.READY
            and await improvement_repo.get_open(
                self.db, organization_id=run.organization_id, agent_id=run.agent_id
            )
        ):
            return
        if run.status != status:
            self._allow(run, status)
            await improvement_repo.update_run(
                self.db, run=run, values={"status": status.value, **published}
            )
            await self._audit(run, status.value)
            self._announce(run)
            await self._notify_end(run, end=datetime.now(UTC).isoformat())

    async def _measured_version(
        self,
        run: ImprovementRun,
        selected: ImprovementIteration,
        hunks: list[SpecProposalHunk],
    ) -> dict[str, UUID | int]:
        """The newest version published since the session started that is the candidate it
        measured, or nothing when none is.

        A sweep may come after more than one publish, so every version newer than the
        session's base is looked at, newest first.
        """
        for version in await agent_repo.list_versions_after(
            self.db,
            agent_id=run.agent_id,
            organization_id=run.organization_id,
            version_id=run.base_version_id,
        ):
            spec, skills = authoring_hunks.as_measured(
                AgentSpec.model_validate(version.spec), hunks
            )
            if spec_hash(spec, skills) == selected.candidate_spec_hash:
                return {"published_version_id": version.id, "published_version": version.version}
        return {}

    async def _draft_is_published(self, run: ImprovementRun) -> bool:
        """Whether the draft is the session's base version again, as discarding it leaves it.

        Only while nothing was published since the base: a later publish that took the
        kept changes with other edits also leaves the draft equal to its version.
        """
        agent = await agent_repo.get(self.db, run.agent_id, organization_id=run.organization_id)
        version = await agent_repo.newest_version(
            self.db, agent_id=run.agent_id, organization_id=run.organization_id
        )
        return (
            agent is not None
            and version is not None
            and version.id == run.base_version_id
            and AgentSpec.model_validate(agent.draft_spec) == AgentSpec.model_validate(version.spec)
        )

    async def _audit(
        self,
        run: ImprovementRun,
        action: str,
        *,
        actor_user_id: UUID | None = None,
        step_estimate_usd: Decimal | None = None,
        quote_hash: str | None = None,
        decided: dict[str, str] | None = None,
    ) -> None:
        """Record a step on the session's timeline.

        `actor_user_id` names a person who acted; the session's own steps name
        none and are recorded under the person they run as. `decided` is what they
        decided.
        """
        await record_audit(
            self.db,
            actor_user_id=actor_user_id or self._acting_as(run)[0],
            organization_id=run.organization_id,
            action=f"improvement.{action}",
            target_type="improvement",
            target_id=str(run.id),
            details={
                "stage": run.stage,
                "status": run.status,
                "reason": run.stop_reason,
                "iteration": run.iteration,
                "spent_usd": str(run.spent_usd),
                "budget_usd": str(run.budget_usd),
                "estimate_usd": str(run.estimate_usd),
                "dataset_id": str(run.dataset_id),
                "dataset_version": run.dataset_version,
                "max_iterations": run.max_iterations,
                **(
                    {"step_estimate_usd": str(step_estimate_usd)}
                    if step_estimate_usd is not None
                    else {}
                ),
                **({"quote_hash": quote_hash} if quote_hash is not None else {}),
                **({"actor": str(actor_user_id)} if actor_user_id is not None else {}),
                **(decided or {}),
            },
        )

    async def _move(
        self,
        run: ImprovementRun,
        transition: rules.Transition,
        *,
        actor_user_id: UUID | None = None,
    ) -> None:
        self._allow(run, transition.status)
        now = datetime.now(UTC)
        await improvement_repo.update_run(
            self.db,
            run=run,
            values={
                "status": transition.status.value,
                "stage": None if transition.stage is None else transition.stage.value,
                "stop_reason": None
                if transition.stop_reason is None
                else transition.stop_reason.value,
                "heartbeat_at": now,
                "stage_started_at": now,
                "finished_at": None
                if transition.status.active or transition.status is Status.WAITING
                else now,
                "spent_usd": await improvement_repo.spent(
                    self.db, run.id, organization_id=run.organization_id
                ),
            },
        )
        await self._audit(
            run,
            "stage_changed" if transition.status.active else transition.status.value,
            actor_user_id=actor_user_id,
        )
        self._announce(run)
        if transition.status.active:
            await self._queue(run)
        elif actor_user_id is None or actor_user_id != self._acting_as(run)[0]:
            await self._notify_end(run, end=now.isoformat())

    def _announce(self, run: ImprovementRun) -> None:
        """Tell open pages of the agent that this session changed, once the change commits."""
        spawn_after_commit(
            self.db,
            change_feed.publish(
                ChangeEvent(
                    organization_id=run.organization_id,
                    resource="improvement",
                    id=run.agent_id,
                    action="updated",
                    surface="system",
                    actor_user_id=None,
                    actor_name=None,
                )
            ),
            name=f"improvement-moved:{run.id}",
        )

    async def _notify_end(
        self, run: ImprovementRun, *, end: str, reason: str | None = None
    ) -> None:
        agent = await agent_repo.get(self.db, run.agent_id, organization_id=run.organization_id)
        user_id, _ = self._acting_as(run)
        if agent is None or user_id is None:
            return
        current = await improvement_repo.get_iteration(
            self.db, organization_id=run.organization_id, run_id=run.id, number=run.iteration
        )
        described = current
        if run.status in _DECIDING_ON_BEST and run.best_iteration_id is not None:
            rounds = await improvement_repo.list_iterations(
                self.db, organization_id=run.organization_id, run_id=run.id
            )
            described = next((item for item in rounds if item.id == run.best_iteration_id), current)
        criteria = [] if described is None else (described.verdict_detail or {}).get("criteria", [])
        sources = None
        if criteria:
            parsed = [VerdictCriterion.model_validate(item) for item in criteria]
            ids = {item.skill_id for item in parsed if item.skill_id is not None}
            reader = await PrincipalService(self.db).for_member(
                organization_id=run.organization_id, user_id=user_id
            )
            owners = None if reader is None else await self._criterion_access(reader, run, ids)
            if owners is None or any(
                (item.skill is not None or item.skill_id is not None)
                and (item.skill_id is None or item.skill_id not in owners)
                for item in parsed
            ):
                criteria = []
            else:
                sources = CriterionSources(dataset_id=run.dataset_id, skill_ids=sorted(ids))
        await NotificationService(self.db).improvement_finished(
            agent=agent,
            run_id=run.id,
            user_id=user_id,
            status=run.status,
            reason=reason or (run.stage if run.status == Status.WAITING else run.stop_reason),
            end=end,
            next_step_blocked=blocked_next_step(run, current),
            verdict=None if described is None else described.verdict,
            criteria=criteria,
            criterion_sources=sources,
        )

    async def check_finished(self, check: EvalRun) -> None:
        """One of a session's eval runs ended: advance the session at once, and tell its
        requester when it was a knowledge or attribution check of a finished session."""
        session_id = (check.proposal_check or {}).get("improvement_run_id")
        assert session_id is not None, "only a session's own check reports here"
        run = await improvement_repo.get_run(
            self.db, UUID(session_id), organization_id=check.organization_id
        )
        if run is None:
            return
        if Status(run.status).active:
            await self._queue(run)
            return
        if (check.proposal_check or {}).get("knowledge") is not None:
            kind = "knowledge_check"
        elif any(
            str(check.id) in map(str, item.attribution_eval_run_ids.values())
            for item in await improvement_repo.list_iterations(
                self.db, organization_id=run.organization_id, run_id=run.id
            )
        ):
            kind = "attribution_check"
        else:
            return
        await self._notify_end(run, end=f"{kind}:{check.id}", reason=kind)

    async def ensure_current(
        self, ctx: AuthContext, run_id: UUID, *, allow_finished: bool = False
    ) -> None:
        """Recheck a queued paid child's authority and pins just before it starts.

        `allow_finished` also admits a session between steps or after them, a
        failed one included: retrying its step reads the same sources again.
        """
        run = await improvement_repo.get_run(self.db, run_id, organization_id=ctx.organization_id)
        if run is None or not (
            Status(run.status).active
            or (
                allow_finished
                and run.status in {Status.WAITING, Status.READY, Status.STOPPED, Status.FAILED}
            )
        ):
            raise BadRequestError(
                message="The improvement session stopped", details={"reason": "stopped"}
            )
        await self._current_inputs(ctx, run)

    async def _current_inputs(self, ctx: AuthContext, run: ImprovementRun) -> Inputs:
        organization = await organization_repo.get_by_id(self.db, ctx.organization_id)
        if organization is None:
            raise AuthorizationError(message="Organization is no longer available")
        inputs = await self._inputs(
            ctx,
            run.agent_id,
            ImprovementTarget(
                dataset_id=run.dataset_id if run.suite_id is None else None, suite_id=run.suite_id
            ),
        )
        pinned = rules.Pins(
            run.base_draft_hash,
            run.base_version_id,
            run.scoring_hash,
            run.dataset_id,
            run.suite_id,
            run.suite_hash,
        )
        if run.chat_evidence_run_ids is None or rules.stale(pinned, inputs.pins, archived=False):
            raise ConcurrentChangeError(
                message="The improvement session is stale", details={"reason": "stale"}
            )
        return inputs

    async def advance(self, run_id: UUID, organization_id: UUID) -> None:
        run = await improvement_repo.get_run(
            self.db, run_id, organization_id=organization_id, lock=True
        )
        if run is None:
            return
        if Status(run.status).deciding:
            await self._settle_decisions(run)
            return
        if not Status(run.status).active:
            return
        user_id, api_key_id = self._acting_as(run)
        try:
            ctx = await PrincipalService(self.db).for_job(
                organization_id=organization_id, user_id=user_id, api_key_id=api_key_id
            )
        except AuthenticationError:
            ctx = None
        if ctx is None:
            await self._move(
                run,
                rules.Transition(
                    Status.STOPPED, Stage(run.stage) if run.stage else None, StopReason.PERMISSION
                ),
            )
            return
        try:
            inputs = await self._inputs(
                ctx,
                run.agent_id,
                ImprovementTarget(
                    dataset_id=run.dataset_id if run.suite_id is None else None,
                    suite_id=run.suite_id,
                ),
            )
        except AuthorizationError:
            await self._move(
                run,
                rules.Transition(
                    Status.STOPPED, Stage(run.stage) if run.stage else None, StopReason.PERMISSION
                ),
            )
            return
        except NotFoundError:
            agent = await agent_repo.get(self.db, run.agent_id, organization_id=organization_id)
            dataset = await dataset_repo.get(
                self.db, run.dataset_id, organization_id=organization_id
            )
            gone = agent is None or dataset is None
            await self._move(
                run,
                rules.Transition(
                    Status.STALE if gone else Status.STOPPED,
                    Stage(run.stage) if run.stage else None,
                    StopReason.STALE if gone else StopReason.PERMISSION,
                ),
            )
            return
        except BadRequestError:
            await self._move(
                run,
                rules.Transition(
                    Status.STALE, Stage(run.stage) if run.stage else None, StopReason.STALE
                ),
            )
            return
        organization = await organization_repo.get_by_id(self.db, organization_id)
        if organization is None:
            await self._move(
                run,
                rules.Transition(
                    Status.STOPPED, Stage(run.stage) if run.stage else None, StopReason.PERMISSION
                ),
            )
            return
        pins = rules.Pins(
            run.base_draft_hash,
            run.base_version_id,
            run.scoring_hash,
            run.dataset_id,
            run.suite_id,
            run.suite_hash,
        )
        if (
            run.pinned_scoring is None
            or run.chat_evidence_run_ids is None
            or rules.stale(pins, inputs.pins, archived=False)
        ):
            await self._move(
                run,
                rules.Transition(
                    Status.STALE, Stage(run.stage) if run.stage else None, StopReason.STALE
                ),
            )
            return
        iteration = await improvement_repo.get_iteration(
            self.db, organization_id=organization_id, run_id=run.id, number=run.iteration
        )
        assert iteration is not None, "a session and its first iteration are created atomically"
        try:
            await self._step(ctx, inputs, run, iteration)
        except PaymentRequiredError:
            await self._move(
                run,
                rules.Transition(
                    Status.STOPPED, Stage(run.stage) if run.stage else None, StopReason.BUDGET
                ),
            )
        except AppException as exc:
            await improvement_repo.update_run(
                self.db,
                run=run,
                values={
                    "error": exc.message,
                    "error_code": failure_code(exc),
                    "error_params": None,
                },
            )
            await self._move(
                run,
                rules.Transition(
                    Status.FAILED,
                    Stage(run.stage) if run.stage else None,
                    StopReason.PROPOSAL if run.stage == Stage.PROPOSING else StopReason.EVAL,
                ),
            )

    async def _step(
        self, ctx: AuthContext, inputs: Inputs, run: ImprovementRun, iteration: ImprovementIteration
    ) -> None:
        if run.stage is None:
            await self._move(run, rules.Transition(Status.RUNNING, Stage.ANALYZING))
        elif run.stage == Stage.ANALYZING:
            pack = await self.authoring.evidence.for_improvement(ctx, run.id)
            measured = await self._first_measurement(
                ctx,
                inputs,
                self._eval_request(inputs, run),
                pack,
                chat_run_ids=run.chat_evidence_run_ids or [],
            )
            measurable = await self._measurable(ctx, inputs, run)
            share, cases = await self._split_cases(run)
            await improvement_repo.update_iteration(
                self.db,
                iteration=iteration,
                values={
                    "verdict_detail": {
                        "gradable_holdout": measured.gradable_holdout,
                        "minimum_holdout": measured.minimum_holdout,
                        "missing_holdout": max(
                            0, measured.minimum_holdout - measured.gradable_holdout
                        ),
                        # Read back to say whether Try again could be measured, unpriced.
                        "next_holdout": min(
                            holdout_count(len(cases), share), len(measurable & set(cases))
                        ),
                    },
                },
            )
            transition = rules.after_analyzing(
                has_evidence=bool(pack.runs), gradable_cases=measured.gradable_holdout
            )
            if transition.stop_reason == StopReason.NO_DATA:
                needed = max(0, measured.minimum_holdout - measured.gradable_holdout)
                await improvement_repo.update_run(
                    self.db,
                    run=run,
                    values={
                        "error": f"Add {needed} more held-out test questions to measure a change",
                        "error_code": "too_few_held_out",
                        "error_params": {"missing": needed},
                    }
                    if needed
                    else {
                        "error": "No rated chat runs or training failures are available yet",
                        "error_code": "no_evidence",
                        "error_params": None,
                    },
                )
            if transition.status.active:
                sources = await self.knowledge_sources(ctx, run)
                if not sources.knowledge_base_ids or not (
                    sources.message_ids or sources.eval_run_ids
                ):
                    transition = rules.Transition(Status.WAITING, Stage.ANALYZING)
            await self._move(run, transition)
        elif run.stage in {Stage.CLASSIFYING, Stage.DRAFTING}:
            await self._knowledge_step(ctx, run, iteration)
        elif run.stage == Stage.SEARCHING:
            await self._search_step(inputs, run, iteration)
        elif run.stage == Stage.PROPOSING:
            if iteration.batch_id is not None and iteration.authoring_request_id is None:
                await self._move(run, rules.Transition(Status.RUNNING, Stage.FILTERING))
                return
            if iteration.authoring_request_id is None:
                excluded = await self._knowledge_exclusions(ctx, run)
                estimate = await self.authoring.estimate_agent(
                    ctx,
                    run.agent_id,
                    AuthoringStart(
                        window_days=run.window_days,
                        improver_agent_id=run.improver_agent_id,
                        helper_settings=DatasetHelper.model_validate(run.helper_settings or {}),
                    ),
                    improvement_run_id=run.id,
                    excluded_message_ids=excluded,
                    train_case_ids=iteration.train_case_ids,
                )
                spent = await improvement_repo.spent(
                    self.db, run.id, organization_id=run.organization_id
                )
                if not rules.affordable(
                    spent=spent, step_estimate=estimate.estimate_usd, budget=run.budget_usd
                ):
                    await self._move(
                        run, rules.Transition(Status.STOPPED, Stage.PROPOSING, StopReason.BUDGET)
                    )
                    return
                request = await self.authoring.start_agent(
                    ctx,
                    run.agent_id,
                    AuthoringStart(
                        window_days=run.window_days,
                        improver_agent_id=run.improver_agent_id,
                        helper_settings=DatasetHelper.model_validate(run.helper_settings or {}),
                    ),
                    improvement_run_id=run.id,
                    excluded_message_ids=excluded,
                    train_case_ids=iteration.train_case_ids,
                )
                await improvement_repo.update_iteration(
                    self.db, iteration=iteration, values={"authoring_request_id": request.id}
                )
                await self._audit(run, "child_started")
                return
            request = await authoring_repo.get_request(
                self.db, iteration.authoring_request_id, organization_id=run.organization_id
            )
            if request is None:
                await self._move(
                    run, rules.Transition(Status.FAILED, Stage.PROPOSING, StopReason.PROPOSAL)
                )
                return
            batch = await authoring_repo.batch_for_request(
                self.db, request.id, organization_id=run.organization_id
            )
            hunks = (
                []
                if batch is None
                else await authoring_repo.list_hunks(
                    self.db, organization_id=run.organization_id, batch_id=batch.id
                )
            )
            transition = rules.after_proposing(AuthoringStatus(request.status), hunks=len(hunks))
            if transition is not None:
                await improvement_repo.update_iteration(
                    self.db,
                    iteration=iteration,
                    values={"batch_id": None if batch is None else batch.id},
                )
                await self._move(run, transition)
            elif rules.stalled(
                Stage.PROPOSING,
                waiting=request.status == "queued",
                last_progress=max(
                    value
                    for value in (
                        request.heartbeat_at,
                        request.started_at,
                        run.stage_started_at,
                        run.created_at,
                    )
                    if value is not None
                ),
                now=datetime.now(UTC),
            ):
                await self._stop_children(run)
                await self._move(run, rules.stall(Stage.PROPOSING))
        elif run.stage == Stage.FILTERING:
            projected, kept = await self._candidate(
                inputs.agent, run, iteration, filter_policy=True
            )
            assert iteration.batch_id is not None
            measured = await authoring_repo.list_hunks(
                self.db, organization_id=run.organization_id, batch_id=iteration.batch_id
            )
            await improvement_repo.update_iteration(
                self.db,
                iteration=iteration,
                values={
                    "included_hunk_ids": [
                        h.id for h in measured if h.status == HunkStatus.PENDING.value
                    ]
                },
            )
            candidate_hash = spec_hash(
                projected,
                await self.authoring.projected_skills(
                    ctx, iteration.batch_id, hunk_ids=iteration.included_hunk_ids
                ),
            )
            await improvement_repo.update_iteration(
                self.db, iteration=iteration, values={"candidate_spec_hash": candidate_hash}
            )
            previous = await improvement_repo.list_iterations(
                self.db, organization_id=run.organization_id, run_id=run.id
            )
            repeated = any(
                item.number < iteration.number
                and item.eval_run_ids
                and item.candidate_spec_hash == candidate_hash
                for item in previous
            )
            await self._move(
                run,
                rules.Transition(Status.STOPPED, Stage.FILTERING, StopReason.REPEAT_CANDIDATE)
                if repeated
                else rules.after_filtering(kept=kept),
            )
        elif run.stage == Stage.EVALUATING:
            await self._evaluate(ctx, inputs, run, iteration)
        elif run.stage == Stage.JUDGING:  # pragma: no branch - the stages above are exhaustive
            await self._judge(ctx, run, iteration)

    async def _search_step(
        self, inputs: Inputs, run: ImprovementRun, iteration: ImprovementIteration
    ) -> None:
        """Start the attempt's search, keep a unit of it queued, or hand on what it found.

        A lost unit leaves its work pending and is queued again here, so the sweep
        that advances every running session is what resumes a search.
        """
        search = ImprovementSearchService(self.db)
        progress = iteration.search
        assert progress is not None, "every attempt of a search session is given its settings"
        base = AgentSpec.model_validate(inputs.agent.draft_spec).instructions
        if "case_ids" not in progress:
            if not await search.begin(run, iteration, instructions=base):
                await improvement_repo.update_run(
                    self.db,
                    run=run,
                    values={
                        "error": f"A search needs at least {MIN_TRAIN_QUESTIONS} training "
                        "questions for this attempt",
                        "error_code": "search_too_few_training",
                        "error_params": {"minimum": MIN_TRAIN_QUESTIONS},
                    },
                )
                await self._move(
                    run, rules.Transition(Status.STOPPED, Stage.SEARCHING, StopReason.NO_DATA)
                )
            return
        if progress.get("stop_reason") is None:
            last_progress = max(
                value
                for value in (run.heartbeat_at, run.stage_started_at, run.created_at)
                if value is not None
            )
            if rules.stalled(
                Stage.SEARCHING, waiting=False, last_progress=last_progress, now=datetime.now(UTC)
            ):
                await self._move(run, rules.stall(Stage.SEARCHING))
                return
            await search.queue(run)
            return
        best = await search.winners(run, iteration)
        if not best:
            await self._move(
                run, rules.Transition(Status.STOPPED, Stage.SEARCHING, StopReason.NO_VARIANT)
            )
            return
        await search.adopt(run, iteration, base=base, variant=best[0])
        await self._audit(run, "search_ended")
        await self._move(run, rules.Transition(Status.RUNNING, Stage.FILTERING))

    async def choose_variant(
        self, ctx: AuthContext, agent_id: UUID, run_id: UUID, data: SearchChoice
    ) -> ImprovementRead:
        """Bring another of the search's best variants to Changes, while the attempt waits
        there and before its check. Free: nothing is answered or graded."""
        await self._require_may_continue(ctx, agent_id)
        run = await self._row(ctx, agent_id, run_id, lock=True)
        iteration = await improvement_repo.get_iteration(
            self.db, organization_id=ctx.organization_id, run_id=run.id, number=run.iteration
        )
        if (
            run.status != Status.WAITING
            or run.stage != Stage.FILTERING
            or iteration is None
            or iteration.search is None
            or iteration.batch_id is None
            or iteration.eval_run_ids
        ):
            raise BadRequestError(
                message="Another variant can be chosen only at Changes, before the check"
            )
        search = ImprovementSearchService(self.db)
        offered = (await search.winners(run, iteration))[: rules.SEARCH_CHOICES]
        variant = next((item for item in offered if item.id == data.variant_id), None)
        if (
            variant is None
            or variant.status != SearchVariantStatus.SCORED
            or not await may_read_variants(self.db, ctx, offered)
        ):
            raise NotFoundError(
                message="That variant is not one of the search's best",
                details={"variant_id": data.variant_id},
            )
        if str(variant.id) == iteration.search.get("chosen_variant_id"):
            return await self._read(ctx, run)
        inputs = await self._current_inputs(ctx, run)
        previous = await authoring_repo.get_batch(
            self.db, iteration.batch_id, organization_id=ctx.organization_id
        )
        assert previous is not None, "deleting a batch sets the attempt's batch_id to null"
        await search.adopt(
            run,
            iteration,
            base=AgentSpec.model_validate(inputs.agent.draft_spec).instructions,
            variant=variant,
        )
        await authoring_repo.close_batch(self.db, batch=previous, status=BatchStatus.SUPERSEDED)
        await self._audit(run, "variant_chosen", actor_user_id=ctx.subject_id)
        await self._move(run, rules.Transition(Status.RUNNING, Stage.FILTERING))
        return await self._read(ctx, run)

    async def _candidate(
        self,
        agent: Agent,
        run: ImprovementRun,
        iteration: ImprovementIteration,
        *,
        filter_policy: bool = False,
        hunk_ids: list[UUID] | None = None,
    ) -> tuple[AgentSpec, int]:
        assert iteration.batch_id is not None
        hunks = await authoring_repo.list_hunks(
            self.db, organization_id=run.organization_id, batch_id=iteration.batch_id
        )
        included = iteration.included_hunk_ids if hunk_ids is None else hunk_ids
        pending = [
            h
            for h in hunks
            if h.status == HunkStatus.PENDING.value and (included is None or h.id in included)
        ]
        draft = AgentSpec.model_validate(agent.draft_spec)
        dropped: list[UUID] = []
        reasons: list[DroppedHunk] = []
        if filter_policy:
            # The same policy as interactive authoring runs again at this boundary,
            # including historical or manually inserted proposal rows.
            published = await published_spec(
                self.db, agent_id=agent.id, organization_id=run.organization_id
            )
            for hunk in pending:
                if holds_refused(
                    [hunk.new_text, hunk.edited_text, hunk.new_name, hunk.new_description]
                ):
                    dropped.append(hunk.id)
                    reasons.append({"hunk_id": str(hunk.id), "reason": "hidden_characters"})
                    continue
                if hunk.kind != HunkKind.SPEC_FIELD.value:
                    continue
                staged = authoring_fields.stage(
                    draft, hunk.path or "", hunk.op or "", hunk.new_value, published=published
                )
                if isinstance(staged, str):
                    dropped.append(hunk.id)
                    reasons.append({"hunk_id": str(hunk.id), "reason": staged})
                else:
                    hunk.new_value = staged.new
            await self.db.flush()
        remaining = [h for h in pending if h.id not in dropped]
        model_changes = [
            h
            for h in remaining
            if h.kind == HunkKind.SPEC_FIELD.value and h.path == "model_profile_id"
        ]
        other_changes = [h for h in remaining if h not in model_changes]
        # Only while another attempt can measure the rest: on the last one the split
        # left a round no attempt would ever run.
        if (
            filter_policy
            and model_changes
            and other_changes
            and iteration.number < run.max_iterations
        ):
            batch = await authoring_repo.get_batch(
                self.db, iteration.batch_id, organization_id=run.organization_id
            )
            assert batch is not None
            separate = await authoring_repo.split_candidate(
                self.db, batch=batch, hunks=other_changes
            )
            rounds = await improvement_repo.list_iterations(
                self.db, organization_id=run.organization_id, run_id=run.id
            )
            deferred = await improvement_repo.create_iteration(
                self.db,
                organization_id=run.organization_id,
                run_id=run.id,
                number=max(item.number for item in rounds) + 1,
            )
            # Proposed from this attempt's evidence, so measured on this attempt's split.
            await improvement_repo.update_iteration(
                self.db,
                iteration=deferred,
                values={
                    "batch_id": separate.id,
                    "split_seed": iteration.split_seed,
                    "train_case_ids": iteration.train_case_ids,
                    "holdout_case_ids": iteration.holdout_case_ids,
                },
            )
            remaining = model_changes
            await self._audit(run, "candidate_split")
        authoring_hunks.refuse_quoted_credentials(remaining)
        projected, skipped = authoring_hunks.projection(draft, remaining)
        dropped.extend(h.id for h in skipped)
        reasons.extend({"hunk_id": str(h.id), "reason": "does_not_apply"} for h in skipped)
        if dropped:
            if not filter_policy:
                raise ConcurrentChangeError(message="The candidate no longer applies to the draft")
            for hunk in pending:
                if hunk.id in dropped:
                    hunk.status = HunkStatus.DISMISSED.value
            await improvement_repo.update_iteration(
                self.db,
                iteration=iteration,
                values={"dropped_hunk_ids": dropped, "dropped": reasons},
            )
            await self._audit(run, "policy_dropped")
        return projected, len(remaining) - len(skipped)

    @staticmethod
    def _eval_request(inputs: Inputs, run: ImprovementRun) -> EvalRunRequest:
        # Keep the stored dataset version even after new cases are added.
        return inputs.request.model_copy(update={"dataset_version": run.dataset_version})

    async def _evaluate(
        self,
        ctx: AuthContext,
        inputs: Inputs,
        run: ImprovementRun,
        iteration: ImprovementIteration,
        *,
        force_new: bool = False,
    ) -> None:
        if iteration.eval_run_ids and not force_new:
            child = await self.evals.get(ctx, iteration.eval_run_ids[-1])
            if not child.status.terminal:
                from app.repositories import eval_run_repo

                stored = await eval_run_repo.get(
                    self.db, child.id, organization_id=run.organization_id
                )
                assert stored is not None
                progress = max(
                    value
                    for value in (
                        stored.heartbeat_at,
                        stored.started_at,
                        run.stage_started_at,
                        run.created_at,
                    )
                    if value is not None
                )
                if rules.stalled(
                    Stage.EVALUATING,
                    waiting=child.status == "queued",
                    last_progress=progress,
                    now=datetime.now(UTC),
                ):
                    await self._stop_children(run)
                    await self._move(run, rules.stall(Stage.EVALUATING))
                return
            # A return from judging means an explicitly authorized inconclusive repeat.
            if iteration.verdict != ImprovementVerdict.INCONCLUSIVE.value:
                transition = rules.after_evaluating(child.status)
                if transition is not None:  # pragma: no branch - a terminal check always moves
                    await self._move(run, transition)
                return
        projected, count = await self._candidate(inputs.agent, run, iteration)
        batch = (
            await authoring_repo.get_batch(
                self.db, iteration.batch_id, organization_id=run.organization_id
            )
            if iteration.batch_id
            else None
        )
        assert batch is not None
        request = self._eval_request(inputs, run)
        scoring = DatasetScoring.model_validate(run.pinned_scoring)
        baseline = AgentSpec.model_validate(inputs.agent.draft_spec)
        check_record = await self._check_record(ctx, run, iteration, batch, count)
        estimate = await self.evals.estimate(
            ctx,
            run.agent_id,
            request,
            candidate_spec=projected,
            candidate_skills=await self.authoring.projected_skills(
                ctx, batch.id, hunk_ids=iteration.included_hunk_ids
            ),
            baseline_spec=baseline,
            scoring=scoring,
            proposal_check=check_record,
            exclude_conversations=batch.evidence_conversation_ids,
            judge_version_id=run.judge_version_id,
            judge_pinned=True,
        )
        spent = await improvement_repo.spent(self.db, run.id, organization_id=run.organization_id)
        transition = rules.before_evaluating(
            spent=spent,
            step_estimate=estimate.total_usd + estimate.rerun_ceiling_usd,
            budget=run.budget_usd,
        )
        if not transition.status.active:
            await self._move(run, transition)
            return
        child = await self.evals.start(
            ctx,
            run.agent_id,
            request,
            candidate_spec=projected,
            candidate_skills=await self.authoring.projected_skills(
                ctx, batch.id, hunk_ids=iteration.included_hunk_ids
            ),
            baseline_spec=baseline,
            scoring=scoring,
            exclude_conversations=batch.evidence_conversation_ids,
            judge_version_id=run.judge_version_id,
            judge_pinned=True,
            suite=None
            if inputs.suite is None
            else EvalSuiteCheck(
                suite_id=inputs.suite.id, name=inputs.suite.name, threshold=inputs.suite.threshold
            ),
            proposal_check=check_record,
        )
        await improvement_repo.update_iteration(
            self.db,
            iteration=iteration,
            values={"eval_run_ids": [*iteration.eval_run_ids, child.id], "verdict": None},
        )
        await self._audit(run, "child_started")

    async def _check_record(
        self,
        ctx: AuthContext,
        run: ImprovementRun,
        iteration: ImprovementIteration,
        batch: SpecProposalBatch,
        suggestions: int,
    ) -> ProposalCheckRecord:
        """What an attempt's check records: its evidence, kept out of the measured questions,
        and the attempt's own draw of those questions."""
        return ProposalCheckRecord(
            source_room_ids=batch.source_room_ids or [],
            kind="agent",
            base_version=None,
            on_draft=True,
            suggestions=suggestions,
            improvement_run_id=run.id,
            evidence_run_ids=list(
                {
                    *(run.chat_evidence_run_ids or []),
                    *await self.authoring.evidence_run_ids(ctx, batch),
                }
            ),
            attempt_holdout=iteration.holdout_case_ids,
        )

    async def _kept_aside(
        self, run: ImprovementRun, number: int, measurable: set[UUID]
    ) -> list[UUID]:
        """The questions attempt `number` keeps aside: its stored draw, or the draw it will
        get, from the same seed `_draw_split` takes."""
        drawn = await improvement_repo.get_iteration(
            self.db, organization_id=run.organization_id, run_id=run.id, number=number
        )
        if drawn is not None and drawn.holdout_case_ids is not None:
            return list(drawn.holdout_case_ids)
        share, cases = await self._split_cases(run)
        return drawn_holdout(
            cases, share=share, seed=split_seed(run.id, number), measurable=measurable
        )

    async def _questions_of(
        self, ctx: AuthContext, run: ImprovementRun, case_ids: Collection[UUID]
    ) -> list[str]:
        """The pinned questions of these cases, as an attempt asks them, when the caller may
        read the dataset; none otherwise, since refusing a note would confirm a guess."""
        if not case_ids:
            return []
        dataset = await dataset_repo.get(
            self.db, run.dataset_id, organization_id=run.organization_id
        )
        if dataset is None or not await accessible_ids(
            self.db, ctx, [dataset], Perm.DATASETS_VIEW, resource_type=DATASET
        ):
            return []
        version = await dataset_repo.get_version(
            self.db, run.dataset_id, run.dataset_version, organization_id=run.organization_id
        )
        assert version is not None, "the session pins a version that exists"
        wanted = set(case_ids)
        return [
            case.input
            for case in await dataset_repo.list_cases(
                self.db, version.id, organization_id=run.organization_id, limit=None
            )
            if case.case_id in wanted
        ]

    async def _split_cases(self, run: ImprovementRun) -> tuple[Decimal, list[UUID]]:
        """The share the session started with, and the pinned questions an attempt draws from."""
        version = await dataset_repo.get_version(
            self.db, run.dataset_id, run.dataset_version, organization_id=run.organization_id
        )
        assert version is not None, "the quote checked the pinned set"
        cases = [
            case.case_id
            for case in await dataset_repo.list_cases(
                self.db, version.id, organization_id=run.organization_id, limit=None
            )
            if case.anonymised_at is None
        ]
        return run.holdout_share, cases

    async def _next_draw(
        self, ctx: AuthContext, inputs: Inputs, run: ImprovementRun, number: int
    ) -> tuple[set[UUID], Decimal, list[UUID], list[UUID]]:
        """A new attempt's draw before it exists: the questions its check could measure,
        the share kept aside, the pinned questions and those it would learn from.

        The same seed `_draw_split` takes, so Try again's read, its estimate and the
        attempt itself read one set of learning questions.
        """
        measurable = await self._measurable(ctx, inputs, run)
        share, cases = await self._split_cases(run)
        kept = set(
            drawn_holdout(
                cases, share=share, seed=split_seed(run.id, number), measurable=measurable
            )
        )
        return measurable, share, cases, [case_id for case_id in cases if case_id not in kept]

    async def _measurable(self, ctx: AuthContext, inputs: Inputs, run: ImprovementRun) -> set[UUID]:
        """The pinned questions a new attempt's check could measure, whichever it keeps aside."""
        pack = await self.authoring.evidence.for_improvement(ctx, run.id)
        plan = await self.evals.plan(
            ctx,
            run.agent_id,
            self._eval_request(inputs, run),
            scoring=DatasetScoring.model_validate(run.pinned_scoring),
            candidate_spec=AgentSpec.model_validate(inputs.agent.draft_spec),
            exclude_conversations=pack.conversation_ids,
        )
        return await self.evals.improvement_measurable(
            ctx,
            plan,
            evidence_run_ids=run.chat_evidence_run_ids or [],
            evidence_conversations=pack.conversation_ids,
        )

    async def _draw_split(
        self, run: ImprovementRun, iteration: ImprovementIteration, measurable: set[UUID]
    ) -> None:
        """Give a new attempt its own draw of the questions it learns from and is measured on,
        and count how many of those its check can measure."""
        share, cases = await self._split_cases(run)
        seed = split_seed(run.id, iteration.number)
        holdout = drawn_holdout(cases, share=share, seed=seed, measurable=measurable)
        held = set(holdout)
        gradable = len(held & measurable)
        await improvement_repo.update_iteration(
            self.db,
            iteration=iteration,
            values={
                "split_seed": seed,
                "train_case_ids": [case_id for case_id in cases if case_id not in held],
                "holdout_case_ids": holdout,
                "verdict_detail": {
                    "gradable_holdout": gradable,
                    "minimum_holdout": MIN_HOLDOUT_CASES,
                    "missing_holdout": max(0, MIN_HOLDOUT_CASES - gradable),
                },
            },
        )

    @staticmethod
    def _check_result(child: EvalRunRead, comparison: EvalComparisonRead) -> rules.CheckResult:
        mine, theirs = comparison.candidate_summary, comparison.baseline_summary
        suite = child.suite_check
        outcome = (
            None
            if suite is None
            else (
                rules.SuiteOutcome(suite.status)
                if suite.status in {"passed", "failed", "inconclusive"}
                else rules.SuiteOutcome.INCONCLUSIVE
            )
        )
        return rules.CheckResult(
            comparable=comparison.baseline is not None and comparison.verdict != "invalid",
            incomplete=mine.incomplete + (theirs.incomplete if theirs else 0),
            ungraded=mine.ungraded + (theirs.ungraded if theirs else 0),
            crashed=mine.crashed + (theirs.crashed if theirs else 0),
            regressions_confirmed=comparison.regressions_confirmed,
            fixed_confirmed=comparison.fixed_confirmed,
            candidate_pass_rate=mine.pass_rate,
            baseline_pass_rate=None if theirs is None else theirs.pass_rate,
            suite=outcome,
            held_out=None
            if child.proposal_check is None or child.proposal_check.measurement is None
            else len(child.proposal_check.measurement.holdout_case_ids),
            criterion_change=comparison.criterion_change,
            criteria=tuple(CriterionMove(**move.model_dump()) for move in comparison.criteria),
            families=tuple(family_move(move) for move in comparison.families),
        )

    @staticmethod
    def _round_result(item: ImprovementIteration) -> rules.RoundResult:
        assert item.verdict is not None
        detail = item.verdict_detail or {}
        return rules.RoundResult(
            item.number,
            ImprovementVerdict(item.verdict),
            detail.get("fixed") or 0,
            detail.get("broken") or 0,
            detail.get("held_out") or 0,
            criterion_change=detail.get("criterion_change", 0.0),
        )

    @staticmethod
    def _result_detail(
        result: rules.CheckResult,
        owners: Mapping[str, str] | None = None,
        owner_ids: Mapping[str, str] | None = None,
    ) -> VerdictDetail:
        return {
            "criteria": criterion_details(result.criteria, owners or {}, owner_ids),
            "criterion_change": result.criterion_change,
            "families": family_details(
                result.families, result.family_skills, result.family_skill_ids
            ),
            "reason": None,
            "broken": result.regressions_confirmed,
            "fixed": result.fixed_confirmed,
            "ungraded": result.ungraded,
            "incomplete": result.incomplete,
            "crashed": result.crashed,
            "candidate_pass_rate": result.candidate_pass_rate,
            "baseline_pass_rate": result.baseline_pass_rate,
            "held_out": result.held_out,
        }

    @staticmethod
    def _owned(
        result: rules.CheckResult, owners: Mapping[str, str], owner_ids: Mapping[str, str]
    ) -> rules.CheckResult:
        """The result with the skill each of its families was put down to."""
        found = family_skills(
            result.families, {key: (name, owner_ids.get(key)) for key, name in owners.items()}
        )
        return replace(
            result,
            family_skills={family: name for family, (name, _) in found.items()},
            family_skill_ids={
                family: source_id
                for family, (_, source_id) in found.items()
                if source_id is not None
            },
        )

    async def _criterion_owners(self, run: ImprovementRun) -> tuple[dict[str, str], dict[str, str]]:
        """Which skill the session's improver put each criterion down to, by criterion name."""
        requests = await authoring_repo.requests_of_improvement(
            self.db, run.id, organization_id=run.organization_id
        )
        reports = [request.report for request in requests]
        return criterion_owners(reports), criterion_skill_ids(reports)

    async def recompute_after_review(self, ctx: AuthContext, check_ids: list[UUID]) -> None:
        """Refresh measured verdicts in the review transaction without new work or publication.

        Preserve the person's selected round. Archived checks and attribution
        cannot replace its current measurement. Read as the original requester,
        never grant the reviewer additional access to an agent's answers.
        """
        for run_id in await improvement_repo.runs_for_checks(
            self.db, organization_id=ctx.organization_id, check_ids=check_ids
        ):
            run = await improvement_repo.get_run(
                self.db, run_id, organization_id=ctx.organization_id, lock=True
            )
            if run is None:
                continue
            rounds = await improvement_repo.list_iterations(
                self.db, organization_id=ctx.organization_id, run_id=run.id
            )
            for iteration in rounds:
                if (
                    not iteration.verdict
                    or not iteration.eval_run_ids
                    or iteration.eval_run_ids[-1] not in check_ids
                ):
                    continue
                result: rules.CheckResult | None = None
                try:
                    user_id, api_key_id = self._acting_as(run)
                    reader = await PrincipalService(self.db).for_job(
                        organization_id=ctx.organization_id,
                        user_id=user_id,
                        api_key_id=api_key_id,
                    )
                    if reader is not None:
                        child = await self.evals.get(reader, iteration.eval_run_ids[-1])
                        comparison = await self.evals.compare(reader, child.id)
                        result = self._check_result(child, comparison)
                except AuthenticationError, AuthorizationError, NotFoundError:
                    result = None
                if result is None:
                    verdict = ImprovementVerdict.INCONCLUSIVE
                    detail: VerdictDetail = {
                        "fixed": None,
                        "broken": None,
                        "candidate_pass_rate": None,
                        "baseline_pass_rate": None,
                        "reason": "review_access_unavailable",
                    }
                    if run.status == Status.READY:
                        await self._move(
                            run,
                            rules.Transition(Status.STOPPED, Stage.JUDGING, StopReason.PERMISSION),
                        )
                else:
                    owners, owner_ids = await self._criterion_owners(run)
                    result = self._owned(result, owners, owner_ids)
                    verdict = rules.judge(result)
                    detail = self._result_detail(result, owners, owner_ids)
                await improvement_repo.update_iteration(
                    self.db,
                    iteration=iteration,
                    values={
                        "verdict": verdict.value,
                        "verdict_detail": {**(iteration.verdict_detail or {}), **detail},
                    },
                )
                await self._audit(run, "review_recomputed", actor_user_id=ctx.subject_id)

    async def _judge(
        self, ctx: AuthContext, run: ImprovementRun, iteration: ImprovementIteration
    ) -> None:
        child = await self.evals.get(ctx, iteration.eval_run_ids[-1])
        comparison = await self.evals.compare(ctx, child.id)
        owners, owner_ids = await self._criterion_owners(run)
        result = self._owned(self._check_result(child, comparison), owners, owner_ids)
        verdict = rules.judge(result)
        rounds = await improvement_repo.list_iterations(
            self.db, organization_id=run.organization_id, run_id=run.id
        )
        spent = await improvement_repo.spent(self.db, run.id, organization_id=run.organization_id)
        previous_cost = sum(
            (item.cost_usd for item in rounds if item.id != iteration.id), Decimal(0)
        )
        await improvement_repo.update_iteration(
            self.db,
            iteration=iteration,
            values={
                "verdict": verdict.value,
                "verdict_detail": {
                    **(iteration.verdict_detail or {}),
                    **self._result_detail(result, owners, owner_ids),
                },
                "cost_usd": max(Decimal(0), spent - previous_cost),
                "ended_at": datetime.now(UTC),
            },
        )
        await self._audit(run, "verdict")
        transition = rules.after_judging(
            verdict,
            reruns_used=max(
                0,
                await improvement_repo.completed_checks(
                    self.db, iteration.eval_run_ids, organization_id=run.organization_id
                )
                - 1,
            ),
            spent=await improvement_repo.spent(
                self.db, run.id, organization_id=run.organization_id
            ),
            rerun_estimate=Decimal(0),
            budget=run.budget_usd,
        )
        results = [
            self._round_result(item)
            for item in rounds
            if item.verdict is not None
            and (bool(iteration.previous_eval_run_ids) or item.number <= iteration.number)
        ]
        best_number = rules.best_round(results)
        best = next((item for item in rounds if item.number == best_number), None)
        await improvement_repo.update_run(
            self.db, run=run, values={"best_iteration_id": None if best is None else best.id}
        )
        # A confirming rerun belongs to this round; any other verdict waits for a person.
        if transition.status.active:
            await self._move(run, transition)
            return
        if transition.status == Status.READY:
            # The waiting candidate is the best round, which an equal later round does not displace.
            assert best is not None, "a round judged ready was measured"
            transition = await self._expose(run, best)
        await self._move(run, transition)

    async def _expose(
        self, run: ImprovementRun, iteration: ImprovementIteration
    ) -> rules.Transition:
        assert iteration.batch_id is not None
        batch = await authoring_repo.get_batch(
            self.db, iteration.batch_id, organization_id=run.organization_id
        )
        if batch is None:
            raise NotFoundError(message="The round's candidate is no longer available")
        current = await authoring_repo.get_open_batch(
            self.db, organization_id=run.organization_id, agent_id=run.agent_id, lock=True
        )
        if current is not None and current.id != batch.id:
            if current.improvement_run_id != run.id and current.source_started_at > run.created_at:
                return rules.Transition(Status.STALE, Stage.JUDGING, StopReason.SUPERSEDED)
            await authoring_repo.close_batch(self.db, batch=current, status=BatchStatus.SUPERSEDED)
        batch.status = BatchStatus.OPEN.value
        batch.closed_at = None
        batch.check_eval_run_ids = list(iteration.eval_run_ids)
        await self.db.flush()
        return rules.Transition(Status.READY, Stage.JUDGING)

    async def select_round(
        self, ctx: AuthContext, agent_id: UUID, run_id: UUID, number: int
    ) -> ImprovementRead:
        run, iteration, _ = await self._attribution_target(ctx, agent_id, run_id, number)
        transition = await self._expose(run, iteration)
        if transition.status == Status.READY:
            await improvement_repo.update_run(
                self.db, run=run, values={"best_iteration_id": iteration.id}
            )
        await self._audit(run, "round_selected", actor_user_id=ctx.subject_id)
        await self._move(run, transition, actor_user_id=ctx.subject_id)
        return await self._read(ctx, run)

    async def _knowledge_plan(
        self, ctx: AuthContext, agent_id: UUID, run_id: UUID, data: KnowledgeCheckTarget
    ) -> KnowledgePlan | KnowledgeCheckEstimate:
        run, iteration, inputs = await self._finished_round(
            ctx, agent_id, run_id, data.round, allow_knowledge_only=True
        )
        gaps = KnowledgeGapService(self.db)
        topic = await gaps._topic(ctx, data.topic_id, edit=True)
        if (await gaps._row(ctx, topic)).status != "open":
            raise BadRequestError(message="Reopen the knowledge topic before checking a draft")
        kb = await gaps._knowledge_base(ctx, topic.knowledge_base_id, edit=True)
        if not topic.draft_content:
            raise BadRequestError(message="This topic has no draft to check")
        base = AgentSpec.model_validate(inputs.agent.draft_spec)
        skills: dict[UUID, SkillBody] = {}
        source_rooms: list[UUID | None] = []
        if iteration.batch_id is not None:
            batch = await authoring_repo.get_batch(
                self.db, iteration.batch_id, organization_id=ctx.organization_id
            )
            assert batch is not None, "the attempt owns its batch"
            source_rooms = batch.source_room_ids or []
            base, _ = await self._candidate(inputs.agent, run, iteration)
            skills = await self.authoring.projected_skills(
                ctx, iteration.batch_id, hunk_ids=iteration.included_hunk_ids
            )
            if spec_hash(base, skills) != iteration.candidate_spec_hash:
                raise ConcurrentChangeError(
                    message="The selected changes no longer match the measured round"
                )
        if topic.knowledge_base_id not in base.collection_ids:
            raise BadRequestError(message="The selected round does not search this knowledge base")
        evidence = await knowledge_gap_repo.topic_evidence(
            self.db, topic.id, organization_id=ctx.organization_id
        )
        if len(evidence) > 1000:
            raise BadRequestError(
                message="The topic has too much source material to isolate a test safely"
            )
        source_runs = (
            {row.run_id for row in evidence}
            | set(topic.draft_evidence_run_ids or [])
            | set(run.chat_evidence_run_ids or [])
        )
        conversations = {row.conversation_id for row in evidence if row.conversation_id is not None}
        sources = await authoring_repo.evidence_inputs(
            self.db,
            organization_id=ctx.organization_id,
            run_ids=list(source_runs),
            conversation_ids=list(conversations),
        )
        if sources.truncated:
            raise BadRequestError(
                message="The source material is too large to isolate a test safely"
            )
        source_hashes = {
            input_hash(text) for text in [*sources.inputs, *(row.query for row in evidence)]
        }
        source_hashes.update(topic.draft_evidence_input_hashes or [])
        version = await dataset_repo.get_version(
            self.db, run.dataset_id, run.dataset_version, organization_id=ctx.organization_id
        )
        if version is None:
            raise NotFoundError(message="The session's test questions no longer exist")
        cases = await dataset_repo.list_cases(
            self.db, version.id, organization_id=ctx.organization_id, limit=None
        )
        selected = set(data.case_ids)
        if len(selected) != len(data.case_ids) or selected - {case.case_id for case in cases}:
            raise BadRequestError(message="Choose distinct questions from this session's test set")
        # Every topic member is excluded, not only the subset the drafter cited.
        eligible = [
            case.case_id
            for case in cases
            if case.case_id in selected
            and (
                case.improvement_partition == "holdout"
                if iteration.holdout_case_ids is None
                else case.case_id in iteration.holdout_case_ids
            )
            and case.anonymised_at is None
            and case.source_run_id not in source_runs
            and case.source_conversation_id not in conversations
            and input_hash(case.input) not in source_hashes
        ]
        document_ids = [
            UUID(source["id"]) for source in topic.draft_sources if source.get("kind") == "document"
        ]
        supported = bool(
            await knowledge_gap_repo.documents_in(
                self.db, topic.knowledge_base_id, document_ids, organization_id=ctx.organization_id
            )
        )
        hashed = draft_fingerprint(topic)
        if topic.draft_evidence_run_ids is None or topic.draft_evidence_input_hashes is None:
            return KnowledgeCheckEstimate(
                total_usd=Decimal(0),
                affordable=False,
                can_measure=False,
                cases=0,
                excluded=len(selected),
                supported=supported,
                draft_hash=hashed,
                reason="untracked_draft_sources",
            )
        if not eligible:
            return KnowledgeCheckEstimate(
                total_usd=Decimal(0),
                affordable=False,
                can_measure=False,
                cases=0,
                excluded=len(selected),
                supported=supported,
                draft_hash=hashed,
                reason="no_independent_questions",
            )
        request = self._eval_request(inputs, run).model_copy(update={"case_ids": eligible})
        contexts = {
            topic.id: ContextBody(
                name=f"draft-{topic.id}", description=topic.draft_title, content=topic.draft_content
            )
        }
        binding = next((binding for binding in base.capabilities if binding.id == "context"), None)
        capabilities = list(base.capabilities)
        context_ids = list(base.context_ids)
        if binding is None or not binding.enabled:
            from app.agents.spec import CapabilityBindingSpec

            capabilities = [item for item in capabilities if item.id != "context"] + [
                CapabilityBindingSpec(id="context")
            ]
            context_ids = []
        candidate = base.model_copy(
            update={"context_ids": [*context_ids, topic.id], "capabilities": capabilities}
        )
        record = ProposalCheckRecord(
            source_room_ids=source_rooms,
            kind="context",
            base_version=None,
            on_draft=True,
            suggestions=1,
            improvement_run_id=run.id,
            evidence_run_ids=list(source_runs),
            attempt_holdout=iteration.holdout_case_ids,
            knowledge=KnowledgeCheckRecord(
                topic_id=topic.id, draft_hash=hashed, supported=supported, mode=data.mode
            ),
        )
        if data.mode == "retrieval":
            knowledge_binding = next(
                (item for item in base.capabilities if item.id == "knowledge" and item.enabled),
                None,
            )
            if knowledge_binding is None:
                return KnowledgeCheckEstimate(
                    total_usd=Decimal(0),
                    affordable=False,
                    can_measure=False,
                    cases=len(eligible),
                    excluded=len(selected) - len(eligible),
                    supported=supported,
                    draft_hash=hashed,
                    reason="knowledge_search_disabled",
                )
            resolved = await embeddings_for_collection(kb.collection_name, ctx.organization_id)
            if (
                resolved is None
                or resolved.key_source.is_degraded
                or resolved.vector_scope.tenant != ctx.organization_id
            ):
                return KnowledgeCheckEstimate(
                    total_usd=Decimal(0),
                    affordable=False,
                    can_measure=False,
                    cases=len(eligible),
                    excluded=len(selected) - len(eligible),
                    supported=supported,
                    draft_hash=hashed,
                    reason="embedding_unavailable",
                )
            config = KnowledgeConfig.model_validate(knowledge_binding.config)
            variants = (
                1 + config.query_analysis_max_variants
                if config.query_analysis_mode == "multi_query"
                else 1
            )
            searches = (
                (base.max_steps or DEFAULT_MAX_STEPS)
                * variants
                * (2 if settings.rag.enable_hybrid_search else 1)
            )
            tokens = (
                len(topic.draft_content.encode("utf-8")) + 3
            ) // 4 + settings.EVAL_FALLBACK_INPUT_TOKENS
            priced = price_request(
                RunUsage(input_tokens=tokens * searches), resolved.model, resolved.provider
            )
            if priced is None:
                return KnowledgeCheckEstimate(
                    total_usd=Decimal(0),
                    affordable=False,
                    can_measure=False,
                    cases=len(eligible),
                    excluded=len(selected) - len(eligible),
                    supported=supported,
                    draft_hash=hashed,
                    reason="embedding_price_unavailable",
                )
            embedding_usd = (priced * len(eligible)).quantize(Decimal("0.000001"))
            assert record.knowledge is not None
            record.knowledge.collection_name = kb.collection_name
            record.knowledge.embedding_model = resolved.model
            record.knowledge.embedding_dim = resolved.dim
            record.knowledge.embedding_estimate_usd = embedding_usd
            record.knowledge.embedding_rerun_ceiling_usd = embedding_usd * (
                request.reruns if request.reruns is not None else settings.EVAL_RERUNS
            )
            candidate = base
        estimate = await self.evals.estimate(
            ctx,
            agent_id,
            request,
            scoring=DatasetScoring.model_validate(run.pinned_scoring),
            judge_version_id=run.judge_version_id,
            judge_pinned=True,
            candidate_spec=candidate,
            candidate_skills=skills,
            candidate_contexts=contexts,
            baseline_spec=base,
            baseline_skills=skills,
            exclude_conversations=list(conversations),
            proposal_check=record,
        )
        measured = estimate.proposal_check.measurement if estimate.proposal_check else None
        can_measure = measured is not None and measured.gradable_holdout >= measured.minimum_holdout
        total = estimate.total_usd + estimate.rerun_ceiling_usd
        quote = KnowledgeCheckEstimate(
            total_usd=total,
            affordable=can_measure
            and estimate.affordable
            and rules.affordable(
                spent=await improvement_repo.spent(
                    self.db, run.id, organization_id=ctx.organization_id
                ),
                step_estimate=total,
                budget=run.budget_usd,
            ),
            can_measure=can_measure,
            cases=len(eligible),
            excluded=len(selected) - len(eligible),
            supported=supported,
            draft_hash=hashed,
            reason=None if can_measure else "too_few_independent_questions",
        )
        return KnowledgePlan(run, request, base, candidate, skills, contexts, record, quote)

    async def estimate_knowledge(
        self, ctx: AuthContext, agent_id: UUID, run_id: UUID, data: KnowledgeCheckTarget
    ) -> KnowledgeCheckEstimate:
        planned = await self._knowledge_plan(ctx, agent_id, run_id, data)
        return planned.quote if isinstance(planned, KnowledgePlan) else planned

    async def start_knowledge(
        self, ctx: AuthContext, agent_id: UUID, run_id: UUID, data: KnowledgeCheckConsent
    ) -> EvalRunRead:
        await self._require_may_continue(ctx, agent_id)
        planned = await self._knowledge_plan(ctx, agent_id, run_id, data)
        quote = planned.quote if isinstance(planned, KnowledgePlan) else planned
        if quote.draft_hash != data.draft_hash or quote.total_usd != data.estimate_usd:
            raise ConcurrentChangeError(
                message="The draft or its estimate changed; review the new estimate"
            )
        if not isinstance(planned, KnowledgePlan) or not quote.can_measure:
            raise BadRequestError(message="This draft cannot be measured on the selected questions")
        # The parent row is locked before the quote. No two clicks can reserve
        # additional work against the same available session budget.
        if await improvement_repo.has_active_check(
            self.db, run_id, organization_id=ctx.organization_id
        ):
            raise ConcurrentChangeError(message="A check is already running in this session")
        if not quote.affordable:
            raise PaymentRequiredError(
                message="The complete knowledge check exceeds the remaining budget"
            )
        child = await self.evals.start(
            ctx,
            agent_id,
            planned.request,
            scoring=DatasetScoring.model_validate(planned.session.pinned_scoring),
            judge_version_id=planned.session.judge_version_id,
            judge_pinned=True,
            candidate_spec=planned.candidate,
            candidate_skills=planned.skills,
            candidate_contexts=planned.contexts,
            baseline_spec=planned.base,
            baseline_skills=planned.skills,
            proposal_check=planned.record,
        )
        await self._take_over(ctx, planned.session)
        await self._audit(planned.session, "knowledge_check_started", actor_user_id=ctx.subject_id)
        return child

    async def _attribution_target(
        self, ctx: AuthContext, agent_id: UUID, run_id: UUID, number: int
    ) -> tuple[ImprovementRun, ImprovementIteration, Inputs]:
        run, iteration, inputs = await self._finished_round(ctx, agent_id, run_id, number)
        projected, _ = await self._candidate(inputs.agent, run, iteration)
        assert iteration.batch_id is not None
        skills = await self.authoring.projected_skills(
            ctx, iteration.batch_id, hunk_ids=iteration.included_hunk_ids
        )
        if spec_hash(projected, skills) != iteration.candidate_spec_hash:
            raise ConcurrentChangeError(
                message="The changes differ from the measured round; check them again"
            )
        return run, iteration, inputs

    async def _selection_plan(
        self,
        ctx: AuthContext,
        agent_id: UUID,
        run_id: UUID,
        number: int,
        data: ImprovementSelection,
    ) -> SelectionPlan:
        run, iteration, inputs = await self._finished_round(ctx, agent_id, run_id, number)
        assert iteration.batch_id is not None
        batch = await authoring_repo.get_batch(
            self.db, iteration.batch_id, organization_id=ctx.organization_id
        )
        if batch is None:
            raise NotFoundError(message="The suggestions are no longer available")
        hunks = await authoring_repo.list_hunks(
            self.db, organization_id=ctx.organization_id, batch_id=batch.id
        )
        pending = {h.id for h in hunks if h.status == HunkStatus.PENDING.value}
        if not set(data.hunk_ids) <= pending:
            raise BadRequestError(message="Select pending changes from this round only")
        projected, count = await self._candidate(
            inputs.agent, run, iteration, hunk_ids=data.hunk_ids
        )
        skills = await self.authoring.projected_skills(ctx, batch.id, hunk_ids=data.hunk_ids)
        quote = await self.evals.estimate(
            ctx,
            agent_id,
            self._eval_request(inputs, run),
            candidate_spec=projected,
            candidate_skills=skills,
            baseline_spec=AgentSpec.model_validate(inputs.agent.draft_spec),
            scoring=DatasetScoring.model_validate(run.pinned_scoring),
            exclude_conversations=batch.evidence_conversation_ids,
            judge_version_id=run.judge_version_id,
            judge_pinned=True,
            proposal_check=await self._check_record(ctx, run, iteration, batch, count),
        )
        total = (quote.total_usd + quote.rerun_ceiling_usd) * (1 + rules.INCONCLUSIVE_RERUNS)
        spent = await improvement_repo.spent(self.db, run.id, organization_id=ctx.organization_id)
        org_left = await self.evals._org_left(ctx)
        return SelectionPlan(
            run,
            iteration,
            SelectionEstimate(
                suggestions=count,
                total_usd=total,
                candidate_hash=spec_hash(projected, skills),
                affordable=rules.affordable(spent=spent, step_estimate=total, budget=run.budget_usd)
                and (org_left is None or total <= org_left),
            ),
        )

    async def estimate_selection(
        self,
        ctx: AuthContext,
        agent_id: UUID,
        run_id: UUID,
        number: int,
        data: ImprovementSelection,
    ) -> SelectionEstimate:
        return (await self._selection_plan(ctx, agent_id, run_id, number, data)).quote

    async def check_selection(
        self,
        ctx: AuthContext,
        agent_id: UUID,
        run_id: UUID,
        number: int,
        data: SelectionConsent,
    ) -> ImprovementRead:
        """Queue the chosen changes only after consent to their hash and full price.

        Prior combined and attribution checks remain in the round's history.
        Excluded suggestions stay undecided; accepting the session applies only
        its measured selection through normal authoring decisions.
        """
        await self._require_may_continue(ctx, agent_id)
        if await agent_repo.lock(self.db, agent_id, organization_id=ctx.organization_id) is None:
            raise NotFoundError(message="Agent not found")
        existing = await self._row(ctx, agent_id, run_id, lock=True)
        if Status(existing.status).active:
            current = await improvement_repo.get_iteration(
                self.db, organization_id=ctx.organization_id, run_id=run_id, number=number
            )
            if (
                current is not None
                and current.included_hunk_ids is not None
                and set(current.included_hunk_ids) == set(data.hunk_ids)
                and current.candidate_spec_hash == data.candidate_hash
            ):
                return await self._read(ctx, existing)
            raise ConcurrentChangeError(
                message="This session is already running a step",
                details={"improvement_run_id": str(existing.id)},
            )
        plan = await self._selection_plan(ctx, agent_id, run_id, number, data)
        run, iteration, quote = plan.session, plan.iteration, plan.quote
        if quote.candidate_hash != data.candidate_hash or quote.total_usd != data.estimate_usd:
            raise ConcurrentChangeError(
                message="The selected changes or their estimate changed; review them again"
            )
        if not quote.affordable:
            raise PaymentRequiredError(
                message="The complete selected check exceeds the remaining budget"
            )
        if await improvement_repo.has_active_check(
            self.db, run.id, organization_id=ctx.organization_id
        ):
            raise ConcurrentChangeError(message="Wait for the current checks to finish")
        await improvement_repo.update_iteration(
            self.db,
            iteration=iteration,
            values={
                "included_hunk_ids": list(data.hunk_ids),
                "candidate_spec_hash": quote.candidate_hash,
                "previous_eval_run_ids": list(
                    dict.fromkeys(
                        [
                            *iteration.previous_eval_run_ids,
                            *iteration.eval_run_ids,
                            *(UUID(value) for value in iteration.attribution_eval_run_ids.values()),
                        ]
                    )
                ),
                "eval_run_ids": [],
                "attribution_eval_run_ids": {},
                "verdict": None,
                "verdict_detail": None,
                "ended_at": None,
            },
        )
        await improvement_repo.update_run(
            self.db,
            run=run,
            values={
                "iteration": number,
                "error": None,
                "error_code": None,
                "error_params": None,
            },
        )
        await self._take_over(ctx, run)
        await self._audit(
            run,
            "selection_confirmed",
            actor_user_id=ctx.subject_id,
            step_estimate_usd=quote.total_usd,
            quote_hash=quote.candidate_hash,
        )
        await self._move(run, rules.Transition(Status.RUNNING, Stage.EVALUATING))
        return await self._read(ctx, run)

    async def _finished_round(
        self,
        ctx: AuthContext,
        agent_id: UUID,
        run_id: UUID,
        number: int,
        *,
        allow_knowledge_only: bool = False,
    ) -> tuple[ImprovementRun, ImprovementIteration, Inputs]:
        await self.authoring._editable(ctx, agent_id)
        self.authoring._require_runs_view(ctx)
        run = await self._row(ctx, agent_id, run_id, lock=True)
        if run.status not in {Status.READY, Status.STOPPED}:
            raise BadRequestError(message="Checks are available after the session finishes")
        await self.ensure_current(ctx, run_id, allow_finished=True)
        iteration = await improvement_repo.get_iteration(
            self.db, organization_id=run.organization_id, run_id=run.id, number=number
        )
        knowledge_only = (
            allow_knowledge_only
            and run.status == Status.STOPPED
            and run.stop_reason == StopReason.KNOWLEDGE_ONLY
        )
        if iteration is None or (
            not knowledge_only and (iteration.batch_id is None or iteration.verdict is None)
        ):
            raise NotFoundError(message="A measured round is not available")
        inputs = await self._inputs(
            ctx,
            agent_id,
            ImprovementTarget(
                dataset_id=run.dataset_id if run.suite_id is None else None, suite_id=run.suite_id
            ),
        )
        return run, iteration, inputs

    async def _attribution_changes(
        self, ctx: AuthContext, run: ImprovementRun, iteration: ImprovementIteration, inputs: Inputs
    ) -> list[tuple[UUID, AgentSpec, Decimal]]:
        assert iteration.batch_id is not None
        baseline = AgentSpec.model_validate(inputs.agent.draft_spec)
        hunks = await authoring_repo.list_hunks(
            self.db, organization_id=run.organization_id, batch_id=iteration.batch_id
        )
        changes: list[tuple[UUID, AgentSpec, Decimal]] = []
        for hunk in hunks:
            if hunk.status != HunkStatus.PENDING.value or (
                iteration.included_hunk_ids is not None
                and hunk.id not in iteration.included_hunk_ids
            ):
                continue
            authoring_hunks.refuse_quoted_credentials([hunk])
            candidate, skipped = authoring_hunks.projection(baseline, [hunk])
            if skipped:
                raise ConcurrentChangeError(message="A change no longer applies to the base")
            estimate = await self.evals.estimate(
                ctx,
                run.agent_id,
                self._eval_request(inputs, run),
                candidate_spec=candidate,
                candidate_skills=authoring_hunks.projected_skills([hunk]),
                baseline_spec=baseline,
                scoring=DatasetScoring.model_validate(run.pinned_scoring),
                judge_version_id=run.judge_version_id,
                judge_pinned=True,
            )
            changes.append((hunk.id, candidate, estimate.total_usd + estimate.rerun_ceiling_usd))
        if not changes:
            raise BadRequestError(message="No pending changes can be attributed")
        return changes

    async def estimate_attribution(
        self, ctx: AuthContext, agent_id: UUID, run_id: UUID, number: int
    ) -> AttributionEstimate:
        run, iteration, inputs = await self._attribution_target(ctx, agent_id, run_id, number)
        if iteration.attribution_eval_run_ids:
            return AttributionEstimate(
                changes=len(iteration.attribution_eval_run_ids),
                total_usd=Decimal(0),
                affordable=True,
                already_started=True,
            )
        changes = await self._attribution_changes(ctx, run, iteration, inputs)
        total = sum((price for _, _, price in changes), Decimal(0))
        spent = await improvement_repo.spent(self.db, run_id, organization_id=run.organization_id)
        org_left = await self.evals._org_left(ctx)
        return AttributionEstimate(
            changes=len(changes),
            total_usd=total,
            affordable=rules.affordable(spent=spent, step_estimate=total, budget=run.budget_usd)
            and (org_left is None or total <= org_left),
            already_started=False,
        )

    async def start_attribution(
        self,
        ctx: AuthContext,
        agent_id: UUID,
        run_id: UUID,
        number: int,
        consent: AttributionConsent,
    ) -> ImprovementRead:
        await self._require_may_continue(ctx, agent_id)
        run, iteration, inputs = await self._attribution_target(ctx, agent_id, run_id, number)
        if iteration.attribution_eval_run_ids:
            return await self._read(ctx, run)
        if await improvement_repo.has_active_check(
            self.db, run_id, organization_id=ctx.organization_id
        ):
            raise ConcurrentChangeError(message="Another check is still running")
        changes = await self._attribution_changes(ctx, run, iteration, inputs)
        total = sum((price for _, _, price in changes), Decimal(0))
        if total > consent.estimate_usd:
            raise ConcurrentChangeError(
                message="The attribution estimate changed; review it again",
                details={"estimate_usd": str(total)},
            )
        spent = await improvement_repo.spent(self.db, run_id, organization_id=run.organization_id)
        org_left = await self.evals._org_left(ctx)
        if not rules.affordable(spent=spent, step_estimate=total, budget=run.budget_usd) or (
            org_left is not None and total > org_left
        ):
            raise PaymentRequiredError(message="Attribution exceeds the remaining budget")
        assert iteration.batch_id is not None
        batch = await authoring_repo.get_batch(
            self.db, iteration.batch_id, organization_id=run.organization_id
        )
        assert batch is not None
        evidence_ids = list(
            {*(run.chat_evidence_run_ids or []), *await self.authoring.evidence_run_ids(ctx, batch)}
        )
        ids: dict[str, str] = {}
        for hunk_id, candidate, _ in changes:
            hunk = await authoring_repo.get_hunk(
                self.db, hunk_id, organization_id=run.organization_id
            )
            assert hunk is not None
            child = await self.evals.start(
                ctx,
                run.agent_id,
                self._eval_request(inputs, run),
                candidate_spec=candidate,
                candidate_skills=authoring_hunks.projected_skills([hunk]),
                baseline_spec=AgentSpec.model_validate(inputs.agent.draft_spec),
                scoring=DatasetScoring.model_validate(run.pinned_scoring),
                exclude_conversations=batch.evidence_conversation_ids,
                judge_version_id=run.judge_version_id,
                judge_pinned=True,
                proposal_check=ProposalCheckRecord(
                    source_room_ids=batch.source_room_ids or [],
                    kind="agent",
                    base_version=None,
                    on_draft=True,
                    suggestions=1,
                    improvement_run_id=run.id,
                    evidence_run_ids=evidence_ids,
                    attempt_holdout=iteration.holdout_case_ids,
                ),
            )
            ids[str(hunk_id)] = str(child.id)
        await improvement_repo.update_iteration(
            self.db, iteration=iteration, values={"attribution_eval_run_ids": ids}
        )
        await self._take_over(ctx, run)
        await self._audit(run, "attribution_started", actor_user_id=ctx.subject_id)
        return await self._read(ctx, run)
