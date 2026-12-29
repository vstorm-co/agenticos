"""What the authoring assistant reads, and checking what it quotes back.

The assistant has no tools. Chat evidence and completed train-part eval answers
are gathered under the caller's authority and handed to it with train-only tag
and judge-criterion feedback. Holdout answers, notes and grades never enter the
pack. Each paid comparison freezes its held-out case identities and excludes
copies of every question the assistant read, including lost provenance.

Everything it quotes back is checked against the same evidence before anybody
sees it. A quote that is not, word for word, in the run it names is dropped
and counted - so a hallucinated or prompt-injected quote never dresses a change
up as supported.
"""

import json
import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.failures import recorded_failure
from app.agents.untrusted_text import fence
from app.core.permissions import AuthContext, Perm
from app.db.models.conversation import Message
from app.db.models.skill_usage import RunSkillUse
from app.repositories import (
    agent_repo,
    authoring_repo,
    conversation_repo,
    personal_data_repo,
    skill_usage_repo,
)
from app.repositories.authoring import EvidenceRun
from app.schemas.authoring import (
    MAX_EVIDENCE_ITEMS,
    MAX_QUOTE_CHARS,
    CheckedQuote,
    EvidenceQuote,
    EvidenceSource,
)
from app.schemas.scoring import ScorerResult
from app.services.access import AGENT, DATASET, accessible_ids
from app.services.authz import PrincipalService
from app.services.conversation import ConversationService
from app.services.dataset import redact_credentials
from app.services.eval_comparison import Attempt, Outcome
from app.services.scorers import MAX_MISSING_NAMED, missing_keys

MAX_EVIDENCE_RUNS = 20
"""The most runs one request reads."""

GROUP_SIZE = 5
"""How many runs one digest reads, when the evidence is too long to read at once."""

PACK_BUDGET_CHARS = 24_000
"""How much evidence the proposal reads directly; past it, groups are digested first."""

_TURN_CHARS = 2_000
_ARGS_CHARS = 300
_MESSAGES_PER_RUN = 40
_SPACE = re.compile(r"\s+")


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else f"{text[:limit]} [...]"


def _shown(text: str, limit: int) -> str:
    """Text a person or a tool wrote, as the assistant is shown and may quote it.

    Redacted before it is cut, so a cut cannot leave half a key the detector no
    longer recognises.
    """
    return _clip(redact_credentials(text)[0] or text, limit)


def _normal(text: str) -> str:
    return _SPACE.sub(" ", text).strip()


@dataclass(frozen=True)
class PackedRun:
    """One run as the assistant reads it.

    Attributes:
        run_id: The run.
        conversation_id: Its conversation, which a check leaves out of measurement.
        status: How it ended.
        rating: -1 rated down, 1 rated up, 0 unrated.
        comments: What readers said with their down-ratings.
        prompt: What was asked.
        answer: What the agent answered.
        calls: The tools it called, with clipped arguments.
        error: Why it failed, when it did.
        people: Whose words it holds - who asked, and who commented - so a
            quote of somebody being erased is not written down.
        grades: How a test answer was graded, one result per check and criterion.
        evidence_kind: `chat` for a conversation with a real person, `train_eval`
            for a test question from a dataset answered in a train-part eval.
        number: Its place among the pack's items of the same kind, from 1; 0
            until a pack numbers it.
        skill_use: For a skill's evidence, whether the run opened the skill or read
            its files (`used`), or only named a path in its workspace folder
            (`probable`).
        via_delegate: The skill was used by an agent this run delegated to.
        masked: Its text was withheld from a reader who may not open its
            conversation.
        uncovered_keys: Keys a test answer is missing that no source of the agent
            holds, by label, from the agent's source coverage report.
        knowledge_only: Every check the answer failed is a keys check, and every key
            it is missing is one of those - nothing the agent's instructions can fix.
    """

    run_id: UUID
    conversation_id: UUID | None
    status: str
    rating: int
    comments: list[str]
    prompt: str
    answer: str
    calls: list[str]
    error: str | None
    people: frozenset[UUID] = frozenset()
    evidence_kind: Literal["chat", "train_eval"] = "chat"
    grades: tuple[ScorerResult, ...] = ()
    number: int = 0
    skill_use: Literal["used", "probable"] | None = None
    via_delegate: bool = False
    masked: bool = False
    uncovered_keys: tuple[str, ...] = ()
    knowledge_only: bool = False
    source_room_ids: tuple[UUID | None, ...] = ()

    @property
    def grade_lines(self) -> list[str]:
        return [
            f"{grade.scorer}/{grade.name}"
            + (f" (family: {grade.family})" if grade.family else "")
            + f": {_shown(grade.reason, _TURN_CHARS)}"
            for grade in self.grades
        ]

    @property
    def source(self) -> EvidenceSource:
        return "test_question" if self.evidence_kind == "train_eval" else "conversation"

    @property
    def label(self) -> str:
        """How the prompt names it, and how a rationale must refer to it."""
        return f"{self.source.replace('_', ' ')} {self.number}"

    def render(self) -> str:
        """The run as the prompt shows it, redacted whole: the dataset's own names - a
        criterion, a family, a tag, a key - reach the prompt here as well as the run's text."""
        rated = {-1: "rated down", 1: "rated up", 0: "not rated"}[self.rating]
        heading = self.label[0].upper() + self.label[1:]
        lines = [f"## {heading} (run {self.run_id}) - {self.status}, {rated}"]
        if self.skill_use == "probable":
            lines.append(
                "Skill use: probable - a call named a file in the skill's folder; "
                "the skill itself was not opened"
            )
        if self.via_delegate:
            lines.append("Skill used by an agent this one delegated to")
        lines += [f"Reader comment:\n{fence(comment)}" for comment in self.comments]
        lines += [f"Graded:\n{fence(line)}" for line in self.grade_lines]
        if self.uncovered_keys:
            lines.append(
                "No source of this agent holds these keys, so the user must supply them "
                f"rather than the instructions: {', '.join(self.uncovered_keys)}"
            )
        lines.append(
            f"Test question from the dataset:\n{fence(self.prompt)}"
            if self.evidence_kind == "train_eval"
            else f"Asked:\n{fence(self.prompt)}"
        )
        lines += [f"Called:\n{fence(call)}" for call in self.calls]
        lines.append(f"Answered:\n{fence(self.answer)}")
        if self.error:
            lines.append(f"Error:\n{fence(self.error)}")
        text = "\n".join(lines)
        return redact_credentials(text)[0] or text

    @property
    def quotable(self) -> str:
        """Everything a quote may come from, whitespace-normalized."""
        return _normal(
            "\n".join(
                [
                    *self.comments,
                    *self.grade_lines,
                    self.prompt,
                    *self.calls,
                    self.answer,
                    self.error or "",
                ]
            )
        )


@dataclass(frozen=True)
class EvidencePack:
    """The runs one request reads, and what it says about them."""

    runs: list[PackedRun] = field(default_factory=list)
    training_feedback: str = ""
    unknown_runs: int = 0
    """Rated-down or failed runs that may have used the skill: nothing recorded whether they did."""
    hidden_agents: int = 0
    """Agents whose runs used the skill and the reader may not see."""

    def __post_init__(self) -> None:
        # A run keeps the number it was first given, so a pack narrowed after the
        # model read it still names each run as the prompt did.
        last = {
            kind: max((run.number for run in self.runs if run.evidence_kind == kind), default=0)
            for kind in ("chat", "train_eval")
        }
        numbered: list[PackedRun] = []
        for run in self.runs:
            if run.number == 0:
                last[run.evidence_kind] += 1
                run = replace(run, number=last[run.evidence_kind])
            numbered.append(run)
        object.__setattr__(self, "runs", numbered)

    def label_of(self, run_id: UUID) -> str:
        """How the prompt names a run, or `run <id>` for one the pack does not hold."""
        run = next((run for run in self.runs if run.run_id == run_id), None)
        return f"run {run_id}" if run is None else f"{run.label} (run {run_id})"

    @property
    def conversation_ids(self) -> list[UUID]:
        seen: dict[UUID, None] = {}
        for run in self.runs:
            if run.conversation_id is not None:
                seen[run.conversation_id] = None
        return list(seen)

    def summary(self) -> dict[str, Any]:
        """The counts the assistant strip shows, and the conversations a check leaves out."""
        return {
            "runs": len(self.runs),
            "problem_answers": sum(
                run.rating < 0 or run.status not in {"completed", "train_eval_reviewed"}
                for run in self.runs
            ),
            "source_run_ids": [str(run.run_id) for run in self.runs],
            "rated_down": sum(1 for run in self.runs if run.rating < 0),
            "rated_up": sum(1 for run in self.runs if run.rating > 0),
            "commented": sum(1 for run in self.runs if run.comments),
            "conversation_ids": [str(conversation) for conversation in self.conversation_ids],
            "unknown_runs": self.unknown_runs,
            "hidden_agents": self.hidden_agents,
        }

    def groups(self) -> list[list[PackedRun]]:
        """The runs in digestible groups - one group when they fit the budget at once."""
        if (
            sum(len(run.render()) for run in self.runs) + len(self.training_feedback)
            <= PACK_BUDGET_CHARS
        ):
            return [self.runs] if self.runs else []
        return [self.runs[i : i + GROUP_SIZE] for i in range(0, len(self.runs), GROUP_SIZE)]

    def verify(self, quotes: Sequence[EvidenceQuote]) -> tuple[list[CheckedQuote], int]:
        """The quotes that are, word for word, in the run they name - and how many were not.

        Each kept quote carries the label the prompt gave its run - `source` and
        `number` - so it reads back under the name the rationale used.

        Whitespace is normalized on both sides, so a quote that rewraps a line
        still counts; anything else - another run's id, words the run does not
        contain, a quote past the length limit, an item past the count limit -
        is dropped. A duplicate is dropped too, without counting against the change.
        """
        runs = {run.run_id: run for run in self.runs}
        kept: list[CheckedQuote] = []
        seen: set[tuple[UUID, str]] = set()
        dropped = 0
        for item in quotes:
            quote = _normal(item.quote)
            key = (item.run_id, quote)
            if key in seen:
                continue
            seen.add(key)
            run = runs.get(item.run_id)
            if (
                run is None
                or not quote
                or len(quote) > MAX_QUOTE_CHARS
                or quote not in run.quotable
                or len(kept) >= MAX_EVIDENCE_ITEMS
            ):
                dropped += 1
                continue
            kept.append(
                {
                    "run_id": str(item.run_id),
                    "quote": quote,
                    "source": run.source,
                    "number": run.number,
                }
            )
        return kept, dropped


def render_runs(runs: Sequence[PackedRun]) -> str:
    return "\n\n".join(run.render() for run in runs)


def _calls(messages: Sequence[Message]) -> list[str]:
    calls: list[str] = []
    for message in messages:
        for call in message.tool_calls:
            args = json.dumps(call.args, ensure_ascii=False, sort_keys=True, default=str)
            calls.append(f"{call.tool_name}({_shown(args, _ARGS_CHARS)})")
    return calls


class EvidenceService:
    """Gather what the assistant reads about an agent or a skill."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def for_agent(
        self,
        ctx: AuthContext,
        agent_id: UUID,
        *,
        window_days: int,
        excluded_message_ids: Sequence[UUID] = (),
        dataset_id: UUID | None = None,
        dataset_version: int | None = None,
        chat_run_ids: Sequence[UUID] | None = None,
        train_case_ids: Sequence[UUID] | None = None,
        at: datetime | None = None,
    ) -> EvidencePack:
        """The agent's runs worth reading, less those that gave `excluded_message_ids`.

        An improvement session excludes the answers it found missing knowledge:
        no change to the agent supplies what no source holds. `at` reads the
        evidence as it stood then: its window ends there, and test answers
        given since are left out.
        """
        rows = await authoring_repo.evidence_runs(
            self.db,
            organization_id=ctx.organization_id,
            reader_id=ctx.user_id,
            agent_id=agent_id,
            excluded_message_ids=excluded_message_ids,
            since=self._since(window_days, at),
            limit=MAX_EVIDENCE_RUNS,
            only_run_ids=chat_run_ids,
        )
        chat = await self._pack(rows)
        train, feedback = await self._train(
            ctx,
            agent_id,
            window_days=window_days,
            dataset_id=dataset_id,
            dataset_version=dataset_version,
            case_ids=train_case_ids,
            at=at,
        )
        # Training failures and review notes precede chat examples, within one bound.
        used = {run.run_id for run in train}
        return EvidencePack(
            runs=[*train, *(run for run in chat.runs if run.run_id not in used)][
                :MAX_EVIDENCE_RUNS
            ],
            training_feedback=feedback,
        )

    async def for_improvement(
        self,
        ctx: AuthContext,
        run_id: UUID,
        *,
        excluded_message_ids: Sequence[UUID] = (),
        train_case_ids: Sequence[UUID] | None = None,
        as_analyzed: bool = False,
    ) -> EvidencePack:
        """A session's frozen evidence, its training answers read from `train_case_ids` - an
        attempt's own learning questions - when given.

        `as_analyzed` reads it as it stood when the session started, as its analysis
        did, leaving out the answers its own checks gave since.
        """
        from app.core.exceptions import AuthorizationError, NotFoundError
        from app.repositories import improvement_repo
        from app.services.dataset import DatasetService

        if not PrincipalService.holds(ctx, Perm.RUNS_VIEW):
            raise AuthorizationError(
                message="Reading improvement evidence needs runs:view",
                details={"permission": Perm.RUNS_VIEW.value},
            )
        session = await improvement_repo.get_run(
            self.db, run_id, organization_id=ctx.organization_id
        )
        if session is None:
            raise NotFoundError(message="Improvement session not found")
        await DatasetService(self.db).get(ctx, session.dataset_id, perm=Perm.DATASETS_RUN)
        return await self.for_agent(
            ctx,
            session.agent_id,
            window_days=session.window_days,
            excluded_message_ids=excluded_message_ids,
            dataset_id=session.dataset_id,
            dataset_version=session.dataset_version,
            chat_run_ids=session.chat_evidence_run_ids or [],
            train_case_ids=train_case_ids,
            at=session.created_at if as_analyzed else None,
        )

    async def _train(
        self,
        ctx: AuthContext,
        agent_id: UUID,
        *,
        window_days: int,
        dataset_id: UUID | None = None,
        dataset_version: int | None = None,
        case_ids: Sequence[UUID] | None = None,
        at: datetime | None = None,
    ) -> tuple[list[PackedRun], str]:
        from app.repositories import eval_run_repo
        from app.services.eval_run import EvalRunService
        from app.services.key_coverage import KeyCoverageService

        since = self._since(window_days, at)
        candidates = await authoring_repo.evaluated_datasets(
            self.db, organization_id=ctx.organization_id, agent_id=agent_id, since=since
        )
        if dataset_id is not None:
            candidates = [item for item in candidates if item.id == dataset_id]
        if not candidates:
            return [], ""
        allowed = await accessible_ids(
            self.db,
            ctx,
            candidates,
            Perm.DATASETS_RUN if dataset_id is not None else Perm.DATASETS_VIEW,
            resource_type=DATASET,
        )
        rows = await authoring_repo.train_answers(
            self.db,
            organization_id=ctx.organization_id,
            reader_id=ctx.user_id,
            agent_id=agent_id,
            dataset_ids=sorted(allowed),
            dataset_version=dataset_version,
            since=since,
            until=at,
            case_ids=case_ids,
        )
        uncovered = await KeyCoverageService(self.db).uncovered_labels(
            ctx, agent_id, sorted(allowed)
        )
        packed: list[PackedRun] = []
        seen: set[UUID] = set()
        outcomes: dict[UUID, dict[UUID, tuple[Outcome, tuple[Outcome, ...], tuple[str, ...]]]] = {}
        flips: dict[UUID, dict[UUID, str]] = {}
        before: dict[UUID, dict[UUID, str]] = {}
        by_tag: dict[str, list[bool | None]] = {}
        by_criterion: dict[str, list[bool | None]] = {}
        fixed = broken = 0
        service = EvalRunService(self.db)
        for row in rows:
            if row.case.case_id in seen:
                continue
            seen.add(row.case.case_id)
            if row.arm.id not in outcomes:
                attempts = await eval_run_repo.list_cases(
                    self.db, row.arm.eval_run_id, organization_id=ctx.organization_id
                )
                outcomes[row.arm.id] = await service.outcomes(ctx, row.arm, attempts)
            first, reruns, _ = outcomes[row.arm.id][row.case.case_id]
            settled = Attempt(
                first,
                reruns=reruns,
                by_person=row.score is not None and row.score.human_passed is not None,
            ).settled
            for tag in row.case.tags or ["(untagged)"]:
                by_tag.setdefault(tag, []).append(settled)
            results = (
                []
                if row.score is None
                else [ScorerResult.model_validate(result) for result in row.score.results]
            )
            for result in results:
                if result.scorer == "judge":
                    by_criterion.setdefault(result.name, []).append(
                        True
                        if result.status == "pass"
                        else False
                        if result.status == "fail"
                        else None
                    )
            compared = row.arm.role == "candidate"
            if compared and row.arm.eval_run_id not in flips:
                comparison = await service.compare(
                    ctx, row.arm.eval_run_id, measurement_only=False, include_criteria=False
                )
                flips[row.arm.eval_run_id] = {
                    case.case_id: case.flip
                    for case in comparison.cases
                    if case.confirmed and comparison.verdict != "invalid"
                }
                arms = await eval_run_repo.list_arms(
                    self.db, [row.arm.eval_run_id], organization_id=ctx.organization_id
                )
                baseline_ids = {arm.id for arm in arms if arm.role == "baseline"}
                before[row.arm.eval_run_id] = {
                    attempt.case_id: attempt.answer
                    for attempt in await eval_run_repo.list_cases(
                        self.db, row.arm.eval_run_id, organization_id=ctx.organization_id
                    )
                    if attempt.arm_id in baseline_ids
                    and attempt.attempt == 0
                    and attempt.answer is not None
                }
            flip = flips[row.arm.eval_run_id].get(row.case.case_id) if compared else None
            fixed += flip == "fixed"
            broken += flip == "regression"
            note = None if row.score is None else row.score.human_note
            if settled is not False and not note and flip != "regression":
                continue
            comments = [f"Review note: {_shown(note, _TURN_CHARS)}"] if note else []
            baseline_answer = (
                before[row.arm.eval_run_id].get(row.case.case_id) if compared else None
            )
            if baseline_answer is not None:
                comments.append(f"Baseline answer: {_shown(baseline_answer, _TURN_CHARS)}")
            if flip in {"fixed", "regression"}:
                comments.append(f"Confirmed {flip} in a train-part eval")
            people = {
                person
                for person in [
                    row.case.created_by_user_id,
                    row.case.asked_by_user_id,
                    row.case.noted_by_user_id,
                    *(row.case.history_author_ids or []),
                    row.run.user_id if not row.run.initiated_by_publisher_fallback else None,
                    row.score.reviewed_by_user_id if row.score else None,
                ]
                if person is not None
            }
            missing = missing_keys(row.case.checks or [], row.attempt.answer or "")
            gaps = uncovered.get(row.case.dataset_id, frozenset())
            unheld = tuple(label for label in missing if label.casefold() in gaps)
            failed = [result for result in results if result.status == "fail"]
            packed.append(
                PackedRun(
                    run_id=row.run.id,
                    conversation_id=None,
                    source_room_ids=row.case.source_room_ids,
                    uncovered_keys=unheld[:MAX_MISSING_NAMED],
                    knowledge_only=bool(failed)
                    and len(unheld) == len(missing) > 0
                    and all(
                        result.scorer == "check" and result.name == "keys" for result in failed
                    ),
                    status="train_eval_failure" if settled is False else "train_eval_reviewed",
                    rating=0,
                    evidence_kind="train_eval",
                    comments=comments,
                    grades=tuple(results),
                    prompt=_shown(row.case.input, _TURN_CHARS),
                    answer=_shown(row.attempt.answer or "", _TURN_CHARS),
                    calls=[],
                    error=None
                    if row.attempt.error is None
                    else _shown(row.attempt.error, _TURN_CHARS),
                    people=frozenset(people),
                )
            )

        def rates(values: dict[str, list[bool | None]]) -> str:
            return "\n".join(
                f"- {name}: {sum(value is True for value in decisions)}/{sum(value is not None for value in decisions)} passed, {sum(value is None for value in decisions)} undecided"
                for name, decisions in sorted(values.items())[:20]
            )

        feedback = (
            ""
            if not rows
            else (
                "# Train-part feedback only; held-out results are not shown\n"
                "From at most 200 recent training answers the agent itself gave, using the latest "
                "answer per case.\n"
                f"Confirmed newly fixed: {fixed}; newly broken: {broken}.\n"
                f"Pass rate by tag:\n{rates(by_tag)}\nJudge criterion pass rate:\n{rates(by_criterion)}"
            )
        )
        return packed[:MAX_EVIDENCE_RUNS], redact_credentials(feedback)[0] or feedback

    async def for_skill(
        self,
        ctx: AuthContext,
        skill_id: UUID,
        *,
        window_days: int,
        versions: Collection[UUID] | None = None,
        readers: Collection[UUID] | None = None,
    ) -> EvidencePack:
        """The runs that used the skill and were then rated or failed, across agents.

        A run counts when its agent, or an agent it delegated to, used the skill
        - of `versions` only, and by one of `readers` only, when given: one line's
        versions and the agents that read it. Main and a fork with no version of
        its own serve the same version, so the version alone does not say whose
        line a use was. Only the agents the caller may see are read; the others
        are counted in `hidden_agents`. A run whose conversation the caller may not
        open - or with none, to a caller without `runs:view` - keeps its rating and
        outcome and loses its text, the rule datasets follow. Runs from before uses
        were recorded, of agents whose version bound the skill, are counted in
        `unknown_runs`. Both counts keep to `readers` too.
        """
        since = self._since(window_days)
        involved = await skill_usage_repo.agents_involved(
            self.db, organization_id=ctx.organization_id, skill_id=skill_id, since=since
        )
        unknown = await skill_usage_repo.unknown_runs(
            self.db, organization_id=ctx.organization_id, skill_id=skill_id, since=since
        )
        reading = involved
        if readers is not None:
            reading = involved & set(readers)
            unknown = {agent: count for agent, count in unknown.items() if agent in readers}
        agents = await agent_repo.get_many(
            self.db, [*involved, *unknown], organization_id=ctx.organization_id
        )
        visible = await accessible_ids(
            self.db, ctx, agents.values(), Perm.AGENTS_VIEW, resource_type=AGENT
        )
        rows = await authoring_repo.evidence_runs(
            self.db,
            organization_id=ctx.organization_id,
            reader_id=ctx.user_id,
            skill_id=skill_id,
            skill_versions=versions,
            skill_readers=readers,
            # A delegate the caller may not see would be named by its use of the skill.
            skill_agent_ids=sorted(visible),
            agent_ids=sorted(visible & involved),
            since=since,
            limit=MAX_EVIDENCE_RUNS,
        )
        uses: dict[UUID, list[RunSkillUse]] = {}
        for use in await skill_usage_repo.uses_in_runs(
            self.db,
            organization_id=ctx.organization_id,
            skill_id=skill_id,
            run_ids=[row.run.id for row in rows],
        ):
            uses.setdefault(use.run_id, []).append(use)
        pack = await self._pack(rows)
        readable = await ConversationService(self.db).readable(
            ctx, [run.conversation_id for run in pack.runs if run.conversation_id]
        )
        agent_of = {row.run.id: row.run.agent_id for row in rows}
        marked: list[PackedRun] = []
        for run in pack.runs:
            run = _by_skill(run, uses[run.run_id], agent_of[run.run_id])
            # A run with no conversation is read by the lens that reads any run.
            shown = (
                run.conversation_id in readable
                if run.conversation_id is not None
                else PrincipalService.holds(ctx, Perm.RUNS_VIEW)
            )
            marked.append(run if shown else _masked(run))
        return EvidencePack(
            runs=marked,
            unknown_runs=sum(count for agent, count in unknown.items() if agent in visible),
            hidden_agents=len((reading | set(unknown)) - visible),
        )

    async def for_skill_handoff(
        self, ctx: AuthContext, skill_id: UUID, improvement_run_id: UUID
    ) -> list[PackedRun]:
        """The failed training answers an agent's session read that used this skill.

        An agent's Improve that hands a skill over found its problems in these
        answers: test questions of the session's own dataset, from its stored
        training partition only, which a skill check never measures on. A caller
        who may not run that dataset, or no longer see it, reads none of them.
        """
        from app.core.exceptions import AuthorizationError, NotFoundError
        from app.repositories import improvement_repo

        session = await improvement_repo.get_run(
            self.db, improvement_run_id, organization_id=ctx.organization_id
        )
        if session is None:
            return []
        try:
            handed = await self.for_improvement(ctx, improvement_run_id)
        except AuthorizationError, NotFoundError:
            return []
        failed = [
            run
            for run in handed.runs
            if run.evidence_kind == "train_eval" and run.status == "train_eval_failure"
        ]
        uses: dict[UUID, list[RunSkillUse]] = {}
        for use in await skill_usage_repo.uses_in_runs(
            self.db,
            organization_id=ctx.organization_id,
            skill_id=skill_id,
            run_ids=[run.run_id for run in failed],
        ):
            uses.setdefault(use.run_id, []).append(use)
        return [
            replace(_by_skill(run, uses[run.run_id], session.agent_id), number=0)
            for run in failed
            if run.run_id in uses
        ]

    async def for_context(
        self, ctx: AuthContext, context_id: UUID, *, window_days: int
    ) -> EvidencePack:
        """The runs, of the agents whose draft binds the file, that were rated or failed.

        A context file reaches every run of a bound agent - injected, or read on
        demand - so every rated or failed run of those agents is evidence about it.
        """
        bound = await agent_repo.binding_resources(
            self.db,
            organization_id=ctx.organization_id,
            field="context_ids",
            resource_ids=[context_id],
        )
        agents = [agent.id for agent in bound[context_id]]
        if not agents:
            return EvidencePack()
        rows = await authoring_repo.evidence_runs(
            self.db,
            organization_id=ctx.organization_id,
            reader_id=ctx.user_id,
            agent_ids=agents,
            since=self._since(window_days),
            limit=MAX_EVIDENCE_RUNS,
        )
        return await self._pack(rows)

    @staticmethod
    def _since(window_days: int, at: datetime | None = None) -> datetime:
        return (at or datetime.now(UTC)) - timedelta(days=window_days)

    async def forget_erased(self, pack: EvidencePack) -> EvidencePack:
        """The pack without the runs of anybody being erased, or erased since it was read.

        Called after the last model step, before anything quoting the pack is
        written: what is held then is held until the request's commit, so an
        erasure either comes after it and removes what it wrote, or came first
        and its people's runs are no longer quotable.
        """
        people = {person for run in pack.runs for person in run.people}
        present = await personal_data_repo.present_among(self.db, people)
        return replace(pack, runs=[run for run in pack.runs if run.people <= present])

    async def _pack(self, rows: Sequence[EvidenceRun]) -> EvidencePack:
        packed: list[PackedRun] = []
        linked = await personal_data_repo.linked_people(
            self.db, [row.run.channel_identity_id for row in rows if row.run.channel_identity_id]
        )
        for row in rows:
            # Scoped by the run, which `evidence_runs` read inside the organization.
            messages = await conversation_repo.get_messages_by_run(
                self.db, row.run.id, limit=_MESSAGES_PER_RUN, include_tool_calls=True
            )
            asked = next((m.content for m in messages if m.role == "user"), "")
            answered = next((m.content for m in reversed(messages) if m.role == "assistant"), "")
            packed.append(
                PackedRun(
                    run_id=row.run.id,
                    conversation_id=row.run.conversation_id,
                    source_room_ids=(
                        *((row.run.conversation_id,) if row.run.was_in_room else ()),
                        *(row.run.source_room_ids or ()),
                    ),
                    status=row.run.status,
                    rating=row.rating,
                    comments=[_shown(comment, _TURN_CHARS) for comment in row.comments],
                    prompt=_shown(asked, _TURN_CHARS),
                    answer=_shown(answered, _TURN_CHARS),
                    calls=_calls(messages),
                    error=(
                        None
                        if (failure := recorded_failure(row.run.status, row.run.error)) is None
                        else _shown(failure, _TURN_CHARS)
                    ),
                    people=frozenset(
                        [
                            *row.commenters,
                            *(
                                [row.run.user_id]
                                if row.run.user_id is not None
                                and not row.run.initiated_by_publisher_fallback
                                else []
                            ),
                            *(
                                [linked[identity]]
                                if (identity := row.run.channel_identity_id) is not None
                                and identity in linked
                                else []
                            ),
                        ]
                    ),
                )
            )
        return EvidencePack(runs=packed)


def _by_skill(run: PackedRun, uses: Sequence[RunSkillUse], agent_id: UUID) -> PackedRun:
    """The run marked with how it used one skill: opened or read, or only probably."""
    used = any(use.loaded or use.resource_reads for use in uses)
    return replace(
        run,
        skill_use="used" if used else "probable",
        via_delegate=all(use.agent_id != agent_id for use in uses),
    )


_WITHHELD = "(withheld: from a conversation you cannot open)"


def _masked(run: PackedRun) -> PackedRun:
    return replace(
        run,
        comments=[],
        prompt=_WITHHELD,
        answer=_WITHHELD,
        calls=[],
        error=None,
        people=frozenset(),
        masked=True,
    )
