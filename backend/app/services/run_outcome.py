"""Outcomes reported for a run after it ended (#3959).

Whether an answer worked is often known only later. An integration reports it
over the API, or an agent with `report_run_outcome`; either way the report lands
on the run, and a `bad` one becomes evidence for Improve and the note of a case
kept from that answer.
"""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, NotFoundError
from app.core.permissions import AuthContext
from app.db.models.agent_run import AgentRun, RunStatus
from app.db.models.run_outcome import RunOutcomeReport
from app.repositories import agent_run_repo, run_outcome_repo
from app.schemas.run_outcome import RunOutcomeCreate
from app.services.room import room_input_hidden

MAX_OUTCOMES_PER_RUN = 20
"""How many labels one run may hold; reporting one it already has replaces it."""


_UNFINISHED = frozenset(
    {RunStatus.RUNNING.value, RunStatus.AWAITING_APPROVAL.value, RunStatus.AWAITING_ANSWER.value}
)


class RunOutcomeService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def _run(self, ctx: AuthContext, run_id: UUID, *, lock: bool = False) -> AgentRun:
        run = await agent_run_repo.get_run(
            self.db, run_id, organization_id=ctx.organization_id, for_update=lock
        )
        if run is None:
            raise NotFoundError(message="Run not found", details={"run_id": str(run_id)})
        return run

    async def report(
        self, ctx: AuthContext, run_id: UUID, data: RunOutcomeCreate
    ) -> RunOutcomeReport:
        """Attach an outcome to an ended run, replacing one reported under the same label.

        An agent's platform tool reports as `tool`, anything else as `api`. A run
        still going has no outcome yet, so it is refused rather than recorded early.

        The run is locked while its labels are counted, so two reporters of new
        labels cannot both take the last place.

        Raises:
            NotFoundError: The run is outside the organization or a required room is hidden.
            BadRequestError: The run has not ended, or the label is new and the run
                already holds `MAX_OUTCOMES_PER_RUN`.
        """
        run = await self._run(ctx, run_id, lock=True)
        if await room_input_hidden(self.db, ctx, run):
            raise NotFoundError(message="Run not found", details={"run_id": str(run_id)})
        # A run parked on an approval or a question has `ended_at` set too, yet it
        # resumes on the same row: only a terminal status has an outcome (#3959 review).
        if run.ended_at is None or run.status in _UNFINISHED:
            raise BadRequestError(
                message="This run has not ended, so it has no outcome yet",
                details={"run_id": str(run_id), "status": run.status},
            )
        labels = await run_outcome_repo.labels(self.db, run.id, organization_id=ctx.organization_id)
        if data.label not in labels and len(labels) >= MAX_OUTCOMES_PER_RUN:
            raise BadRequestError(
                message="This run already has as many outcomes as a run may hold; "
                "report one of its labels again to replace it",
                details={"run_id": str(run_id), "max_outcomes": MAX_OUTCOMES_PER_RUN},
            )
        return await run_outcome_repo.put(
            self.db,
            organization_id=ctx.organization_id,
            run_id=run.id,
            agent_id=run.agent_id,
            label=data.label,
            verdict=data.verdict,
            value=data.value,
            note=data.note or None,
            source="tool" if ctx.key_internal and ctx.source_run_id is not None else "api",
            reported_by_user_id=ctx.user_id,
            observed_at=data.observed_at or datetime.now(UTC),
        )

    async def list_for_run(self, ctx: AuthContext, run_id: UUID) -> list[RunOutcomeReport]:
        """The latest outcomes first, or none if the caller cannot read the source rooms.

        Raises:
            NotFoundError: The run is not in the caller's organization.
        """
        run = await self._run(ctx, run_id)
        # Run detail can still show timing and spend to other reviewers.
        if await room_input_hidden(self.db, ctx, run):
            return []
        return list(
            await run_outcome_repo.for_run(self.db, run.id, organization_id=ctx.organization_id)
        )
