"""The organization's opt-in policy that revokes API keys nobody uses."""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from pydantic import JsonValue
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.db.locks import LockScope, hold_subject
from app.db.models.api_key import ApiKey
from app.repositories import api_key_repo, housekeeping_repo, organization_repo, user_repo
from app.schemas.housekeeping import resolve_settings
from app.services.api_key import ApiKeyService
from app.services.notifications import NotificationService

WARNING = timedelta(days=7)
"""How long before a revocation its owner is told, at the least."""


def warning_stands(key: ApiKey, *, kept: Collection[UUID]) -> bool:
    """Whether a key's warning still ends in its revocation: warned, not revoked, not
    kept, and not used since. The nightly pass withdraws any other warning."""
    warned_at = key.auto_revoke_warned_at
    return (
        warned_at is not None
        and key.revoked_at is None
        and key.id not in kept
        and (key.last_used_at is None or key.last_used_at <= warned_at)
    )


def revocation(
    key: ApiKey, *, days: int, kept: Collection[UUID]
) -> tuple[datetime, datetime] | None:
    """When a key was warned and when it is revoked; None for one whose warning no longer stands."""
    warned_at = key.auto_revoke_warned_at
    if warned_at is None or not warning_stands(key, kept=kept):
        return None
    return warned_at, _due(key.last_used_at or key.created_at, warned_at, days=days)


def _withdrawn(key: ApiKey, warned_at: datetime, kept: Collection[UUID], enabled: bool) -> str:
    """Why a key's warning no longer ends in its revocation."""
    if not enabled:
        return "policy_off"
    if key.id in kept:
        return "kept"
    if key.last_used_at is not None and key.last_used_at > warned_at:
        return "used"
    return "later"


def _due(unused_since: datetime, warned_at: datetime, *, days: int) -> datetime:
    return max(unused_since + timedelta(days=days), warned_at + WARNING)


@dataclass(frozen=True)
class RevocationResult:
    warned: int
    revoked: int


class ApiKeyRevocationPolicy:
    """Revoke keys unused for the organization's number of days, a week after warning their owner.

    Off unless the organization switched it on. A key is never revoked without a
    warning at least a week old, even one already past the limit when the policy
    is switched on. A use after the warning, a Keep on the key, switching the
    policy off, or a longer limit that moves the revocation more than a week away
    withdraws the warning, so a later one starts the week again. A key behind
    unfinished work is left alone until that work ends. The
    platform's own keys and OAuth clients' access tokens are never touched.

    Example:
        >>> await ApiKeyRevocationPolicy(db).apply(organization_id, now=as_of)
    """

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def apply(
        self, organization_id: UUID, *, now: datetime, as_of: datetime | None = None
    ) -> RevocationResult:
        """Warn and revoke as the policy says, once per key however often it runs.

        Whether a key is due a warning is judged at `as_of`, the pass's evidence time,
        defaulting to `now`. A warning is stamped, and its week counted, at `now`: the
        owner is told when the pass runs, and a queued pass must not shorten their week.

        The organization's housekeeping lock comes first, as for a Keep, so a Keep
        recorded during the pass is either read here or waits for it. The owners'
        user rows follow, and every key row is locked and written before the first
        entry is audited, as are the owners' and admins' rows told of a revocation that
        failed: `record_audit` holds the organization's audit chain lock to the end of
        the transaction, so nothing may be locked after it. A revocation that fails is
        audited and retried on the next pass without undoing the rest.
        """
        organization = await organization_repo.get_by_id(self.db, organization_id)
        if organization is None:
            return RevocationResult(warned=0, revoked=0)
        settings = resolve_settings(organization.housekeeping_settings)
        if not settings.enabled:
            return RevocationResult(warned=0, revoked=0)
        await hold_subject(self.db, LockScope.HOUSEKEEPING_PER_ORGANIZATION, organization_id)
        evidence = now if as_of is None else as_of
        policy = settings.key_auto_revoke_policy
        kept = {
            keep.resource_id
            for keep in await housekeeping_repo.active_keeps(
                self.db, organization_id=organization_id, now=evidence
            )
            if keep.resource_type == "api_key"
        }
        listed = [
            key
            for key in await api_key_repo.live_issued(
                self.db, organization_id=organization_id, now=evidence
            )
            if (policy.enabled and key.id not in kept) or key.auto_revoke_warned_at is not None
        ]
        await user_repo.hold_key_share(self.db, sorted({key.user_id for key in listed}))
        notices = NotificationService(self.db)
        due: list[ApiKey] = []
        trail: list[tuple[str, ApiKey, dict[str, JsonValue]]] = []
        warned = 0
        for listed_key in listed:
            key = await api_key_repo.get_unrevoked_for_update(self.db, listed_key.id)
            if key is None:
                continue
            applies = policy.enabled and key.id not in kept
            unused_since = key.last_used_at or key.created_at
            revoke_at = unused_since + timedelta(days=policy.days)
            warned_at = key.auto_revoke_warned_at
            if warned_at is not None and (
                not policy.enabled
                or not warning_stands(key, kept=kept)
                or evidence < revoke_at - WARNING
            ):
                key = await api_key_repo.update(
                    self.db, key=key, update_data={"auto_revoke_warned_at": None}
                )
                reason = _withdrawn(key, warned_at, kept, policy.enabled)
                await notices.api_key_revocation_called_off(key, warned_at=warned_at, reason=reason)
                trail.append(("housekeeping.key_revocation_withdrawn", key, {"reason": reason}))
                warned_at = None
            if not applies:
                continue
            if warned_at is None:
                if evidence >= revoke_at - WARNING:
                    key = await api_key_repo.update(
                        self.db, key=key, update_data={"auto_revoke_warned_at": now}
                    )
                    revoke_on = max(revoke_at, now + WARNING)
                    await notices.api_key_revocation(
                        key, unused_days=(now - unused_since).days, revoke_on=revoke_on
                    )
                    trail.append(
                        (
                            "housekeeping.key_revocation_planned",
                            key,
                            {
                                "unused_days": (now - unused_since).days,
                                "due_at": revoke_on.isoformat(),
                                "warned": [str(key.user_id)],
                            },
                        )
                    )
                    warned += 1
            elif now >= _due(unused_since, warned_at, days=policy.days):
                due.append(key)
        named = {key.id: {"name": key.name, "prefix": key.prefix} for key in due}
        keys = ApiKeyService(self.db)
        revocation = await keys.revoke_unused(due)
        audience = (
            await notices.hold_housekeeping_failure_audience(organization_id)
            if revocation.failed
            else []
        )
        for key_id in revocation.failed:
            await notices.housekeeping_failed(
                organization_id=organization_id,
                resource_kind="api_key",
                resource_id=key_id,
                resource_name=named[key_id]["name"],
                at=now,
                recipients=audience,
            )
        for action, key, details in trail:
            await record_audit(
                self.db,
                actor_user_id=None,
                organization_id=organization_id,
                action=action,
                target_type="api_key",
                target_id=str(key.id),
                details={"name": key.name, "prefix": key.prefix, **details},
            )
        revoked = revocation.revoked
        await keys.audit_unused(revoked, days=policy.days)
        for key_id, error in revocation.failed.items():
            await record_audit(
                self.db,
                actor_user_id=None,
                organization_id=organization_id,
                action="housekeeping.key_revoke_failed",
                target_type="api_key",
                target_id=str(key_id),
                details={**named[key_id], "error": error},
            )
        for key in revoked:
            await notices.api_key_revocation(
                key, unused_days=(now - (key.last_used_at or key.created_at)).days
            )
        return RevocationResult(warned=warned, revoked=len(revoked))
