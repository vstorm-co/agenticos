"""The rules for API keys nobody uses and vault secrets nothing refers to."""

from datetime import timedelta
from uuid import UUID

from app.db.models.organization_secret import OrganizationSecret
from app.db.models.resource_grant import Visibility
from app.repositories import api_key_repo, secret_references_repo
from app.services.housekeeping.rules import Candidate, RuleInput, age_params


class ApiKeyUnused:
    """A working key unused past the threshold, or never used past its own → suggest revoking.

    A key the organization's unused-key policy has warned about is offered whatever
    the thresholds, so its owner can keep it or revoke it during the warning week.
    A key is a personal resource, so the finding goes to the person who issued it.
    The platform's own keys and OAuth clients' access tokens are never offered.
    """

    key = "api_key_unused"
    money_params: tuple[str, ...] = ()

    async def candidates(self, rule_input: RuleInput) -> list[Candidate]:
        unused = rule_input.settings.api_access_unused
        never_used = rule_input.settings.api_access_never_used
        found: list[Candidate] = []
        for key in await api_key_repo.live_issued(
            rule_input.db, organization_id=rule_input.organization_id, now=rule_input.now
        ):
            if key.last_used_at is None:
                threshold, since, reason = never_used, key.created_at, "never_used"
            else:
                threshold, since, reason = unused, key.last_used_at, "unused"
            past = threshold.enabled and since <= rule_input.now - timedelta(days=threshold.days)
            if past or key.auto_revoke_warned_at is not None:
                found.append(
                    Candidate(
                        resource_type="api_key",
                        resource_id=key.id,
                        reason_key=reason,
                        params=age_params(rule_input.now, since),
                        owner_user_id=key.user_id,
                    )
                )
        return found


class SecretUnreferenced:
    """A secret older than the threshold that nothing refers to → suggest deleting it.

    A younger one may still be waiting for what it was made for. No use of a secret
    is recorded, so this is about references only: a secret something binds, or that
    a run was once paid with, is never offered. A private secret's finding goes to
    its owner.
    """

    key = "secret_unreferenced"
    money_params: tuple[str, ...] = ()

    async def candidates(self, rule_input: RuleInput) -> list[Candidate]:
        threshold = rule_input.settings.vault_key
        if not threshold.enabled:
            return []
        secrets = await secret_references_repo.unreferenced(
            rule_input.db,
            organization_id=rule_input.organization_id,
            created_before=rule_input.now - timedelta(days=threshold.days),
        )
        return [
            Candidate(
                resource_type="secret",
                resource_id=secret.id,
                reason_key="unreferenced",
                params=age_params(rule_input.now, secret.created_at),
                owner_user_id=_personal_owner(secret),
            )
            for secret in secrets
        ]


def _personal_owner(secret: OrganizationSecret) -> UUID | None:
    return secret.owner_user_id if secret.visibility == Visibility.PRIVATE.value else None
