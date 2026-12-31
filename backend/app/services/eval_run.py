"""Eval runs: an agent answering every case of a dataset version, and how it compares.

A person starts a run from an agent: a dataset version, a candidate (a published
version or the draft), the environment whose test connections the cases use, and
optionally several models and a baseline in the same run. Nothing runs until the
estimate has been shown and the run is started; starting refuses before anything
is written when the estimate would take the agent or the organization past what
it has left this month.

Every case is then an ordinary agent run - stamped `eval`, budget-checked before
each model call, recorded in Activity - executed in the background by
:mod:`app.services.eval_run_worker` and scored by the scoring service.

The comparison follows the rules a decision can rest on:

* a run that backs a decision (`purpose=gate`) runs its baseline in the same run,
  because providers drift between days; a recent matching baseline may stand in;
* a case that flipped is rerun, so regressions are reported confirmed or not;
* the verdict rests on confirmed flips alone, and a pass rate on each case's
  settled outcome - the majority of its attempts;
* two sides scored by different scoring or a different judge do not compare;
* quality and efficiency are separate axes.

Callers beyond the HTTP API - suites, the promotion gate, the authoring
assistant - start runs through :meth:`EvalRunService.start` with their own
`purpose`, scoring override or candidate spec, and read the verdict through
:meth:`EvalRunService.compare`.
"""

import hashlib
import json
import logging
from collections import defaultdict
from collections.abc import AsyncGenerator, Callable, Collection, Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime, timedelta
from decimal import ROUND_CEILING, Decimal
from functools import partial
from itertools import batched
from typing import Literal
from uuid import UUID

from anyio import from_thread, to_thread
from pydantic import TypeAdapter, ValidationError
from pydantic_ai.usage import RunUsage
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities import all_capabilities
from app.agents.capabilities.budget import price_request
from app.agents.capabilities.context import ContextBody
from app.agents.capabilities.skills import SkillBody, SkillBodyFile
from app.agents.spec import AgentSpec
from app.agents.system_agents import JUDGE, refuse_system_agent, steps
from app.core.config import settings
from app.core.currency import sum_usd
from app.core.exceptions import (
    AuthorizationError,
    BadRequestError,
    ConcurrentChangeError,
    NotFoundError,
    PaymentRequiredError,
    RateLimitError,
)
from app.core.field_errors import refused_field
from app.core.permissions import Perm
from app.db.models.agent import Agent, AgentStatus, AgentVersion
from app.db.models.case_score import CaseScore
from app.db.models.dataset import Dataset, DatasetCase, DatasetVersion
from app.db.models.eval_run import (
    ArmRole,
    ArmSource,
    AttemptFault,
    CaseAttemptStatus,
    EvalRun,
    EvalRunArm,
    EvalRunCase,
    EvalRunPurpose,
    EvalRunStatus,
)
from app.db.models.eval_suite import EvalSuiteTrigger
from app.db.models.skill_version import SkillFork, SkillVersion
from app.repositories import (
    agent_repo,
    agent_run_repo,
    authoring_repo,
    context_repo,
    dataset_repo,
    eval_run_repo,
    eval_suite_repo,
    member_repo,
    organization_repo,
    skill_version_repo,
)
from app.repositories.authoring import EvidenceInputs
from app.repositories.eval_run import RunExecution
from app.schemas.dataset import StoredCaseContent
from app.schemas.eval_run import (
    ArmEstimate,
    ArmSkillVersionRead,
    ArmSummaryRead,
    CaseFlipRead,
    ComparisonSide,
    CriterionMoveRead,
    EfficiencyRead,
    EvalAttemptRead,
    EvalCallRead,
    EvalCaseLinkRead,
    EvalCaseList,
    EvalCaseRead,
    EvalComparisonRead,
    EvalOutcomeRead,
    EvalRunArmRead,
    EvalRunEstimate,
    EvalRunList,
    EvalRunRead,
    EvalRunRequest,
    EvalRunSuiteRead,
    EvalStability,
    EvalUngradedCaseRead,
    FamilyMoveRead,
    ImprovementMeasurement,
    InvalidReasonCode,
    ProposalCheckRecord,
    RoutingErrorRead,
)
from app.schemas.eval_threshold import EvalSuiteCheck, EvalSuiteCheckRead, EvalSuiteJudged
from app.schemas.scoring import CaseScoreRead, DatasetScoring, ReviewReevaluation
from app.services import authoring_hunks, rate_limit
from app.services.agent_registry import (
    AgentRegistryService,
    PublishedCandidate,
    UnpublishedCandidate,
    delegation_binding,
)
from app.services.authz import Action, AgentTarget, AuthorizationService, PrincipalService
from app.services.authz.types import Principal
from app.services.background_jobs import enqueue
from app.services.dataset import DatasetService
from app.services.eval_comparison import (
    ArmSummary,
    Attempt,
    CaseState,
    Criterion,
    CriterionComparison,
    FamilyMove,
    Flip,
    Grades,
    Outcome,
    PairedCase,
    PairedGrades,
    compare_criteria,
    criteria_count,
    efficiency,
    families,
    flips_by_tag,
    grades,
    quality_verdict,
    settle,
    summarize,
)
from app.services.eval_suite_threshold import judge
from app.services.improvement_data import CaseIdentity, measurable, measurement
from app.services.improvement_states import NOISY_SPREAD_QUESTIONS, NOISY_UNSTABLE_SHARE
from app.services.model_profile import ModelProfileService
from app.services.notifications import NotificationService
from app.services.room import hidden_room_sources
from app.services.scorers import JUDGE_PROMPT_VERSION
from app.services.scoring import readable_bases, ungraded, with_readable_knowledge
from app.services.spend import month_start, organization_monthly_spend
from app.worker.jobs import RUN_EVAL, RunEval

logger = logging.getLogger(__name__)

Admission = Literal["none", "keep", "refuse"]
"""How a read takes the comparison admission: not at all, keeping what it has when
busy, or refused when busy."""

_CENT = Decimal("0.000001")

EXPECTED_RERUN_SHARE = Decimal("0.5")
"""The share of its rerun ceiling a compared run is expected to spend.

The ceiling asks every case that can be asked again. A run asks again only the
cases whose outcome, or an unsettled family of criteria, flipped: in measured
paired runs that was 0.53 to 0.80 of the cases, so about half of the ceiling.
"""


def expected_cost(
    first_answers: Decimal, rerun_ceiling: Decimal, *, purpose: EvalRunPurpose, compared: bool
) -> Decimal:
    """What a run most likely costs: its first answers and the reruns it expects.

    A stability run asks every first answer again. A run with nothing to compare
    with asks nothing again, whatever its ceiling reserves.
    """
    if purpose is EvalRunPurpose.STABILITY:
        return first_answers + rerun_ceiling
    if not compared:
        return first_answers
    return first_answers + (rerun_ceiling * EXPECTED_RERUN_SHARE).quantize(_CENT)


def _requests(spec: AgentSpec) -> int:
    """How many model requests one answer is priced at with no history to go by."""
    tools = {definition.id: definition for definition in all_capabilities()}
    calls_tools = bool(spec.mcp_servers or spec.subagents) or any(
        binding.enabled
        and (definition := tools.get(binding.id)) is not None
        and bool(definition.effective_tools(binding.tool_overrides))
        for binding in spec.capabilities
    )
    return 1 + settings.EVAL_FALLBACK_TOOL_ROUNDS if calls_tools else 1


def scoring_hash(scoring: DatasetScoring) -> str:
    """A fingerprint of the scoring a run used: equal only when every setting is."""
    content = scoring.model_dump(mode="json")
    # A frozen default and an inherited prompt describe the same grader. Keep
    # the legacy null representation so stored baselines remain comparable.
    if content["judge"]["instructions"] == JUDGE.instructions:
        content["judge"]["instructions"] = None
    # An absent scope and an empty one both mean every case; preserve stored hashes.
    for criterion in content["judge"]["criteria"]:
        if not criterion["tags"]:
            del criterion["tags"]
    # A check that names no family scores as it did before families existed.
    for check in content["checks"]["defaults"]:
        # Original monetary terms describe a threshold; they do not change what it grades.
        check.pop("monetary_input", None)
        check.pop("monetary_term", None)
        if check.get("family") is None:
            check.pop("family", None)
    canonical = json.dumps(content, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def held_out_cases(run: EvalRun) -> frozenset[UUID] | None:
    """The cases a measured run's verdict is read on, or None for a run that keeps none aside."""
    if run.proposal_check is None:
        return None
    measured = ProposalCheckRecord.model_validate(run.proposal_check).measurement
    return None if measured is None else frozenset(measured.holdout_case_ids)


def _held_out_count(record: ProposalCheckRecord | None) -> int | None:
    measured = None if record is None else record.measurement
    return None if measured is None else len(measured.holdout_case_ids)


def _fresh_candidates(arms: Sequence[ArmEstimate]) -> int:
    return sum(arm.role == ArmRole.CANDIDATE and arm.basis != "cached" for arm in arms)


def _embedding_share(record: ProposalCheckRecord | None, *, cases: int, candidates: int) -> Decimal:
    """One candidate answer's part of a knowledge check's embedding searches.

    Rounded up to the stored precision, so the answers it prices never reserve
    less than their searches cost. Nothing for a run that searches no draft.
    """
    if record is None or record.knowledge is None or not cases or not candidates:
        return Decimal(0)
    return (record.knowledge.embedding_estimate_usd / (cases * candidates)).quantize(
        _CENT, rounding=ROUND_CEILING
    )


def spec_hash(
    spec: AgentSpec,
    skill_bodies: Mapping[UUID, SkillBody] | None = None,
    context_bodies: Mapping[UUID, ContextBody] | None = None,
) -> str:
    """A fingerprint of a spec, equal for equal specs whatever order their keys were written in.

    Skill and context bodies served in place of the stored ones are part of what
    an arm runs, so they are part of its fingerprint when there are any.
    """
    content: dict[str, object] = spec.model_dump(mode="json")
    if skill_bodies:
        content = {"spec": content, "skills": _bodies_json(skill_bodies)}
    if context_bodies:
        content = {"spec": content, "contexts": _bodies_json(context_bodies)}
    canonical = json.dumps(content, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def _bodies_json(
    bodies: Mapping[UUID, SkillBody] | Mapping[UUID, ContextBody],
) -> dict[str, dict[str, object]]:
    return {
        str(key): {
            "description": body.description,
            "content": body.content,
            **({"name": body.name} if body.name is not None else {}),
            **(
                {"resources": [asdict(file) for file in body.resources]}
                if isinstance(body, SkillBody) and body.resources is not None
                else {}
            ),
            **(
                {"fork_id": str(body.fork_id)}
                if isinstance(body, SkillBody) and body.fork_id is not None
                else {}
            ),
            **({"over_pin": True} if isinstance(body, SkillBody) and body.over_pin else {}),
        }
        for key, body in bodies.items()
    }


def skill_body_from_json(body: Mapping[str, object]) -> SkillBody:
    """A projected skill body as `_bodies_json` stored it."""
    files = body.get("resources")
    return SkillBody(
        description=TypeAdapter(str).validate_python(body["description"]),
        content=TypeAdapter(str).validate_python(body["content"]),
        name=TypeAdapter(str | None).validate_python(body.get("name")),
        resources=None
        if files is None
        else tuple(TypeAdapter(list[SkillBodyFile]).validate_python(files)),
        fork_id=TypeAdapter(UUID | None).validate_python(body.get("fork_id")),
        over_pin=TypeAdapter(bool).validate_python(body.get("over_pin", False)),
    )


def attempt_state(attempt: EvalRunCase, score: CaseScore | None) -> CaseState:
    """How an attempt came out - the one reading every count, gate and flip rests on.

    A person's verdict comes before the scorers'. An attempt the agent crashed
    on failed; one the infrastructure failed on is incomplete, as is a failed
    attempt that predates recording whose failure it was. An answer nothing
    grades - no scorer applied, or the only one that could is the judge and AI
    assistance is off - is ungraded; one a scorer erred on, or the judge was
    refused for, is incomplete, since grading it again can settle it.
    """
    if attempt.status == CaseAttemptStatus.FAILED.value:
        return (
            CaseState.FAILED if attempt.fault == AttemptFault.AGENT.value else CaseState.INCOMPLETE
        )
    if attempt.status != CaseAttemptStatus.DONE.value:
        return CaseState.INCOMPLETE
    if score is None:
        return CaseState.UNGRADED
    verdict = score.human_passed if score.human_passed is not None else score.passed
    if verdict is not None:
        return CaseState.PASSED if verdict else CaseState.FAILED
    required = [result for result in score.results if result.get("required")]
    if not required or any(result.get("reason_code") == "ai_assistance_off" for result in required):
        return CaseState.UNGRADED
    return CaseState.INCOMPLETE


def attempt_outcome(attempt: EvalRunCase, score: CaseScore | None) -> Outcome:
    """Pass, fail, or undecided, as `attempt_state` reads the attempt."""
    state = attempt_state(attempt, score)
    if state in (CaseState.PASSED, CaseState.FAILED):
        return state is CaseState.PASSED
    return None


def _check_type(check: object) -> str | None:
    return check.get("type") if isinstance(check, dict) else None


def decidable(case: DatasetCase, scoring: DatasetScoring) -> bool:
    """Whether a required scorer has something to decide this case on.

    A check needs a check to apply, the trajectory an expected call, and the
    judge - for a rubric, a reference answer or a judge check - needs AI
    assistance on.
    """
    checks, trajectory = scoring.checks, scoring.trajectory
    judge, reference = scoring.judge, scoring.reference
    kinds = [
        *(_check_type(check.model_dump(by_alias=True)) for check in checks.defaults),
        *(_check_type(check) for check in case.checks),
    ]
    if checks.enabled and checks.required:
        if any(kind != "judge" for kind in kinds):
            return True
        if "judge" in kinds:
            return True
    if trajectory.enabled and trajectory.required and case.expected_tool_calls:
        return True
    return (
        (reference.enabled and reference.required and bool(case.reference_answer))
        or (
            judge.enabled
            and any(
                criterion.required
                and (not criterion.tags or set(criterion.tags).intersection(case.tags))
                for criterion in judge.criteria
            )
        )
        # A counter-example is always a required criterion of whichever judges it.
        or (bool(case.counter_example) and (judge.enabled or reference.enabled))
    )


def scoring_refusal(
    scoring: DatasetScoring, cases: Sequence[DatasetCase]
) -> BadRequestError | None:
    """Why no case of this version could be decided, or `None` when one can.

    A run whose every case ends undecided spends money to say nothing.
    """
    if any(decidable(case, scoring) for case in cases):
        return None
    return BadRequestError(
        message=(
            "Nothing in this dataset's scoring can decide a case. Add a check, an "
            "expected tool call, or enable the judge."
        ),
        details={"reason": "no_scorer"},
    )


MAX_FAMILY_CRITERIA = 50
"""Criterion names a family lists; a dataset's per-case checks can put hundreds in one."""


def _family_read(move: FamilyMove) -> FamilyMoveRead:
    read = FamilyMoveRead(
        family=move.family,
        criteria=list(move.criteria[:MAX_FAMILY_CRITERIA]),
        cases=move.cases,
        baseline_passed=move.baseline_passed,
        candidate_passed=move.candidate_passed,
        fixed=move.fixed,
        broken=move.broken,
        fixed_confirmed=move.fixed_confirmed,
        broken_confirmed=move.broken_confirmed,
        p_value=move.p_value,
        settled=move.settled,
        better=move.better,
        worse=move.worse,
    )
    read._members = move.criteria
    return read


def family_move(read: FamilyMoveRead) -> FamilyMove:
    """A family as a comparison returned it, back as the rules read it: every criterion
    counted in it, where the comparison still holds them, not only those it shows."""
    return FamilyMove(
        family=read.family,
        criteria=read._members or tuple(read.criteria),
        cases=read.cases,
        baseline_passed=read.baseline_passed,
        candidate_passed=read.candidate_passed,
        fixed=read.fixed,
        broken=read.broken,
        fixed_confirmed=read.fixed_confirmed,
        broken_confirmed=read.broken_confirmed,
        p_value=read.p_value,
        settled=read.settled,
    )


type CaseGrades = tuple[Grades, tuple[Grades, ...], dict[Criterion, str]]
"""One case on one arm: its first answer's grades, its reruns', and the families named."""


async def compare_batches(
    batches: AsyncGenerator[list[tuple[UUID, PairedGrades]]],
    *,
    each: Callable[[UUID, PairedGrades], None] | None = None,
) -> CriterionComparison:
    """Criteria and families compared over paired batches, `each` seeing every case.

    The scratch work runs on a worker thread; database reads resume on this event
    loop one bounded batch at a time, never on the SQLite thread.
    """

    def paired_grades() -> Iterator[PairedGrades]:
        while (batch := from_thread.run(anext, batches, None)) is not None:
            for case_id, pair in batch:
                if each is not None:
                    each(case_id, pair)
                yield pair

    try:
        return await to_thread.run_sync(
            partial(compare_criteria, alpha=settings.EVAL_SIGNIFICANCE), paired_grades()
        )
    finally:
        await batches.aclose()


@dataclass(frozen=True)
class ArmPlan:
    """One arm as it will run: what, on which model, and whether it is reused."""

    role: ArmRole
    source: ArmSource
    version: AgentVersion | None
    spec: AgentSpec
    model_profile_id: UUID | None
    model_label: str
    cached: tuple[EvalRunArm, EvalRun] | None = None
    skill_bodies: Mapping[UUID, SkillBody] = field(default_factory=dict)
    context_bodies: Mapping[UUID, ContextBody] = field(default_factory=dict)
    skill_versions: Mapping[str, str] | None = None
    """The stored skill versions the spec is served, by skill; `None` when it binds none."""


def _uses_grading(scoring: DatasetScoring, cases: Sequence[DatasetCase]) -> bool:
    """Case/default judge checks use the same paid judge as rubric and reference criteria."""
    return (
        scoring.judge.enabled
        or scoring.reference.enabled
        or (
            scoring.checks.enabled
            and (
                any(check.type == "judge" for check in scoring.checks.defaults)
                or any(check.get("type") == "judge" for case in cases for check in case.checks)
            )
        )
    )


@dataclass(frozen=True)
class RunPlan:
    """Everything a run is, decided before it is estimated or written."""

    agent: Agent
    dataset: Dataset
    dataset_version: DatasetVersion
    cases: list[DatasetCase]
    scoring: DatasetScoring
    scoring_hash: str
    arms: list[ArmPlan]
    environment_id: UUID | None
    purpose: EvalRunPurpose
    paired: bool
    baseline_run_id: UUID | None
    reruns: int
    from_recordings: bool
    live_reads: bool
    judged: bool
    judge_version_id: UUID | None = None
    judge_pinned: bool = False
    missing_baseline: int | None = None
    """The version the candidate would be measured against, when no earlier run
    of it can stand as the baseline."""
    ungraded: int = 0
    """Cases no required scorer can decide, which leave the result inconclusive."""
    excluded_case_ids: list[UUID] = field(default_factory=list)
    not_asked: int = 0
    """Of the excluded cases, the ones a sample of named questions did not pick."""


@dataclass(frozen=True)
class RunPrices:
    """Frozen per-side answer prices, including reused sides, and one paid grading."""

    answers: tuple[Decimal, ...]
    grade: Decimal


@dataclass(frozen=True)
class Incomparable:
    """Why two sides cannot be compared: the code a client translates, and the sentence."""

    code: InvalidReasonCode
    text: str


@dataclass(frozen=True)
class Baseline:
    """What a candidate arm is compared with, and whether it ran beside it.

    `here` is this run's own arm standing in for a reused one: its first answers
    are the earlier run's, and the cases that flipped are asked of it again in
    this run, so both sides confirm a flip the same day.
    """

    arm: EvalRunArm
    run: EvalRun
    paired: bool
    here: EvalRunArm | None = None


def _summary_read(summary: ArmSummary) -> ArmSummaryRead:
    return ArmSummaryRead(
        cases=summary.cases,
        passed=summary.passed,
        failed=summary.failed,
        incomplete=summary.incomplete,
        ungraded=summary.ungraded,
        crashed=summary.crashed,
        pass_rate=summary.pass_rate,
        first_pass_rate=summary.first_pass_rate,
        cost_usd=summary.cost_usd,
        cost_per_pass_usd=summary.cost_per_pass,
        avg_tokens=summary.avg_tokens,
        p50_ms=summary.p50_ms,
        p95_ms=summary.p95_ms,
        criteria_passed=summary.criteria_passed,
        criteria_graded=summary.criteria_graded,
        partial_credit=summary.partial_credit,
    )


def _counted(graded: Grades) -> list[int] | None:
    """A case's first answer as `[passed, decided]` criteria, for a person to read."""
    counted = criteria_count(graded)
    return None if counted is None else list(counted)


def _attempt(
    attempt: EvalRunCase,
    score: CaseScore | None,
    tags: Sequence[str],
    reruns: Sequence[Outcome] = (),
) -> Attempt:
    tokens = (
        None
        if attempt.input_tokens is None and attempt.output_tokens is None
        else (attempt.input_tokens or 0) + (attempt.output_tokens or 0)
    )
    state = attempt_state(attempt, score)
    return Attempt(
        outcome=attempt_outcome(attempt, score),
        ungraded=state is CaseState.UNGRADED,
        crashed=state is CaseState.FAILED and attempt.status == CaseAttemptStatus.FAILED.value,
        cost_usd=attempt.cost_usd,
        tokens=tokens,
        latency_ms=attempt.latency_ms,
        tags=tuple(tags),
        reruns=tuple(reruns),
        by_person=score is not None and score.human_passed is not None,
        criteria=None if score is None else criteria_count(grades(score.results)),
    )


def _skill_check_stage(run: EvalRun) -> bool:
    return (
        run.proposal_check is not None
        and ProposalCheckRecord.model_validate(run.proposal_check).skill_check_id is not None
    )


class EvalRunService:
    """Estimating, starting, cancelling, reading and comparing eval runs."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.registry = AgentRegistryService(db)
        self.datasets = DatasetService(db)
        self.models = ModelProfileService(db)

    async def served_skill_versions(self, ctx: Principal, spec: AgentSpec) -> dict[str, str] | None:
        """The stored version of each skill the spec and its inline specialists are served.

        A skill's text is not part of the agent version that binds it: an agent on
        main reads whatever main's newest version is when it runs. So two runs of
        one agent version answered from the same skill text only when these match.
        Keyed by reader and skill - `":<skill>"` for the agent, `"<specialist>:<skill>"`
        for an inline specialist - since each may bind the skill differently. A
        published delegate is another agent with versions of its own, and is not read.
        """
        from app.agents.capabilities.subagents import SubagentsConfig
        from app.services.skills import SkillService

        readers = [("", spec.skill_ids, spec.skill_bindings)]
        binding = delegation_binding(spec)
        if binding is not None:
            try:
                inline = SubagentsConfig.model_validate(binding.config).inline
            except ValidationError:
                inline = []
            readers += [(item.name, item.skill_ids, item.skill_bindings) for item in inline]
        served: dict[str, str] = {}
        skills = SkillService(self.db)
        for reader, skill_ids, bindings in readers:
            for skill in await skills.resolve_for_agent(ctx, skill_ids, bindings=bindings):
                if skill.latest_version_id is not None:
                    served[f"{reader}:{skill.id}"] = str(skill.latest_version_id)
        return served or None

    async def forget_moved_skills(self, ctx: Principal | None, run: EvalRun) -> None:
        """Unmark the arms of a finished run whose skills moved while it answered.

        `skill_versions` is what lets an arm stand in as a cached baseline, and it is
        read when the run is planned; the runner reads each skill's newest version when
        a case runs. An arm whose skills advanced in between answered with a mix, so it
        stands for no versions: `{}`, which no lookup asks for. Without a context to
        read with - the starter left - nothing is assumed and every arm is unmarked.
        """
        for arm in await eval_run_repo.list_arms(
            self.db, [run.id], organization_id=run.organization_id
        ):
            if not arm.skill_versions:
                continue
            if ctx is not None:
                if arm.agent_version_id is not None:
                    version = await agent_repo.get_version(
                        self.db, arm.agent_version_id, organization_id=run.organization_id
                    )
                    spec = None if version is None else AgentSpec.model_validate(version.spec)
                else:
                    spec = AgentSpec.model_validate(arm.spec)
                if spec is not None and await self.served_skill_versions(ctx, spec) == dict(
                    arm.skill_versions
                ):
                    continue
            await eval_run_repo.update_arm(self.db, arm=arm, values={"skill_versions": {}})

    async def plan(
        self,
        ctx: Principal,
        agent_id: UUID,
        request: EvalRunRequest,
        *,
        purpose: EvalRunPurpose = EvalRunPurpose.MANUAL,
        scoring: DatasetScoring | None = None,
        judge_version_id: UUID | None = None,
        judge_pinned: bool = False,
        candidate_spec: AgentSpec | None = None,
        exclude_conversations: Sequence[UUID] = (),
        candidate_skills: Mapping[UUID, SkillBody] | None = None,
        candidate_contexts: Mapping[UUID, ContextBody] | None = None,
        baseline_spec: AgentSpec | None = None,
        baseline_skills: Mapping[UUID, SkillBody] | None = None,
        baseline_contexts: Mapping[UUID, ContextBody] | None = None,
    ) -> RunPlan:
        """Decide what a run is, refusing anything that could not or should not run.

        `scoring` is a suite's override of the dataset's own. `candidate_spec`
        runs a spec the caller built - the authoring assistant's projection -
        and the caller has already decided they may: it is validated against
        the caller's access like a draft, and attributed to no version.
        `exclude_conversations` leaves out the cases taken from those
        conversations - a proposal's own evidence - and the baseline then runs
        fresh beside the candidate, so both sides answer the same cases.
        `candidate_skills` serves proposed skill bodies on the candidate in place
        of the stored ones, so a skill change is measured with the agent held still;
        `candidate_contexts` does the same for context files. `baseline_spec`
        runs the draft as the baseline in place of a version - the caller has
        checked it may read the draft - and is never served from a cached run.
        A case anonymised after its person was erased is always left out: it asks
        a placeholder, so an answer to it measures nothing until its curator
        rewrites it.

        Raises:
            NotFoundError: The agent, dataset or environment cannot be reached.
            AuthorizationError: A caller without `runs:view` - every start and
                estimate is refused, whatever grants they hold - or one running
                the draft without edit access to it.
            BadRequestError: An empty dataset version or one whose every case was anonymised, scoring that decides
                nothing, an unpublished agent asked for a version, or a
                baseline with no earlier version to be.
        """
        from app.services.authz import EvalTarget

        if (
            not AuthorizationService()
            .decide(
                ctx,
                Action.EVALS_VIEW,
                EvalTarget(organization_id=ctx.organization_id),
            )
            .allowed
        ):
            # Checked before the grants: a run is paid for, and somebody who
            # could not read it or cancel it should not be able to start one.
            raise AuthorizationError(
                message="Starting an eval needs runs:view", details={"permission": "runs:view"}
            )
        dataset = await self.datasets.get(ctx, request.dataset_id, perm=Perm.DATASETS_RUN)
        dataset_version = await self._dataset_version(ctx, dataset, request.dataset_version)
        cases = await dataset_repo.list_cases(
            self.db, dataset_version.id, organization_id=ctx.organization_id, limit=None
        )
        if not cases:
            raise BadRequestError(
                message=f"Version {dataset_version.number} of '{dataset.name}' holds no cases",
                details={"dataset_id": dataset.id, "version": dataset_version.number},
            )
        anonymised = [case.case_id for case in cases if case.anonymised_at is not None]
        if anonymised:
            cases = [case for case in cases if case.anonymised_at is None]
            if not cases:
                raise BadRequestError(
                    message=(
                        f"Every case of '{dataset.name}' version {dataset_version.number} was "
                        "anonymised when the person it was taken from was erased. Rewrite or "
                        "remove those cases first."
                    ),
                    details={
                        "dataset_id": dataset.id,
                        "anonymised": len(anonymised),
                        "reason": "only_anonymised",
                    },
                )
        left_out = set(exclude_conversations)
        selected_ids = None if request.case_ids is None else set(request.case_ids)
        if selected_ids is not None and selected_ids - {case.case_id for case in cases}:
            raise BadRequestError(
                message="The selected questions are not available in this dataset version"
            )
        evidence = {case.case_id for case in cases if case.source_conversation_id in left_out}
        unselected = (
            set()
            if selected_ids is None
            else {case.case_id for case in cases if case.case_id not in selected_ids} - evidence
        )
        excluded = [case.case_id for case in cases if case.case_id in evidence | unselected]
        if excluded:
            cases = [case for case in cases if case.case_id not in excluded]
            if not cases:
                raise BadRequestError(
                    message=(
                        f"Every case of '{dataset.name}' was taken from the conversations "
                        "this change was derived from, so none can measure it. Add cases "
                        "from other conversations, or pick another dataset."
                    ),
                    details={
                        "dataset_id": dataset.id,
                        "excluded": len(excluded),
                        "reason": "all_evidence",
                    },
                )
        config = scoring or DatasetScoring.model_validate(dataset.scoring)
        if not judge_pinned and config.judge.instructions is None:
            config = config.model_copy(deep=True)
            config.judge.instructions = JUDGE.instructions
        refusal = scoring_refusal(config, cases)
        if refusal is not None:
            raise refusal

        agent = await self.registry.get(ctx, agent_id, perm=Perm.AGENTS_RUN)
        if agent.status == AgentStatus.ARCHIVED.value:
            raise BadRequestError(
                message=f"Agent '{agent.name}' is archived", details={"agent_id": agent.id}
            )
        # A system agent answers its caller's prompt in JSON, never a person's
        # question, so a dataset's questions measure nothing about it.
        refuse_system_agent(agent, action="an eval of its own answers")
        source, version, spec = await self._candidate(ctx, agent, request, candidate_spec)
        candidates = [
            replace(
                await self._arm(
                    ctx,
                    agent,
                    role=ArmRole.CANDIDATE,
                    projected_skills=candidate_skills,
                    projected_contexts=candidate_contexts,
                    source=source,
                    version=version,
                    spec=spec,
                    model_profile_id=profile_id,
                    environment_id=request.environment_id,
                ),
                skill_bodies=dict(candidate_skills or {}),
                context_bodies=dict(candidate_contexts or {}),
            )
            for profile_id in (request.model_profile_ids or [spec.model_profile_id])
        ]
        if request.stability:
            if request.paired_baseline or request.baseline_run_id is not None:
                raise refused_field(
                    "stability", "A stability run compares nothing, so it takes no baseline"
                )
            if request.reruns == 0:
                raise refused_field("reruns", "A stability run asks every case at least twice")
            purpose = EvalRunPurpose.STABILITY
        paired = request.paired_baseline or purpose is EvalRunPurpose.GATE
        if request.baseline_run_id is not None:
            await self._earlier_baseline(ctx, request.baseline_run_id, agent, dataset, paired)
        hashed = scoring_hash(config)
        arms = list(candidates)
        if paired:
            baseline_version = (
                None
                if baseline_spec is not None
                else await self._baseline_version(ctx, agent, request, source, version)
            )
            measured = (
                AgentSpec.model_validate(baseline_version.spec)
                if baseline_version is not None
                else baseline_spec
            )
            assert measured is not None
            profile_id = (
                request.model_profile_ids[0]
                if request.model_profile_ids
                else measured.model_profile_id
            )
            baseline = await self._arm(
                ctx,
                agent,
                role=ArmRole.BASELINE,
                projected_skills=baseline_skills,
                projected_contexts=baseline_contexts,
                source=ArmSource.VERSION if baseline_version is not None else ArmSource.DRAFT,
                version=baseline_version,
                spec=measured,
                model_profile_id=profile_id,
                environment_id=request.environment_id,
            )
            baseline = replace(
                baseline,
                skill_bodies=dict(baseline_skills or {}),
                context_bodies=dict(baseline_contexts or {}),
            )
            # A projected body is no stored version a cached arm could have read, so
            # neither side is taken from the cache.
            cached = (
                None
                if candidate_skills or candidate_contexts or baseline_skills or baseline_contexts
                else await self._cached(
                    ctx,
                    agent=agent,
                    dataset=dataset,
                    dataset_version=dataset_version,
                    arm=baseline,
                    scoring_hash=hashed,
                    execution=RunExecution(
                        environment_id=request.environment_id,
                        from_recordings=request.from_recordings,
                        live_reads=request.live_reads,
                    ),
                    judged=_uses_grading(config, cases),
                    judge_id=config.judge.agent_id,
                    judge_version_id=judge_version_id,
                    judge_pinned=judge_pinned,
                    excluded=excluded,
                )
            )
            arms.append(baseline if cached is None else replace(baseline, cached=cached))
        missing: int | None = None
        if not paired and purpose is not EvalRunPurpose.STABILITY:
            execution = RunExecution(
                environment_id=request.environment_id,
                from_recordings=request.from_recordings,
                live_reads=request.live_reads,
            )
            earlier, missing = (
                (await self._named_earlier(ctx, request.baseline_run_id), None)
                if request.baseline_run_id is not None
                else await self._default_earlier(
                    ctx,
                    agent,
                    dataset,
                    source,
                    version,
                    scoring_hash=hashed,
                    execution=execution,
                    judged=_uses_grading(config, cases),
                    judge_id=config.judge.agent_id,
                    judge_version_id=judge_version_id,
                    judge_pinned=judge_pinned,
                )
            )
            if earlier is not None:
                arms.append(earlier)
        reruns = (
            (1 if purpose is EvalRunPurpose.STABILITY else settings.EVAL_RERUNS)
            if request.reruns is None
            else request.reruns
        )
        if reruns == 0 and any(arm.role is ArmRole.BASELINE for arm in arms):
            needs = (
                "A run measured against a baseline needs at least one rerun: a change is "
                "confirmed only when both sides repeat it."
            )
            if request.reruns is not None:
                raise refused_field("reruns", needs)
            raise BadRequestError(
                message=f"{needs} EVAL_RERUNS is 0 on this deployment.",
                details={"reason": "no_reruns"},
            )
        return RunPlan(
            agent=agent,
            dataset=dataset,
            dataset_version=dataset_version,
            cases=cases,
            scoring=config,
            scoring_hash=hashed,
            arms=arms,
            environment_id=request.environment_id,
            purpose=purpose,
            paired=paired,
            baseline_run_id=request.baseline_run_id,
            reruns=reruns,
            from_recordings=request.from_recordings,
            live_reads=request.live_reads,
            judged=_uses_grading(config, cases),
            judge_version_id=judge_version_id,
            judge_pinned=judge_pinned,
            missing_baseline=missing,
            ungraded=sum(1 for case in cases if not decidable(case, config)),
            excluded_case_ids=excluded,
            not_asked=len(unselected),
        )

    async def _named_earlier(self, ctx: Principal, run_id: UUID) -> ArmPlan:
        """The candidate an earlier run measured, standing in as this run's baseline."""
        earlier = await self._readable(ctx, run_id)
        arms = await eval_run_repo.list_arms(
            self.db, [earlier.id], organization_id=ctx.organization_id
        )
        first = next(arm for arm in arms if arm.role == ArmRole.CANDIDATE.value)
        reused = await self._reuse(ctx, first, earlier)
        if reused is None:
            raise BadRequestError(
                message="The version that run measured is gone, so it cannot be asked again",
                details={"baseline_run_id": run_id},
            )
        return reused

    async def _default_earlier(
        self,
        ctx: Principal,
        agent: Agent,
        dataset: Dataset,
        source: ArmSource,
        version: AgentVersion | None,
        *,
        scoring_hash: str,
        execution: RunExecution,
        judged: bool,
        judge_id: UUID | None,
        judge_version_id: UUID | None = None,
        judge_pinned: bool = False,
    ) -> tuple[ArmPlan | None, int | None]:
        """The last run of the version before the candidate that can stand as its baseline.

        Before a version, the one before it; before a draft or a projection, what
        is published. Only a run of that version as published - its model, no
        proposed body, every case - graded the way this run will be, by the judge
        and prompt that grade now, and executed the same way: anything else would
        measure a difference nobody made. With none, the version it would have
        been, so the caller can offer to run it.
        """
        if source is ArmSource.VERSION:
            assert version is not None
            previous = await agent_repo.version_before(
                self.db,
                agent_id=agent.id,
                number=version.version,
                organization_id=ctx.organization_id,
            )
        elif agent.current_version_id is not None:
            previous = await agent_repo.get_version(
                self.db, agent.current_version_id, organization_id=ctx.organization_id
            )
        else:
            previous = None
        if previous is None:
            return None, None
        spec = AgentSpec.model_validate(previous.spec)
        found = await eval_run_repo.latest_arm(
            self.db,
            organization_id=ctx.organization_id,
            agent_id=agent.id,
            dataset_id=dataset.id,
            agent_version_id=previous.id,
            model_profile_id=spec.model_profile_id,
            scoring_hash=scoring_hash,
            execution=execution,
            skill_versions=await self.served_skill_versions(ctx, spec),
        )
        if (
            found is None
            or await hidden_room_sources(self.db, ctx, found[1].source_room_ids)
            or not await self._graded_as_now(
                ctx,
                found[0],
                judged=judged,
                judge_id=judge_id,
                judge_version_id=judge_version_id,
                judge_pinned=judge_pinned,
            )
        ):
            return None, previous.version
        return await self._reuse(ctx, found[0], found[1]), None

    async def _reuse(self, ctx: Principal, arm: EvalRunArm, run: EvalRun) -> ArmPlan | None:
        """An earlier run's arm as this run's baseline: its first answers kept, its
        flipped cases asked again here. None when its version is gone."""
        if arm.source == ArmSource.VERSION.value:
            if arm.agent_version_id is None:
                return None
            version = await agent_repo.get_version(
                self.db, arm.agent_version_id, organization_id=ctx.organization_id
            )
            # The reference is set null when the version goes.
            assert version is not None
            spec = AgentSpec.model_validate(version.spec)
        else:
            version = None
            spec = AgentSpec.model_validate(arm.spec)
        return ArmPlan(
            role=ArmRole.BASELINE,
            source=ArmSource(arm.source),
            version=version,
            spec=spec,
            model_profile_id=arm.model_profile_id,
            model_label=arm.model_label,
            cached=(arm, run),
            skill_versions=arm.skill_versions,
            skill_bodies={
                UUID(key): skill_body_from_json(body)
                for key, body in (arm.skill_bodies or {}).items()
            },
            context_bodies={
                UUID(key): ContextBody(
                    description=body["description"],
                    content=body["content"],
                    name=TypeAdapter(str | None).validate_python(body.get("name")),
                )
                for key, body in (arm.context_bodies or {}).items()
            },
        )

    async def _earlier_baseline(
        self, ctx: Principal, run_id: UUID, agent: Agent, dataset: Dataset, paired: bool
    ) -> None:
        """Refuse an earlier run a candidate cannot be measured against."""
        if paired:
            raise BadRequestError(
                message="Measure against a baseline run beside the candidate or an earlier run, not both",
                details={"baseline_run_id": run_id},
            )
        earlier = await self._readable(ctx, run_id)
        if earlier.status != EvalRunStatus.COMPLETED.value:
            raise BadRequestError(
                message="A baseline must be a run that completed",
                details={"baseline_run_id": run_id},
            )
        if earlier.agent_id != agent.id or earlier.dataset_id != dataset.id:
            raise BadRequestError(
                message="A baseline must be a run of the same agent on the same dataset",
                details={"baseline_run_id": run_id},
            )

    async def _dataset_version(
        self, ctx: Principal, dataset: Dataset, number: int | None
    ) -> DatasetVersion:
        wanted = number or dataset.latest_version
        version = (
            await dataset_repo.get_version(
                self.db, dataset.id, wanted, organization_id=ctx.organization_id
            )
            if wanted
            else None
        )
        if version is None:
            raise BadRequestError(
                message=(
                    f"'{dataset.name}' has no cases yet"
                    if not wanted
                    else f"'{dataset.name}' has no version {wanted}"
                ),
                details={"dataset_id": dataset.id, "version": number},
            )
        return version

    async def _candidate(
        self,
        ctx: Principal,
        agent: Agent,
        request: EvalRunRequest,
        candidate_spec: AgentSpec | None,
    ) -> tuple[ArmSource, AgentVersion | None, AgentSpec]:
        if candidate_spec is not None:
            return ArmSource.EXPLICIT, None, candidate_spec
        if request.candidate == "draft":
            # The draft is the editors' work in progress; running it is reading it.
            decision = await AuthorizationService(self.db).authorize(
                ctx,
                Action.AGENTS_EDIT,
                AgentTarget(agent_id=agent.id, row=agent),
            )
            if not decision.allowed:
                raise AuthorizationError(
                    message="Running the draft needs edit access to the agent",
                    details={"agent_id": agent.id},
                )
            return ArmSource.DRAFT, None, AgentSpec.model_validate(agent.draft_spec)
        version = await self._version(ctx, agent, request.version)
        return ArmSource.VERSION, version, AgentSpec.model_validate(version.spec)

    async def _version(self, ctx: Principal, agent: Agent, number: int | None) -> AgentVersion:
        if number is not None:
            version = await agent_repo.get_version_by_number(
                self.db, agent_id=agent.id, number=number, organization_id=ctx.organization_id
            )
        elif agent.current_version_id is not None:
            version = await agent_repo.get_version(
                self.db, agent.current_version_id, organization_id=ctx.organization_id
            )
        else:
            raise BadRequestError(
                message=f"Agent '{agent.name}' has not been published yet; run its draft instead",
                details={"agent_id": agent.id},
            )
        if version is None:
            raise BadRequestError(
                message=f"Agent '{agent.name}' has no version {number}",
                details={"agent_id": agent.id, "version": number},
            )
        return version

    async def _baseline_version(
        self,
        ctx: Principal,
        agent: Agent,
        request: EvalRunRequest,
        source: ArmSource,
        version: AgentVersion | None,
    ) -> AgentVersion:
        """The version a candidate is measured against: named, or the obvious one.

        A draft or a projection is measured against what is published now; a
        version against the one before it.
        """
        if request.baseline_version is not None:
            return await self._version(ctx, agent, request.baseline_version)
        if source is not ArmSource.VERSION:
            return await self._version(ctx, agent, None)
        assert version is not None
        previous = await agent_repo.version_before(
            self.db, agent_id=agent.id, number=version.version, organization_id=ctx.organization_id
        )
        if previous is None:
            raise BadRequestError(
                message=(
                    f"Version {version.version} of '{agent.name}' is its first; there is no "
                    "earlier version to run as a baseline"
                ),
                details={"agent_id": agent.id, "version": version.version},
            )
        return previous

    async def _arm(
        self,
        ctx: Principal,
        agent: Agent,
        *,
        role: ArmRole,
        source: ArmSource,
        version: AgentVersion | None,
        spec: AgentSpec,
        model_profile_id: UUID | None,
        environment_id: UUID | None,
        projected_skills: Mapping[UUID, SkillBody] | None = None,
        projected_contexts: Mapping[UUID, ContextBody] | None = None,
    ) -> ArmPlan:
        """One arm, checked now rather than at its first case.

        The same resolution a case's run will make: the environment must be the
        agent's, an unpublished spec must validate for the caller, and the model
        must resolve - so a run that cannot start is refused before it is
        written, not after it has been estimated and consented to.
        """
        candidate = (
            PublishedCandidate(version.id)
            if version is not None
            else UnpublishedCandidate(
                spec, skill_bodies=projected_skills or {}, context_bodies=projected_contexts or {}
            )
        )
        try:
            await self.registry.get_candidate_spec(
                ctx, agent.id, candidate, environment_id=environment_id
            )
        except BadRequestError as exc:
            if version is not None or not exc.details or "problems" not in exc.details:
                raise
            raise BadRequestError(
                message="The draft cannot be evaluated", details=exc.details
            ) from exc
        model = await self.models.resolve(ctx, profile_id=model_profile_id or spec.model_profile_id)
        return ArmPlan(
            role=role,
            source=source,
            version=version,
            spec=spec,
            model_profile_id=model_profile_id or spec.model_profile_id,
            model_label=model.label,
            skill_versions=await self.served_skill_versions(ctx, spec),
        )

    async def _judge_model(
        self, ctx: Principal, judge: Agent, *, version_id: UUID | None = None
    ) -> UUID | None:
        """The model the judge grades on: the one its published spec names."""
        selected = version_id or judge.current_version_id
        version = (
            await agent_repo.get_version(self.db, selected, organization_id=ctx.organization_id)
            if selected is not None
            else None
        )
        return AgentSpec.model_validate(version.spec).model_profile_id if version else None

    async def _judge_steps(
        self, ctx: Principal, judge: Agent, *, version_id: UUID | None = None
    ) -> int:
        """How many model requests one grading by the judge is priced at."""
        selected = version_id or judge.current_version_id
        version = (
            await agent_repo.get_version(self.db, selected, organization_id=ctx.organization_id)
            if selected is not None
            else None
        )
        return steps(AgentSpec.model_validate(version.spec)) if version else 1

    async def _judge_agent(self, ctx: Principal, judge_id: UUID | None) -> Agent | None:
        """The agent that grades a dataset: the judge it names, or the default one."""
        if judge_id is not None:
            return await agent_repo.get(self.db, judge_id, organization_id=ctx.organization_id)
        return await agent_repo.get_system(
            self.db, organization_id=ctx.organization_id, key=JUDGE.key
        )

    async def _cached(
        self,
        ctx: Principal,
        *,
        agent: Agent,
        dataset: Dataset,
        dataset_version: DatasetVersion,
        arm: ArmPlan,
        scoring_hash: str,
        execution: RunExecution,
        judged: bool,
        judge_id: UUID | None,
        judge_version_id: UUID | None = None,
        judge_pinned: bool = False,
        excluded: Collection[UUID] = (),
    ) -> tuple[EvalRunArm, EvalRun] | None:
        """A completed baseline arm that may stand in for running this one.

        Only one that matches on everything the comparison holds constant: the
        version - or for a draft, its exact fingerprint - and the skill versions
        it was served, the dataset version, the cases left out, the model, the
        scoring, the environment whose test connections answered and whether
        recordings did - and the judge, whose published version and prompt must
        be the ones that graded every case, or no judge at all when none would
        grade now. Every first answer must be in and scored: a reused arm's cases
        are never asked again, so a hole in it would read as a case nobody changed.
        No context file it binds may have changed since that run was made.

        A draft baseline is what an improvement session measures each attempt
        against; while the draft is unchanged, its answers from the session's
        previous check serve the next one, and so do a published version's from a
        run of its own when the draft is still that version's spec.
        """
        since = datetime.now(UTC) - timedelta(hours=settings.EVAL_BASELINE_CACHE_HOURS)
        if arm.version is None:
            found = await eval_run_repo.latest_draft_arm(
                self.db,
                organization_id=ctx.organization_id,
                agent_id=agent.id,
                dataset_id=dataset.id,
                spec_hash=spec_hash(arm.spec),
                dataset_version_id=dataset_version.id,
                model_profile_id=arm.model_profile_id,
                scoring_hash=scoring_hash,
                skill_versions=arm.skill_versions,
                execution=execution,
                since=since,
                excluded_case_ids=excluded,
            )
        elif excluded:
            return None
        else:
            found = await eval_run_repo.latest_arm(
                self.db,
                organization_id=ctx.organization_id,
                agent_id=agent.id,
                dataset_id=dataset.id,
                agent_version_id=arm.version.id,
                dataset_version_id=dataset_version.id,
                model_profile_id=arm.model_profile_id,
                scoring_hash=scoring_hash,
                skill_versions=arm.skill_versions,
                execution=execution,
                since=since,
            )
        if (
            found is None
            or await hidden_room_sources(self.db, ctx, found[1].source_room_ids)
            or not await self._contexts_unchanged(ctx, arm.spec, found[1].created_at)
        ):
            return None
        attempts = await eval_run_repo.list_arm_cases(
            self.db, found[0].id, organization_id=ctx.organization_id
        )
        if any(
            attempt.status != CaseAttemptStatus.DONE.value or attempt.case_score_id is None
            for attempt in attempts
            if attempt.attempt == 0
        ):
            return None
        graded = await self._graded_as_now(
            ctx,
            found[0],
            judged=judged,
            judge_id=judge_id,
            judge_version_id=judge_version_id,
            judge_pinned=judge_pinned,
            attempts=attempts,
        )
        return found if graded else None

    async def _contexts_unchanged(self, ctx: Principal, spec: AgentSpec, since: datetime) -> bool:
        """Whether every context file `spec` binds is still as it was at `since`.

        A bound file's body is read live at every answer, so answers given before an
        edit, or to a file since removed, were given to other text.
        """
        bound = set(spec.context_ids)
        files = await context_repo.get_many(
            self.db, list(bound), organization_id=ctx.organization_id
        )
        return len(files) == len(bound) and all(
            (file.updated_at or file.created_at) <= since for file in files.values()
        )

    async def _graded_as_now(
        self,
        ctx: Principal,
        arm: EvalRunArm,
        *,
        judged: bool,
        judge_id: UUID | None,
        judge_version_id: UUID | None = None,
        judge_pinned: bool = False,
        attempts: Sequence[EvalRunCase] | None = None,
    ) -> bool:
        """Whether an earlier arm was graded by the judge, and the prompt, that would
        grade it now - or by no judge, when none would."""
        if attempts is None:
            attempts = await eval_run_repo.list_arm_cases(
                self.db, arm.id, organization_id=ctx.organization_id
            )
        judge = await self._judge_agent(ctx, judge_id)
        scores = await eval_run_repo.scores(
            self.db,
            [a.case_score_id for a in attempts if a.case_score_id is not None],
            organization_id=ctx.organization_id,
        )
        pinned = {
            (score.judge.get("agent_version_id"), score.judge.get("prompt_version") or 1)
            for score in scores.values()
            if score.judge is not None and not _judge_graded_nothing(score)
        }
        selected = (
            judge_version_id if judge_pinned else (judge.current_version_id if judge else None)
        )
        current = str(selected) if selected is not None else None
        return pinned == ({(current, JUDGE_PROMPT_VERSION)} if judged else set())

    async def estimate(
        self,
        ctx: Principal,
        agent_id: UUID,
        request: EvalRunRequest,
        *,
        purpose: EvalRunPurpose = EvalRunPurpose.MANUAL,
        scoring: DatasetScoring | None = None,
        judge_version_id: UUID | None = None,
        judge_pinned: bool = False,
        candidate_spec: AgentSpec | None = None,
        exclude_conversations: Sequence[UUID] = (),
        candidate_skills: Mapping[UUID, SkillBody] | None = None,
        candidate_contexts: Mapping[UUID, ContextBody] | None = None,
        baseline_spec: AgentSpec | None = None,
        baseline_skills: Mapping[UUID, SkillBody] | None = None,
        baseline_contexts: Mapping[UUID, ContextBody] | None = None,
        proposal_check: ProposalCheckRecord | None = None,
        held_out: int | None = None,
    ) -> EvalRunEstimate:
        """What a run would cost, against what the agent and organization have left.

        `proposal_check` is what a check of the authoring assistant's proposal
        would measure, returned beside the estimate so both sides can be named.
        `held_out` prices a measured run whose cases kept aside are known only
        as a count; a proposal check's own measurement takes its place.
        """
        plan = await self.plan(
            ctx,
            agent_id,
            request,
            purpose=purpose,
            scoring=scoring,
            judge_version_id=judge_version_id,
            judge_pinned=judge_pinned,
            candidate_spec=candidate_spec,
            exclude_conversations=exclude_conversations,
            candidate_skills=candidate_skills,
            candidate_contexts=candidate_contexts,
            baseline_spec=baseline_spec,
            baseline_skills=baseline_skills,
            baseline_contexts=baseline_contexts,
        )
        if proposal_check is not None:
            proposal_check = proposal_check.model_copy(
                update={
                    "measurement": await self.improvement_measurement(
                        ctx,
                        plan,
                        evidence_run_ids=proposal_check.evidence_run_ids,
                        evidence_input_hashes=proposal_check.evidence_input_hashes,
                        evidence_conversations=exclude_conversations,
                        holdout=proposal_check.attempt_holdout,
                    )
                }
            )
            held_out = _held_out_count(proposal_check)
        estimate = self._knowledge_cost(
            await self._estimate(ctx, plan, held_out=held_out), proposal_check
        )
        proposal_check = self._priced_check(proposal_check, estimate)
        return estimate.model_copy(update={"proposal_check": proposal_check})

    @staticmethod
    def _priced_check(
        record: ProposalCheckRecord | None, estimate: EvalRunEstimate
    ) -> ProposalCheckRecord | None:
        """Freeze each arm's replacement price, with its share of judge work and searches."""
        if record is None:
            return None
        fresh = sum(arm.basis != "cached" for arm in estimate.arms)
        judge = (
            estimate.judge_usd / (estimate.cases * fresh)
            if fresh and estimate.cases
            else Decimal(0)
        )
        searches = _embedding_share(
            record, cases=estimate.cases, candidates=_fresh_candidates(estimate.arms)
        )
        return record.model_copy(
            update={
                "answer_estimates_usd": [
                    arm.cost_per_case_usd
                    + judge
                    + (searches if arm.role == ArmRole.CANDIDATE else Decimal(0))
                    if arm.basis != "cached"
                    else Decimal(0)
                    for arm in estimate.arms
                ]
            }
        )

    @staticmethod
    def _knowledge_cost(
        estimate: EvalRunEstimate, record: ProposalCheckRecord | None
    ) -> EvalRunEstimate:
        if record is None or record.knowledge is None:
            return estimate
        extra = record.knowledge.embedding_estimate_usd
        repeats = record.knowledge.embedding_rerun_ceiling_usd
        candidates = _fresh_candidates(estimate.arms)
        share = _embedding_share(record, cases=estimate.cases, candidates=candidates)
        if share:
            # Each candidate answer is priced at its share rounded up, so the run
            # accepts what those prices add up to, not the unrounded estimate.
            rounded = share * estimate.cases * candidates
            repeats = (repeats * rounded / extra).quantize(_CENT, rounding=ROUND_CEILING)
            extra = rounded
        agent_after = (
            None if estimate.agent_after_usd is None else estimate.agent_after_usd - extra - repeats
        )
        org_after = (
            None if estimate.org_after_usd is None else estimate.org_after_usd - extra - repeats
        )
        return estimate.model_copy(
            update={
                "total_usd": estimate.total_usd + extra,
                "rerun_ceiling_usd": estimate.rerun_ceiling_usd + repeats,
                "expected_usd": estimate.expected_usd
                + extra
                + (repeats * EXPECTED_RERUN_SHARE).quantize(_CENT),
                "agent_after_usd": agent_after,
                "org_after_usd": org_after,
                "affordable": estimate.affordable
                and (agent_after is None or agent_after >= 0)
                and (org_after is None or org_after >= 0),
            }
        )

    async def improvement_measurement(
        self,
        ctx: Principal,
        plan: RunPlan,
        *,
        evidence_run_ids: Sequence[UUID],
        evidence_conversations: Sequence[UUID],
        evidence_input_hashes: Collection[str] = (),
        holdout: Collection[UUID] | None = None,
    ) -> ImprovementMeasurement:
        """The questions a check learns from and is measured on, by the dataset's stored
        partition or, given `holdout`, by an attempt's own draw. A case whose input hashes
        to one of `evidence_input_hashes` is a copy of a question learned from elsewhere,
        and is not measured."""
        cases, sources = await self._identities(
            ctx,
            plan,
            evidence_run_ids=evidence_run_ids,
            evidence_conversations=evidence_conversations,
            holdout=holdout,
        )
        return measurement(
            cases,
            evidence_inputs=sources.inputs,
            evidence_run_ids=sources.run_ids,
            evidence_hashes=evidence_input_hashes,
            already_excluded=plan.excluded_case_ids,
        )

    async def improvement_measurable(
        self,
        ctx: Principal,
        plan: RunPlan,
        *,
        evidence_run_ids: Sequence[UUID],
        evidence_conversations: Sequence[UUID],
    ) -> set[UUID]:
        """The questions an attempt's check could measure, whichever it keeps aside."""
        cases, sources = await self._identities(
            ctx,
            plan,
            evidence_run_ids=evidence_run_ids,
            evidence_conversations=evidence_conversations,
            holdout=None,
        )
        return measurable(cases, evidence_inputs=sources.inputs, evidence_run_ids=sources.run_ids)

    async def _identities(
        self,
        ctx: Principal,
        plan: RunPlan,
        *,
        evidence_run_ids: Sequence[UUID],
        evidence_conversations: Sequence[UUID],
        holdout: Collection[UUID] | None,
    ) -> tuple[list[CaseIdentity], EvidenceInputs]:
        sources = await authoring_repo.evidence_inputs(
            self.db,
            organization_id=ctx.organization_id,
            run_ids=evidence_run_ids,
            conversation_ids=evidence_conversations,
        )
        if sources.truncated:
            raise BadRequestError(
                message="The proposal's evidence is too large to isolate its test safely. Request a new proposal.",
                details={"reason": "evidence_too_large"},
            )
        cases = [
            CaseIdentity(
                case.case_id,
                case.improvement_partition
                if holdout is None
                else ("holdout" if case.case_id in holdout else "train"),
                case.input,
                case.source_run_id,
                decidable(case, plan.scoring),
            )
            for case in plan.cases
        ]
        return cases, sources

    @staticmethod
    def _measurement(run: EvalRun) -> ImprovementMeasurement | None:
        return (
            None
            if run.proposal_check is None
            else ProposalCheckRecord.model_validate(run.proposal_check).measurement
        )

    async def _per_case(
        self,
        ctx: Principal,
        agent_id: UUID,
        model_label: str | None,
        profile_id: UUID | None = None,
        *,
        requests: int = 1,
        reads: int = 0,
    ) -> tuple[Decimal, bool]:
        """What one case costs: this agent's recent runs on the model, or - with
        no history - `requests` typical requests at the model's own price, reading
        `reads` tokens more, or a flat guess for a model nothing prices. The flag
        says whether it was history."""
        average = await agent_run_repo.average_cost(
            self.db,
            organization_id=ctx.organization_id,
            agent_id=agent_id,
            model_label=model_label,
            sample=settings.EVAL_ESTIMATE_SAMPLE,
        )
        if average is not None:
            return average.quantize(_CENT), True
        if profile_id is not None:
            model = await self.models.resolve(ctx, profile_id=profile_id)
            typical = RunUsage(
                input_tokens=settings.EVAL_FALLBACK_INPUT_TOKENS * requests + reads,
                output_tokens=settings.EVAL_FALLBACK_OUTPUT_TOKENS * requests,
            )
            priced = price_request(
                typical,
                model.model,
                model.provider,
                custom_pricing=model.credential.custom_pricing,
                exchange_rates=model.credential.exchange_rates,
            )
            if priced is not None:
                return Decimal(priced).quantize(_CENT), False
        return settings.EVAL_FALLBACK_CASE_COST_USD, False

    async def _projected_input_cost(self, ctx: Principal, arm: ArmPlan) -> Decimal:
        """Reserve the proposed bodies in addition to the historical case price.

        A new skill may be opened during the check, so estimate its whole body.
        Unpriced models use the same fallback rate as an ordinary eval case.
        """
        chars = sum(
            len(body.content) + len(body.description or "")
            for body in [*arm.skill_bodies.values(), *arm.context_bodies.values()]
        )
        if not chars:
            return Decimal(0)
        tokens = (chars + 3) // 4
        if arm.model_profile_id is not None:
            model = await self.models.resolve(ctx, profile_id=arm.model_profile_id)
            priced = price_request(
                RunUsage(input_tokens=tokens, output_tokens=0),
                model.model,
                model.provider,
                custom_pricing=model.credential.custom_pricing,
                exchange_rates=model.credential.exchange_rates,
            )
            if priced is not None:
                return Decimal(priced).quantize(_CENT)
        return (
            settings.EVAL_FALLBACK_CASE_COST_USD
            * Decimal(tokens)
            / settings.EVAL_FALLBACK_INPUT_TOKENS
        ).quantize(_CENT)

    async def _estimate(
        self, ctx: Principal, plan: RunPlan, *, held_out: int | None = None
    ) -> EvalRunEstimate:
        """The run's cost from its sides, its judge and the reruns it may ask.

        `held_out` is how many cases a measured run keeps aside: only those are
        asked again, so only those count towards its rerun ceiling.
        """
        return (await self._priced(ctx, plan, held_out=held_out))[0]

    async def _priced(
        self, ctx: Principal, plan: RunPlan, *, held_out: int | None = None
    ) -> tuple[EvalRunEstimate, RunPrices]:
        """Return the estimate and the exact per-answer prices it used for each side."""
        cases = len(plan.cases)
        asked_again = (
            cases if held_out is None or plan.purpose is EvalRunPurpose.STABILITY else held_out
        )
        arms: list[ArmEstimate] = []
        answers: list[Decimal] = []
        arms_usd = Decimal(0)
        rerun_per_case = Decimal(0)
        for arm in plan.arms:
            per_case, known = await self._per_case(
                ctx,
                plan.agent.id,
                arm.model_label,
                arm.model_profile_id,
                requests=_requests(arm.spec),
            )
            per_case += await self._projected_input_cost(ctx, arm)
            answers.append(per_case)
            # A reused arm's first answers are free, but a case that flips is
            # asked of it again in this run.
            rerun_per_case += per_case
            if arm.cached is not None:
                arms.append(
                    ArmEstimate(
                        role=arm.role,
                        source=arm.source,
                        version_number=arm.version.version if arm.version else None,
                        model_profile_id=arm.model_profile_id,
                        model_label=arm.model_label,
                        cost_per_case_usd=Decimal(0),
                        cost_usd=Decimal(0),
                        basis="cached",
                        cached_from_run_id=arm.cached[1].id,
                        cached_at=arm.cached[1].ended_at,
                    )
                )
                continue
            cost = per_case * cases
            arms_usd += cost
            arms.append(
                ArmEstimate(
                    role=arm.role,
                    source=arm.source,
                    version_number=arm.version.version if arm.version else None,
                    model_profile_id=arm.model_profile_id,
                    model_label=arm.model_label,
                    cost_per_case_usd=per_case,
                    cost_usd=cost,
                    basis="history" if known else "fallback",
                )
            )
        judge_per_case = Decimal(0)
        judge_model: UUID | None = None
        if plan.judged:
            judge = await self._judge_agent(ctx, plan.scoring.judge.agent_id)
            judge_model = plan.scoring.judge.model_profile_id
            if judge_model is None and judge is not None:
                judge_model = await self._judge_model(ctx, judge, version_id=plan.judge_version_id)
            # Its history on the model it is published on, as a side's is: one
            # republished on a dearer model must not be priced at the old one.
            judge_label = (
                (await self.models.resolve(ctx, profile_id=judge_model)).label
                if judge_model is not None
                else None
            )
            if judge is None:
                judge_per_case = settings.EVAL_FALLBACK_CASE_COST_USD
            else:
                # A grading reads the answer it grades, as long as a guessed answer is.
                answer = settings.EVAL_FALLBACK_OUTPUT_TOKENS * max(
                    (_requests(arm.spec) for arm in plan.arms), default=1
                )
                judge_per_case, known = await self._per_case(
                    ctx, judge.id, judge_label, judge_model, reads=answer
                )
                # Its history already holds the searches it made; a guess holds one request.
                if not known:
                    judge_per_case *= await self._judge_steps(
                        ctx, judge, version_id=plan.judge_version_id
                    )
        fresh_arms = sum(1 for arm in plan.arms if arm.cached is None)
        judge_usd = judge_per_case * cases * fresh_arms
        total = arms_usd + judge_usd
        agent_reruns = rerun_per_case * asked_again * plan.reruns
        rerun_ceiling = agent_reruns + judge_per_case * len(plan.arms) * asked_again * plan.reruns

        agent_left = await self._agent_left(ctx, plan)
        org_left = await self._org_left(ctx)
        estimate = EvalRunEstimate(
            cases=cases,
            dataset_version=plan.dataset_version.number,
            arms=arms,
            judge_usd=judge_usd,
            judge_model_profile_id=judge_model,
            total_usd=total,
            rerun_ceiling_usd=rerun_ceiling,
            expected_usd=expected_cost(
                total,
                rerun_ceiling,
                purpose=plan.purpose,
                compared=plan.paired
                or plan.baseline_run_id is not None
                or any(arm.role is ArmRole.BASELINE for arm in plan.arms),
            ),
            agent_remaining_usd=agent_left,
            org_remaining_usd=org_left,
            # The judge bills to its own agent; only the organization pays both.
            agent_after_usd=None if agent_left is None else agent_left - arms_usd - agent_reruns,
            org_after_usd=None if org_left is None else org_left - total - rerun_ceiling,
            affordable=(agent_left is None or arms_usd + agent_reruns <= agent_left)
            and (org_left is None or total + rerun_ceiling <= org_left),
            ungraded_cases=plan.ungraded,
            missing_baseline_version=plan.missing_baseline,
        )
        return estimate, RunPrices(answers=tuple(answers), grade=judge_per_case)

    async def _agent_left(self, ctx: Principal, plan: RunPlan) -> Decimal | None:
        """What the agent has left this month under the cap its runs are held to.

        Every side bills the same agent and is held to the agent's current
        published cap, whatever version or draft it runs. An agent never
        published has none, and each side is then stopped by its own spec's cap,
        so the lowest one decides how far the run gets.
        """
        current = plan.agent.current_version_id
        if current is not None:
            published = (
                await agent_repo.published_budget_caps(self.db, version_ids=[current])
            ).get(current)
            caps = [] if published is None else [published]
        else:
            caps = [
                arm.spec.budget.monthly_usd
                for arm in plan.arms
                if arm.spec.budget and arm.spec.budget.monthly_usd is not None
            ]
        if not caps:
            return None
        cap = min(caps)
        spent = await agent_run_repo.sum_cost_since(
            self.db,
            organization_id=ctx.organization_id,
            since=month_start(),
            agent_id=plan.agent.id,
            include_delegations=True,
        )
        return Decimal(str(cap)) - spent

    async def _org_left(self, ctx: Principal) -> Decimal | None:
        organization = await organization_repo.get_by_id(self.db, ctx.organization_id)
        if organization is None or organization.monthly_budget_usd is None:
            return None
        spent = await organization_monthly_spend(self.db, ctx.organization_id)
        return organization.monthly_budget_usd - spent

    async def start(
        self,
        ctx: Principal,
        agent_id: UUID,
        request: EvalRunRequest,
        *,
        purpose: EvalRunPurpose = EvalRunPurpose.MANUAL,
        scoring: DatasetScoring | None = None,
        judge_version_id: UUID | None = None,
        judge_pinned: bool = False,
        candidate_spec: AgentSpec | None = None,
        exclude_conversations: Sequence[UUID] = (),
        candidate_skills: Mapping[UUID, SkillBody] | None = None,
        candidate_contexts: Mapping[UUID, ContextBody] | None = None,
        baseline_spec: AgentSpec | None = None,
        baseline_skills: Mapping[UUID, SkillBody] | None = None,
        baseline_contexts: Mapping[UUID, ContextBody] | None = None,
        suite: EvalSuiteCheck | None = None,
        proposal_check: ProposalCheckRecord | None = None,
        hold_usd: Decimal | None = None,
    ) -> EvalRunRead:
        """Write a run and hand it to the worker - or refuse it before anything is spent.

        `suite` is the eval suite a check of suggestions runs on, kept on the run
        as it stands now so its read can hold the run to that suite's threshold.
        `proposal_check` is what a check of the authoring assistant's proposal
        measures; the run then sends nothing to review by itself.

        The run keeps the price it is started at - the request's `quoted_usd`, or
        `hold_usd`, a ceiling its caller has already compared with the estimate -
        and its worker starts no work that would take it past that price.

        Raises:
            PaymentRequiredError: The estimate is more than the agent or the
                organization has left this month. Nothing is written.
        """
        plan = await self.plan(
            ctx,
            agent_id,
            request,
            purpose=purpose,
            scoring=scoring,
            judge_version_id=judge_version_id,
            judge_pinned=judge_pinned,
            candidate_spec=candidate_spec,
            exclude_conversations=exclude_conversations,
            candidate_skills=candidate_skills,
            candidate_contexts=candidate_contexts,
            baseline_spec=baseline_spec,
            baseline_skills=baseline_skills,
            baseline_contexts=baseline_contexts,
        )
        if proposal_check is not None:
            proposal_check = proposal_check.model_copy(
                update={
                    "measurement": await self.improvement_measurement(
                        ctx,
                        plan,
                        evidence_run_ids=proposal_check.evidence_run_ids,
                        evidence_input_hashes=proposal_check.evidence_input_hashes,
                        evidence_conversations=exclude_conversations,
                        holdout=proposal_check.attempt_holdout,
                    )
                }
            )
        priced, prices = await self._priced(ctx, plan, held_out=_held_out_count(proposal_check))
        estimate = self._knowledge_cost(priced, proposal_check)
        proposal_check = self._priced_check(proposal_check, estimate)
        searches = _embedding_share(
            proposal_check,
            cases=len(plan.cases),
            candidates=sum(
                arm.role == ArmRole.CANDIDATE and arm.cached is None for arm in plan.arms
            ),
        )
        if request.quoted_usd is not None and estimate.at_most_usd > request.quoted_usd:
            raise ConcurrentChangeError(
                message="This eval now costs more than was quoted; estimate it again",
                details={
                    "estimate_usd": str(estimate.at_most_usd),
                    "quoted_usd": str(request.quoted_usd),
                },
            )
        if not estimate.affordable:
            raise PaymentRequiredError(
                message=(
                    "This eval would cost more than is left in the budget this month. "
                    "Run fewer cases or models, or raise the budget."
                ),
                details={
                    # Money is stringified deliberately: a Decimal encodes to a float.
                    "estimate_usd": str(estimate.total_usd),
                    "agent_remaining_usd": _money(estimate.agent_remaining_usd),
                    "org_remaining_usd": _money(estimate.org_remaining_usd),
                },
            )
        # A check can reuse an earlier arm. Its answers and instructions
        # stay restricted even when all of the new questions are public.
        rooms = list(proposal_check.source_room_ids) if proposal_check is not None else []
        for arm in plan.arms:
            if arm.cached is not None:
                rooms.extend(arm.cached[1].source_room_ids or ())
        if await hidden_room_sources(self.db, ctx, rooms or None):
            raise NotFoundError(message="Evaluation source not found")
        run = EvalRun(
            source_room_ids=list(dict.fromkeys(rooms)) or None,
            agent_id=plan.agent.id,
            dataset_id=plan.dataset.id,
            dataset_version_id=plan.dataset_version.id,
            environment_id=plan.environment_id,
            created_by_user_id=ctx.user_id,
            created_by_api_key_id=ctx.api_key_id,
            status=EvalRunStatus.QUEUED.value,
            purpose=plan.purpose.value,
            paired=plan.paired,
            baseline_run_id=plan.baseline_run_id,
            from_recordings=plan.from_recordings,
            live_reads=plan.live_reads,
            reruns=plan.reruns,
            scoring=plan.scoring.model_dump(mode="json", by_alias=True),
            scoring_hash=plan.scoring_hash,
            judge_version_id=plan.judge_version_id,
            judge_pinned=plan.judge_pinned,
            estimate_usd=estimate.total_usd,
            grading_estimate_usd=prices.grade,
            rerun_ceiling_usd=estimate.rerun_ceiling_usd,
            quoted_usd=min(
                (price for price in (request.quoted_usd, hold_usd) if price is not None),
                default=None,
            ),
            excluded_case_ids=plan.excluded_case_ids,
            suite_check=None if suite is None else suite.model_dump(mode="json"),
            proposal_check=(
                None
                if proposal_check is None
                else proposal_check.model_copy(update={"not_asked": plan.not_asked}).model_dump(
                    mode="json"
                )
            ),
        )
        arms = [
            EvalRunArm(
                role=arm.role.value,
                position=position,
                source=arm.source.value,
                agent_version_id=arm.version.id if arm.version else None,
                version_number=arm.version.version if arm.version else None,
                spec=None if arm.version else arm.spec.model_dump(mode="json"),
                spec_hash=spec_hash(arm.spec, arm.skill_bodies, arm.context_bodies),
                skill_bodies=_bodies_json(arm.skill_bodies) if arm.skill_bodies else None,
                skill_versions=dict(arm.skill_versions) if arm.skill_versions else None,
                context_bodies=_bodies_json(arm.context_bodies) if arm.context_bodies else None,
                model_profile_id=arm.model_profile_id,
                model_label=arm.model_label,
                reused_from_arm_id=arm.cached[0].id if arm.cached else None,
                answer_usd=prices.answers[position]
                + (
                    searches if arm.role == ArmRole.CANDIDATE and arm.cached is None else Decimal(0)
                ),
            )
            for position, arm in enumerate(plan.arms)
        ]
        run = await eval_run_repo.create(
            self.db, organization_id=ctx.organization_id, run=run, arms=arms
        )
        await eval_run_repo.add_cases(
            self.db,
            organization_id=ctx.organization_id,
            cases=[
                EvalRunCase(
                    eval_run_id=run.id,
                    arm_id=arm.id,
                    case_id=case.case_id,
                    case_revision_id=case.id,
                    position=position,
                )
                for arm in arms
                if arm.reused_from_arm_id is None
                for position, case in enumerate(plan.cases)
            ],
        )
        await enqueue(
            self.db,
            RUN_EVAL,
            RunEval(eval_run_id=run.id, organization_id=ctx.organization_id),
            organization_id=ctx.organization_id,
        )
        logger.info("Eval run %s queued: %d case(s), %d arm(s)", run.id, len(plan.cases), len(arms))
        return (await self._reads(ctx, [run]))[0]

    async def cancel(self, ctx: Principal, run_id: UUID) -> EvalRunRead:
        """Stop a run: what has started finishes, nothing else starts.

        Its creator may cancel it, and so may anyone who may edit the agent.
        """
        run = await self._readable(ctx, run_id)
        if run.created_by_user_id != ctx.user_id:
            agent = await self.registry.get(ctx, run.agent_id, perm=Perm.AGENTS_VIEW)
            decision = await AuthorizationService(self.db).authorize(
                ctx,
                Action.AGENTS_EDIT,
                AgentTarget(agent_id=agent.id, row=agent),
            )
            if not decision.allowed:
                raise AuthorizationError(
                    message="Only whoever started this eval, or an editor of the agent, can stop it",
                    details={"eval_run_id": run.id},
                )
        closed = await eval_run_repo.cancel_live(
            self.db, run.id, organization_id=ctx.organization_id, now=datetime.now(UTC)
        )
        if closed:
            from app.services.skill_check import SkillCheckService

            await NotificationService(self.db).eval_run_finished(run)
            await SkillCheckService(self.db).after_run(run.organization_id, run.id)
        return (await self._reads(ctx, [run]))[0]

    async def _readable(self, ctx: Principal, run_id: UUID) -> EvalRun:
        """A run the caller may read: their organization's, its agent and dataset visible."""
        self._require_runs_view(ctx)
        run = await eval_run_repo.get(self.db, run_id, organization_id=ctx.organization_id)
        if run is None or await hidden_room_sources(self.db, ctx, run.source_room_ids):
            raise NotFoundError(message="Eval run not found", details={"eval_run_id": run_id})
        try:
            await self.registry.get(ctx, run.agent_id, perm=Perm.AGENTS_VIEW)
            await self.datasets.get(ctx, run.dataset_id)
            record = (
                None
                if run.proposal_check is None
                else ProposalCheckRecord.model_validate(run.proposal_check)
            )
            if (
                record is not None
                and record.knowledge is not None
                and not record.knowledge.invalidated
            ):
                from app.services.knowledge_gaps import KnowledgeGapService

                await KnowledgeGapService(self.db)._topic(ctx, record.knowledge.topic_id, edit=True)
        except NotFoundError:
            raise NotFoundError(
                message="Eval run not found", details={"eval_run_id": run_id}
            ) from None
        return run

    async def get(
        self, ctx: Principal, run_id: UUID, *, admission: Admission = "none"
    ) -> EvalRunRead:
        """One run, and - for a run of the draft - whether the draft changed since.

        A check of suggestions made on an eval suite also says what that suite
        would have said of it. A check of an agent's suggestions tested the draft
        they would make: the draft changed since once neither the draft nor the
        draft with the suggestions still waiting is what it checked.

        A person's read compares again only under the organization's comparison
        admission: through the API it is refused while the admission is taken
        (`refuse`), and a page that only shows the run keeps the verdicts it has
        (`keep`). The platform's own reads, a job settling a session say, compare
        as they need (`none`).

        Raises:
            RateLimitError: `refuse`, a comparison is due and the admission is taken.
        """
        run = await self._readable(ctx, run_id)
        read = (await self._reads(ctx, [run], admission=admission))[0]
        if run.suite_check is not None:
            suite_check = await self._suite_check(ctx, run, read, admission=admission)
            read = read.model_copy(update={"suite_check": suite_check})
        checked = read.proposal_check is not None and read.proposal_check.kind == "agent"
        tested = next(
            (
                arm
                for arm in read.arms
                if arm.role == ArmRole.CANDIDATE
                and (
                    arm.source == ArmSource.DRAFT or (arm.source == ArmSource.EXPLICIT and checked)
                )
            ),
            None,
        )
        if tested is None:
            return read
        agent = await self.registry.get(ctx, run.agent_id, perm=Perm.AGENTS_VIEW)
        if not await self.registry.may_view_configuration(ctx, agent):
            return read
        draft = AgentSpec.model_validate(agent.draft_spec)
        changed = spec_hash(draft) != tested.spec_hash
        if changed and tested.source == ArmSource.EXPLICIT:
            changed = spec_hash(await self._with_waiting(ctx, agent, draft)) != tested.spec_hash
        return read.model_copy(update={"draft_changed": changed})

    async def _with_waiting(self, ctx: Principal, agent: Agent, draft: AgentSpec) -> AgentSpec:
        """The draft with every suggestion still waiting on it made - what a check measures."""
        org = ctx.organization_id
        batch = await authoring_repo.get_open_batch(self.db, organization_id=org, agent_id=agent.id)
        if batch is None or await hidden_room_sources(self.db, ctx, batch.source_room_ids):
            return draft
        hunks = await authoring_repo.list_hunks(self.db, organization_id=org, batch_id=batch.id)
        return authoring_hunks.projection(draft, hunks)[0]

    async def _suite_check(
        self, ctx: Principal, run: EvalRun, read: EvalRunRead, *, admission: Admission = "none"
    ) -> EvalSuiteCheckRead:
        """The suite's verdict on a completed check, judged as the suite judges its own runs.

        The threshold is the one kept when the check started. Only a run that
        completed is judged; nothing is written to the suite, so the check stays
        out of its history and notifies nobody. Judging again takes the comparison
        admission as `get` does; while it is taken, `keep` shows the verdict kept
        on the run, or none when the run has not been judged yet.

        Raises:
            RateLimitError: `refuse`, the verdict is due and the admission is taken.
        """
        check = EvalSuiteCheck.model_validate(run.suite_check)
        suite = await eval_suite_repo.get(
            self.db, check.suite_id, organization_id=ctx.organization_id
        )
        verdict = EvalSuiteCheckRead(
            suite_id=check.suite_id,
            name=check.name,
            suite_exists=suite is not None and suite.agent_id == run.agent_id,
            status=None,
        )
        if run.status != EvalRunStatus.COMPLETED.value:
            return verdict
        judged = check.judged
        if judged is None or run.outcome_at is None or judged.outcome_at != run.outcome_at:
            if admission == "none":
                judged = await self._judge_suite(ctx, run, read, check)
            else:
                try:
                    async with rate_limit.eval_computation(ctx):
                        judged = await self._judge_suite(ctx, run, read, check)
                except RateLimitError:
                    if admission == "refuse":
                        raise
                    if judged is None:
                        return verdict
        return verdict.model_copy(update={"status": judged.status, "reasons": judged.reasons})

    async def _judge_suite(
        self, ctx: Principal, run: EvalRun, read: EvalRunRead, check: EvalSuiteCheck
    ) -> EvalSuiteJudged:
        """Judge the run as the suite would, and keep the verdict on the run.

        It is kept only while the run's own verdict is still the one it was judged
        from: a person's decision meanwhile drops that one, and the next read judges
        the suite again.
        """
        candidate = next(arm for arm in read.arms if arm.role == ArmRole.CANDIDATE)
        comparison = await self._comparison(ctx, run)
        summary = (
            candidate.summary if self._measurement(run) is None else comparison.candidate_summary
        )
        status, reasons = judge(check.threshold, summary, comparison)
        judged_from = run.outcome_at
        judged = EvalSuiteJudged(
            status=status, reasons=reasons, outcome_at=judged_from or datetime.now(UTC)
        )
        if judged_from is None:
            return judged
        held = await eval_run_repo.lock(self.db, run.id, organization_id=ctx.organization_id)
        if held is not None and held.outcome_at == judged_from:
            kept = check.model_copy(update={"judged": judged})
            await eval_run_repo.update_run(
                self.db, run=held, values={"suite_check": kept.model_dump(mode="json")}
            )
        return judged

    async def arm_spec(self, ctx: Principal, run_id: UUID, arm_id: UUID) -> AgentSpec:
        """The spec one side of a run answered with - what History compares a version with.

        A draft is the editors' work in progress, so reading it takes edit access
        to the agent, as running it did.
        """
        run = await self._readable(ctx, run_id)
        org = ctx.organization_id
        arm = next(
            (
                item
                for item in await eval_run_repo.list_arms(self.db, [run.id], organization_id=org)
                if item.id == arm_id
            ),
            None,
        )
        if arm is None:
            raise NotFoundError(message="Arm not found", details={"arm_id": arm_id})
        agent = await self.registry.get(ctx, run.agent_id, perm=Perm.AGENTS_VIEW)
        decision = await AuthorizationService(self.db).authorize(
            ctx,
            Action.AGENTS_EDIT,
            AgentTarget(agent_id=agent.id, row=agent),
        )
        if not await self.registry.may_view_configuration(ctx, agent) or not decision.allowed:
            raise AuthorizationError(
                message="Reading what a run tested needs configuration and edit access to the agent",
                details={"agent_id": agent.id},
            )
        if arm.spec is not None:
            return AgentSpec.model_validate(arm.spec)
        version = (
            await agent_repo.get_version(self.db, arm.agent_version_id, organization_id=org)
            if arm.agent_version_id is not None
            else None
        )
        if version is None:
            raise NotFoundError(
                message="The version this side ran is gone", details={"arm_id": arm_id}
            )
        return AgentSpec.model_validate(version.spec)

    @staticmethod
    def _require_runs_view(ctx: Principal) -> None:
        from app.services.authz import EvalTarget

        if (
            not AuthorizationService()
            .decide(
                ctx,
                Action.EVALS_VIEW,
                EvalTarget(organization_id=ctx.organization_id),
            )
            .allowed
        ):
            raise AuthorizationError(
                message="Reading eval runs needs runs:view", details={"permission": "runs:view"}
            )

    async def list_for_agent(
        self,
        ctx: Principal,
        agent_id: UUID,
        *,
        draft: Literal["current", "earlier"] | None = None,
        skip: int = 0,
        limit: int = 50,
    ) -> EvalRunList:
        """An agent's runs over the datasets the caller may read, newest first.

        `draft="current"` keeps only the runs that tested the draft as it stands
        now - the same spec hash, whatever order its keys were stored in - a
        check of suggestions since accepted among them. `draft="earlier"` keeps
        the runs that tested another draft since the latest version was
        published: the test the draft has moved away from.
        """
        self._require_runs_view(ctx)
        agent = await self.registry.get(
            ctx, agent_id, perm=Perm.AGENTS_CONFIGURATION if draft is not None else Perm.AGENTS_VIEW
        )
        org = ctx.organization_id
        _, dataset_ids = await eval_run_repo.referenced_ids(
            self.db, organization_id=org, agent_id=agent.id
        )
        readable = sorted(await self._readable_datasets(ctx, dataset_ids))
        if draft is not None:
            base = (
                await agent_repo.newest_version(self.db, agent_id=agent.id, organization_id=org)
                if draft == "earlier"
                else None
            )
            tested = await eval_run_repo.draft_runs(
                self.db,
                agent.id,
                organization_id=org,
                reader_id=ctx.user_id,
                dataset_ids=readable,
                spec_hash=spec_hash(AgentSpec.model_validate(agent.draft_spec)),
                earlier=draft == "earlier",
                since=None if base is None else base.created_at,
            )
            return EvalRunList(
                items=await self._reads(ctx, tested[skip : skip + limit], admission="keep"),
                total=len(tested),
            )
        runs, total = await eval_run_repo.list_for_agent(
            self.db,
            agent.id,
            reader_id=ctx.user_id,
            organization_id=org,
            dataset_ids=readable,
            skip=skip,
            limit=limit,
        )
        return EvalRunList(items=await self._reads(ctx, runs, admission="keep"), total=total)

    async def list_for_dataset(
        self, ctx: Principal, dataset_id: UUID, *, skip: int = 0, limit: int = 50
    ) -> EvalRunList:
        """A dataset's runs over the agents the caller may see, newest first."""
        self._require_runs_view(ctx)
        dataset = await self.datasets.get(ctx, dataset_id)
        org = ctx.organization_id
        agent_ids, _ = await eval_run_repo.referenced_ids(
            self.db, organization_id=org, dataset_id=dataset.id
        )
        agents = await agent_repo.get_many(self.db, sorted(agent_ids), organization_id=org)
        visible = await AuthorizationService(self.db).accessible_ids(
            ctx,
            Action.AGENTS_VIEW,
            list(agents.values()),
        )
        runs, total = await eval_run_repo.list_for_dataset(
            self.db,
            dataset.id,
            reader_id=ctx.user_id,
            organization_id=org,
            agent_ids=sorted(visible),
            skip=skip,
            limit=limit,
        )
        return EvalRunList(items=await self._reads(ctx, runs, admission="keep"), total=total)

    async def recent(self, ctx: Principal, *, skip: int = 0, limit: int = 10) -> EvalRunList:
        """The organization's latest runs the caller may read, a page at a time."""
        if not PrincipalService.holds(ctx, Perm.RUNS_VIEW):
            return EvalRunList(items=[], total=0)
        agent_ids, dataset_ids = await eval_run_repo.referenced_ids(
            self.db, organization_id=ctx.organization_id
        )
        agents = await agent_repo.get_many(
            self.db, sorted(agent_ids), organization_id=ctx.organization_id
        )
        visible_agents = await AuthorizationService(self.db).accessible_ids(
            ctx,
            Action.AGENTS_VIEW,
            list(agents.values()),
        )
        readable = await self._readable_datasets(ctx, dataset_ids)
        runs, total = await eval_run_repo.list_recent(
            self.db,
            reader_id=ctx.user_id,
            organization_id=ctx.organization_id,
            agent_ids=sorted(visible_agents),
            dataset_ids=sorted(readable),
            skip=skip,
            limit=limit,
        )
        return EvalRunList(items=await self._reads(ctx, runs, admission="keep"), total=total)

    async def _visible_revisions(
        self, ctx: Principal, ids: Sequence[UUID]
    ) -> dict[UUID, DatasetCase]:
        """Apply source access to read models without changing the worker's pinned inputs."""
        revisions = await eval_run_repo.revisions(self.db, ids, organization_id=ctx.organization_id)
        masked = await self.datasets.masked_case_ids(ctx, list(revisions.values()))
        return {key: value for key, value in revisions.items() if key not in masked}

    async def case_link(self, ctx: Principal, agent_run_id: UUID) -> EvalCaseLinkRead | None:
        """The eval run and case an agent run answered - or, for the judge's run,
        graded - for a caller who may see its dataset.

        None for a run no eval started, and for one over a dataset the caller
        cannot read, whose name and question are not theirs to learn from a run
        history.
        """
        org = ctx.organization_id
        attempt = await eval_run_repo.case_of_agent_run(self.db, agent_run_id, organization_id=org)
        if attempt is not None:
            return await self._link(
                ctx, attempt.eval_run_id, attempt.case_id, attempt.case_revision_id, graded=False
            )
        score = await eval_run_repo.score_graded_by(self.db, agent_run_id, organization_id=org)
        if score is None or score.eval_run_id is None:
            return None
        return await self._link(
            ctx, score.eval_run_id, score.case_id, score.case_revision_id, graded=True
        )

    async def case_links(
        self, ctx: Principal, agent_run_ids: Sequence[UUID]
    ) -> dict[UUID, EvalCaseLinkRead]:
        """The eval case each of these agent runs answered or, for a judge's run,
        graded - read for a page of run history at once, only over datasets the
        caller may see."""
        if not agent_run_ids:
            return {}
        org = ctx.organization_id
        found: dict[UUID, tuple[UUID, UUID, UUID, bool]] = {}
        for attempt in await eval_run_repo.cases_of_agent_runs(
            self.db, agent_run_ids, organization_id=org
        ):
            # Matched by the agent run it names.
            assert attempt.agent_run_id is not None
            found[attempt.agent_run_id] = (
                attempt.eval_run_id,
                attempt.case_id,
                attempt.case_revision_id,
                False,
            )
        graded = await eval_run_repo.scores_graded_by(
            self.db,
            [run_id for run_id in agent_run_ids if run_id not in found],
            organization_id=org,
        )
        for run_id, score in graded.items():
            assert score.eval_run_id is not None
            found[run_id] = (score.eval_run_id, score.case_id, score.case_revision_id, True)
        runs = await eval_run_repo.get_many(
            self.db, sorted({link[0] for link in found.values()}), organization_id=org
        )
        readable = await self._readable_datasets(ctx, {run.dataset_id for run in runs.values()})
        names = await eval_run_repo.datasets(self.db, sorted(readable), organization_id=org)
        revisions = await self._visible_revisions(ctx, sorted({link[2] for link in found.values()}))
        hidden = await eval_run_repo.hidden_candidates(
            self.db, runs.keys(), organization_id=org, user_id=ctx.user_id
        )
        links: dict[UUID, EvalCaseLinkRead] = {}
        for agent_run_id, (eval_run_id, case_id, revision_id, by_judge) in found.items():
            run = runs[eval_run_id]
            dataset = names.get(run.dataset_id)
            if eval_run_id in hidden or dataset is None or revision_id not in revisions:
                continue
            links[agent_run_id] = EvalCaseLinkRead(
                eval_run_id=run.id,
                agent_id=run.agent_id,
                case_id=case_id,
                dataset_name=dataset.name,
                case_input=revisions[revision_id].input,
                graded=by_judge,
            )
        return links

    async def _link(
        self,
        ctx: Principal,
        eval_run_id: UUID,
        case_id: UUID,
        revision_id: UUID,
        *,
        graded: bool,
    ) -> EvalCaseLinkRead | None:
        org = ctx.organization_id
        run = await eval_run_repo.get(self.db, eval_run_id, organization_id=org)
        # An attempt never outlives its run, and a score goes with the run it belongs to.
        assert run is not None
        if await hidden_room_sources(self.db, ctx, run.source_room_ids):
            return None
        try:
            dataset = await self.datasets.get(ctx, run.dataset_id)
        except NotFoundError:
            return None
        revision = (await self._visible_revisions(ctx, [revision_id])).get(revision_id)
        if revision is None:
            return None
        return EvalCaseLinkRead(
            eval_run_id=run.id,
            agent_id=run.agent_id,
            case_id=case_id,
            dataset_name=dataset.name,
            case_input=revision.input,
            graded=graded,
        )

    async def _readable_datasets(self, ctx: Principal, dataset_ids: set[UUID]) -> set[UUID]:
        rows = await eval_run_repo.datasets(
            self.db, sorted(dataset_ids), organization_id=ctx.organization_id
        )
        return await AuthorizationService(self.db).accessible_ids(
            ctx,
            Action.DATASETS_VIEW,
            list(rows.values()),
        )

    async def _reads(
        self, ctx: Principal, runs: Sequence[EvalRun], *, admission: Admission = "none"
    ) -> list[EvalRunRead]:
        org = ctx.organization_id
        arms_by_run: dict[UUID, list[EvalRunArm]] = defaultdict(list)
        for arm in await eval_run_repo.list_arms(
            self.db, [run.id for run in runs], organization_id=org
        ):
            arms_by_run[arm.eval_run_id].append(arm)
        datasets = await eval_run_repo.datasets(
            self.db, sorted({run.dataset_id for run in runs}), organization_id=org
        )
        numbers = await eval_run_repo.dataset_version_numbers(
            self.db, sorted({run.dataset_version_id for run in runs}), organization_id=org
        )
        suites = await eval_suite_repo.started_runs(
            self.db, [run.id for run in runs], organization_id=org
        )
        served_ids = {
            UUID(version_id)
            for arms in arms_by_run.values()
            for arm in arms
            for version_id in (arm.skill_versions or {}).values()
        }
        skill_versions = await skill_version_repo.get_versions(
            self.db, served_ids, organization_id=org
        )
        skill_forks = await skill_version_repo.get_forks(
            self.db,
            {v.fork_id for v in skill_versions.values() if v.fork_id is not None},
            organization_id=org,
        )
        reads = []
        for run in runs:
            attempts = await eval_run_repo.list_cases(self.db, run.id, organization_id=org)
            arm_reads = []
            # A reused baseline's first answers were scored in the run it came from.
            borrowed: set[UUID] = set()
            for arm in arms_by_run[run.id]:
                summary = summarize(
                    [c.attempt for c in await self._first_attempts(ctx, arm, attempts)]
                )
                firsts = [a for a in await self._arm_attempts(ctx, arm, attempts) if a.attempt == 0]
                first_scores = await self._scores(ctx, firsts)
                not_graded = [a for a in firsts if _not_graded(first_scores.get(a.case_score_id))]
                inputs = await self._inputs(ctx, not_graded)
                borrowed |= {a.case_score_id for a in not_graded if a.case_score_id is not None}
                arm_reads.append(
                    EvalRunArmRead(
                        id=arm.id,
                        role=ArmRole(arm.role),
                        position=arm.position,
                        source=ArmSource(arm.source),
                        agent_version_id=arm.agent_version_id,
                        version_number=arm.version_number,
                        model_profile_id=arm.model_profile_id,
                        model_label=arm.model_label,
                        reused_from_arm_id=arm.reused_from_arm_id,
                        spec_hash=arm.spec_hash,
                        skill_ids=[UUID(skill_id) for skill_id in arm.skill_bodies or {}],
                        context_ids=[UUID(key) for key in arm.context_bodies or {}],
                        skill_versions=_served_skill_versions(
                            arm.skill_versions, skill_versions, skill_forks
                        ),
                        summary=_summary_read(summary),
                        by_tag={tag: _summary_read(s) for tag, s in summary.by_tag.items()},
                        ungraded_cases=[
                            EvalUngradedCaseRead(case_id=a.case_id, input=inputs[a.case_id])
                            for a in sorted(not_graded, key=lambda a: a.position)
                            if a.case_id in inputs
                        ],
                        failed_alike=_failed_alike(firsts),
                        unsent_failed=sum(
                            1
                            for score in first_scores.values()
                            if score.review_state == "none"
                            and (
                                score.human_passed
                                if score.human_passed is not None
                                else score.passed
                            )
                            is False
                        ),
                    )
                )
            scores = await self._scores(ctx, attempts)
            judge_cost, judge_partial = await eval_run_repo.judge_cost_for_run(
                self.db, run.id, organization_id=org
            )
            attempt_cost = sum_usd(a.cost_usd for a in attempts if a.cost_usd is not None)
            finished = (CaseAttemptStatus.DONE.value, CaseAttemptStatus.FAILED.value)
            first = [a for a in attempts if a.attempt == 0]
            dataset = datasets.get(run.dataset_id)
            reads.append(
                EvalRunRead(
                    id=run.id,
                    agent_id=run.agent_id,
                    dataset_id=run.dataset_id,
                    dataset_name=dataset.name if dataset else "",
                    review=await self.named_review(run.organization_id, run.review_metadata),
                    dataset_version=numbers.get(run.dataset_version_id, 0),
                    environment_id=run.environment_id,
                    status=EvalRunStatus(run.status),
                    purpose=EvalRunPurpose(run.purpose),
                    paired=run.paired,
                    from_recordings=run.from_recordings,
                    live_reads=run.live_reads,
                    reruns=run.reruns,
                    estimate_usd=run.estimate_usd,
                    rerun_ceiling_usd=run.rerun_ceiling_usd,
                    expected_usd=expected_cost(
                        run.estimate_usd,
                        run.rerun_ceiling_usd,
                        purpose=EvalRunPurpose(run.purpose),
                        compared=run.paired
                        or run.baseline_run_id is not None
                        or any(arm.role == ArmRole.BASELINE.value for arm in arms_by_run[run.id]),
                    ),
                    cost_usd=sum_usd((attempt_cost, judge_cost)),
                    cost_is_partial=judge_partial or any(a.cost_is_partial for a in attempts),
                    attempts_done=sum(1 for a in attempts if a.status in finished),
                    attempts_total=len(attempts),
                    cases=len({a.case_id for a in attempts}),
                    first_done=sum(1 for a in first if a.status in finished),
                    first_total=len(first),
                    outcome=await self._outcome(ctx, run, admission=admission),
                    routed_to_review=run.routed_to_review,
                    routed_replacing=run.routed_replacing,
                    proposal_check=(
                        None
                        if run.proposal_check is None
                        else ProposalCheckRecord.model_validate(run.proposal_check)
                    ),
                    routing_error=(
                        RoutingErrorRead.model_validate(run.routing_error)
                        if run.routing_error
                        else None
                    ),
                    stability=(
                        await self._stability(ctx, arms_by_run[run.id], attempts)
                        if run.purpose == EvalRunPurpose.STABILITY.value
                        else None
                    ),
                    judge_model_profile_id=next(
                        (
                            UUID(str(score.judge["model_profile_id"]))
                            for score in scores.values()
                            if score.judge and score.judge.get("model_profile_id")
                        ),
                        None,
                    ),
                    excluded_case_ids=list(run.excluded_case_ids or []),
                    ungraded_score_ids=sorted(
                        borrowed | {score.id for score in scores.values() if _not_graded(score)}
                    ),
                    suite=(
                        EvalRunSuiteRead(
                            id=suites[run.id][0].id,
                            name=suites[run.id][0].name,
                            trigger=EvalSuiteTrigger(suites[run.id][1].trigger),
                        )
                        if run.id in suites
                        else None
                    ),
                    error=run.error,
                    created_by_user_id=run.created_by_user_id,
                    created_at=run.created_at,
                    started_at=run.started_at,
                    ended_at=run.ended_at,
                    arms=arm_reads,
                )
            )
        return reads

    async def pairing(
        self,
        ctx: Principal,
        run: EvalRun,
        candidate: EvalRunArm,
        baseline: Baseline,
        attempts: Sequence[EvalRunCase],
    ) -> tuple[set[UUID], set[UUID]]:
        """The cases both sides answered as the same case, and those that changed between.

        A case is matched on its id and compared only when what it asks and
        expects is the same on both sides: an edit to its check between the
        baseline and the candidate is a change of the case, not of the agent.
        `attempts` are this run's.
        """
        side = baseline.here or baseline.arm
        side_attempts = (
            attempts
            if baseline.here is not None or baseline.run.id == run.id
            else await eval_run_repo.list_cases(
                self.db, baseline.run.id, organization_id=ctx.organization_id
            )
        )
        mine = [a for a in await self._arm_attempts(ctx, candidate, attempts) if a.attempt == 0]
        theirs = {
            a.case_id: a.case_revision_id
            for a in await self._arm_attempts(ctx, side, side_attempts)
            if a.attempt == 0
        }
        revisions = await eval_run_repo.revisions(
            self.db,
            sorted({a.case_revision_id for a in mine} | set(theirs.values())),
            organization_id=ctx.organization_id,
        )
        same: set[UUID] = set()
        changed: set[UUID] = set()
        for attempt in mine:
            other = theirs.get(attempt.case_id)
            if other is None:
                continue
            if other == attempt.case_revision_id or case_content(revisions[other]) == case_content(
                revisions[attempt.case_revision_id]
            ):
                same.add(attempt.case_id)
            else:
                changed.add(attempt.case_id)
        return same, changed

    async def _arm_attempts(
        self, ctx: Principal, arm: EvalRunArm, attempts: Sequence[EvalRunCase]
    ) -> list[EvalRunCase]:
        """An arm's attempts. A reused arm answered first in the run it was reused
        from, and its confirming reruns are this run's own."""
        own = [a for a in attempts if a.arm_id == arm.id]
        if arm.reused_from_arm_id is None:
            return own
        original = await eval_run_repo.list_arm_cases(
            self.db, arm.reused_from_arm_id, organization_id=ctx.organization_id
        )
        return [a for a in original if a.attempt == 0] + own

    async def _scores(
        self, ctx: Principal, attempts: Sequence[EvalRunCase]
    ) -> dict[UUID, CaseScore]:
        return await eval_run_repo.scores(
            self.db,
            [a.case_score_id for a in attempts if a.case_score_id is not None],
            organization_id=ctx.organization_id,
        )

    async def _tags(
        self, ctx: Principal, attempts: Sequence[EvalRunCase]
    ) -> dict[UUID, tuple[str, ...]]:
        revisions = await self._visible_revisions(
            ctx, sorted({a.case_revision_id for a in attempts})
        )
        return {revision.id: tuple(revision.tags or ()) for revision in revisions.values()}

    async def review_worthy(self, ctx: Principal, run: EvalRun) -> list[UUID]:
        """The scores of a run a person should see, a confirmed regression's first.

        Each candidate's first answer to a case its comparison confirmed it broke
        - unless the two sides cannot be compared - then every answer the judge
        failed to grade and no person has decided. A judge that was skipped -
        its model unavailable, its budget spent - is a state to fix and grade again,
        not work for a person.
        """
        org = ctx.organization_id
        attempts = await eval_run_repo.list_cases(self.db, run.id, organization_id=org)
        firsts = {(a.arm_id, a.case_id): a.case_score_id for a in attempts if a.attempt == 0}
        worthy: list[UUID] = []
        for arm in await eval_run_repo.list_arms(self.db, [run.id], organization_id=org):
            if arm.role != ArmRole.CANDIDATE.value:
                continue
            comparison = await self._comparison(ctx, run, arm_id=arm.id)
            if comparison.invalid_reason is not None:
                continue
            for case in comparison.cases:
                score_id = firsts[(arm.id, case.case_id)]
                # A run the agent crashed on has no answer to grade: its error says why.
                if case.flip == Flip.REGRESSION.value and case.confirmed and score_id is not None:
                    worthy.append(score_id)
        scores = await self._scores(ctx, attempts)
        worthy += sorted(
            score.id
            for score in scores.values()
            if score.human_passed is None and _judge_failed(score)
        )
        return list(dict.fromkeys(worthy))

    async def _inputs(self, ctx: Principal, attempts: Sequence[EvalRunCase]) -> dict[UUID, str]:
        revisions = await self._visible_revisions(
            ctx, sorted({a.case_revision_id for a in attempts})
        )
        return {
            a.case_id: revisions[a.case_revision_id].input
            for a in attempts
            if a.case_revision_id in revisions
        }

    async def cases(
        self,
        ctx: Principal,
        run_id: UUID,
        *,
        arm_id: UUID | None = None,
        outcome: str | None = None,
        tag: str | None = None,
        case_ids: Sequence[UUID] | None = None,
        skip: int = 0,
        limit: int = 50,
    ) -> EvalCaseList:
        """The run's cases, each with every attempt every arm made at it.

        `outcome` narrows to cases whose first attempt on `arm_id` (the first
        candidate when omitted) passed, failed or is undecided, and `case_ids`
        to those cases - the ones a comparison says broke, say. A reused
        baseline's attempts are shown under this run's baseline arm.

        Raises:
            NotFoundError: `arm_id` is not an arm of this run.
        """
        run = await self._readable(ctx, run_id)
        org = ctx.organization_id
        arms = await eval_run_repo.list_arms(self.db, [run.id], organization_id=org)
        attempts = await eval_run_repo.list_cases(self.db, run.id, organization_id=org)
        shown: list[tuple[UUID, EvalRunCase]] = []
        for arm in arms:
            shown += [(arm.id, a) for a in await self._arm_attempts(ctx, arm, attempts)]
        revisions = await self._visible_revisions(
            ctx, sorted({a.case_revision_id for _, a in shown})
        )
        # A reused baseline may bring a different revision. Never expose a hidden
        # attempt through another arm, even if its answer repeated the question.
        shown = [(arm, attempt) for arm, attempt in shown if attempt.case_revision_id in revisions]
        scores = await self._scores(ctx, [a for _, a in shown])
        score_reads = await self._score_reads(ctx, scores)
        if arm_id is not None and arm_id not in {arm.id for arm in arms}:
            raise NotFoundError(message="Arm not found", details={"arm_id": arm_id})
        focus = arm_id or next(arm.id for arm in arms if arm.role == ArmRole.CANDIDATE.value)
        by_case: dict[UUID, list[tuple[UUID, EvalRunCase]]] = defaultdict(list)
        for pair in shown:
            by_case[pair[1].case_id].append(pair)
        wanted: dict[str, Outcome] = {"passed": True, "failed": False, "undecided": None}
        items: list[EvalCaseRead] = []
        for case_id, pairs in sorted(by_case.items(), key=lambda item: item[1][0][1].position):
            if case_ids is not None and case_id not in case_ids:
                continue
            first = next(
                (a for shown_arm, a in pairs if shown_arm == focus and a.attempt == 0), None
            )
            decided = attempt_outcome(first, scores.get(first.case_score_id)) if first else None
            if outcome in wanted and decided is not wanted[outcome]:
                continue
            revision = revisions[pairs[0][1].case_revision_id]
            tags = list(revision.tags or [])
            if tag is not None and tag not in tags:
                continue
            items.append(
                EvalCaseRead(
                    case_id=case_id,
                    case_revision_id=pairs[0][1].case_revision_id,
                    position=pairs[0][1].position,
                    input=revision.input,
                    tags=tags,
                    expectation=StoredCaseContent.model_validate(revision),
                    attempts=[
                        self._attempt_read(
                            shown_arm,
                            a,
                            scores.get(a.case_score_id),
                            score_reads.get(a.case_score_id),
                        )
                        for shown_arm, a in pairs
                    ],
                )
            )
        return EvalCaseList(items=items[skip : skip + limit], total=len(items))

    @staticmethod
    def _attempt_read(
        arm_id: UUID,
        attempt: EvalRunCase,
        score: CaseScore | None,
        score_read: CaseScoreRead | None,
    ) -> EvalAttemptRead:
        return EvalAttemptRead(
            id=attempt.id,
            arm_id=arm_id,
            attempt=attempt.attempt,
            status=CaseAttemptStatus(attempt.status),
            agent_run_id=attempt.agent_run_id,
            answer=attempt.answer,
            calls=[EvalCallRead.model_validate(call) for call in attempt.calls or []],
            cost_usd=attempt.cost_usd,
            cost_is_partial=attempt.cost_is_partial,
            input_tokens=attempt.input_tokens,
            output_tokens=attempt.output_tokens,
            latency_ms=attempt.latency_ms,
            error=attempt.error,
            outcome=attempt_outcome(attempt, score),
            state=attempt_state(attempt, score).value,
            score=score_read,
        )

    async def _score_reads(
        self, ctx: Principal, scores: dict[UUID, CaseScore]
    ) -> dict[UUID, CaseScoreRead]:
        """The scores as a reader of the run reads them: the judge's passages only from
        knowledge bases the reader may read, each redacted."""
        reads = {
            score_id: CaseScoreRead.model_validate(score) for score_id, score in scores.items()
        }
        bases = await readable_bases(self.db, ctx, reads.values())
        return {score_id: with_readable_knowledge(read, bases) for score_id, read in reads.items()}

    async def baseline_for(self, ctx: Principal, run: EvalRun, arm: EvalRunArm) -> Baseline | None:
        """What a candidate arm is compared with when nobody names a baseline.

        What the run was started against, and nothing chosen later: the baseline
        that ran in this run, or the earlier run's arm standing in for it here -
        that run's first answers, this run's reruns. A run written before the
        baseline was kept on it as an arm names its earlier run instead; its
        baseline was never asked again, so none of its flips is confirmed.
        """
        arms = await eval_run_repo.list_arms(self.db, [run.id], organization_id=ctx.organization_id)
        paired = next((a for a in arms if a.role == ArmRole.BASELINE.value), None)
        if paired is not None and paired.reused_from_arm_id is None:
            return Baseline(arm=paired, run=run, paired=True)
        if paired is not None:
            return await self._reused(ctx, paired)
        if run.baseline_run_id is None:
            return None
        earlier = await eval_run_repo.get(
            self.db, run.baseline_run_id, organization_id=ctx.organization_id
        )
        # The reference is set null when that run goes.
        assert earlier is not None, "a run names only a baseline run that exists"
        earlier_arms = await eval_run_repo.list_arms(
            self.db, [earlier.id], organization_id=ctx.organization_id
        )
        first = next(a for a in earlier_arms if a.role == ArmRole.CANDIDATE.value)
        return Baseline(arm=first, run=earlier, paired=False)

    async def _reused(self, ctx: Principal, arm: EvalRunArm) -> Baseline:
        assert arm.reused_from_arm_id is not None
        org = ctx.organization_id
        # The reference is set null when the original arm goes, and an arm
        # never outlives its run.
        original = await eval_run_repo.get_arm(self.db, arm.reused_from_arm_id, organization_id=org)
        assert original is not None
        source = await eval_run_repo.get(self.db, original.eval_run_id, organization_id=org)
        assert source is not None
        return Baseline(arm=original, run=source, paired=False, here=arm)

    async def _stability(
        self, ctx: Principal, arms: Sequence[EvalRunArm], attempts: Sequence[EvalRunCase]
    ) -> EvalStability:
        """How many cases a stability run graded both ways, between first answers and re-asks.

        Only a case with a graded first answer and a graded re-ask counts as asked.
        The share that makes it noise is the one an improvement session reads its
        own checks by: as many unstable cases as an attempt usually moves, or a
        fifth of them.
        """
        asked = unstable = 0
        # A stability run has no baseline arm: every arm answers as the candidate.
        for arm in arms:
            for first, reruns, _ in (await self.outcomes(ctx, arm, attempts)).values():
                grades = {grade for grade in (first, *reruns) if grade is not None}
                if first is None or not any(grade is not None for grade in reruns):
                    continue
                asked += 1
                unstable += len(grades) > 1
        return EvalStability(
            asked=asked,
            unstable=unstable,
            noisy=asked > 0
            and (unstable >= NOISY_SPREAD_QUESTIONS or unstable / asked >= NOISY_UNSTABLE_SHARE),
        )

    async def outcomes(
        self,
        ctx: Principal,
        arm: EvalRunArm,
        attempts: Sequence[EvalRunCase],
        *,
        overturned_by_majority: bool = False,
    ) -> dict[UUID, tuple[Outcome, tuple[Outcome, ...], tuple[str, ...]]]:
        """Each case's first outcome on an arm, its rerun outcomes and its tags.

        `attempts` are the attempts of the run the arm belongs to.
        `overturned_by_majority` gives a case whose first answer a person decided,
        and that was asked again, as most of its answers came out in place of that
        first one: the person decided that answer, not the re-asks, which keep their
        own grades - so a flip the re-asks confirmed stays one. A skill check's stage
        reads its cases so; any other run lets the person's verdict settle the case.
        """
        own = await self._arm_attempts(ctx, arm, attempts)
        scores = await self._scores(ctx, own)
        tags = await self._tags(ctx, own)
        firsts: dict[UUID, Outcome] = {}
        reruns: dict[UUID, list[Outcome]] = defaultdict(list)
        case_tags: dict[UUID, tuple[str, ...]] = {}
        by_person: set[UUID] = set()
        for attempt in sorted(own, key=lambda a: a.attempt):
            score = scores.get(attempt.case_score_id)
            decided = attempt_outcome(attempt, score)
            case_tags[attempt.case_id] = tags.get(attempt.case_revision_id, ())
            # A rerun not yet answered, or skipped, decides nothing - so it leaves
            # the flip unconfirmed rather than being left out of the count.
            if attempt.attempt == 0:
                firsts[attempt.case_id] = decided
                if score is not None and score.human_passed is not None:
                    by_person.add(attempt.case_id)
            else:
                reruns[attempt.case_id].append(decided)
        return {
            case_id: (
                settle((first, *reruns[case_id]))
                if overturned_by_majority and case_id in by_person and reruns[case_id]
                else first,
                tuple(reruns[case_id]),
                case_tags[case_id],
            )
            for case_id, first in firsts.items()
        }

    async def _criterion_outcomes(
        self, ctx: Principal, own: Sequence[EvalRunCase]
    ) -> dict[UUID, CaseGrades]:
        """Each case's first criterion outcomes on an arm, and its reruns' - the scorers'
        own grades, which a person's verdict on the whole case leaves as they were -
        with the families their checks named."""
        scores = await self._scores(ctx, own)
        firsts: dict[UUID, Grades] = {}
        reruns: dict[UUID, list[Grades]] = defaultdict(list)
        named: dict[UUID, dict[Criterion, str]] = defaultdict(dict)
        for attempt in sorted(own, key=lambda a: a.attempt):
            score = scores.get(attempt.case_score_id)
            graded = grades(score.results) if score is not None else {}
            if score is not None:
                named[attempt.case_id].update(families(score.results))
            if attempt.attempt == 0:
                firsts[attempt.case_id] = graded
            else:
                reruns[attempt.case_id].append(graded)
        return {
            case_id: (first, tuple(reruns[case_id]), named[case_id])
            for case_id, first in firsts.items()
        }

    async def criterion_batches(
        self,
        ctx: Principal,
        candidate: EvalRunArm,
        candidate_attempts: Sequence[EvalRunCase],
        baseline: EvalRunArm,
        baseline_attempts: Sequence[EvalRunCase],
        *,
        case_ids: Sequence[UUID],
        confirmed_here: bool = True,
        drift: bool = False,
    ) -> AsyncGenerator[list[tuple[UUID, PairedGrades]]]:
        """Paired criteria in batches of 50 cases, including reused first answers.

        Only attempt metadata is indexed across the run. Score JSON and grade
        dictionaries are read and released one batch at a time on both arms.
        """
        mine: dict[UUID, list[EvalRunCase]] = defaultdict(list)
        theirs: dict[UUID, list[EvalRunCase]] = defaultdict(list)
        for attempt in await self._arm_attempts(ctx, candidate, candidate_attempts):
            mine[attempt.case_id].append(attempt)
        for attempt in await self._arm_attempts(ctx, baseline, baseline_attempts):
            theirs[attempt.case_id].append(attempt)
        for ids in batched(case_ids, 50, strict=False):
            my_grades = await self._criterion_outcomes(
                ctx, [attempt for case_id in ids for attempt in mine.get(case_id, ())]
            )
            their_grades = await self._criterion_outcomes(
                ctx, [attempt for case_id in ids for attempt in theirs.get(case_id, ())]
            )
            yield [
                (
                    case_id,
                    PairedGrades(
                        baseline=their_grades[case_id][0],
                        candidate=my_grades[case_id][0],
                        baseline_reruns=their_grades[case_id][1] if confirmed_here else (),
                        candidate_reruns=my_grades[case_id][1],
                        drift=drift,
                        named=their_grades[case_id][2] | my_grades[case_id][2],
                    ),
                )
                for case_id in ids
                if case_id in my_grades and case_id in their_grades
            ]

    async def compare(
        self,
        ctx: Principal,
        run_id: UUID,
        *,
        arm_id: UUID | None = None,
        baseline_run_id: UUID | None = None,
        measurement_only: bool = True,
        holdout_minimum: bool = True,
        training_only: bool = False,
        include_criteria: bool = True,
        within: Collection[UUID] | None = None,
    ) -> EvalComparisonRead:
        """One candidate arm against its baseline.

        `arm_id` picks the candidate arm (the first when omitted).
        `baseline_run_id` compares with that run's first candidate arm instead
        of the default; it must be a run of the same agent and dataset.
        `holdout_minimum` False leaves a measured run's held-out minimum to the
        caller, which pools several runs' held-out questions into one result.
        `training_only` compares the questions a measured run did not keep aside
        instead, so nothing about its held-out questions is read.
        `include_criteria` False omits criterion-grade reads for internal callers
        that only consume whole-question outcomes.
        `within` narrows whatever else is compared to these cases, so a caller can
        read a run on the questions it is allowed to learn from and no others.
        """
        run = await self._readable(ctx, run_id)
        return await self._comparison(
            ctx,
            run,
            arm_id=arm_id,
            baseline_run_id=baseline_run_id,
            measurement_only=measurement_only and not training_only,
            holdout_minimum=holdout_minimum,
            training_only=training_only,
            include_criteria=include_criteria,
            within=within,
        )

    @staticmethod
    def _kept_outcome(run: EvalRun) -> EvalOutcomeRead | None:
        """The verdict as kept, or None when there is none or its shape is an older
        one - a cache that no longer reads is compared afresh, not a 500."""
        if run.outcome is None:
            return None
        try:
            return EvalOutcomeRead.model_validate(run.outcome)
        except ValidationError:
            logger.warning("Eval run %s kept an outcome that no longer reads", run.id)
            return None

    async def _outcome(
        self, ctx: Principal, run: EvalRun, *, admission: Admission = "none"
    ) -> EvalOutcomeRead | None:
        """A finished run's verdict, as kept - or compared again once a person has
        decided one of the scores it rests on since it was kept.

        A person's read compares again under the organization's comparison
        admission: while it is taken a list `keep`s the verdict it has, and reading
        the run alone is refused. The platform's own reads take no admission.

        Raises:
            RateLimitError: `admission` is `refuse`, and the comparison admission is taken.
        """
        if run.status in (EvalRunStatus.QUEUED.value, EvalRunStatus.RUNNING.value):
            return None
        kept = self._kept_outcome(run)
        if kept is not None and run.outcome_at is not None:
            sides = {run.id} | ({kept.baseline.run_id} if kept.baseline else set())
            if not await eval_run_repo.reviewed_since(
                self.db, sorted(sides), since=run.outcome_at, organization_id=ctx.organization_id
            ):
                return kept
        if admission == "none":
            return await self._compared_outcome(ctx, run)
        try:
            async with rate_limit.eval_computation(ctx):
                return await self._compared_outcome(ctx, run)
        except RateLimitError:
            if admission == "refuse":
                raise
            return kept

    async def _compared_outcome(self, ctx: Principal, run: EvalRun) -> EvalOutcomeRead:
        comparison = await self._comparison(ctx, run)
        theirs = comparison.baseline_summary
        # Over every case the candidate answered, not only those the baseline shares.
        arms = await eval_run_repo.list_arms(self.db, [run.id], organization_id=ctx.organization_id)
        candidate = next(arm for arm in arms if arm.id == comparison.candidate.arm_id)
        measured = self._measurement(run)
        allowed = None if measured is None else set(measured.holdout_case_ids)
        everything = summarize(
            [
                c.attempt
                for c in await self._first_attempts(ctx, candidate, None)
                if allowed is None or c.case_id in allowed
            ],
            with_tags=False,
        )
        outcome = EvalOutcomeRead(
            candidate_arm_id=comparison.candidate.arm_id,
            verdict=comparison.verdict,
            overall=comparison.overall,
            baseline=comparison.baseline,
            regressions_confirmed=comparison.regressions_confirmed,
            fixed_confirmed=comparison.fixed_confirmed,
            candidate_pass_rate=comparison.candidate_summary.pass_rate,
            baseline_pass_rate=theirs.pass_rate if theirs else None,
            candidate_first_pass_rate=comparison.candidate_summary.first_pass_rate,
            baseline_first_pass_rate=theirs.first_pass_rate if theirs else None,
            candidate_undecided=everything.incomplete + everything.ungraded,
            candidate_crashed=everything.crashed,
        )
        await eval_run_repo.update_run(
            self.db,
            run=run,
            values={"outcome": outcome.model_dump(mode="json"), "outcome_at": datetime.now(UTC)},
        )
        return outcome

    async def _comparison(
        self,
        ctx: Principal,
        run: EvalRun,
        *,
        arm_id: UUID | None = None,
        baseline_run_id: UUID | None = None,
        measurement_only: bool = True,
        holdout_minimum: bool = True,
        training_only: bool = False,
        include_criteria: bool = False,
        within: Collection[UUID] | None = None,
    ) -> EvalComparisonRead:
        """Whole-question results, with criterion detail only for explicit comparisons.

        Run reads, suite verdicts and review queues need no criterion-grade batches
        or scratch aggregation. Only compare() opts into that additional work.
        """
        arms = await eval_run_repo.list_arms(self.db, [run.id], organization_id=ctx.organization_id)
        candidates = [a for a in arms if a.role == ArmRole.CANDIDATE.value]
        candidate = (
            next((a for a in candidates if a.id == arm_id), None) if arm_id else candidates[0]
        )
        if candidate is None:
            raise NotFoundError(message="Arm not found", details={"arm_id": arm_id})
        baseline = (
            await self._named_baseline(ctx, run, baseline_run_id)
            if baseline_run_id is not None
            else await self.baseline_for(ctx, run, candidate)
        )
        attempts = await eval_run_repo.list_cases(
            self.db, run.id, organization_id=ctx.organization_id
        )
        by_majority = _skill_check_stage(run)
        mine = await self.outcomes(ctx, candidate, attempts, overturned_by_majority=by_majority)
        candidate_side = await self._side(ctx, run, candidate)
        candidate_attempts = await self._first_attempts(ctx, candidate, attempts)
        measured = self._measurement(run) if measurement_only else None
        allowed = None if measured is None else set(measured.holdout_case_ids)
        if training_only:
            kept_aside = self._measurement(run)
            allowed = {attempt.case_id for attempt in attempts} - set(
                () if kept_aside is None else kept_aside.holdout_case_ids
            )
        if within is not None:
            allowed = set(within) if allowed is None else allowed & set(within)
        if allowed is not None:
            mine = {key: value for key, value in mine.items() if key in allowed}
            candidate_attempts = [case for case in candidate_attempts if case.case_id in allowed]
        if baseline is None:
            return EvalComparisonRead(
                candidate=candidate_side,
                baseline=None,
                paired=False,
                verdict=None,
                overall=None,
                p_value=None,
                invalid_reason=None,
                regressions_confirmed=0,
                regressions_unconfirmed=0,
                fixed_confirmed=0,
                fixed_unconfirmed=0,
                compared=0,
                not_compared=len(mine),
                gradable_holdout=None if measured is None else measured.gradable_holdout,
                candidate_summary=_summary_read(
                    summarize([c.attempt for c in candidate_attempts], with_tags=False)
                ),
                baseline_summary=None,
                efficiency=None,
                cases=[],
                flips_by_tag={},
            )
        their_arm = baseline.here or baseline.arm
        their_attempts = (
            attempts
            if baseline.here is not None or baseline.run.id == run.id
            else await eval_run_repo.list_cases(
                self.db, baseline.run.id, organization_id=ctx.organization_id
            )
        )
        theirs = await self.outcomes(
            ctx, their_arm, their_attempts, overturned_by_majority=by_majority
        )
        drift = drifts(run, candidate, baseline)
        confirmed_here = baseline.paired or (baseline.here is not None and not drift)
        same, changed = await self.pairing(ctx, run, candidate, baseline, attempts)
        if allowed is not None:
            theirs = {key: value for key, value in theirs.items() if key in allowed}
            changed = {key for key in changed if key in allowed}
        common = [case_id for case_id in mine if case_id in theirs and case_id in same]
        paired_cases = [
            PairedCase(
                case_id=case_id,
                baseline=theirs[case_id][0],
                candidate=mine[case_id][0],
                baseline_reruns=theirs[case_id][1] if confirmed_here else (),
                candidate_reruns=mine[case_id][1],
                tags=mine[case_id][2],
                drift=drift,
            )
            for case_id in common
        ]
        incomparable = await self._incomparable(ctx, run, candidate, baseline, attempts)
        invalid_reason = incomparable.text if incomparable else None
        invalid_reason_code: InvalidReasonCode | None = incomparable.code if incomparable else None
        invalid_reason_params: dict[str, int] = {}
        if run.proposal_check is not None:
            knowledge = ProposalCheckRecord.model_validate(run.proposal_check).knowledge
            if knowledge is not None and knowledge.invalidated:
                invalid_reason = "The knowledge draft changed or was removed; check it again"
                invalid_reason_code = "knowledge_draft_changed"
            elif knowledge is not None and knowledge.mode == "retrieval" and invalid_reason is None:
                fixed = {
                    case.case_id
                    for case in paired_cases
                    if case.flip is Flip.FIXED and case.confirmed
                }
                if any(
                    attempt.case_id in fixed
                    and attempt.arm_id == candidate.id
                    and knowledge.topic_id not in attempt.knowledge_overlay_topic_ids
                    for attempt in attempts
                ):
                    invalid_reason = (
                        "Search did not return the draft for every confirmed improvement"
                    )
                    invalid_reason_code = "knowledge_not_retrieved"
        if (
            holdout_minimum
            and measured is not None
            and measured.gradable_holdout < measured.minimum_holdout
        ):
            missing = measured.minimum_holdout - measured.gradable_holdout
            invalid_reason = f"Add {missing} more held-out test questions to measure a change"
            invalid_reason_code = "too_few_held_out"
            invalid_reason_params = {"missing": missing}
        if (
            measured is not None
            and invalid_reason is None
            and any(case.candidate is None or case.baseline is None for case in paired_cases)
        ):
            invalid_reason = "Held-out questions remain ungraded or incomplete"
            invalid_reason_code = "held_out_ungraded"
        criteria_comparison = CriterionComparison(moves=[], change=0.0)
        counted: dict[UUID, tuple[list[int] | None, list[int] | None]] = {}

        def count_criteria(case_id: UUID, pair: PairedGrades) -> None:
            counted[case_id] = (_counted(pair.baseline), _counted(pair.candidate))

        if invalid_reason is None and include_criteria:
            criteria_comparison = await compare_batches(
                self.criterion_batches(
                    ctx,
                    candidate,
                    attempts,
                    their_arm,
                    their_attempts,
                    case_ids=common,
                    confirmed_here=confirmed_here,
                    drift=drift,
                ),
                each=count_criteria,
            )
        quality = quality_verdict(
            paired_cases, alpha=settings.EVAL_SIGNIFICANCE, invalid=invalid_reason is not None
        )
        shared = set(common)
        mine_summary = summarize(
            [c.attempt for c in candidate_attempts if c.case_id in shared], with_tags=False
        )
        theirs_summary = summarize(
            [
                c.attempt
                for c in (
                    await self._first_attempts(ctx, baseline.here, attempts)
                    if baseline.here is not None
                    else await self._first_attempts(ctx, baseline.arm, None)
                )
                if c.case_id in shared
            ],
            with_tags=False,
        )
        inputs = await self._inputs(ctx, [a for a in attempts if a.arm_id == candidate.id])
        crashed = {
            a.case_id: a.error
            for a in await self._arm_attempts(ctx, candidate, attempts)
            if a.attempt == 0
            and a.status == CaseAttemptStatus.FAILED.value
            and a.fault == AttemptFault.AGENT.value
        }

        def count(flip: Flip, confirmed: bool) -> int:
            return sum(1 for c in paired_cases if c.flip is flip and c.confirmed is confirmed)

        trends = efficiency(
            theirs_summary, mine_summary, tolerance=settings.EVAL_EFFICIENCY_TOLERANCE
        )
        return EvalComparisonRead(
            candidate=candidate_side,
            baseline=await self._side(ctx, baseline.run, baseline.arm),
            paired=baseline.paired,
            verdict=quality.verdict.value,
            overall=quality.overall,
            p_value=quality.p_value,
            invalid_reason=invalid_reason,
            invalid_reason_code=invalid_reason_code,
            invalid_reason_params=invalid_reason_params,
            regressions_confirmed=count(Flip.REGRESSION, True),
            regressions_unconfirmed=count(Flip.REGRESSION, False),
            fixed_confirmed=count(Flip.FIXED, True),
            fixed_unconfirmed=count(Flip.FIXED, False),
            compared=len(common),
            not_compared=len(set(mine) ^ set(theirs)),
            gradable_holdout=None if measured is None else measured.gradable_holdout,
            changed=len(changed),
            baseline_rerun=confirmed_here or drift,
            candidate_summary=_summary_read(mine_summary),
            baseline_summary=_summary_read(theirs_summary),
            efficiency=EfficiencyRead(
                cost_per_pass=trends.cost_per_pass.value,
                avg_tokens=trends.avg_tokens.value,
                p50_ms=trends.p50_ms.value,
                p95_ms=trends.p95_ms.value,
            ),
            cases=[
                CaseFlipRead(
                    case_id=c.case_id,
                    input=inputs.get(c.case_id, ""),
                    flip=c.flip.value,
                    confirmed=c.confirmed,
                    baseline=c.baseline,
                    candidate=c.candidate,
                    baseline_reruns=list(c.baseline_reruns),
                    candidate_reruns=list(c.candidate_reruns),
                    tags=list(c.tags),
                    candidate_error=crashed.get(c.case_id) if c.case_id in inputs else None,
                    baseline_criteria=counted.get(c.case_id, (None, None))[0],
                    candidate_criteria=counted.get(c.case_id, (None, None))[1],
                )
                for c in paired_cases
            ],
            flips_by_tag={
                tag: {flip.value: n for flip, n in counts.items()}
                for tag, counts in flips_by_tag(paired_cases).items()
            },
            criteria=[
                CriterionMoveRead(
                    scorer=move.scorer,
                    name=move.name,
                    graded=move.graded,
                    baseline_passed=move.baseline_passed,
                    candidate_passed=move.candidate_passed,
                    fixed_confirmed=move.fixed_confirmed,
                    broken_confirmed=move.broken_confirmed,
                    fixed_unconfirmed=move.fixed_unconfirmed,
                    broken_unconfirmed=move.broken_unconfirmed,
                )
                for move in criteria_comparison.moves
            ],
            criterion_change=criteria_comparison.change,
            families=[_family_read(move) for move in criteria_comparison.families],
        )

    async def _first_attempts(
        self, ctx: Principal, arm: EvalRunArm, attempts: Sequence[EvalRunCase] | None
    ) -> list[_CaseAttempt]:
        if attempts is None:
            attempts = await eval_run_repo.list_cases(
                self.db, arm.eval_run_id, organization_id=ctx.organization_id
            )
        every = await self._arm_attempts(ctx, arm, attempts)
        scores = await self._scores(ctx, every)
        reruns: dict[UUID, list[Outcome]] = defaultdict(list)
        for a in sorted(every, key=lambda a: a.attempt):
            if a.attempt > 0:
                reruns[a.case_id].append(attempt_outcome(a, scores.get(a.case_score_id)))
        own = [a for a in every if a.attempt == 0]
        tags = await self._tags(ctx, own)
        return [
            _CaseAttempt(
                case_id=a.case_id,
                attempt=_attempt(
                    a,
                    scores.get(a.case_score_id),
                    tags.get(a.case_revision_id, ()),
                    reruns[a.case_id],
                ),
            )
            for a in own
        ]

    async def _named_baseline(
        self, ctx: Principal, run: EvalRun, baseline_run_id: UUID
    ) -> Baseline:
        other = await self._readable(ctx, baseline_run_id)
        if other.agent_id != run.agent_id or other.dataset_id != run.dataset_id:
            raise BadRequestError(
                message="A baseline must be a run of the same agent on the same dataset",
                details={"eval_run_id": run.id, "baseline_run_id": baseline_run_id},
            )
        arms = await eval_run_repo.list_arms(
            self.db, [other.id], organization_id=ctx.organization_id
        )
        first = next(a for a in arms if a.role == ArmRole.CANDIDATE.value)
        return Baseline(arm=first, run=other, paired=other.id == run.id)

    async def _side(self, ctx: Principal, run: EvalRun, arm: EvalRunArm) -> ComparisonSide:
        return ComparisonSide(
            run_id=run.id,
            arm_id=arm.id,
            role=ArmRole(arm.role),
            source=ArmSource(arm.source),
            version_number=arm.version_number,
            model_label=arm.model_label,
            dataset_version=(
                await eval_run_repo.dataset_version_numbers(
                    self.db, [run.dataset_version_id], organization_id=ctx.organization_id
                )
            ).get(run.dataset_version_id, 0),
            finished_at=run.ended_at,
        )

    async def _incomparable(
        self,
        ctx: Principal,
        run: EvalRun,
        candidate: EvalRunArm,
        baseline: Baseline,
        attempts: Sequence[EvalRunCase],
    ) -> Incomparable | None:
        """Why the two sides cannot be compared at all, or `None` when they can.

        Different scoring decides cases by different rules; a different judge
        grades by a different hand. Either way a flip says nothing about the
        agent, so the comparison is refused rather than read.

        The judge is compared case by case: a rubric fingerprint covers the
        judge checks a case carries of its own, so two cases of one side are
        rightly pinned differently. A case only one side's judge graded is left
        to its outcome, which is already undecided on the other side.
        """
        if baseline.run.scoring_hash != run.scoring_hash:
            return Incomparable(
                "scoring_changed", "The two runs were scored with different scoring settings."
            )
        other_attempts = (
            attempts
            if baseline.run.id == run.id
            else await eval_run_repo.list_cases(
                self.db, baseline.run.id, organization_id=ctx.organization_id
            )
        )
        mine = await self._pins(ctx, await self._arm_attempts(ctx, candidate, attempts))
        theirs = await self._pins(ctx, await self._arm_attempts(ctx, baseline.arm, other_attempts))
        # One case's tries graded by two judges settle by whichever graded more of
        # them, so two sides holding the same two pins in other proportions still
        # do not compare.
        if any(len(pins) > 1 for side in (mine, theirs) for pins in side.values()):
            return Incomparable(
                "judge_changed_mid_run",
                "The judge changed while this run's cases were being graded, so its "
                "grades do not compare. Run it again.",
            )
        differ = [
            case_id for case_id in mine.keys() & theirs.keys() if mine[case_id] != theirs[case_id]
        ]
        if not differ:
            return None
        if all(_unprompted(mine[case_id]) == _unprompted(theirs[case_id]) for case_id in differ):
            return Incomparable(
                "judge_instructions_changed",
                "The judge's instructions changed between the two sides, so their grades "
                "do not compare. Run the baseline again to grade both the same way.",
            )
        return Incomparable(
            "judge_differs", "The two sides were graded by a different judge, model or rubric."
        )

    async def _pins(self, ctx: Principal, attempts: Sequence[EvalRunCase]) -> dict[UUID, set[str]]:
        """Each case's judge pins across its attempts, for the cases a judge graded.

        A pin kept before the judge's prompt was versioned was graded by its
        first version. A judge that failed on every criterion graded nothing, so
        its pin says nothing about how the answer was graded.
        """
        scores = await self._scores(ctx, attempts)
        pins: dict[UUID, set[str]] = defaultdict(set)
        for attempt in attempts:
            score = scores.get(attempt.case_score_id)
            if score is not None and score.judge is not None and not _judge_graded_nothing(score):
                pin = {**score.judge, "prompt_version": score.judge.get("prompt_version") or 1}
                pins[attempt.case_id].add(json.dumps(pin, sort_keys=True))
        return pins

    async def named_review(self, organization_id: UUID, value: object) -> ReviewReevaluation | None:
        if value is None:
            return None
        review = ReviewReevaluation.model_validate(value)
        if review.by_user_id is not None:
            names = await member_repo.get_names_for_users(
                self.db, organization_id=organization_id, user_ids=[review.by_user_id]
            )
            review.by_name = names.get(review.by_user_id)
        return review


@dataclass(frozen=True)
class _CaseAttempt:
    case_id: UUID
    attempt: Attempt


def drifts(run: EvalRun, candidate: EvalRunArm, baseline: Baseline) -> bool:
    """Whether a baseline is the candidate itself answering at an earlier time: the
    same spec on the same model, executed the same way, whose reruns would only be
    the candidate's again."""
    earlier = baseline.run
    return (
        earlier.id != run.id
        and candidate.spec_hash == baseline.arm.spec_hash
        and candidate.model_profile_id == baseline.arm.model_profile_id
        and earlier.environment_id == run.environment_id
        and earlier.from_recordings == run.from_recordings
        and earlier.live_reads == run.live_reads
    )


def case_content(revision: DatasetCase) -> str:
    """What a case asks and expects, as one string: equal for two revisions an
    answer would be graded the same against. Tags and the note are left out."""
    return json.dumps(
        {
            "input": revision.input,
            "history": revision.history,
            "reference_answer": revision.reference_answer,
            "counter_example": revision.counter_example,
            "expected_tool_calls": revision.expected_tool_calls,
            "order_mode": revision.order_mode,
            "checks": revision.checks,
        },
        sort_keys=True,
    )


def _served_skill_versions(
    served: Mapping[str, str] | None,
    versions: Mapping[UUID, SkillVersion],
    forks: Mapping[UUID, SkillFork],
) -> list[ArmSkillVersionRead]:
    """Each skill a side was served once, by its stored version: an agent and its
    inline specialists may read one skill, and a version since deleted is left out."""
    by_skill: dict[UUID, ArmSkillVersionRead] = {}
    for version_id in (served or {}).values():
        version = versions.get(UUID(version_id))
        if version is None or version.skill_id in by_skill:
            continue
        fork = forks.get(version.fork_id) if version.fork_id is not None else None
        by_skill[version.skill_id] = ArmSkillVersionRead(
            skill_id=version.skill_id,
            number=version.number,
            fork_name=fork.name if fork is not None else None,
        )
    return list(by_skill.values())


def _failed_alike(firsts: Sequence[EvalRunCase]) -> str | None:
    """The common error when two or more first answers all failed through the agent."""
    failed = [
        a
        for a in firsts
        if a.status == CaseAttemptStatus.FAILED.value and a.fault == AttemptFault.AGENT.value
    ]
    errors = {a.error for a in failed}
    every = len(firsts) > 1 and len(failed) == len(firsts)
    return errors.pop() if every and len(errors) == 1 else None


def _not_graded(score: CaseScore | None) -> bool:
    """Whether a score counts as neither passed nor failed because a scorer reached no
    verdict - one a person has not decided, and grading again could settle."""
    return (
        score is not None
        and score.passed is None
        and score.human_passed is None
        and ungraded(score)
    )


def _judge_failed(score: CaseScore) -> bool:
    """Whether the judge ran on a score and failed to grade a criterion the case needs."""
    return any(
        result.get("scorer") in ("judge", "reference")
        and result.get("required")
        and result.get("status") == "error"
        for result in score.results
    )


def _judge_graded_nothing(score: CaseScore) -> bool:
    """Whether the judge ran on a score and reached a verdict on none of its criteria."""
    judged = [r for r in score.results if r.get("scorer") in ("judge", "reference")]
    return bool(judged) and all(r.get("status") not in ("pass", "fail") for r in judged)


def _unprompted(pins: set[str]) -> set[str]:
    """Judge pins with the prompt version left out."""
    return {
        json.dumps(
            {k: v for k, v in json.loads(pin).items() if k != "prompt_version"}, sort_keys=True
        )
        for pin in pins
    }


def _money(value: Decimal | None) -> str | None:
    return None if value is None else str(value)
