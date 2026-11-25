"""Search many variants of a skill's body within one Improve attempt on its line.

A skill has no questions of its own to learn from: its test set is kept aside whole
for the check. So a search on a skill line learns from one agent of the line - the
person's pick, by default the one that used the skill most - and from the stored
training questions of the dataset that agent's skill check measures it on. The same
dataset's held-out questions, every other agent's questions and the skill's test set
are never read until the check.

Each variant answers as the agent's served, published version with the variant
served in place of the line's body, exactly as the check runs it, and is graded on
the dataset's grading. The loop is `app.services.improvement_search`'s; this module
says what a skill session searches with, prices nothing on the runs it causes - a
skill session counts its spend on its own rows - and turns the winner into edits to
the body for Changes. The description and files are never searched.
"""

from collections.abc import Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Literal, cast
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities.skills import SkillBody
from app.core.exceptions import (
    AppException,
    AuthorizationError,
    NotFoundError,
)
from app.core.field_errors import refused_field
from app.core.permissions import AuthContext, Perm
from app.db.models.agent import Agent
from app.db.models.authoring import HunkKind
from app.db.models.dataset import Dataset
from app.db.models.improvement import (
    ImprovementSearchVariant,
    SearchProgress,
    SearchSettings,
    StopReason,
)
from app.db.models.skill import Skill
from app.db.models.skill_improvement import (
    SkillImprovementIteration,
    SkillImprovementRun,
    SkillSearchProgress,
    SkillSearchTarget,
)
from app.db.models.skill_version import SkillFork, SkillVersion
from app.db.session import get_worker_db_context
from app.repositories import (
    agent_repo,
    authoring_repo,
    dataset_repo,
    improvement_repo,
    skill_improvement_repo,
    skill_repo,
    skill_usage_repo,
    skill_version_repo,
)
from app.schemas.dataset_helpers import DatasetHelper
from app.schemas.eval_run import EvalRunRequest
from app.schemas.scoring import DatasetScoring
from app.schemas.skill_improvement import SkillSearchVariantRead, SkillVariantSearchRead
from app.services.access import AGENT, accessible_ids, resolve_access
from app.services.agent_registry import PublishedCandidate
from app.services.background_jobs import enqueue
from app.services.dataset import DatasetService
from app.services.eval_run import EvalRunService, scoring_hash
from app.services.improvement_data import input_hash, split_seed
from app.services.improvement_search import (
    MIN_TRAIN_QUESTIONS,
    Answerer,
    ImprovementSearchService,
    PromptFrame,
    SearchLoop,
    SearchSubject,
    draw_questions,
    progress_read,
    starting_progress,
    variant_hash,
    variant_hunks,
    winner,
    with_grader,
)
from app.services.improvement_states import SEARCH_CHOICES
from app.services.skill_agents import LineAgent, SkillAgentService
from app.services.skill_check import SkillCheckService
from app.services.skill_versions import SkillVersionService
from app.worker.jobs import (
    ADVANCE_SKILL_IMPROVEMENT,
    SEARCH_SKILL_IMPROVEMENT,
    AdvanceSkillImprovement,
    SearchSkillImprovement,
)

type SearchAgentReason = Literal[
    "too_few_questions", "no_run_access", "no_dataset", "no_dataset_access"
]
"""Why an agent of the line cannot be searched with: too few training questions in the
dataset its check uses, no run access to the agent, no such dataset, or no run access
to it."""


@dataclass(frozen=True)
class SearchRefusal:
    """Why a search cannot begin, and the stop that says so: the agent left the line or its
    grading changed, the person who took the step lost access, or too few questions."""

    reason: StopReason
    message: str


@dataclass(frozen=True)
class TrainedOn:
    """The questions a search attempt trained on, as a check leaves them out: the
    conversations and runs they were taken from, and their hashed inputs."""

    conversations: list[UUID] = field(default_factory=list)
    run_ids: list[UUID] = field(default_factory=list)
    input_hashes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class SearchAgentOption:
    """One agent of the line a search could answer with, and why not when it cannot.

    Attributes:
        agent: The agent, one the person may see.
        agent_version: The version of it the line reaches, which the check runs too.
        uses: How often its served runs used the skill in the session's window.
        dataset: The dataset its skill check measures it on.
        train_questions: That dataset's stored training questions.
        reason: Why it cannot be searched with; `None` when it can.
    """

    agent: Agent
    agent_version: int
    uses: int
    dataset: Dataset | None
    train_questions: int
    reason: SearchAgentReason | None

    @property
    def available(self) -> bool:
        return self.reason is None


class SkillSearchService:
    """Chooses the agent a skill search answers with, begins the search and hands on its
    winner; the search itself runs in `SkillSearchWorker`."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.skill_agents = SkillAgentService(db)
        self.checks = SkillCheckService(db)

    async def options(
        self, ctx: AuthContext, skill: Skill, fork_id: UUID | None, *, window_days: int
    ) -> tuple[list[SearchAgentOption], int]:
        """The line's agents the person may see, most used first, and how many they may not.

        An agent they may not see is counted, never named.
        """
        reached = await self.skill_agents.line_agents(skill, fork_id)
        agents = [item.agent for item in reached]
        visible = await accessible_ids(self.db, ctx, agents, Perm.AGENTS_VIEW, resource_type=AGENT)
        runnable = await accessible_ids(self.db, ctx, agents, Perm.AGENTS_RUN, resource_type=AGENT)
        uses = {
            row.agent_id: row.loads
            for row in await skill_usage_repo.usage_by_agent(
                self.db,
                organization_id=ctx.organization_id,
                skill_id=skill.id,
                since=datetime.now(UTC) - timedelta(days=window_days),
            )
        }
        found: list[tuple[LineAgent, Dataset | None, SearchAgentReason | None]] = []
        for item in reached:
            if item.agent.id not in visible:
                continue
            dataset = await self.checks.own_dataset(ctx, item.agent.id)
            reason: SearchAgentReason | None = None
            if item.agent.id not in runnable:
                reason = "no_run_access"
            elif dataset is None:
                reason = "no_dataset"
            elif not await self._runs_dataset(ctx, dataset):
                reason = "no_dataset_access"
            found.append((item, dataset, reason))
        counts = await dataset_repo.train_case_counts(
            self.db,
            {
                dataset.id: dataset.latest_version
                for _, dataset, reason in found
                if dataset is not None and reason is None
            },
            organization_id=ctx.organization_id,
        )
        options: list[SearchAgentOption] = []
        for item, dataset, reason in found:
            train = 0 if dataset is None or reason is not None else counts.get(dataset.id, 0)
            if reason is None and train < MIN_TRAIN_QUESTIONS:
                reason = "too_few_questions"
            options.append(
                SearchAgentOption(
                    agent=item.agent,
                    agent_version=item.agent_version,
                    uses=uses.get(item.agent.id, 0),
                    dataset=dataset,
                    train_questions=train,
                    reason=reason,
                )
            )
        options.sort(key=lambda option: (-option.uses, option.agent.name, str(option.agent.id)))
        return options, len(agents) - len(options)

    @staticmethod
    def default(options: Sequence[SearchAgentOption]) -> SearchAgentOption | None:
        """The most used agent that can be searched with, else the most used one."""
        return next((option for option in options if option.available), None) or next(
            iter(options), None
        )

    async def chosen(
        self, ctx: AuthContext, options: Sequence[SearchAgentOption], agent_id: UUID | None
    ) -> SearchAgentOption | None:
        """The option for `agent_id`, or the default without one.

        Raises:
            NotFoundError: No agent the caller may see has that id.
            BadRequestError: The agent is not one the line serves.
        """
        if agent_id is None:
            return self.default(options)
        found = next((option for option in options if option.agent.id == agent_id), None)
        if found is not None:
            return found
        agent = await agent_repo.get(self.db, agent_id, organization_id=ctx.organization_id)
        if agent is None or not await resolve_access(
            self.db, ctx, agent, Perm.AGENTS_VIEW, resource_type=AGENT
        ):
            raise NotFoundError(message="Agent not found", details={"search_agent_id": agent_id})
        raise refused_field("search_agent_id", "Choose an agent that this line of the skill serves")

    async def begin(
        self,
        ctx: AuthContext,
        run: SkillImprovementRun,
        iteration: SkillImprovementIteration,
        *,
        skill: Skill,
        base: SkillVersion,
    ) -> SearchRefusal | None:
        """Pin what the variants answer with, draw their questions and queue the starting body.

        Returns why the search cannot begin, or `None` once it began.
        """
        progress = iteration.search
        assert progress is not None, "a search attempt is given its settings when it is made"
        options, _ = await self.options(ctx, skill, run.fork_id, window_days=run.window_days)
        option = next(
            (item for item in options if str(item.agent.id) == progress.get("agent_id")), None
        )
        if option is None:
            reached = await self.skill_agents.line_agents(skill, run.fork_id)
            if any(str(item.agent.id) == progress.get("agent_id") for item in reached):
                return SearchRefusal(
                    StopReason.PERMISSION,
                    "Whoever took the step can no longer see the agent chosen for the search",
                )
            return SearchRefusal(
                StopReason.STALE, "The agent chosen for the search no longer answers on this line"
            )
        if option.reason in ("no_run_access", "no_dataset_access"):
            return SearchRefusal(
                StopReason.PERMISSION,
                "Whoever took the step can no longer run the agent chosen for the search or "
                "its dataset",
            )
        if option.dataset is None or not option.available:
            return SearchRefusal(
                StopReason.NO_DATA,
                "The agent chosen for the search no longer has a dataset with at least "
                f"{MIN_TRAIN_QUESTIONS} training questions",
            )
        try:
            target = await self._target(ctx, option.agent, option.agent_version, option.dataset)
        except AppException as refused:
            return SearchRefusal(
                StopReason.STALE,
                f"The chosen agent's questions cannot be scored: {refused.message}",
            )
        train = await ImprovementSearchService(self.db).train_questions(
            organization_id=run.organization_id,
            dataset_id=UUID(target["dataset_id"]),
            dataset_version=target["dataset_version"],
            drawn=None,
        )
        chosen = draw_questions(
            [case.case_id for case in train],
            size=progress["settings"]["minibatch"],
            seed=split_seed(run.id, iteration.number),
        )
        spent = await skill_improvement_repo.spent(
            self.db, run.id, organization_id=run.organization_id
        )
        await skill_improvement_repo.update_iteration(
            self.db,
            iteration=iteration,
            values={
                "search": SkillSearchProgress(
                    **starting_progress(progress["settings"], chosen, spent=spent),
                    agent_id=target["agent_id"],
                    target=target,
                )
            },
        )
        await improvement_repo.add_variants(
            self.db,
            organization_id=run.organization_id,
            skill_iteration_id=iteration.id,
            generation=0,
            variants=[(None, base.content, variant_hash(base.content), "")],
        )
        await self.queue(run)
        return None

    async def _target(
        self, ctx: AuthContext, agent: Agent, agent_version: int, dataset: Dataset
    ) -> SkillSearchTarget:
        """The served version and the grading a skill check of it would run, pinned now."""
        evals = EvalRunService(self.db)
        version = await agent_repo.get_version_by_number(
            self.db, agent_id=agent.id, number=agent_version, organization_id=ctx.organization_id
        )
        assert version is not None, "a line reaches a version its agent published"
        plan = await evals.plan(
            ctx,
            agent.id,
            EvalRunRequest(
                dataset_id=dataset.id,
                dataset_version=dataset.latest_version,
                version=agent_version,
            ),
        )
        judge = await evals._judge_agent(ctx, plan.scoring.judge.agent_id) if plan.judged else None
        judge_version_id = (
            plan.judge_version_id
            if plan.judge_pinned
            else (judge.current_version_id if judge else None)
        )
        return SkillSearchTarget(
            agent_id=str(agent.id),
            agent_version=agent_version,
            version_id=str(version.id),
            dataset_id=str(dataset.id),
            dataset_version=plan.dataset_version.number,
            scoring=plan.scoring.model_dump(mode="json"),
            scoring_hash=scoring_hash(DatasetScoring.model_validate(dataset.scoring)),
            judge_version_id=None if judge_version_id is None else str(judge_version_id),
        )

    async def trained_on(self, iteration: SkillImprovementIteration) -> TrainedOn:
        """What the attempt's search scored its variants on and showed the improver, for its
        check to leave out; nothing for an attempt that did not search."""
        progress = iteration.search
        target = None if progress is None else progress.get("target")
        if progress is None or target is None:
            return TrainedOn()
        cases = await ImprovementSearchService(self.db).train_questions(
            organization_id=iteration.organization_id,
            dataset_id=UUID(target["dataset_id"]),
            dataset_version=target["dataset_version"],
            drawn={UUID(case_id) for case_id in progress.get("case_ids", [])},
        )
        return TrainedOn(
            conversations=[
                case.source_conversation_id for case in cases if case.source_conversation_id
            ],
            run_ids=[case.source_run_id for case in cases if case.source_run_id],
            input_hashes=sorted({input_hash(case.input) for case in cases}),
        )

    async def stale(self, run: SkillImprovementRun, target: SkillSearchTarget) -> str | None:
        """Why what the search pinned no longer holds - the agent left the line or published
        another version, or the dataset's grading changed - or `None` while it holds."""
        skill = await skill_repo.get(self.db, run.skill_id, organization_id=run.organization_id)
        assert skill is not None, "a session goes with its skill"
        reached = await self.skill_agents.line_agents(skill, run.fork_id)
        served = next((item for item in reached if str(item.agent.id) == target["agent_id"]), None)
        if served is None or served.agent_version != target["agent_version"]:
            return "The agent the search answers with left this line or published another version"
        dataset = await dataset_repo.get(
            self.db, UUID(target["dataset_id"]), organization_id=run.organization_id
        )
        if (
            dataset is None
            or scoring_hash(DatasetScoring.model_validate(dataset.scoring))
            != target["scoring_hash"]
        ):
            return "The grading of the dataset the search scores on changed"
        return None

    async def queue(self, run: SkillImprovementRun) -> None:
        """Keep one unit of the search queued; one runs per organization, agent searches too."""
        await enqueue(
            self.db,
            SEARCH_SKILL_IMPROVEMENT,
            SearchSkillImprovement(run_id=run.id, organization_id=run.organization_id),
            organization_id=run.organization_id,
            dedupe_key=f"skill-improvement-search:{run.id}",
            concurrency_key=f"improvement-search:{run.organization_id}",
        )

    async def winners(
        self, run: SkillImprovementRun, iteration: SkillImprovementIteration
    ) -> list[ImprovementSearchVariant]:
        progress = iteration.search
        assert progress is not None, "only a search attempt has winners"
        variants = await _variants(self.db, run, iteration)
        return winner(variants, progress.get("seed_score"))

    async def adopt(
        self,
        run: SkillImprovementRun,
        iteration: SkillImprovementIteration,
        *,
        base: SkillVersion,
        variant: ImprovementSearchVariant,
    ) -> UUID:
        """Make a variant the attempt's candidate: a batch of its edits to the line's body."""
        progress = iteration.search
        assert progress is not None, "only a search attempt adopts a variant"
        seed = progress.get("seed_score")
        batch = await authoring_repo.create_skill_batch(
            self.db,
            organization_id=run.organization_id,
            skill_id=run.skill_id,
            fork_id=run.fork_id,
            base_skill_version_id=base.id,
            skill_improvement_run_id=run.id,
            request_id=None,
            source_started_at=iteration.created_at,
            expected_effect=(
                f"Passed {variant.train_score or 0:.0%} of required checks on "
                f"{variant.cases_scored} training questions of one agent, against "
                f"{seed or 0:.0%} for the current text. Not yet checked on the line's agents."
            ),
            evidence_conversation_ids=[],
        )
        await authoring_repo.add_hunks(
            self.db,
            organization_id=run.organization_id,
            batch_id=batch.id,
            hunks=variant_hunks(
                base.content,
                variant.instructions,
                rationale=variant.rationale or "The best variant the search found",
                kind=HunkKind.SKILL_BODY,
            ),
        )
        await skill_improvement_repo.update_iteration(
            self.db,
            iteration=iteration,
            values={
                "batch_id": batch.id,
                "included_hunk_ids": None,
                "search": {**progress, "chosen_variant_id": str(variant.id)},
            },
        )
        return batch.id

    async def may_see_variants(
        self, ctx: AuthContext, iteration: SkillImprovementIteration
    ) -> bool:
        """Whether the caller may run the agent and the dataset the search answered from: a
        variant is written from that dataset's questions and reference answers. Edit access
        to the skill and `runs:view` are the caller's to have checked already."""
        target = None if iteration.search is None else iteration.search.get("target")
        if target is None:
            return False
        agent = await agent_repo.get(
            self.db, UUID(target["agent_id"]), organization_id=ctx.organization_id
        )
        if agent is None or not await resolve_access(
            self.db, ctx, agent, Perm.AGENTS_RUN, resource_type=AGENT
        ):
            return False
        dataset = await dataset_repo.get(
            self.db, UUID(target["dataset_id"]), organization_id=ctx.organization_id
        )
        return dataset is not None and await self._runs_dataset(ctx, dataset)

    async def read(
        self,
        ctx: AuthContext,
        run: SkillImprovementRun,
        iteration: SkillImprovementIteration,
        *,
        variants_text: bool,
    ) -> SkillVariantSearchRead:
        """The search's progress; the agent it answers with only to a caller who may see the
        agent, and its best variants only with `variants_text`."""
        progress = iteration.search
        assert progress is not None, "only a search attempt has a search to read"
        variants = await _variants(self.db, run, iteration)
        spent = await skill_improvement_repo.spent(
            self.db, run.id, organization_id=run.organization_id
        )
        shown = progress_read(progress, variants, spent=spent)
        agent_id = progress.get("agent_id")
        agent = (
            None
            if agent_id is None
            else await agent_repo.get(self.db, UUID(agent_id), organization_id=ctx.organization_id)
        )
        visible = agent is not None and await resolve_access(
            self.db, ctx, agent, Perm.AGENTS_VIEW, resource_type=AGENT
        )
        target = progress.get("target")
        return SkillVariantSearchRead(
            **shown.model_dump(),
            agent_id=agent.id if visible and agent is not None else None,
            agent_name=agent.name if visible and agent is not None else None,
            agent_version=None if target is None or not visible else target["agent_version"],
            top=[
                SkillSearchVariantRead.model_validate(v)
                for v in winner(variants, progress.get("seed_score"))[:SEARCH_CHOICES]
            ]
            if variants_text
            else [],
        )

    async def _runs_dataset(self, ctx: AuthContext, dataset: Dataset) -> bool:
        try:
            await DatasetService(self.db).get(ctx, dataset.id, perm=Perm.DATASETS_RUN)
        except AuthorizationError, NotFoundError:
            return False
        return True


async def _variants(
    db: AsyncSession, run: SkillImprovementRun, iteration: SkillImprovementIteration
) -> list[ImprovementSearchVariant]:
    return await improvement_repo.list_variants(
        db, organization_id=run.organization_id, skill_iteration_id=iteration.id
    )


class SkillBodySubject(SearchSubject[SkillImprovementRun, SkillImprovementIteration]):
    """A search over a skill's body, in an Improve session on one line of the skill."""

    frame = PromptFrame(
        subject="the body of a skill, the instructions AI agents load when a task calls for it",
        noun="skill body",
    )
    tracks_costs = True

    async def get_run(self, db: AsyncSession, *, lock: bool) -> SkillImprovementRun | None:
        return await skill_improvement_repo.get_run(
            db, self.run_id, organization_id=self.organization_id, lock=lock
        )

    async def get_attempt(
        self, db: AsyncSession, run: SkillImprovementRun
    ) -> SkillImprovementIteration | None:
        return await skill_improvement_repo.get_iteration(
            db, organization_id=self.organization_id, run_id=run.id, number=run.iteration
        )

    async def update_attempt(
        self, db: AsyncSession, attempt: SkillImprovementIteration, values: dict[str, object]
    ) -> None:
        await skill_improvement_repo.update_iteration(db, iteration=attempt, values=values)

    async def touch(self, db: AsyncSession, run: SkillImprovementRun) -> None:
        await skill_improvement_repo.update_run(
            db, run=run, values={"heartbeat_at": datetime.now(UTC)}
        )

    async def spent(self, db: AsyncSession, run: SkillImprovementRun) -> Decimal:
        return await skill_improvement_repo.spent(db, run.id, organization_id=self.organization_id)

    async def record_cost(self, db: AsyncSession, attempt_id: UUID, cost: Decimal) -> None:
        await skill_improvement_repo.add_search_cost(
            db, attempt_id, organization_id=self.organization_id, cost=cost
        )

    async def prepare(
        self,
        db: AsyncSession,
        ctx: AuthContext,
        run: SkillImprovementRun,
        progress: SearchProgress,
    ) -> Answerer | None:
        target = _target_of(progress)
        skill = await skill_repo.get(db, run.skill_id, organization_id=self.organization_id)
        assert skill is not None, "a session goes with its skill"
        fork = await _fork(db, skill, run.fork_id)
        if (
            SkillVersionService.line_latest(skill, fork) != run.base_version_id
            or await SkillSearchService(db).stale(run, target) is not None
        ):
            return None
        base = await skill_version_repo.get_version(
            db, run.base_version_id, organization_id=self.organization_id, skill_id=run.skill_id
        )
        assert base is not None, "a session's base is a version its line served"
        return Answerer(
            agent_id=UUID(target["agent_id"]),
            seed=base.content,
            candidate=_candidate(run, target, base),
            request=EvalRunRequest(
                dataset_id=UUID(target["dataset_id"]),
                dataset_version=target["dataset_version"],
                version=target["agent_version"],
            ),
        )

    def dataset(self, run: SkillImprovementRun, progress: SearchProgress) -> tuple[UUID, int]:
        target = _target_of(progress)
        return UUID(target["dataset_id"]), target["dataset_version"]

    def grading(
        self, run: SkillImprovementRun, progress: SearchProgress
    ) -> tuple[DatasetScoring, UUID | None]:
        target = _target_of(progress)
        judge = target["judge_version_id"]
        return (
            with_grader(DatasetScoring.model_validate(target["scoring"]), progress["settings"]),
            None if judge is None else UUID(judge),
        )

    def session_ref(self, run: SkillImprovementRun) -> UUID | None:
        return None

    def helper(self, run: SkillImprovementRun) -> DatasetHelper:
        return DatasetHelper()

    async def queue(self, db: AsyncSession, run: SkillImprovementRun) -> None:
        await SkillSearchService(db).queue(run)

    async def advance(self, db: AsyncSession, run: SkillImprovementRun) -> None:
        await enqueue(
            db,
            ADVANCE_SKILL_IMPROVEMENT,
            AdvanceSkillImprovement(run_id=run.id, organization_id=run.organization_id),
            organization_id=run.organization_id,
            concurrency_key=f"skill-improvement:{run.skill_id}",
            dedupe_key=f"{run.id}:search:{run.iteration}",
        )

    def owner(self, attempt: SkillImprovementIteration) -> tuple[UUID | None, UUID | None]:
        return None, attempt.id


class SkillSearchWorker(SearchLoop[SkillImprovementRun, SkillImprovementIteration]):
    """One unit of a search over a skill's body."""

    def __init__(
        self,
        run_id: UUID,
        organization_id: UUID,
        *,
        sessions: Callable[[], AbstractAsyncContextManager[AsyncSession]] = get_worker_db_context,
    ) -> None:
        super().__init__(SkillBodySubject(run_id, organization_id), sessions=sessions)


def search_settings_of(iteration: SkillImprovementIteration) -> SearchSettings:
    """The search settings an attempt of a search session runs with."""
    assert iteration.search is not None, "every attempt of a search session has settings"
    return iteration.search["settings"]


def _target_of(progress: SearchProgress) -> SkillSearchTarget:
    # The loop hands every subject its attempt's progress as an agent search's; a skill
    # attempt's carries the target its search pinned as well.
    target = cast(SkillSearchProgress, progress).get("target")
    assert target is not None, "a skill search pins its target when it begins"
    return target


def _candidate(
    run: SkillImprovementRun, target: SkillSearchTarget, base: SkillVersion
) -> Callable[[str], PublishedCandidate]:
    """The agent's served version with a variant served as the line's body; the check
    serves a candidate the same way, so the search measures what the check will."""

    def candidate(text: str) -> PublishedCandidate:
        return PublishedCandidate(
            version_id=UUID(target["version_id"]),
            skill_bodies={
                run.skill_id: SkillBody(
                    description=base.description, content=text, fork_id=run.fork_id
                )
            },
        )

    return candidate


async def _fork(db: AsyncSession, skill: Skill, fork_id: UUID | None) -> SkillFork | None:
    if fork_id is None:
        return None
    return await skill_version_repo.get_fork(
        db, fork_id, organization_id=skill.organization_id, skill_id=skill.id
    )
