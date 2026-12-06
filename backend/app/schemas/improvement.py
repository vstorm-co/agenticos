"""Starting an improvement session and reading its durable timeline."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, ConfigDict, Field, JsonValue, model_validator

from app.core.hidden_text import visible
from app.db.models.improvement import (
    DroppedHunk,
    ImprovementMode,
    ImprovementStage,
    ImprovementStatus,
    ImprovementVerdict,
    SearchVariantStatus,
    StopReason,
)
from app.schemas.authoring import EvidenceItemRead, StepFailure
from app.schemas.base import BaseSchema
from app.schemas.currency import MonetaryInputSchema
from app.schemas.knowledge_gap import CauseBranch
from app.schemas.scoring import ScorerKind, ScorerStatus
from app.schemas.skill_version import SkillBindingRead

ImprovementFailure = Literal[
    StepFailure, "too_few_held_out", "no_evidence", "search_too_few_training"
]
"""Why a session failed or stopped for want of data, as the code beside its English `error`."""


class SearchOptions(BaseSchema):
    """How a search attempt tries variants of the agent's instructions.

    Each variant is scored on the same training questions, never on the questions
    the attempt is measured on; the best one then goes through Changes and the
    usual check like any other attempt's candidate.
    """

    budget_usd: Decimal = Field(
        gt=0,
        max_digits=12,
        decimal_places=6,
        description="The most the search spends on proposing and scoring variants. A variant "
        "starts only while its estimate fits what is left, so the search can go over by at most "
        "the one variant it was scoring",
    )
    grading_model_profile_id: UUID | None = Field(
        default=None,
        description="The model that grades variants on training questions; null grades on the "
        "dataset's judge model. The check after Changes always grades with the dataset's judge",
    )
    max_variants: int = Field(default=40, ge=2, le=100)
    per_generation: int = Field(
        default=4, ge=1, le=8, description="How many variants each round of proposals asks for"
    )
    minibatch: int = Field(
        default=12,
        ge=5,
        le=50,
        description="How many training questions every variant is scored on; all of them when "
        "there are fewer",
    )
    patience: int = Field(
        default=3,
        ge=1,
        le=10,
        description="Rounds of proposals in a row that find nothing better before the search ends",
    )


class ImprovementTarget(MonetaryInputSchema):
    improver_agent_id: UUID | None = None

    dataset_id: UUID | None = None
    suite_id: UUID | None = None
    window_days: int = Field(default=30, ge=1, le=90)
    max_iterations: int = Field(default=3, ge=1, le=3)
    mode: ImprovementMode = Field(
        default=ImprovementMode.STEPS,
        description="`steps` proposes one change per attempt; `search` tries many variants of "
        "the instructions on training questions and brings the best to Changes",
    )
    search: SearchOptions | None = Field(
        default=None, description="Required with the `search` mode, and refused without it"
    )

    @model_validator(mode="after")
    def _one_target(self) -> ImprovementTarget:
        if (self.dataset_id is None) == (self.suite_id is None):
            raise ValueError("Choose one dataset or one suite")
        if (self.mode == ImprovementMode.SEARCH) != (self.search is not None):
            raise ValueError("Search options go with the search mode, and only with it")
        return self


class ImprovementStart(ImprovementTarget):
    budget_usd: Decimal = Field(gt=0, max_digits=12, decimal_places=6)


class HelperGuidance(BaseSchema):
    """The dataset's guidance for the improver, and who last changed it, as a start shows it."""

    text: str
    updated_at: datetime | None = None
    updated_by_name: str | None = Field(
        default=None,
        description="The full name of the member who last changed it; null when nobody is "
        "recorded, the name is unknown, or they are no longer a member",
    )
    updated_by_former_member: bool = Field(
        default=False,
        description="Whoever last changed it is no longer a member of this organization",
    )


class ImprovementEstimate(BaseSchema):
    proposal_usd: Decimal
    knowledge_usd: Decimal = Decimal(0)
    eval_usd: Decimal
    per_round_usd: Decimal = Field(
        description="About what one attempt costs - its proposal and its check - each priced "
        "again when a person takes it"
    )
    total_usd: Decimal = Field(
        description="What the session spends before it first waits for a person: sorting its "
        "examples. The spending limit caps everything after it"
    )
    max_iterations: int
    cases: int
    guidance: HelperGuidance | None = Field(
        default=None,
        description="The dataset's guidance the improver reads below the platform's rules, "
        "when it has any",
    )
    held_out: int | None = Field(
        default=None,
        description="How many questions the first attempt is measured on - kept aside, and "
        "no copy of its evidence - counted as its analysis will count them",
    )
    evidence_runs: int
    search_usd: Decimal = Field(
        default=Decimal(0),
        description="A search's own budget, counted in the total with the check of the variant "
        "it finds",
    )
    train_questions: int | None = Field(
        default=None,
        description="How many training questions the first attempt learns from; a search needs "
        "at least ten",
    )
    estimated_minutes: int = Field(
        description="About how long the session takes if every round runs; an estimate only"
    )
    affordable: bool
    reason: str | None = None


class VerdictCriterion(BaseSchema):
    """One criterion on an attempt's held-out questions: passed before and after, first
    answers counted, and the flips the check confirmed by asking again."""

    scorer: str
    name: str
    graded: int
    before: int
    after: int
    fixed: int
    broken: int
    skill_id: UUID | None = Field(
        default=None,
        description="Original source identity, checked even when the optional display label is absent",
    )
    skill: str | None = Field(
        default=None,
        description="The skill the session's improver put this still-failing criterion down to",
    )


class VerdictFamily(BaseSchema):
    """One family of criteria on an attempt's held-out questions, counted case by case.

    `fixed` and `broken` count the cases that hold: every flipped one when `settled`
    by the family's own spread, else those the check confirmed by asking again.
    """

    family: str
    criteria: int = Field(description="How many criteria are counted in it")
    cases: int
    before: int
    after: int
    fixed: int
    broken: int
    settled: bool
    better: bool
    worse: bool
    skill_id: UUID | None = Field(
        default=None,
        description="Original source identity, checked even when the optional display label is absent",
    )
    skill: str | None = Field(
        default=None, description="The skill the session's improver put this family down to"
    )


class SearchVariantRead(BaseSchema):
    """One variant a search tried, and how it did on training questions."""

    id: UUID
    generation: int = Field(description="0 is the instructions the search started from")
    parent_id: UUID | None
    status: SearchVariantStatus
    train_score: float | None = Field(
        description="The share of required checks its answers passed on training questions - "
        "not a verdict: only the check after Changes measures the held-out questions"
    )
    cases_scored: int
    cases_passed: int
    cost_usd: Decimal
    rationale: str
    instructions: str


class SearchProgressRead(BaseSchema):
    """Where an attempt's search is and what it spent."""

    budget_usd: Decimal
    cost_usd: Decimal = Field(description="What the search itself has spent so far")
    grading_model_profile_id: UUID | None
    max_variants: int
    per_generation: int
    patience: int
    questions: int = Field(description="The training questions every variant is scored on")
    generation: int
    tried: int = Field(description="Variants scored or given up on, the starting one included")
    pending: int
    seed_score: float | None = Field(description="The starting instructions' own score")
    best_score: float | None
    stop_reason: (
        Literal["budget", "max_variants", "patience", "proposal", "questions", "no_variant"] | None
    ) = Field(
        description="Why the search ended: its budget, its variant limit, rounds that found "
        "nothing better, a proposal that failed, training questions it could no longer answer, "
        "or starting instructions that could not be graded"
    )
    chosen_variant_id: UUID | None = Field(
        description="The variant whose changes the attempt brought to Changes"
    )


class VariantSearchRead(SearchProgressRead):
    """Where an attempt's search is, what it spent and the best variants it found."""

    top: list[SearchVariantRead] = Field(
        default_factory=list,
        description="The best variants that beat the starting instructions, best first; a "
        "person may bring another of them to Changes",
    )


class SearchChoice(BaseSchema):
    """Bring another of a search's best variants to Changes, in place of the winner."""

    variant_id: UUID


class ImprovementIterationRead(BaseSchema):
    id: UUID
    number: int
    authoring_request_id: UUID | None
    batch_id: UUID | None
    eval_run_ids: list[UUID]
    candidate_spec_hash: str | None
    included_hunk_ids: list[UUID] | None = None
    note: str | None = Field(
        default=None, description="What the person who asked for this attempt told its helper"
    )
    previous_eval_run_ids: list[UUID] = Field(default_factory=list)
    attribution_eval_run_ids: dict[UUID, UUID] = Field(default_factory=dict)
    dropped_hunk_ids: list[UUID]
    dropped: list[DroppedHunk] = Field(default_factory=list)
    verdict: ImprovementVerdict | None
    verdict_detail: (
        dict[str, int | float | str | list[VerdictCriterion] | list[VerdictFamily] | None] | None
    )
    result_hash: str | None = Field(
        default=None,
        description="A fingerprint of the attempt's verdict and its detail as measured, the "
        "same for every reader. A review that judges a case again changes it; accepting "
        "sends it back",
    )
    held_out: int | None = Field(
        default=None,
        description="How many questions the attempt is measured on - kept aside, and no copy "
        "of its evidence: counted by its check once it ran, before that by the analysis or "
        "its draw; null until known",
    )
    cost_usd: Decimal
    started_at: datetime
    ended_at: datetime | None
    variant_search: VariantSearchRead | None = Field(
        default=None, description="A search attempt's progress and the variants it found"
    )


class ImprovementEvent(BaseSchema):
    action: str
    at: datetime
    stage: str | None = None
    status: str | None = None
    reason: str | None = None
    actor_user_id: UUID | None = Field(
        default=None,
        description="The person whose action this was; absent for the session's own steps",
    )
    actor_name: str | None = Field(
        default=None,
        description="That person's display name, for a reader who may see the member directory",
    )


class CheckAnswers(BaseSchema):
    """How far one side of a check has answered its questions."""

    answered: int = Field(description="First answers finished, failed ones included")
    total: int = Field(description="First answers asked")
    reused: bool = Field(
        default=False,
        description="Answered in an earlier run, so this check asked nothing new on this side",
    )


class NoisyAttempt(BaseSchema):
    """One attempt's answers to a question, first answer then each re-ask."""

    number: int
    baseline: list[bool | None]
    candidate: list[bool | None]


class NoisyQuestion(BaseSchema):
    """A held-out question whose grade changed without the agent changing."""

    case_id: UUID
    input: str = Field(description="The question the case asks")
    attempts: list[NoisyAttempt]


class AttemptNoise(BaseSchema):
    number: int
    baseline_unstable: int = Field(
        description="Held-out questions today's version answered both well and badly on re-asking"
    )
    candidate_unstable: int = Field(description="The same for the attempt's changed version")


class MeasurementNoise(BaseSchema):
    """Whether the session's test can tell a better version from a worse one.

    Read from the attempts' stored checks. Each attempt is measured on its own draw
    of held-out questions, so re-asks within an attempt and today's version on the
    questions two attempts share are what compare.
    """

    noisy: bool
    held_out: int = Field(
        description="Distinct held-out questions the attempts measured, across all of them; "
        "one attempt's own count is its iteration's held_out"
    )
    within: int = Field(
        default=0, description="Held-out questions graded both ways when asked again in one attempt"
    )
    shared: int = Field(default=0, description="Held-out questions two or more attempts measured")
    between: int | None = Field(
        default=None,
        description="Shared questions today's version was graded differently on in two "
        "attempts; null when too few are shared to tell",
    )
    too_few_shared: bool = Field(
        default=True, description="Fewer shared questions than it takes to compare attempts"
    )
    baseline_low: float | None = Field(
        description="Today's version's lowest pass rate on the shared questions across attempts"
    )
    baseline_high: float | None = Field(description="And its highest")
    baseline_spread: int | None = Field(
        description="Shared questions between today's version's lowest and highest score"
    )
    unstable: int = Field(
        description="Distinct held-out questions graded both ways when asked again, or "
        "differently for today's version on a shared question"
    )
    by_attempt: list[AttemptNoise] = Field(default_factory=list)
    examples: list[NoisyQuestion] = Field(default_factory=list)


class TryAgainBlocked(BaseSchema):
    """Why Try again would be refused, said before anyone presses it."""

    reason: Literal["nothing_to_learn", "missing_holdout"] = Field(
        description="nothing_to_learn: no answer the next attempt would read still fails. "
        "missing_holdout: another attempt would keep aside too few gradable questions to be "
        "measured, and the session's questions are fixed"
    )
    needed: int | None = Field(
        default=None,
        ge=1,
        description="With missing_holdout, how many more such questions another attempt needs",
    )


class NextStepBlocked(BaseSchema):
    """Why a waiting session's next step cannot be taken."""

    reason: Literal["missing_holdout"] = Field(
        description="missing_holdout: the attempt keeps aside too few gradable questions "
        "to measure its check, and the session's questions are fixed"
    )
    needed: int = Field(ge=1, description="How many more such questions the check needs")


class ImprovementStopRead(BaseSchema):
    """Only acknowledgement of a stop when its caller cannot read session details."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: UUID
    status: ImprovementStatus


class ImprovementRead(BaseSchema):
    monetary_terms: dict[str, JsonValue] = Field(default_factory=dict)

    round_hint: Literal["no_change", "inconclusive"] | None = Field(
        default=None,
        description="When the last two attempts changed nothing, or could not tell, another "
        "one is unlikely to help; only a hint, Try again stays available",
    )
    next_step: Literal["propose", "search", "check"] | None = Field(
        default=None,
        description="What a person's next step starts while the session waits: a proposal "
        "after Understand - or a search, in a search session - or the check of the chosen "
        "changes after Changes",
    )
    next_step_blocked: NextStepBlocked | None = Field(
        default=None,
        description="Why the next step cannot be taken at this stop; null when it can",
    )
    try_again_blocked: TryAgainBlocked | None = Field(
        default=None,
        description="Why Try again would be refused, for a caller who may continue the "
        "session; null when it would go on or is not offered",
    )
    published_version_id: UUID | None = None
    published_version: int | None = None
    next_version: int | None = None
    unmeasured_draft_edits: bool = Field(
        default=False,
        description=(
            "The draft differed from the version it is based on before the session "
            "started; publishing releases those edits too, which no check measured"
        ),
    )
    offer_automatic_check: bool = False
    can_restart: bool = False
    can_discard: bool = False
    improver_agent_id: UUID | None = None
    mode: ImprovementMode = ImprovementMode.STEPS

    id: UUID
    agent_id: UUID
    created_by_user_id: UUID | None
    status: ImprovementStatus
    stage: ImprovementStage | None
    iteration: int
    max_iterations: int
    base_version_id: UUID | None
    dataset_id: UUID
    dataset_version: int
    suite_id: UUID | None
    estimate_usd: Decimal
    budget_usd: Decimal
    spent_usd: Decimal
    best_iteration_id: UUID | None
    stop_reason: StopReason | None
    error: str | None = Field(
        description="Why the session failed or stopped, as an English sentence; null for a "
        "caller without runs:view"
    )
    error_code: ImprovementFailure | None = Field(
        default=None,
        description="`error` as a code, for a client to put in its own words; null on a "
        "session that failed before codes were recorded",
    )
    error_params: dict[str, int] | None = Field(
        default=None,
        description="The numbers `error` names: `missing` for `too_few_held_out`, `minimum` "
        "for `search_too_few_training`",
    )
    created_at: datetime
    finished_at: datetime | None
    iterations: list[ImprovementIterationRead] = Field(default_factory=list)
    timeline: list[ImprovementEvent] = Field(default_factory=list)
    knowledge_eval_run_ids: list[UUID] = Field(default_factory=list)
    deferred_topic_ids: list[UUID] = Field(
        default_factory=list,
        description="Knowledge documents set aside with Not now in this session",
    )
    baseline_answers: CheckAnswers | None = Field(
        default=None,
        description="How far the first attempt's check has asked the agent as it is today; "
        "none before that check starts",
    )
    candidate_answers: CheckAnswers | None = Field(
        default=None,
        description="How far the current attempt's check has asked the changed agent; "
        "none before that check starts",
    )
    measurement_noise: MeasurementNoise | None = Field(
        default=None,
        description="Whether the test told the versions apart; none while the session works, "
        "before an attempt is measured, for a reader without runs:view, or in a list of "
        "sessions - read the session for it",
    )


class ImprovementAwaiting(BaseSchema):
    """A session waiting for a person, as a list of them shows it."""

    id: UUID
    agent_id: UUID
    agent_name: str
    status: ImprovementStatus
    stage: ImprovementStage | None
    iteration: int
    max_iterations: int
    created_at: datetime
    next_step_blocked: NextStepBlocked | None = Field(
        default=None,
        description="Why the next step cannot be taken at this stop; null when it can",
    )


class TopicDeferral(BaseSchema):
    """Set a knowledge document aside for this session, or bring it back."""

    later: bool


class ImprovementContinue(MonetaryInputSchema):
    budget_usd: Decimal = Field(gt=0, max_digits=12, decimal_places=6)


class ContinuationEstimate(BaseSchema):
    mode: Literal["next_step", "next_round", "resume", "retry"]
    number: int
    total_usd: Decimal = Field(description="The most the step may cost; consent is given to it")
    expected_usd: Decimal = Field(
        description="What the step most likely costs: a check without the repeat an "
        "inconclusive result gets, or asking again the answers whose result changed"
    )
    budget_usd: Decimal
    affordable: bool
    candidate_hash: str


class ContinuationConsent(ImprovementContinue):
    confirmed: Literal[True]
    estimate_usd: Decimal = Field(ge=0, max_digits=12, decimal_places=6)
    candidate_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    note: str | None = Field(
        default=None,
        max_length=2000,
        description="With Try again only: what the attempt's helper should keep in mind, "
        "read beside its evidence",
    )


class ImprovementDiscard(BaseSchema):
    confirmed: Literal[True]


class AttributionEstimate(BaseSchema):
    changes: int
    total_usd: Decimal
    affordable: bool
    already_started: bool


class AttributionConsent(BaseSchema):
    confirmed: Literal[True]
    estimate_usd: Decimal = Field(ge=0, max_digits=12, decimal_places=6)


class ImprovementFinish(BaseSchema):
    """Accepting the attempt a person reviewed, bound to what they saw.

    `attempt`, `candidate_spec_hash` and `result_hash` are the attempt's number and
    its `ImprovementIterationRead` fingerprints as the reviewer read them; the
    session must still hold exactly that attempt, measured as it was, or the
    request is refused with 409.
    """

    confirmed: Literal[True]
    attempt: int = Field(ge=1, le=10, description="The number of the attempt that was reviewed")
    candidate_spec_hash: str = Field(
        pattern=r"^[0-9a-f]{64}$",
        description="The reviewed attempt's `candidate_spec_hash`, from the session's read",
    )
    result_hash: str = Field(
        pattern=r"^[0-9a-f]{64}$",
        description="The reviewed attempt's `result_hash`, from the session's read",
    )
    publish: bool = False
    publish_unmeasured_edits: bool = Field(
        default=False,
        description=(
            "Publish although the draft held edits before the session started, which "
            "it never measured; required with `publish` when `unmeasured_draft_edits`"
        ),
    )
    automatic_check: bool = False
    round: int | None = Field(
        default=None,
        ge=1,
        le=10,
        description=(
            "The checked attempt to accept, for a session that stopped without one waiting; "
            "selected first, as selecting it on its own does"
        ),
    )


class ImprovementFinished(BaseSchema):
    session: ImprovementRead
    version_id: UUID | None = None
    version: int | None = None


class KnowledgeCheckTarget(BaseSchema):
    topic_id: UUID
    mode: Literal["context", "retrieval"] = "context"
    round: int = Field(ge=1, le=3)
    case_ids: list[UUID] = Field(min_length=1, max_length=1000)


class KnowledgeCheckEstimate(BaseSchema):
    total_usd: Decimal
    affordable: bool
    can_measure: bool
    cases: int
    excluded: int
    supported: bool
    draft_hash: str
    reason: str | None = None


class KnowledgeCheckConsent(KnowledgeCheckTarget):
    confirmed: Literal[True]
    estimate_usd: Decimal = Field(ge=0, max_digits=12, decimal_places=6)
    draft_hash: str = Field(min_length=64, max_length=64)


class KnowledgeAdded(BaseSchema):
    """The document since added to cover what an answer was missing."""

    document_id: UUID
    filename: str
    knowledge_base_id: UUID
    added_at: datetime | None = Field(description="When the document covered the topic")


class EvidenceGrade(BaseSchema):
    """How one check or judge criterion graded a test answer."""

    scorer: ScorerKind
    name: str
    status: ScorerStatus
    reason: str


class EvidenceSkill(BaseSchema):
    """A skill one example's run used."""

    skill_id: UUID
    name: str


class ImprovementEvidenceItem(BaseSchema):
    run_id: UUID
    conversation_id: UUID | None
    kind: Literal["chat", "train_eval"]
    status: str
    rating: int
    question: str | None
    answer: str | None
    comments: list[str]
    grades: list[EvidenceGrade] = Field(
        default_factory=list, description="How a test question's answer was graded"
    )
    branch: CauseBranch = Field(description="The column the classifier put it in")
    reason: str | None = None
    topic_id: UUID | None = Field(
        default=None,
        description="The knowledge gap topic its miss joined, when one did; examples sharing one "
        "are one problem",
    )
    knowledge_added: KnowledgeAdded | None = Field(
        default=None,
        description="For an answer missing knowledge, the document added since to its topic: "
        "nothing is left to draft for it",
    )
    skills: list[EvidenceSkill] = Field(
        default_factory=list,
        description="The skills the agent itself used in its run, where the reader may see them",
    )


class ImprovementEvidence(BaseSchema):
    items: list[ImprovementEvidenceItem]
    sample_limit: int
    training_failures: int


class ImprovementSelection(BaseSchema):
    hunk_ids: list[UUID] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def _distinct(self) -> ImprovementSelection:
        if len(set(self.hunk_ids)) != len(self.hunk_ids):
            raise ValueError("Choose each change once")
        return self


class ChangeEdit(BaseSchema):
    """A person's edit of one proposed change's text while the session waits at Changes;
    null puts back the text that was proposed. Kept exactly as typed: whitespace at either
    end is part of the passage."""

    model_config = ConfigDict(str_strip_whitespace=False)

    edited_text: Annotated[str, AfterValidator(visible)] | None = Field(max_length=20000)


class SelectionEstimate(BaseSchema):
    suggestions: int
    total_usd: Decimal
    affordable: bool
    candidate_hash: str


class SelectionConsent(ImprovementSelection):
    confirmed: Literal[True]
    estimate_usd: Decimal = Field(ge=0, max_digits=12, decimal_places=6)
    candidate_hash: str = Field(min_length=64, max_length=64)


class ImprovementSkillProblem(BaseSchema):
    """A problem the session's improver found in a skill rather than in the agent."""

    problem: str
    evidence: list[EvidenceItemRead] = Field(default_factory=list)


class ImprovementSkillNewVersion(BaseSchema):
    """A newer main version the agent could move to, through the skill's own flow."""

    kind: Literal["update_pinned", "catch_up_fork"] = Field(
        description="Move a pinned agent up, or bring the fork it follows up to main"
    )
    to_version: int = Field(description="Main's newest version")


class ImprovementSkill(BaseSchema):
    """One skill the agent reads, as an Improve session on the agent sees it."""

    skill_id: UUID
    name: str
    binding: SkillBindingRead | None = Field(
        description="The version the agent's served version reads, or its draft's while none "
        "is served; null where only an inline specialist binds the skill"
    )
    agents_on_line: int | None = Field(
        description="Agents the caller may see that read the line an Improve of this skill "
        "changes - the fork the agent follows, or main; null as `binding` is"
    )
    hidden_agents: int = Field(
        default=0, description="Agents using the skill, on any line, that the caller may not see"
    )
    problems: list[ImprovementSkillProblem] = Field(default_factory=list)
    can_improve: bool = Field(description="The caller may edit the skill, so may improve it")
    update: ImprovementSkillNewVersion | None = None


class ImprovementSkills(BaseSchema):
    items: list[ImprovementSkill]
