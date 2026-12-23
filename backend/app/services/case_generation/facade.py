"""`CaseGenerationService` - draft cases for a dataset, and decide what was drafted.

Propose, never write: the generator's drafts wait as proposals, and only a
person's Accept turns them into cases - all of one decision into one new dataset
version. Every route lands here, and every one needs `datasets:edit` on the
dataset: a proposal drafted from a conversation is text the caller's dataset
viewers have not been shown, and deciding it changes the dataset.
"""

from collections import Counter
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.spec import AgentSpec
from app.agents.system_agents import CASE_GENERATOR, steps, with_dataset_guidance
from app.core.audit import record_audit
from app.core.exceptions import NotFoundError
from app.core.permissions import AuthContext, Perm
from app.db.models.case_generation import (
    CaseGeneration,
    CaseOrigin,
    CaseProposal,
    GenerationStatus,
)
from app.repositories import agent_repo, case_generation_repo, credential_repo
from app.schemas.case_generation import (
    MAX_GENERATED,
    CaseGenerationEstimate,
    CaseGenerationList,
    CaseGenerationRead,
    CaseGenerationRequest,
    CaseProposalAccept,
    CaseProposalDismiss,
    CaseProposalList,
    CaseProposalRead,
    SourcePlan,
)
from app.schemas.dataset import DatasetCaseContent, DatasetVersionRead
from app.schemas.dataset_helpers import DatasetHelper, DatasetHelpers
from app.schemas.token_pricing import TokenPricing
from app.services.background_jobs import enqueue
from app.services.case_generation.drafts import split
from app.services.case_generation.estimate import estimate_cost
from app.services.case_generation.prompt import build_prompt
from app.services.case_generation.sources import Material, SourceGatherer
from app.services.currency import CurrencyService
from app.services.dataset import DatasetService, GeneratedCase, proposals_hidden_from
from app.services.rag.vectorstore import BaseVectorStore
from app.services.system_agent_runner import SystemAgentRunner
from app.worker.jobs import GENERATE_CASES, GenerateCases

# A generation's job settles it however the job ends; one still running past any
# queue wait and run was left by a worker that never did, and is reported so.
INTERRUPTED_AFTER = timedelta(hours=6)
INTERRUPTED = "The generation was interrupted before it finished. Start it again."


def _generation_read(generation: CaseGeneration, *, now: datetime) -> CaseGenerationRead:
    read = CaseGenerationRead.model_validate(generation)
    if (
        generation.status == GenerationStatus.RUNNING.value
        and now - generation.created_at > INTERRUPTED_AFTER
    ):
        return read.model_copy(
            update={"status": GenerationStatus.FAILED.value, "error": INTERRUPTED}
        )
    return read


def _material(origin: CaseOrigin, material: Material) -> int:
    if origin is CaseOrigin.KNOWLEDGE:
        return len(material.passages)
    if origin is CaseOrigin.CONVERSATION:
        return len(material.questions)
    if origin is CaseOrigin.AGENT:
        return len(material.agent.tools)
    return 0


def _drafted(proposal: CaseProposal) -> DatasetCaseContent:
    return DatasetCaseContent.model_validate(
        {field: getattr(proposal, field) for field in DatasetCaseContent.model_fields}
    )


def _generated_case(
    proposal: CaseProposal, content: DatasetCaseContent | None = None
) -> GeneratedCase:
    return GeneratedCase(
        content=_drafted(proposal) if content is None else content,
        source_room_ids=tuple(proposal.source_room_ids or ()),
        source_document_id=proposal.source_document_id,
        source_run_id=proposal.source_run_id,
        source_conversation_id=proposal.source_conversation_id,
        source_message_id=proposal.source_message_id,
    )


class CaseGenerationService:
    """Generate cases for a dataset and decide what was generated."""

    def __init__(self, db: AsyncSession, *, vector_store: BaseVectorStore) -> None:
        self.db = db
        self.datasets = DatasetService(db)
        self.sources = SourceGatherer(db, vector_store)

    async def plan(
        self, ctx: AuthContext, dataset_id: UUID, data: CaseGenerationRequest
    ) -> tuple[UUID, Material, dict[CaseOrigin, int], str]:
        """The dataset, the material, each source's quota and the prompt for one request.

        Raises:
            NotFoundError: For a dataset the caller may not edit, or an agent they
                may not view.
            BadRequestError: Naming `sources` or `agent_id`, for a source the caller
                may not use or that has nothing to draft from.
        """
        dataset = await self.datasets.get(ctx, dataset_id, perm=Perm.DATASETS_EDIT)
        material, quotas, prompt = await self._draft(ctx, data)
        return dataset.id, material, quotas, prompt

    async def _draft(
        self, ctx: AuthContext, data: CaseGenerationRequest
    ) -> tuple[Material, dict[CaseOrigin, int], str]:
        sources = [CaseOrigin(source) for source in data.sources]
        quotas = split(data.count, sources)
        material = await self.sources.gather(ctx, data.agent_id, sources)
        return material, quotas, build_prompt(material, quotas)

    async def price_for_agent(
        self, ctx: AuthContext, data: CaseGenerationRequest
    ) -> Decimal | None:
        """What drafting `data` would cost before any dataset holds the cases.

        For an agent's test set, which is created only when it is built. The
        material is read under the same gates as :meth:`estimate`; `None` for a
        generator's model with no price.

        Raises:
            NotFoundError, BadRequestError: As
                :meth:`plan` does, but for the dataset.
        """
        _, _, prompt = await self._draft(ctx, data)
        return await self._price(
            ctx, prompt, data.count, data.generator_agent_id, helper=await self._helper(ctx, data)
        )

    async def _helper(
        self, ctx: AuthContext, data: CaseGenerationRequest, dataset_id: UUID | None = None
    ) -> DatasetHelper:
        helper = DatasetHelper()
        if dataset_id is not None:
            dataset = await self.datasets.get(ctx, dataset_id, perm=Perm.DATASETS_EDIT)
            helper = DatasetHelpers.model_validate(dataset.helper_settings or {}).generator
        if helper.model_profile_id is None:
            agent = await agent_repo.get(
                self.db, data.agent_id, organization_id=ctx.organization_id
            )
            if agent is None:
                raise NotFoundError(message="Agent not found")
            helper = helper.model_copy(
                update={"model_profile_id": (await self.sources._spec(ctx, agent)).model_profile_id}
            )
        return helper

    async def _price(
        self,
        ctx: AuthContext,
        prompt: str,
        count: int,
        generator_agent_id: UUID | None = None,
        *,
        helper: DatasetHelper,
    ) -> Decimal | None:
        """Price the selected dataset model, without choosing a model by price."""
        if helper.model_profile_id is None:
            return None
        profile = await credential_repo.get_profile(
            self.db, helper.model_profile_id, organization_id=ctx.organization_id
        )
        if profile is None:
            return None
        pricing = (
            TokenPricing.model_validate(profile.custom_pricing)
            if profile.custom_pricing is not None
            else None
        )
        rates = await CurrencyService(self.db).rates_for(pricing)
        cost = estimate_cost(
            prompt + with_dataset_guidance(CASE_GENERATOR.instructions, helper.instructions),
            count,
            model_name=profile.model,
            provider=profile.provider,
            custom_pricing=pricing,
            exchange_rates=rates,
        )
        agent = (
            await agent_repo.get(self.db, generator_agent_id, organization_id=ctx.organization_id)
            if generator_agent_id is not None
            else await agent_repo.get_system(
                self.db, organization_id=ctx.organization_id, key=CASE_GENERATOR.key
            )
        )
        version = (
            await agent_repo.get_version(
                self.db, agent.current_version_id, organization_id=ctx.organization_id
            )
            if agent is not None and agent.current_version_id is not None
            else None
        )
        requests = steps(AgentSpec.model_validate(version.spec)) if version is not None else 1
        return None if cost is None else cost * requests

    async def estimate(
        self, ctx: AuthContext, dataset_id: UUID, data: CaseGenerationRequest
    ) -> CaseGenerationEstimate:
        """What this request would draft from each source, and roughly cost.

        Reads the same material a generation would, under the same gates, and
        calls no model: the estimate is what a person decides with.
        """
        _, material, quotas, prompt = await self.plan(ctx, dataset_id, data)
        return CaseGenerationEstimate(
            count=data.count,
            sources=[
                SourcePlan(source=origin.value, cases=cases, material=_material(origin, material))
                for origin, cases in quotas.items()
            ],
            excluded_collections=material.excluded_collections,
            estimated_cost_usd=await self._price(
                ctx,
                prompt,
                data.count,
                data.generator_agent_id,
                helper=await self._helper(ctx, data, dataset_id),
            ),
        )

    async def start(
        self,
        ctx: AuthContext,
        dataset_id: UUID,
        data: CaseGenerationRequest,
        *,
        auto_accept: bool = False,
    ) -> CaseGenerationRead:
        """Start drafting cases. Answers at once; the generator runs as a job.

        The job is queued in this transaction, so it exists only if the
        generation does, and the worker gathers the material again under the
        requester's access as it is then. `auto_accept` is for an agent's test
        set, whose drafts become a version once ready rather than wait for a person.

        Raises:
            NotFoundError, BadRequestError: As
                :meth:`estimate` does.
            SystemAgentUnavailableError: When the generator cannot run for this caller.
        """
        dataset_id, _, _, _ = await self.plan(ctx, dataset_id, data)
        # Refused here with the reason, rather than queued to fail at once; the run
        # checks the same again when it starts.
        helper = await self._helper(ctx, data, dataset_id)
        await SystemAgentRunner(self.db).require_runnable(
            ctx,
            key=CASE_GENERATOR.key,
            agent_id=data.generator_agent_id,
            model_profile_id=helper.model_profile_id,
        )
        generation = await case_generation_repo.create_generation(
            self.db,
            organization_id=ctx.organization_id,
            dataset_id=dataset_id,
            agent_id=data.agent_id,
            generator_agent_id=data.generator_agent_id,
            requested_by_user_id=ctx.subject_id,
            created_by_api_key_id=ctx.api_key_id,
            sources=list(data.sources),
            requested_count=data.count,
            auto_accept=auto_accept,
            helper_settings=helper.model_dump(mode="json"),
        )
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="dataset.generation_started",
            target_type="dataset",
            target_id=str(dataset_id),
            details={
                "agent_id": str(data.agent_id),
                "sources": list(data.sources),
                "count": data.count,
                "auto_accept": auto_accept,
            },
        )
        await enqueue(
            self.db,
            GENERATE_CASES,
            GenerateCases(generation_id=generation.id, organization_id=ctx.organization_id),
            organization_id=ctx.organization_id,
        )
        return _generation_read(generation, now=datetime.now(UTC))

    async def list_generations(
        self, ctx: AuthContext, dataset_id: UUID, *, limit: int = 20
    ) -> CaseGenerationList:
        """The dataset's newest generations, with how each went."""
        dataset = await self.datasets.get(ctx, dataset_id, perm=Perm.DATASETS_EDIT)
        generations = await case_generation_repo.list_generations(
            self.db, dataset.id, organization_id=ctx.organization_id, limit=limit
        )
        now = datetime.now(UTC)
        return CaseGenerationList(items=[_generation_read(g, now=now) for g in generations])

    async def list_proposals(
        self,
        ctx: AuthContext,
        dataset_id: UUID,
        *,
        generation_id: UUID | None = None,
        skip: int = 0,
        limit: int = 50,
    ) -> CaseProposalList:
        """A page of the drafted cases waiting on this dataset that the caller may read.

        Drafts from chats are left out for a caller who may not view runs, and
        only counted in `hidden`.
        """
        dataset = await self.datasets.get(ctx, dataset_id, perm=Perm.DATASETS_EDIT)
        hidden_origin = proposals_hidden_from(ctx)
        items, total = await case_generation_repo.list_proposals(
            self.db,
            dataset.id,
            organization_id=ctx.organization_id,
            reader_id=ctx.user_id,
            generation_id=generation_id,
            without_origin=hidden_origin,
            skip=skip,
            limit=limit,
        )
        hidden = (
            0
            if hidden_origin is None
            else (
                await case_generation_repo.count_pending(
                    self.db,
                    [dataset.id],
                    organization_id=ctx.organization_id,
                    reader_id=ctx.user_id,
                    only_origin=hidden_origin,
                    generation_id=generation_id,
                )
            ).get(dataset.id, 0)
        )
        return CaseProposalList(
            items=[CaseProposalRead.model_validate(item) for item in items],
            total=total,
            hidden=hidden,
        )

    async def _take(
        self, ctx: AuthContext, dataset_id: UUID, ids: list[UUID]
    ) -> list[CaseProposal]:
        """Take proposals out of the queue under the dataset's lock.

        A draft the caller may not read - one from chats, without `runs:view` -
        is not theirs to decide, and stays waiting.

        Raises:
            NotFoundError: When none of them is waiting any more - somebody else
                decided them first, or they never were this dataset's.
        """
        taken = await case_generation_repo.take_proposals(
            self.db,
            dataset_id,
            ids,
            organization_id=ctx.organization_id,
            reader_id=ctx.user_id,
            without_origin=proposals_hidden_from(ctx),
        )
        if not taken:
            raise NotFoundError(
                message="These proposed cases were already decided",
                details={"dataset_id": dataset_id, "ids": ids},
            )
        return taken

    async def _count(self, ctx: AuthContext, taken: list[CaseProposal], *, accepted: bool) -> None:
        per_generation = Counter(proposal.generation_id for proposal in taken)
        await case_generation_repo.count_decisions(
            self.db, dict(per_generation), organization_id=ctx.organization_id, accepted=accepted
        )

    async def accept(
        self, ctx: AuthContext, dataset_id: UUID, data: CaseProposalAccept
    ) -> DatasetVersionRead:
        """Accept drafted cases - as drafted, or as edited - into one new dataset version.

        A proposal somebody else decided meanwhile is skipped; the version holds
        the ones this decision took.

        Raises:
            NotFoundError: For a dataset the caller may not edit, or when none of
                the proposals is still waiting.
        """
        await self.datasets.get(ctx, dataset_id, perm=Perm.DATASETS_EDIT)
        edits = {item.id: item.content for item in data.items}
        waiting, _ = await case_generation_repo.list_proposals(
            self.db,
            dataset_id,
            organization_id=ctx.organization_id,
            reader_id=ctx.user_id,
            ids=list(edits),
            without_origin=proposals_hidden_from(ctx),
            limit=len(edits),
        )
        await self.datasets.hold_generated_sources(ctx, [_generated_case(row) for row in waiting])
        dataset = await self.datasets.lock_for_edit(ctx, dataset_id)
        taken = await self._take(ctx, dataset.id, list(edits))
        cases = [_generated_case(proposal, edits[proposal.id]) for proposal in taken]
        version = await self.datasets.add_generated(ctx, dataset, cases)
        await self._count(ctx, taken, accepted=True)
        return version

    async def accept_drafted(
        self, ctx: AuthContext, generation: CaseGeneration
    ) -> DatasetVersionRead | None:
        """Accept every draft of one generation into one version, as drafted.

        For a generation started with `auto_accept`, once it is ready: no person
        decides each draft, so the version is recorded as accepted on the
        requester's behalf, and the drafts are theirs to review and remove
        afterwards. `None` when none was left waiting.
        """
        dataset = await self.datasets.get(ctx, generation.dataset_id, perm=Perm.DATASETS_EDIT)
        waiting, _ = await case_generation_repo.list_proposals(
            self.db,
            dataset.id,
            organization_id=ctx.organization_id,
            reader_id=ctx.user_id,
            generation_id=generation.id,
            limit=MAX_GENERATED,
        )
        await self.datasets.hold_generated_sources(ctx, [_generated_case(row) for row in waiting])
        dataset = await self.datasets.lock_for_edit(ctx, dataset.id)
        taken = await case_generation_repo.take_proposals(
            self.db,
            dataset.id,
            [proposal.id for proposal in waiting],
            organization_id=ctx.organization_id,
            reader_id=ctx.user_id,
            without_origin=proposals_hidden_from(ctx),
        )
        if not taken:
            return None
        cases = [_generated_case(proposal) for proposal in taken]
        version = await self.datasets.add_generated(ctx, dataset, cases)
        await self._count(ctx, taken, accepted=True)
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="dataset.proposals_auto_accepted",
            target_type="dataset",
            target_id=str(dataset.id),
            details={
                "name": dataset.name,
                "generation_id": str(generation.id),
                "accepted": len(taken),
                "version": version.number,
            },
        )
        return version

    async def dismiss(self, ctx: AuthContext, dataset_id: UUID, data: CaseProposalDismiss) -> None:
        """Dismiss drafted cases. Nothing of them is kept, and the dataset does not change.

        Raises:
            NotFoundError: For a dataset the caller may not edit, or when none of
                the proposals is still waiting.
        """
        dataset = await self.datasets.lock_for_edit(ctx, dataset_id)
        taken = await self._take(ctx, dataset.id, data.ids)
        await self._count(ctx, taken, accepted=False)
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="dataset.proposals_dismissed",
            target_type="dataset",
            target_id=str(dataset.id),
            details={"name": dataset.name, "dismissed": len(taken)},
        )
