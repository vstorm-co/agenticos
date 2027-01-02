"""The authoring assistant: asking it, reading what it proposed, and deciding.

A person starts an Improve or a Verify on an agent - or an Improve on a skill -
after seeing what it would read and cost; the work happens in the worker
(:mod:`app.services.authoring_worker`). What it proposes waits here for a person:
each hunk of an agent's batch is accepted into the draft, dismissed or undone on
its own, and a skill change is applied or discarded on the Skills page. Nothing
publishes and nothing changes an agent without that decision.

**Who may do what.** Starting one needs `runs:view` - the evidence is runs -
edit access to the target through its own grants, and use of the organization's
improver with a runnable model and available budget. Deciding needs edit access
to the agent and `runs:view`: generated proposal text can contain run evidence,
even when its explicit quotes are removed. Accepting calls no model.

**A decision is one transaction with what it writes.** It locks the agent row
and reads its draft afresh, so two decisions on one draft serialize instead of
the second writing over the first; then it locks the batch row, so a decision
and a newer request superseding the batch serialize; then it moves the hunk
with a compare-and-set, so of two people deciding the same hunk one wins; then
it writes the draft. A failure anywhere leaves all of it as it was.

"Check with evals" runs a dataset against the draft as it would be with every
pending hunk accepted - a projection, never stored - and leaves out the cases
taken from the conversations the hunks were derived from.
"""

import logging
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, NamedTuple
from uuid import UUID

from pydantic import JsonValue, TypeAdapter
from pydantic_ai.usage import RunUsage
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities.budget import price_request
from app.agents.capabilities.context import ContextBody
from app.agents.capabilities.skills import SkillBody
from app.agents.spec import AgentSpec
from app.agents.system_agents import IMPROVER, refuse_system_agent, steps, with_dataset_guidance
from app.core.audit import record_audit
from app.core.config import settings
from app.core.exceptions import (
    AuthorizationError,
    BadRequestError,
    ConcurrentChangeError,
    NotFoundError,
    PaymentRequiredError,
)
from app.core.hidden_text import holds_refused
from app.core.permissions import Perm
from app.core.redaction import holds_credential
from app.db.models.agent import Agent, AgentStatus
from app.db.models.authoring import (
    AuthoringKind,
    AuthoringRequest,
    AuthoringStatus,
    AuthoringTarget,
    BatchStatus,
    FieldOp,
    HunkKind,
    HunkStatus,
    SpecProposalBatch,
    SpecProposalHunk,
)
from app.db.models.context import ContextFile
from app.db.models.eval_run import ArmRole, EvalRunPurpose, EvalRunStatus
from app.db.models.skill import Skill
from app.db.models.skill_proposal import ProposalStatus
from app.repositories import (
    agent_repo,
    agent_run_repo,
    authoring_repo,
    context_proposal_repo,
    dataset_repo,
    eval_run_repo,
    improvement_repo,
    organization_repo,
    skill_proposal_repo,
    skill_repo,
)
from app.repositories.personal_data import REPORT_EVIDENCE
from app.schemas.authoring import (
    SKILL_DERIVED,
    SKILL_PROBLEM,
    AgentAuthoringRead,
    AgentWaiting,
    AuthoringEstimate,
    AuthoringRequestRead,
    AuthoringStart,
    AuthoringWaiting,
    BatchRead,
    CreatedSkillBinding,
    DecisionRead,
    EvidenceItemRead,
    FileWaiting,
    HunkDecision,
    HunkRead,
    IdeaDecision,
    ProposalCheck,
    ProposedSkill,
    ProposedSkillCreated,
)
from app.schemas.dataset_helpers import DatasetHelper
from app.schemas.eval_run import (
    EvalRunEstimate,
    EvalRunRead,
    EvalRunRequest,
    ProposalCheckRecord,
)
from app.schemas.eval_threshold import EvalSuiteCheck
from app.schemas.scoring import DatasetScoring
from app.schemas.skill import SkillCreate
from app.services import authoring_fields, authoring_hunks
from app.services.access import (
    CONTEXT,
    SKILL,
    OwnedResource,
    ResourceType,
)
from app.services.agent_registry import AgentRegistryService
from app.services.authoring_config import ConfigurationService, published_spec
from app.services.authoring_evidence import EvidencePack, EvidenceService
from app.services.authz import (
    Action,
    AuthorizationService,
    DatasetTarget,
    Principal,
    PrincipalService,
    action_for,
)
from app.services.background_jobs import enqueue
from app.services.context import ContextService
from app.services.context_proposal import context_quotes_credential
from app.services.dataset import redact_credentials, redact_json
from app.services.eval_run import Admission, EvalRunService, spec_hash
from app.services.eval_suite import EvalSuiteService
from app.services.model_profile import ModelProfileService
from app.services.room import hidden_room_sources
from app.services.skill_proposal import PROPOSAL_QUOTES_CREDENTIAL, proposal_quotes_credential
from app.services.skills import SkillService, improver_skill_chars
from app.services.spend import month_start, organization_monthly_spend
from app.services.system_agent_runner import SystemAgentRunner
from app.worker.jobs import RUN_AUTHORING, RunAuthoring

logger = logging.getLogger(__name__)

STALE_AFTER = timedelta(minutes=20)
"""A request still marked running this long after it was last heard from has stopped."""

QUEUED_STALE_AFTER = timedelta(hours=24)
"""A request still waiting this long for a worker was lost rather than delayed.

Far longer than :data:`STALE_AFTER`: a queue backed up behind long eval runs is
slow, not broken, and a request it has not reached yet is still going to run.
"""

_OUTPUT_TOKENS = 1_500
_PROMPT_TOKENS = 1_500
_CHARS_PER_TOKEN = 4
_CENT = Decimal("0.0001")


_EDITABLE = frozenset(
    {
        "description",
        "max_steps",
        "model_settings/temperature",
        "model_settings/top_p",
        "model_settings/max_tokens",
        "model_settings/timeout",
        "model_settings/parallel_tool_calls",
    }
)
"""The field changes whose value a person may edit before accepting, besides descriptions."""

_STANDING_REFUSALS = {
    "not_a_target": (
        "This suggestion changes something the assistant may not propose. Make that change "
        "in the Builder, or dismiss it."
    ),
    "weakens_protection": (
        "This suggestion removes or reconfigures a safeguard, which the assistant may not "
        "propose. Change safeguards in the Builder, or dismiss it."
    ),
    "hidden_characters": (
        "This suggestion holds characters a person cannot see, so it is never accepted. "
        "Dismiss it, or write the change in the Builder."
    ),
    "reaches_network": (
        "This suggestion adds a capability that reaches beyond this deployment, which the "
        "assistant may not propose. Add it in the Builder, where its limits are set, or "
        "dismiss it."
    ),
    "loosens_approval": (
        "This suggestion adds back a capability asking for less approval than the published "
        "version does. Change approval in the Builder, or dismiss it."
    ),
}

_GATE_MESSAGES = {
    "check_first": (
        "A change of model is accepted once it has paid off: run Check with evals on "
        "these suggestions first, and accept it when the check shows no confirmed regression."
    ),
    "inconclusive": (
        "The last check of this model left cases undecided - nothing graded them, the "
        "provider or a scorer failed on them, or there was no verdict. Grade them or run "
        "the check again before accepting."
    ),
    "check_outdated": "The check is out of date. Run a new check.",
    "regression": (
        "The last check of this model broke cases it used to pass. Fix the suggestions "
        "or dismiss the change of model."
    ),
    "crashed": (
        "The agent's run failed on cases in the last check of this model. Fix what "
        "failed, then run the check again."
    ),
}


def refuse_never_accepted(hunk: SpecProposalHunk) -> None:
    """Refuse a stored change the assistant may never propose, whatever the draft holds.

    Raises:
        BadRequestError: Its text holds characters a person cannot see, it is not a
            change the assistant may propose, or it removes or reconfigures a safeguard.
    """
    if holds_refused(
        [hunk.new_text, hunk.edited_text, hunk.new_name, hunk.new_description, hunk.new_value]
    ):
        raise BadRequestError(
            message=_STANDING_REFUSALS["hidden_characters"],
            details={"hunk_id": hunk.id, "reason": "hidden_characters"},
        )
    if hunk.kind != HunkKind.SPEC_FIELD.value:
        return
    refused = authoring_fields.standing_refusal(
        hunk.path or "", hunk.op or "", hunk.base_value, hunk.new_value
    )
    if refused is not None:
        raise BadRequestError(
            message=_STANDING_REFUSALS[refused], details={"hunk_id": hunk.id, "reason": refused}
        )


def _changes_model(hunk: SpecProposalHunk) -> bool:
    return hunk.kind == HunkKind.SPEC_FIELD.value and hunk.path == "model_profile_id"


def _in_cycle(request: AuthoringRequest, since: datetime | None) -> bool:
    """Whether a request belongs after the newest publication, or is still working."""
    if since is None or request.status in (
        AuthoringStatus.QUEUED.value,
        AuthoringStatus.RUNNING.value,
    ):
        return True
    return (request.finished_at or request.created_at) >= since


def _refers_to(hunk: SpecProposalHunk, key: str) -> bool:
    """Whether a name belongs on this hunk's card."""
    if hunk.kind != HunkKind.SPEC_FIELD.value:
        return False
    values = [hunk.base_value, hunk.new_value]
    if hunk.path == "capabilities":
        return any(
            (value.get("id") if isinstance(value, dict) else value) == key for value in values
        )
    return any(str(value) == key for value in values) or key in (hunk.path or "")


class _CheckRun(NamedTuple):
    """The eval run a check asks for, and the suite it runs on, read together.

    `scoring` is the scoring a guard suite is pinned to; None grades by the
    dataset's own. `baseline_spec` is the draft when it runs as the baseline in
    place of a version; `proposal` is what the check measures, kept on its run.
    """

    request: EvalRunRequest
    suite: EvalSuiteCheck | None
    scoring: DatasetScoring | None = None
    judge_version_id: UUID | None = None
    judge_pinned: bool = False
    baseline_spec: AgentSpec | None = None
    proposal: ProposalCheckRecord | None = None


class AuthoringService:
    """Start the assistant, read what it proposed, and decide on it."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.registry = AgentRegistryService(db)
        self.skills = SkillService(db)
        self.contexts = ContextService(db)
        self.runner = SystemAgentRunner(db)
        self.evidence = EvidenceService(db)
        self.models = ModelProfileService(db)

    async def _improver(
        self, ctx: Principal, agent_id: UUID | None = None, helper: DatasetHelper | None = None
    ) -> Agent:
        """The improver, once it is known the caller may run it now.

        Raises:
            SystemAgentUnavailableError: It cannot run for this caller.
        """
        return await self.runner.require_runnable(
            ctx,
            key=IMPROVER.key,
            agent_id=agent_id,
            model_profile_id=None if helper is None else helper.model_profile_id,
        )

    @staticmethod
    def _require_runs_view(ctx: Principal) -> None:
        if not PrincipalService.holds(ctx, Perm.RUNS_VIEW):
            raise AuthorizationError(
                message="The assistant reads runs, which needs runs:view",
                details={"permission": Perm.RUNS_VIEW.value},
            )

    async def require_session_datasets(
        self, ctx: Principal, session_ids: Iterable[UUID | None]
    ) -> None:
        """Refuse a reader who may not view the dataset one of these Improve sessions used.

        A session's changes and reports are written from its dataset's questions and
        reference answers, so reading them needs what reading that dataset needs. A
        dataset deleted since has no readers left to keep them from.

        Raises:
            AuthorizationError: A session's dataset exists and the caller may not view it.
        """
        dataset_ids = await improvement_repo.datasets_of(
            self.db,
            [item for item in session_ids if item is not None],
            organization_id=ctx.organization_id,
        )
        for dataset_id in sorted(dataset_ids):
            dataset = await dataset_repo.get(
                self.db, dataset_id, organization_id=ctx.organization_id
            )
            if (
                dataset is not None
                and not (
                    await AuthorizationService(self.db).authorize(
                        ctx,
                        Action.DATASETS_VIEW,
                        DatasetTarget(dataset_id=dataset.id, row=dataset),
                    )
                ).allowed
            ):
                raise AuthorizationError(
                    message="These changes were written from a dataset you cannot read",
                    details={"permission": Perm.DATASETS_VIEW.value},
                )

    async def _editable(self, ctx: Principal, agent_id: UUID) -> Agent:
        agent = await self.registry.get(ctx, agent_id, perm=Perm.AGENTS_EDIT)
        self._require_runs_view(ctx)
        # Its runs are all eval runs, which the assistant never reads as evidence.
        refuse_system_agent(agent, action="the authoring assistant's suggestions")
        if agent.status == AgentStatus.ARCHIVED.value:
            raise BadRequestError(
                message=f"Agent '{agent.name}' is archived", details={"agent_id": agent.id}
            )
        return agent

    async def _improver_spec(self, ctx: Principal, improver: Agent) -> AgentSpec:
        """The improver's published spec; `_improver` refused it unless it has one."""
        assert improver.current_version_id is not None
        version = await self.registry.get_version(ctx, improver.id, improver.current_version_id)
        return AgentSpec.model_validate(version.spec)

    async def estimate_agent(
        self,
        ctx: Principal,
        agent_id: UUID,
        body: AuthoringStart,
        *,
        excluded_message_ids: Sequence[UUID] = (),
        improvement_run_id: UUID | None = None,
        evidence: EvidencePack | None = None,
        train_case_ids: Sequence[UUID] | None = None,
    ) -> AuthoringEstimate:
        """What an Improve or Verify on this agent would read and cost.

        `excluded_message_ids` is an improvement session's, never a person's:
        the answers it found missing knowledge, which the improver does not read.
        `evidence` is a pack the caller has already read for this agent, priced
        as it is. `train_case_ids` are the learning questions of the session's
        attempt being priced, when it has drawn its own.
        """
        self._require_runs_view(ctx)
        agent = await self._editable(ctx, agent_id)
        improver = await self._improver(ctx, body.improver_agent_id, body.helper_settings)
        if body.kind == AuthoringKind.VERIFY.value:
            base = await agent_repo.newest_version(
                self.db, agent_id=agent.id, organization_id=ctx.organization_id
            )
            if base is None or AgentSpec.model_validate(base.spec) == AgentSpec.model_validate(
                agent.draft_spec
            ):
                return await self._estimate(
                    ctx, improver, EvidencePack(), "no_draft_change", helper=body.helper_settings
                )
        if evidence is not None:
            pack = evidence
        elif improvement_run_id is None:
            pack = await self.evidence.for_agent(
                ctx,
                agent.id,
                window_days=body.window_days,
                excluded_message_ids=excluded_message_ids,
            )
        else:
            pack = await self.evidence.for_improvement(
                ctx,
                improvement_run_id,
                excluded_message_ids=excluded_message_ids,
                train_case_ids=train_case_ids,
            )
        skill_chars = 0
        if body.kind == AuthoringKind.IMPROVE.value and pack.runs:
            skills, used = await self.skills.read_by_improver(
                ctx,
                agent.id,
                AgentSpec.model_validate(agent.draft_spec),
                [run.run_id for run in pack.runs],
            )
            skill_chars = improver_skill_chars(skills, used)
        return await self._estimate(
            ctx,
            improver,
            pack,
            None if pack.runs else "no_evidence",
            helper=body.helper_settings,
            skill_chars=skill_chars,
        )

    async def estimate_skill(
        self, ctx: Principal, skill_id: UUID, body: AuthoringStart
    ) -> AuthoringEstimate:
        """What an Improve on this skill would read and cost."""
        self._require_runs_view(ctx)
        skill = await self.skills.get(ctx, skill_id, perm=Perm.SKILLS_EDIT)
        await self.skills.versions.refuse_linked(skill)
        if body.kind != AuthoringKind.IMPROVE.value:
            raise BadRequestError(
                message="A skill has no draft to verify; review its pending change instead",
                details={"kind": body.kind},
            )
        improver = await self._improver(ctx, body.improver_agent_id, body.helper_settings)
        pack = await self.evidence.for_skill(ctx, skill.id, window_days=body.window_days)
        return await self._estimate(
            ctx, improver, pack, None if pack.runs else "no_evidence", helper=body.helper_settings
        )

    async def estimate_context(
        self, ctx: Principal, context_id: UUID, body: AuthoringStart
    ) -> AuthoringEstimate:
        """What an Improve on this context file would read and cost."""
        self._require_runs_view(ctx)
        file = await self.contexts.get(ctx, context_id, perm=Perm.CONTEXT_EDIT)
        if body.kind != AuthoringKind.IMPROVE.value:
            raise BadRequestError(
                message="A context file has no draft to verify; review its pending change instead",
                details={"kind": body.kind},
            )
        improver = await self._improver(ctx, body.improver_agent_id, body.helper_settings)
        pack = await self.evidence.for_context(ctx, file.id, window_days=body.window_days)
        return await self._estimate(
            ctx, improver, pack, None if pack.runs else "no_evidence", helper=body.helper_settings
        )

    async def estimate_pack(
        self, ctx: Principal, pack: EvidencePack, *, improver_agent_id: UUID | None = None
    ) -> AuthoringEstimate:
        """What the improver would cost to read this pack, for a caller with its own evidence.

        `improver_agent_id` picks a helper other than the seeded one, as a session chose it.
        """
        self._require_runs_view(ctx)
        improver = await self._improver(ctx, improver_agent_id)
        return await self._estimate(ctx, improver, pack, None if pack.runs else "no_evidence")

    async def estimate_call(
        self, ctx: Principal, *, chars: int, improver_agent_id: UUID | None = None
    ) -> AuthoringEstimate:
        """What one improver call reading `chars` of text would cost, for a session's step
        that reads no runs."""
        self._require_runs_view(ctx)
        improver = await self._improver(ctx, improver_agent_id)
        total = (await self._per_call(ctx, improver, chars)).quantize(_CENT)
        improver_left = await self._improver_left(ctx, improver)
        org_left = await self._org_left(ctx)
        return AuthoringEstimate(
            runs=0,
            rated_down=0,
            calls=1,
            estimate_usd=total,
            affordable=(improver_left is None or total <= improver_left)
            and (org_left is None or total <= org_left),
            reason=None,
        )

    async def start_for_skill_session(
        self,
        ctx: Principal,
        *,
        kind: AuthoringKind,
        skill_id: UUID,
        session_id: UUID,
        estimate_usd: Decimal,
        window_days: int,
        improver_agent_id: UUID | None = None,
    ) -> AuthoringRequest:
        """Queue a skill session's analysis or proposal, priced and consented to by the session."""
        request = await authoring_repo.create_request(
            self.db,
            organization_id=ctx.organization_id,
            kind=kind.value,
            target=AuthoringTarget.SKILL.value,
            agent_id=None,
            skill_id=skill_id,
            created_by_user_id=ctx.user_id,
            created_by_api_key_id=ctx.api_key_id,
            estimate_usd=estimate_usd,
            window_days=window_days,
            skill_improvement_run_id=session_id,
            improver_agent_id=improver_agent_id,
        )
        await enqueue(
            self.db,
            RUN_AUTHORING,
            RunAuthoring(request_id=request.id, organization_id=ctx.organization_id),
            organization_id=ctx.organization_id,
        )
        return request

    async def _estimate(
        self,
        ctx: Principal,
        improver: Agent,
        pack: EvidencePack,
        reason: str | None,
        *,
        helper: DatasetHelper | None = None,
        skill_chars: int = 0,
    ) -> AuthoringEstimate:
        """`skill_chars` is the skill text the call proposing the change reads beside the runs."""
        groups = pack.groups()
        calls = 0 if not groups else (1 if len(groups) == 1 else len(groups) + 1)
        evidence_chars = sum(len(run.render()) for run in pack.runs) + len(pack.training_feedback)
        share = evidence_chars // max(1, len(groups))
        per_call = await self._per_call(ctx, improver, share, helper=helper)
        proposing = (
            await self._per_call(ctx, improver, share + skill_chars, helper=helper)
            if skill_chars
            else per_call
        )
        total = (per_call * (calls - 1) + proposing if calls else Decimal(0)).quantize(_CENT)
        improver_left = await self._improver_left(ctx, improver)
        org_left = await self._org_left(ctx)
        return AuthoringEstimate(
            runs=len(pack.runs),
            rated_down=sum(1 for run in pack.runs if run.rating < 0),
            calls=calls,
            estimate_usd=total,
            affordable=(improver_left is None or total <= improver_left)
            and (org_left is None or total <= org_left),
            reason=reason,
        )

    async def _per_call(
        self, ctx: Principal, improver: Agent, chars: int, *, helper: DatasetHelper | None = None
    ) -> Decimal:
        """One improver call: its recent average, which holds the searches it made, or a
        call this size at its model's price, once per request it may make."""
        average = await agent_run_repo.average_cost(
            self.db,
            organization_id=ctx.organization_id,
            agent_id=improver.id,
            sample=settings.EVAL_ESTIMATE_SAMPLE,
        )
        if average is not None and (helper is None or helper.model_profile_id is None):
            return average
        published = await self._improver_spec(ctx, improver)
        if helper is not None and helper.model_profile_id is not None:
            published = published.model_copy(update={"model_profile_id": helper.model_profile_id})
            chars += len(with_dataset_guidance(IMPROVER.instructions, helper.instructions))
        if published.model_profile_id is not None:
            model = await self.models.resolve(ctx, profile_id=published.model_profile_id)
            usage = RunUsage(
                input_tokens=chars // _CHARS_PER_TOKEN + _PROMPT_TOKENS,
                output_tokens=_OUTPUT_TOKENS,
            )
            priced = price_request(
                usage,
                model.model,
                model.provider,
                custom_pricing=model.credential.custom_pricing,
                exchange_rates=model.credential.exchange_rates,
            )
            if priced is not None:
                return Decimal(priced) * steps(published)
        return settings.EVAL_FALLBACK_CASE_COST_USD * steps(published)

    async def _improver_left(self, ctx: Principal, improver: Agent) -> Decimal | None:
        published = await self._improver_spec(ctx, improver)
        cap = None if published.budget is None else published.budget.monthly_usd
        if cap is None:
            return None
        spent = await agent_run_repo.sum_cost_since(
            self.db, organization_id=ctx.organization_id, since=month_start(), agent_id=improver.id
        )
        return Decimal(str(cap)) - spent

    async def _org_left(self, ctx: Principal) -> Decimal | None:
        organization = await organization_repo.get_by_id(self.db, ctx.organization_id)
        if organization is None or organization.monthly_budget_usd is None:
            return None
        spent = await organization_monthly_spend(self.db, ctx.organization_id)
        return organization.monthly_budget_usd - spent

    async def start_agent(
        self,
        ctx: Principal,
        agent_id: UUID,
        body: AuthoringStart,
        *,
        excluded_message_ids: Sequence[UUID] = (),
        improvement_run_id: UUID | None = None,
        train_case_ids: Sequence[UUID] | None = None,
    ) -> AuthoringRequestRead:
        """Queue an Improve or Verify on an agent, after the same checks its estimate makes.

        `excluded_message_ids` is kept on the request, as :meth:`estimate_agent` reads it.
        `train_case_ids` are the learning questions of the session's attempt, which the
        estimate is admitted on as the helper later reads them.

        Raises:
            BadRequestError: Nothing to read (`no_evidence`), or nothing to verify
                (`no_draft_change`).
            PaymentRequiredError: The estimate is more than the improver or the
                organization has left this month. Nothing is written.
        """
        estimate = await self.estimate_agent(
            ctx,
            agent_id,
            body,
            excluded_message_ids=excluded_message_ids,
            improvement_run_id=improvement_run_id,
            train_case_ids=train_case_ids,
        )
        return await self._start(
            ctx,
            estimate,
            body,
            improvement_run_id=improvement_run_id,
            target=AuthoringTarget.AGENT,
            agent_id=agent_id,
            skill_id=None,
            excluded_message_ids=excluded_message_ids,
        )

    async def start_skill(
        self, ctx: Principal, skill_id: UUID, body: AuthoringStart
    ) -> AuthoringRequestRead:
        """Queue an Improve on a skill. Raises as :meth:`start_agent` does."""
        estimate = await self.estimate_skill(ctx, skill_id, body)
        return await self._start(
            ctx,
            estimate,
            body,
            target=AuthoringTarget.SKILL,
            agent_id=None,
            skill_id=skill_id,
        )

    async def start_context(
        self, ctx: Principal, context_id: UUID, body: AuthoringStart
    ) -> AuthoringRequestRead:
        """Queue an Improve on a context file. Raises as :meth:`start_agent` does."""
        estimate = await self.estimate_context(ctx, context_id, body)
        return await self._start(
            ctx,
            estimate,
            body,
            target=AuthoringTarget.CONTEXT,
            agent_id=None,
            skill_id=None,
            context_id=context_id,
        )

    async def _start(
        self,
        ctx: Principal,
        estimate: AuthoringEstimate,
        body: AuthoringStart,
        *,
        target: AuthoringTarget,
        agent_id: UUID | None,
        skill_id: UUID | None,
        context_id: UUID | None = None,
        excluded_message_ids: Sequence[UUID] = (),
        improvement_run_id: UUID | None = None,
    ) -> AuthoringRequestRead:
        if estimate.reason == "no_draft_change":
            raise BadRequestError(
                message="The draft is the same as the published version: there is nothing to verify",
                details={"reason": estimate.reason},
            )
        if estimate.reason == "no_evidence":
            raise BadRequestError(
                message=(
                    "Nothing to learn from yet: no run in this window was rated or failed. "
                    "Widen the window, or come back once people have rated some answers."
                ),
                details={"reason": estimate.reason},
            )
        if not estimate.affordable:
            raise PaymentRequiredError(
                message=(
                    "The authoring assistant has too little budget left this month for this. "
                    "Raise its monthly budget on its agent page, or the organization's."
                ),
                details={"estimate_usd": str(estimate.estimate_usd)},
            )
        improver = await self._improver(ctx, body.improver_agent_id, body.helper_settings)
        helper = body.helper_settings or DatasetHelper()
        version = (
            await agent_repo.get_version(
                self.db, improver.current_version_id, organization_id=ctx.organization_id
            )
            if improver.current_version_id is not None
            else None
        )
        if version is None:
            raise NotFoundError(message="The improvement helper has no published version")
        spec = AgentSpec.model_validate(version.spec)
        helper = helper.model_copy(
            update={"model_profile_id": helper.model_profile_id or spec.model_profile_id}
        )
        request = await authoring_repo.create_request(
            self.db,
            organization_id=ctx.organization_id,
            kind=body.kind,
            target=target.value,
            agent_id=agent_id,
            skill_id=skill_id,
            context_id=context_id,
            created_by_user_id=ctx.user_id,
            created_by_api_key_id=ctx.api_key_id,
            estimate_usd=estimate.estimate_usd,
            window_days=body.window_days,
            excluded_message_ids=excluded_message_ids,
            improvement_run_id=improvement_run_id,
            improver_agent_id=body.improver_agent_id,
            helper_settings=helper.model_dump(mode="json"),
        )
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action=f"authoring.{body.kind}_requested",
            target_type=target.value,
            target_id=str(agent_id or skill_id or context_id),
            details={"request_id": str(request.id), "estimate_usd": str(estimate.estimate_usd)},
        )
        await enqueue(
            self.db,
            RUN_AUTHORING,
            RunAuthoring(request_id=request.id, organization_id=ctx.organization_id),
            organization_id=ctx.organization_id,
        )
        return AuthoringRequestRead.model_validate(request)

    async def settled(self, request: AuthoringRequest) -> AuthoringRequest:
        """The request, marked failed when the worker stopped without saying so."""
        if request.status not in (AuthoringStatus.QUEUED.value, AuthoringStatus.RUNNING.value):
            return request
        if request.status == AuthoringStatus.QUEUED.value:
            heard, after = request.created_at, QUEUED_STALE_AFTER
        else:
            heard = request.heartbeat_at or request.started_at or request.created_at
            after = STALE_AFTER
        if datetime.now(UTC) - heard < after:
            return request
        return await authoring_repo.update_request(
            self.db,
            request=request,
            values={
                "status": AuthoringStatus.FAILED.value,
                "error": "The assistant stopped without finishing. Try again.",
                "error_code": "stalled",
                "finished_at": datetime.now(UTC),
            },
        )

    async def for_agent(self, ctx: Principal, agent_id: UUID) -> AgentAuthoringRead:
        """The open batch - or the last one - and the newest requests, for the Builder.

        Raises:
            AuthorizationError: No `runs:view`, or the batch or requests shown came
                from an Improve session on a dataset the caller may not view.
        """
        self._require_runs_view(ctx)
        agent = await self.registry.get(ctx, agent_id)
        return await self._read(ctx, agent)

    async def waiting(self, ctx: Principal) -> AuthoringWaiting:
        """The suggestions waiting on agents the caller may edit, for the dashboard."""
        rows = await authoring_repo.agents_with_pending(
            self.db, organization_id=ctx.organization_id, reader_id=ctx.user_id
        )
        editable = await AuthorizationService(self.db).accessible_ids(
            ctx,
            Action.AGENTS_EDIT,
            [agent for agent, _ in rows],
        )
        skill_files: list[FileWaiting] = []
        new_skills = 0
        if PrincipalService.holds(ctx, Perm.SKILLS_EDIT):
            skill_files = await self._editable_files(
                ctx,
                await authoring_repo.skills_with_pending(
                    self.db, organization_id=ctx.organization_id, reader_id=ctx.user_id
                ),
                SKILL,
            )
        if PrincipalService.holds(ctx, Perm.SKILLS_CREATE):
            new_skills = await authoring_repo.count_pending_new_skills(
                self.db, organization_id=ctx.organization_id, reader_id=ctx.user_id
            )
        context_files: list[FileWaiting] = []
        if PrincipalService.holds(ctx, Perm.CONTEXT_EDIT):
            context_files = await self._editable_files(
                ctx,
                await context_proposal_repo.files_with_pending(
                    self.db, organization_id=ctx.organization_id, reader_id=ctx.user_id
                ),
                CONTEXT,
            )
        return AuthoringWaiting(
            agents=[
                AgentWaiting(
                    agent_id=agent.id,
                    name=agent.name,
                    instructions=counts.get(HunkKind.INSTRUCTIONS.value, 0),
                    tools=counts.get(HunkKind.TOOL_OVERRIDE.value, 0),
                    fields=counts.get(HunkKind.SPEC_FIELD.value, 0),
                )
                for agent, counts in rows
                if agent.id in editable
            ],
            skills=sum(file.changes for file in skill_files) + new_skills,
            contexts=sum(file.changes for file in context_files),
            skill_files=skill_files,
            context_files=context_files,
        )

    async def _editable_files(
        self,
        ctx: Principal,
        rows: list[tuple[Skill, int]] | list[tuple[ContextFile, int]],
        resource_type: ResourceType,
    ) -> list[FileWaiting]:
        """The rows whose skill or file the caller may edit, as the dashboard lists them."""
        resources: list[OwnedResource] = [row for row, _ in rows]
        action = action_for(resource_type.key, resource_type.edit)
        assert action is not None
        editable = await AuthorizationService(self.db).accessible_ids(ctx, action, resources)
        return [
            FileWaiting(id=row.id, name=row.name, changes=changes)
            for row, changes in rows
            if row.id in editable
        ]

    async def for_skill(self, ctx: Principal, skill_id: UUID) -> list[AuthoringRequestRead]:
        """The newest requests on one skill, for its page.

        A session's steps are left out: the session shows them to its own readers.
        Evidence is kept only from runs of an agent the reader may see; evidence
        from any other agent's run is dropped, run id and all.
        """
        self._require_runs_view(ctx)
        skill = await self.skills.get(ctx, skill_id)
        requests = [
            await self.settled(request)
            for request in await authoring_repo.list_requests(
                self.db,
                organization_id=ctx.organization_id,
                reader_id=ctx.user_id,
                skill_id=skill.id,
                sessions=False,
            )
        ]
        cited = {
            UUID(quote["run_id"])
            for request in requests
            for key in REPORT_EVIDENCE
            for item in (request.report or {}).get(key) or []
            for quote in item.get("evidence", [])
        }
        owners = await agent_run_repo.agents_of_runs(
            self.db, list(cited), organization_id=ctx.organization_id
        )
        agents = await agent_repo.get_many(
            self.db, list(set(owners.values())), organization_id=ctx.organization_id
        )
        visible = await AuthorizationService(self.db).accessible_ids(
            ctx, Action.AGENTS_VIEW, list(agents.values())
        )
        shown = {run_id for run_id, agent_id in owners.items() if agent_id in visible}
        return [_skill_request(request, shown) for request in requests]

    async def for_context(self, ctx: Principal, context_id: UUID) -> list[AuthoringRequestRead]:
        """The newest requests on one context file, for its page."""
        self._require_runs_view(ctx)
        file = await self.contexts.get(ctx, context_id)
        return [
            AuthoringRequestRead.model_validate(await self.settled(request))
            for request in await authoring_repo.list_requests(
                self.db,
                organization_id=ctx.organization_id,
                reader_id=ctx.user_id,
                context_id=file.id,
            )
        ]

    async def _read(self, ctx: Principal, agent: Agent) -> AgentAuthoringRead:
        """The current cycle: what the assistant produced since the newest publication.

        A publication closes the open batch, and whatever was suggested, found or
        reported before it was about a draft that is now a version. It stays
        stored, for the audit trail and the batch's history, but is not shown.
        A request still running when the version was published belongs to the
        cycle that follows, since its suggestions arrive after it.
        """
        newest = await agent_repo.newest_version(
            self.db, agent_id=agent.id, organization_id=ctx.organization_id
        )
        since = None if newest is None else newest.created_at
        requests = [
            request
            for request in [
                await self.settled(request)
                for request in await authoring_repo.list_requests(
                    self.db,
                    organization_id=ctx.organization_id,
                    reader_id=ctx.user_id,
                    agent_id=agent.id,
                )
            ]
            if _in_cycle(request, since)
        ]
        batch = await authoring_repo.get_open_batch(
            self.db, organization_id=ctx.organization_id, agent_id=agent.id
        ) or await authoring_repo.latest_batch(
            self.db, organization_id=ctx.organization_id, agent_id=agent.id
        )
        if batch is not None and (
            await hidden_room_sources(self.db, ctx, batch.source_room_ids)
            or batch.status == BatchStatus.PUBLISHED.value
            or (
                batch.status != BatchStatus.OPEN.value
                and since is not None
                and batch.created_at < since
            )
        ):
            batch = None
        verify = next(
            (
                request
                for request in requests
                if request.kind == AuthoringKind.VERIFY.value
                and request.status == AuthoringStatus.COMPLETED.value
            ),
            None,
        )
        await self.require_session_datasets(
            ctx,
            [
                None if batch is None else batch.improvement_run_id,
                *(request.improvement_run_id for request in requests[:1]),
                None if verify is None else verify.improvement_run_id,
            ],
        )
        has_evidence = None
        if not requests and batch is None:
            has_evidence = bool((await self.evidence.for_agent(ctx, agent.id, window_days=30)).runs)
        return AgentAuthoringRead(
            has_evidence=has_evidence,
            batch=None if batch is None else await self._batch(ctx, agent, batch),
            latest=None if not requests else await self._request(ctx, agent, requests[0]),
            verify=None if verify is None else await self._request(ctx, agent, verify),
        )

    async def _request(
        self, ctx: Principal, agent: Agent, request: AuthoringRequest
    ) -> AuthoringRequestRead:
        """A request as a reader sees it: nothing drawn from one of the agent's skills
        the reader may not see."""
        read = _redacted_report(AuthoringRequestRead.model_validate(request))
        if read.report is None:
            return read
        report = await self._without_hidden_skills(ctx, agent, read.report)
        return read.model_copy(update={"report": report})

    async def _without_hidden_skills(
        self, ctx: Principal, agent: Agent, report: dict[str, Any]
    ) -> dict[str, Any]:
        """The report less what the improver drew from a skill the reader may not see.

        The improver reads the agent's skills as the agent does, so its problems name
        them and a rejected change may repeat their text. A rejection keeps no skill
        id, so with any skill hidden every rejection drawn from a skill loses its
        change, in place: an idea is decided by its position in the list.
        """
        problems = report.get("skill_problems")
        named = [UUID(item["skill_id"]) for item in problems] if isinstance(problems, list) else []
        spec = AgentSpec.model_validate(agent.draft_spec)
        ids = list(dict.fromkeys([*spec.skill_ids, *named]))
        rows = await skill_repo.get_many(self.db, ids, organization_id=ctx.organization_id)
        visible = await AuthorizationService(self.db).accessible_ids(
            ctx, Action.SKILLS_VIEW, list(rows.values())
        )
        if all(skill_id in visible for skill_id in ids):
            return dict(report)
        shown = dict(report)
        if isinstance(problems, list):
            shown["skill_problems"] = [
                item for item in problems if UUID(item["skill_id"]) in visible
            ]
        if isinstance(rejected := report.get("rejected"), list):
            shown["rejected"] = [
                {**item, "change": {}}
                if item.get("kind") == SKILL_PROBLEM or item.get("reason") in SKILL_DERIVED
                else item
                for item in rejected
            ]
        return shown

    async def _batch(self, ctx: Principal, agent: Agent, batch: SpecProposalBatch) -> BatchRead:
        spec = AgentSpec.model_validate(agent.draft_spec)
        hunks = await authoring_repo.list_hunks(
            self.db, organization_id=ctx.organization_id, batch_id=batch.id
        )
        names = await ConfigurationService(self.db).names(ctx, hunks)
        waiting = [hunk for hunk in hunks if hunk.status == HunkStatus.PENDING.value]
        measured = (
            await improvement_repo.measured_hunks(
                self.db, organization_id=ctx.organization_id, batch_id=batch.id
            )
            if batch.improvement_run_id is not None
            else None
        )
        gates = {
            hunk.id: await self._model_gate(
                ctx,
                batch,
                authoring_hunks.projection(
                    spec,
                    selected := [
                        item
                        for item in waiting
                        if measured is None or hunk.id not in measured or item.id in measured
                    ],
                )[0],
                skills=authoring_hunks.projected_skills(selected),
                admission="keep",
            )
            for hunk in waiting
            if _changes_model(hunk)
        }
        if not PrincipalService.holds(ctx, Perm.SKILLS_CREATE):
            gates.update(
                {
                    hunk.id: "create_skill_permission"
                    for hunk in waiting
                    if hunk.kind == HunkKind.CREATE_SKILL and hunk.accepted_value is None
                }
            )
        return BatchRead(
            id=batch.id,
            agent_id=agent.id,
            status=batch.status,
            expected_effect=redact_credentials(batch.expected_effect)[0] or batch.expected_effect,
            request_id=batch.request_id,
            hunks=[
                self._hunk(spec, hunk, names=names, blocked=gates.get(hunk.id)) for hunk in hunks
            ],
            check_eval_run_ids=list(batch.check_eval_run_ids),
            created_at=batch.created_at,
        )

    async def changes_of(
        self, ctx: Principal, agent: Agent, batch_id: UUID, hunk_ids: list[UUID] | None
    ) -> list[HunkRead]:
        """Some of one batch's changes as the Builder reads them, open or long closed."""
        self._require_runs_view(ctx)
        await self._readable_batch(ctx, agent, batch_id)
        hunks = [
            hunk
            for hunk in await authoring_repo.list_hunks(
                self.db, organization_id=ctx.organization_id, batch_id=batch_id
            )
            if hunk_ids is None or hunk.id in hunk_ids
        ]
        spec = AgentSpec.model_validate(agent.draft_spec)
        names = await ConfigurationService(self.db).names(ctx, hunks)
        return [self._hunk(spec, hunk, names=names, blocked=None) for hunk in hunks]

    async def _model_gate(
        self,
        ctx: Principal,
        batch: SpecProposalBatch,
        combination: AgentSpec,
        *,
        skills: Mapping[UUID, SkillBody] | None = None,
        admission: Admission = "none",
    ) -> str | None:
        """Why a change of model may not be accepted yet, or `None` when it may.

        `combination` is the draft as accepting would leave it, with every other
        suggestion still waiting made: what a check measures. It pays off only once
        a check of exactly that - one the reader can see - came out with nothing
        graded left open, a verdict, and no confirmed regression. `check_first`
        until a check ran the model, `check_outdated` when the checks that did
        measured something else, `inconclusive` when it decided nothing,
        `regression` when it broke cases, `crashed` when the agent crashed.

        Showing the gate reads each check with `admission` `keep`, so it keeps the
        verdict a check has while another request compares; Accept compares as it
        needs, so it never rests on a verdict a person's decision has since changed.
        A measured check's crashed and undecided held-out cases come from that kept
        verdict, so showing the gate compares nothing the read has not kept.
        """
        evals = EvalRunService(self.db)
        wanted = spec_hash(combination, skills)
        ran_model = False
        for run_id in reversed(batch.check_eval_run_ids):
            try:
                run = await evals.get(ctx, run_id, admission=admission)
            except AuthorizationError, NotFoundError:
                continue
            candidate = next((arm for arm in run.arms if arm.role == ArmRole.CANDIDATE), None)
            if run.status != EvalRunStatus.COMPLETED.value or candidate is None:
                continue
            stored = await eval_run_repo.get_arm(
                self.db, candidate.id, organization_id=ctx.organization_id
            )
            ran = None if stored is None or stored.spec is None else stored.spec
            if ran is None or str(ran.get("model_profile_id")) != str(combination.model_profile_id):
                continue
            ran_model = True
            if candidate.spec_hash != wanted:
                continue
            outcome = run.outcome
            if run.proposal_check is not None and run.proposal_check.measurement is not None:
                if outcome is None:
                    return "inconclusive"
                crashed, undecided = outcome.candidate_crashed, outcome.candidate_undecided
            else:
                summary = candidate.summary
                crashed, undecided = summary.crashed, summary.incomplete + summary.ungraded
            if crashed:
                return "crashed"
            if outcome is not None and (
                outcome.regressions_confirmed or outcome.verdict in ("worse", "mixed")
            ):
                return "regression"
            if undecided or outcome is None or outcome.verdict in (None, "invalid"):
                return "inconclusive"
            return None
        return "check_outdated" if ran_model else "check_first"

    @staticmethod
    def _hunk(
        spec: AgentSpec,
        hunk: SpecProposalHunk,
        *,
        names: dict[str, str],
        blocked: str | None,
    ) -> HunkRead:
        """One hunk for a caller authorized to read its derived evidence."""
        return HunkRead(
            id=hunk.id,
            kind=hunk.kind,
            origin=hunk.origin,
            status=hunk.status,
            old_text=hunk.old_text,
            new_text=redact_credentials(hunk.new_text)[0] or hunk.new_text,
            edited_text=redact_credentials(hunk.edited_text)[0],
            accepted_text=redact_credentials(hunk.accepted_text)[0],
            context_before=hunk.context_before,
            context_after=hunk.context_after,
            capability_id=hunk.capability_id,
            tool_id=hunk.tool_id,
            base_name=hunk.base_name,
            base_description=hunk.base_description,
            new_name=redact_credentials(hunk.new_name)[0],
            new_description=redact_credentials(hunk.new_description)[0],
            path=hunk.path,
            op=hunk.op,
            base_value=hunk.base_value,
            new_value=redact_json(
                authoring_fields.as_accepted(hunk.path or "", hunk.op or "", hunk.new_value)
            )[0],
            accepted_value=redact_json(hunk.accepted_value)[0],
            effect=hunk.effect,
            names={key: name for key, name in names.items() if _refers_to(hunk, key)},
            blocked=blocked,
            rationale=redact_credentials(hunk.rationale)[0] or hunk.rationale,
            expected_effect=redact_credentials(hunk.expected_effect)[0] or hunk.expected_effect,
            evidence=[
                EvidenceItemRead(
                    run_id=UUID(item["run_id"]),
                    quote=redact_credentials(item.get("quote"))[0],
                    source=item.get("source"),
                    number=item.get("number"),
                )
                for item in hunk.evidence
            ],
            evidence_dropped=hunk.evidence_dropped,
            applies=authoring_hunks.applies(spec, hunk),
            decided_at=hunk.decided_at,
            contains_credential=authoring_hunks.hunk_quotes_credential(hunk),
        )

    async def _locked(self, ctx: Principal, agent: Agent) -> Agent:
        """The agent locked for this transaction, so its draft is the one a decision writes over."""
        locked = await agent_repo.lock(self.db, agent.id, organization_id=ctx.organization_id)
        if locked is None:
            raise NotFoundError(message="Agent not found", details={"agent_id": agent.id})
        return locked

    async def _readable_batch(
        self, ctx: Principal, agent: Agent, batch_id: UUID, *, lock: bool = False
    ) -> SpecProposalBatch:
        batch = await authoring_repo.get_batch(
            self.db, batch_id, organization_id=ctx.organization_id, lock=lock
        )
        if (
            batch is None
            or batch.agent_id != agent.id
            or await hidden_room_sources(self.db, ctx, batch.source_room_ids)
        ):
            raise NotFoundError(message="Suggestion not found", details={"batch_id": batch_id})
        return batch

    async def _open_batch_of(
        self, ctx: Principal, agent: Agent, batch_id: UUID
    ) -> SpecProposalBatch:
        batch = await self._readable_batch(ctx, agent, batch_id, lock=True)
        if batch.status != BatchStatus.OPEN.value:
            raise ConcurrentChangeError(
                message=(
                    "These suggestions were replaced by a newer run, or the draft they were "
                    "for was published. Reload to see what is waiting now."
                ),
                details={"batch_id": batch.id, "status": batch.status},
            )
        return batch

    async def decide(
        self, ctx: Principal, agent_id: UUID, hunk_id: UUID, decision: HunkDecision
    ) -> DecisionRead:
        """Accept, dismiss or undo one hunk, and write the draft when that changes it.

        Raises:
            NotFoundError: No such hunk on this agent, or the caller may not edit it.
            ConcurrentChangeError: The batch closed, or somebody decided the hunk first.
            BadRequestError: The hunk is stale - its passage or the tool's override
                moved on - or Undo would reverse a later manual edit.
        """
        agent = await self._locked(ctx, await self._editable(ctx, agent_id))
        hunk = await authoring_repo.get_hunk(self.db, hunk_id, organization_id=ctx.organization_id)
        if hunk is None:
            raise NotFoundError(message="Suggestion not found", details={"hunk_id": hunk_id})
        batch = await self._open_batch_of(ctx, agent, hunk.batch_id)
        spec = AgentSpec.model_validate(agent.draft_spec)
        written: AgentSpec | None = None
        if decision.action == "accept":
            supplied = decision.text if decision.text is not None else decision.value
            quoted = (
                authoring_hunks.hunk_quotes_credential(hunk)
                if supplied is None
                else holds_credential(supplied)
            )
            if quoted:
                raise BadRequestError(
                    message=authoring_hunks.QUOTES_CREDENTIAL, details={"hunk_id": hunk.id}
                )
            refuse_never_accepted(hunk)
        if decision.action == "accept" and hunk.kind == HunkKind.CREATE_SKILL.value:
            if hunk.accepted_value is None and not PrincipalService.holds(ctx, Perm.SKILLS_CREATE):
                raise AuthorizationError(message="Creating this skill requires skills:create")
            if decision.text is not None or decision.value is not None:
                raise BadRequestError(
                    message="Review a new skill as proposed; edit it after creation"
                )
            if hunk.status != HunkStatus.PENDING:
                raise ConcurrentChangeError(message="This suggestion has already been decided")
            data = SkillCreate.model_validate(hunk.new_value)
            if hunk.accepted_value is not None:
                created = CreatedSkillBinding.model_validate(hunk.accepted_value)
                # Undo unbinds the skill without deleting it. Reacceptance only reads it.
                skill = await self.skills.get(ctx, created.skill_id, perm=Perm.SKILLS_VIEW)
                if (skill.name, skill.description, skill.content) != (
                    data.name,
                    data.description,
                    data.content,
                ):
                    raise ConcurrentChangeError(
                        message="The created skill was edited; bind it from the skill library"
                    )
            else:
                skill = await self.skills.create(
                    ctx, name=data.name, description=data.description, content=data.content
                )
            written = spec.model_copy(update={"skill_ids": [*spec.skill_ids, skill.id]})
            moved = await self._move(
                ctx,
                hunk,
                HunkStatus.PENDING,
                HunkStatus.ACCEPTED,
                {"accepted_value": {"skill_id": str(skill.id)}},
            )
        elif decision.action == "accept" and hunk.kind == HunkKind.SPEC_FIELD.value:
            written, values = await self._accepted_field(ctx, spec, batch, hunk, decision)
            moved = await self._move(ctx, hunk, HunkStatus.PENDING, HunkStatus.ACCEPTED, values)
        elif decision.action == "accept":
            written, values = self._accepted(spec, hunk, decision.text)
            moved = await self._move(ctx, hunk, HunkStatus.PENDING, HunkStatus.ACCEPTED, values)
        elif decision.action == "dismiss":
            moved = await self._move(ctx, hunk, HunkStatus.PENDING, HunkStatus.DISMISSED)
        elif hunk.status == HunkStatus.DISMISSED.value:
            moved = await self._move(ctx, hunk, HunkStatus.DISMISSED, HunkStatus.PENDING)
        elif hunk.status == HunkStatus.PENDING.value:
            raise BadRequestError(
                message="This suggestion has not been decided, so there is nothing to undo",
                details={"hunk_id": hunk.id},
            )
        else:
            written = self._undone(spec, hunk)
            moved = await self._move(
                ctx,
                hunk,
                HunkStatus.ACCEPTED,
                HunkStatus.PENDING,
                {
                    "accepted_text": None,
                    "accepted_override": None,
                    "accepted_value": hunk.accepted_value
                    if hunk.kind == HunkKind.CREATE_SKILL
                    else None,
                },
            )
        if written is not None:
            agent = await self.registry.save_draft(ctx, agent.id, written)
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action=f"authoring.suggestion_{decision.action}",
            target_type="agent",
            target_id=str(agent.id),
            details={"hunk_id": str(moved.id), "kind": moved.kind},
        )
        return DecisionRead(
            authoring=await self._read(ctx, agent), draft_spec=dict(agent.draft_spec)
        )

    async def create_proposed_skill(
        self,
        ctx: Principal,
        agent_id: UUID,
        request_id: UUID,
        index: int,
        data: ProposedSkill,
    ) -> ProposedSkillCreated:
        """Create a new skill the assistant wrote but did not record, and bind it to the draft.

        A skill the assistant could not back with three distinct answers is never
        a suggestion, but a person may still decide to have it: this creates it in
        the organization's library, as accepting a recorded one does, and binds it
        to the agent's draft. Nothing is published. The idea remembers the skill
        it became, so a second click answers with the same one.

        Raises:
            AuthorizationError: The caller may not create skills.
            NotFoundError: No such request on this agent, or no new skill at that place.
            BadRequestError: The idea holds no skill text to create from.
            AlreadyExistsError: A skill already has that name.
        """
        if not PrincipalService.holds(ctx, Perm.SKILLS_CREATE):
            raise AuthorizationError(message="Creating this skill requires skills:create")
        agent = await self._locked(ctx, await self._editable(ctx, agent_id))
        request, report, ideas, idea = await self._idea(ctx, agent, request_id, index)
        if idea.get("skill_id"):
            skill_id = UUID(idea["skill_id"])
        else:
            if not idea.get("change", {}).get("content"):
                raise BadRequestError(
                    message="Ask the assistant again to write this skill in full",
                    details={"index": index},
                )
            skill = await self.skills.create(
                ctx, name=data.name, description=data.description, content=data.content
            )
            skill_id = skill.id
            spec = AgentSpec.model_validate(agent.draft_spec)
            agent = await self.registry.save_draft(
                ctx, agent.id, spec.model_copy(update={"skill_ids": [*spec.skill_ids, skill.id]})
            )
            ideas[index] = {**idea, "skill_id": str(skill.id)}
            await authoring_repo.update_request(
                self.db, request=request, values={"report": {**report, "rejected": ideas}}
            )
            await record_audit(
                self.db,
                actor_user_id=ctx.subject_id,
                organization_id=ctx.organization_id,
                action="authoring.proposed_skill_created",
                target_type="agent",
                target_id=str(agent.id),
                details={"request_id": str(request.id), "skill_id": str(skill.id)},
            )
        return ProposedSkillCreated(
            authoring=await self._read(ctx, agent),
            draft_spec=dict(agent.draft_spec),
            skill_id=skill_id,
        )

    async def decide_idea(
        self,
        ctx: Principal,
        agent_id: UUID,
        request_id: UUID,
        index: int,
        decision: IdeaDecision,
    ) -> AgentAuthoringRead:
        """Dismiss a new skill the assistant wrote but did not record, or take that back.

        The idea stays on its request's report, marked, so the Builder lists it
        as decided rather than waiting. One already created is the skill it
        became and cannot be dismissed.

        Raises:
            NotFoundError: No agent this caller may edit, no such request on it, or
                no new skill at that place.
            BadRequestError: The idea was created as a skill already.
        """
        agent = await self._locked(ctx, await self._editable(ctx, agent_id))
        request, report, ideas, idea = await self._idea(ctx, agent, request_id, index)
        if idea.get("skill_id"):
            raise BadRequestError(
                message="This skill was created already; remove it from the draft instead",
                details={"index": index},
            )
        dismissed = decision.action == "dismiss"
        if bool(idea.get("dismissed")) != dismissed:
            ideas[index] = {**idea, "dismissed": dismissed}
            await authoring_repo.update_request(
                self.db, request=request, values={"report": {**report, "rejected": ideas}}
            )
            await record_audit(
                self.db,
                actor_user_id=ctx.subject_id,
                organization_id=ctx.organization_id,
                action=f"authoring.proposed_skill_{'dismissed' if dismissed else 'restored'}",
                target_type="agent",
                target_id=str(agent.id),
                details={"request_id": str(request.id), "index": index},
            )
        return await self._read(ctx, agent)

    async def _idea(
        self, ctx: Principal, agent: Agent, request_id: UUID, index: int
    ) -> tuple[AuthoringRequest, dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
        """A request's new-skill idea at `index`, with the report and list it sits in.

        An idea drawn from a skill the caller may not see is not there for them.
        """
        request = await authoring_repo.get_request(
            self.db, request_id, organization_id=ctx.organization_id
        )
        if (
            request is None
            or request.agent_id != agent.id
            or await hidden_room_sources(self.db, ctx, request.source_room_ids)
        ):
            raise NotFoundError(
                message="Suggestions request not found", details={"request_id": request_id}
            )
        report = dict(request.report or {})
        ideas = list(report.get("rejected") or [])
        idea = ideas[index] if 0 <= index < len(ideas) else None
        shown = (await self._without_hidden_skills(ctx, agent, report)).get("rejected") or []
        if idea is None or idea.get("kind") != HunkKind.CREATE_SKILL.value or shown[index] != idea:
            raise NotFoundError(message="No new skill was proposed there", details={"index": index})
        return request, report, ideas, idea

    @staticmethod
    def _stale() -> BadRequestError:
        return BadRequestError(
            message=(
                "This suggestion no longer fits the draft: the passage or setting it changes "
                "was edited since. Edit the draft by hand, or run the assistant again."
            ),
            details={"reason": "stale"},
        )

    def _accepted(
        self, spec: AgentSpec, hunk: SpecProposalHunk, text: str | None
    ) -> tuple[AgentSpec, dict[str, Any]]:
        if hunk.kind == HunkKind.TOOL_OVERRIDE.value:
            applied = authoring_hunks.apply_tool(spec, hunk)
            if applied is None:
                raise self._stale()
            return applied[0], {"accepted_override": applied[1]}
        replacement = text if text is not None else hunk.edited_text or hunk.new_text
        written = authoring_hunks.apply(spec, hunk, text=replacement)
        if written is None:
            raise self._stale()
        return written, {"accepted_text": replacement}

    async def _accepted_field(
        self,
        ctx: Principal,
        spec: AgentSpec,
        batch: SpecProposalBatch,
        hunk: SpecProposalHunk,
        decision: HunkDecision,
    ) -> tuple[AgentSpec, dict[str, Any]]:
        """The draft with a field change accepted, as the person accepting it.

        Raises:
            BadRequestError: It is not a change the assistant may propose, it
                removes or reconfigures a safeguard, the value was edited where
                editing is not offered or does not validate, the draft moved since,
                or - for a change of model - no check of exactly what accepting
                leaves shows it pays off yet.
            AuthorizationError: It adds something the person accepting it may not
                grant: a capability, a collection, a context file, a model, MCP tools.
        """
        refuse_never_accepted(hunk)
        if hunk.path == "capabilities" and hunk.op == FieldOp.ADD.value:
            assert batch.agent_id is not None, "a field change belongs to an agent's batch"
            published = await published_spec(
                self.db, agent_id=batch.agent_id, organization_id=ctx.organization_id
            )
            refused = authoring_fields.readd_refusal(
                published,
                spec,
                hunk.path,
                hunk.op,
                authoring_fields.as_accepted(hunk.path, hunk.op, hunk.new_value),
            )
            if refused is not None:
                raise BadRequestError(
                    message=_STANDING_REFUSALS[refused],
                    details={"hunk_id": hunk.id, "reason": refused},
                )
        value = hunk.new_value
        if decision.value is not None:
            if hunk.path not in _EDITABLE and not (hunk.path or "").endswith("/description"):
                raise BadRequestError(
                    message="Only a single setting or a text can be edited before accepting",
                    details={"hunk_id": hunk.id},
                )
            staged = authoring_fields.stage(spec, hunk.path or "", hunk.op or "", decision.value)
            if isinstance(staged, str):
                raise BadRequestError(
                    message="That value cannot be accepted here", details={"reason": staged}
                )
            value = staged.new
        value = authoring_fields.as_accepted(hunk.path or "", hunk.op or "", value)
        written = authoring_hunks.apply_field(spec, hunk, value)
        if written is None:
            raise self._stale()
        problems = await self.registry.reference_problems(
            ctx, written, path=hunk.path or "", op=hunk.op or ""
        )
        if problems:
            raise AuthorizationError(
                message=(
                    "This suggestion adds something you may not grant. Ask somebody who "
                    "can reach it, or dismiss it."
                ),
                details={"problems": problems},
            )
        if _changes_model(hunk):
            measured = (
                await improvement_repo.measured_hunks(
                    self.db, organization_id=ctx.organization_id, batch_id=batch.id
                )
                if batch.improvement_run_id is not None
                else None
            )
            others = [
                other
                for other in await authoring_repo.list_hunks(
                    self.db, organization_id=ctx.organization_id, batch_id=batch.id
                )
                if other.status == HunkStatus.PENDING.value
                and other.id != hunk.id
                and (measured is None or hunk.id not in measured or other.id in measured)
            ]
            combination = authoring_hunks.projection(written, others)[0]
            reason = await self._model_gate(
                ctx, batch, combination, skills=authoring_hunks.projected_skills(others)
            )
            if reason is not None:
                raise BadRequestError(message=_GATE_MESSAGES[reason], details={"reason": reason})
        return written, {"accepted_value": value}

    def _undone(self, spec: AgentSpec, hunk: SpecProposalHunk) -> AgentSpec:
        if hunk.kind == HunkKind.CREATE_SKILL.value:
            undone = authoring_hunks.undo_created_skill(spec, hunk)
        elif hunk.kind == HunkKind.SPEC_FIELD.value:
            undone = authoring_hunks.undo_field(spec, hunk)
        elif hunk.kind == HunkKind.TOOL_OVERRIDE.value:
            undone = authoring_hunks.undo_tool(spec, hunk)
        else:
            text = authoring_hunks.undo_text(spec.instructions, hunk)
            undone = None if text is None else spec.model_copy(update={"instructions": text})
        if undone is None:
            raise BadRequestError(
                message=(
                    "This was edited by hand after it was accepted, so undoing it would "
                    "throw that edit away. Change the draft by hand instead."
                ),
                details={"reason": "stale"},
            )
        return undone

    async def _move(
        self,
        ctx: Principal,
        hunk: SpecProposalHunk,
        expected: HunkStatus,
        status: HunkStatus,
        values: dict[str, Any] | None = None,
    ) -> SpecProposalHunk:
        moved = await authoring_repo.decide_hunk(
            self.db,
            organization_id=ctx.organization_id,
            hunk_id=hunk.id,
            expected=expected,
            status=status,
            decided_by=ctx.user_id,
            values=values,
        )
        if moved is None:
            raise ConcurrentChangeError(
                message="Somebody decided this suggestion a moment ago. Reload to see what they chose.",
                details={"hunk_id": hunk.id},
            )
        return moved

    async def dismiss_all(self, ctx: Principal, agent_id: UUID) -> AgentAuthoringRead:
        """Dismiss every pending hunk of the open batch, each audited as one dismissal is."""
        agent = await self._editable(ctx, agent_id)
        batch = await authoring_repo.get_open_batch(
            self.db, organization_id=ctx.organization_id, agent_id=agent.id, lock=True
        )
        if batch is not None and not await hidden_room_sources(self.db, ctx, batch.source_room_ids):
            for hunk in await authoring_repo.list_hunks(
                self.db, organization_id=ctx.organization_id, batch_id=batch.id
            ):
                if hunk.status != HunkStatus.PENDING.value:
                    continue
                dismissed = await authoring_repo.decide_hunk(
                    self.db,
                    organization_id=ctx.organization_id,
                    hunk_id=hunk.id,
                    expected=HunkStatus.PENDING,
                    status=HunkStatus.DISMISSED,
                    decided_by=ctx.user_id,
                )
                if dismissed is not None:
                    await record_audit(
                        self.db,
                        actor_user_id=ctx.subject_id,
                        organization_id=ctx.organization_id,
                        action="authoring.suggestion_dismiss",
                        target_type="agent",
                        target_id=str(agent.id),
                        details={"hunk_id": str(hunk.id), "kind": hunk.kind},
                    )
        return await self._read(ctx, agent)

    async def _projection(
        self, ctx: Principal, agent_id: UUID
    ) -> tuple[Agent, SpecProposalBatch, AgentSpec, int]:
        """The agent, its open batch, the draft with every pending suggestion made, and their count."""
        agent = await self._editable(ctx, agent_id)
        batch = await authoring_repo.get_open_batch(
            self.db, organization_id=ctx.organization_id, agent_id=agent.id
        )
        hunks = (
            []
            if batch is None or await hidden_room_sources(self.db, ctx, batch.source_room_ids)
            else await authoring_repo.list_hunks(
                self.db, organization_id=ctx.organization_id, batch_id=batch.id
            )
        )
        pending = [hunk for hunk in hunks if hunk.status == HunkStatus.PENDING.value]
        if batch is None or not pending:
            raise BadRequestError(
                message="No suggestion is waiting to be checked",
                details={"agent_id": agent.id},
            )
        authoring_hunks.refuse_quoted_credentials(pending)
        for hunk in pending:
            refuse_never_accepted(hunk)
        projected, skipped = authoring_hunks.projection(
            AgentSpec.model_validate(agent.draft_spec), pending
        )
        if skipped:
            # A check that silently left suggestions out would be read as having measured them.
            raise BadRequestError(
                message=(
                    f"{len(skipped)} of the {len(pending)} waiting suggestions no longer fit the "
                    "draft, or clash with another. Accept or dismiss them first, so the check "
                    "measures exactly what is waiting."
                ),
                details={"hunk_ids": [hunk.id for hunk in skipped]},
            )
        return agent, batch, projected, len(pending)

    async def _check_request(
        self, ctx: Principal, agent_id: UUID, body: ProposalCheck
    ) -> _CheckRun:
        """The run a check makes: on the dataset named, or on a suite's dataset and environment.

        A suite is read once, so its dataset, environment and threshold are the
        ones of the same moment. A guard is checked on the dataset version and
        scoring it is pinned to, so the check foretells the guard's verdict.
        """
        if body.suite_id is not None:
            suites = EvalSuiteService(self.db)
            suite = await suites.get(ctx, agent_id, body.suite_id)
            pin = await suites.pinned(ctx, agent_id, body.suite_id)
            return _CheckRun(
                request=EvalRunRequest(
                    dataset_id=suite.dataset_id,
                    dataset_version=None if pin is None else pin[0],
                    environment_id=suite.environment_id,
                    paired_baseline=True,
                ),
                suite=EvalSuiteCheck(suite_id=suite.id, name=suite.name, threshold=suite.threshold),
                scoring=None if pin is None else pin[1],
                judge_version_id=None if pin is None else pin[2],
                judge_pinned=pin is not None,
            )
        assert body.dataset_id is not None, "ProposalCheck names a dataset or a suite"
        return _CheckRun(
            request=EvalRunRequest(
                dataset_id=body.dataset_id,
                dataset_version=body.dataset_version,
                environment_id=body.environment_id,
                paired_baseline=True,
            ),
            suite=None,
        )

    async def evidence_run_ids(self, ctx: Principal, batch: SpecProposalBatch) -> list[UUID]:
        from pydantic import TypeAdapter, ValidationError

        request = (
            None
            if batch.request_id is None
            else await authoring_repo.get_request(
                self.db, batch.request_id, organization_id=ctx.organization_id
            )
        )
        if request is None:
            return []
        try:
            return TypeAdapter(list[UUID]).validate_python(
                request.evidence.get("source_run_ids", [])
            )
        except ValidationError:
            raise BadRequestError(
                message="The proposal's source identities no longer read. Request a new proposal.",
                details={"reason": "invalid_evidence"},
            ) from None

    async def _agent_check(
        self, ctx: Principal, agent_id: UUID, body: ProposalCheck
    ) -> tuple[Agent, SpecProposalBatch, AgentSpec, _CheckRun]:
        """The run checking every pending suggestion makes, measured on the draft's base.

        The base is the latest published version - what the draft was made
        from - not the version production runs, which a failing guard may hold
        back. When the draft no longer equals it, the draft itself is the
        baseline, so the suggestions are the one difference between the sides.
        """
        agent, batch, projected, pending = await self._projection(ctx, agent_id)
        base = await agent_repo.newest_version(
            self.db, agent_id=agent.id, organization_id=ctx.organization_id
        )
        draft = AgentSpec.model_validate(agent.draft_spec)
        on_draft = base is None or AgentSpec.model_validate(base.spec) != draft
        checked = await self._check_request(ctx, agent.id, body)
        return (
            agent,
            batch,
            projected,
            checked._replace(
                request=(
                    checked.request
                    if base is None or on_draft
                    else checked.request.model_copy(update={"baseline_version": base.version})
                ),
                baseline_spec=draft if on_draft else None,
                proposal=ProposalCheckRecord(
                    source_room_ids=batch.source_room_ids or [],
                    kind="agent",
                    base_version=None if base is None else base.version,
                    on_draft=on_draft,
                    suggestions=pending,
                    evidence_run_ids=await self.evidence_run_ids(ctx, batch),
                ),
            ),
        )

    async def projected_skills(
        self, ctx: Principal, batch_id: UUID, *, hunk_ids: Sequence[UUID] | None = None
    ) -> dict[UUID, SkillBody]:
        hunks = await authoring_repo.list_hunks(
            self.db, organization_id=ctx.organization_id, batch_id=batch_id
        )
        return authoring_hunks.projected_skills(
            hunks if hunk_ids is None else [hunk for hunk in hunks if hunk.id in hunk_ids]
        )

    async def estimate_check(
        self, ctx: Principal, agent_id: UUID, body: ProposalCheck
    ) -> EvalRunEstimate:
        """What checking the pending suggestions against a dataset would cost."""
        agent, batch, projected, checked = await self._agent_check(ctx, agent_id, body)
        return await EvalRunService(self.db).estimate(
            ctx,
            agent.id,
            checked.request,
            scoring=checked.scoring,
            judge_version_id=checked.judge_version_id,
            judge_pinned=checked.judge_pinned,
            purpose=EvalRunPurpose.GATE,
            candidate_spec=projected,
            candidate_skills=await self.projected_skills(ctx, batch.id),
            exclude_conversations=batch.evidence_conversation_ids,
            baseline_spec=checked.baseline_spec,
            proposal_check=checked.proposal,
        )

    async def _skill_check(
        self, ctx: Principal, skill_id: UUID, body: ProposalCheck
    ) -> tuple[Agent, _CheckRun, dict[UUID, SkillBody], list[UUID]]:
        """The agent a skill change is checked on, the run that checks it, the body, and what to leave out.

        Both sides run the agent's published version - frozen and already
        validated at publish - so checking needs only `agents:run` on it, and
        the skill's body is the one difference.

        Raises:
            NotFoundError: No such pending change to this skill.
            BadRequestError: No agent named, or one that does not use the skill.
        """
        skill = await self.skills.get(ctx, skill_id, perm=Perm.SKILLS_EDIT)
        proposal = (
            None
            if body.proposal_id is None
            else await skill_proposal_repo.get(
                self.db, body.proposal_id, organization_id=ctx.organization_id
            )
        )
        if (
            proposal is None
            or proposal.skill_id != skill.id
            or proposal.status != ProposalStatus.PENDING.value
            or await hidden_room_sources(self.db, ctx, proposal.source_room_ids)
        ):
            raise NotFoundError(
                message="No change to this skill is waiting", details={"skill_id": skill.id}
            )
        if proposal_quotes_credential(proposal):
            raise BadRequestError(
                message=PROPOSAL_QUOTES_CREDENTIAL, details={"proposal_id": proposal.id}
            )
        from app.services.skill_proposal import PROPOSAL_HIDES_TEXT, proposal_hides_text

        if proposal_hides_text(proposal):
            raise BadRequestError(
                message=PROPOSAL_HIDES_TEXT,
                details={"proposal_id": proposal.id, "reason": "hidden_characters"},
            )
        if body.agent_id is None:
            raise BadRequestError(
                message="Pick an agent that uses this skill to check the change on",
                details={"skill_id": skill.id},
            )
        agent = await self.registry.get(ctx, body.agent_id, perm=Perm.AGENTS_RUN)
        version = (
            None
            if agent.current_version_id is None
            else await self.registry.get_version(ctx, agent.id, agent.current_version_id)
        )
        if version is None or skill.id not in AgentSpec.model_validate(version.spec).skill_ids:
            raise BadRequestError(
                message=f"'{agent.name}' does not use '{skill.name}' in its published version",
                details={"agent_id": agent.id, "skill_id": skill.id},
            )
        request = (
            None
            if proposal.authoring_request_id is None
            else await authoring_repo.get_request(
                self.db, proposal.authoring_request_id, organization_id=ctx.organization_id
            )
        )
        evidence = [] if request is None else request.evidence.get("conversation_ids", [])
        bodies = {
            skill.id: SkillBody(
                description=proposal.description,
                content=proposal.content,
                fork_id=proposal.fork_id,
            )
        }
        checked = await self._check_request(ctx, agent.id, body)
        pinned = checked.request.model_copy(
            update={"version": version.version, "baseline_version": version.version}
        )
        return (
            agent,
            checked._replace(
                request=pinned,
                proposal=ProposalCheckRecord(
                    source_room_ids=proposal.source_room_ids or [],
                    kind="skill",
                    base_version=version.version,
                    suggestions=1,
                ),
            ),
            bodies,
            [UUID(str(conversation)) for conversation in evidence],
        )

    async def estimate_skill_check(
        self, ctx: Principal, skill_id: UUID, body: ProposalCheck
    ) -> EvalRunEstimate:
        """What checking a pending skill change on one agent would cost."""
        agent, checked, bodies, evidence = await self._skill_check(ctx, skill_id, body)
        return await EvalRunService(self.db).estimate(
            ctx,
            agent.id,
            checked.request,
            scoring=checked.scoring,
            judge_version_id=checked.judge_version_id,
            judge_pinned=checked.judge_pinned,
            purpose=EvalRunPurpose.GATE,
            candidate_skills=bodies,
            exclude_conversations=evidence,
            proposal_check=checked.proposal,
        )

    async def check_skill(self, ctx: Principal, skill_id: UUID, body: ProposalCheck) -> EvalRunRead:
        """Run a dataset on an agent using the skill, with the proposed body in place of its own.

        The agent is held still - its published version on both sides - so the
        comparison measures the skill change alone. Applying the change is live
        for every agent bound to the skill, which is why it is checked before.
        """
        agent, checked, bodies, evidence = await self._skill_check(ctx, skill_id, body)
        return await EvalRunService(self.db).start(
            ctx,
            agent.id,
            checked.request,
            scoring=checked.scoring,
            judge_version_id=checked.judge_version_id,
            judge_pinned=checked.judge_pinned,
            purpose=EvalRunPurpose.GATE,
            candidate_skills=bodies,
            exclude_conversations=evidence,
            suite=checked.suite,
            proposal_check=checked.proposal,
        )

    async def _context_check(
        self, ctx: Principal, context_id: UUID, body: ProposalCheck
    ) -> tuple[Agent, _CheckRun, dict[UUID, ContextBody], list[UUID]]:
        """The agent a context change is checked on, the run, the body, and what to leave out.

        As for a skill: both sides run the agent's published version, and the
        file's body is the one difference.

        Raises:
            NotFoundError: No such pending change to this file.
            BadRequestError: No agent named, or one that does not bind the file.
        """
        file = await self.contexts.get(ctx, context_id, perm=Perm.CONTEXT_EDIT)
        proposal = (
            None
            if body.proposal_id is None
            else await context_proposal_repo.get(
                self.db, body.proposal_id, organization_id=ctx.organization_id
            )
        )
        if (
            proposal is None
            or proposal.context_id != file.id
            or proposal.status != ProposalStatus.PENDING.value
            or await hidden_room_sources(self.db, ctx, proposal.source_room_ids)
        ):
            raise NotFoundError(
                message="No change to this context file is waiting",
                details={"context_id": file.id},
            )
        if context_quotes_credential(proposal):
            raise BadRequestError(
                message=PROPOSAL_QUOTES_CREDENTIAL, details={"proposal_id": proposal.id}
            )
        from app.services.context_proposal import CONTEXT_HIDES_TEXT, context_hides_text

        if context_hides_text(proposal):
            raise BadRequestError(
                message=CONTEXT_HIDES_TEXT,
                details={"proposal_id": proposal.id, "reason": "hidden_characters"},
            )
        if body.agent_id is None:
            raise BadRequestError(
                message="Pick an agent that uses this context file to check the change on",
                details={"context_id": file.id},
            )
        agent = await self.registry.get(ctx, body.agent_id, perm=Perm.AGENTS_RUN)
        version = (
            None
            if agent.current_version_id is None
            else await self.registry.get_version(ctx, agent.id, agent.current_version_id)
        )
        if version is None or file.id not in AgentSpec.model_validate(version.spec).context_ids:
            raise BadRequestError(
                message=f"'{agent.name}' does not use '{file.name}' in its published version",
                details={"agent_id": agent.id, "context_id": file.id},
            )
        request = (
            None
            if proposal.authoring_request_id is None
            else await authoring_repo.get_request(
                self.db, proposal.authoring_request_id, organization_id=ctx.organization_id
            )
        )
        evidence = [] if request is None else request.evidence.get("conversation_ids", [])
        bodies = {file.id: ContextBody(description=proposal.description, content=proposal.content)}
        checked = await self._check_request(ctx, agent.id, body)
        pinned = checked.request.model_copy(
            update={"version": version.version, "baseline_version": version.version}
        )
        return (
            agent,
            checked._replace(
                request=pinned,
                proposal=ProposalCheckRecord(
                    source_room_ids=proposal.source_room_ids or [],
                    kind="context",
                    base_version=version.version,
                    suggestions=1,
                ),
            ),
            bodies,
            [UUID(str(conversation)) for conversation in evidence],
        )

    async def estimate_context_check(
        self, ctx: Principal, context_id: UUID, body: ProposalCheck
    ) -> EvalRunEstimate:
        """What checking a pending context change on one agent would cost."""
        agent, checked, bodies, evidence = await self._context_check(ctx, context_id, body)
        return await EvalRunService(self.db).estimate(
            ctx,
            agent.id,
            checked.request,
            scoring=checked.scoring,
            judge_version_id=checked.judge_version_id,
            judge_pinned=checked.judge_pinned,
            purpose=EvalRunPurpose.GATE,
            candidate_contexts=bodies,
            exclude_conversations=evidence,
            proposal_check=checked.proposal,
        )

    async def check_context(
        self, ctx: Principal, context_id: UUID, body: ProposalCheck
    ) -> EvalRunRead:
        """Run a dataset on an agent using the file, with the proposed body in place of its own.

        Applying the change is live for every agent bound to the file, which is
        why it is checked before.
        """
        agent, checked, bodies, evidence = await self._context_check(ctx, context_id, body)
        return await EvalRunService(self.db).start(
            ctx,
            agent.id,
            checked.request,
            scoring=checked.scoring,
            judge_version_id=checked.judge_version_id,
            judge_pinned=checked.judge_pinned,
            purpose=EvalRunPurpose.GATE,
            candidate_contexts=bodies,
            exclude_conversations=evidence,
            suite=checked.suite,
            proposal_check=checked.proposal,
        )

    async def check(self, ctx: Principal, agent_id: UUID, body: ProposalCheck) -> EvalRunRead:
        """Run a dataset against the draft's base with every pending suggestion made.

        The baseline - the latest published version, or the draft when it has
        moved from it - runs beside it in the same run, and the cases taken from
        the suggestions' own evidence are left out. The draft does not change,
        and the run sends nothing to review by itself.
        """
        agent, batch, projected, checked = await self._agent_check(ctx, agent_id, body)
        started = await EvalRunService(self.db).start(
            ctx,
            agent.id,
            checked.request,
            scoring=checked.scoring,
            judge_version_id=checked.judge_version_id,
            judge_pinned=checked.judge_pinned,
            purpose=EvalRunPurpose.GATE,
            candidate_spec=projected,
            candidate_skills=await self.projected_skills(ctx, batch.id),
            exclude_conversations=batch.evidence_conversation_ids,
            suite=checked.suite,
            baseline_spec=checked.baseline_spec,
            proposal_check=checked.proposal,
        )
        await authoring_repo.append_check_run(
            self.db, organization_id=ctx.organization_id, batch=batch, run_id=started.id
        )
        return started


_JSON_OBJECT: TypeAdapter[dict[str, JsonValue]] = TypeAdapter(dict[str, JsonValue])


def _redacted_report(read: AuthoringRequestRead) -> AuthoringRequestRead:
    """The request with every string of its report redacted, whenever it was written."""
    if read.report is None:
        return read
    report, _ = redact_json(_JSON_OBJECT.validate_python(read.report))
    assert isinstance(report, dict)
    return read.model_copy(update={"report": report})


def _skill_request(request: AuthoringRequest, shown: set[UUID]) -> AuthoringRequestRead:
    """A skill's request as one reader sees it: evidence from the runs in `shown` only."""
    read = _redacted_report(AuthoringRequestRead.model_validate(request))
    if read.report is None:
        return read
    report = dict(read.report) | {
        key: [
            {
                **item,
                "evidence": [
                    quote for quote in item.get("evidence", []) if UUID(quote["run_id"]) in shown
                ],
            }
            for item in items
        ]
        for key in REPORT_EVIDENCE
        if isinstance(items := read.report.get(key), list)
    }
    return read.model_copy(update={"report": report})
