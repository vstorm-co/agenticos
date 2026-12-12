"""How one live run's calls under an approved plan take their turns (#3904).

A person approves a plan once, and its approval stands in for their click on
each covered step (`app.services.operator_plan`). This module is the run-local
half: which plan grants a call now, that a plan's steps run one at a time, and
that a step that failed stops the rest of its plan, whose approval assumed each
step before worked (#3959 review). The rows, the single-call consent and the
tool's own run stay with the approval gate that calls it.
"""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from uuid import UUID

from app.agents.capabilities.approval import ApprovalRequest
from app.services.operator_plan import PlanGrant, step_failed

type PlanConsent = Callable[[ApprovalRequest, Callable[[UUID], int]], Awaitable[PlanGrant | None]]
"""The person's approved plan that covers a call exactly, if any.

The second argument counts this live run's own grants under a plan, which are not
rows yet."""


@dataclass
class PlanCoordinator:
    """One live run's plan grants, in the order its steps may run."""

    consent: PlanConsent

    stopped: set[UUID] = field(default_factory=set)
    """Plans a step of which failed in this run. Their later steps ask the person
    again, who sees what failed. A parked run keeps them across its park, so
    approving one step after a failure never restores the plan for the others."""

    _lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)
    """Serialises plan grants: a plan step is counted used only once its entry is
    recorded, and `consent` awaits the database in between, so two gated calls in
    flight together would otherwise both take the same one-use step."""

    _running: dict[UUID, asyncio.Event] = field(default_factory=dict, repr=False)
    """The plan whose step is running now, set once it has settled. A plan's steps
    run one at a time: the next waits for the one before (#3959 review)."""

    async def admit(
        self,
        request: ApprovalRequest,
        *,
        eligible: bool,
        uses: Callable[[UUID], int],
        record: Callable[[PlanGrant | None], None],
    ) -> PlanGrant | None:
        """The plan grant `request` runs under, once its plan's running step settled.

        `record` writes the call's entry, under the plan's grant or none, exactly
        once and under the lock, so a grant is counted before the next call asks.
        A call that is not `eligible` - already consented, a delegate's, not a
        platform call - is recorded with no grant. With a grant, report the step's
        result to `settled`.
        """
        while True:
            async with self._lock:
                running = None
                granted = None
                if eligible:
                    grant = await self.consent(request, uses)
                    if grant is not None and grant.plan_approval_id not in self.stopped:
                        running = self._running.get(grant.plan_approval_id)
                        if running is None:
                            granted = grant
                            self._running[grant.plan_approval_id] = asyncio.Event()
                if running is None:
                    record(granted)
                    return granted
            # Outside the lock: the step running now settles without it.
            await running.wait()

    def settled(self, plan_approval_id: UUID, result: object | None) -> None:
        """A plan step ran: stop the plan if it failed, and let its next step go."""
        if step_failed(result):
            self.stopped.add(plan_approval_id)
        running = self._running.pop(plan_approval_id, None)
        if running is not None:
            running.set()
