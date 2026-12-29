"""Who a run's model requests are made for, for a profile that asserts it to its gateway.

The runner makes one :class:`RunModelMember` per run and hands it to every model
the run builds - its agent's, the fallbacks, the reviewers and judges, and every
delegate's - so each request a profile signs names the run's own member and no
other run's (see `app.agents.member_assertion`). A proactive background run makes
its own, for the person its run row records (`app.services.proactive._thinker`).
"""

import asyncio
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.member_assertion import AssertedMember, WhenNoMember
from app.core.audit import current_impersonator
from app.core.oauth import oidc_identity
from app.db.session import get_independent_db_context
from app.repositories import agent_repo, member_repo, user_repo


@dataclass(slots=True)
class RunModelMember:
    """The member one run's model requests are for, read on the first that asks.

    `person_id` is the run's person: the runner's
    (`app.agents.audience.run_person_for`) - in a room the member who asked, on
    a run started with an API key the key's issuer - or, for background work,
    the member the proactive thinker's run is recorded for. A run with none - an
    outsider's input, a visitor nobody can name - asserts nobody, or its agent's
    owner where the profile asks for that. A run an administrator started as
    somebody, or a request made while one impersonates somebody, asserts nobody
    at all: neither the person, who did not ask, nor the owner, who did not
    either.

    The member is read once per run, on a connection of its own, and kept: a
    change to the account applies from the person's next run. Nobody is asserted
    who is no longer an active member of the organization.
    """

    organization_id: UUID
    run_id: UUID
    agent_id: UUID
    person_id: UUID | None
    impersonated: bool = False
    _read: bool = field(default=False, init=False, repr=False)
    _member: AssertedMember | None = field(default=None, init=False, repr=False)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock, init=False, repr=False)

    async def member(self, when_no_member: WhenNoMember) -> AssertedMember | None:
        if self.impersonated or current_impersonator() is not None:
            return None
        if self.person_id is None and when_no_member == "omit":
            return None
        async with self._lock:
            if not self._read:
                async with get_independent_db_context() as db:
                    self._member = await self._looked_up(db)
                self._read = True
        return self._member

    async def _looked_up(self, db: AsyncSession) -> AssertedMember | None:
        user_id = self.person_id
        if user_id is None:
            agent = await agent_repo.get(db, self.agent_id, organization_id=self.organization_id)
            user_id = None if agent is None else agent.owner_user_id
        if user_id is None or (
            await member_repo.get(db, organization_id=self.organization_id, user_id=user_id) is None
        ):
            return None
        user = await user_repo.get_by_id(db, user_id)
        if user is None or not user.is_active:
            return None
        oidc = oidc_identity(user.oauth_provider, user.oauth_id)
        return AssertedMember(
            user_id=user.id,
            organization_id=self.organization_id,
            run_id=self.run_id,
            email=user.email if user.email_verified_at is not None else None,
            oidc_issuer=None if oidc is None else oidc[0],
            oidc_subject=None if oidc is None else oidc[1],
        )
