"""The organization's opt-in policy that revokes API keys nobody uses."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories import api_key_repo, housekeeping_repo, organization_repo
from app.schemas.housekeeping import resolve_settings
from app.services.api_key import ApiKeyService
from app.services.notifications import NotificationService

WARNING = timedelta(days=7)
"""How long before a revocation its owner is told, at the least."""


@dataclass(frozen=True)
class RevocationResult:
    warned: int
    revoked: int


class ApiKeyRevocationPolicy:
    """Revoke keys unused for the organization's number of days, a week after warning their owner.

    Off unless the organization switched it on. A key is never revoked without a
    warning at least a week old, even one already past the limit when the policy
    is switched on. A use after the warning, a Keep on the key, or switching the
    policy off withdraws the warning, so a later one starts the week again. The
    platform's own keys and OAuth clients' access tokens are never touched.

    Example:
        >>> await ApiKeyRevocationPolicy(db).apply(organization_id, now=as_of)
    """

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def apply(self, organization_id: UUID, *, now: datetime) -> RevocationResult:
        """Warn and revoke as the policy says, once per key however often it runs."""
        organization = await organization_repo.get_by_id(self.db, organization_id)
        if organization is None:
            return RevocationResult(warned=0, revoked=0)
        policy = resolve_settings(organization.housekeeping_settings).key_auto_revoke_policy
        kept = {
            keep.resource_id
            for keep in await housekeeping_repo.active_keeps(
                self.db, organization_id=organization_id, now=now
            )
            if keep.resource_type == "api_key"
        }
        warned = revoked = 0
        for listed in await api_key_repo.live_issued(
            self.db, organization_id=organization_id, now=now
        ):
            applies = policy.enabled and listed.id not in kept
            if not applies and listed.auto_revoke_warned_at is None:
                continue
            key = await api_key_repo.get_unrevoked_for_update(self.db, listed.id)
            if key is None:
                continue
            warned_at = key.auto_revoke_warned_at
            if warned_at is not None and (
                not applies or (key.last_used_at is not None and key.last_used_at > warned_at)
            ):
                key = await api_key_repo.update(
                    self.db, key=key, update_data={"auto_revoke_warned_at": None}
                )
            if not applies:
                continue
            revoke_at = (key.last_used_at or key.created_at) + timedelta(days=policy.days)
            if key.auto_revoke_warned_at is None:
                if now >= revoke_at - WARNING:
                    key = await api_key_repo.update(
                        self.db, key=key, update_data={"auto_revoke_warned_at": now}
                    )
                    await NotificationService(self.db).api_key_revocation(
                        key, days=policy.days, revoke_on=max(revoke_at, now + WARNING)
                    )
                    warned += 1
            elif now >= max(revoke_at, key.auto_revoke_warned_at + WARNING):
                key = await ApiKeyService(self.db).revoke_unused(key, days=policy.days)
                await NotificationService(self.db).api_key_revocation(key, days=policy.days)
                revoked += 1
        return RevocationResult(warned=warned, revoked=revoked)
