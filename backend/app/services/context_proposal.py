"""Reviewing what the authoring assistant proposed for a context file: apply it, or discard it.

A context file has no draft, so applying a proposal is live: every agent bound
to the file reads the new body on its next run. The reviewer is shown which
agents those are - as far as they may see them - and may check the change with
evals on one of them first.

Applying needs edit access to the file, and refuses once the file changed since
the proposal was written: the reviewer compares the two versions themselves
rather than have somebody's edit thrown away. A decision names the revision the
reviewer read and changes the proposal only while it is pending at it, so of
two made at once exactly one wins, and one made on a revision a newer run
replaced is refused. Both decisions are final.

Applying goes live at once for every agent whose served version reads the file:
the reviewer is told which and where, their eval suites are queued, and their
owners hear of it.
"""

import logging
from hashlib import sha256
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.exceptions import (
    AlreadyExistsError,
    AuthorizationError,
    BadRequestError,
    ConcurrentChangeError,
    NotFoundError,
)
from app.core.hidden_text import holds_refused
from app.core.permissions import Perm
from app.core.redaction import holds_credential
from app.db.models.context import ContextFile, ContextMode
from app.db.models.context_proposal import ContextProposal
from app.db.models.resource_grant import Visibility
from app.db.models.skill_proposal import ProposalStatus
from app.repositories import audit_log_repo, context_proposal_repo, context_repo
from app.schemas.context import ContextFileUpdate
from app.schemas.context_proposal import ContextProposalList, ContextProposalRead
from app.schemas.resource_usage import AgentUsage, ProposalDecision, ReachedAgent
from app.services import proposal_reach, skill_library
from app.services.artifact_scan import ScannedPart, is_markdown, scan_off_loop
from app.services.authz import Action, AuthorizationService, ContextTarget, PrincipalService
from app.services.authz.types import Principal
from app.services.context import ContextService
from app.services.dataset import redact_credentials
from app.services.notifications import NotificationService
from app.services.resource_usage import agents_using
from app.services.room import hidden_room_sources

logger = logging.getLogger(__name__)


_PRODUCT_CONTEXT = "agenticos-product-map"
_PRODUCT_CONTEXT_DESCRIPTION = "Choose the right AgenticOS feature for a task."

CONTEXT_HIDES_TEXT = (
    "This change holds characters a person cannot see, so it is neither checked nor "
    "applied. Discard it, or edit the file by hand."
)


def context_hides_text(proposal: ContextProposal) -> bool:
    """Whether a proposed context file change holds a character a person cannot see."""
    return holds_refused([proposal.description, proposal.content])


def context_quotes_credential(proposal: ContextProposal) -> bool:
    """Whether a proposed context file change would write a credential into the file."""
    return holds_credential([proposal.description, proposal.content])


class ContextProposalService:
    """List, apply and discard the assistant's proposed context file changes."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.contexts = ContextService(db)

    async def bundled_product_context(
        self, ctx: Principal, *, synchronize: bool
    ) -> ContextFile | None:
        """Resolve the managed Context; synchronize only under the shipped install lock."""
        organization = ctx.organization_id
        file = await context_repo.get_by_library_key(
            self.db, organization_id=organization, key=_PRODUCT_CONTEXT
        )
        if not synchronize:
            if (
                file is not None
                and (
                    await AuthorizationService(self.db).authorize(
                        ctx,
                        Action.CONTEXT_VIEW,
                        ContextTarget(context_id=file.id, row=file),
                    )
                ).allowed
            ):
                return file
            return None
        bundled = skill_library.get("platform-context")
        if bundled is None:
            raise NotFoundError(message="The shipped product Context is missing")
        content = next(
            resource.content
            for resource in bundled.resources
            if resource.name == "references/product-map.md"
        )
        revision = sha256(f"{_PRODUCT_CONTEXT_DESCRIPTION}\n{content}".encode()).hexdigest()
        if file is None:
            if await audit_log_repo.has_bundled_context_installation(
                self.db, organization_id=organization, key=_PRODUCT_CONTEXT
            ):
                return None
            if await context_repo.get_by_name(
                self.db, _PRODUCT_CONTEXT, organization_id=organization
            ):
                return None
            file = await self.contexts.create(
                ctx,
                name=_PRODUCT_CONTEXT,
                description=_PRODUCT_CONTEXT_DESCRIPTION,
                content=content,
                mode=ContextMode.LINK.value,
                visibility=Visibility.ORG,
            )
            file = await context_repo.update(
                self.db,
                file=file,
                update_data={"library_key": _PRODUCT_CONTEXT, "library_revision": revision},
            )
            await record_audit(
                self.db,
                actor_user_id=ctx.subject_id,
                organization_id=organization,
                action="context.library_installed",
                target_type="context",
                target_id=str(file.id),
                details={"key": _PRODUCT_CONTEXT},
            )
            return file
        if file.library_revision == revision or (
            file.content == content and file.description == _PRODUCT_CONTEXT_DESCRIPTION
        ):
            return file
        if await context_proposal_repo.has_library_revision(
            self.db, organization_id=organization, context_id=file.id, revision=revision
        ):
            return file
        values = {
            "base_updated_at": file.updated_at,
            "content": content,
            "description": _PRODUCT_CONTEXT_DESCRIPTION,
            "library_revision": revision,
            "rationale": "An updated Context file ships with this version of AgenticOS.",
            "expected_effect": "Apply the new platform guidance to agents using this Context file.",
        }
        pending = await context_proposal_repo.get_pending_for_context(
            self.db, organization_id=organization, context_id=file.id, library=True
        )
        if (
            pending is None
            or await context_proposal_repo.rewrite(self.db, proposal=pending, values=values) is None
        ):
            await context_proposal_repo.create(
                self.db, organization_id=organization, context_id=file.id, values=values
            )
        return file

    async def list_read(self, ctx: Principal, *, status: str | None = None) -> ContextProposalList:
        """The proposals for the files the caller may see, newest first."""
        if not PrincipalService.holds(ctx, Perm.RUNS_VIEW):
            return ContextProposalList(items=[], total=0)
        proposals = await context_proposal_repo.list_for_organization(
            self.db, organization_id=ctx.organization_id, status=status, reader_id=ctx.user_id
        )
        files = await context_repo.get_many(
            self.db,
            sorted({proposal.context_id for proposal in proposals}),
            organization_id=ctx.organization_id,
        )
        visible = await AuthorizationService(self.db).accessible_ids(
            ctx, Action.CONTEXT_VIEW, list(files.values())
        )
        editable = await AuthorizationService(self.db).accessible_ids(
            ctx, Action.CONTEXT_EDIT, list(files.values())
        )
        used = await agents_using(self.db, ctx, field="context_ids", resource_ids=sorted(visible))
        waiting = sorted(
            {
                proposal.context_id
                for proposal in proposals
                if proposal.context_id in visible
                and proposal.status == ProposalStatus.PENDING.value
            }
        )
        reaches = await proposal_reach.reach(
            self.db, organization_id=ctx.organization_id, kind="context", resource_ids=waiting
        )
        items = [
            await self._read(
                proposal,
                files[proposal.context_id],
                used[proposal.context_id],
                await self._reached(ctx, proposal, reaches),
                may_apply=proposal.context_id in editable,
            )
            for proposal in proposals
            if proposal.context_id in visible
        ]
        return ContextProposalList(items=items, total=len(items))

    async def read(self, ctx: Principal, proposal_id: UUID) -> ContextProposalRead:
        proposal, file = await self._get(ctx, proposal_id)
        used = await agents_using(self.db, ctx, field="context_ids", resource_ids=[file.id])
        reaches = await proposal_reach.reach(
            self.db, organization_id=ctx.organization_id, kind="context", resource_ids=[file.id]
        )
        may_apply = (
            await AuthorizationService(self.db).authorize(
                ctx,
                Action.CONTEXT_EDIT,
                ContextTarget(context_id=file.id, row=file),
            )
        ).allowed
        return await self._read(
            proposal,
            file,
            used[file.id],
            await self._reached(ctx, proposal, reaches),
            may_apply=may_apply,
        )

    async def _reached(
        self,
        ctx: Principal,
        proposal: ContextProposal,
        reaches: dict[UUID, list[proposal_reach.Reach]],
    ) -> tuple[list[ReachedAgent], int]:
        """Where applying a waiting proposal goes live; a decided one goes nowhere now."""
        if proposal.status != ProposalStatus.PENDING.value:
            return [], 0
        return await proposal_reach.reached(self.db, ctx, reaches[proposal.context_id])

    @staticmethod
    async def _read(
        proposal: ContextProposal,
        file: ContextFile,
        used: list[AgentUsage],
        reached: tuple[list[ReachedAgent], int],
        *,
        may_apply: bool,
    ) -> ContextProposalRead:
        """One proposal for a caller authorized to read its derived evidence."""
        description = redact_credentials(proposal.description)[0]
        content = redact_credentials(proposal.content)[0] or proposal.content
        warned = may_apply and proposal.status == ProposalStatus.PENDING.value
        return ContextProposalRead(
            id=proposal.id,
            context_id=proposal.context_id,
            context_name=file.name,
            description=description,
            content=content,
            contains_credential=context_quotes_credential(proposal),
            current_description=file.description,
            current_content=file.content,
            status=proposal.status,
            decided_by_user_id=proposal.decided_by_user_id,
            decided_at=proposal.decided_at,
            stale=file.updated_at != proposal.base_updated_at,
            rationale=redact_credentials(proposal.rationale)[0] or proposal.rationale,
            evidence=[
                {
                    "run_id": item.get("run_id"),
                    "quote": redact_credentials(item.get("quote"))[0],
                    "source": item.get("source"),
                    "number": item.get("number"),
                }
                for item in proposal.evidence
            ],
            evidence_dropped=proposal.evidence_dropped,
            expected_effect=redact_credentials(proposal.expected_effect)[0]
            or proposal.expected_effect,
            authoring_request_id=proposal.authoring_request_id,
            used_by=used,
            revision=proposal.revision,
            reaches=reached[0],
            reaches_hidden=reached[1],
            scan=await scan_off_loop(
                [
                    ScannedPart("description", description or ""),
                    ScannedPart("content", content, markdown=is_markdown(file.format)),
                ]
            )
            if warned
            else None,
            created_at=proposal.created_at,
            updated_at=proposal.updated_at,
        )

    async def _get(
        self, ctx: Principal, proposal_id: UUID, *, perm: Perm = Perm.CONTEXT_VIEW
    ) -> tuple[ContextProposal, ContextFile]:
        """The proposal, and its file - when the caller may reach the file with `perm`.

        Raises:
            NotFoundError: No such proposal in the organization, or the caller may
                not reach its file - which they may not learn exists.
        """
        proposal = await context_proposal_repo.get(
            self.db, proposal_id, organization_id=ctx.organization_id
        )
        if proposal is None or await hidden_room_sources(self.db, ctx, proposal.source_room_ids):
            raise NotFoundError(
                message="Context change not found", details={"proposal_id": proposal_id}
            )
        file = await self.contexts.get(ctx, proposal.context_id, perm=perm)
        if not PrincipalService.holds(ctx, Perm.RUNS_VIEW):
            raise AuthorizationError(message="Reading assistant suggestions requires runs:view")
        return proposal, file

    @staticmethod
    def _refuse_second_decision(proposal: ContextProposal, revision: int) -> None:
        """Refuse, before anything is locked, what can be told from the row as read."""
        if proposal.status != ProposalStatus.PENDING.value:
            raise AlreadyExistsError(
                message=(
                    f"This change was already {proposal.status}. A second decision would "
                    "either apply it twice or overrule whoever decided first."
                ),
                details={"proposal_id": proposal.id, "status": proposal.status},
            )
        if proposal.revision != revision:
            raise _changed(proposal)

    async def apply(
        self, ctx: Principal, proposal_id: UUID, decision: ProposalDecision
    ) -> ContextProposalRead:
        """Write the proposed body to the file, then mark the proposal applied.

        It goes live at once for every agent whose served version reads the file:
        their eval suites are queued with the edit, and their owners hear of it.

        Raises:
            NotFoundError: As :meth:`read`, or the caller may not edit the file.
            AlreadyExistsError: It was already decided.
            ConcurrentChangeError: The file changed since the proposal was written,
                or the proposal since the reviewer read it - another decision, or a
                newer run - and nothing is written.
        """
        proposal, file = await self._get(ctx, proposal_id, perm=Perm.CONTEXT_EDIT)
        self._refuse_second_decision(proposal, decision.revision)
        if context_quotes_credential(proposal):
            raise BadRequestError(
                message="This change quotes a credential; discard it and edit the file by hand",
                details={"proposal_id": proposal.id},
            )
        if context_hides_text(proposal):
            raise BadRequestError(
                message=CONTEXT_HIDES_TEXT,
                details={"proposal_id": proposal.id, "reason": "hidden_characters"},
            )
        # Locking re-reads the row into `file`: an edit committed meanwhile is seen.
        await context_repo.lock(self.db, file.id, organization_id=ctx.organization_id)
        if file.updated_at != proposal.base_updated_at:
            raise ConcurrentChangeError(
                message=(
                    f"'{file.name}' changed since this was proposed. Compare the two and "
                    "edit the file by hand, or ask the assistant again."
                ),
                details={"proposal_id": proposal.id, "context_id": file.id},
            )
        decided = await self._claim(ctx, proposal, decision, ProposalStatus.APPLIED)
        await self.contexts.update(
            ctx,
            file.id,
            ContextFileUpdate(description=decided.description, content=decided.content),
        )
        reaches = (
            await proposal_reach.reach(
                self.db, organization_id=ctx.organization_id, kind="context", resource_ids=[file.id]
            )
        )[file.id]
        notifications = NotificationService(self.db)
        for item in reaches:
            await notifications.shared_change_applied(
                agent=item.agent,
                kind="context",
                resource=file,
                occurrence=f"{decided.id}:{decided.revision}",
                actor_user_id=ctx.user_id,
            )
        return await self._decided(
            ctx, decided, file, agents=sorted(str(item.agent.id) for item in reaches)
        )

    async def discard(
        self, ctx: Principal, proposal_id: UUID, decision: ProposalDecision
    ) -> ContextProposalRead:
        """Refuse a change, keeping the record of what was proposed.

        Raises:
            NotFoundError: As :meth:`read`, or the caller may not edit the file.
            AlreadyExistsError: It was already decided.
            ConcurrentChangeError: The proposal changed since the reviewer read it.
        """
        proposal, file = await self._get(ctx, proposal_id, perm=Perm.CONTEXT_EDIT)
        self._refuse_second_decision(proposal, decision.revision)
        decided = await self._claim(ctx, proposal, decision, ProposalStatus.DISCARDED)
        return await self._decided(ctx, decided, file, agents=None)

    async def _claim(
        self,
        ctx: Principal,
        proposal: ContextProposal,
        decision: ProposalDecision,
        status: ProposalStatus,
    ) -> ContextProposal:
        """Decide the proposal if it is still pending at the revision read, or refuse."""
        decided = await context_proposal_repo.decide_if(
            self.db,
            proposal_id=proposal.id,
            organization_id=ctx.organization_id,
            revision=decision.revision,
            status=status,
            decided_by=ctx.subject_id,
        )
        if decided is None:
            raise _changed(proposal)
        return decided

    async def _decided(
        self,
        ctx: Principal,
        proposal: ContextProposal,
        file: ContextFile,
        *,
        agents: list[str] | None,
    ) -> ContextProposalRead:
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action=f"context.change_{proposal.status}",
            target_type="context",
            target_id=str(file.id),
            details={
                "name": file.name,
                "proposal_id": str(proposal.id),
                "revision": proposal.revision,
                **({"agents": agents} if agents is not None else {}),
            },
        )
        used = await agents_using(self.db, ctx, field="context_ids", resource_ids=[file.id])
        return await self._read(proposal, file, used[file.id], ([], 0), may_apply=True)


def _changed(proposal: ContextProposal) -> ConcurrentChangeError:
    return ConcurrentChangeError(
        message="The proposal changed since you opened it. Review the new version.",
        details={"proposal_id": proposal.id, "reason": "proposal_changed"},
    )
