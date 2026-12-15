"""When each agent, skill, knowledge base, MCP connection, bot, routine and watch was last used.

Housekeeping asks "unused for how long", and the rows that answer it - runs, tool
calls, searches, chat sessions, reads - are deleted by run and conversation
retention. Their latest use per resource is copied into `resource_last_uses`,
which retention does not touch.

The copy is a daily job rather than a write at every use. A use is recorded in
several places (an MCP call alone is saved by the runner's transcript, the chat
path and the voice path), and a write in each would add a query and a failure
mode to a run, a read and a channel message. The thresholds read from it are
measured in tens of days, so a day's lag is invisible to them.

The one exception is a knowledge search that leaves no record of its own: the
search API's and a workflow step's. Those write their use as they happen, one
upsert that never moves a later use back.

Example:
    ```python
    service = UsageService(db)
    await service.aggregate()
    uses = await service.last_uses(organization_id, "agent", [agent_id])
    ```
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.knowledge_base import KnowledgeBase
from app.repositories import resource_last_use_repo

AGGREGATION_MARGIN = timedelta(days=1)
"""How far before the watermark each pass reads again, for rows committed after it ran.

A run's row carries the time it started, and a transcript is written when the run
ends, so a use can land in the source tables well after the instant it is dated.
"""

_BEFORE_ANY_USE = datetime(1970, 1, 1, tzinfo=UTC)


@dataclass(frozen=True)
class LastUse:
    """One resource's last use, as the suggestion engine and the Usage card read it.

    Attributes:
        last_used_at: The latest use, or None when none was ever recorded.
        last_used_by_user_id: Who made it, when a member did.
        unused_since: What "unused for N days" counts from: the last use, or for a
            resource with none, the later of its creation and the day this
            deployment started recording uses.
        never_used: No use was recorded, and recording began before the resource
            existed, so it was never used at all.
    """

    last_used_at: datetime | None
    last_used_by_user_id: UUID | None
    unused_since: datetime
    never_used: bool = False


@dataclass(frozen=True)
class Aggregation:
    """What one daily pass copied and cleaned up.

    Attributes:
        through: The new watermark; everything before it has been copied.
        written: Rows inserted or moved forward, per resource type.
        pruned: Rows removed because their resource is gone.
    """

    through: datetime
    written: dict[str, int]
    pruned: int


class UsageService:
    """Copies resources' last uses out of the tables retention deletes, and reads them back."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def aggregate(self, *, now: datetime | None = None) -> Aggregation:
        """Copy every use since the last successful pass, prune orphans, move the watermark.

        Read from the watermark less a margin, never from a fixed number of days:
        a job that did not run for a week picks the week up.
        """
        through = now or datetime.now(UTC)
        written = await resource_last_use_repo.aggregate(
            self.db, since=await self._since(), until=through
        )
        pruned = await resource_last_use_repo.prune_orphans(self.db)
        await resource_last_use_repo.mark_aggregated(self.db, through=through)
        return Aggregation(through=through, written=written, pruned=pruned)

    async def aggregate_organization(
        self, organization_id: UUID, *, now: datetime | None = None
    ) -> None:
        """Copy one organization's uses since the watermark, ahead of its retention sweep.

        Retention deletes runs and conversations by age, and a use of something
        idle since then would otherwise go with them before the next daily pass.
        The watermark is not moved: it speaks for every organization.
        """
        await resource_last_use_repo.aggregate(
            self.db,
            since=await self._since(),
            until=now or datetime.now(UTC),
            organization_id=organization_id,
        )

    async def as_of(self) -> datetime | None:
        """Up to when last uses are current, for a page to say so; None before the first pass."""
        return await resource_last_use_repo.aggregated_through(self.db)

    async def last_uses(
        self, organization_id: UUID, resource_type: str, resource_ids: list[UUID]
    ) -> dict[UUID, LastUse]:
        """Each of these resources' last use, in this organization only.

        A resource of another organization is left out rather than reported unused.
        A person's own MCP connection belongs to no organization and is matched by id
        alone, so a caller passes only the connections its viewer may see; with no use
        it counts from when its calls began to be recorded.
        """
        rows = await resource_last_use_repo.last_uses(
            self.db,
            organization_id=organization_id,
            resource_type=resource_type,
            resource_ids=resource_ids,
        )
        started = await resource_last_use_repo.tracking_started(self.db)
        personal_started = (
            await resource_last_use_repo.tracking_started(self.db, personal_mcp=True)
            if any(personal for _, _, personal, _ in rows)
            else None
        )
        uses: dict[UUID, LastUse] = {}
        for resource_id, created_at, personal, row in rows:
            if row is not None and row.last_used_at is not None:
                uses[resource_id] = LastUse(
                    last_used_at=row.last_used_at,
                    last_used_by_user_id=row.last_used_by_user_id,
                    unused_since=row.last_used_at,
                )
                continue
            if personal:
                tracked = personal_started
            elif row is not None:
                tracked = row.tracked_since
            else:
                tracked = started
            baseline = created_at if tracked is None else max(created_at, tracked)
            uses[resource_id] = LastUse(
                last_used_at=None,
                last_used_by_user_id=None,
                unused_since=baseline,
                never_used=tracked is not None and tracked <= created_at,
            )
        return uses

    async def record_searches(
        self,
        organization_id: UUID,
        bases: Iterable[KnowledgeBase],
        *,
        user_id: UUID | None,
        now: datetime | None = None,
    ) -> None:
        """Record that these bases were searched now, by `user_id` when a person did.

        The day counts as a search day of each base as well. Only the organization's
        own bases: an app-wide base, or a personal one held outside it, has no use to
        record here.
        """
        at = now or datetime.now(UTC)
        ids = [base.id for base in bases if base.organization_id == organization_id]
        await resource_last_use_repo.touch(
            self.db,
            organization_id=organization_id,
            resource_type="knowledge_base",
            resource_ids=ids,
            user_id=user_id,
            at=at,
        )
        await resource_last_use_repo.record_read_day(
            self.db,
            organization_id=organization_id,
            resource_type="knowledge_base",
            resource_ids=ids,
            day=at.astimezone(UTC).date(),
        )

    async def _since(self) -> datetime:
        watermark = await resource_last_use_repo.aggregated_through(self.db)
        return _BEFORE_ANY_USE if watermark is None else watermark - AGGREGATION_MARGIN
