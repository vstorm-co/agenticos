"""Review changes that agents propose to an organization's skills.

Proposals contain the full draft. A reader needs runs:view and the authority
to apply the change. The service checks skills:create for a new skill and
resolves edit access to the specific resource for an existing skill.
"""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.api.deps import Auth, SkillProposalSvc, require, require_any
from app.core.permissions import Perm
from app.schemas.resource_usage import ProposalDecision
from app.schemas.skill_proposal import SkillProposalList, SkillProposalRead

router = APIRouter()


@router.get(
    "",
    response_model=SkillProposalList,
    # Existing editors without run access can poll the empty collection.
    # The service checks runs:view before looking up any proposals.
    dependencies=[Depends(require_any(Perm.RUNS_VIEW, Perm.SKILLS_EDIT))],
)
async def list_proposals(
    service: SkillProposalSvc,
    ctx: Auth,
    status: str | None = Query(
        None,
        description="Filter by state: pending, applied or discarded. Unset returns every one.",
    ),
) -> Any:
    """Proposals the caller can decide, newest first. Editors without runs:view get an empty list."""
    items = await service.list_read(ctx, status=status)
    return SkillProposalList(items=items, total=len(items))


@router.get(
    "/{proposal_id}",
    response_model=SkillProposalRead,
    dependencies=[Depends(require(Perm.RUNS_VIEW))],
)
async def read_proposal(proposal_id: UUID, service: SkillProposalSvc, ctx: Auth) -> Any:
    return await service.read(ctx, proposal_id)


@router.post(
    "/{proposal_id}/apply",
    response_model=SkillProposalRead,
    dependencies=[Depends(require(Perm.RUNS_VIEW))],
)
async def apply_proposal(
    proposal_id: UUID, decision: ProposalDecision, service: SkillProposalSvc, ctx: Auth
) -> Any:
    """Accept it: the skill is rewritten and its version moves.

    This reaches every agent bound to that skill on its next run, which is the
    point of skills and the reason this is a decision rather than a default.
    """
    return await service.apply(ctx, proposal_id, decision)


@router.post(
    "/{proposal_id}/discard",
    response_model=SkillProposalRead,
    dependencies=[Depends(require(Perm.RUNS_VIEW))],
)
async def discard_proposal(
    proposal_id: UUID, decision: ProposalDecision, service: SkillProposalSvc, ctx: Auth
) -> Any:
    """Refuse it, keeping the record.

    Kept rather than deleted: an agent proposing the same edit repeatedly is
    saying something about the skill, and a deleted row makes that invisible.
    """
    return await service.discard(ctx, proposal_id, decision)
